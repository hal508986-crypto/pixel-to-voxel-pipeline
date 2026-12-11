#include "glb_vfx_player.h"
#define SPRITE_BAKER_LIBRARY
#include "sprite_baker.cpp"
#include "hd2d_hybrid_state.h"
// E8.1共有ヘッダー内の既存警告だけを、このinclude範囲に限って抑制する。
#pragma warning(push)
#pragma warning(disable: 4100 4457 4459)
#include "envfx_hybrid_fog.h"
#pragma warning(pop)

#include <memory>
#include <numeric>
#include <tuple>

#ifdef HD2D_HYBRID_REQUEST_DGPU
extern "C" {
__declspec(dllexport) unsigned long NvOptimusEnablement = 1;
__declspec(dllexport) int AmdPowerXpressRequestHighPerformance = 1;
}
#endif

namespace hybrid {

constexpr int width = 640, height = 360, tickRate = 60;
constexpr float ppm = 41.625f;
constexpr double tick = 1.0 / tickRate;
constexpr int windup = 30, switchToModel = 54, returnStart = 138, switchToSprite = 183;
constexpr int demoEnd = 198;
constexpr Vector3 focus{14, 0.66f, 15};
constexpr std::array<std::pair<const char *, int>, 3> stressCases{{
    {"Idle", 33}, {"Walk", 34}, {"FlameSlash", 33}}};

std::string readText(const fs::path &path) {
    std::ifstream file(path, std::ios::binary);
    require(bool(file), "Cannot open " + path.u8string());
    return {std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>()};
}

Json readJson(const fs::path &path) { return JsonReader(readText(path)).parse(); }
double scalar(const Json &obj, const char *key) { return obj.field(key, Json::Number).number; }
std::string label(const Json &obj, const char *key) { return obj.field(key, Json::String).string; }
Vector3 vector(const Json &obj, const char *key) { return jsonVector(obj.field(key, Json::Array)); }

fs::path executableFolder() {
    std::wstring buffer(32768, L'\0');
    const auto size = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
    require(size > 0 && size < buffer.size(), "Cannot resolve hybrid executable directory");
    buffer.resize(size);
    return fs::path(buffer).parent_path();
}

fs::path hybridShaderFolder() {
    for (const auto &dir : {executableFolder() / "shaders", fs::current_path() / "viewer/shaders"})
        if (fs::is_regular_file(dir / "hd2d_3d_outline_post.fs")) return dir;
    throw std::runtime_error("Hybrid shaders not found");
}

struct Cell {
    double time;
    int page;
    Rectangle rect;
};

struct ClipFrames {
    Clip clip;
    std::array<std::vector<Cell>, 8> directions;
};

struct Manifest {
    fs::path dir, model;
    std::string id, hash;
    std::map<std::string, ClipFrames, std::less<>> clips;
    std::array<Vector3, 8> right{}, up{}, forward{};
    std::array<std::vector<fs::path>, 3> maps;
    std::array<std::vector<std::pair<int, int>>, 3> pageSizes;
    std::uint64_t atlasBytes = 0;
    Vector2 pivot{}, depthRange{};
    float pixelsPerMeter = 0;
    BatchSpec overrides;

    explicit Manifest(const std::string &assetId)
        : dir(fs::path("outputs/sprites_relight") / assetId), id(assetId) {
        const auto data = readJson(dir / "manifest.json");
        model = fs::u8path(label(data, "source_glb_path"));
        hash = label(data, "source_glb_sha256");
        pixelsPerMeter = static_cast<float>(scalar(data, "ppm"));
        require(pixelsPerMeter > 0, "Invalid sprite scale");
        const auto &xy = data.field("pivot_xy", Json::Array).array;
        require(xy.size() == 2, "Invalid sprite pivot");
        pivot = {xy[0].asFloat(), xy[1].asFloat()};
        const auto &camera = data.field("camera", Json::Object);
        require(label(camera, "projection") == "orthographic" &&
                scalar(camera, "elevation") == 30, "Unsupported baked camera");
        const auto &directions = camera.field("directions", Json::Array).array;
        require(directions.size() == right.size(), "Expected eight baked directions");
        for (size_t i = 0; i < directions.size(); ++i) {
            const auto &entry = directions[i];
            require(entry.field("dir_index", Json::Number).asInt() == static_cast<int>(i) &&
                    scalar(entry, "yaw") == 45.0 * static_cast<double>(i), "Invalid direction index");
            right[i] = vector(entry, "right");
            up[i] = vector(entry, "up");
            forward[i] = vector(entry, "forward");
        }
        const auto &mapData = data.field("maps", Json::Object);
        const auto &depth = mapData.field("depth", Json::Object);
        depthRange = {depth.field("depth_near", Json::Number).asFloat(),
                      depth.field("depth_far", Json::Number).asFloat()};
        size_t mapIndex = 0;
        for (const auto *name : {"color", "normal", "depth"}) {
            const auto &map = mapData.field(name, Json::Object);
            auto &pages = maps[mapIndex];
            for (const auto &entry : map.field("pages", Json::Array).array) {
                require(entry.field("index", Json::Number).asInt() == static_cast<int>(pages.size()),
                        "Atlas pages are out of order");
                pages.push_back(dir / fs::u8path(label(entry, "path")));
                const int w = entry.field("width", Json::Number).asInt();
                const int h = entry.field("height", Json::Number).asInt();
                require(w > 0 && h > 0 && w <= 32768 && h <= 32768, "Invalid atlas dimensions");
                pageSizes[mapIndex].emplace_back(w, h);
                atlasBytes += static_cast<std::uint64_t>(w) * h * 4;
            }
            require(!pages.empty() && pages.size() == maps[0].size(), "Atlas page count mismatch");
            ++mapIndex;
        }
        for (const auto &entry : data.field("clips", Json::Array).array) {
            ClipFrames loaded{};
            loaded.clip = {label(entry, "name"), scalar(entry, "duration_sec"),
                           entry.field("loop", Json::Bool).boolean, {}};
            for (const auto &event : entry.field("events", Json::Array).array) {
                const double time = scalar(event, "time_sec");
                require(time >= 0 && time <= loaded.clip.duration_sec, "Clip event outside the timeline");
                loaded.clip.events.push_back({label(event, "name"), time});
            }
            std::stable_sort(loaded.clip.events.begin(), loaded.clip.events.end(),
                             [](const auto &a, const auto &b) { return a.time_sec < b.time_sec; });
            const auto &clipDirections = entry.field("directions", Json::Array).array;
            require(clipDirections.size() == loaded.directions.size(), "Missing clip directions");
            for (const auto &direction : clipDirections) {
                const int index = direction.field("dir_index", Json::Number).asInt();
                require(index >= 0 && index < 8, "Invalid clip direction");
                auto &frames = loaded.directions[static_cast<size_t>(index)];
                require(frames.empty(), "Duplicate clip direction");
                for (const auto &frame : direction.field("frames", Json::Array).array) {
                    const auto &r = frame.field("rect", Json::Array).array;
                    const auto time = scalar(frame, "timestamp_sec");
                    const int page = frame.field("page", Json::Number).asInt();
                    require(r.size() == 4 && page >= 0 && static_cast<size_t>(page) < maps[0].size() &&
                            time >= 0 && time <= loaded.clip.duration_sec &&
                            (frames.empty() || time > frames.back().time), "Invalid atlas frame");
                    frames.push_back({time, page, {r[0].asFloat(), r[1].asFloat(),
                                                   r[2].asFloat(), r[3].asFloat()}});
                }
                require(!frames.empty() && frames.front().time == 0, "Missing initial atlas frame");
            }
            const std::string name = loaded.clip.name;
            require(clips.emplace(name, std::move(loaded)).second, "Duplicate clip");
        }
        readDirectionOverrides(data, overrides);
    }

    Manifest(std::string assetId, fs::path glb) : model(std::move(glb)), id(std::move(assetId)) {
        const SourceGlb source(model);
        hash = sha256(source.bytes.data(), source.bytes.size());
        for (const auto &info : clipInfo(source)) {
            ClipFrames loaded{};
            loaded.clip = {info.name, info.duration, info.loop.value_or(false), {}};
            clips.emplace(info.name, std::move(loaded));
        }
    }

    const Clip &clip(const std::string &name) const { return clips.at(name).clip; }

    const Cell &cell(const CharacterState &state, size_t direction) const {
        const auto &frames = clips.at(state.clip_name).directions[direction];
        const auto next = std::upper_bound(frames.begin(), frames.end(), state.clip_time_sec + 1e-12,
                                           [](double time, const Cell &frame) { return time < frame.time; });
        return next == frames.begin() ? frames.front() : *std::prev(next);
    }
};

CharacterState character(const Manifest &manifest, Position pos, const std::string &name) {
    CharacterState state;
    state.character_id = name;
    state.asset_id = manifest.id;
    state.source_glb_sha256 = manifest.hash;
    state.world_pos = pos;
    state.hp = 73;
    state.mp = 18;
    state.event_history.reserve(128);
    return state;
}

auto persistent(const CharacterState &s) {
    return std::tie(s.character_id, s.asset_id, s.source_glb_sha256, s.equipment_variant,
        s.world_pos, s.root_motion_offset, s.facing_yaw_deg, s.hp, s.max_hp, s.mp, s.palette_id);
}

auto timeline(const CharacterState &s) {
    return std::tie(s.clip_name, s.clip_cycle_index, s.clip_duration_sec,
                    s.clip_loop, s.continuous_time_sec, s.cycle_start_sec);
}

bool sameHistory(const std::vector<FiredEvent> &a, const std::vector<FiredEvent> &b, bool compareMode) {
    if (a.size() != b.size()) return false;
    for (size_t i = 0; i < a.size(); ++i) {
        if (std::tie(a[i].event_name, a[i].cycle_index, a[i].continuous_time_sec) !=
            std::tie(b[i].event_name, b[i].cycle_index, b[i].continuous_time_sec) ||
            (compareMode && a[i].fired_while_mode != b[i].fired_while_mode)) return false;
    }
    return true;
}

void appendEvents(std::ostream &out, const CharacterState &state) {
    out << '[';
    bool first = true;
    for (const auto &event : state.event_history) {
        if (!std::exchange(first, false)) out << ',';
        out << "{\"event_name\":" << quoted(event.event_name)
            << ",\"cycle_index\":" << event.cycle_index
            << ",\"continuous_time_sec\":" << event.continuous_time_sec
            << ",\"fired_while_mode\":" << quoted(representationName(event.fired_while_mode)) << '}';
    }
    out << ']';
}

void stress(std::ostream &out, const Manifest &hero, const Manifest &slime) {
    EventDispatcher dispatcher;
    SwitchController views;
    out << "{\"roundtrips\":100,\"stress\":[";
    int caseIndex = 0;
    for (const auto &[name, count] : stressCases) {
        CharacterState state = character(hero, {14, 0, 15}, "hero");
        state.equipment_variant = "test-loadout";
        state.palette_id = "test-palette";
        state.facing_yaw_deg = 45;
        state.root_motion_offset = {.25f, -.125f, .5f};
        const auto &clip = hero.clip(name);
        dispatcher.play(state, clip);
        auto baseline = state;
        int resets = 0;
        for (int i = 0; i < count; ++i) {
            auto before = state;
            for (const auto mode : {RenderRep::Model3D, RenderRep::Sprite2D}) {
                if (!views.request(state, mode, TransitionMode::HardCut) ||
                    state.active_renderer != mode || persistent(state) != persistent(before) ||
                    timeline(state) != timeline(before) ||
                    std::memcmp(&state.clip_time_sec, &before.clip_time_sec, sizeof(double)) != 0 ||
                    !sameHistory(state.event_history, before.event_history, true)) ++resets;
                dispatcher.advance(state, clip, 1.0 / 16);
                dispatcher.advance(baseline, clip, 1.0 / 16);
                before = state;
            }
        }
        std::map<std::pair<std::string, std::uint64_t>, int> seen;
        int duplicates = 0, missing = 0;
        for (const auto &event : state.event_history)
            duplicates += seen[{event.event_name, event.cycle_index}]++ > 0;
        for (const auto &event : baseline.event_history)
            missing += seen.count({event.event_name, event.cycle_index}) == 0;
        if (timeline(state) != timeline(baseline) || state.clip_time_sec != baseline.clip_time_sec ||
            !sameHistory(state.event_history, baseline.event_history, false)) ++resets;
        if (caseIndex++) out << ',';
        out << "{\"clip\":" << quoted(name) << ",\"roundtrips\":" << count
            << ",\"missing\":" << missing << ",\"duplicates\":" << duplicates
            << ",\"state_resets\":" << resets << ",\"events\":" << state.event_history.size()
            << ",\"event_history\":";
        appendEvents(out, state);
        out << '}';
    }
    CharacterState leaper = character(slime, {}, "leaper");
    const auto &hop = slime.clip("Hop");
    dispatcher.play(leaper, hop);
    dispatcher.advance(leaper, hop, hop.duration_sec);
    out << "],\"hop_events\":[";
    bool first = true;
    for (const auto &event : leaper.event_history) {
        if (!std::exchange(first, false)) out << ',';
        out << quoted(event.event_name);
    }
    CharacterState boundary;
    const Clip edges{"boundaries", 1, true, {{"start", 0}, {"end", 1}, {"end", 1}}};
    dispatcher.play(boundary, edges);
    dispatcher.advance(boundary, edges, 2);
    out << "],\"boundary_events\":[";
    first = true;
    for (const auto &event : boundary.event_history) {
        if (!std::exchange(first, false)) out << ',';
        out << quoted(event.event_name + ':' + std::to_string(event.cycle_index));
    }
    CharacterState cameraActor;
    out << "],\"camera_changes\":[";
    first = true;
    auto observe = [&](const char *name) {
        if (!std::exchange(first, false)) out << ',';
        out << quoted(name);
    };
    views.setCamera(cameraActor, {55, 30, 1}, observe);
    const bool blocked = !views.request(cameraActor, RenderRep::Sprite2D, TransitionMode::HardCut);
    views.setCamera(cameraActor, {}, observe);
    views.request(cameraActor, RenderRep::Sprite2D, TransitionMode::HardCut);
    observe(representationName(cameraActor.active_renderer));
    out << "],\"sprite_blocked_during_orbit\":" << blocked << '}';
}

Vector3 anchor(const CharacterState &s) {
    return {s.world_pos[0] + s.root_motion_offset[0],
            s.world_pos[1] + s.root_motion_offset[1],
            s.world_pos[2] + s.root_motion_offset[2]};
}

class CutIn {
    const Manifest &manifest;
    EventDispatcher dispatcher;
    int frame = 0;
    double impactTime = -1;
    size_t eventCursor = 0;
    const float initialProxy;

public:
    SwitchController views;
    CharacterState &hero;
    TransitionMode style;

    CutIn(const Manifest &data, CharacterState &state, TransitionMode mode)
        : manifest(data), initialProxy(state.shadow_proxy_alpha), hero(state), style(mode) {
        views.request(hero, RenderRep::Sprite2D, TransitionMode::HardCut);
        hero.transition_state = Transition::None;
        hero.transition_progress = 1;
        eventCursor = hero.event_history.size();
        dispatcher.play(hero, manifest.clip("Walk"));
    }

    void step() {
        dispatcher.advance(hero, manifest.clip(hero.clip_name), tick);
        while (eventCursor < hero.event_history.size()) {
            const auto &event = hero.event_history[eventCursor++];
            if (event.event_name == "impact") impactTime = event.continuous_time_sec;
        }
        ++frame;
        if (frame == windup) dispatcher.play(hero, manifest.clip("FlameSlash"));
        if (frame == switchToModel) views.request(hero, RenderRep::Model3D, style);
        if (frame > switchToModel && frame < switchToSprite) {
            const float envelope = frame <= returnStart
                ? smooth(static_cast<float>(frame - switchToModel) / 54.0f)
                : smooth(static_cast<float>(switchToSprite - frame) / (switchToSprite - returnStart));
            const float drift = std::sin(static_cast<float>(frame - switchToModel) * 0.018f);
            views.setCamera(hero, {45 - (24 + 8 * drift) * envelope,
                                   30 - 10 * envelope, 1 + 0.29f * envelope});
        }
        if (frame == switchToSprite) {
            views.setCamera(hero, {});
            views.request(hero, RenderRep::Sprite2D, style);
        }
        if (frame == switchToSprite + 3) dispatcher.play(hero, manifest.clip("Idle"));
        const float enter = smooth(static_cast<float>(frame - (switchToModel - 10)) / 8);
        const float exit = smooth(static_cast<float>(frame - switchToSprite) / 10);
        hero.shadow_proxy_alpha = initialProxy * (1 - smooth(static_cast<float>(frame) / 10)) +
                                  enter * (1 - exit);
        const int since = frame < switchToSprite ? frame - switchToModel : frame - switchToSprite;
        const bool flash = style == TransitionMode::FlashMask && frame < switchToSprite &&
                           since >= 0 && since < 3;
        hero.transition_state = flash ? Transition::FlashMask :
            ((enter > 0 && enter < 1) || (exit > 0 && exit < 1) ? Transition::ShadowFade : Transition::None);
        hero.transition_progress = flash ? double(since) / 3 :
            (frame < switchToModel ? enter : (frame >= switchToSprite ? exit : 1));
    }

    bool done() const { return frame >= demoEnd; }
    bool flashing() const {
        return hero.transition_state == Transition::FlashMask && frame < switchToSprite;
    }
    double effectAge() const { return impactTime < 0 ? -1 : std::max(0.0, hero.continuous_time_sec - impactTime); }
};

struct WindowContext {
    explicit WindowContext(bool interactive, bool fieldMode = false) {
        SetTraceLogLevel(LOG_WARNING);
        SetLoadFileDataCallback(readFile);
        SetConfigFlags(interactive ? FLAG_WINDOW_RESIZABLE | FLAG_VSYNC_HINT : FLAG_WINDOW_HIDDEN);
        InitWindow(interactive || fieldMode ? 1280 : width, interactive || fieldMode ? 720 : height,
                   "HD-2D Hybrid Viewer");
        require(IsWindowReady(), "OpenGL context initialization failed");
        SetSaveFileDataCallback(writeFile);
    }
    ~WindowContext() { CloseWindow(); }
};

struct Program {
    Shader value;
    explicit Program(Shader shader) : value(shader) {
        require(value.id != rlGetShaderIdDefault() && IsShaderValid(value), "Shader compilation failed");
    }
    ~Program() { UnloadShader(value); }
    Program(const Program &) = delete;
    Program &operator=(const Program &) = delete;
};

struct ActorTarget {
    RenderTexture2D value{};
    ActorTarget(int w = width, int h = height) {
        value.id = rlLoadFramebuffer();
        value.texture = {rlLoadTexture(nullptr, w, h, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, 1),
                         w, h, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8};
        value.depth = {rlLoadTextureDepth(w, h, false), w, h, 1, 0};
        rlFramebufferAttach(value.id, value.texture.id, RL_ATTACHMENT_COLOR_CHANNEL0,
                            RL_ATTACHMENT_TEXTURE2D, 0);
        rlFramebufferAttach(value.id, value.depth.id, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0);
        require(rlFramebufferComplete(value.id), "Character framebuffer is incomplete");
        rlDisableFramebuffer();
        SetTextureFilter(value.texture, TEXTURE_FILTER_POINT);
    }
    ~ActorTarget() {
        rlUnloadFramebuffer(value.id);
        UnloadTexture(value.texture);
    }
};

struct CameraDraw {
    CameraState state;
    Camera3D camera;
    Matrix vp;
    Vector3 right, up, forward;
    int renderWidth, renderHeight;
    bool continuous = false;

    CameraDraw(CameraState settings, Vector3 target, bool parity = false, int pixelScale = 1)
        : state(settings), renderWidth(width * pixelScale), renderHeight(height * pixelScale) {
        Options options;
        options.width = width;
        options.height = height;
        options.ppm = ppm * state.zoom;
        options.elevation = state.elevation;
        options.pivot = parity ? Vector2{320, 224} : Vector2{320, 180};
        const auto view = makeView(options, yawRadians(state.yaw));
        camera = view.camera;
        camera.target = Vector3Add(camera.target, target);
        camera.position = Vector3Add(camera.position, target);
        right = view.right;
        up = view.up;
        forward = view.forward;
        const double halfHeight = camera.fovy * 0.5;
        const double halfWidth = halfHeight * width / height;
        vp = MatrixMultiply(GetCameraMatrix(camera), MatrixOrtho(-halfWidth, halfWidth, -halfHeight,
            halfHeight, rlGetCullDistanceNear(), rlGetCullDistanceFar()));
    }
};

size_t direction(const CharacterState &state, const CameraDraw &view) {
    return static_cast<size_t>(state.sprite_direction < 0
        ? snapDirection(view.state.yaw - state.facing_yaw_deg) : state.sprite_direction);
}

void set(Shader shader, const char *name, const float &v) {
    SetShaderValue(shader, GetShaderLocation(shader, name), &v, SHADER_UNIFORM_FLOAT);
}
void set(Shader shader, const char *name, const int &v) {
    SetShaderValue(shader, GetShaderLocation(shader, name), &v, SHADER_UNIFORM_INT);
}
void set(Shader shader, const char *name, const Vector2 &v) {
    SetShaderValue(shader, GetShaderLocation(shader, name), &v, SHADER_UNIFORM_VEC2);
}
void set(Shader shader, const char *name, const Vector3 &v) {
    SetShaderValue(shader, GetShaderLocation(shader, name), &v, SHADER_UNIFORM_VEC3);
}
void set(Shader shader, const char *name, const Vector4 &v) {
    SetShaderValue(shader, GetShaderLocation(shader, name), &v, SHADER_UNIFORM_VEC4);
}
void sampler(Shader shader, const char *name, Texture2D texture) {
    SetShaderValueTexture(shader, GetShaderLocation(shader, name), texture);
}

struct Light {
    Vector4 position{}, color{};
    float intensity() const { return color.w; }

    static Light burst(const CharacterState &state, double age) {
        if (age < 0 || age > 0.54) return {};
        const auto p = anchor(state);
        const float yaw = static_cast<float>(yawRadians(state.facing_yaw_deg));
        return {{p.x + std::sin(yaw) * 1.25f, p.y + 0.95f, p.z + std::cos(yaw) * 1.25f, 4.4f},
                {1, 0.24f, 0.045f, 6 * (1 - smooth(static_cast<float>(age / .54)))}};
    }
};

void lighting(Shader shader, const Light &point) {
    set(shader, "shadingModel", 2);
    set(shader, "dirLight", Vector3Normalize(keyLight));
    set(shader, "dirColor", Vector3{1, 1, 1});
    set(shader, "pointCount", point.intensity() > 0 ? 1 : 0);
    if (point.intensity() > 0) {
        set(shader, "pointPositionRadius[0]", point.position);
        set(shader, "pointColorIntensity[0]", point.color);
    }
}

std::string expandLighting(std::string shader, const fs::path &dir) {
    const std::string directive = "#include \"relight_lighting.glsl\"";
    const auto location = shader.find(directive);
    if (location != std::string::npos)
        shader.replace(location, directive.size(), readText(dir / "relight_lighting.glsl"));
    return shader;
}

Shader hybridShader(const fs::path &dir, const char *variant, bool withLight = false) {
    auto text = readText(dir / "hd2d_3d_outline_post.fs");
    text.insert(text.find('\n') + 1, std::string("#define ") + variant + "\n" +
                (withLight ? readText(dir / "relight_lighting.glsl") + "\n" : ""));
    return LoadShaderFromMemory(nullptr, text.c_str());
}

class SpriteRenderer {
    const Manifest &manifest;
    std::array<std::vector<Texture2D>, 3> atlas;

public:
    explicit SpriteRenderer(const Manifest &data) : manifest(data) {
        try { upload(data); }
        catch (...) { release(); throw; }
    }

    ~SpriteRenderer() { release(); }

private:
    void upload(const Manifest &data) {
        GLint limit = 0;
        glGetIntegerv(GL_MAX_TEXTURE_SIZE, &limit);
        for (size_t map = 0; map < atlas.size(); ++map) {
            atlas[map].reserve(data.maps[map].size());
            for (size_t page = 0; page < data.maps[map].size(); ++page) {
                const auto &path = data.maps[map][page];
                const auto [w, h] = data.pageSizes[map][page];
                Image image = LoadImage(path.u8string().c_str());
                if (!IsImageValid(image) || image.width != w || image.height != h || w > limit || h > limit ||
                    image.format != PIXELFORMAT_UNCOMPRESSED_R8G8B8A8 || image.mipmaps != 1) {
                    UnloadImage(image);
                    throw std::runtime_error("Invalid atlas or texture limit exceeded: " + path.u8string());
                }
                const auto texture = LoadTextureFromImage(image);
                UnloadImage(image);
                require(IsTextureValid(texture), "Atlas GPU upload failed");
                SetTextureFilter(texture, TEXTURE_FILTER_POINT);
                SetTextureWrap(texture, TEXTURE_WRAP_CLAMP);
                atlas[map].push_back(texture);
            }
        }
        for (size_t page = 0; page < atlas[0].size(); ++page) {
            for (size_t map = 1; map < atlas.size(); ++map)
                require(atlas[map][page].width == atlas[0][page].width &&
                        atlas[map][page].height == atlas[0][page].height, "Atlas map size mismatch");
        }
        for (const auto &entry : data.clips)
            for (const auto &frames : entry.second.directions)
                for (const auto &frame : frames) {
                    const auto &texture = atlas[0][static_cast<size_t>(frame.page)];
                    require(frame.rect.x >= 0 && frame.rect.y >= 0 &&
                            frame.rect.width > 0 && frame.rect.height > 0 &&
                            frame.rect.x + frame.rect.width <= static_cast<float>(texture.width) &&
                            frame.rect.y + frame.rect.height <= static_cast<float>(texture.height),
                            "Atlas cell is outside the page");
                }
    }

    void release() const {
        for (const auto &pages : atlas) for (const auto texture : pages) UnloadTexture(texture);
    }

public:
    void draw(const CharacterState &state, const CameraDraw &view, Shader shader, const Light &light) const {
        const size_t dir = direction(state, view);
        const auto &frame = manifest.cell(state, dir);
        const auto origin = anchor(state);
        const auto screen = GetWorldToScreenEx(origin, view.camera, view.renderWidth, view.renderHeight);
        const float scale = ppm * view.state.zoom / manifest.pixelsPerMeter *
                            (static_cast<float>(view.renderHeight) / height);
        const auto page = static_cast<size_t>(frame.page);
        const auto &rect = frame.rect;
        const float yaw = static_cast<float>(yawRadians(state.facing_yaw_deg));
        // 軌道カメラ中の脇役は焼き済み方向の色と法線を使い、深度はビルボード面に固定する。
        BeginShaderMode(shader);
        lighting(shader, light);
        set(shader, "cell", Vector4{rect.x, rect.y, rect.width, rect.height});
        set(shader, "pivot", manifest.pivot);
        set(shader, "ppm", manifest.pixelsPerMeter);
        set(shader, "depthRange", manifest.depthRange);
        set(shader, "anchor", origin);
        set(shader, "viewRight", view.right);
        set(shader, "viewUp", view.up);
        set(shader, "viewForward", view.forward);
        const float relative = view.state.yaw - state.facing_yaw_deg - 45.0f * static_cast<float>(dir);
        const bool aligned = std::abs(std::remainder(relative, 360.0f)) < .001f && view.state.elevation == 30;
        set(shader, "useBakedDepth", (view.continuous ? aligned : view.state.baked()) ? 1 : 0);
        set(shader, "bakedRight", rotateLightWithCamera(manifest.right[dir], yaw));
        set(shader, "bakedUp", rotateLightWithCamera(manifest.up[dir], yaw));
        set(shader, "bakedForward", rotateLightWithCamera(manifest.forward[dir], yaw));
        SetShaderValueMatrix(shader, GetShaderLocation(shader, "viewProjection"), view.vp);
        sampler(shader, "normalTex", atlas[1][page]);
        sampler(shader, "depthTex", atlas[2][page]);
        DrawTexturePro(atlas[0][page], rect, {screen.x - (manifest.pivot.x + .5f) * scale,
            screen.y - (manifest.pivot.y + .5f) * scale, rect.width * scale, rect.height * scale},
            {}, 0, WHITE);
        EndShaderMode();
    }
};

class GlbRenderer {
    const Manifest &manifest;
    Asset asset;
    Animations animations;
    std::vector<ClipInfo> info;
    std::map<std::string, int, std::less<>> indices;
    BatchSpec directions;

    static const fs::path &checkDigest(const Manifest &m, const SourceGlb &source) {
        require(sha256(source.bytes.data(), source.bytes.size()) == m.hash, "Atlas/GLB SHA-256 mismatch: " + m.id);
        return m.model;
    }

public:
    GlbRenderer(const Manifest &m, const BakeShader &shader) : GlbRenderer(m, shader, SourceGlb(m.model)) {}

    int draw(const CharacterState &state, const CameraDraw &view, const BakeShader &shader, const Light &light) const {
        const int index = indices.at(state.clip_name);
        const size_t dir = direction(state, view);
        const CameraState relative{view.state.yaw - state.facing_yaw_deg, view.state.elevation, view.state.zoom};
        const bool bakedPose = manifest.atlasBytes && relative.baked() && !view.continuous &&
                               state.equipment_variant == "default";
        const double time = bakedPose ? manifest.cell(state, dir).time : state.clip_time_sec;
        const auto it = directions.overrides.find({state.clip_name, static_cast<float>(dir) * 45});
        const auto *edit = it != directions.overrides.end() && bakedPose ? &it->second : nullptr;
        const float strength = edit ? edit->strength(time) : 0;
        sampleTime(asset, animations.data[index], index, info[static_cast<size_t>(index)],
                   std::min(time, info[static_cast<size_t>(index)].duration),
                   strength != 0 ? &edit->bones : nullptr, strength);
        const auto p = anchor(state);
        const auto world = MatrixMultiply(MatrixRotateY(static_cast<float>(yawRadians(
            state.facing_yaw_deg + (edit ? strength * edit->rootYaw : 0)))), MatrixTranslate(p.x, p.y, p.z));
        lighting(shader.shader, light);
        BeginMode3D(view.camera);
        drawMeshes(MatrixMultiply(asset.model.transform, world), shader);
        EndMode3D();
        return asset.model.meshCount;
    }

    const Model &gpuModel() const { return asset.model; }

private:
    GlbRenderer(const Manifest &m, const BakeShader &shader, const SourceGlb &source)
        : manifest(m), asset(checkDigest(m, source)), animations(m.model), info(clipInfo(source)),
          directions(m.overrides) {
        asset.prepare();
        validateClips(asset, animations, info);
        bindSkinAttributes(asset, shader);
        for (const auto &entry : manifest.clips) {
            const int index = findClip(animations, entry.first,
                [this](int i) -> const std::string & { return info[static_cast<size_t>(i)].name; });
            const auto &clip = info[static_cast<size_t>(index)];
            require(std::abs(clip.duration - entry.second.clip.duration_sec) < 1e-5,
                    "Atlas/GLB duration mismatch: " + entry.first);
            indices.emplace(entry.first, index);
        }
        for (auto &entry : directions.overrides)
            for (const auto &[name, angles] : entry.second.namedBones)
                entry.second.bones.emplace_back(findBone(asset.model, name), angles);
    }

    void drawMeshes(Matrix world, const BakeShader &shader) const {
        for (int i = 0; i < asset.model.meshCount; ++i) {
            const auto &mesh = asset.model.meshes[i];
            set(shader.shader, "useSkinning", mesh.boneIds ? 1 : 0);
            Material material = asset.model.materials[asset.model.meshMaterial[i]];
            material.shader = shader.shader;
            DrawMesh(mesh, material, world);
        }
    }
};

class Field {
    struct Tile { const Model *model; Vector3 pos; Matrix world; bool actor; };
    std::map<std::string, Model, std::less<>> models;
    std::vector<Tile> tiles;

public:
    Field() {
        const auto scene = readJson("outputs/srpg_field_30x30/scene_cpp.json");
        for (const auto &entry : scene.field("instances", Json::Array).array) {
            const auto path = label(entry, "model");
            // 元のフィールドに置かれた表示用キャラは、デモの3体と入れ替える。
            if (path.find("/ibuki_v2/") != std::string::npos) continue;
            auto [it, inserted] = models.try_emplace(path);
            if (inserted) {
                it->second = LoadModel(path.c_str());
                require(IsModelValid(it->second), "Field GLB load failed: " + path);
                for (int i = 0; i < it->second.materialCount; ++i) {
                    const auto texture = it->second.materials[i].maps[MATERIAL_MAP_ALBEDO].texture;
                    SetTextureFilter(texture, TEXTURE_FILTER_POINT);
                }
            }
            const auto pos = vector(entry, "pos");
            const auto scale = entry.field("scale", Json::Number).asFloat();
            const auto yaw = entry.field("rot_y", Json::Number).asFloat();
            const auto local = MatrixMultiply(MatrixScale(scale, scale, scale),
                                              MatrixRotateY(static_cast<float>(yawRadians(yaw))));
            const auto model = &it->second;
            tiles.push_back({model, pos, MatrixMultiply(model->transform, MatrixMultiply(local,
                             MatrixTranslate(pos.x, pos.y, pos.z))), model->boneCount > 0});
        }
    }

    ~Field() { for (auto &entry : models) UnloadModel(entry.second); }

    int draw(const CameraDraw &view, const BakeShader &shader, const Light &light) const {
        int draws = 0;
        lighting(shader.shader, light);
        set(shader.shader, "useSkinning", 0);
        for (const auto &tile : tiles) {
            if (tile.actor) continue;
            const auto delta = Vector3Subtract(tile.pos, view.camera.target);
            // 画面外に十分な余裕を残してタイルを除外する。
            if (std::abs(Vector3DotProduct(delta, view.right)) > 11 ||
                std::abs(Vector3DotProduct(delta, view.up)) > 8) continue;
            for (int i = 0; i < tile.model->meshCount; ++i) {
                Material mat = tile.model->materials[tile.model->meshMaterial[i]];
                mat.shader = shader.shader;
                DrawMesh(tile.model->meshes[i], mat, tile.world);
                ++draws;
            }
        }
        return draws;
    }

    const auto &gpuModels() const { return models; }
};

class SlashEffect {
    glb_vfx::GlbNodeVfx vfx;
    Material material{};

public:
    SlashEffect() {
        glb_vfx::GlbRaw raw;
        require(raw.Load("outputs/akane/vfx/vfx_crimson_crescent.glb") &&
                vfx.LoadFrom(raw) && !vfx.clips.empty(), "Crimson crescent VFX load failed");
        material = LoadMaterialDefault();
    }

    ~SlashEffect() {
        material.maps[MATERIAL_MAP_DIFFUSE].texture = {rlGetTextureIdDefault(), 1, 1, 1,
                                                       PIXELFORMAT_UNCOMPRESSED_R8G8B8A8};
        UnloadMaterial(material);
        vfx.Unload();
    }

    int draw(const CharacterState &hero, double age) {
        if (age < 0 || age >= vfx.clips.front().duration) return 0;
        int draws = 0;
        const auto p = anchor(hero);
        const float yaw = static_cast<float>(yawRadians(hero.facing_yaw_deg));
        const auto world = MatrixMultiply(MatrixRotateY(yaw), MatrixTranslate(p.x, p.y + .23f, p.z));
        vfx.Evaluate(0, static_cast<float>(age));
        for (const auto &node : vfx.nodes) {
            if (node.meshIdx < 0 || std::max({node.curS.x, node.curS.y, node.curS.z}) < .005f) continue;
            for (const auto &primitive : vfx.meshes[static_cast<size_t>(node.meshIdx)]) {
                if (primitive.matIdx < 0) continue;
                const auto &mat = vfx.materials[static_cast<size_t>(primitive.matIdx)];
                material.maps[MATERIAL_MAP_DIFFUSE].color = mat.baseColor;
                material.maps[MATERIAL_MAP_DIFFUSE].texture = mat.hasBaseTex ? mat.baseTex : vfx.whiteTex;
                DrawMesh(primitive.mesh, material, MatrixMultiply(node.world, world));
                ++draws;
            }
        }
        const float t = static_cast<float>(age);
        for (int i = 0; i < 32; ++i) {
            const float id = static_cast<float>(i);
            const float phase = yaw - 1.85f + id * .119f;
            const float radius = 0.48f + (.45f + std::fmod(id * .19f, .72f)) * (1 + 5 * t);
            const float lift = .17f + std::fmod(id * .313f, .8f) * (1 + 1.8f * t);
            const float size = (.038f + std::fmod(id * .037f, .046f)) * (1 - smooth(t / .7f));
            const Vector3 pos{p.x + std::sin(phase) * radius, p.y + lift, p.z + std::cos(phase) * radius};
            DrawCube(pos, size, size * 1.35f, size, i % 3 == 0 ? Color{255, 243, 171, 255} :
                        (i % 3 == 1 ? Color{255, 171, 57, 255} : Color{202, 35, 61, 255}));
        }
        return draws + 1;  // 粒子のキューブは同一の raylib バッチで描く。
    }

    const auto &gpuVfx() const { return vfx; }
};

struct ActorDraws {
    int sprites = 0, models = 0, shadows = 0;
};

void drawContactShadow(const CharacterState &state, Shader shader) {
    const auto p = anchor(state);
    glEnable(GL_BLEND);
    glDepthMask(GL_FALSE);
    glDisable(GL_CULL_FACE);
    BeginShaderMode(shader);
    set(shader, "proxyAlpha", state.shadow_proxy_alpha);
    constexpr float radius = 2;
    const float y = state.world_pos[1] + .015f;
    rlBegin(RL_QUADS);
    rlColor4ub(255, 255, 255, 255);
    rlTexCoord2f(0, 0); rlVertex3f(p.x - radius, y, p.z - radius);
    rlTexCoord2f(0, 1); rlVertex3f(p.x - radius, y, p.z + radius);
    rlTexCoord2f(1, 1); rlVertex3f(p.x + radius, y, p.z + radius);
    rlTexCoord2f(1, 0); rlVertex3f(p.x + radius, y, p.z - radius);
    rlEnd();
    EndShaderMode();
    prepareOpaquePass();
}

class Renderer {
    const fs::path shaders = hybridShaderFolder();
    Program sprite{hybridShader(shaders, "HYBRID_SPRITE", true)};
    Program outline{hybridShader(shaders, "HYBRID_OUTLINE")};
    Program shadow{hybridShader(shaders, "HYBRID_SHADOW")};
    BakeShader model{LoadShaderFromMemory(readText(shaders / "sprite_bake.vs").c_str(),
        expandLighting(readText(shaders / "voxel_relight_ref.fs"), shaders).c_str()), "albedo"};
    Target scene{width, height};
    ActorTarget actor;
    std::array<std::unique_ptr<SpriteRenderer>, 3> sprites;
    std::array<std::unique_ptr<GlbRenderer>, 3> glbs;
    Field field;
    SlashEffect effect;

public:
    std::array<ActorDraws, 3> counts{};

    explicit Renderer(const std::array<const Manifest *, 3> &assets) {
        for (size_t i = 0; i < assets.size(); ++i) {
            sprites[i] = std::make_unique<SpriteRenderer>(*assets[i]);
            glbs[i] = std::make_unique<GlbRenderer>(*assets[i], model);
        }
        SetTextureFilter(scene.texture.texture, TEXTURE_FILTER_POINT);
    }

    Texture2D output() const { return scene.texture.texture; }
    Texture2D mask() const { return actor.value.texture; }

    void draw(const std::array<CharacterState, 3> &units, CameraState camera, double age, double flash) {
        if (!camera.baked() && units[0].active_renderer != RenderRep::Model3D)
            throw std::logic_error("The hero must be in model mode before using an orbit camera");
        const CameraDraw view(camera, focus);
        const Light light = Light::burst(units[0], age);
        counts = {};
        beginField(view, light);
        for (size_t i = 0; i < units.size(); ++i) drawShadow(units[i], counts[i]);
        EndMode3D();
        EndTextureMode();
        for (size_t i = 0; i < units.size(); ++i) drawActor(units[i], i, view, light, true);
        BeginTextureMode(scene.texture);
        prepareOpaquePass();
        BeginMode3D(view.camera);
        effect.draw(units[0], age);
        EndMode3D();
        if (flash >= 0) drawFlash(view, units[0], static_cast<float>(flash));
        EndTextureMode();
    }

    void parity(const CharacterState &state, size_t index, bool world) {
        const CameraDraw view({}, {0, 0, 0}, true);
        counts = {};
        BeginTextureMode(scene.texture);
        prepareOpaquePass();
        ClearBackground(BLANK);
        if (world) {
            ClearBackground({109, 122, 94, 255});
            BeginMode3D(view.camera);
            DrawPlane({0, -0.002f, 0}, {35, 35}, {109, 122, 94, 255});
            drawShadow(state, counts[index]);
            EndMode3D();
        }
        EndTextureMode();
        drawActor(state, index, view, {}, true);
    }

    void shadowPreview(CharacterState state, float alpha) {
        const CameraDraw view({}, {0, 0, 0}, true);
        state.shadow_proxy_alpha = alpha;
        BeginTextureMode(scene.texture);
        prepareOpaquePass();
        ClearBackground({109, 122, 94, 255});
        BeginMode3D(view.camera);
        ActorDraws draws;
        drawShadow(state, draws);
        EndMode3D();
        EndTextureMode();
    }

private:
    void beginField(const CameraDraw &view, const Light &light) {
        BeginTextureMode(scene.texture);
        prepareOpaquePass();
        ClearBackground({37, 56, 68, 255});
        BeginMode3D(view.camera);
        field.draw(view, model, light);
    }

    void drawActor(const CharacterState &state, size_t index, const CameraDraw &view, const Light &light, bool ink) {
        BeginTextureMode(actor.value);
        prepareOpaquePass();
        ClearBackground(BLANK);
        if (state.active_renderer == RenderRep::Model3D) {
            glbs[index]->draw(state, view, model, light);
            ++counts[index].models;
        } else {
            sprites[index]->draw(state, view, sprite.value, light);
            ++counts[index].sprites;
        }
        EndTextureMode();

        BeginTextureMode(scene.texture);
        prepareOpaquePass();
        BeginShaderMode(outline.value);
        sampler(outline.value, "sceneDepth", actor.value.depth);
        set(outline.value, "drawInk", ink ? 1 : 0);
        DrawTexture(actor.value.texture, 0, 0, WHITE);
        EndShaderMode();
        EndTextureMode();
    }

    void drawShadow(const CharacterState &state, ActorDraws &draws) const {
        drawContactShadow(state, shadow.value);
        ++draws.shadows;
    }

    static void drawFlash(const CameraDraw &view, const CharacterState &hero, float progress) {
        const auto p = GetWorldToScreenEx(Vector3Add(anchor(hero), {0, .75f, 0}), view.camera, width, height);
        glEnable(GL_BLEND);
        const auto strength = 1 - progress;
        DrawRectangle(0, 0, width, height, Color{238, 42, 70, static_cast<unsigned char>(30 * strength)});
        DrawLineEx({p.x - 58, p.y + 17}, {p.x + 65, p.y - 22}, 4,
                   Color{236, 63, 82, static_cast<unsigned char>(170 * strength)});
        DrawLineEx({p.x - 22, p.y + 5}, {p.x + 43, p.y - 16}, 2,
                   Color{255, 245, 222, static_cast<unsigned char>(220 * strength)});
    }
};

std::array<CharacterState, 3> cast(const std::array<const Manifest *, 3> &assets) {
    auto hero = character(*assets[0], {14, 0, 15}, "hero");
    hero.facing_yaw_deg = 45;
    return {std::move(hero), character(*assets[1], {12, 0, 15}, "ally"),
            character(*assets[2], {15, 0, 17}, "enemy")};
}

std::string capture(Texture2D texture, const fs::path &path = {}) {
    Image image = LoadImageFromTexture(texture);
    require(IsImageValid(image), "Framebuffer readback failed");
    ImageFlipVertical(&image);
    const auto digest = sha256(image.data, static_cast<size_t>(image.width) * image.height * sizeof(Color));
    const bool saved = path.empty() || ExportImage(image, path.u8string().c_str());
    UnloadImage(image);
    require(saved, "Cannot export screenshot: " + path.u8string());
    return digest;
}

void warmup(Renderer &renderer, const std::array<const Manifest *, 3> &assets) {
    auto units = cast(assets);
    EventDispatcher dispatcher;
    for (size_t i = 0; i < units.size(); ++i) {
        dispatcher.play(units[i], assets[i]->clip("Idle"));
        units[i].active_renderer = RenderRep::Model3D;
    }
    renderer.draw(units, {}, .1, 0);
    for (auto &unit : units) unit.active_renderer = RenderRep::Sprite2D;
    renderer.draw(units, {}, -1, -1);
    glFinish();
}

void renderStress(Renderer &renderer, const std::array<const Manifest *, 3> &assets, std::ostream &out) {
    auto units = cast(assets);
    EventDispatcher dispatcher;
    SwitchController views;
    for (size_t i = 1; i < units.size(); ++i) dispatcher.play(units[i], assets[i]->clip("Idle"));
    const auto &heroManifest = *assets[0];
    auto &hero = units[0];
    out << '[';
    bool first = true;
    for (const auto &[name, count] : stressCases) {
        const auto &clip = heroManifest.clip(name);
        dispatcher.play(hero, clip);
        std::array<std::vector<double>, 2> time;
        int badFrames = 0;
        glFinish();
        for (int i = 0; i < count; ++i) {
            for (size_t r = 0; r < time.size(); ++r) {
                const auto rep = r == 0 ? RenderRep::Model3D : RenderRep::Sprite2D;
                const auto start = GetTime();
                views.request(hero, rep, TransitionMode::HardCut);
                renderer.draw(units, views.view(), -1, -1);
                glFinish();  // 計測時だけ描画待ちを入れ、GPU完了までの経過時間を取る。
                time[r].push_back((GetTime() - start) * 1000);
                const auto &draws = renderer.counts[0];
                badFrames += draws.models != (r == 0 ? 1 : 0) ||
                             draws.sprites != (r == 1 ? 1 : 0) || draws.shadows != 1;
                dispatcher.advance(hero, clip, 1.0 / 16);
            }
        }
        if (!std::exchange(first, false)) out << ',';
        out << "{\"clip\":" << quoted(name) << ",\"roundtrips\":" << count
            << ",\"draw_ownership_errors\":" << badFrames << ",\"gpu_completion_ms\":[";
        for (size_t i = 0; i < time.size(); ++i) {
            auto &samples = time[i];
            std::sort(samples.begin(), samples.end());
            if (i != 0) out << ',';
            out << "{\"renderer\":" << quoted(i == 0 ? "model3d" : "sprite2d")
                << ",\"frames\":" << samples.size() << ",\"median\":" << samples[samples.size() / 2]
                << ",\"p95\":" << samples[(samples.size() * 95 + 99) / 100 - 1]
                << ",\"max\":" << samples.back() << '}';
        }
        out << "]}";
    }
    out << ']';
}

void parity(Renderer &renderer, const std::array<const Manifest *, 3> &assets,
            const fs::path &directory, std::ostream &out) {
    const std::array<std::tuple<size_t, const char *, double>, 6> cases{{
        {0, "Idle", 0.25}, {0, "Walk", 1.0 / 6}, {0, "Walk", 2.0 / 3},
        {0, "IaiSlash", 2.0 / 3}, {0, "FlameSlash", 19.0 / 12}, {1, "SpearThrust", .75}}};
    bool first = true;
    out << '[';
    for (size_t i = 0; i < cases.size(); ++i) {
        const auto [index, clip, time] = cases[i];
        const auto &data = *assets[index];
        CharacterState unit = character(data, {}, "parity");
        EventDispatcher dispatcher;
        dispatcher.play(unit, data.clip(clip));
        dispatcher.advance(unit, data.clip(clip), time);
        unit.shadow_proxy_alpha = 1;
        if (!std::exchange(first, false)) out << ',';
        out << "{\"asset\":" << quoted(data.id) << ",\"clip\":" << quoted(clip)
            << ",\"time_sec\":" << data.cell(unit, 1).time << ",\"yaw_deg\":45}";
        for (const auto rep : {RenderRep::Sprite2D, RenderRep::Model3D}) {
            unit.active_renderer = rep;
            const auto name = std::to_string(i) + '_' + representationName(rep);
            renderer.parity(unit, index, false);
            capture(renderer.mask(), directory / (name + "_mask.png"));
            capture(renderer.output(), directory / (name + "_ink.png"));
            renderer.parity(unit, index, true);
            capture(renderer.output(), directory / (name + ".png"));
        }
    }
    out << ']';
    const auto unit = character(*assets[0], {}, "shadow");
    renderer.shadowPreview(unit, 0);
    capture(renderer.output(), directory / "shadow_contact.png");
    renderer.shadowPreview(unit, 1);
    capture(renderer.output(), directory / "shadow_proxy.png");
}

struct DemoLog {
    std::map<int, std::string> captures;
    std::vector<double> proxy;
    std::vector<double> submit_ms;
    int unsafe = 0, doubleDraw = 0, doubleShadow = 0, flash = 0;
    int spriteFrames = 0, modelFrames = 0, backgroundSpriteFrames = 0, backgroundBillboardFrames = 0;
    double peakLight = 0;
    bool statePreserved = false;
    std::vector<FiredEvent> events;
};

bool recordFrame(int frame) {
    return frame % 2 == 0 || std::abs(frame - switchToModel) <= 1 ||
           std::abs(frame - switchToSprite) <= 1;
}

DemoLog record(Renderer &renderer, const std::array<const Manifest *, 3> &assets, TransitionMode mode,
               const fs::path &directory) {
    DemoLog log;
    auto units = cast(assets);
    units[0].palette_id = "field-evening";
    const auto initial = units[0];
    CutIn demo(*assets[0], units[0], mode);
    EventDispatcher dispatcher;
    dispatcher.play(units[1], assets[1]->clip("Idle"));
    dispatcher.play(units[2], assets[2]->clip("Idle"));
    bool returnClockKept = false;
    for (int frame = 0; frame <= demoEnd; ++frame) {
        const auto before = units[0].clip_time_sec;
        if (frame != 0) {
            demo.step();
            for (size_t i = 1; i < units.size(); ++i)
                dispatcher.advance(units[i], assets[i]->clip("Idle"), tick);
        }
        if (frame == switchToSprite)
            returnClockKept = units[0].clip_name == "FlameSlash" &&
                std::abs(units[0].clip_time_sec - before - tick) < 1e-12;
        const auto start = GetTime();
        renderer.draw(units, demo.views.view(), demo.effectAge(),
                      demo.flashing() ? units[0].transition_progress : -1);
        log.submit_ms.push_back((GetTime() - start) * 1000);
        log.unsafe += !demo.views.view().baked() && units[0].active_renderer != RenderRep::Model3D;
        log.flash += demo.flashing();
        log.spriteFrames += renderer.counts[0].sprites;
        log.modelFrames += renderer.counts[0].models;
        const bool backgroundSprites = renderer.counts[1].sprites == 1 && renderer.counts[2].sprites == 1;
        log.backgroundSpriteFrames += backgroundSprites;
        log.backgroundBillboardFrames += backgroundSprites && !demo.views.view().baked();
        log.peakLight = std::max(log.peakLight, double(Light::burst(units[0], demo.effectAge()).intensity()));
        log.doubleDraw += std::any_of(renderer.counts.begin(), renderer.counts.end(),
                                      [](const auto &draws) { return draws.sprites + draws.models != 1; });
        log.doubleShadow += std::any_of(renderer.counts.begin(), renderer.counts.end(),
                                        [](const auto &draws) { return draws.shadows != 1; });
        log.proxy.push_back(units[0].shadow_proxy_alpha);
        if (recordFrame(frame)) {
            const auto path = directory.empty() ? fs::path{} : directory / (std::to_string(frame) + ".png");
            log.captures.emplace(frame, capture(renderer.output(), path));
        }
    }
    log.statePreserved = returnClockKept && persistent(units[0]) == persistent(initial) &&
                         units[0].clip_name == "Idle" && units[0].active_renderer == RenderRep::Sprite2D;
    log.events = units[0].event_history;
    return log;
}

void recordDemo(Renderer &renderer, const std::array<const Manifest *, 3> &assets,
                TransitionMode mode, const fs::path &path, std::ostream &out) {
    fs::create_directories(path);
    const auto shot = record(renderer, assets, mode, path);
    const auto repeat = record(renderer, assets, mode, {});
    int impacts = 0;
    double impactTime = -1;
    for (const auto &event : shot.events) {
        if (event.event_name == "impact") {
            ++impacts;
            impactTime = event.continuous_time_sec;
        }
    }
    double step = 0;
    for (size_t i = 1; i < shot.proxy.size(); ++i)
        step = std::max(step, std::abs(shot.proxy[i] - shot.proxy[i - 1]));
    out << "{\"impact_count\":" << impacts << ",\"impact_time_sec\":" << impactTime
        << ",\"deterministic\":" << (shot.captures == repeat.captures && sameHistory(shot.events, repeat.events, true))
        << ",\"rendered_frames\":" << shot.proxy.size() << ",\"captured_frames\":" << shot.captures.size()
        << ",\"state_preserved\":" << shot.statePreserved << ",\"unsafe_camera_frames\":" << shot.unsafe
        << ",\"double_draw_frames\":" << shot.doubleDraw << ",\"double_shadow_frames\":" << shot.doubleShadow
        << ",\"flash_frames\":" << shot.flash << ",\"hero_sprite_frames\":" << shot.spriteFrames
        << ",\"hero_model_frames\":" << shot.modelFrames << ",\"background_sprite_frames\":"
        << shot.backgroundSpriteFrames << ",\"background_flat_billboard_frames\":" << shot.backgroundBillboardFrames
        << ",\"point_light_peak\":" << shot.peakLight
        << ",\"proxy_alpha_at_switch\":[" << shot.proxy[switchToModel - 1] << ',' << shot.proxy[switchToModel]
        << "],\"proxy_alpha_at_return\":[" << shot.proxy[switchToSprite - 1] << ',' << shot.proxy[switchToSprite]
        << "],\"proxy_alpha_step_max\":" << step << ",\"switch_frame\":" << switchToModel
        << ",\"return_frame\":" << switchToSprite << ",\"idle_frame\":" << switchToSprite + 3
        << ",\"tick_hz\":" << tickRate
        << ",\"switch_cpu_submit_ms\":[" << shot.submit_ms[switchToModel] << ',' << shot.submit_ms[switchToSprite]
        << "],\"peak_cpu_submit_ms\":" << *std::max_element(shot.submit_ms.begin(), shot.submit_ms.end())
        << ",\"event_history\":";
    CharacterState eventRecord;
    eventRecord.event_history = shot.events;
    appendEvents(out, eventRecord);
    out << '}';
}

void interactive(Renderer &renderer, const std::array<const Manifest *, 3> &assets) {
    auto states = cast(assets);
    EventDispatcher dispatcher;
    for (size_t i = 0; i < states.size(); ++i) dispatcher.play(states[i], assets[i]->clip("Idle"));
    SwitchController manual;
    std::optional<CutIn> demo;
    TransitionMode style = TransitionMode::FlashMask;
    double accumulator = 0;
    SetTargetFPS(tickRate);
    while (!WindowShouldClose()) {
        if (!demo && IsKeyPressed(KEY_T))
            style = style == TransitionMode::FlashMask ? TransitionMode::HardCut : TransitionMode::FlashMask;
        if (!demo && IsKeyPressed(KEY_X)) demo.emplace(*assets[0], states[0], style);
        if (!demo && IsKeyPressed(KEY_M)) {
            auto &hero = states[0];
            const auto mode = hero.active_renderer == RenderRep::Sprite2D ? RenderRep::Model3D : RenderRep::Sprite2D;
            manual.request(hero, mode, TransitionMode::HardCut);
        }
        accumulator += std::min(.1, static_cast<double>(GetFrameTime()));
        while (accumulator >= tick) {
            accumulator -= tick;
            for (size_t i = demo ? 1u : 0u; i < states.size(); ++i)
                dispatcher.advance(states[i], assets[i]->clip(states[i].clip_name), tick);
            if (demo) {
                demo->step();
                if (demo->done()) demo.reset();
            } else {
                auto &hero = states[0];
                const float target = hero.active_renderer == RenderRep::Model3D ? 1.0f : 0.0f;
                hero.shadow_proxy_alpha += std::clamp(target - hero.shadow_proxy_alpha, -.12f, .12f);
                hero.transition_progress = 1 - std::abs(target - hero.shadow_proxy_alpha);
                hero.transition_state = hero.transition_progress < 1 ? Transition::ShadowFade : Transition::None;
            }
        }
        renderer.draw(states, demo ? demo->views.view() : manual.view(), demo ? demo->effectAge() : -1,
                      demo && demo->flashing() ? states[0].transition_progress : -1);
        BeginDrawing();
        glDisable(GL_DEPTH_TEST);
        ClearBackground({13, 15, 23, 255});
        const float screenW = static_cast<float>(GetScreenWidth()), screenH = static_cast<float>(GetScreenHeight());
        const float size = std::min(screenW / width, screenH / height);
        DrawTexturePro(renderer.output(), {0, 0, width, -height},
            {(screenW - width * size) * .5f, (screenH - height * size) * .5f, width * size, height * size},
            {}, 0, WHITE);
        DrawRectangle(12, 12, 386, 29, {18, 10, 22, 255});
        DrawText("X  FlameSlash     M  2D / 3D     T  Cut / Flash", 20, 18, 15, RAYWHITE);
        EndDrawing();
    }
}

void findAssetRoot() {
    const std::array<fs::path, 2> starts{fs::current_path(), executableFolder()};
    for (auto dir : starts) {
        for (;;) {
            if (fs::is_regular_file(dir / "outputs/sprites_relight/swordswoman/manifest.json")) {
                fs::current_path(dir);
                return;
            }
            if (dir == dir.parent_path()) break;
            dir = dir.parent_path();
        }
    }
    throw std::runtime_error("The project's outputs/sprites_relight directory was not found");
}

#include "hd2d_hybrid_field.inl"

}  // namespace hybrid

int wmain(int argc, wchar_t **argv) {
    using namespace hybrid;
    try {
        const std::wstring_view mode = argc > 1 ? argv[1] : L"--interactive";
        if (mode == L"--hybrid-mode") return runField(argc, argv);
        const bool live = mode == L"--interactive";
        require((live && argc <= 2) || (argc == 3 && (mode == L"--core" || mode == L"--capture")),
                "Usage: hd2d_hybrid_viewer [--interactive | --core JSON | --capture DIRECTORY]");
        const auto destination = live ? fs::path{} : fs::absolute(fs::path(argv[2]));
        findAssetRoot();
        const Manifest swordswoman("swordswoman"), spearman("spearman"), slime("slime");
        if (mode == L"--core") {
            std::ofstream out(destination, std::ios::binary);
            require(bool(out), "Cannot create core report");
            out << std::boolalpha << std::setprecision(17);
            stress(out, swordswoman, slime);
            return out ? 0 : 1;
        }
        const WindowContext window(live);
        const std::array<const Manifest *, 3> assets{&swordswoman, &spearman, &slime};
        Renderer renderer(assets);
        warmup(renderer, assets);
        if (live) {
            interactive(renderer, assets);
        } else {
            const auto &directory = destination;
            fs::create_directories(directory);
            std::ofstream out(directory / "render.json", std::ios::binary);
            require(bool(out), "Cannot create render report");
            out << std::boolalpha << std::setprecision(17)
                << "{\"gpu_vendor\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_VENDOR)))
                << ",\"gpu_renderer\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_RENDERER)))
                << ",\"gl_version\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_VERSION)))
                << ",\"logical_size\":[" << width << ',' << height << "],\"parity\":";
            parity(renderer, assets, directory, out);
            out << ",\"render_stress\":";
            renderStress(renderer, assets, out);
            out << ",\"cutins\":{\"hard_cut\":";
            recordDemo(renderer, assets, TransitionMode::HardCut, directory / "hard_cut", out);
            out << ",\"flash_mask\":";
            recordDemo(renderer, assets, TransitionMode::FlashMask, directory / "flash_mask", out);
            out << "}}";
            require(bool(out), "Cannot write render report");
        }
    } catch (const std::exception &error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    return 0;
}
