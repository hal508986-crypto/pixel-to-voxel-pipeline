"""L1 幾何: 回転不変ミクセル検出・ネイティブ格子での連結成分・接地。numpy のみ。

連結成分は「ボクセル格子へ丸めた頂点を共有するか」で判定する。格子解像度を落とさないため、
細い武器（80 vox 長の剣など）が粗いグリッドで分断される偽陽性が構造的に起きない（S00 の既知欠陥）。
"""
from __future__ import annotations

import numpy as np

MIXEL_RESIDUAL_VOX = 0.08


def mixel_stats(verts: np.ndarray, tris: np.ndarray, vox_per_meter: float) -> dict:
    """各三角形の短い 2 辺（ボクセル面の直交 2 辺）が整数 vox 長からずれる割合。回転しても値は変わらない（リグ付き用）。

    斜面（脚長 √2・√5 …）を含む静的形状では偽陽性になるため、静的プロップは `lattice_alignment_stats` を使う。"""
    empty = {"expected_vox_per_meter": vox_per_meter, "mixel_ratio": 0.0, "p95_residual_vox": 0.0,
             "max_residual_vox": 0.0, "off_grid_edges": 0, "edges_measured": 0}
    if len(verts) == 0 or len(tris) == 0:
        return empty
    v0, v1, v2 = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    edges = np.sort(np.stack([np.linalg.norm(v1 - v0, axis=1), np.linalg.norm(v2 - v1, axis=1),
                              np.linalg.norm(v0 - v2, axis=1)], axis=1), axis=1)
    legs = edges[:, :2].ravel() * vox_per_meter
    legs = legs[legs > 1e-4]
    if len(legs) == 0:
        return empty
    res = np.abs(legs - np.maximum(1.0, np.round(legs)))
    off = res > MIXEL_RESIDUAL_VOX
    return {"expected_vox_per_meter": vox_per_meter, "mixel_ratio": round(float(off.mean()), 4),
            "p95_residual_vox": round(float(np.percentile(res, 95)), 4), "max_residual_vox": round(float(res.max()), 4),
            "off_grid_edges": int(off.sum()), "edges_measured": int(len(legs))}


def lattice_alignment_stats(verts: np.ndarray, vox_per_meter: float) -> dict:
    """頂点が vox 格子へ整列しているか（静的・非回転メッシュ用。斜面は頂点が格子上にあれば正常）。回転した部位があると偽陽性になる。"""
    if len(verts) == 0:
        return {"mixel_ratio": 0.0, "p95_residual_vox": 0.0, "max_residual_vox": 0.0, "off_grid_vertices": 0, "vertices_measured": 0}
    g = verts * vox_per_meter
    worst = np.zeros(len(g))
    for a in range(3):
        f = np.mod(g[:, a], 1.0)
        hist, edges = np.histogram(f, bins=50, range=(0.0, 1.0))
        phase = (np.argmax(hist) + 0.5) / 50.0  # 最頻位相（頂点の大半が格子上にある前提）
        d = f - phase
        d -= np.round(d)
        worst = np.maximum(worst, np.abs(d))
    off = worst > MIXEL_RESIDUAL_VOX
    return {"mixel_ratio": round(float(off.mean()), 4), "p95_residual_vox": round(float(np.percentile(worst, 95)), 4),
            "max_residual_vox": round(float(worst.max()), 4), "off_grid_vertices": int(off.sum()), "vertices_measured": int(len(g))}


def _label_components(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """無向グラフ(n 頂点, 辺 a-b)の連結成分ラベル。ポインタジャンプ付き最小ラベル伝播。"""
    lab = np.arange(n)
    for _ in range(64 + int(np.log2(max(n, 2))) * 4):
        m = np.minimum(lab[a], lab[b])
        new = lab.copy()
        np.minimum.at(new, a, m)
        np.minimum.at(new, b, m)
        new = new[new]  # pointer jumping
        if np.array_equal(new, lab):
            break
        lab = new
    return lab


def lattice_components(verts: np.ndarray, tris: np.ndarray, vox_per_meter: float) -> dict:
    """頂点を vox 格子へ丸め、三角形が結ぶ格子点の連結成分を数える。"""
    if len(verts) == 0 or len(tris) == 0:
        return {"count": 0, "detached_triangle_ratio": 0.0, "triangles_per_component": []}
    q = np.round(verts * vox_per_meter).astype(np.int64)
    _, inv = np.unique(q, axis=0, return_inverse=True)
    inv = inv.ravel()
    n = int(inv.max()) + 1
    t = inv[tris]
    a = np.concatenate([t[:, 0], t[:, 1], t[:, 2]])
    b = np.concatenate([t[:, 1], t[:, 2], t[:, 0]])
    lab = _label_components(n, a, b)
    tri_lab = lab[t[:, 0]]
    uniq, counts = np.unique(tri_lab, return_counts=True)
    counts = np.sort(counts)[::-1]
    return {"count": int(len(uniq)), "detached_triangle_ratio": round(float(counts[1:].sum() / counts.sum()), 5),
            "triangles_per_component": [int(c) for c in counts[:8]]}


def grounding_level(min_y_m: float, *, tol_ok: float, tol_fail: float) -> str:
    d = abs(min_y_m)
    return "ok" if d <= tol_ok else ("drift" if d <= tol_fail else "violation")


def evaluate(verts: np.ndarray, tris: np.ndarray, profile: dict):
    """プロファイルに沿って L1 を評価する。新規指標のため finding は全て shadow（昇格は profile.promoted_codes）。"""
    import time
    from .schema import Finding, LayerResult
    t0 = time.perf_counter()
    L = "L1"
    if len(verts) == 0:
        return LayerResult.skipped(L, "メッシュが空")
    vpm = float(profile["vox_per_meter"])
    fs: list = []
    min_y = float(verts[:, 1].min())
    if profile.get("check_grounding") and not profile.get("allow_floating"):
        lvl = grounding_level(min_y, tol_ok=0.015, tol_fail=0.05)
        if lvl != "ok":
            fs.append(Finding("L1_GROUNDING", L, "shadow", f"min_y={min_y:.4f} m（{lvl}）", min_y, 0.05))
    mode = profile.get("mixel_mode", "leg")
    mx = lattice_alignment_stats(verts, vpm) if mode == "lattice" else mixel_stats(verts, tris, vpm)
    mx["mode"] = mode
    if mx["mixel_ratio"] > float(profile.get("max_mixel_ratio", 0.05)):
        fs.append(Finding("L1_MIXEL", L, "shadow", f"{vpm:g} vox/m 格子から外れた辺 {mx['mixel_ratio']*100:.1f}%", mx["mixel_ratio"], profile.get("max_mixel_ratio", 0.05)))
    comp = lattice_components(verts, tris, vpm)
    if not profile.get("allow_floating") or comp["count"] > int(profile.get("max_components", 1)):
        if comp["count"] > int(profile.get("max_components", 1)) and comp["detached_triangle_ratio"] > float(profile.get("max_detached_triangle_ratio", 0.02)):
            fs.append(Finding("L1_FLOATING_COMPONENTS", L, "shadow",
                              f"連結成分 {comp['count']}（許容 {profile.get('max_components', 1)}）、分離面比 {comp['detached_triangle_ratio']:.3f}",
                              comp["count"], profile.get("max_components", 1)))
    return LayerResult(L, findings=fs, elapsed_ms=(time.perf_counter() - t0) * 1000,
                       metrics={"min_y_m": round(min_y, 4), "mixel": mx, "components": comp, "triangles": int(len(tris))})
