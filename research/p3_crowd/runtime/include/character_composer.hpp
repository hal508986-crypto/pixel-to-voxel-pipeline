#pragma once
// CharacterComposer: Exact C++ mirror of Python modular composition (Paint/Overlay/Replace/Attachment,
// hide masks, priority order, 3D local AO + palette quantization, per-bone Greedy Meshing,
// A-pose 30.5 deg arm transform, and LOD0/LOD1/LOD2 coarsening strategies).

#include "asset_registry.hpp"
#include "vx_types.hpp"

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

namespace vx {

struct VoxelSpaceGrid {
    int sx = 0, sy = 0, sz = 0;
    std::vector<uint8_t> owner;
    std::vector<uint8_t> mat;
    std::vector<float> bias;
    std::vector<uint8_t> fixed_pal;
    std::vector<uint8_t> pal_out;

    void resize(int x, int y, int z) {
        sx = x; sy = y; sz = z;
        size_t n = static_cast<size_t>(sx) * sy * sz;
        owner.assign(n, 0);
        mat.assign(n, 0);
        bias.assign(n, 0.0f);
        fixed_pal.assign(n, 0);
        pal_out.assign(n, 0);
    }

    inline size_t idx(int x, int y, int z) const {
        return (static_cast<size_t>(x) * sy + y) * sz + z;
    }
};

struct ComposedVoxelState {
    VoxelSpaceGrid spaces[3]; // 0=body_world, 1=arm_local_L, 2=arm_local_R
    std::map<std::string, int> per_bone_voxels;
    std::map<std::string, int64_t> per_bone_pal_sum;
    int total_voxels = 0;
    double compose_ms = 0.0;
};

class CharacterComposer {
public:
    static ComposedVoxelState compose_voxels(
        const AssetRegistry& reg,
        const std::vector<std::string>& part_ids
    ) {
        auto t0 = std::chrono::steady_clock::now();

        // 1. Validate conflicts and sort deterministically by (priority, slot_id, asset_id)
        std::vector<const PartVoxelData*> loaded;
        std::set<uint8_t> seen_slots;
        std::set<std::string> selected_set;
        for (const auto& pid : part_ids) {
            if (pid.empty() || pid == "none") continue;
            auto it = reg.parts.find(pid);
            if (it == reg.parts.end()) throw std::runtime_error("Unknown part_id: " + pid);
            const PartVoxelData* pv = &it->second;
            if (seen_slots.count(pv->slot_id)) {
                throw std::runtime_error("Duplicate slot in selection: " + pid);
            }
            seen_slots.insert(pv->slot_id);
            selected_set.insert(pid);
            loaded.push_back(pv);
        }
        for (const PartVoxelData* pv : loaded) {
            for (const auto& bad : pv->incompatible_assets) {
                if (selected_set.count(bad)) {
                    throw std::runtime_error("Incompatible parts: " + pv->asset_id + " vs " + bad);
                }
            }
        }
        std::sort(loaded.begin(), loaded.end(), [](const PartVoxelData* a, const PartVoxelData* b) {
            if (a->priority != b->priority) return a->priority < b->priority;
            if (a->slot_id != b->slot_id) return a->slot_id < b->slot_id;
            return a->asset_id < b->asset_id;
        });

        // 2. Initialize 3 spaces from BaseBodyData
        ComposedVoxelState out;
        const auto& base = reg.base_body;
        out.spaces[0].resize(base.body_shape[0], base.body_shape[1], base.body_shape[2]);
        out.spaces[1].resize(base.arm_shape[0], base.arm_shape[1], base.arm_shape[2]);
        out.spaces[2].resize(base.arm_shape[0], base.arm_shape[1], base.arm_shape[2]);

        for (size_t i = 0; i < base.coords.size(); ++i) {
            uint8_t sp = base.space_id[i];
            auto& g = out.spaces[sp];
            size_t id = g.idx(base.coords[i].x, base.coords[i].y, base.coords[i].z);
            g.owner[id] = base.bone_id[i];
            g.mat[id] = base.mat_id[i];
            g.fixed_pal[id] = base.fixed_pal[i];
        }

        // 3. Apply parts: hide masks first, then Paint / Overlay / Replace / Attachment
        for (const PartVoxelData* pv : loaded) {
            for (size_t i = 0; i < pv->hide_coords.size(); ++i) {
                uint8_t sp = pv->hide_space_id[i];
                auto& g = out.spaces[sp];
                int x = pv->hide_coords[i].x, y = pv->hide_coords[i].y, z = pv->hide_coords[i].z;
                if (x < 0 || x >= g.sx || y < 0 || y >= g.sy || z < 0 || z >= g.sz) continue;
                size_t id = g.idx(x, y, z);
                uint8_t cur = g.owner[id];
                uint8_t target = pv->hide_bone_id[i];
                if (cur != 0 && (target == 255 || cur == target)) {
                    g.owner[id] = 0;
                    g.mat[id] = 0;
                    g.bias[id] = 0.0f;
                    g.fixed_pal[id] = 0;
                }
            }
            for (size_t i = 0; i < pv->coords.size(); ++i) {
                uint8_t sp = pv->space_id[i];
                auto& g = out.spaces[sp];
                int x = pv->coords[i].x, y = pv->coords[i].y, z = pv->coords[i].z;
                if (x < 0 || x >= g.sx || y < 0 || y >= g.sy || z < 0 || z >= g.sz) continue;
                size_t id = g.idx(x, y, z);
                if (pv->compose_mode == ComposeMode::Paint) {
                    if (g.owner[id] > 0) {
                        g.mat[id] = pv->mat_id[i];
                        g.bias[id] = pv->bias[i];
                        g.fixed_pal[id] = pv->fixed_pal[i];
                    }
                } else {
                    g.owner[id] = pv->bone_id[i];
                    g.mat[id] = pv->mat_id[i];
                    g.bias[id] = pv->bias[i];
                    g.fixed_pal[id] = pv->fixed_pal[i];
                }
            }
        }

        // 4. 3D Local AO + Palette Quantization (exact match with Python compute_modular_palette_grid)
        for (int sp = 0; sp < 3; ++sp) {
            compute_ao_palette_space(out.spaces[sp], reg.ramp_rules);
        }

        // 5. Tally per-bone stats for verification
        out.total_voxels = 0;
        for (int sp = 0; sp < 3; ++sp) {
            const auto& g = out.spaces[sp];
            for (size_t i = 0; i < g.owner.size(); ++i) {
                uint8_t b = g.owner[i];
                uint8_t p = g.pal_out[i];
                if (b > 0 && p > 0) {
                    const std::string& bname = reg.skeleton.bones[b].name;
                    out.per_bone_voxels[bname] += 1;
                    out.per_bone_pal_sum[bname] += p;
                    out.total_voxels += 1;
                }
            }
        }

        auto t1 = std::chrono::steady_clock::now();
        out.compose_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
        return out;
    }

    static CharacterMesh build_mesh(
        const AssetRegistry& reg,
        const ComposedVoxelState& state,
        int lod_level = 0,
        LodStrategy strategy = LodStrategy::None_LOD0
    ) {
        auto t0 = std::chrono::steady_clock::now();
        CharacterMesh mesh;
        mesh.lod_level = lod_level;
        mesh.lod_strategy = strategy;
        mesh.compose_ms = state.compose_ms;
        mesh.bbox_min[0] = mesh.bbox_min[1] = mesh.bbox_min[2] = 1e9f;
        mesh.bbox_max[0] = mesh.bbox_max[1] = mesh.bbox_max[2] = -1e9f;

        int factor = (lod_level <= 0) ? 1 : (lod_level == 1 ? 2 : 4);
        const float vpm = reg.skeleton.vox_per_meter; // 70.0f
        const float cell_size_vox = static_cast<float>(factor);

        // Prepare per-space grids (either LOD0 direct or coarsened by strategy)
        VoxelSpaceGrid lod_spaces[3];
        const VoxelSpaceGrid* src[3];
        if (factor == 1) {
            for (int sp = 0; sp < 3; ++sp) src[sp] = &state.spaces[sp];
        } else {
            for (int sp = 0; sp < 3; ++sp) {
                lod_spaces[sp] = coarsen_space(state.spaces[sp], factor, strategy);
                src[sp] = &lod_spaces[sp];
            }
        }

        // Precompute arm A-pose rotation parameters
        float a_deg = reg.base_body.a_pose_deg;
        const float pi = 3.14159265358979323846f;

        // Mesh each non-Root bone (1..15) independently so zero cross-bone triangles can ever exist!
        for (int b = 1; b < NUM_BONES; ++b) {
            uint32_t idx_start = static_cast<uint32_t>(mesh.indices.size());
            const std::string& bname = reg.skeleton.bones[b].name;

            int sp = SPACE_BODY_WORLD;
            if (bname == "UpperArm_L" || bname == "Forearm_L" || bname == "Hand_L") sp = SPACE_ARM_LOCAL_L;
            else if (bname == "UpperArm_R" || bname == "Forearm_R" || bname == "Hand_R") sp = SPACE_ARM_LOCAL_R;

            const VoxelSpaceGrid& g = *src[sp];
            // Compute tight per-bone AABB so greedy meshing only scans occupied sub-volume (bit-exact equivalent)
            int min_x = g.sx, max_x = -1;
            int min_y = g.sy, max_y = -1;
            int min_z = g.sz, max_z = -1;
            for (int x = 0; x < g.sx; ++x) {
                size_t xoff = static_cast<size_t>(x) * g.sy;
                for (int y = 0; y < g.sy; ++y) {
                    size_t xyoff = (xoff + y) * g.sz;
                    for (int z = 0; z < g.sz; ++z) {
                        size_t i = xyoff + z;
                        if (g.owner[i] == b && g.pal_out[i] > 0) {
                            if (x < min_x) min_x = x;
                            if (x > max_x) max_x = x;
                            if (y < min_y) min_y = y;
                            if (y > max_y) max_y = y;
                            if (z < min_z) min_z = z;
                            if (z > max_z) max_z = z;
                        }
                    }
                }
            }
            if (max_x < min_x) continue;
            int bx = max_x - min_x + 1;
            int by = max_y - min_y + 1;
            int bz = max_z - min_z + 1;
            std::vector<uint8_t> bgrid(static_cast<size_t>(bx) * by * bz, 0);
            for (int x = min_x; x <= max_x; ++x) {
                size_t xoff = static_cast<size_t>(x) * g.sy;
                size_t dxoff = static_cast<size_t>(x - min_x) * by;
                for (int y = min_y; y <= max_y; ++y) {
                    size_t xyoff = (xoff + y) * g.sz;
                    size_t dxyoff = (dxoff + (y - min_y)) * bz;
                    for (int z = min_z; z <= max_z; ++z) {
                        size_t i = xyoff + z;
                        if (g.owner[i] == b && g.pal_out[i] > 0) {
                            bgrid[dxyoff + (z - min_z)] = g.pal_out[i];
                        }
                    }
                }
            }

            // Coordinate transform callback: local voxel corner (vx, vy, vz) -> glTF world meters
            float ox = 0, oy = 0, oz = 0, shx = 0, shy = 0, shz = 0, ca = 1, sa = 0;
            bool is_arm = (sp != SPACE_BODY_WORLD);
            if (is_arm) {
                bool is_l = (sp == SPACE_ARM_LOCAL_L);
                const float* orig = is_l ? reg.base_body.arm_l_origin : reg.base_body.arm_r_origin;
                ox = orig[0]; oy = orig[1]; oz = orig[2];
                // Find UpperArm_L or UpperArm_R pivot
                std::string sh_name = is_l ? "UpperArm_L" : "UpperArm_R";
                for (const auto& bd : reg.skeleton.bones) {
                    if (bd.name == sh_name) {
                        shx = bd.pivot_vox.x; shy = bd.pivot_vox.y; shz = bd.pivot_vox.z;
                        break;
                    }
                }
                float sgn = is_l ? 1.0f : -1.0f;
                float ang = -a_deg * sgn * (pi / 180.0f);
                ca = std::cos(ang);
                sa = std::sin(ang);
            }

            auto xform_pos = [&](float vx, float vy, float vz, float& gx, float& gy, float& gz) {
                float sx_v = (vx + static_cast<float>(min_x)) * cell_size_vox;
                float sy_v = (vy + static_cast<float>(min_y)) * cell_size_vox;
                float sz_v = (vz + static_cast<float>(min_z)) * cell_size_vox;
                if (is_arm) {
                    float lx = sx_v - ox;
                    float ly = sy_v - oy;
                    float lz = sz_v - oz;
                    float rx = ca * lx + sa * lz + shx;
                    float ry = ly + shy;
                    float rz = -sa * lx + ca * lz + shz;
                    gx = (rx - 48.0f) / vpm;
                    gy = rz / vpm;
                    gz = (48.0f - ry) / vpm;
                } else {
                    gx = (sx_v - 48.0f) / vpm;
                    gy = sz_v / vpm;
                    gz = (48.0f - sy_v) / vpm;
                }
            };

            auto xform_nrm = [&](float nx, float ny, float nz, float& gnx, float& gny, float& gnz) {
                if (is_arm) {
                    float rx = ca * nx + sa * nz;
                    float ry = ny;
                    float rz = -sa * nx + ca * nz;
                    gnx = rx; gny = rz; gnz = -ry;
                } else {
                    gnx = nx; gny = nz; gnz = -ny;
                }
            };

            greedy_mesh_bone(bx, by, bz, bgrid, static_cast<uint8_t>(b), xform_pos, xform_nrm, mesh);

            uint32_t idx_count = static_cast<uint32_t>(mesh.indices.size()) - idx_start;
            if (idx_count > 0) {
                mesh.bone_primitives.push_back(MeshPrimitive{static_cast<uint8_t>(b), idx_start, idx_count});
            }
        }

        auto t1 = std::chrono::steady_clock::now();
        mesh.mesh_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
        return mesh;
    }

private:
    static void box_blur_3d(const std::vector<float>& in, std::vector<float>& out, int sx, int sy, int sz, int passes) {
        size_t total = static_cast<size_t>(sx) * sy * sz;
        size_t stride_x = static_cast<size_t>(sy) * sz;
        size_t stride_y = static_cast<size_t>(sz);
        std::vector<float> a = in;
        std::vector<float> b(total, 0.0f);
        for (int p = 0; p < passes; ++p) {
            const float* ap = a.data();
            float* bp = b.data();
            // X pass (branchless interior)
            for (int x = 0; x < sx; ++x) {
                size_t base = static_cast<size_t>(x) * stride_x;
                if (x > 0 && x < sx - 1) {
                    const float* prev = ap + base - stride_x;
                    const float* cur = ap + base;
                    const float* next = ap + base + stride_x;
                    float* dst = bp + base;
                    for (size_t i = 0; i < stride_x; ++i) dst[i] = (prev[i] + 2.0f * cur[i] + next[i]) * 0.25f;
                } else {
                    const float* cur = ap + base;
                    const float* nb = (x == 0) ? (sx > 1 ? ap + base + stride_x : nullptr) : (ap + base - stride_x);
                    float* dst = bp + base;
                    if (nb) {
                        for (size_t i = 0; i < stride_x; ++i) dst[i] = (2.0f * cur[i] + nb[i]) * 0.25f;
                    } else {
                        for (size_t i = 0; i < stride_x; ++i) dst[i] = (2.0f * cur[i]) * 0.25f;
                    }
                }
            }
            // Y pass
            float* ap2 = a.data();
            const float* bp2 = b.data();
            for (int x = 0; x < sx; ++x) {
                size_t xbase = static_cast<size_t>(x) * stride_x;
                for (int y = 0; y < sy; ++y) {
                    size_t base = xbase + static_cast<size_t>(y) * stride_y;
                    if (y > 0 && y < sy - 1) {
                        const float* prev = bp2 + base - stride_y;
                        const float* cur = bp2 + base;
                        const float* next = bp2 + base + stride_y;
                        float* dst = ap2 + base;
                        for (int z = 0; z < sz; ++z) dst[z] = (prev[z] + 2.0f * cur[z] + next[z]) * 0.25f;
                    } else {
                        const float* cur = bp2 + base;
                        const float* nb = (y == 0) ? (sy > 1 ? bp2 + base + stride_y : nullptr) : (bp2 + base - stride_y);
                        float* dst = ap2 + base;
                        if (nb) {
                            for (int z = 0; z < sz; ++z) dst[z] = (2.0f * cur[z] + nb[z]) * 0.25f;
                        } else {
                            for (int z = 0; z < sz; ++z) dst[z] = (2.0f * cur[z]) * 0.25f;
                        }
                    }
                }
            }
            // Z pass
            const float* ap3 = a.data();
            float* bp3 = b.data();
            for (size_t xy = 0; xy < static_cast<size_t>(sx) * sy; ++xy) {
                const float* cur = ap3 + xy * stride_y;
                float* dst = bp3 + xy * stride_y;
                if (sz == 1) {
                    dst[0] = (2.0f * cur[0]) * 0.25f;
                } else {
                    dst[0] = (2.0f * cur[0] + cur[1]) * 0.25f;
                    for (int z = 1; z < sz - 1; ++z) {
                        dst[z] = (cur[z - 1] + 2.0f * cur[z] + cur[z + 1]) * 0.25f;
                    }
                    dst[sz - 1] = (cur[sz - 2] + 2.0f * cur[sz - 1]) * 0.25f;
                }
            }
            a.swap(b);
        }
        out.swap(a);
    }

    static void compute_ao_palette_space(VoxelSpaceGrid& g, const std::vector<PaletteRampRule>& rules) {
        size_t total = g.owner.size();
        std::vector<float> occ(total, 0.0f);
        bool any = false;
        for (size_t i = 0; i < total; ++i) {
            if (g.mat[i] > 0 || g.fixed_pal[i] > 0) { occ[i] = 1.0f; any = true; }
        }
        if (!any) return;

        std::vector<float> s1, s3;
        box_blur_3d(occ, s1, g.sx, g.sy, g.sz, 1);
        box_blur_3d(s1, s3, g.sx, g.sy, g.sz, 2);

        const PaletteRampRule* rule_by_mat[16] = {nullptr};
        for (const auto& r : rules) {
            if (r.mat_id < 16) rule_by_mat[r.mat_id] = &r;
        }

        auto s1_at = [&](int x, int y, int z) -> float {
            return s1[(static_cast<size_t>(x) * g.sy + y) * g.sz + z];
        };

        for (int x = 0; x < g.sx; ++x) {
            for (int y = 0; y < g.sy; ++y) {
                for (int z = 0; z < g.sz; ++z) {
                    size_t id = g.idx(x, y, z);
                    if (g.fixed_pal[id] > 0) {
                        g.pal_out[id] = g.fixed_pal[id];
                        continue;
                    }
                    uint8_t mid = g.mat[id];
                    if (mid == 0 || mid >= 16 || !rule_by_mat[mid]) continue;

                    // numpy.gradient exact boundary & interior finite differences
                    float gx = (x == 0) ? (s1_at(1, y, z) - s1_at(0, y, z))
                             : (x == g.sx - 1) ? (s1_at(g.sx - 1, y, z) - s1_at(g.sx - 2, y, z))
                             : 0.5f * (s1_at(x + 1, y, z) - s1_at(x - 1, y, z));
                    float gy = (y == 0) ? (s1_at(x, 1, z) - s1_at(x, 0, z))
                             : (y == g.sy - 1) ? (s1_at(x, g.sy - 1, z) - s1_at(x, g.sy - 2, z))
                             : 0.5f * (s1_at(x, y + 1, z) - s1_at(x, y - 1, z));
                    float gz = (z == 0) ? (s1_at(x, y, 1) - s1_at(x, y, 0))
                             : (z == g.sz - 1) ? (s1_at(x, y, g.sz - 1) - s1_at(x, y, g.sz - 2))
                             : 0.5f * (s1_at(x, y, z + 1) - s1_at(x, y, z - 1));

                    float nx = -gx, ny = -gy, nz = -gz;
                    float norm = std::sqrt(nx * nx + ny * ny + nz * nz) + 1e-6f;
                    nx /= norm; ny /= norm; nz /= norm;
                    float ndotl = ny * (-0.14f) + nz * 0.990f;
                    float ao = std::clamp((s3[id] - 0.36f) * 1.20f, 0.0f, 0.60f);
                    float shade = 0.55f * ndotl - ao + 0.16f + g.bias[id];

                    const PaletteRampRule* rr = rule_by_mat[mid];
                    uint8_t pal = rr->indices[0];
                    if (shade >= rr->thresholds[0]) pal = rr->indices[1];
                    if (shade >= rr->thresholds[1]) pal = rr->indices[2];
                    if (shade >= rr->thresholds[2]) pal = rr->indices[3];
                    g.pal_out[id] = pal;
                }
            }
        }
    }

    static bool is_eye_or_feature_pal(uint8_t p) {
        // Eye (24..27), EyeWhite (28..31), Accent (40..43), FixedColor (52..58)
        return (p >= 24 && p <= 31) || (p >= 40 && p <= 43) || (p >= 52 && p <= 58);
    }

    static VoxelSpaceGrid coarsen_space(const VoxelSpaceGrid& src, int factor, LodStrategy strat) {
        VoxelSpaceGrid dst;
        int nx = (src.sx + factor - 1) / factor;
        int ny = (src.sy + factor - 1) / factor;
        int nz = (src.sz + factor - 1) / factor;
        dst.resize(nx, ny, nz);

        int block_vol = factor * factor * factor;
        for (int cx = 0; cx < nx; ++cx) {
            for (int cy = 0; cy < ny; ++cy) {
                for (int cz = 0; cz < nz; ++cz) {
                    int occ_cnt = 0;
                    uint8_t bone_cnt[16] = {0};
                    uint8_t pal_cnt[256] = {0};
                    uint8_t first_bone = 0, first_pal = 0;
                    uint8_t feat_bone = 0, feat_pal = 0;
                    int feat_cnt = 0;

                    for (int dx = 0; dx < factor; ++dx) {
                        int x = cx * factor + dx; if (x >= src.sx) continue;
                        for (int dy = 0; dy < factor; ++dy) {
                            int y = cy * factor + dy; if (y >= src.sy) continue;
                            for (int dz = 0; dz < factor; ++dz) {
                                int z = cz * factor + dz; if (z >= src.sz) continue;
                                size_t sid = src.idx(x, y, z);
                                uint8_t b = src.owner[sid];
                                uint8_t p = src.pal_out[sid];
                                if (b > 0 && p > 0) {
                                    if (occ_cnt == 0) { first_bone = b; first_pal = p; }
                                    occ_cnt++;
                                    bone_cnt[b]++;
                                    pal_cnt[p]++;
                                    if (is_eye_or_feature_pal(p)) {
                                        feat_cnt++;
                                        feat_bone = b;
                                        feat_pal = p;
                                    }
                                }
                            }
                        }
                    }

                    if (occ_cnt == 0) continue;
                    // Grounding guarantee: preserve z==0 foot contact cell unconditionally
                    bool is_sole = (cz == 0);
                    // Occupancy threshold by strategy:
                    int min_occ = 1;
                    if (strat == LodStrategy::SimpleCoarsen) {
                        min_occ = is_sole ? 1 : (block_vol / 2); // >=50% occupancy
                    } else if (strat == LodStrategy::MajorityMaterial) {
                        min_occ = is_sole ? 1 : std::max(1, block_vol / 4); // >=25%
                    } else {
                        // SilhouettePriority / BoneBoundaryPreserving / FeaturePreserving: keep any non-empty cell
                        min_occ = 1;
                    }
                    if (occ_cnt < min_occ) continue;

                    // Pick bone
                    uint8_t best_b = first_bone;
                    int best_bc = 0;
                    for (int b = 1; b < 16; ++b) {
                        if (bone_cnt[b] > best_bc) { best_bc = bone_cnt[b]; best_b = static_cast<uint8_t>(b); }
                    }
                    // Pick palette
                    uint8_t best_p = first_pal;
                    if (strat == LodStrategy::FeaturePreserving && feat_cnt > 0) {
                        best_p = feat_pal;
                        if (best_b == 0) best_b = feat_bone;
                    } else if (strat == LodStrategy::SimpleCoarsen) {
                        best_p = first_pal;
                    } else {
                        // Majority palette (optionally restricted to dominant bone for BoneBoundaryPreserving)
                        int best_pc = 0;
                        for (int p = 1; p < 256; ++p) {
                            if (pal_cnt[p] > best_pc) { best_pc = pal_cnt[p]; best_p = static_cast<uint8_t>(p); }
                        }
                    }

                    size_t did = dst.idx(cx, cy, cz);
                    dst.owner[did] = best_b;
                    dst.pal_out[did] = best_p;
                }
            }
        }
        return dst;
    }

    template <typename PosFn, typename NrmFn>
    static void greedy_mesh_bone(
        int sx, int sy, int sz,
        const std::vector<uint8_t>& grid,
        uint8_t bone_id,
        PosFn&& xform_pos,
        NrmFn&& xform_nrm,
        CharacterMesh& mesh
    ) {
        const int dims[3] = {sx, sy, sz};
        auto get = [&](int x, int y, int z) -> uint8_t {
            if (x < 0 || x >= sx || y < 0 || y >= sy || z < 0 || z >= sz) return 0;
            return grid[(static_cast<size_t>(x) * sy + y) * sz + z];
        };

        // 6 face directions: axis d in {0,1,2}, sign s in {-1, +1}
        for (int d = 0; d < 3; ++d) {
            int u = (d + 1) % 3;
            int v = (d + 2) % 3;
            int du = dims[u], dv = dims[v];
            std::vector<uint8_t> mask(static_cast<size_t>(du) * dv, 0);

            for (int sign : {-1, 1}) {
                float fn[3] = {0, 0, 0};
                fn[d] = static_cast<float>(sign);
                float gnx, gny, gnz;
                xform_nrm(fn[0], fn[1], fn[2], gnx, gny, gnz);

                for (int slice = 0; slice < dims[d]; ++slice) {
                    bool any_face = false;
                    for (int j = 0; j < dv; ++j) {
                        for (int i = 0; i < du; ++i) {
                            int c[3]; c[d] = slice; c[u] = i; c[v] = j;
                            uint8_t val = get(c[0], c[1], c[2]);
                            if (val == 0) { mask[static_cast<size_t>(j) * du + i] = 0; continue; }
                            int nb[3] = {c[0], c[1], c[2]};
                            nb[d] += sign;
                            uint8_t nval = get(nb[0], nb[1], nb[2]);
                            uint8_t fv = (nval == 0) ? val : 0;
                            mask[static_cast<size_t>(j) * du + i] = fv;
                            if (fv) any_face = true;
                        }
                    }
                    if (!any_face) continue;

                    // Match the Python reference mesher's scan order: grow across v, then across u.
                    for (int i = 0; i < du; ++i) {
                        for (int j = 0; j < dv; ) {
                            uint8_t pal = mask[static_cast<size_t>(j) * du + i];
                            if (pal == 0) { ++j; continue; }
                            int w = 1;
                            while (j + w < dv && mask[static_cast<size_t>(j + w) * du + i] == pal) ++w;
                            int h = 1;
                            bool done = false;
                            while (i + h < du && !done) {
                                for (int k = 0; k < w; ++k) {
                                    if (mask[static_cast<size_t>(j + k) * du + (i + h)] != pal) { done = true; break; }
                                }
                                if (!done) ++h;
                            }
                            // Clear merged region
                            for (int ii = i; ii < i + h; ++ii)
                                for (int jj = j; jj < j + w; ++jj)
                                    mask[static_cast<size_t>(jj) * du + ii] = 0;

                            // Emit quad (4 corners)
                            float plane = static_cast<float>(slice + (sign > 0 ? 1 : 0));
                            float c0[3], c1[3], c2[3], c3[3];
                            c0[d] = c1[d] = c2[d] = c3[d] = plane;
                            if (sign > 0) {
                                c0[u] = static_cast<float>(i);     c0[v] = static_cast<float>(j);
                                c1[u] = static_cast<float>(i + h); c1[v] = static_cast<float>(j);
                                c2[u] = static_cast<float>(i + h); c2[v] = static_cast<float>(j + w);
                                c3[u] = static_cast<float>(i);     c3[v] = static_cast<float>(j + w);
                            } else {
                                c0[u] = static_cast<float>(i);     c0[v] = static_cast<float>(j);
                                c1[u] = static_cast<float>(i);     c1[v] = static_cast<float>(j + w);
                                c2[u] = static_cast<float>(i + h); c2[v] = static_cast<float>(j + w);
                                c3[u] = static_cast<float>(i + h); c3[v] = static_cast<float>(j);
                            }

                            uint32_t base_v = static_cast<uint32_t>(mesh.vertices.size());
                            float uv_u = (static_cast<float>(pal) + 0.5f) / 256.0f;
                            const float* cs[4] = {c0, c1, c2, c3};
                            for (int q = 0; q < 4; ++q) {
                                Vertex vtx{};
                                xform_pos(cs[q][0], cs[q][1], cs[q][2], vtx.px, vtx.py, vtx.pz);
                                vtx.nx = gnx; vtx.ny = gny; vtx.nz = gnz;
                                vtx.u = uv_u; vtx.v = 0.5f;
                                vtx.joint_id = bone_id;
                                vtx.pal_idx = pal;
                                mesh.bbox_min[0] = std::min(mesh.bbox_min[0], vtx.px);
                                mesh.bbox_min[1] = std::min(mesh.bbox_min[1], vtx.py);
                                mesh.bbox_min[2] = std::min(mesh.bbox_min[2], vtx.pz);
                                mesh.bbox_max[0] = std::max(mesh.bbox_max[0], vtx.px);
                                mesh.bbox_max[1] = std::max(mesh.bbox_max[1], vtx.py);
                                mesh.bbox_max[2] = std::max(mesh.bbox_max[2], vtx.pz);
                                mesh.vertices.push_back(vtx);
                            }

                            // Winding order (note y->-z reflection flips handedness, handled consistently)
                            if (sign > 0) {
                                mesh.indices.push_back(base_v + 0);
                                mesh.indices.push_back(base_v + 2);
                                mesh.indices.push_back(base_v + 1);
                                mesh.indices.push_back(base_v + 0);
                                mesh.indices.push_back(base_v + 3);
                                mesh.indices.push_back(base_v + 2);
                            } else {
                                mesh.indices.push_back(base_v + 0);
                                mesh.indices.push_back(base_v + 1);
                                mesh.indices.push_back(base_v + 2);
                                mesh.indices.push_back(base_v + 0);
                                mesh.indices.push_back(base_v + 2);
                                mesh.indices.push_back(base_v + 3);
                            }
                            j += w;
                        }
                    }
                }
            }
        }
    }
};

} // namespace vx
