#define SPRITE_BAKER_LIBRARY
#include "sprite_baker.cpp"
#include <memory>
#include <set>
#include <tuple>
#include "hd2d_frame_stats.h"

#ifdef HD2D_REQUEST_DGPU
extern "C" {
__declspec(dllexport) unsigned long NvOptimusEnablement = 1;
__declspec(dllexport) int AmdPowerXpressRequestHighPerformance = 1;
}
#endif

namespace hd2d {

std::string readText(const fs::path &path) {
    std::ifstream input(path, std::ios::binary);
    require(bool(input), "Cannot read " + path.u8string());
    return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}

float getFloat(const Json &entry, const char *key, float fallback) {
    const auto *value = entry.find(key);
    return value ? value->asFloat() : fallback;
}

Vector3 getVector(const Json &entry, const char *key) {
    return jsonVector(entry.field(key, Json::Array));
}

struct Settings {
    fs::path spec, out, telemetry, depth, shaders;
    std::string render = "sprite", shadow = "both", depthMode = "true";
    bool diagnostic = false, vfx = true, receiving = true, terrainShadows = true;
    std::vector<std::array<int, 2>> probes;
    // P4 Part 2: resolution が空なら従来の 1 枚撮影（出力・計測とも変えない）。
    std::string resolution;
    int lowresScale = 2, benchmarkFrames = 0, warmupFrames = 20, sequence = 0;
    bool cameraSnap = true, dof = false, ui = false, vsync = false;
    // 対話プレビュー（--interactive）。--out は任意で、--auto-close-frames N で N フレーム描画後に正常終了する。
    bool interactive = false;
    int autoCloseFrames = 0;
    std::string smokeKeys;  // 診断用: フレームごとに 1 文字ずつ擬似キー入力を与える（自動スモーク用）
    double animTime = 0, sequenceDt = 1.0 / 12.0;
    Vector2 panStep{0, 0}, cameraOffset{0, 0};
};

Vector2 parsePair(const std::string &pair, const char *what) {
    const auto comma = pair.find(',');
    require(comma != std::string::npos, std::string("Expected ") + what + " x,y");
    return {number(pair.substr(0, comma)), number(pair.substr(comma + 1))};
}

bool parseFlag(const std::string &value) {
    require(value == "0" || value == "1" || value == "true" || value == "false", "Expected 0|1|true|false");
    return value == "1" || value == "true";
}

Settings parseSettings(int argc, wchar_t **argv) {
    Settings settings;
    std::set<std::string> seen;  // 明示指定されたオプション（--interactive の既定値補完用）
    for (int i = 1; i < argc;) {
        const auto key = fs::path(argv[i++]).u8string();
        seen.insert(key);
        if (key == "--interactive") { settings.interactive = true; continue; }
        if (key == "--diagnostic") { settings.diagnostic = true; continue; }
        if (key == "--no-vfx") { settings.vfx = false; continue; }
        if (key == "--no-receive-shadow") { settings.receiving = false; continue; }
        if (key == "--no-terrain-shadow") { settings.terrainShadows = false; continue; }
        require(i < argc, "Missing value for " + key);
        const fs::path value(argv[i++]);
        if (key == "--scene-spec") settings.spec = value;
        else if (key == "--out") settings.out = value;
        else if (key == "--telemetry") settings.telemetry = value;
        else if (key == "--depth-out") settings.depth = value;
        else if (key == "--shader-dir") settings.shaders = value;
        else if (key == "--render-mode") settings.render = value.u8string();
        else if (key == "--depth-mode") settings.depthMode = value.u8string();
        else if (key == "--shadow-mode") settings.shadow = value.u8string();
        else if (key == "--resolution-mode") settings.resolution = value.u8string();
        else if (key == "--lowres-scale") settings.lowresScale = integer(value.u8string());
        else if (key == "--camera-snap") settings.cameraSnap = parseFlag(value.u8string());
        else if (key == "--dof") settings.dof = parseFlag(value.u8string());
        else if (key == "--ui") settings.ui = parseFlag(value.u8string());
        else if (key == "--vsync") settings.vsync = parseFlag(value.u8string());
        else if (key == "--auto-close-frames") settings.autoCloseFrames = integer(value.u8string());
        else if (key == "--smoke-keys") settings.smokeKeys = value.u8string();
        else if (key == "--benchmark-frames") settings.benchmarkFrames = integer(value.u8string());
        else if (key == "--warmup-frames") settings.warmupFrames = integer(value.u8string());
        else if (key == "--anim-time") settings.animTime = number(value.u8string());
        else if (key == "--sequence") settings.sequence = integer(value.u8string());
        else if (key == "--sequence-dt") settings.sequenceDt = number(value.u8string());
        else if (key == "--pan-step") settings.panStep = parsePair(value.u8string(), "--pan-step");
        else if (key == "--camera-offset") settings.cameraOffset = parsePair(value.u8string(), "--camera-offset");
        else if (key == "--probe") {
            const auto pair = value.u8string();
            const auto comma = pair.find(',');
            require(comma != std::string::npos, "Expected --probe x,y");
            settings.probes.push_back({integer(pair.substr(0, comma)), integer(pair.substr(comma + 1))});
        } else throw std::runtime_error("Unknown option: " + key);
    }
    if (settings.interactive) {
        // 対話プレビューの既定: mixed_res・contact 影・DoF/UI/スナップ/VSync 全て ON。
        if (settings.resolution.empty()) settings.resolution = "mixed_res";
        if (!seen.count("--shadow-mode")) settings.shadow = "contact";
        if (!seen.count("--dof")) settings.dof = true;
        if (!seen.count("--ui")) settings.ui = true;
        if (!seen.count("--camera-snap")) settings.cameraSnap = true;
        if (!seen.count("--vsync")) settings.vsync = true;
        require(settings.benchmarkFrames == 0 && settings.sequence == 0,
                "--interactive cannot be combined with --benchmark-frames/--sequence");
    }
    require(settings.autoCloseFrames >= 0 && (settings.autoCloseFrames == 0 || settings.interactive),
            "--auto-close-frames requires --interactive");
    require(!settings.spec.empty() && (!settings.out.empty() || settings.interactive),
            "Expected --scene-spec and --out");
    if (settings.telemetry.empty() && !settings.out.empty()) {
        settings.telemetry = settings.out;
        settings.telemetry.replace_extension(".json");
    }
    require(settings.render == "sprite" || settings.render == "3d", "Expected render mode sprite or 3d");
    require(settings.depthMode == "true" || settings.depthMode == "flat", "Expected depth mode true or flat");
    require(settings.shadow == "none" || settings.shadow == "contact" || settings.shadow == "proxy" ||
            settings.shadow == "both", "Expected shadow mode none, contact, proxy or both");
    require(settings.resolution.empty() || settings.resolution == "mixed_res" || settings.resolution == "full_lowres",
            "Expected resolution mode mixed_res or full_lowres");
    require(settings.lowresScale == 2 || settings.lowresScale == 4, "Expected --lowres-scale 2 or 4");
    require(settings.benchmarkFrames >= 0 && settings.warmupFrames >= 0 && settings.sequence >= 0 &&
            settings.sequenceDt > 0, "Invalid benchmark or sequence frame count");
    // 新しい描画オプションは P4 Part 2 パイプライン専用。従来モードへ混ぜない。
    require(!settings.resolution.empty() || (!settings.dof && !settings.ui && settings.benchmarkFrames == 0 &&
            settings.sequence == 0), "--dof/--ui/--benchmark-frames/--sequence require --resolution-mode");
    if (settings.shaders.empty()) {
        std::wstring executable(32768, L'\0');
        const DWORD length = GetModuleFileNameW(nullptr, executable.data(), static_cast<DWORD>(executable.size()));
        require(length > 0 && length < executable.size(), "Cannot resolve executable directory");
        executable.resize(length);
        auto directory = fs::path(executable).parent_path();
        for (;;) {
            if (fs::is_regular_file(directory / "shaders/hd2d_sprite.vs")) {
                settings.shaders = directory / "shaders";
                break;
            }
            require(directory != directory.parent_path(), "Cannot resolve HD-2D shader directory");
            directory = directory.parent_path();
        }
    }
    return settings;
}

constexpr GLenum texture0 = 0x84C0, activeTexture = 0x84E0;
constexpr GLenum cubeMap = 0x8513, cubeMapBinding = 0x8514;
constexpr GLenum drawFramebuffer = 0x8CA9, readFramebuffer = 0x8CA8;
constexpr GLenum drawFramebufferBinding = 0x8CA6, readFramebufferBinding = 0x8CAA;
constexpr GLenum blendSrcRgb = 0x80C9, blendDstRgb = 0x80C8;
constexpr GLenum blendSrcAlpha = 0x80CB, blendDstAlpha = 0x80CA;
constexpr GLenum blendEquationRgb = 0x8009, blendEquationAlpha = 0x883D;
constexpr GLenum funcAdd = 0x8006;

template<class T> T glFunction(const char *name) {
    using Resolve = PROC (WINAPI *)(LPCSTR);
    const auto entry = GetProcAddress(GetModuleHandleW(L"opengl32.dll"), "wglGetProcAddress");
    require(entry != nullptr, "Missing wglGetProcAddress");
    Resolve resolve;
    static_assert(sizeof(resolve) == sizeof(entry));
    std::memcpy(&resolve, &entry, sizeof(resolve));
    const auto address = resolve(name);
    require(address != nullptr, std::string("Missing OpenGL function ") + name);
    // 同サイズの関数ポインタへ変換する。
    T result;
    static_assert(sizeof(result) == sizeof(address));
    std::memcpy(&result, &address, sizeof(result));
    return result;
}

struct GL {
    using Active = void (APIENTRY *)(GLenum);
    using Blend = void (APIENTRY *)(GLenum, GLenum, GLenum, GLenum);
    using TwoEnums = void (APIENTRY *)(GLenum, GLenum);
    using BindFramebuffer = void (APIENTRY *)(GLenum, GLuint);
    Active active = glFunction<Active>("glActiveTexture");
    Blend blend = glFunction<Blend>("glBlendFuncSeparate");
    TwoEnums blendEquation = glFunction<TwoEnums>("glBlendEquationSeparate");
    BindFramebuffer framebuffer = glFunction<BindFramebuffer>("glBindFramebuffer");

    void texture(int unit, GLuint id) const {
        active(texture0 + static_cast<GLenum>(unit));
        glBindTexture(GL_TEXTURE_2D, id);
        active(texture0);
    }
};

void enable(GLenum flag, GLboolean value) { if (value) glEnable(flag); else glDisable(flag); }

struct PassState {
    const GL &gl;
    const Matrix view = rlGetMatrixModelview(), projection = rlGetMatrixProjection();
    std::array<GLint, 4> viewport{};
    std::array<GLfloat, 4> clearColor{};
    // OpenGL 3.3 で保証される 16 スロットを保存し、raylib のマテリアル用スロットも含める。
    std::array<GLint, 16> textures{}, cubes{};
    GLint draw = 0, read = 0, active = 0, depthFunc = 0, cullMode = 0;
    GLint srcRgb = 0, dstRgb = 0, srcAlpha = 0, dstAlpha = 0, modeRgb = 0, modeAlpha = 0;
    GLboolean depth = 0, blend = 0, cull = 0, depthMask = 0;
    explicit PassState(const GL &api) : gl(api) {
        rlDrawRenderBatchActive();
        glGetIntegerv(GL_VIEWPORT, viewport.data());
        glGetFloatv(GL_COLOR_CLEAR_VALUE, clearColor.data());
        glGetIntegerv(drawFramebufferBinding, &draw);
        glGetIntegerv(readFramebufferBinding, &read);
        glGetIntegerv(activeTexture, &active);
        for (size_t i = 0; i < textures.size(); ++i) {
            gl.active(texture0 + static_cast<GLenum>(i));
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &textures[i]);
            glGetIntegerv(cubeMapBinding, &cubes[i]);
        }
        gl.active(static_cast<GLenum>(active));
        depth = glIsEnabled(GL_DEPTH_TEST);
        blend = glIsEnabled(GL_BLEND);
        cull = glIsEnabled(GL_CULL_FACE);
        glGetBooleanv(GL_DEPTH_WRITEMASK, &depthMask);
        glGetIntegerv(GL_DEPTH_FUNC, &depthFunc);
        glGetIntegerv(GL_CULL_FACE_MODE, &cullMode);
        glGetIntegerv(blendSrcRgb, &srcRgb);
        glGetIntegerv(blendDstRgb, &dstRgb);
        glGetIntegerv(blendSrcAlpha, &srcAlpha);
        glGetIntegerv(blendDstAlpha, &dstAlpha);
        glGetIntegerv(blendEquationRgb, &modeRgb);
        glGetIntegerv(blendEquationAlpha, &modeAlpha);
    }
    ~PassState() {
        rlDrawRenderBatchActive();
        gl.framebuffer(drawFramebuffer, static_cast<GLuint>(draw));
        gl.framebuffer(readFramebuffer, static_cast<GLuint>(read));
        glViewport(viewport[0], viewport[1], viewport[2], viewport[3]);
        glClearColor(clearColor[0], clearColor[1], clearColor[2], clearColor[3]);
        rlSetMatrixModelview(view);
        rlSetMatrixProjection(projection);
        for (size_t i = 0; i < textures.size(); ++i) {
            gl.active(texture0 + static_cast<GLenum>(i));
            glBindTexture(GL_TEXTURE_2D, static_cast<GLuint>(textures[i]));
            glBindTexture(cubeMap, static_cast<GLuint>(cubes[i]));
        }
        gl.active(static_cast<GLenum>(active));
        enable(GL_DEPTH_TEST, depth);
        enable(GL_BLEND, blend);
        enable(GL_CULL_FACE, cull);
        glDepthMask(depthMask);
        glDepthFunc(static_cast<GLenum>(depthFunc));
        glCullFace(static_cast<GLenum>(cullMode));
        gl.blend(static_cast<GLenum>(srcRgb), static_cast<GLenum>(dstRgb),
                 static_cast<GLenum>(srcAlpha), static_cast<GLenum>(dstAlpha));
        gl.blendEquation(static_cast<GLenum>(modeRgb), static_cast<GLenum>(modeAlpha));
    }
};

struct CameraMatrices {
    Vector3 position, forward, right, up;
    Matrix view, projection, vp;
    CameraMatrices(Vector3 at, Vector3 towardCamera, float distance, float halfWidth, float halfHeight,
                   float farPlane) {
        position = Vector3Add(at, Vector3Scale(towardCamera, distance));
        forward = Vector3Negate(towardCamera);
        const auto worldVertical = std::abs(forward.y) > 0.98f ? Vector3{0, 0, 1} : worldUp;
        right = Vector3Normalize(Vector3CrossProduct(forward, worldVertical));
        up = Vector3CrossProduct(right, forward);
        view = MatrixLookAt(position, at, up);
        projection = MatrixOrtho(-halfWidth, halfWidth, -halfHeight, halfHeight, 0.1, farPlane);
        vp = MatrixMultiply(view, projection);
    }
};

void beginPass(const GL &gl, const RenderTexture &target, const CameraMatrices &camera) {
    gl.framebuffer(0x8D40, target.id);  // GL_FRAMEBUFFER
    glViewport(0, 0, target.texture.width, target.texture.height);
    rlSetMatrixModelview(camera.view);
    rlSetMatrixProjection(camera.projection);
    gl.active(texture0);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LEQUAL);
    glDepthMask(GL_TRUE);
    glDisable(GL_BLEND);
    glEnable(GL_CULL_FACE);
    glCullFace(GL_BACK);
}

std::string fragmentSource(const fs::path &path) {
    auto source = readText(path);
    const std::string directive = "#include \"";
    for (size_t start = source.find(directive); start != std::string::npos; start = source.find(directive)) {
        const size_t name = start + directive.size(), end = source.find('"', name);
        require(end != std::string::npos, "Invalid shader include");
        source.replace(start, end - start + 1, fragmentSource(path.parent_path() / source.substr(name, end - name)));
    }
    return source;
}

struct Program {
    Shader shader;
    std::map<std::string, int, std::less<>> uniforms;
    Program(const fs::path &dir, const char *vs, const char *frag) :
        shader(LoadShaderFromMemory(readText(dir / vs).c_str(), fragmentSource(dir / frag).c_str())) {
        require(shader.id != rlGetShaderIdDefault() && IsShaderValid(shader), std::string("Shader failed: ") + frag);
        shader.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(shader, "vertexBoneIds");
        shader.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(shader, "vertexBoneWeights");
        shader.locs[SHADER_LOC_BONE_MATRICES] = loc("boneMatrices");
    }
    ~Program() { UnloadShader(shader); }
    int loc(const char *name) {
        auto [it, inserted] = uniforms.try_emplace(name, -1);
        if (inserted) it->second = GetShaderLocation(shader, name);
        return it->second;
    }
    void set(const char *name, int value) { SetShaderValue(shader, loc(name), &value, SHADER_UNIFORM_INT); }
    void set(const char *name, float value) { SetShaderValue(shader, loc(name), &value, SHADER_UNIFORM_FLOAT); }
    void set(const char *name, Vector2 value) { SetShaderValue(shader, loc(name), &value, SHADER_UNIFORM_VEC2); }
    void set(const char *name, Vector3 value) { SetShaderValue(shader, loc(name), &value, SHADER_UNIFORM_VEC3); }
    void set(const char *name, Vector4 value) { SetShaderValue(shader, loc(name), &value, SHADER_UNIFORM_VEC4); }
    void set(const char *name, Matrix value) { SetShaderValueMatrix(shader, loc(name), value); }
};

void configureTexture(Texture2D texture) {
    require(IsTextureValid(texture), "Invalid texture");
    SetTextureFilter(texture, TEXTURE_FILTER_POINT);
    SetTextureWrap(texture, TEXTURE_WRAP_CLAMP);
}

struct Page {
    std::array<Texture2D, 3> textures{};
    std::vector<Color> colorPixels;

    void load(size_t index, const fs::path &path, int width, int height) {
        Image image = LoadImage(path.u8string().c_str());
        struct ImageGuard { Image image; ~ImageGuard() { UnloadImage(image); } } guard{image};
        require(IsImageValid(image) && image.width == width && image.height == height,
                "Invalid atlas page: " + path.u8string());
        textures[index] = LoadTextureFromImage(image);
        configureTexture(textures[index]);
        if (index == 0) {
            Color *pixels = LoadImageColors(image);
            require(pixels != nullptr, "Cannot read atlas alpha");
            colorPixels.assign(pixels, pixels + size_t(width) * height);
            UnloadImageColors(pixels);
        }
    }
    ~Page() { for (auto texture : textures) if (texture.id) UnloadTexture(texture); }
};

struct Frame {
    std::array<int, 4> rect{};
    int page = 0, direction = 0;
    float origin = 0;
    double time = 0;
};

struct Atlas {
    fs::path folder, glb;
    Json manifest;
    float ppm, nearDepth, farDepth, elevation;
    Vector2 pivot;
    int width, height;
    BatchSpec edits;
    std::map<int, Page> pages;
    std::map<std::pair<int, std::array<int, 4>>, Texture2D> exteriors;

    Atlas(const fs::path &path, const fs::path &assetRoot) : folder(path.parent_path()),
        manifest(JsonReader(readText(path)).parse()), ppm(manifest.field("ppm", Json::Number).asFloat()),
        nearDepth(map("depth").field("depth_near", Json::Number).asFloat()),
        farDepth(map("depth").field("depth_far", Json::Number).asFloat()),
        elevation(manifest.field("camera", Json::Object).field("elevation", Json::Number).asFloat()),
        width(manifest.field("canvas_width", Json::Number).asInt()),
        height(manifest.field("canvas_height", Json::Number).asInt()) {
        const auto &p = manifest.field("pivot_xy", Json::Array).array;
        require(p.size() == 2 && ppm > 0 && width > 0 && height > 0 && farDepth > nearDepth, "Invalid atlas geometry");
        pivot = {p[0].asFloat(), p[1].asFloat()};
        require(map("depth").field("encoding", Json::String).string == "rg8_u16_be" &&
                map("normal").field("encoding", Json::String).string == "camera_basis_01" &&
                map("color").field("alpha_mode", Json::String).string == "binary_0_255", "Unsupported atlas encoding");
        require(manifest.field("direction_convention", Json::Object).field("semantics", Json::String).string ==
                "camera_azimuth_not_screen_facing", "Unsupported atlas direction convention");
        glb = assetRoot / fs::u8path(manifest.field("source_glb_path", Json::String).string);
        readDirectionOverrides(manifest, edits);
    }
    ~Atlas() { for (const auto &entry : exteriors) UnloadTexture(entry.second); }

    const Json &map(const char *name) const { return manifest.field("maps", Json::Object).field(name, Json::Object); }

    Frame select(const std::string &name, int direction, double time) const {
        const auto &clips = manifest.field("clips", Json::Array).array;
        const auto clip = std::find_if(clips.begin(), clips.end(), [&](const auto &entry) {
            return entry.field("name", Json::String).string == name;
        });
        require(clip != clips.end(), "Clip missing in atlas: " + name);
        const auto &directions = clip->field("directions", Json::Array).array;
        const auto index = static_cast<size_t>(direction);
        require(index < directions.size() && directions[index].field("dir_index", Json::Number).asInt() == direction,
                "Direction missing in atlas");
        const auto &frames = directions[index].field("frames", Json::Array).array;
        const double duration = clip->field("duration_sec", Json::Number).number;
        require(!frames.empty() && time >= 0 && time <= duration + 1e-6, "Invalid clip time: " + name);
        const auto nearest = std::min_element(frames.begin(), frames.end(), [&](const auto &a, const auto &b) {
            return std::abs(a.field("timestamp_sec", Json::Number).number - time) <
                   std::abs(b.field("timestamp_sec", Json::Number).number - time);
        });
        const auto &camera = manifest.field("camera", Json::Object).field("directions", Json::Array).array.at(index);
        Frame result;
        result.direction = direction;
        result.origin = -Vector3DotProduct(getVector(camera, "position"), getVector(camera, "forward"));
        result.time = nearest->field("timestamp_sec", Json::Number).number;
        result.page = nearest->field("page", Json::Number).asInt();
        const auto &rect = nearest->field("rect", Json::Array).array;
        require(rect.size() == 4, "Invalid atlas rectangle");
        for (size_t i = 0; i < rect.size(); ++i) result.rect[i] = rect[i].asInt();
        require(result.rect[0] >= 0 && result.rect[1] >= 0 && result.rect[2] == width && result.rect[3] == height,
                "Atlas rectangle and canvas disagree");
        return result;
    }

    const Page &page(const Frame &frame) {
        auto [it, inserted] = pages.try_emplace(frame.page);
        auto &page = it->second;
        if (inserted) {
            size_t slot = 0;
            for (const auto *name : {"color", "normal", "depth"}) {
                const auto &entries = map(name).field("pages", Json::Array).array;
                const auto entry = std::find_if(entries.begin(), entries.end(), [&](const auto &value) {
                    return value.field("index", Json::Number).asInt() == frame.page;
                });
                require(entry != entries.end(), "Atlas channel page missing");
                const int w = entry->field("width", Json::Number).asInt();
                const int h = entry->field("height", Json::Number).asInt();
                require(slot == 0 || (w == page.textures[0].width && h == page.textures[0].height),
                        "Atlas channel sizes disagree");
                page.load(slot++, folder / fs::u8path(entry->field("path", Json::String).string), w, h);
            }
        }
        require(frame.rect[0] <= page.textures[0].width - width && frame.rect[1] <= page.textures[0].height - height,
                "Atlas rectangle exceeds page");
        return page;
    }

    Texture2D exterior(const Frame &frame, const Page &source) {
        const auto key = std::make_pair(frame.page, frame.rect);
        const auto found = exteriors.find(key);
        if (found != exteriors.end()) return found->second;
        std::vector<unsigned char> mask(size_t(width) * height);
        std::vector<std::array<int, 2>> queue;
        const auto visit = [&](int x, int y) {
            if (x < 0 || y < 0 || x >= width || y >= height) return;
            auto &pixel = mask[size_t(y) * width + x];
            if (pixel || source.colorPixels[size_t(frame.rect[1] + y) * source.textures[0].width + frame.rect[0] + x].a)
                return;
            pixel = 255;
            queue.push_back({x, y});
        };
        for (int x = 0; x < width; ++x) { visit(x, 0); visit(x, height - 1); }
        for (int y = 0; y < height; ++y) { visit(0, y); visit(width - 1, y); }
        for (size_t i = 0; i < queue.size(); ++i) {
            const auto [x, y] = queue[i];
            visit(x - 1, y); visit(x + 1, y); visit(x, y - 1); visit(x, y + 1);
        }
        auto texture = LoadTextureFromImage({mask.data(), width, height, 1, PIXELFORMAT_UNCOMPRESSED_GRAYSCALE});
        configureTexture(texture);
        return exteriors.emplace(key, texture).first->second;
    }
};

struct Actor {
    Atlas &atlas;
    Frame frame;
    Asset asset;
    Vector3 anchor;
    float yaw, ground, radius, footHeight;
    int id;

    Actor(Atlas &atlas_, const Json &entry, float cameraYaw, float cameraElevation, int identifier) :
        atlas(atlas_), asset(atlas.glb), anchor(getVector(entry, "pos")), yaw(getFloat(entry, "yaw", 0)),
        ground(getFloat(entry, "ground_y", anchor.y)), radius(getFloat(entry, "contact_radius", 0.38f)), id(identifier) {
        require(std::abs(cameraElevation - atlas.elevation) < 0.001f, "Camera elevation must match atlas");
        const auto &clipName = entry.field("clip", Json::String).string;
        const double time = entry.field("time_sec", Json::Number).number;
        // 正のキャラクター yaw は +Z から +X。焼いた視点の yaw から差し引く。
        const double relative = std::fmod(std::fmod(double(cameraYaw) - yaw, 360.0) + 360.0, 360.0);
        const int direction = static_cast<int>(std::lround(relative / 45.0)) % 8;
        frame = atlas.select(clipName, direction, time);
        asset.prepare();
        asset.validateSkin();
        const auto info = clipInfo(SourceGlb(atlas.glb));
        const Animations animations(atlas.glb);
        validateClips(asset, animations, info);
        const int index = findClip(animations, clipName, [&](int i) { return info[i].name.c_str(); });
        require(index >= 0, "Clip missing in GLB: " + clipName);
        const auto &clip = animations.data[index];
        const auto found = atlas.edits.overrides.find({clipName, float(direction * 45)});
        BoneOffsets bones;
        float editYaw = 0, strength = 0;
        if (found != atlas.edits.overrides.end()) {
            const auto &edit = found->second;
            strength = edit.strength(frame.time);
            editYaw = edit.rootYaw * strength;
            for (const auto &[name, angles] : edit.namedBones) {
                int bone = 0;
                while (bone < clip.boneCount && name != clip.bones[bone].name) ++bone;
                require(bone < clip.boneCount, "Unknown bone in direction override: " + name);
                bones.emplace_back(bone, angles);
            }
        }
        const Pose pose = sampleTime(asset, clip, index, info[index],
            std::min(frame.time, info[index].duration), strength > 0 ? &bones : nullptr, strength);
        asset.model.transform = MatrixMultiply(asset.model.transform, MatrixRotateY(float(yawRadians(yaw + editYaw))));
        asset.model.transform = MatrixMultiply(asset.model.transform, MatrixTranslate(anchor.x, anchor.y, anchor.z));
        footHeight = std::numeric_limits<float>::max();
        for (const auto point : posedVertices(asset.model, pose)) footHeight = std::min(footHeight, point.y);
        require(footHeight < std::numeric_limits<float>::max(), "No posed vertices");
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
};

struct Instance { const Asset &asset; Matrix world; int id; };
struct PointLight { Vector4 positionRadius, colorIntensity; };
struct Ring { Vector3 center; float radius; Vector4 color; };

struct Scene {
    int width, height;
    float ppm, yaw, elevation;
    Vector3 focus, sun;
    std::map<fs::path, Atlas> atlases;
    std::map<fs::path, Asset> meshes;
    std::vector<Instance> instances;
    std::vector<std::unique_ptr<Actor>> actors;
    std::vector<PointLight> points;
    std::vector<Ring> rings;

    Scene(const Json &spec, const fs::path &dir) :
        width(spec.field("width", Json::Number).asInt()), height(spec.field("height", Json::Number).asInt()),
        ppm(getFloat(spec, "pixels_per_meter", 41.625f)), yaw(getFloat(spec, "camera_yaw", 0)),
        elevation(getFloat(spec, "camera_elevation", 30)), focus(getVector(spec, "target")),
        sun(Vector3Normalize(spec.find("sun") ? getVector(spec, "sun") : keyLight)) {
        const GpuInfo gpu;
        require(width > 0 && height > 0 && width <= gpu.logicalLimit(1) && height <= gpu.logicalLimit(1) &&
                ppm > 0 && std::abs(elevation) < 89 && Vector3LengthSqr(sun) > 0, "Invalid scene camera or light");
        yaw = 45.0f * std::round(yaw / 45.0f);
        const auto *root = spec.find("asset_root");
        const auto base = root ? dir / fs::u8path(spec.field("asset_root", Json::String).string) : dir;
        int nextId = 0;
        std::unordered_set<int> ids;
        const auto identifier = [&](const Json &entry) {
            ++nextId;
            const auto *value = entry.find("id");
            const int id = value ? value->asInt() : nextId;
            require(id > 0 && id <= 0xffffff && ids.insert(id).second, "Invalid or duplicate object id");
            return id;
        };
        for (const auto &entry : spec.field("instances", Json::Array).array) {
            const auto path = base / fs::u8path(entry.field("model", Json::String).string);
            auto [it, inserted] = meshes.try_emplace(path, path);
            if (inserted) it->second.prepare();
            const auto p = getVector(entry, "pos");
            const float scale = getFloat(entry, "scale", 1);
            require(scale > 0, "Instance scale must be positive");
            Matrix world = MatrixMultiply(it->second.model.transform, MatrixScale(scale, scale, scale));
            world = MatrixMultiply(world, MatrixRotateY(float(yawRadians(getFloat(entry, "rot_y", 0)))));
            world = MatrixMultiply(world, MatrixTranslate(p.x, p.y, p.z));
            instances.push_back({it->second, world, identifier(entry)});
        }
        for (const auto &entry : spec.field("actors", Json::Array).array) {
            const auto path = base / fs::u8path(entry.field("manifest", Json::String).string);
            auto [it, inserted] = atlases.try_emplace(path, path, base);
            actors.push_back(std::make_unique<Actor>(it->second, entry, yaw, elevation, identifier(entry)));
        }
        if (spec.find("points")) for (const auto &entry : spec.field("points", Json::Array).array) {
            const auto p = getVector(entry, "pos"), c = getVector(entry, "color");
            const float radius = getFloat(entry, "radius", 2), power = getFloat(entry, "power", 0.5f);
            require(points.size() < 4 && radius > 0 && power >= 0 && c.x >= 0 && c.y >= 0 && c.z >= 0,
                    "Invalid point light (max 4)");
            points.push_back({{p.x, p.y, p.z, radius}, {c.x, c.y, c.z, std::min(power, 1.0f)}});
        }
        if (spec.find("rings")) for (const auto &entry : spec.field("rings", Json::Array).array) {
            const auto p = getVector(entry, "pos"), c = getVector(entry, "color");
            const float radius = getFloat(entry, "radius", 1), alpha = getFloat(entry, "alpha", 0.8f);
            require(radius > 0 && alpha >= 0 && alpha <= 1, "Invalid VFX ring");
            rings.push_back({p, radius, {c.x, c.y, c.z, alpha}});
        }
    }

    CameraMatrices camera() const {
        const float a = float(yawRadians(yaw)), e = float(yawRadians(elevation));
        return {focus, {std::sin(a) * std::cos(e), std::sin(e), std::cos(a) * std::cos(e)}, 20,
                float(width) / (2 * ppm), float(height) / (2 * ppm), 60};
    }
};

struct SunTarget {
    RenderTexture target{};
    static constexpr int size = 2048;
    explicit SunTarget(const GL &gl) {
        const PassState saved(gl);
        target.id = rlLoadFramebuffer();
        target.texture.width = target.texture.height = size;
        target.depth = {rlLoadTextureDepth(size, size, false), size, size, 1, 0};
        rlFramebufferAttach(target.id, target.depth.id, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0);
        gl.framebuffer(0x8D40, target.id);
        glDrawBuffer(GL_NONE);
        glReadBuffer(GL_NONE);
        gl.texture(7, target.depth.id);
        gl.active(texture0 + 7);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, 0x812F); // GL_CLAMP_TO_EDGE
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, 0x812F);
        if (!rlFramebufferComplete(target.id)) {
            rlUnloadFramebuffer(target.id);
            throw std::runtime_error("Incomplete sun depth framebuffer");
        }
    }
    ~SunTarget() { rlUnloadFramebuffer(target.id); }
};

Vector3 idColor(int id) {
    return {float(id & 255) / 255, float((id >> 8) & 255) / 255, float((id >> 16) & 255) / 255};
}

int drawAsset(const Asset &asset, Matrix world, Program &program, bool skin, int id) {
    if (id) program.set("objectColor", idColor(id));
    for (int i = 0; i < asset.model.meshCount; ++i) {
        const auto &mesh = asset.model.meshes[i];
        program.set("useSkinning", int(skin && mesh.boneIds));
        Material material = asset.model.materials[asset.model.meshMaterial[i]];
        material.shader = program.shader;
        DrawMesh(mesh, material, world);
    }
    return asset.model.meshCount;
}

struct Quad {
    Mesh mesh = GenMeshPlane(1, 1, 1, 1);
    Material material = LoadMaterialDefault();
    ~Quad() {
        material.shader = {rlGetShaderIdDefault(), rlGetShaderLocsDefault()};
        material.maps[MATERIAL_MAP_ALBEDO].texture = {};
        UnloadMaterial(material);
        UnloadMesh(mesh);
    }
    void draw(Shader shader, Texture2D albedo = {}) {
        material.shader = shader;
        material.maps[MATERIAL_MAP_ALBEDO].texture = albedo;
        DrawMesh(mesh, material, MatrixIdentity());
    }
};

struct DrawCounts { int terrain = 0, actors = 0, sprites = 0, shadow = 0, contact = 0, vfx = 0; };

struct Renderer {
    const Settings &settings;
    Scene &scene;
    GL gl;
    Target cameraTarget;
    SunTarget sunTarget;
    Program terrain, sprite, depth, effect;
    Quad quad;
    CameraMatrices camera, sun;
    DrawCounts calls;

    Renderer(Scene &s, const Settings &options) : settings(options), scene(s),
        cameraTarget(s.width, s.height), sunTarget(gl),
        terrain(options.shaders, "sprite_bake.vs", "hd2d_terrain.fs"),
        sprite(options.shaders, "hd2d_sprite.vs", "hd2d_sprite.fs"),
        depth(options.shaders, "sprite_bake.vs", "hd2d_shadow.fs"),
        effect(options.shaders, "hd2d_effect.vs", "hd2d_effect.fs"),
        camera(s.camera()), sun(s.focus, s.sun, 30, shadowSpan(s), shadowSpan(s), 70) {}

    static float shadowSpan(const Scene &s) {
        return std::max(5.0f, float(std::max(s.width, s.height)) / s.ppm * 0.9f);
    }

    void lightPass() {
        const PassState state(gl);
        beginPass(gl, sunTarget.target, sun);
        glClear(GL_DEPTH_BUFFER_BIT);
        if (settings.terrainShadows) for (const auto &item : scene.instances)
            calls.shadow += drawAsset(item.asset, item.world, depth, false, 0);
        if (settings.shadow == "proxy" || settings.shadow == "both") for (const auto &actor : scene.actors)
            calls.shadow += drawAsset(actor->asset, actor->asset.model.transform, depth, true, 0);
    }

    void lighting(Program &program) {
        program.set("receiveShadow", int(settings.receiving));
        program.set("lightViewProj", sun.vp);
        program.set("sunDepth", 7);
        program.set("dirLight", scene.sun);
        program.set("dirColor", Vector3{1, 1, 1});
        program.set("diagnostic", int(settings.diagnostic));
        program.set("pointCount", static_cast<int>(scene.points.size()));
        if (!scene.points.empty()) {
            std::array<Vector4, 4> positions{}, colors{};
            for (size_t i = 0; i < scene.points.size(); ++i) {
                positions[i] = scene.points[i].positionRadius;
                colors[i] = scene.points[i].colorIntensity;
            }
            const int count = static_cast<int>(scene.points.size());
            SetShaderValueV(program.shader, program.loc("pointPositionRadius[0]"), positions.data(), SHADER_UNIFORM_VEC4, count);
            SetShaderValueV(program.shader, program.loc("pointColorIntensity[0]"), colors.data(), SHADER_UNIFORM_VEC4, count);
        }
        gl.texture(7, sunTarget.target.depth.id);
    }

    void drawSprites() {
        glDisable(GL_CULL_FACE);
        lighting(sprite);
        sprite.set("camRight", camera.right);
        sprite.set("camUp", camera.up);
        sprite.set("camForward", camera.forward);
        sprite.set("sceneViewProj", camera.vp);
        sprite.set("trueDepth", int(settings.depthMode == "true"));
        sprite.set("normalTex", 4);
        sprite.set("depthTex", 5);
        sprite.set("outsideTex", 6);
        for (const auto &actor : scene.actors) {
            auto &atlas = actor->atlas;
            const auto &frame = actor->frame;
            const auto &page = atlas.page(frame);
            const auto exterior = atlas.exterior(frame, page);
            gl.texture(4, page.textures[1].id);
            gl.texture(5, page.textures[2].id);
            gl.texture(6, exterior.id);
            sprite.set("anchorWorld", actor->anchor);
            const auto [x, y, w, h] = frame.rect;
            sprite.set("cellRect", Vector4{float(x), float(y), float(w), float(h)});
            sprite.set("depthNear", atlas.nearDepth);
            sprite.set("depthFar", atlas.farDepth);
            sprite.set("depthOrigin", frame.origin);
            sprite.set("ppm", atlas.ppm);
            sprite.set("pivot", atlas.pivot);
            sprite.set("objectColor", idColor(actor->id));
            quad.draw(sprite.shader, page.textures[0]);
            ++calls.sprites;
        }
        glEnable(GL_CULL_FACE);
    }

    void drawEffect(Vector3 center, float radiusX, float radiusZ, Vector4 color, bool ring) {
        effect.set("center", center);
        effect.set("axisX", Vector3{radiusX, 0, 0});
        effect.set("axisZ", Vector3{0, 0, radiusZ});
        effect.set("tint", color);
        effect.set("ring", int(ring));
        quad.draw(effect.shader);
    }

    void transparentPass() {
        const PassState state(gl);
        glEnable(GL_DEPTH_TEST);
        glDepthMask(GL_FALSE);
        glEnable(GL_BLEND);
        glDisable(GL_CULL_FACE);
        gl.blendEquation(funcAdd, funcAdd);
        effect.set("sceneViewProj", camera.vp);
        if (!settings.diagnostic && (settings.shadow == "contact" || settings.shadow == "both")) {
            gl.blend(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_ZERO, GL_ONE);
            for (const auto &actor : scene.actors) {
                const float height = std::max(0.0f, actor->footHeight - actor->ground);
                const float scale = 1 / (1 + 1.7f * height);
                const auto p = actor->anchor;
                drawEffect({p.x, actor->ground + 0.003f, p.z}, actor->radius * scale, actor->radius * 0.84f * scale,
                           {0.066f, 0.037f, 0.096f, 0.54f * scale}, false);
                ++calls.contact;
            }
        }
        if (settings.vfx) {
            gl.blend(GL_SRC_ALPHA, GL_ONE, GL_ZERO, GL_ONE);
            for (const auto &ring : scene.rings) {
                drawEffect(ring.center, ring.radius, ring.radius, ring.color, true);
                ++calls.vfx;
            }
        }
    }

    void prepareSprites() {
        if (settings.render != "sprite") return;
        for (const auto &actor : scene.actors) {
            auto &atlas = actor->atlas;
            atlas.exterior(actor->frame, atlas.page(actor->frame));
        }
    }

    void cameraPass(std::vector<Color> &rgba, std::vector<float> &depthPixels) {
        const PassState state(gl);
        beginPass(gl, cameraTarget.texture, camera);
        if (settings.diagnostic) glClearColor(0, 0, 0, 0);
        else glClearColor(0.079f, 0.092f, 0.137f, 1);
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
        lighting(terrain);
        for (const auto &item : scene.instances)
            calls.terrain += drawAsset(item.asset, item.world, terrain, false, item.id);
        if (settings.render == "3d") {
            for (const auto &actor : scene.actors)
                calls.actors += drawAsset(actor->asset, actor->asset.model.transform, terrain, true, actor->id);
        } else drawSprites();
        transparentPass();
        glReadPixels(0, 0, scene.width, scene.height, GL_RGBA, GL_UNSIGNED_BYTE, rgba.data());
        if (!depthPixels.empty()) glReadPixels(0, 0, scene.width, scene.height, GL_DEPTH_COMPONENT, GL_FLOAT, depthPixels.data());
    }
};

template<class T> void flipRows(std::vector<T> &pixels, int width, int height) {
    for (int y = 0; y < height / 2; ++y) {
        const auto first = pixels.begin() + size_t(y) * width;
        std::swap_ranges(first, first + width, pixels.begin() + size_t(height - y - 1) * width);
    }
}

void capture(const Settings &settings) {
    Window window;
    SetTraceLogLevel(LOG_ERROR);
    glDisable(GL_DITHER);
    const auto start = std::chrono::steady_clock::now();
    const auto spec = JsonReader(readText(settings.spec)).parse();
    Scene scene(spec, fs::absolute(settings.spec).parent_path());
    for (const auto &[x, y] : settings.probes)
        require(x >= 0 && y >= 0 && x < scene.width && y < scene.height, "Probe lies outside capture");
    Renderer renderer(scene, settings);
    renderer.prepareSprites();
    const auto prepared = std::chrono::steady_clock::now();
    const size_t count = size_t(scene.width) * scene.height;
    std::vector<Color> color(count);
    std::vector<float> depths(settings.depth.empty() && settings.probes.empty() ? 0 : count);
    renderer.lightPass();
    renderer.cameraPass(color, depths);
    const auto rendered = std::chrono::steady_clock::now();
    require(glGetError() == GL_NO_ERROR, "OpenGL error during capture");
    flipRows(color, scene.width, scene.height);
    if (!depths.empty()) flipRows(depths, scene.width, scene.height);
    if (settings.out.has_parent_path()) fs::create_directories(settings.out.parent_path());
    require(ExportImage({color.data(), scene.width, scene.height, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8},
                        settings.out.u8string().c_str()), "Cannot export capture PNG");
    if (!settings.depth.empty()) {
        if (settings.depth.has_parent_path()) fs::create_directories(settings.depth.parent_path());
        std::ofstream stream(settings.depth, std::ios::binary);
        require(bool(stream.write(reinterpret_cast<const char *>(depths.data()),
                                  static_cast<std::streamsize>(depths.size() * sizeof(float)))), "Cannot export depth buffer");
    }

    const auto &calls = renderer.calls;
    std::ostringstream log;
    log << std::setprecision(17) << "{\"gpu_info\":" << GpuInfo() << ",\"width\":" << scene.width
        << ",\"height\":" << scene.height << ",\"render_mode\":" << quoted(settings.render)
        << ",\"depth_mode\":" << quoted(settings.depthMode) << ",\"shadow_mode\":" << quoted(settings.shadow)
        << ",\"camera_yaw\":" << scene.yaw << ",\"prepare_ms\":"
        << std::chrono::duration<double, std::milli>(prepared - start).count() << ",\"draw_and_readback_ms\":"
        << std::chrono::duration<double, std::milli>(rendered - prepared).count()
        << ",\"draw_calls\":{\"terrain\":" << calls.terrain << ",\"actors_3d\":" << calls.actors
        << ",\"sprites\":" << calls.sprites << ",\"shadow\":" << calls.shadow << ",\"contact\":" << calls.contact
        << ",\"vfx\":" << calls.vfx << "},\"actors\":[";
    bool first = true;
    for (const auto &actor : scene.actors) {
        if (!first) log << ',';
        first = false;
        const auto ndc = Vector3Transform(actor->anchor, renderer.camera.vp);
        log << "{\"id\":" << actor->id << ",\"direction\":" << actor->frame.direction
            << ",\"timestamp_sec\":" << actor->frame.time << ",\"bake_origin_depth\":" << actor->frame.origin
            << ",\"foot_y\":" << actor->footHeight << ",\"anchor_screen\":["
            << (ndc.x * 0.5 + 0.5) * scene.width - 0.5 << ',' << (0.5 - ndc.y * 0.5) * scene.height - 0.5 << "]}";
    }
    log << "],\"probes\":[";
    first = true;
    for (const auto &[x, y] : settings.probes) {
        if (!first) log << ',';
        first = false;
        const size_t i = size_t(y) * scene.width + x;
        const auto c = color[i];
        log << "{\"x\":" << x << ",\"y\":" << y << ",\"rgba\":[" << int(c.r) << ',' << int(c.g)
            << ',' << int(c.b) << ',' << int(c.a) << "],\"depth\":" << depths[i] << '}';
    }
    log << "]}\n";
    writeJson(settings.telemetry, log);
    std::cout << "GL_RENDERER: " << glGetString(GL_RENDERER) << '\n';
}

#include "hd2d_p4_pipeline.inl"
#include "hd2d_interactive.inl"

} // namespace hd2d

int wmain(int argc, wchar_t **argv) {
    try {
        if (argc == 1 || (argc == 2 && std::wstring_view(argv[1]) == L"--help")) {
            std::cout << "hd2d_scene_viewer --scene-spec scene.json --out frame.png\n"
                         "  [--render-mode sprite|3d] [--depth-mode true|flat]\n"
                         "  [--shadow-mode none|contact|proxy|both] [--no-terrain-shadow] [--no-receive-shadow]\n"
                         "  [--telemetry frame.json] [--probe x,y] [--depth-out frame.f32]\n"
                         "  [--diagnostic] [--no-vfx] [--shader-dir directory]\n"
                         "hd2d_scene_viewer --gpu-info\n";
            return argc == 1 ? 2 : 0;
        }
        if (argc == 2 && std::wstring_view(argv[1]) == L"--gpu-info") {
            Window context;
            std::cout << GpuInfo() << '\n';
            return 0;
        }
        const auto settings = hd2d::parseSettings(argc, argv);
        if (settings.interactive) hd2d::runInteractive(settings);
        else if (settings.resolution.empty()) hd2d::capture(settings);
        else hd2d::runP4(settings);
        return 0;
    } catch (const std::exception &error) {
        std::cerr << "hd2d_scene_viewer: " << error.what() << '\n';
        return 1;
    }
}
