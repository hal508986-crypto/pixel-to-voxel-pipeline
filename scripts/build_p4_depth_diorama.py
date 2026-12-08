"""P4 の遮蔽ジオラマを既存の検証済み GLB と P3 アトラスから撮影する。"""

import argparse
import json
import math
from pathlib import Path
import subprocess

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
PPM = 41.625
TARGET = [0, 0.95, 0]
TERRAIN = "outputs/srpg_terrain"
CASTLE = "outputs/srpg_demon_castle_v2"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def model(pack, name, pos, identifier, scale=1, yaw=0):
    return dict(model=f"{pack}/glb/{name}.glb", pos=pos, scale=scale, rot_y=yaw, id=identifier)


def actor(name, pos, identifier, yaw=0, clip="Idle", event=None, ground=None):
    x, y, z = pos
    # 足元のアトラス画素中心を比較用フレームバッファの画素中心にも合わせる。
    height = math.cos(math.pi / 6) * (y - TARGET[1])
    snapped_z = 2 * (height - round((height - z / 2) * PPM) / PPM)
    manifest = f"outputs/sprites_relight/{name}/manifest.json"
    clips = read(ROOT / manifest)["clips"]
    sampled_clip = next(item for item in clips if item["name"] == clip)
    time = next(item["frame_time_sec"] for item in sampled_clip["events"] if item["name"] == event) if event else 0
    return dict(manifest=manifest, pos=[round(x * PPM) / PPM, y, snapped_z], id=identifier,
                yaw=yaw, clip=clip, time_sec=time, ground_y=y if ground is None else ground,
                contact_radius=0.50 if name == "slime" else 0.40)


def write_specs(folder):
    cells = [(x, z) for x in range(-4, 5) for z in range(-7, 5)]
    floor = [model(TERRAIN, "tile_stone_plaza" if x == 0 or z == 2 else "tile_grass_plain", [x, 0, z], 100 + i)
             for i, (x, z) in enumerate(cells)]
    tree = model(TERRAIN, "prop_tree_oak", [-1.25, 0, 0.20], 20)
    wall = model(CASTLE, "wall_plain", [1.2, 0, 0.05], 21, scale=0.92)
    shared = dict(asset_root=ROOT.as_posix(), width=321, height=201, target=TARGET,
                  pixels_per_meter=PPM, camera_yaw=0, camera_elevation=30,
                  sun=[-0.62, 0.72, 0.31], rings=[], points=[])

    paths = []

    def scene(name, props, actors, *, replace_floor=(), **changes):
        placed_floor = [tile for tile in floor if tuple(tile["pos"]) not in replace_floor]
        data = {**shared, "instances": placed_floor + props, "actors": actors, **changes}
        path = folder / f"{name}.json"
        write(path, data)
        paths.append(path)

    scene("front", [tree, wall], [actor("swordswoman", [-1.25, 0, 0.82], 1, yaw=45),
                                 actor("spearman", [1.25, 0, 0.66], 2, yaw=-45)])
    scene("behind", [tree, wall], [actor("swordswoman", [-1.26, 0, -0.42], 1, yaw=45),
                                  actor("spearman", [1.51, 0, -0.51], 2, yaw=-45)])
    pillar = model(CASTLE, "pillar", [0, 0, 0.33], 22, scale=0.67)
    scene("partial", [pillar], [actor("spearman", [-0.02, 0, -0.02], 2, yaw=90,
                                             clip="SpearThrust", event="impact")])

    stairs = model(CASTLE, "carpet_stairs", [-0.61, 0, 0.30], 23, yaw=0)
    landing = model(TERRAIN, "tile_stone_plaza", [-0.61, 0.50, -0.70], 24)
    bridge = model(TERRAIN, "bridge_wood_single", [0.90, 0, 0], 25)
    stream_cells = [(1, 0, z) for z in range(-3, 1)]
    stream = [model(TERRAIN, "river_straight", cell, 27 + i) for i, cell in enumerate(stream_cells)]
    scene("elevation", [stairs, landing, bridge, *stream],
          [actor("swordswoman", [-0.61, 0.5, -0.57], 1, yaw=0),
           actor("spearman", [0.91, 0, 0.78], 2, yaw=-45)], replace_floor=stream_cells)
    scene("airborne", [model(TERRAIN, "prop_tree_autumn", [-1.14, 0, 0.43], 26)],
          [actor("slime", [0.22, 0, 0.10], 3, clip="Hop", event="jump_apex")],
          points=[dict(pos=[1.38, 1.0, 0.25], color=[0.22, 0.72, 1], radius=2.2, power=0.66)])
    scene("overlap", [],
          [actor("swordswoman", [0.16, 0, 0.16], 1, clip="IaiSlash", event="impact"),
           actor("spearman", [-0.16, 0, 0.32], 2, yaw=90, clip="SpearThrust", event="impact"),
           actor("slime", [0, 0, 0.27], 3, clip="Hop", event="jump_apex")])
    scene("vfx", [model(TERRAIN, "prop_tree_oak", [0.50, 0, 0.23], 20)],
          [actor("swordswoman", [-0.29, 0, 0.18], 1, yaw=-45)],
          rings=[dict(pos=[-0.18, 0.70, 0.18], radius=0.92, color=[0.21, 0.83, 1.0], alpha=0.92)],
          points=[dict(pos=[-0.1, 0.87, 1.04], color=[0.08, 0.60, 1], radius=2, power=0.8)])

    packs = {TERRAIN: "srpg_terrain_manifest.json", CASTLE: "layout.json"}
    for pack, filename in packs.items():
        catalog = {f"{pack}/{item['glb']}": item for item in read(ROOT / pack / filename)["assets"]}
        for path in paths:
            for instance in read(path).get("instances", []):
                if instance["model"].startswith(pack):
                    asset = catalog[instance["model"]]
                    if asset["khronos_errors"] != 0 or asset["khronos_warnings"] != 0:
                        raise ValueError(f"GLB validation failed: {instance['model']}")


def grid(rows, columns, destination):
    panel_width, panel_height = rows[0][1][0].size
    margin, header = 12, 27
    cell_width = panel_width + margin
    cell_height = panel_height + header
    result = Image.new("RGB", (len(columns) * cell_width + margin, len(rows) * cell_height + header + margin), (16, 19, 29))
    draw = ImageDraw.Draw(result)
    for col, title in enumerate(columns):
        draw.text((margin + col * cell_width, 9), title, fill=(158, 225, 240))
    for row, (label, images) in enumerate(rows):
        top = header + row * cell_height
        draw.text((margin, top), label, fill=(233, 235, 245))
        for col, image in enumerate(images):
            result.paste(image, (margin + col * cell_width, top + header - 4))
    result.save(destination)


def review(out, viewer):
    folder = out / "captures"
    folder.mkdir(parents=True, exist_ok=True)
    write_specs(folder)

    def render(scene, label, *flags):
        filename = folder / f"{scene}_{label}.png"
        subprocess.run([
            str(viewer), "--scene-spec", str(folder / f"{scene}.json"), "--out", str(filename), *flags,
        ], cwd=ROOT, check=True)
        with Image.open(filename) as image:
            return image.convert("RGB")

    cases = {
        "front": "01   In front of tree and wall", "behind": "02   Behind tree and wall",
        "partial": "03   Pillar covers torso / spear extends past edge",
        "elevation": "04   Raised landing and stairs / lower ground by bridge",
        "airborne": "05   Slime Hop apex", "overlap": "06   Intersecting actors",
        "vfx": "07   Exterior ink and transparent VFX",
    }
    rows = []
    true_images = {}
    for case, title in cases.items():
        flat = render(case, "flat", "--depth-mode", "flat")
        true = render(case, "true")
        ground = render(case, "3d", "--render-mode", "3d")
        true_images[case] = true
        rows.append((title, [flat, true, ground]))
    grid(rows, ["Flat Quad Depth", "True gl_FragDepth", "Direct 3D Ground Truth"], out / "p4_diorama_depth_ab.png")

    titles = ["No Character Shadow", "Contact Shadow", "Shadow-Only Proxy", "Contact + Proxy", "Direct 3D"]
    shadows = [render("airborne", mode, "--shadow-mode", mode) for mode in ("none", "contact", "proxy")]
    shadows += [true_images["airborne"], rows[4][1][2]]
    grid([("Slime at Hop apex / ground receiver", shadows)], titles, out / "p4_diorama_shadows_ab.png")
    grid([("Cyan ring crosses the swordswoman and oak", [true_images["vfx"], rows[-1][1][2]]),
          ("Same pose without VFX", [render("vfx", "no_vfx", "--no-vfx"),
                                    render("vfx", "3d_no_vfx", "--render-mode", "3d", "--no-vfx")])],
         ["True gl_FragDepth", "Direct 3D"], out / "p4_diorama_vfx_order.png")

    boxes = [("front", "behind", "Tree front / behind", (48, 37, 250, 158)),
             ("partial", "partial", "Spear / pillar", (65, 47, 267, 168)),
             ("elevation", "elevation", "Stairs and bridge", (64, 30, 266, 151)),
             ("airborne", "airborne", "Hop and both shadows", (72, 55, 274, 176)),
             ("overlap", "overlap", "True vs flat overlap", (58, 53, 260, 174)),
             ("vfx", "vfx", "Outline and VFX", (63, 41, 265, 162))]
    closeups = []
    for left, right, title, box in boxes:
        other = true_images[right] if left != right else next(row[1][0 if right == "overlap" else 2]
                                                               for row in rows if row[0] == cases[right])
        panels = [image.crop(box).resize((404, 242), Image.Resampling.NEAREST) for image in (true_images[left], other)]
        closeups.append((title, panels))
    grid(closeups, ["True Depth", "Comparison"], out / "p4_diorama_closeups_2x.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs/sprites/p4_review")
    parser.add_argument("--viewer", type=Path, default=ROOT / "viewer/build/hd2d_scene_viewer.exe")
    parser.add_argument("--specs-only", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.specs_only:
        write_specs(args.out)
    else:
        review(args.out.resolve(), args.viewer.resolve())


if __name__ == "__main__":
    main()
