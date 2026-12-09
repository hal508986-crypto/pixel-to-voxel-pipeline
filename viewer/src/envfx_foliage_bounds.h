#pragma once

#include "raymath.h"

#include <algorithm>
#include <cmath>

namespace envfx {

struct FoliageVertexEnvelope {
    Vector3 position, pivotDelta;
    float root, phaseDelta, pivotRadius;
};

inline float FoliageNormalAngle(const FoliageVertexEnvelope* vertices, float gain, float angleRate,
                                float translationRate) {
    float best = PI;
    for (int i = 0; i < 3; ++i) {
        const auto& a = vertices[i];
        const auto& b = vertices[(i + 1) % 3];
        const auto& c = vertices[(i + 2) % 3];
        const auto edgeError = [&](const FoliageVertexEnvelope& v) {
            // 風の強度・減衰・突風は個体内で共通の [0,1]。pulse の絶対値は 1 以下で、
            // 位相差に対する変化率は 0.57 以下。detail は頂点の差を増やさない。
            const float driveDelta = gain * (std::abs(a.root - v.root) +
                std::min(a.root, v.root) * 0.57f * std::abs(a.phaseDelta - v.phaseDelta));
            // 共通の回転を引いた残差。2*atan(h) の変化率とロドリゲス回転の弦長を角度で抑える。
            return driveDelta * (angleRate * v.pivotRadius + translationRate) +
                angleRate * gain * a.root * Vector3Distance(a.pivotDelta, v.pivotDelta);
        };
        const auto u = Vector3Subtract(b.position, a.position);
        const auto v = Vector3Subtract(c.position, a.position);
        const float normalLength = Vector3Length(Vector3CrossProduct(u, v));
        if (normalLength <= 1e-8f) return PI;
        const float du = edgeError(b), dv = edgeError(c);
        // 外積の差は |u|*dv + |v|*du + du*dv 以下。元の外積を中心とする球への接線角を使う。
        const float ratio = (Vector3Length(u) * dv + Vector3Length(v) * du + du * dv) / normalLength;
        if (ratio < 1.0f) {
            best = std::min(best, angleRate * gain * a.root + std::asin(ratio));
        }
    }
    return best;
}

}
