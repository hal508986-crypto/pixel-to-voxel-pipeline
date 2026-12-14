// Reusable zero-dependency C++17 quantized voxel VFX core (16-byte Box16 ABI,
// stateless 5-primitive choreography, quarter-view basis, and SRPG tile-hit handoff).
// Distilled from the ARCANA Box16/handoff pattern (MIT License).
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace combat_vfx {

constexpr float kVoxPerMeter = 70.0f;
constexpr float kPi = 3.14159265358979323846f;
constexpr float kTau = 6.28318530717958647692f;
constexpr int kMaxBuckets = 8;      // 0..4 unlit, 5..7 lit
constexpr int kDefaultMaxCubes = 3000;

struct Vec3 {
    float x = 0.0f;
    float y = 0.0f;
    float z = 0.0f;
};

inline Vec3 operator+(Vec3 a, Vec3 b) { return { a.x + b.x, a.y + b.y, a.z + b.z }; }
inline Vec3 operator-(Vec3 a, Vec3 b) { return { a.x - b.x, a.y - b.y, a.z - b.z }; }
inline Vec3 operator-(Vec3 a) { return { -a.x, -a.y, -a.z }; }
inline Vec3 operator*(Vec3 a, float s) { return { a.x * s, a.y * s, a.z * s }; }
inline Vec3 operator*(float s, Vec3 a) { return a * s; }
inline float Dot(Vec3 a, Vec3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline float Norm(Vec3 a) { return std::sqrt(Dot(a, a)); }
inline Vec3 Unit(Vec3 a) {
    float n = Norm(a);
    return (n > 1e-6f) ? (a * (1.0f / n)) : Vec3{ 0.0f, 1.0f, 0.0f };
}
inline Vec3 AxisY(float y) { return { 0.0f, y, 0.0f }; }
inline Vec3 RadialXZ(float a) { return { std::cos(a), 0.0f, std::sin(a) }; }

// Quarter-view compositional plane (world-fixed, zero billboard skew/mixel).
constexpr Vec3 kQuarterRight = { 0.89442719f, 0.0f, -0.44721360f };
constexpr Vec3 kQuarterFront = { 0.44721360f, 0.0f,  0.89442719f };

inline Vec3 QuarterPlane(float rightCoord, float upCoord) {
    return kQuarterRight * rightCoord + AxisY(upCoord);
}

inline float Clamp01(float x) { return std::clamp(x, 0.0f, 1.0f); }
inline float Smoothstep(float a, float b, float x) {
    float t = Clamp01((x - a) / (b - a));
    return t * t * (3.0f - 2.0f * t);
}
// Trapezoidal envelope: rises [a..b], holds [b..c], decays [c..d].
inline float Window(float x, float a, float b, float c, float d) {
    return Smoothstep(a, b, x) * (1.0f - Smoothstep(c, d, x));
}
// Fast-out cubic ease: snappy launch with lingering tail.
inline float EaseOut3(float t) {
    float u = 1.0f - Clamp01(t);
    return 1.0f - u * u * u;
}
inline float Frac(float x) { return x - std::floor(x); }

// Stateless index-deterministic PRNG in [0, 1).
// Changing particle count in one layer never reshuffles any other layer.
inline float Hash01(uint32_t seed) {
    seed ^= seed >> 16;
    seed *= 0x7feb352du;
    seed ^= seed >> 15;
    seed *= 0x846ca68bu;
    seed ^= seed >> 16;
    return static_cast<float>(seed & 0xffffffu) / 16777216.0f;
}

// 16-byte quantized voxel box ABI (1/70 m spatial grid + +Y hemisphere axis).
struct Box16 {
    int16_t x, y, z;       // center * 70
    uint16_t sx, sy, sz;   // size   * 70 (min 1)
    int8_t ax, ay, az;     // local +Y unit axis * 127 (canonicalized to ay >= 0)
    uint8_t bucket;        // 0..4 unlit, 5..7 lit
};
static_assert(sizeof(Box16) == 16, "Box16 ABI must remain exactly 16 bytes");

struct UnpackedBox {
    Vec3 center;
    Vec3 size;
    Vec3 axis;      // unit local +Y BEFORE placement quarter-turn yaw
    uint8_t bucket;
};

struct TileHit {
    float frame24 = 0.0f;
    int dx = 0;
    int dz = 0;
};

inline void RotateTileXZ(int& dx, int& dz, int quarterTurns) {
    switch (quarterTurns & 3) {
        case 1: { int t = dx; dx = -dz; dz = t; break; }
        case 2: { dx = -dx; dz = -dz; break; }
        case 3: { int t = dx; dx = dz; dz = -t; break; }
        default: break;
    }
}

inline Vec3 RotateVecXZ(Vec3 p, int quarterTurns) {
    switch (quarterTurns & 3) {
        case 1: return { -p.z, p.y,  p.x };
        case 2: return { -p.x, p.y, -p.z };
        case 3: return {  p.z, p.y, -p.x };
        default: return p;
    }
}

// Half-open (prev24, cur24] test: prevents double-hits on rewind or variable dt.
inline bool CrossedHit(float prev24, float cur24, float hitFrame24) {
    return (prev24 < hitFrame24) && (hitFrame24 <= cur24);
}

inline UnpackedBox UnpackBox(const Box16& b, Vec3 origin = {}, int quarterTurns = 0, float vpm = kVoxPerMeter) {
    Vec3 localCenter{ b.x / vpm, b.y / vpm, b.z / vpm };
    Vec3 size{ b.sx / vpm, b.sy / vpm, b.sz / vpm };
    // Preserve unrotated local +Y axis; caller applies rotate(+Y -> axis) BEFORE quarterTurns yaw.
    Vec3 axis = Unit({ b.ax / 127.0f, b.ay / 127.0f, b.az / 127.0f });
    return { origin + RotateVecXZ(localCenter, quarterTurns), size, axis, b.bucket };
}

template <int MaxCubes = kDefaultMaxCubes>
struct FrameBuffer {
    std::array<Box16, MaxCubes> boxes{};
    int count = 0;
    bool overflow = false;
    bool invalid = false;

    void Clear() {
        count = 0;
        overflow = false;
        invalid = false;
    }

    // Primitive 1: oriented quantized box
    void Put(Vec3 p, float sx, float sy, float sz, uint8_t bucket, Vec3 axis = { 0.0f, 1.0f, 0.0f }) {
        if (!std::isfinite(p.x + p.y + p.z + sx + sy + sz + axis.x + axis.y + axis.z)) {
            invalid = true;
            return;
        }
        if (sx < 0.006f || sy < 0.006f || sz < 0.006f || bucket >= kMaxBuckets) return;
        if (count >= MaxCubes) {
            overflow = true;
            return;
        }
        auto qPos = [](float v) -> int16_t {
            return static_cast<int16_t>(std::clamp(std::lround(v * kVoxPerMeter), -32000L, 32000L));
        };
        auto qSize = [](float v) -> uint16_t {
            return static_cast<uint16_t>(std::clamp(std::lround(v * kVoxPerMeter), 1L, 65000L));
        };
        axis = Unit(axis);
        if (axis.y < 0.0f) axis = -axis; // +Y hemisphere canonicalization
        boxes[count++] = Box16{
            qPos(p.x), qPos(p.y), qPos(p.z),
            qSize(sx), qSize(sy), qSize(sz),
            static_cast<int8_t>(std::lround(axis.x * 127.0f)),
            static_cast<int8_t>(std::lround(axis.y * 127.0f)),
            static_cast<int8_t>(std::lround(axis.z * 127.0f)),
            bucket
        };
    }

    // Primitive 2: isotropic quantized cube
    void Cube(Vec3 p, float s, uint8_t bucket) { Put(p, s, s, s, bucket); }

    // Primitive 3: segment beam with 0.008 m overlap to hide seams between segments
    void Line(Vec3 a, Vec3 b, float width, uint8_t bucket) {
        Vec3 d = b - a;
        float len = Norm(d);
        if (len > 0.008f) Put((a + b) * 0.5f, width, len + 0.008f, width, bucket, d * (1.0f / len));
    }

    // Primitive 4: tilted polygonal ring
    void Ring(Vec3 center, float radius, float width, uint8_t bucket, int n,
              float phase = 0.0f, float arcFraction = 1.0f,
              Vec3 u = { 1.0f, 0.0f, 0.0f }, Vec3 v = { 0.0f, 0.0f, 1.0f }) {
        int steps = std::max(1, static_cast<int>(std::round(n * arcFraction)));
        for (int i = 0; i < steps; ++i) {
            float a0 = phase + kTau * i / static_cast<float>(n);
            float a1 = phase + kTau * (i + 1) / static_cast<float>(n);
            Line(center + (u * std::cos(a0) + v * std::sin(a0)) * radius,
                 center + (u * std::cos(a1) + v * std::sin(a1)) * radius,
                 width, bucket);
        }
    }

    // Primitive 5: 3-axis orthogonal flash cross
    void Star(Vec3 p, float radius, uint8_t bucket) {
        float w = radius * 0.14f;
        Put(p, radius * 2.0f, w, w, bucket);
        Put(p, w, radius * 2.0f, w, bucket);
        Put(p, w, w, radius * 2.0f, bucket);
    }
};

} // namespace combat_vfx
