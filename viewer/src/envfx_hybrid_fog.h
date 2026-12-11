#pragma once

#include "envfx_preset.h"

namespace envfx {
struct HybridFogState {
    bool enabled = false;
    double density = 0.0;
    FogSettings settings{};
};

inline HybridFogState ResolveHybridFog(const WeatherConfig& weather, bool enabled, double time) {
    HybridFogState result;
    result.settings = weather.fogLayer;
    if (!enabled || !std::isfinite(time)) return result;
    const auto state = weather.timeline.At(time);
    result.density = WeatherFogDensity(weather, true, state.fog);
    result.enabled = result.density > 0.0;
    return result;
}

inline bool LoadHybridFogPreset(const Path& presetPath, double time, HybridFogState& out) {
    out = {};
    EnvironmentPreset preset;
    if (!LoadEnvironmentPreset(presetPath, preset)) return false;
    WeatherConfig weather;
    if (!LoadWeatherFile(preset.weatherPath, 0.0, 0.0, weather)) return false;
    out = ResolveHybridFog(weather, true, time);
    return true;
}
} // namespace envfx
