"""P5 フィールド実機と計測成果物の回帰。"""

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "outputs/sprites/p5_review"
MODES = ("3d_only", "2d_only", "hybrid", "3d_lowres")


@pytest.fixture(scope="module")
def scenarios(tmp_path_factory):
    out = tmp_path_factory.mktemp("p5-field")
    subprocess.run(
        [str(ROOT / "viewer/build/hd2d_hybrid_viewer_dgpu.exe"), "--hybrid-mode", "hybrid",
         "--verify-lod", str(out), "--vram-budget-mib", "120"],
        cwd=ROOT, check=True, timeout=120,
    )
    return json.loads((out / "scenarios.json").read_text(encoding="utf-8"))


def test_hysteresis(scenarios):
    lod = scenarios["lod"]
    assert lod["jitter_frames"] >= 100
    assert lod["jitter_lod_switches"] == lod["jitter_direction_switches"] == 0
    assert lod["lod_switches"] == lod["direction_switches"] == 2
    assert lod["representations"] == ["sprite2d", "model3d", "sprite2d"]
    assert lod["directions"] == [0, 1, 0]


def test_fallback_and_events(scenarios):
    cases = scenarios["fallback"]
    assert cases["variant"]["reasons"] == ["unknown_variant", "unbaked_asset", "none"]
    assert cases["variant"]["models"] == 2
    assert cases["loading"]["reasons"] == ["atlas_loading", "none"]
    assert cases["loading"]["representations"] == ["model3d", "sprite2d"]
    assert cases["loading"]["events"] > 0
    assert cases["budget"]["reasons"] == ["none", "vram_budget", "vram_budget"]
    assert cases["budget"]["models"] == 2
    assert cases["budget"]["atlas_mib"] <= 120
    assert cases["lru"]["evictions"] >= 2
    for case in cases.values():
        assert case["events"] > 0
        assert case["missing_units"] == case["duplicate_draws"] == 0
        assert case["missing_events"] == case["duplicate_events"] == 0


def test_lowres_and_ink():
    captures = REVIEW / "p5_four_mode_frames"
    with Image.open(captures / "3d_lowres.png") as image:
        pixels = np.asarray(image.convert("RGB"))
    assert pixels.shape == (720, 1280, 3)
    assert np.array_equal(pixels, pixels[::2, ::2].repeat(2, 0).repeat(2, 1))
    with Image.open(captures / "3d_lowres_actor_mask.png") as image:
        filled = np.asarray(image.convert("RGBA"))[:, :, 3] > 127
    padded = np.pad(filled, 1)
    neighbors = padded[:-2, 1:-1] | padded[2:, 1:-1] | padded[1:-1, :-2] | padded[1:-1, 2:]
    ink = np.all(pixels[::2, ::2] == [18, 10, 22], axis=2) & ~filled
    assert np.count_nonzero(ink & neighbors) > 100
    assert not np.any(ink[110:265, 165:220] & ~neighbors[110:265, 165:220])


def test_hybrid_crowd_visibility_after_3d_pass():
    captures = REVIEW / "p5_four_mode_frames"
    with Image.open(captures / "2d_only.png") as image:
        sprites = np.asarray(image.convert("RGB"))
    with Image.open(captures / "hybrid.png") as image:
        hybrid = np.asarray(image.convert("RGB"))
    assert np.array_equal(hybrid[290:400, 345:411], sprites[290:400, 345:411])
    assert np.any(np.all(hybrid[290:400, 345:411] == [18, 10, 22], axis=2))


def test_benchmarks():
    records = json.loads((REVIEW / "p5_benchmark.json").read_text(encoding="utf-8"))["cases"]
    assert len(records) == 16
    assert {(r["gpu"], r["units"], r["mode"]) for r in records} == {
        (gpu, count, mode) for gpu in ("rtx", "intel") for count in (10, 100) for mode in MODES
    }
    for row in records:
        assert {"rtx": "RTX 3070", "intel": "UHD Graphics 630"}[row["gpu"]] in row["gpu_renderer"]
        assert row["resolution"] == [1280, 720] and row["vsync"] == 0
        assert row["warmup"] >= 20 and row["frames"] >= 120
        assert row["gl_version"] and row["driver_version"] and row["os"]
        assert row["gpu_time_avg_ms"] > 0 and row["draw_calls"] > 0
        assert 0 < row["avg_ms"] and 0 < row["p95_ms"] <= row["p99_ms"]
        assert row["vram_mib"] >= row["atlas_mib"] >= 0
        assert row["missing_units"] == row["duplicate_draws"] == 0
        assert row["switch_spike_frames"] + row["steady_frames"] == row["frames"]
        if row["mode"] == "hybrid":
            assert row["switch_spike_frames"] >= 2
            assert 0 < row["switch_spike_avg_ms"] <= row["switch_spike_max_ms"]
            assert 0 < row["switch_spike_p95_ms"] <= row["switch_spike_max_ms"]
        else:
            assert row["switch_spike_frames"] == 0


def test_source_integrity():
    report = json.loads((REVIEW / "p5_benchmark.json").read_text(encoding="utf-8"))["integrity"]
    binary = "viewer/build/quarter_viewer.exe"
    assert report[binary]["sha256"] == "76342fc60eec9b8e29e1ac035a3a3b946dad521b73b004324700d6d73ac70d0a"
    assert len(report) == 6
    for file, entry in report.items():
        assert hashlib.sha256((ROOT / file).read_bytes()).hexdigest() == entry["sha256"]
        if file.endswith(".glb"):
            assert entry["numErrors"] == entry["numWarnings"] == 0
