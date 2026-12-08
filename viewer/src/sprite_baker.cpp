#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define NOUSER
#define NOGDI
#include <windows.h>
#include <bcrypt.h>
#include <GL/gl.h>

#pragma comment(lib, "bcrypt.lib")

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <iterator>
#include <limits>
#include <map>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <unordered_set>
#include <vector>

namespace fs = std::filesystem;
namespace {

constexpr int maxBones = 64;
constexpr int boneIdsVbo = 7, boneWeightsVbo = 8;
constexpr double secondsPerFrame = 0.017;
constexpr double radiansPerDegree = 0.017453292519943295;
constexpr const char *version = "1.0.0";
constexpr Vector3 worldUp{0, 1, 0};
constexpr Vector3 keyLight{0.428f, 0.759f, 0.491f};

struct Options {
    fs::path model, out, shaders;
    std::string clip = "bind", mode = "cel";
    std::string lightSpace = "camera";
    std::vector<std::string> maps;
    std::optional<std::string> aoBaked;
    float depthNear = 4, depthFar = 12;
    float cameraDistance = 8;
    int width = 64, height = 64, supersample = 1;
    float ppm = 45, elevation = 30;
    std::vector<float> yaws{0, 90, 180, 270};
    std::optional<Vector2> pivot;
    std::optional<int> frame;
    std::optional<float> fraction;
    std::optional<double> time;
    bool inspect = false;
    bool exactSkinning = false;
};

void require(bool condition, const std::string &message) {
    if (!condition) throw std::runtime_error(message);
}

double seconds(const std::string &value) {
    size_t end = 0;
    const double result = std::stod(value, &end);
    require(end == value.size() && std::isfinite(result), "Invalid number: " + value);
    return result;
}

float number(const std::string &value) {
    size_t end = 0;
    const float result = std::stof(value, &end);
    require(end == value.size() && std::isfinite(result), "Invalid number: " + value);
    return result;
}

int integer(const std::string &value) {
    size_t end = 0;
    const int result = std::stoi(value, &end);
    require(end == value.size(), "Invalid integer: " + value);
    return result;
}

std::vector<float> numbers(const std::string &list) {
    require(!list.empty() && list.back() != ',', "Invalid number list: " + list);
    std::istringstream input(list);
    std::string item;
    std::vector<float> values;
    while (std::getline(input, item, ',')) values.push_back(number(item));
    return values;
}

void addMap(Options &options, std::string name) {
    if (name == "color") name = "albedo";
    require(name == "cel" || name == "albedo" || name == "normal" || name == "depth",
            "Unknown sprite map: " + name);
    require(std::find(options.maps.begin(), options.maps.end(), name) == options.maps.end(),
            "Duplicate sprite map: " + name);
    options.maps.push_back(std::move(name));
}

void validateOptions(const Options &options) {
    require(fs::is_regular_file(options.model) && options.model.extension() == L".glb",
            "Missing or invalid GLB: " + options.model.u8string());
    require(options.width > 0 && options.height > 0 && options.supersample > 0 &&
            options.ppm > 0, "Canvas, supersample and ppm must be positive");
    require(options.elevation > -90 && options.elevation < 90, "Invalid elevation");
    require(options.mode == "unlit" || options.mode == "cel" || options.mode == "all",
            "Expected --mode unlit, cel or all");
    require(options.lightSpace == "camera" || options.lightSpace == "world",
            "Expected --light-space camera or world");
    require(options.depthNear >= 0 && options.depthFar > options.depthNear,
            "Expected 0 <= depthNear < depthFar");
    require(!options.aoBaked || *options.aoBaked == "bakedColor" || *options.aoBaked == "none",
            "Expected ao_baked bakedColor or none");
    if (options.pivot) {
        const auto pivot = *options.pivot;
        require(pivot.x >= 0 && pivot.x <= options.width - 1 &&
                pivot.y >= 0 && pivot.y <= options.height - 1, "Pivot is outside the canvas");
    }
}

Options parse(int argc, wchar_t **argv) {
    Options options;
    std::unordered_set<std::string> seen;
    for (int index = 1; index < argc;) {
        const auto key = fs::path(argv[index++]).u8string();
        require(seen.insert(key).second, "Duplicate option: " + key);
        if (key == "--inspect-clips") {
            options.inspect = true;
            continue;
        }
        if (key == "--exact-skinning") {
            options.exactSkinning = true;
            continue;
        }
        require(index < argc, "Missing value for " + key);
        const fs::path argument(argv[index++]);
        const auto value = argument.u8string();
        if (key == "--model") options.model = argument;
        else if (key == "--out") options.out = argument;
        else if (key == "--shader-dir") options.shaders = argument;
        else if (key == "--width") options.width = integer(value);
        else if (key == "--height") options.height = integer(value);
        else if (key == "--supersample") options.supersample = integer(value);
        else if (key == "--ppm") options.ppm = number(value);
        else if (key == "--elevation") options.elevation = number(value);
        else if (key == "--yaws") options.yaws = numbers(value);
        else if (key == "--pivot") {
            auto pivot = numbers(value);
            require(pivot.size() == 2, "Expected --pivot x,y");
            options.pivot = Vector2{pivot[0], pivot[1]};
        }
        else if (key == "--clip") options.clip = value;
        else if (key == "--frame") options.frame = integer(value);
        else if (key == "--anim-frac") options.fraction = number(value);
        else if (key == "--time") options.time = seconds(value);
        else if (key == "--mode") options.mode = value;
        else if (key == "--maps") {
            require(!value.empty() && value.back() != ',', "Expected a comma-separated map list");
            std::istringstream input(value);
            std::string name;
            while (std::getline(input, name, ',')) addMap(options, name);
        }
        else if (key == "--depth-near") options.depthNear = number(value);
        else if (key == "--depth-far") options.depthFar = number(value);
        else if (key == "--ao-baked") options.aoBaked = value;
        else if (key == "--light-space") options.lightSpace = value;
        else throw std::runtime_error("Unknown option: " + key);
    }
    require(!options.out.empty(), "--out is required");
    require(options.maps.empty() || !seen.count("--mode"), "Choose --maps or --mode");
    require(!options.inspect || (seen.size() == 3 && seen.count("--model") && seen.count("--out")),
            "Use --inspect-clips with --model and --out only");
    const int selectors = int(options.frame.has_value()) + int(options.fraction.has_value()) +
                          int(options.time.has_value());
    require(selectors <= 1, "Choose --frame, --anim-frac or --time");
    require(options.clip != "bind" || selectors == 0,
            "Frame selection requires an animation clip");
    require(!options.fraction || (*options.fraction >= 0 && *options.fraction <= 1),
            "--anim-frac must be in [0,1]");

    if (!options.pivot) {
        options.pivot = Vector2{(options.width - 1) * .5f, (options.height - 1) * .75f};
    }
    validateOptions(options);
    return options;
}

fs::path shaderDirectory(fs::path specified) {
    if (!specified.empty()) return specified;
    std::wstring buffer(32768, L'\0');
    const DWORD size = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
    require(size > 0 && size < buffer.size(), "Cannot resolve executable directory");
    buffer.resize(size);
    for (auto path = fs::path(buffer).parent_path(); !path.empty();) {
        for (const auto &directory : {path / "shaders", path / "viewer/shaders"}) {
            if (fs::is_regular_file(directory / "sprite_bake.vs") &&
                fs::is_regular_file(directory / "sprite_bake.fs")) return directory;
        }
        if (path == path.parent_path()) break;
        path = path.parent_path();
    }
    throw std::runtime_error("Sprite shaders not found. Use --shader-dir.");
}

struct Json {
    enum Kind { Null, Bool, Number, String, Array, Object };
    explicit Json(Kind type = Null) : kind(type) {}

    Kind kind;
    bool boolean = false;
    double number = 0;
    std::string string;
    std::vector<Json> array;
    std::map<std::string, Json, std::less<>> object;

    const Json *find(std::string_view key) const {
        const auto it = object.find(key);
        return it == object.end() ? nullptr : &it->second;
    }
    const Json &field(std::string_view key, Kind type) const {
        const auto *value = find(key);
        require(value && value->kind == type, "Missing or invalid JSON field: " + std::string(key));
        return *value;
    }
    int asInt() const {
        require(kind == Number && std::trunc(number) == number &&
                number >= std::numeric_limits<int>::min() && number <= std::numeric_limits<int>::max(),
                "Expected an integer in JSON");
        return static_cast<int>(number);
    }
    float asFloat() const {
        require(kind == Number && std::abs(number) <= std::numeric_limits<float>::max(),
                "Expected a finite float in JSON");
        return static_cast<float>(number);
    }
};

class JsonReader {
    std::string_view input;
    size_t pos = 0;

    [[noreturn]] void invalid() const {
        throw std::runtime_error("Invalid JSON at byte " + std::to_string(pos));
    }
    char peek() const { return pos < input.size() ? input[pos] : '\0'; }
    bool take(char c) {
        if (peek() != c) return false;
        ++pos;
        return true;
    }
    void space() {
        while (peek() == ' ' || peek() == '\n' || peek() == '\r' || peek() == '\t') ++pos;
    }
    unsigned hex4() {
        unsigned value = 0;
        for (int i = 0; i < 4; ++i) {
            const char c = peek();
            unsigned digit = 0;
            if (c >= '0' && c <= '9') digit = c - '0';
            else if (c >= 'a' && c <= 'f') digit = c - 'a' + 10;
            else if (c >= 'A' && c <= 'F') digit = c - 'A' + 10;
            else invalid();
            value = (value << 4) | digit;
            ++pos;
        }
        return value;
    }
    void unicode(std::string &out) {
        wchar_t wide[2]{static_cast<wchar_t>(hex4()), 0};
        int length = 1;
        if (wide[0] >= 0xd800 && wide[0] <= 0xdbff) {
            if (!take('\\') || !take('u')) invalid();
            wide[1] = static_cast<wchar_t>(hex4());
            length = 2;
        }
        char utf8[4];
        const int bytes = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, wide, length,
                                              utf8, sizeof(utf8), nullptr, nullptr);
        if (!bytes) invalid();
        out.append(utf8, bytes);
    }
    std::string string() {
        if (!take('"')) invalid();
        std::string out;
        while (pos < input.size()) {
            const unsigned char c = input[pos++];
            if (c == '"') {
                if (!out.empty() && !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, out.data(),
                    static_cast<int>(out.size()), nullptr, 0)) invalid();
                return out;
            }
            if (c < 32) invalid();
            if (c != '\\') { out += static_cast<char>(c); continue; }
            if (pos == input.size()) invalid();
            switch (input[pos++]) {
            case '"': out += '"'; break;
            case '\\': out += '\\'; break;
            case '/': out += '/'; break;
            case 'b': out += '\b'; break;
            case 'f': out += '\f'; break;
            case 'n': out += '\n'; break;
            case 'r': out += '\r'; break;
            case 't': out += '\t'; break;
            case 'u': unicode(out); break;
            default: invalid();
            }
        }
        invalid();
    }
    void digits() {
        if (peek() < '0' || peek() > '9') invalid();
        do { ++pos; } while (peek() >= '0' && peek() <= '9');
    }
    Json numeric() {
        const size_t start = pos;
        take('-');
        if (!take('0')) digits();
        if (take('.')) digits();
        if (take('e') || take('E')) {
            if (!take('+')) take('-');
            digits();
        }
        Json result(Json::Number);
        const auto end = input.data() + pos;
        const auto parsed = std::from_chars(input.data() + start, end, result.number);
        if (parsed.ec != std::errc{} || parsed.ptr != end || !std::isfinite(result.number)) invalid();
        return result;
    }
    Json value(unsigned depth) {
        if (depth > 128) invalid();
        space();
        if (peek() == '"') {
            Json result(Json::String);
            result.string = string();
            return result;
        }
        const bool object = take('{');
        if (object || take('[')) {
            Json result(object ? Json::Object : Json::Array);
            const char close = object ? '}' : ']';
            space();
            if (take(close)) return result;
            do {
                space();
                if (object) {
                    auto key = string();
                    space();
                    if (!take(':')) invalid();
                    if (!result.object.emplace(std::move(key), value(depth + 1)).second) invalid();
                } else result.array.push_back(value(depth + 1));
                space();
            } while (take(','));
            if (!take(close)) invalid();
            return result;
        }
        for (const std::string_view token : {"true", "false", "null"}) {
            if (input.substr(pos, token.size()) != token) continue;
            pos += token.size();
            Json result(token == "null" ? Json::Null : Json::Bool);
            result.boolean = token == "true";
            return result;
        }
        return numeric();
    }

public:
    explicit JsonReader(std::string_view data) : input(data) {}
    Json parse() {
        auto result = value(0);
        space();
        if (pos != input.size()) invalid();
        return result;
    }
};

struct SourceGlb {
    std::string name;
    std::vector<unsigned char> bytes;

    unsigned word(size_t offset) const {
        return bytes[offset] | (static_cast<unsigned>(bytes[offset + 1]) << 8) |
            (static_cast<unsigned>(bytes[offset + 2]) << 16) |
            (static_cast<unsigned>(bytes[offset + 3]) << 24);
    }

    explicit SourceGlb(const fs::path &path) : name(path.u8string()) {
        const auto size = fs::file_size(path);
        require(size >= 12 && size <= std::numeric_limits<int>::max(), "Invalid GLB size");
        bytes.resize(static_cast<size_t>(size));
        std::ifstream file(path, std::ios::binary);
        require(bool(file.read(reinterpret_cast<char *>(bytes.data()), static_cast<std::streamsize>(size))),
                "Cannot read GLB");
        constexpr std::array<unsigned char, 8> header{'g', 'l', 'T', 'F', 2, 0, 0, 0};
        require(std::equal(header.begin(), header.end(), bytes.begin()), "Invalid GLB header");
        require(word(8) == size, "Invalid GLB length");
    }

    Json document() const {
        require(bytes.size() >= 20 && word(16) == 0x4e4f534a &&
                word(12) <= bytes.size() - 20, "Invalid GLB JSON chunk");
        return JsonReader({reinterpret_cast<const char *>(bytes.data() + 20), word(12)}).parse();
    }
};

// raylib はモデルとクリップを別々に解析する。両者に同じ入力バイト列を渡す。
const SourceGlb *activeSource = nullptr;

// raylib のコールバックで UTF-8 のファイル名を Windows のパスへ戻す。
unsigned char *readFile(const char *name, int *size) {
    *size = 0;
    if (activeSource && activeSource->name == name) {
        const auto &bytes = activeSource->bytes;
        auto *data = static_cast<unsigned char *>(MemAlloc(static_cast<unsigned>(bytes.size())));
        if (!data) return nullptr;
        std::memcpy(data, bytes.data(), bytes.size());
        *size = static_cast<int>(bytes.size());
        return data;
    }
    std::ifstream source(fs::u8path(name), std::ios::binary | std::ios::ate);
    const auto length = source.tellg();
    if (length <= 0 || length > std::numeric_limits<int>::max()) return nullptr;
    auto *data = static_cast<unsigned char *>(MemAlloc(static_cast<unsigned>(length)));
    if (!data) return nullptr;
    source.seekg(0);
    if (!source.read(reinterpret_cast<char *>(data), length)) {
        MemFree(data);
        return nullptr;
    }
    *size = static_cast<int>(length);
    return data;
}

bool writeFile(const char *name, void *data, int size) {
    std::ofstream target(fs::u8path(name), std::ios::binary);
    return bool(target.write(static_cast<const char *>(data), size));
}

struct Window {
    explicit Window(const SourceGlb *source = nullptr) {
        SetTraceLogLevel(LOG_WARNING);
        activeSource = source;
        SetLoadFileDataCallback(readFile);
        SetSaveFileDataCallback(writeFile);
        SetConfigFlags(FLAG_WINDOW_HIDDEN);
        InitWindow(64, 64, "sprite_baker");
        require(IsWindowReady(), "OpenGL context initialization failed");
    }
    ~Window() {
        CloseWindow();
        activeSource = nullptr;
    }
};

struct Pose {
    int index = -1, frame = 0, frameCount = 1;
    std::string name = "bind";
};

struct Animations {
    int count = 0;
    ModelAnimation *data;
    explicit Animations(const fs::path &path)
        : data(LoadModelAnimations(path.u8string().c_str(), &count)) {}
    ~Animations() { if (data) UnloadModelAnimations(data, count); }
};

struct Asset {
    Model model;
    explicit Asset(const fs::path &path) : model(LoadModel(path.u8string().c_str())) {}
    ~Asset() { UnloadModel(model); }

    void prepare() const {
        require(IsModelValid(model), "GLB model load failed");
        require(model.boneCount <= maxBones, "GLB exceeds 64 bones");
        for (int i = 0; i < model.materialCount; ++i) {
            const Texture tex = model.materials[i].maps[MATERIAL_MAP_ALBEDO].texture;
            if (tex.id) {
                SetTextureFilter(tex, TEXTURE_FILTER_POINT);
                SetTextureWrap(tex, TEXTURE_WRAP_CLAMP);
            }
        }
    }

    void validateSkin() const {
        bool hasSkin = false;
        for (int i = 0; i < model.meshCount; ++i) {
            const Mesh &mesh = model.meshes[i];
            if (!mesh.boneIds && !mesh.boneWeights) continue;
            require(mesh.boneIds && mesh.boneWeights && mesh.boneMatrices &&
                    mesh.vboId && mesh.vboId[boneIdsVbo] && mesh.vboId[boneWeightsVbo] &&
                    mesh.boneCount > 0 && mesh.boneCount == model.boneCount,
                    "GLB GPU skinning buffers are unavailable");
            for (size_t j = 0; j < 4ull * mesh.vertexCount; ++j) {
                require(mesh.boneIds[j] < mesh.boneCount, "GLB has an out-of-range bone index");
            }
            hasSkin = true;
        }
        require(hasSkin, "GLB clip has no skinned mesh");
    }
};

struct ClipInfo {
    std::string name;
    double start = 0, duration = 0;
    std::optional<bool> loop;
};

double timeBound(const Json &accessor, const char *field) {
    const auto &bound = accessor.field(field, Json::Array).array;
    require(bound.size() == 1 && bound[0].kind == Json::Number, "Invalid GLB animation time bound");
    return bound[0].number;
}

std::vector<ClipInfo> clipInfo(const SourceGlb &source) {
    const auto gltf = source.document();
    if (!gltf.find("animations")) return {};
    const auto &accessors = gltf.field("accessors", Json::Array).array;
    std::vector<ClipInfo> clips;
    for (const auto &animation : gltf.field("animations", Json::Array).array) {
        ClipInfo info;
        if (animation.find("name")) info.name = animation.field("name", Json::String).string;
        const auto *extras = animation.find("extras");
        if (extras && extras->find("loop")) info.loop = extras->field("loop", Json::Bool).boolean;
        double first = std::numeric_limits<double>::infinity(), last = 0;
        for (const auto &sampler : animation.field("samplers", Json::Array).array) {
            const auto index = sampler.field("input", Json::Number).asInt();
            require(index >= 0 && static_cast<size_t>(index) < accessors.size(),
                    "Invalid GLB animation input accessor");
            const auto &accessor = accessors[index];
            const auto low = timeBound(accessor, "min"), high = timeBound(accessor, "max");
            require(low >= 0 && high >= low, "Invalid GLB animation time range");
            first = std::min(first, low);
            last = std::max(last, high);
        }
        require(std::isfinite(first), "GLB animation has no samplers");
        info.start = first;
        info.duration = last - first;
        clips.push_back(std::move(info));
    }
    return clips;
}

void validateClip(const Asset &asset, const ModelAnimation &clip) {
    require(clip.bones && clip.framePoses && clip.frameCount > 0 &&
            IsModelAnimationValid(asset.model, clip), "Incompatible clip skeleton");
}

void validateClips(const Asset &asset, const Animations &clips, const std::vector<ClipInfo> &info) {
    require(static_cast<size_t>(clips.count) == info.size() && (info.empty() || clips.data),
            "GLB clips do not match raylib skeletal animations");
    if (info.empty()) return;
    asset.validateSkin();
    for (int i = 0; i < clips.count; ++i) validateClip(asset, clips.data[i]);
}

template<class Name>
int findClip(const Animations &clips, const std::string &name, Name nameAt) {
    int index = -1;
    for (int i = 0; i < clips.count; ++i) {
        if (name == nameAt(i)) {
            require(index < 0, "Ambiguous clip name: " + name);
            index = i;
        }
    }
    return index;
}

void validateTime(const ClipInfo &clip, double time) {
    require(time >= 0 && time <= clip.duration, "Time outside clip duration: " + clip.name);
}

double poseIndex(const ModelAnimation &clip, const ClipInfo &info, double time) {
    validateTime(info, time);
    // raylib は 17 ms 刻みで最終フレームを切り捨てる。時刻 API は両端を対応させる。
    return info.duration > 0 ? (time / info.duration) * (clip.frameCount - 1) : 0;
}

using BoneOffsets = std::vector<std::pair<int, Vector3>>;

void rotateBoneSubtree(const ModelAnimation &clip, std::array<Transform, maxBones> &transforms,
                       int bone, Vector3 radians) {
    // raylib の framePoses は親の変換を合成済み。ローカル回転を同じピボットで子孫にも適用する。
    const auto pivot = transforms[bone].translation;
    const auto rotation = transforms[bone].rotation;
    const auto local = QuaternionFromEuler(radians.x, radians.y, radians.z);
    const auto delta = QuaternionMultiply(QuaternionMultiply(rotation, local), QuaternionInvert(rotation));
    for (int i = 0; i < clip.boneCount; ++i) {
        int ancestor = i;
        while (ancestor >= 0 && ancestor != bone) ancestor = clip.bones[ancestor].parent;
        if (ancestor != bone) continue;
        auto &pose = transforms[i];
        pose.translation = Vector3Add(pivot, Vector3RotateByQuaternion(Vector3Subtract(pose.translation, pivot), delta));
        pose.rotation = QuaternionMultiply(delta, pose.rotation);
    }
}

Pose sampleTime(const Asset &asset, const ModelAnimation &clip, int index,
                const ClipInfo &info, double time, const BoneOffsets *offsets = nullptr, float strength = 0) {
    const double u = poseIndex(clip, info, time);
    const int nearest = static_cast<int>(std::round(u));
    const bool exact = std::abs(u - nearest) <= 1e-9;
    if (exact && (!offsets || offsets->empty())) {
        UpdateModelAnimationBones(asset.model, clip, nearest);
        return {index, nearest, clip.frameCount, info.name};
    }
    const int lower = exact ? nearest : static_cast<int>(std::floor(u));
    const int upper = exact ? nearest : lower + 1;
    const float blend = exact ? 0 : static_cast<float>(u - lower);
    std::array<Transform, maxBones> transforms;
    for (int i = 0; i < clip.boneCount; ++i) {
        const auto &a = clip.framePoses[lower][i];
        const auto &b = clip.framePoses[upper][i];
        const Quaternion end = Vector4DotProduct(a.rotation, b.rotation) < 0
            ? QuaternionScale(b.rotation, -1) : b.rotation;
        transforms[i] = {Vector3Lerp(a.translation, b.translation, blend),
                         QuaternionSlerp(a.rotation, end, blend),
                         Vector3Lerp(a.scale, b.scale, blend)};
    }
    if (offsets) {
        for (const auto &[bone, degrees] : *offsets) {
            rotateBoneSubtree(clip, transforms, bone, Vector3Scale(degrees, strength * float(radiansPerDegree)));
        }
    }
    // 補間した一時ポーズにも raylib 本体と同じ bind 補正と行列積を適用する。
    Transform *frame[] = {transforms.data()};
    ModelAnimation interpolated = clip;
    interpolated.frameCount = 1;
    interpolated.framePoses = frame;
    UpdateModelAnimationBones(asset.model, interpolated, 0);
    return {index, lower, clip.frameCount, info.name};
}

Pose sampleSingle(const Asset &asset, const Options &options, const SourceGlb &source,
                  std::optional<double> &duration) {
    if (options.clip == "bind") return {};
    require(asset.model.boneCount > 0, "Invalid clip for a static GLB: " + options.clip);
    const Animations clips(options.model);
    std::vector<ClipInfo> info;
    if (options.time) {
        info = clipInfo(source);
        validateClips(asset, clips, info);
    }
    const bool byIndex = options.clip.find_first_not_of("0123456789") == std::string::npos &&
                         !options.clip.empty();
    const int index = byIndex ? integer(options.clip) : findClip(clips, options.clip,
        [&](int i) { return options.time ? info[i].name.c_str() : clips.data[i].name; });
    require(clips.data && index >= 0 && index < clips.count, "Invalid clip: " + options.clip);
    const auto &clip = clips.data[index];
    if (options.time) {
        duration = info[index].duration;
        return sampleTime(asset, clip, index, info[index], *options.time);
    }
    validateClip(asset, clip);
    asset.validateSkin();
    const int frame = options.frame.value_or(
        static_cast<int>(std::lround(static_cast<double>(options.fraction.value_or(0)) *
                                     (clip.frameCount - 1))));
    require(frame >= 0 && frame < clip.frameCount, "Invalid clip frame");
    UpdateModelAnimationBones(asset.model, clip, frame);
    return {index, frame, clip.frameCount, clip.name};
}

struct BakeShader {
    Shader shader;
    int skin = -1, cel = -1, light = -1, mask = -1;
    int right = -1, up = -1, back = -1, position = -1, forward = -1, nearDepth = -1, farDepth = -1;
    static Shader load(const fs::path &directory, const std::string &map) {
        const auto vs = directory / "sprite_bake.vs";
        const auto fragment = directory / (map == "cel" ? "sprite_bake.fs" : "sprite_" + map + ".fs");
        require(fs::is_regular_file(vs) && fs::is_regular_file(fragment), "Missing sprite shader files");
        return LoadShader(vs.u8string().c_str(), fragment.u8string().c_str());
    }
    explicit BakeShader(const fs::path &directory, const std::string &map = "cel")
        : BakeShader(load(directory, map), map) {}
    BakeShader(Shader loaded, const std::string &map) : shader(loaded) {
        try {
            require(shader.id != rlGetShaderIdDefault() && IsShaderValid(shader), "Sprite shader compilation failed");
            shader.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(shader, "vertexBoneIds");
            shader.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(shader, "vertexBoneWeights");
            shader.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(shader, "boneMatrices");
            skin = GetShaderLocation(shader, "useSkinning");
            cel = GetShaderLocation(shader, "celShading");
            light = GetShaderLocation(shader, "lightDir");
            mask = GetShaderLocation(shader, "bladeMask");
            require(shader.locs[SHADER_LOC_VERTEX_BONEIDS] == 6 &&
                    shader.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] == 7 &&
                    shader.locs[SHADER_LOC_BONE_MATRICES] >= 0 &&
                    shader.locs[SHADER_LOC_MATRIX_MVP] >= 0 &&
                    shader.locs[SHADER_LOC_COLOR_DIFFUSE] >= 0 &&
                    shader.locs[SHADER_LOC_MAP_ALBEDO] >= 0 &&
                    skin >= 0, "Missing sprite shader inputs");
            if (map == "cel") {
                require(cel >= 0 && light >= 0 && shader.locs[SHADER_LOC_MATRIX_NORMAL] >= 0,
                        "Missing cel shader inputs");
            } else if (map == "normal") {
                right = GetShaderLocation(shader, "camRight");
                up = GetShaderLocation(shader, "camUp");
                back = GetShaderLocation(shader, "camBack");
                require(right >= 0 && up >= 0 && back >= 0 && shader.locs[SHADER_LOC_MATRIX_NORMAL] >= 0,
                        "Missing normal shader inputs");
            } else if (map == "depth") {
                position = GetShaderLocation(shader, "camPos");
                forward = GetShaderLocation(shader, "camForward");
                nearDepth = GetShaderLocation(shader, "depthNear");
                farDepth = GetShaderLocation(shader, "depthFar");
                require(position >= 0 && forward >= 0 && nearDepth >= 0 && farDepth >= 0 &&
                        shader.locs[SHADER_LOC_MATRIX_MODEL] >= 0, "Missing depth shader inputs");
            }
        } catch (...) {
            UnloadShader(shader);
            throw;
        }
    }
    BakeShader(const BakeShader &) = delete;
    BakeShader &operator=(const BakeShader &) = delete;
    ~BakeShader() { UnloadShader(shader); }
};

struct MapShaders {
    std::map<std::string, BakeShader> shaders;
    MapShaders(const fs::path &directory, const Options &options) {
        for (const auto &map : options.maps) shaders.try_emplace(map, directory, map);
    }
};

void bindSkinAttributes(const Asset &asset, const BakeShader &shader) {
    const auto ids = static_cast<unsigned>(shader.shader.locs[SHADER_LOC_VERTEX_BONEIDS]);
    const auto weights = static_cast<unsigned>(shader.shader.locs[SHADER_LOC_VERTEX_BONEWEIGHTS]);
    // raylib 5.5 の既定 VAO は関節属性を 7/8 に置く。Baker は 6/7 を使う。
    // DrawMesh は既存 VAO を使える場合に属性を再設定しないため、ロード後に接続する。
    for (int i = 0; i < asset.model.meshCount; ++i) {
        const auto &mesh = asset.model.meshes[i];
        if (!mesh.boneIds || !mesh.vaoId) continue;
        require(rlEnableVertexArray(mesh.vaoId), "Cannot bind skinned mesh VAO");
        rlEnableVertexBuffer(mesh.vboId[boneIdsVbo]);
        rlSetVertexAttribute(ids, 4, RL_UNSIGNED_BYTE, false, 0, 0);
        rlEnableVertexAttribute(ids);
        rlEnableVertexBuffer(mesh.vboId[boneWeightsVbo]);
        rlSetVertexAttribute(weights, 4, RL_FLOAT, false, 0, 0);
        rlEnableVertexAttribute(weights);
        rlDisableVertexBuffer();
        rlDisableVertexArray();
    }
}

struct Target {
    RenderTexture2D texture;
    Target(int width, int height) : texture(LoadRenderTexture(width, height)) {
        if (!IsRenderTextureValid(texture) || texture.texture.width != width ||
            texture.texture.height != height || !rlFramebufferComplete(texture.id)) {
            UnloadRenderTexture(texture);
            throw std::runtime_error("Incomplete sprite framebuffer");
        }
    }
    ~Target() { UnloadRenderTexture(texture); }
};

struct View {
    Camera3D camera;
    Vector3 right, up, forward;
    Vector2 origin;
};

View makeView(const Options &o, double azimuth) {
    const double elevation = o.elevation * radiansPerDegree;
    const Vector3 backward = Vector3Normalize({
        static_cast<float>(std::sin(azimuth) * std::cos(elevation)),
        static_cast<float>(std::sin(elevation)),
        static_cast<float>(std::cos(azimuth) * std::cos(elevation))
    });
    const auto right = Vector3Normalize(Vector3CrossProduct(worldUp, backward));
    const auto up = Vector3CrossProduct(backward, right);
    // 整数座標は画素中心。SSAA はこの論理範囲をそのまま細分化する。
    const auto target = Vector3Add(
        Vector3Scale(right, ((o.width - 1) * .5f - o.pivot->x) / o.ppm),
        Vector3Scale(up, (o.pivot->y - (o.height - 1) * .5f) / o.ppm));
    const auto position = Vector3Add(target, Vector3Scale(backward, o.cameraDistance));
    const auto forward = Vector3Normalize(Vector3Subtract(target, position));
    const auto actualRight = Vector3Normalize(Vector3CrossProduct(forward, worldUp));
    const auto actualUp = Vector3CrossProduct(actualRight, forward);
    const Vector2 origin{
        (o.width - 1) * .5f - o.ppm * Vector3DotProduct(target, actualRight),
        (o.height - 1) * .5f + o.ppm * Vector3DotProduct(target, actualUp)
    };
    return {{position, target, worldUp, o.height / o.ppm, CAMERA_ORTHOGRAPHIC},
            actualRight, actualUp, forward, origin};
}

Vector3 rotateLightWithCamera(Vector3 light, double azimuth) {
    const double cosYaw = std::cos(azimuth), sinYaw = std::sin(azimuth);
    // カメラと同じ +Y 軸回転で、+Z から +X へ回す。
    return {static_cast<float>(light.x * cosYaw + light.z * sinYaw), light.y,
            static_cast<float>(-light.x * sinYaw + light.z * cosYaw)};
}

std::vector<Vector3> posedVertices(const Model &model, const Pose &pose) {
    std::vector<Vector3> points;
    for (int i = 0; i < model.meshCount; ++i) {
        const auto &mesh = model.meshes[i];
        const bool skinned = pose.index >= 0 && mesh.boneIds;
        for (int v = 0; v < mesh.vertexCount; ++v) {
            const size_t offset = static_cast<size_t>(v);
            Vector3 point{mesh.vertices[3 * offset], mesh.vertices[3 * offset + 1],
                          mesh.vertices[3 * offset + 2]};
            if (skinned) {
                float sum = 0;
                Vector3 transformed{};
                for (size_t j = 4 * offset; j < 4 * offset + 4; ++j) {
                    const float weight = mesh.boneWeights[j];
                    sum += weight;
                    transformed = Vector3Add(transformed,
                        Vector3Scale(Vector3Transform(point, mesh.boneMatrices[mesh.boneIds[j]]), weight));
                }
                if (sum > .0001f) point = transformed;
            }
            points.push_back(Vector3Transform(point, model.transform));
        }
    }
    require(!points.empty(), "GLB has no vertices");
    return points;
}

void prepareOpaquePass() {
    rlDrawRenderBatchActive();
    glEnable(GL_DEPTH_TEST);
    glDepthFunc(GL_LEQUAL);
    glDepthMask(GL_TRUE);
    glEnable(GL_CULL_FACE);
    glCullFace(GL_BACK);
    glFrontFace(GL_CCW);
    glDisable(GL_BLEND);
    glDisable(GL_DITHER);
    glDisable(GL_SCISSOR_TEST);
    constexpr GLenum multisample = 0x809D;
    constexpr GLenum framebufferSrgb = 0x8DB9;
    glDisable(multisample);
    glDisable(framebufferSrgb);
    glColorMask(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
}

struct BladeRegion {
    Vector3 axis;
    float minProjection, maxProjection;
    std::vector<float> paletteU;
};

int findBone(const Model &model, const std::string &name) {
    for (int i = 0; i < model.boneCount; ++i) {
        if (name == model.bones[i].name) return i;
    }
    throw std::runtime_error("Unknown bone: " + name);
}

struct BladeMask {
    struct Selection {
        int mesh;
        int triangles;
        unsigned buffer;
    };
    std::vector<Selection> selections;

    ~BladeMask() {
        for (const auto &selection : selections) rlUnloadVertexBuffer(selection.buffer);
    }

    void select(const Model &model, int bone, const std::vector<BladeRegion> &regions) {
        for (int i = 0; i < model.meshCount; ++i) {
            const auto &mesh = model.meshes[i];
            if (!mesh.boneIds || !mesh.texcoords) continue;
            const auto matches = [&](unsigned short v, const BladeRegion &region) {
                const size_t offset = v;
                bool rigid = false;
                for (size_t j = 4 * offset; j < 4 * offset + 4; ++j) {
                    if (mesh.boneWeights[j] == 0) continue;
                    if (mesh.boneIds[j] != bone || mesh.boneWeights[j] != 1) return false;
                    rigid = true;
                }
                const auto p = mesh.vertices + 3 * offset;
                const float along = Vector3DotProduct({p[0], p[1], p[2]}, region.axis);
                const float u = mesh.texcoords[2 * offset];
                return rigid && along >= region.minProjection && along <= region.maxProjection &&
                    (region.paletteU.empty() || std::find(region.paletteU.begin(), region.paletteU.end(), u) != region.paletteU.end());
            };
            std::vector<unsigned short> indices;
            for (int t = 0; t < mesh.triangleCount; ++t) {
                std::array<unsigned short, 3> tri{};
                for (int k = 0; k < 3; ++k) {
                    const int index = 3 * t + k;
                    require(mesh.indices || index <= 65535, "Blade mask mesh exceeds 16-bit indices");
                    tri[k] = mesh.indices ? mesh.indices[index] : static_cast<unsigned short>(index);
                }
                if (std::any_of(regions.begin(), regions.end(), [&](const BladeRegion &region) {
                    return std::all_of(tri.begin(), tri.end(), [&](unsigned short v) { return matches(v, region); });
                })) indices.insert(indices.end(), tri.begin(), tri.end());
            }
            if (indices.empty()) continue;
            require(mesh.vaoId && mesh.vboId, "Blade mask requires a mesh VAO");
            const auto buffer = rlLoadVertexBufferElement(indices.data(), static_cast<int>(indices.size() * sizeof(unsigned short)), false);
            require(buffer != 0, "Cannot allocate blade mask index buffer");
            selections.push_back({i, static_cast<int>(indices.size() / 3), buffer});
        }
        require(!selections.empty(), "Weapon visibility filter selects no triangles");
    }

    int count(const Model &model, const BakeShader &shader, const Target &target, const View &view) const {
        BeginTextureMode(target.texture);
        BeginMode3D(view.camera);
        glClearColor(0, 0, 0, 0);
        glClear(GL_COLOR_BUFFER_BIT);
        glDepthFunc(GL_LEQUAL);
        glDepthMask(GL_FALSE);
        const int on = 1, off = 0;
        SetShaderValue(shader.shader, shader.mask, &on, SHADER_UNIFORM_INT);
        SetShaderValue(shader.shader, shader.skin, &on, SHADER_UNIFORM_INT);
        for (const auto &selection : selections) {
            Mesh mesh = model.meshes[selection.mesh];
            auto material = model.materials[model.meshMaterial[selection.mesh]];
            material.shader = shader.shader;
            // 同じ VAO と頂点を使い、インデックスだけ刀身／槍身の三角形に差し替える。
            rlEnableVertexArray(mesh.vaoId);
            rlEnableVertexBufferElement(selection.buffer);
            rlDisableVertexArray();
            unsigned short indexed = 0;
            mesh.indices = &indexed;
            mesh.triangleCount = selection.triangles;
            DrawMesh(mesh, material, model.transform);
            rlEnableVertexArray(mesh.vaoId);
            rlEnableVertexBufferElement(mesh.vboId[6]);
            rlDisableVertexArray();
        }
        SetShaderValue(shader.shader, shader.mask, &off, SHADER_UNIFORM_INT);
        glDepthMask(GL_TRUE);
        EndMode3D();
        EndTextureMode();
        const auto image = LoadImageFromTexture(target.texture.texture);
        const auto *pixels = static_cast<const Color *>(image.data);
        if (!IsImageValid(image) || image.format != PIXELFORMAT_UNCOMPRESSED_R8G8B8A8) {
            UnloadImage(image);
            throw std::runtime_error("RGBA8 blade mask readback failed");
        }
        const auto visible = std::count_if(pixels, pixels + static_cast<size_t>(image.width) * image.height,
                                           [](Color pixel) { return pixel.a != 0; });
        UnloadImage(image);
        return static_cast<int>(visible);
    }
};

void declareSrgb(const fs::path &path) {
    // IHDR の直後に sRGB（知覚的レンダリング意図、CRC 込み）を置く。
    constexpr std::array<unsigned char, 13> chunk{0, 0, 0, 1, 's', 'R', 'G', 'B', 0,
                                                 0xae, 0xce, 0x1c, 0xe9};
    constexpr size_t afterIhdr = 33;
    std::ifstream input(path, std::ios::binary);
    require(bool(input), "Cannot read PNG: " + path.u8string());
    const std::string png{std::istreambuf_iterator<char>(input), {}};
    input.close();
    require(png.size() > afterIhdr && png.compare(12, 4, "IHDR") == 0, "Invalid exported PNG");
    std::ofstream output(path, std::ios::binary);
    output.write(png.data(), afterIhdr);
    output.write(reinterpret_cast<const char *>(chunk.data()), chunk.size());
    output.write(png.data() + afterIhdr, static_cast<std::streamsize>(png.size() - afterIhdr));
    require(bool(output.flush()), "Cannot declare PNG sRGB: " + path.u8string());
}

double render(const Asset &asset, const Pose &pose, const BakeShader &shader,
              const Target &target, const View &view, int cel, const fs::path &path,
              const BladeMask *blade = nullptr, int *visible = nullptr, bool srgb = false) {
    const double start = GetTime();
    BeginTextureMode(target.texture);
    prepareOpaquePass();
    ClearBackground(BLANK);
    BeginMode3D(view.camera);
    if (shader.cel >= 0) SetShaderValue(shader.shader, shader.cel, &cel, SHADER_UNIFORM_INT);
    for (int i = 0; i < asset.model.meshCount; ++i) {
        const auto &mesh = asset.model.meshes[i];
        const int skinned = pose.index >= 0 && mesh.boneIds ? 1 : 0;
        SetShaderValue(shader.shader, shader.skin, &skinned, SHADER_UNIFORM_INT);
        Material material = asset.model.materials[asset.model.meshMaterial[i]];
        material.shader = shader.shader;
        DrawMesh(mesh, material, asset.model.transform);
    }
    EndMode3D();
    EndTextureMode();

    struct Readback {
        Image image;
        ~Readback() { UnloadImage(image); }
    } readback{LoadImageFromTexture(target.texture.texture)};
    auto &image = readback.image;
    require(IsImageValid(image) && image.format == PIXELFORMAT_UNCOMPRESSED_R8G8B8A8,
            "RGBA8 framebuffer readback failed");
    if (blade) *visible = blade->count(asset.model, shader, target, view);
    ImageFlipVertical(&image);
    auto *pixels = static_cast<Color *>(image.data);
    for (size_t i = 0; i < static_cast<size_t>(image.width) * image.height; ++i) {
        const auto alpha = pixels[i].a;
        require(alpha == 0 || alpha == 255, "Non-binary alpha in raw framebuffer");
        if (alpha == 0) pixels[i] = BLANK;
    }
    const double elapsed = (GetTime() - start) * 1000;
    require(ExportImage(image, path.u8string().c_str()), "PNG write failed: " + path.u8string());
    if (srgb) declareSrgb(path);
    return elapsed;
}

double renderMap(const std::string &name, const BakeShader &shader, const Asset &asset,
                 const Pose &pose, const Target &target, const View &view, Vector3 light,
                 const Options &options, const fs::path &path) {
    if (name == "normal") {
        const auto back = Vector3Negate(view.forward);
        SetShaderValue(shader.shader, shader.right, &view.right, SHADER_UNIFORM_VEC3);
        SetShaderValue(shader.shader, shader.up, &view.up, SHADER_UNIFORM_VEC3);
        SetShaderValue(shader.shader, shader.back, &back, SHADER_UNIFORM_VEC3);
    } else if (name == "depth") {
        SetShaderValue(shader.shader, shader.position, &view.camera.position, SHADER_UNIFORM_VEC3);
        SetShaderValue(shader.shader, shader.forward, &view.forward, SHADER_UNIFORM_VEC3);
        SetShaderValue(shader.shader, shader.nearDepth, &options.depthNear, SHADER_UNIFORM_FLOAT);
        SetShaderValue(shader.shader, shader.farDepth, &options.depthFar, SHADER_UNIFORM_FLOAT);
    } else if (name == "cel") {
        SetShaderValue(shader.shader, shader.light, &light, SHADER_UNIFORM_VEC3);
    }
    return render(asset, pose, shader, target, view, name == "cel", path, nullptr, nullptr,
                  name == "cel" || name == "albedo");
}

void writeDepthBounds(std::ostream &out, const Options &o, const View &view,
                      const std::vector<Vector3> &points) {
    if (std::find(o.maps.begin(), o.maps.end(), "depth") == o.maps.end()) return;
    float low = o.depthFar, high = o.depthNear;
    for (const auto point : points) {
        const float d = Vector3DotProduct(Vector3Subtract(point, view.camera.position), view.forward);
        require(d > o.depthNear && d < o.depthFar,
                "Vertex depth " + std::to_string(d) + " is outside the open depth range [" +
                std::to_string(o.depthNear) + ", " + std::to_string(o.depthFar) + "]");
        low = std::min(low, d);
        high = std::max(high, d);
    }
    out << ",\"vertex_depth_range\":[" << low << ',' << high << ']';
}

std::string quoted(const std::string &value) {
    std::ostringstream out;
    out << '"';
    for (const unsigned char c : value) {
        if (c == '\\' || c == '"') out << '\\' << c;
        else if (c < 32) out << "\\u00" << std::hex << std::setw(2) << std::setfill('0') << int(c);
        else out << c;
    }
    out << '"';
    return out.str();
}

std::string sha256(const void *data, size_t size) {
    require(size <= std::numeric_limits<ULONG>::max(), "SHA-256 input is too large");
    struct Algorithm {
        BCRYPT_ALG_HANDLE handle{};
        ~Algorithm() { if (handle) BCryptCloseAlgorithmProvider(handle, 0); }
    } algorithm;
    require(BCryptOpenAlgorithmProvider(&algorithm.handle, BCRYPT_SHA256_ALGORITHM, nullptr, 0) == 0,
            "Cannot open Windows SHA-256 provider");
    std::array<unsigned char, 32> digest{};
    require(BCryptHash(algorithm.handle, nullptr, 0,
                       const_cast<unsigned char *>(static_cast<const unsigned char *>(data)),
                       static_cast<ULONG>(size), digest.data(),
                       static_cast<ULONG>(digest.size())) == 0, "SHA-256 failed");
    std::ostringstream out;
    out << std::hex << std::setfill('0');
    for (const auto byte : digest) out << std::setw(2) << int(byte);
    return out.str();
}

std::ostream &operator<<(std::ostream &out, Vector3 v) {
    return out << '[' << v.x << ',' << v.y << ',' << v.z << ']';
}

void writeMapMetadata(std::ostream &out, const Options &o, const SourceGlb &source) {
    if (o.maps.empty()) return;
    const auto asset = o.model.stem().u8string();
    // 既存の AO 焼込み済みモデルは素材として扱う。派生素材は明示指定できる。
    const auto ao = o.aoBaked.value_or(asset == "swordswoman" || asset == "spearman"
        ? "bakedColor" : asset == "slime" || asset.rfind("relight_", 0) == 0 ? "none" : "unknown");
    out << ",\"source_glb_sha256\":" << quoted(sha256(source.bytes.data(), source.bytes.size()))
        << ",\"ao_baked\":" << quoted(ao) << ",\"ao_map\":\"unused\",\"maps\":{";
    bool first = true;
    for (const auto &map : o.maps) {
        if (!first) out << ',';
        first = false;
        const bool color = map == "albedo" || map == "cel";
        out << quoted(map) << ":{\"color_space\":" << quoted(color ? "sRGB" : "linear")
            << ",\"format\":\"RGBA8\",\"alpha\":\"binary\"}";
    }
    out << '}';
    if (std::find(o.maps.begin(), o.maps.end(), "normal") != o.maps.end()) {
        out << ",\"normal\":{\"basis\":[\"right\",\"up\",\"toward_camera\"],"
               "\"encoding\":\"rgb8_unorm_signed\"}";
    }
    if (std::find(o.maps.begin(), o.maps.end(), "depth") != o.maps.end()) {
        out << ",\"depth\":{\"near\":" << o.depthNear << ",\"far\":" << o.depthFar
            << ",\"encoding\":\"rg8_uint16_be\",\"units\":\"meters\",\"projection\":\"orthographic\"}";
    }
}

struct GpuInfo {
    GLint maxTexture = 0, maxRenderbuffer = 0;
    GpuInfo() {
        glGetIntegerv(GL_MAX_TEXTURE_SIZE, &maxTexture);
        glGetIntegerv(0x84E8, &maxRenderbuffer);  // GL_MAX_RENDERBUFFER_SIZE
    }
    int logicalLimit(int supersample) const { return std::min(maxTexture, maxRenderbuffer) / supersample; }
    void checkCanvas(const Options &o) const {
        const int limit = logicalLimit(o.supersample);
        require(o.width <= limit && o.height <= limit, "Render target exceeds GPU size limit");
    }
};

std::ostream &operator<<(std::ostream &out, const GpuInfo &gpu) {
    return out << "{\"vendor\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_VENDOR)))
               << ",\"renderer\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_RENDERER)))
               << ",\"gl_version\":" << quoted(reinterpret_cast<const char *>(glGetString(GL_VERSION)))
               << ",\"max_texture_size\":" << gpu.maxTexture
               << ",\"max_renderbuffer_size\":" << gpu.maxRenderbuffer << '}';
}

void writeJson(const fs::path &path, const std::ostringstream &json) {
    if (path.has_parent_path()) fs::create_directories(path.parent_path());
    std::ofstream output(path, std::ios::binary);
    require(bool(output << json.str() << std::flush), "JSON sidecar write failed: " + path.u8string());
}

void bake(const Options &o) {
    const SourceGlb source(o.model);
    const auto directory = shaderDirectory(o.shaders);
    Window window(&source);
    const GpuInfo gpu;
    gpu.checkCanvas(o);

    const Asset asset(o.model);
    asset.prepare();
    std::optional<double> duration;
    const auto pose = sampleSingle(asset, o, source, duration);
    const auto points = posedVertices(asset.model, pose);
    const float minY = std::min_element(points.begin(), points.end(),
        [](Vector3 a, Vector3 b) { return a.y < b.y; })->y;
    std::optional<BakeShader> shader;
    if (o.maps.empty()) shader.emplace(directory);
    const MapShaders mapShaders(directory, o);
    // Phase 1 のフレーム指定は従来の VAO で描き、既存の画素出力を維持する。
    if (pose.index >= 0 && (o.time || o.exactSkinning || !o.maps.empty())) {
        asset.validateSkin();
        bindSkinAttributes(asset, shader ? *shader : mapShaders.shaders.begin()->second);
    }
    const auto baseLight = Vector3Normalize(keyLight);
    const bool cameraLight = o.lightSpace == "camera";
    Target native(o.width * (o.mode == "all" ? 1 : o.supersample),
                  o.height * (o.mode == "all" ? 1 : o.supersample));
    std::optional<Target> high;
    if (o.mode == "all" && o.supersample > 1) {
        high.emplace(o.width * o.supersample, o.height * o.supersample);
    }
    fs::create_directories(o.out);
    std::ostringstream json;
    json << std::setprecision(10)
         << "{\n\"schema_version\":1,\"baker_version\":" << quoted(version)
         << ",\n\"gpu_info\":" << gpu
         << ",\n\"light_space\":" << quoted(cameraLight ? "camera_relative" : "world")
         << ",\"base_light_dir\":" << baseLight
         << ",\"logical_width\":" << o.width << ",\"logical_height\":" << o.height
         << ",\"ppm\":" << o.ppm << ",\"elevation\":" << o.elevation
         << ",\"pivot_xy\":[" << o.pivot->x << ',' << o.pivot->y << ']'
         << ",\"bone_count\":" << asset.model.boneCount << ",\"min_world_y\":" << minY
         << ",\n\"clip\":{\"name\":" << quoted(pose.name) << ",\"index\":" << pose.index
         << ",\"frame\":" << pose.frame << ",\"frame_count\":" << pose.frameCount
         << ",\"sample_time\":" << o.time.value_or(pose.frame * secondsPerFrame)
         << ",\"sampled_duration\":" << (pose.frameCount - 1) * secondsPerFrame
         << ",\"sample_step_seconds\":" << secondsPerFrame;
    if (duration) json << ",\"glb_duration_sec\":" << *duration;
    json << '}';
    writeMapMetadata(json, o, source);
    json << ",\n\"directions\":[";
    for (size_t i = 0; i < o.yaws.size(); ++i) {
        const double azimuth = std::remainder(static_cast<double>(o.yaws[i]), 360.0) * radiansPerDegree;
        const auto view = makeView(o, azimuth);
        const auto effectiveLight = cameraLight ? rotateLightWithCamera(baseLight, azimuth) : baseLight;
        if (shader) SetShaderValue(shader->shader, shader->light, &effectiveLight, SHADER_UNIFORM_VEC3);
        float top = std::numeric_limits<float>::infinity();
        float bottom = -top, ground = -top;
        for (const auto point : points) {
            const float row = view.origin.y - o.ppm * Vector3DotProduct(point, view.up);
            top = std::min(top, row);
            bottom = std::max(bottom, row);
            if (point.y <= minY + 0.0001f) ground = std::max(ground, row);
        }
        if (i) json << ',';
        json << "\n{\"yaw\":" << o.yaws[i] << ",\"right\":" << view.right
             << ",\"up\":" << view.up << ",\"forward\":" << view.forward
             << ",\"effective_light_dir\":" << effectiveLight
             << ",\"position\":" << view.camera.position << ",\"target\":" << view.camera.target
             << ",\"fovy\":" << view.camera.fovy
             << ",\"origin_xy\":[" << view.origin.x << ',' << view.origin.y << ']'
             << ",\"projected_rows\":[" << top << ',' << bottom << ']'
             << ",\"projected_ground_row\":" << ground;
        writeDepthBounds(json, o, view, points);
        json << ",\"renders\":{";
        bool first = true;
        const auto pass = [&](const char *name, const Target &rt, int cel, int factor) {
            const auto file = std::to_string(i) + "_" + name + ".png";
            const auto ms = shader ? render(asset, pose, *shader, rt, view, cel, o.out / file)
                : renderMap(name, mapShaders.shaders.at(name), asset, pose, rt, view, effectiveLight, o, o.out / file);
            if (!first) json << ',';
            first = false;
            json << quoted(name) << ":{\"path\":" << quoted(file)
                 << ",\"width\":" << rt.texture.texture.width
                 << ",\"height\":" << rt.texture.texture.height
                 << ",\"supersample\":" << factor << ",\"ppm\":" << o.ppm * factor
                 << ",\"render_ms\":" << ms << '}';
        };
        if (shader) {
            if (o.mode == "unlit" || o.mode == "all") pass("unlit", native, 0, o.mode == "all" ? 1 : o.supersample);
            if (o.mode == "cel" || o.mode == "all") pass("cel", native, 1, o.mode == "all" ? 1 : o.supersample);
            if (high) pass("cel_ssaa", *high, 1, o.supersample);
        } else {
            for (const auto &map : o.maps) pass(map.c_str(), native, 0, o.supersample);
        }
        json << "}}";
    }
    json << "\n]}\n";
    writeJson(o.out / "bake.json", json);
}

struct Range {
    double low = std::numeric_limits<double>::infinity(), high = -low;
    void include(double value) {
        low = std::min(low, value);
        high = std::max(high, value);
    }
};

std::ostream &operator<<(std::ostream &out, Range range) {
    return out << '[' << range.low << ',' << range.high << ']';
}

void writeClipAudit(std::ostream &out, const Asset &asset, const ModelAnimation &animation,
                    const ClipInfo &info, int index) {
    Range rootY;
    double displacement = 0;
    for (int bone = 0; bone < animation.boneCount; ++bone) {
        if (animation.bones[bone].parent >= 0) continue;
        const auto rootAt = [&](int frame) {
            return Vector3Transform(animation.framePoses[frame][bone].translation, asset.model.transform);
        };
        const auto first = rootAt(0);
        for (int frame = 0; frame < animation.frameCount; ++frame) {
            const auto root = rootAt(frame);
            rootY.include(root.y);
            displacement = std::max(displacement, std::hypot(double(root.x) - first.x, double(root.z) - first.z));
        }
    }
    require(std::isfinite(rootY.low), "GLB animation has no skeleton root");
    out << "{\"index\":" << index << ",\"name\":" << quoted(info.name)
        << ",\"raylib_frame_count\":" << animation.frameCount
        << ",\"raylib_sampled_duration_sec\":" << (animation.frameCount - 1) * secondsPerFrame
        << ",\"glb_start_sec\":" << info.start << ",\"glb_duration_sec\":" << info.duration
        << ",\"loop\":";
    if (info.loop) out << (*info.loop ? "true" : "false");
    else out << "null";
    out << ",\"root_xz_displacement_max_m\":" << displacement << ",\"root_y_min_m\":" << rootY.low
        << ",\"root_y_max_m\":" << rootY.high
        << ",\"root_motion_application\":\"baked_into_pose\",\"varying_bone_scale\":{";
    bool first = true;
    for (int bone = 0; bone < animation.boneCount; ++bone) {
        Range x, y, z;
        for (int frame = 0; frame < animation.frameCount; ++frame) {
            const auto scale = animation.framePoses[frame][bone].scale;
            x.include(scale.x);
            y.include(scale.y);
            z.include(scale.z);
        }
        if (x.low == x.high && y.low == y.high && z.low == z.high) continue;
        if (!first) out << ',';
        first = false;
        out << quoted(animation.bones[bone].name) << ":{\"min\":[" << x.low << ',' << y.low << ',' << z.low
            << "],\"max\":[" << x.high << ',' << y.high << ',' << z.high << "]}";
    }
    out << "}}";
}

void inspectClips(const Options &o) {
    const SourceGlb source(o.model);
    const auto info = clipInfo(source);
    Window window(&source);
    const Asset asset(o.model);
    asset.prepare();
    const Animations animations(o.model);
    validateClips(asset, animations, info);
    std::ostringstream json;
    json << std::setprecision(17) << "{\"schema_version\":1,\"gpu_info\":" << GpuInfo()
         << ",\"bone_count\":" << asset.model.boneCount << ",\"mesh_count\":" << asset.model.meshCount
         << ",\"clips\":[";
    for (int i = 0; i < animations.count; ++i) {
        if (i) json << ',';
        writeClipAudit(json, asset, animations.data[i], info[i], i);
    }
    json << "]}\n";
    writeJson(o.out, json);
}

struct BatchClip {
    std::string name;
    std::vector<double> times;
    fs::path out;
    int index = -1;
};

struct DirectionOverride {
    std::string clip;
    float yaw, rootYaw;
    std::array<double, 4> envelope;
    std::vector<std::pair<std::string, Vector3>> namedBones;
    BoneOffsets bones;

    float strength(double time) const {
        const auto [start, holdStart, holdEnd, end] = envelope;
        if (time <= start || time >= end) return 0;
        if (time >= holdStart && time <= holdEnd) return 1;
        const double t = time < holdStart ? (time - start) / (holdStart - start) :
                                          (end - time) / (end - holdEnd);
        return static_cast<float>(t * t * (3 - 2 * t));
    }
};

struct BatchSpec {
    Options options;
    fs::path base;
    bool autoCanvas = false;
    bool autoDepth = false;
    int margin = 4;
    std::vector<BatchClip> clips;
    std::string weaponBone;
    std::vector<BladeRegion> bladeRegions;
    std::map<std::pair<std::string, float>, DirectionOverride> overrides;
};

Vector3 jsonVector(const Json &value) {
    require(value.kind == Json::Array && value.array.size() == 3, "Expected a three-component JSON vector");
    return {value.array[0].asFloat(), value.array[1].asFloat(), value.array[2].asFloat()};
}

void readDirectionOverrides(const Json &spec, BatchSpec &batch) {
    if (!spec.find("direction_overrides")) return;
    for (const auto &entry : spec.field("direction_overrides", Json::Array).array) {
        DirectionOverride edit{};
        edit.clip = entry.field("clip", Json::String).string;
        edit.yaw = entry.field("yaw", Json::Number).asFloat();
        const auto &times = entry.field("envelope_sec", Json::Array).array;
        require(times.size() == 4, "direction_overrides requires four envelope_sec values");
        for (size_t i = 0; i < times.size(); ++i) {
            require(times[i].kind == Json::Number, "direction_overrides envelope_sec must be numeric");
            edit.envelope[i] = times[i].number;
        }
        const auto [start, holdStart, holdEnd, end] = edit.envelope;
        require(0 <= start && start < holdStart && holdStart <= holdEnd && holdEnd < end,
                "Invalid direction_overrides envelope");
        if (const auto *yaw = entry.find("root_yaw_deg")) edit.rootYaw = yaw->asFloat();
        if (entry.find("bone_euler_deg")) {
            for (const auto &[bone, angles] : entry.field("bone_euler_deg", Json::Object).object) {
                edit.namedBones.emplace_back(bone, jsonVector(angles));
            }
        }
        require(edit.rootYaw != 0 || !edit.namedBones.empty(), "Empty direction override");
        const auto key = std::make_pair(edit.clip, edit.yaw);
        require(batch.overrides.emplace(key, std::move(edit)).second, "Duplicate direction override");
    }
}

fs::path specPath(const fs::path &base, const std::string &path) {
    require(!path.empty() && path.find('\0') == std::string::npos, "Invalid batch path");
    const auto native = fs::u8path(path);
    return (base / native).lexically_normal();
}

BatchSpec readBatchSpec(const fs::path &path) {
    std::ifstream input(path, std::ios::binary);
    require(bool(input), "Cannot read batch spec: " + path.u8string());
    std::ostringstream buffer;
    buffer << input.rdbuf();
    const auto spec = JsonReader(buffer.str()).parse();
    BatchSpec batch;
    batch.base = fs::absolute(path).parent_path().lexically_normal();
    auto &o = batch.options;
    o.model = specPath(batch.base, spec.field("model", Json::String).string);
    if (spec.find("shader_dir")) o.shaders = specPath(batch.base, spec.field("shader_dir", Json::String).string);
    if (spec.find("mode")) o.mode = spec.field("mode", Json::String).string;
    if (const auto *maps = spec.find("maps")) {
        require(maps->kind == Json::Array && !maps->array.empty() && !spec.find("mode"),
                "Expected a non-empty maps array without mode");
        for (const auto &map : maps->array) {
            require(map.kind == Json::String, "Expected a map name");
            addMap(o, map.string);
        }
    }
    if (const auto *value = spec.find("depthNear")) o.depthNear = value->asFloat();
    if (const auto *value = spec.find("depthFar")) o.depthFar = value->asFloat();
    if (spec.find("ao_baked")) o.aoBaked = spec.field("ao_baked", Json::String).string;
    if (spec.find("light_space")) o.lightSpace = spec.field("light_space", Json::String).string;
    if (const auto *value = spec.find("elevation")) o.elevation = value->asFloat();
    if (const auto *value = spec.find("ppm")) o.ppm = value->asFloat();
    if (const auto *value = spec.find("supersample")) o.supersample = value->asInt();
    if (const auto *value = spec.find("margin_px")) batch.margin = value->asInt();
    require(batch.margin >= 0, "margin_px must be non-negative");
    if (spec.find("auto_canvas")) batch.autoCanvas = spec.field("auto_canvas", Json::Bool).boolean;
    if (spec.find("auto_depth")) batch.autoDepth = spec.field("auto_depth", Json::Bool).boolean;
    require(!batch.autoDepth || (batch.autoCanvas && !spec.find("depthNear") && !spec.find("depthFar")),
            "auto_depth requires auto_canvas and no explicit depth bounds");
    if (batch.autoCanvas) {
        require(!spec.find("width") && !spec.find("height") && !spec.find("pivot_xy"),
                "Choose auto_canvas or an explicit canvas");
    } else {
        o.width = spec.field("width", Json::Number).asInt();
        o.height = spec.field("height", Json::Number).asInt();
        const auto &pivot = spec.field("pivot_xy", Json::Array).array;
        require(pivot.size() == 2, "Expected pivot_xy [x,y]");
        o.pivot = Vector2{pivot[0].asFloat(), pivot[1].asFloat()};
    }
    o.yaws.clear();
    for (const auto &yaw : spec.field("yaws", Json::Array).array) o.yaws.push_back(yaw.asFloat());
    require(!o.yaws.empty(), "Batch yaws must not be empty");
    for (const auto &entry : spec.field("clips", Json::Array).array) {
        BatchClip clip;
        clip.name = entry.field("name", Json::String).string;
        clip.out = specPath(batch.base, entry.field("out_dir", Json::String).string);
        for (const auto &time : entry.field("times", Json::Array).array) {
            require(time.kind == Json::Number, "Batch times must be numbers");
            clip.times.push_back(time.number);
        }
        require(!clip.times.empty(), "Batch times must not be empty: " + clip.name);
        batch.clips.push_back(std::move(clip));
    }
    require(!batch.clips.empty(), "Batch clips must not be empty");
    readDirectionOverrides(spec, batch);
    if (spec.find("weapon_visibility")) {
        const auto &weapon = spec.field("weapon_visibility", Json::Object);
        batch.weaponBone = weapon.field("bone", Json::String).string;
        for (const auto &entry : weapon.field("bind_space_regions", Json::Array).array) {
            BladeRegion region{jsonVector(entry.field("axis", Json::Array)),
                               entry.field("min_projection", Json::Number).asFloat(),
                               entry.field("max_projection", Json::Number).asFloat(), {}};
            require(Vector3LengthSqr(region.axis) > 0 && region.minProjection <= region.maxProjection,
                    "Invalid weapon visibility region");
            if (entry.find("palette_u")) {
                for (const auto &u : entry.field("palette_u", Json::Array).array) region.paletteU.push_back(u.asFloat());
                require(!region.paletteU.empty(), "Empty weapon visibility palette filter");
            }
            batch.bladeRegions.push_back(std::move(region));
        }
        require(!batch.bladeRegions.empty(), "Empty weapon visibility regions");
    }
    validateOptions(o);
    return batch;
}

double yawRadians(float yaw) {
    return std::remainder(static_cast<double>(yaw), 360.0) * radiansPerDegree;
}

struct BatchPose {
    const BatchSpec &batch;
    Asset &asset;
    const BatchClip &clip;
    const Animations &animations;
    const std::vector<ClipInfo> &info;
    Matrix baseTransform;
    double sampledTime = -1;
    Pose pose;

    bool sample(double time, float yaw) {
        asset.model.transform = baseTransform;
        if (clip.index < 0) return false;
        const auto &animation = animations.data[clip.index];
        const auto &clipInfo = info[clip.index];
        const auto edit = batch.overrides.find({clip.name, yaw});
        const float strength = edit == batch.overrides.end() ? 0 : edit->second.strength(time);
        if (strength == 0) {
            if (sampledTime != time) pose = sampleTime(asset, animation, clip.index, clipInfo, time);
            sampledTime = time;
            return false;
        }
        sampledTime = -1;
        if (edit->second.rootYaw != 0) {
            asset.model.transform = MatrixMultiply(baseTransform,
                MatrixRotateY(edit->second.rootYaw * strength * float(radiansPerDegree)));
        }
        pose = sampleTime(asset, animation, clip.index, clipInfo, time, &edit->second.bones, strength);
        return true;
    }
};

struct Projection {
    Range cols, rows;
    void include(const View &view, float ppm, Vector3 point) {
        cols.include(view.origin.x + double(ppm) * Vector3DotProduct(point, view.right));
        rows.include(view.origin.y - double(ppm) * Vector3DotProduct(point, view.up));
    }
};

struct Trajectory {
    Projection projection;
    Range depth;
};

Trajectory measureTrajectory(const BatchSpec &batch, Asset &asset, const Animations &animations,
                             const std::vector<ClipInfo> &info) {
    // キャンバス寸法から独立した、原点に対する画素オフセットを測る。
    auto probe = batch.options;
    probe.width = probe.height = 1;
    probe.pivot = Vector2{0, 0};
    std::vector<View> views;
    for (const auto yaw : probe.yaws) views.push_back(makeView(probe, yawRadians(yaw)));
    Trajectory bounds;
    const auto baseTransform = asset.model.transform;
    for (const auto &clip : batch.clips) {
        BatchPose sampler{batch, asset, clip, animations, info, baseTransform};
        for (const auto time : clip.times) {
            std::vector<Vector3> basePoints;
            for (size_t dir = 0; dir < views.size(); ++dir) {
                const auto &view = views[dir];
                const auto include = [&](Vector3 point) {
                    bounds.projection.include(view, probe.ppm, point);
                    if (batch.autoDepth) {
                        bounds.depth.include(Vector3DotProduct(
                            Vector3Subtract(point, view.camera.position), view.forward));
                    }
                };
                if (sampler.sample(time, probe.yaws[dir])) {
                    for (const auto point : posedVertices(asset.model, sampler.pose)) include(point);
                } else {
                    if (basePoints.empty()) basePoints = posedVertices(asset.model, sampler.pose);
                    for (const auto point : basePoints) include(point);
                }
            }
        }
    }
    asset.model.transform = baseTransform;
    return bounds;
}

void fitDepth(Options &o, Range bounds) {
    // 全方位で共通の距離を使い、原点までの距離と量子化用の余白を確保する。
    const auto shift = std::max(0.0, 1.0 - bounds.low);
    const auto margin = std::max(0.125, (bounds.high - bounds.low) / 1024.0);
    o.cameraDistance += static_cast<float>(shift);
    o.depthNear = static_cast<float>(std::max(0.01, bounds.low + shift - margin));
    o.depthFar = static_cast<float>(bounds.high + shift + margin);
}

void fitCanvas(Options &o, Projection bounds, int margin, int limit) {
    const auto fit = [&](Range range) {
        require(std::isfinite(range.low) && std::isfinite(range.high), "Non-finite posed bounds");
        const double first = std::floor(std::min(range.low, 0.0)) - margin;
        const double last = std::ceil(std::max(range.high, 0.0)) + margin;
        const double size = last - first + 1;
        require(size <= limit, "Auto canvas exceeds GPU size limit");
        return std::pair<int, float>{static_cast<int>(size), static_cast<float>(-first)};
    };
    const auto [width, x] = fit(bounds.cols);
    const auto [height, y] = fit(bounds.rows);
    o.width = width;
    o.height = height;
    o.pivot = Vector2{x, y};
}

struct Direction {
    float yaw;
    View view;
    Vector3 light;
};

void writeDirection(std::ostream &out, const Direction &dir, size_t index) {
    const auto &view = dir.view;
    out << "{\"dir_index\":" << index << ",\"yaw\":" << dir.yaw
        << ",\"right\":" << view.right << ",\"up\":" << view.up << ",\"forward\":" << view.forward
        << ",\"position\":" << view.camera.position << ",\"target\":" << view.camera.target
        << ",\"fovy\":" << view.camera.fovy << ",\"origin_xy\":[" << view.origin.x << ',' << view.origin.y
        << "],\"effective_light_dir\":" << dir.light << '}';
}

std::string resultPath(const fs::path &path, const fs::path &base) {
    const auto relative = path.lexically_relative(base);
    return (relative.empty() ? path : relative).generic_u8string();
}

void renderBatchFrames(std::ostream &out, const BatchSpec &batch, Asset &asset,
                       const Animations &animations, const std::vector<ClipInfo> &info,
                       const std::vector<Direction> &directions, const std::optional<BakeShader> &shader,
                       const MapShaders &maps, const Target &target,
                       const BladeMask *blade) {
    const auto &o = batch.options;
    const auto baseTransform = asset.model.transform;
    bool first = true;
    for (const auto &clip : batch.clips) {
        BatchPose sampler{batch, asset, clip, animations, info, baseTransform};
        fs::create_directories(clip.out);
        for (size_t frame = 0; frame < clip.times.size(); ++frame) {
            const double time = clip.times[frame];
            std::vector<Vector3> basePoints;
            for (size_t dir = 0; dir < directions.size(); ++dir) {
                const auto &direction = directions[dir];
                const bool overridden = sampler.sample(time, direction.yaw);
                auto adjusted = overridden ? posedVertices(asset.model, sampler.pose) : std::vector<Vector3>{};
                if (!overridden && basePoints.empty()) basePoints = posedVertices(asset.model, sampler.pose);
                const auto &points = overridden ? adjusted : basePoints;
                Range worldY;
                Projection projected;
                for (const auto point : points) {
                    projected.include(direction.view, o.ppm, point);
                    worldY.include(point.y);
                }
                std::ostringstream depthBounds;
                depthBounds << std::setprecision(17);
                writeDepthBounds(depthBounds, o, direction.view, points);
                const auto stem = std::to_string(clip.index) + '_' + std::to_string(frame) + '_' + std::to_string(dir);
                int visible = 0;
                std::vector<std::pair<std::string, std::string>> renders;
                const auto pass = [&](const std::string &name, int cel) {
                    const auto path = clip.out / (stem + '_' + name + ".png");
                    if (o.maps.empty()) {
                        render(asset, sampler.pose, *shader, target, direction.view, cel, path,
                               cel || o.mode == "unlit" ? blade : nullptr, &visible);
                    } else {
                        renderMap(name, maps.shaders.at(name), asset, sampler.pose, target,
                                  direction.view, direction.light, o, path);
                    }
                    renders.emplace_back(name, resultPath(path, batch.base));
                };
                if (o.maps.empty()) {
                    SetShaderValue(shader->shader, shader->light, &direction.light, SHADER_UNIFORM_VEC3);
                    if (o.mode != "cel") pass("unlit", 0);
                    if (o.mode != "unlit") pass("cel", 1);
                } else {
                    for (const auto &map : o.maps) pass(map, 0);
                    if (blade) visible = blade->count(asset.model, *shader, target, direction.view);
                }
                const auto display = std::find_if(renders.begin(), renders.end(), [](const auto &entry) {
                    return entry.first == "cel";
                });
                const auto albedo = std::find_if(renders.begin(), renders.end(), [](const auto &entry) {
                    return entry.first == "albedo";
                });
                if (!first) out << ',';
                first = false;
                out << "\n{\"clip\":" << quoted(sampler.pose.name) << ",\"frame_index\":" << frame
                    << ",\"time_sec\":" << time << ",\"yaw\":" << direction.yaw
                    << ",\"dir_index\":" << dir << ",\"path\":"
                    << quoted((display != renders.end() ? display : albedo != renders.end() ? albedo : renders.begin())->second)
                    << ",\"projected_rows\":" << projected.rows << ",\"projected_cols\":" << projected.cols
                    << ",\"world_min_y_m\":" << worldY.low << ",\"world_max_y_m\":" << worldY.high
                    << depthBounds.str();
                if (blade) out << ",\"blade_visible_px\":" << visible;
                out << ",\"renders\":{";
                for (size_t i = 0; i < renders.size(); ++i) {
                    if (i) out << ',';
                    out << quoted(renders[i].first) << ':' << quoted(renders[i].second);
                }
                out << "}}";
            }
        }
    }
    asset.model.transform = baseTransform;
}

void bakeBatch(const fs::path &path) {
    const auto start = std::chrono::steady_clock::now();
    auto batch = readBatchSpec(path);
    auto &o = batch.options;
    const SourceGlb source(o.model);
    const auto info = clipInfo(source);
    Window window(&source);
    const GpuInfo gpu;
    Asset asset(o.model);
    asset.prepare();
    const Animations animations(o.model);
    validateClips(asset, animations, info);
    std::unordered_set<int> selected;
    for (auto &clip : batch.clips) {
        if (info.empty() && clip.name == "bind") {
            require(batch.clips.size() == 1 && clip.times == std::vector<double>{0} &&
                    batch.overrides.empty(), "Static bind requires only time 0 and no overrides");
            continue;
        }
        clip.index = findClip(animations, clip.name, [&](int i) { return info[i].name.c_str(); });
        require(clip.index >= 0, "Invalid clip: " + clip.name);
        require(selected.insert(clip.index).second, "Duplicate batch clip: " + clip.name);
        for (const auto time : clip.times) validateTime(info[clip.index], time);
    }
    const auto boneDepth = [&](int bone) {
        int depth = 0;
        for (; bone >= 0; bone = asset.model.bones[bone].parent) ++depth;
        return depth;
    };
    for (auto &[key, edit] : batch.overrides) {
        const auto clip = std::find_if(batch.clips.begin(), batch.clips.end(),
            [&](const BatchClip &candidate) { return candidate.name == key.first; });
        require(clip != batch.clips.end() && std::find(o.yaws.begin(), o.yaws.end(), key.second) != o.yaws.end(),
                "direction_overrides targets an unknown clip or yaw");
        validateTime(info[clip->index], edit.envelope.back());
        for (const auto &[name, angles] : edit.namedBones) edit.bones.emplace_back(findBone(asset.model, name), angles);
        std::stable_sort(edit.bones.begin(), edit.bones.end(),
            [&](const auto &a, const auto &b) { return boneDepth(a.first) < boneDepth(b.first); });
    }
    if (batch.autoCanvas) {
        const auto bounds = measureTrajectory(batch, asset, animations, info);
        fitCanvas(o, bounds.projection, batch.margin, gpu.logicalLimit(o.supersample));
        if (batch.autoDepth) fitDepth(o, bounds.depth);
    }
    gpu.checkCanvas(o);
    const auto directory = shaderDirectory(o.shaders);
    std::optional<BakeShader> shader;
    if (o.maps.empty() || !batch.bladeRegions.empty()) shader.emplace(directory);
    const MapShaders maps(directory, o);
    bindSkinAttributes(asset, shader ? *shader : maps.shaders.begin()->second);
    BladeMask blade;
    if (!batch.bladeRegions.empty()) {
        require(shader->mask >= 0, "Sprite shader does not support bladeMask");
        blade.select(asset.model, findBone(asset.model, batch.weaponBone), batch.bladeRegions);
    }
    const Target target(o.width * o.supersample, o.height * o.supersample);
    const Vector3 baseLight = Vector3Normalize(keyLight);
    std::vector<Direction> directions;
    for (const auto yaw : o.yaws) {
        const auto azimuth = yawRadians(yaw);
        directions.push_back({yaw, makeView(o, azimuth),
            o.lightSpace == "camera" ? rotateLightWithCamera(baseLight, azimuth) : baseLight});
    }
    std::ostringstream json;
    json << std::setprecision(17)
         << "{\n\"schema_version\":1,\"baker_version\":" << quoted(version)
         << ",\"gpu_info\":" << gpu << ",\"light_space\":" << quoted(o.lightSpace)
         << ",\"base_light_dir\":" << baseLight << ",\"mode\":" << quoted(o.mode)
         << ",\"logical_width\":" << o.width << ",\"logical_height\":" << o.height
         << ",\"supersample\":" << o.supersample << ",\"ppm\":" << o.ppm << ",\"elevation\":" << o.elevation
         << ",\"pivot_xy\":[" << o.pivot->x << ',' << o.pivot->y << ']';
    writeMapMetadata(json, o, source);
    json << ",\"directions\":[";
    for (size_t i = 0; i < directions.size(); ++i) {
        if (i) json << ',';
        writeDirection(json, directions[i], i);
    }
    json << "],\"root_motion\":[";
    bool firstAudit = true;
    for (size_t i = 0; i < batch.clips.size(); ++i) {
        const int index = batch.clips[i].index;
        if (index < 0) continue;
        if (!firstAudit) json << ',';
        firstAudit = false;
        writeClipAudit(json, asset, animations.data[index], info[index], index);
    }
    json << "],\"frames\":[";
    renderBatchFrames(json, batch, asset, animations, info, directions, shader, maps, target,
                      batch.bladeRegions.empty() ? nullptr : &blade);
    const std::chrono::duration<double> elapsed = std::chrono::steady_clock::now() - start;
    json << "\n],\"bake_seconds\":" << elapsed.count() << "}\n";
    writeJson(batch.base / "batch_result.json", json);
}

void verifyDepthRoundtrip(const fs::path &path) {
    const Window window;
    const auto name = path.u8string();
    struct Images {
        Image source, gpu{};
        ~Images() { UnloadImage(source); UnloadImage(gpu); }
    } images{LoadImage(name.c_str())};
    require(IsImageValid(images.source) && images.source.format == PIXELFORMAT_UNCOMPRESSED_R8G8B8A8,
            "Expected an RGBA8 depth PNG");
    struct TextureUpload {
        Texture texture;
        ~TextureUpload() { UnloadTexture(texture); }
    } upload{LoadTexture(name.c_str())};
    const auto &texture = upload.texture;
    require(IsTextureValid(texture) && texture.format == PIXELFORMAT_UNCOMPRESSED_R8G8B8A8 &&
            texture.mipmaps == 1, "Expected an RGBA8 depth texture without mipmaps");
    SetTextureFilter(texture, TEXTURE_FILTER_POINT);
    SetTextureWrap(texture, TEXTURE_WRAP_CLAMP);
    images.gpu = LoadImageFromTexture(texture);
    require(IsImageValid(images.gpu) && images.gpu.format == images.source.format &&
            images.gpu.width == images.source.width && images.gpu.height == images.source.height,
            "Depth texture GPU readback failed");
    const auto count = static_cast<size_t>(images.source.width) * images.source.height;
    require(std::memcmp(images.source.data, images.gpu.data, count * sizeof(Color)) == 0,
            "Depth PNG channels changed during raylib GPU upload/readback");
    std::cout << "RGBA8 GPU round-trip: " << count << " pixels bit-exact, SHA-256 "
              << sha256(images.gpu.data, count * sizeof(Color)) << '\n';
}

}  // namespace

int spriteBakerMain(int argc, wchar_t **argv) {
    if (argc == 2 && std::wstring(argv[1]) == L"--help") {
        std::cout << "sprite_baker --model file.glb --out directory [--mode unlit|cel|all]\n"
                     "  [--width W --height H --ppm P --pivot X,Y --elevation E --yaws A,B,...]\n"
                     "  [--clip bind|name|index [--frame N | --anim-frac 0..1 | --time SEC] [--exact-skinning]]\n"
                     "  [--supersample N --shader-dir directory --light-space camera|world]\n"
                     "  [--maps cel,albedo,normal,depth --depth-near 4 --depth-far 12 --ao-baked bakedColor|none]\n"
                     "sprite_baker --inspect-clips --model file.glb --out clips.json\n"
                     "sprite_baker --batch-spec spec.json\n"
                     "sprite_baker --verify-depth-roundtrip depth.png\n";
        return 0;
    }
    try {
        if (argc == 3 && std::wstring_view(argv[1]) == L"--batch-spec") {
            bakeBatch(argv[2]);
        } else if (argc == 3 && std::wstring_view(argv[1]) == L"--verify-depth-roundtrip") {
            verifyDepthRoundtrip(argv[2]);
        } else {
            const auto options = parse(argc, argv);
            if (options.inspect) inspectClips(options);
            else bake(options);
        }
        return 0;
    } catch (const std::exception &error) {
        std::cerr << "sprite_baker: " << error.what() << '\n';
        return 1;
    }
}

#ifndef SPRITE_BAKER_LIBRARY
int wmain(int argc, wchar_t **argv) {
    return spriteBakerMain(argc, argv);
}
#endif
