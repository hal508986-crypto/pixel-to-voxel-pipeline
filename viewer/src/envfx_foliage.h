#pragma once

#include "envfx_foliage_bounds.h"
#include "envfx_loader.h"
#include "envfx_wind.h"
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
    int motion = -1, travel = -1, eye = -1, lod = -1, fix = -1, shape = -1, crown = -1, pivots = -1, noise = -1, windConst = -1;

    // impl: 1〜4（WindImpl）。GLSL へ ENVFX_WIND_IMPL として渡す（envfx_foliage.glsl の冒頭を参照）。
    Shader Load(const Path& vertexPath, const Path& fragmentPath, bool low, int impl = 1) {
        const auto read = [](const Path& path) {
            std::ifstream file(path, std::ios::binary);
            return std::string(std::istreambuf_iterator<char>(file), {});
        };
        auto vertex = read(vertexPath);
        const auto line = vertex.find('\n');
        const auto common = read(vertexPath.parent_path() / "envfx_foliage.glsl");
        const auto fragment = read(fragmentPath);
        if (line == std::string::npos || common.empty() || fragment.empty()) return {};
        vertex.insert(line + 1, std::string("#define ENVFX_FOLIAGE 1\n#define ENVFX_WIND_IMPL ") + std::to_string(impl) + "\n" +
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
        windConst = locate("windConst");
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

    // W3 のときだけ使う全インスタンス共通の風（他の方式では windConst の位置が -1 で何もしない）。
    void SetConst(const std::array<float, 4>& value) const {
        if (windConst >= 0) rlSetUniform(windConst, value.data(), SHADER_UNIFORM_VEC4, 1);
    }

    void Unload() const { if (shader.id) UnloadShader(shader); }
};
}
