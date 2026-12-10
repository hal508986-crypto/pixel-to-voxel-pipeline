// E6-3: 霧の視線復元・層内距離・無効時の振る舞い。
#include "../src/envfx_fog.h"
#include "../src/envfx_weather_loader.h"
#include <cassert>
#include <cmath>

static bool near(double a, double b, double eps = 1e-6) { return std::abs(a - b) <= eps; }

int main() {
    using namespace envfx;
    WeatherConfig config;
    const std::string sidecar = R"({"schema_version":1,"environment":"outdoor","initial":{"fog":0.6},"fog_layer":{"reference_visibility_m":24,"height_min_m":0.2,"height_max_m":1.8,"base_height_m":3,"color":[0.7,0.8,0.9]}})";
    assert(ParseWeatherJson(sidecar, 0, 0, config));
    assert(near(config.fogLayer.referenceVisibilityM, 24));
    assert(near(config.fogLayer.baseHeightM, 3));
    assert(near(config.fogLayer.color[2], 0.9));
    assert(near(WeatherFogDensity(config, true, config.timeline.At(0).fog), 0.6));
    assert(near(WeatherFogDensity(config, false, config.timeline.At(0).fog), 0));
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"fog":1},"fog_layer":{"reference_visibility_m":0,"height_min_m":0,"height_max_m":1,"base_height_m":0,"color":[1,1,1]}})", 0, 0, config));

    FogMatrix4 identity{};
    identity.value = {1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1};
    FogVec3 point{};
    assert(ReconstructWorldPosition(identity, 0.25, 0.75, 0.5, point));
    assert(near(point.x, -0.5) && near(point.y, 0.5) && near(point.z, 0.0));
    FogMatrix4 invalidW{};
    assert(!ReconstructWorldPosition(invalidW, 0.5, 0.5, 0.5, point));

    FogMatrix4 orthoInverse{};
    orthoInverse.value = {4,0,0,0, 0,3,0,0, 0,0,5,0, 0,0,0,1};
    FogVec3 orthoLeft{}, orthoRight{};
    assert(ReconstructWorldPosition(orthoInverse, 0.25, 0.5, 0.6, orthoLeft));
    assert(ReconstructWorldPosition(orthoInverse, 0.75, 0.5, 0.6, orthoRight));
    assert(near(orthoLeft.x, -2) && near(orthoRight.x, 2));
    assert(near(orthoLeft.z, orthoRight.z));

    // 90度・near=1・far=10の透視投影を逆変換する。視線端点のX/Yは奥行きで広がる。
    constexpr double a = -11.0 / 9.0, b = -20.0 / 9.0;
    FogMatrix4 perspectiveInverse{};
    perspectiveInverse.value = {1,0,0,0, 0,1,0,0, 0,0,0,1.0/b, 0,0,-1,a/b};
    FogVec3 perspectiveNear{}, perspectiveFar{};
    assert(ReconstructWorldPosition(perspectiveInverse, 0.75, 0.5, 0.0, perspectiveNear));
    assert(ReconstructWorldPosition(perspectiveInverse, 0.75, 0.5, 1.0, perspectiveFar));
    assert(near(perspectiveNear.z, -1) && near(perspectiveFar.z, -10));
    assert(std::abs(perspectiveFar.x) > std::abs(perspectiveNear.x));

    // 正投影ではピクセルごとに異なる始点から同じ奥行き方向へ進む。
    const auto orthoRayA = MakeFogRay({-2, 3, 1}, {-2, -1, 1});
    const auto orthoRayB = MakeFogRay({ 2, 3, 1}, { 2, -1, 1});
    assert(near(orthoRayA.direction.x, 0) && near(orthoRayB.direction.x, 0));
    assert(near(FogLayerLength(orthoRayA, 0, -1, 1, 10), 2));
    assert(near(FogLayerLength(orthoRayB, 0, -1, 1, 10), 2));
    assert(near(FogLayerLength(orthoRayA, 3, 0, 2, 10), 0));
    // 水平視線が層内にある間は区間全体が霧層を通る。
    assert(near(FogLayerLength(MakeFogRay({0, 0, 0}, {1, 0, 0}), 0, -1, 1, 7), 7));
    // 層外の水平視線は霧を通らず、境界上の視線は層内として扱う。
    assert(near(FogLayerLength(MakeFogRay({0, 2, 0}, {1, 2, 0}), 0, -1, 1, 7), 0));
    assert(near(FogLayerLength(MakeFogRay({0, 1, 0}, {1, 1, 0}), 0, -1, 1, 7), 7));
    // GLSLと同じ水平判定許容差では、境界直上のほぼ水平な線は層外のまま扱う。
    assert(near(FogLayerLength(MakeFogRay({0, 1.000001, 0}, {1, 1.000000, 0}), 0, -1, 1, 7), 0));
    // 視線区間の上限を越えた層距離は加算しない。
    assert(near(FogLayerLength(MakeFogRay({0, 3, 0}, {0, -3, 0}), 0, -1, 1, 3), 1));

    // 透視投影では視線角度に応じて層を通過する距離が変わる。
    const auto perspectiveRay = MakeFogRay({0, 3, 0}, {2, -1, 0});
    assert(FogLayerLength(perspectiveRay, 0, -1, 1, 10) > FogLayerLength(orthoRayA, 0, -1, 1, 10));
    const auto horizontalRay = MakeFogRay({0, 0, 0}, {1, 0, 0});
    assert(near(FogLayerLength(horizontalRay, 0, -1, 1, 4), 4));
    assert(near(FogLayerLength(MakeFogRay({0, 3, 0}, {0, 3, 0}), 0, -1, 1, 10), 0));
    assert(near(FogLayerLength(MakeFogRay({0, 0, 0}, {0, 0, 0}), 0, -1, 1, 10), 0));

    FogSettings fog{};
    const auto weak = FogTransmittance(0.2, 20, 1, fog);
    const auto strong = FogTransmittance(0.8, 20, 1, fog);
    const auto far = FogTransmittance(0.2, 60, 1, fog);
    const auto throughLayer = FogTransmittance(0.8, 20, 1, fog);
    const auto aboveLayer = FogTransmittance(0.8, 20, 0, fog);
    const auto disabled = FogTransmittance(0.0, 100, 5, fog);
    assert(weak > strong && weak > far);
    assert(aboveLayer > throughLayer);
    assert(near(disabled, 1));
}
