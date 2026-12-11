#!/usr/bin/env python3
"""voxel_base3h_ref 素体に持たせる武器パーツ（剣・槍・斧・弓＋矢・杖・魔導書・短剣、
追加の剣として日本刀・ショーテル・レイピア・七支刀）のビルダー。

素体と同じ 70 vox/m で、1 vox 単位の武器を作り、1 武器 = 1 GLB で出す。後で素体にモーションを足すとき、
手のボーンへそのまま載せられるように、原点と軸の向きを素体の手の「握り穴」に合わせてある。

出力 GLB の契約（docs/weapons-base3h-ref.md に詳しく書く）:
  - 原点 = 取り付けソケットのピボット（右手武器 `Weapon_R`、左手の弓・本 `Offhand_L`。
    configs/voxel_base3h_ref_skeleton.json の optional_sockets）。nodes[0].extras の
    attach_bone / attach_socket / socket_offset_m を読み、手のボーンの子として回転なしで載せる。
  - 素体のボーンはレスト姿勢で回転を持たない（ワールド軸のまま）。手の C 字の握り穴は前後（glTF Z）に
    貫通しているので、武器の長軸 = glTF +Z（先端・穂先・上の弓腕が +Z）。レスト（A ポーズ）では武器が前を向き、
    腕を前へ上げると +Z が上を向く（剣が立ち、弓が縦になる）。
  - glTF +Y = 上。刃の向き・斧の刃・本は -Y 側、弓の弦は +Y 側（腕を上げたとき弦が自分の側に来る）。
  - 目印ノード（nodes[0] の子、メッシュなし）: `Tip`（切っ先・穂先）、`Edge`（斧の刃の中央、反った刃の刃先）、`Hook`（ショーテルの内側の刃）、
    `Grip_Sub`（両手持ちのときの左手位置）、`Cast_Point`（魔法の出どころ）、弓は `String_Nock`（弦の中央）・
    `Arrow_Rest`（矢を載せる所）・`Limb_Top` / `Limb_Bottom`（弓の先）。同じ値を extras.markers にも入れる。
  - 静的メッシュ 1 つ（スキンなし）。256x1 パレット（NEAREST + CLAMP_TO_EDGE）。色の番号の並びは
    extras.palette_slots（鋼 1-4、木 5-8、革 9-11、金 12-14、魔石 15-17、表紙 18-20、紙 21-22、弦・羽 23、布 24-25）。

実行例:
  .\\.venv\\Scripts\\python.exe scripts\\build_weapons_base3h_ref.py
  .\\.venv\\Scripts\\python.exe scripts\\build_weapons_base3h_ref.py --only weapon_sword,weapon_bow

依存: numpy / Pillow（素体ビルダーを import するため、その依存 pygltflib も要る）。外部通信・subprocess なし。
"""

from __future__ import annotations

import argparse
import io
import json
import math
import struct
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import numpy as np
from PIL import Image

if __package__:
    from . import build_voxel_base3h_ref as base
else:  # スクリプト直接実行
    import build_voxel_base3h_ref as base

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "weapons_base3h_ref.json"
DEFAULT_OUT_DIR = ROOT / "outputs" / "weapons_base3h_ref"
VOX_PER_METER = base.VOX_PER_METER

# 作業グリッド（設計座標 = glTF 軸。設計座標 c はインデックス c + OFFSET）
GRID_SHAPE = (32, 72, 216)
GRID_OFFSET = (16, 36, 72)

# ---------------------------------------------------------------------------
# パレットと材質
# ---------------------------------------------------------------------------
PALETTE: List[Tuple[str, Tuple[int, int, int]]] = [
    ("steel_s", (82, 88, 102)),
    ("steel_d", (122, 130, 146)),
    ("steel_m", (166, 174, 188)),
    ("steel_l", (214, 220, 230)),
    ("wood_s", (74, 50, 36)),
    ("wood_d", (106, 74, 50)),
    ("wood_m", (142, 102, 68)),
    ("wood_l", (178, 136, 92)),
    ("leather_d", (56, 40, 34)),
    ("leather_m", (88, 62, 48)),
    ("leather_l", (122, 88, 64)),
    ("gold_d", (148, 106, 40)),
    ("gold_m", (202, 154, 58)),
    ("gold_l", (242, 208, 108)),
    ("gem_d", (36, 92, 168)),
    ("gem_m", (70, 150, 222)),
    ("gem_l", (164, 224, 252)),
    ("cover_d", (66, 30, 42)),
    ("cover_m", (104, 44, 58)),
    ("cover_l", (146, 64, 76)),
    ("paper_d", (198, 186, 156)),
    ("paper_l", (234, 226, 198)),
    ("string", (228, 224, 212)),
    ("cloth_d", (146, 38, 40)),
    ("cloth_l", (200, 70, 60)),
]
PALETTE_INDEX = {name: i for i, (name, _) in enumerate(PALETTE, 1)}
PALETTE_SLOTS = {
    "steel": [1, 2, 3, 4],
    "wood": [5, 6, 7, 8],
    "leather": [9, 10, 11],
    "gold": [12, 13, 14],
    "gem": [15, 16, 17],
    "cover": [18, 19, 20],
    "paper": [21, 22],
    "string": [23],
    "cloth": [24, 25],
}

# 材質 ID（グリッドに入れる値）→ 陰影ランプ（暗→明のパレット番号）
M_STEEL, M_EDGE, M_FULLER, M_WOOD, M_LEATHER, M_GOLD, M_GEM, M_COVER, M_PAPER, M_STRING, M_CLOTH = range(1, 12)
RAMPS: Dict[int, List[int]] = {
    M_STEEL: PALETTE_SLOTS["steel"][:3],
    M_EDGE: [3, 4],
    M_FULLER: [1, 2],
    M_WOOD: PALETTE_SLOTS["wood"],
    M_LEATHER: PALETTE_SLOTS["leather"],
    M_GOLD: PALETTE_SLOTS["gold"],
    M_GEM: [16, 17],
    M_COVER: PALETTE_SLOTS["cover"],
    M_PAPER: PALETTE_SLOTS["paper"],
    M_STRING: PALETTE_SLOTS["string"],
    M_CLOTH: PALETTE_SLOTS["cloth"],
}

# 素体のソケット → 親ボーン
SOCKET_PARENT = {"Weapon_R": "Hand_R", "Offhand_L": "Hand_L"}
# 握り穴の範囲（ソケット原点からの glTF Z）。手の箱 vox y 44..52、ソケット y 47 → glTF z -5..+3
HAND_Z_RANGE = (-5.0, 3.0)


def socket_offset_m(socket: str) -> List[float]:
    """ソケットのピボットを親ボーンのピボットからの glTF オフセット（メートル）で返す。"""
    sock = next(s for s in base.OPTIONAL_SOCKETS if s["name"] == socket)
    bone = next(b for b in base.BONES if b["name"] == sock["parent"])
    d = np.array(sock["pivot"], dtype=np.float64) - np.array(bone["pivot"], dtype=np.float64)
    return [round(float(d[0] / VOX_PER_METER), 6), round(float(d[2] / VOX_PER_METER), 6),
            round(float(-d[1] / VOX_PER_METER), 6)]


# ---------------------------------------------------------------------------
# 造形キャンバス（設計座標 = glTF 軸、単位 vox、区間は半開区間）
# ---------------------------------------------------------------------------
class Canvas:
    def __init__(self) -> None:
        self.mat = np.zeros(GRID_SHAPE, dtype=np.uint8)
        idx = np.indices(GRID_SHAPE, dtype=np.float32)
        # ボクセル中心の設計座標
        self.cx = idx[0] - GRID_OFFSET[0] + 0.5
        self.cy = idx[1] - GRID_OFFSET[1] + 0.5
        self.cz = idx[2] - GRID_OFFSET[2] + 0.5
        self.markers: Dict[str, List[float]] = {}

    def box(self, x0, y0, z0, x1, y1, z1, mat: int) -> None:
        ox, oy, oz = GRID_OFFSET
        sl = (slice(int(x0) + ox, int(x1) + ox), slice(int(y0) + oy, int(y1) + oy), slice(int(z0) + oz, int(z1) + oz))
        self.mat[sl] = mat

    def erase_box(self, x0, y0, z0, x1, y1, z1) -> None:
        self.box(x0, y0, z0, x1, y1, z1, 0)

    def where(self, mask: np.ndarray, mat: int) -> None:
        self.mat[mask] = mat

    def segment(self, p0, p1, r: float, mat: int) -> None:
        """線分 p0-p1 から半径 r 以内に中心があるボクセルを塗る。"""
        p0 = np.asarray(p0, dtype=np.float32)
        p1 = np.asarray(p1, dtype=np.float32)
        lo = np.minimum(p0, p1) - r - 1
        hi = np.maximum(p0, p1) + r + 1
        bb = self._bbox(lo, hi)
        cx, cy, cz = self.cx[bb], self.cy[bb], self.cz[bb]
        d = p1 - p0
        dd = float(np.dot(d, d)) or 1e-6
        t = np.clip(((cx - p0[0]) * d[0] + (cy - p0[1]) * d[1] + (cz - p0[2]) * d[2]) / dd, 0.0, 1.0)
        qx, qy, qz = p0[0] + t * d[0], p0[1] + t * d[1], p0[2] + t * d[2]
        m = (cx - qx) ** 2 + (cy - qy) ** 2 + (cz - qz) ** 2 <= r * r
        sub = self.mat[bb]
        sub[m] = mat

    def polyline(self, pts, r: float, mat: int) -> None:
        for a, b in zip(pts[:-1], pts[1:]):
            self.segment(a, b, r, mat)

    def _bbox(self, lo, hi):
        ox, oy, oz = GRID_OFFSET
        a = [max(0, int(math.floor(lo[i])) + (ox, oy, oz)[i]) for i in range(3)]
        b = [min(GRID_SHAPE[i], int(math.ceil(hi[i])) + (ox, oy, oz)[i] + 1) for i in range(3)]
        return (slice(a[0], b[0]), slice(a[1], b[1]), slice(a[2], b[2]))

    def mark(self, name: str, x: float, y: float, z: float) -> None:
        self.markers[name] = [float(x), float(y), float(z)]


def _handle(c: Canvas, z0: float, z1: float, mat: int, half: int = 1) -> None:
    """長軸（Z）沿いの角柄。half=1 で 2x2 vox（握り穴の幅 2 vox に合う）。"""
    c.box(-half, -half, z0, half, half, z1, mat)


def _wrap(c: Canvas, z0: int, z1: int) -> None:
    """柄の握りの革巻き（太さは 2x2 のまま。握り穴に収まる）。両端に 1 段だけ太い革の縁。"""
    c.box(-1, -1, z0, 1, 1, z1, M_LEATHER)
    for z in (int(z0) - 1, int(z1)):
        c.box(-2, -2, z, 2, 2, z + 1, M_LEATHER)


# ---------------------------------------------------------------------------
# 種類ごとの造形
# ---------------------------------------------------------------------------
def _blade(c: Canvas, z0: int, length: int, width: int, tip_len: int, fuller: bool) -> None:
    """両刃の刃（幅 = Y、厚み 2 = X）。先端 tip_len で三角に細る。刃の縁は明るい M_EDGE。"""
    hw = width / 2.0
    z_tip0 = z0 + length - tip_len
    zc = c.cz
    yc = np.abs(c.cy)
    in_x = (c.cx > -1) & (c.cx < 1)
    half_w = np.where(zc < z_tip0, hw, hw * np.clip((z0 + length - zc) / tip_len, 0.0, 1.0))
    body = in_x & (zc > z0) & (zc < z0 + length) & (yc < half_w + 0.01)
    c.where(body, M_STEEL)
    # 縁（Y の外側 1 vox）
    edge = body & (yc > half_w - 1.0)
    c.where(edge, M_EDGE)
    if fuller and width >= 6:
        c.where(in_x & (zc > z0 + 2) & (zc < z_tip0 - 2) & (yc < 1.0), M_FULLER)


def build_sword(c: Canvas, p: dict) -> None:
    blade_len, blade_w, guard_w = int(p["blade_len"]), int(p["blade_w"]), int(p["guard_w"])
    _handle(c, -6, 3, M_LEATHER)
    c.box(-2, -2, -9, 2, 2, -6, M_GOLD)          # 柄頭
    c.box(-1, -1, -10, 1, 1, -9, M_GOLD)
    g = guard_w // 2
    c.box(-2, -g, 3, 2, g, 5, M_GOLD)            # 鍔
    c.box(-2, -g - 1, 3, 2, -g + 1, 6, M_GOLD)   # 鍔の両端を少し反らす
    c.box(-2, g - 1, 3, 2, g + 1, 6, M_GOLD)
    c.box(-2, -1, 5, 2, 1, 6, M_GEM)             # 鍔の中央の石
    _blade(c, 5, blade_len, blade_w, tip_len=7, fuller=True)
    c.mark("Tip", 0.0, 0.0, 5 + blade_len)


def build_dagger(c: Canvas, p: dict) -> None:
    blade_len, blade_w, guard_w = int(p["blade_len"]), int(p["blade_w"]), int(p["guard_w"])
    _handle(c, -6, 3, M_LEATHER)
    c.box(-2, -2, -8, 2, 2, -6, M_STEEL)         # 柄頭
    g = guard_w // 2
    c.box(-1, -g, 3, 1, g, 5, M_STEEL)           # 細い鍔
    c.box(-2, -1, 3, 2, 1, 5, M_GOLD)
    _blade(c, 5, blade_len, blade_w, tip_len=6, fuller=False)
    c.mark("Tip", 0.0, 0.0, 5 + blade_len)


def build_spear(c: Canvas, p: dict) -> None:
    butt, shaft, head_len, head_w = int(p["butt"]), int(p["shaft"]), int(p["head_len"]), int(p["head_w"])
    _handle(c, -butt, shaft, M_WOOD)
    c.box(-2, -2, -butt - 3, 2, 2, -butt, M_STEEL)   # 石突
    c.box(-1, -1, -butt - 4, 1, 1, -butt - 3, M_STEEL)
    _wrap(c, -6, 4)                                   # 握りの革巻き
    c.box(-2, -2, shaft - 4, 2, 2, shaft, M_GOLD)     # 口金
    c.box(-2, -2, shaft - 8, 2, 2, shaft - 6, M_GOLD)
    # 房飾り（口金の下に垂れる布）
    c.box(-1, -4, shaft - 6, 1, -2, shaft - 4, M_CLOTH)
    c.box(-1, -7, shaft - 7, 1, -4, shaft - 5, M_CLOTH)
    # 木の葉形の穂先（幅 = Y、厚み 2）
    z0 = shaft
    zc, yc = c.cz, np.abs(c.cy)
    u = (zc - z0) / head_len
    half_w = (head_w / 2.0) * np.clip(np.maximum(np.sin(np.clip(u, 0, 1) * math.pi), 0.0) ** 0.7 * 1.15, 0.0, 1.0)
    half_w = np.maximum(half_w, np.where(u < 0.85, 1.0, 0.0))
    in_x = (c.cx > -1) & (c.cx < 1)
    head = in_x & (zc > z0) & (zc < z0 + head_len) & (yc < half_w + 0.01)
    c.where(head, M_STEEL)
    c.where(head & (yc > half_w - 1.0) & (u > 0.12), M_EDGE)
    c.where(in_x & (zc > z0) & (zc < z0 + head_len * 0.75) & (yc < 0.5) & (c.cx > 0), M_FULLER)
    c.mark("Tip", 0.0, 0.0, z0 + head_len)
    c.mark("Grip_Sub", 0.0, 0.0, float(p["grip_sub"]))


def build_axe(c: Canvas, p: dict) -> None:
    haft, head_h, drop = int(p["haft"]), int(p["head_h"]), int(p["head_drop"])
    _handle(c, -10, haft, M_WOOD)
    c.box(-2, -2, -13, 2, 2, -10, M_STEEL)            # 柄尻
    _wrap(c, -6, 4)
    zt = haft                                          # 柄の先
    zc0 = zt - 2 - head_h / 2.0                        # 斧頭の中心高さ（Z）
    c.box(-2, -2, zt - head_h + 2, 2, 2, zt, M_STEEL)  # 柄を挟む鉄の口
    c.box(-2, -2, zt, 2, 2, zt + 3, M_STEEL)           # 頭頂の突起
    c.box(-1, -1, zt + 3, 1, 1, zt + 5, M_EDGE)
    # 片刃（-Y 側へ張り出す扇形。刃先は Z 方向に広がる三日月）
    zc, yc = c.cz, c.cy
    t = np.clip((-yc - 2.0) / drop, 0.0, 1.0)          # 柄から刃先へ 0→1
    half_h = 3.0 + (head_h / 2.0 - 3.0) * t ** 1.4     # 刃先に向かって広がる
    in_x = (c.cx > -1) & (c.cx < 1)
    cheek = (c.cx > -2) & (c.cx < 2) & (-yc > 2.0) & (-yc < 2.0 + drop * 0.35) & (np.abs(zc - zc0) < half_h)
    blade = in_x & (-yc > 1.5) & (-yc < 2.0 + drop) & (np.abs(zc - zc0) < half_h + 0.01)
    # 刃先の弧（中央が少し出る）
    arc = (-yc) < 2.0 + drop - 1.5 * ((zc - zc0) / (head_h / 2.0)) ** 2
    blade &= arc
    c.where(blade, M_STEEL)
    c.where(cheek & arc, M_STEEL)
    edge = blade & ~np.roll(blade, -1, axis=1)          # -Y 側の一番外（roll で隣が空なら縁）
    edge |= blade & ((-yc) > 2.0 + drop - 1.5 * ((zc - zc0) / (head_h / 2.0)) ** 2 - 1.6)
    c.where(edge, M_EDGE)
    # 背のとげ（+Y 側）
    c.segment((0, 2, zc0), (0, 6, zc0 - 1), 1.1, M_STEEL)
    c.mark("Edge", 0.0, -(2.0 + drop), float(zc0))
    c.mark("Tip", 0.0, 0.0, zt + 5)
    c.mark("Grip_Sub", 0.0, 0.0, float(p["grip_sub"]))


def _bow_limb_y(t: np.ndarray, brace: float) -> np.ndarray:
    """弓腕の中心線（Y）。t = 0（握りの端）→ 1（先端）。自分側（+Y）へ反り、先だけ前へ返す（リカーブ）。"""
    back = brace * (t ** 1.5)
    recurve = -2.4 * np.clip((t - 0.82) / 0.18, 0.0, 1.0) ** 2
    return back + recurve


def build_bow(c: Canvas, p: dict) -> None:
    reach, brace = float(p["limb_reach"]), float(p["brace"])
    grip_half = 7.0
    # 握り（2x2 の革巻き）と、その上下の太い木の部分
    _handle(c, -5, 3, M_LEATHER)
    c.box(-1, -2, 3, 1, 2, 8, M_WOOD)
    c.box(-1, -2, -9, 1, 2, -5, M_WOOD)
    c.box(-1, -2, 7, 1, 1, 9, M_GOLD)
    c.box(-1, -2, -10, 1, 1, -8, M_GOLD)
    # 上下の弓腕（2x2 の断面を中心線に沿って置く）
    tips = {}
    for sgn, name in ((1, "Limb_Top"), (-1, "Limb_Bottom")):
        n = 48
        ts = np.linspace(0.0, 1.0, n)
        zs = sgn * (grip_half + (reach - grip_half) * ts)
        ys = _bow_limb_y(ts, brace)
        pts = [(0.0, float(y), float(z)) for y, z in zip(ys, zs)]
        c.polyline(pts, 1.05, M_WOOD)
        tip = pts[-1]
        c.segment((0, tip[1], tip[2]), (0, tip[1] + 0.6, tip[2] + sgn * 1.5), 1.0, M_GOLD)  # 弭（はず）
        tips[name] = (tip[1] + 0.8, tip[2])
        c.mark(name, 0.0, tip[1] + 0.8, tip[2])
    # 弦（両端の弭を結ぶ 1 vox の線。X は 0..1 の列）
    y_str = (tips["Limb_Top"][0] + tips["Limb_Bottom"][0]) / 2.0
    z_top, z_bot = tips["Limb_Top"][1], tips["Limb_Bottom"][1]
    c.box(0, int(round(y_str)) - 0, int(round(z_bot)), 1, int(round(y_str)) + 1, int(round(z_top)), M_STRING)
    c.mark("String_Nock", 0.5, float(round(y_str)) + 0.5, 1.0)
    c.mark("Arrow_Rest", 1.5, 0.0, 4.0)


def build_arrow(c: Canvas, p: dict) -> None:
    """矢。原点 = 筈（弦を掛ける所）。右手で弦と一緒につまみ、+Z（前）へ飛ぶ。"""
    shaft = int(p["shaft"])
    c.box(0, 0, 0, 1, 1, shaft, M_WOOD)                # 1 vox の矢柄
    c.box(-1, -1, -1, 2, 2, 1, M_LEATHER)              # 筈
    c.erase_box(0, 1, -1, 1, 2, 1)                     # 弦の溝（+Y 側）
    # 鏃（菱形）
    c.box(-1, -1, shaft, 2, 2, shaft + 3, M_STEEL)
    c.box(0, -2, shaft + 1, 1, 3, shaft + 3, M_STEEL)
    c.box(-2, 0, shaft + 1, 3, 1, shaft + 3, M_STEEL)
    c.box(0, 0, shaft + 3, 1, 1, shaft + 6, M_EDGE)
    c.box(-1, 0, shaft + 3, 2, 1, shaft + 4, M_EDGE)
    c.box(0, -1, shaft + 3, 1, 2, shaft + 4, M_EDGE)
    # 矢羽根（十字に 4 枚。根元側が高い）
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        for k in range(2):
            z0, z1 = 2, 11 - 3 * k
            x0 = 0 + dx * (k + 1)
            y0 = 0 + dy * (k + 1)
            c.box(x0, y0, z0, x0 + 1, y0 + 1, z1, M_CLOTH if (dx, dy) == (0, -1) else M_STRING)
    c.mark("Tip", 0.5, 0.5, shaft + 6)
    c.mark("Nock", 0.5, 0.5, 0.0)


def build_staff(c: Canvas, p: dict) -> None:
    butt, shaft, ring_r = int(p["butt"]), int(p["shaft"]), float(p["ring_r"])
    _handle(c, -butt, shaft, M_WOOD)
    c.box(-2, -2, -butt - 3, 2, 2, -butt, M_GOLD)      # 石突
    _wrap(c, -6, 4)
    # 柄に巻いた金の輪
    for z in (shaft - 14, shaft - 8):
        c.box(-2, -2, z, 2, 2, z + 2, M_GOLD)
    # 頭: 柄の先から Y-Z 平面の金の輪（横から見て円）。中に魔石
    hc = (0.0, 0.0, shaft + ring_r + 1.0)
    zc, yc = c.cz - hc[2], c.cy - hc[1]
    rr = np.sqrt(zc * zc + yc * yc)
    ring = (np.abs(c.cx) < 1.01) & (rr > ring_r - 1.4) & (rr < ring_r + 0.6)
    ring &= ~((zc > ring_r - 2.5) & (np.abs(yc) < 1.5))  # 頂上に小さな切れ目
    c.where(ring, M_GOLD)
    c.box(-2, -2, shaft - 2, 2, 2, shaft + 1, M_GOLD)  # 輪の受け
    # 頂上の左右の飾り爪
    for s in (-1, 1):
        c.segment((0, s * 1.5, hc[2] + ring_r - 1), (0, s * 3.5, hc[2] + ring_r + 2.5), 0.9, M_GOLD)
    # 魔石（縦長の八面体ふう）
    gem = (np.abs(c.cx) + np.abs(yc) * 1.0 + np.abs(zc) * 0.62) < 3.6
    c.where(gem, M_GEM)
    c.mark("Cast_Point", 0.0, 0.0, hc[2])
    c.mark("Tip", 0.0, 0.0, hc[2] + ring_r + 2.5)
    c.mark("Grip_Sub", 0.0, 0.0, float(p["grip_sub"]))


def build_tome(c: Canvas, p: dict) -> None:
    """魔導書。背に付いた金具の取っ手（2x2 の棒）を握り、本は手の下（-Y）へ下がる。"""
    h, w, t = int(p["book_h"]), int(p["book_w"]), int(p["book_t"])
    ht, hh = t // 2, h // 2
    top = -4                       # 本の背（上端）の Y
    bot = top - w                  # 小口（下端）の Y
    # 取っ手: 棒 + 両端の支柱
    c.box(-1, -1, -7, 1, 1, 5, M_GOLD)
    c.box(-1, -4, -7, 1, -1, -5, M_GOLD)
    c.box(-1, -4, 3, 1, -1, 5, M_GOLD)
    # 表紙（箱）と、小口・天地に見える紙
    c.box(-ht, bot, -hh, ht, top, hh, M_COVER)
    c.box(-ht + 1, bot, -hh + 1, ht - 1, top - 1, hh - 1, M_PAPER)
    c.box(-ht + 1, bot, -hh, ht - 1, top - 2, -hh + 1, M_PAPER)
    c.box(-ht + 1, bot, hh - 1, ht - 1, top - 2, hh, M_PAPER)
    # 背表紙の帯
    c.box(-ht, top - 1, -hh, ht, top, hh, M_COVER)
    for z in (-hh + 3, hh - 4):
        c.box(-ht, top - 1, z, ht, top + 1, z + 1, M_GOLD)
    # 角金具（4 隅、表裏）
    for zs in (-hh, hh - 3):
        c.box(-ht - 1, bot, zs, -ht, bot + 3, zs + 3, M_GOLD)
        c.box(ht, bot, zs, ht + 1, bot + 3, zs + 3, M_GOLD)
        c.box(-ht - 1, top - 3, zs, -ht, top, zs + 3, M_GOLD)
        c.box(ht, top - 3, zs, ht + 1, top, zs + 3, M_GOLD)
    # 留め金（小口を回る帯）
    c.box(-ht - 1, bot - 1, -1, ht + 1, bot + 4, 1, M_GOLD)
    c.erase_box(-ht + 1, bot, -1, ht - 1, bot + 4, 1)
    c.box(-ht + 1, bot - 1, -1, ht - 1, bot, 1, M_GOLD)
    c.box(-ht + 1, bot, -1, ht - 1, bot + 1, 1, M_PAPER)
    # 表紙の紋章（両面。金の輪＋魔石）
    yc0 = (top + bot) / 2.0
    yy, zz = c.cy - yc0, c.cz
    rr = np.sqrt(yy * yy + zz * zz)
    for s in (-1, 1):
        face = (c.cx * s > ht) & (c.cx * s < ht + 1)
        c.where(face & (rr > 3.0) & (rr < 4.4), M_GOLD)
        c.where(face & (np.abs(yy) + np.abs(zz) < 2.2), M_GEM)
    c.mark("Cast_Point", ht + 2.0, yc0, 0.0)


# ---------------------------------------------------------------------------
# 追加の剣（日本刀・ショーテル・レイピア・七支刀）
# ---------------------------------------------------------------------------
def _curved_blade(c: Canvas, z0: int, length: int, width: float, sori: float, kissaki: int) -> Tuple[float, float]:
    """反りのある片刃（日本刀）。峰（背）は +Y、刃は -Y。中心線は z とともに +Y 側へ反る（y = sori * t^2）。
    切っ先 kissaki vox で刃側が峰へ寄って尖る。戻り値は刃の中ほどの刃先の (y, z)。"""
    t = np.clip((c.cz - z0) / length, 0.0, 1.0)
    spine = sori * t ** 2 + width / 2.0                       # 峰の y
    z_k0 = z0 + length - kissaki
    w = np.where(c.cz < z_k0, width, width * np.clip((z0 + length - c.cz) / kissaki, 0.0, 1.0) ** 0.6)
    edge_y = spine - w                                        # 刃先の y
    in_x = (c.cx > -1) & (c.cx < 1)
    body = in_x & (c.cz > z0) & (c.cz < z0 + length) & (c.cy < spine) & (c.cy > edge_y - 0.01)
    c.where(body, M_STEEL)
    c.where(body & (c.cy < edge_y + 1.0), M_EDGE)             # 刃文の帯（刃側 1 vox を明るく）
    zm = z0 + length * 0.5
    return float(sori * 0.25 + width / 2.0 - width), float(zm)


def build_katana(c: Canvas, p: dict) -> None:
    blade_len, tsuka = int(p["blade_len"]), int(p["tsuka"])
    sori, width = float(p["sori"]), float(p["blade_w"])
    z_end = 3 - tsuka                                         # 柄尻
    # 柄（2x2）。柄巻きは菱目: 段ごとに布と鮫皮（紙色）を入れ替える
    c.box(-1, -1, z_end, 1, 1, 3, M_CLOTH)
    for z in range(z_end + 1, 3, 2):
        c.box(-1, -1, z, 0, 0, z + 1, M_PAPER)
        c.box(0, 0, z, 1, 1, z + 1, M_PAPER)
    c.box(-2, -2, z_end - 1, 2, 2, z_end + 1, M_STEEL)        # 柄頭（頭）
    # 鍔（楕円の板、z 3..4。握り穴より前）と はばき
    rr = (c.cx / 3.6) ** 2 + (c.cy / 4.6) ** 2
    c.where((c.cz > 3) & (c.cz < 4) & (rr <= 1.0), M_GOLD)
    c.where((c.cz > 3) & (c.cz < 4) & (rr <= 1.0) & (rr > 0.55), M_STEEL)
    c.box(-1, -2, 4, 1, 3, 6, M_GOLD)                         # はばき
    ey, ez = _curved_blade(c, 6, blade_len, width, sori, kissaki=6)
    c.mark("Tip", 0.0, sori + width / 2.0 - 0.5, 6 + blade_len)
    c.mark("Edge", 0.0, ey, ez)
    c.mark("Grip_Sub", 0.0, 0.0, float(z_end + 3))


def build_shotel(c: Canvas, p: dict) -> None:
    """鎌のように大きく反った両刃。刀身は -Y 側へ弧を描き、切っ先は手前（-Z 向き）へ戻る。"""
    reach, depth, sweep = float(p["reach"]), float(p["depth"]), math.radians(float(p["sweep_deg"]))
    width = float(p["blade_w"])
    _handle(c, -6, 3, M_WOOD)
    c.box(-2, -2, -8, 2, 2, -6, M_WOOD)                       # 柄頭
    c.box(-2, -2, 3, 2, 2, 5, M_GOLD)                         # 口金
    z0 = 5.0
    n = 64
    th = np.linspace(0.0, sweep, n)
    ys = -depth * (1.0 - np.cos(th))
    zs = z0 + reach * np.sin(th)
    # 弧に沿って、幅を根元 width → 先 0 へ細らせながら塗る（厚み X は 2）
    for i in range(n - 1):
        f = 1.0 - i / (n - 1)
        r = max(0.9, width / 2.0 * f ** 0.6)
        c.segment((0.0, ys[i], zs[i]), (0.0, ys[i + 1], zs[i + 1]), r, M_STEEL)
    c.mat[((c.cx < -1) | (c.cx > 1)) & (c.mat == M_STEEL)] = 0     # 厚みは 2 vox に揃える
    # 両側の刃（弧の内と外の 1 vox を明るく）
    steel = c.mat == M_STEEL
    nb = np.zeros_like(steel)
    for ax in (1, 2):
        for s in (1, -1):
            nb |= steel & ~np.roll(steel, s, axis=ax)
    c.where(nb, M_EDGE)
    k = int(np.argmin(np.abs(th - math.pi / 2)))
    w_apex = max(0.9, width / 2.0 * (1.0 - k / (n - 1)) ** 0.6)
    c.mark("Tip", 0.0, float(ys[-1]), float(zs[-1]))
    c.mark("Edge", 0.0, float(ys[k]), float(zs[k] + w_apex))   # 弧の頂（外側の刃）
    c.mark("Hook", 0.0, float(ys[k]), float(zs[k] - w_apex))   # 弧の内側の刃（盾を引っかける所）


def build_rapier(c: Canvas, p: dict) -> None:
    blade_len = int(p["blade_len"])
    _handle(c, -6, 3, M_LEATHER)
    c.box(-2, -2, -9, 2, 2, -6, M_GOLD)                       # 柄頭
    # 椀型の鍔（z 3..5、半径 5）と十字の鍔
    rr = np.sqrt(c.cx ** 2 + c.cy ** 2)
    c.where((c.cz > 3) & (c.cz < 4) & (rr <= 5.2), M_STEEL)
    c.where((c.cz > 4) & (c.cz < 5) & (rr <= 5.2) & (rr > 3.8), M_STEEL)
    c.box(-1, -9, 5, 1, 9, 6, M_GOLD)                         # 横棒（キヨン）
    c.box(-1, -10, 5, 1, -8, 7, M_GOLD)
    c.box(-1, 8, 5, 1, 10, 7, M_GOLD)
    # ナックルガード: 鍔の下（-Y）から柄頭へ、手の箱の外（|y| > 4）を通る輪
    c.polyline([(0.0, -5.0, 4.0), (0.0, -5.5, 0.0), (0.0, -5.5, -5.0), (0.0, -3.5, -8.0), (0.0, -2.0, -8.5)], 0.6, M_GOLD)
    c.box(-1, -1, 5, 1, 1, 8, M_STEEL)                        # リカッソ
    # 細い刀身（2x2、最後の 8 vox を 1x1 に）
    c.box(-1, -1, 8, 1, 1, 8 + blade_len - 8, M_STEEL)
    c.box(-1, -1, 9, 1, 0, 8 + blade_len - 8, M_EDGE)         # 鎬の明るい面
    c.box(0, -1, 8 + blade_len - 8, 1, 0, 8 + blade_len, M_EDGE)
    c.mark("Tip", 0.5, -0.5, 8 + blade_len)


def build_shichishito(c: Canvas, p: dict) -> None:
    """七支刀: まっすぐな両刃の刀身から、左右に互い違いで 3 本ずつ枝が上へ伸びる。刀身中央に金の銘。"""
    blade_len, width = int(p["blade_len"]), int(p["blade_w"])
    branch = float(p["branch"])
    _handle(c, -7, 3, M_LEATHER)
    c.box(-2, -2, -9, 2, 2, -7, M_GOLD)                       # 柄頭
    c.box(-2, -3, 3, 2, 3, 5, M_GOLD)                         # 小さな鍔
    _blade(c, 5, blade_len, width, tip_len=5, fuller=False)
    hw = width / 2.0
    zs = [5 + blade_len * f for f in (0.30, 0.42, 0.54, 0.66, 0.76, 0.86)]
    for i, z in enumerate(zs):
        s = -1.0 if i % 2 == 0 else 1.0
        b = branch * (1.0 - 0.12 * i)
        pts = [(0.0, s * (hw - 0.5), z), (0.0, s * (hw + b * 0.55), z + b * 0.35), (0.0, s * (hw + b * 0.8), z + b * 1.0)]
        c.polyline(pts, 1.0, M_STEEL)
        c.segment(pts[-2], pts[-1], 0.75, M_EDGE)
    blade = (c.mat == M_STEEL) | (c.mat == M_EDGE)
    c.mat[((c.cx < -1) | (c.cx > 1)) & blade] = 0             # 枝の厚みも 2 vox
    # 金の銘（刀身の中央、1 段おき）
    for z in range(5 + 4, 5 + int(blade_len * 0.8), 2):
        if (z // 2) % 3:
            c.box(-1, 0, z, 1, 1, z + 1, M_GOLD)
    c.mark("Tip", 0.0, 0.0, 5 + blade_len)


BUILDERS: Dict[str, Callable[[Canvas, dict], None]] = {
    "sword": build_sword,
    "dagger": build_dagger,
    "spear": build_spear,
    "axe": build_axe,
    "bow": build_bow,
    "arrow": build_arrow,
    "staff": build_staff,
    "tome": build_tome,
    "katana": build_katana,
    "shotel": build_shotel,
    "rapier": build_rapier,
    "shichishito": build_shichishito,
}


# ---------------------------------------------------------------------------
# 陰影（上から＋少し手前の光と局所 AO を材質ランプへ割り当て）
# ---------------------------------------------------------------------------
LIGHT_DIR = np.array([0.35, 0.72, 0.6], dtype=np.float32)
LIGHT_DIR /= np.linalg.norm(LIGHT_DIR)


def shade(mat: np.ndarray) -> np.ndarray:
    occ = (mat > 0).astype(np.float32)
    s1 = base._box_blur_3d(occ, passes=1)
    s3 = base._box_blur_3d(s1, passes=2)
    gx, gy, gz = np.gradient(s1)
    nx, ny, nz = -gx, -gy, -gz
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-6
    ndotl = (nx * LIGHT_DIR[0] + ny * LIGHT_DIR[1] + nz * LIGHT_DIR[2]) / norm
    ao = np.clip((s3 - 0.30) * 1.1, 0.0, 0.55)
    s = 0.6 * ndotl - ao + 0.2
    out = np.zeros(mat.shape, dtype=np.uint8)
    for m, ramp in RAMPS.items():
        sel = mat == m
        if not np.any(sel):
            continue
        n = len(ramp)
        lv = np.clip(((s[sel] + 0.55) / 1.1 * n).astype(np.int32), 0, n - 1)
        out[sel] = np.asarray(ramp, dtype=np.uint8)[lv]
    return out


# ---------------------------------------------------------------------------
# GLB 書き出し（静的 1 メッシュ＋目印ノード。pygltflib 不要の最小実装）
# ---------------------------------------------------------------------------
def build_palette_png() -> bytes:
    img = Image.new("RGBA", (256, 1), (0, 0, 0, 255))
    px = img.load()
    for i, (_, rgb) in enumerate(PALETTE, 1):
        px[i, 0] = (*rgb, 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def mesh_weapon(colors: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Greedy Meshing して glTF 座標（メートル、原点 = ソケット）の頂点を返す。"""
    pos, nrm, uv, idx = base.greedy_mesh_part(colors)
    pos = (pos - np.asarray(GRID_OFFSET, dtype=np.float32)) / np.float32(VOX_PER_METER)
    return pos.astype(np.float32), nrm.astype(np.float32), uv.astype(np.float32), idx


def write_weapon_glb(path: Path, name: str, colors: np.ndarray, extras: dict, markers: Dict[str, List[float]]) -> dict:
    pos, nrm, uv, idx = mesh_weapon(colors)
    if len(pos) == 0:
        raise RuntimeError(f"empty weapon mesh: {name}")
    n_verts = len(pos)
    idx_is_u16 = n_verts <= 65535
    idx_arr = idx.astype(np.uint16 if idx_is_u16 else np.uint32)

    blob = bytearray()
    views: List[dict] = []
    accessors: List[dict] = []

    def add_view(data: bytes, target=None) -> int:
        blob.extend(b"\x00" * ((-len(blob)) % 4))
        v = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        blob.extend(data)
        if target is not None:
            v["target"] = target
        views.append(v)
        return len(views) - 1

    def add_acc(view, ctype, count, typ, mn=None, mx=None) -> int:
        a = {"bufferView": view, "componentType": ctype, "count": int(count), "type": typ}
        if mn is not None:
            a["min"], a["max"] = mn, mx
        accessors.append(a)
        return len(accessors) - 1

    img_view = add_view(build_palette_png())
    pmin = [float(v) for v in pos.min(axis=0)]
    pmax = [float(v) for v in pos.max(axis=0)]
    attrs = {
        "POSITION": add_acc(add_view(pos.tobytes(), 34962), 5126, n_verts, "VEC3", pmin, pmax),
        "NORMAL": add_acc(add_view(nrm.tobytes(), 34962), 5126, n_verts, "VEC3"),
        "TEXCOORD_0": add_acc(add_view(uv.tobytes(), 34962), 5126, n_verts, "VEC2"),
    }
    idx_acc = add_acc(add_view(idx_arr.tobytes(), 34963), 5123 if idx_is_u16 else 5125, len(idx_arr), "SCALAR")
    blob.extend(b"\x00" * ((-len(blob)) % 4))

    marker_names = list(markers)
    nodes = [{"name": name, "mesh": 0, "extras": extras}]
    if marker_names:
        nodes[0]["children"] = list(range(1, 1 + len(marker_names)))
    for mn_ in marker_names:
        v = markers[mn_]
        nodes.append({"name": mn_, "translation": [round(float(x) / VOX_PER_METER, 6) for x in v]})

    gltf = {
        "asset": {"version": "2.0", "generator": "pixel-to-voxel-pipeline build_weapons_base3h_ref"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": [{"name": name, "primitives": [{"attributes": attrs, "indices": idx_acc, "material": 0, "mode": 4}]}],
        "materials": [{
            "name": "WeaponPalette",
            "pbrMetallicRoughness": {
                "baseColorFactor": [1.0, 1.0, 1.0, 1.0],
                "baseColorTexture": {"index": 0, "texCoord": 0},
                "metallicFactor": 0.0,
                "roughnessFactor": 0.85,
            },
            "alphaMode": "OPAQUE",
            "doubleSided": False,
        }],
        "textures": [{"sampler": 0, "source": 0}],
        "samplers": [{"magFilter": 9728, "minFilter": 9728, "wrapS": 33071, "wrapT": 33071}],
        "images": [{"bufferView": img_view, "mimeType": "image/png"}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    js += b" " * ((-len(js)) % 4)
    total = 12 + 8 + len(js) + 8 + len(blob)
    out = bytearray(struct.pack("<4sII", b"glTF", 2, total))
    out += struct.pack("<I4s", len(js), b"JSON") + js
    out += struct.pack("<I4s", len(blob), b"BIN\x00") + blob
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return {"vertices": n_verts, "triangles": int(len(idx_arr) // 3), "bytes": len(out),
            "bbox_min_m": pmin, "bbox_max_m": pmax}


# ---------------------------------------------------------------------------
# まとめてビルド
# ---------------------------------------------------------------------------
def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def build_weapon(entry: dict) -> Tuple[np.ndarray, np.ndarray, Dict[str, List[float]]]:
    """1 武器の (材質グリッド, パレット番号グリッド, 目印) を返す。座標は設計座標（glTF 軸、vox）。"""
    c = Canvas()
    BUILDERS[entry["kind"]](c, entry.get("params", {}))
    return c.mat, shade(c.mat), c.markers


def weapon_extras(entry: dict, markers: Dict[str, List[float]], bbox_vox) -> dict:
    socket = entry["socket"]
    ex = {
        "id": entry["id"],
        "name_ja": entry["name_ja"],
        "kind": entry["kind"],
        "attach_socket": socket,
        "attach_bone": SOCKET_PARENT[socket],
        "socket_offset_m": socket_offset_m(socket),
        "vox_per_meter": VOX_PER_METER,
        "grip_axis": [0.0, 0.0, 1.0],
        "up_axis": [0.0, 1.0, 0.0],
        "hands": entry["hands"],
        "weapon_style": entry["weapon_style"],
        "length_m": round(float(bbox_vox[1][2] - bbox_vox[0][2]) / VOX_PER_METER, 4),
        "markers": {k: [round(float(x) / VOX_PER_METER, 6) for x in v] for k, v in markers.items()},
        "palette_slots": PALETTE_SLOTS,
    }
    for key in ("companion", "companion_of"):
        if key in entry:
            ex[key] = entry[key]
    return ex


def occupied_bbox_vox(mat: np.ndarray):
    nz = np.argwhere(mat > 0)
    lo = nz.min(axis=0) - np.asarray(GRID_OFFSET)
    hi = nz.max(axis=0) + 1 - np.asarray(GRID_OFFSET)
    return lo, hi


def build_all(out_dir: Path = DEFAULT_OUT_DIR, only: List[str] | None = None) -> dict:
    cfg = load_config()
    catalog = {"vox_per_meter": VOX_PER_METER, "weapons": []}
    for entry in cfg["weapons"]:
        if only and entry["id"] not in only:
            continue
        mat, colors, markers = build_weapon(entry)
        lo, hi = occupied_bbox_vox(mat)
        extras = weapon_extras(entry, markers, (lo, hi))
        metrics = write_weapon_glb(out_dir / "glb" / f"{entry['id']}.glb", entry["id"], colors, extras, markers)
        catalog["weapons"].append({
            "id": entry["id"],
            "name_ja": entry["name_ja"],
            "kind": entry["kind"],
            "socket": entry["socket"],
            "hands": entry["hands"],
            "voxels": int((mat > 0).sum()),
            "length_m": extras["length_m"],
            "markers": sorted(markers),
            **metrics,
        })
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return catalog


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    ap.add_argument("--only", type=str, default="", help="カンマ区切りの武器 id")
    args = ap.parse_args()
    only = [s.strip() for s in args.only.split(",") if s.strip()] or None
    cat = build_all(args.out_dir, only)
    for w in cat["weapons"]:
        print(f"{w['id']:16s} {w['name_ja']:6s} {w['voxels']:6d} vox  {w['triangles']:5d} tri  {w['length_m']:.3f} m")


if __name__ == "__main__":
    main()
