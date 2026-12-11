#!/usr/bin/env python3
"""標準片手剣（および互換性検証用バリアント）のプロシージャルボクセル生成モジュール。

pixel-to-voxel-pipeline 仕様準拠:
  - 密度: 70.0 vox/m 固定（voxel_base3h_ref と厳密同一）
  - 武器ローカル座標系（ボクセル空間 Z-up）:
      原点 [0, 0, 0] = Grip（右手保持基準 = Weapon_R ソケットピボットに一致）
      Blade_Axis     = [0, -1, 0]（キャラ正面 -Y 方向; glTF変換後は +Z 前方）
      Edge_Direction = [0, 0, -1]（下向き -Z 方向; glTF変換後は -Y 下向き）
      Crossguard軸   = Z方向（刃方向に張り出す）
  - 視認性設計:
      無彩色素体に対して刀身・刃先・峰・鍔・グリップ・柄頭の方向が明確に判別できる
      高コントラストかつ落ち着いた標準パレットを使用（VFX・発光なし）。
  - 交換可能契約:
      寸法パラメータ（WeaponSpec）と接続・計測点（Grip / Blade_Base / Blade_Tip /
      Blade_Axis / Edge_Direction）を完全に分離し、短剣・標準剣・長剣を同一契約で生成可能。
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from pygltflib import (
    Accessor,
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
    Texture,
    TextureInfo,
)

VOX_PER_METER = 70.0

# 武器パレット（素体のニュートラルクレイ 1..8 と衝突しない index 16..26 を使用）
WEAPON_PALETTE: Dict[str, Tuple[int, int, int]] = {
    "grip_dark":   (64, 48, 40),    # グリップ革（暗）
    "grip_mid":    (88, 66, 52),    # グリップ革（明）
    "pommel_dark": (78, 82, 92),    # 柄頭（暗鋼）
    "guard_dark":  (138, 108, 56),  # 鍔（暗真鍮）
    "guard_mid":   (178, 144, 78),  # 鍔（真鍮）
    "guard_hi":    (208, 176, 104), # 鍔（ハイライト）
    "spine_dark":  (102, 112, 128), # 刀身・峰側（暗鋼 — 刃の向きと対比）
    "blade_mid":   (156, 168, 184), # 刀身・平（標準鋼）
    "blade_hi":    (198, 210, 224), # 刀身・明鋼
    "edge_bright": (236, 244, 252), # 刃先（Edge_Direction 側の明瞭なハイライト）
    "fuller":      (124, 134, 148), # 樋（刀身中央溝）
}
WEAPON_PALETTE_OFFSET = 16
WEAPON_PALETTE_INDEX = {name: WEAPON_PALETTE_OFFSET + i for i, name in enumerate(WEAPON_PALETTE)}


@dataclass(frozen=True)
class WeaponSpec:
    weapon_id: str
    display_name: str
    pommel_len: int      # 柄頭長さ (vox, -l側)
    grip_back: int       # グリップ後方 (vox, -l側)
    grip_front: int      # グリップ前方 (vox, +l側)
    guard_len: int       # 鍔厚み (vox, 刀身軸方向)
    guard_half_z: int    # 鍔の刃方向半幅 (vox)
    guard_half_x: int    # 鍔の腹方向半幅 (vox)
    blade_len: int       # 刀身長さ (vox)
    blade_half_x: int    # 刀身厚み半幅 (vox; 1 -> 厚み2vox)
    blade_z_up: int      # 峰側 (+Z) 高さ (vox)
    blade_z_down: int    # 刃側 (-Z, Edge_Direction) 深さ (vox)
    tip_taper_len: int   # 切っ先テーパー長 (vox)

    @property
    def blade_base_l(self) -> float:
        return float(self.grip_front + self.guard_len)

    @property
    def blade_tip_l(self) -> float:
        return float(self.grip_front + self.guard_len + self.blade_len)

    @property
    def total_len_vox(self) -> int:
        return self.pommel_len + self.grip_back + self.grip_front + self.guard_len + self.blade_len


STANDARD_SWORD_1H = WeaponSpec(
    weapon_id="sword_1h_standard",
    display_name="Standard One-Handed Sword (64 vox / 0.914 m)",
    pommel_len=3,
    grip_back=7,
    grip_front=4,
    guard_len=3,
    guard_half_z=7,
    guard_half_x=2,
    blade_len=47,
    blade_half_x=1,   # 厚み 2 vox
    blade_z_up=2,     # 峰側 2 vox
    blade_z_down=3,   # 刃側 3 vox（計 5 vox 幅、刃側がわずかに広く非対称で刃向きが一目瞭然）
    tip_taper_len=10,
)

SHORT_SWORD_1H = WeaponSpec(
    weapon_id="sword_1h_short",
    display_name="Short One-Handed Sword (46 vox / 0.657 m)",
    pommel_len=3,
    grip_back=6,
    grip_front=4,
    guard_len=3,
    guard_half_z=6,
    guard_half_x=2,
    blade_len=30,
    blade_half_x=1,
    blade_z_up=2,
    blade_z_down=3,
    tip_taper_len=8,
)

LONG_SWORD_1H = WeaponSpec(
    weapon_id="sword_1h_long",
    display_name="Long One-Handed Sword (80 vox / 1.143 m)",
    pommel_len=4,
    grip_back=7,
    grip_front=4,
    guard_len=3,
    guard_half_z=8,
    guard_half_x=2,
    blade_len=62,
    blade_half_x=1,
    blade_z_up=2,
    blade_z_down=3,
    tip_taper_len=12,
)

WEAPON_PRESETS: Dict[str, WeaponSpec] = {
    "standard": STANDARD_SWORD_1H,
    "short": SHORT_SWORD_1H,
    "long": LONG_SWORD_1H,
}


def build_sword_voxels(spec: WeaponSpec = STANDARD_SWORD_1H) -> Tuple[np.ndarray, np.ndarray, dict]:
    """武器ローカル空間で片手剣ボクセル配列と原点・契約メタデータを生成する。

    戻り値:
      grid: (Nx, Ny, Nz) uint8 パレットインデックス配列（武器ローカル空間、Z-up、刀身は -Y 方向）
      origin: (3,) float64 グリッド内の Grip 原点位置 [ox, oy, oz]
      contract: 接続・計測点（Grip, Blade_Base, Blade_Tip, Blade_Axis, Edge_Direction）の定義 dict
    """
    # 軸マッピング:
    #   l (刀身軸): 0 が Grip、+l が剣先方向 = ボクセル空間の -Y 方向
    #   x (刀身の腹): 0 が中心（厚み ±blade_half_x）
    #   z (刃/峰方向): +Z が峰、-Z が刃（Edge_Direction = [0, 0, -1]）
    l_min = -(spec.grip_back + spec.pommel_len)
    l_max = spec.grip_front + spec.guard_len + spec.blade_len

    pad = 2
    nx = max(spec.guard_half_x, spec.blade_half_x, 2) * 2 + pad * 2
    ny = (l_max - l_min) + pad * 2
    nz = max(spec.guard_half_z, spec.blade_z_up, spec.blade_z_down, 3) * 2 + pad * 2

    ox = nx // 2
    # y_grid = oy - l  -> l = l_max のとき y_grid = pad、l = l_min のとき y_grid = ny - pad
    oy = pad + l_max
    oz = nz // 2

    grid = np.zeros((nx, ny, nz), dtype=np.uint8)
    P = WEAPON_PALETTE_INDEX

    def set_vox(x0: int, x1: int, l0: int, l1: int, z0: int, z1: int, color_name: str):
        # l in [l0, l1) -> y_grid in [oy - l1, oy - l0)
        y0 = oy - l1
        y1 = oy - l0
        grid[ox + x0:ox + x1, y0:y1, oz + z0:oz + z1] = P[color_name]

    # 1) Pommel（柄頭: l in [l_min, -grip_back)）
    p0, p1 = l_min, -spec.grip_back
    set_vox(-2, 2, p0, p1, -2, 2, "pommel_dark")
    set_vox(-1, 1, p0, p0 + 1, -1, 1, "guard_dark")  # 柄頭エンドアクセント

    # 2) Grip（グリップ: l in [-grip_back, grip_front)）
    g0, g1 = -spec.grip_back, spec.grip_front
    set_vox(-1, 1, g0, g1, -1, 2, "grip_dark")
    # 握り帯の縞模様（回転方向の視認性向上）
    for l in range(g0 + 1, g1, 2):
        set_vox(-1, 1, l, l + 1, -1, 2, "grip_mid")

    # 3) Crossguard（鍔: l in [grip_front, grip_front + guard_len)）
    c0, c1 = spec.grip_front, spec.grip_front + spec.guard_len
    gx, gz = spec.guard_half_x, spec.guard_half_z
    set_vox(-gx, gx, c0, c1, -gz, gz, "guard_mid")
    # 鍔の上下端ハイライト・刃側をやや鋭角に面取りして向きを判別しやすくする
    set_vox(-gx, gx, c0, c1, gz - 2, gz, "guard_hi")
    set_vox(-gx, gx, c0, c1, -gz, -gz + 2, "guard_dark")
    # 鍔の先端（刃側 -Z）を1vox前方へ張り出させて方向性を明確化
    set_vox(-1, 1, c1, c1 + 1, -gz + 1, -gz + 3, "guard_hi")

    # 4) Blade（刀身: l in [c1, c1 + blade_len)）
    b0 = c1
    b1 = c1 + spec.blade_len
    bx = spec.blade_half_x
    taper_start = b1 - spec.tip_taper_len

    for l in range(b0, b1):
        if l < taper_start:
            z_lo = -spec.blade_z_down
            z_hi = spec.blade_z_up
        else:
            # 切っ先テーパー: 峰側(+Z)と刃側(-Z)から先端へ絞り込む（刃先が少し長く残る片刃/剣先シルエット）
            u = (l - taper_start) / float(max(1, spec.tip_taper_len - 1))
            z_hi = max(0, int(round(spec.blade_z_up * (1.0 - u))))
            z_lo = min(-1, int(round(-spec.blade_z_down * (1.0 - 0.85 * u))))
            if l >= b1 - 2:
                z_lo = -1
                z_hi = 0
        # 峰側（暗鋼）
        if z_hi > 0:
            set_vox(-bx, bx, l, l + 1, 0, z_hi, "spine_dark")
        # 刀身中央（標準鋼・樋）
        if z_lo + 1 < 0:
            set_vox(-bx, bx, l, l + 1, z_lo + 1, 0, "blade_mid")
            if b0 + 3 <= l < taper_start - 2 and z_lo + 2 < 0:
                set_vox(-bx, bx, l, l + 1, -1, 0, "fuller")
        # 刃先（Edge_Direction = -Z 側、最明色ハイライト）
        set_vox(-bx, bx, l, l + 1, z_lo, z_lo + 1, "edge_bright")
        # 切っ先先端ハイライト
        if l >= b1 - 3:
            set_vox(-bx, bx, l, l + 1, z_lo, max(z_lo + 1, z_hi), "blade_hi")

    origin = np.array([float(ox), float(oy), float(oz)], dtype=np.float64)

    # 接続・計測点定義（ボクセルローカル座標 Z-up, 単位 vox および glTF座標 Y-up, 単位 m）
    scale = 1.0 / VOX_PER_METER

    def vox_to_gltf_vec(v: List[float]) -> List[float]:
        return [round(v[0] * scale, 6), round(v[2] * scale, 6), round(-v[1] * scale, 6)]

    grip_vox = [0.0, 0.0, 0.0]
    blade_base_vox = [0.0, -spec.blade_base_l, 0.0]
    blade_tip_vox = [0.0, -spec.blade_tip_l, -0.5]
    blade_axis_vox = [0.0, -1.0, 0.0]
    edge_dir_vox = [0.0, 0.0, -1.0]

    contract = {
        "schema_version": "1.0",
        "weapon_id": spec.weapon_id,
        "display_name": spec.display_name,
        "vox_per_meter": VOX_PER_METER,
        "socket_target": "Weapon_R",
        "socket_parent_bone": "Hand_R",
        "dimensions_vox": {
            "total_length": spec.total_len_vox,
            "blade_length": spec.blade_len,
            "guard_width_edge_axis": spec.guard_half_z * 2,
            "blade_width_edge_axis": spec.blade_z_up + spec.blade_z_down,
            "blade_thickness": spec.blade_half_x * 2,
        },
        "dimensions_m": {
            "total_length": round(spec.total_len_vox * scale, 4),
            "blade_length": round(spec.blade_len * scale, 4),
        },
        "landmarks_vox_local": {
            "Grip": grip_vox,
            "Blade_Base": blade_base_vox,
            "Blade_Tip": blade_tip_vox,
            "Blade_Axis": blade_axis_vox,
            "Edge_Direction": edge_dir_vox,
        },
        "landmarks_gltf_local_m": {
            "Grip": vox_to_gltf_vec(grip_vox),
            "Blade_Base": vox_to_gltf_vec(blade_base_vox),
            "Blade_Tip": vox_to_gltf_vec(blade_tip_vox),
            "Blade_Axis": [0.0, 0.0, 1.0],
            "Edge_Direction": [0.0, -1.0, 0.0],
        },
        "mount_contract": {
            "grip_binding": "Weapon_R socket origin coincides with Grip [0,0,0]. Zero translational drift permitted during held states.",
            "blade_forward_convention": "In bind pose (A-pose), Blade_Axis points forward (-Y vox / +Z glTF) and Edge_Direction points downward (-Z vox / -Y glTF).",
            "swappability": "Any 1H sword adhering to this Grip origin and Blade_Axis/Edge_Direction convention mounts directly onto Weapon_R without animation re-authoring."
        }
    }
    return grid, origin, contract


def build_combined_palette_png(clay_palette: Dict[str, Tuple[int, int, int]], clay_index: Dict[str, int]) -> bytes:
    """素体クレイパレット(1..8) + 武器パレット(16..26) を統合した 256x1 RGBA PNG を生成する。"""
    img = Image.new("RGBA", (256, 1), (0, 0, 0, 255))
    px = img.load()
    for name, idx in clay_index.items():
        r, g, b = clay_palette[name]
        px[idx, 0] = (r, g, b, 255)
    for name, idx in WEAPON_PALETTE_INDEX.items():
        r, g, b = WEAPON_PALETTE[name]
        px[idx, 0] = (r, g, b, 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def export_standalone_weapon_glb(
    out_path: Path,
    greedy_mesh_fn,
    spec: WeaponSpec = STANDARD_SWORD_1H,
) -> dict:
    """片手剣を人体から独立した単体 GLB（Grip = [0,0,0] 原点、計測点ノード付き）として出力する。"""
    grid, origin, contract = build_sword_voxels(spec)
    pos_v, nrm_v, uv_v, idx_v = greedy_mesh_fn(grid)
    # ローカル Grip 原点基準へシフト
    pos_local_v = pos_v.astype(np.float64) - origin[None, :]

    scale = 1.0 / VOX_PER_METER
    pos_g = np.empty_like(pos_local_v, dtype=np.float32)
    pos_g[:, 0] = (pos_local_v[:, 0] * scale).astype(np.float32)
    pos_g[:, 1] = (pos_local_v[:, 2] * scale).astype(np.float32)
    pos_g[:, 2] = (-pos_local_v[:, 1] * scale).astype(np.float32)

    nrm_g = np.empty_like(nrm_v, dtype=np.float32)
    nrm_g[:, 0] = nrm_v[:, 0]
    nrm_g[:, 1] = nrm_v[:, 2]
    nrm_g[:, 2] = -nrm_v[:, 1]
    nrm_g /= np.maximum(np.linalg.norm(nrm_g, axis=1, keepdims=True), 1e-8)

    uv_g = uv_v.astype(np.float32)
    idx_u16 = idx_v.astype(np.uint16)

    # 武器専用パレット PNG
    img = Image.new("RGBA", (256, 1), (0, 0, 0, 255))
    px = img.load()
    for name, idx in WEAPON_PALETTE_INDEX.items():
        r, g, b = WEAPON_PALETTE[name]
        px[idx, 0] = (r, g, b, 255)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    blob = bytearray()
    buffer_views: List[BufferView] = []
    accessors: List[Accessor] = []

    def add_bv(data: bytes, target: int | None = None) -> int:
        pad = (-len(blob)) % 4
        if pad:
            blob.extend(b"\x00" * pad)
        off = len(blob)
        blob.extend(data)
        buffer_views.append(BufferView(buffer=0, byteOffset=off, byteLength=len(data), target=target))
        return len(buffer_views) - 1

    def add_acc(bv_idx: int, comp_type: int, count: int, acc_type: str, mn=None, mx=None) -> int:
        accessors.append(Accessor(bufferView=bv_idx, byteOffset=0, componentType=comp_type, count=count, type=acc_type, min=mn, max=mx))
        return len(accessors) - 1

    img_bv = add_bv(png_bytes)
    pos_bv = add_bv(pos_g.tobytes(), target=34962)
    nrm_bv = add_bv(nrm_g.tobytes(), target=34962)
    uv_bv = add_bv(uv_g.tobytes(), target=34962)
    idx_bv = add_bv(idx_u16.tobytes(), target=34963)

    pos_acc = add_acc(pos_bv, 5126, len(pos_g), "VEC3", mn=[float(v) for v in pos_g.min(axis=0)], mx=[float(v) for v in pos_g.max(axis=0)])
    nrm_acc = add_acc(nrm_bv, 5126, len(nrm_g), "VEC3", mn=[float(v) for v in nrm_g.min(axis=0)], mx=[float(v) for v in nrm_g.max(axis=0)])
    uv_acc = add_acc(uv_bv, 5126, len(uv_g), "VEC2")
    idx_acc = add_acc(idx_bv, 5123, len(idx_u16), "SCALAR")

    lm = contract["landmarks_gltf_local_m"]
    nodes = [
        Node(name="WeaponRoot", children=[1, 2, 3], mesh=0, extras={"weapon_contract": contract}),
        Node(name="Grip", translation=lm["Grip"]),
        Node(name="Blade_Base", translation=lm["Blade_Base"]),
        Node(name="Blade_Tip", translation=lm["Blade_Tip"]),
    ]

    pad = (-len(blob)) % 4
    if pad:
        blob.extend(b"\x00" * pad)

    gltf = GLTF2(
        asset=Asset(version="2.0", generator="pixel-to-voxel-pipeline/sword_1h"),
        scene=0,
        scenes=[Scene(nodes=[0])],
        nodes=nodes,
        meshes=[Mesh(name=spec.weapon_id, primitives=[
            Primitive(
                attributes={"POSITION": pos_acc, "NORMAL": nrm_acc, "TEXCOORD_0": uv_acc},
                indices=idx_acc,
                material=0,
            )
        ])],
        materials=[Material(
            name="StandardSword1HPalette",
            pbrMetallicRoughness=PbrMetallicRoughness(
                baseColorTexture=TextureInfo(index=0),
                metallicFactor=0.25,
                roughnessFactor=0.55,
            ),
        )],
        textures=[Texture(sampler=0, source=0)],
        images=[GLTFImage(bufferView=img_bv, mimeType="image/png")],
        samplers=[Sampler(magFilter=9728, minFilter=9728, wrapS=33071, wrapT=33071)],
        accessors=accessors,
        bufferViews=buffer_views,
        buffers=[Buffer(byteLength=len(blob))],
    )
    gltf.set_binary_blob(bytes(blob))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(out_path))
    return {
        "file": str(out_path),
        "vertices": len(pos_g),
        "triangles": len(idx_u16) // 3,
        "contract": contract,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--out-glb", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    parser.add_argument("--preset", choices=list(WEAPON_PRESETS), default="standard")
    args = parser.parse_args()
    sys.path.insert(0, str(args.repo_root / "scripts"))
    import build_voxel_base3h_ref as ref
    res = export_standalone_weapon_glb(args.out_glb, ref.greedy_mesh_part, WEAPON_PRESETS[args.preset])
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(res["contract"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in res.items() if k != "contract"}, ensure_ascii=False, indent=2))
