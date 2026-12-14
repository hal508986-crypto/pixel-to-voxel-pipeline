// Native C++17 verification harness for voxel_vfx_box16.hpp and arcana_spells.hpp.
// Checks 96Hz double-sampling bit-exact determinism, clean 0/endF recovery,
// Box16 size/axis/bucket invariants, and half-open (prev, cur] tile-hit boundaries.
#include "arcana_spells.hpp"
#include "holy_cross_spell.hpp"
#include "voxel_vfx_box16.hpp"

#include <bitset>
#include <cassert>
#include <cmath>
#include <cstring>
#include <iostream>
#include <set>
#include <utility>

int main() {
    // 1. Verify reusable combat_vfx::FrameBuffer primitives
    combat_vfx::FrameBuffer<> fb{};
    fb.Clear();
    fb.Put({ 0.1f, 0.2f, -0.3f }, 0.14f, 0.28f, 0.07f, 1, { 0.0f, -1.0f, 0.0f });
    fb.Cube({ 0.0f, 0.5f, 0.0f }, 0.07f, 0);
    fb.Line({ 0.0f, 0.0f, 0.0f }, { 0.5f, 0.5f, 0.0f }, 0.04f, 2);
    fb.Ring({ 0.0f, 0.05f, 0.0f }, 0.5f, 0.03f, 1, 8);
    fb.Star({ 0.0f, 1.0f, 0.0f }, 0.3f, 0);
    assert(!fb.invalid && !fb.overflow);
    assert(fb.count == 1 + 1 + 1 + 8 + 3);
    assert(fb.boxes[0].ay >= 0); // +Y hemisphere canonicalization
    assert(combat_vfx::CrossedHit(28.0f, 28.25f, 28.25f));
    assert(!combat_vfx::CrossedHit(28.25f, 29.0f, 28.25f));
    assert(!combat_vfx::CrossedHit(29.0f, 28.0f, 28.25f)); // rewind must not trigger

    // 2. Verify all 4 ARCANA spells at 96Hz (0..288)
    arcana::Frame a{}, b{};
    constexpr int expectedTiles[4] = { 13, 7, 3, 9 };
    for (int i = 0; i < 4; ++i) {
        arcana::Spell s = static_cast<arcana::Spell>(i);
        std::set<std::pair<int, int>> seen;
        for (int f = 0; f < 72; ++f) {
            arcana::crossed(s, static_cast<float>(f), static_cast<float>(f + 1), 1,
                            [&](arcana::Hit h) { seen.insert({ h.dx, h.dz }); });
        }
        assert(static_cast<int>(seen.size()) == expectedTiles[i]);

        int early = 0;
        arcana::crossed(s, 0.0f, 28.249f, 0, [&](arcana::Hit) { ++early; });
        assert(early == 0);
        int first = 0;
        arcana::crossed(s, 28.249f, 28.25f, 0, [&](arcana::Hit) { ++first; });
        assert(first > 0);
        int rewindHits = 0;
        arcana::crossed(s, 30.0f, 27.0f, 0, [&](arcana::Hit) { ++rewindHits; });
        assert(rewindHits == 0);

        int peakCubes = 0;
        int peakBuckets = 0;
        for (int j = 0; j <= 288; ++j) {
            float f24 = j * 0.25f;
            a.sample(s, f24);
            b.sample(s, f24);
            assert(!a.invalid && !a.overflow);
            assert(a.count == b.count);
            assert(std::memcmp(a.boxes.data(), b.boxes.data(), static_cast<size_t>(a.count) * sizeof(arcana::Box)) == 0);
            if (j == 0 || j == 288) assert(a.count == 0);

            std::bitset<8> bins;
            for (int k = 0; k < a.count; ++k) {
                const arcana::Box& v = a.boxes[k];
                assert(v.sx >= 1 && v.sy >= 1 && v.sz >= 1);
                assert(v.bucket <= 7);
                float axLen = arcana::norm({ v.ax / 127.0f, v.ay / 127.0f, v.az / 127.0f });
                assert(std::abs(axLen - 1.0f) <= 0.015f);
                bins.set(v.bucket);
            }
            peakCubes = std::max(peakCubes, a.count);
            peakBuckets = std::max(peakBuckets, static_cast<int>(bins.count()));

            int emitted = 0;
            bool ok = arcana::emit(b, s, f24, {}, 0, [&](arcana::Instance inst, int turn) {
                assert(turn == 0 && emitted < a.count);
                const arcana::Box& v = a.boxes[emitted++];
                assert(inst.bucket == v.bucket);
                assert(std::abs(arcana::norm(inst.axis) - 1.0f) < 1e-4f);
            });
            assert(ok && emitted == a.count);
        }
        assert(peakCubes <= arcana::maxCubes && peakBuckets <= 8);
        std::cout << "[PASS] " << arcana::GetSpellMeta(s).displayName
                  << ": tiles=" << seen.size()
                  << " peak_cubes=" << peakCubes
                  << " peak_buckets=" << peakBuckets << "\n";
    }

    // 3. Verify HolyCross (9-tile cross grand spell) at 96Hz (0..288)
    {
        const std::set<std::pair<int, int>> expectedCross = {
            { 0, 0 }, { 1, 0 }, { -1, 0 }, { 2, 0 }, { -2, 0 },
            { 0, 1 }, { 0, -1 }, { 0, 2 }, { 0, -2 }
        };
        for (int turn = 0; turn < 4; ++turn) {
            std::set<std::pair<int, int>> seen;
            for (int f = 0; f < 72; ++f) {
                holy_cross::Crossed(static_cast<float>(f), static_cast<float>(f + 1), turn,
                                    [&](combat_vfx::TileHit h) { seen.insert({ h.dx, h.dz }); });
            }
            assert(seen == expectedCross);
        }

        int early = 0;
        holy_cross::Crossed(0.0f, 28.249f, 0, [&](combat_vfx::TileHit) { ++early; });
        assert(early == 0);
        int first = 0;
        holy_cross::Crossed(28.249f, 28.25f, 0, [&](combat_vfx::TileHit h) {
            assert(h.dx == 0 && h.dz == 0);
            ++first;
        });
        assert(first == 1);
        int inner = 0;
        holy_cross::Crossed(30.249f, 30.25f, 0, [&](combat_vfx::TileHit) { ++inner; });
        assert(inner == 4);
        int outer = 0;
        holy_cross::Crossed(32.249f, 32.25f, 0, [&](combat_vfx::TileHit) { ++outer; });
        assert(outer == 4);
        int rewindHits = 0;
        holy_cross::Crossed(30.0f, 27.0f, 0, [&](combat_vfx::TileHit) { ++rewindHits; });
        assert(rewindHits == 0);

        combat_vfx::FrameBuffer<> ha{}, hb{};
        int peakCubes = 0;
        float peakFrame24 = 0.0f;
        int peakBuckets = 0;
        std::bitset<8> everUsedBuckets;
        for (int j = 0; j <= 288; ++j) {
            float f24 = j * 0.25f;
            holy_cross::Sample(ha, f24);
            holy_cross::Sample(hb, f24);
            assert(!ha.invalid && !ha.overflow);
            assert(ha.count == hb.count);
            assert(std::memcmp(ha.boxes.data(), hb.boxes.data(),
                               static_cast<size_t>(ha.count) * sizeof(combat_vfx::Box16)) == 0);
            if (j == 0 || j == 288) assert(ha.count == 0);

            std::bitset<8> bins;
            for (int k = 0; k < ha.count; ++k) {
                const combat_vfx::Box16& v = ha.boxes[k];
                assert(v.sx >= 1 && v.sy >= 1 && v.sz >= 1);
                assert(v.bucket <= 7);
                assert(v.ay >= 0);
                float axLen = combat_vfx::Norm({ v.ax / 127.0f, v.ay / 127.0f, v.az / 127.0f });
                assert(std::abs(axLen - 1.0f) <= 0.015f);
                bins.set(v.bucket);
                everUsedBuckets.set(v.bucket);
            }
            if (ha.count > peakCubes) {
                peakCubes = ha.count;
                peakFrame24 = f24;
            }
            peakBuckets = std::max(peakBuckets, static_cast<int>(bins.count()));

            int emitted = 0;
            bool ok = holy_cross::Emit(hb, f24, {}, 1, [&](const combat_vfx::UnpackedBox& inst, int turn) {
                assert(turn == 1 && emitted < ha.count);
                const combat_vfx::Box16& v = ha.boxes[emitted++];
                assert(inst.bucket == v.bucket);
                assert(std::abs(combat_vfx::Norm(inst.axis) - 1.0f) < 1e-4f);
            });
            assert(ok && emitted == ha.count);
        }
        assert(peakCubes <= combat_vfx::kDefaultMaxCubes && peakBuckets <= 8);
        assert(everUsedBuckets.count() == 8); // Verify all 5+3 buckets are utilized
        std::cout << "[PASS] " << holy_cross::GetSpellMeta().displayName
                  << ": tiles=" << expectedCross.size()
                  << " peak_cubes=" << peakCubes
                  << " peak_frame_24=" << peakFrame24
                  << " peak_buckets=" << peakBuckets << "\n";
    }
    return 0;
}
