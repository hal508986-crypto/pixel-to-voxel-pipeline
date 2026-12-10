#include "../src/envfx_precipitation.h"
#include <cassert>
#include <cmath>

int main() {
    using namespace envfx;
    const auto weak = EvaluateRain(42, 2, 0, 0, 0.2, 1, 0, 2);
    const auto medium = EvaluateRain(42, 2, 0, 0, 0.5, 1, 0, 2);
    const auto strong = EvaluateRain(42, 2, 0, 0, 1, 1, 0, 2);
    assert(!weak.empty() && weak.size() < medium.size() && medium.size() < strong.size());
    assert(strong.size() <= kPrecipitationLimit);
    assert(EvaluateRain(42, 2, 0, 0, 0, 1, 0, 2).empty());
    const auto again = EvaluateRain(42, 2, 0, 0, 0.5, 1, 0, 2);
    for (size_t i = 0; i < medium.size(); ++i) {
        assert(medium[i].id == again[i].id && medium[i].x == again[i].x && medium[i].alpha == again[i].alpha);
        bool found = false;
        for (const auto& p : strong) if (p.id == medium[i].id) {
            found = true;
            assert(p.x == medium[i].x && p.y == medium[i].y && p.z == medium[i].z);
            assert(p.alpha >= medium[i].alpha);
        }
        assert(found);
    }
    const auto nearby = EvaluateRain(42, 2, 0, 0, 0.501, 1, 0, 2);
    for (const auto& p : medium) for (const auto& q : nearby) if (p.id == q.id)
        assert(std::abs(p.alpha - q.alpha) <= 0.0081f);
    const auto vertical = EvaluateRain(42, 2, 0, 0, 1, 1, 0, 0);
    const auto opposite = EvaluateRain(42, 2, 0, 0, 1, -1, 0, 2);
    assert(vertical[0].tiltX == 0 && strong[0].tiltX > 0 && opposite[0].tiltX < 0);
    assert(strong[0].length > 0 && strong[0].alpha > 0 && strong[0].alpha <= 1);

    // 雨は雪と同じ強度でも速く落ち、雪片の大きさ・漂いは個体ごとに変わる。
    const auto snow = EvaluateSnow(42, 2, 0, 0, 0.5, 1, 0, 2);
    const auto snowStill = EvaluateSnow(42, 2, 0, 0, 0.5, 0, 0, 0);
    assert(!snow.empty() && snow.size() <= kPrecipitationLimit);
    assert(EvaluateSnow(42, 2, 0, 0, 0, 1, 0, 2).empty());
    assert(snow[0].y > 0 && snow[0].y < 8 && snow[0].flake && snow[0].size > 0);
    assert(snow[0].y > medium[0].y);
    bool drifted = false, varied = false;
    for (const auto& p : snow) for (const auto& q : snowStill) if (p.id == q.id) {
        drifted |= p.x != q.x;
        varied |= p.size != snow[0].size;
    }
    assert(drifted && varied);
    const auto snowAgain = EvaluateSnow(42, 2, 0, 0, 0.5, 1, 0, 2);
    assert(snow.size() == snowAgain.size());
    for (size_t i = 0; i < snow.size(); ++i)
        assert(snow[i].id == snowAgain[i].id && snow[i].x == snowAgain[i].x && snow[i].y == snowAgain[i].y);
    const auto snowMoved = EvaluateSnow(42, 2, 0.1, 0.1, 0.5, 1, 0, 2);
    for (const auto& p : snow) for (const auto& q : snowMoved) if (p.id == q.id)
        assert(p.x == q.x && p.y == q.y && p.z == q.z);
    const auto snowEdge = EvaluateSnow(42, 2, 0, 0, 0.501, 1, 0, 2);
    for (const auto& p : snow) for (const auto& q : snowEdge) if (p.id == q.id)
        assert(std::abs(p.alpha - q.alpha) <= 0.0081f);
    const auto mixed = CombinePrecipitation(strong, snow);
    assert(mixed.size() <= kPrecipitationLimit);
    assert(CombinePrecipitation(strong, {}).size() == strong.size());
    assert(CombinePrecipitation({}, {}).empty());
    const auto denseSnow = EvaluateSnow(42, 2, 0, 0, 1, 1, 0, 2);
    const auto mixedFull = CombinePrecipitation(strong, denseSnow);
    const auto flakeCount = std::count_if(mixedFull.begin(), mixedFull.end(), [](const auto& p) { return p.flake; });
    assert(mixedFull.size() == kPrecipitationLimit && flakeCount == kPrecipitationLimit / 2);
    float snowMinZ = 10000, snowMaxZ = -10000;
    for (const auto& p : mixedFull) if (p.flake) {
        snowMinZ = std::min(snowMinZ, p.z);
        snowMaxZ = std::max(snowMaxZ, p.z);
    }
    assert(snowMaxZ - snowMinZ > 24.0f);
    const auto rainOnly = CombinePrecipitation(strong, {});
    assert(rainOnly.size() == strong.size() && rainOnly.front().id == strong.front().id && !rainOnly.front().flake);
}
