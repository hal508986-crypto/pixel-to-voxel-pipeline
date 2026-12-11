#!/usr/bin/env python3
"""P2.1 / P3 決定論的NPCランダム生成エンジン（PCG32＋整数重み抽選＋コンテンツベースrevision）。

Python / JavaScript / C++ の3言語で同一シードから完全一致のNPC外見定義を生成し、
旧P2方式のNPC定義も確定済みパーツIDと配色から後方互換で読み込める。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from core.asset_io import PARTS_DIR, load_all_part_metadata, validate_part_selection
from core.deterministic_rng import (
    GENERATOR_VERSION,
    SLOTS_ORDER,
    build_incompatible_map,
    generate_npc_deterministic,
    load_npc_descriptor_compat,
)
from core.revision import compute_all_revisions


def generate_npc_population(
    count: int = 100,
    base_seed: int = 202600,
    out_json: Path | None = None,
    out_report: Path | None = None,
    parts_dir: Path = PARTS_DIR,
) -> Tuple[dict, dict]:
    profiles_cfg = json.loads((PROJECT_ROOT / "configs" / "npc_profiles.json").read_text(encoding="utf-8"))
    harmonies_cfg = json.loads((PROJECT_ROOT / "configs" / "color_harmonies.json").read_text(encoding="utf-8"))
    metas = load_all_part_metadata(parts_dir)
    incompatible_map = build_incompatible_map(metas)
    revs = compute_all_revisions(PROJECT_ROOT, parts_dir)
    rev_header = {k: v for k, v in revs.items() if k != "per_part_revisions"}

    npcs: List[dict] = []
    for i in range(count):
        npcs.append(
            generate_npc_deterministic(
                base_seed + i,
                None,
                profiles_cfg,
                harmonies_cfg,
                incompatible_map,
                rev_header,
            )
        )

    repro_ok = all(
        generate_npc_deterministic(base_seed + i, None, profiles_cfg, harmonies_cfg, incompatible_map, rev_header)
        == npcs[i]
        for i in range(min(20, count))
    )

    part_sigs = [tuple((k, n["parts"][k]) for k in SLOTS_ORDER) for n in npcs]
    full_sigs = [
        (tuple((k, n["parts"][k]) for k in SLOTS_ORDER), tuple((k, n["colors"][k]) for k in sorted(n["colors"])))
        for n in npcs
    ]
    job_counts = Counter(n["job_id"] for n in npcs)
    harmony_counts = Counter(n["harmony_id"] for n in npcs)
    slot_usage = {slot: dict(Counter(str(n["parts"][slot]) for n in npcs)) for slot in SLOTS_ORDER}
    total_retries = sum(n["conflict_retries"] for n in npcs)
    total_fallbacks = sum(1 for n in npcs if n["fallback_applied"])

    invalid_npcs = 0
    for n in npcs:
        pm = [metas[aid] for aid in n["parts"].values() if aid is not None]
        if validate_part_selection(pm):
            invalid_npcs += 1

    payload = {
        "schema_version": "2.1.0",
        "count": count,
        "base_seed": base_seed,
        "revisions": rev_header,
        "generator_version": GENERATOR_VERSION,
        "npcs": npcs,
    }
    diversity_report = {
        "schema_version": "2.1.0",
        "count": count,
        "base_seed": base_seed,
        "generator_version": GENERATOR_VERSION,
        "revisions": rev_header,
        "deterministic_reproduction_pass": repro_ok,
        "invalid_combination_count": invalid_npcs,
        "conflict_avoidance_retries": total_retries,
        "fallback_count": total_fallbacks,
        "unique_part_combinations": len(set(part_sigs)),
        "unique_full_appearances": len(set(full_sigs)),
        "duplicate_full_appearances": count - len(set(full_sigs)),
        "job_distribution": dict(job_counts),
        "harmony_distribution": dict(harmony_counts),
        "slot_usage": slot_usage,
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out_report is not None:
        out_report.parent.mkdir(parents=True, exist_ok=True)
        out_report.write_text(json.dumps(diversity_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload, diversity_report


def generate_golden_vectors_1000(out_path: Path, parts_dir: Path = PARTS_DIR) -> dict:
    """Python / JS / C++ の3言語完全一致検証用 1,000シード・ゴールデンテストベクトルを生成する。"""
    profiles_cfg = json.loads((PROJECT_ROOT / "configs" / "npc_profiles.json").read_text(encoding="utf-8"))
    harmonies_cfg = json.loads((PROJECT_ROOT / "configs" / "color_harmonies.json").read_text(encoding="utf-8"))
    metas = load_all_part_metadata(parts_dir)
    incompatible_map = build_incompatible_map(metas)
    revs = compute_all_revisions(PROJECT_ROOT, parts_dir)
    rev_header = {k: v for k, v in revs.items() if k != "per_part_revisions"}

    cases = []
    # 900件: 職業未指定 (seeds 202600..203499)
    for i in range(900):
        seed = 202600 + i
        npc = generate_npc_deterministic(seed, None, profiles_cfg, harmonies_cfg, incompatible_map, rev_header)
        cases.append({
            "seed": seed,
            "requested_job_id": None,
            "expected": {
                "job_id": npc["job_id"],
                "parts": npc["parts"],
                "colors": npc["colors"],
                "harmony_id": npc["harmony_id"],
                "conflict_retries": npc["conflict_retries"],
                "fallback_applied": npc["fallback_applied"],
            },
        })
    # 100件: 職業明示指定 (7職業をローテーション, seeds 0..99)
    jobs = sorted(profiles_cfg["profiles"].keys())
    for i in range(100):
        seed = i
        req_job = jobs[i % len(jobs)]
        npc = generate_npc_deterministic(seed, req_job, profiles_cfg, harmonies_cfg, incompatible_map, rev_header)
        cases.append({
            "seed": seed,
            "requested_job_id": req_job,
            "expected": {
                "job_id": npc["job_id"],
                "parts": npc["parts"],
                "colors": npc["colors"],
                "harmony_id": npc["harmony_id"],
                "conflict_retries": npc["conflict_retries"],
                "fallback_applied": npc["fallback_applied"],
            },
        })

    doc = {
        "schema_version": "2.1.0",
        "generator_version": GENERATOR_VERSION,
        "revisions": rev_header,
        "total_cases": len(cases),
        "cases_with_conflict_retries": sum(1 for c in cases if c["expected"]["conflict_retries"] > 0),
        "cases": cases,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return doc


def main() -> None:
    parser = argparse.ArgumentParser(description="P2.1/P3 決定論的NPCランダム生成")
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--base-seed", type=int, default=202600)
    parser.add_argument("--out-json", type=Path, default=PROJECT_ROOT / "outputs" / "npcs" / "npcs_100.json")
    parser.add_argument("--out-report", type=Path, default=PROJECT_ROOT / "reports" / "npc_diversity_report.json")
    parser.add_argument("--golden-1000", type=Path, default=PROJECT_ROOT / "tests" / "golden_vectors" / "npc_rng_1000.json")
    args = parser.parse_args()
    _, rep = generate_npc_population(args.count, args.base_seed, args.out_json, args.out_report)
    g = generate_golden_vectors_1000(args.golden_1000)
    print(json.dumps({
        "npc_100": {
            "count": rep["count"],
            "unique_part_combinations": rep["unique_part_combinations"],
            "unique_full_appearances": rep["unique_full_appearances"],
            "invalid_combination_count": rep["invalid_combination_count"],
            "conflict_avoidance_retries": rep["conflict_avoidance_retries"],
        },
        "golden_1000": {
            "total_cases": g["total_cases"],
            "cases_with_conflict_retries": g["cases_with_conflict_retries"],
        },
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
