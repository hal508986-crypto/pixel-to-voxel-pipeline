"""E5b-0 修正後（in-flight 3 既定）の計測結果から、2 本立てのゲートの表を作る。

入力: outputs/envfx/e5b0_fix/{baseline,unbounded,product,stress,outline}/summary.json と abba/*.json
出力: outputs/envfx/e5b0_fix/tables.md（判定はしない。事実の値だけを並べる）
"""

import json

import envfx_bench_stats as stats
from envfx_e5b0_scenes import ROOT

FIX = ROOT / "outputs/envfx/e5b0_fix"
PASSES = stats.PASS_NAMES


def load(name):
    path = FIX / name
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []


def f(value, digits=2):
    return f"{value:.{digits}f}"


def gate_row(r):
    g, b, p = r["gate"], r["gate"]["gpu_budget"], r["gate"]["pacing"]
    return [r["label"], f"{r['duration_s']:.1f} s / {r['measured_frames']}", f(b["gpu_p95"]), f(b["gpu_p99"]),
            f(b["period_p95"]), f(b["period_p99"]), f(p["frame_p95"]), f(p["frame_p99"]), f(p["frame_max"], 1),
            str(p["over_33ms"]), str(p["over_50ms"]), str(p["max_consecutive_over_deadline"]), f(p["swap_max"], 1),
            str(r["inflight_max"])]


GATE_HEAD = ["条件", "測定時間 / 総フレーム", "GPU p95", "GPU p99", "間隔 p95", "間隔 p99", "frame p95", "frame p99",
             "frame max", ">33.33 ms", ">50 ms", "連続>16.67 最長", "swap max", "in-flight 最大"]


def table(head, rows):
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def baseline_tables():
    rows = load("baseline/summary.json")
    out = [table(GATE_HEAD, [gate_row(r) for r in rows])]
    out += ["", table(["条件", *PASSES[:7], "合計/全体", "cpu_active p95", "cull p95", "vbo p95", "三角形(主+影)"],
                      [[r["label"], *[f(r["passes"][n]["mean"]) for n in PASSES[:7]], f(r["pass_check"]["ratio"], 4),
                        f(r["cpu_active"]["p95"]), f(r["cpu_sections"]["cull"]["p95"], 3),
                        f(r["cpu_sections"]["vbo"]["p95"], 3), str(r["triangles"])] for r in rows])]
    # 同条件 2 回の GPU p95 の再現性（別プロセス間）
    groups = {}
    for r in rows:
        groups.setdefault((r["case"], r["ortho"]), []).append(r["gate"]["gpu_budget"]["gpu_p95"])
    rep = [[f"{c} o{o}", ", ".join(f(v) for v in vals), f(max(vals) - min(vals), 3)] for (c, o), vals in sorted(groups.items())]
    out += ["", table(["条件", "GPU p95（各回）", "幅"], rep)]
    return "\n".join(out)


def unbounded_tables():
    rows = load("unbounded/summary.json")
    out = [table(GATE_HEAD, [gate_row(r) for r in rows])]
    # 0 / 3 の交互ペアごとの差（3 − 0）。別プロセス間の幅と並べて読む。
    diffs = []
    for case, ortho in sorted({(r["case"], r["ortho"]) for r in rows}):
        sel = [r for r in rows if r["case"] == case and r["ortho"] == ortho]
        for metric, key in (("GPU p95", ("gpu_budget", "gpu_p95")), ("間隔 p95", ("gpu_budget", "period_p95")),
                            ("間隔 p99", ("gpu_budget", "period_p99"))):
            v0 = [r["gate"][key[0]][key[1]] for r in sel if r["inflight"] == 0]
            v3 = [r["gate"][key[0]][key[1]] for r in sel if r["inflight"] == 3]
            if v0 and v3:
                diffs.append([f"{case} o{ortho}", metric, ", ".join(f(v, 3) for v in v0), ", ".join(f(v, 3) for v in v3),
                              f(stats.mean(v3) - stats.mean(v0), 3),
                              f(max(v0 + v3) - min(v0 + v3), 3)])
    out += ["", table(["シーン", "指標", "無制限（各回）", "in-flight 3（各回）", "平均差 (3−0)", "4 回の幅"], diffs)]
    # CPU 区間の比較（無制限 vs 3）。全区間が同じ比で膨らむ（クロック低下の推定）ことを確認する表。
    cpu = []
    for case, ortho in sorted({(r["case"], r["ortho"]) for r in rows}):
        sel = [r for r in rows if r["case"] == case and r["ortho"] == ortho]
        agg = {}
        for inflight in (0, 3):
            runs = [r for r in sel if r["inflight"] == inflight]
            agg[inflight] = {k: {"p95": stats.mean([r["cpu_sections"][k]["p95"] for r in runs])} for k in stats.CPU_SECTIONS
                             if k not in ("swap", "sync")}
        for row in stats.compare_cpu_sections(agg[0], agg[3]):
            cpu.append([f"{case} o{ortho}", row["section"], f(row["unbounded"], 3), f(row["limited"], 3),
                        f(row["delta"], 3), "膨らむ" if row["inflated"] else "-"])
    out += ["", table(["シーン", "CPU 区間", "無制限 p95", "in-flight 3 p95", "差", "判定(+20%かつ+0.05ms超)"], cpu)]
    return "\n".join(out)


def simple_gate(name):
    return table(GATE_HEAD, [gate_row(r) for r in load(f"{name}/summary.json")])


def outline_table():
    rows = load("outline/summary.json")
    body = []
    for r in rows:
        body.append([r["label"], f"{r['duration_s']:.1f} s / {r['measured_frames']}", f(r["gate"]["gpu_budget"]["gpu_p95"]), f(r["gate"]["gpu_budget"]["gpu_p99"]),
                     f(r["gate"]["gpu_budget"]["period_p95"]), f(r["gate"]["pacing"]["frame_p95"]),
                     f(r["gate"]["pacing"]["frame_max"], 1), str(r["gate"]["pacing"]["over_33ms"]),
                     f(r["passes"]["outline_mask"]["mean"]), f(r["passes"]["outline_filter"]["mean"]),
                     f(r["cpu_active"]["p95"]), f(r["frame"]["avg"])])
    return table(["条件", "測定時間 / 総フレーム", "GPU p95", "GPU p99", "間隔 p95", "frame p95", "frame max", ">33.33", "マスク(平均)", "フィルタ(平均)",
                  "cpu_active p95", "frame 平均"], body)


def abba_table():
    head = ["シーン", "ortho", "品質", "種別", "GPU p95 差 t 区間 [95%]（正）", "同 ブートストラップ（参考）", "frame p95 差 t 区間",
            "ブロック数", "t / 幅の比 (boot÷t)", "測定時間 / 総フレーム", "並び（先頭 2 ブロック）"]
    body = []
    for path in sorted((FIX / "abba").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for label, e in data.items():
            if not isinstance(e, dict) or "gpu_ms_p95" not in e:
                continue
            t, b = e["gpu_ms_p95"]["t_ci"], e["gpu_ms_p95"]["ci"]
            ft = e["frame_ms_p95"]["t_ci"]
            ratio = (b["high"] - b["low"]) / (t["high"] - t["low"]) if t["high"] > t["low"] else float("nan")
            body.append([e["case"], str(e["ortho"]), e["quality"], "A/A" if label == "aa" else "A/B",
                         f"{t['mean']:+.3f} [{t['low']:+.3f}, {t['high']:+.3f}]", f"[{b['low']:+.3f}, {b['high']:+.3f}]",
                         f"{ft['mean']:+.2f} [{ft['low']:+.2f}, {ft['high']:+.2f}]", str(e["blocks"]), f(ratio, 2),
                         f"{e['duration_s']:.0f} s / {e['measured_frames']}", ",".join(e["abba_order"].split(",")[:2])])
    return table(head, body)


def main():
    text = ["# E5b-0 修正後の基準値（in-flight 3 既定。自動生成。判定は含まない）", "",
            "## 1. 基準値（VSync OFF・FPS 上限なし・in-flight 3）", "", baseline_tables(), "",
            "## 2. 上限なし（in-flight 0）との交互比較（参考）", "", unbounded_tables(), "",
            "## 3. 製品設定（60 fps 上限 + in-flight）", "", simple_gate("product"), "",
            "## 4. ストレス試験と、60 fps 上限 × in-flight（F4）", "", simple_gate("stress"), "",
            "## 5. 輪郭線（現行実装の参考値）", "", outline_table(), "",
            "## 6. 植生 FX の OFF/ON（ABBA。in-flight 3）", "", abba_table()]
    (FIX / "tables.md").write_text("\n".join(text) + "\n", encoding="utf-8")
    print("\n".join(text))


if __name__ == "__main__":
    main()
