#pragma once

#include "envfx_foliage_bounds.h"
#include "envfx_loader.h"
#include "rlgl.h"
#include "sysinfo.h"
#include "voxel_instancing.h"

namespace envfx {

inline bool PrepareFoliage(const Mesh& mesh, FoliageParams& shape) {
    if (!mesh.texcoords2 || !mesh.vertices || !mesh.vboId || mesh.vboId[5] == 0) return false;
    float radiusSq = 0.0f;
    for (int i = 0; i < mesh.vertexCount; ++i) {
        const float leaf = mesh.texcoords2[2*i], weight = mesh.texcoords2[2*i + 1];
        if (!Finite(leaf) || !Finite(weight) || leaf < 0 || leaf >= float(shape.count) ||
            std::floor(leaf) != leaf || weight < 0 || weight > 1) return false;
        const auto* p = mesh.vertices + 3*i;
        const Vector3 vertex{p[0], p[1], p[2]};
        radiusSq = std::max(radiusSq, Vector3DistanceSqr(vertex, shape.crown));
        radiusSq = std::max(radiusSq, Vector3DistanceSqr(vertex, shape.pivots[size_t(leaf)]));
    }
    // 任意の補間 pivot への距離は両端の最大以下。弧長は 0.94×上限以内。
    if (radiusSq > 0) shape.fix[3] = std::min(shape.fix[3], 0.94f * shape.shape[1] / std::sqrt(radiusSq));
    return true;
}

inline VoxelFaceBuckets MakeFoliageBuckets(const Mesh& mesh, const VoxelFaceBuckets& original,
                                          const FoliageParams& params, bool detailed) {
    if (!original.valid) return {};
    std::vector<FoliageVertexEnvelope> envelopes;
    envelopes.reserve(mesh.vertexCount);
    for (int i = 0; i < mesh.vertexCount; ++i) {
        const float* p = mesh.vertices + 3*i;
        const Vector3 position{p[0], p[1], p[2]};
        const auto* leaf = mesh.texcoords2 + 2*i;
        const float detail = detailed ? leaf[1] : 0.0f;
        const auto pivotDelta = Vector3Scale(Vector3Subtract(params.pivots[size_t(leaf[0])], params.crown), detail);
        const float t = std::clamp((p[1] - params.fix[0]) * params.fix[2] / params.fix[1], 0.0f, 1.0f);
        const float radius = std::max(Vector3Distance(position, params.crown),
            Vector3Distance(position, Vector3Add(params.crown, pivotDelta)));
        envelopes.push_back({position, pivotDelta, t*t*(3 - 2*t), detail * (leaf[0]*0.022f - 0.044f), radius});
    }
    const auto axisError = [](const FoliageVertexEnvelope* face, int bucket) {
        const auto u = Vector3Subtract(face[1].position, face[0].position);
        const auto v = Vector3Subtract(face[2].position, face[0].position);
        const auto normal = Vector3CrossProduct(u, v);
        const Vector3 axes[] = {{1,0,0}, {-1,0,0}, {0,1,0}, {0,-1,0}, {0,0,1}, {0,0,-1}};
        return std::atan2(Vector3Length(Vector3CrossProduct(normal, axes[bucket])),
                          Vector3DotProduct(normal, axes[bucket]));
    };
    std::vector<unsigned short> indices, transitions;
    indices.reserve(mesh.triangleCount * 3);
    VoxelFaceBuckets result;
    for (int i = 0; i < 6; ++i) {
        result.offset[i] = int(indices.size());
        const auto* start = mesh.indices + original.offset[i];
        for (int j = 0; j < original.count[i]; j += 3) {
            const auto* face = start + j;
            const FoliageVertexEnvelope triangle[] = {envelopes[face[0]], envelopes[face[1]], envelopes[face[2]]};
            constexpr float limit = 15.0f * DEG2RAD;
            const float angle = FoliageNormalAngle(triangle, 1.0f - params.shape[0],
                                                   params.fix[3], 0.06f * params.shape[1]);
            if (angle <= limit) {
                result.facingSlack = std::max(result.facingSlack, std::sin(angle + axisError(triangle, i)) + 0.001f);
                indices.insert(indices.end(), face, face + 3);
            } else {
                transitions.insert(transitions.end(), face, face + 3);
            }
        }
        result.count[i] = int(indices.size()) - result.offset[i];
    }
    // 変形の異なる頂点を持つ面は、傾きの上限が剛体の角度とは異なる。
    result.offset[6] = int(indices.size());
    indices.insert(indices.end(), transitions.begin(), transitions.end());
    indices.insert(indices.end(), mesh.indices + original.offset[6],
                   mesh.indices + original.offset[6] + original.count[6]);
    result.count[6] = int(indices.size()) - result.offset[6];
    rlEnableVertexArray(mesh.vaoId);
    result.bufferId = rlLoadVertexBufferElement(indices.data(), int(indices.size() * sizeof(unsigned short)), false);
    rlEnableVertexBufferElement(mesh.vboId[RL_DEFAULT_SHADER_ATTRIB_LOCATION_INDICES]);
    rlDisableVertexArray();
    result.valid = result.bufferId != 0;
    return result;
}

struct FoliageBuckets {
    VoxelFaceBuckets crown, leaves;
};

struct WindFrame {
    static constexpr float Near = 0.73f, Far = 0.99f, DetailFar = 0.95f;
    static constexpr float LowNear = 0.77f, LowFar = 1.02f;
    std::array<float, 4> motion{}, eye{}, lod{};
    std::array<float, 2> travel{};

    void Set(const Camera3D& cam, float height, double time, float speed, float yaw, float quality) {
        const auto angle = yaw * DEG2RAD;
        const float x = std::cos(angle), z = std::sin(angle);
        const double windTime = time * (0.8 + 0.4 * (speed / 8.0));
        const auto drift = [windTime](double velocity) {
            return velocity == 0 ? 0.0f : float(std::fmod(windTime, 16.0 / std::abs(velocity)) * velocity);
        };
        constexpr double advection = 2.0 * PI / (3.8 * 0.64);
        travel = {drift(advection*x), drift(advection*z)};
        motion = {x, z, speed / 8.0f, float(std::fmod(windTime, 3.8) * (2.0 * PI / 3.8))};
        const bool perspective = cam.projection == CAMERA_PERSPECTIVE;
        eye = {cam.position.x, cam.position.y, cam.position.z,
               perspective ? 2.0f * std::tan(0.5f * cam.fovy * DEG2RAD) / height : 0.0f};
        const bool low = quality == 0.0f;
        lod = {perspective ? 0.0f : cam.fovy / height, std::min(1.0f, quality),
               low ? LowNear : Near, low ? LowFar : Far};
    }

    bool Active(const FoliageParams& shape, float maxScale) const {
        return motion[2] > 0 && shape.count > 0 && lod[0] * shape.shape[3] < lod[3] * maxScale;
    }
    bool Detailed(const FoliageParams& shape, float maxScale) const {
        return lod[1] > 0 && lod[0] * shape.shape[3] < DetailFar * maxScale;
    }
};

// 同じテクスチャを線形補間で読む。E3/E4 の NEAREST 設定を共有状態に残す。
struct WindSampler {
    unsigned id = 0;
    bool bound = false;
    using BindProc = void (__stdcall*)(unsigned, unsigned);
    BindProc bind = reinterpret_cast<BindProc>(FindViewerGlProc("glBindSampler"));
    bool Load() {
        const auto gen = reinterpret_cast<void (__stdcall*)(int, unsigned*)>(FindViewerGlProc("glGenSamplers"));
        const auto param = reinterpret_cast<void (__stdcall*)(unsigned, unsigned, int)>(
            FindViewerGlProc("glSamplerParameteri"));
        if (!bind || !gen || !param) return false;
        gen(1, &id);
        param(id, 0x2800, 0x2601); // GL_TEXTURE_MAG_FILTER, GL_LINEAR
        param(id, 0x2801, 0x2601); // GL_TEXTURE_MIN_FILTER, GL_LINEAR
        return id != 0;
    }
    void Unload() const {
        const auto destroy = reinterpret_cast<void (__stdcall*)(int, const unsigned*)>(
            FindViewerGlProc("glDeleteSamplers"));
        if (id && destroy) destroy(1, &id);
    }
    void Bind() { bind(2, id); bound = true; }
    void Restore() {
        if (!bound) return;
        bind(2, 0);
        bound = false;
    }
};

struct FoliageShader {
    Shader shader{};
    int motion = -1, travel = -1, eye = -1, lod = -1, fix = -1, shape = -1, crown = -1, pivots = -1, noise = -1;

    Shader Load(const Path& vertexPath, const Path& fragmentPath, bool low) {
        const auto read = [](const Path& path) {
            std::ifstream file(path, std::ios::binary);
            return std::string(std::istreambuf_iterator<char>(file), {});
        };
        auto vertex = read(vertexPath);
        const auto line = vertex.find('\n');
        const auto common = read(vertexPath.parent_path() / "envfx_foliage.glsl");
        const auto fragment = read(fragmentPath);
        if (line == std::string::npos || common.empty() || fragment.empty()) return {};
        vertex.insert(line + 1, std::string("#define ENVFX_FOLIAGE 1\n") +
            (low ? "#define ENVFX_FOLIAGE_CROWN 1\n" : "") + common + "\n");
        shader = LoadShaderFromMemory(vertex.c_str(), fragment.c_str());
        if (!shader.id || shader.id == rlGetShaderIdDefault()) { shader = {}; return {}; }
        const auto locate = [&](const char* name) { return GetShaderLocation(shader, name); };
        shader.locs[SHADER_LOC_MATRIX_MVP] = locate("mvp");
        shader.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(shader, "instanceTransform");
        motion = locate("windMotion");
        travel = locate("windTravel");
        eye = locate("windEye");
        lod = locate("windLod");
        fix = locate("foliageFix");
        shape = locate("foliageShape");
        crown = locate("foliageCrown");
        pivots = locate("foliagePivots[0]");
        noise = locate("foliageNoise");
        return shader;
    }

    void Frame(const WindFrame& frame) const {
        rlSetUniform(motion, frame.motion.data(), SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(travel, frame.travel.data(), SHADER_UNIFORM_VEC2, 1);
        rlSetUniform(eye, frame.eye.data(), SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(lod, frame.lod.data(), SHADER_UNIFORM_VEC4, 1);
    }

    void Surface(const FoliageParams& params) const {
        rlSetUniform(fix, params.fix.data(), SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(shape, params.shape.data(), SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(crown, &params.crown, SHADER_UNIFORM_VEC3, 1);
        if (pivots >= 0) rlSetUniform(pivots, params.pivots.data(), SHADER_UNIFORM_VEC3, int(params.count));
    }

    void Unload() const { if (shader.id) UnloadShader(shader); }
};
}
