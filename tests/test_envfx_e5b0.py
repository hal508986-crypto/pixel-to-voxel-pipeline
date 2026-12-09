"""E5b-0 計測基盤（ブロック統計・パス別 GPU 時間の整合・メタデータ）の単体テスト。"""

import json
import math
from pathlib import Path
import re
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import envfx_bench_stats as stats


# ---------------------------------------------------------------- 百分位（C++ の hd2d::percentile と同じ最近傍順位法）

def test_percentile_nearest_rank_matches_cpp():
    values = list(range(1, 101))  # 1..100
    assert stats.percentile(values, 50) == 50
    assert stats.percentile(values, 95) == 95
    assert stats.percentile(values, 99) == 99
    assert stats.percentile([3.0], 99) == 3.0
    assert stats.percentile([], 95) == 0.0


def test_frame_stats_low1_and_max():
    result = stats.frame_stats([10.0] * 98 + [100.0, 200.0])
    assert result["max"] == 200.0
    # 1% low は遅い順の上位 1%（最低 1 フレーム）の平均の逆数。
    assert result["low1_fps"] == pytest.approx(1000.0 / 200.0)
    assert result["samples"] == 100


def test_max_consecutive_over_counts_longest_run():
    assert stats.max_consecutive_over([1, 20, 20, 1, 20, 20, 20, 1], 16.67) == 3
    assert stats.max_consecutive_over([1, 2, 3], 16.67) == 0


# ---------------------------------------------------------------- ABBA / BAAB の並び

def test_abba_schedule_alternates_abba_and_baab():
    blocks = stats.abba_schedule(4)
    assert blocks == [("A", "B", "B", "A"), ("B", "A", "A", "B"),
                      ("A", "B", "B", "A"), ("B", "A", "A", "B")]


def test_abba_schedule_is_balanced():
    flat = [c for block in stats.abba_schedule(10) for c in block]
    assert flat.count("A") == flat.count("B") == 20
    # 隣り合う区間は、ブロック境界を除いて A→B か B→A に限られ、同じ条件が 3 連続しない。
    assert all(not (flat[i] == flat[i + 1] == flat[i + 2]) for i in range(len(flat) - 2))


def test_abba_schedule_rejects_non_positive():
    with pytest.raises(ValueError):
        stats.abba_schedule(0)


# ---------------------------------------------------------------- ブロック単位のブートストラップ

def make_rows(block_diffs, frames=40, base=7.0, discard=5):
    """ブロックごとに指定した差だけ B を遅くした合成トレースを作る（ABBA/BAAB の並び）。"""
    rows, frame = [], 0
    for block, order in enumerate(stats.abba_schedule(len(block_diffs))):
        for seg, cond in enumerate(order):
            for i in range(frames):
                value = base + (block_diffs[block] if cond == "B" else 0.0) + (0.001 * (i % 7))
                rows.append(dict(frame=frame, block=block, seg=seg, cond=cond, keep=int(i >= discard),
                                 gpu_ms=value, frame_ms=value + 1.0))
                frame += 1
    return rows


def test_block_pair_diffs_discard_and_pairing():
    rows = make_rows([0.30, 0.50, 0.40])
    diffs = stats.block_pair_diffs(rows, "gpu_ms", "p95")
    assert len(diffs) == 3
    assert diffs == pytest.approx([0.30, 0.50, 0.40], abs=1e-9)


def test_block_pair_diffs_ignores_discarded_frames():
    rows = make_rows([0.2, 0.2])
    for row in rows:
        if not row["keep"]:
            row["gpu_ms"] = 1000.0  # 切り替え直後の外れ値は無視される
    diffs = stats.block_pair_diffs(rows, "gpu_ms", "p95")
    assert diffs == pytest.approx([0.2, 0.2], abs=1e-9)


def test_bootstrap_ci_is_deterministic_and_contains_mean():
    diffs = [0.30, 0.50, 0.40, 0.35, 0.45, 0.42, 0.38, 0.41, 0.39, 0.44]
    first = stats.bootstrap_ci(diffs, seed=7)
    second = stats.bootstrap_ci(diffs, seed=7)
    assert first == second
    assert first["low"] <= first["mean"] <= first["high"]
    assert first["mean"] == pytest.approx(sum(diffs) / len(diffs))
    assert first["blocks"] == 10


def test_bootstrap_ci_zero_variance_collapses():
    result = stats.bootstrap_ci([0.25] * 8, seed=1)
    assert result["low"] == result["high"] == pytest.approx(0.25)


def noisy_diffs(effect, blocks=10, noise=0.05, seed=5):
    """系統差 effect に、ブロックごとのノイズ（平均 0）を足した対応差。"""
    import random
    rng = random.Random(seed)
    values = [rng.gauss(0.0, noise) for _ in range(blocks)]
    centre = sum(values) / blocks
    return [effect + v - centre + 0.01 for v in values]  # 標本平均は effect + 0.01


def test_aa_ci_contains_zero_with_noise_and_no_effect():
    # A/A: 系統差なし・ノイズあり。両方の区間が 0 を含む（偽陽性にならない）。
    diffs = noisy_diffs(0.0)
    assert stats.bootstrap_ci(diffs, seed=3)["low"] <= 0.0 <= stats.bootstrap_ci(diffs, seed=3)["high"]
    interval = stats.t_ci(diffs)
    assert interval["low"] <= 0.0 <= interval["high"]


def test_positive_control_ci_excludes_zero_when_effect_present():
    # 陽性対照（検出力の確認）: 差 0.2 を入れたら、どちらの区間も 0 を含まない。陰性対照は上の A/A。
    diffs = noisy_diffs(0.2)
    assert stats.bootstrap_ci(diffs, seed=3)["low"] > 0.0
    assert stats.t_ci(diffs)["low"] > 0.0


def test_t_ci_matches_hand_calculation():
    diffs = [0.30, 0.50, 0.40, 0.35, 0.45, 0.42, 0.38, 0.41, 0.39, 0.44]
    interval = stats.t_ci(diffs)
    half = 2.262 * stats.stdev(diffs) / math.sqrt(10)  # t(0.975, df=9) = 2.262
    assert interval["mean"] == pytest.approx(0.404)
    assert interval["low"] == pytest.approx(0.404 - half, abs=1e-9)
    assert interval["high"] == pytest.approx(0.404 + half, abs=1e-9)
    assert interval["blocks"] == 10


def test_t_ci_is_wider_than_bootstrap_for_few_blocks():
    # ブロック数が少ないとき、パーセンタイル・ブートストラップは楽観的（狭い）。t 区間を正とする根拠。
    diffs = [0.30, 0.50, 0.40, 0.35, 0.45, 0.42, 0.38, 0.41, 0.39, 0.44]
    boot = stats.bootstrap_ci(diffs, seed=1)
    interval = stats.t_ci(diffs)
    assert interval["high"] - interval["low"] > boot["high"] - boot["low"]


def test_t_ci_needs_two_blocks():
    with pytest.raises(ValueError):
        stats.t_ci([0.1])


def test_required_blocks_from_paired_variance():
    diffs = [0.30, 0.50, 0.40, 0.35, 0.45, 0.42, 0.38, 0.41, 0.39, 0.44]
    sd = stats.stdev(diffs)
    needed = stats.required_blocks(diffs, half_width=0.05)
    # n >= (t * sd / h)^2。t は自由度で変わるので、正規近似 1.96 より小さくならないこと。
    assert needed >= math.ceil((1.96 * sd / 0.05) ** 2)
    assert stats.required_blocks(diffs, half_width=0.5) < needed


# ---------------------------------------------------------------- パス別と全体の整合（±5%）

PASSES = ("shadow", "terrain", "vegetation", "units", "vfx", "post", "final", "outline_mask", "outline_filter")


def pass_rows(total=7.0, scale=1.0, frames=20):
    share = dict(shadow=0.15, terrain=0.35, vegetation=0.15, units=0.05, vfx=0.02, post=0.2, final=0.08,
                 outline_mask=0.0, outline_filter=0.0)
    return [dict(gpu_ms=total, **{f"pass_{name}_ms": total * ratio * scale for name, ratio in share.items()})
            for _ in range(frames)]


def test_pass_consistency_accepts_within_five_percent():
    result = stats.check_pass_consistency(pass_rows(scale=1.03))
    assert result["ok"] and result["ratio"] == pytest.approx(1.03)


def test_pass_consistency_rejects_outside_five_percent():
    assert not stats.check_pass_consistency(pass_rows(scale=0.90))["ok"]
    assert not stats.check_pass_consistency(pass_rows(scale=1.08))["ok"]


def test_pass_consistency_requires_all_pass_columns():
    rows = pass_rows()
    del rows[0]["pass_vfx_ms"]
    with pytest.raises(KeyError):
        stats.check_pass_consistency(rows)


HEADER = Path(__file__).resolve().parents[1] / "viewer/src/envfx_bench.h"


def test_pass_names_match_cpp_header():
    # C++ の PassNames（トレース CSV の列名の元）と Python の PASS_NAMES は、同じ名前・同じ順序でなければならない。
    text = HEADER.read_text(encoding="utf-8")
    block = re.search(r"PassNames\[PassCount\]\s*=\s*\{([^}]*)\}", text).group(1)
    assert tuple(re.findall(r'"([a-z_]+)"', block)) == tuple(stats.PASS_NAMES)
    ids = re.search(r"enum PassId\s*\{([^}]*)\}", text).group(1)
    assert len(re.findall(r"Pass[A-Za-z]+", ids)) - 1 == len(stats.PASS_NAMES)  # PassCount を除く


# ---------------------------------------------------------------- メタデータ

def complete_metadata():
    return {key: "x" for key in stats.REQUIRED_METADATA_KEYS}


def test_metadata_required_keys():
    required = {"gl_vendor", "gl_renderer", "gl_version", "driver_version", "cpu", "ram_gb", "power_plan",
                "resolution", "vsync", "fps_limit", "dgpu_inference", "timestamp_bits"}
    assert required <= set(stats.REQUIRED_METADATA_KEYS)


def test_validate_metadata_reports_missing_keys():
    meta = complete_metadata()
    del meta["power_plan"]
    del meta["gl_renderer"]
    with pytest.raises(ValueError) as error:
        stats.validate_metadata(meta)
    assert "power_plan" in str(error.value) and "gl_renderer" in str(error.value)
    stats.validate_metadata(complete_metadata())


def test_default_dgpu_inference_is_none():
    meta = stats.collect_metadata(gl={"gl_vendor": "v", "gl_renderer": "r", "gl_version": "3.3",
                                      "timestamp_bits": 36, "resolution": "1280x720",
                                      "vsync": 0, "fps_limit": 0})
    assert meta["dgpu_inference"] == "none"
    stats.validate_metadata(meta)


# ---------------------------------------------------------------- 計測用シーン（60×60・複合）

import envfx_e5b0_scenes as scenes


FIELD_LINES = [
    "outputs/srpg_terrain/glb/tile_grass_plain.glb 0.000 0.000 0.000 90.0 1.000 0 0 0.000\n",
    "outputs/envfx/foliage_glb/envfx_tree_pine.glb 3.000 0.000 4.000 0.0 1.000 0 0 0.000 envfx=envfx_tree_pine\n",
    "outputs/srpg_field_30x30/glb/ibuki_v2.glb 14.500 0.000 14.500 180.0 1.000 0 0 0.000\n",
]


def test_tile_field_2x2_keeps_density_and_single_hero():
    lines = scenes.tile_field(["# header\n"] + FIELD_LINES, copies=2, pitch=30)
    body = [line for line in lines if not line.startswith("#")]
    assert sum("tile_grass_plain" in line for line in body) == 4
    assert sum("envfx_tree_pine" in line for line in body) == 4
    assert sum("ibuki_v2" in line for line in body) == 1  # 操作キャラは最初の区画だけ
    xs = {float(line.split()[1]) for line in body if "tile_grass_plain" in line}
    zs = {float(line.split()[3]) for line in body if "tile_grass_plain" in line}
    assert xs == {0.0, 30.0} and zs == {0.0, 30.0}


def test_tile_field_preserves_envfx_suffix_and_columns():
    lines = scenes.tile_field(FIELD_LINES, copies=2, pitch=30)
    trees = [line for line in lines if "envfx_tree_pine" in line]
    assert all(line.rstrip().endswith("envfx=envfx_tree_pine") for line in trees)
    assert all(len(line.split()) == 10 for line in trees)


def test_shift_scene_lines_offsets_positions_only():
    shifted = scenes.shift_lines(["a.glb -5 0 -5 90 1 0 0 0\n"], dx=35.5, dz=5)
    assert shifted == ["a.glb 30.500 0.000 0.000 90 1 0 0 0\n"]


def test_combo_scene_contains_every_fx_class():
    base = ["outputs/envfx/foliage_glb/envfx_tree_oak.glb 1 0 1 0 1 0 0 0 envfx=envfx_tree_oak\n",
            "outputs/envfx/fixtures/envfx_river_straight.glb 2 0 2 0 1 0 0 0 envfx=envfx_river_straight\n"]
    patches = dict(magma=["outputs/envfx/fixtures/envfx_magma_tile.glb 0 0 0 0 1 0\n"],
                   ore=["outputs/envfx/fixtures/envfx_ore_cobalt.glb 0 0 0 0 1 0 0 0\n"],
                   chest=["outputs/srpg_chests/glb/chest_wood_iron.glb 0 0 0 0 1 0\n"])
    text = "".join(scenes.combo_scene(base, patches))
    for needle in ("envfx_tree_oak", "envfx_river_straight", "envfx_magma_tile", "envfx_ore_cobalt", "chest_wood_iron"):
        assert needle in text


# ---------------------------------------------------------------- フレーム時間の指標（待ちに依存しないもの）

def test_window_means_are_non_overlapping_block_averages():
    assert stats.window_means([1, 2, 3, 4, 5, 6, 7], 3) == [2.0, 5.0]
    assert stats.window_means([1, 2], 3) == []


def test_frame_cost_is_max_of_cpu_active_and_gpu():
    row = dict(gpu_ms=7.0, cpu_collect=0.1, cpu_wind=0.2, cpu_sim=0.3, cpu_shadow=0.4, cpu_main=0.5, cpu_post=0.6,
               cpu_swap=100.0, cpu_sync=50.0)
    # スワップと fence の待ちは CPU の「仕事」ではないので含めない。
    assert stats.cpu_active_ms(row) == pytest.approx(2.1)
    assert stats.frame_cost_ms(row) == 7.0
    row["gpu_ms"] = 1.0
    assert stats.frame_cost_ms(row) == pytest.approx(2.1)


def test_densest_window_picks_the_heaviest_cluster():
    lines = [f"outputs/envfx/foliage_glb/envfx_tree_pine.glb {x} 0 {z} 0 1 0 0 0\n" for x in (20, 21, 22) for z in (5, 6)]
    lines += [f"outputs/srpg_terrain/glb/tile_grass_plain.glb {x} 0 {z} 0 1 0 0 0\n" for x in range(0, 30) for z in range(0, 30)]
    x, z = scenes.densest_window(lines, ortho=7, bounds=(0, 29, 0, 29))
    assert abs(x - 21) <= 4 and abs(z - 5.5) <= 4


# ---------------------------------------------------------------- 1 回の実行（トレース）の要約

def synthetic_trace(segments=4, per_seg=100, gpu=7.0, cpu=1.5):
    rows = []
    for seg in range(segments):
        for i in range(per_seg):
            row = dict(frame=seg * per_seg + i, block=0, seg=seg, cond="A", keep=1, frame_ms=gpu + 0.2 * (i % 3),
                       gpu_ms=gpu + 0.01 * (i % 5), inflight=2, cpu_collect=0.1, cpu_wind=0.0, cpu_sim=0.0,
                       cpu_shadow=0.3, cpu_main=0.5, cpu_cull=0.2, cpu_vbo=0.0, cpu_post=0.1, cpu_swap=0.8, cpu_sync=5.0)
            row.update({f"pass_{name}_ms": gpu / len(PASSES) for name in PASSES})
            rows.append(row)
    return rows


def test_summarize_rows_reports_gate_metrics():
    summary = stats.summarize_rows(synthetic_trace())
    assert summary["frames"] == 400
    assert summary["gpu"]["p95"] == pytest.approx(7.04)
    assert set(summary) >= {"gpu", "frame", "cost", "window10", "cpu_active", "cpu_sections", "passes",
                            "pass_check", "segment_gpu_p95", "max_consecutive_over_cost_deadline", "gate", "inflight_max"}
    assert summary["pass_check"]["ok"] is True
    assert summary["segment_gpu_p95"]["blocks"] == 4  # 区間を統計の単位にして信頼区間を出す
    assert summary["cpu_sections"]["cull"]["p95"] == pytest.approx(0.2)


def test_summarize_rows_ignores_discarded_and_missing_gpu():
    rows = synthetic_trace()
    rows[0]["keep"] = 0
    rows[1]["gpu_ms"] = -1.0
    assert stats.summarize_rows(rows)["frames"] == 398


def test_summarize_rows_without_pass_timestamps():
    rows = synthetic_trace()
    for row in rows:
        for name in PASSES:
            row[f"pass_{name}_ms"] = -1.0
    summary = stats.summarize_rows(rows)
    assert summary["passes"] is None and summary["pass_check"] is None


# ---------------------------------------------------------------- GPU タイムライン上のフレーム間隔

def test_gpu_periods_use_consecutive_frame_starts():
    rows = [dict(frame=i, keep=1, gpu_t0_ms=t) for i, t in enumerate([0.0, 8.0, 16.5, 24.5, 40.0])]
    assert stats.gpu_periods(rows) == pytest.approx([8.0, 8.5, 8.0, 15.5])


def test_gpu_periods_skip_gaps_and_missing_timestamps():
    rows = [dict(frame=0, keep=1, gpu_t0_ms=0.0), dict(frame=1, keep=1, gpu_t0_ms=-1.0),
            dict(frame=2, keep=1, gpu_t0_ms=16.0), dict(frame=3, keep=1, gpu_t0_ms=24.0),
            dict(frame=5, keep=1, gpu_t0_ms=40.0)]  # frame 4 が欠けているので 3→5 の間隔は作らない
    assert stats.gpu_periods(rows) == pytest.approx([8.0])


def test_summarize_rows_includes_gpu_period_metrics():
    rows = synthetic_trace()
    for row in rows:
        row["gpu_t0_ms"] = row["frame"] * 8.0
    summary = stats.summarize_rows(rows)
    assert summary["gpu_period"]["p95"] == pytest.approx(8.0)
    assert summary["gpu_period"]["p99"] == pytest.approx(8.0)


def test_required_blocks_is_smallest_n_meeting_the_half_width():
    # sd=1, 半幅 1 のとき、t(n-1)^2 <= n を最初に満たす n は 7（t(6)=2.447）。
    assert stats.required_blocks([0.0, 1.0, 2.0], half_width=1.0) == 7
    # 分散がほぼ 0 なら最小の 2 ブロックでよい。
    assert stats.required_blocks([0.5, 0.5, 0.5001], half_width=0.1) == 2


# ---------------------------------------------------------------- 近接用の複合シーン（ortho 7 に 5 種が入る）

def test_crop_lines_keeps_only_instances_inside_the_box():
    lines = ["a.glb 1 0 1 0 1 0\n", "a.glb 5 0 5 0 1 0\n", "# c\n"]
    assert scenes.crop_lines(lines, (0, 2, 0, 2)) == ["a.glb 1 0 1 0 1 0\n"]


def test_combo_close_scene_puts_every_fx_class_in_one_small_area():
    base = ["outputs/envfx/foliage_glb/envfx_tree_oak.glb 25 0 12 0 1 0 0 0 envfx=envfx_tree_oak\n",
            "outputs/envfx/fixtures/envfx_river_straight.glb 26 0 14 0 1 0 0 0 envfx=envfx_river_straight\n",
            "outputs/envfx/foliage_glb/envfx_tree_oak.glb 3 0 3 0 1 0 0 0 envfx=envfx_tree_oak\n"]  # 窓の外
    patches = dict(magma=["outputs/envfx/fixtures/envfx_magma_tile.glb -5 0 -5 0 1 0\n"],
                   ore=["outputs/envfx/fixtures/envfx_ore_cobalt.glb -4 0 -4 0 1 0 0 0\n"],
                   chest=["outputs/srpg_chests/glb/chest_wood_iron.glb -6.3 0 -6.3 0 1 0\n"])
    lines = scenes.combo_close_scene(base, patches)
    text = "".join(lines)
    for needle in ("envfx_tree_oak", "envfx_river_straight", "envfx_magma_tile", "envfx_ore_cobalt", "chest_wood_iron"):
        assert needle in text
    assert sum("envfx_tree_oak" in line for line in lines) == 1  # 窓の外の木は含めない
    xs = [float(line.split()[1]) for line in lines if not line.startswith("#")]
    zs = [float(line.split()[3]) for line in lines if not line.startswith("#")]
    assert max(xs) - min(xs) < 20 and max(zs) - min(zs) < 20  # ortho 7 に収まる小さな範囲


def test_combo_close_floor_does_not_cover_magma_tiles():
    patches = dict(magma=["outputs/envfx/fixtures/envfx_magma_tile.glb -3 0 -3 0 1 0\n"],
                   ore=["outputs/envfx/fixtures/envfx_ore_cobalt.glb -4 0 -4 0 1 0 0 0\n"],
                   chest=["outputs/srpg_chests/glb/chest_wood_iron.glb -6.3 0 -6.3 0 1 0\n"])
    lines = scenes.combo_close_scene([], patches)
    magma = [l.split() for l in lines if "envfx_magma_tile" in l][0]
    mx, mz = float(magma[1]), float(magma[3])
    floors = [l.split() for l in lines if "tile_grass_plain" in l]
    assert all((float(f[1]), float(f[3])) != (mx, mz) for f in floors)  # 同じ位置に床を重ねない（上書きして隠す）


# ---------------------------------------------------------------- 2 本立てのゲート（GPU 予算 / ペーシング）

def paced_trace(frame_ms, gpu=7.0, period=8.0, keep=1):
    rows = []
    for i, ms in enumerate(frame_ms):
        rows.append(dict(frame=i, block=0, seg=i * 4 // len(frame_ms), cond="A", keep=keep, frame_ms=ms,
                         gpu_ms=gpu, inflight=3, gpu_t0_ms=i * period, cpu_collect=0.1, cpu_wind=0.0, cpu_sim=0.0,
                         cpu_shadow=0.3, cpu_main=0.5, cpu_cull=0.2, cpu_vbo=0.0, cpu_post=0.1, cpu_swap=ms * 0.5,
                         cpu_sync=1.0, **{f"pass_{n}_ms": gpu / len(PASSES) for n in PASSES}))
    return rows


def test_gate_separates_gpu_budget_from_pacing():
    # GPU 予算は 8 ms 周期で良好でも、壁時計は 60 フレームのうち 1 回 120 ms 止まる。
    frames = [8.0] * 99 + [120.0]
    summary = stats.summarize_rows(paced_trace(frames))
    budget, pacing = summary["gate"]["gpu_budget"], summary["gate"]["pacing"]
    assert budget["gpu_p95"] == pytest.approx(7.0) and budget["period_p99"] == pytest.approx(8.0)
    assert pacing["frame_max"] == 120.0 and pacing["frame_p95"] == 8.0
    assert pacing["over_33ms"] == 1 and pacing["over_50ms"] == 1


def test_gate_counts_stalls_by_threshold():
    frames = [10.0] * 90 + [40.0] * 5 + [60.0] * 5
    pacing = stats.summarize_rows(paced_trace(frames))["gate"]["pacing"]
    assert pacing["over_33ms"] == 10 and pacing["over_50ms"] == 5
    assert pacing["frame_p99"] == 60.0


def test_gate_wall_clock_consecutive_deadline_misses():
    # frame_ms が締め切り（16.67）を連続して超えたフレーム数。cost 版（max(CPU, GPU)）では見えない停止を捉える。
    frames = [10.0, 20.0, 20.0, 20.0, 10.0, 30.0, 10.0]
    summary = stats.summarize_rows(paced_trace(frames))
    assert summary["gate"]["pacing"]["max_consecutive_over_deadline"] == 3
    assert summary["max_consecutive_over_cost_deadline"] == 0  # 旧名の cost 版は 0 のまま（停止を見落とす）


def test_gate_reports_swap_wait_max():
    pacing = stats.summarize_rows(paced_trace([10.0, 80.0, 10.0]))["gate"]["pacing"]
    assert pacing["swap_max"] == pytest.approx(40.0)


# ---------------------------------------------------------------- CPU 区間: in-flight 0 と 3 の比較表

def test_cpu_section_comparison_flags_every_section_that_inflates():
    # 区間ごとの膨張判定（+20% かつ +floor ms 超）。GL を呼ぶ区間かどうかでは分けない
    # （第2回検品: GL を呼ばない cull も main と同じ比で膨らむ。原因は GL の待ちではなく CPU のクロック低下と推定）。
    base = {"cull": {"p95": 0.05}, "wind": {"p95": 0.10}, "main": {"p95": 1.5}, "vbo": {"p95": 0.10}}
    limited = {"cull": {"p95": 0.26}, "wind": {"p95": 0.11}, "main": {"p95": 7.0}, "vbo": {"p95": 0.90}}
    table = stats.compare_cpu_sections(base, limited, tolerance=0.2)
    assert [r["section"] for r in table if r["inflated"]] == ["cull", "main", "vbo"]
    assert next(r for r in table if r["section"] == "wind")["inflated"] is False


# ---------------------------------------------------------------- 実行時の挙動（C++ ビューアを極小実行）

VIEWER = Path(__file__).resolve().parents[1] / "viewer/build/quarter_viewer.exe"
SCENE = Path(__file__).resolve().parents[1] / "outputs/envfx/scenes/foliage_1.scene"
ROOT_DIR = Path(__file__).resolve().parents[1]


def run_tiny_bench(tmp_path, *extra, scene_override=None):
    scene_path = scene_override or SCENE
    if not VIEWER.is_file() or not scene_path.is_file():
        pytest.skip("viewer or scene not built")
    json_path, trace = tmp_path / "bench.json", tmp_path / "trace.csv"
    cmd = [str(VIEWER), "--root", str(ROOT_DIR), "--scene", str(scene_path), "--no-hud", "--envfx", "1",
           "--envfx-time", "0.91", "--ortho", "16", "--envfx-bench", "--bench-mode", "full_fx",
           "--wind-speed", "8", "--bench-warmup", "2", "--bench-json", str(json_path), "--bench-trace", str(trace),
           *map(str, extra)]
    subprocess.run(cmd, cwd=ROOT_DIR, capture_output=True, check=True, timeout=300)
    return json.loads(json_path.read_text(encoding="utf-8")), stats.load_trace(trace)


def test_cpp_abba_assignment_matches_python_schedule(tmp_path):
    """生成: quarter_viewer.exe --envfx-bench --bench-abba 4 --bench-segment-frames 6 --bench-discard 2 --bench-trace t.csv
    トレースの cond 列（実際に各フレームへ割り当てた条件）から区間の並びを復元し、Python の期待値と照合する。"""
    report, rows = run_tiny_bench(tmp_path, "--bench-abba", 4, "--bench-segment-frames", 6, "--bench-discard", 2)
    measured = [r for r in rows if r["block"] >= 0]
    assert len(measured) == 4 * 4 * 6
    order = {}
    for r in measured:
        order.setdefault((r["block"], r["seg"]), set()).add(r["cond"])
    assert all(len(v) == 1 for v in order.values())  # 1 区間の中で条件は変わらない
    recovered = [tuple(next(iter(order[(b, k)])) for k in range(4)) for b in range(4)]
    assert recovered == stats.abba_schedule(4)
    assert report["bench_config"]["abba_order"] == ",".join("".join(b) for b in stats.abba_schedule(4))
    discarded = [r for r in measured if not r["keep"]]
    assert len(discarded) == 4 * 4 * 2 and all(r["frame"] >= 2 for r in discarded)


def test_bench_defaults_to_inflight_3_and_reports_fps_limit(tmp_path):
    report, rows = run_tiny_bench(tmp_path, "--bench-frames", 12)
    assert report["bench_config"]["max_inflight"] == 3
    assert report["bench_config"]["target_fps"] == 0


HEAVY_SCENE = ROOT_DIR / "outputs/envfx/scenes/field_60x60_envfx_e5b0.scene"


def test_default_inflight_limit_actually_bounds_frames_in_flight(tmp_path):
    """GPU 律速の重いシーンで、既定（3）は同時に飛ぶフレームが 3 を超えず、上限なし（0）は超える。
    上限が効かなくなれば、既定側の assert が落ちる（軽いシーンの `<= 4` では検出できなかった）。"""
    if not HEAVY_SCENE.is_file():
        pytest.skip("heavy scene not built")
    (tmp_path / "limited").mkdir()
    (tmp_path / "unbounded").mkdir()
    _, limited = run_tiny_bench(tmp_path / "limited", "--bench-frames", 150, scene_override=HEAVY_SCENE)
    _, unbounded = run_tiny_bench(tmp_path / "unbounded", "--bench-frames", 150, "--bench-max-inflight", 0,
                                  scene_override=HEAVY_SCENE)
    assert max(r["inflight"] for r in unbounded) > 3  # 上限なしなら溜まる（対照。重さが足りない環境を検出）
    assert max(r["inflight"] for r in limited) <= 3


def test_bench_inflight_and_fps_cap_are_selectable(tmp_path):
    report, _ = run_tiny_bench(tmp_path, "--bench-frames", 20, "--bench-max-inflight", 2, "--bench-target-fps", 60)
    assert report["bench_config"]["max_inflight"] == 2
    assert report["bench_config"]["target_fps"] == 60


def test_bench_rejects_out_of_range_inflight(tmp_path):
    if not VIEWER.is_file():
        pytest.skip("viewer not built")
    done = subprocess.run([str(VIEWER), "--root", str(ROOT_DIR), "--scene", str(SCENE), "--envfx-bench",
                           "--bench-max-inflight", "9"], cwd=ROOT_DIR, capture_output=True, timeout=60)
    assert done.returncode != 0


# ---------------------------------------------------------------- ランナーの既定

def test_runner_defaults_to_inflight_3():
    import inspect
    import run_envfx_e5b0_bench as runner
    assert inspect.signature(runner.run_viewer).parameters["inflight"].default == 3


def test_bench_outline_option_adds_outline_passes(tmp_path):
    """生成: quarter_viewer.exe --scene field_30x30_envfx_e5a_outline.scene --envfx-bench --bench-outline --bench-passes 1
    輪郭線（現行実装）を加えると outline_mask / outline_filter パスの GPU 時間が正になり、なしでは 0 のまま。"""
    scene = ROOT_DIR / "outputs/envfx/scenes/field_30x30_envfx_e5a_outline.scene"
    if not scene.is_file():
        pytest.skip("scene not built")
    sums = {}
    for flag in ((), ("--bench-outline",)):
        report, rows = run_tiny_bench(tmp_path, "--bench-frames", 24, "--bench-passes", 1, *flag, scene_override=scene)
        sums[bool(flag)] = (sum(r["pass_outline_mask_ms"] for r in rows if r["keep"]),
                            sum(r["pass_outline_filter_ms"] for r in rows if r["keep"]))
        assert report["bench_config"]["outline"] == bool(flag)
    assert sums[False] == (0.0, 0.0)
    assert sums[True][0] > 0.0 and sums[True][1] > 0.0


# ---------------------------------------------------------------- 測定時間・総フレーム数・33.33 ms の停止

def test_summary_records_duration_and_total_frames():
    rows = paced_trace([10.0] * 50 + [30.0] * 50)
    for row in rows[:10]:
        row["block"] = -1  # ウォームアップ（測定区間ではない）
        row["keep"] = 0
    summary = stats.summarize_rows(rows)
    assert summary["measured_frames"] == 90
    assert summary["duration_s"] == pytest.approx((40 * 10.0 + 50 * 30.0) / 1000.0)


def test_stall_threshold_is_33_33ms():
    pacing = stats.summarize_rows(paced_trace([10.0] * 95 + [33.33, 33.34, 34.0, 40.0, 60.0]))["gate"]["pacing"]
    assert pacing["over_33ms"] == 4  # 33.33 ちょうどは超えていない
