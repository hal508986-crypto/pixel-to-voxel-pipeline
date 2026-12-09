#pragma once

#include "envfx_loader.h"
#include "voxel_instancing.h"

#include <cassert>
#include <memory>
#include <tuple>

namespace envfx {

enum class ChestCmd { Open, Close, Toggle, Seek };
struct ChestCommand {
    double t = 0;
    ChestCmd cmd{};
    double seek_t = 0;
};

struct PoseSample {
    ChestState state{};
    double time = 0;
    float alpha = 1;
    std::shared_ptr<const PoseSample> from;
};

struct ChestSample {
    ChestState state{};
    const char* clipName = ClipNames[0];
    double clipTime = 0;
    uint64_t openSeq = 0;
    double eventOriginTime = 0;
    const char* blendFromClip = nullptr;
    double blendFromTime = 0;
    float blendAlpha = 1;
    PoseSample pose;
};

struct ChestInterval {
    ChestState state{};
    double start = 0, origin = 0, end = 0;
    uint64_t openSeq = 0;
    bool seek = false, naturalEnd = false;
    std::shared_ptr<const PoseSample> blendFrom;
};

inline bool Moving(ChestState state) {
    return state == ChestState::Opening || state == ChestState::Closing;
}

inline PoseSample ChestPose(const ChestInterval& phase, double time) {
    const auto duration = ClipDurations[static_cast<size_t>(phase.state)];
    double t = std::clamp(time - phase.origin, 0.0, duration);
    if (phase.state == ChestState::Closed || phase.state == ChestState::Opened) t = 0;
    const float alpha = static_cast<float>(std::clamp((time - phase.start) / 0.12, 0.0, 1.0));
    const float eased = alpha * alpha * (3 - 2 * alpha);
    return {phase.state, t, phase.blendFrom ? eased : 1.0f, alpha < 1 ? phase.blendFrom : nullptr};
}

// 同時刻のコマンドは入力順。Seek は現在のクリップ時刻を基準に評価を再開する。
inline ChestSample SampleChestState(const std::vector<ChestCommand>& log, double now,
                                  std::vector<ChestInterval>* intervals = nullptr) {
    if (intervals) intervals->clear();
    ChestInterval phase;
    const auto finish = [&](double time, bool natural = false) {
        phase.end = time;
        phase.naturalEnd = natural;
        if (intervals) intervals->push_back(phase);
    };
    const auto advance = [&](double time) {
        if (!Moving(phase.state)) return;
        const double edge = phase.origin + ClipDurations[static_cast<size_t>(phase.state)];
        if (time < edge) return;
        finish(edge, true);
        phase = {phase.state == ChestState::Opening ? ChestState::Opened : ChestState::Closed,
                 edge, edge, 0, phase.openSeq};
    };
    for (const auto& command : log) {
        if (command.t > now) break;
        advance(command.t);
        if (command.cmd == ChestCmd::Seek) {
            if (intervals) intervals->clear();
            phase.start = command.t;
            phase.origin = command.t - std::min(command.seek_t, ClipDurations[static_cast<size_t>(phase.state)]);
            phase.seek = true;
            phase.blendFrom.reset();
            continue;
        }
        const bool openSide = phase.state == ChestState::Opening || phase.state == ChestState::Opened;
        const bool open = command.cmd == ChestCmd::Toggle ? !openSide : command.cmd == ChestCmd::Open;
        if (open == openSide) continue;

        const auto pose = ChestPose(phase, command.t);
        const auto next = open ? ChestState::Opening : ChestState::Closing;
        double offset = 0;
        std::shared_ptr<const PoseSample> blend;
        if (Moving(phase.state)) {
            // 開閉の主動作区間を反転し、バウンドの差は実姿勢のクロスフェードで吸収する。
            const double openness = phase.state == ChestState::Opening
                ? std::clamp((pose.time - 0.14) / 0.24, 0.0, 1.0)
                : std::clamp((0.36 - pose.time) / 0.22, 0.0, 1.0);
            offset = open ? openness * 0.38 : (1 - openness) * 0.36;
            blend = std::make_shared<PoseSample>(pose);
        }
        finish(command.t);
        phase = {next, command.t, command.t - offset, 0, phase.openSeq + uint64_t(open), false, false, std::move(blend)};
    }
    advance(now);
    finish(now);
    auto pose = ChestPose(phase, now);
    return {phase.state, ClipNames[static_cast<size_t>(phase.state)], pose.time,
            phase.openSeq, phase.origin,
            pose.from ? ClipNames[static_cast<size_t>(pose.from->state)] : nullptr,
            pose.from ? pose.from->time : 0.0, pose.alpha, std::move(pose)};
}

inline uint64_t ChestHash(uint64_t x) {
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

inline uint64_t ChestId(const std::string& path, Vector3 p, float yaw) {
    uint64_t hash = 14695981039346656037ULL;
    for (unsigned char c : path) hash = (hash ^ c) * 1099511628211ULL;
    for (float axis : {p.x, p.y, p.z, yaw}) {
        uint32_t bits;
        std::memcpy(&bits, &axis, sizeof(bits));
        hash = ChestHash(hash ^ bits);
    }
    return hash;
}

struct LocalLight {
    Vector3 position{}, color{};
    float power = 0, radius = 0;
};

class EnvFxLightAllocator {
public:
    bool HasLocalLight() const { return nearest[0].power > 0; }

    void Offer(LocalLight light, float distanceSquared) {
        if (light.power <= 0 || distanceSquared > light.radius * light.radius * 16) return;
        for (size_t i = 0; i < nearest.size(); ++i) {
            if (distanceSquared >= distances[i]) continue;
            std::swap(light, nearest[i]);
            std::swap(distanceSquared, distances[i]);
        }
    }

    std::array<LocalLight, 2> Allocate(const std::array<LocalLight, 2>& combat,
                                       const std::array<LocalLight, 2>& cave) {
        std::array<LocalLight, 2> result{};
        size_t slot = 0;
        active = 0;
        for (const auto* group : {&combat, static_cast<const std::array<LocalLight, 2>*>(&nearest), &cave}) {
            for (const auto& light : *group) {
                if (slot == result.size()) return result;
                if (light.power <= 0) continue;
                result[slot++] = light;
                if (group == &nearest) ++active;
            }
        }
        return result;
    }
    int active = 0;

private:
    std::array<LocalLight, 2> nearest{};
    std::array<float, 2> distances{std::numeric_limits<float>::max(), std::numeric_limits<float>::max()};
};

struct Emitter {
    const Event* event = nullptr;
    Vector3 position{};
    double start = 0;
    uint64_t seed = 0;
    bool platinum = false;
    float glowScale = 1;
    Vector3 sprayAxis{};
};

inline float OpenedBreath(float age) {
    return 0.70f + 0.30f * std::sin(age * 3.92699f);
}

inline float OpeningGlowFade(float age, float duration) {
    return std::max(0.0f, std::min(age * 18.0f, 1 - age / duration));
}

class EnvFxParticlePool {
public:
    void Init(size_t limit) {
        cap = limit;
        selected.reserve(cap);
        particles.reserve(cap);
        glows.reserve(cap);
        particleBuf.Reserve(static_cast<int>(cap));
        glowBuf.Reserve(static_cast<int>(cap));
        cube = GenMeshCube(1, 1, 1);
        material = LoadMaterialDefault();
        shader = LoadShaderFromMemory(R"(#version 330
layout(location=0) in vec3 vertexPosition;
in mat4 instanceTransform;
uniform mat4 mvp;
out vec4 tint;
out vec3 local;
void main() {
    local = vertexPosition;
    tint = vec4(instanceTransform[0].w, instanceTransform[1].w,
                instanceTransform[2].w, instanceTransform[3].w);
    vec3 p = mat3(instanceTransform) * vertexPosition + instanceTransform[3].xyz;
    gl_Position = mvp * vec4(p, 1.0);
})", R"(#version 330
in vec4 tint;
in vec3 local;
uniform int glow;
out vec4 finalColor;
void main() {
    float weight = glow != 0 ? pow(clamp(1.0 - 2.0 * length(local.xz), 0.0, 1.0), 2.0) : 1.0;
    finalColor = vec4(clamp(tint.rgb, 0.0, 1.0), clamp(tint.a * weight, 0.0, 1.0));
})");
        shader.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(shader, "instanceTransform");
        glowLoc = GetShaderLocation(shader, "glow");
    }

    void Sample(const std::vector<Emitter>& emitters, double now, double sprayTime,
                const Camera3D& camera, const CameraFrustum& frustum, bool sprayEnabled) {
        selected.clear();
        particles.clear();
        glows.clear();
        sprayCount = 0;
        size_t order = 0;
        for (const auto& emitter : emitters) {
            const auto& e = *emitter.event;
            const bool spray = e.kind == EventKind::Spray;
            const double elapsed = (spray ? sprayTime : now) - emitter.start;
            if (spray && (!sprayEnabled || elapsed < 0 || !SprayVisible(emitter, camera, frustum))) continue;
            const float age = spray ? 0 : static_cast<float>(elapsed);
            if (e.kind == EventKind::Glow) {
                if (glows.size() == cap || !frustum.IntersectsSphere(emitter.position, e.radius)) continue;
                const float remaining = std::max(0.0f, 1 - age / e.duration);
                float fade = OpeningGlowFade(age, e.duration);
                if (e.state == ChestState::Closing) fade = remaining * remaining * (3 - 2 * remaining);
                else if (e.loop) fade = e.state == ChestState::Opened ? OpenedBreath(age)
                    : 0.84f + 0.16f * std::sin(age * 5.0f);
                const float r = e.radius;
                glows.push_back(Pack(emitter.position, {2 * r, 0.035f, 2 * r}, e.color,
                                     fade * e.intensity * emitter.glowScale));
                continue;
            }
            if (!spray && e.kind != EventKind::Burst) continue;
            // バーストごとに開始位置をずらし、黄金の粒子 5 個につき 1 個を白金色にする。
            const size_t platinumOffset = emitter.seed % 5;
            for (size_t i = 0; i < e.count; ++i) {
                const uint64_t seed = ChestHash(emitter.seed ^ ChestHash(i + 1));
                const auto random = [&](uint64_t channel) {
                    return static_cast<float>(ChestHash(seed + channel) >> 40) * (1.0f / 16777216.0f);
                };
                const float life = e.life * (0.76f + 0.24f * random(1));
                const float t = spray ? static_cast<float>(std::fmod(std::fmod(elapsed, e.period) +
                    e.period * (i + random(6)) / e.count, e.period)) : age;
                if (t >= life) continue;
                const float theta = random(2) * 2 * PI;
                const float spread = e.spread * (0.2f + 0.8f * random(3));
                const float wiggle = 0.035f * t * std::sin(t * 11 + theta);
                Vector3 p = Vector3Add(emitter.position, {
                    std::cos(theta) * spread * t + wiggle,
                    e.speed * (0.5f + 0.5f * random(4)) * t + 0.5f * e.gravity * t * t,
                    std::sin(theta) * spread * t - wiggle});
                if (spray) p = Vector3Add(p, Vector3Scale(emitter.sprayAxis, (random(7) - 0.5f) * 0.42f));
                const float fade = 1 - t / life;
                const float size = spray ? e.radius * (0.72f + 0.45f * random(5)) :
                    std::max(std::min(e.radius, 0.030f), e.radius * (0.85f + 0.35f * random(5)) * std::sqrt(fade));
                if (!Finite(p.x) || !Finite(p.y) || !Finite(p.z) || !Finite(size)) continue;
                const bool outside = !frustum.IntersectsSphere(p, size);
                if (spray && (outside || p.y < emitter.position.y - 0.13f)) continue;
                // ワーストの粒子を先頭に置き、選外の粒子でバッファを増やさない。
                const Priority priority{spray, outside, Vector3DistanceSqr(p, camera.position),
                                        -emitter.start, order++};
                if (selected.size() == cap) {
                    if (!(priority < selected.front().priority)) continue;
                    std::pop_heap(selected.begin(), selected.end());
                    selected.pop_back();
                }
                const Vector3 color = emitter.platinum && i % 5 == platinumOffset
                    ? Vector3Lerp(e.color, {1.0f, 0.97f, 0.80f}, 0.8f) : e.color;
                selected.push_back({priority, Pack(p, {size, size, size}, color, fade * e.intensity)});
                std::push_heap(selected.begin(), selected.end());
            }
        }
        std::sort_heap(selected.begin(), selected.end());
        for (const auto& particle : selected) {
            particles.push_back(particle.transform);
            sprayCount += std::get<0>(particle.priority);
        }
        particleBuf.UploadFloat16(particles);
        glowBuf.UploadFloat16(glows);
    }

    int Draw() {
        if ((!particleBuf.Count() && !glowBuf.Count()) || !shader.id || shader.id == rlGetShaderIdDefault()) return 0;
        BeginBlendMode(BLEND_ADDITIVE);
        rlDisableDepthMask();
        InstancedDrawPass pass;
        pass.Begin(shader);
        int draws = 0;
        const int off = 0, on = 1;
        rlSetUniform(glowLoc, &off, SHADER_UNIFORM_INT, 1);
        draws += pass.DrawMeshPersistentCulled(cube, material, particleBuf, nullptr, 0x7f);
        rlSetUniform(glowLoc, &on, SHADER_UNIFORM_INT, 1);
        draws += pass.DrawMeshPersistentCulled(cube, material, glowBuf, nullptr, 0x7f);
        pass.End();
        rlEnableDepthMask();
        EndBlendMode();
        return draws;
    }

    size_t Count() const { return particles.size(); }
    size_t SprayCount() const { return sprayCount; }
    size_t Bytes() const {
        return selected.capacity() * sizeof(Candidate) +
            sizeof(float16) * (particles.capacity() + glows.capacity() + particleBuf.Capacity() + glowBuf.Capacity());
    }
    void Clear() {
        selected.clear();
        particles.clear();
        glows.clear();
        sprayCount = 0;
        particleBuf.UploadFloat16(particles);
        glowBuf.UploadFloat16(glows);
    }
    void Unload() {
        if (cube.vaoId) UnloadMesh(cube);
        if (shader.id && shader.id != rlGetShaderIdDefault()) UnloadShader(shader);
        if (material.maps) UnloadMaterial(material);
        cube = {};
        material = {};
        shader = {};
        particleBuf.Unload();
        glowBuf.Unload();
    }

private:
    static bool SprayVisible(const Emitter& emitter, const Camera3D& camera, const CameraFrustum& frustum) {
        const auto& e = *emitter.event;
        const float reach = 0.3f + (e.spread + e.speed) * e.life + e.radius;
        const float distance = Vector3DistanceSqr(emitter.position, camera.position);
        const bool near = camera.projection == CAMERA_ORTHOGRAPHIC
            ? camera.fovy < e.radius * GetRenderHeight() * 1.2f
            : distance < 24.0f * 24.0f;
        return near && frustum.IntersectsSphere(emitter.position, reach);
    }
    using Priority = std::tuple<bool, bool, float, double, size_t>;
    struct Candidate {
        Priority priority;
        float16 transform;
        bool operator<(const Candidate& other) const { return priority < other.priority; }
    };
    static float16 Pack(Vector3 p, Vector3 size, Vector3 color, float alpha) {
        return {{size.x, 0, 0, color.x, 0, size.y, 0, color.y,
                 0, 0, size.z, color.z, p.x, p.y, p.z, alpha}};
    }
    size_t cap = 0, sprayCount = 0;
    std::vector<Candidate> selected;
    std::vector<float16> particles, glows;
    PersistentInstanceBuffer particleBuf, glowBuf;
    Mesh cube{};
    Material material{};
    Shader shader{};
    int glowLoc = -1;
};

struct ChestDraw {
    int staticCalls = 0, dynamicCalls = 0, visible = 0, duplicates = 0;
    long long triangles = 0;
    int Calls() const { return staticCalls + dynamicCalls; }
};

class ChestSystem {
public:
    enum Route { StaticClosed, StaticOpened, Dynamic, Unassigned };

    bool Add(const std::string& path, Model& model, const ModelAnimation* anims, int animCount,
             AssetSidecar& sidecar, Vector3 position, float yaw, float scale, bool outlined,
             ChestState initial, double initialTime) {
        auto found = assetIndex.find(&model);
        if (found == assetIndex.end()) {
            Asset asset;
            asset.model = &model;
            for (size_t i = 0; i < ClipNames.size(); ++i) {
                const auto clip = std::find_if(anims, anims + animCount, [&](const ModelAnimation& a) {
                    return std::strcmp(a.name, ClipNames[i]) == 0;
                });
                if (clip == anims + animCount || clip->frameCount <= 0 || !clip->framePoses ||
                    clip->boneCount != model.boneCount || !clip->bones) {
                    std::cerr << "[ENVFX WARNING] " << path << ": missing compatible chest animation\n";
                    return false;
                }
                asset.clips[i] = clip;
            }
            for (const auto& anchor : sidecar.anchors) {
                int bone = -1;
                if (anchor.boneLocal) {
                    for (int i = 0; i < model.boneCount; ++i)
                        if (anchor.bone == model.bones[i].name) { bone = i; break; }
                    if (bone < 0) {
                        std::cerr << "[ENVFX WARNING] " << path << ": anchor bone missing in loaded rig\n";
                        return false;
                    }
                }
                asset.anchorBones.push_back(bone);
            }
            asset.sidecar = &sidecar;
            asset.platinumSparks = Path(path).stem() == "chest_royal_gold";
            asset.bounds = MeshSphere(GetModelBoundingBox(model));
            found = assetIndex.emplace(&model, assets.size()).first;
            assets.push_back(std::move(asset));
        }
        Instance instance;
        instance.asset = found->second;
        instance.id = ChestId(path, position, yaw);
        instance.world = MatrixMultiply(MatrixMultiply(MatrixScale(scale, scale, scale), MatrixRotateY(yaw * DEG2RAD)),
                                        MatrixTranslate(position.x, position.y, position.z));
        instance.scale = scale;
        instance.outlined = outlined;
        if (initial == ChestState::Opening) instance.log.push_back({-initialTime, ChestCmd::Open});
        if (initial == ChestState::Opened) instance.log.push_back({-ClipDurations[1] - initialTime, ChestCmd::Open});
        if (initial == ChestState::Closing) {
            instance.log.push_back({-ClipDurations[1] - initialTime, ChestCmd::Open});
            instance.log.push_back({-initialTime, ChestCmd::Close});
        }
        instances.push_back(std::move(instance));
        return true;
    }

    bool Empty() const { return instances.empty(); }
    bool Owns(Model& model) const { return assetIndex.count(&model) != 0; }
    uint64_t Epoch() const { return epoch; }
    size_t ParticleCount() const { return pool.Count(); }
    size_t SprayCount() const { return pool.SprayCount(); }
    bool HasSpray() const { return sprayEmitters != 0; }
    size_t PoolBytes() const { return pool.Bytes(); }
    size_t PoseBytes() const { return poseBytes; }
    // 静的キャッシュ用 GPU インスタンスバッファ（full + culled）の確保容量。
    size_t InstanceBytes() const {
        size_t total = 0;
        for (const auto& asset : assets)
            for (const auto& batch : asset.batches)
                total += (static_cast<size_t>(batch.full.Capacity()) + batch.culled.Capacity()) * sizeof(float16);
        return total;
    }
    int StaticCount() const { return staticCount; }
    int DynamicCount() const { return static_cast<int>(dynamic.size()); }
    int ActiveRigs() const { return activeRigs; }
    int ActiveLights() const { return lightAllocator.active; }
    bool HasLocalLight() const { return lightAllocator.HasLocalLight(); }

    void Init(bool legacyPath, int qualityLevel, uint32_t sceneSeed, float bakeStep, bool enableEffects) {
        legacy = legacyPath;
        effectsEnabled = enableEffects;
        quality = qualityLevel;
        seed = sceneSeed;
        bakeDt = bakeStep;
        if (effectsEnabled) pool.Init(size_t{256} << quality);
    }

    void AddSpray(const AssetSidecar& asset, const std::string& path, Vector3 pos, float yaw, float scale,
                  uint32_t sceneSeed) {
        const Matrix rotation = MatrixRotateY(yaw * DEG2RAD);
        const Vector3 axis = Vector3Transform({scale, 0, 0}, rotation);
        for (const auto& event : asset.events) {
            if (event.kind != EventKind::Spray) continue;
            const Vector3 anchor = Vector3Scale(asset.anchors[event.anchor].position, scale);
            const Vector3 origin = Vector3Add(pos, Vector3Transform(anchor, rotation));
            const uint64_t id = ChestHash(ChestId(path, pos, yaw) ^ sceneSeed ^ event.seedSalt);
            emitters.push_back({&event, origin, event.time, id, false, 1, axis});
            ++sprayEmitters;
        }
    }

    bool LoadScript(const Path& path) {
        if (path.empty()) return true;
        std::ifstream file(path, std::ios::binary | std::ios::ate);
        const auto bytes = file.tellg();
        JsonVal input;
        if (!file || bytes <= 0 || bytes > 1024 * 1024 || !file.seekg(0) ||
            !ReadJson(file, static_cast<size_t>(bytes), input) || !input.IsArray()) return false;
        struct Targeted { ChestCommand command; size_t index; bool all; };
        std::vector<Targeted> parsed;
        constexpr std::array<const char*, 4> commands{"open", "close", "toggle", "seek"};
        for (const auto& row : input.arr) {
            const auto* t = row.Get("t");
            const auto* chest = row.Get("chest");
            const auto* seek = row.Get("seek_t");
            const auto name = row.GetString("cmd");
            const auto cmd = std::find(commands.begin(), commands.end(), name);
            if (!Nonnegative(t) || !chest || cmd == commands.end() ||
                row.obj.size() != 3u + bool(seek) || (name == "seek" ? !Nonnegative(seek) : seek != nullptr)) return false;
            size_t index = 0;
            const bool all = chest->IsString() && chest->str == "all";
            if (!all && !Index(chest, instances.size(), index)) return false;
            parsed.push_back({{t->num, static_cast<ChestCmd>(cmd - commands.begin()), seek ? seek->num : 0}, index, all});
        }
        for (const auto& row : parsed) {
            if (row.all) for (auto& chest : instances) Insert(chest.log, row.command);
            else Insert(instances[row.index].log, row.command);
        }
        return true;
    }

    void ToggleAll(double time) {
        for (auto& chest : instances) Insert(chest.log, {time, ChestCmd::Toggle});
    }

    using PoseFn = void (*)(Model&, const ModelAnimation&, float);
    void Update(double time, PoseFn poseAtTime, bool measure = false) {
        now = time;
        emitters.resize(sprayEmitters);
        staticCount = 0;
        activeRigs = 0;
        if (measure) evaluated.assign(instances.size(), false);
        else evaluated.clear();
        for (size_t i = 0; i < instances.size(); ++i) {
            auto& chest = instances[i];
            chest.sample = SampleChestState(chest.log, time, effectsEnabled ? &intervals : nullptr);
            const auto state = chest.sample.state;
            const auto route = legacy || Moving(state) ? Dynamic : (state == ChestState::Opened ? StaticOpened : StaticClosed);
            if (route != chest.route) Move(i, route, poseAtTime);
            if (effectsEnabled && (!chest.log.empty() || state != ChestState::Closed ||
                HasClosedEvents(assets[chest.asset]))) CollectEmitters(chest);
        }
        for (auto& asset : assets) for (auto& batch : asset.batches) {
            staticCount += static_cast<int>(batch.members.size());
            if (!batch.dirty) continue;
            batch.full.UploadFloat16(batch.matrices);
            batch.dirty = false;
        }
        assert(staticCount + DynamicCount() == instances.size());
    }

    void PrepareLights(Vector3 focus) {
        lightAllocator = {};
        if (quality == 0) return;
        for (const auto& emitter : emitters) {
            const auto& e = *emitter.event;
            if (e.kind != EventKind::Light) continue;
            const float age = static_cast<float>(now - emitter.start);
            const float fade = std::min(age * 18.0f, std::max(0.0f, 1 - age / e.duration));
            lightAllocator.Offer({emitter.position, e.color, e.intensity * fade, e.radius},
                                 Vector3DistanceSqr(focus, emitter.position));
        }
    }

    std::array<LocalLight, 2> Lights(const std::array<LocalLight, 2>& combat, const std::array<LocalLight, 2>& cave) {
        return lightAllocator.Allocate(combat, cave);
    }

    int DrawEffects(const Camera3D& eye, const CameraFrustum& frustum, double sprayTime, bool sprayEnabled) {
        if (!effectsEnabled) return 0;
        pool.Sample(emitters, now, sprayTime, eye, frustum, sprayEnabled);
        return pool.Draw();
    }

    template<class Frustum>
    ChestDraw Draw(const Shader& staticShader, const Shader& skinShader, int skinLoc,
                   const Frustum* frustum, PoseFn poseAtTime, bool trackDuplicates = false) {
        ChestDraw counts;
        if (trackDuplicates) visits.assign(instances.size(), false);
        const auto mark = [&](size_t i) {
            if (trackDuplicates && visits[i]) ++counts.duplicates;
            if (trackDuplicates) visits[i] = true;
            ++counts.visible;
        };
        InstancedDrawPass pass;
        pass.Begin(staticShader);
        for (auto& asset : assets) for (size_t slot = 0; slot < asset.batches.size(); ++slot) {
            auto& batch = asset.batches[slot];
            if (batch.members.empty()) continue;
            const auto& sphere = slot == StaticOpened ? asset.openBounds : asset.bounds;
            batch.visible.clear();
            for (size_t j = 0; j < batch.members.size(); ++j) {
                const auto i = batch.members[j];
                if (frustum && !Visible(instances[i], sphere, *frustum)) continue;
                if (frustum) batch.visible.push_back(batch.matrices[j]);
                mark(i);
            }
            const auto* buffer = &batch.full;
            if (frustum && batch.visible.size() != batch.members.size()) {
                if (batch.visible.empty()) continue;
                batch.culled.UploadFloat16(batch.visible);
                buffer = &batch.culled;
            }
            for (int m = 0; m < asset.model->meshCount; ++m) {
                const Mesh& mesh = slot == StaticOpened ? asset.openMeshes[m] : asset.model->meshes[m];
                const Material& mat = asset.model->materials[asset.model->meshMaterial[m]];
                counts.staticCalls += pass.DrawMeshPersistentCulled(mesh, mat, *buffer, nullptr, 0x7f);
                counts.triangles += static_cast<long long>(mesh.triangleCount) * buffer->Count();
            }
        }
        pass.End();
        const int on = 1;
        if (!dynamic.empty()) SetShaderValue(skinShader, skinLoc, &on, SHADER_UNIFORM_INT);
        for (size_t i : dynamic) {
            auto& chest = instances[i];
            auto& asset = assets[chest.asset];
            if (frustum && !Visible(chest, {asset.bounds.center, asset.bounds.radius * 1.65f}, *frustum)) continue;
            ApplyPose(asset, chest.sample.pose, poseAtTime);
            if (!evaluated.empty() && !evaluated[i]) {
                evaluated[i] = true;
                ++activeRigs;
            }
            mark(i);
            counts.dynamicCalls += asset.model->meshCount;
            counts.triangles += DrawMeshes(chest, asset, skinShader);
        }
        return counts;
    }

    // 輪郭対象（outlined）の宝箱の、ワールド空間の外接球（開いたふたと開閉の姿勢を含めて余裕を持たせる）。
    int OutlinedSpheres(std::vector<std::pair<Vector3, float>>& out) const {
        int count = 0;
        for (const auto& chest : instances) {
            if (!chest.outlined) continue;
            const auto& asset = assets[chest.asset];
            const float radius = std::max(asset.bounds.radius, asset.openBounds.radius) * 1.65f * chest.scale;
            out.emplace_back(Vector3Transform(asset.bounds.center, chest.world), radius);
            ++count;
        }
        return count;
    }

    // onlyOutlined: 輪郭対象の宝箱だけを描く（E5b-O の targets）。false は従来どおり全宝箱（対象外は selected=0 のマスクとして深度だけ書く）。
    // 戻り値は発行した draw call 数。
    int DrawOutline(const Shader& shader, int skinLoc, int selectedLoc, PoseFn poseAtTime, bool onlyOutlined = false) {
        int calls = 0;
        for (auto& chest : instances) {
            if (onlyOutlined && !chest.outlined) continue;
            auto& asset = assets[chest.asset];
            const int skin = chest.route == Dynamic;
            const int selected = chest.outlined;
            SetShaderValue(shader, skinLoc, &skin, SHADER_UNIFORM_INT);
            SetShaderValue(shader, selectedLoc, &selected, SHADER_UNIFORM_INT);
            if (skin) ApplyPose(asset, chest.sample.pose, poseAtTime);
            DrawMeshes(chest, asset, shader);
            calls += asset.model->meshCount;
        }
        return calls;
    }

    void Reset() {
        ++epoch;
        if (effectsEnabled) pool.Clear();
        pool.Unload();
        for (auto& asset : assets) for (auto& mesh : asset.openMeshes) UnloadMesh(mesh);
        assets.clear();
        instances.clear();
        assetIndex.clear();
        visits.clear();
        evaluated.clear();
        dynamic.clear();
        emitters.clear();
        sprayEmitters = 0;
        intervals.clear();
        staticCount = 0;
        poseBytes = 0;
        lightAllocator = {};
    }
    ~ChestSystem() { Reset(); }

private:
    struct Sphere { Vector3 center; float radius; };
    struct StaticBatch {
        std::vector<size_t> members;
        std::vector<float16> matrices, visible;
        PersistentInstanceBuffer full, culled;
        bool dirty = false;
    };
    struct Asset {
        Model* model = nullptr;
        const AssetSidecar* sidecar = nullptr;
        std::array<const ModelAnimation*, 4> clips{};
        std::vector<int> anchorBones;
        Sphere bounds{}, openBounds{};
        std::array<StaticBatch, 2> batches;
        std::vector<Mesh> openMeshes;
        bool platinumSparks = false;
    };
    struct Instance {
        size_t asset = 0, slot = 0;
        uint64_t id = 0;
        Matrix world{};
        float scale = 1;
        bool outlined = false;
        Route route = Unassigned;
        std::vector<ChestCommand> log;
        ChestSample sample;
    };
    std::unordered_map<Model*, size_t> assetIndex;
    std::vector<Asset> assets;
    std::vector<Instance> instances;
    std::vector<size_t> dynamic;
    std::vector<bool> visits;
    std::vector<bool> evaluated;
    std::vector<ChestInterval> intervals;
    std::vector<Emitter> emitters;
    size_t sprayEmitters = 0;
    EnvFxParticlePool pool;
    EnvFxLightAllocator lightAllocator;
    uint64_t epoch = 0;
    uint32_t seed = 1337;
    double now = 0;
    int staticCount = 0, activeRigs = 0, quality = 1;
    size_t poseBytes = 0;
    float bakeDt = 0.017f;
    bool legacy = false, effectsEnabled = false;

    static bool Nonnegative(const JsonVal* value) {
        return value && value->IsNumber() && Finite(value->num) && value->num >= 0;
    }
    static void Insert(std::vector<ChestCommand>& log, ChestCommand command) {
        const auto at = std::upper_bound(log.begin(), log.end(), command.t,
            [](double time, const ChestCommand& other) { return time < other.t; });
        log.insert(at, command);
    }
    static Sphere MeshSphere(BoundingBox box) {
        return {Vector3Scale(Vector3Add(box.min, box.max), 0.5f), Vector3Distance(box.min, box.max) * 0.5f + 0.15f};
    }
    template<class Frustum>
    static bool Visible(const Instance& chest, const Sphere& sphere, const Frustum& frustum) {
        return frustum.IntersectsSphere(Vector3Transform(sphere.center, chest.world), sphere.radius * chest.scale);
    }
    static Transform Blend(Transform a, Transform b, float t) {
        return {Vector3Lerp(a.translation, b.translation, t), QuaternionSlerp(a.rotation, b.rotation, t),
                Vector3Lerp(a.scale, b.scale, t)};
    }
    Transform BonePose(const Asset& asset, const PoseSample& pose, int bone) const {
        const auto& clip = *asset.clips[static_cast<size_t>(pose.state)];
        const float frame = std::clamp(static_cast<float>(pose.time) / bakeDt, 0.0f, float(clip.frameCount - 1));
        const int f0 = std::min(static_cast<int>(frame + 1e-4f), clip.frameCount - 1);
        const int f1 = std::min(f0 + 1, clip.frameCount - 1);
        const float alpha = std::clamp(frame - f0, 0.0f, 1.0f);
        const auto value = alpha < 1e-4f ? clip.framePoses[f0][bone]
            : Blend(clip.framePoses[f0][bone], clip.framePoses[f1][bone], alpha);
        if (!pose.from) return value;
        return Blend(BonePose(asset, *pose.from, bone), value, pose.alpha);
    }
    void ApplyPose(Asset& asset, const PoseSample& pose, PoseFn poseAtTime) {
        const auto& clip = *asset.clips[static_cast<size_t>(pose.state)];
        if (!pose.from) { poseAtTime(*asset.model, clip, static_cast<float>(pose.time)); return; }
        std::vector<Transform> bones(static_cast<size_t>(clip.boneCount));
        for (int b = 0; b < clip.boneCount; ++b) bones[b] = BonePose(asset, pose, b);
        Transform* row = bones.data();
        auto blended = clip;
        blended.frameCount = 1;
        blended.framePoses = &row;
        UpdateModelAnimationBones(*asset.model, blended, 0);
    }
    template<class T>
    T* Copy(const T* data, size_t n) {
        if (!data) return nullptr;
        const auto bytes = static_cast<unsigned>(n * sizeof(T));
        auto* result = static_cast<T*>(MemAlloc(bytes));
        std::memcpy(result, data, bytes);
        poseBytes += bytes;
        return result;
    }
    void BakeOpened(Asset& asset, PoseFn poseAtTime) {
        if (!asset.openMeshes.empty()) return;
        Model& model = *asset.model;
        ApplyPose(asset, {ChestState::Opened}, poseAtTime);
        asset.openMeshes.reserve(model.meshCount);
        for (int m = 0; m < model.meshCount; ++m) {
            const auto& src = model.meshes[m];
            const size_t n = static_cast<size_t>(src.vertexCount);
            Mesh mesh{};
            mesh.vertexCount = src.vertexCount;
            mesh.triangleCount = src.triangleCount;
            mesh.vertices = Copy(src.vertices, n * 3);
            mesh.normals = Copy(src.normals, n * 3);
            mesh.texcoords = Copy(src.texcoords, n * 2);
            mesh.colors = Copy(src.colors, n * 4);
            mesh.indices = Copy(src.indices, static_cast<size_t>(src.triangleCount) * 3);
            for (size_t v = 0; v < n && src.boneIds && src.boneWeights && src.boneMatrices; ++v) {
                const Vector3 p{src.vertices[3 * v], src.vertices[3 * v + 1], src.vertices[3 * v + 2]};
                const Vector3 normal = src.normals ? Vector3{src.normals[3 * v], src.normals[3 * v + 1], src.normals[3 * v + 2]} : Vector3{};
                Vector3 result{}, norm{};
                float weightSum = 0;
                for (size_t j = 0; j < 4; ++j) {
                    const float weight = src.boneWeights[4 * v + j];
                    const int bone = src.boneIds[4 * v + j];
                    if (weight <= 0 || bone >= src.boneCount) continue;
                    const Matrix mat = src.boneMatrices[bone];
                    result = Vector3Add(result, Vector3Scale(Vector3Transform(p, mat), weight));
                    Matrix direction = mat;
                    direction.m12 = direction.m13 = direction.m14 = 0;
                    norm = Vector3Add(norm, Vector3Scale(Vector3Transform(normal, direction), weight));
                    weightSum += weight;
                }
                if (weightSum <= 0) continue;
                mesh.vertices[3 * v] = result.x;
                mesh.vertices[3 * v + 1] = result.y;
                mesh.vertices[3 * v + 2] = result.z;
                if (mesh.normals) {
                    norm = Vector3Normalize(norm);
                    mesh.normals[3 * v] = norm.x;
                    mesh.normals[3 * v + 1] = norm.y;
                    mesh.normals[3 * v + 2] = norm.z;
                }
            }
            UploadMesh(&mesh, false);
            asset.openMeshes.push_back(mesh);
        }
        Model posed = model;
        posed.meshes = asset.openMeshes.data();
        asset.openBounds = MeshSphere(GetModelBoundingBox(posed));
        poseBytes += sizeof(Mesh) * asset.openMeshes.capacity();
    }

    void Move(size_t index, Route route, PoseFn poseAtTime) {
        auto& chest = instances[index];
        auto& asset = assets[chest.asset];
        if (chest.route != Unassigned) {
            auto* batch = chest.route == Dynamic ? nullptr : &asset.batches[chest.route];
            auto& members = batch ? batch->members : dynamic;
            const size_t last = members.back();
            members[chest.slot] = last;
            instances[last].slot = chest.slot;
            members.pop_back();
            if (batch) {
                batch->matrices[chest.slot] = batch->matrices.back();
                batch->matrices.pop_back();
                batch->dirty = true;
            }
        }
        chest.route = route;
        if (route == StaticOpened) BakeOpened(asset, poseAtTime);
        auto* batch = route == Dynamic ? nullptr : &asset.batches[route];
        auto& members = batch ? batch->members : dynamic;
        chest.slot = members.size();
        members.push_back(index);
        if (batch) {
            batch->matrices.push_back(MatrixToFloatV(chest.world));
            batch->dirty = true;
        }
    }

    static long long DrawMeshes(const Instance& chest, const Asset& asset, const Shader& shader) {
        long long triangles = 0;
        for (int m = 0; m < asset.model->meshCount; ++m) {
            const auto& mesh = chest.route == StaticOpened ? asset.openMeshes[m] : asset.model->meshes[m];
            Material material = asset.model->materials[asset.model->meshMaterial[m]];
            material.shader = shader;
            DrawMesh(mesh, material, chest.world);
            triangles += mesh.triangleCount;
        }
        return triangles;
    }

    static bool HasClosedEvents(const Asset& asset) {
        return std::any_of(asset.sidecar->events.begin(), asset.sidecar->events.end(),
            [](const Event& event) { return event.state == ChestState::Closed; });
    }
    Vector3 AnchorPosition(const Instance& chest, const Asset& asset, size_t index, const PoseSample& pose) const {
        Vector3 p = asset.sidecar->anchors[index].position;
        const int bone = asset.anchorBones[index];
        if (bone >= 0) {
            const Transform transform = BonePose(asset, pose, bone);
            p = Vector3Add(Vector3RotateByQuaternion(Vector3Multiply(p, transform.scale), transform.rotation),
                           transform.translation);
        }
        return Vector3Transform(p, chest.world);
    }
    void CollectEmitters(const Instance& chest) {
        const auto& asset = assets[chest.asset];
        const size_t firstPhase = intervals.size() > 1 ? intervals.size() - 2 : 0;
        for (size_t phaseIndex = firstPhase; phaseIndex < intervals.size(); ++phaseIndex) {
            const auto& phase = intervals[phaseIndex];
            const bool current = phaseIndex + 1 == intervals.size();
            // 残存粒子は自然に開き切った直後だけ引き継ぐ。開閉の反転では破棄する。
            const bool justOpened = phase.naturalEnd && phase.state == ChestState::Opening &&
                phaseIndex + 2 == intervals.size() && chest.sample.state == ChestState::Opened;
            for (const auto& event : asset.sidecar->events) {
                if (event.state != phase.state) continue;
                if (event.kind == EventKind::Light && (!current || !Moving(phase.state) || quality == 0)) continue;
                if (!current && !(justOpened && event.kind == EventKind::Burst)) continue;
                const double span = event.kind == EventKind::Burst ? event.life : event.duration;
                const bool closingGlow = event.kind == EventKind::Glow && phase.state == ChestState::Closing;
                const double base = (closingGlow && !phase.seek ? phase.start : phase.origin) + event.time;
                const double end = current ? now : (phase.naturalEnd ? phase.end :
                    std::nextafter(phase.end, -std::numeric_limits<double>::infinity()));
                const double first = phase.seek ? phase.origin : phase.start;
                const auto offer = [&](double start, double cycle) {
                    if (start < first || start > end || now - start >= span) return;
                    const PoseSample pose = event.kind == EventKind::Burst ? ChestPose(phase, start) : chest.sample.pose;
                    const auto cycleSeed = static_cast<uint64_t>(std::fmod(cycle, 4294967296.0));
                    float glowScale = 1;
                    if (closingGlow && phaseIndex > 0) {
                        const auto& previous = intervals[phaseIndex - 1];
                        if (previous.state == ChestState::Opened)
                            glowScale = OpenedBreath(static_cast<float>(phase.start - previous.origin));
                        else if (previous.state == ChestState::Opening) {
                            glowScale = 0;
                            for (const auto& glow : asset.sidecar->events) {
                                if (glow.state != ChestState::Opening || glow.kind != EventKind::Glow) continue;
                                const float age = static_cast<float>(phase.start - previous.origin - glow.time);
                                const float fade = OpeningGlowFade(age, glow.duration);
                                glowScale = event.intensity > 0 ? fade * glow.intensity / event.intensity : 0;
                                break;
                            }
                        }
                    }
                    emitters.push_back({&event, AnchorPosition(chest, asset, event.anchor, pose), start,
                        ChestHash(seed ^ ChestHash(chest.id) ^ ChestHash(phase.openSeq) ^
                                  ChestHash(uint64_t(event.seedSalt) + 0x9e3779b9u) ^ ChestHash(cycleSeed)),
                        asset.platinumSparks && event.kind == EventKind::Burst, glowScale});
                };
                if (event.loop && event.kind == EventKind::Glow) {
                    if (now >= base && (phase.seek || base >= first)) {
                        emitters.push_back({&event, AnchorPosition(chest, asset, event.anchor, chest.sample.pose),
                            base, ChestHash(chest.id ^ ChestHash(phase.openSeq))});
                    }
                } else if (event.loop && !Moving(phase.state) && end >= base) {
                    // 寿命内にある直近の周回だけを列挙する。
                    const double lastCycle = std::floor((end - base) / event.period);
                    const double firstCycle = std::max(0.0, std::floor((now - span - base) / event.period));
                    for (double cycle = lastCycle, n = 0; cycle >= firstCycle && n < 1024; cycle -= 1, ++n)
                        offer(base + cycle * event.period, cycle);
                } else {
                    offer(base, 0);
                }
            }
        }
    }
};

}  // namespace envfx
