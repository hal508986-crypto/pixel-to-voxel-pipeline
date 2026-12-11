#pragma once
// シーン天候の最小 v1 契約。未指定の風は従来の起動値を継承する。
#include "envfx_loader.h"
#include "envfx_weather.h"
#include "envfx_fog.h"

namespace envfx {
struct WeatherBox { double min[3], max[3]; };
struct WeatherGround { double minX, maxX, minZ, maxZ, y; };
struct WeatherFootstep { double time, x, y, z, yaw; };
struct WeatherConfig {
    std::string environment;
    WeatherTimeline timeline;
    bool groundWetnessEnabled = false;
    bool groundSnowEnabled = false;
    bool groundIceEnabled = false;
    bool groundFootprintsEnabled = false;
    std::vector<WeatherBox> shelters;
    std::vector<WeatherGround> grounds;
    std::vector<WeatherGround> waters;
    std::vector<WeatherFootstep> footsteps;
    FogSettings fogLayer;
};

// 雨の濡れを受けるのは指定された水平地表だけ。水面と屋根箱は明示的に除外する。
inline bool IsWettableGround(const WeatherConfig& config, double x, double y, double z) {
    if (!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(z)) return false;
    constexpr double heightTolerance = 0.025;
    const auto inArea = [x, z](const WeatherGround& area) {
        return x >= area.minX && x <= area.maxX && z >= area.minZ && z <= area.maxZ;
    };
    bool ground = false;
    for (const auto& area : config.grounds) {
        if (inArea(area) && std::abs(y - area.y) <= heightTolerance) { ground = true; break; }
    }
    if (!ground) return false;
    for (const auto& water : config.waters)
        if (inArea(water) && std::abs(y - water.y) <= heightTolerance) return false;
    for (const auto& shelter : config.shelters)
        if (x >= shelter.min[0] && x <= shelter.max[0] && y <= shelter.max[1] &&
            z >= shelter.min[2] && z <= shelter.max[2]) return false;
    return true;
}

// 積雪は濡れと同じ露天水平地表だけを対象にする。
inline bool IsSnowableGround(const WeatherConfig& config, double x, double y, double z) {
    return IsWettableGround(config, x, y, z);
}

// 薄氷は露天の地表に限る。watersは静水面の明示マスクだが、今回水面凍結は対象外。
inline bool IsIceableGround(const WeatherConfig& config, double x, double y, double z) {
    return IsWettableGround(config, x, y, z);
}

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
        else if (key == "temperature_c") { target = &state.temperatureC; low = -80; high = 60; }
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
    const auto* groundWetness = root.Get("ground_wetness");
    const auto* groundSnow = root.Get("ground_snow");
    const auto* groundIce = root.Get("ground_ice");
    const auto* groundFootprints = root.Get("ground_footprints");
    const auto* footsteps = root.Get("footsteps");
    const auto* fogLayer = root.Get("fog_layer");
    const auto environment = root.GetString("environment");
    if (!version || !version->IsNumber() || version->num != 1 ||
        (environment != "outdoor" && environment != "indoor" && environment != "cave") ||
        !initial || root.obj.size() != 3u + bool(transitions) + bool(presets) + bool(shelters) + bool(grounds) + bool(waters) + bool(groundWetness) + bool(groundSnow) + bool(groundIce) + bool(groundFootprints) + bool(footsteps) + bool(fogLayer) ||
        (transitions && !transitions->IsArray()) || (presets && !presets->IsObject()) ||
        (shelters && !shelters->IsArray()) || (grounds && !grounds->IsArray()) || (waters && !waters->IsArray()) ||
        (groundWetness && !groundWetness->IsBool()) || (groundSnow && !groundSnow->IsBool()) ||
        (groundIce && !groundIce->IsBool()) || (groundFootprints && !groundFootprints->IsBool()) ||
        (footsteps && !footsteps->IsArray())) return false;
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
    candidate.groundWetnessEnabled = groundWetness && groundWetness->b;
    candidate.groundSnowEnabled = groundSnow && groundSnow->b;
    candidate.groundIceEnabled = groundIce && groundIce->b;
    candidate.groundFootprintsEnabled = groundFootprints && groundFootprints->b;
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
    // 接地列は明示opt-inかつ積雪中の露天地表だけに置く。描画側の履歴状態は持たない。
    if (footsteps) {
        constexpr size_t FootstepLimit = 32;
        if (!candidate.groundFootprintsEnabled || !candidate.groundSnowEnabled ||
            footsteps->arr.empty() || footsteps->arr.size() > FootstepLimit) return false;
        double lastTime = -1.0;
        for (const auto& item : footsteps->arr) {
            const auto* time = item.Get("time"); const auto* x = item.Get("x");
            const auto* y = item.Get("y"); const auto* z = item.Get("z"); const auto* yaw = item.Get("yaw");
            if (!item.IsObject() || item.obj.size() != 5 || !time || !x || !y || !z || !yaw ||
                !time->IsNumber() || !x->IsNumber() || !y->IsNumber() || !z->IsNumber() || !yaw->IsNumber() ||
                !Finite(time->num) || !Finite(x->num) || !Finite(y->num) || !Finite(z->num) || !Finite(yaw->num) ||
                time->num < 0.0 || time->num <= lastTime || std::abs(x->num) > 1000.0 ||
                std::abs(y->num) > 100.0 || std::abs(z->num) > 1000.0 || yaw->num < -360.0 || yaw->num > 360.0 ||
                !IsSnowableGround(candidate, x->num, y->num, z->num) ||
                candidate.timeline.SnowAccumulationAt(time->num) < 0.2) return false;
            candidate.footsteps.push_back({time->num, x->num, y->num, z->num, yaw->num});
            lastTime = time->num;
        }
    } else if (groundFootprints && groundFootprints->b) {
        return false;
    }
    out = std::move(candidate);
    return true;
}

inline bool LoadWeatherFile(const Path& path, double speed, double yaw, WeatherConfig& out) {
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

inline bool LoadWeather(const Path& scene, double speed, double yaw, WeatherConfig& out) {
    Path path = scene; path += ".weather.json";
    return LoadWeatherFile(path, speed, yaw, out);
}
} // namespace envfx
