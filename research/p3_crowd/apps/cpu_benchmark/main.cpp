// P3 C++17 Crowd Benchmark & Stress Test Harness
// Executes real Release (-O3) CPU + software-rasterizer benchmarks across:
// - Counts: 1, 10, 50, 100, 250, 500, 1000 NPCs
// - Cases: Case A (identical), Case B (same shape / diff colors), Case C (diverse random town)
// - Layouts: Dense vs Dispersed
// - RenderPaths: R0 (Baseline individual), R1 (Shared), R2 (Batched merged), R3 (GPU Instanced), R4 (Hybrid LOD)
// - LOD strategies: Simple, Majority, Silhouette, BoneBoundary, FeaturePreserving (LOD0/1/2)
// - Animation optimizations: EveryFrame, DistanceThrottled, ScreenSizeThrottled, PoseCached, HybridPoseAndLod
// - Palette strategies: A (Individual), B (2D Atlas), C (TextureArray), D (BufferTable)

#include "animation_system.hpp"
#include "asset_registry.hpp"
#include "character_composer.hpp"
#include "crowd_manager.hpp"
#include "deterministic_rng.hpp"
#include "palette_runtime.hpp"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <sstream>
#include <set>
#include <string>
#include <vector>

using namespace vx;

struct DistStats {
    double mean = 0, median = 0, p95 = 0, p99 = 0;
};

static DistStats calc_stats(std::vector<double> v) {
    if (v.empty()) return {};
    std::sort(v.begin(), v.end());
    double sum = std::accumulate(v.begin(), v.end(), 0.0);
    auto pct = [&](double p) {
        size_t idx = std::min(v.size() - 1, static_cast<size_t>(std::floor(p * (v.size() - 1))));
        return v[idx];
    };
    return {sum / v.size(), pct(0.50), pct(0.95), pct(0.99)};
}

static const char* rpath_name(RenderPath r) {
    switch (r) {
        case RenderPath::R0_BaselineIndividual: return "R0_Baseline";
        case RenderPath::R1_SharedResources:    return "R1_Shared";
        case RenderPath::R2_BatchedMerged:      return "R2_Batched";
        case RenderPath::R3_GPUInstanced:       return "R3_Instanced";
        case RenderPath::R4_HybridLOD:          return "R4_HybridLOD";
    }
    return "Unknown";
}

static const char* case_name(CrowdCase c) {
    switch (c) {
        case CrowdCase::CaseA_Identical:          return "CaseA_Identical";
        case CrowdCase::CaseB_SameShapeDiffColor: return "CaseB_SameShapeDiffColor";
        case CrowdCase::CaseC_DiverseTown:        return "CaseC_DiverseTown";
        case CrowdCase::CaseD_ArchetypeLimited:   return "CaseD_ArchetypeLimited";
    }
    return "Unknown";
}

static const char* lod_strat_name(LodStrategy s) {
    switch (s) {
        case LodStrategy::None_LOD0:              return "LOD0_Ref";
        case LodStrategy::SimpleCoarsen:          return "SimpleCoarsen";
        case LodStrategy::MajorityMaterial:       return "MajorityMaterial";
        case LodStrategy::SilhouettePriority:     return "SilhouettePriority";
        case LodStrategy::BoneBoundaryPreserving: return "BoneBoundaryPreserving";
        case LodStrategy::FeaturePreserving:      return "FeaturePreserving";
    }
    return "Unknown";
}

static const char* anim_mode_name(AnimOptMode m) {
    switch (m) {
        case AnimOptMode::EveryFrame:          return "EveryFrame_FK";
        case AnimOptMode::DistanceThrottled:   return "DistanceThrottled_FK";
        case AnimOptMode::ScreenSizeThrottled: return "ScreenSizeThrottled_FK";
        case AnimOptMode::PoseCached:          return "PoseCached_O1";
        case AnimOptMode::HybridPoseAndLod:    return "Hybrid_CullThrottlePose";
    }
    return "Unknown";
}

int main(int argc, char** argv) {
    std::string root = (argc > 1) ? argv[1] : ".";
    std::string raw_dir = root + "/benchmarks/raw";
    std::string sum_dir = root + "/benchmarks/summaries";
    std::string prev_dir = root + "/previews";

    AssetRegistry reg;
    reg.load_from_project(root);
    CharacterGenerator gen;
    gen.load_configs(root + "/configs/npc_profiles.json", root + "/configs/color_harmonies.json", reg.incompatible_map);
    std::string pal_path = root + "/configs/palette.json";

    // Optional single-NPC inspection CLI flag
    if (argc >= 3 && std::string(argv[2]) == "--inspect-npc") {
        uint64_t seed = (argc >= 4) ? std::stoull(argv[3]) : 202600ULL;
        auto d = gen.generate(seed, "");
        std::cout << "NPC " << d.npc_id << " job=" << d.job_id << " harmony=" << d.harmony_id << "\n";
        for (int s = 0; s < NUM_SLOTS; ++s) {
            std::cout << "  " << SLOTS_ORDER[s] << ": " << (d.parts[s].empty() ? "None" : d.parts[s]) << "\n";
        }
        return 0;
    }

    // -----------------------------------------------------------------------
    // 1. LOD Strategy Study (6 presets x LOD0/1/2 x 5 coarsening strategies)
    // -----------------------------------------------------------------------
    std::cout << "=== 1. LOD Generation Study ===\n";
    std::ofstream lod_csv(raw_dir + "/lod_study.csv");
    lod_csv << "preset,lod_level,strategy,vertices,triangles,tri_ratio_vs_lod0,vert_ratio_vs_lod0,foot_y_min,mesh_ms,gpu_kb\n";

    std::vector<std::string> preset_files = {
        "preset_adventurer", "preset_artisan", "preset_knight",
        "preset_merchant", "preset_scout", "preset_villager"
    };
    std::vector<LodStrategy> strats = {
        LodStrategy::SimpleCoarsen,
        LodStrategy::MajorityMaterial,
        LodStrategy::SilhouettePriority,
        LodStrategy::BoneBoundaryPreserving,
        LodStrategy::FeaturePreserving,
    };

    for (const auto& pid : preset_files) {
        JsonValue pr = load_json_file(root + "/presets/" + pid + ".json");
        std::vector<std::string> pids;
        for (const auto& kv : pr.at("parts").obj) {
            if (!kv.second.is_null()) pids.push_back(kv.second.as_str());
        }
        ComposedVoxelState comp = CharacterComposer::compose_voxels(reg, pids);
        CharacterMesh m0 = CharacterComposer::build_mesh(reg, comp, 0, LodStrategy::None_LOD0);
        size_t t0 = m0.indices.size() / 3;
        size_t v0 = m0.vertices.size();
        lod_csv << pid << ",0,LOD0_Ref," << v0 << "," << t0 << ",1.000,1.000,"
                << std::fixed << std::setprecision(4) << m0.bbox_min[1] << ","
                << m0.mesh_ms << "," << (m0.gpu_bytes() / 1024.0) << "\n";

        for (int lod : {1, 2}) {
            for (LodStrategy st : strats) {
                CharacterMesh ml = CharacterComposer::build_mesh(reg, comp, lod, st);
                size_t tl = ml.indices.size() / 3;
                size_t vl = ml.vertices.size();
                lod_csv << pid << "," << lod << "," << lod_strat_name(st) << ","
                        << vl << "," << tl << ","
                        << std::fixed << std::setprecision(4)
                        << (static_cast<double>(tl) / t0) << ","
                        << (static_cast<double>(vl) / v0) << ","
                        << ml.bbox_min[1] << ","
                        << ml.mesh_ms << ","
                        << (ml.gpu_bytes() / 1024.0) << "\n";
            }
        }
    }
    lod_csv.close();

    // Render visual LOD0 / LOD1 / LOD2 comparison PPMs on preset_adventurer at 128px
    {
        CrowdManager cm;
        cm.setup(reg, gen, pal_path, 1, CrowdCase::CaseA_Identical, SpatialLayout::Dense,
                 RenderPath::R4_HybridLOD, LodStrategy::FeaturePreserving, 202600);
        // Set exact origin & front-quarter yaw
        cm.agents[0].pos_x = 0.0f; cm.agents[0].pos_y = 0.0f; cm.agents[0].pos_z = 0.0f;
        cm.agents[0].yaw = 0.0f;
        evaluate_fk_skin_matrices(reg.skeleton, reg.animations, 0, 0.0f, cm.agents[0].anim.skin_matrices);
        Vec3f cam{1.55f, 1.35f, 2.20f}, tgt{0.0f, 0.80f, 0.0f};
        for (int lod = 0; lod <= 2; ++lod) {
            cm.render_software_quarter_view_ppm(prev_dir + "/p3_lod" + std::to_string(lod) + "_128.ppm", 128, 128, cam, tgt, 1, lod);
        }
    }

    // -----------------------------------------------------------------------
    // 2. Crowd Scaling Matrix: 1/10/50/100/250/500/1000 x Case A/B/C x R0..R4
    // -----------------------------------------------------------------------
    std::cout << "=== 2. Crowd Scaling & RenderPath Benchmark ===\n";
    std::ofstream crowd_csv(raw_dir + "/crowd_scaling.csv");
    crowd_csv << "count,case,layout,render_path,anim_mode,unique_meshes,cache_hit_rate,npc_gen_ms,compose_mesh_ms,"
              << "mesh_cpu_kb,mesh_gpu_kb,palette_gpu_kb,anim_kb,"
              << "visible_npcs,anim_eval_npcs,api_draw_calls,drawn_tris,drawn_verts,"
              << "lod0_cnt,lod1_cnt,lod2_cnt,cpu_mean_ms,cpu_median_ms,cpu_p95_ms,cpu_p99_ms\n";

    std::vector<int> counts = {1, 10, 50, 100, 250, 500, 1000};
    std::vector<CrowdCase> cases = {
        CrowdCase::CaseA_Identical,
        CrowdCase::CaseB_SameShapeDiffColor,
        CrowdCase::CaseC_DiverseTown,
    };
    std::vector<RenderPath> rpaths = {
        RenderPath::R0_BaselineIndividual,
        RenderPath::R1_SharedResources,
        RenderPath::R2_BatchedMerged,
        RenderPath::R3_GPUInstanced,
        RenderPath::R4_HybridLOD,
    };

    const int WARMUP_FRAMES = 10;
    const int MEASURED_FRAMES = 60;
    Vec3f cam_pos{0.0f, 12.0f, 18.0f};

    for (CrowdCase cc : cases) {
        for (int n : counts) {
            for (RenderPath rp : rpaths) {
                AnimOptMode am = (rp == RenderPath::R4_HybridLOD)
                    ? AnimOptMode::HybridPoseAndLod : AnimOptMode::EveryFrame;
                SpatialLayout lay = (rp == RenderPath::R4_HybridLOD)
                    ? SpatialLayout::Dispersed : SpatialLayout::Dense;

                CrowdManager cm;
                cm.setup(reg, gen, pal_path, n, cc, lay, rp, LodStrategy::FeaturePreserving, 202600);

                for (int f = 0; f < WARMUP_FRAMES; ++f) {
                    cm.step_frame(reg, rp, am, 1.0f / 60.0f, cam_pos, rp == RenderPath::R4_HybridLOD);
                }
                std::vector<double> cpu_times;
                cpu_times.reserve(MEASURED_FRAMES);
                FrameMetrics last_fm{};
                for (int f = 0; f < MEASURED_FRAMES; ++f) {
                    last_fm = cm.step_frame(reg, rp, am, 1.0f / 60.0f, cam_pos, rp == RenderPath::R4_HybridLOD);
                    cpu_times.push_back(last_fm.total_cpu_ms);
                }
                DistStats ds = calc_stats(cpu_times);

                crowd_csv << n << "," << case_name(cc) << ","
                          << (lay == SpatialLayout::Dense ? "Dense" : "Dispersed") << ","
                          << rpath_name(rp) << "," << anim_mode_name(am) << ","
                          << cm.build_stats.unique_meshes << ","
                          << std::fixed << std::setprecision(4) << cm.build_stats.cache_hit_rate << ","
                          << cm.build_stats.npc_gen_ms << "," << cm.build_stats.compose_and_mesh_ms << ","
                          << (cm.build_stats.mesh_cpu_bytes / 1024.0) << ","
                          << (cm.build_stats.mesh_gpu_bytes / 1024.0) << ","
                          << (cm.build_stats.palette_gpu_bytes / 1024.0) << ","
                          << (cm.build_stats.anim_data_bytes / 1024.0) << ","
                          << last_fm.visible_npcs << "," << last_fm.anim_evaluated_npcs << ","
                          << last_fm.api_draw_calls << "," << last_fm.drawn_triangles << "," << last_fm.drawn_vertices << ","
                          << last_fm.lod_counts[0] << "," << last_fm.lod_counts[1] << "," << last_fm.lod_counts[2] << ","
                          << ds.mean << "," << ds.median << "," << ds.p95 << "," << ds.p99 << "\n";
            }
        }
    }
    crowd_csv.close();

    // -----------------------------------------------------------------------
    // 3. Animation Optimization A/B Study (100 / 500 / 1000 NPCs, Dispersed)
    // -----------------------------------------------------------------------
    std::cout << "=== 3. Animation Optimization A/B Study ===\n";
    std::ofstream anim_csv(raw_dir + "/animation_opt.csv");
    anim_csv << "count,anim_mode,visible_npcs,anim_eval_npcs,anim_mean_ms,total_cpu_mean_ms,total_cpu_p95_ms,total_cpu_p99_ms\n";
    std::vector<AnimOptMode> amodes = {
        AnimOptMode::EveryFrame,
        AnimOptMode::DistanceThrottled,
        AnimOptMode::ScreenSizeThrottled,
        AnimOptMode::PoseCached,
        AnimOptMode::HybridPoseAndLod,
    };
    for (int n : {100, 500, 1000}) {
        CrowdManager cm;
        cm.setup(reg, gen, pal_path, n, CrowdCase::CaseC_DiverseTown, SpatialLayout::Dispersed,
                 RenderPath::R3_GPUInstanced, LodStrategy::FeaturePreserving, 202600);
        for (AnimOptMode am : amodes) {
            for (int f = 0; f < 10; ++f) cm.step_frame(reg, RenderPath::R3_GPUInstanced, am, 1.0f / 60.0f, cam_pos, am == AnimOptMode::HybridPoseAndLod);
            std::vector<double> tot_ms, anim_ms;
            FrameMetrics last_fm{};
            for (int f = 0; f < 60; ++f) {
                last_fm = cm.step_frame(reg, RenderPath::R3_GPUInstanced, am, 1.0f / 60.0f, cam_pos, am == AnimOptMode::HybridPoseAndLod);
                tot_ms.push_back(last_fm.total_cpu_ms);
                anim_ms.push_back(last_fm.anim_ms);
            }
            DistStats dt = calc_stats(tot_ms);
            DistStats da = calc_stats(anim_ms);
            anim_csv << n << "," << anim_mode_name(am) << "," << last_fm.visible_npcs << ","
                     << last_fm.anim_evaluated_npcs << "," << std::fixed << std::setprecision(4)
                     << da.mean << "," << dt.mean << "," << dt.p95 << "," << dt.p99 << "\n";
        }
    }
    anim_csv.close();

    // -----------------------------------------------------------------------
    // 4. Software Rasterizer Quarter-View Stress Measurement (10 / 50 / 100 NPCs)
    // -----------------------------------------------------------------------
    std::cout << "=== 4. Software Rasterizer Quarter-View Verification ===\n";
    std::ofstream sw_csv(raw_dir + "/software_rasterizer.csv");
    sw_csv << "count,resolution,sw_raster_ms,sw_fps_equiv,note\n";
    for (int n : {10, 50, 100}) {
        CrowdManager cm;
        cm.setup(reg, gen, pal_path, n, CrowdCase::CaseC_DiverseTown, SpatialLayout::Dense,
                 RenderPath::R3_GPUInstanced, LodStrategy::FeaturePreserving, 202600);
        cm.step_frame(reg, RenderPath::R3_GPUInstanced, AnimOptMode::PoseCached, 0.0f, cam_pos, false);
        float d = (n == 10) ? 7.5f : (n == 50 ? 12.5f : 16.5f);
        double ms = cm.render_software_quarter_view_ppm(
            prev_dir + "/p3_crowd_" + std::to_string(n) + ".ppm",
            640, 360, {d * 0.7f, d * 0.65f, d}, {0.0f, 0.8f, 0.0f}, n, 0
        );
        sw_csv << n << ",640x360," << std::fixed << std::setprecision(2) << ms << ","
               << (1000.0 / std::max(0.01, ms)) << ",CPU_software_rasterizer_NOT_GPU\n";
    }
    sw_csv.close();

    // -----------------------------------------------------------------------
    // 5. Palette Strategy A/B/C/D Memory & Batching Comparison Table
    // -----------------------------------------------------------------------
    std::ofstream pal_csv(raw_dir + "/palette_strategies.csv");
    pal_csv << "count,strategy,gpu_bytes,breaks_instancing,row_bleed_risk\n";
    for (int n : {10, 100, 1000}) {
        pal_csv << n << ",A_IndividualTexture," << PaletteRuntime::estimate_gpu_bytes(n, PaletteStrategy::A_IndividualTexture) << ",yes,none\n";
        pal_csv << n << ",B_Atlas2D_texelFetch," << PaletteRuntime::estimate_gpu_bytes(n, PaletteStrategy::B_Atlas2D) << ",no,none_with_texelFetch\n";
        pal_csv << n << ",C_TextureArray," << PaletteRuntime::estimate_gpu_bytes(n, PaletteStrategy::C_TextureArray) << ",no,none\n";
        pal_csv << n << ",D_BufferTable_SSBO," << PaletteRuntime::estimate_gpu_bytes(n, PaletteStrategy::D_BufferTable) << ",no,none\n";
    }
    pal_csv.close();

    // -----------------------------------------------------------------------
    // 6. Case D: independent archetype, palette, and job diversity counts
    // -----------------------------------------------------------------------
    std::cout << "=== 6. Case D Archetype Diversity Study ===\n";
    std::ofstream diversity_csv(raw_dir + "/archetype_diversity.csv");
    diversity_csv << "npc_count,seed,archetype_cap,pool_size,unique_shapes,unique_palettes,unique_full_appearances,"
                     "full_appearance_duplicate_rate,distinct_jobs,generation_ms\n";
    constexpr int DIVERSITY_NPCS = 1000;
    constexpr uint64_t DIVERSITY_SEED = 202600;
    for (int cap : {16, 32, 64, 128, 0}) {
        const int pool_size = cap <= 0 ? DIVERSITY_NPCS : std::min(DIVERSITY_NPCS, cap);
        std::vector<CharacterDescriptor> archetypes;
        archetypes.reserve(pool_size);
        for (int i = 0; i < pool_size; ++i) archetypes.push_back(gen.generate(DIVERSITY_SEED + 100000 + i, ""));
        std::set<std::string> unique_shapes, unique_palettes, full_appearances;
        std::set<std::string> jobs;
        const auto t0 = std::chrono::steady_clock::now();
        for (int i = 0; i < DIVERSITY_NPCS; ++i) {
            const CharacterDescriptor colors = gen.generate(DIVERSITY_SEED + i, "");
            const CharacterDescriptor& shape = archetypes[static_cast<size_t>(i) % archetypes.size()];
            std::ostringstream shape_key, palette_key;
            for (const auto& part : shape.parts) shape_key << part << '\x1f';
            for (const auto& color : colors.colors) palette_key << color.first << '=' << color.second << '\x1f';
            const std::string shape_sig = shape_key.str();
            const std::string palette_sig = palette_key.str();
            unique_shapes.insert(shape_sig);
            unique_palettes.insert(palette_sig);
            full_appearances.insert(shape_sig + '\x1e' + palette_sig);
            jobs.insert(colors.job_id);
        }
        const double generation_ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
        const double duplicate_rate = 1.0 - static_cast<double>(full_appearances.size()) / DIVERSITY_NPCS;
        diversity_csv << DIVERSITY_NPCS << ',' << DIVERSITY_SEED << ',' << cap << ',' << pool_size << ','
                      << unique_shapes.size() << ',' << unique_palettes.size() << ',' << full_appearances.size() << ','
                      << std::fixed << std::setprecision(6) << duplicate_rate << ',' << jobs.size() << ',' << generation_ms << '\n';
    }
    diversity_csv.close();

    std::cout << "BENCHMARKS COMPLETE -> benchmarks/raw/*.csv\n";
    return 0;
}
