"""3頭身面取りブロック汎用素体（humanoid_base3h）ライブラリ＆マネキン生成。

正式採用された「2 vox = 1 ブロック面取り造形＋1 vox 細部＋3D 局所 AO」の共通基盤。
新規ジョブ（剣士・弓兵・魔導士・重装騎士・盗賊など）は本モジュールの
`BlockCanvas` / `sculpt_base_body` / `sculpt_base_head` / `paint_chibi_eyes` / `paint_shaded_colors`
をそのまま土台にし、髪型・衣装レイヤー・武装アタッチメントだけを追加して横展開できる。

座標系（ボクセル空間 Z-up）:
  X: 0..95 (中心 48; +X=左, -X=右)
  Y: 0..95 (中心 48; -Y=正面, +Y=背面)
  Z: 0..113 (接地 Z=0, 全高 ~99 vox ≒ 1.41 m, 髪盛り・ポニテ込み ~105 vox ≒ 1.50 m)
"""

from __future__ import annotations

import numpy as np

if __package__:
    from .procedural_statues import _largest_component
else:
    from procedural_statues import _largest_component


TILE_VOX = 64
SHAPE = (96, 96, 114)
S = 2  # 1 基本ブロック = 2x2x2 ボクセル

BASE_PART_NAMES = (
    "Pelvis", "Spine", "Head",
    "UpperArm_L", "Forearm_L", "Hand_L",
    "UpperArm_R", "Forearm_R", "Hand_R",
    "Thigh_L", "Shin_L", "Foot_L",
    "Thigh_R", "Shin_R", "Foot_R",
)

# 汎用素体マネキン用の中立スタジオパレット（衣装・職種の偏りがないクリーン配色）
BASE_PALETTE = {
    # Hair (Soft Warm Ash-Brown — 汎用素体用の中立ヘアカラー)
    "hair_s":    (62, 56, 66),
    "hair_d":    (88, 80, 94),
    "hair_m":    (120, 112, 128),
    "hair_l":    (152, 144, 162),
    # Skin (Peach)
    "skin_d":    (220, 174, 146),
    "skin_m":    (248, 214, 186),
    "skin_l":    (255, 232, 210),
    # Tunic (Neutral Warm Ivory)
    "tunic_d":   (194, 190, 184),
    "tunic_m":   (228, 224, 218),
    "tunic_l":   (246, 244, 240),
    # Underlayer / Shorts / Gloves (Cool Charcoal Slate)
    "under_d":   (52, 56, 66),
    "under_m":   (78, 84, 98),
    "under_l":   (108, 116, 132),
    # Accent Belt / Collar Trim (Muted Steel Blue)
    "accent_d":  (66, 94, 126),
    "accent_m":  (96, 132, 172),
    "accent_l":  (134, 170, 208),
    # Boots (Neutral Dark Leather)
    "boot_d":    (56, 46, 42),
    "boot_m":    (88, 72, 64),
    "boot_l":    (120, 100, 88),
    # Eyes (Calm Slate Navy)
    "eye_dark":  (36, 40, 56),
    "eye_iris":  (76, 108, 154),
    "eye_white": (250, 248, 246),
}
BASE_INDEX = {name: i for i, name in enumerate(BASE_PALETTE, 1)}

M_HAIR = 1
M_SKIN = 2
M_TUNIC = 3
M_UNDER = 4
M_ACCENT = 5
M_BOOT = 6

M_FIXED_BASE = 20
BASE_FIXED_NAMES = ("eye_dark", "eye_iris", "eye_white", "skin_d", "tunic_d", "under_d", "accent_l", "hair_d")
BASE_FIXED_ID = {name: M_FIXED_BASE + i for i, name in enumerate(BASE_FIXED_NAMES)}

BASE_RAMPS = {
    M_HAIR:   ((-0.34, -0.02, 0.42), ("hair_s", "hair_d", "hair_m", "hair_l")),
    M_SKIN:   ((-0.36, 0.42),        ("skin_d", "skin_m", "skin_l")),
    M_TUNIC:  ((-0.24, 0.34),        ("tunic_d", "tunic_m", "tunic_l")),
    M_UNDER:  ((-0.22, 0.30),        ("under_d", "under_m", "under_l")),
    M_ACCENT: ((-0.22, 0.30),        ("accent_d", "accent_m", "accent_l")),
    M_BOOT:   ((-0.24, 0.30),        ("boot_d", "boot_m", "boot_l")),
}

BODY_PROFILES = {
    "feminine": {
        "waist_y": (44, 52),
        "chest_x": (39, 57),
        "chest_y": (42, 53),
        "bust_protrusion": True,
        "shoulder_x_pad": 0,
        "hair_style": "bob",
    },
    "athletic": {
        "waist_y": (43, 53),
        "chest_x": (38, 58),
        "chest_y": (41, 54),
        "bust_protrusion": False,
        "shoulder_x_pad": 1,
        "hair_style": "short",
    },
}


class BlockCanvas:
    """2 vox 基本ブロック単位の面取り造形＋1 vox 細部ペイント用キャンバス（全3頭身ジョブ共通）。"""

    def __init__(self, part_names=BASE_PART_NAMES, shape=SHAPE):
        self.part_names = tuple(part_names)
        self.part_id = {name: i for i, name in enumerate(self.part_names, 1)}
        self.shape = tuple(shape)
        self.owner = np.zeros(self.shape, dtype=np.uint8)
        self.mat = np.zeros(self.shape, dtype=np.uint8)
        self.shade_bias = np.zeros(self.shape, dtype=np.float32)

    def fine_box(self, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0, overwrite=True):
        """1 vox 座標 [x0, x1) で直方体を置く。"""
        ix0, ix1 = max(0, int(round(x0))), min(self.shape[0], int(round(x1)))
        iy0, iy1 = max(0, int(round(y0))), min(self.shape[1], int(round(y1)))
        iz0, iz1 = max(0, int(round(z0))), min(self.shape[2], int(round(z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        pid = self.part_id[part]
        if overwrite:
            self.owner[sl] = pid
            self.mat[sl] = mat
            if bias != 0.0:
                self.shade_bias[sl] = bias
        else:
            m = self.owner[sl] == 0
            if np.any(m):
                self.owner[sl][m] = pid
                self.mat[sl][m] = mat
                if bias != 0.0:
                    self.shade_bias[sl][m] = bias

    def paint_fine(self, x0, y0, z0, x1, y1, z1, part, mat, bias=0.0):
        """指定パーツ内の既存ボクセルのみ 1 vox 精度で上書き。"""
        ix0, ix1 = max(0, int(round(x0))), min(self.shape[0], int(round(x1)))
        iy0, iy1 = max(0, int(round(y0))), min(self.shape[1], int(round(y1)))
        iz0, iz1 = max(0, int(round(z0))), min(self.shape[2], int(round(z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        m = self.owner[sl] == self.part_id[part]
        if np.any(m):
            self.mat[sl][m] = mat
            if bias != 0.0:
                self.shade_bias[sl][m] = bias

    def carve_fine(self, x0, y0, z0, x1, y1, z1, part=None):
        ix0, ix1 = max(0, int(round(x0))), min(self.shape[0], int(round(x1)))
        iy0, iy1 = max(0, int(round(y0))), min(self.shape[1], int(round(y1)))
        iz0, iz1 = max(0, int(round(z0))), min(self.shape[2], int(round(z1)))
        if ix0 >= ix1 or iy0 >= iy1 or iz0 >= iz1:
            return
        sl = (slice(ix0, ix1), slice(iy0, iy1), slice(iz0, iz1))
        if part is None:
            self.owner[sl] = 0
            self.mat[sl] = 0
        else:
            m = self.owner[sl] == self.part_id[part]
            self.owner[sl][m] = 0
            self.mat[sl][m] = 0

    def block(self, bx0, by0, bz0, bx1, by1, bz1, part, mat, bias=0.0, overwrite=True):
        """基本ブロック単位（1ブロック = 2 vox）で直方体を置く。"""
        self.fine_box(bx0 * S, by0 * S, bz0 * S, bx1 * S, by1 * S, bz1 * S, part, mat, bias, overwrite)

    def paint_block(self, bx0, by0, bz0, bx1, by1, bz1, part, mat, bias=0.0):
        self.paint_fine(bx0 * S, by0 * S, bz0 * S, bx1 * S, by1 * S, bz1 * S, part, mat, bias)

    def chamfer_block(self, bx0, by0, bz0, bx1, by1, bz1, part, mat, chamfer_xy=1, chamfer_bottom=0, chamfer_top=0, bias=0.0, overwrite=True):
        """四隅をブロック単位で面取りしたボクセル箱を作る。"""
        self.block(bx0, by0, bz0, bx1, by1, bz1, part, mat, bias, overwrite)
        if chamfer_xy > 0:
            c = chamfer_xy
            for cx0, cx1 in ((bx0, bx0 + c), (bx1 - c, bx1)):
                for cy0, cy1 in ((by0, by0 + c), (by1 - c, by1)):
                    self.carve_fine(cx0 * S, cy0 * S, bz0 * S, cx1 * S, cy1 * S, bz1 * S, part)
        if chamfer_bottom > 0:
            c = chamfer_bottom
            for x0, y0, x1, y1 in (
                (bx0, by0, bx0 + c, by1), (bx1 - c, by0, bx1, by1),
                (bx0, by0, bx1, by0 + c), (bx0, by1 - c, bx1, by1),
            ):
                self.carve_fine(x0 * S, y0 * S, bz0 * S, x1 * S, y1 * S, (bz0 + c) * S, part)
        if chamfer_top > 0:
            c = chamfer_top
            for x0, y0, x1, y1 in (
                (bx0, by0, bx0 + c, by1), (bx1 - c, by0, bx1, by1),
                (bx0, by0, bx1, by0 + c), (bx0, by1 - c, bx1, by1),
            ):
                self.carve_fine(x0 * S, y0 * S, (bz1 - c) * S, x1 * S, y1 * S, bz1 * S, part)

    def fine_segment(self, a, b, radius, part, mat, overwrite=True):
        """斜めの武器・杖・鞘などを1〜2 vox 精度で配置する。"""
        a = np.asarray(a, dtype=np.float32)
        b = np.asarray(b, dtype=np.float32)
        lo = np.floor(np.minimum(a, b) - radius - 1).astype(int)
        hi = np.ceil(np.maximum(a, b) + radius + 1).astype(int)
        x0, x1 = max(0, lo[0]), min(self.shape[0], hi[0])
        y0, y1 = max(0, lo[1]), min(self.shape[1], hi[1])
        z0, z1 = max(0, lo[2]), min(self.shape[2], hi[2])
        if x0 >= x1 or y0 >= y1 or z0 >= z1:
            return
        xs = np.arange(x0, x1, dtype=np.float32)[:, None, None] + 0.5
        ys = np.arange(y0, y1, dtype=np.float32)[None, :, None] + 0.5
        zs = np.arange(z0, z1, dtype=np.float32)[None, None, :] + 0.5
        ab = b - a
        denom = float(np.dot(ab, ab))
        t = np.clip(((xs - a[0]) * ab[0] + (ys - a[1]) * ab[1] + (zs - a[2]) * ab[2]) / max(denom, 1e-6), 0.0, 1.0)
        dx = np.abs(xs - (a[0] + t * ab[0]))
        dy = np.abs(ys - (a[1] + t * ab[1]))
        dz = np.abs(zs - (a[2] + t * ab[2]))
        d = 0.65 * np.sqrt(dx * dx + dy * dy + dz * dz) + 0.35 * np.maximum(np.maximum(dx, dy), dz)
        mask = d <= radius
        sl = (slice(x0, x1), slice(y0, y1), slice(z0, z1))
        if not overwrite:
            mask &= self.owner[sl] == 0
        self.owner[sl][mask] = self.part_id[part]
        self.mat[sl][mask] = mat

    def enforce_clean_components(self):
        """各パーツの孤立小片を除去し、単一連結成分を保証する。"""
        for name in self.part_names:
            pid = self.part_id[name]
            mask = self.owner == pid
            if not np.any(mask):
                continue
            keep = _largest_component(mask)
            drop = mask & ~keep
            if np.any(drop):
                self.owner[drop] = 0
                self.mat[drop] = 0
                self.shade_bias[drop] = 0.0


def _box_blur_3d(arr: np.ndarray, passes: int = 1) -> np.ndarray:
    out = arr
    for _ in range(passes):
        p = np.pad(out, 1, mode="constant")
        out = (p[:-2, 1:-1, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[2:, 1:-1, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, :-2, 1:-1] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 2:, 1:-1]) * 0.25
        p = np.pad(out, 1, mode="constant")
        out = (p[1:-1, 1:-1, :-2] + p[1:-1, 1:-1, 1:-1] * 2.0 + p[1:-1, 1:-1, 2:]) * 0.25
    return out


def compute_clean_shading(filled: np.ndarray) -> np.ndarray:
    """面向きライティング＋3D 局所 AO（くぼみ陰影）で MagicaVoxel 調の立体階調を算出する。"""
    f = filled.astype(np.float32)
    s1 = _box_blur_3d(f, passes=1)
    s3 = _box_blur_3d(s1, passes=2)
    gx, gy, gz = np.gradient(s1)
    nx, ny, nz = -gx, -gy, -gz
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    nx /= norm
    ny /= norm
    nz /= norm
    ld = np.array([-0.28, -0.46, 0.84], dtype=np.float32)
    ld /= np.linalg.norm(ld)
    ndotl = nx * ld[0] + ny * ld[1] + nz * ld[2]
    ao = np.clip((s3 - 0.38) * 1.15, 0.0, 0.55)
    return ndotl - ao


def paint_shaded_colors(c: BlockCanvas, palette_index: dict, ramps: dict, fixed_id: dict) -> np.ndarray:
    """3D 局所 AO＋素材別ランプ＋固定色スロットから最終パレット番号配列を生成する。"""
    s = compute_clean_shading(c.owner > 0) + c.shade_bias
    out = np.zeros(c.shape, dtype=np.uint8)
    for mat_id, (thresholds, names) in ramps.items():
        m = c.mat == mat_id
        if not np.any(m):
            continue
        vals = s[m]
        res = np.full(vals.shape, palette_index[names[0]], dtype=np.uint8)
        for thr, name in zip(thresholds, names[1:]):
            res[vals >= thr] = palette_index[name]
        out[m] = res
    for name, fid in fixed_id.items():
        out[c.mat == fid] = palette_index[name]
    return out


def sculpt_base_head(c: BlockCanvas, skin_mat: int = M_SKIN, skin_shadow_id: int = BASE_FIXED_ID["skin_d"]):
    """正式標準の 2-vox 面取りチビ顔＋顎引き込み＋左右耳を配置する。"""
    c.fine_box(34, 39, 67, 62, 57, 88, "Head", skin_mat)
    for cx0, cx1 in ((34, 36), (60, 62)):
        c.carve_fine(cx0, 39, 67, cx1, 41, 88, "Head")
        c.carve_fine(cx0, 55, 67, cx1, 57, 88, "Head")
    # 顎下のクリーンな 2-vox ステップバック＆顎角面取り
    c.carve_fine(34, 39, 67, 62, 41, 69, "Head")
    c.carve_fine(34, 39, 67, 38, 57, 69, "Head")
    c.carve_fine(58, 39, 67, 62, 57, 69, "Head")
    c.carve_fine(34, 39, 69, 36, 43, 71, "Head")
    c.carve_fine(60, 39, 69, 62, 43, 71, "Head")
    c.paint_fine(38, 41, 67, 58, 47, 68, "Head", skin_shadow_id)
    # 左右の耳
    c.fine_box(32, 46, 70, 35, 51, 76, "Head", skin_mat)
    c.fine_box(61, 46, 70, 64, 51, 76, "Head", skin_mat)


def paint_chibi_eyes(
    c: BlockCanvas,
    dark_id: int = BASE_FIXED_ID["eye_dark"],
    iris_id: int = BASE_FIXED_ID["eye_iris"],
    white_id: int = BASE_FIXED_ID["eye_white"],
):
    """正式標準の 6x6 瞳（間隔 10 vox・顎下余白 5 vox・側面回り込み付き）を描く。"""
    for side, (x0, x1) in (("R", (37, 43)), ("L", (53, 59))):
        c.paint_fine(x0, 39, 76, x1, 41, 78, "Head", dark_id)
        edge_x = x0 - 1 if side == "R" else x1
        c.paint_fine(edge_x, 39, 76, edge_x + 1, 42, 78, "Head", dark_id)
        if side == "R":
            ix0, ix1, wx0, wx1 = x0 + 2, x1, x0, x0 + 2
        else:
            ix0, ix1, wx0, wx1 = x0, x1 - 2, x1 - 2, x1
        c.paint_fine(ix0, 39, 75, ix1, 41, 76, "Head", dark_id)
        c.paint_fine(ix0, 39, 72, ix1, 41, 75, "Head", iris_id)
        c.paint_fine(wx0, 39, 72, wx1, 41, 76, "Head", white_id)
        side_x = x0 - 1 if side == "R" else x1
        c.paint_fine(side_x, 40, 72, side_x + 1, 42, 76, "Head", white_id)


def sculpt_base_mannequin_hair(c: BlockCanvas, hair_mat: int = M_HAIR, style: str = "bob"):
    """汎用素体マネキン用のクリーンな中立ベースヘア（ジョブ実装時は独自の髪へ差し替え可能）。"""
    # 頭殻ベース（2-vox 面取りステップドーム）
    c.fine_box(30, 38, 80, 66, 62, 92, "Head", hair_mat)
    for cx0, cx1 in ((30, 32), (64, 66)):
        c.carve_fine(cx0, 38, 80, cx1, 40, 92, "Head")
        c.carve_fine(cx0, 60, 80, cx1, 62, 92, "Head")
    c.chamfer_block(16, 19.5, 46, 32, 30.5, 47, "Head", hair_mat, chamfer_xy=1, bias=0.10)
    c.chamfer_block(17, 20.5, 47, 31, 29.5, 48, "Head", hair_mat, chamfer_xy=1, bias=0.18)
    c.chamfer_block(19, 21.5, 48, 29, 28.5, 49, "Head", hair_mat, chamfer_xy=1, bias=0.26)
    # 後頭部・襟足
    nape_z0 = 67 if style == "bob" else 70
    c.fine_box(32, 51, nape_z0, 64, 62, 82, "Head", hair_mat)
    c.fine_box(34, 55, nape_z0 - 2, 62, 61, nape_z0 + 3, "Head", hair_mat, bias=-0.14)
    c.fine_box(36, 61, nape_z0 + 3, 60, 64, 90, "Head", hair_mat)
    # 側頭部の丸み
    c.fine_box(28, 42, 78, 31, 57, 89, "Head", hair_mat)
    c.fine_box(65, 42, 78, 68, 57, 89, "Head", hair_mat)
    # 立体 3 層前髪（まつげ z=78 が 3/4 でも綺麗に見える標準高 z>=79）
    c.fine_box(32, 36, 82, 64, 39, 91, "Head", hair_mat)
    c.fine_box(34, 37, 91, 62, 39, 93, "Head", hair_mat, bias=0.16)
    c.fine_box(44, 35, 81, 51, 37, 90, "Head", hair_mat, bias=0.08)
    c.fine_box(34, 35, 82, 41, 37, 89, "Head", hair_mat, bias=0.04)
    c.fine_box(55, 35, 82, 62, 37, 89, "Head", hair_mat, bias=0.04)
    c.fine_box(46, 35, 76, 50, 39, 82, "Head", hair_mat, bias=0.04)
    c.fine_box(37, 36, 79, 43, 39, 83, "Head", hair_mat, bias=0.02)
    c.fine_box(53, 36, 79, 59, 39, 83, "Head", hair_mat, bias=0.02)
    c.fine_box(31, 36, 79, 36, 40, 84, "Head", hair_mat)
    c.fine_box(60, 36, 79, 65, 40, 84, "Head", hair_mat)
    # 耳前のサイド毛束（真横シルエットで目・頬・耳を隠さない y=41..46）
    tip_z = 65 if style == "bob" else 71
    for sx0, sx1 in ((29, 35), (61, 67)):
        c.fine_box(sx0, 41, 73, sx1, 46, 82, "Head", hair_mat)
        ix0 = sx0 + 1 if sx0 < 48 else sx0
        ix1 = sx1 if sx0 < 48 else sx1 - 1
        c.fine_box(ix0, 42, tip_z, ix1, 45, 74, "Head", hair_mat, bias=-0.08)
        c.fine_box(ix0, 51, tip_z + 2, ix1, 56, 79, "Head", hair_mat, bias=-0.08)


def sculpt_base_body(
    c: BlockCanvas,
    profile: str = "feminine",
    skin_mat: int = M_SKIN,
    tunic_mat: int = M_TUNIC,
    under_mat: int = M_UNDER,
    accent_mat: int = M_ACCENT,
    boot_mat: int = M_BOOT,
    tunic_shadow_id: int = BASE_FIXED_ID["tunic_d"],
    skin_shadow_id: int = BASE_FIXED_ID["skin_d"],
    include_base_hair: bool = True,
    hair_mat: int = M_HAIR,
):
    """3頭身汎用素体の全15体節（足〜胴〜20°A-pose腕〜頭）を構築する。"""
    if profile not in BODY_PROFILES:
        raise ValueError(f"Unknown body profile: {profile!r} (expected {tuple(BODY_PROFILES)})")
    cfg = BODY_PROFILES[profile]

    # 1) 両脚＋中立ショートブーツ（z=0 接地・足首ピボット z=10・膝 z=22・股関節 z=36）
    for side, cx in (("R", 20), ("L", 28)):
        foot, shin, thigh = f"Foot_{side}", f"Shin_{side}", f"Thigh_{side}"
        c.block(cx - 2.5, 19.5, 0, cx + 2.5, 27.5, 1.5, foot, boot_mat, bias=-0.32)
        c.block(cx - 2.0, 20.5, 1.5, cx + 2.0, 27.0, 4.5, foot, boot_mat)
        c.block(cx - 2.0, 19.5, 1.5, cx + 2.0, 21.5, 2.5, foot, boot_mat, bias=0.06)
        c.paint_fine((cx - 2.0) * S, 20.5 * S, 6, (cx + 2.0) * S, 27.0 * S, 8, foot, accent_mat, bias=0.04)

        c.fine_box((cx - 2.0) * S, 21 * S, 9, (cx + 2.0) * S, 27 * S, 15, shin, boot_mat)
        c.fine_box((cx - 2.5) * S, 20.5 * S, 12, (cx + 2.5) * S, 27 * S, 15, shin, boot_mat, bias=-0.08, overwrite=False)
        c.fine_box((cx - 1.5) * S, 22 * S, 15, (cx + 1.5) * S, 26 * S, 23, shin, skin_mat)

        c.fine_box((cx - 1.5) * S, 22 * S, 23, (cx + 1.5) * S, 26 * S, 32, thigh, skin_mat)
        c.fine_box((cx - 2.0) * S, 21.5 * S, 31, (cx + 2.0) * S, 26.5 * S, 38, thigh, under_mat)

    # 2) Pelvis（腰〜中立トレーニングショーツ＋ベルト、z=32..46）
    c.fine_box(37, 42, 34, 59, 54, 46, "Pelvis", under_mat)
    # 前後面の控えめな面取り＋チュニック裾重なり
    for cx0, cx1 in ((37, 38), (58, 59)):
        c.carve_fine(cx0, 42, 34, cx1, 43, 46, "Pelvis")
        c.carve_fine(cx0, 53, 34, cx1, 54, 46, "Pelvis")
    # チュニック腰裾（z=36..42 に軽く広がるニュートラル裾）
    for iz in range(36, 42):
        t = (42 - iz) / 6.0
        hw = 10.5 + 1.8 * t
        hd = 6.0 + 1.0 * t
        c.fine_box(48 - hw, 48 - hd, iz, 48 + hw, 48 + hd, iz + 1, "Pelvis", tunic_mat)
    # 汎用ベルト（z=41..45）＋中央バックル
    c.fine_box(37, 41, 41, 59, 55, 45, "Pelvis", under_mat, bias=-0.10)
    c.paint_fine(37, 41, 42, 59, 55, 44, "Pelvis", accent_mat, bias=0.08)
    c.fine_box(46, 40, 41, 50, 42, 45, "Pelvis", accent_mat, bias=0.22)

    # 3) Spine（プロファイル別ウエスト＆胸部造形＋首、z=46..69）
    wy0, wy1 = cfg["waist_y"]
    cx0, cx1 = cfg["chest_x"]
    cy0, cy1 = cfg["chest_y"]
    c.fine_box(40, wy0, 46, 56, wy1, 51, "Spine", tunic_mat)
    c.fine_box(cx0, cy0, 51, cx1, cy1, 63, "Spine", tunic_mat)
    for ex0, ex1 in ((cx0, cx0 + 1), (cx1 - 1, cx1)):
        c.carve_fine(ex0, cy0, 51, ex1, cy0 + 1, 63, "Spine")
        c.carve_fine(ex0, cy1 - 1, 51, ex1, cy1, 63, "Spine")

    if cfg["bust_protrusion"]:
        # 女性体格（feminine）：3-vox 面取り胸カーブ＋胸下陰影
        c.fine_box(41, 39, 52, 55, 43, 59, "Spine", tunic_mat, bias=0.08)
        c.carve_fine(41, 39, 52, 42, 40, 59, "Spine")
        c.carve_fine(54, 39, 52, 55, 40, 59, "Spine")
        c.fine_box(42, 38, 53, 54, 40, 57, "Spine", tunic_mat, bias=0.14)
        c.carve_fine(42, 38, 53, 43, 39, 57, "Spine")
        c.carve_fine(53, 38, 53, 54, 39, 57, "Spine")
        c.fine_box(41, 41, 50, 55, 44, 52, "Spine", tunic_mat, bias=-0.26)
        c.paint_fine(41, 40, 51, 55, 44, 53, "Spine", tunic_shadow_id)
        c.fine_box(41, 41, 59, 55, 43, 62, "Spine", tunic_mat, bias=0.04)
    else:
        # ニュートラル／男性寄り体格（athletic）：引き締まった直線的な胸板
        c.fine_box(40, 40, 53, 56, 42, 60, "Spine", tunic_mat, bias=0.08)
        c.carve_fine(40, 40, 53, 41, 41, 60, "Spine")
        c.carve_fine(55, 40, 53, 56, 41, 60, "Spine")
        c.paint_fine(40, 40, 52, 56, 42, 53, "Spine", tunic_shadow_id)

    # クリーンな丸襟ライン＆首（z=62..69）
    c.paint_fine(43, 40, 61, 53, 44, 63, "Spine", accent_mat, bias=0.08)
    c.fine_box(45, 45, 62, 51, 51, 69, "Spine", skin_mat)

    # 4) 20° 外開き A-pose 両腕（肩ピボット x=36/60 z=60, 肘 x=28/68 z=48.5, 手首 x=25/71 z=40）
    spad = cfg["shoulder_x_pad"]
    for side, sign in (("R", -1), ("L", 1)):
        up, fore, hand = f"UpperArm_{side}", f"Forearm_{side}", f"Hand_{side}"
        if sign < 0:
            c.fine_box(36 - spad, 44, 56, 41, 52, 63, "Spine", tunic_mat, overwrite=False)
        else:
            c.fine_box(55, 44, 56, 60 + spad, 52, 63, "Spine", tunic_mat, overwrite=False)

        # UpperArm: 肩カーブ＋斜め 20° 半袖
        for step, (z0, z1) in enumerate(((59, 63), (57, 62), (55, 60))):
            sx = (35 - step * 3) if sign < 0 else (58 + step * 3)
            c.fine_box(sx, 43, z0, sx + 3, 53, z1, up, tunic_mat)
            if step == 0:
                c.paint_fine(sx, 43, z1 - 1, sx + 3, 53, z1, up, accent_mat, bias=0.10)
        for iz in range(48, 56):
            t = (56 - iz) / 8.0
            cx = (31.5 - 3.5 * t) if sign < 0 else (64.5 + 3.5 * t)
            c.fine_box(cx - 3.3, 43, iz, cx + 3.3, 53, iz + 1, up, tunic_mat)
            if iz == 48:
                c.paint_fine(cx - 3.3, 43, iz, cx + 3.3, 53, iz + 1, up, accent_mat, bias=0.05)

        # Forearm: 斜め外向き前腕（上半分素肌＋下半分トレーニングカフス）
        for iz in range(40, 49):
            t = (49 - iz) / 9.0
            cx = (28.0 - 3.0 * t) if sign < 0 else (68.0 + 3.0 * t)
            mat = skin_mat if iz >= 44 else under_mat
            c.fine_box(cx - 2.6, 44 if iz >= 44 else 43, iz, cx + 2.6, 51 if iz >= 44 else 52, iz + 1, fore, mat)
            if iz == 43:
                c.paint_fine(cx - 2.6, 43, iz, cx + 2.6, 52, iz + 1, fore, accent_mat, bias=0.12)

        # Hand: 手甲＋指先＋親指
        for iz in range(36, 40):
            t = (40 - iz) / 4.0
            cx = (25.0 - 1.2 * t) if sign < 0 else (71.0 + 1.2 * t)
            c.fine_box(cx - 2.6, 44, iz, cx + 2.6, 50, iz + 1, hand, under_mat)
        hx = 23.5 if sign < 0 else 72.5
        c.fine_box(hx - 2.2, 44, 34, hx + 2.2, 49, 37, hand, skin_mat)
        tx0 = hx + 1.5 if sign < 0 else hx - 3.2
        c.fine_box(tx0, 43, 35, tx0 + 2, 46, 38, hand, skin_mat)

    # 5) Head（2-vox 面取りチビ顔＋耳＋標準瞳＋任意ベースヘア）
    sculpt_base_head(c, skin_mat=skin_mat, skin_shadow_id=skin_shadow_id)
    paint_chibi_eyes(c)
    if include_base_hair:
        sculpt_base_mannequin_hair(c, hair_mat=hair_mat, style=cfg["hair_style"])


def build_humanoid_base_parts(profile: str = "feminine", palette_index: dict = BASE_INDEX) -> dict[str, np.ndarray]:
    """汎用3頭身素体の全15パーツ配列辞書を返す。"""
    c = BlockCanvas(part_names=BASE_PART_NAMES)
    sculpt_base_body(c, profile=profile)
    c.enforce_clean_components()
    colors = paint_shaded_colors(c, palette_index, BASE_RAMPS, BASE_FIXED_ID)
    return {name: np.where(c.owner == c.part_id[name], colors, 0) for name in BASE_PART_NAMES}


def build_humanoid_base(profile: str = "feminine", palette_index: dict = BASE_INDEX) -> np.ndarray:
    """汎用3頭身素体の統合ボクセル配列を返す。"""
    parts = build_humanoid_base_parts(profile=profile, palette_index=palette_index)
    merged = np.zeros(SHAPE, dtype=np.uint8)
    for g in parts.values():
        m = g > 0
        merged[m] = g[m]
    return merged
