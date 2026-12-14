"""CLI エントリポイント: `python -m research.combat_vfx ...`"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .extract_sweep import extract_sweep, list_clips, write_sweep_json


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
        )
        out = write_sweep_json(data, Path(args.out))
        print(
            f"[SWEEP] {out.name}: clip={data['clip']} (idx={data['clip_index']}) "
            f"samples={len(data['times'])} peak_f24={data['peak_frame_24']:.2f} "
            f"arc={data['arc_span_deg']:.1f}deg jump_ratio={data['jump_ratio']:.2f}"
        )
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
