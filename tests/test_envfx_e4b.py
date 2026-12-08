"""E4b の静的水色、実マップ流向、飛沫の回帰。"""

import json
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image
import pytest

from test_envfx_e4 import VIEWERS, capture_water, run_viewer, water_assets


@pytest.mark.parametrize("shape,minimum", [("river_waterfall", 4),
                                          ("lake_water_shore_straight", 4),
                                          ("lake_water_shore_inner", 4)])
def test_static_water_retains_palette(shape, minimum):
    from build_envfx_water_fixtures import mesh_water

    surfaces, atlas = mesh_water(shape)
    with Image.open(BytesIO(atlas)) as image:
        colors = set()
        for _, _, uv, indices in surfaces[1:]:
            for a, b, c in zip(indices[::3], indices[1::3], indices[2::3]):
                for u, v in (uv[a], uv[b], uv[c], (uv[a] + uv[b] + uv[c])/3):
                    x, y = int(u * image.width), int(v * image.height)
                    colors.add(image.getpixel((min(x, image.width-1), min(y, image.height-1))))
    assert len(colors) >= minimum


def test_real_map_preserves_placements_and_directs_flow(tmp_path):
    from run_envfx_e4_bench import build_field_scene, e1

    scene = build_field_scene(tmp_path)
    old = [row.split() for row in e1.FIELD.read_text(encoding="utf-8").splitlines()
           if row.strip() and not row.startswith("#")]
    new = [row.split() for row in scene.read_text(encoding="utf-8").splitlines()
           if row.strip() and not row.startswith("#")]
    assert len(old) == len(new)
    water = {}
    for before, after in zip(old, new):
        assert before[1:9] == after[1:9]
        if not Path(before[0]).stem.startswith("river_"):
            assert before == after
        else:
            assert Path(after[0]).stem == "envfx_" + Path(before[0]).stem
            water[tuple(int(float(after[i])) for i in (1, 3))] = after
    assert len(water) == 37
    assert water[0, 17][4] == "90.0" and water[0, 17][9:] == []  # 西端から東へ
    assert water[24, 17][-1].endswith("_merge_east")  # 北・西から東へ
    assert water[24, 10][2] == "0.500"
    assert water[24, 12][9:] == []  # 滝の南へ


@pytest.mark.parametrize("edge,neighbor", [
    ("north", (0, -1)),
    ("west", (-1, 0)),
    ("east", (1, 0)),
])
def test_t_merge_matches_straight_on_each_opening(tmp_path, water_assets, edge, neighbor):
    from build_envfx_water_fixtures import asset_path

    junction = asset_path(water_assets[0], "river_t_junction").as_posix()
    straight = asset_path(water_assets[0], "river_straight").as_posix()
    dx, dz = neighbor
    yaw = 90 if dx else 0
    aligned = f"{straight} {dx} 0 {dz} {yaw} 1 0 0 0"
    target = f"{dx/2},-0.125,{dz/2}"
    ref = capture_water(tmp_path, [f"{straight} 0 0 0 {yaw} 1 0 0 0", aligned],
                        f"straight_{edge}", target=target)
    actual = capture_water(tmp_path, [f"{junction} 0 0 0 0 1 0 0 0 envfx=envfx_river_t_junction_merge_east", aligned],
                           f"junction_{edge}", target=target)
    cy, cx = np.array(ref.shape[:2]) // 2
    area = np.s_[cy-3:cy+3, cx-71:cx+71] if dz else np.s_[cy-71:cy+71, cx-3:cx+3]
    assert np.array_equal(actual[area], ref[area])


def _bench(tmp_path, rows, *flags, enabled=True, quality="medium", ortho=4, target="0,0,0", time=0.51):
    scene = tmp_path / "sample.scene"
    scene.write_text("".join(f"{row}\n" for row in rows), encoding="utf-8")
    report = tmp_path / "bench.json"
    run_viewer(VIEWERS["igpu"], scene, enabled, "--ortho", ortho, "--cam-target", target,
               "--envfx-quality", quality, "--envfx-bench", "--bench-warmup", 0,
               "--bench-frames", 1, "--bench-json", report, *flags, time=time)
    return json.loads(report.read_text(encoding="utf-8"))


@pytest.mark.parametrize("quality,limit", [("low", 256), ("medium", 512), ("high", 1024)])
def test_chest_bursts_take_priority_over_spray(tmp_path, water_assets, quality, limit):
    from build_envfx_water_fixtures import asset_path

    waterfall = asset_path(water_assets[0], "river_waterfall").as_posix()
    # カメラに近い飛沫と、奥にある宝箱を同じフレームの共有上限で競わせる。
    spray = [f"{waterfall} {i/100} 0 0 0 1 0" for i in range(36)]
    chests = [f"outputs/srpg_chests/glb/chest_royal_gold.glb {i/100} 0 -1 0 1 0"
              for i in range(36)]
    commands = tmp_path / "open.json"
    commands.write_text('[{"t":0,"chest":"all","cmd":"open"}]', encoding="utf-8")
    assert _bench(tmp_path, spray, quality=quality)["active_spray_particles"] == limit
    chest_only = _bench(tmp_path, chests, "--chest-script", commands, quality=quality)
    assert chest_only["active_particles"] == limit
    mixed = _bench(tmp_path, spray + chests, "--chest-script", commands, quality=quality)
    assert mixed["active_particles"] == limit
    assert mixed["active_spray_particles"] == 0
    assert mixed["active_lights"] == chest_only["active_lights"]


@pytest.mark.parametrize("ortho,target", [(4, "30,0,30"), (85, "0,0,0")])
def test_spray_culls_offscreen_and_far_waterfalls(tmp_path, water_assets, ortho, target):
    from build_envfx_water_fixtures import asset_path

    waterfall = asset_path(water_assets[0], "river_waterfall").as_posix()
    result = _bench(tmp_path, [f"{waterfall} 0 0 0 0 1 0"], ortho=ortho, target=target)
    assert result["active_spray_particles"] == 0
    assert result["draw_calls"]["envfx_particles"] == 0


def test_waterfall_spray_absolute_time(tmp_path, water_assets):
    from build_envfx_water_fixtures import asset_path

    path = asset_path(water_assets[0], "river_waterfall")
    data = json.loads(path.with_suffix(".envfx.json").read_text(encoding="utf-8"))
    assert {e["anchor"] for e in data["events"] if e.get("loop")} == {"waterfall_base", "waterfall_lip"}
    scene = tmp_path / "falls.scene"
    scene.write_text(f"{path.as_posix()} 0 0 0 0 1 0\n", encoding="utf-8")
    shot = tmp_path / "direct.png"
    options = ("--ortho", 2.5, "--cam-target", "0,0,0")
    run_viewer(VIEWERS["igpu"], scene, True, *options, "--out", shot, time=1.25)
    for fps in (30, 60, 144):
        directory = tmp_path / str(fps)
        run_viewer(VIEWERS["igpu"], scene, True, *options, "--capture-seq", 4,
                   "--capture-fps", fps, "--capture-start", 1.25 - 3/fps, "--out-dir", directory)
        assert (directory / "frame_000003.png").read_bytes() == shot.read_bytes()
    still = tmp_path / path.name
    still.write_bytes(path.read_bytes())
    still.with_suffix(".envfx.json").write_text(json.dumps(dict(data, events=[])), encoding="utf-8")
    scene.write_text(f"{still.as_posix()} 0 0 0 0 1 0\n", encoding="utf-8")
    without_spray = tmp_path / "without_spray.png"
    run_viewer(VIEWERS["igpu"], scene, True, *options, "--out", without_spray, time=1.25)
    assert without_spray.read_bytes() != shot.read_bytes()
    for enabled in (True, False):
        result = _bench(tmp_path, [f"{path.as_posix()} 0 0 0 0 1 0"], enabled=enabled, time=1.25)
        assert (result["active_spray_particles"] > 0) == enabled
        assert result["active_lights"] == 0
