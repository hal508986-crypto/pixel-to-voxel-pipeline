// P5 フィールド用の常駐管理・描画・計測。namespace hybrid 内から取り込む。
constexpr int outputWidth = 1280, outputHeight = 720;
constexpr double mib = 1024 * 1024;

enum class FieldMode { Models, Sprites, Hybrid, LowRes };
enum class Fallback { None, Variant, Unbaked, Loading, Budget, Upload };

const char *fallbackName(Fallback reason) {
    constexpr const char *names[]{"none", "unknown_variant", "unbaked_asset", "atlas_loading",
                                 "vram_budget", "atlas_upload_failed"};
    return names[static_cast<size_t>(reason)];
}

struct FieldOptions {
    FieldMode mode = FieldMode::Hybrid;
    fs::path bench, verify, screenshot, roster, envPreset;
    int units = 10, warmup = 24, frames = 180;
    bool envfx = true;
    double envfxTime = 0.0;
    std::uint64_t budget = 512 * static_cast<std::uint64_t>(mib);
    LodPolicy policy;
};

struct FieldSceneTarget {
    RenderTexture2D texture{};
    FieldSceneTarget(int w, int h) {
        texture.id = rlLoadFramebuffer();
        texture.texture = {rlLoadTexture(nullptr, w, h, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, 1),
                           w, h, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8};
        texture.depth = {rlLoadTextureDepth(w, h, false), w, h, 1, 0};
        rlFramebufferAttach(texture.id, texture.texture.id, RL_ATTACHMENT_COLOR_CHANNEL0,
                            RL_ATTACHMENT_TEXTURE2D, 0);
        rlFramebufferAttach(texture.id, texture.depth.id, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0);
        require(rlFramebufferComplete(texture.id), "Field scene framebuffer is incomplete");
        rlDisableFramebuffer();
        SetTextureFilter(texture.texture, TEXTURE_FILTER_POINT);
    }
    ~FieldSceneTarget() {
        rlUnloadFramebuffer(texture.id);
        UnloadTexture(texture.texture);
        UnloadTexture(texture.depth);
    }
    FieldSceneTarget(const FieldSceneTarget&) = delete;
    FieldSceneTarget& operator=(const FieldSceneTarget&) = delete;
};

struct FieldUnit {
    size_t asset;
    CharacterState state;
    LodState lod;
    int readyFrame = 0;
    Fallback fallback = Fallback::None;
};

using AssetList = std::vector<const Manifest *>;

class AtlasResidents {
    struct Entry {
        std::unique_ptr<SpriteRenderer> sprite;
        int lastUse = -1;
        bool failed = false;
    };
    const AssetList &assets;
    std::vector<Entry> entries;
    std::uint64_t capacity, used = 0;

public:
    int evictions = 0, uploads = 0;
    AtlasResidents(const AssetList &list, std::uint64_t budget)
        : assets(list), entries(list.size()), capacity(budget) {}

    std::uint64_t bytes() const { return used; }
    const SpriteRenderer *get(size_t index) const { return entries[index].sprite.get(); }
    bool failed(size_t index) const { return entries[index].failed; }

    void update(const std::vector<int> &priority, int frame) {
        // 優先度が同じ場合は最近使ったページ群を先に残す。使用中の候補を未使用キャッシュより優先する。
        std::vector<size_t> order;
        for (size_t i = 0; i < entries.size(); ++i)
            if (priority[i] > 0 && !entries[i].failed) order.push_back(i);
        std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) {
            return std::tie(priority[a], entries[a].lastUse) > std::tie(priority[b], entries[b].lastUse);
        });
        std::uint64_t remaining = capacity;
        std::vector<bool> selected(entries.size());
        for (const size_t i : order) {
            const auto size = assets[i]->atlasBytes;
            if (size > remaining) continue;
            selected[i] = true;
            remaining -= size;
        }
        // 未使用の常駐アトラスは余りに収まる範囲で新しい順に維持する。
        order.clear();
        for (size_t i = 0; i < entries.size(); ++i)
            if (entries[i].sprite && !selected[i] && priority[i] == 0) order.push_back(i);
        std::stable_sort(order.begin(), order.end(), [&](size_t a, size_t b) {
            return entries[a].lastUse > entries[b].lastUse;
        });
        for (const size_t i : order) {
            const auto size = assets[i]->atlasBytes;
            if (size > remaining) continue;
            selected[i] = true;
            remaining -= size;
        }
        for (size_t i = 0; i < entries.size(); ++i) {
            if (selected[i] || !entries[i].sprite) continue;
            entries[i].sprite.reset();
            used -= assets[i]->atlasBytes;
            ++evictions;
        }
        for (size_t i = 0; i < entries.size(); ++i) {
            if (!selected[i] || priority[i] == 0) continue;
            auto &entry = entries[i];
            if (!entry.sprite) {
                try {
                    entry.sprite = std::make_unique<SpriteRenderer>(*assets[i]);
                    used += assets[i]->atlasBytes;
                    ++uploads;
                } catch (const std::exception &error) {
                    entry.failed = true;
                    std::cerr << error.what() << '\n';
                    continue;
                }
            }
            entry.lastUse = frame;
        }
    }
};

struct FieldDraws {
    int sprites = 0, models = 0, shadows = 0, calls = 0;
    int missing = 0, duplicates = 0;
};

double meshGpuBytes(const Mesh &mesh) {
    const int stride = 12 * (int(mesh.vertices != nullptr) + int(mesh.normals != nullptr)) +
        8 * (int(mesh.texcoords != nullptr) + int(mesh.texcoords2 != nullptr)) +
        4 * (int(mesh.colors != nullptr) + int(mesh.boneIds != nullptr)) +
        16 * (int(mesh.tangents != nullptr) + int(mesh.boneWeights != nullptr));
    return static_cast<double>(stride) * mesh.vertexCount +
           (mesh.indices ? 6.0 * mesh.triangleCount : 0);
}

class FieldRenderer {
    const fs::path shaders = hybridShaderFolder();
    Program sprite{hybridShader(shaders, "HYBRID_SPRITE", true)};
    Program outline{hybridShader(shaders, "HYBRID_OUTLINE")};
    Program shadow{hybridShader(shaders, "HYBRID_SHADOW")};
    BakeShader model{LoadShaderFromMemory(readText(shaders / "sprite_bake.vs").c_str(),
        expandLighting(readText(shaders / "voxel_relight_ref.fs"), shaders).c_str()), "albedo"};
    const AssetList &assets;
    int scale;
    FieldSceneTarget scene;
    ActorTarget actor;
    std::unique_ptr<Target> upscale;
    std::unique_ptr<Target> fogOutput;
    std::unique_ptr<Program> fogShader;
    envfx::HybridFogState fogState;
    std::vector<std::unique_ptr<GlbRenderer>> glbs;
    Field field;
    SlashEffect effect;

public:
    AtlasResidents resident;
    FieldRenderer(const AssetList &list, const FieldOptions &options)
        : assets(list), scale(options.mode == FieldMode::LowRes ? 1 : 2),
          scene(width * scale, height * scale), actor(width * scale, height * scale),
          upscale(scale == 1 ? std::make_unique<Target>(outputWidth, outputHeight) : nullptr),
          resident(list, options.budget) {
        for (const auto *asset : assets) glbs.push_back(std::make_unique<GlbRenderer>(*asset, model));
        SetTextureFilter(scene.texture.texture, TEXTURE_FILTER_POINT);
        if (options.envfx && !options.envPreset.empty()) {
            const bool loaded = envfx::LoadHybridFogPreset(options.envPreset, options.envfxTime, fogState);
            if (!loaded) {
                std::cerr << "[ENVFX WARNING] " << options.envPreset.string()
                          << ": invalid environment preset; Hybrid field effects are no-op\n";
            } else if (fogState.enabled) {
                fogOutput = std::make_unique<Target>(width * scale, height * scale);
                SetTextureFilter(fogOutput->texture.texture, TEXTURE_FILTER_POINT);
                fogShader = std::make_unique<Program>(LoadShaderFromMemory(nullptr,
                    readText(shaders / "hd2d_envfx_fog.fs").c_str()));
            } else {
                std::cerr << "[ENVFX] Hybrid field has no active fog at --envfx-time; other weather effects are no-op\n";
            }
        }
    }

    Texture2D output() const {
        if (upscale) return upscale->texture.texture;
        return fogOutput ? fogOutput->texture.texture : scene.texture.texture;
    }
    Texture2D mask() const { return actor.value.texture; }
    int renderScale() const { return scale; }

    double vramBytes() const {
        // RGBA8 と深度各 4 byte として見積もる。ドライバ内部割当やウィンドウのバッファは除く。
        double bytes = 16.0 * width * height * scale * scale +
                       (upscale ? 8.0 * outputWidth * outputHeight : 0);
        if (fogOutput) bytes += 4.0 * width * height * scale * scale;
        std::unordered_set<unsigned int> textures;
        const auto textureBytes = [&](Texture2D tex) {
            return tex.id && textures.insert(tex.id).second
                ? static_cast<double>(GetPixelDataSize(tex.width, tex.height, tex.format)) : 0.0;
        };
        const auto addModel = [&](const Model &value) {
            for (int i = 0; i < value.meshCount; ++i) bytes += meshGpuBytes(value.meshes[i]);
            for (int i = 0; i < value.materialCount; ++i)
                bytes += textureBytes(value.materials[i].maps[MATERIAL_MAP_ALBEDO].texture);
        };
        for (const auto &entry : field.gpuModels()) addModel(entry.second);
        for (const auto &glb : glbs) addModel(glb->gpuModel());
        const auto &vfx = effect.gpuVfx();
        bytes += textureBytes(vfx.whiteTex);
        for (const auto &mat : vfx.materials) bytes += textureBytes(mat.baseTex) + textureBytes(mat.emissiveTex);
        for (const auto &mesh : vfx.meshes)
            for (const auto &primitive : mesh) bytes += meshGpuBytes(primitive.mesh);
        return bytes + static_cast<double>(resident.bytes());
    }

    void resolve(std::vector<FieldUnit> &units, const FieldOptions &opt, CameraState camera, int frame, bool cutIn) {
        std::vector<int> priority(assets.size());
        for (size_t i = 0; i < units.size(); ++i) {
            auto &unit = units[i];
            unit.lod.update(unit.state, opt.policy, height / (ppm * camera.zoom), camera.yaw);
            unit.fallback = Fallback::None;
            const auto &asset = *assets[unit.asset];
            const bool spriteMode = opt.mode == FieldMode::Sprites || opt.mode == FieldMode::Hybrid;
            const bool baked = asset.atlasBytes && asset.clips.count(
                unit.state.clip_name.empty() ? "Idle" : unit.state.clip_name);
            const bool variant = unit.state.equipment_variant == "default" && unit.state.palette_id == "default";
            if (spriteMode && !variant && asset.atlasBytes) unit.fallback = Fallback::Variant;
            else if (spriteMode && !baked) unit.fallback = Fallback::Unbaked;
            else if (spriteMode && frame < unit.readyFrame) unit.fallback = Fallback::Loading;
            if (spriteMode && unit.fallback == Fallback::None)
                priority[unit.asset] = std::max(priority[unit.asset], i == 0 ? 2 : 1);
            // カットイン中も先頭ユニットのアトラスを予約し、復帰フレームの再転送を避ける。
            const bool wantsModel = !spriteMode || (opt.mode == FieldMode::Hybrid && i == 0 &&
                                                    (unit.lod.closeRange || cutIn));
            unit.state.requested_renderer = wantsModel ? RenderRep::Model3D : RenderRep::Sprite2D;
        }
        resident.update(priority, frame);
        for (auto &unit : units) {
            if (unit.state.requested_renderer == RenderRep::Sprite2D && unit.fallback == Fallback::None &&
                !resident.get(unit.asset))
                unit.fallback = resident.failed(unit.asset) ? Fallback::Upload : Fallback::Budget;
            unit.state.active_renderer = unit.fallback == Fallback::None
                ? unit.state.requested_renderer : RenderRep::Model3D;
        }
    }

    FieldDraws draw(const std::vector<FieldUnit> &units, CameraState camera, double age, float flash) {
        CameraDraw view(camera, focus, false, scale);
        view.continuous = true;
        const auto &hero = units.front().state;
        const auto light = Light::burst(hero, age);
        FieldDraws stats;
        BeginTextureMode(scene.texture);
        prepareOpaquePass();
        ClearBackground({37, 56, 68, 255});
        BeginMode3D(view.camera);
        stats.calls += field.draw(view, model, light);
        for (const auto &unit : units) {
            drawContactShadow(unit.state, shadow.value);
            ++stats.shadows;
        }
        EndMode3D();
        EndTextureMode();

        // 共通のキャラ深度バッファを使い、体数に依存せず輪郭合成を一度だけ行う。
        BeginTextureMode(actor.value);
        prepareOpaquePass();
        ClearBackground(BLANK);
        for (const auto &unit : units) {
            int draws = 0;
            if (unit.state.active_renderer == RenderRep::Model3D) {
                const int meshes = glbs[unit.asset]->draw(unit.state, view, model, light);
                stats.calls += meshes;
                draws += meshes > 0;
                stats.models += meshes > 0;
            } else if (const auto *atlas = resident.get(unit.asset)) {
                // EndMode3D が無効にした深度テストを戻し、輪郭合成へ遮蔽深度を渡す。
                prepareOpaquePass();
                atlas->draw(unit.state, view, sprite.value, light);
                ++stats.sprites;
                ++stats.calls;
                ++draws;
            }
            stats.missing += draws == 0;
            stats.duplicates += draws > 1;
        }
        EndTextureMode();

        BeginTextureMode(scene.texture);
        prepareOpaquePass();
        BeginShaderMode(outline.value);
        sampler(outline.value, "sceneDepth", actor.value.depth);
        set(outline.value, "drawInk", 1);
        DrawTexture(actor.value.texture, 0, 0, WHITE);
        EndShaderMode();
        BeginMode3D(view.camera);
        stats.calls += effect.draw(hero, age);
        EndMode3D();
        if (flash > 0) {
            glDisable(GL_DEPTH_TEST);
            glEnable(GL_BLEND);
            DrawRectangle(0, 0, width * scale, height * scale,
                          {238, 42, 70, static_cast<unsigned char>(25 * flash)});
            ++stats.calls;
        }
        EndTextureMode();
        stats.calls += stats.shadows + 1;
        if (fogOutput) {
            BeginTextureMode(fogOutput->texture);
            glDisable(GL_DEPTH_TEST);
            glDisable(GL_BLEND);
            BeginShaderMode(fogShader->value);
            sampler(fogShader->value, "fogDepth", scene.texture.depth);
            set(fogShader->value, "fogDensity", static_cast<float>(fogState.density));
            set(fogShader->value, "fogReferenceVisibility", static_cast<float>(fogState.settings.referenceVisibilityM));
            set(fogShader->value, "fogHeightMin", static_cast<float>(fogState.settings.heightMinM));
            set(fogShader->value, "fogHeightMax", static_cast<float>(fogState.settings.heightMaxM));
            set(fogShader->value, "fogBaseHeight", static_cast<float>(fogState.settings.baseHeightM));
            set(fogShader->value, "fogColor", Vector3{static_cast<float>(fogState.settings.color[0]),
                static_cast<float>(fogState.settings.color[1]), static_cast<float>(fogState.settings.color[2])});
            set(fogShader->value, "cameraPosition", view.camera.position);
            const Matrix inverseViewProjection = MatrixInvert(view.vp);
            SetShaderValueMatrix(fogShader->value, GetShaderLocation(fogShader->value, "inverseViewProjection"),
                                 inverseViewProjection);
            set(fogShader->value, "renderSize", Vector2{static_cast<float>(width * scale),
                                                         static_cast<float>(height * scale)});
            DrawTexturePro(scene.texture.texture, {0, 0, static_cast<float>(width * scale),
                -static_cast<float>(height * scale)}, {0, 0, static_cast<float>(width * scale),
                static_cast<float>(height * scale)}, {}, 0, WHITE);
            EndShaderMode();
            EndTextureMode();
            ++stats.calls;
        }
        if (upscale) {
            BeginTextureMode(upscale->texture);
            glDisable(GL_DEPTH_TEST);
            glDisable(GL_BLEND);
            const auto source = fogOutput ? fogOutput->texture.texture : scene.texture.texture;
            DrawTexturePro(source, {0, 0, static_cast<float>(width * scale),
                -static_cast<float>(height * scale)}, {0, 0, outputWidth, outputHeight}, {}, 0, WHITE);
            EndTextureMode();
            ++stats.calls;
        }
        return stats;
    }
};

FieldUnit fieldUnit(const AssetList &assets, size_t index, Position position, const std::string &id) {
    return {index, character(*assets[index], position, id), {}, 0, Fallback::None};
}

std::vector<FieldUnit> fieldRoster(const AssetList &assets, const FieldOptions &options) {
    std::vector<FieldUnit> units;
    if (!options.roster.empty()) {
        const auto data = readJson(options.roster);
        const auto &rows = data.field("units", Json::Array).array;
        require(!rows.empty() && rows.size() <= 100, "Expected 1–100 roster entries");
        for (const auto &row : rows) {
            const auto id = label(row, "asset_id");
            const auto found = std::find_if(assets.begin(), assets.end(), [&](auto asset) { return asset->id == id; });
            require(found != assets.end(), "Unknown asset id: " + id);
            const auto pos = vector(row, "world_pos");
            auto unit = fieldUnit(assets, static_cast<size_t>(found - assets.begin()), {pos.x, pos.y, pos.z},
                                  "unit_" + std::to_string(units.size()));
            if (row.find("equipment_variant")) unit.state.equipment_variant = label(row, "equipment_variant");
            if (row.find("atlas_loading") && row.field("atlas_loading", Json::Bool).boolean)
                unit.readyFrame = 60;
            if (row.find("facing_yaw_deg")) unit.state.facing_yaw_deg = row.field("facing_yaw_deg", Json::Number).asFloat();
            units.push_back(std::move(unit));
        }
        return units;
    }
    for (int i = 0; i < options.units; ++i) {
        Position pos{14, 0, 15};
        if (i > 0) {
            const int columns = options.units > 10 ? 11 : 5;
            const float along = static_cast<float>((i - 1) % columns - columns / 2) * 1.12f;
            const float across = static_cast<float>((i - 1) / columns - (options.units > 10 ? 4 : 0)) * 1.12f;
            pos = {14 + along + across, 0, 15 - along + across};
            if (pos == Position{14, 0, 15}) pos[2] += .74f;
        }
        auto unit = fieldUnit(assets, static_cast<size_t>(i % 3), pos, "unit_" + std::to_string(i));
        unit.state.facing_yaw_deg = 45;
        units.push_back(std::move(unit));
    }
    return units;
}

struct FieldTimeline {
    EventDispatcher dispatcher;
    double impact = -1;

    void advance(std::vector<FieldUnit> &units, const AssetList &assets, int phase) {
        for (size_t i = 0; i < units.size(); ++i) {
            auto &unit = units[i];
            auto &state = unit.state;
            const auto &asset = *assets[unit.asset];
            if (state.clip_name.empty()) {
                dispatcher.play(state, asset.clip(i > 0 && asset.clips.count("Walk") ? "Walk" : "Idle"));
            }
            if (i == 0 && phase == 0) {
                impact = -1;
                if (asset.clips.count("Walk")) dispatcher.play(state, asset.clip("Walk"));
            }
            if (i == 0 && phase == windup && state.asset_id == "swordswoman")
                dispatcher.play(state, asset.clip("FlameSlash"));
            if (i == 0 && phase == switchToSprite + 3) dispatcher.play(state, asset.clip("Idle"));
            const auto previous = state.event_history.size();
            dispatcher.advance(state, asset.clip(state.clip_name), tick);
            if (i == 0)
                for (size_t j = previous; j < state.event_history.size(); ++j)
                    if (state.event_history[j].event_name == "impact")
                        impact = state.event_history[j].continuous_time_sec;
        }
    }

    double age(const CharacterState &hero) const {
        return impact < 0 ? -1 : std::max(0.0, hero.continuous_time_sec - impact);
    }
};

template<class T> T fieldGl(const char *name) {
    using Resolve = PROC (WINAPI *)(LPCSTR);
    const auto entry = GetProcAddress(GetModuleHandleW(L"opengl32.dll"), "wglGetProcAddress");
    require(entry != nullptr, "wglGetProcAddress is unavailable");
    Resolve resolve;
    static_assert(sizeof(resolve) == sizeof(entry));
    std::memcpy(&resolve, &entry, sizeof(resolve));
    const auto proc = resolve(name);
    require(proc && proc != reinterpret_cast<PROC>(-1) &&
            reinterpret_cast<intptr_t>(proc) > 3, std::string("OpenGL entry point missing: ") + name);
    T result;
    static_assert(sizeof(result) == sizeof(proc));
    std::memcpy(&result, &proc, sizeof(result));
    return result;
}

struct FieldTimer {
    static constexpr GLenum elapsed = 0x88BF, result = 0x8866;
    void (APIENTRY *del)(GLsizei, const GLuint *) = fieldGl<decltype(del)>("glDeleteQueries");
    void (APIENTRY *begin)(GLenum, GLuint) = fieldGl<decltype(begin)>("glBeginQuery");
    void (APIENTRY *end)(GLenum) = fieldGl<decltype(end)>("glEndQuery");
    void (APIENTRY *read)(GLuint, GLenum, unsigned long long *) =
        fieldGl<decltype(read)>("glGetQueryObjectui64v");
    GLuint id = 0;
    FieldTimer() {
        fieldGl<void (APIENTRY *)(GLsizei, GLuint *)>("glGenQueries")(1, &id);
        require(id != 0, "Cannot create GPU time query");
    }
    ~FieldTimer() { del(1, &id); }
};

void benchField(FieldRenderer &renderer, const AssetList &assets, const FieldOptions &opt,
                std::vector<FieldUnit> &units) {
    const auto setSwap = fieldGl<BOOL (WINAPI *)(int)>("wglSwapIntervalEXT");
    const auto getSwap = fieldGl<int (WINAPI *)()>("wglGetSwapIntervalEXT");
    require(setSwap(0) && getSwap() == 0, "Could not disable VSync");
    const FieldTimer timer;
    FieldTimeline timeline;
    std::ofstream out(opt.bench, std::ios::binary);
    require(bool(out), "Cannot create benchmark JSON");
    out << std::setprecision(12) << std::boolalpha
        << "{\"gpu_vendor\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_VENDOR)))
        << ",\"gpu_renderer\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_RENDERER)))
        << ",\"gl_version\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_VERSION)))
        << ",\"vsync\":" << getSwap() << ",\"units\":" << units.size()
        << ",\"warmup\":" << opt.warmup << ",\"frames\":" << opt.frames
        << ",\"resolution\":[1280,720],\"render_size\":[" << renderer.renderScale() * width << ','
        << renderer.renderScale() * height << "],\"samples\":[";
    glFinish();
    for (int frame = 0; frame < opt.warmup + opt.frames; ++frame) {
        const int phase = frame % (demoEnd + 1);
        const bool cutIn = phase >= switchToModel && phase < switchToSprite;
        CameraState camera;
        if (cutIn)
            camera.zoom += .12f * smooth(static_cast<float>(phase - switchToModel) / 22) *
                                  smooth(static_cast<float>(switchToSprite - phase) / 22);
        const float flash = cutIn ? std::max(0.0f, 1.0f - static_cast<float>(phase - switchToModel) / 3) : 0;
        const auto previous = units.front().state.active_renderer;
        const auto start = GetTime();
        renderer.resolve(units, opt, camera, frame, cutIn);
        timeline.advance(units, assets, phase);
        timer.begin(FieldTimer::elapsed, timer.id);
        const auto draws = renderer.draw(units, camera, timeline.age(units.front().state), flash);
        timer.end(FieldTimer::elapsed);
        const auto submitted = GetTime();
        glFinish();
        const auto complete = GetTime();
        unsigned long long gpu = 0;
        timer.read(timer.id, FieldTimer::result, &gpu);
        if (frame >= opt.warmup) {
            if (frame > opt.warmup) out << ',';
            out << "{\"frame\":" << frame << ",\"ms\":" << (complete - start) * 1000
                << ",\"submit_ms\":" << (submitted - start) * 1000 << ",\"gpu_ms\":"
                << static_cast<double>(gpu) / 1e6 << ",\"switch\":"
                << (previous != units.front().state.active_renderer) << ",\"hero_renderer\":"
                << quoted(representationName(units.front().state.active_renderer))
                << ",\"hero_fallback_reason\":" << quoted(fallbackName(units.front().fallback))
                << ",\"sprite_units\":" << draws.sprites << ",\"model_units\":" << draws.models
                << ",\"shadow_draws\":" << draws.shadows << ",\"draw_calls\":" << draws.calls
                << ",\"missing_units\":" << draws.missing << ",\"duplicate_draws\":" << draws.duplicates << '}';
        }
        if (frame == 128 && !opt.screenshot.empty()) {
            capture(renderer.output(), opt.screenshot);
            if (opt.mode == FieldMode::LowRes)
                capture(renderer.mask(), opt.screenshot.parent_path() / "3d_lowres_actor_mask.png");
        }
    }
    const auto &heroLod = units.front().lod;
    out << "],\"hero_lod_switches\":" << heroLod.lod_switches
        << ",\"hero_direction_switches\":" << heroLod.direction_switches
        << ",\"atlas_uploads\":" << renderer.resident.uploads
        << ",\"atlas_evictions\":" << renderer.resident.evictions
        << ",\"atlas_mib\":" << static_cast<double>(renderer.resident.bytes()) / mib
        << ",\"vram_mib\":" << renderer.vramBytes() / mib << '}';
    require(bool(out), "Cannot write benchmark JSON");
}

struct ScenarioResult {
    int missing = 0, duplicates = 0, lostEvents = 0, duplicateEvents = 0, events = 0;
    FieldDraws last;
    void observe(FieldDraws draws) {
        last = draws;
        missing += draws.missing;
        duplicates += draws.duplicates;
    }
    void compare(const CharacterState &state, const CharacterState &baseline) {
        std::map<std::pair<std::string, std::uint64_t>, int> actual;
        for (const auto &event : state.event_history)
            duplicateEvents += actual[{event.event_name, event.cycle_index}]++ > 0;
        for (const auto &event : baseline.event_history)
            lostEvents += actual.count({event.event_name, event.cycle_index}) == 0;
        require(sameHistory(state.event_history, baseline.event_history, false) && timeline(state) == timeline(baseline),
                "LOD/fallback mutated the event timeline");
        events += static_cast<int>(state.event_history.size());
    }
    void write(std::ostream &out) const {
        out << ",\"missing_units\":" << missing << ",\"duplicate_draws\":" << duplicates
            << ",\"missing_events\":" << lostEvents << ",\"duplicate_events\":" << duplicateEvents
            << ",\"events\":" << events << ",\"models\":" << last.models << ",\"sprites\":" << last.sprites;
    }
};

void verifyField(const AssetList &assets, const FieldOptions &options) {
    fs::create_directories(options.verify);
    std::ofstream out(options.verify / "scenarios.json", std::ios::binary);
    require(bool(out), "Cannot create scenario JSON");
    out << std::setprecision(12) << "{\"fallback\":{";
    auto opt = options;
    const auto frameAt = [](float fovy) { return CameraState{45, 30, height / (ppm * fovy)}; };
    const auto farCamera = frameAt(opt.policy.exit_3d_fovy + .75f);
    const auto nearCamera = frameAt(opt.policy.enter_3d_fovy * .9f);
    const EventDispatcher dispatcher;
    using Units = std::vector<FieldUnit>;
    const auto trio = [&]() {
        return Units{fieldUnit(assets, 0, {14, 0, 15}, "hero"),
                     fieldUnit(assets, 1, {12, 0, 15}, "ally"),
                     fieldUnit(assets, 2, {15, 0, 17}, "enemy")};
    };
    const auto renderSample = [&](FieldRenderer &renderer, Units &units, CameraState camera, int frame,
                                  ScenarioResult &results, const fs::path &png) {
        renderer.resolve(units, opt, camera, frame, false);
        for (auto &unit : units)
            if (unit.state.clip_name.empty()) dispatcher.play(unit.state, assets[unit.asset]->clip("Idle"));
        results.observe(renderer.draw(units, camera, .18, 0));
        if (!png.empty()) capture(renderer.output(), options.verify / png);
    };
    const auto reasons = [&](const Units &units) {
        out << "[";
        for (size_t i = 0; i < units.size(); ++i)
            out << (i ? "," : "") << quoted(fallbackName(units[i].fallback));
        out << "]";
    };
    const auto checkEvents = [&](Units &units, ScenarioResult &results) {
        for (auto &unit : units) {
            const auto &asset = *assets[unit.asset];
            const auto &clip = asset.clip(asset.clips.count("Walk") ? "Walk" : "Hop");
            auto baseline = unit.state;
            baseline.active_renderer = RenderRep::Model3D;
            dispatcher.play(unit.state, clip);
            dispatcher.play(baseline, clip);
            for (int frame = 0; frame < 84; ++frame) {
                dispatcher.advance(unit.state, clip, tick);
                dispatcher.advance(baseline, clip, tick);
            }
            results.compare(unit.state, baseline);
        }
    };
    {
        opt.budget = 512 * static_cast<std::uint64_t>(mib);
        FieldRenderer renderer(assets, opt);
        auto units = trio();
        units[0].state.equipment_variant = "crimson_alt";
        units[1] = fieldUnit(assets, 3, {12, 0, 15}, "knight");
        ScenarioResult result;
        renderSample(renderer, units, farCamera, 0, result, "unknown_variant.png");
        out << "\"variant\":{\"reasons\":";
        reasons(units);
        checkEvents(units, result);
        result.write(out);

        units = {trio().front()};
        units.front().readyFrame = 30;
        auto &hero = units.front().state;
        const auto &clip = assets[0]->clip("Walk");
        auto baseline = hero;
        dispatcher.play(hero, clip);
        dispatcher.play(baseline, clip);
        result = {};
        out << "},\"loading\":{\"reasons\":[";
        std::array<const char *, 2> representations{};
        for (int frame = 0; frame < 80; ++frame) {
            renderSample(renderer, units, farCamera, frame, result, {});
            if (frame == 0 || frame == 30) {
                const size_t snapshot = frame == 0 ? 0 : 1;
                out << (snapshot ? "," : "") << quoted(fallbackName(units.front().fallback));
                representations[snapshot] = representationName(hero.active_renderer);
            }
            dispatcher.advance(hero, clip, tick);
            dispatcher.advance(baseline, clip, tick);
        }
        result.compare(hero, baseline);
        out << "],\"representations\":[" << quoted(representations[0]) << ',' << quoted(representations[1]) << ']';
        result.write(out);
        out << '}';
    }
    opt.budget = options.budget;
    FieldRenderer renderer(assets, opt);
    auto units = trio();
    ScenarioResult result;
    renderSample(renderer, units, farCamera, 0, result, "budget_120_mib.png");
    out << ",\"budget\":{\"reasons\":";
    reasons(units);
    out << ",\"atlas_mib\":" << static_cast<double>(renderer.resident.bytes()) / mib;
    checkEvents(units, result);
    result.write(out);

    result = {};
    units = {trio()[1]};
    renderSample(renderer, units, farCamera, 1, result, {});
    units = {trio().front()};
    renderSample(renderer, units, farCamera, 2, result, {});
    checkEvents(units, result);
    out << "},\"lru\":{\"evictions\":" << renderer.resident.evictions;
    result.write(out);

    result = {};
    auto &hero = units.front();
    hero.state.facing_yaw_deg = 45;
    hero.state.sprite_direction = -1;
    hero.lod = {};
    renderSample(renderer, units, farCamera, 3, result, "lod_far.png");
    const int firstDir = hero.state.sprite_direction;
    const auto initial = hero.state.active_renderer;
    const float mid = (opt.policy.enter_3d_fovy + opt.policy.exit_3d_fovy) / 2;
    const float jitter = (opt.policy.exit_3d_fovy - opt.policy.enter_3d_fovy) / 4;
    const float headingJitter = opt.policy.direction_hysteresis_deg / 2;
    for (int frame = 0; frame < 120; ++frame) {
        const float sign = frame % 2 ? 1.0f : -1.0f;
        hero.state.facing_yaw_deg = 45 - (22.5f + sign * headingJitter);
        renderer.resolve(units, opt, frameAt(mid + sign * jitter), frame + 4, false);
    }
    const auto jitterLod = hero.lod.lod_switches;
    const auto jitterDir = hero.lod.direction_switches;
    hero.state.facing_yaw_deg = 0;
    renderSample(renderer, units, nearCamera, 124, result, "lod_near.png");
    const auto close = hero.state.active_renderer;
    const int secondDir = hero.state.sprite_direction;
    const auto nearLodSwitches = hero.lod.lod_switches;
    const auto nearDirSwitches = hero.lod.direction_switches;
    // 反対側の境界でも既に選んだ方向・LOD を保持する。
    for (int frame = 0; frame < 120; ++frame) {
        const float sign = frame % 2 ? -1.0f : 1.0f;
        hero.state.facing_yaw_deg = 45 - (22.5f + sign * headingJitter);
        renderer.resolve(units, opt, frameAt(mid + sign * jitter), frame + 125, false);
    }
    const auto jitterLodTotal = jitterLod + hero.lod.lod_switches - nearLodSwitches;
    const auto jitterDirTotal = jitterDir + hero.lod.direction_switches - nearDirSwitches;
    hero.state.facing_yaw_deg = 45;
    renderSample(renderer, units, farCamera, 245, result, {});
    out << "}},\"lod\":{\"jitter_frames\":240,\"jitter_lod_switches\":" << jitterLodTotal
        << ",\"jitter_direction_switches\":" << jitterDirTotal
        << ",\"first_jitter_lod_switches\":" << jitterLod
        << ",\"first_jitter_direction_switches\":" << jitterDir
        << ",\"lod_switches\":" << hero.lod.lod_switches
        << ",\"direction_switches\":" << hero.lod.direction_switches
        << ",\"directions\":[" << firstDir << ',' << secondDir << ',' << hero.state.sprite_direction
        << "],\"representations\":[" << quoted(representationName(initial)) << ','
        << quoted(representationName(close)) << ',' << quoted(representationName(hero.state.active_renderer))
        << ']';
    result.write(out);
    out << "}}";
    require(bool(out), "Cannot write scenario JSON");
}

int runField(int argc, wchar_t **argv) {
    require(argc >= 3, "--hybrid-mode requires 3d_only, 2d_only, hybrid or 3d_lowres");
    FieldOptions opt;
    const std::wstring_view mode = argv[2];
    if (mode == L"3d_only") opt.mode = FieldMode::Models;
    else if (mode == L"2d_only") opt.mode = FieldMode::Sprites;
    else if (mode == L"hybrid") opt.mode = FieldMode::Hybrid;
    else if (mode == L"3d_lowres") opt.mode = FieldMode::LowRes;
    else throw std::invalid_argument("Unknown --hybrid-mode");
    for (int i = 3; i < argc; i += 2) {
        require(i + 1 < argc, "Missing field option value");
        const std::wstring_view key = argv[i];
        const std::wstring value = argv[i + 1];
        const auto number = [&]() {
            size_t end = 0;
            const double result = std::stod(value, &end);
            require(end == value.size() && std::isfinite(result) && result >= 0 && result <= 100000,
                    "Invalid numeric field option");
            return result;
        };
        const auto integer = [&]() {
            const auto result = number();
            require(std::floor(result) == result, "Expected integer field option");
            return static_cast<int>(result);
        };
        if (key == L"--benchmark") opt.bench = fs::absolute(value);
        else if (key == L"--verify-lod") opt.verify = fs::absolute(value);
        else if (key == L"--out") opt.screenshot = fs::absolute(value);
        else if (key == L"--roster") opt.roster = fs::absolute(value);
        else if (key == L"--env-preset") opt.envPreset = fs::absolute(value);
        else if (key == L"--envfx") { const auto enabled = integer(); require(enabled <= 1, "--envfx expects 0 or 1"); opt.envfx = enabled != 0; }
        else if (key == L"--envfx-time") opt.envfxTime = number();
        else if (key == L"--units") opt.units = integer();
        else if (key == L"--warmup") opt.warmup = integer();
        else if (key == L"--frames") opt.frames = integer();
        else if (key == L"--vram-budget-mib") opt.budget = static_cast<std::uint64_t>(number() * mib);
        else if (key == L"--lod-enter-3d-fovy") opt.policy.enter_3d_fovy = static_cast<float>(number());
        else if (key == L"--lod-exit-3d-fovy") opt.policy.exit_3d_fovy = static_cast<float>(number());
        else if (key == L"--direction-hysteresis-deg") opt.policy.direction_hysteresis_deg = static_cast<float>(number());
        else throw std::invalid_argument("Unknown field option");
    }
    opt.policy.validate();
    require(opt.units >= 1 && opt.units <= 100, "Expected 1–100 field units");
    require(opt.bench.empty() || opt.verify.empty(), "Use one of --benchmark or --verify-lod");
    require(opt.screenshot.empty() || (!opt.bench.empty() && opt.warmup + opt.frames > 128),
            "--out requires a benchmark reaching frame 128");
    const bool live = opt.bench.empty() && opt.verify.empty();
    findAssetRoot();
    const Manifest swordswoman("swordswoman"), spearman("spearman"), slime("slime");
    std::unique_ptr<Manifest> knight;
    AssetList assets{&swordswoman, &spearman, &slime};
    if (!opt.verify.empty() || !opt.roster.empty()) {
        knight = std::make_unique<Manifest>("knight96", "outputs/knight96/glb/knight96.glb");
        assets.push_back(knight.get());
    }
    const WindowContext window(live, true);
    if (!opt.verify.empty()) {
        require(opt.mode == FieldMode::Hybrid, "--verify-lod requires hybrid mode");
        verifyField(assets, opt);
        return 0;
    }

    FieldRenderer renderer(assets, opt);
    auto units = fieldRoster(assets, opt);
    if (!opt.bench.empty()) {
        require(opt.frames > 0, "Benchmark requires measured frames");
        benchField(renderer, assets, opt, units);
        return 0;
    }
    SetTargetFPS(tickRate);
    CameraState camera;
    FieldTimeline timeline;
    int frame = 0, phase = -1;
    while (!WindowShouldClose()) {
        camera.zoom = std::clamp(camera.zoom + GetMouseWheelMove() * .075f, .55f, 1.7f);
        auto &hero = units.front().state;
        hero.facing_yaw_deg += (static_cast<float>(IsKeyDown(KEY_RIGHT)) - static_cast<float>(IsKeyDown(KEY_LEFT))) * 2;
        if (IsKeyPressed(KEY_X) && phase < 0 && hero.asset_id == "swordswoman") phase = 0;
        const bool cutIn = phase >= switchToModel && phase < switchToSprite;
        renderer.resolve(units, opt, camera, frame++, cutIn);
        timeline.advance(units, assets, phase);
        const float flash = cutIn ? std::max(0.0f, 1.0f - static_cast<float>(phase - switchToModel) / 3) : 0;
        const auto draws = renderer.draw(units, camera, timeline.age(hero), flash);
        if (phase >= 0 && ++phase > demoEnd) phase = -1;
        BeginDrawing();
        glDisable(GL_DEPTH_TEST);
        ClearBackground(BLACK);
        const float zoom = std::min(static_cast<float>(GetScreenWidth()) / outputWidth,
                                    static_cast<float>(GetScreenHeight()) / outputHeight);
        const float scale = zoom >= 1 ? std::floor(zoom) : zoom;
        const float w = outputWidth * scale, h = outputHeight * scale;
        DrawTexturePro(renderer.output(), {0, 0, outputWidth, -outputHeight},
                       {(static_cast<float>(GetScreenWidth()) - w) / 2,
                        (static_cast<float>(GetScreenHeight()) - h) / 2, w, h}, {}, 0, WHITE);
        DrawRectangle(12, 12, 625, 33, {18, 10, 22, 255});
        DrawText(TextFormat("Wheel: zoom   Arrows: heading   X: cut-in   |   2D %d   3D %d   (%s)",
                            draws.sprites, draws.models, fallbackName(units.front().fallback)), 20, 20, 16, RAYWHITE);
        EndDrawing();
    }
    return 0;
}
