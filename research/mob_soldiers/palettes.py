"""Role-based fixed palette slots (C0-C6) and faction presets for mob soldiers.

Palette layout (256x1 RGBA, NEAREST + CLAMP_TO_EDGE):
  - Index 0        : empty sentinel
  - Indices  1..42 : C0..C6 (7 role slots x 6 AO+toplight shades)
  - Index 43       : fixed dark joint/seam accent
  - Indices 49..84 : warhorse 'bay' natural colors (coat, mane, blaze, muzzle, hoof, eye x 6)
  - Indices 85..120: warhorse 'white' natural colors (coat, mane, blaze, muzzle, hoof, eye x 6)
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image
from pygltflib import GLTF2

ROLE_SLOTS: Tuple[str, ...] = (
    "C0",  # 素体ベース（顔なしニュートラル／肌・下着）
    "C1",  # 主体布色（チュニック・ローブ・馬衣ベース）
    "C2",  # 副布色（ズボン・袖・マント裏・巻布）
    "C3",  # 革（ベルト・ブーツ・鞘・鞍・手綱・ポーチ）
    "C4",  # 金属（兜・胸当て・肩鎧・武器刃・盾枠）
    "C5",  # 陣営差し色（羽根飾り・タバード・紋章・旗・肩帯・馬衣縁）
    "C6",  # 特殊色（杖宝玉・薬瓶・回復十字/紋章）
)

SLOT_ID: Dict[str, int] = {name: i + 1 for i, name in enumerate(ROLE_SLOTS)}
SEAM_INDEX: int = 43
HORSE_BAY_BASE: int = 49
HORSE_WHITE_BASE: int = 85

RGB = Tuple[int, int, int]

# C0 skin presets (default "clay" maximizes class/helmet silhouette contrast at 64px; "peach" for warm skin).
SKIN_PRESETS: Dict[str, List[RGB]] = {
    "clay": [
        (128, 122, 118),
        (150, 144, 138),
        (172, 165, 158),
        (192, 185, 178),
        (210, 204, 196),
        (228, 222, 214),
    ],
    "peach": [
        (184, 136, 104),
        (200, 152, 118),
        (214, 168, 132),
        (228, 184, 148),
        (238, 198, 162),
        (246, 210, 176),
    ],
}
_COMMON_C0: List[RGB] = SKIN_PRESETS["clay"]

# Luminous emerald-mint C6 so potions/healing crosses/arcane orbs pop cleanly against all 4 factions.
_COMMON_C6: List[RGB] = [
    (18, 96, 72),
    (28, 134, 98),
    (42, 174, 126),
    (62, 210, 154),
    (96, 238, 182),
    (158, 254, 218),
]

FACTION_PRESETS: Dict[str, Dict[str, List[RGB]]] = {
    # 帝国軍: 紺・白・金・赤差し色
    "empire": {
        "C0": _COMMON_C0,
        "C1": [(18, 28, 62), (26, 40, 86), (36, 54, 112), (48, 70, 140), (62, 88, 168), (84, 112, 196)],
        "C2": [(138, 144, 158), (164, 170, 184), (188, 194, 206), (210, 215, 226), (228, 232, 242), (244, 247, 252)],
        "C3": [(42, 24, 16), (60, 36, 24), (80, 48, 32), (100, 62, 42), (120, 78, 54), (140, 96, 68)],
        "C4": [(118, 90, 36), (150, 116, 46), (182, 146, 60), (210, 174, 78), (232, 200, 106), (250, 226, 148)],
        "C5": [(102, 18, 24), (138, 26, 34), (172, 36, 44), (202, 48, 56), (226, 68, 74), (246, 102, 104)],
        "C6": _COMMON_C6,
    },
    # 革命軍: 赤茶・灰・生成り・橙差し色
    "rebel": {
        "C0": _COMMON_C0,
        "C1": [(76, 28, 24), (102, 38, 32), (128, 50, 42), (154, 64, 52), (178, 82, 66), (200, 102, 84)],
        "C2": [(134, 122, 102), (156, 144, 122), (178, 166, 142), (198, 186, 162), (216, 206, 182), (232, 224, 202)],
        "C3": [(48, 30, 22), (68, 44, 32), (88, 58, 42), (110, 74, 54), (132, 90, 68), (152, 108, 84)],
        "C4": [(62, 66, 74), (82, 88, 98), (104, 110, 122), (128, 134, 146), (152, 158, 170), (178, 184, 196)],
        "C5": [(138, 58, 14), (172, 76, 18), (204, 98, 24), (228, 122, 34), (246, 148, 54), (254, 180, 92)],
        "C6": _COMMON_C6,
    },
    # 傭兵: 濃緑・茶・鉄・黄土差し色
    "mercenary": {
        "C0": _COMMON_C0,
        "C1": [(20, 48, 32), (28, 66, 44), (38, 86, 58), (48, 108, 72), (62, 128, 88), (82, 150, 108)],
        "C2": [(72, 54, 38), (94, 72, 52), (116, 90, 66), (138, 108, 82), (160, 128, 98), (182, 148, 116)],
        "C3": [(52, 30, 16), (72, 44, 24), (94, 58, 32), (116, 74, 42), (138, 90, 54), (160, 108, 68)],
        "C4": [(68, 74, 84), (90, 98, 110), (114, 122, 136), (138, 148, 162), (164, 174, 188), (190, 200, 214)],
        "C5": [(122, 88, 22), (154, 114, 30), (184, 138, 40), (210, 164, 52), (232, 188, 72), (248, 212, 104)],
        "C6": _COMMON_C6,
    },
    # 基準中立: 灰青・オフ白・鉄・水色差し色
    "neutral": {
        "C0": _COMMON_C0,
        "C1": [(46, 60, 82), (62, 80, 108), (80, 102, 134), (98, 124, 160), (118, 146, 184), (142, 170, 206)],
        "C2": [(142, 146, 154), (166, 170, 178), (188, 192, 200), (208, 212, 220), (226, 230, 236), (242, 245, 250)],
        "C3": [(48, 36, 30), (66, 50, 42), (84, 66, 56), (104, 82, 70), (124, 100, 86), (144, 118, 102)],
        "C4": [(82, 90, 102), (106, 116, 130), (130, 142, 158), (156, 168, 186), (182, 194, 212), (208, 220, 236)],
        "C5": [(28, 96, 138), (40, 124, 174), (56, 152, 206), (76, 178, 230), (106, 204, 246), (150, 228, 254)],
        "C6": _COMMON_C6,
    },
}

_HORSE_NATURAL_GROUPS: Tuple[str, ...] = ("coat", "mane", "blaze", "muzzle", "hoof", "eye")

_HORSE_NATURAL_RAMPS: Dict[str, Dict[str, List[RGB]]] = {
    "bay": {
        "coat": [(72, 34, 22), (96, 48, 30), (122, 63, 38), (148, 79, 47), (172, 96, 58), (194, 118, 74)],
        "mane": [(22, 18, 22), (32, 26, 30), (44, 36, 40), (58, 48, 52), (74, 62, 66), (92, 78, 82)],
        "blaze": [(178, 174, 168), (198, 195, 190), (216, 213, 208), (230, 228, 224), (242, 240, 236), (250, 249, 246)],
        "muzzle": [(46, 34, 32), (62, 48, 46), (78, 62, 58), (94, 76, 72), (112, 92, 86), (128, 108, 100)],
        "hoof": [(30, 32, 38), (44, 46, 54), (60, 63, 72), (78, 82, 94), (98, 104, 118), (122, 128, 144)],
        "eye": [(16, 14, 20), (24, 22, 30), (36, 34, 44), (180, 184, 192), (228, 232, 240), (252, 254, 255)],
    },
    "white": {
        "coat": [(138, 146, 162), (162, 170, 184), (186, 193, 204), (208, 214, 222), (228, 232, 238), (246, 248, 252)],
        "mane": [(116, 128, 148), (142, 154, 174), (168, 180, 198), (194, 204, 218), (216, 224, 236), (238, 244, 252)],
        "blaze": [(188, 192, 200), (206, 210, 218), (222, 226, 232), (236, 238, 244), (246, 248, 252), (254, 254, 255)],
        "muzzle": [(126, 114, 120), (148, 136, 142), (170, 158, 164), (190, 178, 184), (208, 198, 202), (224, 214, 218)],
        "hoof": [(48, 52, 62), (66, 72, 84), (86, 94, 108), (108, 116, 132), (132, 140, 156), (156, 166, 182)],
        "eye": [(16, 18, 26), (26, 28, 38), (40, 42, 54), (180, 184, 194), (228, 232, 242), (252, 254, 255)],
    },
}


def palette_index_for(slot_id: int, shade: int) -> int:
    """Return 1-based 256x1 palette index for role slot_id (1..7) and shade (0..5)."""
    return (slot_id - 1) * 6 + max(0, min(5, shade)) + 1


def build_palette_png(faction: str, skin: str = "clay") -> bytes:
    """Build a 256x1 RGBA PNG palette for the requested faction & skin preset."""
    if faction not in FACTION_PRESETS:
        raise ValueError(f"Unknown faction '{faction}'. Expected one of {tuple(FACTION_PRESETS)}")
    if skin not in SKIN_PRESETS:
        raise ValueError(f"Unknown skin '{skin}'. Expected one of {tuple(SKIN_PRESETS)}")
    pal = FACTION_PRESETS[faction]
    img = Image.new("RGBA", (256, 1), (0, 0, 0, 255))
    px = img.load()

    for slot_name, sid in SLOT_ID.items():
        ramp = SKIN_PRESETS[skin] if slot_name == "C0" else pal[slot_name]
        for shade_idx, (r, g, b) in enumerate(ramp):
            px[palette_index_for(sid, shade_idx), 0] = (r, g, b, 255)

    px[SEAM_INDEX, 0] = (92, 94, 100, 255) if skin == "clay" else (106, 90, 82, 255)

    for base_idx, coat_name in ((HORSE_BAY_BASE, "bay"), (HORSE_WHITE_BASE, "white")):
        ramps = _HORSE_NATURAL_RAMPS[coat_name]
        for g_idx, gname in enumerate(_HORSE_NATURAL_GROUPS):
            for s_idx, (r, g, b) in enumerate(ramps[gname]):
                px[base_idx + g_idx * 6 + s_idx, 0] = (r, g, b, 255)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def remap_horse_grid(grid: np.ndarray, coat: str) -> np.ndarray:
    """Remap build_warhorse.py voxel indices (1..60) into mob_soldiers fixed palette layout.

    - Horse cloth (37..42) -> C1 (main cloth / caparison body)
    - Horse gold  (43..48) -> C5 (faction accent / caparison trim & emblem)
    - Horse leather (31..36) -> C3 (saddle, reins, girth, stirrup straps)
    - Natural coat/mane/blaze/muzzle/hoof/eye -> HORSE_BAY_BASE or HORSE_WHITE_BASE
    """
    if coat not in ("bay", "white"):
        raise ValueError(f"Unknown horse coat '{coat}'")
    base = HORSE_BAY_BASE if coat == "bay" else HORSE_WHITE_BASE
    lut = np.zeros(256, dtype=np.uint8)
    # Natural groups in build_warhorse.py: 1:coat, 2:mane, 3:blaze, 4:muzzle, 5:hoof
    for mat_idx_1based, grp_offset in ((1, 0), (2, 1), (3, 2), (4, 3), (5, 4)):
        for shade in range(6):
            src = (mat_idx_1based - 1) * 6 + shade + 1
            lut[src] = base + grp_offset * 6 + shade
    # 9:eye -> grp_offset 5
    for shade in range(6):
        src = (9 - 1) * 6 + shade + 1
        lut[src] = base + 5 * 6 + shade
    # 6:leather -> C3, 7:cloth -> C1, 8:gold -> C5
    for src_grp, dst_slot in ((6, "C3"), (7, "C1"), (8, "C5")):
        sid = SLOT_ID[dst_slot]
        for shade in range(6):
            src = (src_grp - 1) * 6 + shade + 1
            lut[src] = palette_index_for(sid, shade)
    return lut[grid]


def swap_glb_faction(src_glb: Path, dst_glb: Path, faction: str, skin: str = "clay") -> Path:
    """Replace only the embedded 256x1 palette PNG inside an existing GLB, keeping geometry identical."""
    gltf = GLTF2().load(str(src_glb))
    blob = bytearray(gltf.binary_blob())
    if not gltf.images or gltf.images[0].bufferView is None:
        raise ValueError(f"GLB has no embedded image bufferView: {src_glb}")

    img_bv_idx = gltf.images[0].bufferView
    old_bv = gltf.bufferViews[img_bv_idx]
    old_off = int(old_bv.byteOffset or 0)
    old_len = int(old_bv.byteLength)

    new_png = build_palette_png(faction, skin=skin)
    pad = (-len(new_png)) % 4
    padded_png = new_png + (b"\x00" * pad)

    if len(new_png) <= old_len and old_off + old_len <= len(blob):
        blob[old_off : old_off + len(new_png)] = new_png
        if len(new_png) < old_len:
            blob[old_off + len(new_png) : old_off + old_len] = b"\x00" * (old_len - len(new_png))
        old_bv.byteLength = len(new_png)
    else:
        # Append padded PNG at end of blob and update bufferView offset/length
        end_pad = (-len(blob)) % 4
        if end_pad:
            blob.extend(b"\x00" * end_pad)
        new_off = len(blob)
        blob.extend(padded_png)
        old_bv.byteOffset = new_off
        old_bv.byteLength = len(new_png)

    gltf.buffers[0].byteLength = len(blob)
    if gltf.materials:
        gltf.materials[0].name = f"MobPalette_{faction}"
    gltf.set_binary_blob(bytes(blob))
    dst_glb.parent.mkdir(parents=True, exist_ok=True)
    gltf.save_binary(str(dst_glb))
    return dst_glb
