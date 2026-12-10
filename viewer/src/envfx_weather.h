#pragma once
// E6: 天候係数の時間評価。描画やフレーム数に依存しない。
#include <algorithm>
#include <cmath>
#include <vector>

namespace envfx {
struct WeatherState {
    double rain = 0, snow = 0, fog = 0, windSpeed = 0, windYaw = 0;
};

inline WeatherState ResolveWeatherWind(WeatherState state, bool speedOverride, double speed,
                                       bool yawOverride, double yaw) {
    if (speedOverride) state.windSpeed = speed;
    if (yawOverride) state.windYaw = yaw;
    return state;
}

class WeatherTimeline {
    struct Segment { double start, duration; WeatherState from, to; };
    WeatherState initial;
    std::vector<Segment> segments;
    static double Lerp(double a, double b, double t) { return a + (b-a)*t; }
    static WeatherState Mix(const WeatherState& a, const WeatherState& b, double t) {
        const double delta = std::remainder(b.windYaw - a.windYaw, 360.0);
        return {Lerp(a.rain,b.rain,t), Lerp(a.snow,b.snow,t), Lerp(a.fog,b.fog,t),
                Lerp(a.windSpeed,b.windSpeed,t), a.windYaw + delta*t};
    }
public:
    explicit WeatherTimeline(WeatherState value = {}) : initial(value) {}
    WeatherState At(double time) const {
        const auto it = std::upper_bound(segments.begin(), segments.end(), time,
            [](double t, const Segment& s) { return t < s.start; });
        if (it == segments.begin()) return initial;
        const auto& s = *std::prev(it);
        const double t = s.duration <= 0 ? 1 : std::clamp((time-s.start)/s.duration, 0.0, 1.0);
        return Mix(s.from, s.to, t);
    }
    void Transition(double time, WeatherState target, double duration) {
        const auto current = At(time);
        const auto it = std::lower_bound(segments.begin(), segments.end(), time,
            [](const Segment& s, double t) { return s.start < t; });
        segments.erase(it, segments.end());
        segments.push_back({time, duration, current, target});
    }
    double WindTime(double time) const {
        if (time <= 0) return time * (0.8 + 0.05 * initial.windSpeed);
        double sum = 0, cursor = 0;
        for (size_t i = 0; i < segments.size(); ++i) {
            const auto& s = segments[i];
            if (s.start >= time) break;
            if (s.start > cursor) {
                sum += (s.start - cursor) * (0.8 + 0.05 * At(cursor).windSpeed);
                cursor = s.start;
            }
            const double next = i + 1 < segments.size() ? segments[i + 1].start : time;
            const double end = std::min({time, next, s.start + s.duration});
            if (end > cursor) {
                const auto speedAt = [&](double t) {
                    return Lerp(s.from.windSpeed, s.to.windSpeed, (t - s.start) / s.duration);
                };
                sum += (end - cursor) * (0.8 + 0.025 * (speedAt(cursor) + speedAt(end)));
                cursor = end;
            }
        }
        if (cursor < time) sum += (time - cursor) * (0.8 + 0.05 * At(cursor).windSpeed);
        return sum;
    }
};
} // namespace envfx
