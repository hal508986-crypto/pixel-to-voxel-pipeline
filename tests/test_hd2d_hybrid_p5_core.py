import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "viewer/build/hd2d_hybrid_viewer.exe"
ASSETS = ("swordswoman", "spearman", "slime")


@pytest.fixture(scope="module")
def core(tmp_path_factory):
    output = tmp_path_factory.mktemp("hybrid-core") / "core.json"
    subprocess.run([VIEWER, "--core", output], cwd=ROOT, check=True, timeout=40)
    return json.loads(output.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def review(tmp_path_factory):
    output = tmp_path_factory.mktemp("hybrid-review")
    subprocess.run(
        [sys.executable, ROOT / "scripts/run_p5_core_checks.py", "--out", output],
        cwd=ROOT, check=True, timeout=180,
    )
    return output, json.loads((output / "p5_core_metrics.json").read_text(encoding="utf-8"))


def test_switch_stress(core):
    assert core["roundtrips"] == 100
    assert {case["clip"] for case in core["stress"]} == {"Idle", "Walk", "FlameSlash"}
    assert sum(case["roundtrips"] for case in core["stress"]) == 100
    for case in core["stress"]:
        assert case["missing"] == case["duplicates"] == case["state_resets"] == 0
    walk = next(case for case in core["stress"] if case["clip"] == "Walk")
    steps = walk["event_history"]
    assert [e["event_name"] for e in steps] == ["footstep_L", "footstep_R"] * 4 + ["footstep_L"]
    assert [e["continuous_time_sec"] for e in steps] == pytest.approx([0.125 + i * 0.5 for i in range(9)])
    flame = next(case for case in core["stress"] if case["clip"] == "FlameSlash")["event_history"]
    assert [(e["event_name"], e["cycle_index"]) for e in flame] == [("impact", 0)]
    assert flame[0]["continuous_time_sec"] == pytest.approx(19 / 12)
    assert core["hop_events"] == ["jump_takeoff", "jump_apex", "jump_land"]
    assert core["boundary_events"] == ["start:0", "end:0", "start:1", "end:1", "start:2"]


def test_camera_forces_model_before_orbit(core):
    assert core["camera_changes"] == ["model3d", "orbit", "locked", "sprite2d"]
    assert core["sprite_blocked_during_orbit"]


def test_switch_stress_draws_one_representation_and_shadow(review):
    _, metrics = review
    cases = metrics["render_stress"]
    assert sum(case["roundtrips"] for case in cases) == 100
    assert all(case["draw_ownership_errors"] == 0 for case in cases)
    for case in cases:
        assert {row["renderer"] for row in case["gpu_completion_ms"]} == {"sprite2d", "model3d"}
        for row in case["gpu_completion_ms"]:
            assert row["frames"] == case["roundtrips"]
            assert 0 < row["median"] <= row["p95"] <= row["max"]


def test_foot_and_outline_parity(review):
    _, metrics = review
    cases = metrics["parity"]
    assert {case["clip"] for case in cases} >= {"Idle", "Walk", "IaiSlash", "FlameSlash", "SpearThrust"}
    assert {case["asset"] for case in cases} >= {"swordswoman", "spearman"}
    for case in cases:
        assert case["foot_row_error_px"] <= 1
        assert case["foot_center_error_px"] <= 1
        assert case["outline_rgb"] == [18, 10, 22]
        assert case["outline_width_px"] == 1
        assert min(case["outline_pixels"]) > 0
        assert len(case["laplacian_variance_sharpness"]) == 2
        assert case["mean_luminance_delta"] >= 0
    assert metrics["shadow"]["proxy_changed_pixels"] > 0
    assert metrics["shadow"]["contact_plus_proxy_pixels"] > metrics["shadow"]["contact_pixels"] > 0


@pytest.mark.parametrize("mode", ["hard_cut", "flash_mask"])
def test_live_pipeline_cut_in(review, mode):
    output, metrics = review
    demo = metrics["cutins"][mode]
    assert demo["impact_count"] == 1
    assert demo["impact_time_sec"] == pytest.approx(0.5 + 19 / 12)
    assert demo["state_preserved"] and demo["deterministic"]
    assert not demo["unsafe_camera_frames"]
    assert not demo["double_draw_frames"]
    assert not demo["double_shadow_frames"]
    assert demo["background_sprite_frames"] == demo["rendered_frames"]
    assert demo["background_flat_billboard_frames"] > 0
    assert demo["point_light_peak"] > 0
    assert demo["idle_frame"] / demo["tick_hz"] == pytest.approx(3.10)
    assert demo["flash_frames"] == (3 if mode == "flash_mask" else 0)
    assert demo["proxy_alpha_at_switch"][0] == pytest.approx(demo["proxy_alpha_at_switch"][1])
    assert demo["proxy_alpha_step_max"] < 0.25
    with Image.open(output / f"p5_cutin_demo_{mode}.gif") as image:
        assert image.n_frames > 40


def test_review_sheets_and_source_identity(review):
    output, metrics = review
    for name in ("p5_switch_parity_ab.png", "p5_cutin_transition_strip.png"):
        with Image.open(output / name) as image:
            assert image.width > 640 and image.height > 180
    for asset in ASSETS:
        manifest = json.loads((ROOT / "outputs/sprites_relight" / asset / "manifest.json").read_text())
        digest = hashlib.sha256((ROOT / manifest["source_glb_path"]).read_bytes()).hexdigest()
        assert metrics["source_glb_sha256"][asset] == digest == manifest["source_glb_sha256"]
