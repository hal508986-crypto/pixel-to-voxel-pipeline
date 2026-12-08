// P4 Part 2（P4-S04 / P4-S05）の描画パイプライン。
// hd2d_scene_viewer.cpp の namespace hd2d 内から取り込む断片で、既存の Program・Atlas・
// SunTarget などをそのまま使う。--resolution-mode を指定した時だけ動き、従来の 1 枚撮影は変えない。
//
// 処理順: 太陽深度 → 不透明地形(instanced) → 深度付きスプライト(atlas 単位の instanced) または 3D GLB
//        → 半透明（接地影・VFX、depth test ON / write OFF）→ DoF → 整数倍最近傍拡大 → 最終解像度 UI

constexpr int finalWidth = 1280, finalHeight = 720;
constexpr GLenum timeElapsedQuery = 0x88BF, queryResultValue = 0x8866;
constexpr int instanceMatrixLocation = 10;  // raylib の既定属性(0〜8)と重ならない位置
constexpr double atlasFps = 12.0;

template<class T> T optionalGlFunction(const char *name) {
    using Resolve = PROC (WINAPI *)(LPCSTR);
    const auto entry = GetProcAddress(GetModuleHandleW(L"opengl32.dll"), "wglGetProcAddress");
    if (!entry) return nullptr;
    Resolve resolve;
    std::memcpy(&resolve, &entry, sizeof(resolve));
    const auto address = resolve(name);
    T result = nullptr;
    if (address) std::memcpy(&result, &address, sizeof(result));
    return result;
}

struct GLExt {
    using GenQueries = void (APIENTRY *)(GLsizei, GLuint *);
    using DeleteQueries = void (APIENTRY *)(GLsizei, const GLuint *);
    using BeginQuery = void (APIENTRY *)(GLenum, GLuint);
    using EndQuery = void (APIENTRY *)(GLenum);
    using QueryU64 = void (APIENTRY *)(GLuint, GLenum, unsigned long long *);
    GenQueries genQueries = glFunction<GenQueries>("glGenQueries");
    DeleteQueries deleteQueries = glFunction<DeleteQueries>("glDeleteQueries");
    BeginQuery beginQuery = glFunction<BeginQuery>("glBeginQuery");
    EndQuery endQuery = glFunction<EndQuery>("glEndQuery");
    QueryU64 queryU64 = glFunction<QueryU64>("glGetQueryObjectui64v");
};

// VSync を明示的に設定し、ドライバが返す実際の値を記録する。
struct SwapControl {
    int requested = 0, reported = -1;
    bool available = false;
};

SwapControl setSwapInterval(int interval) {
    using Set = BOOL (WINAPI *)(int);
    using Get = int (WINAPI *)();
    SwapControl result;
    result.requested = interval;
    const auto set = optionalGlFunction<Set>("wglSwapIntervalEXT");
    const auto get = optionalGlFunction<Get>("wglGetSwapIntervalEXT");
    if (set) { result.available = set(interval) != FALSE; }
    if (get) result.reported = get();
    return result;
}

// 色とサンプル可能な深度テクスチャを持つ FBO（LoadRenderTexture の深度はサンプルできない）。
struct ColorDepthTarget {
    unsigned int fbo = 0, color = 0, depth = 0;
    int width = 0, height = 0;

    static void nearestClamp(const GL &gl, unsigned int id) {
        gl.texture(0, id);
        glBindTexture(GL_TEXTURE_2D, id);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, 0x812F);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, 0x812F);
        glBindTexture(GL_TEXTURE_2D, 0);
    }

    ColorDepthTarget(const GL &gl, int w, int h, bool withDepth) : width(w), height(h) {
        const PassState saved(gl);
        fbo = rlLoadFramebuffer();
        color = rlLoadTexture(nullptr, w, h, RL_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, 1);
        nearestClamp(gl, color);
        rlFramebufferAttach(fbo, color, RL_ATTACHMENT_COLOR_CHANNEL0, RL_ATTACHMENT_TEXTURE2D, 0);
        if (withDepth) {
            depth = rlLoadTextureDepth(w, h, false);
            nearestClamp(gl, depth);
            rlFramebufferAttach(fbo, depth, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0);
        }
        if (!rlFramebufferComplete(fbo)) {
            rlUnloadTexture(color);
            rlUnloadFramebuffer(fbo);
            throw std::runtime_error("Incomplete P4 framebuffer");
        }
    }
    ~ColorDepthTarget() {
        rlUnloadTexture(color);
        rlUnloadFramebuffer(fbo);  // 深度テクスチャは raylib が一緒に解放する
    }
    ColorDepthTarget(const ColorDepthTarget &) = delete;
    ColorDepthTarget &operator=(const ColorDepthTarget &) = delete;

    RenderTexture view() const {
        RenderTexture result{};
        result.id = fbo;
        result.texture = {color, width, height, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8};
        result.depth = {depth, width, height, 1, 0};
        return result;
    }
    double bytes() const { return double(width) * height * (depth ? 8.0 : 4.0); }
};

double meshBytes(const Mesh &mesh) {
    const double v = mesh.vertexCount;
    double perVertex = 12;
    if (mesh.texcoords) perVertex += 8;
    if (mesh.normals) perVertex += 12;
    if (mesh.colors) perVertex += 4;
    if (mesh.tangents) perVertex += 16;
    if (mesh.boneIds) perVertex += 4;
    if (mesh.boneWeights) perVertex += 16;
    return v * perVertex + (mesh.indices ? double(mesh.triangleCount) * 3 * sizeof(unsigned short) : 0);
}

double modelBytes(const Model &model, std::unordered_set<unsigned int> &textures) {
    double total = 0;
    for (int i = 0; i < model.meshCount; ++i) total += meshBytes(model.meshes[i]);
    for (int i = 0; i < model.materialCount; ++i) {
        const auto texture = model.materials[i].maps[MATERIAL_MAP_ALBEDO].texture;
        if (texture.id && textures.insert(texture.id).second)
            total += GetPixelDataSize(texture.width, texture.height, texture.format);
    }
    return total;
}

constexpr double mebibyte = 1024.0 * 1024.0;

// ---------------------------------------------------------------------------
// アトラス（1 キャラ分）: クリップ表・ページ単位の外側マスク・ポーズ用 GLB
// ---------------------------------------------------------------------------

struct Cell {
    std::array<int, 4> rect{};
    int page = 0;
    double time = 0;
};

struct ClipTable {
    std::string name;
    double duration = 0;
    std::array<std::vector<Cell>, 8> directions;
};

struct Rig {
    Asset asset;
    Animations animations;
    std::vector<ClipInfo> info;
    Matrix base;

    explicit Rig(const fs::path &glb) : asset(glb), animations(glb) {
        asset.prepare();
        asset.validateSkin();
        info = clipInfo(SourceGlb(glb));
        validateClips(asset, animations, info);
        base = asset.model.transform;
        for (int i = 0; i < asset.model.meshCount; ++i) {
            const auto &mesh = asset.model.meshes[i];
            if (!mesh.boneIds || !mesh.vaoId) continue;
            require(rlEnableVertexArray(mesh.vaoId), "Cannot bind skinned mesh VAO");
            rlEnableVertexBuffer(mesh.vboId[boneIdsVbo]);
            rlSetVertexAttribute(6, 4, RL_UNSIGNED_BYTE, false, 0, 0);
            rlEnableVertexAttribute(6);
            rlEnableVertexBuffer(mesh.vboId[boneWeightsVbo]);
            rlSetVertexAttribute(7, 4, RL_FLOAT, false, 0, 0);
            rlEnableVertexAttribute(7);
            rlDisableVertexBuffer();
            rlDisableVertexArray();
        }
    }
    int clip(const std::string &name) const {
        const int index = findClip(animations, name, [&](int i) { return info[i].name.c_str(); });
        require(index >= 0, "Clip missing in GLB: " + name);
        return index;
    }
};

struct Sheet {
    Atlas atlas;
    std::vector<ClipTable> clips;
    std::array<float, 8> origins{};
    std::map<int, Texture2D> outside;
    std::unique_ptr<Rig> rig;
    std::map<std::array<int, 3>, float> footCache;  // (clip, direction, frame) → 接地基準からの最下点

    Sheet(const fs::path &manifest, const fs::path &root) : atlas(manifest, root) {
        const auto &camera = atlas.manifest.field("camera", Json::Object).field("directions", Json::Array).array;
        require(camera.size() == 8, "Atlas must provide 8 camera directions");
        for (size_t d = 0; d < 8; ++d)
            origins[d] = -Vector3DotProduct(getVector(camera[d], "position"), getVector(camera[d], "forward"));
        for (const auto &entry : atlas.manifest.field("clips", Json::Array).array) {
            ClipTable table;
            table.name = entry.field("name", Json::String).string;
            table.duration = entry.field("duration_sec", Json::Number).number;
            const auto &directions = entry.field("directions", Json::Array).array;
            require(directions.size() == 8 && table.duration > 0, "Atlas clip must have 8 directions");
            for (size_t d = 0; d < 8; ++d) {
                require(directions[d].field("dir_index", Json::Number).asInt() == int(d), "Direction order mismatch");
                for (const auto &frame : directions[d].field("frames", Json::Array).array) {
                    Cell cell;
                    cell.time = frame.field("timestamp_sec", Json::Number).number;
                    cell.page = frame.field("page", Json::Number).asInt();
                    const auto &rect = frame.field("rect", Json::Array).array;
                    require(rect.size() == 4, "Invalid atlas rectangle");
                    for (size_t i = 0; i < 4; ++i) cell.rect[i] = rect[i].asInt();
                    require(cell.rect[2] == atlas.width && cell.rect[3] == atlas.height, "Atlas rectangle and canvas disagree");
                    table.directions[d].push_back(cell);
                }
                require(!table.directions[d].empty(), "Atlas direction without frames");
            }
            clips.push_back(std::move(table));
        }
    }
    ~Sheet() { for (const auto &entry : outside) UnloadTexture(entry.second); }
    Sheet(const Sheet &) = delete;
    Sheet &operator=(const Sheet &) = delete;

    int clipIndex(const std::string &name) const {
        for (size_t i = 0; i < clips.size(); ++i) if (clips[i].name == name) return int(i);
        throw std::runtime_error("Clip missing in atlas: " + name);
    }

    const Page &page(int index) {
        for (const auto &clip : clips) for (const auto &cells : clip.directions) for (const auto &cell : cells) {
            if (cell.page != index) continue;
            Frame frame;
            frame.page = index;
            frame.rect = cell.rect;
            return atlas.page(frame);
        }
        throw std::runtime_error("Atlas page has no cells");
    }

    // 全セルの外側透明領域をページ座標の 1 枚の R8 マスクにまとめる（バッチ描画の前提）。
    Texture2D outsideMask(int index) {
        const auto found = outside.find(index);
        if (found != outside.end()) return found->second;
        const auto &source = page(index);
        const int w = source.textures[0].width, h = source.textures[0].height;
        std::vector<unsigned char> mask(size_t(w) * h, 0);
        std::set<std::array<int, 4>> rects;
        for (const auto &clip : clips) for (const auto &cells : clip.directions)
            for (const auto &cell : cells) if (cell.page == index) rects.insert(cell.rect);
        std::vector<std::array<int, 2>> queue;
        for (const auto &rect : rects) {
            const auto [rx, ry, rw, rh] = rect;
            queue.clear();
            const auto visit = [&](int x, int y) {
                if (x < 0 || y < 0 || x >= rw || y >= rh) return;
                const size_t i = size_t(ry + y) * w + rx + x;
                if (mask[i] || source.colorPixels[i].a) return;
                mask[i] = 255;
                queue.push_back({x, y});
            };
            for (int x = 0; x < rw; ++x) { visit(x, 0); visit(x, rh - 1); }
            for (int y = 0; y < rh; ++y) { visit(0, y); visit(rw - 1, y); }
            for (size_t i = 0; i < queue.size(); ++i) {
                const auto [x, y] = queue[i];
                visit(x - 1, y); visit(x + 1, y); visit(x, y - 1); visit(x, y + 1);
            }
        }
        auto texture = LoadTextureFromImage({mask.data(), w, h, 1, PIXELFORMAT_UNCOMPRESSED_GRAYSCALE});
        configureTexture(texture);
        return outside.emplace(index, texture).first->second;
    }

    Rig &ensureRig() {
        if (!rig) rig = std::make_unique<Rig>(atlas.glb);
        return *rig;
    }

    // ベイク時と同じ方向別オーバーライドを適用してポーズを取る。戻り値は root yaw の補正（度）。
    float pose(int clip, int direction, double time) {
        auto &r = ensureRig();
        const auto &name = clips[size_t(clip)].name;
        const int index = r.clip(name);
        const auto &animation = r.animations.data[index];
        const auto found = atlas.edits.overrides.find({name, float(direction * 45)});
        BoneOffsets bones;
        float editYaw = 0, strength = 0;
        if (found != atlas.edits.overrides.end()) {
            const auto &edit = found->second;
            strength = edit.strength(time);
            editYaw = edit.rootYaw * strength;
            for (const auto &[boneName, angles] : edit.namedBones) {
                int bone = 0;
                while (bone < animation.boneCount && boneName != animation.bones[bone].name) ++bone;
                require(bone < animation.boneCount, "Unknown bone in direction override: " + boneName);
                bones.emplace_back(bone, angles);
            }
        }
        sampleTime(r.asset, animation, index, r.info[size_t(index)], std::min(time, r.info[size_t(index)].duration),
                   strength > 0 ? &bones : nullptr, strength);
        return editYaw;
    }

    float footOffset(int clip, int direction, int frame, double time) {
        const std::array<int, 3> key{clip, direction, frame};
        const auto found = footCache.find(key);
        if (found != footCache.end()) return found->second;
        auto &r = ensureRig();
        pose(clip, direction, time);
        const auto saved = r.asset.model.transform;
        r.asset.model.transform = r.base;
        Pose posed;
        posed.index = r.clip(clips[size_t(clip)].name);
        float low = std::numeric_limits<float>::max();
        for (const auto point : posedVertices(r.asset.model, posed)) low = std::min(low, point.y);
        r.asset.model.transform = saved;
        return footCache.emplace(key, low).first->second;
    }

    double atlasBytes() const {
        double total = 0;
        for (const auto &[index, pageData] : atlas.pages)
            for (const auto texture : pageData.textures)
                if (texture.id) total += GetPixelDataSize(texture.width, texture.height, texture.format);
        for (const auto &[index, texture] : outside) total += double(texture.width) * texture.height;
        return total;
    }
};

// ---------------------------------------------------------------------------
// シーン（P4 用）: 地形インスタンス群・キャラクター・点光源・VFX
// ---------------------------------------------------------------------------

struct Body {
    Sheet *sheet = nullptr;
    Vector3 base{}, velocity{};
    float yaw = 0, ground = 0, radius = 0.38f;
    int id = 0, clip = 0, direction = 0;
    double phase = 0, fixedTime = 0;
    bool animate = false;
    // フレームごとの状態
    Cell cell;
    int frame = 0;
    Vector3 anchor{}, spriteAnchor{};
    float footY = 0, editYaw = 0;
    Matrix world = MatrixIdentity();
    std::vector<std::vector<Matrix>> bones;
};

struct TerrainGroup {
    std::unique_ptr<Asset> asset;
    std::vector<Matrix> worlds;
    unsigned int vbo = 0;
};

struct LightSpec {
    Vector3 position{}, color{};
    float radius = 2, power = 0.5f, phase = 0;
    bool flicker = false;
};

struct RingSpec {
    Vector3 center{};
    float radius = 1, phase = 0;
    Vector4 color{};
    bool animate = false;
};

struct Stage {
    float ppm, yaw, elevation;
    Vector3 focus, sun, sunColor{1, 1, 1}, clear{0.079f, 0.092f, 0.137f};
    float focusDistance = 20, focusBand = 1.25f, cocPerMeter = 2.0f, maxCoc = 4.0f;  // CoC は論理画素
    std::vector<TerrainGroup> terrain;
    std::map<fs::path, std::unique_ptr<Sheet>> sheets;
    std::vector<Body> bodies;
    std::vector<LightSpec> lights;
    std::vector<RingSpec> rings;
    size_t instanceCount = 0;

    Stage(const Json &spec, const fs::path &dir) :
        ppm(getFloat(spec, "pixels_per_meter", 41.625f)), yaw(getFloat(spec, "camera_yaw", 0)),
        elevation(getFloat(spec, "camera_elevation", 30)), focus(getVector(spec, "target")),
        sun(Vector3Normalize(spec.find("sun") ? getVector(spec, "sun") : keyLight)) {
        require(ppm > 0 && std::abs(elevation) < 89 && Vector3LengthSqr(sun) > 0, "Invalid scene camera or light");
        yaw = 45.0f * std::round(yaw / 45.0f);
        if (spec.find("sun_color")) sunColor = getVector(spec, "sun_color");
        if (spec.find("clear_color")) clear = getVector(spec, "clear_color");
        focusDistance = getFloat(spec, "dof_focus_distance_m", focusDistance);
        focusBand = getFloat(spec, "dof_focus_band_m", focusBand);
        cocPerMeter = getFloat(spec, "dof_coc_px_per_m", cocPerMeter);
        maxCoc = getFloat(spec, "dof_max_coc_px", maxCoc);
        const auto *root = spec.find("asset_root");
        const auto base = root ? dir / fs::u8path(spec.field("asset_root", Json::String).string) : dir;
        std::map<fs::path, size_t> groups;
        for (const auto &entry : spec.field("instances", Json::Array).array) {
            const auto path = base / fs::u8path(entry.field("model", Json::String).string);
            auto [it, inserted] = groups.try_emplace(path, terrain.size());
            if (inserted) {
                TerrainGroup group;
                group.asset = std::make_unique<Asset>(path);
                group.asset->prepare();
                terrain.push_back(std::move(group));
            }
            auto &group = terrain[it->second];
            const auto p = getVector(entry, "pos");
            const float scale = getFloat(entry, "scale", 1);
            require(scale > 0, "Instance scale must be positive");
            Matrix world = MatrixMultiply(group.asset->model.transform, MatrixScale(scale, scale, scale));
            world = MatrixMultiply(world, MatrixRotateY(float(yawRadians(getFloat(entry, "rot_y", 0)))));
            world = MatrixMultiply(world, MatrixTranslate(p.x, p.y, p.z));
            group.worlds.push_back(world);
            ++instanceCount;
        }
        int nextId = 0;
        std::unordered_set<int> ids;
        for (const auto &entry : spec.field("actors", Json::Array).array) {
            const auto path = base / fs::u8path(entry.field("manifest", Json::String).string);
            auto [it, inserted] = sheets.try_emplace(path, nullptr);
            if (inserted) it->second = std::make_unique<Sheet>(path, base);
            Body body;
            body.sheet = it->second.get();
            require(std::abs(elevation - body.sheet->atlas.elevation) < 0.001f, "Camera elevation must match atlas");
            body.base = getVector(entry, "pos");
            body.yaw = getFloat(entry, "yaw", 0);
            body.ground = getFloat(entry, "ground_y", body.base.y);
            body.radius = getFloat(entry, "contact_radius", 0.38f);
            body.clip = body.sheet->clipIndex(entry.field("clip", Json::String).string);
            body.fixedTime = entry.find("time_sec") ? entry.field("time_sec", Json::Number).number : 0.0;
            body.phase = entry.find("phase") ? entry.field("phase", Json::Number).number : 0.0;
            body.animate = entry.find("animate") && entry.field("animate", Json::Bool).boolean;
            if (entry.find("velocity")) body.velocity = getVector(entry, "velocity");
            ++nextId;
            body.id = entry.find("id") ? entry.field("id", Json::Number).asInt() : nextId;
            require(body.id > 0 && body.id <= 0xffffff && ids.insert(body.id).second, "Invalid or duplicate actor id");
            // 正のキャラクター yaw は +Z から +X。焼いた視点の yaw から差し引く。
            const double relative = std::fmod(std::fmod(double(yaw) - body.yaw, 360.0) + 360.0, 360.0);
            body.direction = static_cast<int>(std::lround(relative / 45.0)) % 8;
            bodies.push_back(body);
        }
        if (spec.find("points")) for (const auto &entry : spec.field("points", Json::Array).array) {
            LightSpec light;
            light.position = getVector(entry, "pos");
            light.color = getVector(entry, "color");
            light.radius = getFloat(entry, "radius", 2);
            light.power = getFloat(entry, "power", 0.5f);
            light.phase = getFloat(entry, "phase", 0);
            light.flicker = entry.find("flicker") && entry.field("flicker", Json::Bool).boolean;
            require(lights.size() < 4 && light.radius > 0 && light.power >= 0, "Invalid point light (max 4)");
            lights.push_back(light);
        }
        if (spec.find("rings")) for (const auto &entry : spec.field("rings", Json::Array).array) {
            RingSpec ring;
            ring.center = getVector(entry, "pos");
            const auto c = getVector(entry, "color");
            ring.radius = getFloat(entry, "radius", 1);
            ring.color = {c.x, c.y, c.z, getFloat(entry, "alpha", 0.8f)};
            ring.phase = getFloat(entry, "phase", 0);
            ring.animate = entry.find("animate") && entry.field("animate", Json::Bool).boolean;
            require(ring.radius > 0 && ring.color.w >= 0 && ring.color.w <= 1, "Invalid VFX ring");
            rings.push_back(ring);
        }
    }
};

// ---------------------------------------------------------------------------
// GPU バッチ（スプライト・エフェクト）
// ---------------------------------------------------------------------------

struct InstanceBatch {
    unsigned int vao = 0, quad = 0, instances = 0;
    int capacity = 0;
    static constexpr int stride = 12 * sizeof(float);

    explicit InstanceBatch(int count) : capacity(std::max(1, count)) {
        // 2 枚の三角形で単位正方形を作る。角座標 (0..1) から各シェーダが板を張る。
        const float corners[12] = {0, 0, 1, 0, 1, 1, 0, 0, 1, 1, 0, 1};
        vao = rlLoadVertexArray();
        rlEnableVertexArray(vao);
        quad = rlLoadVertexBuffer(corners, sizeof(corners), false);
        rlSetVertexAttribute(0, 2, RL_FLOAT, false, 0, 0);
        rlEnableVertexAttribute(0);
        instances = rlLoadVertexBuffer(nullptr, capacity * stride, true);
        for (unsigned int location = 1; location <= 3; ++location) {
            rlSetVertexAttribute(location, 4, RL_FLOAT, false, stride, int((location - 1) * 4 * sizeof(float)));
            rlEnableVertexAttribute(location);
            rlSetVertexAttributeDivisor(location, 1);
        }
        rlDisableVertexArray();
        rlDisableVertexBuffer();
    }
    ~InstanceBatch() {
        rlUnloadVertexArray(vao);
        rlUnloadVertexBuffer(quad);
        rlUnloadVertexBuffer(instances);
    }
    InstanceBatch(const InstanceBatch &) = delete;
    InstanceBatch &operator=(const InstanceBatch &) = delete;

    void draw(const std::vector<std::array<float, 12>> &data) {
        require(int(data.size()) <= capacity, "Instance batch overflow");
        rlUpdateVertexBuffer(instances, data.data(), int(data.size() * stride), 0);
        rlEnableVertexArray(vao);
        rlDrawVertexArrayInstanced(0, 6, int(data.size()));
        rlDisableVertexArray();
    }
    double bytes() const { return 12.0 * sizeof(float) + double(capacity) * stride; }
};

struct DrawStats {
    int terrain = 0, character = 0, shadowMap = 0, contact = 0, vfx = 0, post = 0, ui = 0;
    int total() const { return terrain + character + shadowMap + contact + vfx + post + ui; }
};

// ---------------------------------------------------------------------------
// レンダラー
// ---------------------------------------------------------------------------

struct P4Renderer {
    const Settings &settings;
    Stage &stage;
    GL gl;
    GLExt ext;
    const bool lowres, sprites, contactShadows, proxyShadows;
    const int logicalWidth, logicalHeight, renderWidth, renderHeight, renderScale, upscale;
    const float renderPpm;
    ColorDepthTarget scene, post, output;
    SunTarget sunTarget;
    Program terrain, terrainShadow, skinned, skinnedShadow, spriteBatch, effectBatch, dof, upscaler;
    unsigned int emptyVao = 0;
    std::map<std::pair<Sheet *, int>, std::unique_ptr<InstanceBatch>> spriteBatches;
    InstanceBatch contactBatch, vfxBatch;
    CameraMatrices camera, sun;
    DrawStats calls;
    std::vector<Vector4> pointPositions, pointColors;
    std::vector<std::array<float, 12>> scratch;

    P4Renderer(Stage &s, const Settings &options) : settings(options), stage(s),
        lowres(options.resolution == "full_lowres"), sprites(options.render == "sprite"),
        contactShadows(options.shadow == "contact" || options.shadow == "both"),
        proxyShadows(options.shadow == "proxy" || options.shadow == "both"),
        logicalWidth(finalWidth / options.lowresScale), logicalHeight(finalHeight / options.lowresScale),
        renderWidth(lowres ? logicalWidth : finalWidth), renderHeight(lowres ? logicalHeight : finalHeight),
        renderScale(renderWidth / logicalWidth), upscale(finalWidth / renderWidth),
        renderPpm(s.ppm * float(renderWidth / logicalWidth)),
        scene(gl, renderWidth, renderHeight, true), post(gl, renderWidth, renderHeight, false),
        output(gl, finalWidth, finalHeight, false), sunTarget(gl),
        terrain(options.shaders, "hd2d_terrain_instanced.vs", "hd2d_terrain.fs"),
        terrainShadow(options.shaders, "hd2d_terrain_instanced.vs", "hd2d_shadow.fs"),
        skinned(options.shaders, "sprite_bake.vs", "hd2d_terrain.fs"),
        skinnedShadow(options.shaders, "sprite_bake.vs", "hd2d_shadow.fs"),
        spriteBatch(options.shaders, "hd2d_sprite_batch.vs", "hd2d_sprite_batch.fs"),
        effectBatch(options.shaders, "hd2d_effect_batch.vs", "hd2d_effect_batch.fs"),
        dof(options.shaders, "hd2d_fullscreen.vs", "hd2d_dof_post.fs"),
        upscaler(options.shaders, "hd2d_fullscreen.vs", "hd2d_upscale.fs"),
        contactBatch(int(s.bodies.size())), vfxBatch(int(s.rings.size())),
        camera(makeCamera({0, 0})), sun(makeSun()) {
        require(finalWidth % options.lowresScale == 0 && finalHeight % options.lowresScale == 0, "Invalid lowres scale");
        emptyVao = rlLoadVertexArray();
        prepare();
    }
    ~P4Renderer() {
        rlUnloadVertexArray(emptyVao);
        for (auto &group : stage.terrain) if (group.vbo) rlUnloadVertexBuffer(group.vbo);
    }

    CameraMatrices makeCamera(Vector2 offsetPx) const {
        const float a = float(yawRadians(stage.yaw)), e = float(yawRadians(stage.elevation));
        const Vector3 toward{std::sin(a) * std::cos(e), std::sin(e), std::cos(a) * std::cos(e)};
        const float hw = float(logicalWidth) / (2 * stage.ppm), hh = float(logicalHeight) / (2 * stage.ppm);
        const CameraMatrices basis(stage.focus, toward, 20, hw, hh, 60);
        Vector3 target = Vector3Add(stage.focus, Vector3Add(Vector3Scale(basis.right, offsetPx.x / stage.ppm),
                                                            Vector3Scale(basis.up, -offsetPx.y / stage.ppm)));
        if (settings.cameraSnap) {
            // 注視点を論理画素格子（1/ppm）へ吸着し、パン中も背景の画素位相を固定する。
            const float u = Vector3DotProduct(target, basis.right) * stage.ppm;
            const float v = Vector3DotProduct(target, basis.up) * stage.ppm;
            target = Vector3Add(target, Vector3Add(Vector3Scale(basis.right, (std::round(u) - u) / stage.ppm),
                                                   Vector3Scale(basis.up, (std::round(v) - v) / stage.ppm)));
        }
        return {target, toward, 20, hw, hh, 60};
    }

    CameraMatrices makeSun() const { return makeSun(stage.focus); }

    CameraMatrices makeSun(Vector3 at) const {
        const float span = std::max(5.0f, float(std::max(logicalWidth, logicalHeight)) / stage.ppm * 0.9f);
        return {at, stage.sun, 30, span, span, 70};
    }

    void prepare() {
        // 地形: モデルごとに静的インスタンス行列 VBO を作り、各メッシュの VAO へ属性 10〜13 として結ぶ。
        for (auto &group : stage.terrain) {
            std::vector<float16> packed;
            for (const auto &world : group.worlds) packed.push_back(MatrixToFloatV(world));
            group.vbo = rlLoadVertexBuffer(packed.data(), int(packed.size() * sizeof(float16)), false);
            for (int i = 0; i < group.asset->model.meshCount; ++i) {
                const auto &mesh = group.asset->model.meshes[i];
                require(rlEnableVertexArray(mesh.vaoId), "Cannot bind terrain mesh VAO");
                rlEnableVertexBuffer(group.vbo);
                for (int column = 0; column < 4; ++column) {
                    const auto location = unsigned(instanceMatrixLocation + column);
                    rlSetVertexAttribute(location, 4, RL_FLOAT, false, int(sizeof(float16)), int(column * 4 * sizeof(float)));
                    rlEnableVertexAttribute(location);
                    rlSetVertexAttributeDivisor(location, 1);
                }
                rlDisableVertexArray();
                rlDisableVertexBuffer();
            }
        }
        const bool needPose = !sprites || proxyShadows;
        for (auto &body : stage.bodies) {
            auto &sheet = *body.sheet;
            if (sprites) {
                for (const auto &clip : sheet.clips) for (const auto &cells : clip.directions)
                    for (const auto &cell : cells) sheet.outsideMask(cell.page);
            }
            if (needPose || contactShadows) sheet.ensureRig();
            // 接地影の高さはクリップの全フレームについて前計算し、フレーム中に頂点を走査しない。
            if (contactShadows) {
                const auto &cells = sheet.clips[size_t(body.clip)].directions[size_t(body.direction)];
                for (size_t f = 0; f < cells.size(); ++f)
                    sheet.footOffset(body.clip, body.direction, int(f), cells[f].time);
            }
            if (needPose) body.bones.resize(size_t(sheet.rig->asset.model.meshCount));
        }
        if (sprites) for (auto &body : stage.bodies) {
            for (const auto &clip : body.sheet->clips) for (const auto &cells : clip.directions)
                for (const auto &cell : cells) {
                    auto &batch = spriteBatches[{body.sheet, cell.page}];
                    if (!batch) batch = std::make_unique<InstanceBatch>(int(stage.bodies.size()));
                }
        }
    }

    // フレーム時刻 t（秒）と論理画素単位のカメラずらしから、全キャラ・光源・VFX を更新する。
    void update(double t, Vector2 offsetPx) {
        camera = makeCamera(offsetPx);
        // 対話プレビュー専用: パンしても影が途切れないよう、太陽の影範囲を 1m 刻みでカメラ注視点へ追従させる。
        if (followSun) {
            const Vector3 at = Vector3Add(camera.position, Vector3Scale(camera.forward, 20));
            sun = makeSun({std::round(at.x), std::round(at.y), std::round(at.z)});
        }
        const bool needPose = !sprites || proxyShadows;
        for (auto &body : stage.bodies) {
            auto &sheet = *body.sheet;
            const auto &table = sheet.clips[size_t(body.clip)];
            const auto &cells = table.directions[size_t(body.direction)];
            double time = body.fixedTime;
            if (body.animate) {
                time = std::fmod(body.fixedTime + body.phase + t, table.duration);
                if (time < 0) time += table.duration;
                time = std::floor(time * atlasFps + 1e-6) / atlasFps;  // 12fps に量子化
                body.anchor = Vector3Add(body.base, Vector3Scale(body.velocity, float(t)));
            } else body.anchor = body.base;
            size_t best = 0;
            for (size_t i = 1; i < cells.size(); ++i)
                if (std::abs(cells[i].time - time) < std::abs(cells[best].time - time)) best = i;
            body.frame = int(best);
            body.cell = cells[best];
            body.spriteAnchor = body.anchor;
            if (settings.cameraSnap) {
                // アンカーを論理画素の中心へ置き、atlas の画素中心と画面の画素中心を一致させる。
                const float u = Vector3DotProduct(body.anchor, camera.right) * stage.ppm;
                const float v = Vector3DotProduct(body.anchor, camera.up) * stage.ppm;
                body.spriteAnchor = Vector3Add(body.anchor, Vector3Add(
                    Vector3Scale(camera.right, (std::floor(u) + 0.5f - u) / stage.ppm),
                    Vector3Scale(camera.up, (std::floor(v) + 0.5f - v) / stage.ppm)));
            }
            if (contactShadows)
                body.footY = body.anchor.y + sheet.footOffset(body.clip, body.direction, body.frame, body.cell.time);
            if (needPose) {
                body.editYaw = sheet.pose(body.clip, body.direction, body.cell.time);
                const auto &model = sheet.rig->asset.model;
                for (int i = 0; i < model.meshCount; ++i) {
                    const auto &mesh = model.meshes[i];
                    auto &target = body.bones[size_t(i)];
                    if (mesh.boneMatrices) target.assign(mesh.boneMatrices, mesh.boneMatrices + mesh.boneCount);
                }
                body.world = MatrixMultiply(sheet.rig->base, MatrixRotateY(float(yawRadians(body.yaw + body.editYaw))));
                body.world = MatrixMultiply(body.world, MatrixTranslate(body.anchor.x, body.anchor.y, body.anchor.z));
            }
        }
        pointPositions.clear();
        pointColors.clear();
        for (const auto &light : stage.lights) {
            float power = light.power;
            if (light.flicker) {
                const double w = 6.283185307179586 * (t * 2.3 + light.phase);
                power *= float(0.80 + 0.12 * std::sin(w) + 0.08 * std::sin(w * 2.71 + 1.3));
            }
            pointPositions.push_back({light.position.x, light.position.y, light.position.z, light.radius});
            pointColors.push_back({light.color.x, light.color.y, light.color.z, std::clamp(power, 0.0f, 1.0f)});
        }
        if (orbitOn) {
            // 対話プレビュー専用: 暖色トーチとシアンの魔法光を注視点の周りで周回させる（点光源は最大 4）。
            while (pointPositions.size() > 2) { pointPositions.pop_back(); pointColors.pop_back(); }
            const Vector3 at = Vector3Add(camera.position, Vector3Scale(camera.forward, 20));
            const float radius = 2.1f, bob = 0.25f * std::sin(float(orbitAngle) * 1.7f);
            for (int k = 0; k < 2; ++k) {
                const float a = float(orbitAngle) + float(k) * 3.14159265f;
                pointPositions.push_back({at.x + std::cos(a) * radius, at.y + 0.15f + bob, at.z + std::sin(a) * radius, 3.6f});
                pointColors.push_back(k == 0 ? Vector4{1.0f, 0.56f, 0.22f, 0.95f} : Vector4{0.25f, 0.85f, 1.0f, 0.95f});
            }
        }
        animationTime = t;
    }
    double animationTime = 0;
    bool followSun = false, orbitOn = false;  // 対話プレビュー専用（既定 OFF で従来の撮影は不変）
    double orbitAngle = 0;

    void lighting(Program &program) {
        program.set("receiveShadow", int(settings.receiving));
        program.set("lightViewProj", sun.vp);
        program.set("sunDepth", 7);
        program.set("dirLight", stage.sun);
        program.set("dirColor", stage.sunColor);
        program.set("diagnostic", 0);
        program.set("pointCount", int(pointPositions.size()));
        if (!pointPositions.empty()) {
            const int count = int(pointPositions.size());
            SetShaderValueV(program.shader, program.loc("pointPositionRadius[0]"), pointPositions.data(), SHADER_UNIFORM_VEC4, count);
            SetShaderValueV(program.shader, program.loc("pointColorIntensity[0]"), pointColors.data(), SHADER_UNIFORM_VEC4, count);
        }
        gl.texture(7, sunTarget.target.depth.id);
    }

    int drawTerrain(Program &program, const Matrix &viewProj) {
        int draws = 0;
        program.set("sceneViewProj", viewProj);
        program.set("objectColor", Vector3{0, 0, 0});
        const float white[4] = {1, 1, 1, 1};
        for (const auto &group : stage.terrain) {
            const auto &model = group.asset->model;
            for (int i = 0; i < model.meshCount; ++i) {
                const auto &mesh = model.meshes[i];
                const auto &material = model.materials[model.meshMaterial[i]];
                const auto texture = material.maps[MATERIAL_MAP_ALBEDO].texture.id;
                const auto c = material.maps[MATERIAL_MAP_ALBEDO].color;
                rlEnableShader(program.shader.id);
                program.set("texture0", 0);
                program.set("colDiffuse", Vector4{c.r / 255.0f, c.g / 255.0f, c.b / 255.0f, c.a / 255.0f});
                gl.texture(0, texture ? texture : rlGetTextureIdDefault());
                // 頂点色を持たないメッシュは白を既定値にする（無効な COLOR_0 で黒くならないように）。
                rlSetVertexAttributeDefault(3, white, SHADER_ATTRIB_VEC4, 4);
                rlEnableVertexArray(mesh.vaoId);
                const int count = int(group.worlds.size());
                if (mesh.indices) rlDrawVertexArrayElementsInstanced(0, mesh.triangleCount * 3, nullptr, count);
                else rlDrawVertexArrayInstanced(0, mesh.vertexCount, count);
                rlDisableVertexArray();
                ++draws;
            }
        }
        return draws;
    }

    int drawBody3d(Body &body, Program &program) {
        auto &model = body.sheet->rig->asset.model;
        for (int i = 0; i < model.meshCount; ++i) {
            auto &mesh = model.meshes[i];
            const auto &bones = body.bones[size_t(i)];
            if (mesh.boneMatrices && !bones.empty())
                std::copy(bones.begin(), bones.end(), mesh.boneMatrices);
        }
        return drawAsset(body.sheet->rig->asset, body.world, program, true, body.id);
    }

    void shadowPass() {
        beginPass(gl, sunTarget.target, sun);
        glClear(GL_DEPTH_BUFFER_BIT);
        if (settings.terrainShadows) calls.shadowMap += drawTerrain(terrainShadow, sun.vp);
        if (proxyShadows) for (auto &body : stage.bodies) calls.shadowMap += drawBody3d(body, skinnedShadow);
    }

    void drawSprites() {
        glDisable(GL_CULL_FACE);
        lighting(spriteBatch);
        spriteBatch.set("camRight", camera.right);
        spriteBatch.set("camUp", camera.up);
        spriteBatch.set("camForward", camera.forward);
        spriteBatch.set("sceneViewProj", camera.vp);
        spriteBatch.set("trueDepth", int(settings.depthMode == "true"));
        spriteBatch.set("texture0", 0);
        spriteBatch.set("normalTex", 4);
        spriteBatch.set("depthTex", 5);
        spriteBatch.set("outsideTex", 6);
        for (auto &[key, batch] : spriteBatches) {
            auto *sheet = key.first;
            const int pageIndex = key.second;
            scratch.clear();
            for (const auto &body : stage.bodies) {
                if (body.sheet != sheet || body.cell.page != pageIndex) continue;
                const auto [x, y, w, h] = body.cell.rect;
                const auto id = idColor(body.id);
                const auto a = body.spriteAnchor;
                scratch.push_back({a.x, a.y, a.z, sheet->origins[size_t(body.direction)],
                                   float(x), float(y), float(w), float(h), id.x, id.y, id.z, 0});
            }
            if (scratch.empty()) continue;
            const auto &page = sheet->page(pageIndex);
            gl.texture(0, page.textures[0].id);
            gl.texture(4, page.textures[1].id);
            gl.texture(5, page.textures[2].id);
            gl.texture(6, sheet->outsideMask(pageIndex).id);
            spriteBatch.set("depthNear", sheet->atlas.nearDepth);
            spriteBatch.set("depthFar", sheet->atlas.farDepth);
            spriteBatch.set("ppm", sheet->atlas.ppm);
            spriteBatch.set("pivot", sheet->atlas.pivot);
            rlEnableShader(spriteBatch.shader.id);
            batch->draw(scratch);
            ++calls.character;
        }
        glEnable(GL_CULL_FACE);
    }

    void transparentPass() {
        glEnable(GL_DEPTH_TEST);
        glDepthMask(GL_FALSE);
        glEnable(GL_BLEND);
        glDisable(GL_CULL_FACE);
        gl.blendEquation(funcAdd, funcAdd);
        effectBatch.set("sceneViewProj", camera.vp);
        if (contactShadows && !stage.bodies.empty()) {
            gl.blend(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ZERO, GL_ONE);
            scratch.clear();
            for (const auto &body : stage.bodies) {
                const float height = std::max(0.0f, body.footY - body.ground);
                const float scale = 1 / (1 + 1.7f * height);
                scratch.push_back({body.anchor.x, body.ground + 0.003f, body.anchor.z, 0,
                                   body.radius * scale, body.radius * 0.84f * scale, 0, 0,
                                   0.066f, 0.037f, 0.096f, 0.54f * scale});
            }
            rlEnableShader(effectBatch.shader.id);
            contactBatch.draw(scratch);
            ++calls.contact;
        }
        if (settings.vfx && !stage.rings.empty()) {
            gl.blend(GL_SRC_ALPHA, GL_ONE, GL_ZERO, GL_ONE);
            scratch.clear();
            const double t = animationTime;
            for (const auto &ring : stage.rings) {
                float radius = ring.radius, alpha = ring.color.w, lift = 0;
                if (ring.animate) {
                    const double w = 6.283185307179586 * (0.7 * t + ring.phase);
                    radius *= float(0.86 + 0.14 * std::sin(w));
                    alpha *= float(0.62 + 0.38 * (0.5 + 0.5 * std::sin(1.6 * w + 0.7)));
                    lift = float(0.08 * std::sin(w * 0.5));
                }
                scratch.push_back({ring.center.x, ring.center.y + lift, ring.center.z, 1, radius, radius, 0, 0,
                                   ring.color.x, ring.color.y, ring.color.z, alpha});
            }
            rlEnableShader(effectBatch.shader.id);
            vfxBatch.draw(scratch);
            ++calls.vfx;
        }
        glDepthMask(GL_TRUE);
        glDisable(GL_BLEND);
        glEnable(GL_CULL_FACE);
    }

    void scenePass() {
        beginPass(gl, scene.view(), camera);
        glClearColor(stage.clear.x, stage.clear.y, stage.clear.z, 1);
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
        lighting(terrain);
        calls.terrain += drawTerrain(terrain, camera.vp);
        if (sprites) drawSprites();
        else {
            lighting(skinned);
            for (auto &body : stage.bodies) calls.character += drawBody3d(body, skinned);
        }
        transparentPass();
    }

    void fullscreen() {
        rlEnableVertexArray(emptyVao);
        rlDrawVertexArray(0, 3);
        rlDisableVertexArray();
        ++calls.post;
    }

    // DoF は不透明・スプライト・VFX の後、拡大と UI の前に描画解像度で掛ける。
    void postPass() {
        glDisable(GL_DEPTH_TEST);
        glDisable(GL_BLEND);
        glDisable(GL_CULL_FACE);
        unsigned int source = scene.color;
        if (settings.dof) {
            gl.framebuffer(0x8D40, post.fbo);
            glViewport(0, 0, renderWidth, renderHeight);
            dof.set("sceneColor", 0);
            dof.set("sceneDepth", 1);
            dof.set("zNear", 0.1f);
            dof.set("zFar", 60.0f);
            dof.set("focusDistM", stage.focusDistance);
            dof.set("focusBandM", stage.focusBand);
            dof.set("cocPxPerM", stage.cocPerMeter * float(renderScale));
            dof.set("maxCocPx", stage.maxCoc * float(renderScale));
            gl.texture(0, scene.color);
            gl.texture(1, scene.depth);
            rlEnableShader(dof.shader.id);
            fullscreen();
            source = post.color;
        }
        gl.framebuffer(0x8D40, output.fbo);
        glViewport(0, 0, finalWidth, finalHeight);
        upscaler.set("sourceTex", 0);
        upscaler.set("scale", upscale);
        gl.texture(0, source);
        rlEnableShader(upscaler.shader.id);
        fullscreen();
    }

    Vector2 screen(Vector3 p) const {
        const auto ndc = Vector3Transform(p, camera.vp);
        return {(ndc.x * 0.5f + 0.5f) * finalWidth, (0.5f - ndc.y * 0.5f) * finalHeight};
    }

    // 最終 1280×720 の FBO に 1px 単位の HUD を描く（全シーン低解像度でも UI は拡大しない）。
    void uiPass() {
        const auto target = output.view();
        BeginTextureMode(target);
        rlDisableDepthTest();
        rlDisableBackfaceCulling();
        // raylib は GL_BLEND が常に有効な前提で係数だけを切り替えるため、ここで明示的に有効化する。
        glEnable(GL_BLEND);
        // UI の半透明合成でも出力 alpha を 1 のまま保つ。
        rlSetBlendFactorsSeparate(RL_SRC_ALPHA, RL_ONE_MINUS_SRC_ALPHA, RL_ONE, RL_ONE, RL_FUNC_ADD, RL_FUNC_ADD);
        BeginBlendMode(BLEND_CUSTOM_SEPARATE);
        const Color ink{18, 10, 22, 255}, gold{232, 196, 104, 255}, text{236, 236, 246, 255}, dim{150, 160, 190, 255};
        DrawRectangle(0, 0, finalWidth, 34, Color{12, 10, 22, 232});
        DrawRectangle(0, 34, finalWidth, 1, gold);
        DrawText("HD-2D MIXED", 12, 7, 20, gold);
        const std::string mode = lowres
            ? "RES full_lowres " + std::to_string(renderWidth) + "x" + std::to_string(renderHeight) + " -> " +
              std::to_string(upscale) + "x NEAREST"
            : std::string("RES mixed_res 1280x720  (sprites ") + std::to_string(renderScale) + "x NEAREST)";
        DrawText(mode.c_str(), 160, 7, 10, text);
        const std::string flags = std::string("DoF ") + (settings.dof ? "ON" : "OFF") + "   SNAP " +
            (settings.cameraSnap ? "ON" : "OFF") + "   " + (sprites ? "DEPTH-SPRITE" : "DIRECT 3D") +
            "   UNITS " + std::to_string(stage.bodies.size()) + "   VFX " + std::to_string(stage.rings.size());
        DrawText(flags.c_str(), 160, 20, 10, dim);
        DrawText("UI 1280x720 NATIVE", finalWidth - 120, 13, 10, gold);
        const bool labels = stage.bodies.size() <= 12;
        for (const auto &body : stage.bodies) {
            const auto p = screen(body.anchor);
            const int x = int(std::lround(p.x)) - 16, y = int(std::lround(p.y)) + 10;
            if (x < -40 || y < 40 || x > finalWidth || y > finalHeight - 40) continue;
            const float hp = 0.35f + 0.65f * float((body.id * 37) % 100) / 100.0f;
            DrawRectangle(x, y, 32, 6, ink);
            DrawRectangle(x + 1, y + 1, int(std::lround(30 * hp)), 4, hp > 0.5f ? Color{96, 214, 120, 255} : Color{236, 96, 82, 255});
            if (labels) {
                const std::string name = body.sheet->atlas.folder.filename().u8string();
                DrawText(name.c_str(), x, y + 8, 10, text);
            }
        }
        DrawRectangle(8, finalHeight - 26, 300, 18, Color{12, 10, 22, 220});
        DrawRectangleLines(8, finalHeight - 26, 300, 18, gold);
        const std::string footer = "T " + std::to_string(int(std::lround(animationTime * 1000))) + "ms  DRAWS " +
            std::to_string(calls.total()) + "  CAM " + (settings.cameraSnap ? "1/ppm SNAP" : "FREE");
        DrawText(footer.c_str(), 14, finalHeight - 21, 10, text);
        EndBlendMode();
        EndTextureMode();
        ++calls.ui;
    }

    void renderFrame(double t, Vector2 offsetPx) {
        calls = {};
        update(t, offsetPx);
        shadowPass();
        scenePass();
        postPass();
        if (settings.ui) uiPass();
    }

    void readFinal(std::vector<Color> &rgba) {
        gl.framebuffer(readFramebuffer, output.fbo);
        glReadPixels(0, 0, finalWidth, finalHeight, GL_RGBA, GL_UNSIGNED_BYTE, rgba.data());
    }

    // シーン深度を最終解像度へ最近傍で展開する（--depth-out とプローブ用）。
    void readDepth(std::vector<float> &depths) {
        std::vector<float> raw(size_t(renderWidth) * renderHeight);
        gl.framebuffer(readFramebuffer, scene.fbo);
        glReadPixels(0, 0, renderWidth, renderHeight, GL_DEPTH_COMPONENT, GL_FLOAT, raw.data());
        for (int y = 0; y < finalHeight; ++y)
            for (int x = 0; x < finalWidth; ++x)
                depths[size_t(y) * finalWidth + x] = raw[size_t(y / upscale) * renderWidth + x / upscale];
    }

    double atlasBytes() const {
        double total = 0;
        if (sprites) for (const auto &[path, sheet] : stage.sheets) total += sheet->atlasBytes();
        return total;
    }

    // 描画に使う GPU 資源の見積もり（テクスチャ・頂点/索引・インスタンス・FBO）。
    std::map<std::string, double> vramBreakdown() const {
        std::map<std::string, double> out;
        std::unordered_set<unsigned int> textures;
        double terrainBytes = 0;
        for (const auto &group : stage.terrain)
            terrainBytes += modelBytes(group.asset->model, textures) + double(group.worlds.size()) * sizeof(float16);
        out["terrain_meshes_and_instances"] = terrainBytes;
        double rigs = 0;
        for (const auto &[path, sheet] : stage.sheets) if (sheet->rig) rigs += modelBytes(sheet->rig->asset.model, textures);
        out["character_glb"] = rigs;
        out["sprite_atlas"] = atlasBytes();
        double batches = contactBatch.bytes() + vfxBatch.bytes();
        for (const auto &[key, batch] : spriteBatches) batches += batch->bytes();
        out["instance_batches"] = batches;
        out["render_targets"] = scene.bytes() + post.bytes() + output.bytes() + double(SunTarget::size) * SunTarget::size * 4;
        return out;
    }
};

std::string osVersion() {
    using RtlGetVersion = LONG (WINAPI *)(OSVERSIONINFOW *);
    OSVERSIONINFOW info{};
    info.dwOSVersionInfoSize = sizeof(info);
    const auto module = GetModuleHandleW(L"ntdll.dll");
    const auto entry = module ? GetProcAddress(module, "RtlGetVersion") : nullptr;
    if (!entry) return "Windows";
    RtlGetVersion function;
    std::memcpy(&function, &entry, sizeof(function));
    function(&info);
    return "Windows " + std::to_string(info.dwMajorVersion) + "." + std::to_string(info.dwMinorVersion) + "." +
           std::to_string(info.dwBuildNumber);
}

void writeStats(std::ostream &out, const char *prefix, const FrameStats &stats) {
    out << ",\"" << prefix << "avg_ms\":" << stats.avg << ",\"" << prefix << "p50_ms\":" << stats.p50
        << ",\"" << prefix << "p95_ms\":" << stats.p95 << ",\"" << prefix << "p99_ms\":" << stats.p99
        << ",\"" << prefix << "max_ms\":" << stats.max;
}

void exportPng(const fs::path &path, std::vector<Color> &rgba) {
    if (path.has_parent_path()) fs::create_directories(path.parent_path());
    require(ExportImage({rgba.data(), finalWidth, finalHeight, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8},
                        path.u8string().c_str()), "Cannot export capture PNG");
}

void runP4(const Settings &settings) {
    Window window;
    SetTraceLogLevel(LOG_ERROR);
    glDisable(GL_DITHER);
    const auto swap = setSwapInterval(settings.vsync ? 1 : 0);
    const auto start = std::chrono::steady_clock::now();
    const auto spec = JsonReader(readText(settings.spec)).parse();
    Stage stage(spec, fs::absolute(settings.spec).parent_path());
    for (const auto &[x, y] : settings.probes)
        require(x >= 0 && y >= 0 && x < finalWidth && y < finalHeight, "Probe lies outside capture");
    P4Renderer renderer(stage, settings);
    const auto prepared = std::chrono::steady_clock::now();
    const PassState state(renderer.gl);
    const size_t count = size_t(finalWidth) * finalHeight;
    std::vector<Color> color(count);

    // ベンチマーク: VSync OFF・表示なし（オフスクリーン）で warmup 後に dt=1/60 秒ずつ進める。
    std::vector<double> cpuMs, gpuMs;
    if (settings.benchmarkFrames > 0) {
        GLuint query = 0;
        renderer.ext.genQueries(1, &query);
        const int total = settings.warmupFrames + settings.benchmarkFrames;
        for (int f = 0; f < total; ++f) {
            const auto begin = std::chrono::steady_clock::now();
            renderer.ext.beginQuery(timeElapsedQuery, query);
            renderer.renderFrame(settings.animTime + f / 60.0, settings.cameraOffset);
            renderer.ext.endQuery(timeElapsedQuery);
            glFinish();  // CPU 計測に GPU 完了までを含める（CPU/GPU の重なりなしの保守的な値）
            const auto end = std::chrono::steady_clock::now();
            unsigned long long elapsed = 0;
            renderer.ext.queryU64(query, queryResultValue, &elapsed);
            if (f >= settings.warmupFrames) {
                cpuMs.push_back(std::chrono::duration<double, std::milli>(end - begin).count());
                gpuMs.push_back(double(elapsed) / 1e6);
            }
        }
        renderer.ext.deleteQueries(1, &query);
    }

    // 撮影（連番またはベンチマーク後の 1 枚）。
    std::vector<float> depths(settings.depth.empty() && settings.probes.empty() ? 0 : count);
    const int sequence = std::max(1, settings.sequence);
    for (int k = 0; k < sequence; ++k) {
        const double t = settings.animTime + k * settings.sequenceDt;
        const Vector2 offset{settings.cameraOffset.x + k * settings.panStep.x, settings.cameraOffset.y + k * settings.panStep.y};
        renderer.renderFrame(t, offset);
        renderer.readFinal(color);
        flipRows(color, finalWidth, finalHeight);
        fs::path path = settings.out;
        if (settings.sequence > 0) {
            std::ostringstream name;
            name << settings.out.stem().u8string() << '_' << std::setw(3) << std::setfill('0') << k << ".png";
            path = settings.out.parent_path() / fs::u8path(name.str());
        }
        exportPng(path, color);
    }
    const auto rendered = std::chrono::steady_clock::now();
    if (!depths.empty()) {
        renderer.readDepth(depths);
        flipRows(depths, finalWidth, finalHeight);
    }
    require(glGetError() == GL_NO_ERROR, "OpenGL error during P4 capture");
    if (!settings.depth.empty()) {
        if (settings.depth.has_parent_path()) fs::create_directories(settings.depth.parent_path());
        std::ofstream stream(settings.depth, std::ios::binary);
        require(bool(stream.write(reinterpret_cast<const char *>(depths.data()),
                                  static_cast<std::streamsize>(depths.size() * sizeof(float)))), "Cannot export depth buffer");
    }

    const auto &calls = renderer.calls;
    const auto vram = renderer.vramBreakdown();
    double sceneBytes = 0;
    for (const auto &[name, bytes] : vram) sceneBytes += bytes;
    std::ostringstream log;
    log << std::setprecision(10) << "{\"gpu_info\":" << GpuInfo() << ",\"os\":" << quoted(osVersion())
        << ",\"width\":" << finalWidth << ",\"height\":" << finalHeight
        << ",\"render_width\":" << renderer.renderWidth << ",\"render_height\":" << renderer.renderHeight
        << ",\"logical_width\":" << renderer.logicalWidth << ",\"logical_height\":" << renderer.logicalHeight
        << ",\"logical_ppm\":" << stage.ppm << ",\"render_ppm\":" << renderer.renderPpm
        << ",\"resolution_mode\":" << quoted(settings.resolution) << ",\"lowres_scale\":" << settings.lowresScale
        << ",\"render_mode\":" << quoted(settings.render) << ",\"depth_mode\":" << quoted(settings.depthMode)
        << ",\"shadow_mode\":" << quoted(settings.shadow) << ",\"camera_snap\":" << (settings.cameraSnap ? "true" : "false")
        << ",\"dof\":" << (settings.dof ? "true" : "false") << ",\"ui\":" << (settings.ui ? "true" : "false")
        << ",\"focus_distance_m\":" << stage.focusDistance << ",\"focus_band_m\":" << stage.focusBand
        << ",\"camera_yaw\":" << stage.yaw << ",\"vsync\":" << swap.requested
        << ",\"vsync_reported\":" << swap.reported << ",\"vsync_control_available\":" << (swap.available ? "true" : "false")
        << ",\"presentation\":\"offscreen_fbo_no_swap\""
        << ",\"terrain_instances\":" << stage.instanceCount << ",\"vfx_count\":" << stage.rings.size()
        << ",\"point_lights\":" << stage.lights.size()
        << ",\"prepare_ms\":" << std::chrono::duration<double, std::milli>(prepared - start).count()
        << ",\"capture_ms\":" << std::chrono::duration<double, std::milli>(rendered - prepared).count()
        << ",\"draw_calls\":{\"terrain_draws\":" << calls.terrain << ",\"character_draws\":" << calls.character
        << ",\"shadow_draws\":" << calls.shadowMap + calls.contact << ",\"shadow_map_draws\":" << calls.shadowMap
        << ",\"contact_shadow_draws\":" << calls.contact << ",\"vfx_draws\":" << calls.vfx
        << ",\"post_draws\":" << calls.post << ",\"ui_draws\":" << calls.ui << ",\"total_draws\":" << calls.total()
        << ",\"terrain\":" << calls.terrain << ",\"actors_3d\":" << (renderer.sprites ? 0 : calls.character)
        << ",\"sprites\":" << (renderer.sprites ? calls.character : 0) << ",\"shadow\":" << calls.shadowMap
        << ",\"contact\":" << calls.contact << ",\"vfx\":" << calls.vfx << "}"
        << ",\"atlas_vram_mib\":" << renderer.atlasBytes() / mebibyte
        << ",\"scene_vram_estimate_mib\":" << sceneBytes / mebibyte << ",\"vram_breakdown_mib\":{";
    bool first = true;
    for (const auto &[name, bytes] : vram) {
        log << (first ? "" : ",") << quoted(name) << ':' << bytes / mebibyte;
        first = false;
    }
    log << '}';
    if (!cpuMs.empty()) {
        const auto cpu = summarize(cpuMs), gpu = summarize(gpuMs);
        log << ",\"benchmark\":{\"warmup_frames\":" << settings.warmupFrames
            << ",\"benchmark_frames\":" << settings.benchmarkFrames << ",\"dt_sec\":" << 1.0 / 60.0;
        writeStats(log, "", cpu);
        log << ",\"fps_1pct_low\":" << cpu.low1Fps << ",\"fps_avg\":" << (cpu.avg > 0 ? 1000.0 / cpu.avg : 0);
        writeStats(log, "gpu_time_", gpu);
        log << ",\"frame_ms\":[";
        for (size_t i = 0; i < cpuMs.size(); ++i) log << (i ? "," : "") << cpuMs[i];
        log << "],\"gpu_ms\":[";
        for (size_t i = 0; i < gpuMs.size(); ++i) log << (i ? "," : "") << gpuMs[i];
        log << "]}";
    }
    log << ",\"actors\":[";
    first = true;
    for (const auto &body : stage.bodies) {
        log << (first ? "" : ",");
        first = false;
        const auto p = renderer.screen(body.anchor);
        log << "{\"id\":" << body.id << ",\"direction\":" << body.direction << ",\"clip\":"
            << quoted(body.sheet->clips[size_t(body.clip)].name) << ",\"timestamp_sec\":" << body.cell.time
            << ",\"foot_y\":" << body.footY << ",\"anchor_screen\":[" << p.x - 0.5 << ',' << p.y - 0.5 << "]}";
    }
    log << "],\"probes\":[";
    first = true;
    for (const auto &[x, y] : settings.probes) {
        log << (first ? "" : ",");
        first = false;
        const size_t i = size_t(y) * finalWidth + x;
        const auto c = color[i];
        log << "{\"x\":" << x << ",\"y\":" << y << ",\"rgba\":[" << int(c.r) << ',' << int(c.g)
            << ',' << int(c.b) << ',' << int(c.a) << "],\"depth\":" << depths[i] << '}';
    }
    log << "]}\n";
    writeJson(settings.telemetry, log);
    std::cout << "GL_RENDERER: " << glGetString(GL_RENDERER) << '\n';
}
