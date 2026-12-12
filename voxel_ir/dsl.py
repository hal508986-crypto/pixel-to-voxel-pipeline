"""IR 辞書を組み立てる薄い Python ヘルパ（任意）。出力は通常の IR JSON と同じ辞書。

IR 自体にはインスタンス化（マクロ）が無いため、同じ部品を繰り返す資産は、この種の生成コードで
JSON を出力する（生成コード＋JSON の両方を比較対象にすること）。
"""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

Expr = Any


def at(x: Expr = 0, y: Expr = 0, z: Expr = 0, **extra: Any) -> Dict[str, Any]:
    return {"translate": [x, y, z], **extra}


def box(id: str, material: str, size: Sequence[Expr], pos: Sequence[Expr], order: int = 0, **kw: Any) -> Dict[str, Any]:
    return {"id": id, "kind": "primitive", "shape": "box", "size": list(size), "material": material,
            "transform": at(*pos), "order": order, **kw}


def prism(id: str, material: str, axis: str, depth: Expr, polygon: List[Sequence[Expr]], order: int = 0,
          pos: Sequence[Expr] = (0, 0, 0), **kw: Any) -> Dict[str, Any]:
    return {"id": id, "kind": "primitive", "shape": "extrude", "axis": axis, "depth": depth,
            "polygon_2d": [list(p) for p in polygon], "material": material, "transform": at(*pos), "order": order, **kw}


def document(asset_id: str, nodes: List[Dict[str, Any]], palette: Dict[str, str], grid: Sequence[int],
             params: Dict[str, Dict[str, Any]] | None = None, density_tier: int = 24, description: str = "",
             rig: Dict[str, Any] | None = None, anchors: Dict[str, Any] | None = None, seed: int = 0) -> Dict[str, Any]:
    doc: Dict[str, Any] = {
        "ir_version": "1.1", "asset_id": asset_id, "description": description, "seed": seed,
        "space": {"density_tier": density_tier, "grid_shape": list(grid), "grounding": "y0"},
        "palette": {k: {"hex": v} for k, v in palette.items()},
        "nodes": nodes,
    }
    if params:
        doc["params"] = params
    if anchors:
        doc["anchors"] = anchors
    if rig:
        doc["rig"] = rig
    return doc
