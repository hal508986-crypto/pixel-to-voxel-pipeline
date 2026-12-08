// HD-2D 敵 & VFX ビューワー（クォータービュー 1280x720・固定仰角 30°）。
// enemy_catalog.json を正本として、焼き込み済みマルチページ・アトラス（color/normal/depth）の敵を
// 深度書き込み付きスプライトで描き、任意回転・3D GLB 参照・VFX 同期再生・動的 VFX ポイントライトを検査する。
#define SPRITE_BAKER_LIBRARY
#include "sprite_baker.cpp"
#include <memory>
#include <set>

#ifdef HD2D_REQUEST_DGPU
extern "C" {
__declspec(dllexport) unsigned long NvOptimusEnablement = 1;
__declspec(dllexport) int AmdPowerXpressRequestHighPerformance = 1;
}
#endif

namespace ev {

constexpr int kWidth = 1280, kHeight = 720;
constexpr float kPi = 3.14159265358979f;
constexpr double kStep = 1.0 / 12.0;

// ---------------------------------------------------------------------------------------------
// 基本ユーティリティ
// ---------------------------------------------------------------------------------------------

std::string readText(const fs::path &path) {
    std::ifstream input(path, std::ios::binary);
    require(bool(input), "Cannot read " + path.u8string());
    return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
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

template<class T> T glFunction(const char *name) {
    using Resolve = PROC (WINAPI *)(LPCSTR);
    const auto entry = GetProcAddress(GetModuleHandleW(L"opengl32.dll"), "wglGetProcAddress");
    require(entry != nullptr, "Missing wglGetProcAddress");
    Resolve resolve;
    static_assert(sizeof(resolve) == sizeof(entry));
    std::memcpy(&resolve, &entry, sizeof(resolve));
    const auto address = resolve(name);
    require(address != nullptr, std::string("Missing OpenGL function ") + name);
    T result;
    static_assert(sizeof(result) == sizeof(address));
    std::memcpy(&result, &address, sizeof(result));
    return result;
}

constexpr GLenum kTexture0 = 0x84C0;

struct GL {
    using Active = void (APIENTRY *)(GLenum);
    Active active = glFunction<Active>("glActiveTexture");
    void texture(int unit, GLuint id) const {
        active(kTexture0 + static_cast<GLenum>(unit));
        glBindTexture(GL_TEXTURE_2D, id);
        active(kTexture0);
    }
};

void configureTexture(Texture2D texture) {
    require(IsTextureValid(texture), "Invalid texture");
    SetTextureFilter(texture, TEXTURE_FILTER_POINT);
    SetTextureWrap(texture, TEXTURE_WRAP_CLAMP);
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
    Program(const Program &) = delete;
    Program &operator=(const Program &) = delete;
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

struct Quad {
    Mesh mesh = GenMeshPlane(1, 1, 1, 1);
    Material material = LoadMaterialDefault();
    Quad() = default;
    Quad(const Quad &) = delete;
    Quad &operator=(const Quad &) = delete;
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

struct SceneCamera {
    Vector3 position{}, forward{}, right{}, up{};
    Matrix view{}, projection{}, vp{};
    SceneCamera(Vector3 at, Vector3 towardCamera, float distance, float halfWidth, float halfHeight, float farPlane) {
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

float hash01(unsigned i, unsigned salt = 0) {
    unsigned x = i * 747796405u + salt * 2891336453u + 1u;
    x = ((x >> ((x >> 28) + 4)) ^ x) * 277803737u;
    x = (x >> 22) ^ x;
    return float(x & 0xFFFFFFu) / 16777216.0f;
}

float smooth(float a, float b, float x) {
    const float t = std::clamp((x - a) / (b - a), 0.0f, 1.0f);
    return t * t * (3 - 2 * t);
}

float frac(float x) { return x - std::floor(x); }

float easeOut(float t) { t = std::clamp(t, 0.0f, 1.0f); return 1 - (1 - t) * (1 - t); }

Color mixColor(Color a, Color b, float t, float alpha = 1) {
    t = std::clamp(t, 0.0f, 1.0f);
    const auto channel = [&](unsigned char x, unsigned char y) { return static_cast<unsigned char>(x + (y - x) * t + 0.5f); };
    return {channel(a.r, b.r), channel(a.g, b.g), channel(a.b, b.b),
            static_cast<unsigned char>(std::clamp(alpha, 0.0f, 1.0f) * 255 + 0.5f)};
}

Vector3 rotateYaw(Vector3 v, float yawDeg) {
    const float a = yawDeg * kPi / 180.0f, c = std::cos(a), s = std::sin(a);
    return {v.x * c + v.z * s, v.y, -v.x * s + v.z * c};
}

float wrap360(float degrees) {
    degrees = std::fmod(degrees, 360.0f);
    return degrees < 0 ? degrees + 360.0f : degrees;
}

// ---------------------------------------------------------------------------------------------
// 設定
// ---------------------------------------------------------------------------------------------

enum class Mode { Sprite, Hybrid, Model };

const char *modeLabel(Mode mode) {
    return mode == Mode::Sprite ? "HD-2D SPRITE" : mode == Mode::Hybrid ? "HYBRID" : "3D GLB";
}

struct Settings {
    fs::path catalog = "outputs/enemies_hd2d/enemy_catalog.json", assetRoot, shaders, out;
    std::string enemy = "blackflame_dragon", clip;
    Mode mode = Mode::Sprite;
    float yaw = 0;
    double time = 0;
    bool timeGiven = false, vfx = true, torch = false, hud = true, turntable = false, vsync = true;
    int zoom = 0, autoCloseFrames = 0;
    std::string smokeKeys;
};

bool parseFlag(const std::string &value) {
    require(value == "0" || value == "1" || value == "true" || value == "false", "Expected 0|1|true|false");
    return value == "1" || value == "true";
}

Settings parseSettings(int argc, wchar_t **argv) {
    Settings s;
    for (int i = 1; i < argc;) {
        const auto key = fs::path(argv[i++]).u8string();
        require(i < argc, "Missing value for " + key);
        const fs::path value(argv[i++]);
        const auto text = value.u8string();
        if (key == "--catalog") s.catalog = value;
        else if (key == "--asset-root") s.assetRoot = value;
        else if (key == "--shader-dir") s.shaders = value;
        else if (key == "--enemy") s.enemy = text;
        else if (key == "--clip") s.clip = text;
        else if (key == "--yaw") s.yaw = number(text);
        else if (key == "--time") { s.time = number(text); s.timeGiven = true; }
        else if (key == "--mode") {
            require(text == "sprite" || text == "hybrid" || text == "3d", "Expected --mode sprite|hybrid|3d");
            s.mode = text == "sprite" ? Mode::Sprite : text == "hybrid" ? Mode::Hybrid : Mode::Model;
        }
        else if (key == "--vfx") s.vfx = parseFlag(text);
        else if (key == "--torch") s.torch = parseFlag(text);
        else if (key == "--hud") s.hud = parseFlag(text);
        else if (key == "--turntable") s.turntable = parseFlag(text);
        else if (key == "--vsync") s.vsync = parseFlag(text);
        else if (key == "--zoom") s.zoom = integer(text);
        else if (key == "--out") s.out = value;
        else if (key == "--auto-close-frames") s.autoCloseFrames = integer(text);
        else if (key == "--smoke-keys") s.smokeKeys = text;
        else throw std::runtime_error("Unknown option: " + key);
    }
    require(s.zoom >= 0 && s.zoom <= 8 && s.autoCloseFrames >= 0, "Invalid --zoom or --auto-close-frames");
    if (s.shaders.empty()) {
        std::wstring executable(32768, L'\0');
        const DWORD length = GetModuleFileNameW(nullptr, executable.data(), static_cast<DWORD>(executable.size()));
        require(length > 0 && length < executable.size(), "Cannot resolve executable directory");
        executable.resize(length);
        auto directory = fs::path(executable).parent_path();
        for (;;) {
            if (fs::is_regular_file(directory / "shaders/hd2d_enemy_sprite.fs")) { s.shaders = directory / "shaders"; break; }
            require(directory != directory.parent_path(), "Cannot resolve HD-2D enemy shader directory");
            directory = directory.parent_path();
        }
    }
    s.catalog = fs::absolute(s.catalog);
    if (s.assetRoot.empty()) s.assetRoot = s.catalog.parent_path().parent_path().parent_path();
    return s;
}

// ---------------------------------------------------------------------------------------------
// カタログ
// ---------------------------------------------------------------------------------------------

struct ExtraLight {
    std::string bone;
    Vector3 offset{0, 1.1f, 0.4f}, color{1, 1, 1};
    float intensity = 1, radius = 2, flicker = 0;
};

struct Fx {
    std::string kind, id, manifest, preset, attachBone, lightBone;
    double trigger = 0, duration = 1;
    Vector3 offset{}, aim{0, 0, 1}, lightOffset{}, lightColor{1, 1, 1};
    bool hasLightOffset = false, additive = false;
    float scale = 1, intensity = 1, radius = 2, flicker = 0;
    float chargeEnd = 0.25f, sprayEnd = 0.78f, ringRadius = 1.85f;
    int count = 6;
    std::vector<ExtraLight> extra;
};

struct ClipDef {
    std::string name;
    double duration = 1;
    bool loop = true;
    std::vector<Fx> fx;
};

struct EnemyDef {
    std::string id, name, category;
    fs::path manifest, glb;
    int canvasW = 0, canvasH = 0, pages = 0;
    Vector2 pivot{};
    std::vector<ClipDef> clips;
    bool boss() const { return category == "boss"; }
};

Vector3 colorVector(const Json &array) {
    require(array.kind == Json::Array && array.array.size() == 3, "Expected an RGB triple");
    return {array.array[0].asFloat() / 255.0f, array.array[1].asFloat() / 255.0f, array.array[2].asFloat() / 255.0f};
}

float optFloat(const Json &entry, const char *key, float fallback) {
    const auto *value = entry.find(key);
    return value && value->kind == Json::Number ? value->asFloat() : fallback;
}

std::string optString(const Json &entry, const char *key) {
    const auto *value = entry.find(key);
    return value && value->kind == Json::String ? value->string : std::string();
}

Fx parseFx(const Json &entry) {
    Fx fx;
    fx.kind = entry.field("kind", Json::String).string;
    fx.id = entry.field("vfx_id", Json::String).string;
    fx.manifest = optString(entry, "vfx_manifest_path");
    fx.preset = entry.field("preset_type", Json::String).string;
    fx.trigger = entry.field("trigger_time_sec", Json::Number).number;
    fx.duration = entry.field("duration_sec", Json::Number).number;
    fx.offset = jsonVector(entry.field("offset_local_xyz", Json::Array));
    fx.scale = optFloat(entry, "scale", 1.0f);
    fx.additive = entry.field("blend_mode", Json::String).string == "additive";
    fx.lightColor = colorVector(entry.field("light_color_rgb", Json::Array));
    fx.intensity = entry.field("light_intensity", Json::Number).asFloat();
    fx.radius = entry.field("light_radius", Json::Number).asFloat();
    fx.attachBone = optString(entry, "attach_bone");
    fx.lightBone = optString(entry, "light_attach_bone");
    fx.flicker = optFloat(entry, "flicker_hz", 0);
    fx.chargeEnd = optFloat(entry, "charge_end_frac", 0.25f);
    fx.sprayEnd = optFloat(entry, "spray_end_frac", 0.78f);
    fx.ringRadius = optFloat(entry, "ring_radius_m", 1.85f);
    if (const auto *count = entry.find("count")) fx.count = count->asInt();
    if (const auto *aim = entry.find("aim_local_xyz")) fx.aim = jsonVector(*aim);
    if (const auto *offset = entry.find("light_offset_local_xyz")) { fx.lightOffset = jsonVector(*offset); fx.hasLightOffset = true; }
    if (const auto *extras = entry.find("additional_lights")) for (const auto &item : extras->array) {
        ExtraLight light;
        light.bone = optString(item, "attach_bone");
        if (const auto *offset = item.find("offset_local_xyz")) light.offset = jsonVector(*offset);
        light.color = colorVector(item.field("color_rgb", Json::Array));
        light.intensity = item.field("intensity", Json::Number).asFloat();
        light.radius = item.field("radius_m", Json::Number).asFloat();
        light.flicker = optFloat(item, "flicker_hz", 0);
        fx.extra.push_back(light);
    }
    return fx;
}

std::vector<EnemyDef> loadCatalog(const fs::path &path, const fs::path &assetRoot) {
    const auto root = JsonReader(readText(path)).parse();
    require(root.field("ppm", Json::Number).asFloat() == 41.625f && root.field("elevation", Json::Number).asFloat() == 30.0f,
            "Catalog camera does not match the viewer (ppm 41.625, elevation 30)");
    std::vector<EnemyDef> enemies;
    for (const auto &entry : root.field("enemies", Json::Array).array) {
        EnemyDef e;
        e.id = entry.field("id", Json::String).string;
        e.name = optString(entry, "display_name");
        e.category = optString(entry, "category");
        e.manifest = path.parent_path() / fs::u8path(entry.field("manifest_path", Json::String).string);
        e.glb = assetRoot / fs::u8path(entry.field("source_glb", Json::String).string);
        e.canvasW = entry.field("canvas_width", Json::Number).asInt();
        e.canvasH = entry.field("canvas_height", Json::Number).asInt();
        e.pages = entry.field("atlas_pages", Json::Number).asInt();
        const auto &pivot = entry.field("pivot_xy", Json::Array).array;
        require(pivot.size() == 2, "Invalid pivot");
        e.pivot = {pivot[0].asFloat(), pivot[1].asFloat()};
        for (const auto &clip : entry.field("clips", Json::Array).array) {
            ClipDef c;
            c.name = clip.field("name", Json::String).string;
            c.duration = clip.field("duration_sec", Json::Number).number;
            c.loop = clip.field("loop", Json::Bool).boolean;
            for (const auto &fx : clip.field("vfx", Json::Array).array) c.fx.push_back(parseFx(fx));
            e.clips.push_back(std::move(c));
        }
        require(!e.clips.empty(), "Enemy has no clips: " + e.id);
        enemies.push_back(std::move(e));
    }
    require(!enemies.empty(), "Empty enemy catalog");
    return enemies;
}

// ---------------------------------------------------------------------------------------------
// マルチページ・スプライトアトラス（敵本体 / 焼き込み VFX 共通）
// ---------------------------------------------------------------------------------------------

struct SpriteAtlas {
    struct Cell { int page = 0; std::array<int, 4> rect{}; double time = 0; };
    struct Clip { std::string name; double duration = 1; bool loop = false; std::array<std::vector<Cell>, 8> dirs; };
    struct Page { std::array<Texture2D, 3> tex{}; std::vector<unsigned char> alpha; int w = 0, h = 0; };

    fs::path folder;
    float ppm = 41.625f, nearDepth = 0, farDepth = 1;
    Vector2 pivot{};
    int cw = 0, ch = 0;
    std::array<float, 8> origin{};
    std::vector<Clip> clips;
    std::vector<Page> pages;
    std::map<std::pair<int, std::array<int, 4>>, Texture2D> exteriors;

    explicit SpriteAtlas(const fs::path &manifestPath) : folder(manifestPath.parent_path()) {
        const auto m = JsonReader(readText(manifestPath)).parse();
        ppm = m.field("ppm", Json::Number).asFloat();
        cw = m.field("canvas_width", Json::Number).asInt();
        ch = m.field("canvas_height", Json::Number).asInt();
        const auto &p = m.field("pivot_xy", Json::Array).array;
        require(p.size() == 2 && ppm > 0 && cw > 0 && ch > 0, "Invalid atlas geometry");
        pivot = {p[0].asFloat(), p[1].asFloat()};
        const auto &maps = m.field("maps", Json::Object);
        const auto &depth = maps.field("depth", Json::Object);
        nearDepth = depth.field("depth_near", Json::Number).asFloat();
        farDepth = depth.field("depth_far", Json::Number).asFloat();
        require(depth.field("encoding", Json::String).string == "rg8_u16_be" && farDepth > nearDepth,
                "Unsupported depth encoding");
        require(m.field("direction_convention", Json::Object).field("semantics", Json::String).string ==
                "camera_azimuth_not_screen_facing", "Unsupported direction convention");
        const auto &dirs = m.field("camera", Json::Object).field("directions", Json::Array).array;
        require(dirs.size() == 8, "Expected eight baked directions");
        for (size_t i = 0; i < 8; ++i)
            origin[i] = -Vector3DotProduct(jsonVector(dirs[i].field("position", Json::Array)),
                                           jsonVector(dirs[i].field("forward", Json::Array)));
        for (const auto &entry : m.field("clips", Json::Array).array) {
            Clip clip;
            clip.name = entry.field("name", Json::String).string;
            clip.duration = entry.field("duration_sec", Json::Number).number;
            clip.loop = entry.field("loop", Json::Bool).boolean;
            for (const auto &direction : entry.field("directions", Json::Array).array) {
                const int index = direction.field("dir_index", Json::Number).asInt();
                require(index >= 0 && index < 8, "Invalid direction index");
                for (const auto &frame : direction.field("frames", Json::Array).array) {
                    Cell cell;
                    cell.page = frame.field("page", Json::Number).asInt();
                    cell.time = frame.field("timestamp_sec", Json::Number).number;
                    const auto &rect = frame.field("rect", Json::Array).array;
                    require(rect.size() == 4, "Invalid atlas rectangle");
                    for (size_t k = 0; k < 4; ++k) cell.rect[k] = rect[k].asInt();
                    require(cell.rect[2] == cw && cell.rect[3] == ch, "Atlas rectangle and canvas disagree");
                    clip.dirs[size_t(index)].push_back(cell);
                }
            }
            for (const auto &list : clip.dirs) require(!list.empty(), "Missing atlas direction in " + clip.name);
            clips.push_back(std::move(clip));
        }
        const auto &colorPages = maps.field("color", Json::Object).field("pages", Json::Array).array;
        pages.resize(colorPages.size());
        size_t slot = 0;
        for (const auto *name : {"color", "normal", "depth"}) {
            const auto *map = maps.find(name);
            if (map) {
                const auto &entries = map->field("pages", Json::Array).array;
                require(entries.size() == pages.size(), "Atlas channel page count mismatch");
                for (const auto &entry : entries) {
                    const size_t index = size_t(entry.field("index", Json::Number).asInt());
                    require(index < pages.size(), "Atlas page index out of range");
                    loadPage(pages[index], slot, folder / fs::u8path(entry.field("path", Json::String).string),
                             entry.field("width", Json::Number).asInt(), entry.field("height", Json::Number).asInt());
                }
            }
            ++slot;
        }
    }
    SpriteAtlas(const SpriteAtlas &) = delete;
    SpriteAtlas &operator=(const SpriteAtlas &) = delete;
    ~SpriteAtlas() {
        for (const auto &entry : exteriors) UnloadTexture(entry.second);
        for (auto &page : pages) for (auto texture : page.tex) if (texture.id) UnloadTexture(texture);
    }

    static void loadPage(Page &page, size_t slot, const fs::path &path, int width, int height) {
        Image image = LoadImage(path.u8string().c_str());
        struct Guard { Image &image; ~Guard() { UnloadImage(image); } } guard{image};
        require(IsImageValid(image) && image.width == width && image.height == height,
                "Invalid atlas page: " + path.u8string());
        if (image.format != PIXELFORMAT_UNCOMPRESSED_R8G8B8A8) ImageFormat(&image, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8);
        if (slot == 0) {
            page.w = width;
            page.h = height;
            page.alpha.resize(size_t(width) * height);
            const auto *pixels = static_cast<const unsigned char *>(image.data);
            for (size_t i = 0; i < page.alpha.size(); ++i) page.alpha[i] = pixels[i * 4 + 3];
        }
        page.tex[slot] = LoadTextureFromImage(image);
        configureTexture(page.tex[slot]);
    }

    const Clip *find(const std::string &name) const {
        for (const auto &clip : clips) if (clip.name == name) return &clip;
        return nullptr;
    }

    Cell select(const Clip &clip, int direction, double time) const {
        const auto &frames = clip.dirs[size_t(direction)];
        return *std::min_element(frames.begin(), frames.end(), [&](const Cell &a, const Cell &b) {
            return std::abs(a.time - time) < std::abs(b.time - time);
        });
    }

    // 外周から連結する透明画素 = 縁取りを描いてよい「外側」（内部の穴は縁取らない）。
    Texture2D exterior(const Cell &cell) {
        const auto key = std::make_pair(cell.page, cell.rect);
        const auto found = exteriors.find(key);
        if (found != exteriors.end()) return found->second;
        const auto &page = pages[size_t(cell.page)];
        std::vector<unsigned char> mask(size_t(cw) * ch);
        std::vector<std::array<int, 2>> queue;
        const auto visit = [&](int x, int y) {
            if (x < 0 || y < 0 || x >= cw || y >= ch) return;
            auto &pixel = mask[size_t(y) * cw + x];
            if (pixel || page.alpha[size_t(cell.rect[1] + y) * page.w + cell.rect[0] + x]) return;
            pixel = 255;
            queue.push_back({x, y});
        };
        for (int x = 0; x < cw; ++x) { visit(x, 0); visit(x, ch - 1); }
        for (int y = 0; y < ch; ++y) { visit(0, y); visit(cw - 1, y); }
        for (size_t i = 0; i < queue.size(); ++i) {
            const auto [x, y] = queue[i];
            visit(x - 1, y); visit(x + 1, y); visit(x, y - 1); visit(x, y + 1);
        }
        auto texture = LoadTextureFromImage({mask.data(), cw, ch, 1, PIXELFORMAT_UNCOMPRESSED_GRAYSCALE});
        configureTexture(texture);
        return exteriors.emplace(key, texture).first->second;
    }
};

// ---------------------------------------------------------------------------------------------
// 3D GLB リグ（3D / Hybrid 参照描画とボーン位置の取得）
// ---------------------------------------------------------------------------------------------

struct Rig {
    std::unique_ptr<Asset> asset;
    std::unique_ptr<Animations> animations;
    std::vector<ClipInfo> info;

    explicit Rig(const fs::path &glb) : asset(std::make_unique<Asset>(glb)) {
        asset->prepare();
        asset->validateSkin();
        info = clipInfo(SourceGlb(glb));
        animations = std::make_unique<Animations>(glb);
        validateClips(*asset, *animations, info);
        for (int i = 0; i < asset->model.meshCount; ++i) {
            const auto &mesh = asset->model.meshes[i];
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

    int clipIndex(const std::string &name) const {
        for (size_t i = 0; i < info.size(); ++i) if (info[i].name == name) return int(i);
        return -1;
    }

    bool pose(const std::string &clip, double time) const {
        const int index = clipIndex(clip);
        if (index < 0) return false;
        sampleTime(*asset, animations->data[index], index, info[size_t(index)],
                   std::clamp(time, 0.0, info[size_t(index)].duration));
        return true;
    }

    // モデル空間でのボーン位置（最寄りフレーム）。見つからなければ nullopt。
    std::optional<Vector3> bone(const std::string &name, const std::string &clip, double time) const {
        const int index = clipIndex(clip);
        if (index < 0) return std::nullopt;
        const auto &animation = animations->data[index];
        int boneIndex = -1;
        for (int i = 0; i < animation.boneCount; ++i) if (name == animation.bones[i].name) boneIndex = i;
        if (boneIndex < 0) return std::nullopt;
        const double duration = info[size_t(index)].duration;
        const int frame = duration > 0 ? std::clamp(int(std::lround(time / duration * (animation.frameCount - 1))),
                                                    0, animation.frameCount - 1) : 0;
        return animation.framePoses[frame][boneIndex].translation;
    }
};

// ---------------------------------------------------------------------------------------------
// 動的ライトと VFX（procedural_pixel_vfx のチャンク生成）
// ---------------------------------------------------------------------------------------------

struct Light { Vector3 position, color; float intensity, radius; };
struct Chunk { Vector3 p; float size; Color c; };

struct FxContext {
    Vector3 O{}, P{}, F{0, 0, 1}, R{1, 0, 0}, U{0, 1, 0}, A{0, 0, 1};
    float u = 0, age = 0, scale = 1;
    const Fx *fx = nullptr;
    std::vector<Chunk> *out = nullptr;
    void add(Vector3 p, float size, Color c) const { out->push_back({p, size, c}); }
    Vector3 at(float x, float y, float z) const {
        return Vector3Add(P, Vector3Add(Vector3Scale(R, x * scale), Vector3Add(Vector3Scale(U, y * scale), Vector3Scale(F, z * scale))));
    }
};

constexpr Color kWhite{255, 250, 235, 255}, kIceWhite{232, 250, 255, 255}, kIce{120, 220, 255, 255},
                kIceDeep{50, 120, 230, 255}, kFire{255, 150, 40, 255}, kFireRed{235, 60, 30, 255},
                kYellow{255, 230, 110, 255}, kDust{214, 196, 150, 255}, kStone{150, 148, 160, 255},
                kViolet{214, 120, 255, 255}, kVioletDeep{90, 30, 140, 255}, kSlime{120, 230, 90, 255},
                kSlimeDeep{50, 160, 70, 255}, kWind{210, 235, 245, 255};

// 斜めの引っかき線（claw / slash）。head が 0→1 で伸び、後ろへ行くほど薄くなる。
void slashLine(const FxContext &c, Vector3 from, Vector3 to, float head, Color core, Color edge, float alpha) {
    const int n = 22;
    for (int i = 0; i <= n; ++i) {
        const float v = float(i) / n;
        if (v > head) break;
        const float trail = 1 - (head - v);
        const auto p = Vector3Lerp(from, to, v);
        const float width = std::sin(v * kPi) * 0.6f + 0.4f;
        c.add(p, 2 + 3 * width, mixColor(edge, core, v * 0.5f + 0.4f, alpha * std::clamp(trail, 0.15f, 1.0f)));
        c.add(p, 1 + 1.5f * width, mixColor(core, kWhite, 0.6f, alpha * std::clamp(trail, 0.1f, 1.0f)));
    }
}

void claws(const FxContext &c, float local, Color core, Color edge, bool mirror, float alpha) {
    const float head = easeOut(std::min(1.0f, local * 1.5f));
    const float side = mirror ? -1.0f : 1.0f;
    for (int k = 0; k < 3; ++k) {
        const float dx = (float(k) - 1) * 0.3f * side;
        slashLine(c, c.at(-0.45f * side + dx, 0.55f, 0), c.at(0.45f * side + dx, -0.45f, 0.1f), head, core, edge, alpha);
    }
}

void arcSweep(const FxContext &c, float centerHeight, float radius, float fromDeg, float toDeg, Color core, Color edge) {
    const float head = fromDeg + (toDeg - fromDeg) * easeOut(std::min(1.0f, c.u * 1.35f));
    const float dir = toDeg >= fromDeg ? 1.0f : -1.0f;
    const Vector3 center = Vector3Add(c.O, Vector3Scale(c.U, centerHeight));
    for (int j = 0; j < 30; ++j) {
        const float a = head - dir * float(j) * 4.0f;
        if ((a - fromDeg) * dir < 0) break;
        const float r = (a * kPi / 180.0f);
        const auto p = Vector3Add(center, Vector3Scale(Vector3Add(Vector3Scale(c.R, std::sin(r)), Vector3Scale(c.F, std::cos(r))), radius * c.scale));
        const float fade = 1 - float(j) / 30.0f;
        c.add(p, 2 + 3 * fade, mixColor(edge, core, fade, fade * (1 - smooth(0.7f, 1, c.u))));
    }
}

void emitProcedural(const FxContext &c) {
    const auto &preset = c.fx->preset;
    const float u = c.u, e = easeOut(u), fade = 1 - u * u;
    if (preset == "heavy_punch_impact") {
        c.add(c.P, 6 + 12 * (1 - u), mixColor(kWhite, kYellow, u, 1 - u * 0.5f));
        for (int i = 0; i < 16; ++i) {
            const float a = 2 * kPi * float(i) / 16 + hash01(unsigned(i)) * 0.3f;
            const float d = (0.2f + 0.9f * e) * (0.7f + 0.6f * hash01(unsigned(i), 1));
            c.add(c.at(std::cos(a) * d, std::sin(a) * d, 0.2f * d), 4 - 2 * u,
                  mixColor(i % 3 == 0 ? kWhite : (i % 3 == 1 ? kFire : kStone), kStone, u, fade));
        }
        for (int i = 0; i < 10; ++i) c.add(c.at((hash01(unsigned(i), 2) - 0.5f) * 1.4f, 0.1f + 0.6f * e * hash01(unsigned(i), 3), 0.1f * float(i % 3)), 3, mixColor(kDust, kStone, u, fade * 0.8f));
    } else if (preset == "ground_shockwave") {
        for (int ring = 0; ring < 2; ++ring) {
            const float local = std::clamp((u - ring * 0.18f) / (1 - ring * 0.18f), 0.0f, 1.0f);
            const float radius = 2.7f * easeOut(local) * (ring ? 0.62f : 1.0f);
            for (int i = 0; i < 44; ++i) {
                const float a = 2 * kPi * float(i) / 44;
                const float jitter = 1 + 0.08f * (hash01(unsigned(i), unsigned(ring)) - 0.5f);
                c.add(c.at(std::cos(a) * radius * jitter, 0.02f, std::sin(a) * radius * jitter), 4.0f - float(ring),
                      mixColor(kWhite, kDust, local, (1 - local) * (ring ? 0.7f : 1.0f)));
            }
        }
        for (int i = 0; i < 26; ++i) {
            const float a = hash01(unsigned(i)) * 2 * kPi, r = (0.5f + 0.5f * hash01(unsigned(i), 1)) * 2.7f * e;
            c.add(c.at(std::cos(a) * r, 0.1f + 0.55f * std::sin(kPi * u) * hash01(unsigned(i), 2), std::sin(a) * r), 3 + float(i % 3),
                  mixColor(kDust, kStone, hash01(unsigned(i), 3), fade));
        }
    } else if (preset == "spear_pierce") {
        const float length = 1.8f * easeOut(std::min(1.0f, u * 1.7f));
        for (int k = 0; k <= 22; ++k) {
            const float v = float(k) / 22;
            c.add(c.at(0, 0, length * v - 0.3f), k == 22 ? 6.0f : 2.5f + 2 * v,
                  mixColor(kIce, kWhite, v, (1 - u * u * u) * (0.35f + 0.65f * v)));
        }
        for (int i = 0; i < 10; ++i) {
            const float a = 2 * kPi * float(i) / 10;
            c.add(c.at(std::cos(a) * 0.3f * e, std::sin(a) * 0.3f * e, length - 0.3f), 3, mixColor(kWhite, kIce, 0.5f, fade));
        }
    } else if (preset == "spear_arc") {
        arcSweep(c, c.P.y, 1.35f, -80, 80, kWhite, kIce);
    } else if (preset == "tail_wind_arc") {
        arcSweep(c, c.P.y, 1.5f, 100, 260, kWind, kIceDeep);
    } else if (preset == "tackle_impact") {
        c.add(c.P, 6 + 8 * (1 - u), mixColor(kWhite, kIce, u, 1 - u));
        for (int i = 0; i < 12; ++i) {
            const float a = 2 * kPi * float(i) / 12 + 0.2f, d = (0.1f + 0.7f * e) * (0.8f + 0.4f * hash01(unsigned(i)));
            c.add(c.at(std::cos(a) * d, std::sin(a) * d, 0.1f), 4 - 2 * u, mixColor(i % 2 ? kWhite : kIce, kIceDeep, u, fade));
        }
        for (int i = 0; i < 14; ++i) {
            const float a = 2 * kPi * float(i) / 14, d = 0.9f * e;
            c.add(Vector3Add(c.O, Vector3Add(Vector3Scale(c.R, std::cos(a) * d), Vector3Add(Vector3Scale(c.F, std::sin(a) * d + 0.5f), {0, 0.03f, 0}))), 3, mixColor(kDust, kStone, u, fade * 0.7f));
        }
    } else if (preset == "mucus_burst") {
        c.add(c.P, 8 * (1 - u) + 2, mixColor(kWhite, kSlime, 0.5f + u * 0.5f, 1 - u));
        for (int i = 0; i < 28; ++i) {
            const Vector3 v = Vector3Add(Vector3Scale(c.F, (1.2f + 1.5f * hash01(unsigned(i))) * c.scale),
                Vector3Add(Vector3Scale(c.R, (hash01(unsigned(i), 1) - 0.5f) * 1.5f), Vector3Scale(c.U, 0.6f + 0.9f * hash01(unsigned(i), 2))));
            Vector3 p = Vector3Add(c.P, Vector3Scale(v, c.age));
            p.y = std::max(0.04f, p.y - 4.9f * c.age * c.age);
            c.add(p, 3 + float(i % 3), mixColor(i % 4 == 0 ? kWhite : (i % 2 ? kSlime : kSlimeDeep), kSlimeDeep, u, 1 - u * u * 0.6f));
        }
    } else if (preset == "fireball") {
        const Vector3 head = Vector3Add(c.at(0, 0.15f * std::sin(kPi * u), 0), Vector3Scale(c.F, 2.6f * e * c.scale));
        for (int i = 0; i < 20; ++i) {
            const float v = float(i + 1) / 20;
            const Vector3 p = Vector3Add(Vector3Subtract(head, Vector3Scale(c.F, v * 1.3f)),
                                         {(hash01(unsigned(i)) - 0.5f) * 0.25f * v, (hash01(unsigned(i), 1) - 0.4f) * 0.3f * v, (hash01(unsigned(i), 2) - 0.5f) * 0.25f * v});
            c.add(p, 8 * (1 - v) + 2, mixColor(kFire, kFireRed, v, (1 - v) * 0.9f));
        }
        c.add(head, 15, mixColor(kFireRed, kFire, 0.4f, 0.8f));
        c.add(head, 10, mixColor(kFire, kYellow, 0.5f, 1));
        c.add(head, 5, kWhite);
        for (int i = 0; i < 16; ++i) {
            const Vector3 p = Vector3Add(head, {(hash01(unsigned(i), 3) - 0.5f) * 0.9f, 0.1f + hash01(unsigned(i), 4) * 0.8f * u, (hash01(unsigned(i), 5) - 0.5f) * 0.9f});
            c.add(p, 2, mixColor(kYellow, kFireRed, hash01(unsigned(i), 6), fade));
        }
    } else if (preset == "dark_claw_arc") {
        claws(c, u, kViolet, kVioletDeep, false, 1 - smooth(0.7f, 1, u));
    } else if (preset == "dark_claw_arcs") {
        const float cycle = c.age / 0.35f;
        claws(c, cycle - std::floor(cycle), kViolet, kVioletDeep, int(cycle) % 2 == 1, 1 - smooth(0.85f, 1, u));
    } else if (preset == "ice_slash") {
        claws(c, u, kIceWhite, kIceDeep, false, 1 - smooth(0.7f, 1, u));
        for (int i = 0; i < 8; ++i) c.add(c.at((hash01(unsigned(i)) - 0.5f) * 1.0f, (hash01(unsigned(i), 1) - 0.5f) * 1.0f, 0.1f), 2, mixColor(kIceWhite, kIce, 0.5f, fade));
    } else if (preset == "ice_bite") {
        const float closing = easeOut(std::min(1.0f, u * 1.6f));
        for (int i = 0; i < 6; ++i) {
            const float x = (float(i) - 2.5f) * 0.14f;
            for (int row = 0; row < 3; ++row) {
                const float h = 0.34f * (1 - closing) + 0.04f + float(row) * 0.06f;
                const float taper = 1 - float(row) / 3.0f;
                c.add(c.at(x, h, 0), 3 + 2 * taper, mixColor(kIceWhite, kIce, float(row) / 3, 1 - smooth(0.7f, 1, u)));
                c.add(c.at(x, -h, 0), 3 + 2 * taper, mixColor(kIceWhite, kIce, float(row) / 3, 1 - smooth(0.7f, 1, u)));
            }
        }
        if (u > 0.4f) for (int i = 0; i < 12; ++i) c.add(c.at((hash01(unsigned(i)) - 0.5f) * 0.9f, (hash01(unsigned(i), 1) - 0.5f) * 0.7f, 0.1f), 2, mixColor(kWhite, kIce, 0.5f, fade));
    } else if (preset == "ice_aura") {
        const float radius = 0.5f + 1.7f * e;
        for (int i = 0; i < 40; ++i) {
            const float a = 2 * kPi * float(i) / 40;
            c.add(Vector3Add(c.O, {std::cos(a) * radius, 0.04f, std::sin(a) * radius}), 4, mixColor(kIceWhite, kIce, u, (1 - u) * 0.9f));
        }
        for (int i = 0; i < 30; ++i) {
            const float a = hash01(unsigned(i)) * 2 * kPi, r = hash01(unsigned(i), 1) * radius;
            c.add(Vector3Add(c.O, {std::cos(a) * r, 0.2f + 1.4f * frac(u * 0.8f + hash01(unsigned(i), 2)), std::sin(a) * r}), 2 + float(i % 2), mixColor(kWhite, kIce, hash01(unsigned(i), 3), 0.9f - 0.5f * u));
        }
    } else if (preset == "ice") {
        const float chargeEnd = c.fx->chargeEnd, sprayEnd = c.fx->sprayEnd;
        if (u < chargeEnd) {
            const float g = u / chargeEnd;
            c.add(c.P, 4 + 14 * g, mixColor(kIceDeep, kIceWhite, g, 0.6f + 0.4f * g));
            c.add(c.P, 2 + 7 * g, kIceWhite);
            for (int i = 0; i < 14; ++i) {
                const float a = 2 * kPi * float(i) / 14 + c.age * 4;
                c.add(Vector3Add(c.P, Vector3Add(Vector3Scale(c.R, std::cos(a) * 0.5f * (1 - g)), Vector3Scale(c.U, std::sin(a) * 0.5f * (1 - g)))), 2, mixColor(kWhite, kIce, 0.5f, 1));
            }
        } else {
            const float strength = 1 - smooth(sprayEnd, 1.0f, u);
            const float life = 0.75f;
            for (int i = 0; i < 120; ++i) {
                const float tau = std::fmod(c.age * 1.0f + hash01(unsigned(i)) * life, life) / life;
                const float spread = (0.1f + 1.0f * tau) * 0.45f;
                const Vector3 p = Vector3Add(Vector3Add(c.P, Vector3Scale(c.A, tau * 3.4f * c.scale)),
                    Vector3Add(Vector3Scale(c.R, (hash01(unsigned(i), 1) - 0.5f) * 2 * spread), Vector3Scale(c.U, (hash01(unsigned(i), 2) - 0.5f) * 2 * spread)));
                c.add(p, 5 - 3 * tau, mixColor(kIceWhite, i % 5 == 0 ? kIceDeep : kIce, tau, (1 - tau * tau) * strength));
            }
        }
    }
}

// ---------------------------------------------------------------------------------------------
// ビューワー本体
// ---------------------------------------------------------------------------------------------

struct Loaded {
    const EnemyDef *def = nullptr;
    std::unique_ptr<SpriteAtlas> atlas;
    std::unique_ptr<Rig> rig;
    std::map<std::string, std::unique_ptr<SpriteAtlas>> vfx;
};

struct State {
    int enemy = 0, clip = 0;
    double time = 0, torchAngle = 0;
    float yaw = 0;
    Mode mode = Mode::Sprite;
    bool vfx = true, torch = false, hud = true, help = false, paused = false, turntable = false;
    int zoom = 2;
    bool zoomPinned = false;
};

struct ActiveFx {
    const Fx *fx = nullptr;
    float u = 0, envelope = 1, age = 0;
    Vector3 anchor{}, aim{0, 0, 1};
};

struct ModelTarget {
    unsigned id = 0, color = 0, depth = 0;
    ModelTarget() {
        id = rlLoadFramebuffer();
        color = rlLoadTexture(nullptr, kWidth, kHeight, RL_PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, 1);
        depth = rlLoadTextureDepth(kWidth, kHeight, false);
        rlFramebufferAttach(id, color, RL_ATTACHMENT_COLOR_CHANNEL0, RL_ATTACHMENT_TEXTURE2D, 0);
        rlFramebufferAttach(id, depth, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0);
        if (!rlFramebufferComplete(id)) throw std::runtime_error("Incomplete 3D model framebuffer");
    }
    ModelTarget(const ModelTarget &) = delete;
    ModelTarget &operator=(const ModelTarget &) = delete;
    ~ModelTarget() {
        rlUnloadFramebuffer(id);
    }
};

class Viewer {
public:
    Viewer(const Settings &settings, std::vector<EnemyDef> catalog) :
        settings_(settings), catalog_(std::move(catalog)),
        sprite_(settings.shaders, "hd2d_sprite.vs", "hd2d_enemy_sprite.fs"),
        vfx_(settings.shaders, "hd2d_sprite.vs", "hd2d_enemy_vfx.fs"),
        model_(settings.shaders, "sprite_bake.vs", "hd2d_enemy_model.fs"),
        post_(settings.shaders, "hd2d_enemy_post.vs", "hd2d_enemy_post.fs"),
        target_(LoadRenderTexture(kWidth, kHeight)), modelTarget_(std::make_unique<ModelTarget>()) {
        require(IsRenderTextureValid(target_), "Cannot create the 1280x720 render target");
        gpu_ = reinterpret_cast<const char *>(glGetString(GL_RENDERER));
        loadFont();
    }
    ~Viewer() {
        loaded_ = Loaded{};
        modelTarget_.reset();
        UnloadRenderTexture(target_);
        if (font_.texture.id && font_.texture.id != GetFontDefault().texture.id) UnloadFont(font_);
    }

    const std::vector<EnemyDef> &catalog() const { return catalog_; }
    const Loaded &loaded() const { return loaded_; }
    const std::string &gpu() const { return gpu_; }
    RenderTexture2D &target() { return target_; }
    void setFps(double fps) { fps_ = fps; }

    int findEnemy(const std::string &id) const {
        for (size_t i = 0; i < catalog_.size(); ++i) if (catalog_[i].id == id) return int(i);
        return -1;
    }

    // 前の敵のテクスチャ・GLB を先に破棄してから次を読む（VRAM を常に 1 体分に保つ）。
    void select(State &state, int index) {
        const int count = int(catalog_.size());
        index = ((index % count) + count) % count;
        loaded_ = Loaded{};
        const auto &def = catalog_[size_t(index)];
        Loaded next;
        next.def = &def;
        next.atlas = std::make_unique<SpriteAtlas>(def.manifest);
        next.rig = std::make_unique<Rig>(def.glb);
        for (const auto &clip : def.clips) for (const auto &fx : clip.fx) {
            if (fx.kind != "baked_glb_vfx" || next.vfx.count(fx.id)) continue;
            next.vfx[fx.id] = std::make_unique<SpriteAtlas>(def.manifest.parent_path().parent_path() / fs::u8path(fx.manifest));
        }
        loaded_ = std::move(next);
        state.enemy = index;
        state.clip = std::clamp(state.clip, 0, int(def.clips.size()) - 1);
        if (!state.zoomPinned) {
            const float extent = std::max(float(def.canvasH), float(def.canvasW) * 0.6f);
            state.zoom = std::clamp(int(480.0f / extent), 1, 5);
        }
    }

    const ClipDef &clip(const State &state) const { return loaded_.def->clips[size_t(state.clip)]; }
    double clipTime(const State &state) const {
        const auto &c = clip(state);
        return c.duration > 0 ? std::fmod(std::max(0.0, state.time), c.duration) : 0.0;
    }

    int bakedDirection(float yaw) const { return int(std::lround(wrap360(-yaw) / 45.0f)) % 8; }

    bool useSprite(const State &state) const {
        if (state.mode == Mode::Sprite) return true;
        if (state.mode == Mode::Model) return false;
        const float offset = std::abs(std::remainder(state.yaw, 45.0f));
        return offset <= 12.0f;
    }

    static const char *directionName(float yaw) {
        static const char *names[8] = {"S", "SE", "E", "NE", "N", "NW", "W", "SW"};
        return names[int(std::lround(wrap360(yaw) / 45.0f)) % 8];
    }

    void render(const State &state);

private:
    void loadFont();
    std::vector<ActiveFx> activeFx(const State &state, std::vector<Light> &lights) const;
    void uploadLights(Program &program, const std::vector<Light> &lights);
    void drawFloor(const SceneCamera &camera);
    void drawShadow(const SceneCamera &camera);
    void drawChunks(const SceneCamera &camera, const std::vector<Chunk> &chunks, bool additive, int zoom);
    void drawSprite(const State &state, const SceneCamera &camera, const std::vector<Light> &lights);
    void drawModelPass(const State &state, const SceneCamera &camera, const std::vector<Light> &lights);
    void compositeModel(int zoom);
    void drawBakedFx(const State &state, const SceneCamera &camera, const std::vector<ActiveFx> &active);
    void drawHud(const State &state);
    void text(const std::string &value, float x, float y, float size, Color color) {
        DrawTextEx(font_, value.c_str(), {x, y}, size, 1, color);
    }

    Settings settings_;
    std::vector<EnemyDef> catalog_;
    GL gl_;
    Program sprite_, vfx_, model_, post_;
    Quad quad_;
    RenderTexture2D target_{};
    std::unique_ptr<ModelTarget> modelTarget_;
    Loaded loaded_;
    Font font_{};
    std::string gpu_;
    double fps_ = 0;
    bool japanese_ = false;
};

void Viewer::loadFont() {
    font_ = GetFontDefault();
    std::vector<int> codepoints;
    for (int cp = 32; cp < 127; ++cp) codepoints.push_back(cp);
    for (const auto &enemy : catalog_) {
        int count = 0;
        int *decoded = LoadCodepoints(enemy.name.c_str(), &count);
        for (int i = 0; i < count; ++i) if (decoded[i] > 127) codepoints.push_back(decoded[i]);
        UnloadCodepoints(decoded);
    }
    std::sort(codepoints.begin(), codepoints.end());
    codepoints.erase(std::unique(codepoints.begin(), codepoints.end()), codepoints.end());
    for (const char *path : {"C:/Windows/Fonts/NotoSansJP-VF.ttf", "C:/Windows/Fonts/yumin.ttf"}) {
        if (!fs::exists(path)) continue;
        Font candidate = LoadFontEx(path, 20, codepoints.data(), int(codepoints.size()));
        if (candidate.texture.id && candidate.glyphCount > 0) {
            SetTextureFilter(candidate.texture, TEXTURE_FILTER_BILINEAR);
            font_ = candidate;
            japanese_ = true;
            return;
        }
        if (candidate.texture.id) UnloadFont(candidate);
    }
}

void Viewer::uploadLights(Program &program, const std::vector<Light> &lights) {
    program.set("dirLight", Vector3Normalize(keyLight));
    program.set("dirColor", Vector3{1, 1, 1});
    const int count = int(std::min<size_t>(lights.size(), 4));
    program.set("pointCount", count);
    if (count == 0) return;
    std::array<Vector4, 4> positions{}, colors{};
    for (int i = 0; i < count; ++i) {
        const auto &light = lights[size_t(i)];
        positions[size_t(i)] = {light.position.x, light.position.y, light.position.z, light.radius};
        colors[size_t(i)] = {light.color.x, light.color.y, light.color.z, std::min(light.intensity, 4.0f)};
    }
    SetShaderValueV(program.shader, program.loc("pointPositionRadius[0]"), positions.data(), SHADER_UNIFORM_VEC4, count);
    SetShaderValueV(program.shader, program.loc("pointColorIntensity[0]"), colors.data(), SHADER_UNIFORM_VEC4, count);
}

// VFX の有効状態・アンカー・エンベロープを求め、同時に動的ライトを組み立てる（最大 4 灯）。
std::vector<ActiveFx> Viewer::activeFx(const State &state, std::vector<Light> &lights) const {
    std::vector<ActiveFx> result;
    const auto &c = clip(state);
    const double t = clipTime(state);
    const auto boneAt = [&](const std::string &name, Vector3 fallback) {
        if (name.empty() || !loaded_.rig) return fallback;
        const auto position = loaded_.rig->bone(name, c.name, t);
        if (!position) return fallback;
        return name == "Root" ? Vector3{position->x, 0, position->z} : *position;
    };
    if (state.vfx) for (const auto &fx : c.fx) {
        const double local = t - fx.trigger;
        const bool ambient = fx.duration >= c.duration - 1e-3;
        if (local < 0 || (!ambient && local >= fx.duration)) continue;
        ActiveFx active;
        active.fx = &fx;
        active.age = float(local);
        active.u = float(std::clamp(local / fx.duration, 0.0, 1.0));
        active.envelope = ambient ? 1.0f : smooth(0, 0.12f, active.u) * (1 - smooth(0.78f, 1, active.u));
        const Vector3 base = boneAt(fx.attachBone, {0, 0, 0});
        active.anchor = rotateYaw(Vector3Add(base, Vector3Scale(fx.offset, 1.0f)), state.yaw);
        active.aim = Vector3Normalize(rotateYaw(fx.aim, state.yaw));
        result.push_back(active);

        const float flick = fx.flicker > 0 ? 1.0f + 0.22f * std::sin(2 * kPi * fx.flicker * float(t)) : 1.0f;
        Vector3 lightPosition = active.anchor;
        if (fx.hasLightOffset) lightPosition = rotateYaw(Vector3Add(boneAt(fx.lightBone, {0, 0, 0}), fx.lightOffset), state.yaw);
        else {
            if (lightPosition.y < 0.3f) lightPosition.y = 0.8f;
            if (fx.kind == "baked_glb_vfx" && fx.aim.z != 1.0f) lightPosition = Vector3Add(lightPosition, Vector3Scale(active.aim, 0.5f));
        }
        lights.push_back({lightPosition, fx.lightColor, fx.intensity * active.envelope * flick, fx.radius});
        for (const auto &extra : fx.extra) {
            const Vector3 position = rotateYaw(Vector3Add(boneAt(extra.bone, {0, 0, 0}), extra.offset), state.yaw);
            const float f = extra.flicker > 0 ? 1.0f + 0.22f * std::sin(2 * kPi * extra.flicker * float(t)) : 1.0f;
            lights.push_back({position, extra.color, extra.intensity * active.envelope * f, extra.radius});
        }
    }
    if (state.torch) {
        const float a = float(state.torchAngle);
        lights.push_back({{std::cos(a) * 2.2f, 1.7f, std::sin(a) * 2.2f}, {1.0f, 0.74f, 0.43f}, 1.5f, 5.0f});
    }
    if (lights.size() > 4) lights.resize(4);
    return result;
}

void Viewer::drawChunks(const SceneCamera &camera, const std::vector<Chunk> &chunks, bool additive, int zoom) {
    if (chunks.empty()) return;
    const Vector3 anchor = Vector3Transform({0, 0, 0}, camera.vp);
    const float ax = (anchor.x * 0.5f + 0.5f) * kWidth, ay = (anchor.y * 0.5f + 0.5f) * kHeight;
    rlDrawRenderBatchActive();
    glDepthMask(GL_FALSE);
    glDisable(GL_CULL_FACE);
    BeginBlendMode(additive ? BLEND_ADDITIVE : BLEND_ALPHA);
    rlBegin(RL_QUADS);
    for (const auto &chunk : chunks) {
        if (chunk.c.a == 0) continue;
        const Vector3 n = Vector3Transform(chunk.p, camera.vp);
        const float sx = (n.x * 0.5f + 0.5f) * kWidth, sy = (n.y * 0.5f + 0.5f) * kHeight;
        const float size = std::max(1.0f, std::round(chunk.size));
        const float x0 = ax + std::floor((sx - ax) / float(zoom) - size * 0.5f + 0.5f) * float(zoom);
        const float y0 = ay + std::floor((sy - ay) / float(zoom) - size * 0.5f + 0.5f) * float(zoom);
        const float x1 = x0 + size * float(zoom), y1 = y0 + size * float(zoom);
        const auto nx = [](float x) { return x / kWidth * 2 - 1; };
        const auto ny = [](float y) { return y / kHeight * 2 - 1; };
        rlColor4ub(chunk.c.r, chunk.c.g, chunk.c.b, chunk.c.a);
        rlVertex3f(nx(x0), ny(y0), n.z);
        rlVertex3f(nx(x1), ny(y0), n.z);
        rlVertex3f(nx(x1), ny(y1), n.z);
        rlVertex3f(nx(x0), ny(y1), n.z);
    }
    rlEnd();
    EndBlendMode();
    glDepthMask(GL_TRUE);
}

void Viewer::drawFloor(const SceneCamera &camera) {
    constexpr int tiles = 11;
    constexpr float half = tiles * 0.5f, thickness = 0.7f, c45 = 0.70710678f;
    const auto world = [&](float u, float v, float y) {
        return Vector3{(u - v) * c45, y, (u + v) * c45};
    };
    const auto vertex = [&](Vector3 p) {
        const Vector3 n = Vector3Transform(p, camera.vp);
        rlVertex3f(n.x, n.y, n.z);
    };
    const auto quadAt = [&](Vector3 a, Vector3 b, Vector3 c, Vector3 d, Color color) {
        rlColor4ub(color.r, color.g, color.b, color.a);
        vertex(a); vertex(b); vertex(c); vertex(d);
    };
    rlDrawRenderBatchActive();
    glDisable(GL_CULL_FACE);
    glEnable(GL_DEPTH_TEST);
    glDepthMask(GL_TRUE);
    rlBegin(RL_QUADS);
    // 側面（手前の 2 面）と天面の下地（= グリッド線の色）。
    quadAt(world(half, -half, 0), world(half, half, 0), world(half, half, -thickness), world(half, -half, -thickness), {44, 46, 70, 255});
    quadAt(world(-half, half, 0), world(half, half, 0), world(half, half, -thickness), world(-half, half, -thickness), {32, 34, 54, 255});
    quadAt(world(-half, -half, 0), world(half, -half, 0), world(half, half, 0), world(-half, half, 0), {24, 26, 42, 255});
    const float gap = 0.035f;
    for (int i = 0; i < tiles; ++i) for (int j = 0; j < tiles; ++j) {
        const float u0 = -half + float(i) + gap, u1 = -half + float(i + 1) - gap;
        const float v0 = -half + float(j) + gap, v1 = -half + float(j + 1) - gap;
        const float noise = hash01(unsigned(i * 31 + j)) * 10.0f;
        const unsigned char base = ((i + j) % 2) ? 74 : 64;
        const Color tone{static_cast<unsigned char>(base + noise), static_cast<unsigned char>(base + 4 + noise),
                         static_cast<unsigned char>(base + 26 + noise), 255};
        quadAt(world(u0, v0, 0.002f), world(u1, v0, 0.002f), world(u1, v1, 0.002f), world(u0, v1, 0.002f), tone);
    }
    // 縁のハイライト。
    const float edge = 0.06f;
    quadAt(world(half - edge, -half, 0.004f), world(half, -half, 0.004f), world(half, half, 0.004f), world(half - edge, half, 0.004f), {120, 124, 156, 255});
    quadAt(world(-half, half - edge, 0.004f), world(half, half - edge, 0.004f), world(half, half, 0.004f), world(-half, half, 0.004f), {104, 108, 140, 255});
    rlEnd();
    rlDrawRenderBatchActive();
}

void Viewer::drawShadow(const SceneCamera &camera) {
    const auto &def = *loaded_.def;
    const float radius = std::max(0.45f, float(def.canvasW) * 0.28f / 41.625f);
    rlDrawRenderBatchActive();
    glDepthMask(GL_FALSE);
    glDisable(GL_CULL_FACE);
    BeginBlendMode(BLEND_ALPHA);
    rlBegin(RL_TRIANGLES);
    const int segments = 32;
    for (int i = 0; i < segments; ++i) {
        const float a0 = 2 * kPi * float(i) / segments, a1 = 2 * kPi * float(i + 1) / segments;
        const Vector3 c = Vector3Transform({0, 0.012f, 0}, camera.vp);
        const Vector3 p0 = Vector3Transform({std::cos(a0) * radius, 0.012f, std::sin(a0) * radius * 0.84f}, camera.vp);
        const Vector3 p1 = Vector3Transform({std::cos(a1) * radius, 0.012f, std::sin(a1) * radius * 0.84f}, camera.vp);
        rlColor4ub(18, 10, 28, 150); rlVertex3f(c.x, c.y, c.z);
        rlColor4ub(18, 10, 28, 0); rlVertex3f(p0.x, p0.y, p0.z);
        rlColor4ub(18, 10, 28, 0); rlVertex3f(p1.x, p1.y, p1.z);
    }
    rlEnd();
    EndBlendMode();
    glDepthMask(GL_TRUE);
}

void Viewer::drawSprite(const State &state, const SceneCamera &camera, const std::vector<Light> &lights) {
    auto &atlas = *loaded_.atlas;
    const auto &c = clip(state);
    const auto *atlasClip = atlas.find(c.name);
    require(atlasClip != nullptr, "Clip missing in atlas: " + c.name);
    const int direction = bakedDirection(state.yaw);
    const double time = std::clamp(clipTime(state), 0.0, atlasClip->duration);
    const auto cell = atlas.select(*atlasClip, direction, time);
    auto &page = atlas.pages[size_t(cell.page)];
    const Texture2D exterior = atlas.exterior(cell);
    rlDrawRenderBatchActive();
    glDisable(GL_CULL_FACE);
    glEnable(GL_DEPTH_TEST);
    glDepthMask(GL_TRUE);
    uploadLights(sprite_, lights);
    sprite_.set("camRight", camera.right);
    sprite_.set("camUp", camera.up);
    sprite_.set("camForward", camera.forward);
    sprite_.set("sceneViewProj", camera.vp);
    sprite_.set("normalTex", 4);
    sprite_.set("depthTex", 5);
    sprite_.set("outsideTex", 6);
    gl_.texture(4, page.tex[1].id);
    gl_.texture(5, page.tex[2].id);
    gl_.texture(6, exterior.id);
    sprite_.set("anchorWorld", Vector3{0, 0, 0});
    sprite_.set("cellRect", Vector4{float(cell.rect[0]), float(cell.rect[1]), float(cell.rect[2]), float(cell.rect[3])});
    sprite_.set("depthNear", atlas.nearDepth);
    sprite_.set("depthFar", atlas.farDepth);
    sprite_.set("depthOrigin", atlas.origin[size_t(direction)]);
    sprite_.set("ppm", atlas.ppm);
    sprite_.set("pivot", atlas.pivot);
    quad_.draw(sprite_.shader, page.tex[0]);
}

void Viewer::drawModelPass(const State &state, const SceneCamera &camera, const std::vector<Light> &lights) {
    auto &rig = *loaded_.rig;
    rig.pose(clip(state).name, clipTime(state));
    rlDrawRenderBatchActive();
    rlEnableFramebuffer(modelTarget_->id);
    rlViewport(0, 0, kWidth, kHeight);
    rlClearColor(0, 0, 0, 0);
    glDepthMask(GL_TRUE);
    rlEnableDepthTest();
    rlClearScreenBuffers();
    glEnable(GL_CULL_FACE);
    glCullFace(GL_BACK);
    rlSetMatrixModelview(camera.view);
    rlSetMatrixProjection(camera.projection);
    uploadLights(model_, lights);
    const Matrix world = MatrixRotateY(float(yawRadians(state.yaw)));
    for (int i = 0; i < rig.asset->model.meshCount; ++i) {
        const auto &mesh = rig.asset->model.meshes[i];
        model_.set("useSkinning", int(mesh.boneIds != nullptr));
        Material material = rig.asset->model.materials[rig.asset->model.meshMaterial[i]];
        material.shader = model_.shader;
        DrawMesh(mesh, material, world);
    }
    rlDrawRenderBatchActive();
    rlDisableFramebuffer();
}

void Viewer::compositeModel(int zoom) {
    rlDrawRenderBatchActive();
    glDisable(GL_CULL_FACE);
    glEnable(GL_DEPTH_TEST);
    glDepthMask(GL_TRUE);
    post_.set("thickness", zoom);
    post_.set("sceneDepth", 4);
    gl_.texture(4, modelTarget_->depth);
    quad_.draw(post_.shader, Texture2D{modelTarget_->color, kWidth, kHeight, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8});
    rlDrawRenderBatchActive();
}

void Viewer::drawBakedFx(const State &state, const SceneCamera &camera, const std::vector<ActiveFx> &active) {
    const int direction = bakedDirection(state.yaw);
    for (const auto &item : active) {
        const auto &fx = *item.fx;
        if (fx.kind != "baked_glb_vfx") continue;
        const auto found = loaded_.vfx.find(fx.id);
        if (found == loaded_.vfx.end()) continue;
        auto &atlas = *found->second;
        const auto &vclip = atlas.clips.front();
        const double time = vclip.loop ? std::fmod(double(item.age), vclip.duration)
                                       : std::min(double(item.u) * vclip.duration, vclip.duration);
        const auto cell = atlas.select(vclip, direction, time);
        auto &page = atlas.pages[size_t(cell.page)];
        rlDrawRenderBatchActive();
        glDisable(GL_CULL_FACE);
        glEnable(GL_DEPTH_TEST);
        glDepthMask(GL_FALSE);
        BeginBlendMode(fx.additive ? BLEND_ADDITIVE : BLEND_ALPHA);
        vfx_.set("camRight", camera.right);
        vfx_.set("camUp", camera.up);
        vfx_.set("camForward", camera.forward);
        vfx_.set("sceneViewProj", camera.vp);
        vfx_.set("depthTex", 5);
        gl_.texture(5, page.tex[2].id);
        vfx_.set("anchorWorld", item.anchor);
        vfx_.set("cellRect", Vector4{float(cell.rect[0]), float(cell.rect[1]), float(cell.rect[2]), float(cell.rect[3])});
        vfx_.set("depthNear", atlas.nearDepth);
        vfx_.set("depthFar", atlas.farDepth);
        vfx_.set("depthOrigin", atlas.origin[size_t(direction)]);
        vfx_.set("ppm", atlas.ppm / std::max(0.05f, fx.scale));
        vfx_.set("pivot", atlas.pivot);
        vfx_.set("opacity", fx.additive ? 1.0f : std::clamp(item.envelope * 1.15f, 0.0f, 1.0f));
        vfx_.set("brightness", fx.additive ? std::max(0.2f, item.envelope) : 1.0f);
        quad_.draw(vfx_.shader, page.tex[0]);
        rlDrawRenderBatchActive();
        EndBlendMode();
        glDepthMask(GL_TRUE);
    }
}

void Viewer::render(const State &state) {
    require(loaded_.def != nullptr, "No enemy selected");
    const auto &def = *loaded_.def;
    const int zoom = std::clamp(state.zoom, 1, 8);
    const float ppm = 41.625f, elevation = 30.0f * kPi / 180.0f;
    const int offsetPx = int(std::lround(def.pivot.y - float(def.canvasH) * 0.5f)) + 18;
    const Vector3 toward{0, std::sin(elevation), std::cos(elevation)};
    const SceneCamera probe({0, 0, 0}, toward, 20, 1, 1, 60);
    const SceneCamera camera(Vector3Scale(probe.up, float(offsetPx) / ppm), toward, 20, float(kWidth) / (2 * ppm * float(zoom)),
                        float(kHeight) / (2 * ppm * float(zoom)), 60);

    std::vector<Light> lights;
    const auto active = activeFx(state, lights);
    const bool sprite = useSprite(state) || !loaded_.rig;
    if (!sprite) drawModelPass(state, camera, lights);

    BeginTextureMode(target_);
    rlDrawRenderBatchActive();
    glDepthMask(GL_TRUE);
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LEQUAL);
    ClearBackground({13, 15, 27, 255});
    rlMatrixMode(RL_PROJECTION);
    rlLoadIdentity();
    rlMatrixMode(RL_MODELVIEW);
    rlLoadIdentity();
    drawFloor(camera);
    drawShadow(camera);
    if (sprite) drawSprite(state, camera, lights);
    else compositeModel(zoom);
    drawBakedFx(state, camera, active);

    std::vector<Chunk> alphaChunks, addChunks;
    for (const auto &item : active) {
        if (item.fx->kind == "baked_glb_vfx") continue;
        FxContext context;
        context.O = {0, 0, 0};
        context.F = rotateYaw({0, 0, 1}, state.yaw);
        context.R = rotateYaw({1, 0, 0}, state.yaw);
        context.A = item.fx->aim.z == 1.0f && item.fx->aim.x == 0 && item.fx->aim.y == 0 ? context.F : item.aim;
        context.P = item.anchor;
        context.u = item.u;
        context.age = item.age;
        context.scale = item.fx->scale;
        context.fx = item.fx;
        context.out = item.fx->additive ? &addChunks : &alphaChunks;
        emitProcedural(context);
    }
    if (state.torch) {
        const float a = float(state.torchAngle);
        addChunks.push_back({{std::cos(a) * 2.2f, 1.7f, std::sin(a) * 2.2f}, 6, {255, 190, 110, 255}});
        addChunks.push_back({{std::cos(a) * 2.2f, 1.7f, std::sin(a) * 2.2f}, 3, {255, 250, 220, 255}});
    }
    drawChunks(camera, alphaChunks, false, zoom);
    drawChunks(camera, addChunks, true, zoom);
    rlDrawRenderBatchActive();
    EndTextureMode();
    if (state.hud) drawHud(state);
}

void Viewer::drawHud(const State &state) {
    const auto &def = *loaded_.def;
    const auto &c = clip(state);
    const double t = clipTime(state);
    BeginTextureMode(target_);
    glDisable(GL_DEPTH_TEST);
    glDisable(GL_CULL_FACE);
    BeginBlendMode(BLEND_ALPHA);
    const Color panel{10, 8, 20, 205}, text1{238, 238, 248, 255}, dim{150, 160, 192, 255}, gold{236, 200, 108, 255};
    const Color badge = def.boss() ? Color{220, 70, 54, 255} : Color{70, 170, 210, 255};

    // 左上: 名前・バッジ・クリップ一覧。
    const float x0 = 14, y0 = 14, w = 330;
    const float height = 78 + float(def.clips.size()) * 24;
    DrawRectangle(int(x0), int(y0), int(w), int(height), panel);
    DrawRectangleLines(int(x0), int(y0), int(w), int(height), {60, 56, 96, 255});
    text(japanese_ && !def.name.empty() ? def.name : def.id, x0 + 12, y0 + 8, 24, text1);
    const std::string badgeText = def.boss() ? "BOSS" : "ENEMY";
    DrawRectangle(int(x0 + w - 84), int(y0 + 10), 72, 22, badge);
    text("[" + badgeText + "]", x0 + w - 80, y0 + 12, 17, {12, 8, 18, 255});
    text(def.id + "   (" + std::to_string(state.enemy + 1) + "/" + std::to_string(catalog_.size()) + ")", x0 + 12, y0 + 38, 16, dim);
    float y = y0 + 66;
    for (size_t i = 0; i < def.clips.size(); ++i) {
        const bool current = int(i) == state.clip;
        if (current) DrawRectangle(int(x0 + 6), int(y - 2), int(w - 12), 22, {70, 56, 130, 220});
        std::string label = std::string(current ? "> " : "  ") + def.clips[i].name;
        if (!def.clips[i].fx.empty()) label += "   VFX: " + def.clips[i].fx.front().id;
        text(label, x0 + 12, y, 17, current ? gold : text1);
        y += 24;
    }

    // 右上: 描画モード・向き・VFX・GPU。
    const float rw = 380, rx = float(kWidth) - rw - 14;
    const bool spriteNow = useSprite(state) || !loaded_.rig;
    std::vector<std::string> lines;
    lines.push_back(std::string("MODE   ") + modeLabel(state.mode) + (state.mode == Mode::Hybrid ? (spriteNow ? "  [sprite]" : "  [3D]") : ""));
    lines.push_back("FACING " + std::to_string(int(std::lround(wrap360(state.yaw)))) + " deg  " + directionName(state.yaw) +
                    "   baked dir " + std::to_string(bakedDirection(state.yaw)) + (state.turntable ? "   TURNTABLE" : ""));
    std::string fxName = "none";
    for (const auto &fx : c.fx) fxName = fx.id + (fx.kind == "baked_glb_vfx" ? " (baked)" : " (procedural)");
    lines.push_back(std::string("VFX    ") + (state.vfx ? "ON  " : "OFF ") + fxName);
    lines.push_back(std::string("LIGHT  fx ") + (state.vfx && !c.fx.empty() ? "dynamic" : "-") + "   torch " + (state.torch ? "ON" : "OFF") + "   ZOOM x" + std::to_string(state.zoom));
    lines.push_back("GPU    " + gpu_);
    {
        char fps[64];
        std::snprintf(fps, sizeof(fps), "FPS    %.0f  %s", fps_, state.paused ? "PAUSED" : "PLAY");
        lines.push_back(fps);
    }
    DrawRectangle(int(rx), 14, int(rw), int(lines.size()) * 22 + 14, panel);
    DrawRectangleLines(int(rx), 14, int(rw), int(lines.size()) * 22 + 14, {60, 56, 96, 255});
    float ry = 21;
    for (const auto &line : lines) { text(line, rx + 12, ry, 16, text1); ry += 22; }

    // 下部: タイムライン（オレンジ = VFX トリガー区間）。
    const float bx = 150, bw = float(kWidth) - 300, by = float(kHeight) - 46;
    DrawRectangle(int(bx - 10), int(by - 26), int(bw + 20), 52, panel);
    DrawRectangle(int(bx), int(by), int(bw), 12, {36, 34, 60, 255});
    for (const auto &fx : c.fx) {
        const float a = float(fx.trigger / c.duration), b = float(std::min(1.0, (fx.trigger + fx.duration) / c.duration));
        DrawRectangle(int(bx + bw * a), int(by - 4), std::max(2, int(bw * (b - a))), 20, {255, 138, 36, 230});
    }
    DrawRectangle(int(bx + bw * float(t / c.duration)) - 2, int(by - 8), 4, 28, {240, 240, 255, 255});
    char stamp[128];
    std::snprintf(stamp, sizeof(stamp), "%s  %.2f / %.2f s  (%d fps, frame %d)", c.name.c_str(), t, c.duration, 12,
                  int(std::lround(t * 12)));
    text(stamp, bx, by - 22, 15, gold);
    text("orange = VFX window", bx + bw - 150, by - 22, 14, {255, 168, 80, 255});

    // 凡例。
    if (state.help) {
        const std::vector<std::string> help = {
            "Mouse drag / A D <- ->  rotate        Q E  snap -45 / +45        R  auto-turntable",
            "M  mode: SPRITE / HYBRID / 3D GLB     1-8 or [ ]  enemy           W S Up Down C  clip",
            "Space  pause   , .  step 1/12 s       F  restart + re-trigger VFX",
            "V  VFX on/off  L  orbit torch         U  HUD   Tab  help           + - wheel  zoom   Esc  quit",
        };
        DrawRectangle(14, kHeight - 150, 940, int(help.size()) * 22 + 12, panel);
        float hy = float(kHeight - 144);
        for (const auto &line : help) { text(line, 24, hy, 15, dim); hy += 22; }
    } else {
        text("Tab: keys   M mode   A/D rotate   1-8 enemy   W/S clip   Space pause   V VFX   L torch", 14, float(kHeight - 20), 14, dim);
    }
    EndBlendMode();
    EndTextureMode();
}

void exportTarget(RenderTexture2D &target, const fs::path &path) {
    Image image = LoadImageFromTexture(target.texture);
    require(IsImageValid(image), "Cannot read the render target");
    ImageFlipVertical(&image);
    auto *pixels = static_cast<unsigned char *>(image.data);
    for (size_t i = 3; i < size_t(image.width) * image.height * 4; i += 4) pixels[i] = 255;
    if (path.has_parent_path()) fs::create_directories(path.parent_path());
    const bool ok = ExportImage(image, path.u8string().c_str());
    UnloadImage(image);
    require(ok, "Cannot export " + path.u8string());
}

void startState(State &state, const Settings &settings, Viewer &viewer) {
    state.mode = settings.mode;
    state.vfx = settings.vfx;
    state.torch = settings.torch;
    state.hud = settings.hud;
    state.turntable = settings.turntable;
    state.yaw = settings.yaw;
    state.time = settings.time;
    if (settings.zoom > 0) { state.zoom = settings.zoom; state.zoomPinned = true; }
    int index = viewer.findEnemy(settings.enemy);
    require(index >= 0, "Unknown enemy: " + settings.enemy);
    if (!settings.clip.empty()) {
        const auto &clips = viewer.catalog()[size_t(index)].clips;
        int found = -1;
        for (size_t i = 0; i < clips.size(); ++i) if (clips[i].name == settings.clip) found = int(i);
        require(found >= 0, "Unknown clip for " + settings.enemy + ": " + settings.clip);
        state.clip = found;
    }
    viewer.select(state, index);
}

void run(const Settings &settings) {
    const bool interactive = settings.autoCloseFrames > 0 || settings.out.empty();
    Window window;
    SetTraceLogLevel(LOG_ERROR);
    glDisable(GL_DITHER);
    if (interactive) {
        SetWindowState(FLAG_WINDOW_RESIZABLE);
        SetWindowSize(kWidth, kHeight);
        SetWindowTitle("HD-2D Enemy & VFX Viewer");
        const int mw = GetMonitorWidth(GetCurrentMonitor()), mh = GetMonitorHeight(GetCurrentMonitor());
        if (mw > 0 && mh > 0) SetWindowPosition(std::max(0, (mw - kWidth) / 2), std::max(0, (mh - kHeight) / 2 - 20));
        ClearWindowState(FLAG_WINDOW_HIDDEN);
        using SwapInterval = BOOL (WINAPI *)(int);
        try { glFunction<SwapInterval>("wglSwapIntervalEXT")(settings.vsync ? 1 : 0); } catch (const std::exception &) {}
        SetTargetFPS(settings.vsync ? 60 : 0);
    }
    Viewer viewer(settings, loadCatalog(settings.catalog, settings.assetRoot));
    State state;
    startState(state, settings, viewer);

    if (!interactive) {
        viewer.render(state);
        require(glGetError() == GL_NO_ERROR, "OpenGL error during capture");
        exportTarget(viewer.target(), settings.out);
        std::cout << "CAPTURE_OK " << settings.out.u8string() << " enemy=" << viewer.loaded().def->id
                  << " clip=" << viewer.clip(state).name << " t=" << viewer.clipTime(state) << " yaw=" << state.yaw
                  << " mode=" << modeLabel(state.mode) << " GL_RENDERER=" << viewer.gpu() << '\n';
        return;
    }

    int frame = 0;
    double fpsAverage = 0, renderMs = 0;
    float dragYaw = 0;
    while (!WindowShouldClose()) {
        const double dt = std::min(0.1, double(GetFrameTime()));
        const char scripted = size_t(frame) < settings.smokeKeys.size()
            ? static_cast<char>(std::tolower(static_cast<unsigned char>(settings.smokeKeys[size_t(frame)]))) : '\0';
        const auto pressed = [&](int key, char letter) { return IsKeyPressed(key) || scripted == letter; };
        const int enemyCount = int(viewer.catalog().size());
        for (int digit = 1; digit <= std::min(8, enemyCount); ++digit)
            if (IsKeyPressed(KEY_ONE + digit - 1) || scripted == char('0' + digit)) viewer.select(state, digit - 1);
        if (pressed(KEY_LEFT_BRACKET, '[')) viewer.select(state, state.enemy - 1);
        if (pressed(KEY_RIGHT_BRACKET, ']')) viewer.select(state, state.enemy + 1);
        const int clipCount = int(viewer.loaded().def->clips.size());
        if (pressed(KEY_W, 'w') || IsKeyPressed(KEY_UP)) state.clip = (state.clip + clipCount - 1) % clipCount;
        if (pressed(KEY_S, 's') || IsKeyPressed(KEY_DOWN) || pressed(KEY_C, 'c')) state.clip = (state.clip + 1) % clipCount;
        if (pressed(KEY_M, 'm')) state.mode = state.mode == Mode::Sprite ? Mode::Hybrid : state.mode == Mode::Hybrid ? Mode::Model : Mode::Sprite;
        if (pressed(KEY_V, 'v')) state.vfx = !state.vfx;
        if (pressed(KEY_L, 'l')) state.torch = !state.torch;
        if (pressed(KEY_U, 'u')) state.hud = !state.hud;
        if (pressed(KEY_R, 'r')) state.turntable = !state.turntable;
        if (pressed(KEY_TAB, '\t') || scripted == '?') state.help = !state.help;
        if (pressed(KEY_Q, 'q')) state.yaw = wrap360(std::round(state.yaw / 45.0f) * 45.0f - 45.0f);
        if (pressed(KEY_E, 'e')) state.yaw = wrap360(std::round(state.yaw / 45.0f) * 45.0f + 45.0f);
        if (pressed(KEY_SPACE, ' ')) state.paused = !state.paused;
        if (pressed(KEY_F, 'f')) { state.time = 0; state.paused = false; }
        if (pressed(KEY_COMMA, ',')) { state.paused = true; state.time = std::max(0.0, state.time - kStep); }
        if (pressed(KEY_PERIOD, '.')) { state.paused = true; state.time += kStep; }
        const auto zoomBy = [&](int delta) { state.zoom = std::clamp(state.zoom + delta, 1, 8); state.zoomPinned = true; };
        if (pressed(KEY_EQUAL, '+') || IsKeyPressed(KEY_KP_ADD)) zoomBy(1);
        if (pressed(KEY_MINUS, '-') || IsKeyPressed(KEY_KP_SUBTRACT)) zoomBy(-1);
        if (const float wheel = GetMouseWheelMove(); wheel != 0) zoomBy(wheel > 0 ? 1 : -1);
        // 連続回転: A/D / 矢印キー、左ドラッグ。スモークでは a/d が 30° の単発回転になる。
        const float turn = 120.0f * float(dt);
        if (IsKeyDown(KEY_A) || IsKeyDown(KEY_LEFT)) state.yaw = wrap360(state.yaw - turn);
        if (IsKeyDown(KEY_D) || IsKeyDown(KEY_RIGHT)) state.yaw = wrap360(state.yaw + turn);
        if (scripted == 'a') state.yaw = wrap360(state.yaw - 30);
        if (scripted == 'd') state.yaw = wrap360(state.yaw + 30);
        if (IsMouseButtonDown(MOUSE_BUTTON_LEFT)) {
            dragYaw = GetMouseDelta().x * float(kWidth) / std::max(1.0f, float(GetScreenWidth())) * 0.45f;
            state.yaw = wrap360(state.yaw + dragYaw);
        }
        if (state.turntable) state.yaw = wrap360(state.yaw + 36.0f * float(dt));
        if (!state.paused) state.time += dt;
        state.torchAngle += dt * 1.2;
        fpsAverage = fpsAverage == 0 ? dt : fpsAverage * 0.9 + dt * 0.1;
        viewer.setFps(fpsAverage > 0 ? 1.0 / fpsAverage : 0);

        const auto begin = std::chrono::steady_clock::now();
        viewer.render(state);
        renderMs += std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - begin).count();
        if (settings.autoCloseFrames > 0 && frame + 1 == settings.autoCloseFrames && !settings.out.empty())
            exportTarget(viewer.target(), settings.out);

        const Texture2D shown = viewer.target().texture;
        const float sw = float(GetScreenWidth()), sh = float(GetScreenHeight());
        const float scale = std::min(sw / kWidth, sh / kHeight);
        const Rectangle dest{(sw - kWidth * scale) * 0.5f, (sh - kHeight * scale) * 0.5f, kWidth * scale, kHeight * scale};
        BeginDrawing();
        ClearBackground(BLACK);
        DrawTexturePro(shown, {0, 0, float(kWidth), -float(kHeight)}, dest, {0, 0}, 0, WHITE);
        EndDrawing();
        ++frame;
        if (settings.autoCloseFrames > 0 && frame >= settings.autoCloseFrames) break;
    }
    require(glGetError() == GL_NO_ERROR, "OpenGL error during interactive session");
    if (settings.autoCloseFrames > 0) {
        std::cout << "INTERACTIVE_OK frames=" << frame << " enemy=" << viewer.loaded().def->id
                  << " clip=" << viewer.clip(state).name << " mode=" << modeLabel(state.mode)
                  << " vfx=" << (state.vfx ? 1 : 0) << " yaw=" << state.yaw << " gpu=" << viewer.gpu()
                  << " avg_render_ms=" << renderMs / std::max(1, frame) << '\n';
    }
}

} // namespace ev

int wmain(int argc, wchar_t **argv) {
    try {
        if (argc == 2 && std::wstring_view(argv[1]) == L"--help") {
            std::cout << "hd2d_enemy_viewer [--catalog enemy_catalog.json] [--enemy id] [--clip name] [--yaw deg]\n"
                         "  [--time sec] [--mode sprite|hybrid|3d] [--vfx 0|1] [--torch 0|1] [--hud 0|1] [--zoom n]\n"
                         "  [--turntable 0|1] [--out frame.png] [--auto-close-frames N] [--smoke-keys keys]\n"
                         "  [--asset-root dir] [--shader-dir dir]\n"
                         "  --out only            : headless single-frame capture (no window)\n"
                         "  --auto-close-frames N : interactive window, N frames, exit code 0\n";
            return 0;
        }
        ev::run(ev::parseSettings(argc, argv));
        return 0;
    } catch (const std::exception &error) {
        std::cerr << "hd2d_enemy_viewer: " << error.what() << '\n';
        return 1;
    }
}
