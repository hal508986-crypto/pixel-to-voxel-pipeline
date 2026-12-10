#pragma once
// E6-0: ワールドセルと時刻から試験粒子を再現する純粋な評価。
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>
#include "envfx_weather_loader.h"

namespace envfx {
constexpr std::size_t kPrecipitationLimit = 648;
struct PrecipitationParticle {
    std::uint64_t id; float x, y, z;
    float tiltX = 0, tiltZ = 0, length = 0, alpha = 1;
    bool splash = false;
    bool flake = false;
    float size = 0;
};
inline bool RainIntersectsShelter(const PrecipitationParticle& p, const std::vector<WeatherBox>& boxes);
inline bool PrecipitationActive(bool configured, bool enabled, double rain, double snow) {
    return configured && enabled && (rain > 0 || snow > 0);
}

inline std::uint32_t PrecipitationHash(std::uint32_t v) {
    v ^= v >> 16; v *= 0x7feb352dU; v ^= v >> 15; v *= 0x846ca68bU; return v ^ (v >> 16);
}
inline double PrecipitationUnit(std::uint32_t v) { return double(PrecipitationHash(v)) / 4294967296.0; }

inline std::vector<PrecipitationParticle> EvaluatePrecipitation(
    std::uint32_t seed, double time, double centerX, double centerZ, double intensity,
    double windX, double windZ, double windSpeed) {
    std::vector<PrecipitationParticle> particles;
    intensity = std::max(0.0, std::min(1.0, intensity));
    if (intensity <= 0) return particles;
    particles.reserve(kPrecipitationLimit);
    constexpr double cellSize = 4.0;
    const int cx = int(std::floor(centerX / cellSize)), cz = int(std::floor(centerZ / cellSize));
    for (int z = cz - 4; z <= cz + 4; ++z) for (int x = cx - 4; x <= cx + 4; ++x) {
        for (unsigned i = 0; i < 8; ++i) {
            const auto h = PrecipitationHash(seed ^ (std::uint32_t(x) * 0x9e3779b9U) ^
                (std::uint32_t(z) * 0x85ebca6bU) ^ (i * 0xc2b2ae35U));
            if (PrecipitationUnit(h) >= intensity) continue;
            const double phase = PrecipitationUnit(h + 1) + time * 0.2;
            const double age = phase - std::floor(phase);
            const double drift = age * windSpeed;
            const std::uint64_t id = (std::uint64_t(std::uint32_t(x) & 0x3fffffffU) << 33) |
                (std::uint64_t(std::uint32_t(z) & 0x3fffffffU) << 3) | i;
            particles.push_back({id,
                float((x + PrecipitationUnit(h + 2)) * cellSize + windX * drift),
                float(8.0 * (1.0 - age)),
                float((z + PrecipitationUnit(h + 3)) * cellSize + windZ * drift)});
        }
    }
    return particles;
}

// 同じ候補を使い、強度の境界ではアルファを連続的に変える。
inline std::vector<PrecipitationParticle> EvaluateRain(
    std::uint32_t seed, double time, double centerX, double centerZ, double intensity,
    double windX, double windZ, double windSpeed) {
    intensity = std::max(0.0, std::min(1.0, intensity));
    if (intensity <= 0) return {};
    auto candidates = EvaluatePrecipitation(seed, time * 2.0, centerX, centerZ, 1.0,
                                            windX, windZ, windSpeed * 0.5);
    std::vector<PrecipitationParticle> result;
    result.reserve(candidates.size());
    for (auto p : candidates) {
        const auto h = PrecipitationHash(seed ^ std::uint32_t(p.id) ^ std::uint32_t(p.id >> 32));
        const double threshold = PrecipitationUnit(h);
        p.alpha = float(std::max(0.0, std::min(1.0, (intensity - threshold) * 8.0)));
        if (p.alpha <= 0) continue;
        p.length = float(0.12 + 0.16 * PrecipitationUnit(h + 1));
        p.tiltX = float(windX * windSpeed * p.length * 0.10);
        p.tiltZ = float(windZ * windSpeed * p.length * 0.10);
        result.push_back(p);
    }
    return result;
}

// 雪片は雨と同じセル・ID・発生閾値を使い、遅い落下と風の漂いを時刻から評価する。
inline std::vector<PrecipitationParticle> EvaluateSnow(
    std::uint32_t seed, double time, double centerX, double centerZ, double intensity,
    double windX, double windZ, double windSpeed) {
    std::vector<PrecipitationParticle> result;
    intensity = std::max(0.0, std::min(1.0, intensity));
    if (intensity <= 0 || !std::isfinite(time)) return result;
    result.reserve(kPrecipitationLimit);
    constexpr double cellSize = 4.0;
    const int cx = int(std::floor(centerX / cellSize)), cz = int(std::floor(centerZ / cellSize));
    for (int z = cz - 4; z <= cz + 4 && result.size() < kPrecipitationLimit; ++z)
    for (int x = cx - 4; x <= cx + 4 && result.size() < kPrecipitationLimit; ++x)
    for (unsigned i = 0; i < 8 && result.size() < kPrecipitationLimit; ++i) {
        const auto h = PrecipitationHash(seed ^ (std::uint32_t(x) * 0x9e3779b9U) ^
            (std::uint32_t(z) * 0x85ebca6bU) ^ (i * 0xc2b2ae35U));
        const double threshold = PrecipitationUnit(PrecipitationHash(seed ^ h ^ 0x68bc21ebU));
        const double alpha = std::max(0.0, std::min(1.0, (intensity - threshold) * 8.0));
        if (alpha <= 0) continue;
        const double phase = PrecipitationUnit(h + 1) + time * 0.075;
        const double age = phase - std::floor(phase);
        const double swayPhase = PrecipitationUnit(h + 4) * 6.283185307179586 + time * 1.35;
        const double sway = std::sin(swayPhase) * (0.08 + 0.06 * PrecipitationUnit(h + 5));
        const double drift = age * windSpeed * 0.45;
        const std::uint64_t id = (std::uint64_t(std::uint32_t(x) & 0x3fffffffU) << 33) |
            (std::uint64_t(std::uint32_t(z) & 0x3fffffffU) << 3) | i;
        PrecipitationParticle p{id,
            float((x + PrecipitationUnit(h + 2)) * cellSize + windX * drift + sway),
            float(2.0 + 10.0 * (1.0 - age)),
            float((z + PrecipitationUnit(h + 3)) * cellSize + windZ * drift - sway * 0.55)};
        p.alpha = float(alpha * (0.68 + 0.32 * PrecipitationUnit(h + 6)));
        p.flake = true;
        p.size = float(0.10 + 0.06 * PrecipitationUnit(h + 7));
        p.length = p.size;
        result.push_back(p);
    }
    return result;
}

inline std::vector<PrecipitationParticle> EvaluateShelteredSnow(const WeatherConfig& c, bool enabled,
    std::uint32_t seed, double time, double x, double z, double intensity, double wx, double wz, double speed) {
    if (!enabled || c.environment != "outdoor") return {};
    auto result = EvaluateSnow(seed, time, x, z, intensity, wx, wz, speed);
    result.erase(std::remove_if(result.begin(), result.end(), [&](const auto& p) {
        return RainIntersectsShelter(p, c.shelters);
    }), result.end());
    return result;
}

// 混在時は入力数に比例して上限を配り、少数側を残しながら空き枠を使う。
inline std::vector<PrecipitationParticle> CombinePrecipitation(
    const std::vector<PrecipitationParticle>& rain, const std::vector<PrecipitationParticle>& snow) {
    if (snow.empty()) {
        auto result = rain;
        if (result.size() > kPrecipitationLimit) result.resize(kPrecipitationLimit);
        return result;
    }
    if (rain.empty()) {
        auto result = snow;
        if (result.size() > kPrecipitationLimit) result.resize(kPrecipitationLimit);
        return result;
    }
    const std::size_t total = rain.size() + snow.size();
    if (total <= kPrecipitationLimit) {
        std::vector<PrecipitationParticle> result;
        result.reserve(total);
        result.insert(result.end(), rain.begin(), rain.end());
        result.insert(result.end(), snow.begin(), snow.end());
        return result;
    }
    const std::size_t rainProduct = kPrecipitationLimit * rain.size();
    std::size_t rainBudget = rainProduct / total;
    std::size_t snowBudget = kPrecipitationLimit - rainBudget;
    // 最大剰余法で端数1枠を決定的に配り、整数丸めで枠を空けない。
    if (rainProduct % total > (kPrecipitationLimit * snow.size()) % total) {
        ++rainBudget;
        --snowBudget;
    }
    std::vector<PrecipitationParticle> result;
    result.reserve(kPrecipitationLimit);
    const auto appendDistributed = [&](const auto& source, std::size_t count) {
        for (std::size_t i = 0; i < count; ++i)
            result.push_back(source[(i * source.size()) / count]);
    };
    appendDistributed(rain, rainBudget);
    appendDistributed(snow, snowBudget);
    return result;
}

// 雨線全体と AABB の交差を調べ、側面を横切る線も除外する。
inline bool RainIntersectsShelter(const PrecipitationParticle& p, const std::vector<WeatherBox>& boxes) {
    const double start[] = {p.x, p.y, p.z};
    const double delta[] = {-p.tiltX, p.length, -p.tiltZ};
    for (const auto& box : boxes) {
        double lo = 0, hi = 1;
        for (int i = 0; i < 3 && lo <= hi; ++i) {
            if (std::abs(delta[i]) < 1e-12) { if (start[i] < box.min[i] || start[i] > box.max[i]) lo = 2; }
            else { double a = (box.min[i] - start[i]) / delta[i], b = (box.max[i] - start[i]) / delta[i];
                if (a > b) std::swap(a, b); lo = std::max(lo, a); hi = std::min(hi, b); }
        }
        if (lo <= hi) return true;
    }
    return false;
}
inline std::vector<PrecipitationParticle> EvaluateShelteredRain(const WeatherConfig& c, bool enabled,
    std::uint32_t seed, double time, double x, double z, double intensity, double wx, double wz, double speed) {
    if (!enabled || c.environment != "outdoor") return {};
    auto result = EvaluateRain(seed, time, x, z, intensity, wx, wz, speed);
    result.erase(std::remove_if(result.begin(), result.end(), [&](const auto& p) { return RainIntersectsShelter(p, c.shelters); }), result.end());
    return result;
}
constexpr std::size_t kGroundSplashLimit = 96;
constexpr std::size_t kWaterRippleLimit = 32;
struct WaterRipple { float x, y, z, radius, alpha; };

// 雨は水面の真上から到達するとして、上方の遮蔽物を除外する。
inline bool WaterSheltered(double x, double y, double z, double radius, const std::vector<WeatherBox>& boxes) {
    for (const auto& box : boxes)
        if (x + radius >= box.min[0] && x - radius <= box.max[0] &&
            z + radius >= box.min[2] && z - radius <= box.max[2] && box.max[1] >= y)
            return true;
    return false;
}

inline std::vector<WaterRipple> EvaluateWaterRipples(const WeatherConfig& c, bool enabled,
    std::uint32_t seed, double time, double centerX, double centerZ, double intensity) {
    std::vector<WaterRipple> result;
    if (!enabled || c.environment != "outdoor" || c.waters.empty() || !std::isfinite(time) ||
        !std::isfinite(centerX) || !std::isfinite(centerZ) || !std::isfinite(intensity) || intensity <= 0) return result;
    intensity = std::min(1.0, intensity);
    const int cx = int(std::floor(centerX / 4)), cz = int(std::floor(centerZ / 4));
    constexpr double lifetime = 0.6, period = 1.2;
    struct Candidate { WaterRipple ripple; double distance2; };
    std::vector<Candidate> candidates;
    candidates.reserve(9 * 9 * 12);
    for (int z = cz - 4; z <= cz + 4; ++z)
    for (int x = cx - 4; x <= cx + 4; ++x)
    for (unsigned i = 0; i < 12; ++i) {
        const auto h = PrecipitationHash(seed ^ std::uint32_t(x) * 0x9e3779b9U ^
            std::uint32_t(z) * 0x85ebca6bU ^ i * 0xc2b2ae35U);
        const double phase = time / period + PrecipitationUnit(h);
        const double age = (phase - std::floor(phase)) * period;
        if (age >= lifetime) continue;
        const double px = (x + PrecipitationUnit(h + 2)) * 4, pz = (z + PrecipitationUnit(h + 3)) * 4;
        for (const auto& water : c.waters) {
            if (px < water.minX || px > water.maxX || pz < water.minZ || pz > water.maxZ) continue;
            if (!WaterSheltered(px, water.y, pz, 0.30, c.shelters)) {
                const double progress = age / lifetime;
                const double dx = px - centerX, dz = pz - centerZ;
                candidates.push_back({{float(px), float(water.y), float(pz),
                    float(0.04 + 0.26 * progress), float(intensity * (1 - progress))}, dx * dx + dz * dz});
            }
            break;
        }
    }
    std::stable_sort(candidates.begin(), candidates.end(), [](const Candidate& a, const Candidate& b) {
        return a.distance2 < b.distance2;
    });
    result.reserve(std::min(candidates.size(), kWaterRippleLimit));
    for (std::size_t i = 0; i < candidates.size() && i < kWaterRippleLimit; ++i)
        result.push_back(candidates[i].ripple);
    return result;
}
inline std::vector<PrecipitationParticle> EvaluateGroundSplashes(const WeatherConfig& c, bool enabled,
    std::uint32_t seed, double time, double centerX, double centerZ, double intensity) {
    std::vector<PrecipitationParticle> result;
    if (!enabled || c.environment != "outdoor" || intensity <= 0) return result;
    // 既存降水と同じカメラ周囲 9×9 セルを走査し、各セルから少数だけ発生させる。
    const int cx = int(std::floor(centerX / 4)), cz = int(std::floor(centerZ / 4));
    constexpr double lifetime = 0.24;
    for (int z = cz - 4; z <= cz + 4 && result.size() < kGroundSplashLimit; ++z)
    for (int x = cx - 4; x <= cx + 4 && result.size() < kGroundSplashLimit; ++x)
    for (unsigned i = 0; i < 12 && result.size() < kGroundSplashLimit; ++i) {
        auto h = PrecipitationHash(seed ^ std::uint32_t(x) * 0x9e3779b9U ^ std::uint32_t(z) * 0x85ebca6bU ^ i * 0xc2b2ae35U);
        double phase = time / 1.2 + PrecipitationUnit(h); double age = (phase - std::floor(phase)) * 1.2;
        if (age >= lifetime || PrecipitationUnit(h + 4) >= intensity) continue;
        const double px = (x + PrecipitationUnit(h + 2)) * 4, pz = (z + PrecipitationUnit(h + 3)) * 4;
        for (const auto& ground : c.grounds) {
            if (px < ground.minX || px > ground.maxX || pz < ground.minZ || pz > ground.maxZ) continue;
            PrecipitationParticle p{h, float(px), float(ground.y + 0.015), float(pz)};
            p.length = 0.14f;
            if (!RainIntersectsShelter(p, c.shelters)) {
                const double progress = age / lifetime;
                const double angle = PrecipitationUnit(h + 5) * 6.283185307179586;
                const double radius = 0.10 * std::sin(progress * 1.5707963267948966);
                p.tiltX = float(std::cos(angle) * radius);
                p.tiltZ = float(std::sin(angle) * radius);
                p.length = float(0.08 * std::sin(progress * 3.141592653589793));
                p.alpha = float(1 - progress);
                p.splash = true;
                result.push_back(p);
            }
            break;
        }
    }
    return result;
}
} // namespace envfx
