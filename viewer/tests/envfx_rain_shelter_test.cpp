#include "../src/envfx_weather_loader.h"
#include "../src/envfx_precipitation.h"
#include <cassert>

int main() {
    using namespace envfx;
    WeatherConfig c;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":1}})", 1, 0, c));
    assert(c.shelters.empty() && c.grounds.empty());
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":1},"shelters":[{"min":[0,0,0],"max":[2,3,2]}],"grounds":[{"min_x":-5,"max_x":5,"min_z":-5,"max_z":5,"y":0}]})", 1, 0, c));
    assert(c.shelters.size() == 1 && c.grounds.size() == 1);
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{},"shelters":[{"min":[0,0,0],"max":[0,3,2]}]})", 1, 0, c));
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{},"grounds":[{"min_x":0,"max_x":1,"min_z":0,"max_z":1,"y":0,"water":true}]})", 1, 0, c));
    PrecipitationParticle crossing{0, -1, 1, 1}; crossing.tiltX = -4; crossing.length = 1;
    assert(RainIntersectsShelter(crossing, c.shelters));
    crossing.z = 5; assert(!RainIntersectsShelter(crossing, c.shelters));
    auto rain = EvaluateShelteredRain(c, true, 12, 1, 0, 0, 1, 1, 0, 2);
    assert(!rain.empty());
    for (const auto& p : rain) assert(!RainIntersectsShelter(p, c.shelters));
    auto snow = EvaluateShelteredSnow(c, true, 12, 1, 0, 0, 1, 1, 0, 2);
    assert(!snow.empty());
    for (const auto& p : snow) assert(p.flake && !RainIntersectsShelter(p, c.shelters));
    auto splash = EvaluateGroundSplashes(c, true, 12, 1, 0, 0, 1);
    auto again = EvaluateGroundSplashes(c, true, 12, 1, 0, 0, 1);
    assert(!splash.empty() && splash.size() <= kGroundSplashLimit && splash.size() == again.size());
    bool visiblySpread = false;
    for (size_t i = 0; i < splash.size(); ++i) {
        assert(splash[i].id == again[i].id && splash[i].x == again[i].x);
        assert(splash[i].y >= 0 && splash[i].y < 0.2f);
        // 飛沫は縦線ではなく、着地点から両側へ開く。
        visiblySpread |= std::hypot(splash[i].tiltX, splash[i].tiltZ) >= 0.06f;
        assert(std::hypot(splash[i].tiltX, splash[i].tiltZ) <= 0.1251f);
        assert(!RainIntersectsShelter(splash[i], c.shelters));
    }
    assert(visiblySpread);
    const auto next = EvaluateGroundSplashes(c, true, 12, 1.04, 0, 0, 1);
    bool progressed = false;
    for (const auto& p : splash) for (const auto& q : next) if (p.id == q.id) {
        assert(std::hypot(q.tiltX, q.tiltZ) > std::hypot(p.tiltX, p.tiltZ));
        assert(q.alpha < p.alpha);
        progressed = true;
    }
    assert(progressed);
    const auto later = EvaluateGroundSplashes(c, true, 12, 1.3, 0, 0, 1);
    for (const auto& p : splash) for (const auto& q : later) assert(p.id != q.id);
    assert(EvaluateGroundSplashes(c, false, 12, 1, 0, 0, 1).empty());
    assert(EvaluateGroundSplashes(c, true, 12, 1, 0, 0, 0).empty());
    c.environment = "indoor";
    assert(EvaluateShelteredRain(c, true, 12, 1, 0, 0, 1, 1, 0, 2).empty());
    assert(EvaluateShelteredSnow(c, true, 12, 1, 0, 0, 1, 1, 0, 2).empty());
    assert(EvaluateGroundSplashes(c, true, 12, 1, 0, 0, 1).empty());
    c.environment = "cave";
    assert(EvaluateShelteredRain(c, true, 12, 1, 0, 0, 1, 1, 0, 2).empty());
}
