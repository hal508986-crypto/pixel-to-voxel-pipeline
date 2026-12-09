"""E5b-0 の計測結果（outputs/envfx/e5b0/*/summary.json 等）から、表（Markdown / CSV）を作る。"""

import csv
import json

import envfx_bench_stats as stats
from envfx_e5b0_scenes import ROOT

OUT = ROOT / "outputs/envfx/e5b0"
PASSES = stats.PASS_NAMES


def load(path):
    path = OUT / path
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def f(value, digits=2):
    return f"{value:.{digits}f}"


def baseline_rows(directory="baseline"):
    rows = []
    for r in load(f"{directory}/summary.json"):
        ci = r["segment_gpu_p95"]
        rows.append(dict(
            case=r["case"], ortho=r["ortho"], repeat=r["repeat"], target=",".join(f"{v:g}" for v in r["target"]),
            gpu_p50=r["gpu"]["p50"], gpu_p95=r["gpu"]["p95"], gpu_p99=r["gpu"]["p99"], gpu_max=r["gpu"]["max"],
            period_p50=r["gpu_period"]["p50"], period_p95=r["gpu_period"]["p95"], period_p99=r["gpu_period"]["p99"],
            frame_p50=r["frame"]["p50"], frame_p95=r["frame"]["p95"], frame_p99=r["frame"]["p99"],
            frame_max=r["frame"]["max"], cost_p95=r["cost"]["p95"], cost_p99=r["cost"]["p99"],
            window10_p95=r["window10"]["p95"], window10_p99=r["window10"]["p99"],
            low1_fps=r["frame"]["low1_fps"], over_deadline_run=r["max_consecutive_over_deadline"],
            seg_p95_mean=ci["mean"], seg_p95_low=ci["low"], seg_p95_high=ci["high"], seg_n=ci["blocks"],
            cpu_active_p95=r["cpu_active"]["p95"], cull_p95=r["cpu_sections"]["cull"]["p95"],
            vbo_p95=r["cpu_sections"]["vbo"]["p95"], inflight_max=r["inflight_max"],
            tris=r["triangles"], shadow_tris=r["shadow_triangles"], draw_calls=r["draw_calls"],
            pass_ratio=r["pass_check"]["ratio"] if r["pass_check"] else "",
            **{f"pass_{n}": r["passes"][n]["mean"] if r["passes"] else "" for n in PASSES}))
    return rows


def write_csv(name, rows):
    if not rows:
        return
    with (OUT / name).open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def markdown_baseline(rows):
    lines = ["| シーン | ortho | 回 | GPU p50 | GPU p95 | GPU p99 | 間隔 p95 | 間隔 p99 | frame p95 | frame p99 | cost p95 | 10f窓 p95 | 区間p95 平均 [95%CI] |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['case']} | {r['ortho']} | {r['repeat']} | {f(r['gpu_p50'])} | {f(r['gpu_p95'])} | {f(r['gpu_p99'])} | "
                     f"{f(r['period_p95'])} | {f(r['period_p99'])} | {f(r['frame_p95'])} | {f(r['frame_p99'])} | {f(r['cost_p95'])} | {f(r['window10_p95'])} | "
                     f"{f(r['seg_p95_mean'])} [{f(r['seg_p95_low'])}, {f(r['seg_p95_high'])}] |")
    lines += ["", "| シーン | ortho | 回 | " + " | ".join(PASSES) + " | 合計/全体 | 三角形(主+影) | draw call | 注視点 |",
              "|---|---|---|" + "---|" * len(PASSES) + "---|---|---|---|"]
    for r in rows:
        ratio = f(r["pass_ratio"], 4) if r["pass_ratio"] != "" else "-"
        lines.append(f"| {r['case']} | {r['ortho']} | {r['repeat']} | " + " | ".join(f(r[f'pass_{n}']) for n in PASSES) +
                     f" | {ratio} | {r['tris']} | {r['draw_calls']} | {r['target']} |")
    return "\n".join(lines)


def repeat_check(rows):
    """同じ条件 2 回の GPU p95（区間平均）が、互いの 95% 信頼区間に収まるか。"""
    out = []
    for case, ortho in sorted({(r["case"], r["ortho"]) for r in rows}):
        pair = [r for r in rows if r["case"] == case and r["ortho"] == ortho]
        if len(pair) < 2:
            continue
        a, b = pair[0], pair[1]
        within = (a["seg_p95_low"] <= b["seg_p95_mean"] <= a["seg_p95_high"]) or \
                 (b["seg_p95_low"] <= a["seg_p95_mean"] <= b["seg_p95_high"])
        out.append(dict(case=case, ortho=ortho, r1=a["seg_p95_mean"], r2=b["seg_p95_mean"],
                        diff=b["seg_p95_mean"] - a["seg_p95_mean"], within_ci=within))
    return out


def abba_table():
    """植生 FX（風 OFF=A / ON=B）の GPU 時間差。ブロック（ABBA / BAAB）を単位にしたブートストラップの 95% 区間。"""
    lines = ["| シーン | ortho | 品質 | 種別 | 差 p95 [95%CI] (ms) | 差 p50 [95%CI] | 差 平均 [95%CI] | ブロック数 | 半幅 0.1 / 0.05 ms に要るブロック数 |",
             "|---|---|---|---|---|---|---|---|---|"]
    csv_rows = []
    for path in sorted((OUT / "abba").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for label, entry in data.items():
            if not isinstance(entry, dict) or "gpu_ms_p95" not in entry:
                continue  # ビューアの生 JSON（同じフォルダにある）は読み飛ばす
            cells = []
            for stat in ("p95", "p50", "mean"):
                ci = entry[f"gpu_ms_{stat}"]["ci"]
                cells.append(f"{ci['mean']:+.3f} [{ci['low']:+.3f}, {ci['high']:+.3f}]")
            need = stats.required_blocks(entry["gpu_ms_p95"]["diffs"], 0.1)
            need05 = stats.required_blocks(entry["gpu_ms_p95"]["diffs"], 0.05)
            lines.append(f"| {entry['case']} | {entry['ortho']} | {entry['quality']} | {'A/A' if label == 'aa' else 'A/B'} | "
                         f"{cells[0]} | {cells[1]} | {cells[2]} | {entry['blocks']} | {need} / {need05} |")
            ci = entry["gpu_ms_p95"]["ci"]
            csv_rows.append(dict(case=entry["case"], ortho=entry["ortho"], quality=entry["quality"], kind=label,
                                 p95_diff=ci["mean"], p95_low=ci["low"], p95_high=ci["high"], blocks=entry["blocks"],
                                 sd=ci["sd"], required_blocks=need, target=",".join(f"{v:g}" for v in entry["target"])))
    write_csv("abba_table.csv", csv_rows)
    return "\n".join(lines)


def stress_table():
    lines = ["| ケース | ortho | FX | GPU p50 | GPU p95 | GPU p99 | 間隔 p95 | 三角形(主+影) |", "|---|---|---|---|---|---|---|---|"]
    for r in load("stress/summary.json"):
        lines.append(f"| {r['case']} | {r['ortho']} | {'ON' if r['envfx'] else 'OFF'} | {f(r['gpu']['p50'])} | {f(r['gpu']['p95'])} | "
                     f"{f(r['gpu']['p99'])} | {f(r['gpu_period']['p95'])} | {r['triangles']} |")
    return "\n".join(lines)


def diagnose_table():
    data = load("diagnose/summary.json")
    lines = ["| 条件 | frame p50 | frame p95 | frame p99 | 間隔(GPU) p95 | GPU p50 | 長いフレーム数 | 長いフレームの平均 / うち SwapBuffers | 最大 in-flight |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, r in data.items():
        st = r["stall_frames"]
        lines.append(f"| {name} | {f(r['frame']['p50'])} | {f(r['frame']['p95'])} | {f(r['frame']['p99'])} | {f(r['gpu_period']['p95'])} | "
                     f"{f(r['gpu']['p50'])} | {st['count']} | {f(st['mean_ms'], 1)} / {f(st['mean_swap_ms'], 1)} | {r['inflight_max']} |")
    return "\n".join(lines)


def overhead_table():
    data = load("overhead/summary.json")
    p0 = [v["p50"] for k, v in data.items() if k.startswith("passes0")]
    p1 = [v["p50"] for k, v in data.items() if k.startswith("passes1")]
    if not p0 or not p1:
        return ""
    return (f"パス別タイマー OFF の GPU p50 平均 {sum(p0) / len(p0):.3f} ms（{', '.join(f'{v:.3f}' for v in p0)}）、"
            f"ON {sum(p1) / len(p1):.3f} ms（{', '.join(f'{v:.3f}' for v in p1)}）、差 {sum(p1) / len(p1) - sum(p0) / len(p0):+.3f} ms")


def main(directory="baseline", suffix=""):
    rows = baseline_rows(directory)
    write_csv(f"baseline_table{suffix}.csv", rows)
    repeats = repeat_check(rows)
    write_csv(f"baseline_repeat_check{suffix}.csv", repeats)
    text = ["# E5b-0 基準値（自動生成）", "", markdown_baseline(rows), "", "## 同条件 2 回の再現性", "",
            "| シーン | ortho | 1 回目 | 2 回目 | 差 | 互いの 95% CI 内 |", "|---|---|---|---|---|---|"]
    for r in repeats:
        text.append(f"| {r['case']} | {r['ortho']} | {f(r['r1'])} | {f(r['r2'])} | {f(r['diff'], 3)} | {r['within_ci']} |")
    if not suffix:
        text += ["", "## E5a 植生 FX の OFF/ON（ABBA）", "", abba_table(), "", "## ストレス試験", "", stress_table(),
                 "", "## フレーム時間の異常の切り分け", "", diagnose_table(), "", "## 計測負荷", "", overhead_table()]
    (OUT / f"tables{suffix}.md").write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))


if __name__ == "__main__":
    import sys
    main(*(sys.argv[1:3]))
