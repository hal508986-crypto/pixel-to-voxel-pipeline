"""CLI: python -m research.motion_ledger {record,distill,ground} ..."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .distill import distill_priors
from .ground import audit_memory_grounding
from .ledger import record_qd_run


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.motion_ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("record", help="qd-explore 出力を不変 Run Ledger へ確定記録")
    pr.add_argument("--ledger", required=True, help="台帳ルート（例: outputs/motion_ledger）")
    pr.add_argument("--job", required=True, help="ジョブ識別子（例: archer_shot）")
    pr.add_argument("--qd-dir", required=True, help="qd-explore 出力ディレクトリ")
    pr.add_argument("--input-glb", default="", help="入力 GLB（SHA-256 記録用、絶対パスは保存しない）")
    pr.add_argument("--cmd-note", default="", help="実行コマンド文字列")

    pd = sub.add_parser("distill", help="確定済み台帳から失敗領域 priors.json と gotcha 候補を決定論蒸留")
    pd.add_argument("--ledger", required=True)
    pd.add_argument("--mode", choices=("archer_draw", "melee_windup", "melee_1h"), required=True)
    pd.add_argument("--clips", default="", help="対象クリップ絞り込み（カンマ区切り）")
    pd.add_argument("--bins", type=int, default=6)
    pd.add_argument("--out", required=True, help="priors.json 出力先")

    pg = sub.add_parser("ground", help="gotchas.jsonl の evidence.runs を台帳実測値と機械照合")
    pg.add_argument("--gotchas", default="research/r06_qa/reflexion_memory/gotchas.jsonl")
    pg.add_argument("--ledger", required=True)

    args = ap.parse_args(argv)
    if args.cmd == "record":
        res = record_qd_run(args.ledger, args.job, args.qd_dir, input_glb=args.input_glb or None, cmd=args.cmd_note)
        print(json.dumps({"run_id": res["run_id"], "meta": res["meta"]}, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "distill":
        clips = [c.strip() for c in args.clips.split(",") if c.strip()] or None
        doc = distill_priors(args.ledger, mode=args.mode, clips=clips, bins=args.bins, out_path=args.out)
        print(json.dumps({
            "mode": doc["mode"], "source_runs": doc["source_runs"],
            "total_evals": doc["total_evals"], "overall_valid_rate": doc["overall_valid_rate"],
            "failure_summary": doc["failure_summary"], "gotcha_candidates": len(doc["gotcha_candidates"]),
        }, indent=2, ensure_ascii=False))
        return 0

    rep = audit_memory_grounding(args.gotchas, args.ledger)
    print(json.dumps({"total": rep["total"], "counts": rep["counts"]}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
