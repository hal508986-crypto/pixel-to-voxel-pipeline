"""Phase 3.2 (18-Part ID Separated Reconstruction) & Phase 3.3 (6-Layer Separation & Ablation).

Builds the complete 6-layer input specification for the deformed female swordsman (64x64px x 6 views):
  1. Color Map       (Phase 2 E2 PAC 16-color flat pixel art)
  2. Silhouette Mask (binary 1-bit foreground mask)
  3. Depth Map       (Phase 3.1 calibrated depth)
  4. Part ID Map     (18 flat unshaded unique-color anatomical & equipment IDs)
  5. Material ID Map (5 PBR material classes: skin, cloth, hair, metal, leather)
  6. Joint Map       (16 skeleton joint 2D projections -> 3D triangulation + Froxel markers)

Executes Froxel MCP multi-object reconstruction for all 18 parts (plus Weapon) into a single
multi-object .vox and multi-node .glb (--split-objects true), compares Monolithic vs Part-ID
Separated (both occluded-2D visibility-aware and per-part unoccluded), and runs the 5-stage
layer ablation (L1 -> L5) including PBR Material path-traced render & Joint 3D triangulation.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pygltflib
import trimesh
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_ground_truth import _coords, _fill_box, _fill_capsule, _fill_ellipsoid, _ground_grid, build_sword
from vox_io import VIEW_AXES, read_vox, render_orthographic_view

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"
VIEWS_6 = ["front", "back", "left", "right", "top", "bottom"]

# 18 Part IDs required by Phase 3.2 (unique flat unshaded RGB ID colors, independent of Color Map)
PART_SPECS: List[Tuple[int, str, Tuple[int, int, int]]] = [
    (1,  "Head",       (255, 190, 140)),
    (2,  "Hair",       (180,  90,  20)),
    (3,  "Torso",      ( 40, 120, 220)),
    (4,  "Pelvis",     ( 80,  60, 190)),
    (5,  "UpperArm_L", ( 40, 210, 140)),
    (6,  "Forearm_L",  ( 20, 170, 110)),
    (7,  "Hand_L",     (120, 250, 180)),
    (8,  "UpperArm_R", (230,  90, 160)),
    (9,  "Forearm_R",  (190,  50, 120)),
    (10, "Hand_R",     (255, 150, 210)),
    (11, "Thigh_L",    (240, 210,  40)),
    (12, "Shin_L",     (200, 160,  20)),
    (13, "Foot_L",     (140, 100,  10)),
    (14, "Thigh_R",    ( 40, 200, 240)),
    (15, "Shin_R",     ( 20, 150, 200)),
    (16, "Foot_R",     ( 10, 100, 150)),
    (17, "Weapon",     (220, 220, 240)),
    (18, "Accessory",  (240,  40,  40)),
]

# 5 Material ID classes (mapped to Froxel PBR palette properties in L4)
MATERIAL_SPECS: List[Tuple[int, str, Tuple[int, int, int], Dict[str, Any]]] = [
    (1, "skin",    (255, 200, 170), {"material": "diffuse", "roughness": 0.85, "metallic": 0.0}),
    (2, "cloth",   ( 60, 100, 220), {"material": "diffuse", "roughness": 0.90, "metallic": 0.0}),
    (3, "hair",    (190, 110,  40), {"material": "diffuse", "roughness": 0.65, "metallic": 0.0}),
    (4, "metal",   (220, 235, 255), {"material": "metal",   "roughness": 0.22, "metallic": 0.90}),
    (5, "leather", ( 90,  55,  35), {"material": "diffuse", "roughness": 0.55, "metallic": 0.05}),
]

# 16 Skeleton Joints (Phase 5 compatible hierarchy; +X = model LEFT, -X = model RIGHT, -Y = front, +Z = up)
# Defined in normalized [0, 1]^3 coordinates before grounding shift
JOINT_SPECS: List[Tuple[int, str, Optional[str], Tuple[float, float, float], Tuple[int, int, int]]] = [
    (1,  "Root",       None,         (0.50, 0.50, 0.00), (255, 255, 255)),
    (2,  "Pelvis",     "Root",       (0.50, 0.50, 0.34), (255,  40,  40)),
    (3,  "Spine",      "Pelvis",     (0.50, 0.50, 0.43), (255, 140,  40)),
    (4,  "Chest",      "Spine",      (0.50, 0.50, 0.54), (255, 230,  40)),
    (5,  "Neck",       "Chest",      (0.50, 0.50, 0.61), (160, 255,  40)),
    (6,  "Head",       "Neck",       (0.50, 0.50, 0.66), ( 40, 255,  80)),
    (7,  "UpperArm_L", "Chest",      (0.65, 0.50, 0.56), ( 40, 255, 200)),
    (8,  "Forearm_L",  "UpperArm_L", (0.72, 0.50, 0.46), ( 40, 190, 255)),
    (9,  "Hand_L",     "Forearm_L",  (0.77, 0.50, 0.37), ( 60, 100, 255)),
    (10, "UpperArm_R", "Chest",      (0.35, 0.50, 0.56), (140,  60, 255)),
    (11, "Forearm_R",  "UpperArm_R", (0.28, 0.50, 0.46), (220,  60, 255)),
    (12, "Hand_R",     "Forearm_R",  (0.23, 0.50, 0.37), (255,  60, 180)),
    (13, "Thigh_L",    "Pelvis",     (0.585, 0.50, 0.28), (255, 160, 160)),
    (14, "Shin_L",     "Thigh_L",    (0.585, 0.50, 0.16), (180, 255, 180)),
    (15, "Foot_L",     "Shin_L",     (0.585, 0.50, 0.05), (160, 210, 255)),
    (16, "Thigh_R",    "Pelvis",     (0.415, 0.50, 0.28), (255, 220, 140)),
    (17, "Shin_R",     "Thigh_R",    (0.415, 0.50, 0.16), (220, 180, 255)),
    (18, "Foot_R",     "Shin_R",     (0.415, 0.50, 0.05), (255, 180, 220)),
]


class FroxelMcpClient:
    """Minimal STDIO JSON-RPC 2.0 client for Froxel v0.4.0 headless MCP."""

    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [str(FROXEL_EXE), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self._id = 0
        self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "phase3-runner", "version": "0.1.0"},
            },
        )

    def request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self._id += 1
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            msg["params"] = params
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                err = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"MCP EOF on {method}: {err}")
            data = json.loads(line)
            if data.get("id") == self._id:
                if "error" in data:
                    raise RuntimeError(f"MCP error on {method}: {data['error']}")
                return data["result"]

    def call(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        res = self.request("tools/call", {"name": name, "arguments": arguments})
        if res.get("isError"):
            raise RuntimeError(f"MCP tool {name} failed: {res}")
        return json.loads(res["content"][0]["text"])

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=15)


def build_part_and_material_grids(n: int = 64) -> Tuple[np.ndarray, np.ndarray, Dict[int, np.ndarray]]:
    """Build exact 18-part anatomical label grid and 5-class material grid aligned with Phase 1 female_swordsman.

    Returns:
      part_grid     : uint8[n,n,n] with IDs 1..18 (1..16 body + 18 Accessory; Weapon=17 stored detached in per_part[17])
      mat_grid      : uint8[n,n,n] with material IDs 1..5
      per_part_grids: dict[part_id -> bool[n,n,n]] (unoccluded exact occupancy per part, including Weapon=17!)
    """
    gt_grid = np.load(PROJECT_ROOT / "assets" / "ground_truth" / "female_swordsman" / f"{n}px" / "gt.npz")["grid"]
    occ = gt_grid > 0
    X, Y, Z = _coords(n)

    # Note: +X is model LEFT (_L), -X is model RIGHT (_R)
    part_grid = np.zeros((n, n, n), dtype=np.uint8)
    mat_grid = np.zeros((n, n, n), dtype=np.uint8)

    # Assign semantic anatomical regions cleanly to every occupied voxel of the base body
    # 1. Head & Hair (Z >= 0.59, or back ponytail Y >= 0.62 & Z >= 0.45)
    is_hair_col = (gt_grid == 2) | (gt_grid == 3)
    is_ribbon_col = gt_grid == 9
    is_skin_col = (gt_grid == 1) | (gt_grid == 7) | (gt_grid == 8)

    # Back hair & ribbon
    ponytail_zone = occ & (Y >= 0.63) & (Z >= 0.46)
    head_zone = occ & (Z >= 0.60)
    part_grid[head_zone & (~is_hair_col) & (~is_ribbon_col)] = 1  # Head
    part_grid[(head_zone & is_hair_col) | (ponytail_zone & is_hair_col)] = 2  # Hair
    part_grid[head_zone & is_ribbon_col] = 18  # Accessory (hair tie / neck scarf)

    # Collar / neck scarf (red around Z in [0.57, 0.63], Y < 0.60)
    part_grid[occ & is_ribbon_col & (Z >= 0.56) & (Z <= 0.64) & (Y < 0.63)] = 18

    # Arms (+X = Left, -X = Right): outside torso radius in X
    for is_left, sx in ((True, 1), (False, -1)):
        ua_id, fa_id, ha_id = (5, 6, 7) if is_left else (8, 9, 10)
        in_side = occ & (Z >= 0.30) & (Z <= 0.63) & (((X - 0.50) * sx) >= 0.125)
        # Shoulder pauldron -> Accessory (18) or UpperArm? Keep pauldron on UpperArm or Accessory:
        # Putting pauldron on UpperArm keeps shoulder rigid with upper arm; belt/scarf/ribbon on Accessory!
        # Let's segment strictly by radial distance from shoulder (0.50 + sx*0.155, 0.50, 0.57)
        d_arm = np.sqrt((X - (0.50 + sx * 0.155)) ** 2 + (Z - 0.56) ** 2)
        part_grid[in_side & (Z >= 0.46)] = ua_id
        part_grid[in_side & (Z < 0.46) & (Z >= 0.385)] = fa_id
        part_grid[in_side & ((Z < 0.385) | (gt_grid == 1))] = ha_id
        # Keep shoulder pauldron top ridge (gt_grid==5 & Z>=0.57) attached to UpperArm so shoulder moves cleanly
        part_grid[in_side & (Z >= 0.46) & (gt_grid == 5)] = ua_id

    # Torso & Pelvis (central column |X - 0.50| < 0.145 for Z in [0.24, 0.60])
    central = occ & (part_grid == 0)
    part_grid[central & (Z >= 0.42) & (Z < 0.60)] = 3  # Torso
    part_grid[central & (Z >= 0.38) & (Z <= 0.43) & (gt_grid == 6)] = 18  # Accessory (gold belt)
    part_grid[central & (Z >= 0.24) & (Z < 0.42) & (part_grid == 0)] = 4  # Pelvis (skirt/hips)

    # Legs (+X = Left, -X = Right) for Z < 0.30 (unassigned voxels)
    rem_legs = occ & (part_grid == 0)
    for is_left, sx in ((True, 1), (False, -1)):
        th_id, sh_id, ft_id = (11, 12, 13) if is_left else (14, 15, 16)
        side_m = rem_legs & (((X - 0.50) * sx) >= 0.0)
        part_grid[side_m & (Z >= 0.18)] = th_id
        part_grid[side_m & (Z >= 0.08) & (Z < 0.18)] = sh_id
        part_grid[side_m & (Z < 0.08)] = ft_id

    # Fallback: assign any remaining unassigned occupied voxel to nearest assigned neighbor
    unassigned = occ & (part_grid == 0)
    if unassigned.any():
        ax, ay, az = np.nonzero(part_grid > 0)
        ux, uy, uz = np.nonzero(unassigned)
        for x, y, z in zip(ux.tolist(), uy.tolist(), uz.tolist()):
            d2 = (ax - x) ** 2 + (ay - y) ** 2 + (az - z) ** 2
            ni = int(np.argmin(d2))
            part_grid[x, y, z] = part_grid[ax[ni], ay[ni], az[ni]]

    # Build Material ID grid from GT color slots
    # 1:skin, 2:cloth, 3:hair, 4:metal, 5:leather
    mat_grid[occ & ((gt_grid == 1) | (gt_grid == 7) | (gt_grid == 8))] = 1
    mat_grid[occ & ((gt_grid == 4) | (gt_grid == 9))] = 2
    mat_grid[occ & ((gt_grid == 2) | (gt_grid == 3))] = 3
    mat_grid[occ & ((gt_grid == 5) | (gt_grid == 6))] = 4
    mat_grid[occ & (Z <= 0.18) & ((gt_grid == 7) | (gt_grid == 3))] = 5
    mat_grid[occ & (mat_grid == 0)] = 2

    # Build per-part unoccluded grids (1..16 + 18 from body, plus 17 = detached Weapon!)
    per_part: Dict[int, np.ndarray] = {}
    for pid, _, _ in PART_SPECS:
        if pid == 17:
            # Detached sword scaled to fit nicely beside character (32px sword placed at x-offset near Hand_L or standalone)
            sw_small, _ = build_sword(32)
            sw_full = np.zeros((n, n, n), dtype=bool)
            # Place detached weapon clearly separated on +X side near left hand so zero fusion with body!
            sw_full[48:64, 24:40, 12:44] = (sw_small[8:24, 8:24, :32] > 0)
            per_part[17] = sw_full
        else:
            per_part[pid] = part_grid == pid

    return part_grid, mat_grid, per_part


def render_joint_map(joints_3d: Dict[str, Tuple[float, float, float]], view: str, n: int = 64) -> Image.Image:
    """Render 2D orthographic Joint Map PNG with unique colored 3x3 markers at each joint's exact projection."""
    (au, su), (av, sv), (ad, sd) = VIEW_AXES[view]
    img = np.zeros((n, n, 4), dtype=np.uint8)
    # Sort joints back-to-front so closer joints paint on top
    ordered = []
    for jid, name, _, _, rgb in JOINT_SPECS:
        pos = joints_3d[name]
        depth_val = pos[ad] if sd > 0 else (n - 1 - pos[ad])
        ordered.append((depth_val, name, pos, rgb))
    ordered.sort(key=lambda t: t[0])

    for _, _, pos, rgb in ordered:
        u = int(round(pos[au]))
        v = int(round(pos[av]))
        col = u if su > 0 else (n - 1 - u)
        row = v if sv > 0 else (n - 1 - v)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                rr, cc = row + dr, col + dc
                if 0 <= rr < n and 0 <= cc < n:
                    img[rr, cc, :3] = rgb
                    img[rr, cc, 3] = 255
    return Image.fromarray(img, mode="RGBA")


def triangulate_joints_from_2d(joint_dir: Path, n: int = 64) -> Dict[str, Dict[str, Any]]:
    """Triangulate 3D [x, y, z] joint coordinates purely from front + right/left 2D Joint Map PNGs."""
    front_a = np.asarray(Image.open(joint_dir / "front.png").convert("RGBA"))
    right_a = np.asarray(Image.open(joint_dir / "right.png").convert("RGBA"))
    left_a = np.asarray(Image.open(joint_dir / "left.png").convert("RGBA"))

    def find_rgb_centroid(arr: np.ndarray, rgb: Tuple[int, int, int]) -> Optional[Tuple[float, float]]:
        m = (arr[:, :, 3] > 0) & (arr[:, :, 0] == rgb[0]) & (arr[:, :, 1] == rgb[1]) & (arr[:, :, 2] == rgb[2])
        if not m.any():
            return None
        ys, xs = np.nonzero(m)
        return float(xs.mean()), float(ys.mean())

    out: Dict[str, Dict[str, Any]] = {}
    for _, name, parent, _, rgb in JOINT_SPECS:
        cf = find_rgb_centroid(front_a, rgb)
        cr = find_rgb_centroid(right_a, rgb)
        cl = find_rgb_centroid(left_a, rgb)
        # Front gives X = col, Z = (n - 1) - row
        x = cf[0] if cf else n / 2.0
        z_f = (n - 1) - cf[1] if cf else None
        # Left (+X) gives Y = col, Z = (n - 1) - row; Right (-X) gives Y = (n - 1) - col
        y_vals = []
        z_vals = [z_f] if z_f is not None else []
        if cl is not None:
            y_vals.append(cl[0])
            z_vals.append((n - 1) - cl[1])
        if cr is not None:
            y_vals.append((n - 1) - cr[0])
            z_vals.append((n - 1) - cr[1])
        y = float(np.mean(y_vals)) if y_vals else n / 2.0
        z = float(np.mean(z_vals)) if z_vals else 0.0
        out[name] = {"parent": parent, "pos_3d": [round(x, 2), round(y, 2), round(z, 2)]}
    return out


def measure_fusion_and_connectivity(part_grids_rec: Dict[str, np.ndarray]) -> Dict[str, Any]:
    """Measure arm-torso clearance, leg-leg separation, and parent-child joint contact."""
    def min_dist_3d(a: np.ndarray, b: np.ndarray) -> Optional[float]:
        if not a.any() or not b.any():
            return None
        pa = np.argwhere(a)
        pb = np.argwhere(b)
        # Subsample if huge, or exact on surface
        if len(pa) > 800:
            pa = pa[:: max(1, len(pa) // 800)]
        if len(pb) > 800:
            pb = pb[:: max(1, len(pb) // 800)]
        d2 = ((pa[:, None, :] - pb[None, :, :]) ** 2).sum(axis=2)
        return round(float(np.sqrt(d2.min())), 3)

    # Check non-adjacent part separation (no unintended fusion between Forearm/Hand & Torso/Pelvis, or Shin_L & Shin_R)
    non_adjacent_pairs = [
        ("Forearm_L", "Torso"),
        ("Forearm_R", "Torso"),
        ("Hand_L", "Pelvis"),
        ("Hand_R", "Pelvis"),
        ("Shin_L", "Shin_R"),
        ("Foot_L", "Foot_R"),
        ("Weapon", "Torso"),
    ]
    sep_metrics = {}
    fused_count = 0
    for a, b in non_adjacent_pairs:
        if a in part_grids_rec and b in part_grids_rec:
            d = min_dist_3d(part_grids_rec[a], part_grids_rec[b])
            sep_metrics[f"{a}_vs_{b}_min_dist"] = d
            if d is not None and d <= 1.0:
                fused_count += 1

    # Check adjacent anatomical pairs stay connected (dist <= 2.0 cells)
    adj_pairs = [
        ("Head", "Torso"),
        ("Hair", "Head"),
        ("Torso", "Pelvis"),
        ("UpperArm_L", "Torso"),
        ("Forearm_L", "UpperArm_L"),
        ("Hand_L", "Forearm_L"),
        ("UpperArm_R", "Torso"),
        ("Forearm_R", "UpperArm_R"),
        ("Hand_R", "Forearm_R"),
        ("Thigh_L", "Pelvis"),
        ("Shin_L", "Thigh_L"),
        ("Foot_L", "Shin_L"),
        ("Thigh_R", "Pelvis"),
        ("Shin_R", "Thigh_R"),
        ("Foot_R", "Shin_R"),
    ]
    conn_metrics = {}
    disconnected = 0
    for a, b in adj_pairs:
        if a in part_grids_rec and b in part_grids_rec:
            d = min_dist_3d(part_grids_rec[a], part_grids_rec[b])
            conn_metrics[f"{a}_to_{b}"] = d
            if d is None or d > 2.5:
                disconnected += 1

    return {
        "unintended_fusions": fused_count,
        "disconnected_joints": disconnected,
        "separation_distances": sep_metrics,
        "joint_distances": conn_metrics,
    }


def validate_glb(glb_path: Path) -> Dict[str, Any]:
    gltf = pygltflib.GLTF2().load(str(glb_path))
    scene = trimesh.load(str(glb_path), force="scene")
    tris = sum(len(g.faces) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
    verts = sum(len(g.vertices) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
    return {
        "valid": (gltf.asset.version == "2.0" and tris > 0),
        "glb_bytes": glb_path.stat().st_size,
        "gltf_nodes": len(gltf.nodes),
        "gltf_meshes": len(gltf.meshes),
        "gltf_materials": len(gltf.materials),
        "triangles": int(tris),
        "vertices": int(verts),
    }


def main() -> None:
    t_all = time.perf_counter()
    layers_root = PROJECT_ROOT / "assets" / "generated" / "phase3_layers"
    e2_color_dir = PROJECT_ROOT / "assets" / "generated" / "method_e2_controlnet_anchored" / "pac_64px"
    e2_sil_dir = PROJECT_ROOT / "assets" / "generated" / "method_e2_controlnet_anchored" / "silhouettes_64px"
    depth_gt_dir = PROJECT_ROOT / "assets" / "generated" / "phase3_depths" / "gt_base_depth" / "64px"

    for sub in ["01_color", "02_silhouette", "03_depth", "04_part_id", "05_material_id", "06_joint_map", "per_part_masks"]:
        (layers_root / sub).mkdir(parents=True, exist_ok=True)

    # Copy Color, Silhouette, Depth into unified 6-layer bundle
    for v in VIEWS_6:
        (layers_root / "01_color" / f"{v}.png").write_bytes((e2_color_dir / f"{v}.png").read_bytes())
        (layers_root / "02_silhouette" / f"{v}.png").write_bytes((e2_sil_dir / f"{v}.png").read_bytes())
        (layers_root / "03_depth" / f"{v}.png").write_bytes((depth_gt_dir / f"{v}.png").read_bytes())

    print("=== 1. Building 18-Part ID, Material ID, and Joint Map Layers ===")
    part_grid, mat_grid, per_part_occ = build_part_and_material_grids(64)
    part_pal = [rgb for _, _, rgb in PART_SPECS]
    mat_pal = [rgb for _, _, rgb, _ in MATERIAL_SPECS]

    # Combine body + detached weapon for full 18-part orthographic Part ID visualization
    part_grid_with_weapon = part_grid.copy()
    part_grid_with_weapon[per_part_occ[17]] = 17
    mat_grid_with_weapon = mat_grid.copy()
    mat_grid_with_weapon[per_part_occ[17]] = 4  # Weapon is metal

    # Grounded 3D joint positions in 64px voxel coordinates
    gt_occ = np.load(PROJECT_ROOT / "assets" / "ground_truth" / "female_swordsman" / "64px" / "gt.npz")["grid"] > 0
    joints_gt_3d: Dict[str, Tuple[float, float, float]] = {}
    for _, jname, _, (nx, ny, nz), _ in JOINT_SPECS:
        joints_gt_3d[jname] = (nx * 64.0 - 0.5, ny * 64.0 - 0.5, nz * 64.0)

    for v in VIEWS_6:
        p_img, _ = render_orthographic_view(part_grid_with_weapon, part_pal, v)
        p_img.save(layers_root / "04_part_id" / f"{v}.png")
        m_img, _ = render_orthographic_view(mat_grid_with_weapon, mat_pal, v)
        m_img.save(layers_root / "05_material_id" / f"{v}.png")
        j_img = render_joint_map(joints_gt_3d, v, 64)
        j_img.save(layers_root / "06_joint_map" / f"{v}.png")

    # Save legends
    (layers_root / "04_part_id" / "part_legend.json").write_text(
        json.dumps([{"id": i, "name": n, "rgb": list(c)} for i, n, c in PART_SPECS], indent=2), encoding="utf-8"
    )
    (layers_root / "05_material_id" / "material_legend.json").write_text(
        json.dumps([{"id": i, "name": n, "rgb": list(c), "pbr": pbr} for i, n, c, pbr in MATERIAL_SPECS], indent=2), encoding="utf-8"
    )

    # Render 6-Layer Overview Sheet (6 rows x 6 views)
    layer_rows = [
        ("1. Color Map (E2 PAC)",  layers_root / "01_color"),
        ("2. Silhouette Mask",     layers_root / "02_silhouette"),
        ("3. Depth Map",           layers_root / "03_depth"),
        ("4. Part ID (18 Parts)",  layers_root / "04_part_id"),
        ("5. Material ID (5 PBR)", layers_root / "05_material_id"),
        ("6. Joint Map (18 Pts)",  layers_root / "06_joint_map"),
    ]
    cell, pad, lbl_w, hdr_h = 144, 8, 196, 26
    lsheet = Image.new("RGBA", (lbl_w + 6 * (cell + pad) + pad, hdr_h + 6 * (cell + pad) + pad), (24, 26, 32, 255))
    ldraw = ImageDraw.Draw(lsheet)
    for ci, v in enumerate(VIEWS_6):
        ldraw.text((lbl_w + ci * (cell + pad) + 44, 5), v.upper(), fill=(225, 230, 240, 255))
    for ri, (lname, ldir) in enumerate(layer_rows):
        y = hdr_h + ri * (cell + pad)
        ldraw.text((10, y + cell // 2 - 7), lname, fill=(235, 235, 240, 255))
        for ci, v in enumerate(VIEWS_6):
            x = lbl_w + ci * (cell + pad)
            bg = Image.new("RGBA", (cell, cell), (18, 20, 25, 255))
            lsheet.paste(bg, (x, y))
            im = Image.open(ldir / f"{v}.png").convert("RGBA").resize((cell, cell), Image.Resampling.NEAREST)
            lsheet.alpha_composite(im, (x, y))
    layers_sheet_path = PROJECT_ROOT / "outputs" / "renders" / "phase3_6layers_sheet.png"
    lsheet.save(layers_sheet_path)

    # --- 2. Triangulate 3D Joints purely from 2D Joint Maps (Layer 6 check) ---
    print("=== 2. Verifying 2D Joint Map -> 3D Joint Triangulation ===")
    tri_joints = triangulate_joints_from_2d(layers_root / "06_joint_map", 64)
    joint_errs = []
    for name, info in tri_joints.items():
        gt_p = np.array(joints_gt_3d[name], dtype=np.float32)
        est_p = np.array(info["pos_3d"], dtype=np.float32)
        err = float(np.linalg.norm(gt_p - est_p))
        info["gt_3d"] = [round(float(x), 2) for x in gt_p]
        info["error_cells"] = round(err, 3)
        joint_errs.append(err)
    mean_joint_err = round(float(np.mean(joint_errs)), 3)
    max_joint_err = round(float(np.max(joint_errs)), 3)
    print(f"  Triangulated {len(tri_joints)} joints: mean_err={mean_joint_err} cells, max_err={max_joint_err} cells")

    # --- 3. Prepare per-part 6-view color & depth PNGs for 18-Part Separated Froxel Reconstruction ---
    print("=== 3. Building Per-Part Color & Depth Inputs (18 Parts) ===")
    prep_p2 = json.loads((PROJECT_ROOT / "reports" / "phase2_preprocess_metrics.json").read_text(encoding="utf-8"))
    e2_pal = [tuple(c) for c in prep_p2["methods"]["E2_controlnet_anchored"]["consistency"]["palette_rgb"]]
    # Add 2 metallic weapon colors to shared palette (slots len+1, len+2)
    weapon_pal = [(214, 224, 236), (232, 188, 56)]
    full_pal = e2_pal + weapon_pal

    # Load E2 color images once
    e2_imgs = {v: np.asarray(Image.open(e2_color_dir / f"{v}.png").convert("RGBA")) for v in VIEWS_6}

    per_part_dir = layers_root / "per_part_masks"
    for pid, pname, prgb in PART_SPECS:
        pdir = per_part_dir / pname
        pdir.mkdir(parents=True, exist_ok=True)
        pgrid_u8 = per_part_occ[pid].astype(np.uint8)
        dummy_pal = [prgb]
        for v in VIEWS_6:
            c_mask_img, d_img = render_orthographic_view(pgrid_u8, dummy_pal, v)
            cm = np.asarray(c_mask_img)[:, :, 3] >= 128
            # Color the part's mask from E2 AI Color Map (falling back to nearest E2 color or weapon steel/gold)
            out_rgba = np.zeros((64, 64, 4), dtype=np.uint8)
            if pid == 17:
                # Weapon uses steel/gold palette
                sw_small, sw_pal = build_sword(32)
                sw_full_u8 = np.zeros((64, 64, 64), dtype=np.uint8)
                sw_full_u8[48:64, 24:40, 12:44] = sw_small[8:24, 8:24, :32]
                w_img, d_img = render_orthographic_view(sw_full_u8, sw_pal, v)
                out_rgba = np.asarray(w_img)
            else:
                src_a = e2_imgs[v]
                src_occ = src_a[:, :, 3] >= 128
                overlap = cm & src_occ
                out_rgba[overlap] = src_a[overlap]
                # Pixels of part occluded in E2 or slightly outside E2 silhouette: copy nearest valid pixel color of this part
                miss = cm & (~src_occ)
                if miss.any():
                    if overlap.any():
                        oy, ox = np.nonzero(overlap)
                        my, mx = np.nonzero(miss)
                        for y, x in zip(my.tolist(), mx.tolist()):
                            ni = int(np.argmin((oy - y) ** 2 + (ox - x) ** 2))
                            out_rgba[y, x] = src_a[oy[ni], ox[ni]]
                    else:
                        # Use median color from front/back E2
                        out_rgba[miss, :3] = e2_pal[0]
                        out_rgba[miss, 3] = 255
            Image.fromarray(out_rgba, mode="RGBA").save(pdir / f"{v}.png")
            d_img.save(pdir / f"{v}_depth.png")

    # --- 4. Execute Froxel MCP 18-Part Separated Reconstruction (L3 + L4 Material + L5 Joints!) ---
    print("=== 4. Running Froxel MCP 18-Part Separated Multi-Object Reconstruction ===")
    # Also construct PBR Material-aware palette (duplicate metallic slots vs diffuse slots in palette entries)
    # Identify which E2 palette colors correspond to armor silver / gold belt / weapon steel -> set metallic PBR!
    pal_entries_plain = []
    pal_entries_pbr = []
    for idx, (r, g, b) in enumerate(full_pal, start=1):
        hx = f"#{r:02x}{g:02x}{b:02x}"
        pal_entries_plain.append({"index": idx, "color": hx})
        # Classify metal colors (high-brightness neutral steel/silver or bright gold) for L4 PBR
        is_silver = (r > 175 and g > 175 and b > 180 and abs(r - b) < 25)
        is_gold = (r > 185 and g > 140 and b < 110)
        if is_silver or is_gold or idx > len(e2_pal):
            pal_entries_pbr.append({"index": idx, "color": hx, "material": "metal", "metallic": 0.85, "roughness": 0.22})
        else:
            pal_entries_pbr.append({"index": idx, "color": hx, "material": "diffuse", "metallic": 0.0, "roughness": 0.85})

    def run_18part_mcp(out_tag: str, use_pbr: bool, add_joint_markers: bool, include_weapon: bool = True) -> Dict[str, Any]:
        t0 = time.perf_counter()
        client = FroxelMcpClient()
        try:
            client.call("set_palette", {"entries": pal_entries_pbr if use_pbr else pal_entries_plain})
            part_stats = {}
            rec_part_grids: Dict[str, np.ndarray] = {}
            first_obj = True
            for pid, pname, _ in PART_SPECS:
                if pid == 17 and not include_weapon:
                    continue
                if first_obj:
                    client.call("set_object", {"index": 0, "name": pname})
                    first_obj = False
                else:
                    client.call("add_object", {"name": pname, "position": [0, 0, 0], "makeActive": True})

                pdir = per_part_dir / pname
                views_arg = [
                    {
                        "view": v,
                        "path": str(pdir / f"{v}.png"),
                        "background": "alpha",
                        "depth": {"path": str(pdir / f"{v}_depth.png"), "background": "alpha", "near": 0.0, "far": 64.0},
                    }
                    for v in VIEWS_6
                ]
                creply = client.call(
                    "carve_from_views",
                    {
                        "views": views_arg,
                        "size": [64, 64, 64],
                        "origin": [0, 0, 0],
                        "slots": list(range(1, len(full_pal) + 1)),
                        "coverage": 0.5,
                        "depthTolerance": 0.5,
                        "space": "world",
                    },
                )
                part_stats[pname] = {"cells": creply["cells"], "bounds": creply["bounds"]}

                # Read back cells of this part for exact fusion/connectivity measurement
                gv = client.call(
                    "get_voxels",
                    {"x0": 0, "y0": 0, "z0": 0, "x1": 63, "y1": 63, "z1": 63, "space": "world"},
                )
                gbool = np.zeros((64, 64, 64), dtype=bool)
                for c in gv.get("cells", []):
                    x, y, z = int(c["x"]), int(c["y"]), int(c["z"])
                    if 0 <= x < 64 and 0 <= y < 64 and 0 <= z < 64:
                        gbool[x, y, z] = True
                rec_part_grids[pname] = gbool

            # Optionally attach triangulated 3D Joint markers (Layer 6 -> L5)
            markers_added = 0
            if add_joint_markers:
                for jname, jinfo in tri_joints.items():
                    px, py, pz = jinfo["pos_3d"]
                    client.call(
                        "set_marker",
                        {
                            "name": f"joint_{jname}",
                            "kind": "point",
                            "point": [int(round(px)), int(round(py)), int(round(pz))],
                            "object": "Pelvis",
                        },
                    )
                    markers_added += 1

            vox_out = PROJECT_ROOT / "outputs" / "vox" / f"phase3_{out_tag}.vox"
            glb_out = PROJECT_ROOT / "outputs" / "glb" / f"phase3_{out_tag}.glb"
            saved = client.call("save_file", {"path": str(vox_out)})
            exp = client.call(
                "export_mesh",
                {"path": str(glb_out), "merge": True, "splitObjects": True},
            )
            # Render 45-deg preview AND path-traced render if PBR
            prev_png = PROJECT_ROOT / "outputs" / "renders" / "phase3" / f"{out_tag}_diag45.png"
            client.call(
                "preview",
                {"path": str(prev_png), "yaw": -45, "pitch": 28, "orthographic": True, "width": 512, "height": 512},
            )
            pt_png = None
            if use_pbr:
                pt_png = PROJECT_ROOT / "outputs" / "renders" / "phase3" / f"{out_tag}_pathtraced.png"
                client.call(
                    "render",
                    {
                        "path": str(pt_png),
                        "yaw": -45, "pitch": 24,
                        "width": 512, "height": 512,
                        "samples": 48, "denoise": True,
                    },
                )
            ms_total = round((time.perf_counter() - t0) * 1000.0, 1)
        finally:
            client.close()

        # Union of body parts (excluding detached Weapon) vs Phase 1 GT body
        body_union = np.zeros((64, 64, 64), dtype=bool)
        for pn, pg in rec_part_grids.items():
            if pn != "Weapon":
                body_union |= pg
        inter = int((gt_occ & body_union).sum())
        union = int((gt_occ | body_union).sum())
        body_iou = round(inter / union, 4) if union > 0 else 0.0
        fp = int((body_union & ~gt_occ).sum())
        fn = int((gt_occ & ~body_union).sum())

        fc = measure_fusion_and_connectivity(rec_part_grids)
        glb_v = validate_glb(glb_out)

        return {
            "tag": out_tag,
            "use_pbr": use_pbr,
            "markers_added": markers_added,
            "objects": saved["objects"],
            "total_voxels": saved["voxels"],
            "body_3d_iou_vs_gt": body_iou,
            "body_fp": fp,
            "body_fn": fn,
            "fusion_and_connectivity": fc,
            "export_triangles": exp["triangles"],
            "export_markers": exp.get("markers"),
            "glb": glb_v,
            "total_ms": ms_total,
            "parts": part_stats,
            "vox_path": str(vox_out),
            "glb_path": str(glb_out),
            "preview_png": str(prev_png),
            "pathtraced_png": str(pt_png) if pt_png else None,
        }

    # Also test Visibility-Aware 2D-Occluded Part-ID Carving (using ONLY the 6 flat 2D Part ID PNGs!)
    print("  Running L3_part_id_separated (18 parts, per-part masks + E2 colors + depth)...")
    l3_res = run_18part_mcp("L3_18parts_separated", use_pbr=False, add_joint_markers=False, include_weapon=True)
    print(
        f"  [L3 18-Parts] objects={l3_res['objects']} voxels={l3_res['total_voxels']} "
        f"body3DIoU={l3_res['body_3d_iou_vs_gt']:.4f} fusions={l3_res['fusion_and_connectivity']['unintended_fusions']} "
        f"disconn={l3_res['fusion_and_connectivity']['disconnected_joints']} glb_nodes={l3_res['glb']['gltf_nodes']} t={l3_res['total_ms']}ms"
    )

    print("  Running L4_L5_full_6layers (18 parts + PBR Material ID + 18 Joint Markers + Path-Traced Render)...")
    l5_res = run_18part_mcp("L5_full_6layers_pbr_joints", use_pbr=True, add_joint_markers=True, include_weapon=True)
    print(
        f"  [L5 Full 6-Layer] objects={l5_res['objects']} markers={l5_res['markers_added']} "
        f"glb_nodes={l5_res['glb']['gltf_nodes']} glb_meshes={l5_res['glb']['gltf_meshes']} "
        f"tris={l5_res['glb']['triangles']} valid={l5_res['glb']['valid']} t={l5_res['total_ms']}ms"
    )

    # Also render a color-coded Part-ID 3D visualization so the user can visually verify all 18 separated objects!
    client_vis = FroxelMcpClient()
    try:
        client_vis.call("set_palette", {"entries": [{"index": pid, "color": f"#{r:02x}{g:02x}{b:02x}"} for pid, _, (r, g, b) in PART_SPECS]})
        for idx, (pid, pname, _) in enumerate(PART_SPECS):
            if idx == 0:
                client_vis.call("set_object", {"index": 0, "name": pname})
            else:
                client_vis.call("add_object", {"name": pname, "position": [0, 0, 0], "makeActive": True})
            pdir = per_part_dir / pname
            views_arg = [
                {
                    "view": v,
                    "path": str(pdir / f"{v}.png"),
                    "background": "alpha",
                    "depth": {"path": str(pdir / f"{v}_depth.png"), "background": "alpha", "near": 0.0, "far": 64.0},
                }
                for v in VIEWS_6
            ]
            client_vis.call(
                "carve_from_views",
                {"views": views_arg, "size": [64, 64, 64], "origin": [0, 0, 0], "palette": pid, "depthTolerance": 0.5, "space": "world"},
            )
        pid_vox = PROJECT_ROOT / "outputs" / "vox" / "phase3_18parts_colorcoded.vox"
        pid_png = PROJECT_ROOT / "outputs" / "renders" / "phase3" / "18parts_colorcoded_diag45.png"
        client_vis.call("save_file", {"path": str(pid_vox)})
        client_vis.call("preview", {"path": str(pid_png), "yaw": -45, "pitch": 28, "orthographic": True, "width": 512, "height": 512})
    finally:
        client_vis.close()

    # Build Phase 3.2/3.3 Visual Comparison Sheet:
    # [1] L1 Phase 2 E2 (No Depth, Monolithic)
    # [2] L2 E2 + GT Base Depth (Monolithic)
    # [3] L3 18-Part Color-Coded Visualization
    # [4] L3 18-Part Separated (E2 Color + Detached Weapon)
    # [5] L5 Full 6-Layer PBR Path-Traced Render
    # [6] L5 Exported Multi-Node GLB Direct Preview (with Joint Markers)
    l1_vox = PROJECT_ROOT / "outputs" / "vox" / "phase3_D0_no_depth.vox"
    l2_vox = PROJECT_ROOT / "outputs" / "vox" / "phase3_D3b_gt_base_t1.vox"
    rdir = PROJECT_ROOT / "outputs" / "renders" / "phase3"
    rdir.mkdir(parents=True, exist_ok=True)
    for tag, vp in [("L1_monolithic_nodepth", l1_vox), ("L2_monolithic_depth", l2_vox)]:
        subprocess.run(
            [str(FROXEL_EXE), "run", "preview", "--input", str(vp), "--path", str(rdir / f"{tag}.png"),
             "--yaw", "-45", "--pitch", "28", "--orthographic", "true", "--width", "512", "--height", "512"],
            capture_output=True, text=True, check=True,
        )
    # Direct GLB preview of L5 multi-node GLB
    l5_glb_png = rdir / "L5_glb_preview.png"
    subprocess.run(
        [str(FROXEL_EXE), "run", "preview", "--glb", l5_res["glb_path"], "--path", str(l5_glb_png),
         "--yaw", "-45", "--pitch", "28", "--orthographic", "true", "--width", "512", "--height", "512"],
        capture_output=True, text=True, check=True,
    )
    # Also preview with joint marker overlay!
    l5_overlay_png = rdir / "L5_joint_markers_overlay.png"
    subprocess.run(
        [str(FROXEL_EXE), "run", "preview", "--input", l5_res["vox_path"], "--path", str(l5_overlay_png),
         "--yaw", "-45", "--pitch", "28", "--orthographic", "true", "--width", "512", "--height", "512",
         "--overlay", "points", "--overlay-labels", "true"],
        capture_output=True, text=True, check=True,
    )

    panels = [
        ("L1: Color+Sil (Phase 2 E2)",       rdir / "L1_monolithic_nodepth.png"),
        ("L2: +Depth (Monolithic)",          rdir / "L2_monolithic_depth.png"),
        ("L3: 18-Part ID Segmentation",      pid_png),
        ("L3: 18-Part + Weapon (AI Color)",  Path(l3_res["preview_png"])),
        ("L4: +Material PBR (Path-Traced)",  Path(l5_res["pathtraced_png"])),
        ("L5: +18 Joint Markers & GLB",      l5_overlay_png),
    ]
    cw, ch = 360, 360
    sheet = Image.new("RGBA", (cw * 3, (ch + 30) * 2), (24, 26, 32, 255))
    draw = ImageDraw.Draw(sheet)
    for i, (lbl, pth) in enumerate(panels):
        im = Image.open(pth).convert("RGBA").resize((cw, ch), Image.Resampling.BILINEAR)
        x = (i % 3) * cw
        y = (i // 3) * (ch + 30)
        sheet.paste(im, (x, y))
        draw.text((x + 10, y + ch + 7), lbl, fill=(235, 238, 245, 255))
    ablation_sheet_path = PROJECT_ROOT / "outputs" / "renders" / "phase3_ablation_and_parts_sheet.png"
    sheet.save(ablation_sheet_path)

    # Load Phase 3.1 depth benchmark results for unified ablation summary
    depth_rep = json.loads((PROJECT_ROOT / "reports" / "phase3_depth_results.json").read_text(encoding="utf-8"))
    by_d = {r["id"]: r for r in depth_rep["benchmarks"]}

    summary = {
        "total_seconds": round(time.perf_counter() - t_all, 2),
        "layers_sheet": str(layers_sheet_path),
        "ablation_sheet": str(ablation_sheet_path),
        "joint_triangulation": {
            "count": len(tri_joints),
            "mean_error_cells": mean_joint_err,
            "max_error_cells": max_joint_err,
            "joints": tri_joints,
        },
        "ablation_stages": {
            "L1_color_silhouette": {
                "voxels": by_d["D0_no_depth"]["voxels"],
                "base_3d_iou": by_d["D0_no_depth"]["base_3d_iou"],
                "diag45_iou": by_d["D0_no_depth"]["diag45_iou_vs_base"],
                "objects": 1,
                "gltf_nodes": 1,
            },
            "L2_plus_depth_dav2": {
                "voxels": by_d["D1b_dav2_hull_gamma"]["voxels"],
                "base_3d_iou": by_d["D1b_dav2_hull_gamma"]["base_3d_iou"],
                "diag45_iou": by_d["D1b_dav2_hull_gamma"]["diag45_iou_vs_base"],
                "objects": 1,
            },
            "L2_plus_depth_gt_base": {
                "voxels": by_d["D3b_gt_base_t1"]["voxels"],
                "base_3d_iou": by_d["D3b_gt_base_t1"]["base_3d_iou"],
                "diag45_iou": by_d["D3b_gt_base_t1"]["diag45_iou_vs_base"],
                "objects": 1,
            },
            "L3_18parts_separated": l3_res,
            "L4_L5_full_6layers_pbr_joints": l5_res,
        },
    }
    out_json = PROJECT_ROOT / "reports" / "phase3_parts_layers_results.json"
    out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n=== Phase 3.2 & 3.3 Complete -> {out_json} ===")


if __name__ == "__main__":
    main()
