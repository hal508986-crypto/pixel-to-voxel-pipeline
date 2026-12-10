// E6-0: 時刻から評価する天候遷移の振る舞い。
#include "../src/envfx_weather.h"
#include "../src/envfx_weather_loader.h"
#include "../src/envfx_wind.h"
#include <cassert>
#include <cmath>

static bool near(double a, double b, double eps = 1e-8) { return std::abs(a-b) < eps; }

int main() {
    using namespace envfx;
    WeatherConfig config;
    const std::string json = R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0,"wind_speed":2,"wind_yaw":350},"transitions":[{"time":2,"duration":4,"target":{"rain":1,"wind_speed":6,"wind_yaw":10}}]})";
    assert(ParseWeatherJson(json, 4, 25, config));
    assert(config.environment == "outdoor" && near(config.timeline.At(4).windSpeed, 4));
    assert(near(config.timeline.WindTime(2), 1.8));
    assert(near(config.timeline.WindTime(4), 3.7));
    assert(near(config.timeline.WindTime(6), 5.8));
    assert(!ParseWeatherJson(R"({"schema_version":2})", 4, 25, config));
    assert(near(config.timeline.At(4).windSpeed, 4));
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"wind_speed":-1}})", 4, 25, config));
    assert(!LoadWeather(std::filesystem::temp_directory_path() / "envfx_missing_weather_test.scene", 4, 25, config));
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"cave","presets":{"clear":{},"rain":{"rain":1,"wind_speed":8}},"initial":"clear","transitions":[{"time":2,"duration":4,"target":"rain"}]})", 4, 25, config));
    assert(WeatherHazeIntensity(config, true, 0.8) == 0.0);
    config.environment = "indoor";
    assert(WeatherHazeIntensity(config, true, 0.8) == 0.0);
    config.environment = "outdoor";
    assert(WeatherHazeIntensity(config, false, 0.8) == 0.0);
    assert(WeatherHazeIntensity(config, true, 0.0) == 0.0);
    assert(near(WeatherHazeIntensity(config, true, 0.8), 0.8));
    assert(near(config.timeline.At(0).windSpeed, 4));
    assert(near(config.timeline.At(4).windSpeed, 6));
    const auto normal = ResolveWeatherWind(config.timeline.At(4), false, 1, false, 99);
    const auto speedOnly = ResolveWeatherWind(normal, true, 1, false, 99);
    const auto yawOnly = ResolveWeatherWind(normal, false, 1, true, 99);
    assert(near(speedOnly.windSpeed, 1) && near(speedOnly.windYaw, normal.windYaw));
    assert(near(yawOnly.windSpeed, 6) && near(yawOnly.windYaw, 99));
    assert(near(config.timeline.WindTime(2 - 1e-6), config.timeline.WindTime(2 + 1e-6), 1e-5));
    assert(near(config.timeline.WindTime(6 - 1e-6), config.timeline.WindTime(6 + 1e-6), 1e-5));
    Camera3D camera{}; camera.projection = CAMERA_ORTHOGRAPHIC; camera.fovy = 10;
    WindFrame legacy, integrated;
    legacy.Set(camera, 720, 10, 4, 25, 1);
    integrated.Set(camera, 720, 10, 4, 25, 1, true, 10 * (0.8 + 0.05 * 4));
    assert(legacy.motion == integrated.motion && legacy.travel == integrated.travel);
    WeatherTimeline abrupt(WeatherState{0, 0, 0, 2, 0});
    abrupt.Transition(2, WeatherState{0, 0, 0, 6, 0}, 4);
    abrupt.Transition(4, WeatherState{0, 0, 0, 0, 0}, 0);
    assert(near(abrupt.WindTime(4), 3.7));
    assert(near(abrupt.WindTime(5), 4.5));
    WeatherState initial{};
    initial.windSpeed = 2; initial.windYaw = 350;
    WeatherTimeline timeline(initial);
    WeatherState rain = initial;
    rain.rain = 1; rain.windSpeed = 6; rain.windYaw = 10;
    timeline.Transition(2, rain, 4);
    assert(near(timeline.At(2).rain, 0));
    assert(near(timeline.At(4).rain, 0.5));
    assert(near(timeline.At(4).windYaw, 360));
    assert(near(timeline.At(6).rain, 1));
    const auto before = timeline.At(4);
    WeatherState snow = rain; snow.rain = 0; snow.snow = 1; snow.windYaw = 340;
    timeline.Transition(4, snow, 2);
    const auto after = timeline.At(4);
    assert(near(before.rain, after.rain));
    assert(near(before.windYaw, after.windYaw));
    assert(near(timeline.At(5).rain, 0.25));
    assert(near(timeline.At(6).snow, 1));
    assert(near(timeline.At(3).rain, 0.25));
    const auto a = timeline.At(5.5), b = timeline.At(5.5);
    assert(near(a.windSpeed, b.windSpeed) && near(a.snow, b.snow));
    WeatherState off = initial;
    timeline.Transition(6, off, 0);
    assert(near(timeline.At(6).rain, 0) && near(timeline.At(6).snow, 0));
}
