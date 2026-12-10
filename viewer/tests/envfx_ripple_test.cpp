// E6-1: 水面受け面と遮蔽の契約。
#include "../src/envfx_precipitation.h"
#include <cassert>

int main() {
    using namespace envfx;
    WeatherConfig c;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":1},"waters":[{"min_x":-4,"max_x":4,"min_z":-4,"max_z":4,"y":0}],"shelters":[{"min":[-1,-1,-1],"max":[1,3,1]}]})", 0, 0, c));
    auto a = EvaluateWaterRipples(c, true, 42, 1.0, 0, 0, 1.0);
    auto b = EvaluateWaterRipples(c, true, 42, 1.0, 0, 0, 1.0);
    assert(!a.empty() && a.size() == b.size());
    assert(a.size() <= kWaterRippleLimit);
    for (size_t i = 0; i < a.size(); ++i) {
        assert(a[i].x == b[i].x && a[i].z == b[i].z && a[i].alpha == b[i].alpha);
        assert(!(a[i].x >= -1 && a[i].x <= 1 && a[i].z >= -1 && a[i].z <= 1));
    }
    WeatherConfig lake;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":1},"waters":[{"min_x":-200,"max_x":200,"min_z":-200,"max_z":200,"y":0}]})", 0, 0, lake));
    const auto centered = EvaluateWaterRipples(lake, true, 42, 1.0, 0, 0, 1.0);
    assert(centered.size() == kWaterRippleLimit);
    for (const auto& ripple : centered)
        assert(ripple.x * ripple.x + ripple.z * ripple.z < 100.0f);
    WeatherConfig roofEdge;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{"rain":1},"waters":[{"min_x":-20,"max_x":20,"min_z":-20,"max_z":20,"y":0}],"shelters":[{"min":[0,2,-20],"max":[1,3,20]}]})", 0, 0, roofEdge));
    for (const auto& ripple : EvaluateWaterRipples(roofEdge, true, 42, 1.0, 0, 0, 1.0))
        assert(ripple.x < -0.30f || ripple.x > 1.30f);
    assert(EvaluateWaterRipples(c, false, 42, 1, 0, 0, 1).empty());
    assert(EvaluateWaterRipples(c, true, 42, 1, 0, 0, 0).empty());
    auto faded = EvaluateWaterRipples(c, true, 42, 1, 0, 0, 0.5);
    for (const auto& p : faded) {
        bool found = false;
        for (const auto& full : a) if (p.x == full.x && p.z == full.z && p.y == full.y) {
            assert(p.alpha <= full.alpha); found = true; break;
        }
        assert(found);
    }
    WeatherConfig roof;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{},"waters":[{"min_x":-4,"max_x":4,"min_z":-4,"max_z":4,"y":0}],"shelters":[{"min":[-20,2,-20],"max":[20,3,20]}]})", 0, 0, roof));
    assert(EvaluateWaterRipples(roof, true, 42, 1, 0, 0, 1).empty());
    WeatherConfig empty;
    assert(ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{}})", 0, 0, empty));
    assert(EvaluateWaterRipples(empty, true, 42, 1, 0, 0, 1).empty());
    assert(!ParseWeatherJson(R"({"schema_version":1,"environment":"outdoor","initial":{},"waters":[{"min_x":4,"max_x":4,"min_z":-4,"max_z":4,"y":0}]})", 0, 0, empty));
    c.environment = "indoor";
    assert(EvaluateWaterRipples(c, true, 42, 1, 0, 0, 1).empty());
    c.environment = "cave";
    assert(EvaluateWaterRipples(c, true, 42, 1, 0, 0, 1).empty());
}
