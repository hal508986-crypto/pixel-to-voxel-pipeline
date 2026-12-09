#pragma once
// E5b-P: 製品の描画ループのフレームペーシング（純粋ロジック。raylib / GL に依存しない）。
//  - FixedStepClock : 固定時間刻みのシミュレーション時計。描画 FPS が変わってもゲーム時間が変わらない。
//  - Lerp / LerpAngleDeg : 前回と今回の状態の補間。
//  - PacingConfig : in-flight cap・FPS 上限・fence 実験フラグの CLI 解釈（既定 = 製品設定 cap 2 + 60 fps）。
// GL を呼ぶ側（fence の待ち）は envfx_bench.h の FrameLimiter。ここは単体テスト可能な部分だけを持つ。

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>

namespace pacing {

// ---------------------------------------------------------------- 固定時間刻み

struct FixedStepConfig {
    double step = 1.0 / 60.0;   // 1 ステップのゲーム時間（秒）
    int maxStepsPerFrame = 8;   // 1 描画フレームで進める固定更新の上限。8 × 1/60 s = 0.133 s（約 7.5 fps 未満で初めてゲーム時間が遅れる）
};

struct StepResult {
    int steps = 0;               // このフレームで実行する固定更新の回数
    double alpha = 0.0;          // 補間係数（余りの時間 / step。0 以上 1 未満）
    double droppedSeconds = 0.0; // 上限を超えて捨てた時間（秒。通常 0）
};

// 追いつき処理の方針: 溜まった時間が maxStepsPerFrame ステップ分を超えたら、超えた「整数ステップ分」を捨てる（時間を捨てる）。
// 端数（step 未満の位相）は残すので、捨てた直後も alpha は連続する。捨てた時間は DroppedSeconds() に積算し、呼び出し側が記録できる。
// 遅らせる方式（上限のまま溜め続ける）は、重い 1 ステップで 1 フレームの処理が増え続けるスパイラルになるので採らない。
class FixedStepClock {
public:
    explicit FixedStepClock(FixedStepConfig config = {}) : cfg(config) {}

    // 実時間 realDt（秒）を渡し、このフレームで進める固定更新の回数と補間係数を返す。負・NaN・inf は 0 として扱う。
    StepResult Advance(double realDt) {
        StepResult result;
        if (std::isfinite(realDt) && realDt > 0.0) acc += realDt;
        const double eps = 1e-9;
        long long due = static_cast<long long>(std::floor((acc + eps) / cfg.step));
        if (due < 0) due = 0;
        const long long run = std::min<long long>(due, cfg.maxStepsPerFrame);
        acc -= static_cast<double>(run) * cfg.step;
        if (due > run) {
            // 上限を超えた分は整数ステップ単位で捨てる（端数は残す）。
            const double before = acc;
            const long long whole = static_cast<long long>(std::floor((acc + eps) / cfg.step));
            acc -= static_cast<double>(whole) * cfg.step;
            result.droppedSeconds = before - acc;
            dropped += result.droppedSeconds;
        }
        acc = std::clamp(acc, 0.0, std::nextafter(cfg.step, 0.0));
        steps += run;
        result.steps = static_cast<int>(run);
        result.alpha = acc / cfg.step;
        return result;
    }

    long long TotalSteps() const { return steps; }
    double SimTime() const { return static_cast<double>(steps) * cfg.step; }  // 最新のシミュレーション状態の時刻
    double Alpha() const { return acc / cfg.step; }
    double Step() const { return cfg.step; }
    double DroppedSeconds() const { return dropped; }
    // 連続値（EnvFX の共有時刻・リグのアニメ時刻・宝箱の時刻）に渡す、補間後の表示時刻。
    // 補間 lerp(前回, 今回, alpha) が表す時刻 = SimTime - step + alpha * step と一致させる（位置とアニメが同じ時刻を指す）。
    // 補間のために表示は最大 1 ステップ（60 Hz で 16.7 ms）遅れる。0 未満にはならない。
    double DisplayTime() const { return std::max(0.0, SimTime() + acc - cfg.step); }

private:
    FixedStepConfig cfg;
    double acc = 0.0, dropped = 0.0;
    long long steps = 0;
};

// ---------------------------------------------------------------- ウォームアップ（E5b-P 検品 C3）

// 描画ループの最初の K フレームを「ウォームアップ」として扱うタイムライン。
// ウォームアップ中は固定刻みの時計に dt = 0 を渡す（ゲーム時間を進めない）。終わった時点で基準時刻を取り直すので、
// 初回描画の長いフレーム（シェーダー・バッファの初回使用で 76〜88 ms）が、続くフレームの「追いつき」にならない。
// 判定の統計はウォームアップの後の全フレームから数える（除外ではなく、費用をロード処理へ移す）。
class WarmupTimeline {
public:
    explicit WarmupTimeline(int frames) : left(std::max(0, frames)) {}
    bool Warming() const { return left > 0; }
    int FramesLeft() const { return left; }
    // フレーム先頭で呼ぶ。固定刻みの時計に渡す実時間 dt（秒）を返す。ウォームアップ中は 0。
    double BeginFrame(double nowSec) {
        const double dt = (Warming() || !started) ? 0.0 : std::max(0.0, nowSec - last);
        started = true;
        last = nowSec;
        return dt;
    }
    // フレーム末尾（スワップと fence の待ちの後）に呼ぶ。最後のウォームアップフレームでは基準時刻を取り直す。
    void EndFrame(double nowSec) {
        if (left > 0 && --left == 0) last = nowSec;
    }

private:
    int left;
    bool started = false;
    double last = 0.0;
};

// ---------------------------------------------------------------- 自前の FPS 上限の待ち（E5b-P C5 の実験）

// フレームの終了時刻の締め切り。1 周期ごとの等間隔で進める。大きく遅れたら基準を取り直す（締め切りを連続で追って
// バーストしない）。最初の呼び出しでは、今を基準にして 1 周期先を返す。
class FrameDeadline {
public:
    double Next(double nowSec, double periodSec) {
        double deadline = initialized ? last + periodSec : nowSec + periodSec;
        if (initialized && nowSec > deadline + periodSec) deadline = nowSec + periodSec;
        initialized = true;
        last = deadline;
        return deadline;
    }

private:
    bool initialized = false;
    double last = 0.0;
};

// 締め切りの手前 spinSec からスピンに入る時刻。それまではスリープする。spinSec = 0 なら全部スリープ。
inline double SpinStartTime(double deadlineSec, double spinSec) { return deadlineSec - std::max(0.0, spinSec); }

inline float Lerp(float a, float b, float t) { return a + (b - a) * t; }

// 角度（度）の最短経路での補間。結果は a を基準にした連続値（±360 の巻き戻りは呼び出し側で扱う）。
inline float LerpAngleDeg(float a, float b, float t) {
    float delta = std::fmod(b - a, 360.0f);
    if (delta > 180.0f) delta -= 360.0f;
    else if (delta < -180.0f) delta += 360.0f;
    return a + delta * t;
}

// ---------------------------------------------------------------- ペーシング設定

enum class FencePos { After, Before };            // fence を置く位置: SwapBuffers の後（E5b-0 の既定）／前
enum class FenceWait { Block, Spin, Poll };       // 待ち方: glClientWaitSync でブロック（既定）／タイムアウト 0 のスピン／スリープ付きポーリング
// Product    : 製品の既定。in-flight cap 2・60fps・固定時間刻み＋補間。
// Legacy     : E5b-P 以前の既定の対話ループ。60fps 上限・fence なし・可変 dt（固定刻みも補間も使わない）。
// Uncapped   : 上限なし・fence なし（旧 U キーで上限を外した状態）。固定時間刻みは使う。
enum class Preset { Product, Legacy, Uncapped };

struct PacingConfig {
    Preset preset = Preset::Product;
    std::optional<int> inflightOverride, fpsOverride;
    std::optional<FencePos> fencePosOverride;
    std::optional<FenceWait> fenceWaitOverride;
    std::optional<int> warmupOverride;        // ウォームアップのフレーム数（描画ループの前。ゲーム時間を進めない）
    std::optional<int> fpsSpinMs;             // 指定すると自前の FPS 上限の待ち（最後の N ms をスピン）。未指定は raylib の SetTargetFPS
    bool graph = false;                       // FPS とフレーム時間のグラフを HUD に出す
    int reportFrames = 0;                     // >0 で、そのフレーム数を描画して終了し、トレースを書く（計測用）
    std::filesystem::path reportPath;         // トレース CSV（フレームごとの記録。E5b-0 のベンチと同じ列）

    // 製品の既定 = in-flight cap 2 + 60 fps。legacy = 旧既定（60fps・fence なし・可変 dt）。uncapped = 上限なし・fence なし。
    int ResolvedInflight() const { return inflightOverride.value_or(preset == Preset::Product ? 2 : 0); }
    int ResolvedFpsCap() const { return fpsOverride.value_or(preset == Preset::Uncapped ? 0 : 60); }
    bool VariableDt() const { return preset == Preset::Legacy; }
    // ウォームアップ: 初回描画の長いフレーム（76〜88 ms）を、描画ループの前へ移す（既定の根拠は E5b-P レポート）。
    static constexpr int kDefaultWarmupFrames = 12;
    int ResolvedWarmupFrames() const { return warmupOverride.value_or(kDefaultWarmupFrames); }
    bool OwnFpsWait() const { return fpsSpinMs.has_value(); }
    // fence の位置: 既定は製品もベンチも「スワップの前」（N3: スワップの後に置くと、GPU が 16.67 ms に近い・超えるシーンで
    // 完了報告が 1 GPU フレーム分遅れ、フレームが約 2 倍の長さになる。前に置くと消える）。E5b-P 検品 N3 の A/B で、
    // 前でもゲート 1・2 の値は変わらないことを確かめた。E5b-0 の旧来の位置は --fence-pos after で選べる。
    FencePos ProductFencePos() const { return fencePosOverride.value_or(FencePos::Before); }
    FencePos BenchFencePos() const { return fencePosOverride.value_or(FencePos::Before); }
    FenceWait ResolvedFenceWait() const { return fenceWaitOverride.value_or(FenceWait::Block); }

    // envfx::Options::Parse と同じ形式。解釈したら true（i は消費した値の位置へ進む）。不正な値は std::invalid_argument。
    bool Parse(const std::string& flag, int& i, int argc, char** argv) {
        auto value = [&]() -> std::string_view {
            if (++i >= argc || std::string_view(argv[i]).substr(0, 2) == "--")
                throw std::invalid_argument(flag + " requires a value");
            return argv[i];
        };
        const auto invalid = [&]() { return std::invalid_argument("invalid value for " + flag); };
        const auto number = [&](int maxValue) {
            const auto input = value();
            int n = 0;
            const auto parsed = std::from_chars(input.data(), input.data() + input.size(), n);
            if (parsed.ec != std::errc{} || parsed.ptr != input.data() + input.size() || n < 0 || n > maxValue) throw invalid();
            return n;
        };
        if (flag == "--pacing") {
            const auto input = value();
            if (input == "product") preset = Preset::Product;
            else if (input == "legacy") preset = Preset::Legacy;
            else if (input == "uncapped") preset = Preset::Uncapped;
            else throw invalid();
        } else if (flag == "--max-inflight") inflightOverride = number(3);
        else if (flag == "--fps-cap") fpsOverride = number(1000);
        else if (flag == "--fence-pos") {
            const auto input = value();
            if (input == "after") fencePosOverride = FencePos::After;
            else if (input == "before") fencePosOverride = FencePos::Before;
            else throw invalid();
        } else if (flag == "--fence-wait") {
            const auto input = value();
            if (input == "block") fenceWaitOverride = FenceWait::Block;
            else if (input == "spin") fenceWaitOverride = FenceWait::Spin;
            else if (input == "poll") fenceWaitOverride = FenceWait::Poll;
            else throw invalid();
        } else if (flag == "--warmup-frames") warmupOverride = number(1000);
        else if (flag == "--fps-spin-ms") fpsSpinMs = number(16);
        else if (flag == "--pace-graph") graph = true;
        else if (flag == "--pace-frames") {
            reportFrames = number(10'000'000);
            if (reportFrames == 0) throw invalid();
        } else if (flag == "--pace-report") reportPath = value();
        else return false;
        return true;
    }
};

}  // namespace pacing
