// destructible_phys.h: 破片の落下・着地・休止、静的ボクセル上での静止、決定論、性能。
#include <chrono>
#include <cmath>

#include "../src/destructible_phys.h"
#include "r13_test_util.h"

using namespace r13;

static Volume EmptyVolume(int sx, int sy, int sz) {
    Vgrid g; g.sx = sx; g.sy = sy; g.sz = sz; size_t n = size_t(sx) * sy * sz; g.visual.assign(n, 0); g.material.assign(n, 0); g.flags.assign(n, 0);
    Volume v; v.Init(g); return v;
}
static Body CubeBody(const Volume& v, int n, int ox, int oy, int oz, uint8_t mat) {
    std::vector<int> comp; std::vector<std::pair<uint8_t, uint8_t>> pay;
    for (int z = 0; z < n; ++z) for (int y = 0; y < n; ++y) for (int x = 0; x < n; ++x) { comp.push_back(v.Idx(ox + x, oy + y, oz + z)); pay.emplace_back(uint8_t(1), mat); }
    FragConfig cfg; cfg.minBodyVoxels = 1;
    FragmentSet f = BuildFragments(v, {comp}, {pay}, 24, cfg);
    return f.bodies[0];
}

int main() {
    // 1) 地面への自由落下: 着地・休止・貫通なし・COM高さ≒半辺
    {
        Volume vol = EmptyVolume(64, 64, 64);   // 空の静的ボリューム（占有なし）
        PhysWorld w; w.vol = &vol; w.wm.Set(64, 64, 24.0f, 0.0f); w.tileVox = 24;
        Body b = CubeBody(vol, 8, 28, 28, 40, 2);
        w.bodies.push_back(w.MakeBody(b, 0));
        double half = 4.0 / 24.0;
        double minY = 1e9;
        for (int i = 0; i < 120 * 6; ++i) { w.Step(1.0 / 120); minY = std::min(minY, w.bodies[0].pos.y); }
        const PhysBody& pb = w.bodies[0];
        CHECK(std::isfinite(pb.pos.y) && std::isfinite(pb.q.w), "NaN");
        CHECK(pb.asleep, "cube must sleep after landing");
        CHECK(std::fabs(pb.pos.y - half) < 0.03, "rest height %.4f vs %.4f", pb.pos.y, half);
        CHECK(minY > half - 0.06, "tunnelling: min y %.4f", minY);
    }
    // 2) 静的ボクセルの台の上に着地
    {
        Volume vol = EmptyVolume(64, 64, 64);
        for (int z = 0; z < 12; ++z) for (int y = 20; y < 44; ++y) for (int x = 20; x < 44; ++x) { int i = vol.Idx(x, y, z); vol.vis[i] = 1; vol.mat[i] = 2; }
        PhysWorld w; w.vol = &vol; w.wm.Set(64, 64, 24.0f, 0.0f); w.tileVox = 24;
        Body b = CubeBody(vol, 6, 29, 29, 40, 2);
        w.bodies.push_back(w.MakeBody(b, 0));
        for (int i = 0; i < 120 * 6; ++i) w.Step(1.0 / 120);
        double top = 12.0 / 24.0, half = 3.0 / 24.0;
        CHECK(w.bodies[0].asleep, "must sleep on platform");
        CHECK(std::fabs(w.bodies[0].pos.y - (top + half)) < 0.03, "platform rest %.4f vs %.4f", w.bodies[0].pos.y, top + half);
    }
    // 3) 薄板が傾いて落ちても発散しない・休止する
    {
        Volume vol = EmptyVolume(64, 64, 64);
        PhysWorld w; w.vol = &vol; w.wm.Set(64, 64, 24.0f, 0.0f); w.tileVox = 24;
        std::vector<int> comp; std::vector<std::pair<uint8_t, uint8_t>> pay;
        for (int y = 0; y < 16; ++y) for (int x = 0; x < 16; ++x) for (int z = 0; z < 2; ++z) { comp.push_back(vol.Idx(24 + x, 24 + y, 30 + z)); pay.emplace_back(uint8_t(1), uint8_t(2)); }
        FragConfig cfg; FragmentSet f = BuildFragments(vol, {comp}, {pay}, 24, cfg);
        PhysBody pb = w.MakeBody(f.bodies[0], 0); pb.w = {1.5, 0.3, 0.7}; w.bodies.push_back(pb);
        for (int i = 0; i < 120 * 12; ++i) w.Step(1.0 / 120);
        CHECK(std::isfinite(w.bodies[0].pos.y) && w.bodies[0].pos.y > -0.05 && w.bodies[0].pos.y < 1.0, "slab y=%.3f", w.bodies[0].pos.y);
        CHECK(w.bodies[0].asleep, "slab must settle (sleepT=%.2f)", w.bodies[0].sleepT);
    }
    // 4) 決定論: 同入力・同固定dtで状態が完全一致
    {
        auto run = []() { Volume vol = EmptyVolume(64, 64, 64); PhysWorld w; w.vol = &vol; w.wm.Set(64, 64, 24.0f, 0.0f);
            std::vector<int> comp; std::vector<std::pair<uint8_t, uint8_t>> pay;
            for (int z = 0; z < 5; ++z) for (int y = 0; y < 3; ++y) for (int x = 0; x < 7; ++x) { comp.push_back(vol.Idx(10 + x, 10 + y, 30 + z)); pay.emplace_back(uint8_t(1), uint8_t(4)); }
            FragConfig cfg; FragmentSet f = BuildFragments(vol, {comp}, {pay}, 24, cfg);
            PhysBody pb = w.MakeBody(f.bodies[0], 0); pb.w = {0.4, 1.0, 0.2}; w.bodies.push_back(pb);
            for (int i = 0; i < 600; ++i) w.Step(1.0 / 120);
            return w.bodies[0]; };
        PhysBody a = run(), b = run();
        CHECK(a.pos.x == b.pos.x && a.pos.y == b.pos.y && a.pos.z == b.pos.z && a.q.w == b.q.w && a.q.x == b.q.x, "determinism");
    }
    // 5) 性能: 64剛体×最大160点を1ステップ
    {
        Volume vol = EmptyVolume(64, 64, 64);
        for (int z = 0; z < 6; ++z) for (int y = 0; y < 64; ++y) for (int x = 0; x < 64; ++x) { int i = vol.Idx(x, y, z); vol.vis[i] = 1; vol.mat[i] = 2; }
        PhysWorld w; w.vol = &vol; w.wm.Set(64, 64, 24.0f, 0.0f);
        for (int k = 0; k < 64; ++k) { Body b = CubeBody(vol, 5, 4 + (k % 8) * 7, 4 + (k / 8) * 7, 20 + k % 5, 2); PhysBody pb = w.MakeBody(b, k); pb.pos.y += 0.2; w.bodies.push_back(pb); }
        std::vector<double> ms;
        for (int i = 0; i < 240; ++i) { auto t0 = std::chrono::high_resolution_clock::now(); w.Step(1.0 / 120); auto t1 = std::chrono::high_resolution_clock::now(); ms.push_back(std::chrono::duration<double, std::milli>(t1 - t0).count()); }
        std::sort(ms.begin(), ms.end());
        std::printf("BENCH own solver 64 bodies x<=160 pts: p50=%.3f p95=%.3f max=%.3f ms/step (active at end %d)\n", ms[ms.size() / 2], ms[size_t(ms.size() * 0.95)], ms.back(), w.Active());
    }
    std::printf(g_fail ? "FAILED (%d)\n" : "destructible_phys_test OK\n", g_fail);
    return g_fail ? 1 : 0;
}
