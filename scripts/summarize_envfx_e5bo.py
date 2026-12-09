"""E5b-O の生データ（outputs/envfx/e5bo/）から、レポート用の表（Markdown）を作る。数値は生データのファイルからそのまま写す。

使い方: python scripts/summarize_envfx_e5bo.py abba|scale|gates [--dirs gates_run1 gates_run2 ...]
"""

import argparse
import json
from pathlib import Path

from envfx_schema import ROOT

OUT = ROOT / "outputs/envfx/e5bo"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def t(ci):
    return f"[{ci['low']:+.2f}, {ci['high']:+.2f}]"


def abba():
    print("| 比較 | シーン | A の GPU p95 | B の GPU p95 | 差の t 区間（B−A） | mask 平均 | filter 平均 | ブロック | 測定フレーム | 測定時間 |")
    print("|---|---|---:|---:|---|---:|---:|---:|---:|---:|")
    for path in sorted((OUT / "abba").glob("*.json")):
        if path.name.startswith("scale_"):
            continue
        e = load(path)
        print(f"| {e['pair']} | {e['case']} ortho {e['ortho']} | {e['gpu_p95_A']:.2f} | {e['gpu_p95_B']:.2f} | {t(e['gpu_ms_p95']['t_ci'])} | "
              f"{e['pass_outline_mask_ms'].get('B') or 0:.3f} | {e['pass_outline_filter_ms'].get('B') or 0:.3f} | {e['blocks']} | "
              f"{e['measured_frames']} | {e['duration_s']:.0f} s |  <!-- {path.name} -->")


def scale():
    print("| 種類 | 対象数 | 比較 | off の GPU p95 | 方式の GPU p95 | 差の t 区間 | mask ms | filter ms | mask 呼び出し | filter 呼び出し | 総 draw call |")
    print("|---|---:|---|---:|---:|---|---:|---:|---:|---:|---:|")
    rows = []
    for path in sorted((OUT / "abba").glob("scale_*.json")):
        e = load(path)
        kind, n = path.stem.split("_")[1:3]
        rows.append((kind, int(n), e["pair"], e))
    for kind, n, pair, e in sorted(rows, key=lambda r: (r[0], r[1], r[2])):
        d = e["draw_calls"]
        print(f"| {kind} | {n} | {pair} | {e['gpu_p95_A']:.2f} | {e['gpu_p95_B']:.2f} | {t(e['gpu_ms_p95']['t_ci'])} | "
              f"{e['pass_outline_mask_ms'].get('B') or 0:.3f} | {e['pass_outline_filter_ms'].get('B') or 0:.3f} | "
              f"{d['outline_mask']} | {d['outline_filter']} | {d['total']} |")


def gates(dirs):
    print("| シーン | 実行 | ゲート 1（GPU p95/p99, 周期 p95/p99） | ゲート 2（60F 窓平均 p95） | ゲート 3（frame p99 / max / >33ms） | 備考 |")
    print("|---|---|---|---|---|---|")
    for d in dirs:
        for e in load(OUT / d / "gates.json"):
            g1, g2, g3 = e.get("gate1"), e.get("gate2"), e.get("gate3")
            c1 = f"{'合格' if g1['passed'] else '不合格'} {g1['gpu_p95']:.2f}/{g1['gpu_p99']:.2f}, {g1['period_p95']:.2f}/{g1['period_p99']:.2f}" if g1 else "無効（汚染）"
            c2 = f"{'合格' if g2['passed'] else '不合格'} {g2['window_mean_p95']:.2f}" if g2 else "無効（汚染）"
            c3 = f"{'合格' if g3['passed'] else '不合格'} {g3['frame_p99']:.2f} / {g3['frame_max']:.1f} / {g3['over_33ms']}" if g3 else "無効（汚染）"
            b = e.get("bench", {})
            p = e.get("product", {})
            note = f"bench {b.get('frames', '-')} F / {b.get('duration_s', 0):.0f} s; product {p.get('frames', '-')} F / {p.get('duration_s', 0):.0f} s"
            print(f"| {e['case']} ortho {e['ortho']} | {d} | {c1} | {c2} | {c3} | {note} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("abba", "scale", "gates"))
    parser.add_argument("--dirs", nargs="*", default=["gates_run1", "gates_run2"])
    args = parser.parse_args()
    {"abba": abba, "scale": scale}.get(args.what, lambda: gates(args.dirs))()
