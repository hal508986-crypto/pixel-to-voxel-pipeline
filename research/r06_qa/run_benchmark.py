"""R06-S03 ベンチマーク実行。

python -m research.r06_qa.run_benchmark --assets-root <outputs> --out <dir>
assets-root は成果物 outputs/（gitignore 対象）。無い GLB は skipped として記録し、分母から外して明示する。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import benchmark as B
from . import defects as D

AGENT_B = {"baseline0": 5.15, "baseline1": 5.45, "round1_candA": 7.33, "round1_candB": 7.86, "round1_candC": 7.80,
           "round2": 8.40, "final_best": 8.73}  # docs/research/base3h-animation-refinement/README.md

EXP = "base3h_refinement_rebuild/exp_v2/{}/voxel_base3h_ref.glb"
CLEAN = [  # (id, relative path, profile)
    ("ref_formal", "base3h_formal_candidate/voxel_base3h_ref.glb", "humanoid_3h"),
    *[(f"expv2_{k}", EXP.format(k), "humanoid_3h") for k in ("round1_candA", "round1_candB", "round1_candC", "round2", "final_best")],
    ("legacy_swordswoman", "swordswoman/glb/swordswoman.glb", "humanoid_3h"),
    ("legacy_akane", "akane/glb/akane_swordswoman.glb", "humanoid_3h"),
    ("wpn_broadsword", "char_creator/glb/wpn_broadsword.glb", "weapon_prop"),
    ("wpn_greatsword", "char_creator/glb/wpn_greatsword.glb", "weapon_prop"),
    ("wpn_showcase_sword", "showcase_v2/glb/w_sword.glb", "weapon_prop"),
    ("env_ore_cobalt", "envfx/fixtures/envfx_ore_cobalt.glb", "environment_prop"),
    ("env_cottage_l", "srpg_harbor_town_v3/glb/cottage_l.glb", "environment_prop"),
    ("env_chapel", "srpg_harbor_town_v3/glb/chapel.glb", "environment_prop"),
    ("env_lighthouse", "srpg_harbor_town_v3/glb/lighthouse.glb", "environment_prop"),
    ("monster_golem", "enemies/golem/glb/golem.glb", "monster_grounded"),
    ("monster_skeleton", "enemies/skeleton_spear/glb/skeleton_spear.glb", "monster_grounded"),
    ("monster_zombie", "enemies/zombie/glb/zombie.glb", "monster_grounded"),
    ("monster_slime", "enemies/slime_v2/glb/slime_v2.glb", "monster_grounded"),
    ("monster_wyvern", "enemies/wyvern/glb/wyvern.glb", "monster_floating"),
    ("monster_dragon", "dragon_rigged/glb/dragon_rigged.glb", "monster_grounded"),
    ("boss_tiger", "bosses/magma_tiger/magma_tiger.glb", "monster_grounded"),
    ("boss_wolf", "bosses/ice_wolf_guardian/ice_wolf_guardian.glb", "monster_grounded"),
    ("boss_blackflame", "bosses/blackflame_dragon/blackflame_dragon.glb", "monster_grounded"),
]
HOSTS = ("ref_formal", "expv2_round2")
DEFECTS = [  # (type, label, fn name, kwargs)
    ("mixel", "head_x1.37", "scale_part", {"bone": "Head", "factor": 1.37}),
    ("mixel", "thigh_x1.2", "scale_part", {"bone": "Thigh_L", "factor": 1.2}),
    ("floating", "head_+0.2m", "detach_part", {"bone": "Head", "dy": 0.2}),
    ("floating", "thigh_+0.15m", "detach_part", {"bone": "Thigh_R", "dy": 0.15}),
    ("ground_penetration", "sink_0.10m", "sink_model", {"dy": 0.10}),
    ("ground_penetration", "sink_0.03m", "sink_model", {"dy": 0.03}),
    ("static_bias", "dash_2pct", "damp_clip", {"clip": "Dash", "amplitude": 0.02}),
    ("static_bias", "walk_5pct", "damp_clip", {"clip": "Walk", "amplitude": 0.05}),
    ("color_desaturation", "gray_100", "desaturate_palette", {"mix": 1.0}),
    ("color_desaturation", "gray_60", "desaturate_palette", {"mix": 0.6}),
]


def run(root: Path, out: Path, khronos: bool) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="r06bench_"))
    cases, missing = [], []
    for cid, rel, prof in CLEAN:
        p = root / rel
        (cases if p.exists() else missing).append({"id": cid, "path": p, "profile": prof} if p.exists() else cid)
    cases, dups = B.dedupe(cases)
    rows, timings, reports = [], {}, {}
    for c in cases:
        c["vpm"] = B.estimate_vpm(c["path"])  # 推定できなければ None → プロファイル既定値
        rep, per = B.timed_eval(c["path"], c["profile"], khronos=khronos, vpm=c["vpm"])
        cl = B.classify(rep)
        rows.append({"id": c["id"], "label": "clean", "defect_type": None, "split": B.split_of(c["id"]), **cl,
                     "profile": c["profile"], "overall_pass": rep["overall_pass"], "vpm_used": rep["vox_per_meter_used"], "vpm_estimated": c["vpm"]})
        timings[c["id"]] = per
        reports[c["id"]] = rep
    byid = {c["id"]: c for c in cases}
    for host in HOSTS:
        if host not in byid:
            continue
        for dtype, label, fn, kw in DEFECTS:
            cid = f"{host}__{dtype}__{label}"
            dst = tmp / f"{cid}.glb"
            try:
                getattr(D, fn)(byid[host]["path"], dst, **kw)
            except (StopIteration, ValueError) as exc:
                missing.append(f"{cid} ({exc})")
                continue
            rep, per = B.timed_eval(dst, byid[host]["profile"], khronos=khronos, vpm=byid[host]["vpm"])
            rows.append({"id": cid, "label": "defect", "defect_type": dtype, "split": B.split_of(cid), **B.classify(rep),
                         "profile": byid[host]["profile"], "overall_pass": rep["overall_pass"]})
            timings[cid] = per
    # 履歴 7 アセット vs 独立 AI 評価 (Agent B) の順位相関（探索的・n=7）
    hist = {}
    for k, score in AGENT_B.items():
        p = root / EXP.format(k)
        if not p.exists():
            continue
        rep, _ = B.timed_eval(p, "humanoid_3h", khronos=False)
        L3 = rep["layers"]["L3"]["metrics"]
        hist[k] = {"agent_b": score, "audit_errors": L3["audit_errors"], "audit_warnings": L3["audit_warnings"],
                   "dash_mi_omega": L3["clips"]["Dash"]["mi_omega_rad_s"], "dash_mi_disp": L3["clips"]["Dash"]["mi_disp_h_s"],
                   "static_bias_flagged": any(f["code"] == "L3_STATIC_BIAS" for f in rep["shadow_findings"])}
    corr = {}
    if len(hist) >= 3:
        ks = list(hist)
        ab = [hist[k]["agent_b"] for k in ks]
        corr = {"n": len(ks),
                "existing_audit_vs_agent_b": B.spearman([-(hist[k]["audit_errors"] * 10 + hist[k]["audit_warnings"]) for k in ks], ab),
                "dash_mi_omega_vs_agent_b": B.spearman([hist[k]["dash_mi_omega"] for k in ks], ab),
                "dash_mi_disp_vs_agent_b": B.spearman([hist[k]["dash_mi_disp"] for k in ks], ab)}
    tot = [v["total_ms"] for v in timings.values()]
    add = [v["r06_added_ms"] for v in timings.values()]
    exi = [v["existing_ms"] for v in timings.values()]
    result = {"khronos": khronos, "clean_dedup_n": len(cases), "duplicates_collapsed": dups, "missing": missing,
              "summary": B.summarize(rows), "rows": rows, "historical": hist, "historical_rank_corr": corr,
              "timing_ms": {"n": len(tot), "mean_total": round(sum(tot) / max(len(tot), 1), 1), "max_total": max(tot) if tot else None,
                            "mean_existing": round(sum(exi) / max(len(exi), 1), 1), "mean_r06_added": round(sum(add) / max(len(add), 1), 1),
                            "max_r06_added": max(add) if add else None,
                            "per_asset": timings}}
    (out / "benchmark_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--assets-root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-khronos", action="store_true")
    a = ap.parse_args(argv)
    r = run(Path(a.assets_root), Path(a.out), khronos=not a.no_khronos)
    print(json.dumps({k: r[k] for k in ("clean_dedup_n", "duplicates_collapsed", "missing", "summary", "historical_rank_corr")}, ensure_ascii=False, indent=1)[:4000])
    print("timing", {k: v for k, v in r["timing_ms"].items() if k != "per_asset"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
