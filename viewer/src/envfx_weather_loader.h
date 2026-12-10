#pragma once
// シーン天候の最小 v1 契約。未指定の風は従来の起動値を継承する。
#include "envfx_loader.h"
#include "envfx_weather.h"
#include "envfx_fog.h"

namespace envfx {
struct WeatherBox { double min[3], max[3]; };
struct WeatherGround { double minX, maxX, minZ, maxZ, y; };
struct WeatherConfig {
    std::string environment;
    WeatherTimeline timeline;
    std::vector<WeatherBox> shelters;
    std::vector<WeatherGround> grounds;
    std::vector<WeatherGround> waters;
    FogSettings fogLayer;
};

// 雪の遠景Hazeは屋外で降雪が有効なときだけ返す。Haze自体の有効化は描画側の設定に従う。
inline double WeatherHazeIntensity(const WeatherConfig& config, bool enabled, double snow) {
    if (!enabled || config.environment != "outdoor" || !std::isfinite(snow)) return 0.0;
    return std::max(0.0, std::min(1.0, snow));
}

inline double WeatherFogDensity(const WeatherConfig& config, bool enabled, double fog) {
    if (!enabled || !std::isfinite(fog)) return 0.0;
    return std::clamp(fog, 0.0, 1.0);
}

inline bool ReadWeatherState(const JsonVal& json, WeatherState& state) {
    if (!json.IsObject()) return false;
    for (const auto& [key, value] : json.obj) {
        if (!value.IsNumber() || !Finite(value.num)) return false;
        double* target = nullptr;
        double low = 0, high = 1;
        if (key == "rain") target = &state.rain;
        else if (key == "snow") target = &state.snow;
        else if (key == "fog") target = &state.fog;
        else if (key == "wind_speed") { target = &state.windSpeed; high = 8; }
        else if (key == "wind_yaw") { target = &state.windYaw; low = -360; high = 360; }
        else return false;
        if (value.num < low || value.num > high) return false;
        *target = value.num;
    }
    return true;
}

inline bool ParseWeatherJson(const std::string& text, double speed, double yaw, WeatherConfig& out) {
    JsonVal root;
    if (!JsonParser(text.data(), text.size()).Parse(root) || !root.IsObject()) return false;
    const auto* version = root.Get("schema_version");
    const auto* initial = root.Get("initial");
    const auto* transitions = root.Get("transitions");
    const auto* presets = root.Get("presets");
    const auto* shelters = root.Get("shelters");
    const auto* grounds = root.Get("grounds");
    const auto* waters = root.Get("waters");
    const auto* fogLayer = root.Get("fog_layer");
    const auto environment = root.GetString("environment");
    if (!version || !version->IsNumber() || version->num != 1 ||
        (environment != "outdoor" && environment != "indoor" && environment != "cave") ||
        !initial || root.obj.size() != 3u + bool(transitions) + bool(presets) + bool(shelters) + bool(grounds) + bool(waters) + bool(fogLayer) ||
        (transitions && !transitions->IsArray()) || (presets && !presets->IsObject()) ||
        (shelters && !shelters->IsArray()) || (grounds && !grounds->IsArray()) || (waters && !waters->IsArray())) return false;
    const auto readPreset = [&](const JsonVal& value, WeatherState& state) {
        if (value.IsString()) {
            if (!presets) return false;
            const auto it = presets->obj.find(value.str);
            return it != presets->obj.end() && ReadWeatherState(it->second, state);
        }
        return ReadWeatherState(value, state);
    };
    if (presets) for (const auto& [name, value] : presets->obj) {
        WeatherState check{};
        if (name.empty() || !ReadWeatherState(value, check)) return false;
    }
    WeatherState state{};
    state.windSpeed = speed; state.windYaw = yaw;
    if (!readPreset(*initial, state)) return false;
    WeatherConfig candidate{environment, WeatherTimeline(state)};
    if (fogLayer) {
        const auto* visibility = fogLayer->Get("reference_visibility_m");
        const auto* minHeight = fogLayer->Get("height_min_m");
        const auto* maxHeight = fogLayer->Get("height_max_m");
        const auto* baseHeight = fogLayer->Get("base_height_m");
        const auto* color = fogLayer->Get("color");
        if (!fogLayer->IsObject() || fogLayer->obj.size() != 5 || !visibility || !minHeight || !maxHeight || !baseHeight || !color ||
            !visibility->IsNumber() || !minHeight->IsNumber() || !maxHeight->IsNumber() || !baseHeight->IsNumber() ||
            !Finite(visibility->num) || !Finite(minHeight->num) || !Finite(maxHeight->num) || !Finite(baseHeight->num) ||
            visibility->num <= 0 || minHeight->num < -100 || maxHeight->num <= minHeight->num || maxHeight->num > 100 ||
            std::abs(baseHeight->num) > 100 || !color->IsArray() || color->arr.size() != 3) return false;
        candidate.fogLayer.referenceVisibilityM = visibility->num;
        candidate.fogLayer.heightMinM = minHeight->num;
        candidate.fogLayer.heightMaxM = maxHeight->num;
        candidate.fogLayer.baseHeightM = baseHeight->num;
        for (int i = 0; i < 3; ++i) {
            if (!color->arr[i].IsNumber() || !Finite(color->arr[i].num) || color->arr[i].num < 0 || color->arr[i].num > 1) return false;
            candidate.fogLayer.color[i] = color->arr[i].num;
        }
    }
    if (shelters) for (const auto& item : shelters->arr) {
        const auto* lo = item.Get("min"); const auto* hi = item.Get("max");
        if (!item.IsObject() || item.obj.size() != 2 || !lo || !hi || !lo->IsArray() || !hi->IsArray() || lo->arr.size() != 3 || hi->arr.size() != 3) return false;
        WeatherBox box{};
        for (int i = 0; i < 3; ++i) {
            if (!lo->arr[i].IsNumber() || !hi->arr[i].IsNumber() || !Finite(lo->arr[i].num) || !Finite(hi->arr[i].num) || lo->arr[i].num >= hi->arr[i].num) return false;
            box.min[i] = lo->arr[i].num; box.max[i] = hi->arr[i].num;
        }
        candidate.shelters.push_back(box);
    }
    const auto readSurfaces = [](const JsonVal* surfaces, std::vector<WeatherGround>& output) {
    if (surfaces) for (const auto& item : surfaces->arr) {
        if (!item.IsObject() || item.obj.size() != 5) return false;
        WeatherGround g{}; double* values[] = {&g.minX, &g.maxX, &g.minZ, &g.maxZ, &g.y};
        const char* keys[] = {"min_x", "max_x", "min_z", "max_z", "y"};
        for (int i = 0; i < 5; ++i) { const auto* v = item.Get(keys[i]); if (!v || !v->IsNumber() || !Finite(v->num)) return false; *values[i] = v->num; }
        if (g.minX >= g.maxX || g.minZ >= g.maxZ) return false;
        output.push_back(g);
    }
    return true;
    };
    if (!readSurfaces(grounds, candidate.grounds) || !readSurfaces(waters, candidate.waters)) return false;
    double previous = -1;
    if (transitions) for (const auto& entry : transitions->arr) {
        const auto* time = entry.Get("time");
        const auto* duration = entry.Get("duration");
        const auto* target = entry.Get("target");
        if (!entry.IsObject() || entry.obj.size() != 3 || !time || !time->IsNumber() || !Finite(time->num) ||
            time->num < 0 || time->num <= previous || !duration || !duration->IsNumber() ||
            !Finite(duration->num) || duration->num < 0 || !target) return false;
        state = candidate.timeline.At(time->num);
        if (!readPreset(*target, state)) return false;
        candidate.timeline.Transition(time->num, state, duration->num);
        previous = time->num;
    }
    out = std::move(candidate);
    return true;
}

inline bool LoadWeather(const Path& scene, double speed, double yaw, WeatherConfig& out) {
    Path path = scene; path += ".weather.json";
    std::error_code ec;
    if (!std::filesystem::exists(path, ec) && !ec) return false;
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    const auto size = file.tellg();
    if (file && size > 0 && size <= 256 * 1024 && file.seekg(0)) {
        std::string text(static_cast<size_t>(size), '\0');
        if (file.read(text.data(), size) && ParseWeatherJson(text, speed, yaw, out)) return true;
    }
    std::cerr << "[ENVFX WARNING] " << path.string() << ": invalid weather; using existing wind\n";
    return false;
}
} // namespace envfx
