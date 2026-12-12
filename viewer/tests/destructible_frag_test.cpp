// destructible_frag.h の検証: Python参照と同じ分割（剛体数・各剛体の voxel数/Box数・粒子降格数・総質量）、占有収支、連結性、上限。
#include <cmath>
#include <set>

#include "../src/destructible_frag.h"
#include "r13_test_util.h"

using namespace r13;

static std::vector<std::pair<long long, long long>> Pairs(const std::vector<long long>& v) {
    std::vector<std::pair<long long, long long>> p; for (size_t i = 0; i + 1 < v.size(); i += 2) p.emplace_back(v[i], v[i + 1]); return p; }

static void CompareSummary(const std::string& js, size_t pos, const FragmentSet& f, const char* what) {
    auto bodies = IntsAfter(js, pos, "\"bodies\"");
    long long particles = NumAfter(js, pos, "\"particles\"");
    double mass = DblAfter(js, pos, "\"mass_kg\"");
    std::vector<std::pair<long long, long long>> got;
    double m = 0;
    for (auto& b : f.bodies) { got.emplace_back((long long)b.voxelIdx.size(), (long long)b.boxes.size()); m += b.massKg; }
    std::sort(got.begin(), got.end());
    auto want = Pairs(bodies); std::sort(want.begin(), want.end());
    CHECK(got == want, "%s: bodies (voxels,boxes) mismatch (%zu vs %zu)", what, got.size(), want.size());
    CHECK((long long)f.particleIdx.size() == particles, "%s: particles %zu != %lld", what, f.particleIdx.size(), particles);
    CHECK(std::fabs(m - mass) < 1e-4, "%s: mass %.6f != %.6f", what, m, mass);
}

static bool Connected6(const std::vector<std::array<int, 3>>& c) {
    std::set<std::array<int, 3>> s(c.begin(), c.end()), seen; std::vector<std::array<int, 3>> st{c[0]}; seen.insert(c[0]);
    while (!st.empty()) { auto p = st.back(); st.pop_back();
        for (int a = 0; a < 3; ++a) for (int d = -1; d <= 1; d += 2) { auto n = p; n[a] += d; if (s.count(n) && !seen.count(n)) { seen.insert(n); st.push_back(n); } } }
    return seen.size() == s.size();
}

int main(int argc, char** argv) {
    if (argc < 3) return 2;
    std::vector<uint8_t> blob; std::string err; Vgrid g;
    CHECK(ReadFile(argv[1], blob) && ParseVgrid(blob, g, err), "vgrid");
    Volume v; v.Init(g);
    std::string js = Slurp(argv[2]);
    size_t pos = js.find("\"events\"");
    int n = 0;
    while (true) {
        size_t k = js.find("\"kind\"", pos); if (k == std::string::npos) break; pos = k;
        Event e; e.kind = int(NumAfter(js, pos, "\"kind\"")); auto c = IntsAfter(js, pos, "\"c\""); auto ext = IntsAfter(js, pos, "\"ext\"");
        e.power = NumAfter(js, pos, "\"power\""); for (int a = 0; a < 3; ++a) { e.c[a] = int(c[a]); e.ext[a] = int(ext[a]); }
        size_t fp = js.find("\"fragments\"", pos);
        const Record& rec = v.Step(e);
        FragmentSet fs = BuildFragments(v, rec.detached, rec.detachedPayload, 24);
        char buf[32]; std::snprintf(buf, sizeof buf, "event %d", n);
        CompareSummary(js, fp, fs, buf);
        long long det = 0; for (auto& d : rec.detached) det += (long long)d.size();
        long long inBodies = 0; for (auto& b : fs.bodies) inBodies += (long long)b.voxelIdx.size();
        CHECK(inBodies + (long long)fs.particleIdx.size() == det, "event %d accounting", n);
        for (auto& b : fs.bodies) CHECK(Connected6(b.coords), "event %d body not connected", n);
        pos = fp; ++n;
    }
    CHECK(n >= 7, "events %d", n);
    // 照合ケース: slab(2400→8x300) / blocks_cap4(10塊→剛体4+粒子384)
    { Volume w; Vgrid wg; wg.sx = 40; wg.sy = 20; wg.sz = 4; size_t t = size_t(40) * 20 * 4; wg.visual.assign(t, 0); wg.material.assign(t, 0); wg.flags.assign(t, 0); w.Init(wg);
      std::vector<int> comp; std::vector<std::pair<uint8_t, uint8_t>> pay;
      for (int z = 0; z < 3; ++z) for (int y = 0; y < 20; ++y) for (int x = 0; x < 40; ++x) { comp.push_back(x + 40 * (y + 20 * z)); pay.emplace_back(uint8_t(1), uint8_t(2)); }
      FragConfig cfg; cfg.maxClusterVoxels = 512;
      FragmentSet f = BuildFragments(w, {comp}, {pay}, 24, cfg);
      size_t p = js.find("\"slab\""); CompareSummary(js, p, f, "slab");
      for (auto& b : f.bodies) CHECK(b.voxelIdx.size() <= 512, "cluster over cap"); }
    { Volume w; Vgrid wg; wg.sx = 60; wg.sy = 6; wg.sz = 6; size_t t = size_t(60) * 6 * 6; wg.visual.assign(t, 0); wg.material.assign(t, 0); wg.flags.assign(t, 0); w.Init(wg);
      std::vector<std::vector<int>> comps; std::vector<std::vector<std::pair<uint8_t, uint8_t>>> pays;
      for (int k = 0; k < 10; ++k) { std::vector<int> c; std::vector<std::pair<uint8_t, uint8_t>> p;
          for (int z = 0; z < 4; ++z) for (int y = 0; y < 4; ++y) for (int x = 0; x < 4; ++x) { c.push_back((k * 6 + x) + 60 * (y + 6 * z)); p.emplace_back(uint8_t(1), uint8_t(4)); }
          comps.push_back(c); pays.push_back(p); }
      FragConfig cfg; cfg.maxBodies = 4;
      FragmentSet f = BuildFragments(w, comps, pays, 24, cfg);
      size_t p = js.find("\"blocks_cap4\""); CompareSummary(js, p, f, "blocks_cap4");
      CHECK(f.bodies.size() == 4, "cap 4"); }
    std::printf(g_fail ? "FAILED (%d)\n" : "destructible_frag_test OK (%d events)\n", g_fail ? g_fail : n);
    return g_fail ? 1 : 0;
}
