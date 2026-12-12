"""決定論的な形状・位相・色・多視点シルエット特徴量（BD 候補と評価入力）。

色指標は評価（読みやすさ）にのみ使い、既定の Behavior Descriptor には含めない
（色をBDにすると形状多様性が低下し、色違いが多様性として数えられるため）。
"""
from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

import numpy as np
from scipy import ndimage

from .interfaces import FeatureExtractor, VoxelAsset

_S6 = ndimage.generate_binary_structure(3, 1)

# BD として使える特徴量の既定範囲（比較中は固定。範囲外は Archive 側で out_of_range として数える）
DEFAULT_BD_BOUNDS: Dict[str, Tuple[float, float]] = {
    "aspect_hw": (0.2, 8.0),
    "robust_aspect_hw": (0.2, 8.0),
    "aspect_wd": (0.2, 6.0),
    "symmetry_x": (0.0, 1.0),
    "compactness": (0.0, 1.0),
    "occupancy": (0.0, 1.0),
    "front_sil_ratio": (0.0, 1.0),
    "side_sil_ratio": (0.0, 1.0),
    "top_sil_ratio": (0.0, 1.0),
    "pca_elongation": (0.0, 1.0),
    "pca_flatness": (0.0, 1.0),
    "protrusion_ratio": (0.0, 1.0),
    "curvature_camber": (0.0, 0.5),
    "com_z_norm": (0.0, 1.0),
    "voxel_log10": (1.0, 5.5),
    "com_long_norm": (0.0, 1.0),
    "bbox_long": (10.0, 120.0),
    "bbox_w": (1.0, 64.0),
    "bbox_d": (1.0, 120.0),
    "bbox_h": (1.0, 120.0),
}

_ZERO_KEYS = (
    "voxel_count bbox_w bbox_d bbox_h robust_w robust_d robust_h aspect_hw robust_aspect_hw aspect_wd occupancy "
    "front_sil_ratio side_sil_ratio top_sil_ratio surface_area compactness com_z_norm symmetry_x pca_elongation "
    "pca_flatness com_long_norm bbox_long protrusion_ratio curvature_camber spike_noise_ratio cc6_count largest_cc6_ratio unique_colors "
    "color_entropy color_edge_ratio voxel_log10"
).split()


class GeometryFeatureExtractor(FeatureExtractor):
    def __init__(self, bd_names: Sequence[str] = ("aspect_hw", "symmetry_x"),
                 bd_bounds: Sequence[Tuple[float, float]] | None = None):
        self._names = tuple(bd_names)
        self._bounds = list(bd_bounds) if bd_bounds is not None else [DEFAULT_BD_BOUNDS[n] for n in self._names]

    def bd_names(self) -> Tuple[str, ...]:
        return self._names

    def bd_bounds(self) -> List[Tuple[float, float]]:
        return list(self._bounds)

    def features(self, asset: VoxelAsset) -> Dict[str, float]:
        return extract_features(asset)


def extract_features(asset: VoxelAsset) -> Dict[str, float]:
    grid = asset.grid
    n = int((grid > 0).sum())
    if n == 0:
        return {k: 0.0 for k in _ZERO_KEYS}
    xs, ys, zs = np.nonzero(grid > 0)
    x0, y0, z0 = int(xs.min()), int(ys.min()), int(zs.min())
    sub = grid[x0:xs.max() + 1, y0:ys.max() + 1, z0:zs.max() + 1]
    occ = sub > 0
    w, d, h = occ.shape

    def robust(a: np.ndarray) -> float:
        return float(np.percentile(a, 95) - np.percentile(a, 5) + 1.0)

    rw, rd, rh = robust(xs), robust(ys), robust(zs)
    # 最長軸方向の重心位置（0=一端, 1=他端）。武器の「先端寄り/柄寄り」等の重量配分を表す向き非依存の指標
    long_axis = int(np.argmax([w, d, h]))
    coord = (xs - x0, ys - y0, zs - z0)[long_axis]
    com_long = float((coord.mean() + 0.5) / float((w, d, h)[long_axis]))
    occupancy = n / float(w * d * h)
    front, side, top = occ.any(axis=1), occ.any(axis=0), occ.any(axis=2)

    adj = [int((occ[:-1] & occ[1:]).sum()) if w > 1 else 0,
           int((occ[:, :-1] & occ[:, 1:]).sum()) if d > 1 else 0,
           int((occ[:, :, :-1] & occ[:, :, 1:]).sum()) if h > 1 else 0]
    surface = float(6 * n - 2 * sum(adj))
    compactness = float(min(1.0, 6.0 * n ** (2.0 / 3.0) / max(1.0, surface)))

    flipped = occ[::-1]
    symmetry = float((occ & flipped).sum()) / max(1.0, float((occ | flipped).sum()))

    pts = np.stack([xs - xs.mean(), ys - ys.mean(), zs - zs.mean()], axis=1).astype(np.float64)
    if n >= 4:
        ev = np.sort(np.maximum(np.linalg.eigvalsh(pts.T @ pts / n), 1e-9))[::-1]
        elong, flat = float(1.0 - np.sqrt(ev[1] / ev[0])), float(1.0 - np.sqrt(ev[2] / ev[0]))
    else:
        elong = flat = 0.0

    deg = ndimage.convolve(occ.astype(np.uint8), _S6.astype(np.uint8), mode="constant", cval=0) - occ.astype(np.uint8)
    spike = float(((deg <= 1) & occ).sum()) / n
    eroded = ndimage.binary_erosion(occ, structure=_S6)
    opened = ndimage.binary_dilation(eroded, structure=_S6) & occ
    protrusion = float(1.0 - opened.sum() / n)

    lbl, ncc = ndimage.label(occ, structure=_S6)
    largest = float(np.bincount(lbl.ravel())[1:].max()) / n if ncc else 0.0

    camber = 0.0
    if h >= 6:
        k = min(12, h)
        edges = np.linspace(0, h, k + 1, dtype=int)
        centers = []
        for i in range(k):
            sl = occ[:, :, edges[i]:max(edges[i] + 1, edges[i + 1])]
            if sl.any():
                ix, iy, iz = np.nonzero(sl)
                centers.append(np.array([ix.mean(), iy.mean(), edges[i] + iz.mean()]))
        if len(centers) >= 3:
            axis = centers[-1] - centers[0]
            length = float(np.linalg.norm(axis))
            if length > 1e-4:
                u = axis / length
                dev = max(float(np.linalg.norm((c - centers[0]) - np.dot(c - centers[0], u) * u)) for c in centers[1:-1])
                camber = float(min(1.0, dev / length))

    # 色（表面のみ）
    idx = sub[occ & (deg < 6)]
    if len(idx):
        _, cnt = np.unique(idx, return_counts=True)
        p = cnt / cnt.sum()
        entropy, ncolors = float(-(p * np.log2(p)).sum()), float(len(cnt))
    else:
        entropy = ncolors = 0.0
    dx = int(((sub[:-1] != sub[1:]) & occ[:-1] & occ[1:]).sum()) if w > 1 else 0
    dy = int(((sub[:, :-1] != sub[:, 1:]) & occ[:, :-1] & occ[:, 1:]).sum()) if d > 1 else 0
    dz = int(((sub[:, :, :-1] != sub[:, :, 1:]) & occ[:, :, :-1] & occ[:, :, 1:]).sum()) if h > 1 else 0
    edge_ratio = float(dx + dy + dz) / max(1, sum(adj))

    return {
        "voxel_count": float(n), "voxel_log10": float(np.log10(n)),
        "bbox_w": float(w), "bbox_d": float(d), "bbox_h": float(h),
        "robust_w": rw, "robust_d": rd, "robust_h": rh,
        "aspect_hw": h / max(1.0, w), "robust_aspect_hw": rh / max(1.0, rw), "aspect_wd": w / max(1.0, d),
        "occupancy": occupancy, "com_long_norm": com_long, "bbox_long": float(max(w, d, h)),
        "front_sil_ratio": float(front.sum()) / (w * h), "side_sil_ratio": float(side.sum()) / (d * h),
        "top_sil_ratio": float(top.sum()) / (w * d),
        "surface_area": surface, "compactness": compactness,
        "com_z_norm": float((zs.mean() - z0 + 0.5) / max(1.0, float(h))),
        "symmetry_x": symmetry, "pca_elongation": elong, "pca_flatness": flat,
        "protrusion_ratio": protrusion, "curvature_camber": camber,
        "spike_noise_ratio": spike, "cc6_count": float(ncc), "largest_cc6_ratio": largest,
        "unique_colors": ncolors, "color_entropy": entropy, "color_edge_ratio": edge_ratio,
    }


def silhouette_signature(asset: VoxelAsset, size: int = 32) -> np.ndarray:
    """前・側・上の3視点の二値シルエットを size×size（縦横比維持・中央寄せ）に正規化した (3,size,size) 配列。"""
    occ = asset.grid > 0
    out = np.zeros((3, size, size), dtype=bool)
    if not occ.any():
        return out
    xs, ys, zs = np.nonzero(occ)
    sub = occ[xs.min():xs.max() + 1, ys.min():ys.max() + 1, zs.min():zs.max() + 1]
    # 画像として見たときに縦=Z（前・側）/ 縦=Y（上）になるよう転置
    for v, m in enumerate((sub.any(axis=1).T, sub.any(axis=0).T, sub.any(axis=2).T)):
        hh, ww = m.shape
        scale = (size - 2) / float(max(hh, ww))
        nh, nw = max(1, int(round(hh * scale))), max(1, int(round(ww * scale)))
        ri = np.minimum(hh - 1, (np.arange(nh) / scale).astype(int))
        ci = np.minimum(ww - 1, (np.arange(nw) / scale).astype(int))
        r0, c0 = (size - nh) // 2, (size - nw) // 2
        out[v, r0:r0 + nh, c0:c0 + nw] = m[np.ix_(ri, ci)]
    return out


def silhouette_distance(a: np.ndarray, b: np.ndarray) -> float:
    """3視点の平均 (1 - IoU)。色・内部構造には不感で、形状の見た目の差だけを測る独立指標。"""
    ds = []
    for va, vb in zip(a, b):
        union = int((va | vb).sum())
        ds.append(0.0 if union == 0 else 1.0 - float((va & vb).sum()) / union)
    return float(np.mean(ds))


def mean_pairwise_silhouette_distance(sigs: Sequence[np.ndarray], near_dup_threshold: float = 0.05) -> Dict[str, float]:
    n = len(sigs)
    if n < 2:
        return {"mean_sil_dist": 0.0, "near_duplicate_rate": 0.0, "pairs": 0.0}
    dists = [silhouette_distance(sigs[i], sigs[j]) for i in range(n) for j in range(i + 1, n)]
    arr = np.array(dists)
    return {"mean_sil_dist": float(arr.mean()), "near_duplicate_rate": float((arr < near_dup_threshold).mean()),
            "pairs": float(len(arr))}
