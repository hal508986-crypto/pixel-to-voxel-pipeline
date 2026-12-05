"""Interactive Animated Voxel Treasure Chest Builder (3 SRPG Tiers).

Builds 3 distinct, game-ready SRPG treasure chests with hinged opening/closing rigs:
  1. chest_wood_iron       : Classic oak timber + dark forged iron bands + brass clasp + gold & emerald loot
  2. chest_royal_gold      : Crimson lacquer + ornate royal gold trim + crown lock + gold & ruby loot
  3. chest_obsidian_arcane : Dark obsidian + silver rune bands + glowing cyan/amethyst arcane crystal loot

Each chest features:
  - 3 strictly disjoint voxel parts: Chest_Base (hollowed interior!), Chest_Lid (arched dome), Chest_Loot (treasure pile)
  - 4-bone Rigid-Binding skeleton (Root -> Base -> {Lid_Hinge, Loot_Core}) anchored at the exact rear hinge axis
  - 4 standard animation clips from configs/interactive_prop_chest.json: Closed, Open, Opened, Close
  - 1-DrawCall greedy GLB, grounded at Y=0.0, exact float32 bounds, NEAREST sampler baked, Khronos 0 err / 0 warn
  - C++ quarter-view verification captures of the full open/close sequence + SRPG diorama integration check.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT, get_froxel_exe
from rig_builder import normalize_rigged_glb
from run_phase3_parts_layers import FroxelMcpClient
from run_phase5_rig_anim import euler_xyz_to_quat
from run_phase6_mesh_opt import inspect_glb_deep, run_froxel

FROXEL_EXE = get_froxel_exe()
VIEWER_EXE = PROJECT_ROOT / "viewer" / "build" / "quarter_viewer.exe"
CHEST_RIG_CFG = PROJECT_ROOT / "configs" / "interactive_prop_chest.json"

CHEST_PALETTES: Dict[str, Dict[str, Tuple[int, Tuple[int, int, int]]]] = {
    "chest_wood_iron": {
        "ink":       (1,  (24,  18,  28)),   # Keyhole & deep shadow recess
        "body_deep": (2,  (76,  46,  32)),   # Dark oak plank seams & base feet
        "body_dk":   (3,  (108, 68,  44)),   # Oak shadow wood
        "body_mid":  (4,  (148, 96,  58)),   # Warm oak plank base
        "body_hi":   (5,  (186, 132, 82)),   # Sunlit oak plank bevel
        "inner_dk":  (6,  (56,  34,  28)),   # Hollow box interior lining
        "band_dk":   (7,  (54,  60,  76)),   # Dark forged iron band shadow
        "band_mid":  (8,  (88,  98,  118)),  # Iron band base
        "band_hi":   (9,  (138, 150, 174)),  # Iron rivets & specular
        "clasp_dk":  (10, (172, 122, 46)),   # Brass lock shade
        "clasp_hi":  (11, (242, 198, 86)),   # Bright brass lock & clasp
        "gold_dk":   (12, (198, 144, 44)),   # Coin pile shadow
        "gold_hi":   (13, (254, 224, 98)),   # Gleaming gold coins
        "gem_dk":    (14, (28,  136, 92)),   # Emerald gem shade
        "gem_hi":    (15, (108, 242, 176)),  # Radiant emerald highlight
        "sparkle":   (16, (252, 250, 244)),  # Pure highlight glint
    },
    "chest_royal_gold": {
        "ink":       (1,  (28,  14,  26)),
        "body_deep": (2,  (88,  20,  34)),   # Deep crimson velvet/lacquer
        "body_dk":   (3,  (134, 28,  46)),   # Crimson shadow
        "body_mid":  (4,  (184, 42,  60)),   # Royal crimson panels
        "body_hi":   (5,  (222, 74,  88)),   # Crimson bevel highlight
        "inner_dk":  (6,  (68,  18,  34)),   # Velvet interior lining
        "band_dk":   (7,  (162, 110, 38)),   # Antique gold trim shade
        "band_mid":  (8,  (222, 168, 62)),   # Royal gold framing
        "band_hi":   (9,  (254, 226, 126)),  # Polished gold sheen
        "clasp_dk":  (10, (148, 96,  34)),   # Ornate lock bevel
        "clasp_hi":  (11, (255, 238, 162)),  # Crown lock plate
        "gold_dk":   (12, (202, 146, 46)),   # Gold bullion/coins
        "gold_hi":   (13, (255, 228, 108)),  # Bright gold glint
        "gem_dk":    (14, (158, 22,  68)),   # Ruby crystal shade
        "gem_hi":    (15, (254, 108, 154)),  # Ruby brilliance
        "sparkle":   (16, (255, 252, 248)),
    },
    "chest_obsidian_arcane": {
        "ink":       (1,  (16,  12,  26)),
        "body_deep": (2,  (30,  26,  46)),   # Deep obsidian stone
        "body_dk":   (3,  (46,  42,  68)),   # Obsidian shadow
        "body_mid":  (4,  (68,  62,  98)),   # Obsidian carved body
        "body_hi":   (5,  (104, 96,  142)),  # Arcane stone facet
        "inner_dk":  (6,  (26,  20,  44)),   # Dark rune interior
        "band_dk":   (7,  (84,  98,  132)),  # Silver-steel band shadow
        "band_mid":  (8,  (138, 158, 198)),  # Enchanted silver band
        "band_hi":   (9,  (204, 222, 248)),  # Moonlight silver bevel
        "clasp_dk":  (10, (46,  138, 186)),  # Arcane lock rune glow
        "clasp_hi":  (11, (124, 238, 254)),  # Luminous cyan lock core
        "gold_dk":   (12, (112, 62,  184)),  # Amethyst crystal cluster
        "gold_hi":   (13, (192, 134, 252)),  # Glowing violet crystal
        "gem_dk":    (14, (36,  166, 214)),  # Mana crystal core
        "gem_hi":    (15, (142, 246, 255)),  # Radiant mana highlight
        "sparkle":   (16, (244, 252, 255)),
    },
}


def build_chest_voxels(tier_id: str) -> Tuple[Dict[str, np.ndarray], Dict[str, List[float]]]:
    """Build 3 cleanly separated voxel parts (Chest_Base, Chest_Lid, Chest_Loot) on a 24x24x24 grid.

    Coordinate convention (Froxel voxel space):
      X: [3..20]  (width = 18 voxels -> ~0.75m at 24vox/m!)
      Y: [5..18]  (depth = 14 voxels -> ~0.58m; front clasp at y=5 (-Y), rear hinge at y=18 (+Y)!)
      Z: [0..16]  (height = 17 voxels -> ~0.71m; Base z=0..9, Lid z=10..16, hinge at y=18.0, z=10.0!)
    """
    pal = CHEST_PALETTES[tier_id]
    C = {k: v[0] for k, v in pal.items()}

    S = 24
    base = np.zeros((S, S, S), dtype=np.uint8)
    lid = np.zeros((S, S, S), dtype=np.uint8)
    loot = np.zeros((S, S, S), dtype=np.uint8)

    x0, x1 = 3, 21   # width 18 (3..20)
    y0, y1 = 5, 19   # depth 14 (5..18); front = y0 (5), back/hinge = y1-1 (18)
    hinge_z = 10     # Base occupies z = 0..9; Lid occupies z = 10..16!

    # -------------------------------------------------------------------------
    # 1. CHEST_BASE (z = 0..9) — Hollow interior so treasure shines when opened!
    # -------------------------------------------------------------------------
    # Corner stubby feet (z = 0)
    for fx0, fx1 in [(x0, x0 + 3), (x1 - 3, x1)]:
        for fy0, fy1 in [(y0, y0 + 3), (y1 - 3, y1)]:
            base[fx0:fx1, fy0:fy1, 0] = C["band_dk"]
    # Recessed lower plinth (z = 1)
    base[x0 : x1, y0 : y1, 1] = C["body_deep"]
    base[x0 + 1 : x1 - 1, y0 + 1 : y1 - 1, 2] = C["inner_dk"]  # interior floor!

    # Outer walls (thickness = 2 voxels on sides/front/back, z = 1..9)
    for z in range(1, hinge_z):
        for x in range(x0, x1):
            for y in range(y0, y1):
                is_outer = (x < x0 + 2 or x >= x1 - 2 or y < y0 + 2 or y >= y1 - 2)
                if not is_outer:
                    continue
                is_surface = (x in (x0, x1 - 1) or y in (y0, y1 - 1))
                is_corner = (x in (x0, x0 + 1, x1 - 2, x1 - 1)) and (y in (y0, y0 + 1, y1 - 2, y1 - 1))
                is_strap_x = x in (x0 + 3, x0 + 4, x1 - 5, x1 - 4)
                is_rim_z = (z in (1, hinge_z - 1))

                if not is_surface:
                    base[x, y, z] = C["inner_dk"]
                elif is_corner or is_rim_z or is_strap_x:
                    # Metal corner brackets, rim & vertical strap bands
                    if z == hinge_z - 1 and (x in (x0 + 3, x1 - 4) or is_corner):
                        base[x, y, z] = C["band_hi"]
                    elif (z in (3, 7)) and (x in (x0 + 3, x1 - 4) or (is_corner and y in (y0, y1 - 1))):
                        base[x, y, z] = C["band_hi"]  # metal rivets!
                    elif z == 1:
                        base[x, y, z] = C["band_dk"]
                    else:
                        base[x, y, z] = C["band_mid"] if (z > 4) else C["band_dk"]
                else:
                    # Horizontal wood/lacquer plank grain
                    if z in (4, 7):
                        base[x, y, z] = C["body_deep"]  # plank seam!
                    elif z in (5, 8):
                        base[x, y, z] = C["body_hi"]
                    else:
                        base[x, y, z] = C["body_mid"] if ((x + y) % 3 != 0) else C["body_dk"]

    # Side carrying ring handles (on -X and +X faces, z = 5..7)
    for hx in (x0 - 1, x1):
        base[hx, 10:14, 7] = C["band_hi"]
        base[hx, 10, 5:7] = C["band_mid"]
        base[hx, 13, 5:7] = C["band_mid"]
        base[hx, 11:13, 5] = C["band_dk"]

    # Front ornate lockplate + keyhole on Base (-Y face: y = y0 - 1, z = 6..9)
    base[10:14, y0 - 1, 6:10] = C["clasp_hi"]
    base[10:14, y0 - 1, 6] = C["clasp_dk"]
    base[11:13, y0 - 1, 7:9] = C["ink"]  # crisp keyhole slot!
    if tier_id == "chest_obsidian_arcane":
        base[11:13, y0 - 1, 7:9] = C["clasp_hi"]  # glowing arcane lock!
        base[10, y0 - 1, 6:10] = C["band_mid"]
        base[13, y0 - 1, 6:10] = C["band_mid"]

    # Rear hinge barrels on Base (+Y face: y = y1, z = 8..9)
    for hx0 in (x0 + 3, x1 - 5):
        base[hx0 : hx0 + 2, y1, 8:10] = C["band_dk"]

    # -------------------------------------------------------------------------
    # 2. CHEST_LID (z = 10..16) — Arched dome lid rotating around rear hinge!
    # -------------------------------------------------------------------------
    lid_h = 7  # z = 10..16
    cy_lid = 0.5 * (y0 + y1 - 1)  # 11.5
    ry_lid = 0.5 * (y1 - y0)      # 7.0

    for dz in range(lid_h):
        z = hinge_z + dz
        # Semi-elliptical arch cross-section along Y-Z!
        frac_z = dz / float(lid_h - 1)  # 0 at rim -> 1 at crown
        half_y = ry_lid * math.sqrt(max(0.0, 1.0 - (frac_z * 0.92) ** 2))
        ya = max(y0, int(round(cy_lid - half_y + 0.3)))
        yb = min(y1 - 1, int(round(cy_lid + half_y - 0.3)))

        for x in range(x0, x1):
            for y in range(ya, yb + 1):
                # Hollow under-dome for z = 10..13 (interior ceiling!)
                is_inner_dome = (x0 + 2 <= x < x1 - 2) and (ya + 1 < y < yb - 1) and (dz < lid_h - 2)
                if is_inner_dome:
                    continue
                is_surface = (x in (x0, x1 - 1) or y in (ya, yb) or dz == lid_h - 1)
                is_end_trim = x in (x0, x0 + 1, x1 - 2, x1 - 1)
                is_strap_x = x in (x0 + 3, x0 + 4, x1 - 5, x1 - 4)
                is_rim = (dz == 0)

                if not is_surface:
                    lid[x, y, z] = C["inner_dk"]
                elif is_end_trim or is_strap_x or is_rim:
                    if dz >= lid_h - 2:
                        lid[x, y, z] = C["band_hi"]
                    elif (dz in (1, 4)) and (x in (x0 + 3, x1 - 4) or is_end_trim):
                        lid[x, y, z] = C["band_hi"]  # lid rivets!
                    elif dz == 0:
                        lid[x, y, z] = C["band_dk"]
                    else:
                        lid[x, y, z] = C["band_mid"]
                else:
                    # Curved wood slats following arch!
                    if dz in (2, 4):
                        lid[x, y, z] = C["body_deep"]
                    elif dz >= lid_h - 2:
                        lid[x, y, z] = C["body_hi"]
                    else:
                        lid[x, y, z] = C["body_mid"] if ((x + dz) % 3 != 0) else C["body_dk"]

    # Front lid hasp/clasp tongue overhanging front lip (y = y0 - 1, z = 10..12)
    lid[10:14, y0 - 1, hinge_z : hinge_z + 3] = C["clasp_hi"]
    lid[11:13, y0 - 1, hinge_z] = C["clasp_dk"]
    if tier_id == "chest_royal_gold":
        # Mini golden crown crest on top front of royal lid!
        lid[10:14, y0, hinge_z + 2 : hinge_z + 4] = C["clasp_hi"]
        lid[11:13, y0, hinge_z + 3] = C["gem_hi"]

    # Upper rear hinge knuckles on Lid (+Y face: y = y1, z = 10..11)
    for hx0 in (x0 + 3, x1 - 5):
        lid[hx0 : hx0 + 2, y1, hinge_z : hinge_z + 2] = C["band_hi"]

    # -------------------------------------------------------------------------
    # 3. CHEST_LOOT (nested cleanly inside hollow interior x=5..18, y=7..16, z=3..11)
    #    Stays 100% hidden inside closed dome; rises & gleams when opened!
    # -------------------------------------------------------------------------
    cx_l = 0.5 * (x0 + x1 - 1)  # 11.5
    cy_l = 0.5 * (y0 + y1 - 1)  # 11.5
    for x in range(x0 + 2, x1 - 2):
        for y in range(y0 + 2, y1 - 2):
            dist_norm = math.hypot((x - cx_l) / 6.5, (y - cy_l) / 4.8)
            mound_h = int(round(3.0 + 6.8 * max(0.0, 1.0 - dist_norm * dist_norm * 0.85)))
            mound_h = min(hinge_z + 1, mound_h)
            for z in range(3, mound_h):
                h = ((x * 73856093) ^ (y * 19349663) ^ (z * 83492791)) & 0xFFFF
                if z == mound_h - 1:
                    if h % 11 == 0:
                        loot[x, y, z] = C["sparkle"]
                    elif h % 5 == 0:
                        loot[x, y, z] = C["gem_hi"]
                    elif h % 3 == 0:
                        loot[x, y, z] = C["gold_hi"]
                    else:
                        loot[x, y, z] = C["gold_dk"]
                else:
                    loot[x, y, z] = C["gold_dk"] if (h % 3 != 0) else C["gold_hi"]

    # Central jewel / arcane crystal centerpiece nestled at top of treasure mound!
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            if abs(dx) + abs(dy) <= 1:
                loot[11 + dx, 11 + dy, 9:11] = C["gem_dk"]
                loot[12 + dx, 11 + dy, 9:11] = C["gem_hi"]
    loot[11:13, 11:12, 11] = C["sparkle"]

    # Guarantee strict disjointness (Loot never collides with Base or Lid!)
    loot[(base > 0) | (lid > 0)] = 0
    lid[base > 0] = 0

    pivots = {
        "Root":      [11.5, 11.5, 0.0],
        "Base":      [11.5, 11.5, 0.0],
        "Lid_Hinge": [11.5, float(y1), float(hinge_z)],  # exact rear hinge line!
        "Loot_Core": [11.5, 11.5, 4.0],
    }
    return {"Chest_Base": base, "Chest_Lid": lid, "Chest_Loot": loot}, pivots


def export_animated_chest(
    tier_id: str,
    vox_out: Path,
    glb_out: Path,
    target_height: float = 0.68,
) -> Dict[str, Any]:
    """Assemble chest via Froxel MCP -> bind 4-bone hinge rig -> attach 4 clips -> export & Khronos validate."""
    vox_out = vox_out.resolve()
    glb_out = glb_out.resolve()
    vox_out.parent.mkdir(parents=True, exist_ok=True)
    glb_out.parent.mkdir(parents=True, exist_ok=True)

    cfg = json.loads(CHEST_RIG_CFG.read_text(encoding="utf-8"))
    parts, pivots = build_chest_voxels(tier_id)
    pal = CHEST_PALETTES[tier_id]
    bindings = cfg["skeleton"]["part_bindings"]

    client = FroxelMcpClient()
    try:
        entries = [
            {"index": slot, "color": f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"}
            for _, (slot, rgb) in pal.items()
        ]
        client.call("set_palette", {"entries": entries})

        first = True
        total_voxels = 0
        for pname, grid in parts.items():
            xs, ys, zs = np.nonzero(grid)
            if len(xs) == 0:
                continue
            if first:
                client.call("set_object", {"index": 0, "name": pname})
                first = False
            else:
                client.call("add_object", {"name": pname, "position": [0, 0, 0], "makeActive": True})
            cells = [[int(x), int(y), int(z), int(grid[x, y, z])] for x, y, z in zip(xs, ys, zs)]
            for i in range(0, len(cells), 5000):
                client.call("set_voxels", {"cells": cells[i : i + 5000], "space": "world"})
            total_voxels += len(cells)

        for b in cfg["skeleton"]["bones"]:
            args: Dict[str, Any] = {"name": b["name"], "pivot": pivots[b["name"]]}
            if b["parent"] is not None:
                args["parent"] = b["parent"]
            client.call("add_bone", args)

        insp = client.call("inspect_document", {})
        for obj in insp["objects"]:
            oname = obj["name"]
            if oname in bindings:
                client.call("bind_object", {"index": obj["index"], "bone": bindings[oname]})

        blist = client.call("list_bones", {})
        fp = {b["name"]: b["pivot"] for b in blist["bones"]}
        base_parent_rel = {
            "Base": [fp["Base"][i] - fp["Root"][i] for i in range(3)],
            "Loot_Core": [fp["Loot_Core"][i] - fp["Base"][i] for i in range(3)],
        }

        for clip_name, cdata in cfg["clips"].items():
            client.call("add_clip", {"name": clip_name})
            for bname, kfs in cdata["bones"].items():
                payload = []
                for kf in kfs:
                    rx, ry, rz = kf["euler"]
                    k_obj: Dict[str, Any] = {
                        "time": float(kf["time"]),
                        "rotation": euler_xyz_to_quat(rx, ry, rz),
                    }
                    if "dz" in kf and bname in base_parent_rel:
                        rel = base_parent_rel[bname]
                        k_obj["translation"] = [rel[0], rel[1], rel[2] + float(kf["dz"])]
                    payload.append(k_obj)
                client.call("set_clip_keys", {"name": clip_name, "bone": bname, "keys": payload})

        client.call("save_file", {"path": str(vox_out)})
    finally:
        client.close()

    rc, out, err, _ = run_froxel([
        str(FROXEL_EXE), "run", "export_mesh",
        "--input", str(vox_out),
        "--path", str(glb_out),
        "--merge", "true",
        "--split-objects", "false",
    ])
    if rc != 0:
        raise RuntimeError(f"export_mesh failed for {tier_id}: {err or out}")

    norm_info = normalize_rigged_glb(glb_out, target_height=target_height)
    metrics = inspect_glb_deep(glb_out)
    if metrics["khronos_errors"] != 0 or metrics["khronos_warnings"] != 0:
        raise RuntimeError(f"Khronos validation failed for {tier_id}: {metrics}")
    metrics["tier_id"] = tier_id
    metrics["total_voxels"] = total_voxels
    metrics["norm"] = norm_info
    metrics["pivots"] = pivots
    return metrics


def capture_lineup(
    glbs: List[Path],
    out_png: Path,
    title: str,
    subtitle: str,
    clip: int,
    anim_frac: float,
    cam_yaw: float = 28.0,
    cam_pitch: float = 26.0,
    spacing: float = 1.15,
    ortho: float = 2.0,
) -> None:
    cmd = [
        str(VIEWER_EXE),
        "--root", str(PROJECT_ROOT),
        "--lineup", ",".join(str(p) for p in glbs),
        "--out", str(out_png),
        "--title", title,
        "--subtitle", subtitle,
        "--clip", str(clip),
        "--anim-frac", f"{anim_frac:.3f}",
        "--cam-yaw", f"{cam_yaw:.1f}",
        "--cam-pitch", f"{cam_pitch:.1f}",
        "--spacing", f"{spacing:.2f}",
        "--ortho", f"{ortho:.2f}",
        "--preserve-scale",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"quarter_viewer failed:\n{res.stdout}\n{res.stderr}")
    print(res.stdout.strip())


def main() -> None:
    ap = argparse.ArgumentParser(description="Build 3 tiers of rigged opening/closing voxel treasure chests.")
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_chests")
    ap.add_argument("--target-height", type=float, default=0.68, help="Closed chest height in meters (default 0.68m)")
    args = ap.parse_args()

    out_dir = args.out.resolve()
    vox_dir = out_dir / "vox"
    glb_dir = out_dir / "glb"
    ren_dir = out_dir / "renders"
    for d in (vox_dir, glb_dir, ren_dir):
        d.mkdir(parents=True, exist_ok=True)

    tiers = ["chest_wood_iron", "chest_royal_gold", "chest_obsidian_arcane"]
    summary: List[Dict[str, Any]] = []
    glbs: List[Path] = []

    print("=== Building 3 Interactive Opening/Closing Voxel Treasure Chests ===")
    for tid in tiers:
        m = export_animated_chest(
            tid,
            vox_dir / f"{tid}.vox",
            glb_dir / f"{tid}.glb",
            target_height=args.target_height,
        )
        summary.append(m)
        glbs.append(glb_dir / f"{tid}.glb")
        print(
            f"  {tid:22s} | tris={m['triangles']:4d} | DC={m['draw_calls']} | GLB={m['glb_bytes']/1024:5.1f}KB "
            f"| clips={m['animations']} | xbone={m['cross_bone_merged_triangles']} "
            f"| Khronos={m['khronos_errors']}e/{m['khronos_warnings']}w"
        )

    (out_dir / "chests_manifest.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    # C++ Quarter-View Verification Captures across the full Open/Close lifecycle!
    capture_lineup(
        glbs, ren_dir / "01_chests_closed.png",
        title="SRPG Interactive Chests (3 Tiers) - Clip 0: Closed",
        subtitle="Wood+Iron | Royal Crimson+Gold | Obsidian+Arcane (4 bones, 1 DrawCall, Khronos 0 err)",
        clip=0, anim_frac=0.0, cam_yaw=28.0, cam_pitch=25.0, spacing=1.12, ortho=2.45,
    )
    capture_lineup(
        glbs, ren_dir / "02_chests_opening_mid.png",
        title="SRPG Interactive Chests - Clip 1: Open @ 32% (Lid Swinging + Hop)",
        subtitle="Rear hinge rotation Rx(-) opening lid cleanly while box hops",
        clip=1, anim_frac=0.32, cam_yaw=28.0, cam_pitch=25.0, spacing=1.12, ortho=2.45,
    )
    capture_lineup(
        glbs, ren_dir / "03_chests_opened_full.png",
        title="SRPG Interactive Chests - Clip 2: Opened (Loot Rising & Gleaming)",
        subtitle="Hollow interior + gold coins, emerald, ruby & arcane crystal loot core",
        clip=2, anim_frac=0.50, cam_yaw=28.0, cam_pitch=28.0, spacing=1.12, ortho=2.45,
    )
    # Also capture a single Royal Gold Chest progression side-by-side in a custom scene showing Closed -> Half-Open -> Opened!
    seq_scene = out_dir / "chest_sequence.scene"
    seq_lines = [
        "# Side-by-side animation stage verification (Closed -> Opening -> Opened) + Diorama Tile",
        f"{(glb_dir / 'chest_wood_iron.glb').as_posix()} -1.8 0.0 0.0 0 1.0 0 0 0.0",
        f"{(glb_dir / 'chest_wood_iron.glb').as_posix()} -0.6 0.0 0.0 0 1.0 0 1 0.30",
        f"{(glb_dir / 'chest_wood_iron.glb').as_posix()}  0.6 0.0 0.0 0 1.0 0 2 0.50",
        f"{(glb_dir / 'chest_royal_gold.glb').as_posix()}  1.8 0.0 0.0 0 1.0 0 2 0.50",
    ]
    seq_scene.write_text("\n".join(seq_lines) + "\n", encoding="utf-8")
    res = subprocess.run([
        str(VIEWER_EXE), "--root", str(PROJECT_ROOT),
        "--scene", str(seq_scene),
        "--out", str(ren_dir / "04_chest_open_sequence.png"),
        "--title", "Chest Open Lifecycle: Closed -> Mid-Open -> Opened (Wood & Royal)",
        "--subtitle", "Single GLB driven by glTF clips (Closed / Open / Opened / Close)",
        "--cam-yaw", "30", "--cam-pitch", "26", "--ortho", "2.5", "--cam-target", "0.0,0.35,0.0",
    ], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(res.stderr or res.stdout)
    print(res.stdout.strip())
    print("\n[DONE] Built & verified 3 interactive chests ->", out_dir)


if __name__ == "__main__":
    main()
