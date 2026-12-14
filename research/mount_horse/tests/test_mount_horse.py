"""3 頭身デフォルメ軍馬アセット（research/mount_horse）の自動回帰テスト。"""
from __future__ import annotations

import math
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research.mount_horse.build_warhorse import HORSE_BONES, HORSE_SOCKETS, build_warhorse_assets
from scripts.run_phase6_mesh_opt import inspect_glb_deep


def test_warhorse_bay_and_mounted_shipping_gates(tmp_path: Path) -> None:
    res = build_warhorse_assets(tmp_path, coat="bay", include_mounted=True)
    assert "solo" in res and "mounted" in res

    solo_path = Path(res["solo"]["path"]).resolve()
    mounted_path = Path(res["mounted"]["path"]).resolve()
    assert solo_path.exists() and mounted_path.exists()
    assert (tmp_path / "voxel_mount_horse_skeleton.json").exists()

    # 骨格・ソケット契約
    bone_names = {b["name"] for b in HORSE_BONES}
    assert "Rider_Seat" in bone_names
    socket_names = {s["name"] for s in HORSE_SOCKETS}
    assert {"Rider_Seat", "Stirrup_L", "Stirrup_R", "Rein_L", "Rein_R"} <= socket_names

    # 実寸・厳密接地 Y=0.0 確認（70 vox/m）
    assert math.isclose(res["solo"]["bbox_min_m"][1], 0.0, abs_tol=1e-4)
    assert 1.35 <= res["solo"]["bbox_max_m"][1] <= 1.65
    assert math.isclose(res["mounted"]["bbox_min_m"][1], 0.0, abs_tol=1e-4)
    assert 1.80 <= res["mounted"]["bbox_max_m"][1] <= 2.05

    # 出荷品質ゲート: Khronos 0/0・法線正常・ボーン跨ぎ0・非剛体0・4クリップ完備
    for p in (solo_path, mounted_path):
        deep = inspect_glb_deep(p)
        assert deep["khronos_errors"] == 0
        assert deep["khronos_warnings"] == 0
        assert deep["normals_valid"] is True
        assert deep["normal_max_len_err"] < 1e-3
        assert deep["cross_bone_merged_triangles"] == 0
        assert deep["non_rigid_vertices"] == 0
        assert deep["animations"] == ["Idle", "Walk", "Gallop", "Jump"]
        assert deep["texture_dims"] == [[256, 1]]


def test_warhorse_white_coat_solo(tmp_path: Path) -> None:
    res = build_warhorse_assets(tmp_path, coat="white", include_mounted=False)
    solo_path = Path(res["solo"]["path"]).resolve()
    deep = inspect_glb_deep(solo_path)
    assert deep["khronos_errors"] == 0
    assert deep["khronos_warnings"] == 0
    assert deep["cross_bone_merged_triangles"] == 0
    assert deep["non_rigid_vertices"] == 0
