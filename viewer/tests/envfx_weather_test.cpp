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

    // E7: 濡れは天候時刻から再現でき、降雨後は雨量0でもゆっくり乾く。
    WeatherState clear{};
    WeatherTimeline wetTimeline(clear);
    WeatherState raining = clear;
    raining.rain = 1.0;
    wetTimeline.Transition(0.0, raining, 2.0);
    const double wetAtRainEnd = wetTimeline.WetnessAt(2.0, 1.5, 8.0);
    assert(near(wetTimeline.WetnessAt(0.0, 1.5, 8.0), 0.0));
    assert(wetAtRainEnd > 0.45 && wetAtRainEnd < 0.5);
    wetTimeline.Transition(2.0, clear, 0.0);
    const double wetAfterDrying = wetTimeline.WetnessAt(10.0, 1.5, 8.0);
    assert(wetAfterDrying > 0.15 && wetAfterDrying < wetAtRainEnd);
    assert(near(wetAfterDrying, wetTimeline.WetnessAt(10.0, 1.5, 8.0)));
    assert(near(wetTimeline.WetnessAt(-1.0, 1.5, 8.0), 0.0));

    // E7 雪: 時刻だけから蓄積・残留・融解が再現される。
    WeatherTimeline snowTimeline(clear);
    WeatherState snowing = clear;
    snowing.snow = 1.0;
    snowTimeline.Transition(0.0, snowing, 0.0);
    const double snowAtStart = snowTimeline.SnowAccumulationAt(0.0, 12.0, 45.0);
    const double snowDuring = snowTimeline.SnowAccumulationAt(12.0, 12.0, 45.0);
    snowTimeline.Transition(12.0, clear, 0.0);
    const double snowAfterStop = snowTimeline.SnowAccumulationAt(20.0, 12.0, 45.0);
    const double snowMuchLater = snowTimeline.SnowAccumulationAt(90.0, 12.0, 45.0);
    assert(near(snowAtStart, 0.0));
    assert(snowDuring > 0.55 && snowDuring < 0.7);
    assert(snowAfterStop > 0.4 && snowAfterStop < snowDuring);
    assert(snowMuchLater > 0.0 && snowMuchLater < snowAfterStop);
    assert(near(snowAfterStop, snowTimeline.SnowAccumulationAt(20.0, 12.0, 45.0)));
    assert(near(snowTimeline.SnowAccumulationAt(-1.0, 12.0, 45.0), 0.0));
    WeatherTimeline mixedTimeline(clear);
    WeatherState mixed = clear; mixed.snow = 0.8; mixed.rain = 0.4;
    mixedTimeline.Transition(0.0, mixed, 10.0);
    assert(mixedTimeline.SnowAccumulationAt(5.0) > 0.0);

    // E7-2: 冷気で湿った地表に薄氷が広がり、暖気に戻ると時刻評価で解ける。
    WeatherTimeline iceTimeline(clear);
    WeatherState wetCold = clear; wetCold.rain = 0.8; wetCold.temperatureC = -8.0;
    iceTimeline.Transition(0.0, wetCold, 0.0);
    assert(near(iceTimeline.GroundFreezeAt(0.0), 0.0));
    const double iceGrowing = iceTimeline.GroundFreezeAt(18.0);
    assert(iceGrowing > 0.45 && iceGrowing < 0.65);
    WeatherState wetWarm = wetCold; wetWarm.temperatureC = 4.0;
    iceTimeline.Transition(18.0, wetWarm, 0.0);
    const double iceResidual = iceTimeline.GroundFreezeAt(24.0);
    const double iceMelted = iceTimeline.GroundFreezeAt(90.0);
    assert(iceResidual > 0.0 && iceResidual < iceGrowing);
    assert(iceMelted < iceResidual);
    assert(near(iceResidual, iceTimeline.GroundFreezeAt(24.0)));
    assert(near(iceTimeline.GroundFreezeAt(-1.0), 0.0));
    WeatherTimeline dryColdTimeline(clear);
    WeatherState dryCold = clear; dryCold.temperatureC = -8.0;
    dryColdTimeline.Transition(0.0, dryCold, 0.0);
    assert(near(dryColdTimeline.GroundFreezeAt(30.0), 0.0));

    WeatherConfig wetConfig;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.8},"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"waters":[{"min_x":3,"max_x":4,"min_z":3,"max_z":4,"y":0}],"shelters":[{"min":[1,0.7,1],"max":[2,2,2]}]})",
                           0, 0, wetConfig));
    assert(IsWettableGround(wetConfig, 0.5, 0.0, 0.5));
    assert(!IsWettableGround(wetConfig, 1.5, 0.0, 1.5)); // 屋根下
    assert(!IsWettableGround(wetConfig, 3.5, 0.0, 3.5)); // 水面領域
    assert(!IsWettableGround(wetConfig, 4.5, 0.2, 4.5)); // 地表高が違う
    assert(!IsWettableGround(wetConfig, 5.5, 0.0, 0.5)); // 対象矩形の外

    // E7 opt-in: 既存E6 sidecarは雨や領域を維持し、濡れだけを既定OFFにする。
    WeatherConfig legacyWeather;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.8},"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}]})",
                            0, 0, legacyWeather));
    assert(!legacyWeather.groundWetnessEnabled);
    assert(near(legacyWeather.timeline.At(0).rain, 0.8));
    assert(legacyWeather.grounds.size() == 1);
    WeatherConfig explicitlyDisabled;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.8},"ground_wetness":false,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}]})",
                            0, 0, explicitlyDisabled));
    assert(!explicitlyDisabled.groundWetnessEnabled && near(explicitlyDisabled.timeline.At(0).rain, 0.8));
    WeatherConfig optedIn;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.8},"ground_wetness":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}]})",
                            0, 0, optedIn));
    assert(optedIn.groundWetnessEnabled && IsWettableGround(optedIn, 0.5, 0.0, 0.5));
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"snow":0.8},"ground_snow":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"waters":[{"min_x":3,"max_x":4,"min_z":3,"max_z":4,"y":0}],"shelters":[{"min":[1,0.7,1],"max":[2,2,2]}]})",
                           0, 0, optedIn));
    assert(optedIn.groundSnowEnabled && !optedIn.groundWetnessEnabled);
    assert(IsSnowableGround(optedIn, 0.5, 0.0, 0.5));
    assert(!IsSnowableGround(optedIn, 1.5, 0.0, 1.5));
    assert(!IsSnowableGround(optedIn, 3.5, 0.0, 3.5));
    assert(!IsSnowableGround(optedIn, 4.5, 0.2, 4.5));
    assert(!IsSnowableGround(optedIn, 5.5, 0.0, 0.5));
    assert(IsIceableGround(optedIn, 0.5, 0.0, 0.5));
    assert(!IsIceableGround(optedIn, 1.5, 0.0, 1.5));
    assert(!IsIceableGround(optedIn, 3.5, 0.0, 3.5));
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"snow":0.8},"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}]})",
                           0, 0, legacyWeather));
    assert(!legacyWeather.groundSnowEnabled && near(legacyWeather.timeline.At(0).snow, 0.8));
    WeatherConfig snowExplicitlyDisabled;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"snow":0.8},"ground_snow":false})",
                            0, 0, snowExplicitlyDisabled));
    assert(!snowExplicitlyDisabled.groundSnowEnabled && near(snowExplicitlyDisabled.timeline.At(0).snow, 0.8));
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{},"ground_snow":1})",
                             0, 0, optedIn));
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.8},"ground_wetness":"true"})",
                             0, 0, optedIn));
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.8},"ground_wetness":null})",
                             0, 0, optedIn));
    WeatherConfig iceEnabled;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":0.8,"temperature_c":-8},"ground_ice":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}]})",
                            0, 0, iceEnabled));
    assert(iceEnabled.groundIceEnabled && iceEnabled.grounds.size() == 1);
    assert(iceEnabled.timeline.At(0).temperatureC == -8.0);
    WeatherConfig iceExplicitlyDisabled;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"temperature_c":-8},"ground_ice":false})",
                            0, 0, iceExplicitlyDisabled));
    assert(!iceExplicitlyDisabled.groundIceEnabled && iceExplicitlyDisabled.timeline.At(0).temperatureC == -8.0);
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{},"ground_ice":"yes"})",
                             0, 0, optedIn));

    // E7 足跡: 時刻から同じ濃さを再現し、待機後に消え、負時刻では表示しない。
    assert(near(FootstepFadeAt(7.0, 2.0), FootstepFadeAt(7.0, 2.0)));
    assert(near(FootstepFadeAt(2.0, 2.0), 1.0));
    assert(FootstepFadeAt(12.0, 2.0) > 0.0 && FootstepFadeAt(12.0, 2.0) < 1.0);
    assert(near(FootstepFadeAt(40.0, 2.0), 0.0));
    assert(near(FootstepFadeAt(-1.0, 2.0), 0.0));
    WeatherConfig trackedSteps;
    const std::string footstepJson = R"({"schema_version":1,"environment":"outdoor","initial":{"snow":1},"ground_snow":true,"ground_footprints":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"footsteps":[{"time":10,"x":1,"y":0,"z":2,"yaw":0},{"time":10.5,"x":1,"y":0,"z":2.5,"yaw":0}]})";
    assert(ParseWeatherJson(footstepJson, 0, 0, trackedSteps));
    assert(trackedSteps.footsteps.size() == 2);
    assert(trackedSteps.footsteps[0].z != trackedSteps.footsteps[1].z); // 左右の接地位置が交互に変わる。
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{},"ground_snow":true,"ground_footprints":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"footsteps":[{"time":1,"x":1,"y":0,"z":2,"yaw":0}]})",
                             0, 0, trackedSteps)); // 積雪がない地面には接地イベントを置けない。
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"snow":1},"ground_snow":true,"ground_footprints":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"footsteps":[{"time":1,"x":1,"y":0,"z":2,"yaw":0},{"time":1,"x":1,"y":0,"z":2,"yaw":0}]})",
                             0, 0, trackedSteps)); // 接地列の重複上限を拒否する。
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"snow":1},"ground_snow":true,"ground_footprints":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"shelters":[{"min":[0,0,1],"max":[2,2,3]}],"footsteps":[{"time":10,"x":1,"y":0,"z":2,"yaw":0}]})",
                             0, 0, trackedSteps)); // 屋根下の接地列は拒否する。
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"snow":1},"ground_snow":true,"ground_footprints":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"waters":[{"min_x":0,"max_x":2,"min_z":1,"max_z":3,"y":0}],"footsteps":[{"time":10,"x":1,"y":0,"z":2,"yaw":0}]})",
                             0, 0, trackedSteps)); // 水面上の接地列は拒否する。
    std::string tooManySteps = R"({"schema_version":1,"environment":"outdoor","initial":{"snow":1},"ground_snow":true,"ground_footprints":true,"grounds":[{"min_x":0,"max_x":5,"min_z":0,"max_z":5,"y":0}],"footsteps":[)";
    for (int i = 0; i < 33; ++i) {
        if (i) tooManySteps += ",";
        tooManySteps += "{\"time\":" + std::to_string(10.0 + i) + ",\"x\":1,\"y\":0,\"z\":2,\"yaw\":0}";
    }
    tooManySteps += "]}";
    assert(!ParseWeatherJson(tooManySteps, 0, 0, trackedSteps)); // 上限32件を超える列は拒否する。
}
