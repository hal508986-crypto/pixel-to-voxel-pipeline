"""E4 フルベンチ用ランナーと GPU タイマー回収の回帰テスト。"""

import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from run_envfx_e0_e1_bench import VIEWERS, run_viewer


@pytest.mark.parametrize("key", ["igpu", "dgpu"])
def test_gpu_timer_recovers_every_frame_on_real_map(tmp_path, key):
    """実マップは iGPU のコマンドキューが深く、結果の到着が数十フレーム遅れる。全サンプルを回収する。"""
    from run_envfx_e4_bench import build_field_scene

    if not VIEWERS[key].is_file():
        pytest.skip(f"viewer not built: {VIEWERS[key]}")
    scene = build_field_scene(tmp_path)
    frames = 200
    report = tmp_path / f"{key}.json"
    run_viewer(VIEWERS[key], scene, True, "--ortho", 25, "--envfx-quality", "medium", "--envfx-bench",
               "--bench-mode", "persistent", "--bench-warmup", 40, "--bench-frames", frames,
               "--bench-vsync", 0, "--bench-json", report, timeout=300)
    timer = json.loads(report.read_text(encoding="utf-8"))["gpu_ms"]
    assert timer["available"]
    assert timer["samples"] == frames
    assert timer["pending_samples"] == 0
    assert timer["skipped_frames"] == 0


# ---------------------------------------------------------------- フルベンチのランナー

def test_river_scene_mixes_shapes_and_flow_signs():
    from run_envfx_e4_full_bench import river_rows

    for count in (100, 900, 3600):
        rows = river_rows(count)
        assert len(rows) == count
        places = {tuple(row.split()[1:4]) for row in rows}
        assert len(places) == count
        shapes = {Path(row.split()[0]).stem for row in rows}
        assert {"envfx_river_straight", "envfx_river_corner", "envfx_river_t_junction", "envfx_river_cross"} <= shapes
        reverse = sum("_reverse" in row for row in rows)
        assert 0.25 * count < reverse < 0.75 * count


def test_conditions_cover_near_and_far_for_every_load_family():
    from run_envfx_e4_full_bench import conditions

    rows = conditions()
    names = [row.name for row in rows]
    assert len(names) == len(set(names))
    for family in ("lake", "river"):
        for count in (100, 900, 3600):
            cams = {row.camera for row in rows if row.family == family and row.count == count}
            assert {"near", "far"} <= cams
    assert any(row.family == "lake" and row.count == 1 for row in rows)
    fields = [row for row in rows if row.family.startswith("field")]
    assert {(row.family, row.camera) for row in fields} >= {
        ("field_base", "near"), ("field_base", "far"), ("field_envfx", "near"), ("field_envfx", "far")}
    assert any(row.vsync == 1 for row in rows)
    # 実マップの ON は 4 品質すべて。
    assert all(row.modes == ("off", "low", "medium", "high") for row in fields if row.family == "field_envfx" and row.vsync == 0)


def test_path_and_water_draw_call_classification():
    from run_envfx_e4_full_bench import classify_path, water_draw_calls

    base = dict(envfx_static=0, water_far_static=0, magma_far_static=0, envfx_particles=0)
    assert classify_path(base, "off") == "—"
    assert classify_path(base | dict(envfx_static=3), "medium") == "near"
    assert classify_path(base | dict(envfx_static=3, water_far_static=1), "medium") == "far"
    assert water_draw_calls(base | dict(envfx_static=7, envfx_particles=1)) == (7, 1)


def _row(viewer, condition, mode, gpu_p95, water=1, count=None, frame_p95=1.0):
    return dict(viewer=viewer, condition=condition, mode=mode, family="lake", count=count, camera="far",
                result=dict(gpu_ms=dict(p95=gpu_p95), frame_ms=dict(p95=frame_p95),
                            draw_calls=dict(envfx_static=water, envfx_particles=0)))


def test_budget_flags_gpu_delta_and_draw_call_scaling():
    from run_envfx_e4_full_bench import budget_verdicts

    rows = [_row("igpu", "lake_900_far", "off", 1.0, 0, 900), _row("igpu", "lake_900_far", "low", 1.4, 1, 900),
            _row("igpu", "lake_900_far", "medium", 1.6, 1, 900), _row("igpu", "lake_100_far", "medium", 1.0, 1, 100)]
    verdicts = {(v["condition"], v["mode"]): v for v in budget_verdicts(rows)["gpu_delta"]}
    assert verdicts["lake_900_far", "low"]["pass"] and verdicts["lake_900_far", "low"]["delta_ms"] == pytest.approx(0.4)
    assert not verdicts["lake_900_far", "medium"]["pass"]
    scaling = budget_verdicts(rows)["draw_call_scaling"]
    assert scaling[0]["pass"]  # 100 → 900 で水面 draw call が 1 のまま
    rows.append(_row("igpu", "lake_3600_far", "medium", 1.0, 40, 3600))
    assert not all(v["pass"] for v in budget_verdicts(rows)["draw_call_scaling"])


def test_regression_percent():
    from run_envfx_e4_full_bench import regression_percent

    assert regression_percent(10.0, 10.2) == pytest.approx(2.0)
    assert regression_percent(10.0, 9.0) == pytest.approx(-10.0)


def test_review_zoom_straddles_far_threshold_and_outline_keeps_variants(tmp_path, monkeypatch):
    import capture_envfx_e4_review as review

    assert min(review.ZOOM_ORTHOS) < review.FAR_ORTHO < max(review.ZOOM_ORTHOS)
    assert 5 <= len(review.ZOOM_ORTHOS) <= 8
    scene = tmp_path / "s.scene"
    scene.write_text("a.glb 0 0 0 90 1 0 0 0 envfx=a_reverse\nb.glb 1 0 0 0 1 0 0 0\n", encoding="utf-8")
    monkeypatch.setattr(review, "SCENES", tmp_path)
    rows = [r.split() for r in review.outlined(scene, "o").read_text(encoding="utf-8").splitlines()]
    assert [r[6] for r in rows] == ["1", "1"] and rows[0][9] == "envfx=a_reverse"
