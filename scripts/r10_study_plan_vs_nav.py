r"""R10-S03: 計画層の到達予測と、既存洞窟タイルによる nav 実測の一致率を測る。

  .\.venv\Scripts\python.exe scripts\r10_study_plan_vs_nav.py --set eval --n 20 --size 36
校正用(cal)と独立評価(eval)のシード集合は別。出力は outputs/r10_study/ (gitignore 対象) に JSON。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.r10_spatial import plan as P  # noqa: E402
from scripts.r10_spatial import plan_eval as E  # noqa: E402
from scripts.r10_spatial import realize as RZ  # noqa: E402
from scripts.r10_spatial.units import AGENT_PRESETS, AgentProfile  # noqa: E402

TACTICAL = AgentProfile("humanoid_tactical", 0.30, 1.60, 0.25, 0.25)
AGENTS = [AGENT_PRESETS["humanoid_base3h"], TACTICAL, AGENT_PRESETS["boss_large"]]


def run(seed_set, n, size, gen_name, params):
    gen = {"graph": P.generate_graph_guided, "bsp": P.generate_bsp}[gen_name]
    seeds = list(seed_set)[:n]
    rows = []
    t0 = time.perf_counter()
    for sd in seeds:
        plan = gen(size, size, seed=sd, **params)
        real = RZ.realize(plan, seed=sd)
        row = {"seed": sd}
        for a in AGENTS:
            row[a.name] = RZ.compare_plan_nav(plan, real, a)
        rows.append(row)
    dt = time.perf_counter() - t0
    summ = {}
    for a in AGENTS:
        cs = [r[a.name] for r in rows]
        summ[a.name] = {
            "agree_rate": sum(c["agree"] for c in cs) / len(cs),
            "plan_ex": sum(c["plan_entrance_to_exit"] for c in cs) / len(cs),
            "nav_ex": sum(c["nav_entrance_to_exit"] for c in cs) / len(cs),
            "plan_true_nav_false": sum(c["plan_entrance_to_exit"] and not c["nav_entrance_to_exit"] for c in cs),
            "plan_false_nav_true": sum((not c["plan_entrance_to_exit"]) and c["nav_entrance_to_exit"] for c in cs),
            "rooms_plan_only": sum(len(c["plan_only_rooms"]) for c in cs),
            "rooms_nav_only": sum(len(c["nav_only_rooms"]) for c in cs),
        }
    return {"gen": gen_name, "params": params, "n": len(seeds), "sec_per_seed": dt / len(seeds), "summary": summ, "rows": rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", choices=["cal", "eval"], default="eval")
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--size", type=int, default=36)
    ap.add_argument("--gen", choices=["graph", "bsp"], default="graph")
    ap.add_argument("--width", type=int, default=1)
    ap.add_argument("--tier-range", type=int, default=2)
    a = ap.parse_args()
    seeds = E.CALIBRATION_SEEDS if a.set == "cal" else E.EVAL_SEEDS
    params = {"corridor_width": a.width, "tier_range": a.tier_range}
    out = run(seeds, a.n, a.size, a.gen, params)
    out["seed_set"] = a.set
    d = ROOT / "outputs" / "r10_study"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"plan_vs_nav_{a.gen}_{a.set}_w{a.width}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("gen", "params", "seed_set", "n", "sec_per_seed", "summary")}, indent=1))


if __name__ == "__main__":
    main()
