"""E5b-S の生データ（outputs/envfx/e5bs/）から、レポート用の表（Markdown）を作る。数値は生データのファイルからそのまま写す。

使い方: python scripts/summarize_envfx_e5bs.py passes <dir> [<dir> ...] | gates <dir> [<dir> ...]
  passes: <dir>/gates_bench/*.json と .csv から、シーンごとのパス別 GPU 時間（keep=1 の行の平均）・draw call・三角形数
  gates : <dir>/gates.json から 3 本立てゲート
"""

import csv
import json
import sys
from pathlib import Path

from envfx_schema import ROOT

OUT = ROOT / "outputs/envfx/e5bs"
PASSES = ("shadow", "terrain", "vegetation", "units", "vfx", "post", "final", "outline_mask", "outline_filter")


def pass_means(csv_path):
    sums, n, gpu = {p: 0.0 for p in PASSES}, 0, 0.0
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if int(row["keep"]) != 1 or float(row["gpu_ms"]) < 0:
                continue
            n += 1
            gpu += float(row["gpu_ms"])
            for p in PASSES:
                sums[p] += max(0.0, float(row[f"pass_{p}_ms"]))
    return {p: sums[p] / n for p in PASSES}, gpu / n, n


def passes(dirs):
    print("| 実行 | シーン | GPU 平均 | 影 | 地形 | 植生 | ユニット | VFX | 後処理 | 最終 | 輪郭 mask | 輪郭 filter | 影の割合 | 影 draw | 影 tri | 主 tri | 総 draw |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for d in dirs:
        for path in sorted((OUT / d / "gates_bench").glob("*.json")):
            if "__invalid" in path.name:
                continue
            info = json.loads(path.read_text(encoding="utf-8"))
            means, gpu, n = pass_means(path.with_suffix(".csv"))
            dc = info["draw_calls"]
            print(f"| {d} | {path.stem} | {gpu:.2f} | {means['shadow']:.2f} | {means['terrain']:.2f} | {means['vegetation']:.2f} | "
                  f"{means['units']:.2f} | {means['vfx']:.2f} | {means['post']:.2f} | {means['final']:.2f} | {means['outline_mask']:.3f} | "
                  f"{means['outline_filter']:.3f} | {100 * means['shadow'] / gpu:.1f}% | {dc['shadow_pass']} | {info['shadow_triangles']} | "
                  f"{info['triangles']} | {dc['total']} |  <!-- n={n} -->")


def gates(dirs):
    print("| 実行 | シーン | ゲート 1（GPU p95/p99, 周期 p95/p99） | ゲート 2（60F 窓平均 p95） | ゲート 3（frame p99 / max / >33ms） | bench フレーム・時間 | product フレーム・時間 | 備考 |")
    print("|---|---|---|---|---|---|---|---|")
    for d in dirs:
        for e in json.loads((OUT / d / "gates.json").read_text(encoding="utf-8")):
            g1, g2, g3 = e.get("gate1"), e.get("gate2"), e.get("gate3")
            c1 = f"{'合格' if g1['passed'] else '不合格'} {g1['gpu_p95']:.2f}/{g1['gpu_p99']:.2f}, {g1['period_p95']:.2f}/{g1['period_p99']:.2f}" if g1 else "無効（汚染）"
            c2 = f"{'合格' if g2['passed'] else '不合格'} {g2['window_mean_p95']:.2f}" if g2 else "無効（汚染）"
            c3 = f"{'合格' if g3['passed'] else '不合格'} {g3['frame_p99']:.2f} / {g3['frame_max']:.1f} / {g3['over_33ms']}" if g3 else "無効（汚染）"
            b, p = e.get("bench", {}), e.get("product", {})
            bt = f"{b.get('frames', '-')} F / {b.get('duration_s', 0):.0f} s" if b else "-"
            pt = f"{p.get('frames', '-')} F / {p.get('duration_s', 0):.0f} s" if p else "-"
            print(f"| {d} | {e['case']} ortho {e['ortho']} | {c1} | {c2} | {c3} | {bt} | {pt} | {e.get('invalid', '')} |")


if __name__ == "__main__":
    {"passes": passes, "gates": gates}[sys.argv[1]](sys.argv[2:])
