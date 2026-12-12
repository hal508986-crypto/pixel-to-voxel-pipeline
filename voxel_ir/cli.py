"""Voxel IR コマンドラインインターフェース: inspect / build。

  python -m voxel_ir inspect <ir.json> [--json]
  python -m voxel_ir build   <ir.json> [--param k=v ...] [--backend numpy] --out-dir DIR

出力は out-dir 配下のみ（既存 outputs/ 規約に従い gitignore 対象に置く）。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from .api import compile_ir  # custom_ops を登録する
from .backend_numpy import occupancy_sha256, validate_ir


def _load(path: str) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _parse_params(items: List[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for it in items:
        if "=" not in it:
            raise SystemExit(f"--param は key=value 形式: {it!r}")
        k, v = it.split("=", 1)
        out[k] = _num(v)
    return out


def _num(v: str) -> Any:
    if v.lower() in ("true", "false"):
        return v.lower() == "true"
    try:
        return float(v)
    except ValueError:
        raise SystemExit(f"数値/真偽値以外のパラメータ値は未対応: {v!r}")


def cmd_inspect(args: argparse.Namespace) -> int:
    doc = _load(args.ir)
    validate_ir(doc)
    info = {
        "asset_id": doc["asset_id"],
        "ir_version": doc["ir_version"],
        "seed": doc.get("seed", 0),
        "density_tier": doc["space"]["density_tier"],
        "grid_shape": doc["space"].get("grid_shape"),
        "params": doc.get("params", {}),
        "palette": list(doc["palette"].keys()),
        "bones": doc.get("rig", {}).get("bones", []),
        "sockets": list(doc.get("rig", {}).get("sockets", {}).keys()),
        "custom_ops": sorted({n["op_id"] for n in _walk(doc["nodes"]) if n.get("kind") == "custom_op"}),
    }
    print(json.dumps(info, ensure_ascii=False, indent=2 if not args.json else None))
    return 0


def _walk(nodes):
    for n in nodes:
        yield n
        yield from _walk(n.get("children", []))


def cmd_build(args: argparse.Namespace) -> int:
    doc = _load(args.ir)
    overrides = _parse_params(args.param or [])
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    c, info = compile_ir(doc, overrides, backend=args.backend)
    ms = (time.perf_counter() - t0) * 1000.0
    summary = {
        "asset_id": c.asset_id,
        "backend": info["backend"],
        "fallback_reason": info.get("fallback_reason"),
        "params": c.params,
        "voxels": int(c.occ.sum()),
        "grid_shape": list(c.occ.shape),
        "sha256": occupancy_sha256(c),
        "sockets": c.sockets,
        "elapsed_ms": round(ms, 2),
    }
    if args.glb:
        from .export import export_static_glb
        res = export_static_glb(c, out_dir / c.asset_id)
        summary["glb"] = res["glb_path"]
        summary["quality"] = {k: res["quality"][k] for k in ("khronos_errors", "khronos_warnings", "normals_valid")}
    (out_dir / f"{c.asset_id}.summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="voxel_ir")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("inspect")
    p.add_argument("ir")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_inspect)
    p = sub.add_parser("build")
    p.add_argument("ir")
    p.add_argument("--param", action="append")
    p.add_argument("--backend", default="auto", choices=["auto", "numpy", "cpp"],
                   help="auto: C++ を試し、非対応/未整備なら NumPy へ明示フォールバック")
    p.add_argument("--out-dir", required=True)
    p.add_argument("--glb", action="store_true", help="既存パイプライン経由で静的 GLB/VOX も出力（Froxel 必須）")
    p.set_defaults(fn=cmd_build)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - CLI 境界で人間可読に整形
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
