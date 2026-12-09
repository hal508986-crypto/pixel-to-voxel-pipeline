// E5b-P: frame_pacing.h（固定時間刻みのクロック・補間・ペーシング設定）の単体テスト。
// raylib / GL に依存しない。tests/test_envfx_e5bp.py が cl でビルドして実行し、"TEST <名前> PASS|FAIL" の行を検査する。
#include "../src/frame_pacing.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

int gFailures = 0;

void Report(const std::string& name, bool ok, const std::string& detail = "")
{
    std::cout << "TEST " << name << (ok ? " PASS" : " FAIL") << (detail.empty() ? "" : " : " + detail) << "\n";
    if (!ok) ++gFailures;
}

// 描画 FPS を固定して seconds 秒分の実時間を流し、総ステップ数を返す。
long long StepsAtFixedFps(double fps, double seconds, pacing::FixedStepConfig cfg = {})
{
    pacing::FixedStepClock clock(cfg);
    const long long frames = static_cast<long long>(std::llround(seconds * fps));
    for (long long i = 0; i < frames; ++i) clock.Advance(1.0 / fps);
    return clock.TotalSteps();
}

// 再現可能な擬似乱数（線形合同法）。
struct Lcg
{
    uint32_t state;
    double Next01() { state = state * 1664525u + 1013904223u; return (state >> 8) / double(1 << 24); }
};

std::vector<const char*> Argv(std::initializer_list<const char*> args) { return std::vector<const char*>(args); }

pacing::PacingConfig ParseAll(std::initializer_list<const char*> args)
{
    auto v = Argv(args);
    pacing::PacingConfig cfg;
    const int argc = static_cast<int>(v.size());
    for (int i = 0; i < argc; ++i)
    {
        int j = i;
        if (!cfg.Parse(v[i], j, argc, const_cast<char**>(v.data()))) throw std::invalid_argument(std::string("unknown flag ") + v[i]);
        i = j;
    }
    return cfg;
}

template<class F>
bool Throws(F&& f)
{
    try { f(); } catch (const std::invalid_argument&) { return true; }
    return false;
}

}  // namespace

int main()
{
    // ---- 固定時間刻み: 描画 FPS を変えてもゲーム時間が同じになる
    {
        bool ok = true;
        std::string detail;
        for (const double fps : {15.0, 24.0, 30.0, 60.0, 75.0, 144.0, 240.0})
        {
            const long long steps = StepsAtFixedFps(fps, 10.0);
            // 10 秒 = 600 ステップ。丸めで ±1 まで許す（描画 FPS が 60 の倍数でないとき境界でずれる）。
            if (std::llabs(steps - 600) > 1) { ok = false; detail += " fps=" + std::to_string(fps) + " steps=" + std::to_string(steps); }
        }
        Report("game_time_is_independent_of_render_fps", ok, detail);
    }
    {
        // フレーム時間がばらつく（5〜40 ms）場合も、総ステップ数は実時間 / step の ±1 に収まる。
        Lcg rng{12345u};
        pacing::FixedStepClock clock;
        double total = 0.0;
        for (int i = 0; i < 2000; ++i)
        {
            const double dt = 0.005 + 0.035 * rng.Next01();
            total += dt;
            clock.Advance(dt);
        }
        const double expected = total * 60.0;
        Report("jittered_frames_keep_game_time", std::fabs(clock.TotalSteps() - expected) <= 1.0 + 1e-6 && clock.DroppedSeconds() == 0.0,
               "steps=" + std::to_string(clock.TotalSteps()) + " expected=" + std::to_string(expected));
    }
    {
        pacing::FixedStepClock clock;
        const auto first = clock.Advance(1.0 / 60.0 * 1.5);
        Report("alpha_is_fractional_remainder", first.steps == 1 && std::fabs(first.alpha - 0.5) < 1e-9,
               "steps=" + std::to_string(first.steps) + " alpha=" + std::to_string(first.alpha));
        bool inRange = true;
        Lcg rng{7u};
        pacing::FixedStepClock c2;
        for (int i = 0; i < 5000; ++i)
        {
            const auto r = c2.Advance(0.002 + 0.06 * rng.Next01());
            if (!(r.alpha >= 0.0 && r.alpha < 1.0)) inRange = false;
        }
        Report("alpha_always_in_unit_interval", inRange);
    }
    {
        // 描画が速い（240fps）ときは、ステップ 0 のフレームが続き、alpha が単調に増えてから 1 ステップ進んで 0 へ戻る。
        pacing::FixedStepClock clock;
        double last = -1.0;
        bool monotone = true;
        int stepsTotal = 0;
        for (int i = 0; i < 4; ++i)
        {
            const auto r = clock.Advance(1.0 / 240.0);
            stepsTotal += r.steps;
            if (r.steps == 0 && r.alpha <= last) monotone = false;
            last = r.steps == 0 ? r.alpha : -1.0;
        }
        Report("fast_render_gets_zero_step_frames_with_rising_alpha", monotone && stepsTotal == 1, "steps=" + std::to_string(stepsTotal));
    }

    // ---- 追いつきの上限（スパイラル防止。上限を超えた時間は捨てる）
    {
        pacing::FixedStepConfig cfg;
        cfg.maxStepsPerFrame = 5;
        pacing::FixedStepClock clock(cfg);
        const auto r = clock.Advance(1.0);  // 1 秒止まった
        const bool capped = r.steps == 5;
        const bool dropped = r.droppedSeconds > 0.8 && r.droppedSeconds < 1.0;
        Report("catchup_is_capped_and_excess_time_is_dropped", capped && dropped && std::fabs(clock.DroppedSeconds() - r.droppedSeconds) < 1e-12,
               "steps=" + std::to_string(r.steps) + " dropped=" + std::to_string(r.droppedSeconds));
        const auto next = clock.Advance(1.0 / 60.0);
        Report("no_death_spiral_after_a_stall", next.steps <= 1 && next.droppedSeconds == 0.0, "steps=" + std::to_string(next.steps));
        Report("dropped_time_keeps_sub_step_phase", r.alpha >= 0.0 && r.alpha < 1.0);
    }
    {
        // 1 ステップの処理が実時間 1 ステップより重い（スパイラル条件）でも、1 フレームの処理量は上限で止まる。
        pacing::FixedStepConfig cfg;
        cfg.maxStepsPerFrame = 8;
        pacing::FixedStepClock clock(cfg);
        int worst = 0;
        double frameDt = 1.0 / 60.0;
        for (int i = 0; i < 50; ++i)
        {
            const auto r = clock.Advance(frameDt);
            worst = std::max(worst, r.steps);
            frameDt = r.steps * (1.0 / 60.0) * 2.0 + 1.0 / 60.0;  // 1 ステップが実時間 2 倍かかる仮想の負荷
        }
        Report("overloaded_sim_stays_within_step_cap", worst <= 8, "worst=" + std::to_string(worst));
    }

    // ---- 表示時刻（連続値に渡す補間後の時刻）
    {
        pacing::FixedStepClock clock;
        double prev = -1.0;
        bool monotone = true;
        Lcg rng{99u};
        for (int i = 0; i < 3000; ++i)
        {
            clock.Advance(0.003 + 0.03 * rng.Next01());
            const double t = clock.DisplayTime();
            if (t < prev - 1e-12) monotone = false;
            prev = t;
        }
        Report("display_time_is_monotonic", monotone);
        pacing::FixedStepClock c;
        Report("display_time_starts_at_zero", c.DisplayTime() == 0.0 && c.SimTime() == 0.0);
        const auto r = c.Advance(0.5);  // 上限（8 ステップ）で頭打ち
        (void)r;
        Report("display_time_is_one_step_behind_sim_plus_phase",
               std::fabs(c.DisplayTime() - std::max(0.0, c.SimTime() + c.Alpha() * c.Step() - c.Step())) < 1e-12);
    }

    // ---- 不正な dt
    {
        pacing::FixedStepClock clock;
        const double nan = std::numeric_limits<double>::quiet_NaN();
        const double inf = std::numeric_limits<double>::infinity();
        const auto a = clock.Advance(-1.0);
        const auto b = clock.Advance(nan);
        const auto c = clock.Advance(inf);
        Report("invalid_dt_is_ignored", a.steps == 0 && b.steps == 0 && c.steps == 0 && clock.TotalSteps() == 0 && clock.DroppedSeconds() == 0.0);
    }

    // ---- 補間
    Report("lerp_basic", std::fabs(pacing::Lerp(2.0f, 6.0f, 0.25f) - 3.0f) < 1e-6f);
    Report("lerp_angle_takes_shortest_arc",
           std::fabs(pacing::LerpAngleDeg(350.0f, 10.0f, 0.5f) - 0.0f) < 1e-4f ||
           std::fabs(std::fabs(pacing::LerpAngleDeg(350.0f, 10.0f, 0.5f)) - 360.0f) < 1e-4f);
    Report("lerp_angle_endpoints", std::fabs(pacing::LerpAngleDeg(30.0f, 100.0f, 0.0f) - 30.0f) < 1e-4f &&
           std::fabs(pacing::LerpAngleDeg(30.0f, 100.0f, 1.0f) - 100.0f) < 1e-4f);

    // ---- ペーシング設定（製品の既定 = in-flight 2 + 60fps）
    {
        const auto cfg = ParseAll({});
        Report("config_default_is_product_cap2_60fps", cfg.ResolvedInflight() == 2 && cfg.ResolvedFpsCap() == 60);
    }
    {
        // 旧既定（E5b-P 以前の対話ループ）= 60fps 上限・fence なし・可変 dt。固定刻みも補間も使わない。
        const auto cfg = ParseAll({"--pacing", "legacy"});
        Report("config_legacy_is_old_default_60fps_nofence_variable_dt",
               cfg.ResolvedInflight() == 0 && cfg.ResolvedFpsCap() == 60 && cfg.VariableDt());
        // 上限なし・fence なし（旧 U キーで上限を外した状態）。固定刻みは使う。
        const auto unc = ParseAll({"--pacing", "uncapped"});
        Report("config_uncapped_is_unbounded_fixed_step", unc.ResolvedInflight() == 0 && unc.ResolvedFpsCap() == 0 && !unc.VariableDt());
        const auto product = ParseAll({"--pacing", "product"});
        Report("config_product_preset_is_cap2_60fps", product.ResolvedInflight() == 2 && product.ResolvedFpsCap() == 60 && !product.VariableDt());
    }
    {
        const auto a = ParseAll({"--max-inflight", "3", "--pacing", "uncapped"});
        const auto b = ParseAll({"--pacing", "uncapped", "--max-inflight", "3"});
        Report("config_override_is_order_independent",
               a.ResolvedInflight() == 3 && b.ResolvedInflight() == 3 && a.ResolvedFpsCap() == 0 && b.ResolvedFpsCap() == 0);
        const auto l = ParseAll({"--fps-cap", "30", "--pacing", "legacy"});
        Report("config_legacy_keeps_variable_dt_with_fps_override", l.ResolvedFpsCap() == 30 && l.VariableDt());
        const auto c = ParseAll({"--fps-cap", "30"});
        Report("config_fps_cap_override_keeps_inflight", c.ResolvedFpsCap() == 30 && c.ResolvedInflight() == 2);
        const auto d = ParseAll({"--max-inflight", "0"});
        Report("config_inflight_zero_is_allowed", d.ResolvedInflight() == 0 && d.ResolvedFpsCap() == 60);
    }
    Report("config_rejects_inflight_above_3", Throws([] { ParseAll({"--max-inflight", "4"}); }));
    Report("config_rejects_negative_or_non_numeric", Throws([] { ParseAll({"--fps-cap", "-1"}); }) &&
           Throws([] { ParseAll({"--max-inflight", "x"}); }) && Throws([] { ParseAll({"--fps-cap", "1001"}); }));
    Report("config_rejects_unknown_preset_and_missing_value", Throws([] { ParseAll({"--pacing", "turbo"}); }) &&
           Throws([] { ParseAll({"--pacing"}); }));
    {
        const auto cfg = ParseAll({"--fence-pos", "after", "--fence-wait", "spin"});
        Report("config_fence_experiment_flags", cfg.ProductFencePos() == pacing::FencePos::After && cfg.BenchFencePos() == pacing::FencePos::After &&
               cfg.ResolvedFenceWait() == pacing::FenceWait::Spin);
        const auto before = ParseAll({"--fence-pos", "before"});
        Report("config_fence_pos_before_applies_to_both_loops", before.ProductFencePos() == pacing::FencePos::Before &&
               before.BenchFencePos() == pacing::FencePos::Before);
        const auto def = ParseAll({});
        // 製品の対話ループは fence をスワップの前に置く（N3 の対策。A/B 実測で 46 ms の群れが消えた）。
        // ベンチも既定は「スワップの前」（E5b-P 検品 N3: 前でもゲート 1・2 の値は変わらず、壁時計 frame p95 が下がる）。
        // 旧来の「スワップの後」は --fence-pos after で選べる。待ち方の既定はブロック。
        Report("config_fence_defaults_both_before", def.ProductFencePos() == pacing::FencePos::Before &&
               def.BenchFencePos() == pacing::FencePos::Before && def.ResolvedFenceWait() == pacing::FenceWait::Block);
        Report("config_rejects_unknown_fence_values", Throws([] { ParseAll({"--fence-pos", "middle"}); }) &&
               Throws([] { ParseAll({"--fence-wait", "nap"}); }));
    }
    {
        const auto cfg = ParseAll({"--pace-graph", "--pace-frames", "300", "--pace-report", "out/trace.csv"});
        Report("config_report_and_graph_flags", cfg.graph && cfg.reportFrames == 300 && cfg.reportPath == std::filesystem::path("out/trace.csv"));
        Report("config_report_frames_must_be_positive", Throws([] { ParseAll({"--pace-frames", "0"}); }));
    }
    // ---- ウォームアップ（C3）のフラグ
    {
        const auto def = ParseAll({});
        Report("config_warmup_default_is_positive", def.ResolvedWarmupFrames() >= 1);
        const auto w0 = ParseAll({"--warmup-frames", "0"});
        const auto w5 = ParseAll({"--warmup-frames", "5"});
        Report("config_warmup_frames_override", w0.ResolvedWarmupFrames() == 0 && w5.ResolvedWarmupFrames() == 5);
        Report("config_warmup_rejects_bad_values", Throws([] { ParseAll({"--warmup-frames", "-1"}); }) &&
               Throws([] { ParseAll({"--warmup-frames", "x"}); }) && Throws([] { ParseAll({"--warmup-frames", "1001"}); }));
    }
    // ---- FPS 上限の待ち方（C5）。既定は raylib の SetTargetFPS のまま
    {
        const auto def = ParseAll({});
        Report("config_fps_spin_default_is_raylib_wait", !def.fpsSpinMs.has_value() && !def.OwnFpsWait());
        const auto s0 = ParseAll({"--fps-spin-ms", "0"});
        const auto s2 = ParseAll({"--fps-spin-ms", "2"});
        Report("config_fps_spin_ms_selects_own_wait", s0.OwnFpsWait() && s0.fpsSpinMs.value() == 0 && s2.OwnFpsWait() && s2.fpsSpinMs.value() == 2);
        Report("config_fps_spin_rejects_bad_values", Throws([] { ParseAll({"--fps-spin-ms", "17"}); }) &&
               Throws([] { ParseAll({"--fps-spin-ms", "-1"}); }));
    }
    // ---- ウォームアップのタイムライン（C3）: ウォームアップ中はゲーム時間が進まず、終わった時点で時計を初期化する
    {
        // frame 0 が 80 ms かかる環境（初回描画）。ウォームアップ 1 フレーム + 通常 16.7 ms フレーム。
        pacing::FixedStepClock clock;
        pacing::WarmupTimeline tl(1);
        double now = 0.0;
        int maxSteps = 0, stepsInFirstTwo = 0;
        double warmupDt = -1.0;
        for (int frame = -1; frame < 120; ++frame)
        {
            const bool warming = tl.Warming();
            const double dt = tl.BeginFrame(now);
            if (warming) warmupDt = dt;
            const auto r = clock.Advance(dt);
            if (!warming)
            {
                maxSteps = std::max(maxSteps, r.steps);
                if (frame <= 1) stepsInFirstTwo += r.steps;
            }
            now += warming ? 0.080 : 1.0 / 60.0;
            tl.EndFrame(now);
        }
        Report("warmup_does_not_advance_game_time", warmupDt == 0.0);
        Report("warmup_first_frame_after_has_no_catchup_burst", maxSteps <= 1 && stepsInFirstTwo <= 1,
               "max=" + std::to_string(maxSteps));
        Report("warmup_game_time_matches_wall_after_warmup", std::fabs(clock.SimTime() - 120.0 / 60.0) < 2.0 / 60.0 + 1e-9);
        Report("warmup_ends_after_requested_frames", !tl.Warming());
    }
    {
        // 対照: ウォームアップなし（K=0）だと、frame 0 の 80 ms が次のフレームで 4〜5 ステップの追いつきになる（C3 の再現）。
        pacing::FixedStepClock clock;
        pacing::WarmupTimeline tl(0);
        double now = 0.0;
        int maxSteps = 0;
        for (int frame = 0; frame < 20; ++frame)
        {
            const auto r = clock.Advance(tl.BeginFrame(now));
            maxSteps = std::max(maxSteps, r.steps);
            now += frame == 0 ? 0.080 : 1.0 / 60.0;
            tl.EndFrame(now);
        }
        Report("no_warmup_reproduces_catchup_burst", maxSteps >= 4, "max=" + std::to_string(maxSteps));
        Report("warmup_zero_frames_is_never_warming", !pacing::WarmupTimeline(0).Warming());
        pacing::WarmupTimeline three(3);
        int warmFrames = 0;
        double t = 0.0;
        while (three.Warming()) { three.BeginFrame(t); t += 0.05; three.EndFrame(t); ++warmFrames; }
        Report("warmup_runs_exactly_k_frames", warmFrames == 3);
    }
    // ---- 自前の FPS 上限の待ち（C5）: 締め切り時刻の管理
    {
        pacing::FrameDeadline d;
        const double period = 1.0 / 60.0;
        const double t0 = d.Next(10.0, period);          // 最初の呼び出し: 基準を今にして 1 周期先
        const double t1 = d.Next(t0, period);            // 締め切りちょうどに来たら、さらに 1 周期先
        const double t2 = d.Next(t1 - 0.004, period);    // 早く来ても、締め切りは周期の等間隔
        Report("deadline_is_evenly_spaced", std::fabs(t0 - (10.0 + period)) < 1e-12 && std::fabs(t1 - t0 - period) < 1e-12 &&
               std::fabs(t2 - t1 - period) < 1e-12);
        const double late = d.Next(t2 + 0.5, period);    // 大きく遅れたら基準を取り直す（締め切りを連続で追いかけてバーストしない）
        Report("deadline_resets_after_a_long_stall", std::fabs(late - (t2 + 0.5 + period)) < 1e-12);
        Report("deadline_spin_start", std::fabs(pacing::SpinStartTime(5.0, 0.002) - 4.998) < 1e-12 &&
               pacing::SpinStartTime(5.0, 0.0) == 5.0);
    }
    Report("config_unknown_flag_is_not_consumed", [] {
        auto v = Argv({"--ortho", "7"});
        int i = 0;
        pacing::PacingConfig cfg;
        return !cfg.Parse(v[0], i, 2, const_cast<char**>(v.data())) && i == 0;
    }());

    std::cout << "SUMMARY failures=" << gFailures << "\n";
    return gFailures == 0 ? 0 : 1;
}
