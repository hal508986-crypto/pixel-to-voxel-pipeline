"""分離成分 → 剛体クラスタ（連結・サイズ上限）＋Compound Box コライダー＋極小破片の演出降格。

- 剛体は「6近傍連結かつ max_cluster_voxels 以下」のクラスタ。1 voxel = 1剛体にはしない。
- コライダーはクラスタを貪欲に覆う軸整列Box群（voxel厳密・重複なし）。Box数が上限なら分割し直す。
- min_body_voxels 未満・max_bodies 超過分は演出層(粒子)へ降格。降格しても占有は二重計上しない。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

import numpy as np
from scipy import ndimage

from .materials import load_materials

_S6 = ndimage.generate_binary_structure(3, 1)


@dataclass(frozen=True)
class FragmentConfig:
    max_cluster_voxels: int = 1024
    min_body_voxels: int = 6
    max_bodies: int = 64
    max_boxes_per_body: int = 48


@dataclass
class Body:
    voxel_idx: np.ndarray
    coords: np.ndarray
    visual: np.ndarray
    material: np.ndarray
    mass_kg: float
    com_vox: np.ndarray
    inertia: np.ndarray
    boxes: List[Tuple[Tuple[int, int, int], Tuple[int, int, int]]]


@dataclass
class FragmentSet:
    bodies: List[Body] = field(default_factory=list)
    particle_idx: np.ndarray = field(default_factory=lambda: np.zeros(0, np.int64))
    particle_visual: np.ndarray = field(default_factory=lambda: np.zeros(0, np.uint8))
    particle_material: np.ndarray = field(default_factory=lambda: np.zeros(0, np.uint8))

    @property
    def particle_voxel_count(self) -> int:
        return int(self.particle_idx.size)


def box_cover(coords: np.ndarray) -> List[Tuple[Tuple[int, int, int], Tuple[int, int, int]]]:
    """6近傍とは無関係に voxel 集合を軸整列Boxで厳密に覆う（貪欲・重複なし）。"""
    lo = coords.min(0)
    shape = tuple((coords.max(0) - lo + 1).tolist())
    filled = np.zeros(shape, bool)
    c = coords - lo
    filled[c[:, 0], c[:, 1], c[:, 2]] = True
    boxes = []
    order = np.lexsort((c[:, 0], c[:, 1], c[:, 2]))  # z,y,x 昇順
    for i in order:
        x, y, z = (int(v) for v in c[i])
        if not filled[x, y, z]:
            continue
        x1 = x
        while x1 + 1 < shape[0] and filled[x1 + 1, y, z]:
            x1 += 1
        y1 = y
        while y1 + 1 < shape[1] and filled[x:x1 + 1, y1 + 1, z].all():
            y1 += 1
        z1 = z
        while z1 + 1 < shape[2] and filled[x:x1 + 1, y:y1 + 1, z1 + 1].all():
            z1 += 1
        filled[x:x1 + 1, y:y1 + 1, z:z1 + 1] = False
        boxes.append(((x + lo[0], y + lo[1], z + lo[2]), (x1 + lo[0], y1 + lo[1], z1 + lo[2])))
    return boxes


def inertia_tensor(coords: np.ndarray, mass: np.ndarray, voxel_size: float) -> np.ndarray:
    """質量中心まわりの慣性テンソル（各voxelは一様立方体）。"""
    com = (coords * mass[:, None]).sum(0) / mass.sum()
    p = (coords - com) * voxel_size
    r2 = (p ** 2).sum(1)
    I = np.eye(3) * (mass * r2).sum() - np.einsum("n,ni,nj->ij", mass, p, p)
    I += np.eye(3) * (mass * voxel_size ** 2 / 6.0).sum()
    return I


def _components(coords: np.ndarray) -> List[np.ndarray]:
    lo = coords.min(0)
    c = coords - lo
    m = np.zeros(tuple((c.max(0) + 1).tolist()), bool)
    m[c[:, 0], c[:, 1], c[:, 2]] = True
    labels, n = ndimage.label(m, structure=_S6)
    lab = labels[c[:, 0], c[:, 1], c[:, 2]]
    return [np.flatnonzero(lab == k) for k in range(1, n + 1)]


def split_connected_clusters(coords: np.ndarray, max_voxels: int) -> List[np.ndarray]:
    """coords への添字配列のリスト。各群は6近傍連結で max_voxels 以下。決定論。"""
    out: List[np.ndarray] = []

    def rec(ids: np.ndarray):
        for comp in _components(coords[ids]):
            sub = ids[comp]
            if len(sub) <= max_voxels:
                out.append(sub)
                continue
            c = coords[sub]
            ax = int(np.argmax(c.max(0) - c.min(0)))
            order = np.lexsort((c[:, (ax + 2) % 3], c[:, (ax + 1) % 3], c[:, ax]))
            half = len(sub) // 2
            rec(sub[order[:half]])
            rec(sub[order[half:]])

    rec(np.arange(len(coords)))
    return out


def _make_bodies(coords, idx, vis, mat, density, voxel_size, cfg, max_voxels) -> List[Body]:
    bodies = []
    for g in split_connected_clusters(coords, max_voxels):
        c = coords[g]
        boxes = box_cover(c)
        if len(boxes) > cfg.max_boxes_per_body and len(g) > cfg.min_body_voxels * 2:
            bodies += _make_bodies(c, idx[g], vis[g], mat[g], density, voxel_size, cfg, max(len(g) // 2, 1))
            continue
        mass = density[mat[g]] * voxel_size ** 3
        com = (c * mass[:, None]).sum(0) / mass.sum()
        bodies.append(Body(idx[g], c, vis[g], mat[g], float(mass.sum()), com,
                           inertia_tensor(c.astype(float), mass, voxel_size), boxes))
    return bodies


def build_fragments(components: Sequence[np.ndarray], payloads: Sequence[Tuple[np.ndarray, np.ndarray]],
                    dims, tile_vox: int, cfg: FragmentConfig = FragmentConfig()) -> FragmentSet:
    density = np.zeros(256)
    for m in load_materials():
        density[m["id"]] = m["density"]
    voxel_size = 1.0 / tile_vox
    sx, sy, _ = dims
    bodies: List[Body] = []
    demoted = []
    total = int(sum(len(c) for c in components))
    # 大崩落では上限個数に収まるようクラスタを大きくする（粒子へ大量降格しない）
    max_cluster = max(cfg.max_cluster_voxels, int(np.ceil(total / cfg.max_bodies * 1.5)))
    for comp, (vis, mat) in zip(components, payloads):
        comp = np.asarray(comp, np.int64)
        coords = np.stack([comp % sx, (comp // sx) % sy, comp // (sx * sy)], axis=1)
        for b in _make_bodies(coords, comp, vis, mat, density, voxel_size, cfg, max_cluster):
            (bodies if len(b.voxel_idx) >= cfg.min_body_voxels else demoted).append(b)
    bodies.sort(key=lambda b: (-len(b.voxel_idx), int(b.voxel_idx[0])))
    demoted += bodies[cfg.max_bodies:]
    bodies = bodies[:cfg.max_bodies]
    fs = FragmentSet(bodies=bodies)
    if demoted:
        fs.particle_idx = np.concatenate([b.voxel_idx for b in demoted])
        fs.particle_visual = np.concatenate([b.visual for b in demoted])
        fs.particle_material = np.concatenate([b.material for b in demoted])
    return fs
