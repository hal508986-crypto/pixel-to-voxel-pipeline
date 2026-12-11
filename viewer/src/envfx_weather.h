#pragma once
// E6: 天候係数の時間評価。描画やフレーム数に依存しない。
#include <algorithm>
#include <cmath>
#include <vector>

namespace envfx {
// 接地イベントはワールド位置と時刻だけを持ち、表示濃度は任意時刻から再計算する。
inline double FootstepFadeAt(double time, double eventTime, double holdSeconds = 4.0,
                             double lifetimeSeconds = 18.0) {
    if (!std::isfinite(time) || !std::isfinite(eventTime) || !std::isfinite(holdSeconds) ||
        !std::isfinite(lifetimeSeconds) || holdSeconds < 0.0 || lifetimeSeconds <= holdSeconds ||
        time < eventTime) return 0.0;
    const double age = time - eventTime;
    if (age <= holdSeconds) return 1.0;
    if (age >= lifetimeSeconds) return 0.0;
    const double t = (age - holdSeconds) / (lifetimeSeconds - holdSeconds);
    const double smooth = t * t * (3.0 - 2.0 * t);
    return 1.0 - smooth;
}

struct WeatherState {
    double rain = 0, snow = 0, fog = 0, windSpeed = 0, windYaw = 0, temperatureC = 0;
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
                Lerp(a.windSpeed,b.windSpeed,t), a.windYaw + delta*t, Lerp(a.temperatureC,b.temperatureC,t)};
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
    // 雨中は降雨量に応じて濡れが蓄積し、雨がない区間はゆっくり乾く。
    // 係数を時刻から解析評価し、描画フレーム数やdelta timeに依存させない。
    double WetnessAt(double time, double wetResponseSeconds = 1.5, double dryResponseSeconds = 8.0) const {
        if (!std::isfinite(time) || time <= 0.0 || !std::isfinite(wetResponseSeconds) ||
            !std::isfinite(dryResponseSeconds) || wetResponseSeconds <= 0.0 || dryResponseSeconds <= 0.0)
            return 0.0;

        double wetness = 0.0;
        double cursor = 0.0;
        while (cursor < time) {
            double next = time;
            for (const auto& segment : segments) {
                if (segment.start > cursor && segment.start < next) next = segment.start;
                const double end = segment.start + std::max(0.0, segment.duration);
                if (end > cursor && end < next) next = end;
            }
            if (next <= cursor) break;
            const double duration = next - cursor;
            const double rain0 = std::clamp(At(cursor).rain, 0.0, 1.0);
            // At は境界時刻で新しい遷移を返すため、区間終端だけ左極限を読む。
            const double rain1 = std::clamp(At(std::nextafter(next, cursor)).rain, 0.0, 1.0);
            const double exposure = 0.5 * (rain0 + rain1) * duration;
            if (exposure > 0.0) {
                wetness = 1.0 - (1.0 - wetness) * std::exp(-exposure / wetResponseSeconds);
            } else {
                wetness *= std::exp(-duration / dryResponseSeconds);
            }
            cursor = next;
        }
        return std::clamp(wetness, 0.0, 1.0);
    }
    // 降雪中はゆっくり積もり、止雪後は固定の初期融解応答で時刻評価する。
    // 温度入力はまだ持たず、積雪量はフレーム数やdelta timeに依存しない。
    double SnowAccumulationAt(double time, double accumulationSeconds = 12.0,
                              double meltSeconds = 45.0) const {
        if (!std::isfinite(time) || time <= 0.0 || !std::isfinite(accumulationSeconds) ||
            !std::isfinite(meltSeconds) || accumulationSeconds <= 0.0 || meltSeconds <= 0.0)
            return 0.0;

        double accumulation = 0.0;
        double cursor = 0.0;
        while (cursor < time) {
            double next = time;
            for (const auto& segment : segments) {
                if (segment.start > cursor && segment.start < next) next = segment.start;
                const double end = segment.start + std::max(0.0, segment.duration);
                if (end > cursor && end < next) next = end;
            }
            if (next <= cursor) break;
            const double duration = next - cursor;
            const double snow0 = std::clamp(At(cursor).snow, 0.0, 1.0);
            const double snow1 = std::clamp(At(std::nextafter(next, cursor)).snow, 0.0, 1.0);
            const double exposure = 0.5 * (snow0 + snow1) * duration;
            if (exposure > 0.0)
                accumulation = 1.0 - (1.0 - accumulation) * std::exp(-exposure / accumulationSeconds);
            else
                accumulation *= std::exp(-duration / meltSeconds);
            cursor = next;
        }
        return std::clamp(accumulation, 0.0, 1.0);
    }
    // 湿った露天地表は氷点下で凍り、暖気に戻った後も短く残ってから解ける。
    // 固定刻みで時刻から積分するため、描画FPSや呼び出し順に依存しない。
    double GroundFreezeAt(double time, double freezeSeconds = 18.0, double meltSeconds = 12.0) const {
        if (!std::isfinite(time) || time <= 0.0 || !std::isfinite(freezeSeconds) ||
            !std::isfinite(meltSeconds) || freezeSeconds <= 0.0 || meltSeconds <= 0.0) return 0.0;
        constexpr double stepSeconds = 0.25;
        double ice = 0.0;
        for (double cursor = 0.0; cursor < time;) {
            const double next = std::min(time, cursor + stepSeconds);
            const double mid = 0.5 * (cursor + next);
            const auto state = At(mid);
            const double cold = std::clamp(-state.temperatureC / 8.0, 0.0, 1.0);
            const double moisture = WetnessAt(mid);
            const double freezeTarget = cold * moisture;
            const double duration = next - cursor;
            const double response = freezeTarget > ice ? freezeSeconds : meltSeconds;
            ice = freezeTarget + (ice - freezeTarget) * std::exp(-duration / response);
            cursor = next;
        }
        return std::clamp(ice, 0.0, 1.0);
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
