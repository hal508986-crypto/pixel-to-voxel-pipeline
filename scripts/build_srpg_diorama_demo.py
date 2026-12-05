"""SRPG Modular Terrain + Multi-Tile Mountain + Tactical Cover Diorama Demo Builder.

Assembles a complete 10x8 tactical SRPG battlefield proving:
  1. 4x3 multi-tile sculpted & sliced alpine mountain range (with walkable h1 overlook plateaus)
  2. Seamless 4-way auto-tile river system (spring -> waterfall -> straight -> T-junction -> corners)
  3. Modular bridges overlaying rivers (stone arch bridge, 1-tile wood bridge, 2-tile linked wood bridge)
  4. Separated tactical cover props (oak, pine, autumn trees & half-cover bush+rock)
  5. Optional rigged humanoid units standing on bridges, high-ground plateaus & behind tree cover

Captures 4 C++ quarter-view verification renders via viewer/build/quarter_viewer.exe --scene.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT

VIEWER_EXE = PROJECT_ROOT / "viewer" / "build" / "quarter_viewer.exe"


def _rel(p: Path) -> str:
    try:
        return p.resolve().relative_to(PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def build_diorama_scene(
    terrain_dir: Path,
    mountain_dir: Path,
    out_dir: Path,
    extra_unit_glb: Optional[Path] = None,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    tglb = terrain_dir / "glb"
    mglb = mountain_dir / "glb"

    lines: List[str] = [
        "# SRPG Tactical Battlefield Diorama (10x8 grid, 1.0m tiles, 0.5m elevation steps)",
        "# Format: glb_path  x  y  z  rotY_deg  scale  outline  clip  anim_frac",
    ]

    def add(path: Path, x: float, y: float, z: float, rot_y: float = 0.0, scale: float = 1.0, clip: int = 0, frac: float = 0.0) -> None:
        lines.append(f"{_rel(path)} {x:.3f} {y:.3f} {z:.3f} {rot_y:.1f} {scale:.3f} 0 {clip} {frac:.3f}")

    # -------------------------------------------------------------------------
    # 1. 4x3 MULTI-TILE MOUNTAIN RANGE AT NORTH-WEST (col=0..3, row=0..2)
    #    12 individual sliced tiles placed at exact 1.0m grid coordinates!
    # -------------------------------------------------------------------------
    occupied = set()
    for row in range(3):
        for col in range(4):
            add(mglb / f"alpine_ridge_4x3_r{row}_c{col}.glb", float(col), 0.0, float(row))
            occupied.add((col, row))

    # -------------------------------------------------------------------------
    # 2. NORTH-EAST HIGHLAND TERRACE (h1 = Y+0.5m at col=4..9, row=0..1)
    #    Under-skirt h0 tiles sit at Y=0.0 beneath h1 tiles so cliffs are solid!
    # -------------------------------------------------------------------------
    for col in range(4, 10):
        for row in (0, 1):
            occupied.add((col, row))
            if col == 5 and row == 0:
                # River spring at h1 feeding the waterfall!
                add(tglb / "tile_grass_plain.glb", float(col), 0.0, float(row))
                add(tglb / "river_end.glb", float(col), 0.5, float(row), rot_y=0.0)
            elif col == 5 and row == 1:
                # Seamless 1-step waterfall dropping from h1 (N) into h0 river (S)!
                add(tglb / "river_waterfall.glb", float(col), 0.0, float(row), rot_y=0.0)
            else:
                add(tglb / "tile_grass_plain.glb", float(col), 0.0, float(row))
                top_tile = "tile_stone_plaza.glb" if (col in (6, 7) and row == 1) else "tile_meadow_h1.glb"
                add(tglb / top_tile, float(col), 0.5, float(row))

    # Walkable step ramp climbing from (3, 3) h0 up to mountain overlook plateau (3, 2) h1!
    add(tglb / "tile_ramp_dirt.glb", 3.0, 0.0, 3.0, rot_y=0.0)
    occupied.add((3, 3))
    # Second ramp climbing from (7, 2) h0 up to stone terrace (7, 1) h1!
    add(tglb / "tile_ramp_dirt.glb", 7.0, 0.0, 2.0, rot_y=0.0)
    occupied.add((7, 2))

    # -------------------------------------------------------------------------
    # 3. MODULAR AUTO-TILE RIVER NETWORK (h0, exact N/E/S/W seamless connections)
    # -------------------------------------------------------------------------
    river_cells: List[Tuple[int, int, str, float]] = [
        # Main channel flowing South from waterfall (5,1)
        (5, 2, "river_straight",   0.0),    # N-S (Stone Arch Bridge overlays here!)
        (5, 3, "river_t_junction", 270.0),  # E-S-N (splits East tributary!)
        (5, 4, "river_straight",   0.0),    # N-S
        (5, 5, "river_t_junction", 270.0),  # E-S-N (rejoins East tributary around island (6,4)!)
        # East tributary looping around central autumn-tree island (6, 4)
        (6, 3, "river_straight",   90.0),   # E-W
        (7, 3, "river_corner",     180.0),  # S-W
        (7, 4, "river_straight",   0.0),    # N-S (1-tile Wood Bridge overlays here!)
        (7, 5, "river_corner",     90.0),   # W-N
        (6, 5, "river_straight",   90.0),   # E-W
        # Wide twin-channel delta at South (2-tile Linked Wood Bridge spans (4,6)-(5,6)!)
        (5, 6, "river_t_junction", 90.0),   # W-N-S
        (4, 6, "river_corner",     270.0),  # E-S
        (4, 7, "river_straight",   0.0),    # N-S
        (5, 7, "river_straight",   0.0),    # N-S
    ]
    for col, row, rname, rrot in river_cells:
        add(tglb / f"{rname}.glb", float(col), 0.0, float(row), rot_y=rrot)
        occupied.add((col, row))

    # -------------------------------------------------------------------------
    # 4. REMAINING FLAT GROUND TILES (Roads, Plazas, Wildflower Grass)
    # -------------------------------------------------------------------------
    road_cells = {
        (4, 2): 90.0, (6, 2): 90.0,
        (2, 6): 90.0, (3, 6): 90.0, (6, 6): 90.0, (7, 6): 90.0,
        (8, 4): 90.0, (9, 4): 90.0,
    }
    for row in range(8):
        for col in range(10):
            if (col, row) in occupied:
                continue
            if (col, row) in road_cells:
                add(tglb / "tile_dirt_road.glb", float(col), 0.0, float(row), rot_y=road_cells[(col, row)])
            elif (col, row) in ((6, 4), (1, 5), (8, 3), (2, 3), (8, 6)):
                add(tglb / "tile_grass_flowers.glb", float(col), 0.0, float(row), rot_y=float(((col * 7 + row * 3) % 4) * 90))
            else:
                add(tglb / "tile_grass_plain.glb", float(col), 0.0, float(row), rot_y=float(((col * 5 + row * 11) % 4) * 90))

    # -------------------------------------------------------------------------
    # 5. MODULAR BRIDGES (DIRECTLY OVERLAYING RIVER CELLS!)
    # -------------------------------------------------------------------------
    # Stone Arch Bridge across main river at (5, 2)
    add(tglb / "bridge_stone_arch.glb", 5.0, 0.0, 2.0, rot_y=0.0)
    # 1-Tile Wood Bridge across East tributary at (7, 4)
    add(tglb / "bridge_wood_single.glb", 7.0, 0.0, 4.0, rot_y=0.0)
    # 2-Tile Linked Wood Bridge spanning the wide delta (4, 6) + (5, 6)!
    add(tglb / "bridge_wood_end.glb", 4.0, 0.0, 6.0, rot_y=0.0)
    add(tglb / "bridge_wood_end.glb", 5.0, 0.0, 6.0, rot_y=180.0)

    # -------------------------------------------------------------------------
    # 6. SEPARATED TACTICAL COVER PROPS (TREES & BUSH/ROCK COVER)
    # -------------------------------------------------------------------------
    # Alpine pines flanking highlands & mountain foothills
    add(tglb / "prop_tree_pine.glb",   4.0, 0.5, 1.0, rot_y=0.0)
    add(tglb / "prop_tree_pine.glb",   8.0, 0.5, 0.0, rot_y=90.0)
    add(tglb / "prop_tree_pine.glb",   9.0, 0.5, 1.0, rot_y=180.0)
    add(tglb / "prop_tree_pine.glb",   0.0, 0.0, 3.0, rot_y=270.0)
    # Broadleaf oak trees as full-cover tactical sightline blockers
    add(tglb / "prop_tree_oak.glb",    1.0, 0.0, 4.0, rot_y=0.0)
    add(tglb / "prop_tree_oak.glb",    2.0, 0.0, 7.0, rot_y=90.0)
    add(tglb / "prop_tree_oak.glb",    8.0, 0.0, 2.0, rot_y=180.0)
    # Autumn maple landmark trees (central river island & eastern flank!)
    add(tglb / "prop_tree_autumn.glb", 6.0, 0.0, 4.0, rot_y=0.0)
    add(tglb / "prop_tree_autumn.glb", 9.0, 0.0, 5.0, rot_y=90.0)
    # Half-cover forest bush & mossy rock tiles
    add(tglb / "prop_cover_bush_rock.glb", 2.0, 0.0, 4.0, rot_y=0.0)
    add(tglb / "prop_cover_bush_rock.glb", 3.0, 0.0, 5.0, rot_y=90.0)
    add(tglb / "prop_cover_bush_rock.glb", 8.0, 0.0, 5.0, rot_y=180.0)

    # Interactive Treasure Chests (Closed & Opened states placed at tactical objectives!)
    chest_glb = PROJECT_ROOT / "outputs" / "srpg_chests" / "glb"
    if (chest_glb / "chest_royal_gold.glb").exists():
        # Royal gold chest on high stone terrace (7, 1) — opened & gleaming!
        add(chest_glb / "chest_royal_gold.glb", 7.0, 0.50, 1.0, rot_y=0.0, scale=0.88, clip=2, frac=0.50)
    if (chest_glb / "chest_wood_iron.glb").exists():
        # Classic wood chest tucked by forest cover (1, 5) — closed, waiting to be looted!
        add(chest_glb / "chest_wood_iron.glb", 1.0, 0.0, 5.0, rot_y=90.0, scale=0.88, clip=0, frac=0.0)
    if (chest_glb / "chest_obsidian_arcane.glb").exists():
        # Arcane chest on mountain stone plateau (3, 2) — opening mid-animation!
        add(chest_glb / "chest_obsidian_arcane.glb", 3.0, 0.50, 2.0, rot_y=0.0, scale=0.88, clip=1, frac=0.36)

    # -------------------------------------------------------------------------
    # 7. RIGGED SRPG UNITS ON THE BATTLEFIELD (Scale & Grounding Check!)
    # -------------------------------------------------------------------------
    showcase_glb = PROJECT_ROOT / "outputs" / "showcase_v2" / "glb"
    unit_placements: List[Tuple[Path, float, float, float, float, int, float]] = []
    if extra_unit_glb and extra_unit_glb.exists():
        # Hero unit standing on Stone Arch Bridge ready to strike!
        unit_placements.append((extra_unit_glb, 5.0, 0.08, 2.0, 20.0, 0, 0.0))
    if (showcase_glb / "w_bow.glb").exists():
        # Archer perched on the sculpted mountain overlook plateau (2, 2) @ h1 = Y+0.5m!
        unit_placements.append((showcase_glb / "w_bow.glb", 2.0, 0.50, 2.0, 35.0, 2, 0.48))
    if (showcase_glb / "w_spear.glb").exists():
        # Lancer defending the 2-tile linked wood bridge!
        unit_placements.append((showcase_glb / "w_spear.glb", 4.0, 0.05, 6.0, 90.0, 2, 0.50))
    if (showcase_glb / "w_shield.glb").exists():
        # Guardian holding the eastern 1-tile wood bridge chokepoint!
        unit_placements.append((showcase_glb / "w_shield.glb", 7.0, 0.05, 4.0, -90.0, 0, 0.0))
    if (showcase_glb / "w_sword.glb").exists():
        # Knight advancing near tree cover!
        unit_placements.append((showcase_glb / "w_sword.glb", 2.0, 0.0, 5.0, 45.0, 1, 0.25))
    if (showcase_glb / "w_staff.glb").exists():
        # Mage on eastern h1 stone terrace overlooking the waterfall!
        unit_placements.append((showcase_glb / "w_staff.glb", 6.0, 0.50, 1.0, -15.0, 2, 0.56))

    for upath, ux, uy, uz, urot, uclip, ufrac in unit_placements:
        add(upath, ux, uy, uz, rot_y=urot, scale=0.82, clip=uclip, frac=ufrac)

    scene_path = out_dir / "srpg_battlefield_10x8.scene"
    scene_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return scene_path


def run_scene_capture(
    scene_path: Path,
    out_png: Path,
    title: str,
    subtitle: str,
    cam_yaw: float,
    cam_pitch: float,
    ortho: float,
    cam_target: Optional[Tuple[float, float, float]] = None,
) -> None:
    cmd = [
        str(VIEWER_EXE),
        "--root", str(PROJECT_ROOT),
        "--scene", str(scene_path),
        "--out", str(out_png),
        "--title", title,
        "--subtitle", subtitle,
        "--cam-yaw", f"{cam_yaw:.1f}",
        "--cam-pitch", f"{cam_pitch:.1f}",
        "--ortho", f"{ortho:.2f}",
    ]
    if cam_target is not None:
        cmd += ["--cam-target", f"{cam_target[0]:.2f},{cam_target[1]:.2f},{cam_target[2]:.2f}"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"quarter_viewer --scene failed:\n{res.stdout}\n{res.stderr}")
    print(res.stdout.strip())


def main() -> None:
    ap = argparse.ArgumentParser(description="Build & render a 10x8 SRPG modular terrain + mountain diorama.")
    ap.add_argument("--terrain-dir", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_terrain")
    ap.add_argument("--mountain-dir", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_mountain")
    ap.add_argument("--out-dir", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_diorama")
    ap.add_argument("--extra-unit", type=Path, default=None, help="Optional extra rigged unit GLB to place on the stone bridge")
    args = ap.parse_args()

    scene_path = build_diorama_scene(
        args.terrain_dir.resolve(),
        args.mountain_dir.resolve(),
        args.out_dir.resolve(),
        extra_unit_glb=args.extra_unit.resolve() if args.extra_unit else None,
    )

    ren_dir = args.out_dir.resolve() / "renders"
    ren_dir.mkdir(parents=True, exist_ok=True)

    run_scene_capture(
        scene_path,
        ren_dir / "01_srpg_diorama_overview.png",
        title="SRPG Modular Battlefield (10x8): Mountain Range + Rivers + Bridges + Trees",
        subtitle="4x3 Sliced Alpine Range | Auto-Tile Rivers & Waterfall | Stone/Linked Wood Bridges | 24vox/tile",
        cam_yaw=38.0, cam_pitch=34.0, ortho=8.2, cam_target=(4.5, 0.45, 3.6),
    )
    run_scene_capture(
        scene_path,
        ren_dir / "02_srpg_diorama_angle2.png",
        title="SRPG Battlefield (Alternate Quarter Angle)",
        subtitle="Inspecting seamless multi-tile mountain ridges, waterfall drop & bridge piers",
        cam_yaw=-36.0, cam_pitch=32.0, ortho=8.2, cam_target=(4.5, 0.45, 3.6),
    )
    run_scene_capture(
        scene_path,
        ren_dir / "03_closeup_rivers_bridges_trees.png",
        title="Close-Up: Auto-Tile Rivers, 2-Tile Linked Bridge, Stone Arch & Cover Trees",
        subtitle="Seamless river joints | Overlay bridges | Oak, Pine, Autumn & Bush/Rock tactical cover",
        cam_yaw=32.0, cam_pitch=28.0, ortho=4.8, cam_target=(5.6, 0.25, 4.4),
    )
    run_scene_capture(
        scene_path,
        ren_dir / "04_closeup_mountain_range_4x3.png",
        title="Close-Up: 4x3 Multi-Tile Sculpted Mountain Range & Walkable Plateau",
        subtitle="12 seamless 1.0m sliced GLBs | Snow caps, strata cliffs, ramp access & Archer overlook",
        cam_yaw=42.0, cam_pitch=28.0, ortho=4.8, cam_target=(2.2, 0.75, 1.8),
    )
    print("\n[DONE] SRPG diorama renders saved ->", ren_dir)


if __name__ == "__main__":
    main()
