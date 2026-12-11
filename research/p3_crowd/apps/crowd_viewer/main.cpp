#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include "raylib.h"
#include "rlgl.h"
#include "voxel_instancing.h"
#define NOGDI
#define NOUSER
#include <Windows.h>
#include <GL/gl.h>
#include <psapi.h>

extern "C" PROC WINAPI wglGetProcAddress(LPCSTR);

#include "crowd_manager.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <fstream>
#include <filesystem>
#include <iomanip>
#include <iostream>
#include <map>
#include <numeric>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

#if defined(P3_REQUEST_DGPU)
extern "C" {
__declspec(dllexport) unsigned long NvOptimusEnablement = 1;
__declspec(dllexport) int AmdPowerXpressRequestHighPerformance = 1;
}
#endif

#ifndef GL_TEXTURE_BUFFER
#define GL_TEXTURE_BUFFER 0x8C2A
#endif
#ifndef GL_RGBA32F
#define GL_RGBA32F 0x8814
#endif
#ifndef GL_TIME_ELAPSED
#define GL_TIME_ELAPSED 0x88BF
#endif
#ifndef GL_ARRAY_BUFFER
#define GL_ARRAY_BUFFER 0x8892
#define GL_ELEMENT_ARRAY_BUFFER 0x8893
#define GL_STATIC_DRAW 0x88E4
#define GL_DYNAMIC_DRAW 0x88E8
#define GL_STREAM_DRAW 0x88E0
#define GL_VERTEX_SHADER 0x8B31
#define GL_FRAGMENT_SHADER 0x8B30
#define GL_COMPILE_STATUS 0x8B81
#define GL_LINK_STATUS 0x8B82
#define GL_TEXTURE0 0x84C0
#define GL_TEXTURE1 0x84C1
#define GL_CLAMP_TO_EDGE 0x812F
#endif
#ifndef GL_QUERY_RESULT_AVAILABLE
#define GL_QUERY_RESULT_AVAILABLE 0x8867
#endif
#ifndef GL_QUERY_RESULT
#define GL_QUERY_RESULT 0x8866
#endif

namespace {

template <typename T> T load_gl(const char* name) {
    PROC p = wglGetProcAddress(name);
    if (!p || p == reinterpret_cast<PROC>(1) || p == reinterpret_cast<PROC>(2) ||
        p == reinterpret_cast<PROC>(3) || p == reinterpret_cast<PROC>(-1)) {
        static HMODULE opengl = LoadLibraryW(L"opengl32.dll");
        p = opengl ? GetProcAddress(opengl, name) : nullptr;
    }
    return reinterpret_cast<T>(p);
}

#define P3_GL_FN(ret, name, args) using PFN_##name = ret (APIENTRY*) args; PFN_##name name = nullptr
struct GlApi {
    P3_GL_FN(void, GenVertexArrays, (GLsizei, GLuint*));
    P3_GL_FN(void, BindVertexArray, (GLuint));
    P3_GL_FN(void, DeleteVertexArrays, (GLsizei, const GLuint*));
    P3_GL_FN(void, GenBuffers, (GLsizei, GLuint*));
    P3_GL_FN(void, BindBuffer, (GLenum, GLuint));
    P3_GL_FN(void, BufferData, (GLenum, ptrdiff_t, const void*, GLenum));
    P3_GL_FN(void, BufferSubData, (GLenum, ptrdiff_t, ptrdiff_t, const void*));
    P3_GL_FN(void, DeleteBuffers, (GLsizei, const GLuint*));
    P3_GL_FN(void, EnableVertexAttribArray, (GLuint));
    P3_GL_FN(void, VertexAttribPointer, (GLuint, GLint, GLenum, GLboolean, GLsizei, const void*));
    P3_GL_FN(void, VertexAttribIPointer, (GLuint, GLint, GLenum, GLsizei, const void*));
    P3_GL_FN(void, VertexAttribDivisor, (GLuint, GLuint));
    P3_GL_FN(void, DrawElementsInstanced, (GLenum, GLsizei, GLenum, const void*, GLsizei));
    P3_GL_FN(void, GenTextures, (GLsizei, GLuint*));
    P3_GL_FN(void, BindTexture, (GLenum, GLuint));
    P3_GL_FN(void, TexBuffer, (GLenum, GLenum, GLuint));
    P3_GL_FN(void, TexImage2D, (GLenum, GLint, GLint, GLsizei, GLsizei, GLint, GLenum, GLenum, const void*));
    P3_GL_FN(void, TexSubImage2D, (GLenum, GLint, GLint, GLint, GLsizei, GLsizei, GLenum, GLenum, const void*));
    P3_GL_FN(void, TexParameteri, (GLenum, GLenum, GLint));
    P3_GL_FN(void, ActiveTexture, (GLenum));
    P3_GL_FN(void, DeleteTextures, (GLsizei, const GLuint*));
    P3_GL_FN(GLuint, CreateShader, (GLenum));
    P3_GL_FN(void, ShaderSource, (GLuint, GLsizei, const char* const*, const GLint*));
    P3_GL_FN(void, CompileShader, (GLuint));
    P3_GL_FN(void, GetShaderiv, (GLuint, GLenum, GLint*));
    P3_GL_FN(void, GetShaderInfoLog, (GLuint, GLsizei, GLsizei*, char*));
    P3_GL_FN(void, DeleteShader, (GLuint));
    P3_GL_FN(GLuint, CreateProgram, (void));
    P3_GL_FN(void, AttachShader, (GLuint, GLuint));
    P3_GL_FN(void, LinkProgram, (GLuint));
    P3_GL_FN(void, GetProgramiv, (GLuint, GLenum, GLint*));
    P3_GL_FN(void, GetProgramInfoLog, (GLuint, GLsizei, GLsizei*, char*));
    P3_GL_FN(void, DeleteProgram, (GLuint));
    P3_GL_FN(void, UseProgram, (GLuint));
    P3_GL_FN(GLint, GetUniformLocation, (GLuint, const char*));
    P3_GL_FN(void, UniformMatrix4fv, (GLint, GLsizei, GLboolean, const GLfloat*));
    P3_GL_FN(void, Uniform1i, (GLint, GLint));
    P3_GL_FN(void, Uniform3f, (GLint, GLfloat, GLfloat, GLfloat));
    P3_GL_FN(void, GenQueries, (GLsizei, GLuint*));
    P3_GL_FN(void, BeginQuery, (GLenum, GLuint));
    P3_GL_FN(void, EndQuery, (GLenum));
    P3_GL_FN(void, GetQueryObjectiv, (GLuint, GLenum, GLint*));
    P3_GL_FN(void, GetQueryObjectui64v, (GLuint, GLenum, uint64_t*));
    P3_GL_FN(void, DeleteQueries, (GLsizei, const GLuint*));

    bool load() {
#define P3_LOAD(member, glname) member = load_gl<PFN_##member>(glname); if (!member) return false
        P3_LOAD(GenVertexArrays, "glGenVertexArrays"); P3_LOAD(BindVertexArray, "glBindVertexArray");
        P3_LOAD(DeleteVertexArrays, "glDeleteVertexArrays"); P3_LOAD(GenBuffers, "glGenBuffers");
        P3_LOAD(BindBuffer, "glBindBuffer"); P3_LOAD(BufferData, "glBufferData"); P3_LOAD(BufferSubData, "glBufferSubData");
        P3_LOAD(DeleteBuffers, "glDeleteBuffers"); P3_LOAD(EnableVertexAttribArray, "glEnableVertexAttribArray");
        P3_LOAD(VertexAttribPointer, "glVertexAttribPointer"); P3_LOAD(VertexAttribIPointer, "glVertexAttribIPointer");
        P3_LOAD(VertexAttribDivisor, "glVertexAttribDivisor"); P3_LOAD(DrawElementsInstanced, "glDrawElementsInstanced");
        P3_LOAD(GenTextures, "glGenTextures"); P3_LOAD(BindTexture, "glBindTexture"); P3_LOAD(TexBuffer, "glTexBuffer");
        P3_LOAD(TexImage2D, "glTexImage2D"); P3_LOAD(TexSubImage2D, "glTexSubImage2D"); P3_LOAD(TexParameteri, "glTexParameteri");
        P3_LOAD(ActiveTexture, "glActiveTexture"); P3_LOAD(DeleteTextures, "glDeleteTextures");
        P3_LOAD(CreateShader, "glCreateShader"); P3_LOAD(ShaderSource, "glShaderSource"); P3_LOAD(CompileShader, "glCompileShader");
        P3_LOAD(GetShaderiv, "glGetShaderiv"); P3_LOAD(GetShaderInfoLog, "glGetShaderInfoLog"); P3_LOAD(DeleteShader, "glDeleteShader");
        P3_LOAD(CreateProgram, "glCreateProgram"); P3_LOAD(AttachShader, "glAttachShader"); P3_LOAD(LinkProgram, "glLinkProgram");
        P3_LOAD(GetProgramiv, "glGetProgramiv"); P3_LOAD(GetProgramInfoLog, "glGetProgramInfoLog"); P3_LOAD(DeleteProgram, "glDeleteProgram");
        P3_LOAD(UseProgram, "glUseProgram"); P3_LOAD(GetUniformLocation, "glGetUniformLocation");
        P3_LOAD(UniformMatrix4fv, "glUniformMatrix4fv"); P3_LOAD(Uniform1i, "glUniform1i"); P3_LOAD(Uniform3f, "glUniform3f");
        P3_LOAD(GenQueries, "glGenQueries"); P3_LOAD(BeginQuery, "glBeginQuery"); P3_LOAD(EndQuery, "glEndQuery");
        P3_LOAD(GetQueryObjectiv, "glGetQueryObjectiv"); P3_LOAD(GetQueryObjectui64v, "glGetQueryObjectui64v");
        P3_LOAD(DeleteQueries, "glDeleteQueries");
#undef P3_LOAD
        return true;
    }
};
#undef P3_GL_FN

GlApi gl;

std::string read_text(const std::string& path) {
    std::ifstream file(path, std::ios::binary);
    if (!file) throw std::runtime_error("shader file not found: " + path);
    std::ostringstream text; text << file.rdbuf(); return text.str();
}

GLuint compile_shader(GLenum type, const std::string& source) {
    GLuint shader = gl.CreateShader(type);
    const char* src = source.c_str();
    gl.ShaderSource(shader, 1, &src, nullptr);
    gl.CompileShader(shader);
    GLint ok = GL_FALSE;
    gl.GetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[4096]{}; gl.GetShaderInfoLog(shader, sizeof(log), nullptr, log);
        gl.DeleteShader(shader);
        throw std::runtime_error(std::string("GLSL compile error: ") + log);
    }
    return shader;
}

GLuint make_program(const std::string& vs_path, const std::string& fs_path) {
    GLuint vs = compile_shader(GL_VERTEX_SHADER, read_text(vs_path));
    GLuint fs = compile_shader(GL_FRAGMENT_SHADER, read_text(fs_path));
    GLuint p = gl.CreateProgram(); gl.AttachShader(p, vs); gl.AttachShader(p, fs); gl.LinkProgram(p);
    gl.DeleteShader(vs); gl.DeleteShader(fs);
    GLint ok = GL_FALSE; gl.GetProgramiv(p, GL_LINK_STATUS, &ok);
    if (!ok) { char log[4096]{}; gl.GetProgramInfoLog(p, sizeof(log), nullptr, log); gl.DeleteProgram(p); throw std::runtime_error(std::string("GLSL link error: ") + log); }
    return p;
}

struct GpuMesh {
    GLuint vao = 0, vertices = 0, indices = 0;
    GLsizei index_count = 0;
    size_t bytes = 0;
};

GpuMesh upload_mesh(const vx::CharacterMesh& mesh) {
    GpuMesh g{};
    g.index_count = static_cast<GLsizei>(mesh.indices.size());
    g.bytes = mesh.gpu_bytes();
    gl.GenVertexArrays(1, &g.vao); gl.BindVertexArray(g.vao);
    gl.GenBuffers(1, &g.vertices); gl.BindBuffer(GL_ARRAY_BUFFER, g.vertices);
    gl.BufferData(GL_ARRAY_BUFFER, static_cast<ptrdiff_t>(mesh.vertices.size() * sizeof(vx::Vertex)), mesh.vertices.data(), GL_STATIC_DRAW);
    gl.GenBuffers(1, &g.indices); gl.BindBuffer(GL_ELEMENT_ARRAY_BUFFER, g.indices);
    gl.BufferData(GL_ELEMENT_ARRAY_BUFFER, static_cast<ptrdiff_t>(mesh.indices.size() * sizeof(uint32_t)), mesh.indices.data(), GL_STATIC_DRAW);
    gl.EnableVertexAttribArray(0); gl.VertexAttribPointer(0, 3, GL_FLOAT, GL_FALSE, sizeof(vx::Vertex), reinterpret_cast<void*>(offsetof(vx::Vertex, px)));
    gl.EnableVertexAttribArray(1); gl.VertexAttribPointer(1, 3, GL_FLOAT, GL_FALSE, sizeof(vx::Vertex), reinterpret_cast<void*>(offsetof(vx::Vertex, nx)));
    gl.EnableVertexAttribArray(2); gl.VertexAttribPointer(2, 2, GL_FLOAT, GL_FALSE, sizeof(vx::Vertex), reinterpret_cast<void*>(offsetof(vx::Vertex, u)));
    gl.EnableVertexAttribArray(3); gl.VertexAttribIPointer(3, 1, GL_UNSIGNED_BYTE, sizeof(vx::Vertex), reinterpret_cast<void*>(offsetof(vx::Vertex, joint_id)));
    gl.EnableVertexAttribArray(4); gl.VertexAttribIPointer(4, 1, GL_UNSIGNED_BYTE, sizeof(vx::Vertex), reinterpret_cast<void*>(offsetof(vx::Vertex, pal_idx)));
    gl.BindVertexArray(0);
    return g;
}

struct InstanceData { float transform[16]; float meta[4]; };

struct DrawStats {
    uint32_t visible = 0, calls = 0, lod[3] = {0, 0, 0};
    uint64_t triangles = 0, instances = 0;
    double cpu_simulation_ms = 0.0, cpu_animation_ms = 0.0;
    double cpu_pose_upload_ms = 0.0, cpu_batch_ms = 0.0;
    double cpu_submit_ms = 0.0, gpu_ms = 0.0;
};

struct BenchMode {
    const char* name;
    vx::RenderPath path;
    bool culling;
    bool lod;
    vx::AnimOptMode animation;
};

const char* path_name(vx::RenderPath path) {
    static const char* names[] = {"R0 Individual", "R1 Shared", "R2 Merged", "R3 Instanced", "R4 Hybrid"};
    return names[static_cast<int>(path)];
}

Vector3 to_vector(vx::Vec3f p) { return {p.x, p.y, p.z}; }

class CrowdGpu {
public:
    vx::CrowdManager manager;
    vx::AssetRegistry registry;
    vx::CharacterGenerator generator;
    std::string root;
    GLuint program = 0, palette_atlas = 0, pose_buffer = 0, pose_texture = 0, instance_buffer = 0;
    static constexpr size_t kQueryRingSize = 8;
    std::array<GLuint, kQueryRingSize> queries{};
    std::array<bool, kQueryRingSize> query_pending{};
    size_t query_write = 0;
    double latest_gpu_ms = 0.0;
    int palette_sampler = -1, pose_sampler = -1, vp_uniform = -1, light_uniform = -1;
    int max_texture_size = 0;
    size_t gpu_mesh_bytes = 0, gpu_texture_bytes = 0;
    size_t gpu_pose_bytes = 0, gpu_instance_bytes = 0;
    double gpu_mesh_upload_submit_ms = 0.0, palette_upload_submit_ms = 0.0, pose_upload_submit_ms = 0.0;
    std::unordered_map<const vx::CharacterMesh*, GpuMesh> gpu_meshes;
    std::vector<GpuMesh> r0_meshes;
    std::vector<GLuint> individual_palettes;
    std::vector<float> pose_upload;
    DrawStats stats{};
    int selected = -1;
    int count = 100;
    uint64_t seed = 202600;
    vx::CrowdCase crowd_case = vx::CrowdCase::CaseC_DiverseTown;
    vx::RenderPath path = vx::RenderPath::R3_GPUInstanced;
    vx::AnimOptMode anim_mode = vx::AnimOptMode::PoseCached;
    std::string requested_job;
    int archetype_limit = 64;
    bool culling = false, auto_lod = true;

    explicit CrowdGpu(std::string project_root) : root(std::move(project_root)) {}

    void load() {
        registry.load_from_project(root);
        generator.load_configs(root + "/configs/npc_profiles.json", root + "/configs/color_harmonies.json", registry.incompatible_map);
        program = make_program(root + "/runtime/shaders/voxel_crowd_instanced.vs", root + "/runtime/shaders/voxel_crowd_instanced.fs");
        palette_sampler = gl.GetUniformLocation(program, "uPaletteAtlas");
        pose_sampler = gl.GetUniformLocation(program, "uBonePoseTBO");
        vp_uniform = gl.GetUniformLocation(program, "matViewProj");
        light_uniform = gl.GetUniformLocation(program, "uLightDir");
        gl.GenQueries(static_cast<GLsizei>(queries.size()), queries.data());
        gl.GenBuffers(1, &pose_buffer); gl.GenTextures(1, &pose_texture);
        gl.GenBuffers(1, &instance_buffer);
        glGetIntegerv(GL_MAX_TEXTURE_SIZE, &max_texture_size);
        if (max_texture_size < 256) throw std::runtime_error("GPU cannot support a 256-pixel palette row");
        rebuild();
    }

    void release_gpu() {
        for (auto& pair : gpu_meshes) destroy_mesh(pair.second);
        gpu_meshes.clear();
        for (auto& mesh : r0_meshes) destroy_mesh(mesh);
        r0_meshes.clear();
        if (!individual_palettes.empty()) gl.DeleteTextures(static_cast<GLsizei>(individual_palettes.size()), individual_palettes.data());
        individual_palettes.clear();
        if (palette_atlas) gl.DeleteTextures(1, &palette_atlas);
        palette_atlas = 0; gpu_mesh_bytes = 0; gpu_texture_bytes = 0;
        gpu_pose_bytes = 0; gpu_instance_bytes = 0;
    }

    void destroy() {
        release_gpu();
        if (pose_texture) gl.DeleteTextures(1, &pose_texture);
        if (pose_buffer) gl.DeleteBuffers(1, &pose_buffer);
        if (instance_buffer) gl.DeleteBuffers(1, &instance_buffer);
        if (queries[0]) gl.DeleteQueries(static_cast<GLsizei>(queries.size()), queries.data());
        if (program) gl.DeleteProgram(program);
        pose_texture = pose_buffer = instance_buffer = program = 0;
    }

    void release_r0_clone_meshes() {
        for (auto& mesh : r0_meshes) destroy_mesh(mesh);
        r0_meshes.clear();
        gpu_mesh_bytes = 0;
        for (const auto& pair : gpu_meshes) gpu_mesh_bytes += pair.second.bytes;
    }

    void rebuild() {
        release_gpu();
        gpu_mesh_upload_submit_ms = 0.0;
        palette_upload_submit_ms = 0.0;
        pose_upload_submit_ms = 0.0;
        count = std::clamp(count, 1, 1000);
        count = std::min(count, std::max(1, max_texture_size));
        manager.setup(registry, generator, root + "/configs/palette.json", count, crowd_case,
                      vx::SpatialLayout::Dense, vx::RenderPath::R4_HybridLOD,
                      vx::LodStrategy::FeaturePreserving, seed, requested_job, archetype_limit);
        for (const auto& agent : manager.agents) {
            for (const auto& lod : agent.mesh_lod) {
                if (lod && gpu_meshes.find(lod.get()) == gpu_meshes.end()) {
                    const auto upload_start = std::chrono::steady_clock::now();
                    auto gpu = upload_mesh(*lod);
                    gpu_mesh_upload_submit_ms += std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - upload_start).count();
                    gpu_mesh_bytes += gpu.bytes;
                    gpu_meshes.emplace(lod.get(), gpu);
                }
            }
        }
        std::vector<vx::RGBA8> atlas(static_cast<size_t>(count) * 256);
        individual_palettes.resize(count);
        gl.GenTextures(count, individual_palettes.data());
        const auto palette_upload_start = std::chrono::steady_clock::now();
        for (int row = 0; row < count; ++row) {
            for (int i = 0; i < 256; ++i) atlas[static_cast<size_t>(row) * 256 + i] = manager.palette_rt.sample(row, static_cast<uint8_t>(i));
            gl.BindTexture(GL_TEXTURE_2D, individual_palettes[row]);
            set_texture_filter();
            gl.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 256, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, atlas.data() + static_cast<size_t>(row) * 256);
        }
        gl.GenTextures(1, &palette_atlas);
        gl.BindTexture(GL_TEXTURE_2D, palette_atlas); set_texture_filter();
        gl.TexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, 256, count, 0, GL_RGBA, GL_UNSIGNED_BYTE, atlas.data());
        palette_upload_submit_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - palette_upload_start).count();
        gpu_texture_bytes = static_cast<size_t>(count) * 256 * 4 + static_cast<size_t>(count) * 256 * 4;
        pose_upload.assign(static_cast<size_t>(count) * vx::NUM_BONES * 16, 0.0f);
        for (int i = 0; i < count; ++i) {
            manager.agents[i].anim.skin_matrices = {};
            vx::evaluate_fk_skin_matrices(registry.skeleton, registry.animations, manager.agents[i].anim.clip_idx,
                                          manager.agents[i].anim.time_sec, manager.agents[i].anim.skin_matrices);
            for (int bone = 0; bone < vx::NUM_BONES; ++bone) {
                std::copy(std::begin(manager.agents[i].anim.skin_matrices[bone].m),
                          std::end(manager.agents[i].anim.skin_matrices[bone].m),
                          pose_upload.begin() + static_cast<size_t>(i) * vx::NUM_BONES * 16 + bone * 16);
            }
            manager.agents[i].anim.state = vx::AnimationPlaybackState::Playing;
        }
        const auto pose_upload_start = std::chrono::steady_clock::now();
        gl.BindBuffer(GL_TEXTURE_BUFFER, pose_buffer);
        gl.BufferData(GL_TEXTURE_BUFFER, static_cast<ptrdiff_t>(pose_upload.size() * sizeof(float)), pose_upload.data(), GL_DYNAMIC_DRAW);
        gl.BindTexture(GL_TEXTURE_BUFFER, pose_texture); gl.TexBuffer(GL_TEXTURE_BUFFER, GL_RGBA32F, pose_buffer);
        gpu_pose_bytes = pose_upload.size() * sizeof(float);
        pose_upload_submit_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - pose_upload_start).count();
        selected = count > 0 ? 0 : -1;
    }

    DrawStats draw(Camera3D& camera, Matrix view_proj, float dt) {
        const Vector3 cam_pos = camera.position;
        const vx::FrameMetrics update_metrics = manager.step_frame(registry, path, anim_mode, dt,
                          {cam_pos.x, cam_pos.y, cam_pos.z}, false);
        const auto pose_upload_start = std::chrono::steady_clock::now();
        for (size_t i = 0; i < manager.agents.size(); ++i) {
            const auto& matrices = manager.agents[i].anim.skin_matrices;
            for (int bone = 0; bone < vx::NUM_BONES; ++bone) {
                std::copy(std::begin(matrices[bone].m), std::end(matrices[bone].m),
                          pose_upload.begin() + i * vx::NUM_BONES * 16 + bone * 16);
            }
        }
        gl.BindBuffer(GL_TEXTURE_BUFFER, pose_buffer);
        gl.BufferData(GL_TEXTURE_BUFFER, static_cast<ptrdiff_t>(pose_upload.size() * sizeof(float)), pose_upload.data(), GL_DYNAMIC_DRAW);

        DrawStats result{};
        result.cpu_simulation_ms = update_metrics.sim_ms;
        result.cpu_animation_ms = update_metrics.anim_ms;
        result.cpu_pose_upload_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - pose_upload_start).count();
        const auto batch_start = std::chrono::steady_clock::now();
        const Matrix vp = view_proj;
        const CameraFrustum frustum = CameraFrustum::FromViewProj(vp);
        std::vector<InstanceData> instances;
        instances.reserve(manager.agents.size());
        std::map<const vx::CharacterMesh*, std::pair<size_t, size_t>> batches;
        std::map<const vx::CharacterMesh*, std::vector<InstanceData>> batch_data;
        std::vector<int> visible_ids;
        visible_ids.reserve(manager.agents.size());
        for (int i = 0; i < static_cast<int>(manager.agents.size()); ++i) {
            const auto& agent = manager.agents[i];
            Vector3 center{agent.pos_x, agent.pos_y + 0.8f, agent.pos_z};
            const float dx = center.x - cam_pos.x, dy = center.y - cam_pos.y, dz = center.z - cam_pos.z;
            const float distance = std::sqrt(dx * dx + dy * dy + dz * dz);
            const bool visible = !culling || frustum.IntersectsSphere(center, 1.25f);
            if (!visible) continue;
            int lod = 0;
            if (auto_lod) {
                lod = distance > 24.0f && agent.mesh_lod[2] ? 2 : (distance > 12.0f && agent.mesh_lod[1] ? 1 : 0);
            }
            result.visible++; result.lod[lod]++;
            const auto* mesh = agent.mesh_lod[lod] ? agent.mesh_lod[lod].get() : agent.mesh_lod[0].get();
            if (!mesh) continue;
            InstanceData instance{};
            const float c = std::cos(agent.yaw), s = std::sin(agent.yaw);
            instance.transform[0] = c; instance.transform[2] = -s;
            instance.transform[5] = 1.0f;
            instance.transform[8] = s; instance.transform[10] = c;
            instance.transform[12] = agent.pos_x; instance.transform[13] = agent.pos_y; instance.transform[14] = agent.pos_z; instance.transform[15] = 1.0f;
            instance.meta[0] = (path == vx::RenderPath::R0_BaselineIndividual || path == vx::RenderPath::R1_SharedResources)
                ? 0.0f : static_cast<float>(agent.palette_row);
            instance.meta[1] = static_cast<float>(i);
            visible_ids.push_back(i);
            if (path == vx::RenderPath::R3_GPUInstanced || path == vx::RenderPath::R4_HybridLOD) {
                batch_data[mesh].push_back(instance);
            } else instances.push_back(instance);
            result.triangles += mesh->indices.size() / 3;
        }
        if (path == vx::RenderPath::R3_GPUInstanced || path == vx::RenderPath::R4_HybridLOD) {
            instances.clear();
            for (const auto& batch : batch_data) {
                const size_t first = instances.size();
                instances.insert(instances.end(), batch.second.begin(), batch.second.end());
                batches.emplace(batch.first, std::make_pair(first, batch.second.size()));
            }
        }
        result.instances = result.visible;
        result.cpu_batch_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - batch_start).count();

        const auto submit_start = std::chrono::steady_clock::now();
        for (size_t i = 0; i < queries.size(); ++i) {
            if (!query_pending[i]) continue;
            GLint ready = GL_FALSE;
            gl.GetQueryObjectiv(queries[i], GL_QUERY_RESULT_AVAILABLE, &ready);
            if (ready) {
                uint64_t ns = 0;
                gl.GetQueryObjectui64v(queries[i], GL_QUERY_RESULT, &ns);
                latest_gpu_ms = static_cast<double>(ns) / 1.0e6;
                query_pending[i] = false;
            }
        }
        gl.BindBuffer(GL_ARRAY_BUFFER, instance_buffer);
        gl.BufferData(GL_ARRAY_BUFFER, static_cast<ptrdiff_t>(instances.size() * sizeof(InstanceData)), instances.data(), GL_STREAM_DRAW);
        gpu_instance_bytes = instances.size() * sizeof(InstanceData);
        gl.UseProgram(program);
        const float16 vp_data = MatrixToFloatV(vp);
        gl.UniformMatrix4fv(vp_uniform, 1, GL_FALSE, vp_data.v);
        gl.Uniform3f(light_uniform, 0.35f, 0.82f, 0.45f);
        gl.Uniform1i(palette_sampler, 0); gl.Uniform1i(pose_sampler, 1);
        gl.ActiveTexture(GL_TEXTURE1); gl.BindTexture(GL_TEXTURE_BUFFER, pose_texture);
        glEnable(GL_DEPTH_TEST);
        glDepthFunc(GL_LEQUAL);
        gl.BeginQuery(GL_TIME_ELAPSED, queries[query_write]);
        gl.ActiveTexture(GL_TEXTURE0);
        gl.BindTexture(GL_TEXTURE_2D, palette_atlas);

        if (path == vx::RenderPath::R3_GPUInstanced || path == vx::RenderPath::R4_HybridLOD) {
            for (const auto& batch : batches) {
                const auto found = gpu_meshes.find(batch.first);
                if (found == gpu_meshes.end()) continue;
                const size_t first = batch.second.first, count_in_batch = batch.second.second;
                bind_instance_attributes(found->second, first);
                gl.DrawElementsInstanced(GL_TRIANGLES, found->second.index_count, GL_UNSIGNED_INT, nullptr, static_cast<GLsizei>(count_in_batch));
                result.calls++;
            }
        } else {
            size_t instance_index = 0;
            for (int agent_id : visible_ids) {
                const auto& agent = manager.agents[agent_id];
                int lod = 0;
                const auto* mesh = agent.mesh_lod[lod].get();
                if (!mesh) { ++instance_index; continue; }
                const GpuMesh* gpu_mesh = nullptr;
                if (path == vx::RenderPath::R0_BaselineIndividual) {
                    if (r0_meshes.size() != manager.agents.size()) {
                        for (auto& m : r0_meshes) destroy_mesh(m);
                        r0_meshes.clear(); r0_meshes.reserve(manager.agents.size());
                        for (const auto& a : manager.agents) r0_meshes.push_back(upload_mesh(*a.mesh_lod[0]));
                        gpu_mesh_bytes = 0;
                        for (const auto& pair : gpu_meshes) gpu_mesh_bytes += pair.second.bytes;
                        for (const auto& m : r0_meshes) gpu_mesh_bytes += m.bytes;
                    }
                    gpu_mesh = &r0_meshes[agent_id];
                } else {
                    auto found = gpu_meshes.find(mesh); if (found == gpu_meshes.end()) { ++instance_index; continue; }
                    gpu_mesh = &found->second;
                }
                gl.ActiveTexture(GL_TEXTURE0);
                gl.BindTexture(GL_TEXTURE_2D, path == vx::RenderPath::R2_BatchedMerged ? palette_atlas : individual_palettes[agent_id]);
                bind_instance_attributes(*gpu_mesh, instance_index);
                if (path == vx::RenderPath::R0_BaselineIndividual || path == vx::RenderPath::R1_SharedResources) {
                    const auto& ranges = mesh->bone_primitives;
                    for (const auto& range : ranges) {
                        if (range.index_count == 0) continue;
                        gl.DrawElementsInstanced(GL_TRIANGLES, static_cast<GLsizei>(range.index_count), GL_UNSIGNED_INT,
                            reinterpret_cast<void*>(static_cast<uintptr_t>(range.index_offset) * sizeof(uint32_t)), 1);
                        result.calls++;
                    }
                } else {
                    gl.DrawElementsInstanced(GL_TRIANGLES, gpu_mesh->index_count, GL_UNSIGNED_INT, nullptr, 1);
                    result.calls++;
                }
                ++instance_index;
            }
        }
        gl.EndQuery(GL_TIME_ELAPSED);
        query_pending[query_write] = true;
        query_write = (query_write + 1) % queries.size();
        result.gpu_ms = latest_gpu_ms;
        gl.BindVertexArray(0); gl.UseProgram(0); gl.BindTexture(GL_TEXTURE_2D, 0); gl.BindTexture(GL_TEXTURE_BUFFER, 0);
        result.cpu_submit_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - submit_start).count();
        stats = result;
        return result;
    }

    void set_palette_row(int row) {
        if (row < 0 || row >= count) return;
        auto palette = manager.palette_rt.build_palette(manager.agents[row].desc.colors);
        gl.BindTexture(GL_TEXTURE_2D, palette_atlas);
        gl.TexSubImage2D(GL_TEXTURE_2D, 0, 0, row, 256, 1, GL_RGBA, GL_UNSIGNED_BYTE, palette.data());
        gl.BindTexture(GL_TEXTURE_2D, individual_palettes[row]);
        gl.TexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, 256, 1, GL_RGBA, GL_UNSIGNED_BYTE, palette.data());
    }

private:
    static void set_texture_filter() {
        gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
        gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        gl.TexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    }
    static void destroy_mesh(GpuMesh& mesh) {
        if (mesh.indices) gl.DeleteBuffers(1, &mesh.indices);
        if (mesh.vertices) gl.DeleteBuffers(1, &mesh.vertices);
        if (mesh.vao) gl.DeleteVertexArrays(1, &mesh.vao);
        mesh = {};
    }
    void bind_instance_attributes(const GpuMesh& mesh, size_t first) {
        gl.BindVertexArray(mesh.vao);
        gl.BindBuffer(GL_ARRAY_BUFFER, instance_buffer);
        const uintptr_t start = first * sizeof(InstanceData);
        for (GLuint col = 0; col < 4; ++col) {
            const GLuint location = 10 + col;
            gl.EnableVertexAttribArray(location);
            gl.VertexAttribPointer(location, 4, GL_FLOAT, GL_FALSE, sizeof(InstanceData), reinterpret_cast<void*>(start + col * 4 * sizeof(float)));
            gl.VertexAttribDivisor(location, 1);
        }
        gl.EnableVertexAttribArray(14);
        gl.VertexAttribPointer(14, 4, GL_FLOAT, GL_FALSE, sizeof(InstanceData), reinterpret_cast<void*>(start + 16 * sizeof(float)));
        gl.VertexAttribDivisor(14, 1);
    }
};

void write_environment(const std::string& root, const std::string& gl_version, const std::string& renderer,
                       bool vsync_disabled, int width, int height, Vector2 dpi_scale, int max_texture_size) {
    std::filesystem::create_directories(root + "/benchmarks/summaries");
    std::ofstream out(root + "/benchmarks/summaries/p3_1_runtime_environment.txt", std::ios::binary);
    SYSTEM_INFO system{};
    GetSystemInfo(&system);
    MEMORYSTATUSEX memory{};
    memory.dwLength = sizeof(memory);
    GlobalMemoryStatusEx(&memory);
    out << "OpenGL version: " << gl_version << "\nRenderer: " << renderer << "\n"
        << "Resolution: " << width << 'x' << height << "\nVSync disabled: " << (vsync_disabled ? "yes" : "no") << "\n"
        << "GL_MAX_TEXTURE_SIZE: " << max_texture_size << "\nDPI scale: " << dpi_scale.x << 'x' << dpi_scale.y << "\n"
        << "Logical processors: " << system.dwNumberOfProcessors << "\nPhysical memory: "
        << static_cast<double>(memory.ullTotalPhys) / (1024.0 * 1024.0 * 1024.0) << " GiB\n"
        << "raylib: " << RAYLIB_VERSION << "\nC++ compiler: MSVC _MSC_VER=" << _MSC_VER
        << " _MSC_FULL_VER=" << _MSC_FULL_VER << "\nTimer query: GL_TIME_ELAPSED / asynchronous query ring\n";
}

void enable_per_monitor_dpi() {
    using SetDpiContext = BOOL (WINAPI*)(HANDLE);
    HMODULE user32 = GetModuleHandleW(L"user32.dll");
    auto set_context = user32 ? reinterpret_cast<SetDpiContext>(GetProcAddress(user32, "SetProcessDpiAwarenessContext")) : nullptr;
    if (set_context) set_context(reinterpret_cast<HANDLE>(static_cast<intptr_t>(-4)));
}

std::vector<double> summarize_samples(std::vector<double> values) {
    std::sort(values.begin(), values.end());
    return values;
}

double percentile(const std::vector<double>& sorted, double p) {
    if (sorted.empty()) return 0.0;
    const size_t index = static_cast<size_t>(std::ceil(p * sorted.size())) - 1;
    return sorted[std::min(index, sorted.size() - 1)];
}

std::vector<int> parse_counts(const std::string& value) {
    std::vector<int> counts;
    std::stringstream stream(value);
    std::string token;
    while (std::getline(stream, token, ',')) {
        const int count = std::stoi(token);
        if (count > 0) counts.push_back(count);
    }
    if (counts.empty()) throw std::runtime_error("benchmark count list is empty");
    return counts;
}

void run_gpu_benchmark(CrowdGpu& crowd, Camera3D& camera, const std::string& output_path,
                       int warmup_frames, int sample_frames, int repeats,
                       const std::vector<int>& npc_counts) {
    if (output_path.empty()) throw std::runtime_error("benchmark output path is empty");
    std::filesystem::create_directories(std::filesystem::path(output_path).parent_path());
    std::ofstream csv(output_path, std::ios::binary | std::ios::trunc);
    if (!csv) throw std::runtime_error("cannot create GPU benchmark CSV: " + output_path);
    csv << "case,seed,npc_count,visible_npcs,mode,render_path,culling,lod,animation_mode,repeat,"
           "resolution,vsync_enabled,warmup_frames,sample_frames,avg_fps,avg_frame_ms,median_frame_ms,p95_frame_ms,p99_frame_ms,"
           "cpu_simulation_ms,cpu_animation_ms,cpu_pose_upload_ms,cpu_batch_ms,cpu_submit_ms,gpu_elapsed_ms,"
           "draw_calls,instances,triangles,lod0,lod1,lod2,npc_generation_ms,compose_mesh_ms,palette_build_ms,"
           "initial_setup_ms,gpu_mesh_upload_submit_ms,palette_upload_submit_ms,pose_upload_submit_ms,"
           "process_working_set_mib,gpu_buffer_alloc_mib,gpu_texture_alloc_mib,mesh_cache_cpu_mib,pose_cache_cpu_mib,"
           "palette_atlas_bytes,unique_gpu_meshes,cache_entries,cache_hit_rate\n";

    const std::array<BenchMode, 10> modes{{
        {"R0_individual", vx::RenderPath::R0_BaselineIndividual, false, false, vx::AnimOptMode::EveryFrame},
        {"R1_shared_mesh", vx::RenderPath::R1_SharedResources, false, false, vx::AnimOptMode::EveryFrame},
        {"R2_merged_primitives", vx::RenderPath::R2_BatchedMerged, false, false, vx::AnimOptMode::EveryFrame},
        {"R3_instanced_baseline", vx::RenderPath::R3_GPUInstanced, false, false, vx::AnimOptMode::EveryFrame},
        {"R3_lod_only", vx::RenderPath::R3_GPUInstanced, false, true, vx::AnimOptMode::EveryFrame},
        {"R3_frustum_cull_only", vx::RenderPath::R3_GPUInstanced, true, false, vx::AnimOptMode::EveryFrame},
        {"R3_animation_throttle_only", vx::RenderPath::R3_GPUInstanced, false, false, vx::AnimOptMode::DistanceThrottled},
        {"R3_pose_cache_only", vx::RenderPath::R3_GPUInstanced, false, false, vx::AnimOptMode::PoseCached},
        {"R4_combined_lod_cull_pose", vx::RenderPath::R4_HybridLOD, true, true, vx::AnimOptMode::PoseCached},
        {"R4_combined_lod_cull_throttle", vx::RenderPath::R4_HybridLOD, true, true, vx::AnimOptMode::DistanceThrottled},
    }};

    camera.position = {9.0f, 13.0f, 9.0f};
    camera.target = {0.0f, 0.7f, 0.0f};
    camera.up = {0.0f, 1.0f, 0.0f};
    camera.fovy = 18.0f;
    camera.projection = CAMERA_ORTHOGRAPHIC;
    SetTargetFPS(0);

    struct InitialAgent {
        float x, y, z, yaw, angle, anim_time;
        int clip;
        float speed;
    };

    for (const int count : npc_counts) {
        crowd.count = std::clamp(count, 1, std::max(1, crowd.max_texture_size));
        crowd.seed = 202600;
        crowd.crowd_case = vx::CrowdCase::CaseC_DiverseTown;
        const auto setup_start = std::chrono::steady_clock::now();
        crowd.rebuild();
        const double setup_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - setup_start).count();
        std::vector<InitialAgent> initial;
        initial.reserve(crowd.manager.agents.size());
        for (const auto& agent : crowd.manager.agents) {
            initial.push_back({agent.pos_x, agent.pos_y, agent.pos_z, agent.yaw, agent.patrol_angle,
                               agent.anim.time_sec, agent.anim.clip_idx, agent.anim.speed});
        }

        for (const auto& mode : modes) {
            crowd.path = mode.path;
            crowd.culling = mode.culling;
            crowd.auto_lod = mode.lod;
            crowd.anim_mode = mode.animation;
            for (int repeat = 0; repeat < repeats; ++repeat) {
                for (size_t i = 0; i < crowd.manager.agents.size(); ++i) {
                    auto& agent = crowd.manager.agents[i];
                    const auto& seed = initial[i];
                    agent.pos_x = seed.x; agent.pos_y = seed.y; agent.pos_z = seed.z;
                    agent.yaw = seed.yaw; agent.patrol_angle = seed.angle;
                    agent.anim.time_sec = seed.anim_time; agent.anim.clip_idx = seed.clip; agent.anim.speed = seed.speed;
                    agent.anim.anim_accum = 0.0f; agent.anim.dirty = true;
                    agent.anim.state = vx::AnimationPlaybackState::Playing;
                }

                std::vector<double> frame_samples;
                std::vector<double> simulation_samples, animation_samples, pose_upload_samples, batch_samples, cpu_samples;
                std::vector<double> gpu_samples;
                frame_samples.reserve(sample_frames);
                simulation_samples.reserve(sample_frames);
                animation_samples.reserve(sample_frames);
                pose_upload_samples.reserve(sample_frames);
                batch_samples.reserve(sample_frames);
                cpu_samples.reserve(sample_frames);
                gpu_samples.reserve(sample_frames);
                DrawStats last{};
                const int total_frames = warmup_frames + sample_frames;
                for (int frame = 0; frame < total_frames; ++frame) {
                    const auto frame_start = std::chrono::steady_clock::now();
                    BeginDrawing();
                    ClearBackground({24, 30, 42, 255});
                    BeginMode3D(camera);
                    DrawGrid(24, 1.0f);
                    EndMode3D();
                    rlDrawRenderBatchActive();
                    const Matrix view = MatrixLookAt(camera.position, camera.target, camera.up);
                    const float half_h = camera.fovy * 0.5f;
                    const float half_w = half_h * static_cast<float>(GetScreenWidth()) / std::max(1, GetScreenHeight());
                    const Matrix projection = MatrixOrtho(-half_w, half_w, -half_h, half_h, 0.1, 500.0);
                    last = crowd.draw(camera, MatrixMultiply(view, projection), 1.0f / 60.0f);
                    EndDrawing();
                    const double elapsed_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - frame_start).count();
                    if (frame >= warmup_frames) {
                        frame_samples.push_back(elapsed_ms);
                        simulation_samples.push_back(last.cpu_simulation_ms);
                        animation_samples.push_back(last.cpu_animation_ms);
                        pose_upload_samples.push_back(last.cpu_pose_upload_ms);
                        batch_samples.push_back(last.cpu_batch_ms);
                        cpu_samples.push_back(last.cpu_submit_ms);
                        gpu_samples.push_back(last.gpu_ms);
                    }
                }
                const auto sorted_frames = summarize_samples(frame_samples);
                const double average_frame = std::accumulate(frame_samples.begin(), frame_samples.end(), 0.0) / std::max<size_t>(1, frame_samples.size());
                const auto average = [](const std::vector<double>& values) {
                    return std::accumulate(values.begin(), values.end(), 0.0) / std::max<size_t>(1, values.size());
                };
                const double average_simulation = average(simulation_samples);
                const double average_animation = average(animation_samples);
                const double average_pose_upload = average(pose_upload_samples);
                const double average_batch = average(batch_samples);
                const double average_cpu = std::accumulate(cpu_samples.begin(), cpu_samples.end(), 0.0) / std::max<size_t>(1, cpu_samples.size());
                const double average_gpu = std::accumulate(gpu_samples.begin(), gpu_samples.end(), 0.0) / std::max<size_t>(1, gpu_samples.size());
                PROCESS_MEMORY_COUNTERS memory{};
                GetProcessMemoryInfo(GetCurrentProcess(), &memory, sizeof(memory));
                const auto& build = crowd.manager.build_stats;
                const auto& cache = crowd.manager.mesh_cache.stats();
                csv << "C,202600," << crowd.count << ',' << last.visible << ',' << mode.name << ','
                    << static_cast<int>(mode.path) << ',' << (mode.culling ? 1 : 0) << ',' << (mode.lod ? 1 : 0) << ','
                    << static_cast<int>(mode.animation) << ',' << repeat << ',' << GetScreenWidth() << 'x' << GetScreenHeight()
                    << ",0," << warmup_frames << ',' << sample_frames << ','
                    << std::fixed << std::setprecision(4) << (average_frame > 0.0 ? 1000.0 / average_frame : 0.0) << ','
                    << average_frame << ',' << percentile(sorted_frames, 0.50) << ',' << percentile(sorted_frames, 0.95) << ','
                    << percentile(sorted_frames, 0.99) << ',' << average_simulation << ',' << average_animation << ','
                    << average_pose_upload << ',' << average_batch << ',' << average_cpu << ',' << average_gpu << ',' << last.calls << ','
                    << last.instances << ',' << last.triangles << ',' << last.lod[0] << ',' << last.lod[1] << ',' << last.lod[2] << ','
                    << build.npc_gen_ms << ',' << build.compose_and_mesh_ms << ',' << build.palette_build_ms << ',' << setup_ms << ','
                    << crowd.gpu_mesh_upload_submit_ms << ',' << crowd.palette_upload_submit_ms << ',' << crowd.pose_upload_submit_ms << ','
                    << memory.WorkingSetSize / (1024.0 * 1024.0) << ','
                    << (crowd.gpu_mesh_bytes + crowd.gpu_pose_bytes + crowd.gpu_instance_bytes) / (1024.0 * 1024.0) << ','
                    << crowd.gpu_texture_bytes / (1024.0 * 1024.0) << ','
                    << cache.live_cpu_bytes / (1024.0 * 1024.0) << ','
                    << crowd.manager.pose_cache.memory_bytes() / (1024.0 * 1024.0) << ','
                    << static_cast<size_t>(crowd.count) * 256 * 4 << ','
                    << crowd.gpu_meshes.size() << ',' << cache.entries << ',' << cache.hit_rate() << '\n';
                csv.flush();
                std::cout << "BENCHMARK count=" << crowd.count << " mode=" << mode.name << " repeat=" << repeat
                          << " fps=" << (average_frame > 0.0 ? 1000.0 / average_frame : 0.0)
                          << " gpu_ms=" << average_gpu << " visible=" << last.visible << " draws=" << last.calls << '\n';
            }
            // R0 だけが個体別 GPU メッシュ複製を持つ。次方式へ資源量を持ち越さない。
            crowd.release_r0_clone_meshes();
        }
    }
    std::cout << "GPU_BENCHMARK_CSV=" << output_path << '\n';
}

} // namespace

int main(int argc, char** argv) {
    std::string root = argc > 1 ? argv[1] : ".";
    std::string capture_path;
    std::string benchmark_path;
    int initial_count = 100;
    int benchmark_warmup = 30;
    int benchmark_samples = 120;
    int benchmark_repeats = 2;
    std::vector<int> benchmark_counts{1, 10, 50, 100, 250, 500, 1000};
    bool capture_mode = false;
    bool benchmark_mode = false;
    for (int i = 2; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--count" && i + 1 < argc) initial_count = std::stoi(argv[++i]);
        else if (arg == "--capture" && i + 1 < argc) { capture_mode = true; capture_path = argv[++i]; }
        else if (arg == "--benchmark") benchmark_mode = true;
        else if (arg == "--benchmark-out" && i + 1 < argc) benchmark_path = argv[++i];
        else if (arg == "--benchmark-counts" && i + 1 < argc) benchmark_counts = parse_counts(argv[++i]);
        else if (arg == "--benchmark-warmup" && i + 1 < argc) benchmark_warmup = std::max(0, std::stoi(argv[++i]));
        else if (arg == "--benchmark-samples" && i + 1 < argc) benchmark_samples = std::max(1, std::stoi(argv[++i]));
        else if (arg == "--benchmark-repeats" && i + 1 < argc) benchmark_repeats = std::max(1, std::stoi(argv[++i]));
    }
    if (capture_mode && !std::filesystem::path(capture_path).parent_path().empty()) {
        std::filesystem::create_directories(std::filesystem::path(capture_path).parent_path());
    }
    enable_per_monitor_dpi();
    SetTraceLogLevel(LOG_WARNING);
    SetConfigFlags(FLAG_MSAA_4X_HINT);
    InitWindow(1920, 1080, "P3.2 GPU Crowd Viewer | raylib 5.5 / OpenGL 3.3");
    if (!IsWindowReady()) { std::cerr << "raylib window initialization failed\n"; return 2; }
    SetTargetFPS(0); SetExitKey(KEY_NULL);
    if (!gl.load()) { std::cerr << "OpenGL 3.3 function loading failed\n"; CloseWindow(); return 3; }
    using SwapIntervalProc = BOOL (WINAPI*)(int);
    const auto swap_interval = load_gl<SwapIntervalProc>("wglSwapIntervalEXT");
    const bool vsync_disabled = swap_interval && swap_interval(0) != FALSE;
    const std::string gl_version = reinterpret_cast<const char*>(glGetString(GL_VERSION));
    const std::string renderer = reinterpret_cast<const char*>(glGetString(GL_RENDERER));
    const Vector2 dpi_scale = GetWindowScaleDPI();
    std::cout << "GL_VERSION=" << gl_version << "\nGL_RENDERER=" << renderer
              << "\nSCREEN=" << GetScreenWidth() << 'x' << GetScreenHeight()
              << " RENDER=" << GetRenderWidth() << 'x' << GetRenderHeight()
              << " DPI=" << dpi_scale.x << 'x' << dpi_scale.y << '\n';

    try {
        CrowdGpu crowd(root);
        crowd.count = initial_count;
        crowd.load();
        write_environment(root, gl_version, renderer, vsync_disabled, GetScreenWidth(), GetScreenHeight(), dpi_scale,
                          crowd.max_texture_size);
        Camera3D camera{};
        camera.position = {22.0f, 24.0f, 22.0f}; camera.target = {0.0f, 0.7f, 0.0f}; camera.up = {0.0f, 1.0f, 0.0f};
        camera.position = {9.0f, 13.0f, 9.0f};
        camera.fovy = 18.0f; camera.projection = CAMERA_ORTHOGRAPHIC;
        if (benchmark_mode) {
            if (benchmark_path.empty()) benchmark_path = root + "/benchmarks/raw/p3_2_gpu_benchmark.csv";
            std::cout << "BENCHMARK_VSYNC_DISABLED=" << (vsync_disabled ? 1 : 0) << '\n';
            run_gpu_benchmark(crowd, camera, benchmark_path, benchmark_warmup, benchmark_samples,
                              benchmark_repeats, benchmark_counts);
            crowd.destroy();
            CloseWindow();
            return 0;
        }
        int frame = 0, palette_revision = 0;
        const std::vector<std::string> jobs = {"", "villager", "farmer", "merchant", "artisan", "traveler", "adventurer", "guard"};
        size_t job_index = 0;
        const int archetype_limits[] = {16, 32, 64, 128, 0};
        size_t archetype_index = 2;
        std::vector<double> frame_ms; frame_ms.reserve(600);
        bool running = true;
        while (running && !WindowShouldClose()) {
            const float dt = std::min(GetFrameTime(), 0.05f);
            if (IsKeyPressed(KEY_EQUAL) || IsKeyPressed(KEY_KP_ADD)) { crowd.count = std::min(1000, crowd.count + 10); crowd.rebuild(); }
            if (IsKeyPressed(KEY_MINUS) || IsKeyPressed(KEY_KP_SUBTRACT)) { crowd.count = std::max(1, crowd.count - 10); crowd.rebuild(); }
            if (IsKeyPressed(KEY_R)) { ++crowd.seed; crowd.rebuild(); }
            if (IsKeyPressed(KEY_A)) { crowd.crowd_case = vx::CrowdCase::CaseA_Identical; crowd.rebuild(); }
            if (IsKeyPressed(KEY_B)) { crowd.crowd_case = vx::CrowdCase::CaseB_SameShapeDiffColor; crowd.rebuild(); }
            if (IsKeyPressed(KEY_C)) { crowd.crowd_case = vx::CrowdCase::CaseC_DiverseTown; crowd.rebuild(); }
            if (IsKeyPressed(KEY_D)) { crowd.crowd_case = vx::CrowdCase::CaseD_ArchetypeLimited; crowd.rebuild(); }
            if (IsKeyPressed(KEY_H)) { archetype_index = (archetype_index + 1) % std::size(archetype_limits); crowd.archetype_limit = archetype_limits[archetype_index]; crowd.rebuild(); }
            if (IsKeyPressed(KEY_J)) { job_index = (job_index + 1) % jobs.size(); crowd.requested_job = jobs[job_index]; crowd.rebuild(); }
            if (IsKeyPressed(KEY_K)) crowd.manager.mesh_cache.set_max_entries(std::max<size_t>(64, crowd.manager.mesh_cache.max_entries() - 64));
            if (IsKeyPressed(KEY_SEMICOLON)) crowd.manager.mesh_cache.set_max_entries(crowd.manager.mesh_cache.max_entries() + 64);
            if (IsKeyPressed(KEY_F)) crowd.culling = !crowd.culling;
            if (IsKeyPressed(KEY_L)) crowd.auto_lod = !crowd.auto_lod;
            if (IsKeyPressed(KEY_T)) crowd.anim_mode = crowd.anim_mode == vx::AnimOptMode::PoseCached ? vx::AnimOptMode::DistanceThrottled : vx::AnimOptMode::PoseCached;
            if (IsKeyPressed(KEY_ONE)) crowd.path = vx::RenderPath::R0_BaselineIndividual;
            if (IsKeyPressed(KEY_TWO)) crowd.path = vx::RenderPath::R1_SharedResources;
            if (IsKeyPressed(KEY_THREE)) crowd.path = vx::RenderPath::R2_BatchedMerged;
            if (IsKeyPressed(KEY_FOUR)) crowd.path = vx::RenderPath::R3_GPUInstanced;
            if (IsKeyPressed(KEY_FIVE)) crowd.path = vx::RenderPath::R4_HybridLOD;
            if (IsKeyPressed(KEY_LEFT_BRACKET) && crowd.selected >= 0) crowd.selected = (crowd.selected + crowd.count - 1) % crowd.count;
            if (IsKeyPressed(KEY_RIGHT_BRACKET) && crowd.selected >= 0) crowd.selected = (crowd.selected + 1) % crowd.count;
            if (IsKeyPressed(KEY_V) && crowd.selected >= 0) {
                auto& colors = crowd.manager.agents[crowd.selected].desc.colors;
                static const char* choices[] = {"#C55A45", "#4F79B8", "#68965D", "#B28A45", "#9168A5"};
                colors["PrimaryCloth"] = choices[++palette_revision % 5];
                crowd.set_palette_row(crowd.selected);
            }
            if (IsKeyPressed(KEY_UP)) camera.target.z -= 1.0f;
            if (IsKeyPressed(KEY_DOWN)) camera.target.z += 1.0f;
            if (IsKeyPressed(KEY_LEFT)) camera.target.x -= 1.0f;
            if (IsKeyPressed(KEY_RIGHT)) camera.target.x += 1.0f;
            if (IsKeyPressed(KEY_Q)) { camera.position.x += 1.0f; camera.position.z -= 1.0f; }
            if (IsKeyPressed(KEY_E)) { camera.position.x -= 1.0f; camera.position.z += 1.0f; }
            const float wheel = GetMouseWheelMove();
            if (wheel != 0.0f) camera.fovy = std::clamp(camera.fovy - wheel * 2.0f, 8.0f, 100.0f);
            if (IsMouseButtonPressed(MOUSE_BUTTON_LEFT)) {
                const Vector2 mouse = GetMousePosition();
                float nearest = 28.0f; int picked = -1;
                for (int i = 0; i < crowd.count; ++i) {
                    const auto& a = crowd.manager.agents[i];
                    const Vector2 screen = GetWorldToScreen({a.pos_x, 0.8f + a.pos_y, a.pos_z}, camera);
                    const float dx = screen.x - mouse.x, dy = screen.y - mouse.y, d = std::sqrt(dx * dx + dy * dy);
                    if (d < nearest) { nearest = d; picked = i; }
                }
                crowd.selected = picked;
            }

            Matrix view = MatrixLookAt(camera.position, camera.target, camera.up);
            const float half_h = camera.fovy * 0.5f;
            const float half_w = half_h * static_cast<float>(GetScreenWidth()) / std::max(1, GetScreenHeight());
            Matrix projection = MatrixOrtho(-half_w, half_w, -half_h, half_h, 0.1, 500.0);
            Matrix view_proj = MatrixMultiply(view, projection);

            BeginDrawing();
            ClearBackground({24, 30, 42, 255});
            BeginMode3D(camera);
            glViewport(0, 0, GetRenderWidth(), GetRenderHeight());
            DrawGrid(24, 1.0f);
            EndMode3D();
            rlDrawRenderBatchActive();
            glViewport(0, 0, GetRenderWidth(), GetRenderHeight());
            DrawStats stats = crowd.draw(camera, view_proj, dt);

            frame_ms.push_back(GetFrameTime() * 1000.0);
            if (frame_ms.size() > 600) frame_ms.erase(frame_ms.begin());
            ++frame;
            if (IsKeyPressed(KEY_F9)) {
                std::filesystem::create_directories(root + "/benchmarks/raw");
                const std::string csv_path = root + "/benchmarks/raw/interactive_gpu_frames.csv";
                const bool exists = std::filesystem::exists(csv_path);
                std::ofstream csv(csv_path, std::ios::binary | std::ios::app);
                if (!exists) csv << "frame,npc_count,render_path,visible,draw_calls,instances,triangles,frame_ms,cpu_submit_ms,gpu_elapsed_ms\n";
                const auto& sample = crowd.stats;
                csv << frame << ',' << crowd.count << ',' << static_cast<int>(crowd.path) << ',' << sample.visible << ','
                    << sample.calls << ',' << sample.instances << ',' << sample.triangles << ','
                    << std::fixed << std::setprecision(4) << GetFrameTime() * 1000.0 << ',' << sample.cpu_submit_ms << ',' << sample.gpu_ms << '\n';
            }

            const float fps = GetFPS();
            DrawText(TextFormat("P3.2 GPU Crowd | %s | case %d | seed %llu", path_name(crowd.path), static_cast<int>(crowd.crowd_case), static_cast<unsigned long long>(crowd.seed)), 16, 14, 22, RAYWHITE);
            DrawText(TextFormat("NPC %d | visible %u | LOD %u/%u/%u | draws %u | instances %llu | triangles %llu", crowd.count, stats.visible, stats.lod[0], stats.lod[1], stats.lod[2], stats.calls, static_cast<unsigned long long>(stats.instances), static_cast<unsigned long long>(stats.triangles)), 16, 43, 18, LIGHTGRAY);
            PROCESS_MEMORY_COUNTERS memory{};
            GetProcessMemoryInfo(GetCurrentProcess(), &memory, sizeof(memory));
            DrawText(TextFormat("FPS %.1f | CPU anim %.3f ms | submit %.3f ms | GPU timer %.3f ms | GL buffers %.2f MiB + textures %.2f MiB", fps, stats.cpu_animation_ms, stats.cpu_submit_ms, stats.gpu_ms, (crowd.gpu_mesh_bytes + crowd.gpu_pose_bytes + crowd.gpu_instance_bytes) / (1024.0f * 1024.0f), crowd.gpu_texture_bytes / (1024.0f * 1024.0f)), 16, 68, 18, GOLD);
            DrawText("A/B/C/D: case | H: archetype cap | J: job | 1..5: R0..R4 | +/-: NPC | R: seed | F: cull | L: LOD | T: pose mode | V: palette | K/;: cache cap | click / [ ]: select", 16, 96, 16, LIGHTGRAY);
            if (crowd.selected >= 0 && crowd.selected < crowd.count) {
                const auto& agent = crowd.manager.agents[crowd.selected];
                DrawText(TextFormat("Selected #%d | job=%s | harmony=%s", crowd.selected, agent.desc.job_id.c_str(), agent.desc.harmony_id.c_str()), 16, 121, 18, SKYBLUE);
                std::string parts = "Parts: ";
                for (const auto& part : agent.desc.parts) parts += part.empty() ? "- " : part + " ";
                DrawText(parts.c_str(), 16, 145, 16, SKYBLUE);
            }
            DrawText(TextFormat("OpenGL %s | %s", gl_version.c_str(), renderer.c_str()), 16, GetScreenHeight() - 30, 15, GRAY);
            if (capture_mode && frame >= 90) { rlDrawRenderBatchActive(); TakeScreenshot(capture_path.c_str()); running = false; }
            EndDrawing();
        }
        crowd.destroy();
    } catch (const std::exception& ex) {
        std::cerr << "GPU crowd viewer error: " << ex.what() << '\n';
        CloseWindow();
        return 4;
    }
    CloseWindow();
    return 0;
}
