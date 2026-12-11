#include "../src/envfx_hybrid_fog.h"

#include <cassert>
#include <cmath>
#include <iostream>

int main() {
    envfx::WeatherConfig weather;
    const std::string input = R"({
      "schema_version":1,"environment":"outdoor",
      "initial":{"fog":0.2},
      "transitions":[{"time":10,"duration":5,"target":{"fog":0.8}}],
      "fog_layer":{"reference_visibility_m":40,"height_min_m":0,"height_max_m":3,"base_height_m":0,"color":[0.6,0.7,0.8]}
    })";
    assert(envfx::ParseWeatherJson(input, 0, 0, weather));

    const auto off = envfx::ResolveHybridFog(weather, false, 12.5);
    assert(!off.enabled && off.density == 0.0);
    const auto before = envfx::ResolveHybridFog(weather, true, 5.0);
    assert(before.enabled && std::abs(before.density - 0.2) < 1e-9);
    const auto transition = envfx::ResolveHybridFog(weather, true, 12.5);
    assert(transition.enabled && std::abs(transition.density - 0.5) < 1e-9);
    assert(std::abs(transition.settings.heightMaxM - 3.0) < 1e-9);
    const auto invalidTime = envfx::ResolveHybridFog(weather, true, NAN);
    assert(!invalidTime.enabled && invalidTime.density == 0.0);
    envfx::HybridFogState presetFog;
    assert(envfx::LoadHybridFogPreset("configs/envfx/presets/field_rain.envpreset.json", 2.0, presetFog));
    assert(presetFog.enabled && std::abs(presetFog.density - 0.25) < 1e-9);
    assert(!envfx::LoadHybridFogPreset("configs/envfx/presets/unknown.envpreset.json", 2.0, presetFog));
    assert(!presetFog.enabled && presetFog.density == 0.0);
    std::cout << "hybrid fog resolution passed\n";
}
