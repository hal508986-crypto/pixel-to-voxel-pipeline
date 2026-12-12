// P3 C++17 Runtime Verification Suite
// Tests:
// 1. Binary container validation & corruption rejection (magic, version, CRC32)
// 2. 1,000-seed 3-language deterministic RNG exact match (Python == JS == C++)
// 3. Python vs C++ composition equivalence across all 36 golden cases (base + 24 parts + 6 presets + 5 NPCs)
// 4. MeshCache color-independence, hit/miss tracking, and eviction
// 5. Palette runtime change without mesh/skeleton rebuild
// 6. Animation 16-bone rigid FK + PoseCache consistency

#include "animation_system.hpp"
#include "asset_registry.hpp"
#include "character_composer.hpp"
#include "crowd_manager.hpp"
#include "deterministic_rng.hpp"
#include "mesh_cache.hpp"
#include "palette_runtime.hpp"

#include <cmath>
#include <algorithm>
#include <cstring>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <cstdint>
#include <stdexcept>
#include <set>
#include <sstream>
#include <string>
#include <vector>

using namespace vx;

static void check(bool cond, const std::string& msg) {
    if (!cond) {
        std::cerr << "[FAIL] " << msg << "\n";
        std::exit(1);
    }
}

static void fnv_add_byte(uint64_t& hash, uint8_t value) {
    hash ^= value;
    hash *= 0x100000001B3ULL;
}

static std::string field_hash(const VoxelSpaceGrid& grid, const std::string& field) {
    uint64_t hash = 0xCBF29CE484222325ULL;
    for (unsigned char ch : field) fnv_add_byte(hash, ch);
    fnv_add_byte(hash, 0);
    const int32_t dims[3] = {grid.sx, grid.sy, grid.sz};
    for (int32_t dim : dims) {
        const uint32_t value = static_cast<uint32_t>(dim);
        for (int shift = 0; shift < 32; shift += 8) fnv_add_byte(hash, static_cast<uint8_t>(value >> shift));
    }

    const auto add_bytes = [&](const std::vector<uint8_t>& values) {
        for (uint8_t value : values) fnv_add_byte(hash, value);
    };
    if (field == "owner") add_bytes(grid.owner);
    else if (field == "mat") add_bytes(grid.mat);
    else if (field == "fixed_pal") add_bytes(grid.fixed_pal);
    else if (field == "pal_out") add_bytes(grid.pal_out);
    else if (field == "bias_q1e6") {
        for (float value : grid.bias) {
            const int32_t quantized = static_cast<int32_t>(std::llround(static_cast<double>(value) * 1000000.0));
            const uint32_t bits = static_cast<uint32_t>(quantized);
            for (int shift = 0; shift < 32; shift += 8) fnv_add_byte(hash, static_cast<uint8_t>(bits >> shift));
        }
    } else throw std::runtime_error("Unknown voxel-space field: " + field);

    std::ostringstream out;
    out << std::hex << std::setw(16) << std::setfill('0') << hash;
    return out.str();
}

int main(int argc, char** argv) {
    std::string root = (argc > 1) ? argv[1] : ".";
    std::cout << "=== P3 C++17 Runtime Test Suite ===\n";

    // 1. Load AssetRegistry from vxbin_v1.0
    AssetRegistry reg;
    reg.load_from_project(root);
    check(reg.parts.size() == 24, "Expected 24 parts loaded from .vxpart");
    check(reg.skeleton.bones.size() == 16, "Expected 16 bones in .vxskel");
    check(reg.animations.clips.size() == 4, "Expected 4 clips in .vxanim");
    std::cout << "[PASS] 1. AssetRegistry loaded 24 parts, 16 bones, 4 clips\n";

    // 1a. Exposed skin stays on its clean base tone while clothes retain AO ramps.
    {
        const auto skin_rule = std::find_if(reg.ramp_rules.begin(), reg.ramp_rules.end(),
            [](const PaletteRampRule& rule) { return rule.category == "Skin"; });
        const auto cloth_rule = std::find_if(reg.ramp_rules.begin(), reg.ramp_rules.end(),
            [](const PaletteRampRule& rule) { return rule.category == "PrimaryCloth"; });
        check(skin_rule != reg.ramp_rules.end() && skin_rule->flat && skin_rule->flat_palette_index == 18,
              "Skin palette must load the flat base-tone policy");
        check(cloth_rule != reg.ramp_rules.end() && !cloth_rule->flat,
              "Clothing must continue to use its AO palette ramp");
        const auto composed = CharacterComposer::compose_voxels(reg, {"hair_short", "upper_cuirass"});
        std::set<uint8_t> skin_indices;
        for (const auto& grid : composed.spaces) {
            for (size_t i = 0; i < grid.mat.size(); ++i) {
                if (grid.mat[i] == 1 && grid.fixed_pal[i] == 0) skin_indices.insert(grid.pal_out[i]);
            }
        }
        check(skin_indices == std::set<uint8_t>{18}, "Skin AO/bias must not create patchy palette steps");
        std::cout << "[PASS] 1a. Flat exposed skin and shaded clothing palette verified\n";
    }

    // 1b. Binary corruption rejection
    {
        std::ifstream ifs(root + "/fixtures/bin/voxel_base3h_ref.vxskel", std::ios::binary);
        check(ifs.good(), "Runtime fixture skeleton binary must be readable");
        std::vector<uint8_t> raw((std::istreambuf_iterator<char>(ifs)), {});
        // Bad magic
        auto bad_magic = raw; bad_magic[0] = 'X';
        bool threw = false;
        try { parse_vx_container(bad_magic, "VXSK"); } catch (...) { threw = true; }
        check(threw, "Bad magic must be rejected");
        // Bad version
        auto bad_ver = raw; bad_ver[4] = 99;
        threw = false;
        try { parse_vx_container(bad_ver, "VXSK"); } catch (...) { threw = true; }
        check(threw, "Unsupported version must be rejected");
        // Bad CRC32
        auto bad_crc = raw; bad_crc.back() ^= 0xFF;
        threw = false;
        try { parse_vx_container(bad_crc, "VXSK"); } catch (...) { threw = true; }
        check(threw, "Corrupted payload CRC32 must be rejected");
    }
    std::cout << "[PASS] 1b. Binary corruption rejection (magic / version / CRC32)\n";

    // 2. 1,000-seed 3-language deterministic RNG verification
    CharacterGenerator gen;
    gen.load_configs(root + "/configs/npc_profiles.json", root + "/configs/color_harmonies.json", reg.incompatible_map);
    {
        JsonValue golden = load_json_file(root + "/tests/golden_vectors/npc_rng_1000.json");
        int matched = 0, retry_matched = 0;
        for (const auto& tc : golden.at("cases").arr) {
            uint64_t seed = static_cast<uint64_t>(tc.at("seed").as_i64());
            std::string req_job = tc.at("requested_job_id").is_null() ? "" : tc.at("requested_job_id").as_str();
            CharacterDescriptor got = gen.generate(seed, req_job);
            const auto& exp = tc.at("expected");

            check(got.job_id == exp.at("job_id").as_str(), "seed=" + std::to_string(seed) + " job_id mismatch");
            check(got.harmony_id == exp.at("harmony_id").as_str(), "seed=" + std::to_string(seed) + " harmony_id mismatch");
            check(got.conflict_retries == exp.at("conflict_retries").as_i64(), "seed=" + std::to_string(seed) + " retries mismatch");
            check(got.fallback_applied == exp.at("fallback_applied").bval, "seed=" + std::to_string(seed) + " fallback mismatch");
            for (int s = 0; s < NUM_SLOTS; ++s) {
                const auto& pv = exp.at("parts").at(SLOTS_ORDER[s]);
                std::string exp_p = pv.is_null() ? "" : pv.as_str();
                check(got.parts[s] == exp_p, "seed=" + std::to_string(seed) + " slot=" + SLOTS_ORDER[s] + " mismatch");
            }
            for (const auto& kv : exp.at("colors").obj) {
                check(got.colors[kv.first] == kv.second.as_str(), "seed=" + std::to_string(seed) + " color=" + kv.first + " mismatch");
            }
            matched++;
            if (got.conflict_retries > 0) retry_matched++;
        }
        check(matched == 1000, "Expected 1000/1000 RNG matches");
        std::cout << "[PASS] 2. 3-Language PCG32 RNG: " << matched << "/1000 exact match ("
                  << retry_matched << " conflict-retry cases matched)\n";
    }

    // 3. Python vs C++ Composition Equivalence (all 36 cases)
    {
        JsonValue comp_gold = load_json_file(root + "/tests/golden_vectors/composition_golden_skin_flat.json");
        JsonValue spatial_gold = load_json_file(root + "/tests/golden_vectors/composition_spatial_hashes_skin_flat.json");
        int exact_vox_cases = 0;
        int exact_pal_cases = 0;
        int exact_spatial_cases = 0;
        int max_pal_diff_any = 0;
        size_t case_index = 0;
        static const char* space_names[3] = {"body_world", "arm_local_L", "arm_local_R"};
        static const char* spatial_fields[] = {"owner", "mat", "fixed_pal", "pal_out", "bias_q1e6"};
        for (const auto& tc : comp_gold.at("cases").arr) {
            std::string label = tc.at("label").as_str();
            std::vector<std::string> pids;
            for (const auto& p : tc.at("part_ids").arr) pids.push_back(p.as_str());
            ComposedVoxelState st = CharacterComposer::compose_voxels(reg, pids);

            const JsonValue& spatial_case = spatial_gold.at("cases").arr[case_index++];
            check(spatial_case.at("label").as_str() == label, label + " spatial hash case order mismatch");
            for (int sp = 0; sp < 3; ++sp) {
                const VoxelSpaceGrid& grid = st.spaces[sp];
                const JsonValue& expected_space = spatial_case.at("spaces").at(space_names[sp]);
                const auto& expected_shape = expected_space.at("shape_xyz").arr;
                check(expected_shape.size() == 3 && expected_shape[0].as_i64() == grid.sx &&
                      expected_shape[1].as_i64() == grid.sy && expected_shape[2].as_i64() == grid.sz,
                      label + " / " + space_names[sp] + " shape mismatch");
                const int occupied = static_cast<int>(std::count_if(grid.owner.begin(), grid.owner.end(),
                    [](uint8_t owner) { return owner != 0; }));
                check(occupied == expected_space.at("occupied_voxels").as_i64(),
                      label + " / " + space_names[sp] + " occupancy coordinate count mismatch");
                const JsonValue& hashes = expected_space.at("field_hashes_fnv1a64");
                for (const char* field : spatial_fields) {
                    const std::string actual = field_hash(grid, field);
                    check(actual == hashes.at(field).as_str(), label + " / " + space_names[sp] + " / " + field +
                          " normalized voxel-space hash mismatch");
                }
            }
            exact_spatial_cases++;

            int exp_tot = static_cast<int>(tc.at("total_voxels").as_i64());
            check(st.total_voxels == exp_tot, label + " total_voxels mismatch: got " + std::to_string(st.total_voxels) + " exp " + std::to_string(exp_tot));

            bool bone_vox_ok = true;
            bool bone_pal_ok = true;
            for (const auto& kv : tc.at("per_bone_voxels").obj) {
                int got_v = st.per_bone_voxels[kv.first];
                int exp_v = static_cast<int>(kv.second.as_i64());
                if (got_v != exp_v) bone_vox_ok = false;
            }
            for (const auto& kv : tc.at("per_bone_pal_sum").obj) {
                int64_t got_p = st.per_bone_pal_sum[kv.first];
                int64_t exp_p = kv.second.as_i64();
                int diff = static_cast<int>(std::llabs(got_p - exp_p));
                if (diff > max_pal_diff_any) max_pal_diff_any = diff;
                if (diff != 0) bone_pal_ok = false;
            }
            check(bone_vox_ok, label + " per-bone voxel occupancy mismatch");
            exact_vox_cases++;
            if (bone_pal_ok) exact_pal_cases++;

            // Verify meshing & normals & bbox on presets
            if (label.rfind("preset_", 0) == 0) {
                CharacterMesh m = CharacterComposer::build_mesh(reg, st, 0, LodStrategy::None_LOD0);
                CharacterMesh repeat = CharacterComposer::build_mesh(reg, st, 0, LodStrategy::None_LOD0);
                check(m.vertices.size() > 1000 && m.indices.size() > 3000, label + " mesh too small");
                check(m.vertices.size() == repeat.vertices.size() && m.indices == repeat.indices,
                      label + " normalized triangle topology changed across deterministic rebuilds");
                check(m.bone_primitives.size() == repeat.bone_primitives.size(), label + " primitive range count changed");
                check(std::fabs(m.bbox_min[1] - 0.0f) < 1e-4f, label + " feet sole Y must be 0.0");
                for (size_t vi = 0; vi < m.vertices.size(); ++vi) {
                    const auto& v = m.vertices[vi];
                    const auto& rv = repeat.vertices[vi];
                    float nl = std::sqrt(v.nx * v.nx + v.ny * v.ny + v.nz * v.nz);
                    check(std::fabs(nl - 1.0f) < 1e-4f, label + " non-unit normal");
                    check(std::memcmp(&v, &rv, sizeof(Vertex)) == 0,
                          label + " normalized vertex position/normal/palette/bone data changed across rebuilds");
                }
                for (size_t ii = 0; ii < m.indices.size(); ii += 3) {
                    const Vertex& a = m.vertices[m.indices[ii + 0]];
                    const Vertex& b = m.vertices[m.indices[ii + 1]];
                    const Vertex& c = m.vertices[m.indices[ii + 2]];
                    const float abx = b.px - a.px, aby = b.py - a.py, abz = b.pz - a.pz;
                    const float acx = c.px - a.px, acy = c.py - a.py, acz = c.pz - a.pz;
                    const float nx = aby * acz - abz * acy;
                    const float ny = abz * acx - abx * acz;
                    const float nz = abx * acy - aby * acx;
                    const float facing = nx * a.nx + ny * a.ny + nz * a.nz;
                    check(facing > 1e-12f, label + " triangle winding must agree with its outward normal");
                }
                for (int axis = 0; axis < 3; ++axis)
                    check(m.bbox_min[axis] == repeat.bbox_min[axis] && m.bbox_max[axis] == repeat.bbox_max[axis],
                          label + " mesh bounding box changed across rebuilds");
            }
        }
        check(case_index == 36 && spatial_gold.at("cases").arr.size() == 36, "Expected 36 spatial hash cases");
        exact_spatial_cases = static_cast<int>(case_index);
        std::cout << "[PASS] 3. Python vs C++ Composition Equivalence: "
                  << exact_vox_cases << "/36 exact voxel & bone occupancy, "
                  << exact_pal_cases << "/36 exact AO palette sum (max_pal_sum_diff=" << max_pal_diff_any << "), "
                  << exact_spatial_cases << "/36 full normalized voxel-space hashes across 3 spaces / 5 fields\n";
    }

    // 4. MeshCache color-independence & eviction
    {
        MeshCache cache(2);
        std::vector<std::string> p1 = {"face_standard", "hair_short", "upper_tunic", "lower_trousers", "feet_boots"};
        std::vector<std::string> p1_reordered = {"feet_boots", "upper_tunic", "face_standard", "lower_trousers", "hair_short"};
        auto m1 = cache.get_or_build(reg, p1, 0, LodStrategy::None_LOD0);
        auto m2 = cache.get_or_build(reg, p1_reordered, 0, LodStrategy::None_LOD0);
        check(m1.get() == m2.get(), "Reordered same parts must hit same cached mesh pointer");
        check(cache.stats().hits == 1 && cache.stats().misses == 1, "Cache hit/miss count mismatch");

        auto m3 = cache.get_or_build(reg, {"upper_cuirass"}, 0, LodStrategy::None_LOD0);
        auto m3_hit = cache.get_or_build(reg, {"upper_cuirass"}, 0, LodStrategy::None_LOD0);
        check(m3.get() == m3_hit.get(), "LRU hit must return the existing mesh object");
        auto m4 = cache.get_or_build(reg, {"upper_villager_shirt"}, 0, LodStrategy::None_LOD0);
        check(cache.stats().evictions == 1 && cache.stats().entries == 2, "Cache eviction behavior mismatch");
        auto m3_again = cache.get_or_build(reg, {"upper_cuirass"}, 0, LodStrategy::None_LOD0);
        check(m3_again.get() == m3.get(), "Recently used entry must survive LRU eviction");
        cache.clear();
        check(cache.stats().entries == 0, "Cache clear failed");
        check(cache.stats().live_meshes >= 1 && cache.stats().uncached_live_meshes >= 1 &&
              cache.stats().live_cpu_bytes > 0, "Clearing cache must keep externally referenced meshes in live-memory accounting");
        m1.reset(); m2.reset(); m3.reset(); m3_hit.reset(); m3_again.reset(); m4.reset();
        check(cache.stats().live_meshes == 0 && cache.stats().live_cpu_bytes == 0,
              "Live-memory accounting must fall after all external mesh references are released");
        std::cout << "[PASS] 4. MeshCache color-independence, order-independence, and eviction verified\n";
    }

    // 4b. Shape archetypes and color variation remain independent.
    {
        CrowdManager crowd;
        crowd.setup(reg, gen, root + "/configs/palette.json", 32, CrowdCase::CaseD_ArchetypeLimited,
                    SpatialLayout::Dense, RenderPath::R3_GPUInstanced, LodStrategy::FeaturePreserving,
                    202600, "", 4);
        std::set<std::array<std::string, NUM_SLOTS>> shapes;
        std::set<std::string> palettes;
        std::map<std::array<std::string, NUM_SLOTS>, std::string> first_palette;
        bool same_shape_different_color = false;
        for (const auto& agent : crowd.agents) {
            shapes.insert(agent.desc.parts);
            std::string colors;
            for (const auto& color : agent.desc.colors) colors += color.first + "=" + color.second + ";";
            palettes.insert(colors);
            auto it = first_palette.emplace(agent.desc.parts, colors).first;
            if (it->second != colors) same_shape_different_color = true;
        }
        check(shapes.size() <= 4 && shapes.size() > 1, "Case D must obey the configured shape archetype cap");
        check(palettes.size() > 1 && same_shape_different_color, "Case D must vary palette independently of shape selection");
        std::cout << "[PASS] 4b. Archetype cap and independent palette diversity verified ("
                  << shapes.size() << " shapes / " << palettes.size() << " palettes)\n";
    }

    // 4c. Repeated scene rebuilds exercise NPC release, LOD references, palette rows and cache lifetime.
    {
        CrowdManager crowd;
        crowd.mesh_cache.set_max_entries(12);
        const CrowdCase cases[] = {CrowdCase::CaseA_Identical, CrowdCase::CaseB_SameShapeDiffColor,
                                   CrowdCase::CaseC_DiverseTown, CrowdCase::CaseD_ArchetypeLimited};
        std::shared_ptr<CharacterMesh> held_mesh;
        for (int cycle = 0; cycle < 6; ++cycle) {
            const int count = cycle % 2 == 0 ? 16 : 24;
            crowd.setup(reg, gen, root + "/configs/palette.json", count, cases[cycle % 4],
                        SpatialLayout::Dense, RenderPath::R4_HybridLOD, LodStrategy::FeaturePreserving,
                        202600 + static_cast<uint64_t>(cycle), "", 4);
            check(crowd.agents.size() == static_cast<size_t>(count), "Scene rebuild must replace the NPC population");
            for (const auto& agent : crowd.agents) {
                check(agent.mesh_lod[0] && agent.mesh_lod[1] && agent.mesh_lod[2],
                      "R4 scene must retain all three generated LOD meshes across cache eviction");
                check(agent.palette_row < static_cast<size_t>(count), "Palette row must remain inside the rebuilt atlas");
            }
            check(crowd.mesh_cache.stats().live_cpu_bytes >= crowd.mesh_cache.stats().total_cpu_bytes,
                  "Live mesh accounting must include cached and agent-held LOD meshes");
            if (cycle == 0) held_mesh = crowd.agents.front().mesh_lod[0];
            if (cycle == 1) {
                const size_t before_release = crowd.mesh_cache.stats().live_meshes;
                check(crowd.mesh_cache.stats().uncached_live_meshes >= 1,
                      "A mesh held across scene replacement must be tracked outside the cache");
                held_mesh.reset();
                check(crowd.mesh_cache.stats().live_meshes < before_release,
                      "Releasing an old scene reference must reduce live CPU mesh count");
            }
        }
        crowd.agents.clear();
        crowd.mesh_cache.clear();
        check(crowd.mesh_cache.stats().live_meshes == 0 && crowd.mesh_cache.stats().live_cpu_bytes == 0,
              "Repeated scene teardown must release every CPU mesh when external references are gone");
        std::cout << "[PASS] 4c. Repeated scene rebuild/teardown, LOD and palette lifetime verified (6 cycles)\n";
    }

    // 5. Palette runtime change without mesh/skeleton rebuild
    {
        PaletteRuntime prt;
        prt.load_spec(root + "/configs/palette.json");
        auto pal_a = prt.build_palette({{"PrimaryCloth", "#224488"}});
        auto pal_b = prt.build_palette({{"PrimaryCloth", "#AA2222"}});
        check(pal_a[34].r != pal_b[34].r || pal_a[34].b != pal_b[34].b, "Palette color override must update PrimaryCloth ramp");
        const auto same_rgb = [](const RGBA8& a, const RGBA8& b) {
            return a.r == b.r && a.g == b.g && a.b == b.b;
        };
        check(same_rgb(pal_a[16], pal_a[18]) && same_rgb(pal_a[17], pal_a[18]) && same_rgb(pal_a[19], pal_a[18]),
              "Skin palette texels must stay at a single base color");
        std::cout << "[PASS] 5. PaletteRuntime updates 256x1 colors independently of mesh/skeleton\n";
    }

    // 6. Animation 16-bone rigid FK & PoseCache
    {
        PoseCache pc;
        pc.build(reg.skeleton, reg.animations, 30.0f);
        BoneMatrices16 fk{};
        evaluate_fk_skin_matrices(reg.skeleton, reg.animations, 0, 0.0f, fk);
        const BoneMatrices16& cached = pc.lookup(0, 0.0f);
        for (int b = 0; b < NUM_BONES; ++b) {
            for (int k = 0; k < 16; ++k) {
                check(std::fabs(fk[b].m[k] - cached[b].m[k]) < 1e-4f, "PoseCache t=0 mismatch with FK");
            }
        }
        std::cout << "[PASS] 6. Animation FK & PoseCache (" << pc.memory_bytes() / 1024 << " KB shared) verified\n";
    }

    std::cout << "ALL P3 C++ RUNTIME TESTS PASSED!\n";
    return 0;
}
