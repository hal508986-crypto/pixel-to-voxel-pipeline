// ARCANA Four-Realm Grand Spell Voxel VFX (Phoenix, Glacier, Thunder, Eclipse).
// Verbatim MIT-licensed choreography & handoff contract:
//   MIT License, Copyright (c) 2026 ARCANA contributors.
// Adapted for MSVC/GCC C++17 warning cleanliness with embedded 8-color palette metadata
// (buckets 0..4 unlit, 5..7 lit) and zero external file/heap dependencies.
#pragma once

#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>

namespace arcana {

constexpr float pi = 3.14159265f;
constexpr float tau = pi * 2.0f;
constexpr float vpm = 70.0f;
constexpr int maxBoxes = 3000;
constexpr int maxCubes = maxBoxes;
constexpr float castF = 27.0f;
constexpr float hitF = 28.25f;
constexpr float endF = 72.0f;

enum Spell { Phoenix = 0, Glacier = 1, Thunder = 2, Eclipse = 3 };

struct V {
    float x = 0.0f, y = 0.0f, z = 0.0f;
    V operator+(V v) const { return { x + v.x, y + v.y, z + v.z }; }
    V operator-(V v) const { return { x - v.x, y - v.y, z - v.z }; }
    V operator*(float s) const { return { x * s, y * s, z * s }; }
};

inline float norm(V v) { return std::sqrt(v.x * v.x + v.y * v.y + v.z * v.z); }
inline V unit(V a) { return a * (1.0f / std::max(0.0001f, norm(a))); }
inline V mix(V a, V b, float t) { return a + (b - a) * t; }
inline float clamp01(float x) { return std::clamp(x, 0.0f, 1.0f); }
inline float smooth(float a, float b, float x) { float t = clamp01((x - a) / (b - a)); return t * t * (3.0f - 2.0f * t); }
inline float out(float t) { t = 1.0f - clamp01(t); return 1.0f - t * t * t; }
inline float window(float x, float a, float b, float c, float d) { return smooth(a, b, x) * (1.0f - smooth(c, d, x)); }
inline float frac(float t) { return t - std::floor(t); }
inline V radial(float a) { return { std::cos(a), 0.0f, std::sin(a) }; }
inline V Y(float h) { return { 0.0f, h, 0.0f }; }

// Character / main seals face the default quarter view, not a camera-locked billboard.
constexpr V right{ 0.89442719f, 0.0f, -0.44721359f };
constexpr V front{ 0.44721359f, 0.0f,  0.89442719f };
inline V plane(float x, float y, float d = 0.0f) { return right * x + Y(y) + front * d; }

inline float rnd(std::uint32_t i) {
    i ^= i >> 16;
    i *= 0x7feb352du;
    i ^= i >> 15;
    i *= 0x846ca68bu;
    i ^= i >> 16;
    return (i >> 8) * (1.0f / 16777216.0f);
}

constexpr V caster{ -2.0f, 0.0f, 3.0f };
constexpr V tip{ -1.64f, 1.56f, 2.84f };

struct Box {
    std::int16_t x, y, z;
    std::uint16_t sx, sy, sz;
    std::int8_t ax, ay, az;
    std::uint8_t bucket; // 0..4 unlit, 5..7 lit
};
static_assert(sizeof(Box) == 16, "Box ABI must be 16 bytes");

struct Hit {
    float frame24;
    int dx, dz; // tile offsets from the aim point
};

struct Instance {
    V center;
    V size;
    V axis; // local +Y BEFORE placement quarterTurns yaw
    std::uint8_t bucket;
};

struct Rgb8 {
    std::uint8_t r, g, b;
};

struct SpellMeta {
    Spell spell;
    const char* id;
    const char* displayName;
    const char* aoeLabel;
    Rgb8 palette[8]; // 0..4 unlit, 5..7 lit
    Rgb8 lightColor;
};

constexpr std::array<SpellMeta, 4> kSpellCatalog = {{
    {
        Phoenix, "phoenix", "Phoenix", "Manhattan-2 (13 tiles)",
        {
            { 0xff, 0xfb, 0xee }, { 0xff, 0xb8, 0x42 }, { 0xef, 0x5c, 0x26 },
            { 0x80, 0x22, 0x18 }, { 0x3b, 0x0d, 0x0d },
            { 0x73, 0x56, 0x4b }, { 0x52, 0x3a, 0x32 }, { 0x33, 0x22, 0x1e }
        },
        { 0xff, 0x86, 0x35 }
    },
    {
        Glacier, "glacier", "Glacier", "Line-7 (+2f wave)",
        {
            { 0xf6, 0xff, 0xff }, { 0x99, 0xf0, 0xff }, { 0x3b, 0xa8, 0xe8 },
            { 0x1c, 0x52, 0x9e }, { 0x0d, 0x20, 0x4f },
            { 0x79, 0x8e, 0xa8 }, { 0x51, 0x61, 0x7a }, { 0x33, 0x3e, 0x52 }
        },
        { 0x74, 0xd8, 0xff }
    },
    {
        Thunder, "thunder", "Thunder", "3-Point (+4f chain)",
        {
            { 0xff, 0xff, 0xf2 }, { 0xff, 0xe0, 0x57 }, { 0xb5, 0x87, 0xff },
            { 0x5d, 0x38, 0xad }, { 0x24, 0x16, 0x4f },
            { 0x6d, 0x62, 0x80 }, { 0x4c, 0x43, 0x5c }, { 0x30, 0x2a, 0x3c }
        },
        { 0xe0, 0xb8, 0xff }
    },
    {
        Eclipse, "eclipse", "Eclipse", "3x3 Collapse (9 tiles)",
        {
            { 0xfe, 0xe6, 0xff }, { 0xe5, 0x62, 0xe8 }, { 0x7b, 0x3d, 0xc9 },
            { 0x31, 0x15, 0x57 }, { 0x09, 0x04, 0x12 },
            { 0x63, 0x50, 0x75 }, { 0x44, 0x36, 0x54 }, { 0x29, 0x1f, 0x36 }
        },
        { 0xc9, 0x63, 0xff }
    }
}};

inline const SpellMeta& GetSpellMeta(Spell s) {
    return kSpellCatalog[static_cast<size_t>(s) & 3u];
}

template <class Fn>
inline void impacts(Spell s, Fn onHit) {
    if (s == Phoenix) {
        for (int x = -2; x <= 2; x++)
            for (int z = -2; z <= 2; z++)
                if (std::abs(x) + std::abs(z) <= 2) onHit(Hit{ hitF, x, z });
    }
    if (s == Glacier) {
        for (int i = 0; i < 7; i++) onHit(Hit{ hitF + 2.0f * i, i - 3, 0 });
    }
    if (s == Thunder) {
        onHit(Hit{ hitF, -2, 0 });
        onHit(Hit{ hitF + 4.0f, 1, -2 });
        onHit(Hit{ hitF + 8.0f, 1, 1 });
    }
    if (s == Eclipse) {
        for (int x = -1; x <= 1; x++)
            for (int z = -1; z <= 1; z++)
                onHit(Hit{ hitF, x, z });
    }
}

struct Frame {
    std::array<Box, maxBoxes> boxes{};
    int count = 0;
    bool overflow = false;
    bool invalid = false;

    void put(V p, float w, float h, float d, int b, V axis = { 0.0f, 1.0f, 0.0f }) {
        if (!std::isfinite(p.x + p.y + p.z + w + h + d + axis.x + axis.y + axis.z) || b < 0 || b > 7) {
            invalid = true;
            return;
        }
        if (w < 0.006f || d < 0.006f || h < 0.006f || p.y < -0.35f) return;
        if (count >= maxBoxes) { overflow = true; return; }
        auto q = [](float x) { return static_cast<std::int16_t>(std::lround(x * vpm)); };
        auto size = [](float x) { return static_cast<std::uint16_t>(std::max(1L, std::lround(x * vpm))); };
        auto a = [](float x) { return static_cast<std::int8_t>(std::lround(x * 127.0f)); };
        if (axis.y < 0.0f) axis = axis * (-1.0f);
        boxes[count++] = { q(p.x), q(p.y), q(p.z), size(w), size(h), size(d), a(axis.x), a(axis.y), a(axis.z), static_cast<std::uint8_t>(b) };
    }

    void cube(V p, float s, int c) { put(p, s, s, s, c); }

    void line(V a, V b, float w, int c, float overlap = 0.008f) {
        const V l = b - a;
        const float len = norm(l);
        if (len < 0.004f) return;
        put((a + b) * 0.5f, w, len + overlap, w, c, l * (1.0f / len));
    }

    void ring(V p, float r, float w, int c, int n = 48, float angle = 0.0f, float fill = 1.0f,
              V u = { 1.0f, 0.0f, 0.0f }, V v = { 0.0f, 0.0f, 1.0f }) {
        if (w < 0.006f || r < 0.02f) return;
        auto at = [&](float a) { return p + u * (r * std::cos(a)) + v * (r * std::sin(a)); };
        for (int i = 0; i < n; i++) {
            float a = angle + tau * i / n;
            line(at(a), at(a + tau * fill / n), w, c, fill > 0.995f ? 0.012f : 0.0f);
        }
    }

    void star(V pos, float s, int c = 0) {
        if (s <= 0.02f) return;
        line(pos - Y(s), pos + Y(s), 0.042f * s + 0.018f, c);
        line(pos - right * (s * 0.61f), pos + right * (s * 0.61f), 0.03f * s + 0.012f, c);
        cube(pos, 0.23f * s, c);
    }

    void summon(float f) {
        float a = window(f, 1, 10, 27, 35);
        if (!a) return;
        V p = caster + Y(0.02857f);
        float r = (36.0f / 70.0f) * a;
        ring(p, r, 0.044f * a, 2, 32);
        ring(p, r * 0.62f, 0.026f * a, 1, 24);
        for (int i = 0; i < 8; i++) {
            float t = tau * i / 8.0f + f * 0.021f;
            auto v = p + radial(t) * (r * 0.97f);
            line(v, p + radial(t + pi * 0.5f) * (r * 0.97f), 0.021f * a, 1 + (i % 2));
            cube(v + Y(0.026f), 0.071f * a, 0);
        }
        for (int i = 0; i < 24; i++) {
            float t = frac(f * 0.049f + i * 0.618f), t2 = t * t;
            V q = mix(caster, tip, t2) + radial(t * 4.5f + tau * i / 24.0f) * (0.50f * (1.0f - 0.84f * t) * a);
            q.y = 0.06f + (tip.y - 0.06f) * t;
            cube(q, (i % 4 == 0 ? 0.057f : 0.029f) * a, t > 0.72f ? 0 : (i % 3 == 0 ? 2 : 1));
        }
        star(tip, 0.36f * window(f, 4, 25, 27, 32));
        cube(tip, 0.105f * a, 1);
    }

    void burst(V p, float t, int n, float radius, float height, int seed, float len = 18.0f) {
        if (t <= 0.0f || t > len + 6.0f) return;
        for (int i = 0; i < n; i++) {
            int j = seed + 11 * i;
            float u = (t - rnd(static_cast<std::uint32_t>(j)) * 4.0f) / (len * (0.55f + 0.45f * rnd(static_cast<std::uint32_t>(j + 1))));
            if (u < 0.0f || u > 1.0f) continue;
            float a = rnd(static_cast<std::uint32_t>(j + 2)) * tau;
            float h = (0.15f + 0.85f * rnd(static_cast<std::uint32_t>(j + 4))) * height;
            V d = radial(a) * ((0.25f + 0.75f * rnd(static_cast<std::uint32_t>(j + 3))) * radius);
            V v = p + d * (1.0f - (1.0f - u) * (1.0f - u)) + Y(h * (3.4f * u - 3.3f * u * u));
            float s = (0.03f + 0.072f * rnd(static_cast<std::uint32_t>(j + 5))) * (1.0f - u * u);
            int b = (i % 6 == 0) ? (5 + i % 3) : (i % 3);
            if (i % 5 == 1) star(v, s * 2.0f);
            else if (i % 3 == 2) cube(v, s * 1.28f, b);
            else line(v, v + unit(d * (2.0f - 2.0f * u) + Y(h * (3.4f - 6.6f * u))) * (s * (1.5f + 5.0f * rnd(static_cast<std::uint32_t>(j + 7)))), s * 0.54f, b);
        }
    }

    void seal(float f, float r, int sides) {
        float k = window(f, 5, 20, 32, 53);
        if (k < 0.01f) return;
        r *= 0.2f + 0.8f * out((f - 5.0f) / 16.0f);
        V p = Y(0.057f);
        ring(p, r, 0.034f * k, 2, 64, f * 0.04f, 0.84f);
        ring(p, r * 0.95f, 0.019f * k, 1, 64);
        for (int i = 0; i < sides; i++) {
            float a = tau * i / sides + f * 0.015f;
            V u = radial(a), v = radial(a + pi * 0.5f);
            line(p + u * (r * 0.9f), p + radial(a + tau * 2.0f / sides) * (r * 0.9f), 0.027f * k, 2);
            for (int m : { -1, 1 }) {
                V mid = p + u * r + v * (0.084f * m);
                line(mid, p + u * (r + 0.20f), 0.035f * k, 1);
                line(mid, p + u * (r - 0.16f), 0.035f * k, 1);
            }
            cube(p + u * r, 0.082f * k, 0);
            for (int j = 1; j < 6; j++) {
                V e = radial(a + tau * j / (sides * 6));
                line(p + e * (r + 0.05f), p + e * (r + (j == 3 ? 0.19f : 0.112f)), 0.024f * k, j == 3 ? 1 : 2);
            }
        }
    }

    void wave(V p, float t, float r, int i = 0) {
        float a = clamp01(t / 14.0f);
        if (a <= 0.0f || a >= 1.0f) return;
        float k = 1.0f - a * a;
        ring(p + Y(0.086f), r * out(a), 0.08f * k, 1, 48, a, 0.95f);
        ring(p + Y(0.052f), r * out(a) * 0.88f, 0.047f * k, 2, 40, a * 0.5f, 0.72f);
        for (int j = 0; j < 20; j++) {
            V d = radial(tau * (j / 20.0f + 0.014f * rnd(static_cast<std::uint32_t>(j + i))));
            line(p + d * (r * out(a)) + Y(0.075f),
                 p + d * (r * out(a) + 0.32f * k * rnd(static_cast<std::uint32_t>(i + j))) + Y(0.072f),
                 0.043f * k, j % 3 == 0 ? 0 : 2);
        }
    }

    void phoenix(float f);
    void glacier(float f);
    void thunder(float f);
    void eclipse(float f);

    void sample(Spell s, float frame24) {
        count = 0;
        overflow = false;
        invalid = false;
        if (!std::isfinite(frame24)) { invalid = true; return; }
        if (frame24 < 0.0f || frame24 >= endF) return;
        summon(frame24);
        switch (s) {
            case Phoenix: phoenix(frame24); break;
            case Glacier: glacier(frame24); break;
            case Thunder: thunder(frame24); break;
            case Eclipse: eclipse(frame24); break;
        }
    }
};

// 01. Rebirth: burning egg splits into twin feather fans above a geyser.
inline void Frame::phoenix(float f) {
    float t = f - hitF;
    seal(f, 2.12f, 8);
    wave({}, t, 3.0f);
    burst(Y(0.12f), t, 138, 3.52f, 3.78f, 3416, 29.0f);
    float egg = window(f, 9, 25, 28, 32);
    if (egg > 0.0f) {
        for (int i = 0; i < 5; i++)
            for (int j = 0; j < 19; j++) {
                float u = j / 19.0f, a = u * 3.5f + tau * i / 5.0f + f * 0.155f;
                V p = radial(a) * (0.33f + 1.28f * (1.0f - u) * (1.0f - u)) * egg + Y(0.12f + 1.17f * egg * u);
                cube(p, (0.042f + 0.067f * u) * egg, (j + i) % 4 == 0 ? 0 : (i % 3 + 1));
            }
        cube(Y(1.25f * egg), 0.44f * egg, 1);
        star(Y(1.25f * egg), 0.64f * egg, 0);
    }
    if (t <= 0.0f) return;
    float k = window(t, 0, 7, 21, 36);
    float rise = out(t / 11.0f), spread = out((t - 1.0f) / 10.0f), lift = smooth(19, 38, t);
    V root = Y(0.42f + 2.32f * rise + lift * 1.90f);
    if (k > 0.0f) {
        for (int n = -2; n <= 2; n++)
            for (int i = 0; i < 29; i++) {
                float u = i / 28.0f, w = (0.135f + (2 - std::abs(n)) * 0.036f) * (1.0f - 0.84f * u) * k;
                float bend = 0.86f * std::sin(3.8f * u - 0.074f * t) * u;
                V p = mix(root, Y(0.19f + lift * 3.8f), u) + plane(bend + n * 0.32f * std::sin(u * pi * 0.98f), 0.0f, 0.24f * std::sin(6.0f * u + n * 0.83f));
                put(p, w, 0.153f * k, w, std::abs(n) == 2 ? 3 : (n == 0 ? 0 : 2));
            }
        for (int sign : { -1, 1 }) {
            for (int feather = 0; feather < 11; feather++) {
                float v = feather / 10.0f, length = (3.67f - 2.30f * v) * spread;
                float bend = 1.87f - 3.6f * v + 0.16f * std::sin(0.34f * t + v * 4.0f);
                V prev = root;
                for (int j = 0; j <= 24; j++) {
                    float u = j / 24.0f;
                    float x = (0.09f + length * std::pow(u, 0.84f));
                    float y = (std::sin(u * pi) * (0.78f - 0.2f * v) + bend * (u * u * 0.74f + 0.26f * u)) * rise;
                    V p = root + plane(sign * x, y + (0.22f - 0.5f * v) * u, -0.60f * std::sin(pi * u) + 0.43f * v * u);
                    float w = (0.235f - 0.172f * u + 0.055f * std::sin(pi * u)) * k;
                    int b = (u < 0.19f || (feather == 0 && u < 0.73f)) ? 0 : (u < 0.4f || feather % 4 == 0 ? 1 : u < 0.79f ? 2 : 3);
                    if (j) {
                        line(prev, p, w, b, 0.034f);
                        if (feather % 2 == 0 && j > 7) line(prev + Y(-w * 0.86f), p + Y(-w * 0.80f), w * 0.55f, 3, 0.01f);
                    }
                    prev = p;
                }
            }
            for (int j = 0; j < 31; j++) {
                float u = j / 30.0f;
                V p = root + plane(sign * (0.12f + u * 2.56f) * spread, 0.86f * std::sin(pi * u) + u * 0.92f, -0.04f);
                cube(p, 0.114f * k, 1);
            }
        }
        for (int i = 0; i <= 12; i++) {
            float u = i / 12.0f;
            put(root + plane(-0.32f * u * u, u * 0.91f, 0.06f + 0.12f * u), 0.31f * k, 0.16f * k, 0.32f * k, i < 5 ? 0 : 1);
        }
        V head = root + plane(-0.34f, 0.96f, 0.19f);
        put(head, 0.4f * k, 0.32f * k, 0.36f * k, 1);
        cube(head + plane(-0.09f, 0.074f, 0.195f), 0.102f * k, 4);
        for (int i = 0; i < 5; i++) cube(head + plane(-0.19f - 0.06f * i, -0.01f - 0.021f * i, 0.12f), (0.16f - i * 0.023f) * k, 2);
        for (int i = 0; i < 3; i++) line(head + Y(0.12f), head + plane(0.12f + i * 0.19f, 0.58f - i * 0.095f, 0.02f), 0.062f * k, 2);
    }
    for (int j = 0; j < 150; j++) {
        float u = (t - rnd(static_cast<std::uint32_t>(j + 122)) * 14.0f) / (15.0f + 13.0f * rnd(static_cast<std::uint32_t>(j + 482)));
        if (u < 0.0f || u > 1.0f) continue;
        float a = j * 2.40f + u * 3.0f, s = (1.0f - u) * (0.06f + 0.15f * rnd(static_cast<std::uint32_t>(j + 2398)));
        V p = radial(a) * ((1.84f - u * 1.2f) * (0.5f + 0.7f * rnd(static_cast<std::uint32_t>(j * 7 + 64)))) + Y(0.08f + u * (1.0f + 3.0f * rnd(static_cast<std::uint32_t>(j * 11 + 8))));
        put(p, s, 2.73f * s, s, j % 5 == 0 ? 5 : 1 + j % 3, unit(Y(1.0f) + radial(a + pi * 0.5f) * 0.5f));
    }
    burst(root, t - 19.0f, 82, 3.01f, 1.11f, 117, 18.0f);
}

// 02. Hoarfrost: seven independently timed hits with layered crystals and snow crest.
inline void Frame::glacier(float f) {
    float t = f - hitF;
    const float a = window(f, 4, 18, 32, 48);
    for (int j = 0; j < 2; j++)
        for (int k = 0; k < 25; k++) {
            float x = (k - 12) * 0.275f;
            V p = { x, 0.056f, (j ? -0.39f : 0.39f) };
            line(p, p + V{ 0.194f, 0.0f, 0.0f }, 0.043f * a, k % 3 ? 2 : 1);
        }
    for (int j = 0; j < 7; j++) {
        float u = t - 2.0f * j, x = j - 3.0f;
        V p = { x, 0.0f, 0.0f };
        float prep = window(u, -17, -4, 1, 6);
        if (prep > 0.0f) {
            ring(p + Y(0.064f), 0.37f * prep, 0.032f * prep, 1, 12);
            star(p + Y(0.25f), 0.15f * prep);
        }
        float g = out(u / 5.0f), k = window(u, 0, 3, 13, 22);
        if (u < 0.0f) continue;
        burst(p, u, 25, 1.47f, 1.6f, 300 + j * 237, 22.0f);
        if (k > 0.0f) {
            for (int n = -1; n <= 1; n++) {
                int seed = 1081 + 88 * j + 17 * n;
                float h = (1.96f + (1.0f - std::abs(x) / 3.0f) * 1.34f + rnd(static_cast<std::uint32_t>(seed)) * 0.46f) * g * (n ? (0.5f + 0.2f * rnd(static_cast<std::uint32_t>(seed + 2))) : 1.0f);
                float w = (n ? 0.264f : 0.422f) * k, dd = n * 0.22f;
                V bottom = p + V{ 0.16f * n, 0.012f, dd } + Y(1.7f * smooth(13, 23, u));
                V axis = unit(V{ 0.13f * x - 0.12f + rnd(static_cast<std::uint32_t>(seed + 2)) * 0.25f + 0.24f * n, 1.0f, n * 0.38f });
                constexpr int seg = 17;
                for (int z = 0; z < seg; z++) {
                    float v = (z + 0.5f) / seg;
                    float w1 = w * (0.72f + 0.33f * smooth(0.0f, 0.22f, v)) * (1.0f - 0.96f * smooth(0.65f, 1.0f, v));
                    V q = bottom + axis * (v * h);
                    put(q, w1, h / seg + 0.029f, w1, z < 2 ? 4 : z < 7 ? 3 : z < 14 ? 2 : 1, axis);
                    V r = unit(V{ 1.0f, -axis.x / axis.y, 0.0f });
                    put(q + r * (w1 * 0.29f) + front * (w1 * 0.23f), w1 * 0.41f, h / seg + 0.018f, w1 * 0.63f, z < 6 ? 2 : 1, axis);
                    if (z > 4 && n == 0) put(q - r * (w1 * 0.23f) + front * (w1 * 0.49f), w1 * 0.15f, h / seg + 0.014f, w1 * 0.13f, z > 12 ? 0 : 1, axis);
                }
                star(bottom + axis * h, 0.22f * k, 0);
            }
            for (int n = 0; n < 14; n++) {
                V d = radial(n * 2.4f + j * 3.0f);
                float v = 0.7f * rnd(static_cast<std::uint32_t>(j * 313 + n + 922));
                V loc = p + d * v + Y(0.08f + 0.28f * rnd(static_cast<std::uint32_t>(j + n + 12)));
                float size = (0.059f + 0.13f * rnd(static_cast<std::uint32_t>(j * 117 + n + 8))) * k;
                put(loc, size, size * 2.0f, size, n % 4 == 0 ? 6 : 2, unit(d + Y(0.45f)));
            }
        }
    }
    float e = window(f, 12, 26, 39, 54);
    if (e > 0.0f) {
        V center = plane(0.0f, 2.71f, -1.18f);
        float r = 1.78f * e;
        ring(center, r, 0.036f * e, 2, 48, -f * 0.022f, 0.68f, right, Y(1.0f));
        for (int i = 0; i < 6; i++) {
            float ang = i * pi / 3.0f + 0.009f * f;
            V d = plane(std::cos(ang), std::sin(ang)), v = plane(-std::sin(ang), std::cos(ang));
            line(center, center + d * r, 0.068f * e, 1);
            for (int j : { -1, 1 })
                for (float s : { 0.39f, 0.67f }) {
                    V base = center + d * (r * s);
                    line(base, base + (d + v * static_cast<float>(j)) * (0.20f * r), 0.048f * e, 1);
                }
            cube(center + d * r, 0.13f * e, 0);
        }
        star(center, 0.66f * e);
    }
    for (int i = 0; i < 112; i++) {
        float u = (f - 9.0f - 23.0f * rnd(static_cast<std::uint32_t>(i + 43))) / 34.0f;
        if (u < 0.0f || u > 1.0f) continue;
        V p = V{ 7.74f * rnd(static_cast<std::uint32_t>(i + 4738)) - 3.87f, 4.56f * (1.0f - u), 3.2f * rnd(static_cast<std::uint32_t>(i + 414)) - 1.6f } + radial(t * 0.057f + i) * 0.38f;
        float s = 0.085f * std::sin(u * pi);
        if (i % 8 == 0) star(p, 0.17f * std::sin(u * pi));
        else cube(p, s, i % 4 == 0 ? 1 : 0);
    }
}

// 03. The triune chime: grounded lattice, three suspended aureoles, staggered sky bolts.
inline void Frame::thunder(float f) {
    float t = f - hitF;
    V target[] = { { -2.0f, 0.0f, 0.0f }, { 1.0f, 0.0f, -2.0f }, { 1.0f, 0.0f, 1.0f } };
    for (int j = 0; j < 3; j++) {
        V p = target[j];
        float u = t - 4.0f * j;
        float k = window(u, -21, -5, 9, 20);
        V top = p + Y(3.98f + 0.23f * std::sin(j * 4.0f + 0.09f * f));
        if (k > 0.0f) {
            auto q = radial(j * 2.27f);
            V r = unit(right + Y(q.x * 0.31f));
            V up = unit(front * 0.6f + Y(0.8f));
            V n = top;
            float R = k * 0.78f;
            ring(n, R, 0.073f * k, 2, 36, 0.0f, 1.0f, r, up);
            ring(n, R * 0.91f, 0.038f * k, 1, 32, 0.0f, 1.0f, r, up);
            for (int i = 0; i < 8; i++) {
                float a = tau * i / 8.0f + f * 0.04f;
                V d = r * std::cos(a) + up * std::sin(a);
                line(n + d * (R * 1.03f), n + d * (R * 1.26f), 0.09f * k, 1);
                V a1 = n + d * (R * 0.86f);
                V a2 = n + (r * std::cos(a + pi * 0.5f) + up * std::sin(a + pi * 0.5f)) * (R * 0.86f);
                line(a1, a2, 0.034f * k, 2);
            }
            cube(n, 0.21f * k, 0);
            ring(p + Y(0.04f), k * 0.57f, 0.042f * k, 2, 16);
            if (j < 2) line(p + Y(0.065f), target[j + 1] + Y(0.065f), 0.03f * k, 2);
            else line(p + Y(0.065f), target[0] + Y(0.065f), 0.03f * k, 2);
        }
        float power = window(u, -2.0f, 0.2f, 6.0f, 15.0f);
        if (power > 0.0f) {
            int seed = 313 * j + 791;
            V last = top;
            for (int h = 1; h <= 14; h++) {
                float v = h / 14.0f;
                V node = mix(top, p + Y(0.07f), v) + plane((rnd(static_cast<std::uint32_t>(h * 13 + seed)) - 0.5f) * 0.73f, 0.0f, (rnd(static_cast<std::uint32_t>(h * 17 + seed)) - 0.5f) * 0.56f) * std::sin(v * pi);
                if (v > out((u + 2.0f) / 2.0f)) break;
                line(last, node, 0.173f * power, 2, 0.065f);
                line(last + front * 0.074f, node + front * 0.074f, 0.105f * power, 1, 0.052f);
                line(last + front * 0.128f, node + front * 0.128f, 0.064f * power, 0, 0.025f);
                if (h % 3 == 1) {
                    V a = node;
                    float side = h % 2 ? 1.0f : -1.0f;
                    for (int l = 0; l < 6; l++) {
                        V b = a + plane(side * (l % 2 ? 0.31f : -0.082f), -0.09f - rnd(static_cast<std::uint32_t>(seed + h * 7 + l)) * 0.256f, rnd(static_cast<std::uint32_t>(seed + l)) * 0.1f);
                        if (b.y < 0.05f) break;
                        line(a, b, (0.058f - 0.007f * l) * power, l < 3 ? 0 : 1, 0.014f);
                        a = b;
                    }
                }
                if (h % 4 == 0) star(node + front * 0.16f, 0.22f * power);
                last = node;
            }
            for (int s = 0; s < 2; s++) {
                V prev = top;
                for (int i = 1; i <= 29; i++) {
                    float z = i / 29.0f;
                    V x = mix(top, p, z) + radial(z * 8.0f + pi * s - 0.4f * u) * (0.59f * std::sin(z * pi));
                    line(prev, x, 0.027f * power, 3, 0.009f);
                    prev = x;
                }
            }
            star(p + Y(0.27f), 0.88f * power, 0);
        }
        wave(p, u, 1.47f, 850 * j);
        burst(p, u, 42, 1.45f, 1.96f, j * 469, 21.0f);
        if (u >= 0.0f) {
            for (int i = 0; i < 11; i++) {
                V h = p + radial(i * 2.4f) * (rnd(static_cast<std::uint32_t>(944 + i)) * 0.73f + 0.39f) + Y(0.09f);
                float d = window(u, 0, 2, 9, 20) * (0.31f + 0.54f * rnd(static_cast<std::uint32_t>(776 + i)));
                line(h, h + Y(d), 0.039f * d, i % 2 ? 1 : 3);
            }
        }
    }
}

// 04. Celestial collapse: thick oblique orbital trails, accretion, dark stepped orb, collapse line.
inline void Frame::eclipse(float f) {
    float t = f - hitF;
    seal(f, 1.74f, 10);
    float form = window(f, 4, 29, 43, 52), rev = out((f - 5.0f) / 28.0f);
    V center = Y(1.32f + rev * 0.97f);
    float r = form * (1.1f + 0.043f * std::sin(f * 0.31f));
    if (r > 0.01f) {
        for (int iy = -9; iy <= 9; iy++)
            for (int ix = -9; ix <= 9; ix++) {
                float y = iy / 9.4f, x = ix / 9.4f, d = 1.0f - (x * x + y * y);
                if (d <= 0.0f) continue;
                put(center + V{ x * r, y * r, 0.0f }, 0.108f * r, 0.109f * r, 2.0f * r * std::sqrt(d), 4);
            }
        V up = unit(Y(0.89f) - front * 0.46f);
        ring(center, r * 1.09f, 0.086f * form, 1, 68, 0.0f, 1.0f, right, up);
        ring(center, r * 1.18f, 0.033f * form, 2, 64, -0.045f * f, 0.69f, right, up);
        for (int j = 0; j < 7; j++) {
            float d = 0.078f * f + j * 2.399f, tilt = 0.37f + 0.048f * (j - 3);
            V a = plane(std::cos(tilt), std::sin(tilt)), b = unit(front + Y(0.09f + 0.065f * j));
            float size = (1.58f + 0.253f * j) * form;
            V prev{};
            constexpr int n = 70;
            for (int i = 0; i <= n; i++) {
                float h = static_cast<float>(i) / n, ang = d + tau * h;
                V p = center + (a * std::cos(ang) + b * std::sin(ang)) * (size * (1.0f - 0.34f * h));
                float w = std::pow(1.0f - h, 0.55f) * (0.144f - 0.013f * j) * form;
                if (i > 0) line(prev, p, w, j < 2 ? 0 : (j < 5 ? 1 : 2));
                if (i == 0 && j < 5) star(p, 0.29f * form, 1);
                prev = p;
            }
        }
        for (int j = 0; j < 114; j++) {
            float u = frac(f * 0.029f + rnd(static_cast<std::uint32_t>(j * 107)));
            float a = tau * rnd(static_cast<std::uint32_t>(j * 11)) + u * 3.0f;
            V p = center + radial(a) * ((4.25f - 3.4f * u) * form) + Y((rnd(static_cast<std::uint32_t>(j + 1324)) - 0.5f) * 4.0f * form * (1.0f - u * 0.68f));
            float s = (0.03f + 0.21f * rnd(static_cast<std::uint32_t>(j + 336))) * std::sin(pi * u) * form;
            if (j % 3 != 0) {
                put(p, s * 0.98f, s * 1.25f, s, 5 + j % 3, unit(radial(a) + Y(0.72f)));
                line(p + Y(s * 0.59f), p + Y(s * 0.59f) + radial(a) * s, 0.17f * s, 2);
            } else {
                star(p, s * 1.42f, 1);
            }
        }
    }
    burst(center, t, 122, 4.15f, 2.26f, 1814, 21.0f);
    float lineK = window(t, 14, 21, 22, 28);
    if (lineK > 0.0f) {
        V p = center + front * 0.235f;
        line(p - right * (4.18f * lineK), p + right * (4.18f * lineK), 0.124f * lineK, 1);
        line(p - right * (3.65f * lineK) + front * 0.092f, p + right * (3.65f * lineK) + front * 0.092f, 0.06f * lineK, 0);
        star(p, 1.68f * lineK, 0);
    }
    wave({}, t - 18.0f, 3.99f);
    burst(center, t - 19.0f, 104, 3.54f, 1.08f, 874, 20.0f);
}

// Handoff helpers (rotation-order invariant & half-open (prev, cur] tile hits).
inline V turnVec(V p, int quarterTurns) {
    switch (quarterTurns & 3) {
        case 1: return { -p.z, p.y,  p.x };
        case 2: return { -p.x, p.y, -p.z };
        case 3: return {  p.z, p.y, -p.x };
        default: return p;
    }
}

template <class Fn>
inline void crossed(Spell s, float previous24, float current24, int quarterTurns, Fn&& fn) {
    if (current24 <= previous24) return;
    impacts(s, [&](Hit h) {
        if (h.frame24 <= previous24 || h.frame24 > current24) return;
        V p = turnVec({ static_cast<float>(h.dx), 0.0f, static_cast<float>(h.dz) }, quarterTurns);
        fn(Hit{ h.frame24, static_cast<int>(std::lround(p.x)), static_cast<int>(std::lround(p.z)) });
    });
}

// Emits unpacked instances in world space.
// INVARIANT: Renderer MUST apply rotate(+Y -> inst.axis) FIRST, then rotateY(quarterTurns * 90deg).
template <class Fn>
inline bool emit(Frame& scratch, Spell s, float frame24, V origin, int quarterTurns, Fn&& fn) {
    scratch.sample(s, frame24);
    if (scratch.invalid || scratch.overflow) return false;
    int turns = quarterTurns & 3;
    for (int i = 0; i < scratch.count; ++i) {
        const Box& b = scratch.boxes[i];
        V c = origin + turnVec({ b.x / vpm, b.y / vpm, b.z / vpm }, turns);
        V sz = { b.sx / vpm, b.sy / vpm, b.sz / vpm };
        V axis = unit({ b.ax / 127.0f, b.ay / 127.0f, b.az / 127.0f });
        fn(Instance{ c, sz, axis, b.bucket }, turns);
    }
    return true;
}

} // namespace arcana
