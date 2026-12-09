"""E5b-0 の計測用シーン（60×60 実マップ・E1〜E5a の複合シーン）を既存シーンから組み立てる。

- 60×60: 30×30 実マップ（field_30x30_envfx_e5a）を 2×2 に並べる。密度が厳密に同じで、方法を説明しやすい。
  操作キャラ（ibuki）は最初の区画だけに残す。
- 複合: 30×30 実マップ（樹木・河川の水・麦・城下の小物）の東側に、マグマ・鉱石・宝箱のパッチを足す。
  既存の E1〜E3 の固定シーン（magma_100 / ore_cobalt_100 / chest_100）の配置をそのまま使う。
"""

from envfx_schema import ROOT

SCENES = ROOT / "outputs/envfx/scenes"
FIELD_30 = SCENES / "field_30x30_envfx_e5a.scene"
FIELD_60 = SCENES / "field_60x60_envfx_e5b0.scene"
COMBO = SCENES / "combo_envfx_e5b0.scene"
FLOOR_TILE = "outputs/srpg_terrain/glb/tile_grass_plain.glb"
# 複合シーンのパッチの原点（固定シーンの中心を、30×30 の東側 x=30〜42 に移す）。
COMBO_OFFSETS = dict(magma=(35.0, 5.0), ore=(36.0, 16.0), chest=(36.0, 28.7))
HERO_MARKER = "ibuki"


def _is_body(line):
    return bool(line.strip()) and not line.startswith("#")


def shift_lines(lines, dx, dz):
    """配置行の x / z だけを移動する。ほかの列（回転・スケール・envfx= など）は保持する。"""
    shifted = []
    for line in lines:
        if not _is_body(line):
            shifted.append(line)
            continue
        parts = line.split()
        parts[1] = f"{float(parts[1]) + dx:.3f}"
        parts[2] = f"{float(parts[2]):.3f}"
        parts[3] = f"{float(parts[3]) + dz:.3f}"
        shifted.append(" ".join(parts) + "\n")
    return shifted


def tile_field(lines, copies=2, pitch=30):
    """lines を copies×copies に並べる。操作キャラは最初の区画だけ。"""
    header = [line for line in lines if line.startswith("#")]
    body = [line for line in lines if _is_body(line)]
    out = list(header)
    for i in range(copies):
        for j in range(copies):
            part = [line for line in body if not (HERO_MARKER in line and (i, j) != (0, 0))]
            out += shift_lines(part, dx=i * pitch, dz=j * pitch)
    return out


def crop_lines(lines, box):
    """x / z が box（x0, x1, z0, z1）の中にある配置行だけを返す。"""
    x0, x1, z0, z1 = box
    kept = []
    for line in lines:
        if _is_body(line):
            parts = line.split()
            if x0 <= float(parts[1]) <= x1 and z0 <= float(parts[3]) <= z1:
                kept.append(line)
    return kept


def combo_close_scene(base_lines, patches):
    """実マップの川・木の窓に、マグマ・鉱石・宝箱の一部を隣接させた近接用シーン（床タイルを敷く）。"""
    out = crop_lines(base_lines, CLOSE_WINDOW)
    shifted = {name: shift_lines(crop_lines(patches[name], box), dx, dz) for name, (box, dx, dz) in CLOSE_PATCHES.items()}
    # マグマ（地面そのもの）の位置には床を敷かない。重ねると床がマグマを隠す。
    occupied = {(round(float(l.split()[1])), round(float(l.split()[3]))) for l in shifted["magma"] if _is_body(l)}
    x0, x1, z0, z1 = CLOSE_FLOOR
    for z in range(z0, z1 + 1):
        for x in range(x0, x1 + 1):
            if (x, z) not in occupied:
                out.append(f"{FLOOR_TILE} {x:.3f} 0.000 {z:.3f} 0.0 1.000 0 0 0.000" + chr(10))
    for lines in shifted.values():
        out += lines
    return out


def combo_scene(base_lines, patches):
    """base_lines の東側に、patches（magma / ore / chest）を配置し、足元に床タイルを敷く。"""
    out = list(base_lines)
    for z in range(10, 36):
        for x in range(30, 42):
            out.append(f"{FLOOR_TILE} {x:.3f} 0.000 {z:.3f} 0.0 1.000 0 0 0.000\n")
    for name, (dx, dz) in COMBO_OFFSETS.items():
        out += shift_lines(patches[name], dx, dz)
    return out


COMBO_CLOSE = SCENES / "combo_close_envfx_e5b0.scene"
# 近接用（ortho 7 に 5 種が入る）: 実マップの川・木の窓と、マグマ・鉱石・宝箱の一部を、小さな範囲に寄せる。
CLOSE_WINDOW = (20.0, 30.5, 11.0, 22.0)
CLOSE_PATCHES = dict(  # name: (切り出す範囲, 移動量 dx, dz)
    magma=((-5.5, -1.5, -5.5, -1.5), 35.0, 16.0),
    ore=((-6.2, -2.0, -6.2, -2.0), 40.0, 16.0),
    chest=((-6.4, -2.0, -6.4, -2.0), 36.3, 22.0))
CLOSE_FLOOR = (31, 38, 10, 21)
CLOSE_VIEW = (32.0, 0.7, 14.5)

# 負荷の重みの目安（三角形数ベース）。木は E5a の実測（foliage_900: 約 1,900 tri/本）、タイルは 12 tri 前後。
LOAD_WEIGHTS = (("tree", 1900.0), ("wheat", 2080.0), ("magma", 400.0), ("water", 200.0), ("ore", 300.0), ("chest", 600.0))
DEFAULT_WEIGHT = 12.0


def instance_weight(path):
    name = path.rsplit("/", 1)[-1]
    return next((weight for key, weight in LOAD_WEIGHTS if key in name), DEFAULT_WEIGHT)


def densest_window(lines, ortho, bounds, step=1.0):
    """半径 0.9×ortho 以内の負荷（重み和）が最大になる注視点を 1 m 刻みで探す。

    ortho 7 / 16 の画角は注視点で負荷が大きく変わる。最も重い画面を「悪い側の代表」として選ぶ。
    """
    items = []
    for line in lines:
        if _is_body(line):
            parts = line.split()
            items.append((float(parts[1]), float(parts[3]), instance_weight(parts[0])))
    x0, x1, z0, z1 = bounds
    radius2 = (0.9 * ortho) ** 2
    best = (-1.0, 0.0, x0, z0)
    x = x0
    while x <= x1:
        z = z0
        while z <= z1:
            inside = [(ix, iz, w) for ix, iz, w in items if (ix - x) ** 2 + (iz - z) ** 2 <= radius2]
            load = sum(w for _, _, w in inside)
            if inside and load >= best[0]:
                cx = sum(ix * w for ix, _, w in inside) / load
                cz = sum(iz * w for _, iz, w in inside) / load
                # 同じ負荷なら、含まれる負荷の重心に近い（画面中央に重い物が来る）注視点を選ぶ。
                score = -((cx - x) ** 2 + (cz - z) ** 2)
                if load > best[0] or score > best[1]:
                    best = (load, score, x, z)
            z += step
        x += step
    return best[2], best[3]


def build_scenes():
    field = FIELD_30.read_text(encoding="utf-8").splitlines(keepends=True)
    FIELD_60.write_text("".join(tile_field(field, copies=2, pitch=30)), encoding="utf-8")
    patches = {name: (SCENES / f"{src}.scene").read_text(encoding="utf-8").splitlines(keepends=True)
               for name, src in (("magma", "magma_100"), ("ore", "ore_cobalt_100"), ("chest", "chest_100"))}
    COMBO.write_text("".join(combo_scene(field, patches)), encoding="utf-8")
    COMBO_CLOSE.write_text("".join(combo_close_scene(field, patches)), encoding="utf-8")
    return FIELD_60, COMBO, COMBO_CLOSE


if __name__ == "__main__":
    for path in build_scenes():
        print(path)
