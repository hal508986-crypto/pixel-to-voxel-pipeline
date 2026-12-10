#include "../src/envfx_precipitation.h"
#include <cassert>
#include <cmath>

int main() {
    using namespace envfx;
    assert(!PrecipitationActive(false, true, 1, 0));
    assert(!PrecipitationActive(true, false, 1, 0));
    assert(!PrecipitationActive(true, true, 0, 0));
    assert(PrecipitationActive(true, true, 0, 0.5));
    const auto a = EvaluatePrecipitation(42, 3.25, 0, 0, 1.0, 0, 0, 0);
    const auto b = EvaluatePrecipitation(42, 3.25, 0, 0, 1.0, 0, 0, 0);
    assert(!a.empty() && a.size() <= kPrecipitationLimit && a.size() == b.size());
    for (size_t i = 0; i < a.size(); ++i) {
        assert(a[i].id == b[i].id && a[i].x == b[i].x && a[i].y == b[i].y && a[i].z == b[i].z);
    }
    assert(EvaluatePrecipitation(42, 3.25, 0, 0, 0, 0, 0, 0).empty());
    const auto moved = EvaluatePrecipitation(42, 3.25, 0.1, 0.1, 1.0, 0, 0, 0);
    assert(a.size() == moved.size());
    for (size_t i = 0; i < a.size(); ++i) assert(a[i].id == moved[i].id);
    const auto crossed = EvaluatePrecipitation(42, 3.25, 4.1, 0, 1.0, 0, 0, 0);
    size_t shared = 0;
    for (const auto& p : a) for (const auto& q : crossed) if (p.id == q.id) {
        assert(p.x == q.x && p.y == q.y && p.z == q.z);
        ++shared;
    }
    assert(shared == 8 * 9 * 8);
    assert(EvaluatePrecipitation(42, 3.25, 0, 0, 2, 0, 0, 0).size() == kPrecipitationLimit);
    const auto half = EvaluatePrecipitation(42, 3.25, 0, 0, 0.5, 0, 0, 0);
    assert(!half.empty() && half.size() < a.size());
    const auto windy = EvaluatePrecipitation(42, 3.25, 0, 0, 1.0, 1, 0, 2);
    assert(windy.size() == a.size() && windy[0].x != a[0].x);

    // 混在時は片側が少数でも、他方を一律324粒まで切り詰めない。
    std::vector<PrecipitationParticle> denseRain(kPrecipitationLimit);
    std::vector<PrecipitationParticle> sparseSnow(1);
    sparseSnow.front().flake = true;
    const auto mostlyRain = CombinePrecipitation(denseRain, sparseSnow);
    assert(mostlyRain.size() == kPrecipitationLimit);
    assert(std::count_if(mostlyRain.begin(), mostlyRain.end(), [](const auto& p) { return p.flake; }) == 1);
    assert(std::count_if(mostlyRain.begin(), mostlyRain.end(), [](const auto& p) { return !p.flake; }) == kPrecipitationLimit - 1);
    const auto rainOnly = EvaluateRain(91, 2.0, 0, 0, 1.0, 0.4, 0.2, 3.0);
    const auto unchangedRain = CombinePrecipitation(rainOnly, {});
    assert(rainOnly.size() == kPrecipitationLimit && unchangedRain.size() == rainOnly.size());
    for (size_t i = 0; i < rainOnly.size(); ++i) {
        assert(rainOnly[i].id == unchangedRain[i].id);
        assert(rainOnly[i].x == unchangedRain[i].x && rainOnly[i].y == unchangedRain[i].y && rainOnly[i].z == unchangedRain[i].z);
        assert(rainOnly[i].alpha == unchangedRain[i].alpha && rainOnly[i].length == unchangedRain[i].length);
    }
    std::vector<PrecipitationParticle> sparseRain(3);
    std::vector<PrecipitationParticle> denseSnow(kPrecipitationLimit);
    for (auto& p : denseSnow) p.flake = true;
    const auto mostlySnow = CombinePrecipitation(sparseRain, denseSnow);
    assert(mostlySnow.size() == kPrecipitationLimit);
    assert(std::count_if(mostlySnow.begin(), mostlySnow.end(), [](const auto& p) { return !p.flake; }) == 3);
    assert(std::count_if(mostlySnow.begin(), mostlySnow.end(), [](const auto& p) { return p.flake; }) == kPrecipitationLimit - 3);
}
