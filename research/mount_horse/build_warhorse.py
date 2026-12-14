#!/usr/bin/env python3
"""3頭身素体（voxel_base3h_ref, 70.0 vox/m）騎乗対応デフォルメ軍馬ビルダー。

仕様準拠:
  - 密度ティア: 70.0 vox/m 固定（voxel_base3h_ref と完全一致、Mixel ゼロ）
  - 座標系: Y-up, +Z forward（ボクセル空間は Z-up, -Y forward）, Y=0.0 厳密接地
  - 鞍くびれ構造: 胸・臀部幅 36 vox に対し鞍座面幅 24 vox（z=56 vox）へくびれさせ、
    3頭身の短い脚（34 vox・股幅 ±7.5 vox）が馬腹に貫通せず鐙へ自然に着地する
  - 骨格: 21 ボーン剛体リグ（Root + 馬19体節 + Rider_Seat マウントボーン）
    騎乗検証GLBは Rider_Seat 配下に voxel_base3h_ref の15体節を完全同期結合（計36ボーン）
  - メッシュ: ボーン別 2D スライス Greedy Meshing、uint16 インデックス、WEIGHTS_0 byteStride=16
  - マテリアル: 256x1 パレットテクスチャ（3D 局所 AO＋トップライト焼込み、NEAREST + CLAMP_TO_EDGE）
  - アニメーション: 24fps 4 クリップ（Idle 48f / Walk 24f / Gallop 16f / Jump 28f）、FK 接地補正
"""
from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from pygltflib import (
    Accessor,
    Animation,
    AnimationChannel,
    AnimationChannelTarget,
    AnimationSampler,
    Asset,
    Buffer,
    BufferView,
    GLTF2,
    Image as GLTFImage,
    Material,
    Mesh,
    Node,
    PbrMetallicRoughness,
    Primitive,
    Sampler,
    Scene,
    Skin,
    Texture,
    TextureInfo,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts import build_voxel_base3h_ref as base3h

VOX_PER_METER = 70.0
SHAPE = (96, 144, 128)  # (X, Y, Z) Z-up, -Y forward
CX, CY = 48, 72

# ---------------------------------------------------------------------------
# マテリアル ID & パレット定義（鹿毛 bay / 白毛 white）
# ---------------------------------------------------------------------------
# 各マテリアル群を 6 階調（0..5: 最深AO -> ハイライト）に展開して 256x1 パレットへ配置
MAT_GROUPS = (
    "coat",      # 馬体毛色
    "mane",      # たてがみ・尾・下肢ポイント
    "blaze",     # 額の流星・ソックス白斑
    "muzzle",    # 鼻先（柔らかめの肌/暗色）
    "hoof",      # 蹄・鉄鐙
    "leather",   # 鞍・手綱・胸懸レザー
    "cloth",     # 馬衣・鞍褥（クラップ/カパリソン）
    "gold",      # 金具・鋲・胸章・額当て装飾
    "eye",       # 瞳（固定暗色＋白ハイライト）
    "clay",      # 騎乗テスト用 voxel_base3h_ref ニュートラルクレイ
)

COAT_PALETTES: Dict[str, Dict[str, List[Tuple[int, int, int]]]] = {
    "bay": {
        "coat": [
            (72, 34, 22), (96, 48, 30), (122, 63, 38),
            (148, 79, 47), (172, 96, 58), (194, 118, 74),
        ],
        "mane": [
            (22, 18, 22), (32, 26, 30), (44, 36, 40),
            (58, 48, 52), (74, 62, 66), (92, 78, 82),
        ],
        "blaze": [
            (178, 174, 168), (198, 195, 190), (216, 213, 208),
            (230, 228, 224), (242, 240, 236), (250, 249, 246),
        ],
        "muzzle": [
            (46, 34, 32), (62, 48, 46), (78, 62, 58),
            (94, 76, 72), (112, 92, 86), (128, 108, 100),
        ],
        "hoof": [
            (30, 32, 38), (44, 46, 54), (60, 63, 72),
            (78, 82, 94), (98, 104, 118), (122, 128, 144),
        ],
        "leather": [
            (44, 24, 16), (62, 36, 22), (82, 49, 30),
            (102, 64, 40), (124, 80, 52), (144, 96, 66),
        ],
        "cloth": [
            (86, 18, 26), (118, 26, 36), (148, 36, 46),
            (178, 46, 56), (204, 62, 70), (224, 84, 88),
        ],
        "gold": [
            (126, 86, 24), (162, 116, 34), (196, 148, 46),
            (226, 180, 64), (244, 208, 96), (254, 234, 146),
        ],
        "eye": [
            (16, 14, 20), (24, 22, 30), (36, 34, 44),
            (180, 184, 192), (228, 232, 240), (252, 254, 255),
        ],
        "clay": [
            (136, 138, 142), (158, 160, 164), (176, 178, 182),
            (194, 196, 199), (212, 214, 217), (234, 236, 238),
        ],
    },
    "white": {
        "coat": [
            (138, 146, 162), (162, 170, 184), (186, 193, 204),
            (208, 214, 222), (228, 232, 238), (246, 248, 252),
        ],
        "mane": [
            (116, 128, 148), (142, 154, 174), (168, 180, 198),
            (194, 204, 218), (216, 224, 236), (238, 244, 252),
        ],
        "blaze": [
            (188, 192, 200), (206, 210, 218), (222, 226, 232),
            (236, 238, 244), (246, 248, 252), (254, 254, 255),
        ],
        "muzzle": [
            (126, 114, 120), (148, 136, 142), (170, 158, 164),
            (190, 178, 184), (208, 198, 202), (224, 214, 218),
        ],
        "hoof": [
            (48, 52, 62), (66, 72, 84), (86, 94, 108),
            (108, 116, 132), (132, 140, 156), (156, 166, 182),
        ],
        "leather": [
            (66, 36, 20), (88, 50, 28), (112, 66, 38),
            (136, 84, 50), (158, 102, 64), (178, 120, 80),
        ],
        "cloth": [
            (24, 48, 98), (34, 68, 132), (46, 90, 166),
            (62, 114, 198), (86, 140, 222), (118, 168, 240),
        ],
        "gold": [
            (132, 96, 28), (168, 126, 40), (202, 158, 54),
            (230, 190, 74), (246, 216, 108), (255, 240, 158),
        ],
        "eye": [
            (16, 18, 26), (26, 28, 38), (40, 42, 54),
            (180, 184, 194), (228, 232, 242), (252, 254, 255),
        ],
        "clay": [
            (136, 138, 142), (158, 160, 164), (176, 178, 182),
            (194, 196, 199), (212, 214, 217), (234, 236, 238),
        ],
    },
}

MAT_ID = {name: i + 1 for i, name in enumerate(MAT_GROUPS)}


def palette_index_for(mat_id: int, shade: int) -> int:
    """mat_id (1..10), shade (0..5) -> 1..60 のパレットインデックス。"""
    return (mat_id - 1) * 6 + max(0, min(5, shade)) + 1


def build_palette_png(coat: str) -> bytes:
    pal = COAT_PALETTES[coat]
    img = Image.new("RGBA", (256, 1), (0, 0, 0, 255))
    px = img.load()
    for mname, mid in MAT_ID.items():
        ramp = pal[mname]
        for s_idx, (r, g, b) in enumerate(ramp):
            px[palette_index_for(mid, s_idx), 0] = (r, g, b, 255)
    # 騎手シーム暗色 (index 65)
    px[65, 0] = (118, 120, 125, 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------------------
# 骨格定義（馬21ボーン: Root + 19体節 + Rider_Seat）
# ---------------------------------------------------------------------------
HORSE_BONES: List[dict] = [
    {"name": "Root",        "parent": None,         "pivot": [48.0,  72.0,  0.0]},
    {"name": "Pelvis",      "parent": "Root",       "pivot": [48.0,  84.0, 48.0]},
    {"name": "Spine",       "parent": "Pelvis",     "pivot": [48.0,  68.0, 49.0]},
    {"name": "Neck",        "parent": "Spine",      "pivot": [48.0,  45.0, 56.0]},
    {"name": "Head",        "parent": "Neck",       "pivot": [48.0,  34.0, 82.0]},
    {"name": "FrontLeg_L",  "parent": "Spine",      "pivot": [60.0,  48.0, 44.0]},
    {"name": "FrontShin_L", "parent": "FrontLeg_L", "pivot": [60.0,  48.0, 24.0]},
    {"name": "FrontHoof_L", "parent": "FrontShin_L","pivot": [60.0,  48.0,  8.0]},
    {"name": "FrontLeg_R",  "parent": "Spine",      "pivot": [36.0,  48.0, 44.0]},
    {"name": "FrontShin_R", "parent": "FrontLeg_R", "pivot": [36.0,  48.0, 24.0]},
    {"name": "FrontHoof_R", "parent": "FrontShin_R","pivot": [36.0,  48.0,  8.0]},
    {"name": "BackLeg_L",   "parent": "Pelvis",     "pivot": [60.0,  92.0, 46.0]},
    {"name": "BackShin_L",  "parent": "BackLeg_L",  "pivot": [60.0,  94.0, 24.0]},
    {"name": "BackHoof_L",  "parent": "BackShin_L", "pivot": [60.0,  92.0,  8.0]},
    {"name": "BackLeg_R",   "parent": "Pelvis",     "pivot": [36.0,  92.0, 46.0]},
    {"name": "BackShin_R",  "parent": "BackLeg_R",  "pivot": [36.0,  94.0, 24.0]},
    {"name": "BackHoof_R",  "parent": "BackShin_R", "pivot": [36.0,  92.0,  8.0]},
    {"name": "Tail_0",      "parent": "Pelvis",     "pivot": [48.0, 102.0, 54.0]},
    {"name": "Tail_1",      "parent": "Tail_0",     "pivot": [48.0, 112.0, 42.0]},
    # 騎乗ソケット（voxel_base3h_ref の Pelvis ピボット z=40 をそのまま載せる基準点）
    {"name": "Rider_Seat",  "parent": "Spine",      "pivot": [48.0,  69.0, 62.0]},
]

HORSE_SOCKETS: List[dict] = [
    {"name": "Rider_Seat", "parent": "Spine", "pivot": [48.0, 69.0, 62.0]},
    {"name": "Stirrup_L",  "parent": "Spine", "pivot": [62.5, 65.0, 29.0]},
    {"name": "Stirrup_R",  "parent": "Spine", "pivot": [33.5, 65.0, 29.0]},
    {"name": "Rein_L",     "parent": "Head",  "pivot": [56.0, 24.0, 74.0]},
    {"name": "Rein_R",     "parent": "Head",  "pivot": [40.0, 24.0, 74.0]},
]

# 騎乗時の素体オフセット: 素体 Pelvis (48, 48, 40) -> 馬 Rider_Seat (48, 69, 62)
RIDER_SHIFT_VOX = np.array([0.0, 21.0, 22.0], dtype=np.float64)


# ---------------------------------------------------------------------------
# 3D 局所 AO ＋トップライトによる6階調シェーディング
# ---------------------------------------------------------------------------
def compute_shaded_palette(
    occ: np.ndarray,
    mat_grid: np.ndarray,
    bias_grid: np.ndarray,
    fixed_shade: np.ndarray,
) -> np.ndarray:
    occ_f = occ.astype(np.float32)
    sx, sy, sz = occ.shape
    pad = np.pad(occ_f, 1, mode="constant", constant_values=0.0)
    nbr = np.zeros_like(occ_f)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if dx == 0 and dy == 0 and dz == 0:
                    continue
                nbr += pad[1 + dx:1 + dx + sx, 1 + dy:1 + dy + sy, 1 + dz:1 + dz + sz]
    ao = np.clip((nbr - 8.0) / 14.0, 0.0, 1.0)
    up_open = 1.0 - pad[1:1 + sx, 1:1 + sy, 2:2 + sz]
    dn_open = 1.0 - pad[1:1 + sx, 1:1 + sy, 0:sz]
    front_open = 1.0 - pad[1:1 + sx, 0:sy, 1:1 + sz]

    light = 0.50 + 0.24 * up_open - 0.14 * dn_open + 0.07 * front_open - 0.30 * ao + bias_grid
    shade = np.clip(np.round(light * 5.0), 0, 5).astype(np.int32)
    shade = np.where(fixed_shade >= 0, fixed_shade, shade)

    out = np.zeros_like(mat_grid, dtype=np.uint8)
    valid = occ & (mat_grid > 0)
    out[valid] = ((mat_grid[valid].astype(np.int32) - 1) * 6 + shade[valid] + 1).astype(np.uint8)
    return out


# ---------------------------------------------------------------------------
# デフォルメ軍馬ボクセル造形（70 vox/m、鞍くびれ・馬具・たてがみ・尾）
# ---------------------------------------------------------------------------
def build_horse_voxels() -> Tuple[Dict[str, np.ndarray], np.ndarray]:
    bone_names = [b["name"] for b in HORSE_BONES if b["name"] not in ("Root", "Rider_Seat")]
    pid = {n: i + 1 for i, n in enumerate(bone_names)}

    owner = np.zeros(SHAPE, dtype=np.uint8)
    mat = np.zeros(SHAPE, dtype=np.uint8)
    bias = np.zeros(SHAPE, dtype=np.float32)
    fixed = np.full(SHAPE, -1, dtype=np.int8)

    X, Y, Z = np.ogrid[:SHAPE[0], :SHAPE[1], :SHAPE[2]]

    def paint(mask: np.ndarray, part: str, mname: str, bval: float = 0.0, fshade: int = -1, overwrite: bool = True):
        if not overwrite:
            mask = mask & (owner == 0)
        owner[mask] = pid[part]
        mat[mask] = MAT_ID[mname]
        bias[mask] = bval
        fixed[mask] = fshade

    def fill_ellipsoid(
        part: str,
        center: Tuple[float, float, float],
        radii: Tuple[float, float, float],
        mname: str,
        bval: float = 0.0,
        fshade: int = -1,
        power: float = 2.0,
        overwrite: bool = True,
    ):
        cx, cy, cz = center
        rx, ry, rz = radii
        d = (
            np.abs((X - cx) / rx) ** power
            + np.abs((Y - cy) / ry) ** power
            + np.abs((Z - cz) / rz) ** power
        )
        paint(d <= 1.0, part, mname, bval, fshade, overwrite=overwrite)

    def fill_box(
        part: str,
        x0: int, x1: int, y0: int, y1: int, z0: int, z1: int,
        mname: str,
        bval: float = 0.0,
        fshade: int = -1,
        overwrite: bool = True,
    ):
        x0c, x1c = max(0, x0), min(SHAPE[0], x1)
        y0c, y1c = max(0, y0), min(SHAPE[1], y1)
        z0c, z1c = max(0, z0), min(SHAPE[2], z1)
        if x0c >= x1c or y0c >= y1c or z0c >= z1c:
            return
        sl = np.zeros(SHAPE, dtype=bool)
        sl[x0c:x1c, y0c:y1c, z0c:z1c] = True
        paint(sl, part, mname, bval, fshade, overwrite=overwrite)

    def fill_capsule(
        part: str,
        p0: Tuple[float, float, float],
        p1: Tuple[float, float, float],
        r0: Tuple[float, float],
        r1: Tuple[float, float],
        mname: str,
        steps: int = 24,
        bval: float = 0.0,
        fshade: int = -1,
        overwrite: bool = True,
    ):
        for i in range(steps + 1):
            u = i / float(steps)
            cx = p0[0] + (p1[0] - p0[0]) * u
            cy = p0[1] + (p1[1] - p0[1]) * u
            cz = p0[2] + (p1[2] - p0[2]) * u
            rx = r0[0] + (r1[0] - r0[0]) * u
            ry = r0[1] + (r1[1] - r0[1]) * u
            rz = max(rx, ry) * 0.9
            fill_ellipsoid(part, (cx, cy, cz), (rx, ry, rz), mname, bval, fshade, power=2.2, overwrite=overwrite)

    # ------------------------------------------------------------------
    # 1. 胴体・胸・臀部（鞍座面だけ幅 24 vox にくびれさせて 3 頭身騎乗を最適化）
    # ------------------------------------------------------------------
    # 前胸（英雄的な丸い胸板: Y=38..58, 幅 36 vox）
    fill_ellipsoid("Spine", (CX, 49.0, 48.0), (17.5, 13.5, 13.5), "coat", bval=0.05, power=2.3)
    # 鞍下くびれ胴体（Y=56..80: 幅 24 vox = CX±12、背上面 z=55）
    # 楕円断面をY沿いに滑らかにつなぐ
    for yi in range(54, 83):
        t = (yi - 68.0) / 14.0
        waist_rx = 11.4 + 4.8 * (t * t)  # Y=68で最小11.4 (幅23 vox)、前後で胸・臀部へ接続
        waist_rz = 11.5 + 1.2 * (t * t)
        center_z = 45.0 + 1.4 * (t * t)
        d = np.abs((X - CX) / waist_rx) ** 2.2 + np.abs((Z - center_z) / waist_rz) ** 2.2
        m = (Y == yi) & (d <= 1.0)
        part_name = "Spine" if yi <= 76 else "Pelvis"
        paint(m, part_name, "coat", bval=0.02)

    # 臀部・尻（力強い丸い腰: Y=78..104, 幅 36 vox）
    fill_ellipsoid("Pelvis", (CX, 90.0, 49.5), (17.2, 14.5, 13.2), "coat", bval=0.04, power=2.3)
    # 尻上面の自然な張り出し
    fill_ellipsoid("Pelvis", (CX, 93.0, 54.0), (14.5, 10.5, 8.5), "coat", bval=0.06, power=2.2)

    # ------------------------------------------------------------------
    # 2. 馬具：鞍褥（カパリソン）・革鞍・胸懸＆金紋章・鐙（あぶみ）
    # ------------------------------------------------------------------
    # 臀部カパリソン（滑らかな曲面外皮＋金縁＋側面の菱形金紋章）
    rump_shell = (
        (Y >= 79) & (Y <= 101)
        & (Z >= 37) & (Z <= 62)
        & (np.abs((X - CX) / 18.2) ** 2.3 + np.abs((Y - 90.0) / 14.8) ** 2.3 + np.abs((Z - 49.5) / 13.8) ** 2.3 <= 1.0)
        & (np.abs((X - CX) / 15.6) ** 2.3 + np.abs((Y - 90.0) / 12.8) ** 2.3 + np.abs((Z - 49.5) / 11.4) ** 2.3 >= 1.0)
    )
    paint(rump_shell & (Z >= 39), "Pelvis", "cloth", bval=0.05)
    # 裾のゴールドトリム（Z=37..39）と後端ライン
    paint(rump_shell & (Z >= 37) & (Z < 39), "Pelvis", "gold", bval=0.14)
    paint(rump_shell & (Y >= 99) & (Z >= 39) & (Z <= 55), "Pelvis", "gold", bval=0.12)
    # 臀部側面の菱形金紋章（左右対称）
    for side in (-1, 1):
        diamond = (
            (np.abs(Y - 89) + np.abs(Z - 47) <= 3)
            & (side * (X - CX) >= 15) & (side * (X - CX) <= 19)
            & rump_shell
        )
        paint(diamond, "Pelvis", "gold", bval=0.16)

    # 鞍褥（サドルブランケット: 鞍の下に薄く敷き、くびれ幅を壊さないよう X=CX±12 以内に収める）
    fill_box("Spine", CX - 12, CX + 12, 57, 77, 49, 56, "cloth", bval=0.04)
    fill_box("Spine", CX - 12, CX + 12, 57, 77, 47, 49, "gold", bval=0.14)  # 下縁ゴールドトリム

    # 革鞍（Saddle: 座面 Z=55..57, 前橋 pommel Z=62, 後橋 cantle Z=63）
    fill_box("Spine", CX - 10, CX + 10, 60, 76, 55, 57, "leather", bval=0.02)
    # 前橋（Pommel: Y=57..61, Z=56..63）
    fill_box("Spine", CX - 9, CX + 9, 57, 61, 56, 61, "leather", bval=0.05)
    fill_box("Spine", CX - 6, CX + 6, 57, 60, 61, 63, "gold", bval=0.14)
    # 後橋（Cantle: Y=75..78, Z=56..63 — Spine 後端で骨盤と衝突しない位置）
    fill_box("Spine", CX - 10, CX + 10, 75, 78, 56, 62, "leather", bval=0.05)
    fill_box("Spine", CX - 8, CX + 8, 76, 78, 62, 64, "gold", bval=0.14)
    # 腹帯（Girth belt: 腹を一周する革ベルト）
    girth_mask = (Y >= 62) & (Y < 65) & (Z >= 33) & (Z < 55) & (owner == pid["Spine"]) & ((np.abs(X - CX) >= 10) | (Z <= 36))
    paint(girth_mask, "Spine", "leather", bval=-0.04)

    # 鐙革（Stirrup leather）＆ 鉄鐙（騎手の靴底 Z=24..28, Y=64..71 にぴったり整合）
    for side in (-1, 1):
        sx = CX + side * 13
        fill_box("Spine", sx - 1, sx + 1, 65, 67, 29, 54, "leather", bval=0.0)
        ix = CX + side * 14
        fill_box("Spine", ix - 1, ix + 2, 63, 70, 23, 25, "hoof", bval=0.16)  # 踏み板（靴底直下）
        fill_box("Spine", ix - 1, ix + 2, 63, 65, 24, 30, "hoof", bval=0.10)  # 前枠
        fill_box("Spine", ix - 1, ix + 2, 68, 70, 24, 30, "hoof", bval=0.10)  # 後枠
        fill_box("Spine", ix - 1, ix + 2, 64, 69, 29, 31, "gold", bval=0.16)  # 金環

    # 胸懸（Breastcollar）＆ 胸章メダル（Y=35..54, Z=45..50）
    chest_band = (
        (Y >= 35) & (Y <= 54) & (Z >= 46) & (Z < 50)
        & (np.abs((X - CX) / 18.4) ** 2.3 + np.abs((Y - 49.0) / 14.3) ** 2.3 + np.abs((Z - 48.0) / 14.3) ** 2.3 <= 1.0)
        & (np.abs((X - CX) / 16.0) ** 2.3 + np.abs((Y - 49.0) / 12.2) ** 2.3 + np.abs((Z - 48.0) / 12.2) ** 2.3 >= 1.0)
    )
    paint(chest_band, "Spine", "leather", bval=0.04)
    paint(chest_band & ((Y % 4) == 0) & (Z >= 47) & (Z < 49), "Spine", "gold", bval=0.15)
    # 胸正面の中央紋章メダル
    fill_box("Spine", CX - 4, CX + 4, 34, 37, 45, 52, "gold", bval=0.16)
    fill_box("Spine", CX - 2, CX + 2, 33, 36, 47, 50, "cloth", bval=0.08)

    # ------------------------------------------------------------------
    # 3. 首（Neck）＆ たてがみ（Mane）＋ 手綱の首添いライン
    # ------------------------------------------------------------------
    fill_capsule("Neck", (CX, 46.0, 56.0), (CX, 34.0, 84.0), (12.2, 11.2), (9.0, 9.0), "coat", steps=22, bval=0.05)
    fill_capsule("Neck", (CX, 41.5, 54.0), (CX, 31.0, 77.0), (10.0, 8.4), (7.4, 7.2), "coat", steps=14, bval=0.07)
    # 豪華な段付きデフォルメたてがみ（首背側 Y=40..55, Z=58..92）
    for i in range(18):
        u = i / 17.0
        my = 39.5 + 12.0 * u
        mz = 87.5 - 26.5 * u
        wave = 1.6 * math.sin(u * math.pi * 2.5)
        mw = 4.6 + 2.0 * math.sin(u * math.pi)
        fill_ellipsoid("Neck", (CX, my + 2.6, mz), (mw, 4.4, 4.0), "mane", bval=0.04 + 0.03 * math.sin(i), power=2.0)
        for side in (-1, 1):
            fill_ellipsoid(
                "Neck",
                (CX + side * (mw + 1.8), my + 1.8 + 0.4 * wave, mz - 1.2),
                (2.5, 2.8, 3.2),
                "mane",
                bval=0.02,
                power=2.0,
            )
    # 手綱（Reins: ハミ近傍から首横を沿って鞍前橋・騎手の手の位置へ伸びる革紐）
    for side in (-1, 1):
        fill_capsule("Neck", (CX + side * 9.5, 31.0, 73.0), (CX + side * 11.5, 53.0, 68.0), (1.1, 1.1), (1.1, 1.1), "leather", steps=14, bval=0.04)

    # ------------------------------------------------------------------
    # 4. 頭部（Head）：堂々たるデフォルメ軍馬ヘッド（目の飛び出し解消・眉表現・凛々しい耳）
    # ------------------------------------------------------------------
    # 頭蓋（丸みと厚みのあるヒーロー系デフォルメ頭）
    fill_ellipsoid("Head", (CX, 32.5, 86.0), (10.6, 11.4, 10.4), "coat", bval=0.07, power=2.3)
    # 頬（力強い下顎の丸み）
    fill_ellipsoid("Head", (CX, 34.0, 80.5), (10.6, 8.8, 7.6), "coat", bval=0.04, power=2.2)
    # 鼻梁〜マズル（少し長めで気品ある太めマズル: Y=14..31, Z=68..83）
    fill_capsule("Head", (CX, 29.5, 82.5), (CX, 17.5, 72.0), (8.2, 7.8), (6.6, 6.2), "coat", steps=18, bval=0.06)
    # 鼻先（柔らかいマズル色: Y=13..20, Z=67..76）
    fill_ellipsoid("Head", (CX, 16.0, 71.0), (6.8, 4.6, 5.4), "muzzle", bval=0.04, power=2.4)
    # 鼻孔（左右の暗点）
    for side in (-1, 1):
        fill_box("Head", CX + side * 4 - 1, CX + side * 4 + 1, 12, 15, 71, 73, "eye", fshade=0)

    # 額の白い流星（Blaze: 額当ての下から鼻先までスッと通る）
    for i in range(14):
        u = i / 13.0
        by = int(round(25.5 - 9.0 * u))
        bz = int(round(86.5 - 14.0 * u))
        bw = 2 if u < 0.72 else 1
        fill_box("Head", CX - bw, CX + bw, by - 1, by + 2, bz - 1, bz + 2, "blaze", bval=0.10)

    # 耳（大きく凛々しい三角デフォルメ馬耳: Z=94..107）
    for side in (-1, 1):
        ex = CX + side * 7.0
        fill_capsule("Head", (ex, 35.5, 93.5), (ex + side * 1.8, 34.0, 106.0), (3.2, 3.4), (1.4, 1.5), "coat", steps=12, bval=0.06)
        fill_box("Head", int(round(ex)) - 1, int(round(ex)) + 1, 32, 34, 96, 102, "muzzle", bval=-0.10)
    # 前髪（Forelock: 豊かな前髪房）
    fill_capsule("Head", (CX, 34.5, 96.5), (CX, 26.5, 90.0), (4.4, 3.6), (2.4, 2.4), "mane", steps=10, bval=0.05)

    # 瞳（頭側面にフラットに埋め込み、飛び出しゼロ！暗瞳 3x4 + 小さな1x1白ハイライト + 上瞼）
    for side in (-1, 1):
        # 頭蓋の実際の外表面 (owner == Head) にのみ瞳を描画するので絶対に飛び出さない
        side_surface = (
            (owner == pid["Head"])
            & (side * (X - CX) >= 7)
            & (Y >= 25) & (Y < 29)
            & (Z >= 81) & (Z < 85)
        )
        paint(side_surface, "Head", "eye", fshade=0)
        # 1x1x1 の上品な白ハイライト（上前方コーナーのみ）
        glint = side_surface & (Y == 25) & (Z == 84)
        paint(glint, "Head", "eye", fshade=5)
        # 凛々しい上瞼の影眉（Z=85..86）
        brow = (
            (owner == pid["Head"])
            & (side * (X - CX) >= 7)
            & (Y >= 24) & (Y < 30)
            & (Z == 85)
        )
        paint(brow, "Head", "coat", bval=-0.18)

    # 頭絡（Bridle）・額当て（Mini Chamfron）・金ハミ環
    fill_box("Head", CX - 3, CX + 3, 23, 27, 85, 92, "gold", bval=0.14)
    fill_box("Head", CX - 1, CX + 1, 22, 26, 87, 90, "cloth", bval=0.10)  # 額当て中央の宝石/紋色
    for side in (-1, 1):
        fill_box("Head", CX + side * 6 - 1, CX + side * 6 + 2, 19, 22, 69, 77, "leather", bval=0.04)
        fill_capsule("Head", (CX + side * 7.8, 21.0, 73.0), (CX + side * 9.8, 34.0, 87.5), (1.1, 1.1), (1.1, 1.1), "leather", steps=12, bval=0.02)
        fill_box("Head", CX + side * 7 - 1, CX + side * 7 + 2, 18, 21, 69, 72, "gold", bval=0.16)
    fill_box("Head", CX - 7, CX + 7, 19, 22, 75, 77, "leather", bval=0.05)

    # ------------------------------------------------------------------
    # 5. 四肢（前脚・後脚 — 関節の球状オーバーラップで Gallop/Jump 時も隙間ゼロ）
    # ------------------------------------------------------------------
    def build_leg(side_name: str, sx: float, is_front: bool):
        prefix = "Front" if is_front else "Back"
        upper = f"{prefix}Leg_{side_name}"
        shin = f"{prefix}Shin_{side_name}"
        hoof = f"{prefix}Hoof_{side_name}"
        y_hip = 48.0 if is_front else 92.0
        y_knee = 48.0 if is_front else 94.5
        y_ankle = 48.0 if is_front else 92.0

        # 5-1. 上腿・肩/臀部付け根（ピボットZ=44/46を中心に丸くオーバーラップさせて回転時の隙間防止）
        if is_front:
            fill_ellipsoid(upper, (sx, y_hip, 45.0), (6.0, 6.8, 6.4), "coat", bval=0.04, power=2.1)
            fill_capsule(upper, (sx, y_hip, 45.0), (sx, y_knee, 24.0), (5.8, 6.2), (4.4, 4.6), "coat", steps=16, bval=0.03)
        else:
            fill_ellipsoid(upper, (sx, y_hip - 1.0, 46.5), (6.8, 8.2, 7.2), "coat", bval=0.04, power=2.1)
            fill_capsule(upper, (sx, y_hip - 1.0, 46.5), (sx, y_knee, 24.0), (6.5, 7.8), (4.4, 4.8), "coat", steps=18, bval=0.03)

        # 5-2. 脛・管（Cannon: Z=8..25）— 膝/飛節を丸く包んで強屈曲時も割れゼロ
        fill_ellipsoid(shin, (sx, y_knee, 24.0), (4.5, 4.8, 4.4), "coat", bval=0.04, power=2.1)
        fill_capsule(shin, (sx, y_knee, 24.0), (sx, y_ankle, 8.5), (3.8, 4.0), (3.4, 3.6), "mane", steps=14, bval=0.02)
        fill_capsule(shin, (sx, y_ankle, 14.5), (sx, y_ankle, 9.0), (3.6, 3.8), (3.8, 4.0), "blaze", steps=6, bval=0.06)
        fill_ellipsoid(shin, (sx, y_ankle + 3.2, 10.5), (3.2, 2.6, 3.2), "mane", bval=0.02, power=2.0)

        # 5-3. 蹄（Hoof: Z=0..8 — 厳密接地 Z=0、台形状のしっかりした蹄）
        for zi in range(0, 8):
            t = zi / 7.0
            rx = 4.6 - 0.7 * t
            ry = 5.0 - 0.9 * t
            cy_h = y_ankle - 0.8 * (1.0 - t)
            d = np.abs((X - sx) / rx) ** 2.6 + np.abs((Y - cy_h) / ry) ** 2.6
            m = (Z == zi) & (d <= 1.0)
            paint(m, hoof, "hoof", bval=0.06 if zi == 0 else 0.02)
        d_out = np.abs((X - sx) / 4.7) ** 2.6 + np.abs((Y - (y_ankle - 0.8)) / 5.1) ** 2.6
        d_in = np.abs((X - sx) / 3.7) ** 2.6 + np.abs((Y - (y_ankle - 0.8)) / 4.1) ** 2.6
        paint((Z == 0) & (d_out <= 1.0) & (d_in >= 1.0), hoof, "gold", bval=0.04)

    for side_name, sx in (("L", 60.0), ("R", 36.0)):
        build_leg(side_name, sx, is_front=True)
        build_leg(side_name, sx, is_front=False)

    # ------------------------------------------------------------------
    # 6. 尻尾（Tail_0 -> Tail_1: 豊かな2節の流れる尾）
    # ------------------------------------------------------------------
    fill_capsule("Tail_0", (CX, 101.0, 54.0), (CX, 112.0, 42.5), (4.2, 4.2), (5.0, 4.8), "mane", steps=12, bval=0.04)
    fill_capsule("Tail_1", (CX, 112.0, 42.5), (CX, 118.5, 22.0), (5.2, 5.0), (2.4, 2.6), "mane", steps=16, bval=0.03)
    # 尾のボリューム房
    fill_ellipsoid("Tail_1", (CX, 115.5, 32.0), (5.6, 5.2, 7.5), "mane", bval=0.05, power=2.0)

    # 3D 局所 AO ＋トップライト焼込み
    occ = owner > 0
    shaded = compute_shaded_palette(occ, mat, bias, fixed)
    parts: Dict[str, np.ndarray] = {}
    for n in bone_names:
        parts[n] = np.where(owner == pid[n], shaded, 0).astype(np.uint8)
    return parts, occ


# ---------------------------------------------------------------------------
# アニメーション定義（24fps: Idle 48f / Walk 24f / Gallop 16f / Jump 28f）
# ---------------------------------------------------------------------------
def build_horse_animations(include_rider: bool = False) -> dict:
    """馬の基本4モーション（＋騎乗時は Rider_* ボーンの同期モーション）を生成する。"""
    raw = {
        "Idle": {
            "frames": 48,
            "loop": True,
            "ground_clamp": True,
            "bones": {
                "Pelvis": [
                    {"frame": 0,  "euler": [0.5, 0.0, 0.0],  "offset": [0, 0,  0.0]},
                    {"frame": 24, "euler": [1.8, 0.0, 0.0],  "offset": [0, 0, -0.7]},
                    {"frame": 48, "euler": [0.5, 0.0, 0.0],  "offset": [0, 0,  0.0]},
                ],
                "Spine": [
                    {"frame": 0,  "euler": [-0.5, 0.0, 0.0]},
                    {"frame": 24, "euler": [ 1.2, 0.0, 0.0]},
                    {"frame": 48, "euler": [-0.5, 0.0, 0.0]},
                ],
                "Neck": [
                    {"frame": 0,  "euler": [-2.0, 0.0,  0.0]},
                    {"frame": 16, "euler": [ 3.5, 0.0, -3.5]},
                    {"frame": 34, "euler": [ 1.5, 0.0,  3.5]},
                    {"frame": 48, "euler": [-2.0, 0.0,  0.0]},
                ],
                "Head": [
                    {"frame": 0,  "euler": [ 4.0, 0.0,  0.0]},
                    {"frame": 16, "euler": [ 8.5, 0.0, -4.0]},
                    {"frame": 34, "euler": [ 2.0, 0.0,  4.0]},
                    {"frame": 48, "euler": [ 4.0, 0.0,  0.0]},
                ],
                "Tail_0": [
                    {"frame": 0,  "euler": [ 4.0,  0.0,  -5.0]},
                    {"frame": 24, "euler": [ 9.0,  0.0,   6.0]},
                    {"frame": 48, "euler": [ 4.0,  0.0,  -5.0]},
                ],
                "Tail_1": [
                    {"frame": 0,  "euler": [ 3.0,  0.0,  -8.0]},
                    {"frame": 14, "euler": [ 8.0,  0.0,   4.0]},
                    {"frame": 30, "euler": [ 5.0,  0.0,  10.0]},
                    {"frame": 48, "euler": [ 3.0,  0.0,  -8.0]},
                ],
                # 前右脚の軽い息継ぎクッション
                "FrontLeg_L":  [{"frame": 0, "euler": [-1.5, 0, 0]}, {"frame": 24, "euler": [-4.0, 0, 0]}, {"frame": 48, "euler": [-1.5, 0, 0]}],
                "FrontShin_L": [{"frame": 0, "euler": [ 3.0, 0, 0]}, {"frame": 24, "euler": [ 7.0, 0, 0]}, {"frame": 48, "euler": [ 3.0, 0, 0]}],
                "FrontHoof_L": [{"frame": 0, "euler": [-1.5, 0, 0]}, {"frame": 24, "euler": [-3.0, 0, 0]}, {"frame": 48, "euler": [-1.5, 0, 0]}],
                "FrontLeg_R":  [{"frame": 0, "euler": [-1.5, 0, 0]}, {"frame": 24, "euler": [-4.0, 0, 0]}, {"frame": 48, "euler": [-1.5, 0, 0]}],
                "FrontShin_R": [{"frame": 0, "euler": [ 3.0, 0, 0]}, {"frame": 24, "euler": [ 7.0, 0, 0]}, {"frame": 48, "euler": [ 3.0, 0, 0]}],
                "FrontHoof_R": [{"frame": 0, "euler": [-1.5, 0, 0]}, {"frame": 24, "euler": [-3.0, 0, 0]}, {"frame": 48, "euler": [-1.5, 0, 0]}],
                "BackLeg_L":   [{"frame": 0, "euler": [ 1.0, 0, 0]}, {"frame": 24, "euler": [ 3.5, 0, 0]}, {"frame": 48, "euler": [ 1.0, 0, 0]}],
                "BackShin_L":  [{"frame": 0, "euler": [-2.0, 0, 0]}, {"frame": 24, "euler": [-6.0, 0, 0]}, {"frame": 48, "euler": [-2.0, 0, 0]}],
                "BackHoof_L":  [{"frame": 0, "euler": [ 1.0, 0, 0]}, {"frame": 24, "euler": [ 2.5, 0, 0]}, {"frame": 48, "euler": [ 1.0, 0, 0]}],
                "BackLeg_R":   [{"frame": 0, "euler": [ 1.0, 0, 0]}, {"frame": 24, "euler": [ 3.5, 0, 0]}, {"frame": 48, "euler": [ 1.0, 0, 0]}],
                "BackShin_R":  [{"frame": 0, "euler": [-2.0, 0, 0]}, {"frame": 24, "euler": [-6.0, 0, 0]}, {"frame": 48, "euler": [-2.0, 0, 0]}],
                "BackHoof_R":  [{"frame": 0, "euler": [ 1.0, 0, 0]}, {"frame": 24, "euler": [ 2.5, 0, 0]}, {"frame": 48, "euler": [ 1.0, 0, 0]}],
            },
        },
        "Walk": {
            "frames": 24,
            "loop": True,
            "ground_clamp": True,
            "bones": {
                "Pelvis": [
                    {"frame": 0,  "euler": [ 1.5, -1.8, -2.5], "offset": [0, 0, -0.4]},
                    {"frame": 6,  "euler": [-1.0,  0.0,  0.0], "offset": [0, 0,  0.8]},
                    {"frame": 12, "euler": [ 1.5,  1.8,  2.5], "offset": [0, 0, -0.4]},
                    {"frame": 18, "euler": [-1.0,  0.0,  0.0], "offset": [0, 0,  0.8]},
                    {"frame": 24, "euler": [ 1.5, -1.8, -2.5], "offset": [0, 0, -0.4]},
                ],
                "Spine": [
                    {"frame": 0,  "euler": [ 1.0,  1.2,  3.0]},
                    {"frame": 6,  "euler": [-1.0,  0.0,  0.0]},
                    {"frame": 12, "euler": [ 1.0, -1.2, -3.0]},
                    {"frame": 18, "euler": [-1.0,  0.0,  0.0]},
                    {"frame": 24, "euler": [ 1.0,  1.2,  3.0]},
                ],
                "Neck": [
                    {"frame": 0,  "euler": [ 5.5, 0.0, -2.0]},
                    {"frame": 6,  "euler": [-2.0, 0.0,  0.0]},
                    {"frame": 12, "euler": [ 5.5, 0.0,  2.0]},
                    {"frame": 18, "euler": [-2.0, 0.0,  0.0]},
                    {"frame": 24, "euler": [ 5.5, 0.0, -2.0]},
                ],
                "Head": [
                    {"frame": 0,  "euler": [ 3.0, 0.0,  1.5]},
                    {"frame": 6,  "euler": [ 9.5, 0.0,  0.0]},
                    {"frame": 12, "euler": [ 3.0, 0.0, -1.5]},
                    {"frame": 18, "euler": [ 9.5, 0.0,  0.0]},
                    {"frame": 24, "euler": [ 3.0, 0.0,  1.5]},
                ],
                # 4拍子常歩 (FL phase 0, BR phase 6, FR phase 12, BL phase 18)
                "FrontLeg_L": [
                    {"frame": 0,  "euler": [-22.0, 0, 0]}, {"frame": 6,  "euler": [ -2.0, 0, 0]},
                    {"frame": 12, "euler": [ 20.0, 0, 0]}, {"frame": 18, "euler": [-14.0, 0, 0]},
                    {"frame": 24, "euler": [-22.0, 0, 0]},
                ],
                "FrontShin_L": [
                    {"frame": 0,  "euler": [  6.0, 0, 0]}, {"frame": 6,  "euler": [  4.0, 0, 0]},
                    {"frame": 12, "euler": [ 14.0, 0, 0]}, {"frame": 18, "euler": [ 38.0, 0, 0]},
                    {"frame": 24, "euler": [  6.0, 0, 0]},
                ],
                "FrontHoof_L": [
                    {"frame": 0,  "euler": [ 12.0, 0, 0]}, {"frame": 6,  "euler": [ -2.0, 0, 0]},
                    {"frame": 12, "euler": [-20.0, 0, 0]}, {"frame": 18, "euler": [-12.0, 0, 0]},
                    {"frame": 24, "euler": [ 12.0, 0, 0]},
                ],
                "FrontLeg_R": [
                    {"frame": 0,  "euler": [ 20.0, 0, 0]}, {"frame": 6,  "euler": [-14.0, 0, 0]},
                    {"frame": 12, "euler": [-22.0, 0, 0]}, {"frame": 18, "euler": [ -2.0, 0, 0]},
                    {"frame": 24, "euler": [ 20.0, 0, 0]},
                ],
                "FrontShin_R": [
                    {"frame": 0,  "euler": [ 14.0, 0, 0]}, {"frame": 6,  "euler": [ 38.0, 0, 0]},
                    {"frame": 12, "euler": [  6.0, 0, 0]}, {"frame": 18, "euler": [  4.0, 0, 0]},
                    {"frame": 24, "euler": [ 14.0, 0, 0]},
                ],
                "FrontHoof_R": [
                    {"frame": 0,  "euler": [-20.0, 0, 0]}, {"frame": 6,  "euler": [-12.0, 0, 0]},
                    {"frame": 12, "euler": [ 12.0, 0, 0]}, {"frame": 18, "euler": [ -2.0, 0, 0]},
                    {"frame": 24, "euler": [-20.0, 0, 0]},
                ],
                "BackLeg_L": [
                    {"frame": 0,  "euler": [ -8.0, 0, 0]}, {"frame": 6,  "euler": [ 18.0, 0, 0]},
                    {"frame": 12, "euler": [ 10.0, 0, 0]}, {"frame": 18, "euler": [-20.0, 0, 0]},
                    {"frame": 24, "euler": [ -8.0, 0, 0]},
                ],
                "BackShin_L": [
                    {"frame": 0,  "euler": [-14.0, 0, 0]}, {"frame": 6,  "euler": [ -8.0, 0, 0]},
                    {"frame": 12, "euler": [-28.0, 0, 0]}, {"frame": 18, "euler": [ -6.0, 0, 0]},
                    {"frame": 24, "euler": [-14.0, 0, 0]},
                ],
                "BackHoof_L": [
                    {"frame": 0,  "euler": [ 16.0, 0, 0]}, {"frame": 6,  "euler": [-10.0, 0, 0]},
                    {"frame": 12, "euler": [ 12.0, 0, 0]}, {"frame": 18, "euler": [ 18.0, 0, 0]},
                    {"frame": 24, "euler": [ 16.0, 0, 0]},
                ],
                "BackLeg_R": [
                    {"frame": 0,  "euler": [ 10.0, 0, 0]}, {"frame": 6,  "euler": [-20.0, 0, 0]},
                    {"frame": 12, "euler": [ -8.0, 0, 0]}, {"frame": 18, "euler": [ 18.0, 0, 0]},
                    {"frame": 24, "euler": [ 10.0, 0, 0]},
                ],
                "BackShin_R": [
                    {"frame": 0,  "euler": [-28.0, 0, 0]}, {"frame": 6,  "euler": [ -6.0, 0, 0]},
                    {"frame": 12, "euler": [-14.0, 0, 0]}, {"frame": 18, "euler": [ -8.0, 0, 0]},
                    {"frame": 24, "euler": [-28.0, 0, 0]},
                ],
                "BackHoof_R": [
                    {"frame": 0,  "euler": [ 12.0, 0, 0]}, {"frame": 6,  "euler": [ 18.0, 0, 0]},
                    {"frame": 12, "euler": [ 16.0, 0, 0]}, {"frame": 18, "euler": [-10.0, 0, 0]},
                    {"frame": 24, "euler": [ 12.0, 0, 0]},
                ],
                "Tail_0": [
                    {"frame": 0, "euler": [10.0, 0, -6.0]}, {"frame": 12, "euler": [14.0, 0, 6.0]}, {"frame": 24, "euler": [10.0, 0, -6.0]},
                ],
                "Tail_1": [
                    {"frame": 0, "euler": [ 6.0, 0, -9.0]}, {"frame": 12, "euler": [ 8.0, 0, 9.0]}, {"frame": 24, "euler": [ 6.0, 0, -9.0]},
                ],
            },
        },
        "Gallop": {
            "frames": 16,
            "loop": True,
            "ground_clamp": False,
            "bones": {
                "Pelvis": [
                    {"frame": 0,  "euler": [ -9.0, 0, 0], "offset": [0, 0,  1.5]},
                    {"frame": 4,  "euler": [  7.0, 0, 0], "offset": [0, 0,  5.5]},  # 伸展・滞空
                    {"frame": 8,  "euler": [ 10.0, 0, 0], "offset": [0, 0, -0.5]},  # 前脚着地
                    {"frame": 12, "euler": [ -4.0, 0, 0], "offset": [0, 0,  2.5]},  # 収縮・後脚蹴り込み
                    {"frame": 16, "euler": [ -9.0, 0, 0], "offset": [0, 0,  1.5]},
                ],
                "Spine": [
                    {"frame": 0,  "euler": [ -6.0, 0, 0]},
                    {"frame": 4,  "euler": [  5.0, 0, 0]},
                    {"frame": 8,  "euler": [  6.0, 0, 0]},
                    {"frame": 12, "euler": [ -5.0, 0, 0]},
                    {"frame": 16, "euler": [ -6.0, 0, 0]},
                ],
                "Neck": [
                    {"frame": 0,  "euler": [ 12.0, 0, 0]},
                    {"frame": 4,  "euler": [ 24.0, 0, 0]},  # 疾走で首を前へ伸ばす
                    {"frame": 8,  "euler": [  8.0, 0, 0]},
                    {"frame": 12, "euler": [ 18.0, 0, 0]},
                    {"frame": 16, "euler": [ 12.0, 0, 0]},
                ],
                "Head": [
                    {"frame": 0,  "euler": [  4.0, 0, 0]},
                    {"frame": 4,  "euler": [ -8.0, 0, 0]},
                    {"frame": 8,  "euler": [  8.0, 0, 0]},
                    {"frame": 12, "euler": [ -2.0, 0, 0]},
                    {"frame": 16, "euler": [  4.0, 0, 0]},
                ],
                "FrontLeg_L": [
                    {"frame": 0,  "euler": [-44.0, 0, 0]}, {"frame": 4,  "euler": [-26.0, 0, 0]},
                    {"frame": 8,  "euler": [ 24.0, 0, 0]}, {"frame": 12, "euler": [ 38.0, 0, 0]},
                    {"frame": 16, "euler": [-44.0, 0, 0]},
                ],
                "FrontShin_L": [
                    {"frame": 0,  "euler": [ 14.0, 0, 0]}, {"frame": 4,  "euler": [  8.0, 0, 0]},
                    {"frame": 8,  "euler": [ 26.0, 0, 0]}, {"frame": 12, "euler": [ 62.0, 0, 0]},
                    {"frame": 16, "euler": [ 14.0, 0, 0]},
                ],
                "FrontHoof_L": [
                    {"frame": 0,  "euler": [ 18.0, 0, 0]}, {"frame": 4,  "euler": [ 10.0, 0, 0]},
                    {"frame": 8,  "euler": [-24.0, 0, 0]}, {"frame": 12, "euler": [-30.0, 0, 0]},
                    {"frame": 16, "euler": [ 18.0, 0, 0]},
                ],
                "FrontLeg_R": [
                    {"frame": 0,  "euler": [-30.0, 0, 0]}, {"frame": 4,  "euler": [-48.0, 0, 0]},
                    {"frame": 8,  "euler": [  6.0, 0, 0]}, {"frame": 12, "euler": [ 44.0, 0, 0]},
                    {"frame": 16, "euler": [-30.0, 0, 0]},
                ],
                "FrontShin_R": [
                    {"frame": 0,  "euler": [ 46.0, 0, 0]}, {"frame": 4,  "euler": [ 10.0, 0, 0]},
                    {"frame": 8,  "euler": [ 10.0, 0, 0]}, {"frame": 12, "euler": [ 56.0, 0, 0]},
                    {"frame": 16, "euler": [ 46.0, 0, 0]},
                ],
                "FrontHoof_R": [
                    {"frame": 0,  "euler": [-14.0, 0, 0]}, {"frame": 4,  "euler": [ 16.0, 0, 0]},
                    {"frame": 8,  "euler": [-10.0, 0, 0]}, {"frame": 12, "euler": [-28.0, 0, 0]},
                    {"frame": 16, "euler": [-14.0, 0, 0]},
                ],
                "BackLeg_L": [
                    {"frame": 0,  "euler": [ 38.0, 0, 0]}, {"frame": 4,  "euler": [ 42.0, 0, 0]},
                    {"frame": 8,  "euler": [-26.0, 0, 0]}, {"frame": 12, "euler": [-36.0, 0, 0]},
                    {"frame": 16, "euler": [ 38.0, 0, 0]},
                ],
                "BackShin_L": [
                    {"frame": 0,  "euler": [-16.0, 0, 0]}, {"frame": 4,  "euler": [-38.0, 0, 0]},
                    {"frame": 8,  "euler": [-32.0, 0, 0]}, {"frame": 12, "euler": [-10.0, 0, 0]},
                    {"frame": 16, "euler": [-16.0, 0, 0]},
                ],
                "BackHoof_L": [
                    {"frame": 0,  "euler": [-20.0, 0, 0]}, {"frame": 4,  "euler": [-10.0, 0, 0]},
                    {"frame": 8,  "euler": [ 24.0, 0, 0]}, {"frame": 12, "euler": [ 18.0, 0, 0]},
                    {"frame": 16, "euler": [-20.0, 0, 0]},
                ],
                "BackLeg_R": [
                    {"frame": 0,  "euler": [ 26.0, 0, 0]}, {"frame": 4,  "euler": [ 46.0, 0, 0]},
                    {"frame": 8,  "euler": [-10.0, 0, 0]}, {"frame": 12, "euler": [-42.0, 0, 0]},
                    {"frame": 16, "euler": [ 26.0, 0, 0]},
                ],
                "BackShin_R": [
                    {"frame": 0,  "euler": [-12.0, 0, 0]}, {"frame": 4,  "euler": [-32.0, 0, 0]},
                    {"frame": 8,  "euler": [-42.0, 0, 0]}, {"frame": 12, "euler": [-12.0, 0, 0]},
                    {"frame": 16, "euler": [-12.0, 0, 0]},
                ],
                "BackHoof_R": [
                    {"frame": 0,  "euler": [-16.0, 0, 0]}, {"frame": 4,  "euler": [-14.0, 0, 0]},
                    {"frame": 8,  "euler": [ 26.0, 0, 0]}, {"frame": 12, "euler": [ 22.0, 0, 0]},
                    {"frame": 16, "euler": [-16.0, 0, 0]},
                ],
                "Tail_0": [
                    {"frame": 0, "euler": [34.0, 0, 0]}, {"frame": 8, "euler": [48.0, 0, 0]}, {"frame": 16, "euler": [34.0, 0, 0]},
                ],
                "Tail_1": [
                    {"frame": 0, "euler": [22.0, 0, 0]}, {"frame": 8, "euler": [32.0, 0, 0]}, {"frame": 16, "euler": [22.0, 0, 0]},
                ],
            },
        },
        "Jump": {
            "frames": 28,
            "loop": False,
            "ground_clamp": False,
            "bones": {
                # 予備沈み込み -> 前脚跳ね上げ（いななき跳躍）-> 滞空 -> 着地吸収 -> 立ち戻り
                "Pelvis": [
                    {"frame": 0,  "euler": [  0.0, 0, 0], "offset": [0, 0,  0.0]},
                    {"frame": 5,  "euler": [  5.0, 0, 0], "offset": [0, 0, -4.5]},
                    {"frame": 11, "euler": [-20.0, 0, 0], "offset": [0, 0, 11.0]},
                    {"frame": 16, "euler": [  4.0, 0, 0], "offset": [0, 0, 13.0]},
                    {"frame": 22, "euler": [ 10.0, 0, 0], "offset": [0, 0, -3.5]},
                    {"frame": 28, "euler": [  0.0, 0, 0], "offset": [0, 0,  0.0]},
                ],
                "Spine": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]},
                    {"frame": 5,  "euler": [  4.0, 0, 0]},
                    {"frame": 11, "euler": [-10.0, 0, 0]},
                    {"frame": 16, "euler": [  5.0, 0, 0]},
                    {"frame": 22, "euler": [  6.0, 0, 0]},
                    {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "Neck": [
                    {"frame": 0,  "euler": [ -2.0, 0, 0]},
                    {"frame": 5,  "euler": [ 14.0, 0, 0]},
                    {"frame": 11, "euler": [-12.0, 0, 0]},
                    {"frame": 16, "euler": [ 16.0, 0, 0]},
                    {"frame": 22, "euler": [ 10.0, 0, 0]},
                    {"frame": 28, "euler": [ -2.0, 0, 0]},
                ],
                "Head": [
                    {"frame": 0,  "euler": [  4.0, 0, 0]},
                    {"frame": 5,  "euler": [ 10.0, 0, 0]},
                    {"frame": 11, "euler": [ 18.0, 0, 0]},
                    {"frame": 16, "euler": [ -4.0, 0, 0]},
                    {"frame": 22, "euler": [ 10.0, 0, 0]},
                    {"frame": 28, "euler": [  4.0, 0, 0]},
                ],
                "FrontLeg_L": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-12.0, 0, 0]},
                    {"frame": 11, "euler": [-58.0, 0, 0]}, {"frame": 16, "euler": [-42.0, 0, 0]},
                    {"frame": 22, "euler": [-16.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "FrontShin_L": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [ 22.0, 0, 0]},
                    {"frame": 11, "euler": [ 58.0, 0, 0]}, {"frame": 16, "euler": [ 24.0, 0, 0]},
                    {"frame": 22, "euler": [ 26.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "FrontHoof_L": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-12.0, 0, 0]},
                    {"frame": 11, "euler": [-18.0, 0, 0]}, {"frame": 16, "euler": [ 12.0, 0, 0]},
                    {"frame": 22, "euler": [-12.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "FrontLeg_R": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-12.0, 0, 0]},
                    {"frame": 11, "euler": [-48.0, 0, 0]}, {"frame": 16, "euler": [-46.0, 0, 0]},
                    {"frame": 22, "euler": [-16.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "FrontShin_R": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [ 22.0, 0, 0]},
                    {"frame": 11, "euler": [ 50.0, 0, 0]}, {"frame": 16, "euler": [ 20.0, 0, 0]},
                    {"frame": 22, "euler": [ 26.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "FrontHoof_R": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-12.0, 0, 0]},
                    {"frame": 11, "euler": [-16.0, 0, 0]}, {"frame": 16, "euler": [ 14.0, 0, 0]},
                    {"frame": 22, "euler": [-12.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "BackLeg_L": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-16.0, 0, 0]},
                    {"frame": 11, "euler": [ 34.0, 0, 0]}, {"frame": 16, "euler": [ 46.0, 0, 0]},
                    {"frame": 22, "euler": [-18.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "BackShin_L": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-26.0, 0, 0]},
                    {"frame": 11, "euler": [-18.0, 0, 0]}, {"frame": 16, "euler": [-42.0, 0, 0]},
                    {"frame": 22, "euler": [-24.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "BackHoof_L": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [ 20.0, 0, 0]},
                    {"frame": 11, "euler": [-12.0, 0, 0]}, {"frame": 16, "euler": [-10.0, 0, 0]},
                    {"frame": 22, "euler": [ 20.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "BackLeg_R": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-16.0, 0, 0]},
                    {"frame": 11, "euler": [ 34.0, 0, 0]}, {"frame": 16, "euler": [ 46.0, 0, 0]},
                    {"frame": 22, "euler": [-18.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "BackShin_R": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [-26.0, 0, 0]},
                    {"frame": 11, "euler": [-18.0, 0, 0]}, {"frame": 16, "euler": [-42.0, 0, 0]},
                    {"frame": 22, "euler": [-24.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "BackHoof_R": [
                    {"frame": 0,  "euler": [  0.0, 0, 0]}, {"frame": 5,  "euler": [ 20.0, 0, 0]},
                    {"frame": 11, "euler": [-12.0, 0, 0]}, {"frame": 16, "euler": [-10.0, 0, 0]},
                    {"frame": 22, "euler": [ 20.0, 0, 0]}, {"frame": 28, "euler": [  0.0, 0, 0]},
                ],
                "Tail_0": [
                    {"frame": 0, "euler": [4.0, 0, 0]}, {"frame": 11, "euler": [38.0, 0, 0]},
                    {"frame": 16, "euler": [46.0, 0, 0]}, {"frame": 28, "euler": [4.0, 0, 0]},
                ],
                "Tail_1": [
                    {"frame": 0, "euler": [3.0, 0, 0]}, {"frame": 11, "euler": [28.0, 0, 0]},
                    {"frame": 16, "euler": [34.0, 0, 0]}, {"frame": 28, "euler": [3.0, 0, 0]},
                ],
            },
        },
    }

    if include_rider:
        # 騎手の基本騎乗姿勢（鞍くびれをまたいで鐙に収まる開脚＋手綱保持ポーズ）
        # Thigh_L: rx=-28 (前振り), ry=-30 (左外開き), Shin_L: rx=+36 (膝曲げ), ry=+22 (鐙へ戻す)
        # UpperArm_L: rx=-36 (前出し), ry=+22 (A-pose 30.5度から内側へ寄せて手綱位置へ)
        def add_rider_pose(
            clip_bones: dict,
            frames: int,
            spine_keys: List[dict],
            head_keys: List[dict],
            arm_l_rx: float,
            arm_r_rx: float,
            pelvis_z_bob: List[Tuple[int, float]] | None = None,
        ):
            if pelvis_z_bob:
                clip_bones["Rider_Pelvis"] = [
                    {"frame": f, "euler": [0.0, 0.0, 0.0], "offset": [0.0, 0.0, dz]}
                    for f, dz in pelvis_z_bob
                ]
            else:
                clip_bones["Rider_Pelvis"] = [
                    {"frame": 0, "euler": [0.0, 0.0, 0.0]},
                    {"frame": frames, "euler": [0.0, 0.0, 0.0]},
                ]
            clip_bones["Rider_Spine"] = spine_keys
            clip_bones["Rider_Head"] = head_keys
            clip_bones["Rider_Thigh_L"] = [
                {"frame": 0, "euler": [-26.0, -32.0, -6.0]},
                {"frame": frames, "euler": [-26.0, -32.0, -6.0]},
            ]
            clip_bones["Rider_Shin_L"] = [
                {"frame": 0, "euler": [34.0, 20.0, 0.0]},
                {"frame": frames, "euler": [34.0, 20.0, 0.0]},
            ]
            clip_bones["Rider_Foot_L"] = [
                {"frame": 0, "euler": [-8.0, 0.0, 0.0]},
                {"frame": frames, "euler": [-8.0, 0.0, 0.0]},
            ]
            clip_bones["Rider_Thigh_R"] = [
                {"frame": 0, "euler": [-26.0, 32.0, 6.0]},
                {"frame": frames, "euler": [-26.0, 32.0, 6.0]},
            ]
            clip_bones["Rider_Shin_R"] = [
                {"frame": 0, "euler": [34.0, -20.0, 0.0]},
                {"frame": frames, "euler": [34.0, -20.0, 0.0]},
            ]
            clip_bones["Rider_Foot_R"] = [
                {"frame": 0, "euler": [-8.0, 0.0, 0.0]},
                {"frame": frames, "euler": [-8.0, 0.0, 0.0]},
            ]
            clip_bones["Rider_UpperArm_L"] = [
                {"frame": 0, "euler": [arm_l_rx, 26.0, 8.0]},
                {"frame": frames, "euler": [arm_l_rx, 26.0, 8.0]},
            ]
            clip_bones["Rider_Forearm_L"] = [
                {"frame": 0, "euler": [-42.0, 12.0, 0.0]},
                {"frame": frames, "euler": [-42.0, 12.0, 0.0]},
            ]
            clip_bones["Rider_Hand_L"] = [
                {"frame": 0, "euler": [0.0, 0.0, 0.0]},
                {"frame": frames, "euler": [0.0, 0.0, 0.0]},
            ]
            clip_bones["Rider_UpperArm_R"] = [
                {"frame": 0, "euler": [arm_r_rx, -26.0, -8.0]},
                {"frame": frames, "euler": [arm_r_rx, -26.0, -8.0]},
            ]
            clip_bones["Rider_Forearm_R"] = [
                {"frame": 0, "euler": [-42.0, -12.0, 0.0]},
                {"frame": frames, "euler": [-42.0, -12.0, 0.0]},
            ]
            clip_bones["Rider_Hand_R"] = [
                {"frame": 0, "euler": [0.0, 0.0, 0.0]},
                {"frame": frames, "euler": [0.0, 0.0, 0.0]},
            ]

        add_rider_pose(
            raw["Idle"]["bones"], 48,
            spine_keys=[{"frame": 0, "euler": [3.0, 0, 0]}, {"frame": 24, "euler": [5.5, 0, 0]}, {"frame": 48, "euler": [3.0, 0, 0]}],
            head_keys=[{"frame": 0, "euler": [-2.0, 0, 0]}, {"frame": 24, "euler": [-4.0, 0, 2.0]}, {"frame": 48, "euler": [-2.0, 0, 0]}],
            arm_l_rx=-30.0, arm_r_rx=-30.0,
        )
        add_rider_pose(
            raw["Walk"]["bones"], 24,
            spine_keys=[{"frame": 0, "euler": [5.0, 0, 2.0]}, {"frame": 12, "euler": [5.0, 0, -2.0]}, {"frame": 24, "euler": [5.0, 0, 2.0]}],
            head_keys=[{"frame": 0, "euler": [-4.0, 0, -2.0]}, {"frame": 12, "euler": [-4.0, 0, 2.0]}, {"frame": 24, "euler": [-4.0, 0, -2.0]}],
            arm_l_rx=-34.0, arm_r_rx=-34.0,
        )
        add_rider_pose(
            raw["Gallop"]["bones"], 16,
            spine_keys=[
                {"frame": 0, "euler": [20.0, 0, 0]}, {"frame": 4, "euler": [14.0, 0, 0]},
                {"frame": 8, "euler": [16.0, 0, 0]}, {"frame": 16, "euler": [20.0, 0, 0]},
            ],
            head_keys=[
                {"frame": 0, "euler": [-14.0, 0, 0]}, {"frame": 4, "euler": [-10.0, 0, 0]},
                {"frame": 8, "euler": [-12.0, 0, 0]}, {"frame": 16, "euler": [-14.0, 0, 0]},
            ],
            arm_l_rx=-44.0, arm_r_rx=-44.0,
            pelvis_z_bob=[(0, 1.2), (4, 0.5), (8, 1.8), (12, 0.8), (16, 1.2)],
        )
        add_rider_pose(
            raw["Jump"]["bones"], 28,
            spine_keys=[
                {"frame": 0, "euler": [4.0, 0, 0]}, {"frame": 5, "euler": [12.0, 0, 0]},
                {"frame": 11, "euler": [30.0, 0, 0]}, {"frame": 16, "euler": [14.0, 0, 0]},
                {"frame": 22, "euler": [2.0, 0, 0]}, {"frame": 28, "euler": [4.0, 0, 0]},
            ],
            head_keys=[
                {"frame": 0, "euler": [-2.0, 0, 0]}, {"frame": 11, "euler": [-16.0, 0, 0]},
                {"frame": 22, "euler": [-4.0, 0, 0]}, {"frame": 28, "euler": [-2.0, 0, 0]},
            ],
            arm_l_rx=-42.0, arm_r_rx=-42.0,
            pelvis_z_bob=[(0, 0.0), (11, 2.2), (16, 1.8), (22, 0.4), (28, 0.0)],
        )

    def sample_bone_track(keys: List[dict], frames: int, fps: int = 24) -> List[dict]:
        keys = sorted(keys, key=lambda k: int(k["frame"]))
        track = [{"time": f / float(fps), "euler": [0.0, 0.0, 0.0], "offset": [0.0, 0.0, 0.0]} for f in range(frames + 1)]
        for channel in ("euler", "offset"):
            if not any(channel in k for k in keys):
                continue
            default = [0.0, 0.0, 0.0]
            arr = np.zeros((frames + 1, 3), dtype=np.float64)
            f_first = int(keys[0]["frame"])
            f_last = int(keys[-1]["frame"])
            arr[:f_first + 1] = keys[0].get(channel, default)
            arr[f_last:] = keys[-1].get(channel, default)
            for k0, k1 in zip(keys, keys[1:]):
                f0, f1 = int(k0["frame"]), int(k1["frame"])
                v0 = np.asarray(k0.get(channel, default), dtype=np.float64)
                v1 = np.asarray(k1.get(channel, default), dtype=np.float64)
                if f1 <= f0:
                    arr[f1] = v1
                    continue
                mode = k1.get(f"{channel}_ease", k1.get("ease", "smooth"))
                idx = np.arange(f0, f1 + 1)
                u = (idx - f0) / float(f1 - f0)
                w = base3h.ease_t(u, mode)[:, None]
                arr[f0:f1 + 1] = v0 + (v1 - v0) * w
            for sample, val in zip(track, arr.tolist()):
                sample[channel] = val
        return track

    sampled = {}
    for cname, cfg in raw.items():
        frames = int(cfg["frames"])
        tracks = {}
        for bname, keys in cfg["bones"].items():
            tracks[bname] = sample_bone_track(keys, frames, 24)
        sampled[cname] = {
            "frames": frames,
            "loop": bool(cfg["loop"]),
            "ground_clamp": bool(cfg["ground_clamp"]),
            "bones": tracks,
        }
    return sampled


# ---------------------------------------------------------------------------
# 騎乗テスト用 voxel_base3h_ref 結合ユーティリティ
# ---------------------------------------------------------------------------
def build_rider_meshes_in_horse_space() -> Tuple[List[dict], Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]]:
    """正式素体 voxel_base3h_ref のメッシュと骨格を Rider_Seat 配下へ変換して返す。"""
    body_parts, _ = base3h.build_body_voxels()
    arm_l_parts, arm_l_pivot = base3h.build_arm_local_voxels("L")
    arm_r_parts, arm_r_pivot = base3h.build_arm_local_voxels("R")

    # voxel_base3h_ref のパレット値 (1..8) を本ビルダーの clay パレット (55..60, seam=65) へ写像
    clay_map = {
        1: palette_index_for(MAT_ID["clay"], 0),
        2: palette_index_for(MAT_ID["clay"], 1),
        3: palette_index_for(MAT_ID["clay"], 2),
        4: palette_index_for(MAT_ID["clay"], 3),
        5: palette_index_for(MAT_ID["clay"], 4),
        6: palette_index_for(MAT_ID["clay"], 4),
        7: palette_index_for(MAT_ID["clay"], 5),
        8: 65,  # seam_d
    }

    def remap_grid(g: np.ndarray) -> np.ndarray:
        out = np.zeros_like(g, dtype=np.uint8)
        for k, v in clay_map.items():
            out[g == k] = v
        return out

    rider_meshes: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {}
    for name in base3h.BODY_PART_NAMES:
        pos, nrm, uv, idx = base3h.greedy_mesh_part(remap_grid(body_parts[name]))
        pos = pos + RIDER_SHIFT_VOX.astype(np.float32)
        rider_meshes[f"Rider_{name}"] = (pos, nrm, uv, idx)

    for side, parts, lpivot in (("L", arm_l_parts, arm_l_pivot), ("R", arm_r_parts, arm_r_pivot)):
        sh_name = f"UpperArm_{side}"
        sh_pivot = np.array([b["pivot"] for b in base3h.BONES if b["name"] == sh_name][0], dtype=np.float64)
        angle = math.radians(-base3h.ARM_ANGLE_DEG if side == "L" else +base3h.ARM_ANGLE_DEG)
        for name, grid in parts.items():
            pos, nrm, uv, idx = base3h.greedy_mesh_part(remap_grid(grid))
            if len(pos) > 0:
                pos = base3h.rotate_y_vox(pos - lpivot.astype(np.float32), angle) + sh_pivot.astype(np.float32)
                nrm = base3h.rotate_y_vox(nrm, angle)
                pos = pos + RIDER_SHIFT_VOX.astype(np.float32)
            rider_meshes[f"Rider_{name}"] = (pos, nrm, uv, idx)

    rider_bones: List[dict] = []
    for b in base3h.BONES:
        if b["name"] == "Root":
            continue
        parent = "Rider_Seat" if b["parent"] == "Root" else f"Rider_{b['parent']}"
        piv = [b["pivot"][i] + float(RIDER_SHIFT_VOX[i]) for i in range(3)]
        rider_bones.append({"name": f"Rider_{b['name']}", "parent": parent, "pivot": piv})
    return rider_bones, rider_meshes


def audit_rider_horse_clearance(
    bones: List[dict],
    clips: dict,
    horse_meshes: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    rider_meshes: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
) -> dict:
    """騎乗時の騎手下肢（Thigh/Shin/Foot）と馬体（Spine/Pelvis）の距離・貫通を定量検査する。"""
    piv = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in bones}

    def transform_pts(bname: str, pts: np.ndarray, wpos: dict, wrot: dict) -> np.ndarray:
        rel = pts - piv[bname]
        qx, qy, qz, qw = wrot[bname]
        qvec = np.array([qx, qy, qz], dtype=np.float64)
        t = 2.0 * np.cross(qvec, rel)
        return wpos[bname] + rel + qw * t + np.cross(qvec, t)

    # Idle f0 と Gallop f4 で騎手脚部の最内側 X 距離と鞍幅のクリアランスを計測
    report = {}
    for cname, fidx in (("Idle", 0), ("Gallop", 4), ("Jump", 11)):
        wpos, wrot = base3h.evaluate_fk_vox(bones, clips[cname]["bones"], fidx)
        leg_x_min_abs = 999.0
        foot_z_min = 999.0
        pelvis_z_min = 999.0
        for lname in ("Rider_Thigh_L", "Rider_Shin_L", "Rider_Foot_L"):
            pts = transform_pts(lname, rider_meshes[lname][0], wpos, wrot)
            # 鞍座面より下 (Z < 55) の内側 X を測定
            below = pts[pts[:, 2] < 54.0]
            if len(below) > 0:
                leg_x_min_abs = min(leg_x_min_abs, float((below[:, 0] - CX).min()))
            if "Foot" in lname:
                foot_z_min = min(foot_z_min, float(pts[:, 2].min()))
        p_pts = transform_pts("Rider_Pelvis", rider_meshes["Rider_Pelvis"][0], wpos, wrot)
        pelvis_z_min = float(p_pts[:, 2].min())

        # 馬体 Spine 鞍座面中央 (Y=62..74, Z=38..54) の最大半幅
        sp_pts = transform_pts("Spine", horse_meshes["Spine"][0], wpos, wrot)
        waist_mask = (sp_pts[:, 1] >= 62.0) & (sp_pts[:, 1] <= 74.0) & (sp_pts[:, 2] >= 36.0) & (sp_pts[:, 2] <= 54.0)
        horse_waist_half_x = float(np.abs(sp_pts[waist_mask, 0] - CX).max()) if np.any(waist_mask) else 12.0

        report[f"{cname}_f{fidx}"] = {
            "rider_inner_leg_x_vox": round(leg_x_min_abs, 2),
            "horse_waist_half_x_vox": round(horse_waist_half_x, 2),
            "rider_foot_z_vox": round(foot_z_min, 2),
            "rider_pelvis_min_z_vox": round(pelvis_z_min, 2),
        }
    return report


# ---------------------------------------------------------------------------
# glTF 2.0 バイナリ出力（0 errors / 0 warnings 厳密準拠）
# ---------------------------------------------------------------------------
def export_horse_glb(
    out_path: Path,
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]],
    bones: List[dict],
    clips: dict,
    coat: str,
) -> dict:
    scale = 1.0 / VOX_PER_METER

    def to_gltf_pos(v: np.ndarray) -> np.ndarray:
        out = np.empty_like(v, dtype=np.float32)
        out[:, 0] = (v[:, 0] - CX) * scale
        out[:, 1] = v[:, 2] * scale
        out[:, 2] = -(v[:, 1] - CY) * scale
        return out

    def to_gltf_nrm(n: np.ndarray) -> np.ndarray:
        out = np.empty_like(n, dtype=np.float32)
        out[:, 0] = n[:, 0]
        out[:, 1] = n[:, 2]
        out[:, 2] = -n[:, 1]
        ln = np.linalg.norm(out, axis=1, keepdims=True)
        out /= np.maximum(ln, 1e-8)
        return out

    def to_gltf_pt(p: List[float]) -> List[float]:
        return [
            float(np.float32((p[0] - CX) * scale)),
            float(np.float32(p[2] * scale)),
            float(np.float32(-(p[1] - CY) * scale)),
        ]

    blob = bytearray()
    buffer_views: List[BufferView] = []
    accessors: List[Accessor] = []

    def add_bv(data: bytes, target: int | None = None, byte_stride: int | None = None) -> int:
        pad = (-len(blob)) % 4
        if pad:
            blob.extend(b"\x00" * pad)
        offset = len(blob)
        blob.extend(data)
        buffer_views.append(BufferView(buffer=0, byteOffset=offset, byteLength=len(data), target=target, byteStride=byte_stride))
        return len(buffer_views) - 1

    def add_acc(bv_idx: int, comp_type: int, count: int, acc_type: str, mn: list | None = None, mx: list | None = None) -> int:
        accessors.append(Accessor(bufferView=bv_idx, byteOffset=0, componentType=comp_type, count=count, type=acc_type, min=mn, max=mx))
        return len(accessors) - 1

    img_bv = add_bv(build_palette_png(coat))
    bone_index = {b["name"]: i for i, b in enumerate(bones)}
    max_verts = max(len(m[0]) for m in part_meshes_vox.values() if len(m[0]) > 0)
    if max_verts > 65535:
        raise RuntimeError(f"uint16 vertex limit exceeded: {max_verts}")

    shared_weights = np.zeros((max_verts, 4), dtype=np.float32)
    shared_weights[:, 0] = 1.0
    weights_bv = add_bv(shared_weights.tobytes(), target=34962, byte_stride=16)

    primitives: List[Primitive] = []
    total_verts = 0
    total_tris = 0
    global_min = np.array([float("inf")] * 3, dtype=np.float32)
    global_max = np.array([float("-inf")] * 3, dtype=np.float32)

    for b in bones:
        bname = b["name"]
        if bname not in part_meshes_vox:
            continue
        pos_v, nrm_v, uv_v, idx_v = part_meshes_vox[bname]
        if len(pos_v) == 0:
            continue

        pos_g = to_gltf_pos(pos_v)
        nrm_g = to_gltf_nrm(nrm_v)
        uv_g = uv_v.astype(np.float32)
        idx_u16 = idx_v.astype(np.uint16)
        joints = np.zeros((len(pos_g), 4), dtype=np.uint8)
        joints[:, 0] = bone_index[bname]

        global_min = np.minimum(global_min, pos_g.min(axis=0))
        global_max = np.maximum(global_max, pos_g.max(axis=0))
        total_verts += len(pos_g)
        total_tris += len(idx_u16) // 3

        pos_bv = add_bv(pos_g.tobytes(), target=34962)
        nrm_bv = add_bv(nrm_g.tobytes(), target=34962)
        uv_bv = add_bv(uv_g.tobytes(), target=34962)
        jnt_bv = add_bv(joints.tobytes(), target=34962)
        idx_bv = add_bv(idx_u16.tobytes(), target=34963)

        pos_acc = add_acc(pos_bv, 5126, len(pos_g), "VEC3", [float(x) for x in pos_g.min(axis=0)], [float(x) for x in pos_g.max(axis=0)])
        nrm_acc = add_acc(nrm_bv, 5126, len(nrm_g), "VEC3")
        uv_acc = add_acc(uv_bv, 5126, len(uv_g), "VEC2")
        jnt_acc = add_acc(jnt_bv, 5121, len(joints), "VEC4")
        wgt_acc = add_acc(weights_bv, 5126, len(pos_g), "VEC4")
        idx_acc = add_acc(idx_bv, 5123, len(idx_u16), "SCALAR")

        primitives.append(Primitive(
            attributes={
                "POSITION": pos_acc,
                "NORMAL": nrm_acc,
                "TEXCOORD_0": uv_acc,
                "JOINTS_0": jnt_acc,
                "WEIGHTS_0": wgt_acc,
            },
            indices=idx_acc,
            material=0,
        ))

    piv_gltf = {b["name"]: to_gltf_pt(b["pivot"]) for b in bones}
    ibms = []
    for b in bones:
        p = piv_gltf[b["name"]]
        m = np.eye(4, dtype=np.float32)
        m[0, 3], m[1, 3], m[2, 3] = -p[0], -p[1], -p[2]
        ibms.append(m.T.reshape(-1))
    ibm_arr = np.stack(ibms, axis=0).astype(np.float32)
    ibm_bv = add_bv(ibm_arr.tobytes())
    ibm_acc = add_acc(ibm_bv, 5126, len(bones), "MAT4")

    children_map: Dict[int, List[int]] = {i: [] for i in range(len(bones))}
    for i, b in enumerate(bones):
        if b["parent"] is not None:
            children_map[bone_index[b["parent"]]].append(i)

    nodes: List[Node] = []
    for i, b in enumerate(bones):
        p_cur = piv_gltf[b["name"]]
        if b["parent"] is None:
            tr = p_cur
        else:
            p_par = piv_gltf[b["parent"]]
            tr = [float(np.float32(p_cur[k] - p_par[k])) for k in range(3)]
        nodes.append(Node(name=b["name"], translation=tr, children=children_map[i] if children_map[i] else None))

    mesh_node_idx = len(nodes)
    nodes.append(Node(name="WarhorseMesh", mesh=0, skin=0))

    animations: List[Animation] = []
    for cname, clip in clips.items():
        channels: List[AnimationChannel] = []
        samplers: List[AnimationSampler] = []
        frames = clip["frames"]
        times = np.array([f / 24.0 for f in range(frames + 1)], dtype=np.float32)
        t_bv = add_bv(times.tobytes())
        t_acc = add_acc(t_bv, 5126, len(times), "SCALAR", [float(times[0])], [float(times[-1])])

        for bname, trk in clip["bones"].items():
            if bname not in bone_index:
                continue
            b_idx = bone_index[bname]
            quats = []
            prev_q = None
            for sample in trk:
                q_vox = base3h.euler_xyz_to_quat_vox(*sample["euler"])
                q_g = base3h.vox_quat_to_gltf_quat(q_vox)
                q_g /= max(float(np.linalg.norm(q_g)), 1e-12)
                if prev_q is not None and float(np.dot(prev_q, q_g)) < 0.0:
                    q_g = -q_g
                prev_q = q_g
                quats.append(q_g.astype(np.float32))
            q_arr = np.stack(quats, axis=0)
            q_bv = add_bv(q_arr.tobytes())
            q_acc = add_acc(q_bv, 5126, len(q_arr), "VEC4")
            s_idx = len(samplers)
            samplers.append(AnimationSampler(input=t_acc, output=q_acc, interpolation="LINEAR"))
            channels.append(AnimationChannel(sampler=s_idx, target=AnimationChannelTarget(node=b_idx, path="rotation")))

            has_off = any(any(abs(v) > 1e-6 for v in sample.get("offset", (0, 0, 0))) for sample in trk)
            if has_off:
                base_tr = np.array(nodes[b_idx].translation, dtype=np.float64)
                trs = []
                for sample in trk:
                    ox, oy, oz = sample.get("offset", (0.0, 0.0, 0.0))
                    trs.append((base_tr + np.array([ox * scale, oz * scale, -oy * scale])).astype(np.float32))
                tr_arr = np.stack(trs, axis=0)
                tr_bv = add_bv(tr_arr.tobytes())
                tr_acc = add_acc(tr_bv, 5126, len(tr_arr), "VEC3")
                s_idx2 = len(samplers)
                samplers.append(AnimationSampler(input=t_acc, output=tr_acc, interpolation="LINEAR"))
                channels.append(AnimationChannel(sampler=s_idx2, target=AnimationChannelTarget(node=b_idx, path="translation")))

        animations.append(Animation(name=cname, channels=channels, samplers=samplers, extras={"loop": bool(clip["loop"])}))

    gltf = GLTF2(
        asset=Asset(version="2.0", generator="pixel-to-voxel-pipeline/research/mount_horse/build_warhorse.py"),
        scene=0,
        scenes=[Scene(nodes=[0, mesh_node_idx])],
        nodes=nodes,
        meshes=[Mesh(name="WarhorseMesh", primitives=primitives)],
        skins=[Skin(name="WarhorseSkin", inverseBindMatrices=ibm_acc, joints=list(range(len(bones))), skeleton=0)],
        materials=[Material(
            name=f"WarhorsePalette_{coat}",
            pbrMetallicRoughness=PbrMetallicRoughness(baseColorTexture=TextureInfo(index=0), metallicFactor=0.0, roughnessFactor=0.92),
        )],
        textures=[Texture(sampler=0, source=0)],
        samplers=[Sampler(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)],
        images=[GLTFImage(bufferView=img_bv, mimeType="image/png")],
        animations=animations,
        accessors=accessors,
        bufferViews=buffer_views,
        buffers=[Buffer(byteLength=len(blob))],
    )
    gltf.set_binary_blob(bytes(blob))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_path))

    return {
        "path": str(out_path),
        "coat": coat,
        "bones": len(bones),
        "primitives": len(primitives),
        "vertices": total_verts,
        "triangles": total_tris,
        "bbox_min_m": [round(float(x), 4) for x in global_min],
        "bbox_max_m": [round(float(x), 4) for x in global_max],
        "size_m": [round(float(global_max[i] - global_min[i]), 4) for i in range(3)],
        "glb_bytes": out_path.stat().st_size,
        "clips": list(clips.keys()),
    }


def build_warhorse_assets(out_dir: Path, coat: str = "bay", include_mounted: bool = True) -> dict:
    horse_parts, _occ = build_horse_voxels()
    horse_meshes = {name: base3h.greedy_mesh_part(grid) for name, grid in horse_parts.items()}
    hoof_verts = {
        name: horse_meshes[name][0]
        for name in ("FrontHoof_L", "FrontHoof_R", "BackHoof_L", "BackHoof_R")
    }

    # 1. 馬単体リグ GLB
    clips_solo = build_horse_animations(include_rider=False)
    clips_solo = base3h.ground_compensate_clips(clips_solo, HORSE_BONES, hoof_verts)
    solo_path = out_dir / f"voxel_mount_horse_{coat}.glb"
    solo_info = export_horse_glb(solo_path, horse_meshes, HORSE_BONES, clips_solo, coat=coat)

    # 骨格定義 JSON 出力
    skel_doc = {
        "schema_version": "1.0",
        "description": "3頭身素体（voxel_base3h_ref）向けデフォルメ軍馬 20ボーン骨格＋騎乗ソケット定義。",
        "grid_shape": list(SHAPE),
        "vox_per_meter": VOX_PER_METER,
        "bones": HORSE_BONES,
        "sockets": HORSE_SOCKETS,
    }
    (out_dir / "voxel_mount_horse_skeleton.json").write_text(
        json.dumps(skel_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    summary = {"solo": solo_info}

    # 2. 3頭身素体騎乗・同期検証 GLB
    if include_mounted:
        rider_bones, rider_meshes = build_rider_meshes_in_horse_space()
        combined_bones = list(HORSE_BONES) + rider_bones
        combined_meshes = dict(horse_meshes)
        combined_meshes.update(rider_meshes)

        clips_mounted = build_horse_animations(include_rider=True)
        clips_mounted = base3h.ground_compensate_clips(clips_mounted, combined_bones, hoof_verts)
        mounted_path = out_dir / f"voxel_mount_horse_{coat}_mounted.glb"
        mounted_info = export_horse_glb(mounted_path, combined_meshes, combined_bones, clips_mounted, coat=coat)
        clearance = audit_rider_horse_clearance(combined_bones, clips_mounted, horse_meshes, rider_meshes)
        summary["mounted"] = mounted_info
        summary["clearance"] = clearance

    return summary


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build deformed voxel warhorse GLB for voxel_base3h_ref")
    ap.add_argument("--out-dir", default="outputs/mount_horse_base3h", help="出力ディレクトリ")
    ap.add_argument("--coat", choices=("bay", "white", "both"), default="both", help="毛色バリアント")
    ap.add_argument("--no-mounted", action="store_true", help="馬単体のみ生成する")
    args = ap.parse_args(argv)

    out_dir = Path(args.out_dir)
    coats = ("bay", "white") if args.coat == "both" else (args.coat,)
    results = {}
    for c in coats:
        results[c] = build_warhorse_assets(out_dir, coat=c, include_mounted=not args.no_mounted)

    manifest = out_dir / "build_summary.json"
    manifest.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
