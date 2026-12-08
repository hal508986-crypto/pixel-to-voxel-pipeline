r"""ENEMY #1 | 高品質スライム v2（slime_v2）を造形→リグ→GLB 出力→Khronos 検証→C++ 実機撮影まで一括実行する。

イブキ／ヒルデと同じ画作り（2 vox 面取りブロック造形＋1 vox 細部＋3D 局所 AO＋クリーンな Cel パレット）で、
・サファイア→アクア→白リムの多層ゲル階調＋光沢スペキュラ雫
・吊り目気味でいたずらっぽく光る瞳＋小さな牙つきの吐き口（SpitNozzle）
・腹側の窪み窓から覗くすみれ色の浮遊コア結晶（InnerCore）
・頂部でカールするゲルの雫冠（CrownDrop）＋左右のぷるぷる頬（SideBlob_L / SideBlob_R）
・泡立つ波打ちスカート（BaseSkirt）
を、非人型の専用 8 ボーン骨格（Root + 7 パーツ）と 4 クリップ（Idle / Hop / Tackle / SlimeSpit）で出力する。

座標系（ボクセル空間 Z-up, vox_per_meter = 70）:
  X: 0..71 (中心 36; +X = スライムの左手側)
  Y: 0..71 (中心 36; -Y = 正面 → glTF +Z)
  Z: 0..65 (接地 Z=0, 全高 ~61 vox ≒ 0.87 m)

使い方:
  .\.venv\Scripts\python.exe scripts\build_enemy_slime_v2.py            # GLB＋検証＋実機撮影
  .\.venv\Scripts\python.exe scripts\build_enemy_slime_v2.py --dry-run  # 造形・リグ検証のみ（Froxel なし）
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

if __package__:
    from .humanoid_base3h import BlockCanvas, _box_blur_3d
    from .humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb, quat_mul, quat_rotate, verify_rig_parts
    from .run_phase5_rig_anim import euler_xyz_to_quat
else:
    from humanoid_base3h import BlockCanvas, _box_blur_3d
    from humanoid_rig3h import build_clips_from_config, export_rigged_humanoid_glb, quat_mul, quat_rotate, verify_rig_parts
    from run_phase5_rig_anim import euler_xyz_to_quat


ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "outputs"
OUT_DIR = OUTPUTS / "enemies" / "slime_v2"
GLB_PATH = OUT_DIR / "glb" / "slime_v2.glb"
VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"
IBUKI_GLB = OUTPUTS / "ibuki_v2" / "glb" / "ibuki_v2.glb"

VOX_PER_METER = 70.0
RAYLIB_DRIFT_LIMIT = 1.2  # 実機ビューワー合成での子パーツ取付ドリフト上限（vox）
TILE_VOX = 70
SHAPE = (72, 72, 66)
CX, CY = 36.0, 36.0

# ---------------------------------------------------------------------------
# パレット（Cel 調・#120A16 輪郭線とは別系統の寒色ゲル＋すみれ色コア）
# ---------------------------------------------------------------------------
PALETTE = {
    # 本体ゲル（深いサファイア → アクア → 白リム）
    "gel_s":      (24, 46, 122),
    "gel_d":      (34, 86, 184),
    "gel_m":      (50, 134, 226),
    "gel_l":      (88, 188, 246),
    "gel_hl":     (168, 232, 255),
    # 裾スカート（一段深い藍で接地感）
    "skirt_s":    (18, 32, 92),
    "skirt_d":    (28, 64, 156),
    "skirt_m":    (42, 108, 204),
    "skirt_l":    (76, 164, 236),
    # 雫冠・頬（明るいアクア）
    "crown_d":    (48, 144, 228),
    "crown_m":    (94, 204, 250),
    "crown_l":    (176, 242, 255),
    # 吐き口の唇ゲル（シアン寄り）
    "lip_d":      (40, 116, 206),
    "lip_m":      (80, 178, 244),
    "lip_l":      (148, 226, 255),
    # 浮遊コア結晶（すみれ）
    "core_s":     (52, 30, 112),
    "core_d":     (92, 52, 172),
    "core_m":     (146, 96, 232),
    "core_l":     (214, 172, 255),
    # 顔・アクセント固定色
    "eye_dark":   (16, 22, 54),
    "eye_glow_d": (36, 150, 222),
    "eye_glow":   (120, 240, 255),
    "eye_white":  (250, 254, 255),
    "mouth_dark": (30, 20, 64),
    "tongue":     (240, 118, 160),
    "blush":      (226, 148, 214),
    "spec_white": (238, 252, 255),
    "spec_aqua":  (190, 244, 255),
    "glass_rim":  (126, 214, 252),
    "glass_deep": (26, 62, 150),
}
INDEX = {name: i for i, name in enumerate(PALETTE, 1)}

M_GEL, M_SKIRT, M_CROWN, M_LIP, M_CORE = 1, 2, 3, 4, 5

M_FIXED_BASE = 20
FIXED_NAMES = (
    "eye_dark", "eye_glow_d", "eye_glow", "eye_white", "mouth_dark", "tongue",
    "blush", "spec_white", "spec_aqua", "glass_rim", "glass_deep", "gel_hl", "skirt_l",
)
FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(FIXED_NAMES)}

RAMPS = {
    M_GEL:   ((-0.34, -0.04, 0.34, 0.60), ("gel_s", "gel_d", "gel_m", "gel_l", "gel_hl")),
    M_SKIRT: ((-0.32, -0.02, 0.38),        ("skirt_s", "skirt_d", "skirt_m", "skirt_l")),
    M_CROWN: ((-0.20, 0.34),              ("crown_d", "crown_m", "crown_l")),
    M_LIP:   ((-0.20, 0.30),              ("lip_d", "lip_m", "lip_l")),
    M_CORE:  ((-0.30, 0.02, 0.36),        ("core_s", "core_d", "core_m", "core_l")),
}

PART_NAMES = ("BaseSkirt", "Body", "InnerCore", "CrownDrop", "SideBlob_L", "SideBlob_R", "SpitNozzle")

# ---------------------------------------------------------------------------
# 骨格（非人型スライム専用 8 ボーン, pivot はボクセル座標）
# ---------------------------------------------------------------------------
BODY_Z0, BODY_Z1 = 10, 50            # 本体ドーム（スカート上端〜頂部テラス）
CORE_C = (36.0, 19.5, 17.0)          # コア結晶中心
NOZZLE_C = (36.0, 16.5, 27.5)        # 吐き口ゲル嚢の中心
BLOB_C = {"L": (60.0, 37.0, 19.0), "R": (12.0, 37.0, 19.0)}

# 全ジョイントを接地中心 (36,36,0) に同居させる（rest translation = 0）。
# 理由: C++ 実機ビューワー（raylib 5.5）は親スケールを子の translation に掛けない TRS 合成のため、
# 親がスクワッシュすると離れた位置の子（雫冠など）が宙に浮く。translation 0 なら glTF・raylib の両方で一致する。
# 各ボーン固有の回転・拡縮の中心は「仮想ピボット」とし、build_slime_clips で補償オフセットに変換する。
SHARED_PIVOT = [36.0, 36.0, 0.0]
VIRTUAL_PIVOT = {  # 接地中心からの相対（ボクセル）
    "Root":       (0.0, 0.0, 0.0),
    "BaseSkirt":  (0.0, 0.0, 0.0),
    "Body":       (0.0, 0.0, float(BODY_Z0)),
    "InnerCore":  (0.0, -16.0, 17.0),
    "CrownDrop":  (0.0, 1.0, 49.0),
    "SideBlob_L": (21.0, 1.0, 19.0),
    "SideBlob_R": (-21.0, 1.0, 19.0),
    "SpitNozzle": (0.0, -17.0, 27.5),
}
_PARENTS = {"Root": None, "BaseSkirt": "Root", "Body": "BaseSkirt", "InnerCore": "Body", "CrownDrop": "Body",
            "SideBlob_L": "Body", "SideBlob_R": "Body", "SpitNozzle": "Body"}

SKELETON = {
    "schema_version": "1.0",
    "vox_per_meter": VOX_PER_METER,
    "description": "ENEMY #1 高品質スライム v2（Root + BaseSkirt/Body/InnerCore/CrownDrop/SideBlob_L/SideBlob_R/SpitNozzle）8ボーン非人型骨格。"
                   "全ジョイントは接地中心に同居（スクワッシュ時の子の浮き防止）。各部の回転中心は virtual_pivot（アニメ側で補償済み）。",
    "bones": [{"name": n, "parent": par, "pivot": list(SHARED_PIVOT)} for n, par in _PARENTS.items()],
    "virtual_pivot_vox": {n: [SHARED_PIVOT[i] + v[i] for i in range(3)] for n, v in VIRTUAL_PIVOT.items()},
    # 粘液弾 VFX の発射口: ジョイント位置は取付点ではないため、origin_vox（rest ボクセル座標）を SpitNozzle のボーン行列で変換して使う
    "muzzle": {"bone": "SpitNozzle", "origin_vox": [36.0, 12.5, 27.5], "aim": [0.0, -1.0, 0.05]},
}


# ---------------------------------------------------------------------------
# アニメーション（24fps, humanoid_rig3h.sample_track 形式。offset はボクセル単位, -Y = 前進）
# 回転符号: +X = 上部が前(-Y)へ倒れる / SideBlob_L は -Y で持ち上がり +Z で後方へ流れる（R は符号反転）
# ---------------------------------------------------------------------------
def _k(frame, euler=None, offset=None, scale=None, ease=None, scale_ease=None):
    key = {"frame": frame}
    if euler is not None:
        key["euler"] = list(euler)
    if offset is not None:
        key["offset"] = list(offset)
    if scale is not None:
        key["scale"] = list(scale) if not isinstance(scale, (int, float)) else [scale] * 3
    if ease is not None:
        key["ease"] = ease
    # スケールは既定 linear（差 >0.5 は step）になるため、常に明示する
    key["scale_ease"] = scale_ease or ease or "smooth"
    return key


def _blob_pair(keys_l):
    """SideBlob_L のキー列から Y/Z 回転を反転した SideBlob_R を作る。"""
    out = []
    for key in keys_l:
        k = json.loads(json.dumps(key))
        if "euler" in k:
            ex, ey, ez = k["euler"]
            k["euler"] = [ex, -ey, -ez]
        if "offset" in k:
            ox, oy, oz = k["offset"]
            k["offset"] = [-ox, oy, oz]
        out.append(k)
    return out


def build_animation_config() -> dict:
    idle_blob = [
        _k(0), _k(12, euler=(0, 8, 0), scale=(1.06, 1.06, 0.94)),
        _k(26, euler=(0, -7, 0), scale=(0.96, 0.96, 1.05)),
        _k(38, euler=(0, 3, 0)), _k(48),
    ]
    hop_blob = [
        _k(0), _k(7, euler=(0, 6, 0), scale=(1.05, 1.0, 0.94)),
        _k(11, euler=(0, -12, 0), ease="snap"),
        _k(15, euler=(0, -24, 0), scale=(0.96, 0.96, 1.06)), _k(22, euler=(0, -14, 0)),
        _k(25, euler=(0, 6, 0), scale=(1.06, 1.04, 0.94), ease="snap"),
        _k(29, euler=(0, 18, 0)), _k(33, euler=(0, -6, 0)), _k(36),
    ]
    tackle_blob = [
        _k(0), _k(9, euler=(0, 2, -6)),
        _k(17, euler=(0, -3, 14), scale=(0.95, 1.06, 0.96), ease="snap"),
        _k(19, euler=(0, -4, 26)),
        _k(21, euler=(0, 6, -16), scale=(1.1, 0.92, 1.0), ease="snap"),
        _k(27, euler=(0, 0, 7)), _k(33, euler=(0, 0, -2)), _k(40),
    ]
    spit_blob = [
        _k(0), _k(12, euler=(0, -14, 0), scale=1.14), _k(16, euler=(0, -18, 0), scale=1.2),
        _k(20, euler=(0, 12, 0), scale=0.9, ease="snap"),
        _k(25, euler=(0, -6, 0), scale=1.05), _k(32, euler=(0, 2, 0)), _k(44),
    ]
    clips = {
        "Idle": {
            "frames": 48, "loop": True, "peak": 12,
            "bones": {
                "Root": [_k(0), _k(48)],
                "BaseSkirt": [
                    _k(0), _k(12, scale=(1.055, 1.05, 0.93)), _k(26, scale=(0.965, 0.97, 1.06)),
                    _k(38, scale=(1.02, 1.02, 0.975)), _k(48),
                ],
                "Body": [_k(0), _k(14, euler=(1.5, 0, 1.2)), _k(28, euler=(-1.0, 0, -1.5)), _k(40, euler=(0.6, 0, 0.5)), _k(48)],
                "InnerCore": [_k(0), _k(16, euler=(0, 0, 8), offset=(0, 0, 0.5)), _k(32, euler=(0, 0, -6), offset=(0, 0, -0.3)), _k(48)],
                "CrownDrop": [_k(0), _k(14, euler=(-7, 5, 0)), _k(27, euler=(6, -5, 0)), _k(39, euler=(-3, 2, 0)), _k(48)],
                "SideBlob_L": idle_blob,
                "SideBlob_R": _blob_pair(idle_blob),
                "SpitNozzle": [_k(0), _k(14, scale=(1.06, 0.95, 1.06)), _k(30, scale=(0.96, 1.04, 0.96)), _k(48)],
            },
        },
        "Hop": {
            "frames": 36, "loop": True, "peak": 16, "landing": 25,
            "bones": {
                "Root": [
                    _k(0), _k(7), _k(10, offset=(0, 0, 7), ease="ease_out"), _k(16, offset=(0, 0, 18), ease="ease_out"),
                    _k(21, offset=(0, 0, 8), ease="ease_in"), _k(24, offset=(0, 0, 0), ease="ease_in"), _k(36),
                ],
                "BaseSkirt": [
                    _k(0), _k(7, scale=(1.18, 1.15, 0.72)),
                    _k(10, scale=(0.86, 0.88, 1.20), ease="snap"),
                    _k(16, scale=(0.97, 0.97, 1.04)), _k(22, scale=(0.92, 0.93, 1.12)),
                    _k(25, scale=(1.22, 1.18, 0.68), ease="snap"),
                    _k(29, scale=(0.93, 0.95, 1.09)), _k(33, scale=(1.03, 1.02, 0.97)), _k(36),
                ],
                "Body": [_k(0), _k(7, euler=(-3, 0, 0)), _k(12, euler=(2, 0, 0)), _k(25, euler=(3, 0, 0)), _k(30, euler=(-2, 0, 0)), _k(36)],
                "InnerCore": [
                    _k(0), _k(7, offset=(0, 0, 0.5)), _k(11, offset=(0, 0, -0.8)),
                    _k(18, euler=(0, 0, 10), offset=(0, 0, 0.6)), _k(25, offset=(0, 0, -0.7)),
                    _k(30, offset=(0, 0, 0.3)), _k(36),
                ],
                "CrownDrop": [
                    _k(0), _k(7, euler=(3, 0, 0)), _k(11, euler=(-5, 0, 0), ease="snap"), _k(15, euler=(-12, 0, 0)),
                    _k(19, euler=(6, 0, 0)), _k(22, euler=(2, 0, 0)), _k(25, euler=(-3, 0, 0), ease="snap"),
                    _k(29, euler=(14, 0, 0)), _k(33, euler=(-5, 0, 0)), _k(36),
                ],
                "SideBlob_L": hop_blob,
                "SideBlob_R": _blob_pair(hop_blob),
                "SpitNozzle": [_k(0), _k(7, scale=(1.1, 0.9, 0.9)), _k(11, scale=(0.9, 1.05, 1.1)), _k(25, scale=(1.12, 0.9, 0.88)), _k(30), _k(36)],
            },
        },
        "Tackle": {
            "frames": 40, "loop": False, "peak": 17,
            "bones": {
                "Root": [
                    _k(0), _k(9, offset=(0, 4, 0)), _k(13, offset=(0, 3, 1)),
                    _k(17, offset=(0, -18, 2), ease="snap"), _k(21, offset=(0, -15, 0), ease="ease_out"),
                    _k(30, offset=(0, -2, 0)), _k(40, offset=(0, 0, 0)),
                ],
                "BaseSkirt": [
                    _k(0), _k(9, scale=(1.14, 1.18, 0.76)), _k(13, scale=(1.10, 1.12, 0.82)),
                    _k(17, scale=(0.84, 1.30, 0.88), ease="snap"), _k(21, scale=(1.12, 0.84, 1.06), ease="snap"),
                    _k(26, scale=(0.95, 1.07, 0.98)), _k(32, scale=(1.03, 0.98, 1.01)), _k(40),
                ],
                "Body": [
                    _k(0), _k(9, euler=(-12, 0, 0)), _k(13, euler=(-13, 0, 0)), _k(17, euler=(15, 0, 0), ease="snap"),
                    _k(21, euler=(-7, 0, 0)), _k(27, euler=(4, 0, 0)), _k(33, euler=(-1.5, 0, 0)), _k(40),
                ],
                "InnerCore": [
                    _k(0), _k(9, offset=(0, -0.5, 0)), _k(17, euler=(0, 0, 12), offset=(0, 0.8, 0), ease="snap"),
                    _k(21, offset=(0, -0.8, 0)), _k(27, offset=(0, 0.3, 0)), _k(40),
                ],
                "CrownDrop": [
                    _k(0), _k(9, euler=(4, 0, 0)), _k(13, euler=(5, 0, 0)), _k(17, euler=(-8, 0, 0), ease="snap"),
                    _k(19, euler=(-22, 0, 0), ease="ease_out"), _k(21, euler=(10, 0, 0)), _k(26, euler=(-8, 0, 0)),
                    _k(32, euler=(3, 0, 0)), _k(40),
                ],
                "SideBlob_L": tackle_blob,
                "SideBlob_R": _blob_pair(tackle_blob),
                "SpitNozzle": [_k(0), _k(9, scale=(1.08, 0.9, 1.08)), _k(17, scale=(0.8, 0.85, 0.8), ease="snap"), _k(21, scale=(1.1, 1.0, 1.1)), _k(28), _k(40)],
            },
        },
        "SlimeSpit": {
            "frames": 44, "loop": False, "peak": 20, "charge": 16,
            "bones": {
                "Root": [_k(0), _k(44)],
                "BaseSkirt": [
                    _k(0), _k(12, scale=(1.04, 1.04, 0.95)), _k(16, scale=(1.04, 1.05, 0.94)),
                    _k(20, scale=(0.98, 1.03, 1.02), ease="snap"), _k(25, scale=(1.04, 0.98, 0.96)),
                    _k(32, scale=(0.99, 1.01, 1.01)), _k(44),
                ],
                "Body": [
                    _k(0), _k(12, euler=(-10, 0, 0), scale=(1.04, 1.03, 1.04)), _k(16, euler=(-12, 0, 0), scale=(1.05, 1.04, 1.05)),
                    _k(20, euler=(14, 0, 0), scale=(0.98, 1.03, 1.0), ease="snap"), _k(24, euler=(9, 0, 0), scale=1.0),
                    _k(30, euler=(-5, 0, 0)), _k(36, euler=(2, 0, 0)), _k(44),
                ],
                "InnerCore": [
                    _k(0), _k(12, euler=(0, 0, 15), scale=1.1), _k(16, euler=(0, 0, 12), scale=1.1),
                    _k(20, euler=(0, 0, 10), offset=(0, -0.8, 0), scale=1.0, ease="snap"),
                    _k(26, euler=(0, 0, 40), offset=(0, 0.3, 0)), _k(44),
                ],
                "CrownDrop": [
                    _k(0), _k(12, euler=(10, 0, 0)), _k(16, euler=(12, 0, 0)), _k(20, euler=(-22, 0, 0), ease="snap"),
                    _k(24, euler=(14, 0, 0)), _k(30, euler=(-6, 0, 0)), _k(36, euler=(2, 0, 0)), _k(44),
                ],
                "SideBlob_L": spit_blob,
                "SideBlob_R": _blob_pair(spit_blob),
                "SpitNozzle": [
                    _k(0), _k(12, scale=(1.25, 1.15, 1.25), offset=(0, 0.8, 0)),
                    _k(16, scale=(1.35, 1.2, 1.35), offset=(0, 1.0, 0)),
                    _k(20, scale=(0.85, 1.6, 0.85), offset=(0, -4, 0), ease="snap"),
                    _k(23, scale=(1.15, 0.9, 1.15), offset=(0, -2, 0)),
                    _k(28, scale=(0.95, 1.05, 0.95), offset=(0, 0, 0)),
                    _k(34, scale=(1.03, 0.98, 1.03)), _k(44),
                ],
            },
        },
    }
    return {"schema_version": "1.0", "fps": 24, "clips": clips}


def build_slime_clips(anim_cfg: dict) -> dict:
    """クリップ展開 → 仮想ピボット補償 → 全ボーン全フレームへ translation キーを保証する。

    補償: ジョイントは接地中心にあるため、仮想ピボット p まわりの回転 R・拡縮 s を
    off = user_offset + p - R(s ⊙ p) として translation に焼き込む（glTF では厳密に p 中心の変形になる）。
    """
    clips = build_clips_from_config(anim_cfg)
    for clip in clips.values():
        for bone, track in clip["bones"].items():
            p = np.asarray(VIRTUAL_PIVOT[bone], dtype=float)
            for sample in track:
                if np.any(p != 0.0):
                    q = np.array(euler_xyz_to_quat(*sample["euler"]), dtype=float)
                    comp = p - quat_rotate(q, np.asarray(sample["scale"], dtype=float) * p)
                    sample["offset"] = (np.asarray(sample["offset"], dtype=float) + comp).tolist()
            for sample in track:
                if all(abs(v) <= 1e-8 for v in sample["offset"]):
                    # write_froxel_rig は |offset|<=1e-8 の translation を省くため、極小値で全フレームを埋める
                    sample["offset"] = [0.0, 0.0, 1e-4]
    return clips


# ---------------------------------------------------------------------------
# 造形ヘルパー
# ---------------------------------------------------------------------------
def _block_centers():
    """2 vox ブロック中心のボクセル座標グリッド（ij 順）。"""
    xs = np.arange(SHAPE[0] // 2, dtype=np.float32) * 2 + 1.0
    ys = np.arange(SHAPE[1] // 2, dtype=np.float32) * 2 + 1.0
    zs = np.arange(SHAPE[2] // 2, dtype=np.float32) * 2 + 1.0
    return np.meshgrid(xs, ys, zs, indexing="ij")


def _fine_centers():
    xs = np.arange(SHAPE[0], dtype=np.float32) + 0.5
    ys = np.arange(SHAPE[1], dtype=np.float32) + 0.5
    zs = np.arange(SHAPE[2], dtype=np.float32) + 0.5
    return np.meshgrid(xs, ys, zs, indexing="ij")


def _block_mask(fn) -> np.ndarray:
    """ブロック中心で評価した形状を 2x2x2 に展開し、2 vox テラスの面取りシルエットを作る。"""
    X, Y, Z = _block_centers()
    m = fn(X, Y, Z)
    return m.repeat(2, 0).repeat(2, 1).repeat(2, 2)


def _fine_mask(fn) -> np.ndarray:
    X, Y, Z = _fine_centers()
    return fn(X, Y, Z)


def _put(c: BlockCanvas, mask: np.ndarray, part: str, mat: int, overwrite: bool = True, bias: float = 0.0):
    if not overwrite:
        mask = mask & (c.owner == 0)
    c.owner[mask] = c.part_id[part]
    c.mat[mask] = mat
    c.shade_bias[mask] = bias


def _ellipsoid(center, radii):
    cx, cy, cz = center
    rx, ry, rz = radii
    return lambda X, Y, Z: ((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2 + ((Z - cz) / rz) ** 2 <= 1.0


def _dome_radius(z):
    """本体ドームの高さ別半径係数（裾広がりのガムドロップ形）。"""
    t = np.clip((z - BODY_Z0) / float(BODY_Z1 - BODY_Z0), 0.0, 1.0)
    return np.sqrt(np.clip(1.0 - t ** 3.2, 0.0, 1.0))


def _decal(c: BlockCanvas, part: str, view: str, pixels: dict, depth: int = 2):
    """曲面に貼る 1 vox デカール。視線方向から最初に当たる表面ボクセルが part のときだけ深さ depth 塗る。

    view: front(+Y 走査, (x,z)) / back(-Y, (x,z)) / top(-Z, (x,y)) / left(+X 側から -X 走査, (y,z)) / right(-X 側から +X, (y,z))
    """
    pid = c.part_id[part]
    for (u, v), mat in pixels.items():
        u, v = int(u), int(v)
        if view == "front":
            line, idx = c.owner[u, :, v], lambda i: (u, i, v)
            order = np.arange(SHAPE[1])
        elif view == "back":
            line, idx = c.owner[u, :, v], lambda i: (u, i, v)
            order = np.arange(SHAPE[1])[::-1]
        elif view == "top":
            line, idx = c.owner[u, v, :], lambda i: (u, v, i)
            order = np.arange(SHAPE[2])[::-1]
        elif view == "left":
            line, idx = c.owner[:, u, v], lambda i: (i, u, v)
            order = np.arange(SHAPE[0])[::-1]
        elif view == "right":
            line, idx = c.owner[:, u, v], lambda i: (i, u, v)
            order = np.arange(SHAPE[0])
        else:
            raise ValueError(view)
        hits = order[line[order] > 0]
        if hits.size == 0 or line[hits[0]] != pid:
            continue
        for i in hits[:depth]:
            if line[i] != pid:
                break
            c.mat[idx(i)] = mat


def _pixmap(rows, u0, v_top, legend):
    """行リスト（上→下）を {(u, v): mat_id} に変換する。'.' は塗らない。"""
    out = {}
    for r, row in enumerate(rows):
        for col, ch in enumerate(row.replace(" ", "")):
            if ch in legend:
                out[(u0 + col, v_top - r)] = legend[ch]
    return out


# ---------------------------------------------------------------------------
# 造形本体
# ---------------------------------------------------------------------------
def _sculpt_skirt(c: BlockCanvas):
    """泡立つ波打ち裾（z=0..9）。下端は 1 段引き込んで丸く、z=3 で最大に広がる。"""
    radii = {1: 28.0, 3: 30.0, 5: 28.8, 7: 27.2, 9: 25.8}
    amps = {1: 0.05, 3: 0.065, 5: 0.05, 7: 0.03, 9: 0.0}

    def skirt(X, Y, Z):
        zi = Z.astype(int)
        r = np.zeros_like(X)
        a = np.zeros_like(X)
        for zz, rr in radii.items():
            r[zi == zz] = rr
            a[zi == zz] = amps[zz]
        theta = np.arctan2(Y - CY, X - CX)
        r = r * (1.0 + a * np.cos(6 * theta + 0.45))
        dx = np.abs(X - CX) / np.maximum(r, 1e-3)
        dy = np.abs(Y - CY) / np.maximum(r * 0.9, 1e-3)
        return (dx ** 2.8 + dy ** 2.8 <= 1.0) & (zi <= 9)

    _put(c, _block_mask(skirt), "BaseSkirt", M_SKIRT)
    # 裾縁の泡粒（1 vox 精度の小球, 既存の外側だけに足す）
    for ang, rad, z, size in ((-120, 29.5, 4.5, 2.6), (-62, 29.0, 3.5, 2.2), (-28, 30.0, 5.0, 2.4),
                              (30, 29.0, 4.0, 2.6), (100, 28.0, 4.5, 2.3), (160, 28.5, 3.5, 2.5),
                              (-160, 28.5, 4.0, 2.2), (65, 29.0, 6.0, 2.0)):
        t = np.radians(ang)
        center = (CX + rad * np.cos(t), CY + rad * 0.9 * np.sin(t), z)
        _put(c, _fine_mask(_ellipsoid(center, (size, size, size))), "BaseSkirt", M_SKIRT, overwrite=False, bias=0.10)


def _sculpt_body(c: BlockCanvas):
    """本体ドーム（2 vox テラス・超楕円断面 p=2.8）。上ほど明るく透ける階調バイアス。"""
    def body(X, Y, Z):
        f = _dome_radius(Z)
        rx, ry = 25.0 * f, 22.0 * f
        dx = np.abs(X - CX) / np.maximum(rx, 1e-3)
        dy = np.abs(Y - CY) / np.maximum(ry, 1e-3)
        return (dx ** 2.8 + dy ** 2.8 <= 1.0) & (Z >= BODY_Z0) & (Z < BODY_Z1)

    mask = _block_mask(body)
    _put(c, mask, "Body", M_GEL)
    zz = np.broadcast_to(np.arange(SHAPE[2], dtype=np.float32)[None, None, :], SHAPE)
    c.shade_bias[mask] = (0.10 * (zz[mask] - BODY_Z0) / (BODY_Z1 - BODY_Z0) - 0.04).astype(np.float32)


def _sculpt_side_blobs(c: BlockCanvas):
    """左右のぷるぷる頬（擬足）。本体の外側だけに足して面接触させる。"""
    for side, center in BLOB_C.items():
        _put(c, _block_mask(_ellipsoid(center, (6.0, 6.5, 6.5))), f"SideBlob_{side}", M_CROWN, overwrite=False, bias=0.02)


def _sculpt_crown(c: BlockCanvas):
    """頂部のカールするゲル雫冠（後方へソフトクリーム状に巻く）。"""
    for center, radii, fine in (
        ((36.0, 37.0, 51.0), (5.6, 5.2, 3.6), False),
        ((36.0, 38.0, 54.5), (4.2, 3.9, 3.0), False),
        ((36.0, 39.5, 57.5), (2.6, 2.6, 2.4), True),
        ((36.0, 41.0, 59.6), (1.7, 1.9, 1.5), True),
    ):
        mk = _fine_mask if fine else _block_mask
        _put(c, mk(_ellipsoid(center, radii)), "CrownDrop", M_CROWN, overwrite=False, bias=0.06)


def _sculpt_core_window(c: BlockCanvas):
    """腹側の窪み窓＋浮遊すみれコア結晶（八面体）。窓の奥は AO で深く沈み、結晶は前面に覗く。"""
    ccx, ccy, ccz = CORE_C
    cav = _fine_mask(lambda X, Y, Z: (((X - ccx) / 6.6) ** 2 + ((Z - ccz) / 6.2) ** 2 <= 1.0) & (Y < 19.5))
    drop = cav & (c.owner == c.part_id["Body"])
    c.owner[drop] = 0
    c.mat[drop] = 0
    gem = _fine_mask(lambda X, Y, Z: np.abs(X - ccx) / 4.7 + np.abs(Y - ccy) / 4.6 + np.abs(Z - ccz) / 5.7 <= 1.0)
    _put(c, gem, "InnerCore", M_CORE, overwrite=True, bias=0.08)


def _sculpt_nozzle(c: BlockCanvas):
    """前面の吐き口ゲル嚢（本体へ食い込ませて置き、2.5 vox 前へ張り出す）。"""
    _put(c, _fine_mask(_ellipsoid(NOZZLE_C, (5.0, 3.4, 3.7))), "SpitNozzle", M_LIP, overwrite=True, bias=0.04)


def _paint_face(c: BlockCanvas):
    """いたずらっぽい吊り目の光る瞳＋頬紅＋小牙つきの口。"""
    F = FIXED_ID
    legend = {"D": F["eye_dark"], "G": F["eye_glow"], "g": F["eye_glow_d"], "W": F["eye_white"]}
    eye_r = (  # 画面左（キャラ右目）10x11: 内側（右）へ下がる吊りまぶた＋下 2/3 が光る瞳
        "DDD.......",
        "DDDDD.....",
        "DDDDDDDD..",
        "DWWWDDDDDD",
        "DWWWGGGDDD",
        "DWWWGGGGGD",
        "DDGGGGGGGD",
        "DgGGGGGGGD",
        "DggGGGGWgD",
        ".DggggggD.",
        "..DDDDDD..",
    )
    eye_l = tuple(row[::-1] for row in eye_r)  # 画面右（キャラ左目）は鏡像
    _decal(c, "Body", "front", _pixmap(eye_r, 21, 43, legend), depth=3)
    _decal(c, "Body", "front", _pixmap(eye_l, 41, 43, legend), depth=3)
    # 頬紅（目の外下）
    blush = {"B": F["blush"]}
    _decal(c, "Body", "front", _pixmap(("BB.B", ".BB."), 18, 32, blush), depth=2)
    _decal(c, "Body", "front", _pixmap(("B.BB", ".BB."), 50, 32, blush), depth=2)
    # 口（SpitNozzle 前面）: 上左に小さな牙
    mouth = {"M": F["mouth_dark"], "W": F["eye_white"], "T": F["tongue"]}
    _decal(c, "SpitNozzle", "front", _pixmap((
        ".MMMMM.",
        "MWMMMMM",
        ".MMTTM.",
        "..MMM..",
    ), 33, 29, mouth), depth=2)


def _paint_gloss_and_bubbles(c: BlockCanvas):
    """光沢スペキュラ帯（光源側 -X 上方）＋雫ハイライト＋泡粒＋コア窓のガラス縁。"""
    F = FIXED_ID
    sw, sa, hl = F["spec_white"], F["spec_aqua"], F["gel_hl"]
    # 右上（画面左上）の弧状グロス帯
    streak = {}
    for x, z in ((17, 35), (17, 36), (17, 37), (18, 38), (18, 39), (19, 40), (20, 41), (21, 42), (22, 43), (23, 44), (25, 45)):
        streak[(x, z)] = sw
        streak[(x + 1, z)] = sa
    streak.update({(21, 37): sw, (22, 36): sa, (52, 44): sa, (53, 43): sw})
    _decal(c, "Body", "front", streak, depth=2)
    # 頂部の雫ハイライト
    _decal(c, "Body", "top", {(28, 30): sw, (29, 30): sa, (27, 32): sw, (30, 28): hl, (44, 31): sa}, depth=1)
    _decal(c, "CrownDrop", "top", {(34, 36): sw, (35, 36): sa, (34, 37): sa}, depth=1)
    _decal(c, "CrownDrop", "front", {(34, 51): sw, (34, 52): sw, (35, 53): sa}, depth=1)
    # 泡粒（側面・背面）
    bubble = {"R": F["glass_rim"], "W": F["spec_white"]}
    for view, u0, vt in (("left", 30, 30), ("left", 44, 40), ("right", 27, 34), ("right", 46, 24),
                         ("back", 26, 32), ("back", 42, 40), ("back", 33, 22), ("front", 48, 22), ("front", 21, 24)):
        _decal(c, "Body", view, _pixmap(("RR.", "RWR", ".R."), u0, vt, bubble), depth=1)
    # 頬（擬足）のハイライト
    for side, (bx, by, bz) in BLOB_C.items():
        view = "left" if side == "L" else "right"
        _decal(c, f"SideBlob_{side}", view, {(int(by) - 3, int(bz) + 3): sw, (int(by) - 2, int(bz) + 3): sa, (int(by) - 3, int(bz) + 2): sa}, depth=1)
        _decal(c, f"SideBlob_{side}", "top", {(int(bx) - (1 if side == "L" else -1), int(by) - 2): sw}, depth=1)
    # コア窓のガラス縁（本体前面の輪）＋窓奥の深い色
    ccx, _, ccz = CORE_C
    rim, deep = {}, {}
    for x in range(26, 47):
        for z in range(8, 27):
            d = ((x + 0.5 - ccx) / 6.6) ** 2 + ((z + 0.5 - ccz) / 6.2) ** 2
            if 1.0 < d <= 1.55:
                rim[(x, z)] = F["glass_rim"]
    _decal(c, "Body", "front", rim, depth=1)
    for x in range(28, 45):
        for z in range(10, 25):
            d = ((x + 0.5 - ccx) / 6.6) ** 2 + ((z + 0.5 - ccz) / 6.2) ** 2
            if d <= 1.0:
                deep[(x, z)] = F["glass_deep"]
    _decal(c, "Body", "front", deep, depth=1)
    # コア結晶のきらめき
    _decal(c, "InnerCore", "front", {(34, 19): sw, (35, 20): sa, (34, 20): sa}, depth=1)
    # 裾スカートの垂れ筋ハイライト
    drip = {}
    for x, z0 in ((15, 6), (24, 7), (47, 6), (56, 5)):
        for z in range(z0 - 2, z0 + 1):
            drip[(x, z)] = F["skirt_l"]
    _decal(c, "BaseSkirt", "front", drip, depth=1)


def _block_clean_shading(filled: np.ndarray) -> np.ndarray:
    """humanoid_base3h.compute_clean_shading と同じ光源・AO 式を、
    曲面ドーム向けに「法線をやや広くぼかす＋2x2x2 ブロック内で平均」して 1 vox 斑点を抑えた版。
    （箱形のイブキは面が平らなので 1 vox 法線でも揃うが、ゲル曲面では縦縞ノイズになるため）"""
    f = filled.astype(np.float32)
    s2 = _box_blur_3d(f, passes=2)
    s3 = _box_blur_3d(_box_blur_3d(f, passes=1), passes=2)
    gx, gy, gz = np.gradient(s2)
    norm = np.sqrt(gx * gx + gy * gy + gz * gz) + 1e-6
    ld = np.array([-0.28, -0.46, 0.84], dtype=np.float32)
    ld /= np.linalg.norm(ld)
    ndotl = (-gx * ld[0] - gy * ld[1] - gz * ld[2]) / norm
    ao = np.clip((s3 - 0.38) * 1.15, 0.0, 0.55)
    s = ndotl - ao
    # 表面ボクセル（6 近傍に空きがある）だけで 2x2x2 ブロック平均 → ブロックごとに一色の Cel 階調。
    # 内部ボクセル（AO 最大・法線ゼロ）を平均に混ぜると表面ブロックがランダムに暗転するため除外する。
    p = np.pad(filled, 1, mode="constant")
    interior = (p[:-2, 1:-1, 1:-1] & p[2:, 1:-1, 1:-1] & p[1:-1, :-2, 1:-1]
                & p[1:-1, 2:, 1:-1] & p[1:-1, 1:-1, :-2] & p[1:-1, 1:-1, 2:])
    surf = (filled & ~interior).astype(np.float32)
    sx, sy, sz = (n // 2 for n in s.shape)
    sb = (s * surf).reshape(sx, 2, sy, 2, sz, 2).sum(axis=(1, 3, 5))
    fb = surf.reshape(sx, 2, sy, 2, sz, 2).sum(axis=(1, 3, 5))
    avg = (sb / np.maximum(fb, 1.0)).repeat(2, 0).repeat(2, 1).repeat(2, 2)
    # 表面を含まないブロック（完全内部）は元の値のまま（描画されないので影響なし）
    has = (fb > 0).repeat(2, 0).repeat(2, 1).repeat(2, 2)
    return np.where(has, avg, s)


def _paint_colors(c: BlockCanvas, palette_index: dict) -> np.ndarray:
    """ブロック平均シェーディング＋素材別ランプ＋固定色スロット（paint_shaded_colors と同じ割当規約）。"""
    s = _block_clean_shading(c.owner > 0) + c.shade_bias
    out = np.zeros(c.shape, dtype=np.uint8)
    for mat_id, (thresholds, names) in RAMPS.items():
        m = c.mat == mat_id
        if not np.any(m):
            continue
        vals = s[m]
        res = np.full(vals.shape, palette_index[names[0]], dtype=np.uint8)
        for thr, name in zip(thresholds, names[1:]):
            res[vals >= thr] = palette_index[name]
        out[m] = res
    for name, fid in FIXED_ID.items():
        out[c.mat == fid] = palette_index[name]
    return out


def build_slime_v2_parts(palette_index: dict = INDEX) -> dict[str, np.ndarray]:
    c = BlockCanvas(part_names=PART_NAMES, shape=SHAPE)
    _sculpt_skirt(c)
    _sculpt_body(c)
    _sculpt_side_blobs(c)
    _sculpt_crown(c)
    _sculpt_core_window(c)
    _sculpt_nozzle(c)
    c.enforce_clean_components()
    _paint_face(c)
    _paint_gloss_and_bubbles(c)
    colors = _paint_colors(c, palette_index)
    return {name: np.where(c.owner == c.part_id[name], colors, 0).astype(np.uint8) for name in PART_NAMES}


# ---------------------------------------------------------------------------
# リグ事前検証（Froxel 前に数秒で失敗させる）
# ---------------------------------------------------------------------------
def _pose(clip: dict, frame: int, mode: str) -> dict:
    """1 フレームの各ボーンのワールド変換関数（rest 空間の点 → ワールド, 接地中心基準）を返す。

    mode="gltf": 標準の行列合成（親スケールが子 translation にも掛かる）
    mode="raylib": C++ 実機ビューワーの TRS 合成（t_w = t_p + R_p t, R_w = R_p R, S_w = S ⊙ S_p）
    """
    world = {}
    for bone, parent in _PARENTS.items():
        k = clip["bones"][bone][frame]
        t = np.asarray(k["offset"], dtype=float)
        r = np.array(euler_xyz_to_quat(*k["euler"]), dtype=float)
        sc = np.asarray(k["scale"], dtype=float)
        if mode == "gltf":
            m = np.eye(4)
            x, y, z, w = r
            rm = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                           [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                           [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
            m[:3, :3] = rm @ np.diag(sc)
            m[:3, 3] = t
            world[bone] = m if parent is None else world[parent] @ m
        else:
            if parent is None:
                world[bone] = (t, r, sc)
            else:
                pt, pr, ps = world[parent]
                world[bone] = (pt + quat_rotate(pr, t), quat_mul(pr, r), sc * ps)

    def xf(bone, point):
        v = np.asarray(point, dtype=float)
        if mode == "gltf":
            return (world[bone] @ np.append(v, 1.0))[:3]
        t, r, sc = world[bone]
        return t + quat_rotate(r, sc * v)
    return xf


def attach_drift(anim_cfg: dict) -> dict:
    """全クリップ全サンプルで、各子パーツの取付点（仮想ピボット）が親パーツから離れる量（vox）を両合成で測る。
    意図的な offset（突き出し・コアの揺れ）は除外するため、Root 以外の offset を 0 にしたクリップで測る。"""
    cfg = json.loads(json.dumps(anim_cfg))
    for clip in cfg["clips"].values():
        for bone, keys in clip["bones"].items():
            if bone != "Root":
                for key in keys:
                    key.pop("offset", None)
    clips = build_slime_clips(cfg)
    out = {}
    for mode in ("gltf", "raylib"):
        worst = (0.0, "", "", 0)
        for name, clip in clips.items():
            frames = len(clip["bones"]["Root"])
            for f in range(frames):
                xf = _pose(clip, f, mode)
                for bone, parent in _PARENTS.items():
                    if parent in (None, "Root"):
                        continue
                    p = VIRTUAL_PIVOT[bone]
                    d = float(np.linalg.norm(xf(bone, p) - xf(parent, p)))
                    if d > worst[0]:
                        worst = (d, name, bone, f)
        out[mode] = {"max_vox": round(worst[0], 3), "clip": worst[1], "bone": worst[2], "frame": worst[3]}
    return out


def precheck_rig(parts: dict, bones: list[dict], clips: dict, anim_cfg: dict) -> dict:
    verify_rig_parts(parts, bones)
    stats = {name: int((g > 0).sum()) for name, g in parts.items()}
    top_z = max(int(np.flatnonzero(g.any(axis=(0, 1)))[-1]) + 1 for g in parts.values())
    vp = VIRTUAL_PIVOT

    def at(clip_name, frac_or_frame, bone, point, frame=None):
        clip = clips[clip_name]
        n = len(clip["bones"]["Root"]) - 1
        f = frame if frame is not None else int(round(frac_or_frame * n))
        return _pose(clip, f, "gltf")(bone, point)

    # Tackle ピーク: Body の +X 回転で雫冠が前方 (-Y) へ倒れ、全体が前進していること
    rest_crown = at("Idle", 0.0, "CrownDrop", vp["CrownDrop"])
    rest_body = at("Idle", 0.0, "Body", vp["Body"])
    pk_crown = at("Tackle", clips["Tackle"]["peak"], "CrownDrop", vp["CrownDrop"])
    pk_body = at("Tackle", clips["Tackle"]["peak"], "Body", vp["Body"])
    rest_rel, peak_rel = rest_crown[1] - rest_body[1], pk_crown[1] - pk_body[1]
    if not peak_rel < rest_rel - 3.0:
        raise ValueError(f"Tackle ピークで雫冠が前傾していません (rest={rest_rel:.2f}, peak={peak_rel:.2f})")
    if not pk_body[1] < rest_body[1] - 10.0:
        raise ValueError("Tackle ピークで本体が前進 (-Y) していません")
    # Hop ピークで接地から浮いていること（スカート底面中心）
    hop_base = at("Hop", clips["Hop"]["peak"], "BaseSkirt", (0, 0, 0))
    if not hop_base[2] > 12.0:
        raise ValueError("Hop ピークで十分に跳んでいません")
    # SlimeSpit ピークで発射口が前方へ突き出していること
    muzzle = np.asarray(SKELETON["muzzle"]["origin_vox"]) - np.asarray(SHARED_PIVOT)
    rest_mz = at("Idle", 0.0, "SpitNozzle", muzzle)
    pk_mz = at("SlimeSpit", clips["SlimeSpit"]["peak"], "SpitNozzle", muzzle)
    if not pk_mz[1] < rest_mz[1] - 3.0:
        raise ValueError("SlimeSpit ピークで吐き口が前へ出ていません")
    # 取付ドリフト: glTF は補償式の検算（≒0）、raylib は実機ビューワーでの浮き・めり込み量
    drift = attach_drift(anim_cfg)
    if drift["gltf"]["max_vox"] > 0.05:
        raise ValueError(f"仮想ピボット補償が glTF 合成で一致していません: {drift['gltf']}")
    if drift["raylib"]["max_vox"] > RAYLIB_DRIFT_LIMIT:
        raise ValueError(f"実機ビューワー合成で子パーツが {drift['raylib']['max_vox']} vox 浮きます: {drift['raylib']}")
    return {
        "voxels": stats,
        "top_z": top_z,
        "height_m": round(top_z / VOX_PER_METER, 3),
        "fk": {
            "tackle_crown_rel_y": [round(float(rest_rel), 2), round(float(peak_rel), 2)],
            "hop_peak_base_z": round(float(hop_base[2]), 2),
            "spit_muzzle_y": [round(float(rest_mz[1]), 2), round(float(pk_mz[1]), 2)],
        },
        "attach_drift_vox": drift,
    }


# ---------------------------------------------------------------------------
# C++ 実機撮影
# ---------------------------------------------------------------------------
def _capture(renders: Path, name: str, lineup, clip: int, frac: float, yaw: float, pitch: float, target: str, ortho: float, title: str, extra=()):
    out = renders / f"{name}.png"
    subprocess.run([
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(map(str, lineup)), "--preserve-scale",
        "--clip", str(clip), "--anim-frac", str(frac), "--cam-yaw", str(yaw),
        "--cam-pitch", str(pitch), "--cam-target", target, "--ortho", str(ortho),
        "--title", title,
        "--subtitle", f"ENEMY #1 Slime v2 | 70 vox/m | 2-vox chamfer + 3D AO | pose {frac:.0%}",
        *extra, "--out", str(out),
    ], cwd=ROOT, check=True)
    if not out.is_file() or not out.stat().st_size:
        raise RuntimeError(f"実機画像を保存できませんでした: {out}")
    return out


def _compose_strip(renders: Path, panels, out_name: str, crop=(380, 110, 900, 660)):
    pw, ph = crop[2] - crop[0], crop[3] - crop[1]
    sheet = Image.new("RGB", (pw * len(panels), ph + 34), (28, 32, 44))
    draw = ImageDraw.Draw(sheet)
    for i, (key, label) in enumerate(panels):
        with Image.open(renders / f"{key}.png") as im:
            sheet.paste(im.crop(crop), (i * pw, 0))
        draw.rectangle([i * pw, ph, (i + 1) * pw, ph + 34], fill=(22, 26, 36))
        draw.text((i * pw + pw // 2 - len(label) * 3, ph + 9), label, fill=(242, 240, 232))
    sheet.save(renders / out_name)


def capture_renders(clips: dict) -> list[Path]:
    renders = OUT_DIR / "renders"
    renders.mkdir(parents=True, exist_ok=True)
    idx = {name: i for i, name in enumerate(clips)}
    ty, o = 0.42, 1.30
    shots = (
        ("front", "Idle", 0.0, 0, 6, f"0,{ty},0", o),
        ("side", "Idle", 0.0, 90, 6, f"0,{ty},0", o),
        ("back", "Idle", 0.0, 180, 6, f"0,{ty},0", o),
        ("quarter", "Idle", 0.0, 30, 22, f"0,{ty},0", o + 0.05),
        ("idle_squash", "Idle", clips["Idle"]["peak"], 30, 22, f"0,{ty},0", o + 0.05),
        ("hop_squash_side", "Hop", 7 / 36.0, 90, 4, f"0,{ty},0", 1.40),
        ("hop_peak", "Hop", clips["Hop"]["peak"], 30, 18, "0,0.62,0", 1.70),
        ("hop_landing", "Hop", 25 / 36.0, 30, 18, f"0,{ty},0", 1.50),
        ("tackle_windup", "Tackle", 9 / 40.0, 52, 17, f"0,{ty},0.10", 1.70),
        ("tackle_peak", "Tackle", clips["Tackle"]["peak"], 52, 17, f"0,{ty},0.24", 1.70),
        ("spit_charge", "SlimeSpit", 16 / 44.0, 40, 18, f"0,{ty},0.04", 1.50),
        ("spit_peak", "SlimeSpit", clips["SlimeSpit"]["peak"], 40, 18, f"0,{ty},0.08", 1.50),
    )
    paths = []
    for name, clip, frac, yaw, pitch, target, ortho in shots:
        paths.append(_capture(renders, name, [GLB_PATH], idx[clip], frac, yaw, pitch, target, ortho, f"Slime v2 | {name.replace('_', ' ')}"))
    _compose_strip(renders, [("front", "Front"), ("side", "Side"), ("back", "Back"), ("quarter", "Quarter")], "turnaround_sheet.png")
    _compose_strip(renders, [("tackle_windup", "Tackle Wind-up"), ("tackle_peak", "Tackle Peak"),
                             ("spit_charge", "Spit Charge"), ("spit_peak", "Spit Peak")], "combat_strip.png",
                   crop=(330, 90, 950, 680))
    paths += [renders / "turnaround_sheet.png", renders / "combat_strip.png"]
    if IBUKI_GLB.exists():
        paths.append(_capture(
            renders, "scale_check_ibuki", [IBUKI_GLB, GLB_PATH], 0, 0.0, 22, 14, "0,0.78,0", 2.45,
            "Scale check: IBUKI (1.5 m) vs Slime v2 (0.87 m)", ("--spacing", "1.10"),
        ))
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="造形・リグ事前検証のみ（Froxel/撮影なし）")
    parser.add_argument("--no-renders", action="store_true", help="C++ 実機撮影を省略する")
    args = parser.parse_args()

    bones = SKELETON["bones"]
    anim_cfg = build_animation_config()
    clips = build_slime_clips(anim_cfg)
    parts = build_slime_v2_parts(INDEX)
    pre = precheck_rig(parts, bones, clips, anim_cfg)
    print(json.dumps({"precheck": pre}, ensure_ascii=False, indent=2), flush=True)
    if args.dry_run:
        return

    metrics = export_rigged_humanoid_glb(
        GLB_PATH, parts, PALETTE, INDEX, bones, clips,
        vox_per_meter=VOX_PER_METER, tile_vox=TILE_VOX,
    )
    report = {
        "glb": str(GLB_PATH),
        "bones": [b["name"] for b in bones],
        "clips": {name: {"frames": anim_cfg["clips"][name]["frames"], "loop": clip["loop"], "peak": round(clip["peak"], 4)}
                  for name, clip in clips.items()},
        "precheck": pre,
        "metrics": metrics,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "slime_v2_rig.json").write_text(
        json.dumps({"skeleton": SKELETON, "animations": anim_cfg, "report": report}, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"slime_v2": metrics}, ensure_ascii=False, indent=2, default=str), flush=True)

    if not args.no_renders:
        for p in capture_renders(clips):
            print(f"render: {p}", flush=True)


if __name__ == "__main__":
    main()
