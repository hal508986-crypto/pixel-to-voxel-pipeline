"""CLI: python -m research.r06_qa --glb x.glb --profile humanoid_3h [--no-khronos] [--out report.json]

終了コードは Shadow Mode の既定では常に 0（報告のみ）。`--enforce` を付けたときだけ overall_pass が False/None で 1。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .gate import evaluate_asset


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="r06_qa")
    ap.add_argument("--glb", required=True)
    ap.add_argument("--profile", required=True)
    ap.add_argument("--no-khronos", action="store_true", help="Khronos/既存検査を省略（L0 は skipped になり合否は None）")
    ap.add_argument("--out", default=None)
    ap.add_argument("--enforce", action="store_true", help="overall_pass が True 以外なら終了コード 1")
    a = ap.parse_args(argv)
    rep = evaluate_asset(a.glb, a.profile, run_khronos=not a.no_khronos)
    txt = json.dumps(rep, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(txt + "\n", encoding="utf-8")
    print(json.dumps({k: rep[k] for k in ("asset_id", "profile", "overall_pass", "evaluator_version")}
                     | {"hard": len(rep["hard_failures"]), "warn": len(rep["warnings"]), "shadow": len(rep["shadow_findings"]),
                        "skipped": [s["layer"] for s in rep["skipped"]], "ms": rep["total_elapsed_ms"]}, ensure_ascii=False))
    return 1 if (a.enforce and rep["overall_pass"] is not True) else 0


if __name__ == "__main__":
    sys.exit(main())
