#pragma once
// CrowdManager & CharacterRenderer:
// Implements R0 (Baseline individual GLB), R1 (Shared Resources), R2 (Merged Batching),
// R3 (GPU Instancing by shared mesh key), R4 (Hybrid LOD + Instancing + Throttled Anim),
// Case A / B / C, Dense / Dispersed layouts, real CPU + software-rasterizer benchmark metrics.

#include "animation_system.hpp"
#include "asset_registry.hpp"
#include "deterministic_rng.hpp"
#include "mesh_cache.hpp"
#include "palette_runtime.hpp"
#include "vx_types.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

namespace vx {

enum class RenderPath : uint8_t {
    R0_BaselineIndividual = 0, // Individual unshared mesh (15 bone primitives/char), individual palette tex, every-frame anim
    R1_SharedResources = 1,    // Shared skeleton/anim/mesh cache, still 15 bone primitives/char
    R2_BatchedMerged = 2,      // Merged 1-primitive/mesh (JOINTS_0 preserved) + Palette Atlas
    R3_GPUInstanced = 3,       // Instanced by shared mesh key (1 draw per unique mesh!) + Palette Atlas
    R4_HybridLOD = 4,          // Distance LOD0/LOD1/LOD2 + Instancing + PoseCache + Frustum cull
};

enum class CrowdCase : uint8_t {
    CaseA_Identical = 0,       // All NPCs share exact same shape AND same colors
    CaseB_SameShapeDiffColor = 1, // All NPCs share same shape, different colors
    CaseC_DiverseTown = 2,     // Deterministic random town NPCs (varying shapes & colors)
    CaseD_ArchetypeLimited = 3, // Region-limited shape pool with independent color/job variation
};

enum class SpatialLayout : uint8_t {
    Dense = 0,     // Crowded town square (spacing ~1.2m)
    Dispersed = 1, // Wide village/field (spacing ~3.2m, exercises distance LOD & culling)
};

struct NpcAgent {
    CharacterDescriptor desc;
    std::shared_ptr<CharacterMesh> mesh_lod[3];
    size_t palette_row = 0;
    AnimationInstance anim;
    // Game simulation state (decoupled from animation update rate!)
    float pos_x = 0.0f, pos_y = 0.0f, pos_z = 0.0f;
    float yaw = 0.0f;
    float walk_speed = 0.8f;
    float patrol_center_x = 0.0f, patrol_center_z = 0.0f;
    float patrol_radius = 1.5f;
    float patrol_angle = 0.0f;
};

struct FrameMetrics {
    double sim_ms = 0.0;
    double anim_ms = 0.0;
    double batch_ms = 0.0;
    double sw_raster_ms = 0.0;
    double total_cpu_ms = 0.0;
    uint32_t visible_npcs = 0;
    uint32_t anim_evaluated_npcs = 0;
    uint32_t api_draw_calls = 0;
    uint32_t drawn_primitives = 0;
    uint64_t drawn_vertices = 0;
    uint64_t drawn_triangles = 0;
    uint32_t lod_counts[3] = {0, 0, 0};
};

struct CrowdBuildStats {
    double npc_gen_ms = 0.0;
    double compose_and_mesh_ms = 0.0;
    double palette_build_ms = 0.0;
    size_t unique_meshes = 0;
    size_t mesh_cpu_bytes = 0;
    size_t mesh_gpu_bytes = 0;
    size_t palette_gpu_bytes = 0;
    size_t anim_data_bytes = 0;
    double cache_hit_rate = 0.0;
};

class CrowdManager {
public:
    std::vector<NpcAgent> agents;
    MeshCache mesh_cache{2048};
    PaletteRuntime palette_rt;
    PoseCache pose_cache;
    CrowdBuildStats build_stats{};

    void setup(
        const AssetRegistry& reg,
        const CharacterGenerator& gen,
        const std::string& palette_json_path,
        int count,
        CrowdCase crowd_case,
        SpatialLayout layout,
        RenderPath rpath,
        LodStrategy lod_strat = LodStrategy::FeaturePreserving,
        uint64_t base_seed = 202600,
        const std::string& requested_job = "",
        int archetype_limit = 64
    ) {
        agents.clear();
        mesh_cache.clear();
        palette_rt.load_spec(palette_json_path);
        pose_cache.build(reg.skeleton, reg.animations, 30.0f);

        auto t_gen0 = std::chrono::steady_clock::now();
        agents.resize(count);
        CharacterDescriptor proto = gen.generate(base_seed, requested_job.empty() ? "villager" : requested_job);
        PCG32 layout_rng(base_seed ^ 0x9E3779B97F4A7C15ULL);
        std::vector<CharacterDescriptor> archetypes;
        if (crowd_case == CrowdCase::CaseD_ArchetypeLimited) {
            const int pool_size = archetype_limit <= 0 ? count : std::min(count, std::max(1, archetype_limit));
            archetypes.reserve(static_cast<size_t>(pool_size));
            for (int i = 0; i < pool_size; ++i) archetypes.push_back(gen.generate(base_seed + 100000 + i, requested_job));
        }

        int grid_side = std::max(1, static_cast<int>(std::ceil(std::sqrt(static_cast<double>(count)))));
        float spacing = (layout == SpatialLayout::Dense) ? 1.25f : 3.20f;

        for (int i = 0; i < count; ++i) {
            NpcAgent& ag = agents[i];
            if (crowd_case == CrowdCase::CaseA_Identical) {
                ag.desc = proto;
                ag.desc.npc_id = "npc_a_" + std::to_string(i);
            } else if (crowd_case == CrowdCase::CaseB_SameShapeDiffColor) {
                CharacterDescriptor rnd = gen.generate(base_seed + i, requested_job);
                ag.desc = proto;
                ag.desc.npc_id = rnd.npc_id;
                ag.desc.colors = rnd.colors;
                ag.desc.harmony_id = rnd.harmony_id;
                ag.desc.seed = rnd.seed;
                ag.desc.job_id = rnd.job_id;
            } else if (crowd_case == CrowdCase::CaseD_ArchetypeLimited) {
                CharacterDescriptor colors = gen.generate(base_seed + i, requested_job);
                ag.desc = archetypes[static_cast<size_t>(i) % archetypes.size()];
                ag.desc.npc_id = colors.npc_id;
                ag.desc.colors = colors.colors;
                ag.desc.harmony_id = colors.harmony_id;
                ag.desc.job_id = colors.job_id;
                ag.desc.seed = colors.seed;
            } else {
                ag.desc = gen.generate(base_seed + i, requested_job);
            }

            int gx = i % grid_side;
            int gz = i / grid_side;
            float jx = (static_cast<float>(layout_rng.next_bounded(100)) / 100.0f - 0.5f) * 0.4f;
            float jz = (static_cast<float>(layout_rng.next_bounded(100)) / 100.0f - 0.5f) * 0.4f;
            ag.patrol_center_x = (gx - grid_side * 0.5f) * spacing + jx;
            ag.patrol_center_z = (gz - grid_side * 0.5f) * spacing + jz;
            ag.pos_x = ag.patrol_center_x;
            ag.pos_z = ag.patrol_center_z;
            ag.patrol_angle = static_cast<float>(layout_rng.next_bounded(360)) * 0.0174533f;
            ag.yaw = ag.patrol_angle;

            // Random animation clip (Idle/Walk) and random initial phase
            ag.anim.clip_idx = static_cast<int>(layout_rng.next_bounded(2)); // 0=Idle, 1=Walk (or index of Walk)
            ag.anim.time_sec = static_cast<float>(layout_rng.next_bounded(1000)) / 1000.0f;
            ag.anim.speed = 0.85f + static_cast<float>(layout_rng.next_bounded(30)) / 100.0f;
            ag.anim.state = AnimationPlaybackState::Playing;
        }
        auto t_gen1 = std::chrono::steady_clock::now();

        // Build meshes (R0 simulates unshared individual meshes; R1-R4 use MeshCache!)
        auto t_m0 = std::chrono::steady_clock::now();
        size_t unshared_cpu = 0, unshared_gpu = 0;
        for (int i = 0; i < count; ++i) {
            std::vector<std::string> pids(agents[i].desc.parts.begin(), agents[i].desc.parts.end());
            if (rpath == RenderPath::R0_BaselineIndividual) {
                // Build/cache once then clone to reflect unshared memory without wasting 10min on 1000x redundant voxel builds
                auto proto_m = mesh_cache.get_or_build(reg, pids, 0, LodStrategy::None_LOD0);
                agents[i].mesh_lod[0] = std::make_shared<CharacterMesh>(*proto_m);
                unshared_cpu += proto_m->cpu_bytes();
                unshared_gpu += proto_m->gpu_bytes();
            } else {
                agents[i].mesh_lod[0] = mesh_cache.get_or_build(reg, pids, 0, LodStrategy::None_LOD0);
                if (rpath == RenderPath::R4_HybridLOD) {
                    agents[i].mesh_lod[1] = mesh_cache.get_or_build(reg, pids, 1, lod_strat);
                    agents[i].mesh_lod[2] = mesh_cache.get_or_build(reg, pids, 2, lod_strat);
                }
            }
        }
        auto t_m1 = std::chrono::steady_clock::now();

        // Build palettes
        auto t_p0 = std::chrono::steady_clock::now();
        std::vector<Palette256> pals(count);
        for (int i = 0; i < count; ++i) {
            pals[i] = palette_rt.build_palette(agents[i].desc.colors);
            agents[i].palette_row = static_cast<size_t>(i);
        }
        palette_rt.allocate_crowd_palettes(pals);
        auto t_p1 = std::chrono::steady_clock::now();

        build_stats.npc_gen_ms = std::chrono::duration<double, std::milli>(t_gen1 - t_gen0).count();
        build_stats.compose_and_mesh_ms = std::chrono::duration<double, std::milli>(t_m1 - t_m0).count();
        build_stats.palette_build_ms = std::chrono::duration<double, std::milli>(t_p1 - t_p0).count();
        build_stats.unique_meshes = (rpath == RenderPath::R0_BaselineIndividual) ? static_cast<size_t>(count) : mesh_cache.stats().entries;
        build_stats.mesh_cpu_bytes = (rpath == RenderPath::R0_BaselineIndividual) ? unshared_cpu : mesh_cache.stats().total_cpu_bytes;
        build_stats.mesh_gpu_bytes = (rpath == RenderPath::R0_BaselineIndividual) ? unshared_gpu : mesh_cache.stats().total_gpu_bytes;
        PaletteStrategy pstrat = (rpath == RenderPath::R0_BaselineIndividual || rpath == RenderPath::R1_SharedResources)
            ? PaletteStrategy::A_IndividualTexture : PaletteStrategy::B_Atlas2D;
        build_stats.palette_gpu_bytes = PaletteRuntime::estimate_gpu_bytes(count, pstrat);
        build_stats.anim_data_bytes = (rpath == RenderPath::R0_BaselineIndividual)
            ? static_cast<size_t>(count) * 38884 : (38884 + pose_cache.memory_bytes());
        build_stats.cache_hit_rate = mesh_cache.stats().hit_rate();
    }

    FrameMetrics step_frame(
        const AssetRegistry& reg,
        RenderPath rpath,
        AnimOptMode anim_mode,
        float dt_sec,
        Vec3f cam_pos,
        bool enable_frustum_cull = false
    ) {
        FrameMetrics fm{};
        auto t0 = std::chrono::steady_clock::now();

        // 1. Game simulation update (ALWAYS full rate, decoupled from animation throttling!)
        for (auto& ag : agents) {
            ag.patrol_angle += dt_sec * 0.45f;
            float nx = ag.patrol_center_x + std::cos(ag.patrol_angle) * ag.patrol_radius;
            float nz = ag.patrol_center_z + std::sin(ag.patrol_angle) * ag.patrol_radius;
            ag.yaw = std::atan2(nx - ag.pos_x, nz - ag.pos_z);
            ag.pos_x = nx;
            ag.pos_z = nz;
            ag.anim.advance(reg.animations, dt_sec);
        }
        auto t1 = std::chrono::steady_clock::now();

        // 2. Visibility + LOD selection + Animation update
        std::unordered_map<const CharacterMesh*, uint32_t> instance_batches;
        for (auto& ag : agents) {
            float dx = ag.pos_x - cam_pos.x;
            float dy = ag.pos_y - cam_pos.y;
            float dz = ag.pos_z - cam_pos.z;
            float dist = std::sqrt(dx * dx + dy * dy + dz * dz);

            // Simple camera frustum / range cull for dispersed layouts when enabled
            if (enable_frustum_cull && dist > 38.0f) continue;
            fm.visible_npcs++;

            int lod = 0;
            if (rpath == RenderPath::R4_HybridLOD) {
                if (dist > 20.0f && ag.mesh_lod[2]) lod = 2;
                else if (dist > 10.0f && ag.mesh_lod[1]) lod = 1;
            }
            fm.lod_counts[lod]++;
            const CharacterMesh* m = ag.mesh_lod[lod] ? ag.mesh_lod[lod].get() : ag.mesh_lod[0].get();

            // Animation update decision
            bool do_anim = true;
            if (anim_mode == AnimOptMode::DistanceThrottled || anim_mode == AnimOptMode::HybridPoseAndLod) {
                float interval = (dist > 26.0f) ? 0.133f : (dist > 15.0f ? 0.066f : (dist > 8.0f ? 0.033f : 0.0f));
                ag.anim.anim_accum += dt_sec;
                if (ag.anim.dirty || ag.anim.anim_accum >= interval) {
                    ag.anim.anim_accum = 0.0f;
                    ag.anim.dirty = false;
                } else {
                    do_anim = false;
                }
            } else if (anim_mode == AnimOptMode::ScreenSizeThrottled) {
                float approx_px = (1.6f / std::max(1.0f, dist)) * 720.0f;
                float interval = (approx_px < 36.0f) ? 0.133f : (approx_px < 72.0f ? 0.066f : 0.0f);
                ag.anim.anim_accum += dt_sec;
                if (ag.anim.dirty || ag.anim.anim_accum >= interval) {
                    ag.anim.anim_accum = 0.0f;
                    ag.anim.dirty = false;
                } else {
                    do_anim = false;
                }
            }

            if (do_anim) {
                fm.anim_evaluated_npcs++;
                if (anim_mode == AnimOptMode::PoseCached || anim_mode == AnimOptMode::HybridPoseAndLod) {
                    ag.anim.skin_matrices = pose_cache.lookup(ag.anim.clip_idx, ag.anim.time_sec);
                } else {
                    evaluate_fk_skin_matrices(reg.skeleton, reg.animations, ag.anim.clip_idx, ag.anim.time_sec, ag.anim.skin_matrices);
                }
            }

            // 3. Draw call & triangle accounting by RenderPath
            fm.drawn_vertices += m->vertices.size();
            fm.drawn_triangles += m->indices.size() / 3;
            if (rpath == RenderPath::R0_BaselineIndividual || rpath == RenderPath::R1_SharedResources) {
                uint32_t prims = static_cast<uint32_t>(m->bone_primitives.size());
                fm.api_draw_calls += prims;
                fm.drawn_primitives += prims;
            } else if (rpath == RenderPath::R2_BatchedMerged) {
                fm.api_draw_calls += 1;
                fm.drawn_primitives += 1;
            } else {
                // R3 / R4: GPU Instancing batches identical CharacterMesh* together
                instance_batches[m]++;
            }
        }
        auto t2 = std::chrono::steady_clock::now();

        if (rpath == RenderPath::R3_GPUInstanced || rpath == RenderPath::R4_HybridLOD) {
            fm.api_draw_calls = static_cast<uint32_t>(instance_batches.size());
            fm.drawn_primitives = static_cast<uint32_t>(instance_batches.size());
        }
        auto t3 = std::chrono::steady_clock::now();

        fm.sim_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
        fm.anim_ms = std::chrono::duration<double, std::milli>(t2 - t1).count();
        fm.batch_ms = std::chrono::duration<double, std::milli>(t3 - t2).count();
        fm.total_cpu_ms = fm.sim_ms + fm.anim_ms + fm.batch_ms;
        return fm;
    }

    // Software quarter-view rasterizer (Z-buffered triangle rasterizer) to produce visual verification PPMs
    // and measure real CPU software-rendering cost (clearly labeled as software rasterization, NOT GPU FPS!)
    double render_software_quarter_view_ppm(
        const std::string& out_ppm,
        int width, int height,
        Vec3f cam_pos, Vec3f target,
        int max_agents = -1,
        int force_lod = -1
    ) const {
        auto t0 = std::chrono::steady_clock::now();
        std::vector<uint8_t> fb(static_cast<size_t>(width) * height * 3, 28);
        // Subtle sky gradient
        for (int y = 0; y < height; ++y) {
            uint8_t r = static_cast<uint8_t>(24 + (y * 18) / height);
            uint8_t g = static_cast<uint8_t>(30 + (y * 22) / height);
            uint8_t b = static_cast<uint8_t>(42 + (y * 26) / height);
            for (int x = 0; x < width; ++x) {
                size_t p = (static_cast<size_t>(y) * width + x) * 3;
                fb[p] = r; fb[p + 1] = g; fb[p + 2] = b;
            }
        }
        std::vector<float> zbuf(static_cast<size_t>(width) * height, 1e9f);

        // Camera basis
        auto sub = [](Vec3f a, Vec3f b) -> Vec3f { return {a.x - b.x, a.y - b.y, a.z - b.z}; };
        auto norm3 = [](Vec3f v) -> Vec3f {
            float l = std::sqrt(v.x * v.x + v.y * v.y + v.z * v.z) + 1e-8f;
            return {v.x / l, v.y / l, v.z / l};
        };
        auto cross = [](Vec3f a, Vec3f b) -> Vec3f {
            return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
        };
        auto dot3 = [](Vec3f a, Vec3f b) -> float { return a.x * b.x + a.y * b.y + a.z * b.z; };

        Vec3f fwd = norm3(sub(target, cam_pos));
        Vec3f right = norm3(cross(fwd, {0, 1, 0}));
        Vec3f up = cross(right, fwd);
        float fov_scale = 0.5f * static_cast<float>(height) / std::tan(40.0f * 0.5f * 0.0174533f);
        Vec3f light_dir = norm3({0.45f, 0.85f, 0.35f});

        int limit = (max_agents < 0) ? static_cast<int>(agents.size()) : std::min(max_agents, static_cast<int>(agents.size()));
        for (int ai = 0; ai < limit; ++ai) {
            const NpcAgent& ag = agents[ai];
            int lod = (force_lod >= 0 && force_lod <= 2 && ag.mesh_lod[force_lod]) ? force_lod : 0;
            const CharacterMesh* m = ag.mesh_lod[lod] ? ag.mesh_lod[lod].get() : ag.mesh_lod[0].get();
            if (!m) continue;

            float cy = std::cos(ag.yaw), sy = std::sin(ag.yaw);
            // Transform vertices into screen space
            std::vector<Vec3f> spts(m->vertices.size());
            std::vector<Vec3f> wnrms(m->vertices.size());
            for (size_t vi = 0; vi < m->vertices.size(); ++vi) {
                const Vertex& v = m->vertices[vi];
                const Mat4f& sm = ag.anim.skin_matrices[v.joint_id];
                float lx = sm.m[0] * v.px + sm.m[4] * v.py + sm.m[8]  * v.pz + sm.m[12];
                float ly = sm.m[1] * v.px + sm.m[5] * v.py + sm.m[9]  * v.pz + sm.m[13];
                float lz = sm.m[2] * v.px + sm.m[6] * v.py + sm.m[10] * v.pz + sm.m[14];
                Vec3f wp{cy * lx + sy * lz + ag.pos_x, ly + ag.pos_y, -sy * lx + cy * lz + ag.pos_z};
                Vec3f d = sub(wp, cam_pos);
                float cz = dot3(d, fwd);
                float cx = dot3(d, right);
                float cy_c = dot3(d, up);
                if (cz > 0.1f) {
                    spts[vi] = {width * 0.5f + (cx / cz) * fov_scale, height * 0.5f - (cy_c / cz) * fov_scale, cz};
                } else {
                    spts[vi] = {-1e6f, -1e6f, -1.0f};
                }
                float nx = sm.m[0] * v.nx + sm.m[4] * v.ny + sm.m[8] * v.nz;
                float ny = sm.m[1] * v.nx + sm.m[5] * v.ny + sm.m[9] * v.nz;
                float nz = sm.m[2] * v.nx + sm.m[6] * v.ny + sm.m[10] * v.nz;
                wnrms[vi] = {cy * nx + sy * nz, ny, -sy * nx + cy * nz};
            }

            for (size_t ti = 0; ti + 2 < m->indices.size(); ti += 3) {
                uint32_t i0 = m->indices[ti], i1 = m->indices[ti + 1], i2 = m->indices[ti + 2];
                Vec3f p0 = spts[i0], p1 = spts[i1], p2 = spts[i2];
                if (p0.z <= 0.1f || p1.z <= 0.1f || p2.z <= 0.1f) continue;

                float minx = std::min({p0.x, p1.x, p2.x});
                float maxx = std::max({p0.x, p1.x, p2.x});
                float miny = std::min({p0.y, p1.y, p2.y});
                float maxy = std::max({p0.y, p1.y, p2.y});
                int x0 = std::max(0, static_cast<int>(std::floor(minx)));
                int x1 = std::min(width - 1, static_cast<int>(std::ceil(maxx)));
                int y0 = std::max(0, static_cast<int>(std::floor(miny)));
                int y1 = std::min(height - 1, static_cast<int>(std::ceil(maxy)));
                if (x0 > x1 || y0 > y1) continue;

                float area = (p1.x - p0.x) * (p2.y - p0.y) - (p2.x - p0.x) * (p1.y - p0.y);
                if (std::fabs(area) < 1e-4f) continue;
                float inv_area = 1.0f / area;

                RGBA8 col = palette_rt.sample(ag.palette_row, m->vertices[i0].pal_idx);
                float nl = std::max(0.0f, dot3(wnrms[i0], light_dir));
                float shade = 0.62f + 0.38f * nl;
                uint8_t cr = static_cast<uint8_t>(std::min(255.0f, col.r * shade));
                uint8_t cg = static_cast<uint8_t>(std::min(255.0f, col.g * shade));
                uint8_t cb = static_cast<uint8_t>(std::min(255.0f, col.b * shade));

                for (int y = y0; y <= y1; ++y) {
                    float py = y + 0.5f;
                    for (int x = x0; x <= x1; ++x) {
                        float px = x + 0.5f;
                        float w0 = ((p1.x - px) * (p2.y - py) - (p2.x - px) * (p1.y - py)) * inv_area;
                        float w1 = ((p2.x - px) * (p0.y - py) - (p0.x - px) * (p2.y - py)) * inv_area;
                        float w2 = 1.0f - w0 - w1;
                        if (w0 >= 0.0f && w1 >= 0.0f && w2 >= 0.0f) {
                            float z = w0 * p0.z + w1 * p1.z + w2 * p2.z;
                            size_t pidx = static_cast<size_t>(y) * width + x;
                            if (z < zbuf[pidx]) {
                                zbuf[pidx] = z;
                                fb[pidx * 3 + 0] = cr;
                                fb[pidx * 3 + 1] = cg;
                                fb[pidx * 3 + 2] = cb;
                            }
                        }
                    }
                }
            }
        }

        if (!out_ppm.empty()) {
            std::ofstream ofs(out_ppm, std::ios::binary);
            ofs << "P6\n" << width << " " << height << "\n255\n";
            ofs.write(reinterpret_cast<const char*>(fb.data()), static_cast<std::streamsize>(fb.size()));
        }
        auto t1 = std::chrono::steady_clock::now();
        return std::chrono::duration<double, std::milli>(t1 - t0).count();
    }
};

} // namespace vx
