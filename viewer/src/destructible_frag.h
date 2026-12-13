// R13 破片抽出（raylib非依存）: 分離成分 -> 連結・サイズ上限のクラスタ -> 剛体(質量/重心/慣性/コライダー)。
// Python scripts/r13_destructible/fragments.py と同じ分割規則（最長軸の整列順で二分→連結成分、Box貪欲被覆）。
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <map>
#include <numeric>
#include <tuple>
#include <vector>

#include "destructible_core.h"

namespace r13 {

struct FragConfig {
    int maxClusterVoxels = 1024, minBodyVoxels = 6, maxBodies = 64, maxBoxesPerBody = 48;
};

struct BoxI { int lo[3], hi[3]; };  // 両端含む（voxel添字）

struct Body {
    std::vector<int> voxelIdx;                // 元ボリューム添字
    std::vector<std::array<int, 3>> coords;
    std::vector<uint8_t> visual, material;
    double massKg = 0;
    double com[3] = {0, 0, 0};                // voxel座標（添字=中心）
    double inertia[3][3] = {};                // COMまわり [kg m²]
    std::vector<BoxI> boxes;
};

struct FragmentSet {
    std::vector<Body> bodies;
    std::vector<int> particleIdx;
    std::vector<uint8_t> particleVisual, particleMaterial;
};

inline std::vector<BoxI> BoxCover(const std::vector<std::array<int, 3>>& c) {
    int lo[3] = {1 << 30, 1 << 30, 1 << 30}, hi[3] = {-(1 << 30), -(1 << 30), -(1 << 30)};
    for (auto& p : c) for (int a = 0; a < 3; ++a) { lo[a] = std::min(lo[a], p[a]); hi[a] = std::max(hi[a], p[a]); }
    int s[3] = {hi[0] - lo[0] + 1, hi[1] - lo[1] + 1, hi[2] - lo[2] + 1};
    std::vector<uint8_t> f(size_t(s[0]) * s[1] * s[2], 0);
    auto at = [&](int x, int y, int z) -> uint8_t& { return f[x + s[0] * (y + s[1] * z)]; };
    for (auto& p : c) at(p[0] - lo[0], p[1] - lo[1], p[2] - lo[2]) = 1;
    std::vector<std::array<int, 3>> order;
    for (auto& p : c) order.push_back({p[0] - lo[0], p[1] - lo[1], p[2] - lo[2]});
    std::sort(order.begin(), order.end(), [](const auto& a, const auto& b) { return std::tie(a[2], a[1], a[0]) < std::tie(b[2], b[1], b[0]); });
    std::vector<BoxI> boxes;
    for (auto& q : order) {
        int x = q[0], y = q[1], z = q[2];
        if (!at(x, y, z)) continue;
        int x1 = x; while (x1 + 1 < s[0] && at(x1 + 1, y, z)) ++x1;
        int y1 = y;
        while (y1 + 1 < s[1]) { bool ok = true; for (int xx = x; xx <= x1; ++xx) if (!at(xx, y1 + 1, z)) { ok = false; break; } if (!ok) break; ++y1; }
        int z1 = z;
        while (z1 + 1 < s[2]) { bool ok = true; for (int yy = y; yy <= y1 && ok; ++yy) for (int xx = x; xx <= x1; ++xx) if (!at(xx, yy, z1 + 1)) { ok = false; break; } if (!ok) break; ++z1; }
        for (int zz = z; zz <= z1; ++zz) for (int yy = y; yy <= y1; ++yy) for (int xx = x; xx <= x1; ++xx) at(xx, yy, zz) = 0;
        boxes.push_back({{x + lo[0], y + lo[1], z + lo[2]}, {x1 + lo[0], y1 + lo[1], z1 + lo[2]}});
    }
    return boxes;
}

// coords の部分集合(添字配列)を6近傍連結成分に分ける（各成分は最小添字順で安定）。
inline std::vector<std::vector<int>> ConnectedSubsets(const std::vector<std::array<int, 3>>& coords, const std::vector<int>& ids) {
    // 部分集合のバウンディングボックス上に密配列を張って近傍を引く（std::map より桁違いに速い）。
    int lo[3] = {1 << 30, 1 << 30, 1 << 30}, hi[3] = {-(1 << 30), -(1 << 30), -(1 << 30)};
    for (int i : ids) for (int a = 0; a < 3; ++a) { lo[a] = std::min(lo[a], coords[i][a]); hi[a] = std::max(hi[a], coords[i][a]); }
    long long s0 = hi[0] - lo[0] + 1, s1 = hi[1] - lo[1] + 1, s2 = hi[2] - lo[2] + 1;
    std::vector<int> where(size_t(s0 * s1 * s2), -1);
    auto cell = [&](int x, int y, int z) -> long long { return (x - lo[0]) + s0 * ((y - lo[1]) + s1 * (long long)(z - lo[2])); };
    for (size_t k = 0; k < ids.size(); ++k) { const auto& c = coords[ids[k]]; where[size_t(cell(c[0], c[1], c[2]))] = int(k); }
    std::vector<uint8_t> seen(ids.size(), 0);
    std::vector<std::vector<int>> out;
    static const int D[6][3] = {{-1, 0, 0}, {1, 0, 0}, {0, -1, 0}, {0, 1, 0}, {0, 0, -1}, {0, 0, 1}};
    for (size_t s = 0; s < ids.size(); ++s) {
        if (seen[s]) continue;
        std::vector<int> comp, st{int(s)}; seen[s] = 1;
        while (!st.empty()) {
            int k = st.back(); st.pop_back(); comp.push_back(ids[k]);
            const auto& c = coords[ids[k]];
            for (auto& d : D) {
                int x = c[0] + d[0], y = c[1] + d[1], z = c[2] + d[2];
                if (x < lo[0] || y < lo[1] || z < lo[2] || x > hi[0] || y > hi[1] || z > hi[2]) continue;
                int j = where[size_t(cell(x, y, z))];
                if (j >= 0 && !seen[j]) { seen[j] = 1; st.push_back(j); }
            }
        }
        out.push_back(std::move(comp));
    }
    return out;
}

inline void SplitClusters(const std::vector<std::array<int, 3>>& coords, const std::vector<int>& ids, int maxVox,
                          std::vector<std::vector<int>>& out) {
    for (auto& sub : ConnectedSubsets(coords, ids)) {
        if (int(sub.size()) <= maxVox) { out.push_back(std::move(sub)); continue; }
        int lo[3] = {1 << 30, 1 << 30, 1 << 30}, hi[3] = {-(1 << 30), -(1 << 30), -(1 << 30)};
        for (int i : sub) for (int a = 0; a < 3; ++a) { lo[a] = std::min(lo[a], coords[i][a]); hi[a] = std::max(hi[a], coords[i][a]); }
        int ax = 0; for (int a = 1; a < 3; ++a) if (hi[a] - lo[a] > hi[ax] - lo[ax]) ax = a;  // argmax は最初の最大
        int a1 = (ax + 1) % 3, a2 = (ax + 2) % 3;
        std::vector<int> ord = sub;
        std::sort(ord.begin(), ord.end(), [&](int p, int q) {
            return std::tie(coords[p][ax], coords[p][a1], coords[p][a2]) < std::tie(coords[q][ax], coords[q][a1], coords[q][a2]); });
        size_t half = ord.size() / 2;
        SplitClusters(coords, std::vector<int>(ord.begin(), ord.begin() + half), maxVox, out);
        SplitClusters(coords, std::vector<int>(ord.begin() + half, ord.end()), maxVox, out);
    }
}

inline void FinishBody(Body& b, const double density[256], double voxelSize) {
    double M = 0, cm[3] = {0, 0, 0};
    std::vector<double> m(b.coords.size());
    for (size_t i = 0; i < b.coords.size(); ++i) {
        m[i] = density[b.material[i]] * voxelSize * voxelSize * voxelSize; M += m[i];
        for (int a = 0; a < 3; ++a) cm[a] += m[i] * b.coords[i][a];
    }
    for (int a = 0; a < 3; ++a) b.com[a] = cm[a] / M;
    b.massKg = M;
    double self = 0;
    for (size_t i = 0; i < b.coords.size(); ++i) {
        double p[3]; for (int a = 0; a < 3; ++a) p[a] = (b.coords[i][a] - b.com[a]) * voxelSize;
        double r2 = p[0] * p[0] + p[1] * p[1] + p[2] * p[2];
        for (int a = 0; a < 3; ++a) { b.inertia[a][a] += m[i] * r2; for (int c = 0; c < 3; ++c) b.inertia[a][c] -= m[i] * p[a] * p[c]; }
        self += m[i] * voxelSize * voxelSize / 6.0;
    }
    for (int a = 0; a < 3; ++a) b.inertia[a][a] += self;
}

inline void MakeBodies(const std::vector<std::array<int, 3>>& coords, const std::vector<int>& vidx, const std::vector<uint8_t>& vis,
                       const std::vector<uint8_t>& mat, const double density[256], double voxelSize, const FragConfig& cfg,
                       int maxVox, std::vector<Body>& out) {
    std::vector<int> all(coords.size()); std::iota(all.begin(), all.end(), 0);
    std::vector<std::vector<int>> groups; SplitClusters(coords, all, maxVox, groups);
    for (auto& g : groups) {
        Body b;
        for (int i : g) { b.coords.push_back(coords[i]); b.voxelIdx.push_back(vidx[i]); b.visual.push_back(vis[i]); b.material.push_back(mat[i]); }
        b.boxes = BoxCover(b.coords);
        if (int(b.boxes.size()) > cfg.maxBoxesPerBody && int(g.size()) > cfg.minBodyVoxels * 2) {
            MakeBodies(b.coords, b.voxelIdx, b.visual, b.material, density, voxelSize, cfg, std::max<int>(int(g.size()) / 2, 1), out);
            continue;
        }
        FinishBody(b, density, voxelSize);
        out.push_back(std::move(b));
    }
}

// components: 各成分の線形添字、payload: 各成分の (visual, material)。
inline FragmentSet BuildFragments(const Volume& vol, const std::vector<std::vector<int>>& components,
                                  const std::vector<std::vector<std::pair<uint8_t, uint8_t>>>& payload, int tileVox,
                                  const FragConfig& cfg = FragConfig()) {
    double density[256] = {}; for (int i = 0; i < 256; ++i) density[i] = vol.density[i];
    double voxelSize = 1.0 / tileVox;
    long total = 0; for (auto& c : components) total += long(c.size());
    int maxCluster = std::max<int>(cfg.maxClusterVoxels, int(std::ceil(double(total) / cfg.maxBodies * 1.5)));
    std::vector<Body> bodies, demoted;
    for (size_t k = 0; k < components.size(); ++k) {
        std::vector<std::array<int, 3>> coords; std::vector<uint8_t> vis, mat;
        for (size_t j = 0; j < components[k].size(); ++j) {
            int i = components[k][j];
            coords.push_back({i % vol.sx, (i / vol.sx) % vol.sy, i / (vol.sx * vol.sy)});
            vis.push_back(payload[k][j].first); mat.push_back(payload[k][j].second);
        }
        std::vector<Body> made; MakeBodies(coords, components[k], vis, mat, density, voxelSize, cfg, maxCluster, made);
        for (auto& b : made) (int(b.voxelIdx.size()) >= cfg.minBodyVoxels ? bodies : demoted).push_back(std::move(b));
    }
    std::stable_sort(bodies.begin(), bodies.end(), [](const Body& a, const Body& b) {
        if (a.voxelIdx.size() != b.voxelIdx.size()) return a.voxelIdx.size() > b.voxelIdx.size();
        return *std::min_element(a.voxelIdx.begin(), a.voxelIdx.end()) < *std::min_element(b.voxelIdx.begin(), b.voxelIdx.end()); });
    while (int(bodies.size()) > cfg.maxBodies) { demoted.push_back(std::move(bodies.back())); bodies.pop_back(); }
    FragmentSet fs; fs.bodies = std::move(bodies);
    for (auto& d : demoted) for (size_t i = 0; i < d.voxelIdx.size(); ++i) {
        fs.particleIdx.push_back(d.voxelIdx[i]); fs.particleVisual.push_back(d.visual[i]); fs.particleMaterial.push_back(d.material[i]); }
    return fs;
}

}  // namespace r13
