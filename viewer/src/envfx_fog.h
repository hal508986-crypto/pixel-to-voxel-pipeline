#pragma once
// E6-3: 深度から復元した視線と高さ付き霧層の軽量な光学距離計算。
#include <algorithm>
#include <array>
#include <cmath>

namespace envfx {
struct FogVec3 { double x = 0, y = 0, z = 0; };
struct FogRay { FogVec3 origin, direction; };
struct FogMatrix4 { std::array<double, 16> value{}; }; // 列優先
struct FogSettings {
    double referenceVisibilityM = 42.0;
    double heightMinM = 0.0;
    double heightMaxM = 2.2;
    double baseHeightM = 0.0;
    std::array<double, 3> color{0.62, 0.70, 0.76};
};

inline bool ReconstructWorldPosition(const FogMatrix4& inverseViewProjection, double u, double v,
                                     double depth, FogVec3& out) {
    const double clip[4] = {u * 2.0 - 1.0, v * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0};
    double world[4]{};
    for (int row = 0; row < 4; ++row)
        for (int col = 0; col < 4; ++col)
            world[row] += inverseViewProjection.value[col * 4 + row] * clip[col];
    if (!std::isfinite(world[3]) || std::abs(world[3]) < 1e-10) return false;
    out = {world[0] / world[3], world[1] / world[3], world[2] / world[3]};
    return std::isfinite(out.x) && std::isfinite(out.y) && std::isfinite(out.z);
}

inline FogRay MakeFogRay(FogVec3 camera, FogVec3 world) {
    const double x = world.x - camera.x, y = world.y - camera.y, z = world.z - camera.z;
    const double length = std::sqrt(x*x + y*y + z*z);
    if (!std::isfinite(length) || length < 1e-10) return {camera, {0, 0, 0}};
    return {camera, {x / length, y / length, z / length}};
}

inline double FogLayerLength(const FogRay& ray, double baseHeight, double minOffset, double maxOffset,
                             double maxDistance) {
    const double directionLength = std::sqrt(ray.direction.x * ray.direction.x +
        ray.direction.y * ray.direction.y + ray.direction.z * ray.direction.z);
    if (!std::isfinite(ray.origin.y) || !std::isfinite(ray.direction.x) ||
        !std::isfinite(ray.direction.y) || !std::isfinite(ray.direction.z) ||
        !std::isfinite(directionLength) || directionLength < 1e-10 ||
        !std::isfinite(baseHeight) || !std::isfinite(minOffset) || !std::isfinite(maxOffset) ||
        !std::isfinite(maxDistance) || maxDistance <= 0 || maxOffset <= minOffset) return 0.0;
    const double loY = baseHeight + minOffset, hiY = baseHeight + maxOffset;
    if (std::abs(ray.direction.y) < 1e-5)
        return ray.origin.y >= loY && ray.origin.y <= hiY ? maxDistance : 0.0;
    double a = (loY - ray.origin.y) / ray.direction.y;
    double b = (hiY - ray.origin.y) / ray.direction.y;
    if (a > b) std::swap(a, b);
    const double begin = std::max(0.0, a), end = std::min(maxDistance, b);
    return std::max(0.0, end - begin);
}

inline double FogTransmittance(double density, double distanceM, double layerLengthM, const FogSettings& settings) {
    if (!std::isfinite(density) || !std::isfinite(distanceM) || !std::isfinite(layerLengthM) ||
        !std::isfinite(settings.referenceVisibilityM) || settings.referenceVisibilityM <= 0) return 1.0;
    const double amount = std::clamp(density, 0.0, 1.0);
    if (amount <= 0) return 1.0;
    const double opticalDepth = amount * (std::max(0.0, distanceM) / settings.referenceVisibilityM +
                                          std::max(0.0, layerLengthM) * 1.8 / settings.referenceVisibilityM);
    return std::exp(-std::min(20.0, opticalDepth));
}
} // namespace envfx
