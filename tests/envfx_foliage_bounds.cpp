#include "envfx_foliage_bounds.h"

#include <array>
#include <cstdlib>
#include <iostream>
#include <random>

int main() {
    std::mt19937 rng(71);
    std::uniform_real_distribution<float> uniform(0, 1);
    const auto random = [&] { return uniform(rng); };
    const auto normal = [](const auto& points) {
        return Vector3CrossProduct(Vector3Subtract(points[1], points[0]), Vector3Subtract(points[2], points[0]));
    };
    size_t retained = 0, rejected = 0;
    for (int triangle = 0; triangle < 1200; ++triangle) {
        const float angleRate = 0.03f + 0.13f * random();
        const float gain = random();
        const float translation = random() * 0.06f;
        const auto vector = [&] { return Vector3{2*random()-1, 2*random()-1, 2*random()-1}; };
        std::array<Vector3, 3> positions;
        envfx::FoliageVertexEnvelope vertices[3];
        for (int i = 0; i < 3; ++i) {
            positions[i] = vector();
            const auto pivot = Vector3Scale(vector(), 0.5f);
            const float root = triangle % 5 == 0 ? 1.0f : random();
            const float phase = triangle % 5 == 0 ? 0.0f : (random() - 0.5f) * 0.16f;
            vertices[i] = {positions[i], pivot, root, phase,
                           std::max(Vector3Length(positions[i]), Vector3Distance(positions[i], pivot))};
        }
        if (triangle % 5 == 0) {
            // 比較用の剛体ケースでは、すべての頂点が同じ pivot を使う。
            for (auto& vertex : vertices) {
                vertex.pivotDelta = {};
                vertex.pivotRadius = Vector3Length(vertex.position);
            }
        }
        const float bound = envfx::FoliageNormalAngle(vertices, gain, angleRate, translation);
        if (bound <= 15 * DEG2RAD) ++retained;
        else ++rejected;
        if (bound >= PI) continue;
        const auto before = normal(positions);
        for (int sample = 0; sample < 240; ++sample) {
            const float factor = sample % 2 ? 1.0f : random();
            const float detail = sample % 3 ? 1.0f : random();
            const float phase = random() * 2 * PI;
            const float yaw = random() * 2 * PI;
            const Vector3 direction{std::cos(yaw), 0, std::sin(yaw)};
            const Vector3 axis{direction.z, 0, -direction.x};
            std::array<Vector3, 3> moved;
            for (int i = 0; i < 3; ++i) {
                const auto& v = vertices[i];
                const auto pivot = Vector3Scale(v.pivotDelta, detail);
                const float drive = factor * gain * v.root *
                    (0.43f + 0.57f * std::sin(phase + detail*v.phaseDelta));
                const auto rotated = Vector3RotateByAxisAngle(Vector3Subtract(v.position, pivot), axis,
                    2 * std::atan(0.5f * angleRate * drive));
                moved[i] = Vector3Add(Vector3Add(pivot, rotated), Vector3Scale(direction, drive*translation));
            }
            const auto after = normal(moved);
            const float angle = std::atan2(Vector3Length(Vector3CrossProduct(before, after)),
                                           Vector3DotProduct(before, after));
            if (angle > bound + 0.00001f) {
                std::cerr << "triangle " << triangle << ": " << angle << " > " << bound << '\n';
                return EXIT_FAILURE;
            }
        }
    }
    std::cout << retained << " " << rejected << '\n';
    return EXIT_SUCCESS;
}
