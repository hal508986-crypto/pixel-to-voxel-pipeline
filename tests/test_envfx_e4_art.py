"""E4 の美術検品と同じ実機撮影から水面の画素を調べる。"""

import numpy as np
from PIL import Image
import pytest

from test_envfx_e4 import VIEWERS, run_viewer, water_assets
from run_envfx_e4_bench import _placement, build_scenes

LUMA = np.array((0.2126, 0.7152, 0.0722))


def read_rgb(path):
    with Image.open(path) as image:
        return np.asarray(image.convert("RGB"))


def still(tmp_path, scene, name, *flags, enabled=True, cave=False, time=0.75):
    path = tmp_path / f"{name}.png"
    run_viewer(VIEWERS["igpu"], scene, enabled, *flags, "--out", path, time=time, cave=cave)
    return read_rgb(path)


def hue(rgb):
    pixels = Image.fromarray(rgb.reshape(-1, 1, 3)).convert("HSV")
    return np.median(np.asarray(pixels)[:, 0, 0]) * 360 / 255


@pytest.mark.parametrize("family", ["river", "lake"])
def test_water_palette(tmp_path, water_assets, family):
    from build_envfx_water_fixtures import asset_path

    if family == "river":
        scene = build_scenes(tmp_path)["water_connections"]
        camera = ("--ortho", 4, "--cam-target", "-6,0,4")
        area = np.s_[250:520, 400:900]
        colors = [(25, 73, 122), (39, 116, 168), (76, 167, 212), (200, 241, 248)]
    else:
        scene = tmp_path / "lake.scene"
        lake = asset_path(water_assets[0], "lake_water_deep").as_posix()
        scene.write_text(f"{lake} 0 0 0 0 1 0\n", encoding="utf-8")
        camera = ("--ortho", 2, "--cam-target", "0,-0.166667,0")
        area = np.s_[:, :]
        colors = [(33, 108, 146), (45, 137, 168), (60, 161, 178), (161, 226, 232)]
    off = still(tmp_path, scene, "off", *camera, enabled=False)[area]
    on = still(tmp_path, scene, "on", *camera)[area]
    mask = np.any(np.all(off[:, :, None] == colors, axis=3), axis=2)
    assert mask.sum() > 5_000
    before, after = off[mask], on[mask]
    a, b = before @ LUMA, after @ LUMA
    palette_size = len(np.unique(after, axis=0))
    stats = (palette_size, a.std(), b.std(), np.percentile(a, 99), np.percentile(b, 99),
             hue(before), hue(after))
    print(f"{family}: {stats}")
    assert palette_size <= 6
    assert b.std() >= 0.85 * a.std()
    assert np.percentile(b, 99) == pytest.approx(np.percentile(a, 99), rel=0.10)
    assert abs(hue(before) - hue(after)) <= 4


def test_waterfall_white_and_motion(tmp_path):
    scene = build_scenes(tmp_path)["waterfall_close"]
    camera = ("--ortho", 3, "--cam-target", "-6,0,12")
    frame = still(tmp_path, scene, "curtain", *camera) @ LUMA
    curtain = frame[250:380, 580:700]
    white, contrast = (curtain > 215).mean(), curtain.std()
    directory = tmp_path / "falls"
    directory.mkdir()
    run_viewer(VIEWERS["igpu"], scene, True, *camera, "--capture-seq", 12, "--capture-fps", 8,
               "--capture-start", 0, "--out-dir", directory, time=-1)
    frames = [read_rgb(p)[275:335, 600:690] @ LUMA for p in sorted(directory.glob("frame_*.png"))]
    assert len(frames) == 12
    y, x = np.indices(frames[0].shape)
    # 斜めに写る水面の上端や、手前の滝壺を比較から外す。
    body = (x >= 2) & (x < 88) & (y >= 13 + x * 0.34) & (y < 51) & (y < 47 + x * 0.34)
    motion = []
    for a, b in zip(frames, frames[1:]):
        # カーテン内に収まる画素対だけの正規化相互相関を、上下両方向で測る。
        candidates = []
        for dy in range(-13, 14):
            for dx in range(-2, 3):
                shift = (-dy, -dx)
                overlap = body & np.roll(body, shift, axis=(0, 1))
                score = np.corrcoef(a[overlap], np.roll(b, shift, axis=(0, 1))[overlap])[0, 1]
                candidates.append((score, dy, dx))
        motion.append(max(candidates))
    print(f"waterfall: white={white:.4f} std={contrast:.2f} motion={motion}")
    assert white >= 0.45
    assert contrast >= 45
    assert all(score >= 0.7 and dy > 0 for score, dy, _ in motion)


@pytest.mark.parametrize("shape", ["river_straight", "river_corner", "river_t_junction", "river_cross"])
def test_bank_foam(tmp_path, water_assets, shape):
    from build_envfx_water_fixtures import asset_path, water_columns

    asset = asset_path(water_assets[0], shape).as_posix()
    scene = tmp_path / "banks.scene"
    scene.write_text(f"{asset} 0 0 0 0 1 0\n", encoding="utf-8")
    image = still(tmp_path, scene, "banks", "--ortho", 2.5, "--cam-pitch", 89.9,
                  "--cam-yaw", 0, "--cam-target", "0,-0.125,0")
    columns = water_columns(shape)
    # セルの中心で、陸セルと辺を共有する水面だけを測る。タイルの開口は除く。
    samples = []
    for x, z in np.argwhere(columns):
        if any(0 <= i < 24 and 0 <= j < 24 and not columns[i, j]
               for i, j in ((x-1, z), (x+1, z), (x, z-1), (x, z+1))):
            px = int(640 + ((x + 0.5)/24 - 0.5) * 288)
            py = int(360 + ((z + 0.5)/24 - 0.5) * 288)
            samples.append(image[py, px] @ LUMA > 215)
    assert samples
    print(f"{shape}: bank foam={np.mean(samples):.3f}")
    assert np.mean(samples) >= 0.70


def test_water_matches_cave_lighting(tmp_path):
    from capture_envfx_e4_review import outlined

    scene = outlined(build_scenes(tmp_path)["water_connections"], "water_art_cave")
    camera = ("--ortho", 24, "--scene-outline", "--outline-mode", "legacy")
    day = still(tmp_path, scene, "day", *camera, enabled=False).astype(np.int16)
    off = still(tmp_path, scene, "off", *camera, enabled=False, cave=True)
    on = still(tmp_path, scene, "on", *camera, cave=True)
    r, g, b = day.transpose(2, 0, 1)
    water = (b > r + 25) & (b > g)
    grass = (g > r + 18) & (g > b + 18)
    assert water.sum() > 1_000 and grass.sum() > 1_000
    ratios = [((img[water] @ LUMA).mean() / (img[grass] @ LUMA).mean()) for img in (off, on)]
    # 左下の滝の飛沫と、従来経路に委ねる垂直面を水平な水面の集計から外す。
    surface = water & np.any(on != off, axis=2)
    surface[405:, :350] = False
    assert surface.sum() > 1_000
    clipping = np.count_nonzero(np.max(on[surface], axis=1) >= 250)
    print(f"cave: water/grass {ratios}, clipping={clipping}")
    assert abs(ratios[1] - ratios[0]) <= 0.08
    assert clipping == 0


CAVE_NEAR = {
    "lake": ("water_connections", ("--ortho", 3, "--cam-target", "0.5,-0.16,12.75")),
    "cross": ("water_connections", ("--ortho", 4, "--cam-target", "-6,0,4")),
    "waterfall": ("waterfall_close", ("--ortho", 3, "--cam-target", "-6,0,12")),
}


def mean_lab(rgb):
    return srgb_to_lab(rgb.mean(axis=0))


@pytest.mark.parametrize("view", sorted(CAVE_NEAR))
def test_cave_near_water_keeps_off_glow(tmp_path, view):
    """洞窟 mood の近景でも、水面の明るさと色が OFF の発光（C3）から離れない。"""
    scene, camera = CAVE_NEAR[view]
    scene = build_scenes(tmp_path)[scene]
    day = still(tmp_path, scene, "day", *camera, enabled=False).astype(np.int16)
    off = still(tmp_path, scene, "off", *camera, enabled=False, cave=True)
    on = still(tmp_path, scene, "on", *camera, cave=True)
    r, g, b = day.transpose(2, 0, 1)
    # 検品（review3）と同じ水面マスク: OFF（洞窟）の画素で b > r+40 かつ b >= g-5。
    r0, g0, b0 = off.astype(np.int16).transpose(2, 0, 1)
    water = (b0 > r0 + 40) & (b0 >= g0 - 5)
    assert water.sum() > 3_000
    luma = [(img[water] @ LUMA).mean() for img in (off, on)]
    delta_e = np.linalg.norm(mean_lab(off[water].astype(float)) - mean_lab(on[water].astype(float)))
    print(f"cave near {view}: luma ratio={luma[1] / luma[0]:.3f} dE76={delta_e:.2f}")
    grass = (g > r + 15) & (g > b + 10)
    ratios = [((img[water] @ LUMA).mean() / (img[grass] @ LUMA).mean()) for img in (off, on)]
    assert abs(ratios[1] - ratios[0]) <= 0.08
    assert luma[1] / luma[0] == pytest.approx(1.0, abs=0.10)
    assert delta_e <= 6.0


def test_cave_waterfall_stays_white(tmp_path):
    scene, camera = CAVE_NEAR["waterfall"]
    scene = build_scenes(tmp_path)[scene]
    off = still(tmp_path, scene, "off", *camera, enabled=False, cave=True)
    on = still(tmp_path, scene, "on", *camera, cave=True)
    white = [((img @ LUMA)[250:380, 580:700] > 215).mean() for img in (off, on)]
    print(f"cave waterfall white: off={white[0]:.3f} on={white[1]:.3f}")
    assert white[1] >= 0.45


def test_water_medium_and_high_have_identical_surface_pixels(tmp_path):
    scene = tmp_path / "lake.scene"
    scene.write_text(_placement("lake_water_deep", 0, 0), encoding="utf-8")
    options = ("--ortho", 2, "--cam-target", "0,-0.166667,0", "--envfx-quality")
    medium = still(tmp_path, scene, "medium", *options, "medium")
    high = still(tmp_path, scene, "high", *options, "high")
    assert np.array_equal(medium, high)


def srgb_to_lab(rgb):
    rgb = rgb / 255
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    xyz = np.array([[0.4124564, 0.3575761, 0.1804375],
                    [0.2126729, 0.7151522, 0.0721750],
                    [0.0193339, 0.1191920, 0.9503041]]) @ linear
    x, y, z = np.cbrt(xyz / (0.95047, 1, 1.08883))
    return np.array([116*y - 16, 500*(x-y), 200*(y-z)])


def test_river_color_matches_the_adjacent_lily_pond(tmp_path):
    from run_envfx_e4_bench import build_field_scene

    scene = build_field_scene(tmp_path)
    camera = ("--ortho", 2.4, "--cam-pitch", 89.9, "--cam-yaw", 0, "--cam-target", "19.5,-0.125,17")
    off = still(tmp_path, scene, "pond_off", *camera, enabled=False)
    on = still(tmp_path, scene, "pond_on", *camera)
    colors = [(25, 73, 122), (39, 116, 168), (76, 167, 212), (200, 241, 248)]
    water = np.any(np.all(off[:, :, None] == colors, axis=3), axis=2)
    river = np.s_[215:505, 345:635]  # (19,17)
    pond = np.s_[215:505, 645:935]   # (20,17)
    assert min(water[river].sum(), water[pond].sum()) > 10_000
    river_mean = on[river][water[river]].mean(axis=0)
    pond_mean = on[pond][water[pond]].mean(axis=0)
    delta = np.linalg.norm(srgb_to_lab(river_mean) - srgb_to_lab(pond_mean))
    print(f"pond: river RGB={river_mean}, pond RGB={pond_mean}, ΔE={delta:.3f}")
    assert delta <= 8


# ---- 第2回検品の条件（C1 / S-A / S-B）-------------------------------------------------

def water_mask(rgb):
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    return (b > r + 40) & (b >= g - 5)


def grass_mask(rgb):
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    return (g > r + 15) & (g > b + 10)


def water_grass(rgb):
    water, grass = water_mask(rgb), grass_mask(rgb)
    return rgb[water].mean(axis=0), (rgb[water] @ LUMA).mean() / (rgb[grass] @ LUMA).mean()


def midrange_pair(tmp_path, name, ortho):
    from capture_envfx_e4_review import outlined

    if name == "field":
        scene = build_field_scene_cached(tmp_path)
        camera = ("--ortho", ortho, "--cam-target", "14.5,0,14.5")
        flags = ()
    else:
        scene = outlined(build_scenes(tmp_path)["water_connections"], "water_art_midrange")
        camera = ("--ortho", ortho)
        flags = ("--scene-outline", "--outline-mode", "legacy",)
    off = still(tmp_path, scene, f"{name}{ortho}_off", *camera, *flags, enabled=False)
    on = still(tmp_path, scene, f"{name}{ortho}_on", *camera, *flags)
    return off, on


def build_field_scene_cached(tmp_path):
    from run_envfx_e4_bench import build_field_scene

    return build_field_scene(tmp_path)


@pytest.mark.parametrize("name,ortho", [("field", 25), ("field", 18), ("connections", 24), ("connections", 18)])
def test_midrange_water_keeps_the_off_mean_color(tmp_path, name, ortho):
    off, on = midrange_pair(tmp_path, name, ortho)
    (off_rgb, off_ratio), (on_rgb, on_ratio) = water_grass(off), water_grass(on)
    delta = np.linalg.norm(srgb_to_lab(off_rgb) - srgb_to_lab(on_rgb))
    relative = on_rgb / off_rgb - 1
    print(f"{name}@{ortho}: OFF {off_rgb.round(1)} ratio {off_ratio:.3f} / ON {on_rgb.round(1)} "
          f"ratio {on_ratio:.3f} / dE76 {delta:.2f} / rel {relative.round(3)}")
    assert delta <= 6
    assert abs(on_ratio - off_ratio) <= 0.05


@pytest.mark.parametrize("ortho,footprint", [(36, 1.2), (48, 1.6)])
def test_bank_foam_survives_midrange(tmp_path, water_assets, ortho, footprint):
    """真上から見た直線の川で、岸の 1 vox 泡線が footprint 1.2 / 1.6 でも残ることを測る。

    泡線は 1 vox 幅なので、画素の中心がその列に入る岸だけが泡色になる（確率は 1/footprint）。
    画素中心が泡線に入る岸のうち、泡色になっている割合と、岸全体で泡が見える割合を数える。
    """
    centers = [i * 1.37 - 5 for i in range(8)]
    scene = tmp_path / "banks.scene"
    scene.write_text("".join(_placement("river_straight", x, z) for x in centers for z in (-1, 0, 1)),
                     encoding="utf-8")
    image = still(tmp_path, scene, "banks", "--ortho", ortho, "--cam-pitch", 89.9, "--cam-yaw", 0,
                  "--cam-target", "0,-0.125,0")
    assert footprint == pytest.approx(ortho * 24 / 720)  # 真上では 1 画素 = ortho/720 m
    meters_per_pixel = ortho / 720
    luma = image @ LUMA
    rows = slice(335, 385)  # z = -1…1 の 3 タイル（±30 px）の内側
    seen = hit = visible = 0
    for center in centers:
        for side in (-1, 1):
            # 泡線は岸の内側 1 vox（水面の端 0.25 m から 1/24 m）。
            lo, hi = sorted((center + side * 0.25, center + side * (0.25 - 1 / 24)))
            columns = [c for c in range(1280) if lo <= (c + 0.5 - 640) * meters_per_pixel < hi]
            seen += 1
            if not columns:
                continue
            foam = (luma[rows][:, columns] > 190).mean()
            hit += foam >= 0.85  # 残りはタイルの継ぎ目の行
            visible += foam > 0.5
    print(f"ortho {ortho}: banks {seen}, strip hit by a pixel centre {hit}/{seen}, "
          f"visible {visible}/{seen}")
    assert visible / seen >= 0.5


def test_river_texture_does_not_repeat_within_four_metres(tmp_path, water_assets):
    scene = tmp_path / "long.scene"
    scene.write_text("".join(_placement("river_straight", x, 0, turns=1) for x in range(-6, 6)), encoding="utf-8")
    image = still(tmp_path, scene, "long", "--ortho", 3, "--cam-pitch", 89.9, "--cam-yaw", 0,
                  "--cam-target", "0,-0.125,0")
    band = image[345:375].astype(np.int16)  # 川幅 60 px の中央。岸フォームを避ける。
    best = (0.0, 0)
    for shift in range(60, 481, 2):  # 0.5〜4.0 m（120 px/m）
        match = np.all(band[:, :-shift] == band[:, shift:], axis=2).mean()
        best = max(best, (match, shift))
    print(f"max pixel match for 0.5-4 m shifts: {best[0]:.3f} at {best[1]} px")
    assert best[0] <= 0.8


def river_cross_stats(tmp_path):
    scene = build_scenes(tmp_path)["water_connections"]
    camera = ("--ortho", 4, "--cam-target", "-6,0,4")
    area = np.s_[250:520, 400:900]
    colors = [(25, 73, 122), (39, 116, 168), (76, 167, 212), (200, 241, 248)]
    off = still(tmp_path, scene, "off", *camera, enabled=False)[area]
    on = still(tmp_path, scene, "on", *camera)[area]
    mask = np.any(np.all(off[:, :, None] == colors, axis=3), axis=2)
    return off, on, mask


def horizontal_change_rate(image, mask):
    both = mask[:, 1:] & mask[:, :-1]
    return np.any(image[:, 1:] != image[:, :-1], axis=2)[both].mean()


def test_river_detail_density_and_palette_areas(tmp_path, water_assets):
    off, on, mask = river_cross_stats(tmp_path)
    rate_off, rate_on = horizontal_change_rate(off, mask), horizontal_change_rate(on, mask)
    ramp = np.array([(25, 73, 122), (39, 116, 168), (76, 167, 212), (200, 241, 248)])
    nearest = ((on[mask][:, None, :].astype(int) - ramp[None]) ** 2).sum(axis=2).argmin(axis=1)
    share = np.bincount(nearest, minlength=4) / nearest.size
    luma_off, luma_on = (off[mask] @ LUMA).mean(), (on[mask] @ LUMA).mean()
    print(f"change rate OFF {rate_off:.3f} ON {rate_on:.3f}; areas {share.round(3)}; "
          f"mean luma OFF {luma_off:.1f} ON {luma_on:.1f}")
    assert rate_on >= 0.6 * rate_off
    assert 0.20 <= share[0] <= 0.30
    assert share[3] <= 0.10
    assert abs(luma_on - luma_off) <= 8



def test_far_mean_colors_are_the_off_palette_area_means():
    """遠景・中距離の平均色は、OFF の GLB に焼かれた色と面積比（第2回検品の実測）の加重平均から導く。"""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "viewer/shaders/voxel_lit.fs").read_text(encoding="utf-8")

    def vec3(name):
        match = re.search(rf"{name}\s*=\s*vec3\(([^)]*)\)", source)
        return np.array([float(v) for v in match.group(1).split(",")])

    # 川: 暗/中/明/泡 = 32.9/48.5/15.2/3.4 %（riverRamp は照明前の 4 色）
    ramp = [vec3_item for vec3_item in re.findall(r"vec3\((\d+), (\d+), (\d+)\)", source.split("riverRamp[4]")[1].split(");")[0])]
    river = np.array(ramp, dtype=float)
    river_mean = np.array((0.329, 0.485, 0.152, 0.034)) @ river
    # 湖: #216c92 29.5 / #2d89a8 32.8 / #3ca1b2 21.4 / #5bbabc 8.6 / #a1e2e8 7.0 %（照明後の色。誤差は 1 以内）
    lake = np.array([(33, 108, 146), (45, 137, 168), (60, 161, 178), (91, 186, 188), (161, 226, 232)], dtype=float)
    # 面積比の合計は 99.3%（残りは輪郭のにじみ）なので正規化し、照明の係数（約 1.012）で割って照明前へ戻す。
    lake_mean = np.array((0.295, 0.328, 0.214, 0.086, 0.070)) @ lake / 0.993 / 1.012
    print(f"river mean {river_mean.round(1)}, lake mean {lake_mean.round(1)}")
    assert np.abs(vec3("riverMean") - river_mean).max() <= 1.0
    assert np.abs(vec3("lakeMean") - lake_mean).max() <= 1.5
