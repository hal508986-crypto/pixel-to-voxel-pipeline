"""Backend A: Reference Python + NumPy / SciPy Voxel IR v1 Compiler + Hybrid C Custom Op Registry."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

import jsonschema
import numpy as np
from scipy import ndimage

from .expr import SplitMix32, eval_expr, eval_vec3, fnv1a_32, resolve_anchors, resolve_params

# 資源上限（参照評価器は全格子を float32 で保持するため、暴走入力を事前に弾く）
MAX_GRID_CELLS = 8_000_000   # 200^3 相当。これを超える解像度は明示的な上限緩和が必要
MAX_NODES = 512              # ノード総数
MAX_NODE_DEPTH = 16          # CSG 入れ子深さ
MAX_ARRAY_COUNT = 64         # array モディファイアの複製数

SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "voxel_ir_v1.schema.json"
_SCHEMA_CACHE: Optional[Dict[str, Any]] = None


def load_schema() -> Dict[str, Any]:
    global _SCHEMA_CACHE
    if _SCHEMA_CACHE is None:
        _SCHEMA_CACHE = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return _SCHEMA_CACHE


_VALIDATOR_CACHE = None
def validate_ir(doc: Dict[str, Any]) -> None:
    global _VALIDATOR_CACHE
    if _VALIDATOR_CACHE is None:
        _VALIDATOR_CACHE = jsonschema.Draft202012Validator(load_schema())
    _VALIDATOR_CACHE.validate(doc)


@dataclass
class CompiledVoxels:
    occ: np.ndarray          # bool (X, Y, Z) in Y-up (+Z front, +Y up)
    pal_id: np.ndarray       # uint8 (X, Y, Z), 0 = empty, 1..N = palette index
    bone_id: np.ndarray      # uint8 (X, Y, Z), 0 = empty, 1..M = bone index
    palette_names: List[str] # index 1..N
    palette_rgb: List[Tuple[int, int, int]]
    palette_emissive: List[bool]
    bone_names: List[str]    # index 1..M
    origin_vox: np.ndarray   # float32 (3,) world voxel offset of grid[0,0,0]
    density_tier: int
    grounding: str
    anchors: Dict[str, List[float]]
    sockets: Dict[str, List[float]]
    params: Dict[str, Any]
    asset_id: str


@dataclass
class CustomOpContext:
    density_tier: int
    seed: int
    rng: SplitMix32
    params: Dict[str, Any]
    anchors: Dict[str, List[float]]
    palette_to_idx: Dict[str, int]
    bone_to_idx: Dict[str, int]
    origin_vox: np.ndarray


CustomOpFn = Callable[[CustomOpContext, np.ndarray, np.ndarray, np.ndarray, Dict[str, Any]], None]
CUSTOM_OP_REGISTRY: Dict[str, CustomOpFn] = {}


def register_custom_op(op_id: str) -> Callable[[CustomOpFn], CustomOpFn]:
    def _wrap(fn: CustomOpFn) -> CustomOpFn:
        CUSTOM_OP_REGISTRY[op_id] = fn
        return fn
    return _wrap


def _hex_to_rgb(hex_str: str) -> Tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _rot_matrix_deg(rx: float, ry: float, rz: float) -> np.ndarray:
    ax, ay, az = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(ax), math.sin(ax)
    cy, sy = math.cos(ay), math.sin(ay)
    cz, sz = math.cos(az), math.sin(az)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]], dtype=np.float32)
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], dtype=np.float32)
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]], dtype=np.float32)
    return (Rz @ Ry @ Rx).astype(np.float32)


def _hash_noise_3d(x: np.ndarray, y: np.ndarray, z: np.ndarray, cell: float, seed: int) -> np.ndarray:
    ix = np.floor(x / cell).astype(np.int64)
    iy = np.floor(y / cell).astype(np.int64)
    iz = np.floor(z / cell).astype(np.int64)
    fx = (x / cell) - ix
    fy = (y / cell) - iy
    fz = (z / cell) - iz
    ux = fx * fx * (3.0 - 2.0 * fx)
    uy = fy * fy * (3.0 - 2.0 * fy)
    uz = fz * fz * (3.0 - 2.0 * fz)

    def _h(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
        n = (a * 374761393 + b * 668265263 + c * 2147483647 + seed * 1274126177) & 0xFFFFFFFF
        n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((n ^ (n >> 16)) & 0xFFFFFF).astype(np.float32) / float(0xFFFFFF)

    c000 = _h(ix, iy, iz)
    c100 = _h(ix + 1, iy, iz)
    c010 = _h(ix, iy + 1, iz)
    c110 = _h(ix + 1, iy + 1, iz)
    c001 = _h(ix, iy, iz + 1)
    c101 = _h(ix + 1, iy, iz + 1)
    c011 = _h(ix, iy + 1, iz + 1)
    c111 = _h(ix + 1, iy + 1, iz + 1)
    c00 = c000 * (1 - ux) + c100 * ux
    c10 = c010 * (1 - ux) + c110 * ux
    c01 = c001 * (1 - ux) + c101 * ux
    c11 = c011 * (1 - ux) + c111 * ux
    c0 = c00 * (1 - uy) + c10 * uy
    c1 = c01 * (1 - uy) + c11 * uy
    return (c0 * (1 - uz) + c1 * uz).astype(np.float32) * 2.0 - 1.0


def _sdf_primitive(
    shape: str,
    node: Dict[str, Any],
    px: np.ndarray,
    py: np.ndarray,
    pz: np.ndarray,
    params: Mapping[str, Any],
    anchors: Mapping[str, List[float]],
) -> np.ndarray:
    if shape == "box":
        sx, sy, sz = eval_vec3(node["size"], params, anchors)
        r = float(eval_expr(node.get("round", 0.0), params, anchors))
        qx = np.abs(px) - max(sx * 0.5 - r, 0.0)
        qy = np.abs(py) - max(sy * 0.5 - r, 0.0)
        qz = np.abs(pz) - max(sz * 0.5 - r, 0.0)
        outside = np.sqrt(np.maximum(qx, 0.0) ** 2 + np.maximum(qy, 0.0) ** 2 + np.maximum(qz, 0.0) ** 2)
        inside = np.minimum(np.maximum(qx, np.maximum(qy, qz)), 0.0)
        return (outside + inside - r).astype(np.float32)

    if shape == "ellipsoid":
        rx, ry, rz = eval_vec3(node["radii"], params, anchors)
        rx, ry, rz = max(rx, 1e-4), max(ry, 1e-4), max(rz, 1e-4)
        k0 = np.sqrt((px / rx) ** 2 + (py / ry) ** 2 + (pz / rz) ** 2)
        k1 = np.sqrt((px / (rx * rx)) ** 2 + (py / (ry * ry)) ** 2 + (pz / (rz * rz)) ** 2)
        return np.where(k1 > 1e-6, k0 * (k0 - 1.0) / k1, -min(rx, ry, rz)).astype(np.float32)

    if shape == "capsule":
        ax, ay, az = eval_vec3(node["a"], params, anchors)
        bx, by, bz = eval_vec3(node["b"], params, anchors)
        rad = float(eval_expr(node["radius"], params, anchors))
        pax, pay, paz = px - ax, py - ay, pz - az
        bax, bay, baz = bx - ax, by - ay, bz - az
        denom = max(bax * bax + bay * bay + baz * baz, 1e-8)
        h = np.clip((pax * bax + pay * bay + paz * baz) / denom, 0.0, 1.0)
        dx = pax - bax * h
        dy = pay - bay * h
        dz = paz - baz * h
        return (np.sqrt(dx * dx + dy * dy + dz * dz) - rad).astype(np.float32)

    if shape == "cylinder":
        h = float(eval_expr(node["height"], params, anchors)) * 0.5
        axis = node.get("axis", "y")
        if axis == "x":
            u, v, w = py, pz, px
        elif axis == "z":
            u, v, w = px, py, pz
        else:
            u, v, w = px, pz, py
        r_bot = float(eval_expr(node.get("radius_bottom", node.get("radius", 1.0)), params, anchors))
        r_top = float(eval_expr(node.get("radius_top", node.get("radius", 1.0)), params, anchors))
        t = np.clip((w + h) / max(2.0 * h, 1e-6), 0.0, 1.0)
        rad = r_bot * (1.0 - t) + r_top * t
        d_rad = np.sqrt(u * u + v * v) - rad
        d_ax = np.abs(w) - h
        outside = np.sqrt(np.maximum(d_rad, 0.0) ** 2 + np.maximum(d_ax, 0.0) ** 2)
        inside = np.minimum(np.maximum(d_rad, d_ax), 0.0)
        return (outside + inside).astype(np.float32)

    if shape == "cone":
        h = float(eval_expr(node["height"], params, anchors))
        r = float(eval_expr(node["radius"], params, anchors))
        axis = node.get("axis", "y")
        if axis == "x":
            u, v, w = py, pz, px
        elif axis == "z":
            u, v, w = px, py, pz
        else:
            u, v, w = px, pz, py
        # Base at -h/2, apex at +h/2
        t = np.clip((w + h * 0.5) / max(h, 1e-6), 0.0, 1.0)
        rad = r * (1.0 - t)
        d_rad = np.sqrt(u * u + v * v) - rad
        d_ax = np.abs(w) - h * 0.5
        outside = np.sqrt(np.maximum(d_rad, 0.0) ** 2 + np.maximum(d_ax, 0.0) ** 2)
        inside = np.minimum(np.maximum(d_rad, d_ax), 0.0)
        return (outside + inside).astype(np.float32)

    if shape == "wedge":
        sx, sy, sz = eval_vec3(node["size"], params, anchors)
        slope_axis = node.get("slope_axis", "z")
        bx = np.abs(px) - sx * 0.5
        by = np.abs(py) - sy * 0.5
        bz = np.abs(pz) - sz * 0.5
        d_box = np.maximum(bx, np.maximum(by, bz))
        if slope_axis == "z":
            d_plane = (py / max(sy, 1e-5)) + (pz / max(sz, 1e-5))
        elif slope_axis == "-z":
            d_plane = (py / max(sy, 1e-5)) - (pz / max(sz, 1e-5))
        elif slope_axis == "x":
            d_plane = (py / max(sy, 1e-5)) + (px / max(sx, 1e-5))
        else:
            d_plane = (py / max(sy, 1e-5)) - (px / max(sx, 1e-5))
        return np.maximum(d_box, d_plane * min(sx, sy, sz) * 0.5).astype(np.float32)

    if shape == "torus":
        R = float(eval_expr(node["major_radius"], params, anchors))
        r = float(eval_expr(node["minor_radius"], params, anchors))
        axis = node.get("axis", "y")
        if axis == "x":
            u, v, w = py, pz, px
        elif axis == "z":
            u, v, w = px, py, pz
        else:
            u, v, w = px, pz, py
        q = np.sqrt(u * u + v * v) - R
        return (np.sqrt(q * q + w * w) - r).astype(np.float32)

    if shape == "extrude":
        poly = [(float(eval_expr(pt[0], params, anchors)), float(eval_expr(pt[1], params, anchors))) for pt in node["polygon_2d"]]
        depth = float(eval_expr(node["depth"], params, anchors)) * 0.5
        axis = node.get("axis", "z")
        if axis == "x":
            u, v, w = py, pz, px
        elif axis == "y":
            u, v, w = px, pz, py
        else:
            u, v, w = px, py, pz
        # 2D polygon SDF
        n = len(poly)
        d2 = np.full_like(u, 1e9, dtype=np.float32)
        inside = np.zeros_like(u, dtype=bool)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            ex, ey = x1 - x0, y1 - y0
            wx, wy = u - x0, v - y0
            denom = max(ex * ex + ey * ey, 1e-8)
            t = np.clip((wx * ex + wy * ey) / denom, 0.0, 1.0)
            dx, dy = wx - ex * t, wy - ey * t
            d2 = np.minimum(d2, dx * dx + dy * dy)
            cond = ((y0 <= v) & (v < y1)) | ((y1 <= v) & (v < y0))
            x_int = x0 + (v - y0) * ex / (ey if abs(ey) > 1e-8 else 1e-8)
            inside ^= cond & (u < x_int)
        d_poly = np.sqrt(d2) * np.where(inside, -1.0, 1.0)
        d_ax = np.abs(w) - depth
        outside = np.sqrt(np.maximum(d_poly, 0.0) ** 2 + np.maximum(d_ax, 0.0) ** 2)
        ins = np.minimum(np.maximum(d_poly, d_ax), 0.0)
        return (outside + ins).astype(np.float32)

    if shape == "sweep":
        pts = node["path_3d"]
        d_min = np.full_like(px, 1e9, dtype=np.float32)
        for i in range(len(pts) - 1):
            a = eval_vec3(pts[i]["pos"], params, anchors)
            b = eval_vec3(pts[i + 1]["pos"], params, anchors)
            ra = float(eval_expr(pts[i]["radius"], params, anchors))
            rb = float(eval_expr(pts[i + 1]["radius"], params, anchors))
            pax, pay, paz = px - a[0], py - a[1], pz - a[2]
            bax, bay, baz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            denom = max(bax * bax + bay * bay + baz * baz, 1e-8)
            h = np.clip((pax * bax + pay * bay + paz * baz) / denom, 0.0, 1.0)
            dx, dy, dz = pax - bax * h, pay - bay * h, paz - baz * h
            r = ra * (1.0 - h) + rb * h
            d_min = np.minimum(d_min, np.sqrt(dx * dx + dy * dy + dz * dz) - r)
        return d_min.astype(np.float32)

    raise ValueError(f"Unsupported primitive shape: {shape}")


def _smin(a: np.ndarray, b: np.ndarray, k: float) -> np.ndarray:
    if k <= 1e-6:
        return np.minimum(a, b)
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    return np.minimum(a, b) - h * h * k * 0.25


def _apply_transform(
    tf: Optional[Dict[str, Any]],
    px: np.ndarray,
    py: np.ndarray,
    pz: np.ndarray,
    params: Mapping[str, Any],
    anchors: Mapping[str, List[float]],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    if not tf:
        return px, py, pz, 1.0
    x, y, z = px, py, pz
    if "translate" in tf:
        tx, ty, tz = eval_vec3(tf["translate"], params, anchors)
        x = x - tx
        y = y - ty
        z = z - tz
    if "rotate_deg" in tf:
        rx, ry, rz = eval_vec3(tf["rotate_deg"], params, anchors)
        if abs(rx) > 1e-6 or abs(ry) > 1e-6 or abs(rz) > 1e-6:
            R = _rot_matrix_deg(rx, ry, rz).T  # inverse rotation for SDF coords
            nx = R[0, 0] * x + R[0, 1] * y + R[0, 2] * z
            ny = R[1, 0] * x + R[1, 1] * y + R[1, 2] * z
            nz = R[2, 0] * x + R[2, 1] * y + R[2, 2] * z
            x, y, z = nx, ny, nz
    scale_factor = 1.0
    if "scale" in tf:
        sx, sy, sz = eval_vec3(tf["scale"], params, anchors)
        x = x / max(sx, 1e-5)
        y = y / max(sy, 1e-5)
        z = z / max(sz, 1e-5)
        scale_factor = min(sx, sy, sz)
    return x, y, z, scale_factor


def _evaluate_node_sdf(
    node: Dict[str, Any],
    px: np.ndarray,
    py: np.ndarray,
    pz: np.ndarray,
    params: Mapping[str, Any],
    anchors: Mapping[str, List[float]],
    pal_map: Mapping[str, int],
    bone_map: Mapping[str, int],
    bone_mirror_map: Mapping[str, str],
    inherited_pal: int,
    inherited_bone: int,
    global_seed: int,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    cur_pal = pal_map[node["material"]] if "material" in node else inherited_pal
    cur_bone = bone_map[node["bone"]] if "bone" in node else inherited_bone

    # 座標変形モディファイア。mirror は「親空間」で先に折り返す（自ノードの transform より前）。
    # こうすると translate 付きノードでも ±x の対が正しく生成される（PoC は transform 後に
    # 折り返していたため、translate 付きの mirror は左右対が生成されない不具合があった）。
    mods = node.get("modifiers", [])
    mirrored_x = np.zeros_like(px, dtype=bool)
    mx, my, mz = px, py, pz
    for m in mods:
        if m["type"] != "mirror":
            continue
        piv = eval_vec3(m["pivot"], params, anchors) if "pivot" in m else [0.0, 0.0, 0.0]
        for ax in m.get("axes", []):
            if ax == "x":
                mirrored_x |= (mx < piv[0])
                mx = np.abs(mx - piv[0]) + piv[0]
            elif ax == "y":
                my = np.abs(my - piv[1]) + piv[1]
            elif ax == "z":
                mz = np.abs(mz - piv[2]) + piv[2]
    lx, ly, lz, scale_f = _apply_transform(node.get("transform"), mx, my, mz, params, anchors)

    for m in mods:
        mtype = m["type"]
        if mtype == "mirror":
            continue
        elif mtype == "taper":
            axis = m.get("axis", "y")
            k = float(eval_expr(m.get("strength", 0.0), params, anchors))
            if axis == "y":
                s = np.maximum(1.0 + k * ly, 0.2)
                lx = lx / s
                lz = lz / s
        elif mtype == "bend":
            k = float(eval_expr(m.get("strength", 0.0), params, anchors))
            if abs(k) > 1e-6:
                c = np.cos(k * ly)
                s = np.sin(k * ly)
                nx = c * lx - s * lz
                nz = s * lx + c * lz
                lx, lz = nx, nz

    # Check if there is an array modifier (evaluate multiple instances)
    array_mods = [m for m in mods if m["type"] == "array"]

    def _eval_core(cx: np.ndarray, cy: np.ndarray, cz: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        kind = node["kind"]
        if kind == "primitive":
            d = _sdf_primitive(node["shape"], node, cx, cy, cz, params, anchors)
            p_arr = np.full(d.shape, cur_pal, dtype=np.uint8)
            b_arr = np.full(d.shape, cur_bone, dtype=np.uint8)
            return d, p_arr, b_arr

        if kind in ("csg", "group"):
            op = node.get("op", "union")
            smooth_k = float(eval_expr(node.get("smooth_k", 0.0), params, anchors))
            children = sorted(node.get("children", []), key=lambda c: c.get("order", 0))
            d_acc: Optional[np.ndarray] = None
            p_acc: Optional[np.ndarray] = None
            b_acc: Optional[np.ndarray] = None
            for idx, child in enumerate(children):
                cd, cp, cb = _evaluate_node_sdf(
                    child, cx, cy, cz, params, anchors, pal_map, bone_map,
                    bone_mirror_map, cur_pal, cur_bone, global_seed,
                )
                if d_acc is None:
                    d_acc, p_acc, b_acc = cd, cp, cb
                else:
                    if op == "union":
                        take_c = cd <= d_acc
                        d_acc = np.where(take_c, cd, d_acc)
                        p_acc = np.where(take_c, cp, p_acc)
                        b_acc = np.where(take_c, cb, b_acc)
                    elif op == "smooth_union":
                        take_c = cd < d_acc
                        d_acc = _smin(d_acc, cd, smooth_k)
                        p_acc = np.where(take_c, cp, p_acc)
                        b_acc = np.where(take_c, cb, b_acc)
                    elif op == "difference":
                        d_acc = np.maximum(d_acc, -cd)
                        # Preserve parent bone/material
                    elif op == "smooth_subtract":
                        d_acc = -_smin(-d_acc, cd, smooth_k)
                    elif op == "intersection":
                        take_c = cd > d_acc
                        d_acc = np.maximum(d_acc, cd)
                        p_acc = np.where(take_c, cp, p_acc)
                        b_acc = np.where(take_c, cb, b_acc)
            assert d_acc is not None and p_acc is not None and b_acc is not None
            return d_acc, p_acc, b_acc

        raise ValueError(f"Unexpected node kind in SDF eval: {kind}")

    if not array_mods:
        d, p_arr, b_arr = _eval_core(lx, ly, lz)
    else:
        am = array_mods[0]
        cnt = max(1, int(round(float(eval_expr(am["count"], params, anchors)))))
        d = np.full(lx.shape, 1e9, dtype=np.float32)
        p_arr = np.zeros(lx.shape, dtype=np.uint8)
        b_arr = np.zeros(lx.shape, dtype=np.uint8)
        if am["mode"] == "linear":
            step = eval_vec3(am["step"], params, anchors)
            for i in range(cnt):
                cd, cp, cb = _eval_core(lx - step[0] * i, ly - step[1] * i, lz - step[2] * i)
                take = cd < d
                d = np.where(take, cd, d)
                p_arr = np.where(take, cp, p_arr)
                b_arr = np.where(take, cb, b_arr)
        elif am["mode"] == "radial":
            rad = float(eval_expr(am.get("radius", 0.0), params, anchors))
            axis = am.get("axis", "y")
            start_deg = float(eval_expr(am.get("start_deg", 0.0), params, anchors))
            end_deg = float(eval_expr(am.get("end_deg", 360.0), params, anchors))
            for i in range(cnt):
                ang = math.radians(start_deg + (end_deg - start_deg) * (i / max(cnt, 1)))
                ca, sa = math.cos(ang), math.sin(ang)
                if axis == "y":
                    tx = lx * ca + lz * sa - rad
                    ty = ly
                    tz = -lx * sa + lz * ca
                elif axis == "z":
                    tx = lx * ca + ly * sa - rad
                    ty = -lx * sa + ly * ca
                    tz = lz
                else:
                    tx = lx
                    ty = ly * ca + lz * sa - rad
                    tz = -ly * sa + lz * ca
                cd, cp, cb = _eval_core(tx, ty, tz)
                take = cd < d
                d = np.where(take, cd, d)
                p_arr = np.where(take, cp, p_arr)
                b_arr = np.where(take, cb, b_arr)

    # Distance-level modifiers (shell, bevel, noise)
    for m in mods:
        mtype = m["type"]
        if mtype == "shell":
            thick = float(eval_expr(m["thickness"], params, anchors))
            d = np.abs(d) - thick * 0.5
        elif mtype == "bevel":
            rad = float(eval_expr(m["radius"], params, anchors))
            d = d - rad
        elif mtype == "noise":
            amp = float(eval_expr(m.get("amplitude", 1.0), params, anchors))
            cell = float(eval_expr(m.get("cell", 4.0), params, anchors))
            n_seed = fnv1a_32(f"{global_seed}:{node['id']}:noise")
            d = d + amp * _hash_noise_3d(lx, ly, lz, cell, n_seed)

    d = d * scale_f

    # Remap mirrored bones if bone_mirror_map is defined
    if np.any(mirrored_x) and bone_mirror_map:
        rev_bone = {v: k for k, v in bone_map.items()}
        for src_name, dst_name in bone_mirror_map.items():
            if src_name in bone_map and dst_name in bone_map:
                src_i, dst_i = bone_map[src_name], bone_map[dst_name]
                b_arr = np.where(mirrored_x & (b_arr == src_i), dst_i, b_arr)

    return d, p_arr, b_arr


def _apply_morphology(
    occ: np.ndarray,
    pal_id: np.ndarray,
    bone_id: np.ndarray,
    steps: List[Dict[str, Any]],
    excluded_pal_ids: set[int],
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    if not steps:
        return occ, pal_id, bone_id

    for step in steps:
        op = step["op"]
        iters = int(step.get("iterations", 1))
        respect_bone = bool(step.get("respect_bone_boundary", True))
        bones_to_proc = [int(b) for b in np.unique(bone_id) if b > 0] if respect_bone else [0]

        for b in bones_to_proc:
            mask = (bone_id == b) if respect_bone else occ.copy()
            protected = np.isin(pal_id, list(excluded_pal_ids)) & mask if excluded_pal_ids else np.zeros_like(mask)
            work = mask & (~protected)

            if op == "closing":
                new_m = ndimage.binary_closing(work, iterations=iters)
            elif op == "opening":
                new_m = ndimage.binary_opening(work, iterations=iters)
            elif op == "dilate":
                new_m = ndimage.binary_dilation(work, iterations=iters)
            elif op == "erode":
                new_m = ndimage.binary_erosion(work, iterations=iters)
            elif op == "fill_holes":
                new_m = ndimage.binary_fill_holes(work)
            elif op == "keep_largest":
                lbl, n = ndimage.label(mask)
                if n > 1:
                    sizes = np.bincount(lbl.ravel())
                    sizes[0] = 0
                    new_m = lbl == sizes.argmax()
                else:
                    new_m = mask
            elif op == "chamfer_2vox":
                # Remove exposed sharp 1-vox outer corners (26-neighbor count < 10)
                k3 = np.ones((3, 3, 3), dtype=np.uint8)
                neigh = ndimage.convolve(work.astype(np.uint8), k3, mode="constant", cval=0)
                new_m = work & (neigh >= 10)
            else:
                new_m = work

            new_m = new_m | protected
            added = new_m & (~occ)
            removed = mask & (~new_m)
            if np.any(added):
                # Inherit nearest palette color inside this bone
                _, idx = ndimage.distance_transform_edt(~mask, return_indices=True)
                pal_id[added] = pal_id[idx[0][added], idx[1][added], idx[2][added]]
                bone_id[added] = b if respect_bone else bone_id[idx[0][added], idx[1][added], idx[2][added]]
                occ[added] = True
            if np.any(removed):
                occ[removed] = False
                pal_id[removed] = 0
                bone_id[removed] = 0

    return occ, pal_id, bone_id


def _check_limits(doc: Dict[str, Any]) -> None:
    """格子サイズ・ノード数・入れ子深さ・array 回数の上限検査。"""
    gs = doc["space"].get("grid_shape", [64, 96, 64])
    cells = int(gs[0]) * int(gs[1]) * int(gs[2])
    if cells > MAX_GRID_CELLS:
        raise ValueError(f"grid too large: {cells} cells > MAX_GRID_CELLS={MAX_GRID_CELLS}")
    count = 0

    def walk(nodes: List[Dict[str, Any]], depth: int) -> None:
        nonlocal count
        if depth > MAX_NODE_DEPTH:
            raise ValueError(f"node nesting deeper than {MAX_NODE_DEPTH}")
        for nd in nodes:
            count += 1
            if count > MAX_NODES:
                raise ValueError(f"too many nodes (> {MAX_NODES})")
            for m in nd.get("modifiers", []):
                if m.get("type") == "array" and isinstance(m.get("count"), (int, float)) and m["count"] > MAX_ARRAY_COUNT:
                    raise ValueError(f"array count > {MAX_ARRAY_COUNT}")
            walk(nd.get("children", []), depth + 1)

    walk(doc["nodes"], 1)


def occupancy_sha256(c: "CompiledVoxels") -> str:
    """占有・パレット ID・ボーン ID・格子形状を連結した決定論ハッシュ。"""
    h = hashlib.sha256()
    h.update(np.asarray(c.occ.shape, dtype=np.int32).tobytes())
    h.update(np.packbits(c.occ).tobytes())
    h.update(np.ascontiguousarray(c.pal_id).tobytes())
    h.update(np.ascontiguousarray(c.bone_id).tobytes())
    return h.hexdigest()


@dataclass
class Prepared:
    """バックエンド共通の前処理結果（パラメータ・アンカー・パレット/ボーン採番・格子）。"""
    doc: Dict[str, Any]
    params: Dict[str, Any]
    anchors: Dict[str, List[float]]
    palette_names: List[str]
    palette_rgb: List[Tuple[int, int, int]]
    palette_emissive: List[bool]
    pal_map: Dict[str, int]
    excluded_detail_pals: set
    bone_names: List[str]
    bone_map: Dict[str, int]
    bone_mirror_map: Dict[str, str]
    default_bone: str
    density_tier: int
    grounding: str
    shape: Tuple[int, int, int]
    origin_vox: np.ndarray
    seed: int


def prepare(
    doc: Dict[str, Any],
    param_overrides: Optional[Mapping[str, Any]] = None,
    validate: bool = True,
) -> Prepared:
    if validate:
        validate_ir(doc)
    _check_limits(doc)

    params = resolve_params(doc.get("params"), param_overrides)
    anchors = resolve_anchors(doc.get("anchors"), params)

    for c in doc.get("constraints", []):
        ok = bool(eval_expr(c["expr"], params, anchors))
        if not ok and c.get("severity", "error") == "error":
            raise ValueError(f"Constraint failed: {c['id']} ({c['expr']})")

    # パレット（1 始まり、0 = 空）
    palette_names: List[str] = []
    palette_rgb: List[Tuple[int, int, int]] = []
    palette_emissive: List[bool] = []
    pal_map: Dict[str, int] = {}
    excluded_detail_pals: set = set()
    for name, entry in doc["palette"].items():
        idx = len(palette_names) + 1
        pal_map[name] = idx
        palette_names.append(name)
        palette_rgb.append(_hex_to_rgb(entry["hex"]))
        palette_emissive.append(bool(entry.get("emissive", False)))
        tags = set(entry.get("tags", []))
        if "detail_1vox" in tags or "emissive" in tags:
            excluded_detail_pals.add(idx)

    # ボーン（1 始まり、0 = 空）。登録順は全バックエンドで共通でなければならない
    rig = doc.get("rig", {})
    default_bone = rig.get("default_bone", "Root")
    bone_names: List[str] = []
    bone_map: Dict[str, int] = {}

    def _reg_bone(bname: str) -> int:
        if bname not in bone_map:
            bone_map[bname] = len(bone_names) + 1
            bone_names.append(bname)
        return bone_map[bname]

    _reg_bone(default_bone)
    for b in rig.get("bones", []):
        _reg_bone(b)
    for src, dst in rig.get("bone_mirror_map", {}).items():
        _reg_bone(src)
        _reg_bone(dst)

    def _scan_bones(nodes: List[Dict[str, Any]]) -> None:
        for nd in nodes:
            if "bone" in nd:
                _reg_bone(nd["bone"])
            _scan_bones(nd.get("children", []))

    _scan_bones(doc["nodes"])
    if len(bone_names) > 255 or len(palette_names) > 255:
        raise ValueError("palette/bone count must be <= 255")

    space = doc["space"]
    grounding = space["grounding"]
    gx, gy, gz = [int(v) for v in space.get("grid_shape", [64, 96, 64])]
    origin_vox = np.array([-gx * 0.5, 0.0 if grounding == "y0" else -gy * 0.5, -gz * 0.5], dtype=np.float32)
    return Prepared(
        doc=doc, params=params, anchors=anchors,
        palette_names=palette_names, palette_rgb=palette_rgb, palette_emissive=palette_emissive,
        pal_map=pal_map, excluded_detail_pals=excluded_detail_pals,
        bone_names=bone_names, bone_map=bone_map, bone_mirror_map=rig.get("bone_mirror_map", {}),
        default_bone=default_bone, density_tier=int(space["density_tier"]), grounding=grounding,
        shape=(gx, gy, gz), origin_vox=origin_vox, seed=int(doc.get("seed", 0)),
    )


def run_custom_op(prep: Prepared, nd: Dict[str, Any], occ: np.ndarray, pal_id: np.ndarray, bone_id: np.ndarray) -> None:
    """登録済み custom_op を 1 つ実行する（未登録は KeyError。任意ロードはしない）。"""
    op_id = nd["op_id"]
    if op_id not in CUSTOM_OP_REGISTRY:
        raise KeyError(f"Unregistered custom_op: '{op_id}'")
    node_seed = fnv1a_32(f"{prep.seed}:{nd['id']}")
    ctx = CustomOpContext(
        density_tier=prep.density_tier, seed=node_seed, rng=SplitMix32(node_seed),
        params=prep.params, anchors=prep.anchors, palette_to_idx=prep.pal_map,
        bone_to_idx=prep.bone_map, origin_vox=prep.origin_vox,
    )
    eval_args: Dict[str, Any] = {}
    for k, v in nd.get("args", {}).items():
        if isinstance(v, str) and v not in prep.pal_map and v not in prep.bone_map:
            if v.isidentifier() and v not in prep.params and v != "pi":
                eval_args[k] = v  # 素の識別子はリテラル文字列として扱う
            else:
                eval_args[k] = eval_expr(v, prep.params, prep.anchors)  # 式エラーは握りつぶさない
        else:
            eval_args[k] = v
    CUSTOM_OP_REGISTRY[op_id](ctx, occ, pal_id, bone_id, eval_args)


def finalize(prep: Prepared, occ: np.ndarray, pal_id: np.ndarray, bone_id: np.ndarray) -> CompiledVoxels:
    """モルフォロジー後処理とソケット解決（全バックエンド共通）。"""
    doc = prep.doc
    occ, pal_id, bone_id = _apply_morphology(
        occ, pal_id, bone_id, doc.get("morphology", []), prep.excluded_detail_pals)
    sockets = {k: eval_vec3(v, prep.params, prep.anchors) for k, v in doc.get("rig", {}).get("sockets", {}).items()}
    return CompiledVoxels(
        occ=occ, pal_id=pal_id, bone_id=bone_id,
        palette_names=prep.palette_names, palette_rgb=prep.palette_rgb, palette_emissive=prep.palette_emissive,
        bone_names=prep.bone_names, origin_vox=prep.origin_vox, density_tier=prep.density_tier,
        grounding=prep.grounding, anchors=prep.anchors, sockets=sockets, params=prep.params,
        asset_id=doc["asset_id"],
    )


def compile_ir_numpy(
    doc: Dict[str, Any],
    param_overrides: Optional[Mapping[str, Any]] = None,
    validate: bool = True,
) -> CompiledVoxels:
    prep = prepare(doc, param_overrides, validate)
    gx, gy, gz = prep.shape
    o = prep.origin_vox
    xs = o[0] + np.arange(gx, dtype=np.float32) + 0.5
    ys = o[1] + np.arange(gy, dtype=np.float32) + 0.5
    zs = o[2] + np.arange(gz, dtype=np.float32) + 0.5
    px, py, pz = np.meshgrid(xs, ys, zs, indexing="ij")

    occ = np.zeros((gx, gy, gz), dtype=bool)
    pal_id = np.zeros((gx, gy, gz), dtype=np.uint8)
    bone_id = np.zeros((gx, gy, gz), dtype=np.uint8)

    # トップレベルノードは order 昇順の「上書き（painter）」順で評価する
    for nd in sorted(prep.doc["nodes"], key=lambda n: n.get("order", 0)):
        if nd["kind"] == "custom_op":
            run_custom_op(prep, nd, occ, pal_id, bone_id)
            continue
        d, npal, nbone = _evaluate_node_sdf(
            nd, px, py, pz, prep.params, prep.anchors, prep.pal_map, prep.bone_map,
            prep.bone_mirror_map, 1, prep.bone_map[prep.default_bone], prep.seed,
        )
        inside = d <= 0.0
        if nd.get("paint_only", False):
            mask = inside & occ
            pal_id[mask] = npal[mask]
        else:
            occ[inside] = True
            pal_id[inside] = npal[inside]
            bone_id[inside] = nbone[inside]
    return finalize(prep, occ, pal_id, bone_id)
