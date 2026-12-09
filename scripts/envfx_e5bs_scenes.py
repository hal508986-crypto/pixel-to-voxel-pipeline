"""E5b-S: ユニットを含むゲートシーン（D1）の生成。純粋関数（ファイル I/O は scene_text と write_unit_scene だけ）。

60×60 実マップ（field_60x60_envfx_e5b0）の上に、味方・敵合わせて 12 体＋宝箱 3 個を置く。
ヒーロー級（味方 6 体・高精細 3 頭身）と量産級（敵 6 体）を混ぜる。ユニットと宝箱は outline=1（輪郭の対象）。
置き場所は、基底シーンの「平らな草タイルが 1 枚だけの y=0 のマス」から、2 m 格子で注視点に近い順に選ぶ（プロップ・木・川・崖の上に置かない）。
"""

from collections import defaultdict

BASE_SCENE_NAME = "field_60x60_envfx_e5b0"
UNITS_SCENE_NAME = "units_60x60_e5bs"
CENTER = (22.0, 26.0)  # 注視点（x, z）。基底シーンの平らな草地が広い場所
FLAT_TILES = {"tile_grass_plain.glb", "tile_sakura_grass.glb", "tile_meadow_h1.glb", "tile_cobble_straight.glb"}

# (パス, 級)。級: hero = 味方のヒーロー級、mass = 敵の量産級
UNITS = (
    ("outputs/ibuki_v2/glb/ibuki_v2.glb", "hero"),
    ("outputs/hilde/glb/hilde.glb", "hero"),
    ("outputs/swordswoman/glb/swordswoman.glb", "hero"),
    ("outputs/spearman/glb/spearman.glb", "hero"),
    ("outputs/archer/glb/archer.glb", "hero"),
    ("outputs/mage/glb/mage.glb", "hero"),
    ("outputs/slime/glb/slime.glb", "mass"),
    ("outputs/enemies/slime_v2/glb/slime_v2.glb", "mass"),
    ("outputs/skeleton/glb/skeleton.glb", "mass"),
    ("outputs/enemies/zombie/glb/zombie.glb", "mass"),
    ("outputs/thief/glb/thief.glb", "mass"),
    ("outputs/enemies/skeleton_spear/glb/skeleton_spear.glb", "mass"),
)
CHESTS = ("outputs/srpg_chests/glb/chest_wood_iron.glb", "outputs/srpg_chests/glb/chest_royal_gold.glb",
          "outputs/srpg_chests/glb/chest_obsidian_arcane.glb")


def parse_scene(lines):
    """シーンの本文行（コメント・空行を除く）を [path, x, y, z, ...] の語のリストにする。"""
    return [l.split() for l in lines if l.strip() and not l.lstrip().startswith("#")]


def free_flat_cells(rows):
    """平らな草タイルが 1 枚だけで y=0 のマスの集合 {(x, z)}。"""
    occupancy = defaultdict(list)
    for p in rows:
        occupancy[(round(float(p[1])), round(float(p[3])))].append((p[0].split("/")[-1], float(p[2])))
    return {cell for cell, items in occupancy.items() if len(items) == 1 and items[0][0] in FLAT_TILES and items[0][1] == 0.0}


def pick_slots(cells, count, center=CENTER, spacing=2):
    """spacing 格子（x, z がどちらも spacing の倍数）の空きマスを、center に近い順に count 個。足りなければ ValueError。"""
    lattice = sorted((c for c in cells if c[0] % spacing == 0 and c[1] % spacing == 0),
                     key=lambda c: ((c[0] - center[0]) ** 2 + (c[1] - center[1]) ** 2, c))
    if len(lattice) < count:
        raise ValueError(f"空きマスが足りない: {len(lattice)} < {count}")
    return lattice[:count]


def unit_scene_lines(base_lines, units=UNITS, chests=CHESTS, center=CENTER):
    """基底シーンの本文（ヒーローの ibuki は外す）に、ユニットと宝箱を足した行を返す。ユニットの向き・アニメ位相は決定的に散らす。"""
    rows = [p for p in parse_scene(base_lines) if "ibuki" not in p[0]]
    slots = pick_slots(free_flat_cells(rows), len(units) + len(chests), center)
    # 宝箱は中心から遠い側へ寄せる（ユニットが中心の周りに固まるように）
    unit_slots, chest_slots = slots[:len(units)], slots[len(units):]
    out = [" ".join(p) for p in rows]
    for i, ((path, _cls), (x, z)) in enumerate(zip(units, unit_slots)):
        rot = (i * 67) % 360
        out.append(f"{path} {x:.3f} 0.000 {z:.3f} {rot:.1f} 1.000 1 0 {(i * 0.137) % 1.0:.3f}")
    for i, (path, (x, z)) in enumerate(zip(chests, chest_slots)):
        out.append(f"{path} {x:.3f} 0.000 {z:.3f} {(i * 90) % 360} 1 1")
    return out


def scene_text_from(head, lines):
    return "\n".join([*head, *lines]) + "\n"


def scene_text(base_lines):
    head = ["# E5b-S ゲートシーン: 60x60 実マップ + 味方・敵 12 体 + 宝箱 3 個（outline=1）",
            "# Format: glb_path  x  y  z  rotY_deg  scale  outline  clip  anim_frac"]
    return scene_text_from(head, unit_scene_lines(base_lines))


def write_unit_scene(scene_dir, name=UNITS_SCENE_NAME, units=UNITS, chests=CHESTS):
    base = (scene_dir / f"{BASE_SCENE_NAME}.scene").read_text(encoding="utf-8").splitlines()
    path = scene_dir / f"{name}.scene"
    head = ["# E5b-S ユニット費用の測定用シーン: 60x60 実マップ + ユニット %d 体 + 宝箱 %d 個（outline=1）" % (len(units), len(chests)),
            "# Format: glb_path  x  y  z  rotY_deg  scale  outline  clip  anim_frac"]
    path.write_text(scene_text_from(head, unit_scene_lines(base, units, chests)), encoding="utf-8")
    return path


def class_units(cls, count=12):
    """級（hero / mass）のユニットを count 体。UNITS の同じ級の資産を順に繰り返す。"""
    pool = [u for u in UNITS if u[1] == cls]
    return tuple(pool[i % len(pool)] for i in range(count))


# 費用測定用のシーン（名前 → (ユニット, 宝箱)）。ユニット 1 体あたりの費用は、ユニット数で割って出す。
COST_SCENES = {
    "units_hero12_e5bs": (class_units("hero"), ()),
    "units_mass12_e5bs": (class_units("mass"), ()),
    "units_chest12_e5bs": ((), tuple(CHESTS[i % len(CHESTS)] for i in range(12))),
}
