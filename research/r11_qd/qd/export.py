"""Elite → 既存の GLB 出力経路への橋渡し（独自メッシュ書き出しは持たない）。

- 静的タイル資産（樹木・樽・井戸）: `srpg_terrain_builder.export_static_voxel_glb`（Froxel → 座標正規化 → Khronos）
- 片手剣: 凍結済み基準の `export_standalone_weapon_glb`（Grip 原点・計測点ノード付き、greedy mesh は base3h_ref）
どちらも出力後に Khronos 0 errors / 0 warnings と法線を検証し、結果を返す（不合格は例外にせず記録）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

from .interfaces import GeneratorAdapter, VoxelAsset

ROOT = Path(__file__).resolve().parents[3]


def _scripts_on_path() -> None:
    p = str(ROOT / "scripts")
    if p not in sys.path:
        sys.path.insert(0, p)


def regenerate(gen: GeneratorAdapter, recipe: Dict[str, Any], expected_hash: str | None = None) -> VoxelAsset:
    asset = gen.generate(recipe["genotype"], recipe["seed"], asset_id=recipe.get("asset_id", ""))
    if expected_hash is not None and asset.content_hash() != expected_hash:
        raise RuntimeError(f"regeneration hash mismatch: {asset.content_hash()} != {expected_hash}")
    return asset


def export_asset(asset: VoxelAsset, out_dir: Path, name: str) -> Dict[str, Any]:
    _scripts_on_path()
    from run_phase6_mesh_opt import inspect_glb_deep
    from vox_io import write_vox

    out_dir = Path(out_dir).resolve()
    glb, vox = out_dir / "glb" / f"{name}.glb", out_dir / "vox" / f"{name}.vox"
    glb.parent.mkdir(parents=True, exist_ok=True)
    vox.parent.mkdir(parents=True, exist_ok=True)
    kind = asset.metadata.get("export", {}).get("kind")
    info: Dict[str, Any] = {"name": name, "kind": kind}
    if kind == "static_tile":
        from glb_pivot import restore_tile_pivot
        from srpg_terrain_builder import export_static_voxel_glb
        tile = int(asset.metadata["export"]["tile_vox"])
        res = export_static_voxel_glb(asset.grid, asset.palette, vox, glb, tile, top_z_vox=0)
        if asset.metadata["export"].get("restore_pivot"):
            restore_tile_pivot(glb, asset.grid, tile)
        info.update(vertices=res.get("vertices"), draw_calls=res.get("draw_calls"))
    elif kind == "sword_1h_standalone":
        import build_voxel_base3h_ref as ref
        from .adapters.sword1h import _load
        mod = _load()
        spec = mod.WeaponSpec(**asset.metadata["export"]["weapon_spec"])
        res = mod.export_standalone_weapon_glb(glb, ref.greedy_mesh_part, spec)
        write_vox(vox, asset.grid, asset.palette)
        info.update(vertices=res["vertices"], triangles=res["triangles"], grip_origin_preserved=True)
    else:
        raise ValueError(f"asset '{asset.asset_id}' has no export route (kind={kind})")
    deep = inspect_glb_deep(glb)
    info.update(glb=str(glb), vox=str(vox), khronos_errors=deep["khronos_errors"],
                khronos_warnings=deep["khronos_warnings"], normals_valid=bool(deep["normals_valid"]),
                triangles=deep.get("triangles"),
                content_hash=asset.content_hash(), geometry_hash=asset.geometry_hash(),
                gate_passed=bool(deep["khronos_errors"] == 0 and deep["khronos_warnings"] == 0 and deep["normals_valid"]))
    return info


def export_archive(archive_json: Path, gen: GeneratorAdapter, out_dir: Path, limit: int | None = None) -> Dict[str, Any]:
    data = json.loads(archive_json.read_text(encoding="utf-8"))
    elites = data["elites"]
    if limit and len(elites) > limit:  # セル順に等間隔で選ぶ（フィットネス上位への偏りを避ける）
        step = len(elites) / limit
        elites = [elites[int(i * step)] for i in range(limit)]
    rows = []
    for e in elites:
        asset = regenerate(gen, e["recipe"], e["content_hash"])
        rows.append({**export_asset(asset, out_dir, e["asset_id"]), "cell": e["cell"], "fitness": e["fitness"],
                     "bd": e["bd"], "recipe": e["recipe"]})
    manifest = {"archive": archive_json.name, "category": data["category"], "algorithm": data["algorithm"],
                "seed": data["seed"], "exported": len(rows), "all_gates_passed": all(r["gate_passed"] for r in rows),
                "assets": rows}
    (out_dir / "export_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest


def export_selection(selection_json: Path, gen: GeneratorAdapter, out_dir: Path) -> Dict[str, Any]:
    """カタログで人が選んだ候補（レシピ）を再生成して既存経路で出力する。遺伝子型を手で編集したレシピも可。"""
    sel = json.loads(selection_json.read_text(encoding="utf-8"))
    rows = []
    for e in sel["selected"]:
        asset = regenerate(gen, e["recipe"])
        rows.append({**export_asset(asset, out_dir, e["asset_id"]), "recipe": e["recipe"]})
    manifest = {"category": sel["category"], "exported": len(rows),
                "all_gates_passed": all(r["gate_passed"] for r in rows), "assets": rows}
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    (Path(out_dir) / "export_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return manifest
