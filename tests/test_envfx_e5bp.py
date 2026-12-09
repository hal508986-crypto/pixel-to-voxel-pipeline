"""E5b-P（製品の描画ループのペーシング）の単体テスト。

- C++ の純粋ロジック（固定時間刻みのクロック・補間・ペーシング設定）: viewer/tests/frame_pacing_test.cpp を cl でビルドして実行する。
- Python の集計（ストレス試験の停止判定・46 ms の群れ・3 本立てゲート・CPU 費用の切り分け）。
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import envfx_pacing_stats as pace

CPP_TEST = ROOT / "viewer/tests/frame_pacing_test.cpp"
BUILD_PS1 = ROOT / "viewer/build_frame_pacing_test.ps1"
BUILD_DIR = ROOT / "outputs/envfx/e5bp/build"


# ---------------------------------------------------------------- C++ の単体テスト

def _cpp_names():
    return re.findall(r'Report\("([a-z0-9_]+)"', CPP_TEST.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cpp_results():
    """テスト exe をビルドして実行し、{テスト名: PASS|FAIL} を返す。MSVC が無ければ skip。"""
    header = ROOT / "viewer/src/frame_pacing.h"
    if not header.is_file():
        pytest.fail("viewer/src/frame_pacing.h がまだ無い（Red）")
    build = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BUILD_PS1)],
                           capture_output=True, text=True, timeout=300)
    if build.returncode != 0:
        if "MSVC x64 was not found" in build.stdout + build.stderr or "vswhere" in build.stdout + build.stderr:
            pytest.skip("MSVC が無いので C++ の単体テストを飛ばす")
        pytest.fail(f"ビルド失敗:\n{build.stdout}\n{build.stderr}")
    run = subprocess.run([str(BUILD_DIR / "frame_pacing_test.exe")], capture_output=True, text=True, timeout=120)
    results = dict(re.findall(r"^TEST (\S+) (PASS|FAIL)", run.stdout, re.MULTILINE))
    results["__stdout__"] = run.stdout
    results["__returncode__"] = run.returncode
    return results


@pytest.mark.parametrize("name", _cpp_names())
def test_cpp_frame_pacing(cpp_results, name):
    assert cpp_results.get(name) == "PASS", cpp_results["__stdout__"]


def test_cpp_suite_exits_zero(cpp_results):
    assert cpp_results["__returncode__"] == 0, cpp_results["__stdout__"]


def test_cpp_suite_has_the_required_coverage():
    names = set(_cpp_names())
    required = {"game_time_is_independent_of_render_fps", "catchup_is_capped_and_excess_time_is_dropped",
                "config_default_is_product_cap2_60fps", "config_legacy_is_old_default_60fps_nofence_variable_dt", "config_override_is_order_independent",
                "config_uncapped_is_unbounded_fixed_step", "config_fence_defaults_both_before", "warmup_does_not_advance_game_time",
                "warmup_first_frame_after_has_no_catchup_burst", "no_warmup_reproduces_catchup_burst", "deadline_is_evenly_spaced",
                "display_time_is_monotonic", "alpha_always_in_unit_interval", "no_death_spiral_after_a_stall"}
    assert required <= names


# ---------------------------------------------------------------- ストレス試験の停止判定

def test_stop_is_over_2_5x_gpu_p50_or_over_100ms():
    # GPU p50 が 23 ms なら、しきい値は 57.5 ms。
    assert pace.is_stop(60.0, 23.0)
    assert not pace.is_stop(46.0, 23.0)
    # GPU が小さくても 100 ms 超は停止。
    assert pace.is_stop(101.0, 40.0)
    assert not pace.is_stop(99.0, 40.0)
    # 境界は「超える」。
    assert not pace.is_stop(57.5, 23.0)


def test_stop_count_counts_frames():
    frames = [24.0] * 100 + [46.0] * 5 + [120.0] * 2
    assert pace.stop_count(frames, 23.0) == 2


# ---------------------------------------------------------------- 46 ms の群れ（停止判定とは別に数える）

def test_cluster_counts_double_length_frames_separately_from_stops():
    frames = [23.0] * 50 + [46.0] * 6 + [23.0] * 40 + [120.0]
    report = pace.cluster_report(frames, pace.expected_frame_ms(23.0, 60))
    assert report["count"] == 7          # 46 ms が 6 回と 120 ms が 1 回（どちらも期待長の 1.8 倍以上）
    assert pace.stop_count(frames, 23.0) == 1  # 停止判定は 120 ms の 1 回だけ。46 ms は停止ではない
    assert report["first"] == 50 and report["last"] == len(frames) - 1


def test_cluster_expected_length_is_max_of_gpu_and_fps_cap():
    assert pace.expected_frame_ms(8.0, 60) == pytest.approx(1000.0 / 60)
    assert pace.expected_frame_ms(23.0, 60) == 23.0
    assert pace.expected_frame_ms(23.0, 0) == 23.0
    assert pace.expected_frame_ms(5.0, 0) == 5.0


def test_cluster_is_zero_for_a_clean_trace_and_ignores_normal_jitter():
    frames = [16.6, 16.9, 17.1, 16.7, 17.4] * 100
    assert pace.cluster_report(frames, pace.expected_frame_ms(8.0, 60))["count"] == 0


def test_cluster_threshold_boundary_is_inclusive_at_1_8x():
    expected = 20.0
    assert pace.cluster_report([36.0], expected)["count"] == 1
    assert pace.cluster_report([35.9], expected)["count"] == 0


def test_stress_report_has_both_counts():
    frames = [23.0] * 100 + [46.0] * 3
    report = pace.stress_report(frames, 23.0, 60)
    assert report["stops"] == 0 and report["cluster"]["count"] == 3


# ---------------------------------------------------------------- 3 本立てゲート

def test_gate2_uses_60_frame_windows_and_all_frames():
    # 4 フレーム周期（28/5/10/14 ms）でも 60 フレーム窓なら平均 14.25 ms。窓が周期の公倍数なので揺れが消える。
    frames = [28.0, 5.0, 10.0, 14.0] * 150
    result = pace.gate2(frames)
    assert result["window"] == 60
    assert result["window_mean_p95"] == pytest.approx(14.25)
    assert result["passed"]
    assert result["windows"] == 10


def test_gate2_fails_when_throughput_is_short():
    assert not pace.gate2([16.0] * 600)["passed"]


def test_gate2_needs_a_full_window():
    assert pace.gate2([10.0] * 59)["window_mean_p95"] is None
    assert not pace.gate2([10.0] * 59)["passed"]


def test_gate3_requires_p99_and_zero_over_33ms():
    ok = pace.gate3([16.67] * 990 + [17.4] * 10)
    assert ok["passed"] and ok["over_33ms"] == 0
    stall = pace.gate3([16.67] * 999 + [33.4])
    assert not stall["passed"] and stall["over_33ms"] == 1
    slow = pace.gate3([16.67] * 90 + [18.0] * 10)
    assert not slow["passed"]  # p99 が 17.5 を超える
    assert not pace.gate3([])["passed"]


def test_gate1_needs_both_gpu_time_and_gpu_period():
    assert pace.gate1(13.8, 14.1, 14.8, 15.5)["passed"]
    assert not pace.gate1(13.8, 14.1, 15.2, 15.5)["passed"]   # 周期 p95 が超える
    assert not pace.gate1(13.8, 16.9, 14.8, 15.5)["passed"]   # GPU p99 が超える


# ---------------------------------------------------------------- トレースからの集計（先頭フレームを除外しない）

def _row(frame, frame_ms, gpu_ms=8.0, cpu=2.0, sync=1.0, inflight=2, t0=None):
    return dict(frame=frame, keep=1, block=0, seg=0, cond="A", frame_ms=frame_ms, gpu_ms=gpu_ms, inflight=inflight,
                cpu_collect=cpu / 6, cpu_wind=cpu / 6, cpu_sim=cpu / 6, cpu_shadow=cpu / 6, cpu_main=cpu / 6,
                cpu_cull=0.0, cpu_vbo=0.0, cpu_post=cpu / 6, cpu_swap=0.5, cpu_sync=sync,
                gpu_t0_ms=(t0 if t0 is not None else frame * 16.67))


def test_run_summary_includes_the_startup_frames_by_default():
    rows = [_row(i, 46.0 if i < 5 else 16.67) for i in range(600)]
    summary = pace.run_summary(rows, 60, gpu_p50=8.0)
    assert summary["gate3"]["over_33ms"] == 5      # 起動直後の 46 ms を数える
    assert summary["stress"]["cluster"]["count"] == 5
    assert pace.run_summary(rows, 60, gpu_p50=8.0, skip=5)["gate3"]["over_33ms"] == 0


def test_run_summary_reports_measured_duration_and_frames():
    rows = [_row(i, 16.67) for i in range(300)]
    summary = pace.run_summary(rows, 60, gpu_p50=8.0)
    assert summary["frames"] == 300
    assert summary["duration_s"] == pytest.approx(300 * 16.67 / 1000.0)


def test_display_latency_is_queue_depth_times_frame_time():
    assert pace.display_latency_estimate(16.67, 2.0) == pytest.approx(3 * 16.67)
    assert pace.display_latency_estimate(16.67, 3.0) > pace.display_latency_estimate(16.67, 2.0)


# ---------------------------------------------------------------- CPU 費用の切り分け

def test_cpu_cost_split_separates_pure_and_product_and_reports_inflation():
    pure = [_row(i, 16.0, cpu=3.0) for i in range(100)]
    product = [_row(i, 16.0, cpu=3.0) for i in range(95)] + [_row(i, 16.0, cpu=12.0) for i in range(95, 100)]
    split = pace.cpu_cost_split(pure, product)
    assert split["pure"]["p99"] == pytest.approx(3.0)
    assert split["product"]["p99"] == pytest.approx(12.0)
    assert split["inflation"]["p99"] == pytest.approx(9.0)
    assert split["inflation"]["p50"] == pytest.approx(0.0)


# ---------------------------------------------------------------- C4: 汚染された計測の無効判定

def _run(frame_ms, gpu_ms, swap_ms, n=200):
    rows = [_row(i, frame_ms, gpu_ms=gpu_ms) for i in range(n)]
    for r in rows:
        r["cpu_swap"] = swap_ms
    return rows


def test_validity_flags_a_run_stuck_to_the_29hz_display():
    # 汚染: 60fps 上限なのに frame p50 が約 30 ms、GPU p50 は 18 ms に伸び、cpu_swap が 24 ms（検品 C4 の実測と同じ形）。
    verdict = pace.run_validity(_run(30.2, 18.0, 24.0), fps_cap=60, swap_interval=0)
    assert not verdict["valid"] and verdict["reasons"]


def test_validity_accepts_a_healthy_capped_run():
    assert pace.run_validity(_run(16.7, 12.0, 13.8), fps_cap=60, swap_interval=0)["valid"]


def test_validity_accepts_a_gpu_bound_run_whose_frame_p50_exceeds_17_5ms():
    # 木 900 本は GPU 律速（frame p50 25 ms ≒ GPU p50 24 ms）。正当な値なので無効にしてはいけない。
    assert pace.run_validity(_run(25.4, 24.3, 1.3), fps_cap=60, swap_interval=0)["valid"]
    assert pace.run_validity(_run(25.0, 24.0, 0.4), fps_cap=0, swap_interval=0)["valid"]


def test_validity_uncapped_run_is_invalid_when_frame_p50_is_long_but_gpu_is_not():
    assert not pace.run_validity(_run(30.0, 12.0, 20.0), fps_cap=0, swap_interval=0)["valid"]
    assert not pace.run_validity(_run(12.0, 11.0, 6.0), fps_cap=0, swap_interval=0)["valid"]   # 上限なしなのに swap が 6 ms ブロック
    assert pace.run_validity(_run(12.0, 11.0, 0.7), fps_cap=0, swap_interval=0)["valid"]


def test_validity_requires_swap_interval_zero_when_it_is_known():
    assert not pace.run_validity(_run(16.7, 12.0, 13.8), fps_cap=60, swap_interval=1)["valid"]
    assert pace.run_validity(_run(16.7, 12.0, 13.8), fps_cap=60, swap_interval=None)["valid"]   # 取得できない場合は判定しない


def test_validity_low_fps_cap_overshoot_is_not_contamination():
    # 10 fps 上限の frame p50 108 ms（周期 100 ms の +8%）は、待ちの誤差で正当。
    assert pace.run_validity(_run(108.4, 19.4, 104.0), fps_cap=10, swap_interval=0)["valid"]


def test_validity_capped_run_stuck_on_a_gpu_heavy_scene_is_invalid_via_cpu_swap():
    # C4-a: GPU p50 が約 23 ms を超えるシーンでは frame p50 の閾値（GPU p50 × 1.3）が 30 ms を上回り、張り付き（frame p50 約 30 ms）を見逃す。
    # 上限ありでも「cpu_swap p50 > 周期 × 1.15」を OR 条件にして拾う。正当な GPU 律速（swap 1.3 ms）・正常な 60 fps（swap 13.8 ms）・10 fps（swap 104 ms）は有効のまま。
    stuck = pace.run_validity(_run(30.0, 24.5, 25.0), fps_cap=60, swap_interval=0)
    assert not stuck["valid"] and any("cpu_swap" in reason for reason in stuck["reasons"])
    assert pace.run_validity(_run(25.4, 24.3, 1.3), fps_cap=60, swap_interval=0)["valid"]
    assert pace.run_validity(_run(16.7, 12.0, 13.8), fps_cap=60, swap_interval=0)["valid"]
    assert pace.run_validity(_run(108.4, 19.4, 104.0), fps_cap=10, swap_interval=0)["valid"]


def test_validity_reports_the_measured_values():
    verdict = pace.run_validity(_run(30.2, 18.0, 24.0), fps_cap=60, swap_interval=0)
    assert verdict["frame_p50"] == pytest.approx(30.2) and verdict["swap_p50"] == pytest.approx(24.0)
    assert verdict["swap_interval"] == 0


_E5BP = ROOT / "outputs/envfx/e5bp"


def _verdict_from_trace(path, fps_cap):
    import envfx_bench_stats as stats
    rows = [r for r in stats.load_trace(path) if int(r["keep"])]
    return pace.run_validity(rows, fps_cap=fps_cap, swap_interval=0)


@pytest.mark.skipif(not (_E5BP / "contaminated_run1/cpu").is_dir(), reason="実測データ（gitignore 対象）が無い")
def test_validity_on_the_recorded_contaminated_runs():
    # 29 Hz に張り付いた実行（検品 C4）は無効、取り直した正常な実行は有効。
    for name in ("combo_o16_product_cap2_fps60_r1", "combo_o16_pure_inflight0_fps60_r1"):
        assert not _verdict_from_trace(_E5BP / f"contaminated_run1/cpu/{name}.csv", 60)["valid"], name
    assert _verdict_from_trace(_E5BP / "contaminated_run2/cpu/combo_o16_product_cap2_fps60_r1.csv", 60)["valid"]
    assert _verdict_from_trace(_E5BP / "n3/trees900_before_block_cap2_r1.csv", 60)["valid"]       # GPU 律速でも有効
    assert _verdict_from_trace(_E5BP / "gates_product/field60_o23_product_r1.csv", 60)["valid"]
    assert _verdict_from_trace(_E5BP / "gates_bench/combo_o23_g12_r1.csv", 0)["valid"]            # ゲート 1 の外れ値は C4 では拾えない（CPU 側の停止）


# ---------------------------------------------------------------- C3 結合: 固定刻みとウォームアップを、実行した結果の JSON / CSV で照合する

_VIEWER = ROOT / "viewer/build/quarter_viewer.exe"


def _integration_exe():
    import os
    path = Path(os.environ.get("E5BP_VIEWER", _VIEWER))
    return path if path.is_file() else None


def _scene_file():
    import run_envfx_e5bp_bench as runner
    path = runner.SCENE_DIR / f"{runner.b0.SCENE_FILES['field30']}.scene"
    return path if path.is_file() else None


@pytest.mark.skipif(_integration_exe() is None or _scene_file() is None, reason="viewer exe かシーンが無い")
@pytest.mark.parametrize("fps", [30, 60])
def test_integration_fixed_step_and_warmup_in_a_real_run(tmp_path, fps):
    import json
    import envfx_bench_stats as stats
    import run_envfx_e5bp_bench as runner
    runner.EXE["path"] = _integration_exe()
    frames = 150 if fps == 30 else 300
    info, rows, _ = runner.run_scene("field30", 16, f"integ_fps{fps}", tmp_path, inflight=2, fps=fps, frames=frames)
    steps = [int(r["steps"]) for r in rows]
    # ウォームアップ: ゲーム時間はウォームアップの間は進まず、描画ループの最初の 2 フレームの追いつきも ≤ 1 ステップ。
    assert info["warmup_frames"] >= 1 and info["warmup_total_ms"] > 0
    nominal = -(-60 // fps)   # 60 fps なら 1 ステップ、30 fps なら 2 ステップ / フレーム
    assert sum(steps[:2]) <= 1, steps[:10]               # 描画ループの最初の 2 フレームに追いつきの塊が無い（C3）
    assert max(steps) <= nominal + 1, steps[:10]         # 通常のばらつき（+1 ステップ）の範囲
    # JSON の sim_steps は、描画ループ中のステップの総和と一致する（ウォームアップ中に進んでいない）。
    assert info["sim_steps"] == sum(steps)
    assert info["sim_time_s"] == pytest.approx(info["sim_steps"] / 60.0, rel=1e-6)
    # ゲーム時間は実時間に追従する（±3%）。捨てた時間は 0。
    assert info["sim_to_wall_ratio"] == pytest.approx(1.0, abs=0.03)
    assert info["dropped_s"] == 0
    # 描画ループ開始後の frame 0 が、ウォームアップの外にある（frame 0 に初回描画の長さが残っていない）。
    assert float(rows[0]["frame_ms"]) < 40.0
    config = info["pace_config"]
    assert config["swap_interval"] == 0 and config["preset"] == "product"
