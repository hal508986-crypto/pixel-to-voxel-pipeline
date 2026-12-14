// HolyCross ("聖十字") 9-Tile Cross SRPG Grand Spell Voxel VFX.
// Built strictly on combat_vfx::Box16 ABI (voxel_vfx_box16.hpp):
//   - 1/70 m spatial quantization, +Y hemisphere axis canonicalization
//   - Stateless 5-primitive choreography (Put/Cube/Line/Ring/Star) + Window/EaseOut3/Hash01
//   - World-fixed quarter-view basis (kQuarterRight / kQuarterFront), zero billboards
//   - 5+3 holy luminance hierarchy (0..4 unlit, 5..7 lit marble/gold-leaf shards)
//   - Strict 9-tile cross AoE: (0,0) + (±1,0), (±2,0), (0,±1), (0,±2)
#pragma once

#include "voxel_vfx_box16.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace holy_cross {

constexpr float kCastF = 27.0f;
constexpr float kHitF = 28.25f;
constexpr float kEndF = 72.0f;

constexpr combat_vfx::Vec3 kCasterPos{ -2.0f, 0.0f, 3.0f };
constexpr combat_vfx::Vec3 kStaffTipPos{ -1.64f, 1.56f, 2.84f };

struct Rgb8 {
    std::uint8_t r, g, b;
};

struct SpellMeta {
    const char* id;
    const char* displayName;
    const char* aoeLabel;
    Rgb8 palette[8]; // 0..4 unlit, 5..7 lit
    Rgb8 lightColor;
};

inline const SpellMeta& GetSpellMeta() {
    static constexpr SpellMeta kMeta{
        "holycross",
        "HolyCross",
        "Cross-9 (+2f ripple)",
        {
            { 0xff, 0xfd, 0xf2 }, // 0: Pure white-gold core (Unlit)
            { 0xff, 0xcf, 0x3f }, // 1: Radiant sanctuary gold (Unlit)
            { 0x99, 0xd8, 0xf4 }, // 2: Pale celestial azure-gold midtone (Unlit)
            { 0x73, 0x4b, 0x1e }, // 3: Deep antique bronze / cathedral shadow rib (Unlit)
            { 0x16, 0x20, 0x4a }, // 4: Deep sacred navy core (Unlit)
            { 0xeb, 0xe4, 0xd6 }, // 5: Sunlit sacred marble (Lit)
            { 0xc9, 0xa2, 0x55 }, // 6: Gilded limestone / gold-leaf (Lit)
            { 0x6b, 0x73, 0x8a }  // 7: Cathedral slate-marble shadow (Lit)
        },
        { 0xff, 0xe3, 0x88 }
    };
    return kMeta;
}

// Single source of truth for SRPG 9-tile Cross impacts (center -> inner 4 -> outer 4).
template <class Fn>
inline void Impacts(Fn&& onHit) {
    onHit(combat_vfx::TileHit{ kHitF, 0, 0 });
    onHit(combat_vfx::TileHit{ kHitF + 2.0f,  1,  0 });
    onHit(combat_vfx::TileHit{ kHitF + 2.0f, -1,  0 });
    onHit(combat_vfx::TileHit{ kHitF + 2.0f,  0,  1 });
    onHit(combat_vfx::TileHit{ kHitF + 2.0f,  0, -1 });
    onHit(combat_vfx::TileHit{ kHitF + 4.0f,  2,  0 });
    onHit(combat_vfx::TileHit{ kHitF + 4.0f, -2,  0 });
    onHit(combat_vfx::TileHit{ kHitF + 4.0f,  0,  2 });
    onHit(combat_vfx::TileHit{ kHitF + 4.0f,  0, -2 });
}

// Half-open (previous24, current24] tile hit query with quarter-turn rotation.
template <class Fn>
inline void Crossed(float previous24, float current24, int quarterTurns, Fn&& fn) {
    if (current24 <= previous24) return;
    Impacts([&](combat_vfx::TileHit h) {
        if (!combat_vfx::CrossedHit(previous24, current24, h.frame24)) return;
        int dx = h.dx;
        int dz = h.dz;
        combat_vfx::RotateTileXZ(dx, dz, quarterTurns);
        fn(combat_vfx::TileHit{ h.frame24, dx, dz });
    });
}

namespace detail {

using FB = combat_vfx::FrameBuffer<combat_vfx::kDefaultMaxCubes>;
using V3 = combat_vfx::Vec3;

inline V3 Mix(V3 a, V3 b, float t) { return a + (b - a) * t; }

inline V3 QuarterPlane3D(float rCoord, float yCoord, float fCoord = 0.0f) {
    return combat_vfx::kQuarterRight * rCoord + combat_vfx::AxisY(yCoord) + combat_vfx::kQuarterFront * fCoord;
}

inline void SafeRing(FB& fb, V3 center, float radius, float width, std::uint8_t bucket, int n,
                     float phase = 0.0f, float arcFraction = 1.0f,
                     V3 u = { 1.0f, 0.0f, 0.0f }, V3 v = { 0.0f, 0.0f, 1.0f }) {
    if (radius <= 0.025f || width < 0.007f || arcFraction <= 0.01f) return;
    fb.Ring(center, radius, width, bucket, n, phase, arcFraction, u, v);
}

inline void SafeStar(FB& fb, V3 p, float radius, std::uint8_t bucket) {
    if (radius < 0.045f) return;
    fb.Star(p, radius, bucket);
}

// Layer 1: Caster sanctuary seal & golden-azure energy convergence to staff tip.
inline void EmitCasterSummon(FB& fb, float f) {
    float a = combat_vfx::Window(f, 1.0f, 9.0f, 27.0f, 35.0f);
    if (a <= 0.01f) return;

    V3 p = kCasterPos + combat_vfx::AxisY(0.03f);
    float r = 0.54f * a;
    SafeRing(fb, p, r, 0.042f * a, 2, 24);
    SafeRing(fb, p, r * 0.68f, 0.028f * a, 1, 20);

    // Rotating sacred cross inscribed inside caster seal
    float rot = f * 0.024f;
    for (int i = 0; i < 4; ++i) {
        float ang = rot + combat_vfx::kPi * 0.5f * i;
        V3 d = combat_vfx::RadialXZ(ang);
        fb.Line(p + d * (r * 0.18f), p + d * (r * 0.96f), 0.024f * a, (i % 2 == 0) ? 1 : 3);
        fb.Cube(p + d * (r * 0.98f) + combat_vfx::AxisY(0.024f), 0.064f * a, 0);
    }

    // Spiraling holy motes rising from caster seal to staff tip
    for (int i = 0; i < 24; ++i) {
        float t = combat_vfx::Frac(f * 0.048f + i * 0.618f);
        float ang = t * 4.8f + combat_vfx::kTau * i / 24.0f;
        V3 q = Mix(kCasterPos, kStaffTipPos, t * t) +
               combat_vfx::RadialXZ(ang) * (0.48f * (1.0f - 0.85f * t) * a);
        q.y = std::max(0.05f, 0.06f + (kStaffTipPos.y - 0.06f) * t);
        std::uint8_t b = (t > 0.72f) ? 0 : ((i % 3 == 0) ? 2 : 1);
        fb.Cube(q, ((i % 4 == 0) ? 0.054f : 0.030f) * a, b);
    }

    float tipPulse = combat_vfx::Window(f, 4.0f, 24.0f, 27.5f, 32.0f);
    SafeStar(fb, kStaffTipPos, 0.36f * tipPulse, 0);
    fb.Cube(kStaffTipPos, 0.100f * a, 1);
}

// Layer 2: Ground Holy Cross magic seal, targeting glyphs, and cruciform shockwave.
inline void EmitGroundCrossSealAndWave(FB& fb, float f) {
    float sealK = combat_vfx::Window(f, 3.0f, 18.0f, 36.0f, 54.0f);
    if (sealK > 0.01f) {
        float reach = (0.35f + 0.65f * combat_vfx::EaseOut3((f - 3.0f) / 16.0f)) * 2.40f;
        V3 base = combat_vfx::AxisY(0.048f);

        // Two intersecting cross corridors outlining the 9-tile footprint
        for (int arm = 0; arm < 4; ++arm) {
            V3 dir = combat_vfx::RotateVecXZ({ 1.0f, 0.0f, 0.0f }, arm);
            V3 perp = combat_vfx::RotateVecXZ({ 0.0f, 0.0f, 1.0f }, arm);
            for (int side : { -1, 1 }) {
                // Outer pale azure-gold cross border
                fb.Line(base + dir * 0.44f + perp * (0.45f * side),
                        base + dir * reach + perp * (0.45f * side),
                        0.036f * sealK, 2);
                // Inner deep bronze shadow trim
                fb.Line(base + dir * 0.44f + perp * (0.36f * side),
                        base + dir * (reach * 0.94f) + perp * (0.36f * side),
                        0.024f * sealK, 3);
                // Cathedral corner bevel tick at tile boundary (1.5m)
                fb.Cube(base + dir * 1.50f + perp * (0.44f * side) + combat_vfx::AxisY(0.015f),
                        0.068f * sealK, 4);
            }
            // Tip cap bar + double radiant cross spine
            fb.Line(base + dir * reach - perp * 0.45f, base + dir * reach + perp * 0.45f, 0.040f * sealK, 1);
            fb.Line(base + dir * 0.14f, base + dir * (reach * 0.96f), 0.048f * sealK, 1);
            fb.Cube(base + dir * reach + combat_vfx::AxisY(0.022f), 0.105f * sealK, 0);
            fb.Cube(base + dir * 1.0f + combat_vfx::AxisY(0.016f), 0.088f * sealK, 4);
        }

        // Central dual sanctuary rings + cathedral octagram linking the cross arms
        SafeRing(fb, base + combat_vfx::AxisY(0.010f), 1.48f * (reach / 2.40f), 0.038f * sealK, 1, 48, f * 0.020f, 0.92f);
        SafeRing(fb, base, 0.96f * (reach / 2.40f), 0.028f * sealK, 3, 36, -f * 0.018f, 1.0f);
        SafeRing(fb, base + combat_vfx::AxisY(0.014f), 0.56f * (reach / 2.40f), 0.026f * sealK, 2, 24, f * 0.03f, 1.0f);

        for (int i = 0; i < 8; ++i) {
            float a0 = f * 0.012f + i * (combat_vfx::kTau / 8.0f);
            float a1 = a0 + combat_vfx::kTau * 3.0f / 8.0f;
            float rOct = 1.42f * (reach / 2.40f);
            fb.Line(base + combat_vfx::RadialXZ(a0) * rOct,
                    base + combat_vfx::RadialXZ(a1) * rOct,
                    0.024f * sealK, (i % 2 == 0) ? 1 : 2);
        }
    }

    // Pre-hit targeting cross glyphs on each of the 9 tiles
    Impacts([&](combat_vfx::TileHit h) {
        float u = f - h.frame24;
        float lockK = combat_vfx::Window(u, -18.0f, -6.0f, 0.0f, 4.0f);
        if (lockK <= 0.01f) return;
        V3 tc{ static_cast<float>(h.dx), 0.060f, static_cast<float>(h.dz) };
        float r = 0.38f * lockK;
        SafeRing(fb, tc, r, 0.028f * lockK, 1, 16);
        fb.Line(tc - V3{ r * 0.74f, 0.0f, 0.0f }, tc + V3{ r * 0.74f, 0.0f, 0.0f }, 0.022f * lockK, 2);
        fb.Line(tc - V3{ 0.0f, 0.0f, r * 0.74f }, tc + V3{ 0.0f, 0.0f, r * 0.74f }, 0.022f * lockK, 2);
    });

    // Expanding cruciform ground shockwave after center impact
    float t = f - kHitF;
    float wProg = combat_vfx::Clamp01(t / 15.0f);
    if (wProg > 0.0f && wProg < 1.0f) {
        float k = 1.0f - wProg * wProg;
        float e = combat_vfx::EaseOut3(wProg);
        float rad = 3.05f * e;
        SafeRing(fb, combat_vfx::AxisY(0.088f), rad, 0.076f * k, 1, 48, wProg * 0.6f, 0.90f);
        SafeRing(fb, combat_vfx::AxisY(0.060f), rad * 0.84f, 0.046f * k, 2, 40, -wProg * 0.4f, 0.78f);
        for (int arm = 0; arm < 4; ++arm) {
            V3 dir = combat_vfx::RotateVecXZ({ 1.0f, 0.0f, 0.0f }, arm);
            fb.Line(combat_vfx::AxisY(0.098f) + dir * (rad * 0.35f),
                    combat_vfx::AxisY(0.098f) + dir * (rad + 0.40f * k),
                    0.072f * k, 0);
        }
    }
}

// Layer 3: Celestial stained-glass rose halo + Grand Cathedral Cross & Seraphic Wings.
inline void EmitSkySanctumAndEmblem(FB& fb, float f) {
    // 3A. Overhead rotating stained-glass rose aureole tilted toward quarter view
    float haloK = combat_vfx::Window(f, 8.0f, 22.0f, 38.0f, 54.0f);
    if (haloK > 0.01f) {
        V3 top = QuarterPlane3D(0.0f, 3.86f, -0.55f);
        float R = 1.40f * haloK;
        V3 u = combat_vfx::kQuarterRight;
        V3 v = combat_vfx::Unit(combat_vfx::AxisY(0.76f) + combat_vfx::kQuarterFront * 0.65f);

        SafeRing(fb, top, R, 0.068f * haloK, 1, 44, f * 0.025f, 1.0f, u, v);
        SafeRing(fb, top, R * 0.86f, 0.048f * haloK, 3, 40, -f * 0.020f, 1.0f, u, v);
        SafeRing(fb, top, R * 0.70f, 0.040f * haloK, 2, 36, f * 0.032f, 0.94f, u, v);
        SafeRing(fb, top, R * 0.46f, 0.036f * haloK, 4, 28, -f * 0.028f, 1.0f, u, v);

        // Stained-glass cathedral rose spokes & outer crown nodes
        for (int i = 0; i < 12; ++i) {
            float ang = f * 0.018f + i * (combat_vfx::kTau / 12.0f);
            V3 d = u * std::cos(ang) + v * std::sin(ang);
            bool cardinal = (i % 3 == 0);
            std::uint8_t col = cardinal ? 1 : ((i % 2 == 0) ? 2 : 3);
            fb.Line(top + d * (R * 0.14f), top + d * (R * (cardinal ? 1.22f : 0.98f)),
                    (cardinal ? 0.058f : 0.034f) * haloK, col);
            if (cardinal) {
                fb.Cube(top + d * (R * 1.22f), 0.115f * haloK, 0);
            }
        }
        SafeStar(fb, top, 0.46f * haloK, 0);
    }

    // 3B. Grand Quarter-View Cathedral Cross Emblem & Lush Seraphic Light Wings
    float t = f - kHitF;
    if (t <= 0.0f) return;

    float k = combat_vfx::Window(t, 0.0f, 5.5f, 19.0f, 34.0f);
    if (k <= 0.01f) return;

    float rise = combat_vfx::EaseOut3(t / 10.0f);
    float spread = combat_vfx::EaseOut3((t - 1.0f) / 10.0f);
    float ascend = combat_vfx::Smoothstep(16.0f, 35.0f, t);
    // Positioned slightly higher & behind center pillar so silhouette separates cleanly from ground pillars
    V3 crossCenter = QuarterPlane3D(0.0f, 2.08f + 0.72f * rise + 0.72f * ascend, -0.58f);

    float vHalfUp = 1.08f * (0.4f + 0.6f * rise);
    float vHalfDn = 1.42f * (0.4f + 0.6f * rise);
    float hHalf = 1.10f * (0.35f + 0.65f * spread);

    // Depth-layered Cross: navy backing (-0.11f) -> bronze bevel (-0.05f) -> gold body (0) -> white core (+0.06f)
    V3 backOff = -combat_vfx::kQuarterFront * 0.11f;
    V3 trimOff = -combat_vfx::kQuarterFront * 0.05f;
    V3 coreOff = combat_vfx::kQuarterFront * 0.065f;

    fb.Line(crossCenter - combat_vfx::AxisY(vHalfDn * 1.03f) + backOff,
            crossCenter + combat_vfx::AxisY(vHalfUp * 1.03f) + backOff,
            0.22f * k, 4);
    fb.Line(crossCenter - combat_vfx::kQuarterRight * (hHalf * 1.03f) + backOff,
            crossCenter + combat_vfx::kQuarterRight * (hHalf * 1.03f) + backOff,
            0.20f * k, 4);

    fb.Line(crossCenter - combat_vfx::AxisY(vHalfDn) + trimOff,
            crossCenter + combat_vfx::AxisY(vHalfUp) + trimOff,
            0.18f * k, 3);
    fb.Line(crossCenter - combat_vfx::kQuarterRight * hHalf + trimOff,
            crossCenter + combat_vfx::kQuarterRight * hHalf + trimOff,
            0.16f * k, 3);

    fb.Line(crossCenter - combat_vfx::AxisY(vHalfDn),
            crossCenter + combat_vfx::AxisY(vHalfUp),
            0.135f * k, 1);
    fb.Line(crossCenter - combat_vfx::kQuarterRight * hHalf,
            crossCenter + combat_vfx::kQuarterRight * hHalf,
            0.120f * k, 1);

    fb.Line(crossCenter - combat_vfx::AxisY(vHalfDn * 0.88f) + coreOff,
            crossCenter + combat_vfx::AxisY(vHalfUp * 0.88f) + coreOff,
            0.062f * k, 0);
    fb.Line(crossCenter - combat_vfx::kQuarterRight * (hHalf * 0.88f) + coreOff,
            crossCenter + combat_vfx::kQuarterRight * (hHalf * 0.88f) + coreOff,
            0.058f * k, 0);

    // Flared Cross Pattee tips on all 4 endpoints
    const V3 armDirs[4] = {
        combat_vfx::AxisY(1.0f),
        combat_vfx::AxisY(-1.0f),
        combat_vfx::kQuarterRight,
        -combat_vfx::kQuarterRight
    };
    const V3 armPerps[4] = {
        combat_vfx::kQuarterRight,
        combat_vfx::kQuarterRight,
        combat_vfx::AxisY(1.0f),
        combat_vfx::AxisY(1.0f)
    };
    const float armLens[4] = { vHalfUp, vHalfDn, hHalf, hHalf };
    for (int i = 0; i < 4; ++i) {
        V3 tipPt = crossCenter + armDirs[i] * armLens[i];
        V3 p = armPerps[i];
        fb.Line(tipPt - p * (0.24f * k) + trimOff, tipPt + p * (0.24f * k) + trimOff, 0.090f * k, 3);
        fb.Line(tipPt - p * (0.18f * k) + coreOff * 0.6f, tipPt + p * (0.18f * k) + coreOff * 0.6f, 0.055f * k, 0);
        fb.Cube(tipPt + coreOff * 0.8f, 0.135f * k, 1);
    }

    // Dual aureole rings behind cross intersection
    SafeRing(fb, crossCenter + trimOff, 0.68f * spread * k, 0.058f * k,
             2, 28, f * 0.03f, 1.0f, combat_vfx::kQuarterRight, combat_vfx::AxisY(1.0f));
    SafeRing(fb, crossCenter + backOff * 0.5f, 0.48f * spread * k, 0.042f * k,
             3, 20, -f * 0.025f, 1.0f, combat_vfx::kQuarterRight, combat_vfx::AxisY(1.0f));
    SafeStar(fb, crossCenter + coreOff * 1.4f, 0.68f * k, 0);

    // Lush Twin Seraphic Light Wings (9 layered feathers per side + upper leading crest)
    for (int sign : { -1, 1 }) {
        for (int wIdx = 0; wIdx < 9; ++wIdx) {
            float v = wIdx / 8.0f;
            float featherLen = (1.82f - 1.04f * v) * spread;
            float archY = (0.78f - 1.48f * v) + 0.06f * std::sin(0.28f * t + v * 3.2f);
            V3 root = crossCenter + combat_vfx::kQuarterRight * (sign * 0.22f) +
                      combat_vfx::AxisY(0.24f - 0.18f * v) - combat_vfx::kQuarterFront * 0.12f;
            V3 prev = root;
            constexpr int kSegs = 9;
            for (int s = 1; s <= kSegs; ++s) {
                float u = static_cast<float>(s) / kSegs;
                float rx = sign * (0.22f + featherLen * std::pow(u, 0.84f));
                float ry = 0.24f - 0.18f * v + (std::sin(u * combat_vfx::kPi) * 0.40f + archY * u) * rise;
                float rz = -0.12f - 0.28f * std::sin(u * combat_vfx::kPi) + 0.16f * v * u;
                V3 cur = crossCenter + QuarterPlane3D(rx, ry, rz);
                float thick = (0.175f - 0.115f * u) * k;
                std::uint8_t b = (u < 0.20f) ? 3 : ((wIdx == 0 && u < 0.72f) ? 0 : ((u < 0.56f) ? 1 : 2));
                fb.Line(prev, cur, thick, b);
                if (wIdx % 2 == 0 && s > 2) {
                    fb.Line(prev - combat_vfx::AxisY(thick * 0.68f), cur - combat_vfx::AxisY(thick * 0.64f),
                            thick * 0.48f, 3);
                }
                prev = cur;
            }
        }
        // Luminous leading-edge crest beads along upper wing arc
        for (int j = 0; j < 14; ++j) {
            float u = j / 13.0f;
            V3 p = crossCenter + QuarterPlane3D(
                sign * (0.24f + u * 1.65f) * spread,
                0.28f + 0.46f * std::sin(combat_vfx::kPi * u) + u * 0.36f,
                -0.14f);
            fb.Cube(p, 0.088f * k, (j < 5) ? 0 : 1);
        }
    }
}

// Layer 4: 9-Tile Cascading Holy Lances, Stepped Sanctuary Pillars, and Lit Marble/Gold Bursts.
inline void EmitTileLancesPillarsAndBurst(FB& fb, float f) {
    int tileIdx = 0;
    Impacts([&](combat_vfx::TileHit h) {
        const int idx = tileIdx++;
        const float u = f - h.frame24;
        const bool isCenter = (h.dx == 0 && h.dz == 0);
        const bool isInner = (std::abs(h.dx) + std::abs(h.dz) == 1);
        const V3 tilePos{ static_cast<float>(h.dx), 0.0f, static_cast<float>(h.dz) };

        // 4A. Descending Holy Lance with luminous sky-streak trail
        float lanceK = combat_vfx::Window(u, -5.0f, -1.5f, 3.0f, 10.0f);
        if (lanceK > 0.01f) {
            float drop = combat_vfx::Clamp01((u + 4.5f) / 4.5f);
            float dropY = 3.45f * (1.0f - drop * drop);
            float lanceH = isCenter ? 1.65f : (isInner ? 1.25f : 1.05f);
            V3 tip = tilePos + combat_vfx::AxisY(std::max(0.06f, dropY));
            V3 top = tip + combat_vfx::AxisY(lanceH);
            // Blazing spearhead & shaft
            fb.Line(tip, tip + combat_vfx::AxisY(0.32f), (isCenter ? 0.11f : 0.08f) * lanceK, 0);
            fb.Line(tip + combat_vfx::AxisY(0.18f), top, (isCenter ? 0.19f : 0.14f) * lanceK, 1);
            // Trailing celestial ribbon above lance
            fb.Line(top, top + combat_vfx::AxisY(0.95f), (isCenter ? 0.085f : 0.060f) * lanceK, 2);
            // Bronze & white crossguard
            V3 guard = tip + combat_vfx::AxisY(lanceH * 0.56f);
            fb.Line(guard - combat_vfx::kQuarterRight * (0.28f * lanceK),
                    guard + combat_vfx::kQuarterRight * (0.28f * lanceK),
                    0.068f * lanceK, 3);
            fb.Cube(guard, 0.115f * lanceK, 0);
        }

        if (u < 0.0f) return;

        // 4B. Stepped Sanctuary Light Pillar (tapered spire + bronze/navy flutes + double halo)
        float pGrow = combat_vfx::EaseOut3(u / 4.5f);
        float pLife = combat_vfx::Window(u, 0.0f, 2.5f, 12.0f, 22.0f);
        if (pLife > 0.14f) {
            // Center pillar stays slightly below the floating Cross Emblem crown for clear separation
            float maxH = isCenter ? 2.95f : (isInner ? 2.28f : 1.78f);
            float pH = maxH * pGrow * (0.40f + 0.60f * pLife);
            float coreR = (isCenter ? 0.24f : (isInner ? 0.165f : 0.135f)) * pLife;

            // Segmented tapered core (wider pedestal -> glowing spire tip)
            constexpr int kPillarSegs = 5;
            for (int seg = 0; seg < kPillarSegs; ++seg) {
                float s0 = static_cast<float>(seg) / kPillarSegs;
                float s1 = static_cast<float>(seg + 1) / kPillarSegs;
                float smid = 0.5f * (s0 + s1);
                float segH = pH / kPillarSegs + 0.02f;
                float wScale = (1.12f - 0.58f * smid);
                std::uint8_t b = (seg == 0) ? 1 : 0;
                fb.Put(tilePos + combat_vfx::AxisY(smid * pH + 0.04f),
                       coreR * wScale, segH, coreR * wScale, b);
            }

            // 4 exterior structural ribs (gold & deep bronze/navy contrast flutes)
            for (int s = 0; s < 4; ++s) {
                float ang = s * (combat_vfx::kPi * 0.5f) + 0.35f + u * 0.055f;
                V3 off = combat_vfx::RadialXZ(ang) * (coreR * 0.92f);
                float ribH = pH * (0.82f - 0.08f * (s % 2));
                std::uint8_t b = (s % 2 == 0) ? 1 : ((s == 1) ? 3 : 4);
                fb.Put(tilePos + off + combat_vfx::AxisY(ribH * 0.5f + 0.04f),
                       coreR * 0.36f, ribH, coreR * 0.36f, b);
            }

            // Ascending twin halo rings around pillar
            float ringY = 0.14f + pH * (0.20f + 0.65f * combat_vfx::Clamp01(u / 18.0f));
            SafeRing(fb, tilePos + combat_vfx::AxisY(ringY), coreR * 1.90f, 0.038f * pLife, isCenter ? 1 : 2, 16);
            // Ground impact sanctuary crown ring
            SafeRing(fb, tilePos + combat_vfx::AxisY(0.072f), (isCenter ? 0.56f : 0.42f) * pGrow, 0.045f * pLife, 1, 16);
            SafeRing(fb, tilePos + combat_vfx::AxisY(0.050f), (isCenter ? 0.42f : 0.31f) * pGrow, 0.032f * pLife, 3, 12);
            SafeStar(fb, tilePos + combat_vfx::AxisY(0.24f), (isCenter ? 0.54f : 0.36f) * pLife, 0);
        }

        // 4C. Tile burst with prominent Lit marble/gold-leaf chunks (buckets 5..7) & unlit sparks (0..2)
        int burstN = isCenter ? 32 : (isInner ? 18 : 14);
        float burstR = isCenter ? 1.60f : 1.02f;
        float burstH = isCenter ? 2.45f : 1.65f;
        float burstLen = 20.0f;
        if (u <= burstLen + 5.0f) {
            for (int i = 0; i < burstN; ++i) {
                std::uint32_t j = static_cast<std::uint32_t>(7100 + idx * 331 + i * 17);
                float bu = (u - combat_vfx::Hash01(j) * 3.0f) / (burstLen * (0.55f + 0.45f * combat_vfx::Hash01(j + 1)));
                if (bu < 0.0f || bu > 1.0f) continue;
                float a = combat_vfx::Hash01(j + 2) * combat_vfx::kTau;
                float peakY = (0.20f + 0.80f * combat_vfx::Hash01(j + 4)) * burstH;
                V3 d = combat_vfx::RadialXZ(a) * ((0.25f + 0.75f * combat_vfx::Hash01(j + 3)) * burstR);
                V3 pos = tilePos + d * (1.0f - (1.0f - bu) * (1.0f - bu)) +
                         combat_vfx::AxisY(0.08f + peakY * (3.3f * bu - 3.2f * bu * bu));
                if (pos.y < 0.04f) continue;
                float sz = (0.042f + 0.078f * combat_vfx::Hash01(j + 5)) * (1.0f - bu * bu);
                // Mix Lit marble/gold shards (5,6,7) with unlit sparkles (0,1,2)
                std::uint8_t b = (i % 3 == 0) ? static_cast<std::uint8_t>(5 + ((i / 3) % 3)) : static_cast<std::uint8_t>(i % 3);
                if (i % 6 == 1) {
                    SafeStar(fb, pos, sz * 1.65f, 0);
                } else if (i % 3 == 0) {
                    V3 tilt = combat_vfx::Unit(d + combat_vfx::AxisY(0.8f));
                    fb.Put(pos, sz * 1.40f, sz * 1.75f, sz * 1.05f, b, tilt);
                } else {
                    V3 vel = combat_vfx::Unit(d * (2.0f - 2.0f * bu) + combat_vfx::AxisY(peakY * (3.3f - 6.4f * bu)));
                    fb.Line(pos, pos + vel * (sz * (1.6f + 3.2f * combat_vfx::Hash01(j + 7))), sz * 0.50f, b);
                }
            }
        }
    });

    // Cross-arm ripple connectors linking center to outer tips
    float linkK = combat_vfx::Window(f - kHitF, 0.5f, 3.0f, 10.0f, 20.0f);
    if (linkK > 0.01f) {
        float reach = 2.08f * combat_vfx::EaseOut3((f - kHitF) / 5.0f);
        for (int arm = 0; arm < 4; ++arm) {
            V3 dir = combat_vfx::RotateVecXZ({ 1.0f, 0.0f, 0.0f }, arm);
            fb.Line(combat_vfx::AxisY(0.24f), combat_vfx::AxisY(0.24f) + dir * reach, 0.078f * linkK, 0);
            fb.Line(combat_vfx::AxisY(0.18f), combat_vfx::AxisY(0.18f) + dir * reach, 0.130f * linkK, 1);
        }
    }
}

// Layer 5: Ascending Seraphic Light Feathers & Afterglow Motes (f = 29..70).
inline void EmitAscendingFeathers(FB& fb, float f) {
    float t = f - kHitF;
    if (t <= 0.0f) return;
    float globalFade = 1.0f - combat_vfx::Smoothstep(34.0f, 42.5f, t);
    if (globalFade <= 0.01f) return;

    constexpr int kFeatherCount = 128;
    for (int i = 0; i < kFeatherCount; ++i) {
        std::uint32_t s = static_cast<std::uint32_t>(9200 + i * 29);
        float delay = combat_vfx::Hash01(s) * 15.0f;
        float life = 18.0f + 14.0f * combat_vfx::Hash01(s + 1);
        float u = (t - delay) / life;
        if (u < 0.0f || u > 1.0f) continue;

        int arm = i % 5; // 0=center, 1..4=arms
        float dist = (arm == 0) ? (0.45f * combat_vfx::Hash01(s + 2)) : (0.55f + 1.65f * combat_vfx::Hash01(s + 2));
        float spread = (combat_vfx::Hash01(s + 3) - 0.5f) * 0.58f;
        V3 base{ 0.0f, 0.0f, 0.0f };
        if (arm == 0) {
            base = combat_vfx::RadialXZ(combat_vfx::Hash01(s + 4) * combat_vfx::kTau) * dist;
        } else {
            V3 dir = combat_vfx::RotateVecXZ({ 1.0f, 0.0f, 0.0f }, arm - 1);
            V3 perp = combat_vfx::RotateVecXZ({ 0.0f, 0.0f, 1.0f }, arm - 1);
            base = dir * dist + perp * spread;
        }

        float riseH = 1.3f + 2.85f * combat_vfx::Hash01(s + 5);
        float sway = 0.22f * std::sin(u * 5.0f + combat_vfx::Hash01(s + 6) * combat_vfx::kTau);
        V3 pos = base + combat_vfx::kQuarterRight * sway +
                 combat_vfx::AxisY(0.12f + riseH * combat_vfx::EaseOut3(u));
        float env = std::sin(u * combat_vfx::kPi) * globalFade;
        float sz = (0.044f + 0.050f * combat_vfx::Hash01(s + 7)) * env;
        if (sz < 0.008f) continue;

        if (i % 7 == 0) {
            SafeStar(fb, pos, sz * 2.1f, 0);
        } else {
            V3 ax = combat_vfx::Unit(combat_vfx::AxisY(1.0f) +
                                     combat_vfx::kQuarterRight * (0.6f * std::cos(u * 4.0f + i)));
            std::uint8_t b = (i % 5 == 0) ? 3 : ((i % 3 == 0) ? 2 : 1);
            fb.Put(pos, sz * 0.74f, sz * 2.5f, sz * 0.36f, b, ax);
        }
    }
}

} // namespace detail

inline void Sample(combat_vfx::FrameBuffer<combat_vfx::kDefaultMaxCubes>& fb, float frame24) {
    fb.Clear();
    if (!std::isfinite(frame24)) {
        fb.invalid = true;
        return;
    }
    if (frame24 <= 0.0f || frame24 >= kEndF) return;

    detail::EmitCasterSummon(fb, frame24);
    detail::EmitGroundCrossSealAndWave(fb, frame24);
    detail::EmitSkySanctumAndEmblem(fb, frame24);
    detail::EmitTileLancesPillarsAndBurst(fb, frame24);
    detail::EmitAscendingFeathers(fb, frame24);
}

template <class Fn>
inline bool Emit(
    combat_vfx::FrameBuffer<combat_vfx::kDefaultMaxCubes>& scratch,
    float frame24,
    combat_vfx::Vec3 origin,
    int quarterTurns,
    Fn&& fn)
{
    Sample(scratch, frame24);
    if (scratch.invalid || scratch.overflow) return false;
    const int turns = quarterTurns & 3;
    for (int i = 0; i < scratch.count; ++i) {
        combat_vfx::UnpackedBox inst = combat_vfx::UnpackBox(scratch.boxes[i], origin, turns);
        fn(inst, turns);
    }
    return true;
}

} // namespace holy_cross
