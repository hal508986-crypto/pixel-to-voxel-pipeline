"""CLI: python -m research.combat_motion_core {brushup,windup,verify,audit-pack} ..."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .audit_pack import build_audit_pack
from .brushup import PRESETS, BrushupConfig, run_brushup
from .qd_search import run_qd_motion_explore
from .verify import compare_models, verify_model
from .windup import HeavyWindupConfig, run_heavy_windup


def _parse_floats(s: str) -> tuple[float, float, float, float]:
    vals = [float(x) for x in s.split(",") if x.strip()]
    if len(vals) != 4:
        raise argparse.ArgumentTypeError("4 つの数値（rise,peak,hold_end,zero）をカンマ区切りで指定してください")
    return (vals[0], vals[1], vals[2], vals[3])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.combat_motion_core")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("brushup", help="両手持ち胸貫通回避ブラッシュアップを適用")
    pb.add_argument("inp", help="入力 GLB")
    pb.add_argument("out", help="出力 GLB（入力とは別パス）")
    pb.add_argument("--preset", choices=sorted(PRESETS), default="two_hand_clear")
    pb.add_argument("--clips", default="", help="対象クリップ名（カンマ区切り、省略時は基本4動作以外の全クリップ）")
    pb.add_argument("--contract", default="", help="変位契約 JSON（指定時は合成変位量を照合）")
    pb.add_argument("--sh-fwd", type=float, default=None)
    pb.add_argument("--sh-out", type=float, default=None)
    pb.add_argument("--sh-up", type=float, default=None)
    pb.add_argument("--gap-elbow", type=float, default=None)
    pb.add_argument("--gap-wrist", type=float, default=None)
    pb.add_argument("--dmax", type=float, default=None)
    pb.add_argument("--outward", type=float, default=None)
    pb.add_argument("--arm-ok", type=float, default=None)
    pb.add_argument("--wpn-weight", type=float, default=None)
    pb.add_argument("--report", default="")

    pw = sub.add_parser("windup", help="強攻撃クリップの振りかぶり（および指定時のみ打点前傾）を強化")
    pw.add_argument("inp", help="入力 GLB")
    pw.add_argument("out", help="出力 GLB（入力とは別パス）")
    pw.add_argument("--clip", required=True, help="対象クリップ名（例: Greatsword_Heavy）")
    pw.add_argument("--mode", choices=("prepare_only", "prepare_and_impact"), default="prepare_only")
    pw.add_argument("--cock", type=float, default=55.0)
    pw.add_argument("--lift", type=float, default=25.0)
    pw.add_argument("--lean", type=float, default=10.0)
    pw.add_argument("--hit-lean", type=float, default=8.0)
    pw.add_argument("--twist", type=float, default=0.0)
    pw.add_argument("--side", type=float, default=0.0)
    pw.add_argument("--hit-push", type=float, default=0.0)
    pw.add_argument("--blade-yaw", type=float, default=0.0)
    pw.add_argument("--keys", type=_parse_floats, default=(1.0, 12.0, 18.0, 23.0))
    pw.add_argument("--cock-keys", type=_parse_floats, default=None)
    pw.add_argument("--report", default="")

    pv = sub.add_parser("verify", help="キー間中点込みサブフレーム検証（単体または前後比較）")
    pv.add_argument("glb", help="検証対象 GLB")
    pv.add_argument("--orig", default="", help="比較元の GLB（指定時は把持差分と前後比較を出力）")
    pv.add_argument("--clips", default="", help="対象クリップ名（カンマ区切り）")
    pv.add_argument("--hz", type=float, default=96.0, help="把持・床クリアランスの基準格子 Hz（関連キー＋中点も自動追加）")
    pv.add_argument("--pen-fps", type=float, default=24.0, help="体積貫通・スイング弧の計測 fps")
    pv.add_argument("--no-two-hand", action="store_true", help="片手武装向け：両手把持差分チェックを無効化")
    pv.add_argument("--out", default="", help="JSON 保存先")

    pa = sub.add_parser("audit-pack", help="独立監査モデル向けの 3 層分離（blind/evidence/private）監査パッケージを生成")
    pa.add_argument("glb", help="監査対象 GLB")
    pa.add_argument("--out-dir", required=True, help="パッケージ出力先ディレクトリ")
    pa.add_argument("--orig", default="", help="比較元の GLB（前後比較と左右匿名ブラインド撮影を行う場合）")
    pa.add_argument("--profile", default="humanoid_combat_2h", help="R06 プロファイル名")
    pa.add_argument("--clips", default="", help="対象クリップ名（カンマ区切り）")
    pa.add_argument("--no-khronos", action="store_true", help="Khronos 検証を省略（高速プレビュー用）")
    pa.add_argument("--capture", action="store_true", help="quarter_viewer.exe で実戦闘クリップのブラインド画像を保存")
    pa.add_argument("--label", default="匿名戦闘演技候補", help="evidence ブリーフ用の課題ラベル")

    pq = sub.add_parser("qd-explore", help="R11 MAP-Elites で貫通ゼロ制約下のモーション多様性探索を実行")
    pq.add_argument("inp", help="入力 GLB")
    pq.add_argument("--out-dir", required=True, help="探索結果・HTML カタログ・代表 Elite GLB の出力先")
    pq.add_argument("--mode", choices=("archer_draw", "melee_windup", "melee_1h"), default="archer_draw")
    pq.add_argument("--clip", required=True, help="探索対象クリップ名（例: Archer_PowerShot / Axe_Heavy / Greatsword_Heavy）")
    pq.add_argument("--budget", type=int, default=80, help="評価予算（既定 80）")
    pq.add_argument("--seed", type=int, default=42)
    pq.add_argument("--keys", type=_parse_floats, default=None, help="変調エンベロープ 4 値（省略時は自動検出）")
    pq.add_argument("--prior", default="", help="PoC-1 蒸留済み priors.json（指定時は低失敗率領域から warm start）")
    pq.add_argument("--max-arm-spine", type=int, default=220)
    pq.add_argument("--max-wpn-spine", type=int, default=80)
    pq.add_argument("--max-bow-spine", type=int, default=40)
    pq.add_argument("--no-export", action="store_true", help="代表 Elite GLB を書き出さずカタログのみ出力")
    pq.add_argument("--capture", action="store_true", help="quarter_viewer.exe で元モデル＋代表3案の横並び PNG を撮影")

    args = ap.parse_args(argv)
    if args.cmd == "brushup":
        base = PRESETS[args.preset]
        cfg = BrushupConfig(
            sh_fwd_vox=base.sh_fwd_vox if args.sh_fwd is None else args.sh_fwd,
            sh_out_vox=base.sh_out_vox if args.sh_out is None else args.sh_out,
            sh_up_vox=base.sh_up_vox if args.sh_up is None else args.sh_up,
            gap_elbow_vox=base.gap_elbow_vox if args.gap_elbow is None else args.gap_elbow,
            gap_wrist_vox=base.gap_wrist_vox if args.gap_wrist is None else args.gap_wrist,
            dmax_vox=base.dmax_vox if args.dmax is None else args.dmax,
            outward=base.outward if args.outward is None else args.outward,
            arm_ok_vox=base.arm_ok_vox if args.arm_ok is None else args.arm_ok,
            wpn_weight=base.wpn_weight if args.wpn_weight is None else args.wpn_weight,
        )
        clips = [c.strip() for c in args.clips.split(",") if c.strip()] or None
        rep = run_brushup(
            args.inp, args.out, config=cfg, clips=clips,
            contract_path=args.contract or None, report_path=args.report or None,
        )
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "windup":
        cfg = HeavyWindupConfig(
            mode=args.mode,
            cock_deg=args.cock,
            lift_deg=args.lift,
            lean_deg=args.lean,
            hit_lean_deg=args.hit_lean,
            twist_deg=args.twist,
            side_vox=args.side,
            hit_push_vox=args.hit_push,
            blade_yaw_deg=args.blade_yaw,
            keys_24fps=args.keys,
            cock_keys_24fps=args.cock_keys,
        )
        rep = run_heavy_windup(args.inp, args.out, args.clip, config=cfg, report_path=args.report or None)
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "audit-pack":
        clips = [c.strip() for c in args.clips.split(",") if c.strip()] or None
        rep = build_audit_pack(
            args.glb,
            args.out_dir,
            profile=args.profile,
            orig_glb=args.orig or None,
            clips=clips,
            run_khronos=not args.no_khronos,
            capture_viewer=args.capture,
            task_label=args.label,
        )
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0

    if args.cmd == "qd-explore":
        rep = run_qd_motion_explore(
            args.inp,
            args.out_dir,
            mode=args.mode,
            clip_name=args.clip,
            budget=args.budget,
            seed=args.seed,
            keys_24fps=args.keys,
            max_arm_spine_vox=args.max_arm_spine,
            max_wpn_spine_vox=args.max_wpn_spine,
            max_bow_spine_vox=args.max_bow_spine,
            init_prior=args.prior or None,
            export_elites=not args.no_export,
            capture_lineup=args.capture,
        )
        print(json.dumps({
            "mode": rep["mode"],
            "clip": rep["clip"],
            "keys_24fps": rep["keys_24fps"],
            "metrics": rep["metrics"],
            "exported_glbs": rep["exported_glbs"],
            "lineup_png": rep["lineup_png"],
            "representatives": {k: {"fitness": v["fitness"], "bd": v["bd"], "pen": v["pen"], "params": v["params"]} for k, v in rep["representatives"].items()},
        }, indent=2, ensure_ascii=False))
        return 0

    clips = [c.strip() for c in args.clips.split(",") if c.strip()] or None
    if args.orig:
        rep = compare_models(
            args.orig, args.glb, clips=clips, subframe_hz=args.hz,
            penetration_fps=args.pen_fps, check_two_hand=not args.no_two_hand,
        )
    else:
        rep = verify_model(args.glb, clips=clips, subframe_hz=args.hz, penetration_fps=args.pen_fps)
    text = json.dumps(rep, indent=2, ensure_ascii=False)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
