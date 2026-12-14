"""CLI エントリポイント: `python -m research.combat_vfx ...`"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .budget_scan import DEFAULT_SANDBOX_EXE, scan_clip_budget
from .extract_sweep import extract_sweep, list_clips, write_sweep_json
from .spec import load_vfx_spec, validate_vfx_spec
from .vfx_audit_pack import build_vfx_audit_pack
from .vfx_gate import evaluate_vfx_gate
from .vfx_ledger import distill_vfx_priors, record_vfx_run
from .vfx_qd import run_vfx_qd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m research.combat_vfx")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list-clips", help="GLB 内のクリップ一覧を表示")
    p_list.add_argument("--glb", required=True, help="入力 GLB パス")

    p_ext = sub.add_parser("extract-sweep", help="96Hz 武器スイープを JSON 抽出")
    p_ext.add_argument("--glb", required=True, help="入力 GLB パス")
    p_ext.add_argument("--clip", required=True, help="抽出対象クリップ名")
    p_ext.add_argument("--out", required=True, help="出力 .sweep.json パス")
    p_ext.add_argument("--hz", type=float, default=96.0, help="サンプリング周波数 (既定 96)")
    p_ext.add_argument("--speed-threshold", type=float, default=None, help="速度ゲートしきい値 [m/s]")
    p_ext.add_argument("--bone", default="auto", help="抽出ボーン (auto / Weapon_R / Hand_R / Hand_L / Foot_R / Foot_L)")

    p_val = sub.add_parser("validate-spec", help="宣言的 VFX 仕様 (*.vfx.json) を検証")
    p_val.add_argument("--spec", required=True, help="入力 *.vfx.json パス")

    p_gate = sub.add_parser("gate", help="V0/V1/V3/V5 品質ゲートを実行")
    p_gate.add_argument("--spec", required=True, help="入力 *.vfx.json パス")
    p_gate.add_argument("--sweep", action="append", default=[], help="スイープ JSON パス（複数指定可）")
    p_gate.add_argument("--metrics", action="append", default=[], help="サンドボックス実測 JSON パス（複数指定可）")
    p_gate.add_argument("--out", default="", help="ゲート結果 JSON 出力先")

    p_lrec = sub.add_parser("ledger-record", help="VFX 評価結果を不変 Run Ledger へ確定記録")
    p_lrec.add_argument("--ledger", required=True, help="台帳ルート")
    p_lrec.add_argument("--job", required=True, help="ジョブ識別子 (vfx_<job>)")
    p_lrec.add_argument("--spec", required=True, help="仕様 *.vfx.json パス")
    p_lrec.add_argument("--eval-json", required=True, help="評価レコード一覧 JSON パス")
    p_lrec.add_argument("--glb", default="", help="入力 GLB (SHA-256 記録用、絶対パス非保存)")
    p_lrec.add_argument("--cmd-note", default="", help="実行メモ")

    p_ldist = sub.add_parser("ledger-distill", help="確定済み台帳から vfx_priors.json を決定論蒸留")
    p_ldist.add_argument("--ledger", required=True, help="台帳ルート")
    p_ldist.add_argument("--asset-id", default="", help="asset_id フィルタ（任意）")
    p_ldist.add_argument("--bins", type=int, default=4, help="ビン数")
    p_ldist.add_argument("--out", required=True, help="vfx_priors.json 出力先")

    p_bscan = sub.add_parser("budget-scan", help="全アクティブフレーム自動ピーク予算走査")
    p_bscan.add_argument("--glb", required=True, help="入力 GLB パス")
    p_bscan.add_argument("--sweep", required=True, help="入力 .sweep.json パス")
    p_bscan.add_argument("--spec", required=True, help="入力 *.vfx.json パス")
    p_bscan.add_argument("--clip", default="", help="対象クリップ名（省略時は sweep.clip）")
    p_bscan.add_argument("--step", type=float, default=1.0, help="走査ステップ [24fps frames]")
    p_bscan.add_argument("--exe", default=str(DEFAULT_SANDBOX_EXE), help="vfx_poc0.exe パス")
    p_bscan.add_argument("--out", default="", help="出力 JSON パス")

    p_qd = sub.add_parser("vfx-qd", help="R11 GridArchive による 2D MAP-Elites VFX 形状探索")
    p_qd.add_argument("--glb", required=True, help="入力 GLB パス")
    p_qd.add_argument("--sweep", required=True, help="入力 .sweep.json パス")
    p_qd.add_argument("--spec", required=True, help="ベース *.vfx.json パス")
    p_qd.add_argument("--out-dir", required=True, help="探索結果出力ディレクトリ")
    p_qd.add_argument("--clip", default="", help="対象クリップ名")
    p_qd.add_argument("--frame", type=float, default=None, help="評価フレーム (24fps)")
    p_qd.add_argument("--n-init", type=int, default=24, help="初期バッチ数")
    p_qd.add_argument("--n-iters", type=int, default=2, help="変異イテレーション数")
    p_qd.add_argument("--batch-size", type=int, default=24, help="イテレーション毎バッチ数")
    p_qd.add_argument("--seed", type=int, default=42, help="乱数シード")
    p_qd.add_argument("--exe", default=str(DEFAULT_SANDBOX_EXE), help="vfx_poc0.exe パス")
    p_qd.add_argument("--ledger", default="", help="台帳ルート（省略時は out-dir/ledger）")

    p_apack = sub.add_parser("vfx-audit-pack", help="VFX 版 3 層ブラインド監査パック生成")
    p_apack.add_argument("--pairs-json", required=True, help="比較ペア定義 JSON パス")
    p_apack.add_argument("--out-dir", required=True, help="監査パック出力先")
    p_apack.add_argument("--seed", type=int, default=42, help="左右ランダム化シード")
    p_apack.add_argument("--budget-json", default="", help="予算走査サマリ JSON（任意）")
    p_apack.add_argument("--priors-json", default="", help="vfx_priors.json（任意）")

    args = parser.parse_args(argv)
    if args.cmd == "list-clips":
        clips = list_clips(Path(args.glb))
        print(json.dumps(clips, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "extract-sweep":
        data = extract_sweep(
            Path(args.glb),
            args.clip,
            hz=args.hz,
            speed_threshold=args.speed_threshold,
            bone=args.bone,
        )
        out = write_sweep_json(data, Path(args.out))
        print(
            f"[SWEEP] {out.name}: clip={data['clip']} (idx={data['clip_index']}, bone={data['active_bone']}) "
            f"samples={len(data['times'])} peak_f24={data['peak_frame_24']:.2f} "
            f"arc={data['arc_span_deg']:.1f}deg jump_ratio={data['jump_ratio']:.2f}"
        )
        return 0

    if args.cmd == "validate-spec":
        sp = load_vfx_spec(args.spec)
        res = validate_vfx_spec(sp)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if res["fallback"]:
            return 0
        return 0 if res["valid"] else 1

    if args.cmd == "gate":
        sp = load_vfx_spec(args.spec)
        sweeps_by_clip: dict[str, dict[str, Any]] | None = None
        if args.sweep:
            sweeps_by_clip = {}
            for sw_p in args.sweep:
                sw = json.loads(Path(sw_p).read_text(encoding="utf-8"))
                sweeps_by_clip[sw["clip"]] = sw
        metrics_list: list[dict[str, Any]] | None = None
        if args.metrics:
            metrics_list = [json.loads(Path(m_p).read_text(encoding="utf-8")) for m_p in args.metrics]
        rep = evaluate_vfx_gate(spec=sp, sweeps_by_clip=sweeps_by_clip, metrics_list=metrics_list)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["passed"] else 2

    if args.cmd == "ledger-record":
        evals = json.loads(Path(args.eval_json).read_text(encoding="utf-8"))
        res = record_vfx_run(
            args.ledger,
            args.job,
            args.spec,
            evals,
            glb_path=args.glb or None,
            cmd=args.cmd_note,
        )
        print(json.dumps({"run_id": res["run_id"], "meta": res["meta"]}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "ledger-distill":
        doc = distill_vfx_priors(
            args.ledger,
            asset_id=args.asset_id or None,
            bins=args.bins,
            out_path=args.out,
        )
        print(json.dumps({
            "source_runs": doc["source_runs"],
            "total_evals": doc["total_evals"],
            "overall_valid_rate": doc["overall_valid_rate"],
            "failure_summary": doc["failure_summary"],
            "gotcha_candidates": len(doc["gotcha_candidates"]),
        }, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "budget-scan":
        summary = scan_clip_budget(
            args.glb,
            args.sweep,
            args.spec,
            clip_name=args.clip or None,
            step_frames=args.step,
            sandbox_exe=args.exe,
            out_path=args.out or None,
        )
        compact = {k: v for k, v in summary.items() if k != "per_frame"}
        print(json.dumps(compact, ensure_ascii=False, indent=2))
        return 0 if summary["all_frames_pass_v5"] else 2

    if args.cmd == "vfx-qd":
        summary = run_vfx_qd(
            args.glb,
            args.sweep,
            args.spec,
            args.out_dir,
            clip_name=args.clip or None,
            frame_24=args.frame,
            n_init=args.n_init,
            n_iters=args.n_iters,
            batch_size=args.batch_size,
            seed=args.seed,
            sandbox_exe=args.exe,
            ledger_dir=args.ledger or None,
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "vfx-audit-pack":
        pairs = json.loads(Path(args.pairs_json).read_text(encoding="utf-8"))
        b_doc = json.loads(Path(args.budget_json).read_text(encoding="utf-8")) if args.budget_json else None
        p_doc = json.loads(Path(args.priors_json).read_text(encoding="utf-8")) if args.priors_json else None
        res = build_vfx_audit_pack(
            pairs,
            args.out_dir,
            seed=args.seed,
            budget_scan_summary=b_doc,
            priors_doc=p_doc,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["blind_isolation"]["clean"] else 2

    return 1


if __name__ == "__main__":
    sys.exit(main())
