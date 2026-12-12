"""A/B 指標の単体テストと、実資産 IR の再現度の回帰ガード。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from voxel_ir import ab  # noqa: E402
from voxel_ir.api import compile_ir  # noqa: E402
from voxel_ir.export import compiled_to_vox_grid  # noqa: E402

PAL = [(255, 0, 0), (0, 255, 0)]


def _cube(n=6, off=(0, 0, 0), val=1, shape=(12, 12, 12)):
    g = np.zeros(shape, dtype=np.uint8)
    g[off[0]:off[0] + n, off[1]:off[1] + n, off[2]:off[2] + n] = val
    return g


def test_metrics_identical_after_translation():
    m = ab.metrics(_cube(off=(1, 2, 0)), PAL, _cube(off=(4, 3, 0)), PAL)
    assert m["iou3d"] == 1.0 and m["sil_mean"] == 1.0 and m["rgb_match_on_overlap"] == 1.0


def test_metrics_detect_shape_and_color_difference():
    a = _cube()
    b = _cube(n=4)
    m = ab.metrics(a, PAL, b, PAL)
    assert 0.0 < m["iou3d"] < 1.0
    c = _cube(val=2)
    assert ab.metrics(a, PAL, c, PAL)["rgb_match_on_overlap"] == 0.0


def test_outside_roi_diff_counts_only_outside():
    before = _cube()
    after = before.copy()
    after[0, 0, 5] = 0          # ROI 内（z>=4）
    after[0, 0, 0] = 0          # ROI 外
    d = ab.outside_roi_diff(before, after, (0, 0, 4), before.shape)
    assert d["changed_total"] == 2 and d["changed_outside_roi"] == 1


def _ab(name_ir, a_grid, a_pal):
    ir = json.loads((ROOT / "assets_ir" / "ab" / f"{name_ir}.ir.json").read_text(encoding="utf-8"))
    c, _ = compile_ir(ir, backend="numpy")
    g, p = compiled_to_vox_grid(c)
    return ab.metrics(a_grid, a_pal, g, p)


def test_real_sword_ir_reproduces_baseline():
    import generate_ground_truth as gt
    grid, pal = gt.build_sword(64)
    m = _ab("sword_gt", grid, pal)
    assert m["iou3d"] >= 0.99 and m["sil_mean"] >= 0.99


def test_real_cottage_ir_reproduces_massing():
    import build_srpg_harbor_town_v3 as hv
    from procedural_building import build_gable_building
    from srpg_harbor_town_art import PALETTE
    spec, colors = hv.BUILDINGS["cottage_s"]
    m = _ab("cottage_s", build_gable_building(spec, colors), [tuple(c) for c in PALETTE])
    assert m["iou3d"] >= 0.95 and m["sil_mean"] >= 0.98


def test_slime_pure_ir_is_below_adoption_threshold():
    """純 IR のスライム本体は採用基準 (IoU>=0.80) に届かない（既存方式を維持する根拠）。"""
    import procedural_slime as ps
    m = _ab("slime_blue_body", ps.build_slime(ps.INDEX), [tuple(v) for v in ps.PALETTE.values()])
    assert m["iou3d"] < 0.80
