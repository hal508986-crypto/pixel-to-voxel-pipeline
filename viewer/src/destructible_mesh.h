// R13 動的チャンクメッシャ（raylib非依存）。16³チャンクを近傍参照（Halo）つきで面カリングし、面ごとに頂点色を持つ四角形を出す。
// 外観の同値性は「単位面集合（位置・向き・RGB）が静的GLBと一致」で保証する（Python faces.py と同じ面キー）。
#pragma once
#include <cstdint>
#include <vector>

#include "destructible_core.h"

namespace r13 {

struct Palette { uint8_t rgb[256][3] = {}; };

// ボクセル境界座標 -> ワールド(m): X=(bx-sx/2)/T, Y=(bz-zOrigin)/T, Z=-(by-sy/2)/T（GLB規約: ボクセルy=北=-Z）。
struct WorldMap {
    float T = 24.0f, hx = 0, hy = 0, zOrigin = 0;
    void Set(int sx, int sy, float tile, float zOrig) { T = tile; hx = sx * 0.5f; hy = sy * 0.5f; zOrigin = zOrig; }
    void ToWorld(float bx, float by, float bz, float out[3]) const {
        out[0] = (bx - hx) / T; out[1] = (bz - zOrigin) / T; out[2] = -(by - hy) / T;
    }
};

struct MeshData {
    std::vector<float> pos;        // xyz
    std::vector<float> nrm;        // xyz
    std::vector<uint8_t> col;      // rgba
    std::vector<uint16_t> idx;
    std::vector<uint64_t> faceKeys;  // 検証用（任意）: Python faces.py と同一の面キー
    std::vector<uint32_t> faceColors;
    int FaceCount() const { return int(idx.size() / 6); }
    void Clear() { pos.clear(); nrm.clear(); col.clear(); idx.clear(); faceKeys.clear(); faceColors.clear(); }
};

inline uint64_t FaceKey(int axis, int dir, int x, int y, int z) {
    return ((((uint64_t(axis * 2 + dir) * 1024 + x) * 1024 + y) * 1024) + z);
}

// 近傍が空（範囲外含む）の面だけを出す。voxelAt(x,y,z)->visual id（範囲外は0）。
// 範囲 [x0,x1)×[y0,y1)×[z0,z1) の固体voxelを走査。重複・欠損が出ないよう近傍は常に全体ボリュームから参照する。
template <class VoxelAt>
void MeshRegion(const VoxelAt& voxelAt, const Palette& pal, const WorldMap& wm, int x0, int x1, int y0, int y1, int z0, int z1,
                MeshData& out, bool recordKeys = false, const float* originShift = nullptr) {
    static const int D[6][3] = {{-1, 0, 0}, {1, 0, 0}, {0, -1, 0}, {0, 1, 0}, {0, 0, -1}, {0, 0, 1}};
    for (int z = z0; z < z1; ++z)
        for (int y = y0; y < y1; ++y)
            for (int x = x0; x < x1; ++x) {
                int v = voxelAt(x, y, z);
                if (!v) continue;
                for (int f = 0; f < 6; ++f) {
                    if (voxelAt(x + D[f][0], y + D[f][1], z + D[f][2])) continue;
                    int axis = f / 2, dir = f % 2;
                    // 面の4隅（ボクセル境界座標）。axis方向の境界 = 中心±0.5 を整数境界で表す: 負側 x, 正側 x+1。
                    int b[3] = {x, y, z};
                    b[axis] += dir;
                    int u = (axis + 1) % 3, w = (axis + 2) % 3;
                    float corner[4][3];
                    for (int c = 0; c < 4; ++c) {
                        int du = (c == 1 || c == 2) ? 1 : 0, dw = (c >= 2) ? 1 : 0;
                        float p[3] = {float(b[0]), float(b[1]), float(b[2])};
                        p[u] += du; p[w] += dw;
                        float wp[3];
                        wm.ToWorld(p[0], p[1], p[2], wp);
                        if (originShift) { wp[0] -= originShift[0]; wp[1] -= originShift[1]; wp[2] -= originShift[2]; }
                        std::memcpy(corner[c], wp, sizeof wp);
                    }
                    // ワールド法線（ボクセル軸→ワールド: x→+X, y→-Z, z→+Y）
                    float sgn = dir ? 1.0f : -1.0f;
                    float n[3] = {0, 0, 0};
                    if (axis == 0) n[0] = sgn; else if (axis == 1) n[2] = -sgn; else n[1] = sgn;
                    // 外向きになる巻き順: (u,w) 軸で右手系になるかは軸/向きで変わるため、幾何法線で決める。
                    float e1[3] = {corner[1][0] - corner[0][0], corner[1][1] - corner[0][1], corner[1][2] - corner[0][2]};
                    float e2[3] = {corner[2][0] - corner[0][0], corner[2][1] - corner[0][1], corner[2][2] - corner[0][2]};
                    float cr[3] = {e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]};
                    bool flip = (cr[0] * n[0] + cr[1] * n[1] + cr[2] * n[2]) < 0;
                    uint16_t base = uint16_t(out.pos.size() / 3);
                    for (int c = 0; c < 4; ++c) {
                        out.pos.insert(out.pos.end(), corner[c], corner[c] + 3);
                        out.nrm.insert(out.nrm.end(), n, n + 3);
                        out.col.push_back(pal.rgb[v][0]); out.col.push_back(pal.rgb[v][1]);
                        out.col.push_back(pal.rgb[v][2]); out.col.push_back(255);
                    }
                    static const uint16_t A[6] = {0, 1, 2, 0, 2, 3}, B[6] = {0, 2, 1, 0, 3, 2};
                    for (int k = 0; k < 6; ++k) out.idx.push_back(base + (flip ? B[k] : A[k]));
                    if (recordKeys) {
                        out.faceKeys.push_back(FaceKey(axis, dir, x, y, z));
                        out.faceColors.push_back((uint32_t(pal.rgb[v][0]) << 16) | (uint32_t(pal.rgb[v][1]) << 8) | pal.rgb[v][2]);
                    }
                }
            }
}

inline void MeshChunk(const Volume& vol, const Palette& pal, const WorldMap& wm, int cx, int cy, int cz, MeshData& out,
                      bool recordKeys = false) {
    auto at = [&](int x, int y, int z) -> int { return vol.In(x, y, z) ? vol.vis[vol.Idx(x, y, z)] : 0; };
    MeshRegion(at, pal, wm, cx * kChunk, std::min((cx + 1) * kChunk, vol.sx), cy * kChunk, std::min((cy + 1) * kChunk, vol.sy),
               cz * kChunk, std::min((cz + 1) * kChunk, vol.sz), out, recordKeys);
}

inline int ChunkCount(int s) { return (s + kChunk - 1) / kChunk; }

// 面キー集合の順序非依存ハッシュ（キー・色の組をソートして FNV-1a 64）。
inline uint64_t FaceSetHash(std::vector<std::pair<uint64_t, uint32_t>> faces) {
    std::sort(faces.begin(), faces.end());
    uint64_t h = 0xCBF29CE484222325ull;
    auto mix = [&](uint64_t v, int n) { for (int i = 0; i < n; ++i) { h ^= (v >> (8 * i)) & 0xFF; h *= 0x100000001B3ull; } };
    for (const auto& f : faces) { mix(f.first, 8); mix(f.second, 4); }
    return h;
}

}  // namespace r13
