// E8.1: 環境プリセットは既存weather v1を参照し、未対応データを安全に無効化する。
#include "../src/envfx_preset.h"
#include <cassert>
#include <cmath>
#include <fstream>

static void WriteUtf8(const std::filesystem::path& path, const std::string& text) {
    std::ofstream file(path, std::ios::binary);
    file.write(text.data(), static_cast<std::streamsize>(text.size()));
}

int main() {
    using namespace envfx;
    const auto root = std::filesystem::temp_directory_path() / "pixel_to_voxel_e8_preset_test";
    std::filesystem::remove_all(root);
    std::filesystem::create_directories(root / "presets");
    const auto scene = root / "field.scene";
    const auto weatherPath = root / "presets" / "field.weather.json";
    const std::string weather = R"({"schema_version":1,"environment":"outdoor","presets":{"clear":{"rain":0},"rain":{"rain":0.6,"fog":0.2,"wind_speed":4,"wind_yaw":25}},"initial":"rain","transitions":[{"time":2,"duration":4,"target":"clear"}]})";
    WriteUtf8(weatherPath, weather);
    WriteUtf8(scene.string() + ".weather.json",
        R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.1}})");

    const std::string preset = R"({"schema_version":1,"weather":{"schema_version":1,"file":"field.weather.json"},"envfx_asset_schema_version":1})";
    EnvironmentPreset parsed;
    assert(ParseEnvironmentPresetJson(preset, parsed));
    assert(parsed.weatherPath == std::filesystem::path("field.weather.json"));
    assert(!ParseEnvironmentPresetJson(R"({"schema_version":2,"weather":{"schema_version":1,"file":"field.weather.json"},"envfx_asset_schema_version":1})", parsed));
    assert(!ParseEnvironmentPresetJson(R"({"schema_version":1,"weather":{"schema_version":2,"file":"field.weather.json"},"envfx_asset_schema_version":1})", parsed));
    assert(!ParseEnvironmentPresetJson(R"({"schema_version":1,"weather":{"schema_version":1,"file":""},"envfx_asset_schema_version":1})", parsed));
    assert(!ParseEnvironmentPresetJson(R"({"schema_version":1,"weather":{"schema_version":1,"file":"field.weather.json"},"envfx_asset_schema_version":2})", parsed));

    WeatherConfig config;
    assert(LoadSceneWeather(scene, root / "presets" / "field.envpreset.json", true, 7, 55, config) == false);
    WriteUtf8(root / "presets" / "field.envpreset.json", preset);
    assert(LoadSceneWeather(scene, root / "presets" / "field.envpreset.json", true, 7, 55, config));
    assert(config.timeline.At(0).rain == 0.6);
    assert(config.timeline.At(0).windSpeed == 4 && config.timeline.At(0).windYaw == 25);
    assert(std::abs(config.timeline.At(4).rain - 0.3) < 1e-8);

    // scene preset sidecarも読み込み、CLIのプリセット指定が優先し、旧sidecar単独も維持する。
    WriteUtf8(scene.string() + ".envpreset.json",
        R"({"schema_version":1,"weather":{"schema_version":1,"file":"presets/field.weather.json"},"envfx_asset_schema_version":1})");
    assert(LoadSceneWeather(scene, {}, true, 7, 55, config));
    assert(config.timeline.At(0).rain == 0.6);
    WriteUtf8(scene.string() + ".envpreset.json", R"({"schema_version":1,"weather":{"schema_version":1,"file":"missing.weather.json"},"envfx_asset_schema_version":1})");
    assert(LoadSceneWeather(scene, root / "presets" / "field.envpreset.json", true, 7, 55, config));
    assert(config.timeline.At(0).rain == 0.6);
    std::filesystem::remove(scene.string() + ".envpreset.json");
    assert(LoadSceneWeather(scene, {}, true, 7, 55, config));
    assert(config.timeline.At(0).rain == 0.1);
    assert(!LoadSceneWeather(root / "unspecified.scene", {}, true, 7, 55, config));

    // 不正な選択済みpresetは旧weatherへ黙って切り替わらず、OFFは一切読み込まない。
    WriteUtf8(root / "presets" / "field.envpreset.json", R"({"schema_version":99})");
    assert(!LoadSceneWeather(scene, root / "presets" / "field.envpreset.json", true, 7, 55, config));
    assert(!LoadSceneWeather(scene, root / "presets" / "field.envpreset.json", false, 7, 55, config));
    std::filesystem::remove_all(root);
}
