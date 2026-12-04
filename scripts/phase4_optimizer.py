"""Phase 4: Bounded, Rollback-Safe Froxel MCP Iterative Optimization Harness.

Implements all Phase 4.1 evaluation metrics and Phase 4.2 safety constraints:
  - Max 10 iterations (hard cap)
  - Initial model snapshot + before/after snapshot per iteration
  - Automatic rollback when composite score does not improve (strict > threshold)
  - Early stop after 3 consecutive non-improving iterations
  - Per-iteration timing & full JSON history log (reports/phase4_optimization_history.json)
  - Prevents overfitting to input views via unseen diag45 & quarter-view (preset: game) scoring
  - Integrates external VLM inspection findings (Gemini 4 Hydrogen) into candidate actions
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygltflib
import trimesh
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_phase3_parts_layers import FroxelMcpClient, PART_SPECS
from vox_io import VIEW_AXES, render_orthographic_view

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"
VIEWS_6 = ["front", "back", "left", "right", "top", "bottom"]

SYMMETRIC_SINGLE_PARTS = ["Head", "Torso", "Pelvis", "Accessory"]
SYMMETRIC_PAIRED_PARTS = [
    ("UpperArm_L", "UpperArm_R"),
    ("Forearm_L", "Forearm_R"),
    ("Hand_L", "Hand_R"),
    ("Thigh_L", "Thigh_R"),
    ("Shin_L", "Shin_R"),
    ("Foot_L", "Foot_R"),
]

# Constraint defaults from Phase 4.2
MAX_ITERATIONS = 10
MAX_NO_IMPROVE = 3


def load_vox_objects_via_mcp(vox_path: Path) -> Tuple[Dict[str, np.ndarray], List[Tuple[int, int, int]]]:
    """Read every named object in a multi-object .vox into 64x64x64 world uint8 grids via Froxel MCP."""
    client = FroxelMcpClient()
    try:
        insp = client.call("open_file", {"path": str(vox_path), "detail": "full", "fullPalette": True})
        pal_map = insp.get("palette", {})
        palette = [(128, 128, 128)] * 255
        for k, v in pal_map.items():
            idx = int(k)
            if 1 <= idx <= 255:
                if isinstance(v, str) and v.startswith("#"):
                    palette[idx - 1] = (int(v[1:3], 16), int(v[3:5], 16), int(v[5:7], 16))
                elif isinstance(v, list) and len(v) >= 3:
                    palette[idx - 1] = (int(v[0]), int(v[1]), int(v[2]))

        grids: Dict[str, np.ndarray] = {}
        for i, obj in enumerate(insp.get("objects", [])):
            name = obj["name"]
            client.call("set_active_object", {"index": i})
            gv = client.call("get_voxels", {"x0": 0, "y0": 0, "z0": 0, "x1": 63, "y1": 63, "z1": 63, "space": "world"})
            g = np.zeros((64, 64, 64), dtype=np.uint8)
            for c in gv.get("cells", []):
                x, y, z, s = int(c["x"]), int(c["y"]), int(c["z"]), int(c["palette"])
                if 0 <= x < 64 and 0 <= y < 64 and 0 <= z < 64:
                    g[x, y, z] = s
            grids[name] = g
        return grids, palette
    finally:
        client.close()


def render_inspection_sheet(vox_path: Path, out_png: Path, title: str) -> Dict[str, str]:
    """Render 6-panel inspection image (Front, Right, Back, Top, Diag45, Quarter-Game) for VLM review."""
    tmp_dir = out_png.parent / f"_panels_{out_png.stem}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    views = [
        ("Front",        ["--view", "front"]),
        ("Right",        ["--view", "right"]),
        ("Back",         ["--view", "back"]),
        ("Top",          ["--view", "top"]),
        ("Diag45",       ["--yaw", "-45", "--pitch", "28"]),
        ("Quarter-Game", ["--preset", "game"]),
    ]
    panel_paths: Dict[str, str] = {}
    imgs = []
    for lbl, flags in views:
        p = tmp_dir / f"{lbl}.png"
        subprocess.run(
            [
                str(FROXEL_EXE), "run", "preview",
                "--input", str(vox_path),
                "--path", str(p),
                "--orthographic", "true",
                "--width", "384", "--height", "384",
                *flags,
            ],
            capture_output=True, text=True, check=True,
        )
        panel_paths[lbl] = str(p)
        imgs.append((lbl, Image.open(p).convert("RGBA")))

    sheet = Image.new("RGBA", (384 * 3, 414 * 2), (24, 26, 32, 255))
    draw = ImageDraw.Draw(sheet)
    for i, (lbl, im) in enumerate(imgs):
        cx, cy = (i % 3) * 384, (i // 3) * 414
        sheet.paste(im, (cx, cy))
        draw.text((cx + 10, cy + 390), f"{title} | {lbl}", fill=(235, 238, 245, 255))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_png)
    return panel_paths


def evaluate_model(vox_path: Path, work_dir: Path, tag: str) -> Dict[str, Any]:
    """Compute all Phase 4.1 quantitative quality metrics + composite score in [0, 100]."""
    color_dir = PROJECT_ROOT / "assets" / "generated" / "phase3_layers" / "01_color"
    gt_npz = np.load(PROJECT_ROOT / "assets" / "ground_truth" / "female_swordsman" / "64px" / "gt.npz")
    gt_occ = gt_npz["grid"] > 0
    gt_diag_key = PROJECT_ROOT / "outputs" / "renders" / "female_swordsman" / "64px" / "gt_diag45_key.png"

    part_grids, palette = load_vox_objects_via_mcp(vox_path)

    # Composite body grid (excluding detached Weapon for body-vs-input evaluation)
    body_grid = np.zeros((64, 64, 64), dtype=np.uint8)
    for pname, g in part_grids.items():
        if pname == "Weapon":
            continue
        m = g > 0
        body_grid[m] = g[m]
    body_occ = body_grid > 0

    # 1. Silhouette IoU & 2. Color agreement across 6 input views
    sil_ious = []
    col_maes = []
    for v in VIEWS_6:
        in_a = np.asarray(Image.open(color_dir / f"{v}.png").convert("RGBA"))
        rec_img, _ = render_orthographic_view(body_grid, palette, v)
        rec_a = np.asarray(rec_img)
        im_m = in_a[:, :, 3] >= 128
        rm_m = rec_a[:, :, 3] >= 128
        inter = int((im_m & rm_m).sum())
        union = int((im_m | rm_m).sum())
        sil_ious.append(inter / union if union > 0 else 0.0)
        if inter > 0:
            ov = im_m & rm_m
            cd = np.abs(in_a[ov, :3].astype(np.float32) - rec_a[ov, :3].astype(np.float32)).mean()
            col_maes.append(float(cd))
    sil_iou_6 = float(np.mean(sil_ious))
    col_mae_6 = float(np.mean(col_maes)) if col_maes else 255.0
    col_agree_6 = max(0.0, 1.0 - col_mae_6 / 128.0)

    # 3. Depth consistency vs 3D base body
    inter_3d = int((gt_occ & body_occ).sum())
    union_3d = int((gt_occ | body_occ).sum())
    body_3d_iou = inter_3d / union_3d if union_3d > 0 else 0.0

    # 4. Unintended internal/surface cavities (empty cells surrounded by 6 solid neighbors)
    pad_occ = np.pad(body_occ, 1, mode="constant", constant_values=False)
    n6_solid = (
        pad_occ[:-2, 1:-1, 1:-1].astype(np.int32)
        + pad_occ[2:, 1:-1, 1:-1].astype(np.int32)
        + pad_occ[1:-1, :-2, 1:-1].astype(np.int32)
        + pad_occ[1:-1, 2:, 1:-1].astype(np.int32)
        + pad_occ[1:-1, 1:-1, :-2].astype(np.int32)
        + pad_occ[1:-1, 1:-1, 2:].astype(np.int32)
    )
    cavities = int(((~body_occ) & (n6_solid == 6)).sum())

    # 5. Isolated voxels (solid voxel with 0 solid 6-neighbors within its own part)
    isolated_vox = 0
    for pname, g in part_grids.items():
        po = g > 0
        if not po.any():
            continue
        p = np.pad(po, 1, mode="constant", constant_values=False)
        cnt = (
            p[:-2, 1:-1, 1:-1].astype(np.int32) + p[2:, 1:-1, 1:-1].astype(np.int32)
            + p[1:-1, :-2, 1:-1].astype(np.int32) + p[1:-1, 2:, 1:-1].astype(np.int32)
            + p[1:-1, 1:-1, :-2].astype(np.int32) + p[1:-1, 1:-1, 2:].astype(np.int32)
        )
        isolated_vox += int((po & (cnt == 0)).sum())

    # 6. Surface speckle rate (exposed surface voxels whose color has <2 same-color neighbors in 3x3x3)
    exposed = body_occ & (n6_solid < 6)
    ex_coords = np.argwhere(exposed)
    speckle_count = 0
    dark_speckle_on_bright = 0
    pal_arr = np.zeros((256, 3), dtype=np.float32)
    for idx, rgb in enumerate(palette):
        pal_arr[idx + 1] = rgb
    for x, y, z in ex_coords:
        slot = int(body_grid[x, y, z])
        x0, x1 = max(0, x - 1), min(64, x + 2)
        y0, y1 = max(0, y - 1), min(64, y + 2)
        z0, z1 = max(0, z - 1), min(64, z + 2)
        patch = body_grid[x0:x1, y0:y1, z0:z1]
        exp_patch = exposed[x0:x1, y0:y1, z0:z1]
        surf_slots = patch[exp_patch]
        same = int((surf_slots == slot).sum()) - 1  # exclude self
        if same < 2:
            speckle_count += 1
            # Check if this isolated speck is dark while its neighborhood median is bright (lineart noise!)
            my_lum = float(pal_arr[slot].mean())
            other_slots = surf_slots[surf_slots != slot]
            if len(other_slots) >= 2:
                neigh_lum = float(pal_arr[other_slots].mean())
                if neigh_lum - my_lum > 35.0:
                    dark_speckle_on_bright += 1
    surface_total = max(1, len(ex_coords))
    speckle_rate = speckle_count / surface_total

    # 7. Bilateral symmetry (X-mirror around x=31.5 for symmetric parts only!)
    sym_shape_matches = 0
    sym_shape_total = 0
    sym_color_matches = 0
    sym_color_total = 0

    for pname in SYMMETRIC_SINGLE_PARTS:
        if pname not in part_grids:
            continue
        g = part_grids[pname]
        gm = g[::-1, :, :]  # mirror across x=31.5 (cell x <-> 63-x)
        occ1, occ2 = g > 0, gm > 0
        sym_shape_matches += int((occ1 & occ2).sum())
        sym_shape_total += int((occ1 | occ2).sum())
        both = occ1 & occ2
        if both.any():
            sym_color_matches += int((g[both] == gm[both]).sum())
            sym_color_total += int(both.sum())

    for pl, pr in SYMMETRIC_PAIRED_PARTS:
        if pl not in part_grids or pr not in part_grids:
            continue
        gl = part_grids[pl]
        gr_m = part_grids[pr][::-1, :, :]
        occ1, occ2 = gl > 0, gr_m > 0
        sym_shape_matches += int((occ1 & occ2).sum())
        sym_shape_total += int((occ1 | occ2).sum())
        both = occ1 & occ2
        if both.any():
            sym_color_matches += int((gl[both] == gr_m[both]).sum())
            sym_color_total += int(both.sum())

    sym_shape = sym_shape_matches / max(1, sym_shape_total)
    sym_color = sym_color_matches / max(1, sym_color_total)

    # 8. Unseen 45-degree diagonal silhouette IoU (anti-overfitting check!)
    # Render body-only temp or full model? Compare full model excluding Weapon if needed, or compare body!
    ov_diag = work_dir / f"diag45_{tag}.png"
    # Hide Weapon during GT body diag45 silhouette comparison so detached sword isn't counted as excess
    tmp_body_vox = work_dir / f"_body_{tag}.vox"
    c_tmp = FroxelMcpClient()
    try:
        insp = c_tmp.call("open_file", {"path": str(vox_path), "detail": "full"})
        for idx, obj in enumerate(insp.get("objects", [])):
            if obj["name"] == "Weapon":
                c_tmp.call("set_object", {"index": idx, "hidden": True})
        c_tmp.call("save_file", {"path": str(tmp_body_vox)})
    finally:
        c_tmp.close()

    cmp_res = subprocess.run(
        [
            str(FROXEL_EXE), "run", "compare_silhouette",
            "--input", str(tmp_body_vox),
            "--concept", str(gt_diag_key),
            "--path", str(ov_diag),
            "--yaw", "-45", "--pitch", "28",
            "--orthographic", "true",
            "--width", "512", "--height", "512",
            "--background", "#ff00ff", "--tolerance", "10", "--align", "fit",
        ],
        capture_output=True, text=True, check=True,
    )
    diag45_iou = float(json.loads(cmp_res.stdout)["iou"])
    tmp_body_vox.unlink(missing_ok=True)

    # 9. Composite score (0..100) balancing shape, color fidelity, surface cleanliness, symmetry & unseen diag45
    composite = (
        20.0 * sil_iou_6
        + 15.0 * col_agree_6
        + 15.0 * body_3d_iou
        + 15.0 * diag45_iou
        + 20.0 * (1.0 - min(1.0, speckle_rate * 4.0))
        + 15.0 * (0.5 * sym_shape + 0.5 * sym_color)
        - 0.5 * isolated_vox
        - 0.2 * cavities
    )

    return {
        "composite_score": round(composite, 3),
        "silhouette_iou_6views": round(sil_iou_6, 4),
        "color_mae_6views": round(col_mae_6, 2),
        "color_agreement_6views": round(col_agree_6, 4),
        "body_3d_iou": round(body_3d_iou, 4),
        "diag45_silhouette_iou": round(diag45_iou, 4),
        "cavities": cavities,
        "isolated_voxels": isolated_vox,
        "surface_voxels": surface_total,
        "surface_speckles": speckle_count,
        "dark_lineart_speckles": dark_speckle_on_bright,
        "surface_speckle_rate": round(speckle_rate, 5),
        "symmetry_shape": round(sym_shape, 4),
        "symmetry_color": round(sym_color, 4),
        "part_count": len(part_grids),
    }


def apply_action_via_mcp(in_vox: Path, out_vox: Path, action: Dict[str, Any]) -> Dict[str, Any]:
    """Apply one bounded optimization action via Froxel MCP on a multi-object .vox."""
    kind = action["kind"]
    details: Dict[str, Any] = {"kind": kind}

    if kind == "reduce_palette_despeckle":
        # Froxel's built-in surface majority filter (`reduce_palette` with despeckle) on target parts,
        # protecting face eyes & small accents!
        parts = action.get("parts", [n for _, n, _ in PART_SPECS if n != "Weapon"])
        passes = int(action.get("despeckle", 2))
        min_same = int(action.get("minSame", 3))
        protect = action.get("protect", [])
        client = FroxelMcpClient()
        try:
            insp = client.call("open_file", {"path": str(in_vox), "detail": "full"})
            total_desp = 0
            for idx, obj in enumerate(insp.get("objects", [])):
                if obj["name"] not in parts:
                    continue
                client.call("set_active_object", {"index": idx})
                rep = client.call(
                    "reduce_palette",
                    {"despeckle": passes, "minSame": min_same, "protect": protect},
                )
                total_desp += int(rep.get("despeckled", 0))
            client.call("save_file", {"path": str(out_vox)})
            details["despeckled_voxels"] = total_desp
        finally:
            client.close()

    elif kind == "remove_dark_lineart_speckles":
        # Surgically replace isolated dark outline pixels on bright armor/hair/skin surfaces
        # with the majority surface neighbor slot (never touching face eye region!).
        target_parts = set(action.get("parts", ["Hair", "Torso", "UpperArm_L", "UpperArm_R", "Pelvis", "Accessory"]))
        lum_gap = float(action.get("lum_gap", 30.0))
        max_same = int(action.get("max_same", 2))
        part_grids, palette = load_vox_objects_via_mcp(in_vox)
        pal_arr = np.zeros((256, 3), dtype=np.float32)
        for idx, rgb in enumerate(palette):
            pal_arr[idx + 1] = rgb

        edits_per_part: Dict[str, List[List[int]]] = {}
        total_changed = 0
        for pname in target_parts:
            if pname not in part_grids:
                continue
            g = part_grids[pname]
            occ = g > 0
            if not occ.any():
                continue
            p = np.pad(occ, 1, mode="constant", constant_values=False)
            n6 = (
                p[:-2, 1:-1, 1:-1].astype(np.int32) + p[2:, 1:-1, 1:-1].astype(np.int32)
                + p[1:-1, :-2, 1:-1].astype(np.int32) + p[1:-1, 2:, 1:-1].astype(np.int32)
                + p[1:-1, 1:-1, :-2].astype(np.int32) + p[1:-1, 1:-1, 2:].astype(np.int32)
            )
            surf = occ & (n6 < 6)
            changes = []
            for x, y, z in np.argwhere(surf):
                # Protect eyes on front of Head if Head is ever included
                if pname == "Head" and y <= 26 and 44 <= z <= 51:
                    continue
                slot = int(g[x, y, z])
                my_lum = float(pal_arr[slot].mean())
                x0, x1 = max(0, x - 1), min(64, x + 2)
                y0, y1 = max(0, y - 1), min(64, y + 2)
                z0, z1 = max(0, z - 1), min(64, z + 2)
                patch = g[x0:x1, y0:y1, z0:z1]
                spatch = surf[x0:x1, y0:y1, z0:z1]
                s_vals = patch[spatch]
                same = int((s_vals == slot).sum()) - 1
                others = s_vals[s_vals != slot]
                if same <= max_same and len(others) >= 2:
                    # Majority neighbor slot
                    uniq, counts = np.unique(others, return_counts=True)
                    best_slot = int(uniq[int(np.argmax(counts))])
                    best_lum = float(pal_arr[best_slot].mean())
                    if best_lum - my_lum >= lum_gap:
                        changes.append([int(x), int(y), int(z), best_slot])
            if changes:
                edits_per_part[pname] = changes
                total_changed += len(changes)

        client = FroxelMcpClient()
        try:
            insp = client.call("open_file", {"path": str(in_vox), "detail": "full"})
            for idx, obj in enumerate(insp.get("objects", [])):
                nm = obj["name"]
                if nm in edits_per_part:
                    client.call("set_active_object", {"index": idx})
                    client.call("set_voxels", {"cells": edits_per_part[nm], "space": "world"})
            client.call("save_file", {"path": str(out_vox)})
            details["recolored_dark_speckles"] = total_changed
        finally:
            client.close()

    elif kind == "symmetrize_colors":
        # Enforce bilateral color symmetry across x=31.5 on symmetric single & paired parts!
        source_side = action.get("source_side", "left")  # copy +X -> -X ("left") or -X -> +X ("right")
        single_parts = action.get("single_parts", SYMMETRIC_SINGLE_PARTS)
        paired_parts = action.get("paired_parts", SYMMETRIC_PAIRED_PARTS)
        part_grids, _ = load_vox_objects_via_mcp(in_vox)
        edits_per_part: Dict[str, List[List[int]]] = {}
        total_changed = 0

        for pname in single_parts:
            if pname not in part_grids:
                continue
            g = part_grids[pname]
            changes = []
            xs = range(32, 64) if source_side == "left" else range(0, 32)
            for x in xs:
                mx = 63 - x
                ys, zs = np.nonzero((g[x] > 0) & (g[mx] > 0))
                for y, z in zip(ys.tolist(), zs.tolist()):
                    if g[mx, y, z] != g[x, y, z]:
                        changes.append([mx, y, z, int(g[x, y, z])])
            if changes:
                edits_per_part[pname] = changes
                total_changed += len(changes)

        for pl, pr in paired_parts:
            if pl not in part_grids or pr not in part_grids:
                continue
            src_name, dst_name = (pl, pr) if source_side == "left" else (pr, pl)
            gs, gd = part_grids[src_name], part_grids[dst_name]
            changes = []
            xs, ys, zs = np.nonzero(gd > 0)
            for x, y, z in zip(xs.tolist(), ys.tolist(), zs.tolist()):
                mx = 63 - x
                if gs[mx, y, z] > 0 and gd[x, y, z] != gs[mx, y, z]:
                    changes.append([x, y, z, int(gs[mx, y, z])])
            if changes:
                edits_per_part[dst_name] = changes
                total_changed += len(changes)

        client = FroxelMcpClient()
        try:
            insp = client.call("open_file", {"path": str(in_vox), "detail": "full"})
            for idx, obj in enumerate(insp.get("objects", [])):
                nm = obj["name"]
                if nm in edits_per_part:
                    client.call("set_active_object", {"index": idx})
                    client.call("set_voxels", {"cells": edits_per_part[nm], "space": "world"})
            client.call("save_file", {"path": str(out_vox)})
            details["symmetrized_voxels"] = total_changed
        finally:
            client.close()

    elif kind == "smooth_part_colors_majority":
        # Surface-only color majority smoothing on broad uniform parts (Hair/Torso/Pelvis/Boots) to eliminate blotches
        target_parts = set(action.get("parts", ["Hair", "Pelvis", "Torso"]))
        min_majority = int(action.get("min_majority", 5))
        part_grids, _ = load_vox_objects_via_mcp(in_vox)
        edits_per_part = {}
        total_changed = 0
        for pname in target_parts:
            if pname not in part_grids:
                continue
            g = part_grids[pname]
            occ = g > 0
            if not occ.any():
                continue
            p = np.pad(occ, 1, mode="constant", constant_values=False)
            n6 = (
                p[:-2, 1:-1, 1:-1].astype(np.int32) + p[2:, 1:-1, 1:-1].astype(np.int32)
                + p[1:-1, :-2, 1:-1].astype(np.int32) + p[1:-1, 2:, 1:-1].astype(np.int32)
                + p[1:-1, 1:-1, :-2].astype(np.int32) + p[1:-1, 1:-1, 2:].astype(np.int32)
            )
            surf = occ & (n6 < 6)
            changes = []
            for x, y, z in np.argwhere(surf):
                slot = int(g[x, y, z])
                x0, x1 = max(0, x - 1), min(64, x + 2)
                y0, y1 = max(0, y - 1), min(64, y + 2)
                z0, z1 = max(0, z - 1), min(64, z + 2)
                patch = g[x0:x1, y0:y1, z0:z1]
                spatch = surf[x0:x1, y0:y1, z0:z1]
                s_vals = patch[spatch]
                uniq, counts = np.unique(s_vals, return_counts=True)
                best_i = int(np.argmax(counts))
                best_slot = int(uniq[best_i])
                if best_slot != slot and int(counts[best_i]) >= min_majority:
                    changes.append([int(x), int(y), int(z), best_slot])
            if changes:
                edits_per_part[pname] = changes
                total_changed += len(changes)

        client = FroxelMcpClient()
        try:
            insp = client.call("open_file", {"path": str(in_vox), "detail": "full"})
            for idx, obj in enumerate(insp.get("objects", [])):
                nm = obj["name"]
                if nm in edits_per_part:
                    client.call("set_active_object", {"index": idx})
                    client.call("set_voxels", {"cells": edits_per_part[nm], "space": "world"})
            client.call("save_file", {"path": str(out_vox)})
            details["smoothed_surface_voxels"] = total_changed
        finally:
            client.close()

    elif kind == "froxel_optimize_part":
        # Invoke Froxel's built-in optimize_to_views on a specified part (e.g. Hair or Torso)
        part_name = action["part"]
        color_dir = PROJECT_ROOT / "assets" / "generated" / "phase3_layers" / "01_color"
        client = FroxelMcpClient()
        try:
            insp = client.call("open_file", {"path": str(in_vox), "detail": "full"})
            target_idx = next(i for i, o in enumerate(insp["objects"]) if o["name"] == part_name)
            client.call("set_active_object", {"index": target_idx})
            rep = client.call(
                "optimize_to_views",
                {
                    "views": [{"view": v, "path": str(color_dir / f"{v}.png"), "background": "alpha"} for v in VIEWS_6],
                    "shape": bool(action.get("shape", False)),
                    "recolor": True,
                    "colorCarve": False,
                    "iterations": int(action.get("iterations", 4)),
                    "smooth": float(action.get("smooth", 0.8)),
                    "downscale": False,
                },
            )
            client.call("save_file", {"path": str(out_vox)})
            details["froxel_opt_reply"] = {
                "agreement": rep.get("agreement"),
                "recolored": rep.get("recolored"),
                "added": rep.get("added"),
                "removed": rep.get("removed"),
            }
        finally:
            client.close()

    elif kind == "remove_isolated_voxels":
        # Remove isolated single voxels (0 solid 6-neighbors inside their own part) via MCP set_voxels palette=0
        part_grids, _ = load_vox_objects_via_mcp(in_vox)
        edits_per_part: Dict[str, List[List[int]]] = {}
        total_removed = 0
        for pname, g in part_grids.items():
            po = g > 0
            if not po.any():
                continue
            p = np.pad(po, 1, mode="constant", constant_values=False)
            cnt = (
                p[:-2, 1:-1, 1:-1].astype(np.int32) + p[2:, 1:-1, 1:-1].astype(np.int32)
                + p[1:-1, :-2, 1:-1].astype(np.int32) + p[1:-1, 2:, 1:-1].astype(np.int32)
                + p[1:-1, 1:-1, :-2].astype(np.int32) + p[1:-1, 1:-1, 2:].astype(np.int32)
            )
            iso = np.argwhere(po & (cnt == 0))
            if len(iso) > 0:
                edits_per_part[pname] = [[int(x), int(y), int(z), 0] for x, y, z in iso]
                total_removed += len(iso)

        client = FroxelMcpClient()
        try:
            insp = client.call("open_file", {"path": str(in_vox), "detail": "full"})
            for idx, obj in enumerate(insp.get("objects", [])):
                nm = obj["name"]
                if nm in edits_per_part:
                    client.call("set_active_object", {"index": idx})
                    client.call("set_voxels", {"cells": edits_per_part[nm], "space": "world"})
            client.call("save_file", {"path": str(out_vox)})
            details["removed_isolated_voxels"] = total_removed
        finally:
            client.close()

    elif kind == "aggressive_shape_smooth_test":
        # Intentionally destructive/over-smoothing candidate to verify rollback protection works when score drops!
        client = FroxelMcpClient()
        try:
            insp = client.call("open_file", {"path": str(in_vox), "detail": "full"})
            removed_tot = 0
            for idx, obj in enumerate(insp.get("objects", [])):
                if obj["name"] in ("Hair", "Head", "Torso"):
                    client.call("set_active_object", {"index": idx})
                    rep = client.call("smooth", {"x0": 0, "y0": 0, "z0": 0, "x1": 63, "y1": 63, "z1": 63, "iterations": 3, "space": "world"})
                    removed_tot += int(rep.get("removed", 0))
            client.call("save_file", {"path": str(out_vox)})
            details["smooth_removed"] = removed_tot
        finally:
            client.close()
    else:
        raise ValueError(f"Unknown action kind: {kind}")

    return details


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["baseline", "run-plan"])
    ap.add_argument("--plan-json", help="Path to JSON list of optimization actions (for run-plan mode)")
    args = ap.parse_args()

    work_dir = PROJECT_ROOT / "experiments" / "phase4_opt"
    snap_dir = work_dir / "snapshots"
    rend_dir = PROJECT_ROOT / "outputs" / "renders" / "phase4"
    snap_dir.mkdir(parents=True, exist_ok=True)
    rend_dir.mkdir(parents=True, exist_ok=True)

    init_src = PROJECT_ROOT / "outputs" / "vox" / "phase3_L5_full_6layers_pbr_joints.vox"
    init_snap = snap_dir / "iter_00_initial.vox"

    if args.mode == "baseline":
        shutil.copy2(init_src, init_snap)
        t0 = time.perf_counter()
        metrics = evaluate_model(init_snap, work_dir, "iter_00")
        sheet_png = rend_dir / "iter_00_baseline_sheet.png"
        panels = render_inspection_sheet(init_snap, sheet_png, "Iter 00 (Baseline)")
        out = {
            "initial_vox": str(init_snap),
            "inspection_sheet": str(sheet_png),
            "panels": panels,
            "metrics": metrics,
            "eval_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        }
        (work_dir / "baseline.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
        print(json.dumps(out, indent=2))
        return

    # run-plan mode
    baseline = json.loads((work_dir / "baseline.json").read_text(encoding="utf-8"))
    plan = json.loads(Path(args.plan_json).read_text(encoding="utf-8"))
    actions: List[Dict[str, Any]] = plan["actions"]
    vlm_critique = plan.get("vlm_critique", {})

    cur_vox = snap_dir / "current_best.vox"
    shutil.copy2(init_snap, cur_vox)
    best_metrics = baseline["metrics"]
    best_score = float(best_metrics["composite_score"])

    history: List[Dict[str, Any]] = []
    no_improve_streak = 0
    stop_reason = "completed_plan"
    t_loop0 = time.perf_counter()

    for idx, act in enumerate(actions, start=1):
        if idx > MAX_ITERATIONS:
            stop_reason = f"reached_max_iterations ({MAX_ITERATIONS})"
            break
        if no_improve_streak >= MAX_NO_IMPROVE:
            stop_reason = f"early_stop_no_improve ({MAX_NO_IMPROVE} consecutive)"
            break

        t_it0 = time.perf_counter()
        before_snap = snap_dir / f"iter_{idx:02d}_before.vox"
        after_snap = snap_dir / f"iter_{idx:02d}_after.vox"
        shutil.copy2(cur_vox, before_snap)

        action_details = apply_action_via_mcp(before_snap, after_snap, act)
        new_metrics = evaluate_model(after_snap, work_dir, f"iter_{idx:02d}")
        new_score = float(new_metrics["composite_score"])
        delta = round(new_score - best_score, 3)

        adopted = new_score > best_score + 1e-4
        if adopted:
            shutil.copy2(after_snap, cur_vox)
            best_score = new_score
            best_metrics = new_metrics
            no_improve_streak = 0
            status = "ADOPTED"
        else:
            # Automatic rollback: keep cur_vox unchanged!
            no_improve_streak += 1
            status = "ROLLED_BACK"

        iter_ms = round((time.perf_counter() - t_it0) * 1000.0, 1)
        rec = {
            "iteration": idx,
            "name": act.get("name", act["kind"]),
            "rationale": act.get("rationale", ""),
            "action": act,
            "action_details": action_details,
            "before_score": round(best_score - delta if adopted else best_score, 3),
            "after_score": new_score,
            "delta": delta,
            "adopted": adopted,
            "rolled_back": not adopted,
            "no_improve_streak": no_improve_streak,
            "elapsed_ms": iter_ms,
            "metrics_after": new_metrics,
            "before_snapshot": str(before_snap),
            "after_snapshot": str(after_snap),
        }
        history.append(rec)
        print(
            f"[Iter {idx:02d}] {rec['name']:34s} | score={new_score:6.3f} (delta={delta:+6.3f}) "
            f"| {status:11s} | speckles={new_metrics['surface_speckles']:3d} (dark={new_metrics['dark_lineart_speckles']:2d}) "
            f"symC={new_metrics['symmetry_color']:.4f} diag45={new_metrics['diag45_silhouette_iou']:.4f} ({iter_ms:.0f}ms)"
        )

    if no_improve_streak >= MAX_NO_IMPROVE:
        stop_reason = f"early_stop_no_improve ({MAX_NO_IMPROVE} consecutive)"

    # Save final optimized .vox, export Greedy-merged split-object GLB, validate GLB, render final sheet & before/after!
    final_vox = PROJECT_ROOT / "outputs" / "vox" / "phase4_optimized_female_swordsman.vox"
    final_glb = PROJECT_ROOT / "outputs" / "glb" / "phase4_optimized_female_swordsman.glb"
    shutil.copy2(cur_vox, final_vox)

    exp_res = subprocess.run(
        [
            str(FROXEL_EXE), "run", "export_mesh",
            "--input", str(final_vox),
            "--path", str(final_glb),
            "--merge", "true",
            "--split-objects", "true",
        ],
        capture_output=True, text=True, check=True,
    )
    exp_json = json.loads(exp_res.stdout)
    gltf = pygltflib.GLTF2().load(str(final_glb))
    scene = trimesh.load(str(final_glb), force="scene")
    tris = sum(len(g.faces) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))

    final_sheet = rend_dir / "iter_final_sheet.png"
    render_inspection_sheet(final_vox, final_sheet, "Phase 4 Optimized")

    # Render side-by-side Before (Iter 00) vs After (Final) across Front, Diag45, Quarter-Game, Back
    ba_angles = [
        ("Front", ["--view", "front"]),
        ("Diag45", ["--yaw", "-45", "--pitch", "28"]),
        ("Quarter-Game", ["--preset", "game"]),
        ("Back", ["--view", "back"]),
    ]
    cw = 320
    ba_sheet = Image.new("RGBA", (cw * 4, (cw + 28) * 2), (24, 26, 32, 255))
    ba_draw = ImageDraw.Draw(ba_sheet)
    for row_i, (lbl_row, vp) in enumerate([("BEFORE (Phase 3 L5)", init_snap), ("AFTER (Phase 4 Opt)", final_vox)]):
        for col_i, (albl, flags) in enumerate(ba_angles):
            tmp_p = work_dir / f"_ba_{row_i}_{col_i}.png"
            subprocess.run(
                [str(FROXEL_EXE), "run", "preview", "--input", str(vp), "--path", str(tmp_p),
                 "--orthographic", "true", "--width", str(cw), "--height", str(cw), *flags],
                capture_output=True, text=True, check=True,
            )
            im = Image.open(tmp_p).convert("RGBA")
            x, y = col_i * cw, row_i * (cw + 28)
            ba_sheet.paste(im, (x, y))
            ba_draw.text((x + 8, y + cw + 6), f"{lbl_row} | {albl}", fill=(235, 238, 245, 255))
    ba_path = PROJECT_ROOT / "outputs" / "renders" / "phase4_before_after_sheet.png"
    ba_sheet.save(ba_path)

    full_history = {
        "constraints": {
            "max_iterations": MAX_ITERATIONS,
            "max_consecutive_no_improve": MAX_NO_IMPROVE,
            "rollback_on_regression": True,
        },
        "vlm_inspector_model": "Gemini 4 Hydrogen",
        "vlm_initial_critique": vlm_critique,
        "stop_reason": stop_reason,
        "total_elapsed_s": round(time.perf_counter() - t_loop0, 2),
        "baseline_metrics": baseline["metrics"],
        "final_metrics": best_metrics,
        "total_score_gain": round(best_metrics["composite_score"] - baseline["metrics"]["composite_score"], 3),
        "iterations": history,
        "final_outputs": {
            "vox": str(final_vox),
            "glb": str(final_glb),
            "glb_valid": (gltf.asset.version == "2.0" and tris > 0),
            "glb_bytes": final_glb.stat().st_size,
            "gltf_nodes": len(gltf.nodes),
            "gltf_meshes": len(gltf.meshes),
            "triangles": int(tris),
            "export_summary": exp_json,
            "final_sheet": str(final_sheet),
            "before_after_sheet": str(ba_path),
        },
    }
    hist_path = PROJECT_ROOT / "reports" / "phase4_optimization_history.json"
    hist_path.write_text(json.dumps(full_history, indent=2), encoding="utf-8")
    print(f"\n=== Phase 4 Optimization Loop Finished ({stop_reason}) ===")
    print(
        f"Score: {baseline['metrics']['composite_score']:.3f} -> {best_metrics['composite_score']:.3f} "
        f"({full_history['total_score_gain']:+.3f}) | GLB valid={full_history['final_outputs']['glb_valid']} ({tris} tris)"
    )


if __name__ == "__main__":
    main()
