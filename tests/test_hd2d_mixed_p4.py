"""実機のキャプチャと描画計測で Phase 4 の受け入れ条件を検査する。"""

import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image
import pytest


ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "viewer/build/hd2d_scene_viewer.exe"
REVIEW = ROOT / "outputs/sprites/p4_review"
sys.path.insert(0, str(ROOT / "scripts"))


def capture(spec, path, *flags):
    subprocess.run([
        str(EXE), "--scene-spec", str(spec), "--out", str(path), *flags,
    ], cwd=ROOT, check=True, capture_output=True, text=True)
    with Image.open(path) as image:
        pixels = np.array(image.convert("RGBA"))
    return pixels, json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def diorama(tmp_path_factory):
    folder = tmp_path_factory.mktemp("p4_postfx")
    subprocess.run([
        sys.executable, "scripts/build_p4_depth_diorama.py",
        "--out", str(folder), "--specs-only",
    ], cwd=ROOT, check=True)
    return folder / "overlap.json"


def test_resolution_and_sharp_ui(diorama, tmp_path):
    full, _ = capture(diorama, tmp_path / "full.png", "--resolution-mode", "mixed_res")
    low, _ = capture(diorama, tmp_path / "low.png", "--resolution-mode", "full_lowres")
    ui, _ = capture(diorama, tmp_path / "ui.png", "--resolution-mode", "full_lowres", "--ui", "1")
    assert full.shape == low.shape == ui.shape == (720, 1280, 4)
    assert np.array_equal(low, low[::2, ::2].repeat(2, axis=0).repeat(2, axis=1))
    assert np.array_equal(low[80:240], ui[80:240])
    assert np.any(ui[:40:2] != ui[1:40:2])
    assert np.any(full != low)


def test_dof_keeps_focus_and_rejects_outline_bleed(diorama, tmp_path):
    args = ("--resolution-mode", "mixed_res")
    sharp, log = capture(diorama, tmp_path / "sharp.png", *args, "--depth-out", str(tmp_path / "depth.f32"))
    blurred, _ = capture(diorama, tmp_path / "blur.png", *args, "--dof", "1")
    depth = np.fromfile(tmp_path / "depth.f32", dtype="<f4").reshape(sharp.shape[:2]) * 59.9 + 0.1
    changed = np.any(sharp != blurred, axis=2)
    assert changed[depth < 18.5].sum() > 50
    assert changed[(depth > 21.5) & (depth < 60)].sum() > 50
    assert np.any(np.all(sharp[:, :, :3] == [18, 10, 22], axis=2) & (np.abs(depth - log["focus_distance_m"]) < 1))
    assert not changed[np.abs(depth - log["focus_distance_m"]) < 1].any()
    assert np.all(blurred[:, :, 3] == 255)


@pytest.mark.parametrize("scene_name", ["field", "cave"])
def test_static_redraw_and_atlas_draws(scene_name, tmp_path):
    from run_p4_benchmarks_and_visuals import write_scene_spec

    spec = write_scene_spec(tmp_path, scene_name, 100)
    flags = ("--resolution-mode", "mixed_res", "--shadow-mode", "contact", "--dof", "1")
    a, log = capture(spec, tmp_path / "first.png", *flags)
    b, _ = capture(spec, tmp_path / "second.png", *flags)
    assert np.array_equal(a, b)
    assert len(log["actors"]) == 100
    assert 1 <= log["draw_calls"]["character_draws"] <= 3
    assert 1 <= log["draw_calls"]["terrain_draws"] < 100
    assert log["draw_calls"]["vfx_draws"] == 1


def test_dual_gpu_benchmark_matrix():
    from run_p4_benchmarks_and_visuals import benchmark_cases

    report = json.loads((REVIEW / "p4_benchmark.json").read_text(encoding="utf-8"))
    rows = report["runs"]
    expected = {(gpu, *case) for gpu in ("intel", "rtx") for case in benchmark_cases()}
    index = {(r["gpu"], r["scene"], r["bodies"], r["render_mode"], r["shadow_mode"],
              r["resolution_mode"], r["dof"]) for r in rows}
    assert index == expected and len(rows) == len(expected)
    for row in rows:
        assert ("UHD Graphics 630" if row["gpu"] == "intel" else "RTX 3070") in row["gpu_info"]["renderer"]
        assert row["gpu_info"]["gl_version"] and row["os"]
        assert row["vsync"] == 0 and row["warmup_frames"] >= 20 and row["benchmark_frames"] >= 120
        assert row["avg_ms"] > 0 and 0 < row["p95_ms"] <= row["p99_ms"]
        assert row["fps_1pct_low"] > 0 and row["gpu_time_avg_ms"] > 0 and row["gpu_time_p95_ms"] > 0
        assert row["scene_vram_estimate_mib"] > row["atlas_vram_mib"] >= 0
        assert row["draw_calls"]["total_draws"] > 0
        if row["scene"] != "diorama":
            assert row["vfx_count"] == 81


def test_regression_hashes_unchanged():
    """quarter_viewer.exe と、平原・洞窟・キャラの元 GLB が P4 Part 2 の着手前から変わっていない。"""
    import hashlib

    baseline = json.loads((REVIEW / "part2_captures/baseline_sha256.json").read_text(encoding="utf-8"))
    assert "viewer/build/quarter_viewer.exe" in baseline and len(baseline) > 40
    for name, digest in baseline.items():
        assert hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest, name


def test_dof_has_no_sprite_halo_in_blurred_background(diorama, tmp_path):
    """キャラあり/なしの DoF 画像を、シルエット外側のボケ背景で比べ、インク色の滲み（後光）がないことを数値で確かめる。"""
    empty = json.loads(diorama.read_text(encoding="utf-8"))
    empty["actors"] = []
    empty_spec = tmp_path / "empty.json"
    empty_spec.write_text(json.dumps(empty), encoding="utf-8")
    args = ("--resolution-mode", "mixed_res", "--shadow-mode", "none")
    sharp, log = capture(diorama, tmp_path / "a.png", *args, "--depth-out", str(tmp_path / "a.f32"))
    bare, _ = capture(empty_spec, tmp_path / "b.png", *args)
    blurred, _ = capture(diorama, tmp_path / "A.png", *args, "--dof", "1")
    blurred_bare, _ = capture(empty_spec, tmp_path / "B.png", *args, "--dof", "1")
    depth = np.fromfile(tmp_path / "a.f32", dtype="<f4").reshape(sharp.shape[:2]) * 59.9 + 0.1
    silhouette = np.any(sharp[..., :3] != bare[..., :3], axis=2)

    def dilate(mask, steps):
        for _ in range(steps):
            mask = mask | np.roll(mask, 1, 0) | np.roll(mask, -1, 0) | np.roll(mask, 1, 1) | np.roll(mask, -1, 1)
        return mask

    out_of_focus = np.abs(depth - log["focus_distance_m"]) > log["focus_band_m"] + 0.5
    ink = np.array([18, 10, 22])
    near_ring = dilate(silhouette, 9) & ~dilate(silhouette, 2) & out_of_focus
    with_actor = blurred[..., :3].astype(int)[near_ring]
    without = blurred_bare[..., :3].astype(int)[near_ring]
    toward_ink = np.linalg.norm(without - ink, axis=1) - np.linalg.norm(with_actor - ink, axis=1)
    assert near_ring.sum() > 200
    assert np.abs(with_actor - without).mean() < 3.0
    assert toward_ink.mean() < 1.0 and (toward_ink > 20).mean() < 0.01
    # 最大 CoC（8 描画画素）より外は 1 bit も変わらない（長距離の色漏れなし）
    far_ring = dilate(silhouette, 20) & ~dilate(silhouette, 9) & out_of_focus
    assert np.array_equal(blurred[far_ring], blurred_bare[far_ring])
