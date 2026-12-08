// 視点と連続時間スキニングはベイカーと共有する。
#define SPRITE_BAKER_LIBRARY
#include "sprite_baker.cpp"
#include <set>

namespace {

constexpr int pointShadowTextureSlot = 15;

std::string readText(const fs::path &path) {
    std::ifstream file(path, std::ios::binary);
    require(bool(file), "Cannot read " + path.u8string());
    return {std::istreambuf_iterator<char>(file), {}};
}

Shader loadRelightShader(const fs::path &directory, bool reference) {
    auto fragment = readText(directory / (reference ? "voxel_relight_ref.fs" : "sprite_relight.fs"));
    const std::string directive = "#include \"relight_lighting.glsl\"";
    const auto offset = fragment.find(directive);
    require(offset != std::string::npos, "Missing shared relight shader include");
    fragment.replace(offset, directive.size(), readText(directory / "relight_lighting.glsl"));
    const auto vertex = reference ? readText(directory / "sprite_bake.vs") : std::string{};
    return LoadShaderFromMemory(reference ? vertex.c_str() : nullptr, fragment.c_str());
}

struct ScreenShader {
    Shader shader;
    explicit ScreenShader(const fs::path &directory) : shader(loadRelightShader(directory, false)) {
        require(shader.id != rlGetShaderIdDefault() && IsShaderValid(shader),
                "Sprite relight shader compilation failed");
    }
    ~ScreenShader() { UnloadShader(shader); }
};

struct Upload {
    Texture texture;
    explicit Upload(const fs::path &path) : texture(LoadTexture(path.u8string().c_str())) {
        require(IsTextureValid(texture), "Invalid texture: " + path.u8string());
        SetTextureFilter(texture, TEXTURE_FILTER_POINT);
        SetTextureWrap(texture, TEXTURE_WRAP_CLAMP);
    }
    ~Upload() { UnloadTexture(texture); }
};

struct RgbaImage {
    Image image;
    explicit RgbaImage(Image loaded) : image(loaded) {
        require(IsImageValid(image), "RGBA image load or readback failed");
        ImageFormat(&image, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8);
    }
    ~RgbaImage() { UnloadImage(image); }
};

struct ModelSource {
    SourceGlb source;
    std::vector<ClipInfo> info;
    Asset asset;
    Animations animations;
    Matrix baseTransform;
    ModelSource(const fs::path &path, const BakeShader &shader) :
        source(path), info(clipInfo(source)), asset(path), animations(path), baseTransform(asset.model.transform) {
        asset.prepare();
        validateClips(asset, animations, info);
        bindSkinAttributes(asset, shader);
    }
};

template<typename T>
void uniform(Shader shader, const char *name, const T &value, int type) {
    const int location = GetShaderLocation(shader, name);
    require(location >= 0, std::string("Missing relight shader uniform: ") + name);
    SetShaderValue(shader, location, &value, type);
}

float optionalFloat(const Json &json, const char *key, float fallback) {
    const auto value = json.find(key);
    return value ? value->asFloat() : fallback;
}

Vector3 optionalVector(const Json &json, const char *key, Vector3 fallback) {
    const auto value = json.find(key);
    return value ? jsonVector(*value) : fallback;
}

bool optionalFlag(const Json &json, const char *key) {
    return json.find(key) && json.field(key, Json::Bool).boolean;
}

bool nonnegative(Vector3 value) {
    return value.x >= 0 && value.y >= 0 && value.z >= 0;
}

struct Lighting {
    int model = 2, pointCount = 0;
    Vector3 direction, color, ambient;
    std::array<Vector4, 4> posRadius{}, colorPower{};

    explicit Lighting(const Json &job) {
        if (job.find("shading")) {
            const auto &mode = job.field("shading", Json::String).string;
            const std::array<std::string_view, 4> modes{"lambert", "hemi", "cel3", "unlit"};
            const auto selected = std::find(modes.begin(), modes.end(), mode);
            require(selected != modes.end(), "Invalid shading model");
            model = static_cast<int>(selected - modes.begin());
        }
        direction = optionalVector(job, "dir_light", keyLight);
        const float length = Vector3Length(direction);
        require(length > 0 && std::isfinite(length), "Directional light must be nonzero and finite");
        direction = Vector3Scale(direction, 1 / length);
        color = optionalVector(job, "dir_color", {1, 1, 1});
        ambient = optionalVector(job, "ambient", {.28f, .28f, .28f});
        require(nonnegative(color) && nonnegative(ambient), "Invalid directional light color or ambient");
        if (!job.find("point_lights")) return;
        const auto &points = job.field("point_lights", Json::Array).array;
        require(points.size() <= posRadius.size(), "At most four point lights are supported");
        pointCount = static_cast<int>(points.size());
        for (size_t i = 0; i < points.size(); ++i) {
            const auto &point = points[i];
            const auto position = jsonVector(point.field("pos_world", Json::Array));
            const auto rgb = jsonVector(point.field("color", Json::Array));
            const auto radius = point.field("radius", Json::Number).asFloat();
            const auto intensity = point.field("intensity", Json::Number).asFloat();
            require(radius > 0 && intensity >= 0 && nonnegative(rgb), "Invalid point light");
            posRadius[i] = {position.x, position.y, position.z, radius};
            colorPower[i] = {rgb.x, rgb.y, rgb.z, intensity};
        }
    }

    void bind(Shader shader) const {
        uniform(shader, "shadingModel", model, SHADER_UNIFORM_INT);
        uniform(shader, "dirLight", direction, SHADER_UNIFORM_VEC3);
        uniform(shader, "dirColor", color, SHADER_UNIFORM_VEC3);
        uniform(shader, "ambient", ambient, SHADER_UNIFORM_VEC3);
        uniform(shader, "pointCount", pointCount, SHADER_UNIFORM_INT);
        if (pointCount == 0) return;
        SetShaderValueV(shader, GetShaderLocation(shader, "pointPositionRadius"), posRadius.data(),
                        SHADER_UNIFORM_VEC4, pointCount);
        SetShaderValueV(shader, GetShaderLocation(shader, "pointColorIntensity"), colorPower.data(),
                        SHADER_UNIFORM_VEC4, pointCount);
    }
};

struct Cell {
    int x, y, width, height;
    Rectangle rect() const {
        return {static_cast<float>(x), static_cast<float>(y),
                static_cast<float>(width), static_cast<float>(height)};
    }
};

// 透明な穴は墨線で埋めず、矩形外へ 4 近傍で到達できる画素を塗る。
std::vector<unsigned char> exteriorCoverage(const RgbaImage &source, Cell cell, bool flip) {
    const auto *pixels = static_cast<const Color *>(source.image.data);
    const auto width = static_cast<size_t>(cell.width), height = static_cast<size_t>(cell.height);
    std::vector<unsigned char> mask(width * height);
    std::vector<size_t> queue;
    const auto visit = [&](size_t index) {
        const auto y = index / width;
        const auto row = cell.y + (flip ? height - 1 - y : y);
        const auto col = cell.x + index % width;
        if (mask[index] || pixels[row * source.image.width + col].a >= 128) return;
        mask[index] = 255;
        queue.push_back(index);
    };
    for (size_t x = 0; x < width; ++x) {
        visit(x);
        visit((height - 1) * width + x);
    }
    for (size_t y = 1; y + 1 < height; ++y) {
        visit(y * width);
        visit(y * width + width - 1);
    }
    for (size_t i = 0; i < queue.size(); ++i) {
        const auto index = queue[i], x = index % width, y = index / width;
        if (x > 0) visit(index - 1);
        if (x + 1 < width) visit(index + 1);
        if (y > 0) visit(index - width);
        if (y + 1 < height) visit(index + width);
    }
    return mask;
}

struct MaskTexture {
    Texture texture;
    explicit MaskTexture(Cell cell, std::vector<unsigned char> &mask)
        : texture(LoadTextureFromImage({mask.data(), cell.width, cell.height, 1,
                                        PIXELFORMAT_UNCOMPRESSED_GRAYSCALE})) {
        require(IsTextureValid(texture), "Exterior texture upload failed");
        SetTextureFilter(texture, TEXTURE_FILTER_POINT);
        SetTextureWrap(texture, TEXTURE_WRAP_CLAMP);
    }
    ~MaskTexture() { UnloadTexture(texture); }
};

Cell cellOf(const Json &job, Texture texture) {
    Cell cell{0, 0, texture.width, texture.height};
    if (job.find("rect")) {
        const auto &rect = job.field("rect", Json::Array).array;
        require(rect.size() == 4, "Expected rect [x,y,w,h]");
        cell = {rect[0].asInt(), rect[1].asInt(), rect[2].asInt(), rect[3].asInt()};
    }
    require(cell.x >= 0 && cell.y >= 0 && cell.width > 0 && cell.height > 0 &&
            cell.x <= texture.width - cell.width && cell.y <= texture.height - cell.height,
            "Cell rect exceeds the atlas");
    return cell;
}

Options projectionOf(const Json &job, Cell cell) {
    Options options;
    options.width = cell.width;
    options.height = cell.height;
    options.ppm = optionalFloat(job, "ppm", 41.625f);
    options.elevation = optionalFloat(job, "elevation", 30);
    options.depthNear = optionalFloat(job, "depth_near", 4);
    options.depthFar = optionalFloat(job, "depth_far", 12);
    require(options.ppm > 0 && options.elevation > -90 && options.elevation < 90 &&
            options.depthNear >= 0 && options.depthNear < options.depthFar, "Invalid camera or depth range");
    options.pivot = Vector2{(cell.width - 1) * .5f, (cell.height - 1) * .5f};
    if (job.find("pivot_xy")) {
        const auto &pair = job.field("pivot_xy", Json::Array).array;
        require(pair.size() == 2, "Expected pivot_xy [x,y]");
        options.pivot = Vector2{pair[0].asFloat(), pair[1].asFloat()};
    }
    return options;
}

Pose referencePose(ModelSource &model, const Json &job, float yaw) {
    model.asset.model.transform = model.baseTransform;
    const auto name = job.find("clip") ? job.field("clip", Json::String).string : "bind";
    if (name == "bind") return {};
    const auto time = job.field("time_sec", Json::Number).number;
    const int index = findClip(model.animations, name, [&](int i) { return model.info[i].name.c_str(); });
    require(index >= 0, "Invalid reference clip: " + name);
    validateTime(model.info[index], time);
    BatchSpec batch;
    readDirectionOverrides(job, batch);
    if (const auto edit = batch.overrides.find({name, yaw}); edit != batch.overrides.end()) {
        auto &override = edit->second;
        validateTime(model.info[index], override.envelope.back());
        for (const auto &[bone, angles] : override.namedBones)
            override.bones.emplace_back(findBone(model.asset.model, bone), angles);
        const auto depth = [&](int i) {
            int count = 0;
            for (; i >= 0; i = model.asset.model.bones[i].parent) ++count;
            return count;
        };
        std::stable_sort(override.bones.begin(), override.bones.end(),
                         [&](const auto &a, const auto &b) { return depth(a.first) < depth(b.first); });
    }
    const BatchClip clip{name, {}, {}, index};
    BatchPose sampler{batch, model.asset, model.animations.data[index], clip,
                      model.info[index], model.baseTransform};
    sampler.sample(time, yaw);
    return sampler.pose;
}

Vector3 weaponTip(const ModelSource &model, const Pose &pose, const Json &anchor) {
    const auto &asset = model.asset.model;
    const int bone = findBone(asset, anchor.field("bone", Json::String).string);
    const auto axis = jsonVector(anchor.field("axis", Json::Array));
    const auto minimum = anchor.field("min_projection", Json::Number).asFloat();
    const auto maximum = anchor.field("max_projection", Json::Number).asFloat();
    const auto points = posedVertices(asset, pose);
    float tip = -std::numeric_limits<float>::infinity();
    Vector3 total{};
    size_t offset = 0;
    int count = 0;
    for (int i = 0; i < asset.meshCount; ++i) {
        const auto &mesh = asset.meshes[i];
        for (int v = 0; v < mesh.vertexCount; ++v, ++offset) {
            if (!mesh.boneIds || mesh.boneIds[4 * v] != bone || mesh.boneWeights[4 * v] < .99f) continue;
            const auto p = mesh.vertices + 3 * v;
            const float projection = Vector3DotProduct({p[0], p[1], p[2]}, axis);
            if (projection < minimum || projection > maximum || projection < tip - 1e-5f) continue;
            if (projection > tip + 1e-5f) {
                tip = projection;
                total = {};
                count = 0;
            }
            total = Vector3Add(total, points[offset]);
            ++count;
        }
    }
    require(count > 0, "Weapon tip region contains no rigid vertices");
    return Vector3Scale(total, 1.f / static_cast<float>(count));
}

void saveTarget(const Target &target, const fs::path &path) {
    struct Readback {
        Image image;
        ~Readback() { UnloadImage(image); }
    } readback{LoadImageFromTexture(target.texture.texture)};
    require(IsImageValid(readback.image), "Framebuffer readback failed");
    ImageFlipVertical(&readback.image);
    fs::create_directories(path.parent_path());
    require(ExportImage(readback.image, path.u8string().c_str()), "Cannot save " + path.u8string());
    declareSrgb(path);
}

void screenPass(Shader shader, const Target &target, Texture color, Cell cell, bool outline,
                bool smooth, bool reference, Texture outside, Texture normal = {}, Texture depth = {}) {
    BeginTextureMode(target.texture);
    prepareOpaquePass();
    rlDisableDepthTest();
    rlDisableBackfaceCulling();
    ClearBackground(BLANK);
    uniform(shader, "cellRect", cell.rect(), SHADER_UNIFORM_VEC4);
    uniform(shader, "ink", static_cast<int>(outline), SHADER_UNIFORM_INT);
    uniform(shader, "celSmooth", static_cast<int>(smooth), SHADER_UNIFORM_INT);
    uniform(shader, "referenceInkPass", static_cast<int>(reference), SHADER_UNIFORM_INT);
    BeginShaderMode(shader);
    if (outline) SetShaderValueTexture(shader, GetShaderLocation(shader, "outsideTex"), outside);
    if (!reference) {
        SetShaderValueTexture(shader, GetShaderLocation(shader, "normalTex"), normal);
        SetShaderValueTexture(shader, GetShaderLocation(shader, "depthTex"), depth);
    }
    DrawTexturePro(color, {0, 0, 1, 1}, {0, 0, static_cast<float>(cell.width),
                   static_cast<float>(cell.height)}, {}, 0, WHITE);
    EndShaderMode();
    EndTextureMode();
}

void drawSurface(const Target &target, const Camera3D &camera, const Model &model, const Pose &pose,
                 const BakeShader &shader) {
    BeginTextureMode(target.texture);
    prepareOpaquePass();
    ClearBackground(BLANK);
    BeginMode3D(camera);
    for (int i = 0; i < model.meshCount; ++i) {
        const auto &mesh = model.meshes[i];
        const int skinned = pose.index >= 0 && mesh.boneIds ? 1 : 0;
        SetShaderValue(shader.shader, shader.skin, &skinned, SHADER_UNIFORM_INT);
        auto material = model.materials[model.meshMaterial[i]];
        material.shader = shader.shader;
        DrawMesh(mesh, material, model.transform);
    }
    EndMode3D();
    EndTextureMode();
}

class Renderer {
    ScreenShader screen;
    std::optional<BakeShader> reference, shadowDepth;
    std::optional<Target> pointShadow;
    const fs::path directory;
    const GpuInfo gpu;
    std::map<fs::path, Upload> uploads;
    std::map<fs::path, RgbaImage> colorImages;
    std::map<fs::path, ModelSource> models;
    std::map<std::pair<int, int>, Target> targets, references;

    void renderSprite(const Json &job, const Target &target, Texture color, Texture normal, Texture depth,
                      Cell cell, const View &view, const Options &options, const Lighting &lighting,
                      const fs::path &colorPath) {
        const auto shader = screen.shader;
        lighting.bind(shader);
        uniform(shader, "camRight", view.right, SHADER_UNIFORM_VEC3);
        uniform(shader, "camUp", view.up, SHADER_UNIFORM_VEC3);
        uniform(shader, "camForward", view.forward, SHADER_UNIFORM_VEC3);
        uniform(shader, "camPosition", view.camera.position, SHADER_UNIFORM_VEC3);
        uniform(shader, "ppm", options.ppm, SHADER_UNIFORM_FLOAT);
        uniform(shader, "depthNear", options.depthNear, SHADER_UNIFORM_FLOAT);
        uniform(shader, "depthFar", options.depthFar, SHADER_UNIFORM_FLOAT);
        const bool ink = optionalFlag(job, "outline");
        std::optional<MaskTexture> outside;
        if (ink) {
            auto image = colorImages.find(colorPath);
            if (image == colorImages.end())
                image = colorImages.try_emplace(colorPath, LoadImage(colorPath.u8string().c_str())).first;
            auto mask = exteriorCoverage(image->second, cell, false);
            outside.emplace(cell, mask);
        }
        screenPass(shader, target, color, cell, ink, optionalFlag(job, "cel_smooth"), false,
                   outside ? outside->texture : Texture{}, normal, depth);
    }

    void renderReference(const Json &job, const fs::path &base, const Target &target, ModelSource &model,
                         const Pose &pose, std::pair<int, int> size, const Options &options, float yaw,
                         const Lighting &lighting) {
        const auto view = makeView(options, yawRadians(optionalFloat(job, "reference_yaw", yaw)));
        const bool ink = optionalFlag(job, "outline");
        const auto &surface = ink ? references.try_emplace(size, size.first, size.second).first->second : target;
        const auto shader = reference->shader;
        const int shadow = optionalFlag(job, "reference_point_shadow") ? 1 : 0;
        lighting.bind(shader);
        uniform(shader, "pointShadowEnabled", shadow, SHADER_UNIFORM_INT);
        if (shadow) {
            require(lighting.pointCount > 0, "Reference shadow audit requires a point light");
            bindPointShadow(job, model.asset.model, pose, lighting.posRadius[0], shader);
        }
        drawSurface(surface, view.camera, model.asset.model, pose, *reference);
        if (shadow) {
            rlActiveTextureSlot(pointShadowTextureSlot);
            rlDisableTexture();
            rlActiveTextureSlot(0);
        }
        if (ink) {
            const Cell cell{0, 0, size.first, size.second};
            const RgbaImage image(LoadImageFromTexture(surface.texture.texture));
            auto mask = exteriorCoverage(image, cell, true);
            const MaskTexture outside(cell, mask);
            screenPass(screen.shader, target, surface.texture.texture, cell, true, false, true, outside.texture);
        }
        saveTarget(target, specPath(base, job.field("reference_out", Json::String).string));
    }

    void bindPointShadow(const Json &job, const Model &model, const Pose &pose, Vector4 point, Shader shader) {
        // 検証用の光源視点。対象を収める透視投影で、視点から隠れる遮蔽物もラスタライズする。
        if (!pointShadow) {
            pointShadow.emplace(512, 512);
            shadowDepth.emplace(directory, "depth");
        }
        const Vector3 position{point.x, point.y, point.z};
        const Vector3 target = optionalVector(job, "shadow_target", {0, 1, 0});
        const auto forward = Vector3Normalize(Vector3Subtract(target, position));
        require(Vector3LengthSqr(forward) > 0 && std::abs(forward.y) < .999f,
                "Invalid point shadow camera");
        const Camera3D camera{position, target, worldUp, 110, CAMERA_PERSPECTIVE};
        const float depthNear = 0;
        const auto depth = shadowDepth->shader;
        SetShaderValue(depth, shadowDepth->position, &position, SHADER_UNIFORM_VEC3);
        SetShaderValue(depth, shadowDepth->forward, &forward, SHADER_UNIFORM_VEC3);
        SetShaderValue(depth, shadowDepth->nearDepth, &depthNear, SHADER_UNIFORM_FLOAT);
        SetShaderValue(depth, shadowDepth->farDepth, &point.w, SHADER_UNIFORM_FLOAT);
        drawSurface(*pointShadow, camera, model, pose, *shadowDepth);
        const auto projection = MatrixPerspective(camera.fovy * radiansPerDegree, 1,
                                                  rlGetCullDistanceNear(), rlGetCullDistanceFar());
        const auto viewProjection = MatrixMultiply(GetCameraMatrix(camera), projection);
        SetShaderValueMatrix(shader, GetShaderLocation(shader, "pointShadowProjection"), viewProjection);
        uniform(shader, "pointShadowForward", forward, SHADER_UNIFORM_VEC3);
        uniform(shader, "pointShadowMap", pointShadowTextureSlot, SHADER_UNIFORM_INT);
        rlActiveTextureSlot(pointShadowTextureSlot);
        rlEnableTexture(pointShadow->texture.texture.id);
        rlActiveTextureSlot(0);
    }

public:
    explicit Renderer(const fs::path &shaders) : screen(shaders), directory(shaders) {}

    void run(const Json &job, const fs::path &base, std::ostream &positions) {
        const auto output = specPath(base, job.field("out", Json::String).string);
        if (job.find("reference_out"))
            require(output != specPath(base, job.field("reference_out", Json::String).string),
                    "Sprite and reference output paths must differ");
        const auto texture = [&](const char *name) {
            const auto path = specPath(base, job.field(name, Json::String).string);
            require(fs::is_regular_file(path), "Missing map: " + path.u8string());
            return uploads.try_emplace(path, path).first->second.texture;
        };
        const auto color = texture("color");
        const auto normal = texture("normal");
        const auto depth = texture("depth");
        require(color.width == normal.width && color.width == depth.width &&
                color.height == normal.height && color.height == depth.height, "Map dimensions must match");
        const auto cell = cellOf(job, color);
        const auto options = projectionOf(job, cell);
        gpu.checkCanvas(options);
        const float yaw = optionalFloat(job, "yaw", 0);
        const auto size = std::make_pair(cell.width, cell.height);
        const auto &target = targets.try_emplace(size, cell.width, cell.height).first->second;
        Lighting lighting(job);
        ModelSource *model = nullptr;
        Pose pose;
        if (job.find("reference_out")) {
            if (!reference) reference.emplace(loadRelightShader(directory, true), "reference");
            const auto path = specPath(base, job.field("model", Json::String).string);
            model = &models.try_emplace(path, path, *reference).first->second;
            pose = referencePose(*model, job, yaw);
        }
        if (job.find("weapon_light_anchor")) {
            require(model && lighting.pointCount > 0, "Weapon light anchor requires a model and point light");
            auto &point = lighting.posRadius[0];
            const auto tip = weaponTip(*model, pose, job.field("weapon_light_anchor", Json::Object));
            point.x += tip.x;
            point.y += tip.y;
            point.z += tip.z;
        }
        renderSprite(job, target, color, normal, depth, cell, makeView(options, yawRadians(yaw)), options,
                     lighting, specPath(base, job.field("color", Json::String).string));
        saveTarget(target, output);
        if (model) renderReference(job, base, target, *model, pose, size, options, yaw, lighting);
        positions << '[';
        for (int i = 0; i < lighting.pointCount; ++i) {
            if (i) positions << ',';
            const auto &p = lighting.posRadius[i];
            positions << Vector3{p.x, p.y, p.z};
        }
        positions << ']';
    }
};

Json cliJob(int argc, wchar_t **argv) {
    Json job(Json::Object);
    for (int i = 1; i < argc; ++i) {
        const auto key = fs::path(argv[i]).u8string();
        require(key.rfind("--", 0) == 0, "Expected an option");
        std::string field = key.substr(2);
        std::replace(field.begin(), field.end(), '-', '_');
        Json value;
        if (field == "outline" || field == "cel_smooth") {
            value.kind = Json::Bool;
            value.boolean = true;
        } else {
            require(++i < argc, "Missing value for " + key);
            const auto argument = fs::path(argv[i]).u8string();
            const std::set<std::string> strings{"color", "normal", "depth", "out", "model", "clip",
                                                "reference_out", "shading", "shader_dir"};
            const std::set<std::string> numbers{"yaw", "reference_yaw", "elevation", "ppm",
                                                "depth_near", "depth_far", "time_sec"};
            const std::set<std::string> arrays{"rect", "pivot_xy", "dir_light", "dir_color", "ambient"};
            if (strings.count(field)) {
                value.kind = Json::String;
                value.string = argument;
            } else if (numbers.count(field)) {
                value = JsonReader(argument).parse();
            } else if (arrays.count(field)) {
                value = JsonReader("[" + argument + "]").parse();
            } else if (field == "point_lights" || field == "direction_overrides") {
                value = JsonReader(argument).parse();
            } else {
                throw std::runtime_error("Unknown option: " + key);
            }
        }
        require(job.object.emplace(field, std::move(value)).second, "Duplicate option: " + key);
    }
    return job;
}

} // namespace

int wmain(int argc, wchar_t **argv) {
    if (argc == 2 && std::wstring_view(argv[1]) == L"--help") {
        std::cout << "sprite_relight --relight-spec batch.json\n"
                     "sprite_relight --color color.png --normal normal.png --depth depth.png --out lit.png\n"
                     "  [--rect x,y,w,h] [--pivot-xy x,y] [--ppm P --elevation E --yaw Y]\n"
                     "  [--shading lambert|hemi|cel3|unlit] [--outline] [--cel-smooth]\n"
                     "  [--model file.glb --clip name --time-sec T --reference-out direct.png]\n";
        return 0;
    }
    try {
        fs::path base = fs::current_path();
        Json spec;
        std::vector<Json> jobs;
        if (argc == 3 && std::wstring_view(argv[1]) == L"--relight-spec") {
            const fs::path path = fs::absolute(argv[2]);
            base = path.parent_path();
            spec = JsonReader(readText(path)).parse();
            jobs = spec.field("jobs", Json::Array).array;
        } else {
            spec = cliJob(argc, argv);
            jobs.push_back(spec);
        }
        require(!jobs.empty(), "Relight jobs must not be empty");
        const auto shaders = shaderDirectory(spec.find("shader_dir") ?
            specPath(base, spec.field("shader_dir", Json::String).string) : fs::path{});
        const Window window;
        Renderer renderer(shaders);
        std::ostringstream positions;
        positions << std::setprecision(10) << "{\"gpu_info\":" << GpuInfo{} << ",\"point_positions\":[";
        for (size_t i = 0; i < jobs.size(); ++i) {
            if (i) positions << ',';
            renderer.run(jobs[i], base, positions);
        }
        positions << "]}\n";
        if (spec.find("result_out"))
            writeJson(specPath(base, spec.field("result_out", Json::String).string), positions);
        return 0;
    } catch (const std::exception &error) {
        std::cerr << "sprite_relight: " << error.what() << '\n';
        return 1;
    }
}
