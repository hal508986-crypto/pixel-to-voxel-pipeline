"""保存済みE8.3 presetを3D/HD-2Dの実ローダーで検証・撮影する。"""

from __future__ import annotations

import argparse

from scripts.envfx_editor_validate import validate_with_viewers


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", required=True, help="検証する *.envpreset.json")
    parser.add_argument("--output-dir", required=True, help="PNG/計測JSONの新しい出力先。既存ファイルがあれば中断")
    parser.add_argument("--time-sec", type=float, default=2.0, help="weather v1を評価する時刻 (秒)")
    args = parser.parse_args(argv)
    result = validate_with_viewers(
        args.preset,
        output_dir=args.output_dir,
        time_sec=args.time_sec,
    )
    print(f"実ローダー検証成功: {result['size'][0]}x{result['size'][1]}")
    for name, path in result["paths"].items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
