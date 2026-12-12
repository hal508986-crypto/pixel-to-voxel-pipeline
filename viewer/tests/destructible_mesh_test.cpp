// destructible_mesh.h の検証:
//  1) 占有→面集合が Python 参照(faces.py)と一致  2) Halo付き部分再メッシュ == 全再構築（面集合・色・法線）
//  3) Haloなしだと重複面が出る（陰性対照）  4) 16³ 再メッシュ時間の p50/p95/p99（任意: 第3引数に vgrid）
// 使い方: destructible_mesh_test.exe <synthetic.vgrid> <synthetic_golden.json> [bench.vgrid]
#include <chrono>
#include <cmath>
#include <map>

#include "../src/destructible_mesh.h"
#include "r13_test_util.h"

using namespace r13;

static std::vector<std::pair<uint64_t, uint32_t>> FacesOf(const MeshData& m) {
    std::vector<std::pair<uint64_t, uint32_t>> f;
    for (size_t i = 0; i < m.faceKeys.size(); ++i) f.emplace_back(m.faceKeys[i], m.faceColors[i]);
    return f;
}

static std::vector<std::pair<uint64_t, uint32_t>> FullFaces(const Volume& v, const Palette& pal, const WorldMap& wm) {
    std::vector<std::pair<uint64_t, uint32_t>> all;
    for (int cz = 0; cz < ChunkCount(v.sz); ++cz) for (int cy = 0; cy < ChunkCount(v.sy); ++cy) for (int cx = 0; cx < ChunkCount(v.sx); ++cx) {
        MeshData m; MeshChunk(v, pal, wm, cx, cy, cz, m, true);
        auto f = FacesOf(m); all.insert(all.end(), f.begin(), f.end());
    }
    return all;
}

int main(int argc, char** argv) {
    if (argc < 3) { std::printf("usage\n"); return 2; }
    std::vector<uint8_t> blob; std::string err; r13::Vgrid g;
    CHECK(ReadFile(argv[1], blob) && ParseVgrid(blob, g, err), "vgrid");
    Volume v; v.Init(g);
    std::string js = Slurp(argv[2]);
    Palette pal;
    { size_t pos = 0; auto p = IntsAfter(js, pos, "\"palette\""); for (size_t i = 0; i + 2 < p.size() && i / 3 + 1 < 256; i += 3) for (int c = 0; c < 3; ++c) pal.rgb[i / 3 + 1][c] = uint8_t(p[i + c]); }
    WorldMap wm; wm.Set(v.sx, v.sy, 24.0f, 0.0f);

    // 1) 初期 面集合 == Python
    { size_t pos = js.find("\"faces_initial\""); long long n = NumAfter(js, pos, "\"count\""); std::string h = StrAfter(js, pos, "\"hash\"");
      auto f = FullFaces(v, pal, wm); CHECK((long long)f.size() == n, "initial faces %zu != %lld", f.size(), n);
      CHECK(Hex(FaceSetHash(f)) == h, "initial face hash"); }

    // 2) 部分再メッシュ（dirty チャンクのみ）== 全再構築
    std::map<std::array<int, 3>, MeshData> cache;
    for (int cz = 0; cz < ChunkCount(v.sz); ++cz) for (int cy = 0; cy < ChunkCount(v.sy); ++cy) for (int cx = 0; cx < ChunkCount(v.sx); ++cx)
        MeshChunk(v, pal, wm, cx, cy, cz, cache[{cx, cy, cz}], true);
    size_t pos = js.find("\"events\"");
    int n = 0; size_t remeshed = 0, totalChunks = cache.size();
    while (true) {
        size_t k = js.find("\"kind\"", pos); if (k == std::string::npos) break; pos = k;
        Event e; e.kind = int(NumAfter(js, pos, "\"kind\"")); auto c = IntsAfter(js, pos, "\"c\""); auto ext = IntsAfter(js, pos, "\"ext\"");
        e.power = NumAfter(js, pos, "\"power\""); for (int a = 0; a < 3; ++a) { e.c[a] = int(c[a]); e.ext[a] = int(ext[a]); }
        const Record& rec = v.Step(e);
        for (const auto& ch : rec.dirtyChunks) { MeshData m; MeshChunk(v, pal, wm, ch[0], ch[1], ch[2], m, true); cache[{ch[0], ch[1], ch[2]}] = std::move(m); ++remeshed; }
        std::vector<std::pair<uint64_t, uint32_t>> part;
        for (auto& kv : cache) { auto f = FacesOf(kv.second); part.insert(part.end(), f.begin(), f.end()); }
        auto full = FullFaces(v, pal, wm);
        CHECK(part.size() == full.size() && FaceSetHash(part) == FaceSetHash(full), "ev%d partial != full (%zu vs %zu)", n, part.size(), full.size());
        ++n;
    }
    { size_t p2 = js.find("\"faces_final\""); long long fc = NumAfter(js, p2, "\"count\""); std::string fh = StrAfter(js, p2, "\"hash\"");
      auto full = FullFaces(v, pal, wm); CHECK((long long)full.size() == fc, "final faces %zu != %lld", full.size(), fc); CHECK(Hex(FaceSetHash(full)) == fh, "final face hash vs python"); }
    std::printf("partial remesh touched %zu chunk-updates over %d events (total chunks %zu)\n", remeshed, n, totalChunks);

    // 3) 陰性対照: Haloなし（チャンク外を空扱い）だと内部境界に重複面が出る
    { size_t noHalo = 0, withHalo = 0;
      for (int cz = 0; cz < ChunkCount(v.sz); ++cz) for (int cy = 0; cy < ChunkCount(v.sy); ++cy) for (int cx = 0; cx < ChunkCount(v.sx); ++cx) {
          MeshData a, b; MeshChunk(v, pal, wm, cx, cy, cz, a, true);
          int x0 = cx * kChunk, y0 = cy * kChunk, z0 = cz * kChunk;
          auto isolated = [&](int x, int y, int z) -> int { if (x < x0 || y < y0 || z < z0 || x >= x0 + kChunk || y >= y0 + kChunk || z >= z0 + kChunk) return 0; return v.In(x, y, z) ? v.vis[v.Idx(x, y, z)] : 0; };
          MeshRegion(isolated, pal, wm, x0, std::min(x0 + kChunk, v.sx), y0, std::min(y0 + kChunk, v.sy), z0, std::min(z0 + kChunk, v.sz), b, true);
          withHalo += a.faceKeys.size(); noHalo += b.faceKeys.size(); }
      CHECK(noHalo > withHalo, "no-halo control must produce extra internal faces (%zu vs %zu)", noHalo, withHalo); }

    // 4) 幾何: 法線は単位長で、三角形の巻き順が法線と一致（外向き）。面積合計 = 面数/T²
    { MeshData m; MeshRegion([&](int x, int y, int z) -> int { return v.In(x, y, z) ? v.vis[v.Idx(x, y, z)] : 0; }, pal, wm, 0, v.sx, 0, v.sy, 0, v.sz, m);
      int badN = 0, badW = 0; double area = 0;
      for (size_t t = 0; t + 2 < m.idx.size(); t += 3) {
          const float* a = &m.pos[3 * m.idx[t]]; const float* b = &m.pos[3 * m.idx[t + 1]]; const float* c = &m.pos[3 * m.idx[t + 2]];
          const float* nn = &m.nrm[3 * m.idx[t]];
          if (std::fabs(nn[0] * nn[0] + nn[1] * nn[1] + nn[2] * nn[2] - 1.0f) > 1e-3f) ++badN;
          float e1[3] = {b[0] - a[0], b[1] - a[1], b[2] - a[2]}, e2[3] = {c[0] - a[0], c[1] - a[1], c[2] - a[2]};
          float cr[3] = {e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]};
          if (cr[0] * nn[0] + cr[1] * nn[1] + cr[2] * nn[2] <= 0) ++badW;
          area += 0.5 * std::sqrt(double(cr[0]) * cr[0] + double(cr[1]) * cr[1] + double(cr[2]) * cr[2]); }
      CHECK(badN == 0 && badW == 0, "normals/winding bad: %d %d", badN, badW);
      double expect = double(m.FaceCount()) / (24.0 * 24.0);
      CHECK(std::fabs(area - expect) < 1e-4, "area %.6f != %.6f", area, expect); }

    // 5) ベンチ（任意）
    if (argc >= 4) {
        std::vector<uint8_t> bb; r13::Vgrid bg; std::string e2;
        if (ReadFile(argv[3], bb) && ParseVgrid(bb, bg, e2)) {
            Volume bv; bv.Init(bg); WorldMap bw; bw.Set(bv.sx, bv.sy, 24.0f, 0.0f);
            std::vector<double> ms;
            for (int rep = 0; rep < 5; ++rep)
                for (int cz = 0; cz < ChunkCount(bv.sz); ++cz) for (int cy = 0; cy < ChunkCount(bv.sy); ++cy) for (int cx = 0; cx < ChunkCount(bv.sx); ++cx) {
                    MeshData m; auto t0 = std::chrono::high_resolution_clock::now();
                    MeshChunk(bv, pal, bw, cx, cy, cz, m, false);
                    auto t1 = std::chrono::high_resolution_clock::now();
                    if (m.FaceCount() > 0) ms.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count()); }
            std::sort(ms.begin(), ms.end());
            auto q = [&](double p) { return ms[std::min(ms.size() - 1, size_t(p * ms.size()))]; };
            std::printf("BENCH 16^3 chunk remesh (non-empty chunks n=%zu): p50=%.3f p95=%.3f p99=%.3f max=%.3f ms\n", ms.size(), q(0.5), q(0.95), q(0.99), ms.back());
        }
    }
    std::printf(g_fail ? "FAILED (%d)\n" : "destructible_mesh_test OK\n", g_fail);
    return g_fail ? 1 : 0;
}
