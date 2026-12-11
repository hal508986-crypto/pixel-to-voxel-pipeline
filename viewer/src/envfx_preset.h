#pragma once
// E8.1: 共通presetは既存のweather v1とEnvFX asset v1を参照するだけにする。
#include "envfx_weather_loader.h"

namespace envfx {
struct EnvironmentPreset {
    Path weatherPath;
};

inline bool ParseEnvironmentPresetJson(const std::string& text, EnvironmentPreset& out) {
    JsonVal root;
    if (!JsonParser(text.data(), text.size()).Parse(root) || !root.IsObject() || root.obj.size() != 3)
        return false;
    const auto* version = root.Get("schema_version");
    const auto* weather = root.Get("weather");
    const auto* assetVersion = root.Get("envfx_asset_schema_version");
    if (!version || !version->IsNumber() || version->num != 1 ||
        !assetVersion || !assetVersion->IsNumber() || assetVersion->num != 1 ||
        !weather || !weather->IsObject() || weather->obj.size() != 2)
        return false;
    const auto* weatherVersion = weather->Get("schema_version");
    const auto* file = weather->Get("file");
    if (!weatherVersion || !weatherVersion->IsNumber() || weatherVersion->num != 1 ||
        !file || !file->IsString() || file->str.empty())
        return false;
    EnvironmentPreset candidate;
    candidate.weatherPath = Path(file->str);
    out = std::move(candidate);
    return true;
}

inline bool LoadEnvironmentPreset(const Path& path, EnvironmentPreset& out) {
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    const auto size = file.tellg();
    if (!file || size <= 0 || size > 16 * 1024 || !file.seekg(0)) return false;
    std::string text(static_cast<size_t>(size), '\0');
    if (!file.read(text.data(), size)) return false;
    EnvironmentPreset candidate;
    if (!ParseEnvironmentPresetJson(text, candidate)) return false;
    if (candidate.weatherPath.is_relative()) candidate.weatherPath = path.parent_path() / candidate.weatherPath;
    out = std::move(candidate);
    return true;
}

// 明示CLI preset > scene preset sidecar > 旧weather sidecar。選択済みpresetの破損時は静的fallback。
inline bool LoadSceneWeather(const Path& scene, const Path& cliPreset, bool enabled,
                             double speed, double yaw, WeatherConfig& out) {
    if (!enabled) return false;
    Path presetPath = cliPreset;
    if (presetPath.empty()) {
        presetPath = scene;
        presetPath += ".envpreset.json";
        std::error_code ec;
        if (!std::filesystem::exists(presetPath, ec)) {
            if (ec) return false;
            return LoadWeather(scene, speed, yaw, out);
        }
    }
    EnvironmentPreset preset;
    if (!LoadEnvironmentPreset(presetPath, preset)) {
        std::cerr << "[ENVFX WARNING] " << presetPath.string() << ": invalid environment preset; using static fallback\n";
        return false;
    }
    if (!LoadWeatherFile(preset.weatherPath, speed, yaw, out)) {
        std::cerr << "[ENVFX WARNING] " << preset.weatherPath.string() << ": preset weather unavailable; using static fallback\n";
        return false;
    }
    return true;
}
} // namespace envfx
