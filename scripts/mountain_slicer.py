"""Multi-Tile SRPG Mountain Range Sculptor & Seamless Grid-Tile Slicer Pipeline.

Sculpts a continuous multi-cell voxel mountain range (peaks, connecting ridges,
rock strata, alpine moss, snow caps, and optional flat walkable overlook plateaus)
from a JSON recipe (e.g. configs/mountain_range_example.json), then slices it into
exact 1.0m x 1.0m SRPG grid tiles with seamless edges, Khronos 0-error validation,
and synchronized SRPG gameplay metadata (walkable / elevation / blocks_los / cover).

Optionally also exports a single merged landmark GLB for ultra-low draw-call backdrops.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import PROJECT_ROOT
from srpg_terrain_builder import (
    C,
    _hash3,
    export_static_voxel_glb,
    make_srpg_palette,
)


def _value_noise_2d(x: float, y: float, seed: int) -> float:
    """Smooth deterministic 2D value noise in [-1, +1] for organic rock strata & ridges."""
    ix, iy = int(math.floor(x)), int(math.floor(y))
    fx, fy = x - ix, y - iy
    # Smoothstep
    ux = fx * fx * (3.0 - 2.0 * fx)
    uy = fy * fy * (3.0 - 2.0 * fy)

    def _v(px: int, py: int) -> float:
        return (_hash3(px, py, 11, seed) / 32767.5) - 1.0

    v00 = _v(ix, iy)
    v10 = _v(ix + 1, iy)
    v01 = _v(ix, iy + 1)
    v11 = _v(ix + 1, iy + 1)
    nx0 = v00 + (v10 - v00) * ux
    nx1 = v01 + (v11 - v01) * ux
    return nx0 + (nx1 - nx0) * uy


def _fbm_2d(x: float, y: float, seed: int, octaves: int = 3) -> float:
    val = 0.0
    amp = 0.55
    freq = 1.0
    for i in range(octaves):
        val += amp * _value_noise_2d(x * freq, y * freq, seed + i * 97)
        freq *= 2.05
        amp *= 0.48
    return val


def _dist_point_to_segment(px: float, pz: float, ax: float, az: float, bx: float, bz: float) -> Tuple[float, float]:
    """Return (distance, t in [0,1]) from point (px, pz) to segment A->B."""
    dx, dz = bx - ax, bz - az
    len2 = dx * dx + dz * dz
    if len2 < 1e-8:
        return math.hypot(px - ax, pz - az), 0.0
    t = max(0.0, min(1.0, ((px - ax) * dx + (pz - az) * dz) / len2))
    cx, cz = ax + t * dx, az + t * dz
    return math.hypot(px - cx, pz - cz), t


def sculpt_mountain_range(cfg: Dict[str, Any]) -> Tuple[np.ndarray, Dict[Tuple[int, int], Dict[str, Any]]]:
    """Sculpt the continuous multi-tile mountain range in Froxel voxel space (W, D, H).

    Grid coordinate mapping:
      - Map cell (col, row) has col in [0..cols-1] (+X East), row in [0..rows-1] (+Z South).
      - Froxel voxel space: vx = col*T + lx, vy = (rows - 1 - row)*T + ly (vy increases North = -Z!).
      - Base ground surface (h0) sits at z = base_skirt_steps * step_vox (Y = 0.000m).
    """
    cols = int(cfg["grid_cols"])
    rows = int(cfg["grid_rows"])
    T = int(cfg.get("tile_vox", 24))
    S = int(cfg.get("step_vox", T // 2))
    seed = int(cfg.get("seed", 42))
    base_steps = int(cfg.get("base_skirt_steps", 1))
    snow_line_steps = float(cfg.get("snow_line_steps", 2.55))
    peaks = cfg.get("peaks", [])
    ridges = cfg.get("ridges", [])
    plateaus = cfg.get("walkable_plateaus", [])

    plateau_map: Dict[Tuple[int, int], Dict[str, Any]] = {
        (int(p["col"]), int(p["row"])): p for p in plateaus
    }

    W = cols * T
    D = rows * T
    base_z = base_steps * S

    # Compute continuous elevation field in steps above ground (h0 = 0.0)
    height_steps = np.zeros((W, D), dtype=np.float32)

    for vx in range(W):
        gx = (vx + 0.5) / float(T)  # continuous map X in [0..cols]
        for vy in range(D):
            # Map Z (row): vy=D-1 is North (gz=0), vy=0 is South (gz=rows)
            gz = rows - (vy + 0.5) / float(T)

            h_val = 0.0
            # 1) Peak contributions with sculpted rock-ridge fluting!
            for pidx, pk in enumerate(peaks):
                dx = (gx - float(pk["gx"])) / max(0.25, float(pk.get("radius_x", 1.2)))
                dz = (gz - float(pk["gz"])) / max(0.25, float(pk.get("radius_z", 1.2)))
                r = math.hypot(dx, dz)
                ang = math.atan2(dz, dx)
                # Craggy alpine ridge flutes radiating from peak summit
                flute = 0.14 * math.cos(5.0 * ang + pidx * 1.7) + 0.08 * math.sin(3.0 * ang - pidx * 0.9)
                r_eff = max(0.0, r * (1.0 - flute))
                if r_eff < 1.0:
                    sharp = float(pk.get("sharpness", 1.3))
                    pk_h = float(pk["height_steps"]) * ((1.0 - r_eff) ** sharp)
                    if pk_h > h_val:
                        h_val = pk_h

            # 2) Connecting ridge contributions (creates natural mountain passes / cols!)
            for rd in ridges:
                ax, az = float(rd["from"][0]), float(rd["from"][1])
                bx, bz = float(rd["to"][0]), float(rd["to"][1])
                dist, t = _dist_point_to_segment(gx, gz, ax, az, bx, bz)
                rw = max(0.2, float(rd.get("width", 0.65)))
                if dist < rw:
                    # Slight saddle dip in the middle of the ridge
                    sag = 1.0 - 0.16 * math.sin(math.pi * t)
                    rd_h = float(rd["height_steps"]) * sag * ((1.0 - dist / rw) ** 1.15)
                    if rd_h > h_val:
                        h_val = rd_h

            # 3) Organic rocky surface relief & stepped geological terracing
            if h_val > 0.12:
                n_val = _fbm_2d(gx * 2.2, gz * 2.2, seed=seed, octaves=3)
                h_val = max(0.0, h_val + n_val * 0.28 * min(1.0, h_val))
                # Subtle terraced strata shelf feel (classic tactics RPG cliffs!)
                terraced = math.floor(h_val * 2.0) * 0.5 + (h_val * 2.0 - math.floor(h_val * 2.0)) ** 1.45 * 0.5
                h_val = 0.65 * h_val + 0.35 * terraced

            # 4) Smoothly taper outer border of range down to ground level (h=0) where no plateau sits
            #    so mountain skirts meet neighboring flat grass tiles seamlessly!
            edge_margin = 0.18
            edge_dist = min(gx, cols - gx, gz, rows - gz)
            if edge_dist < edge_margin:
                col_i = min(cols - 1, max(0, int(math.floor(gx))))
                row_i = min(rows - 1, max(0, int(math.floor(gz))))
                if (col_i, row_i) not in plateau_map:
                    t_edge = max(0.0, edge_dist / edge_margin)
                    h_val *= (t_edge * t_edge * (3.0 - 2.0 * t_edge))

            height_steps[vx, vy] = h_val

    # 5) Carve flat walkable high-ground overlook plateaus with smooth ramps/cliffs around them!
    for (pcol, prow), pcfg in plateau_map.items():
        pelev = float(pcfg.get("elevation_steps", 1.0))
        x0, x1 = pcol * T, (pcol + 1) * T
        y0, y1 = (rows - 1 - prow) * T, (rows - prow) * T
        # Flatten the interior of the plateau cell strictly to pelev!
        height_steps[x0:x1, y0:y1] = pelev

    max_h_vox = int(math.ceil(float(height_steps.max()) * S)) + base_z + 2
    grid = np.zeros((W, D, max_h_vox), dtype=np.uint8)

    # 6) Fill voxel volume with geological strata, alpine moss, grass foothills & crisp snow caps!
    for vx in range(W):
        col_i = vx // T
        for vy in range(D):
            row_i = rows - 1 - (vy // T)
            h_s = float(height_steps[vx, vy])
            top_z = base_z + int(round(h_s * S))
            top_z = max(base_z, min(max_h_vox - 1, top_z))
            is_plateau = (col_i, row_i) in plateau_map
            plat_surface = plateau_map[(col_i, row_i)].get("surface", "meadow") if is_plateau else None

            # Base ground skirt (0 .. base_z-1) matches standard SRPG ground tiles seamlessly!
            for z in range(base_z):
                h = _hash3(vx, vy, z, seed + 1)
                if z < base_z // 4:
                    grid[vx, vy, z] = C["dirt_deep"] if (h % 3 != 0) else C["dirt_dk"]
                elif z < base_z - 1:
                    grid[vx, vy, z] = C["dirt_dk"] if (h % 4 == 0) else C["dirt_mid"]
                else:
                    # Grass foothill crust if flat (h_s < 0.08), rock footing if cliff rises above
                    if h_s < 0.08:
                        grid[vx, vy, z] = C["grass_hi"] if (h % 6 == 0) else (C["grass_dk"] if h % 7 == 0 else C["grass_mid"])
                    else:
                        grid[vx, vy, z] = C["mtn_dk"]

            if top_z <= base_z:
                continue

            # Rock mountain body above base_z
            n_snow = _value_noise_2d(vx * 0.12, vy * 0.12, seed + 55) * 0.22
            local_snow_z = base_z + int(round((snow_line_steps + n_snow) * S))

            for z in range(base_z, top_z):
                h = _hash3(vx, vy, z, seed + 23)
                is_top = (z == top_z - 1)
                is_subtop = (z >= top_z - 2)

                if is_plateau:
                    # Walkable plateau top surface (meadow or citadel stone) + stone cliff walls!
                    if is_top:
                        if plat_surface == "stone":
                            lx, ly = vx % T, vy % T
                            blk = max(4, T // 3)
                            if lx in (0, T - 1) or ly in (0, T - 1) or lx % blk == 0 or ly % blk == 0:
                                grid[vx, vy, z] = C["stone_dk"]
                            else:
                                grid[vx, vy, z] = C["stone_hi"] if (h % 5 == 0) else C["stone_warm"]
                        else:
                            grid[vx, vy, z] = C["meadow_hi"] if (h % 5 == 0) else (C["meadow_dk"] if h % 7 == 0 else C["meadow_mid"])
                    elif is_subtop and plat_surface != "stone":
                        grid[vx, vy, z] = C["meadow_dk"]
                    else:
                        grid[vx, vy, z] = C["mtn_dk"] if ((z // 3 + (h % 3)) % 2 == 0) else C["mtn_mid"]
                    continue

                # Natural alpine mountain strata & snow cap!
                if z >= local_snow_z and (is_subtop or z >= local_snow_z + 2):
                    grid[vx, vy, z] = C["snow_hi"] if (is_top or h % 3 != 0) else C["snow_sh"]
                elif is_top and z < base_z + int(round(1.15 * S)):
                    # Mossy alpine meadow ledges along lower mountain slopes
                    grid[vx, vy, z] = C["mtn_moss"] if (h % 4 != 0) else C["grass_dk"]
                else:
                    # Layered sedimentary/granite rock strata bands!
                    band = (z + int(round(_value_noise_2d(vx * 0.08, vy * 0.08, seed + 77) * 2.5))) // max(3, S // 3)
                    bmod = band % 4
                    if is_top:
                        grid[vx, vy, z] = C["mtn_hi"] if (h % 3 != 0) else C["mtn_mid"]
                    elif bmod == 0:
                        grid[vx, vy, z] = C["mtn_deep"] if (h % 3 != 0) else C["mtn_dk"]
                    elif bmod == 1:
                        grid[vx, vy, z] = C["mtn_dk"] if (h % 4 != 0) else C["mtn_mid"]
                    elif bmod == 2:
                        grid[vx, vy, z] = C["mtn_mid"] if (h % 5 != 0) else C["mtn_hi"]
                    else:
                        grid[vx, vy, z] = C["mtn_dk"] if (h % 3 == 0) else C["mtn_mid"]

    # Compute per-cell tactical metadata directly from sculpted heights
    cell_meta: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for row in range(rows):
        for col in range(cols):
            x0, x1 = col * T, (col + 1) * T
            y0, y1 = (rows - 1 - row) * T, (rows - row) * T
            sub_h = height_steps[x0:x1, y0:y1]
            max_s = float(sub_h.max())
            mean_s = float(sub_h.mean())
            is_plat = (col, row) in plateau_map
            if is_plat:
                elev = int(plateau_map[(col, row)].get("elevation_steps", 1))
                cell_meta[(col, row)] = {
                    "col": col,
                    "row": row,
                    "role": "mountain_plateau",
                    "walkable": True,
                    "elevation_steps": elev,
                    "walk_surface_y_m": round(elev * 0.5, 3),
                    "max_height_steps": round(max_s, 2),
                    "blocks_los": False,
                    "cover": "high_ground",
                }
            else:
                walkable = (max_s < 0.35)
                cell_meta[(col, row)] = {
                    "col": col,
                    "row": row,
                    "role": "mountain_foothill" if walkable else ("mountain_peak" if max_s >= 2.2 else "mountain_slope"),
                    "walkable": walkable,
                    "elevation_steps": 0 if walkable else int(round(mean_s)),
                    "walk_surface_y_m": 0.0 if walkable else None,
                    "max_height_steps": round(max_s, 2),
                    "blocks_los": max_s >= 1.3,
                    "cover": "full" if max_s >= 1.3 else ("half" if max_s >= 0.4 else "none"),
                }

    return grid, cell_meta


def build_mountain_range_assets(
    config_path: Path,
    out_dir: Path,
    export_merged: bool = True,
) -> Dict[str, Any]:
    """Run full multi-tile mountain sculpt -> per-tile seamless slicing -> Khronos validation -> manifest."""
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    range_id = cfg.get("range_id", config_path.stem)
    cols = int(cfg["grid_cols"])
    rows = int(cfg["grid_rows"])
    T = int(cfg.get("tile_vox", 24))
    S = int(cfg.get("step_vox", T // 2))
    base_z = float(int(cfg.get("base_skirt_steps", 1)) * S)

    vox_dir = out_dir / "vox"
    glb_dir = out_dir / "glb"
    vox_dir.mkdir(parents=True, exist_ok=True)
    glb_dir.mkdir(parents=True, exist_ok=True)

    pal = make_srpg_palette()
    full_grid, cell_meta = sculpt_mountain_range(cfg)

    print(f"=== Mountain Slicer: '{range_id}' ({cols}x{rows} tiles @ {T}vox/tile, full grid={full_grid.shape}) ===")
    tile_entries: List[Dict[str, Any]] = []
    total_tris = 0

    for row in range(rows):
        for col in range(cols):
            x0, x1 = col * T, (col + 1) * T
            y0, y1 = (rows - 1 - row) * T, (rows - row) * T
            sub = full_grid[x0:x1, y0:y1, :].copy()
            # Trim empty top Z layers for fast compact export
            nz = np.nonzero(sub)
            z_max = int(nz[2].max()) + 1 if len(nz[2]) else int(base_z)
            sub = sub[:, :, :z_max]

            tid = f"{range_id}_r{row}_c{col}"
            vox_p = vox_dir / f"{tid}.vox"
            glb_p = glb_dir / f"{tid}.glb"

            deep = export_static_voxel_glb(
                sub,
                pal,
                vox_p,
                glb_p,
                tile_vox=T,
                top_z_vox=base_z,
                center_vox_xy=(0.5 * T, 0.5 * T),
            )
            total_tris += deep["triangles"]
            cinfo = cell_meta[(col, row)]
            print(
                f"  ({col},{row}) {tid:26s} | {cinfo['role']:17s} | walk={str(cinfo['walkable']):5s} "
                f"| maxH={cinfo['max_height_steps']:4.2f}st | tris={deep['triangles']:4d} | GLB={deep['glb_bytes']/1024:5.1f}KB "
                f"| Khronos={deep['khronos_errors']}e/{deep['khronos_warnings']}w"
            )
            tile_entries.append({
                "id": tid,
                "glb": f"glb/{tid}.glb",
                "vox": f"vox/{tid}.vox",
                "triangles": deep["triangles"],
                "vertices": deep["vertices"],
                "draw_calls": deep["draw_calls"],
                "glb_bytes": deep["glb_bytes"],
                "world_min": deep["world_min"],
                "world_max": deep["world_max"],
                "khronos_errors": deep["khronos_errors"],
                "khronos_warnings": deep["khronos_warnings"],
                **cinfo,
            })

    merged_info = None
    if export_merged:
        nz = np.nonzero(full_grid)
        z_max = int(nz[2].max()) + 1 if len(nz[2]) else int(base_z)
        merged_vox = vox_dir / f"{range_id}_merged.vox"
        merged_glb = glb_dir / f"{range_id}_merged.glb"
        mdeep = export_static_voxel_glb(
            full_grid[:, :, :z_max],
            pal,
            merged_vox,
            merged_glb,
            tile_vox=T,
            top_z_vox=base_z,
            center_vox_xy=(0.5 * cols * T, 0.5 * rows * T),
        )
        merged_info = {
            "id": f"{range_id}_merged",
            "glb": f"glb/{range_id}_merged.glb",
            "triangles": mdeep["triangles"],
            "vertices": mdeep["vertices"],
            "draw_calls": mdeep["draw_calls"],
            "glb_bytes": mdeep["glb_bytes"],
            "world_min": mdeep["world_min"],
            "world_max": mdeep["world_max"],
            "khronos_errors": mdeep["khronos_errors"],
            "khronos_warnings": mdeep["khronos_warnings"],
        }
        print(
            f"  [MERGED] {range_id}_merged | tris={mdeep['triangles']} (vs {total_tris} sliced) "
            f"| DC={mdeep['draw_calls']} | GLB={mdeep['glb_bytes']/1024:.1f}KB | Khronos={mdeep['khronos_errors']}e/{mdeep['khronos_warnings']}w"
        )

    manifest = {
        "schema_version": "1.0",
        "range_id": range_id,
        "grid_cols": cols,
        "grid_rows": rows,
        "tile_vox": T,
        "step_vox": S,
        "tile_size_m": 1.0,
        "step_height_m": 0.5,
        "placement_rule": "Place slice (col, row) at world (origin_x + col*1.0, origin_y, origin_z + row*1.0) with rotY=0.",
        "merged_landmark": merged_info,
        "tiles": tile_entries,
    }
    (out_dir / f"{range_id}_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Sculpt and slice a multi-tile SRPG voxel mountain range.")
    ap.add_argument("--config", type=Path, default=PROJECT_ROOT / "configs" / "mountain_range_example.json")
    ap.add_argument("--out", type=Path, default=PROJECT_ROOT / "outputs" / "srpg_mountain")
    ap.add_argument("--no-merged", action="store_true", help="Skip merged full-range landmark GLB export")
    args = ap.parse_args()
    build_mountain_range_assets(args.config.resolve(), args.out.resolve(), export_merged=not args.no_merged)


if __name__ == "__main__":
    main()
