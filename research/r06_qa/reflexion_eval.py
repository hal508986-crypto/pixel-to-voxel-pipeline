"""Reflexion メモリの決定論的評価（LLM を使わない部分のみ）。

測るもの: 想定記録の recall@k / MRR、除外条件トラップでの負の転移率、条件別の注入トークン概算。
測らないもの: LLM による生成成功率・再発率（実 LLM 追試は未実施。PoC の 75%→0% は制御シミュレーションで、ここでは再現しない）。
クエリは記録を知る実装担当が作成したため楽観的になり得る（author バイアス）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from .reflexion import MemoryStore, load_records

ROOT = Path(__file__).resolve().parents[2]


def evaluate(records_path: Path, queries_path: Path, top_k: int = 3) -> dict:
    recs = load_records(records_path)
    store = MemoryStore(recs)
    qs = [json.loads(ln) for ln in Path(queries_path).read_text(encoding="utf-8").splitlines() if ln.strip()]
    pos = [q for q in qs if q["expected_ids"]]
    neg = [q for q in qs if q["must_not_return"]]
    hits = rr = 0.0
    misses = []
    for q in pos:
        got = [r["failure_id"] for r in store.retrieve(q["query"], q["context"], top_k=top_k)]
        ranks = [got.index(e) + 1 for e in q["expected_ids"] if e in got]
        if ranks:
            hits += 1
            rr += 1.0 / min(ranks)
        else:
            misses.append({"id": q["id"], "expected": q["expected_ids"], "got": got})
    leaks, trap_total = [], 0
    for q in neg:
        trap_total += 1
        got = [r["failure_id"] for r in store.retrieve(q["query"], q["context"], top_k=top_k)]
        bad = [g for g in got if g in q["must_not_return"]]
        if bad:
            leaks.append({"id": q["id"], "leaked": bad})
    # ガード無し（全件から BM25 のみ）で同じトラップを解くと何件漏れるか = ガードの寄与
    ungated_leaks = 0
    for q in neg:
        ungated = MemoryStore([dict(r, do_not_apply_when=[], asset_types=["all"]) for r in recs])
        got = [r["failure_id"] for r in ungated.retrieve(q["query"], {"asset_type": "all", "context_flags": []}, top_k=top_k)]
        ungated_leaks += bool([g for g in got if g in q["must_not_return"]])
    inj = lambda rs: store.format_injection(rs)[1]  # noqa: E731
    sel_tokens = [inj(store.retrieve(q["query"], q["context"], top_k=top_k)) for q in qs]
    return {
        "records": len(recs), "injectable": len(store.eligible({"asset_type": "all", "context_flags": []})),
        "status_counts": {s: sum(r["verification"]["status"] == s for r in recs) for s in ("candidate", "needs_review", "fixed_by_test", "deprecated")},
        "positive_queries": len(pos), "recall_at_k": round(hits / max(len(pos), 1), 3), "k": top_k, "mrr": round(rr / max(len(pos), 1), 3),
        "misses": misses, "trap_queries": trap_total, "negative_transfer_leaks_with_guard": len(leaks), "leak_details": leaks,
        "negative_transfer_leaks_without_guard": ungated_leaks,
        "tokens_estimate": {"none": 0, "all_records": inj(recs), "selective_mean": round(sum(sel_tokens) / max(len(sel_tokens), 1), 1)},
        "caveats": ["クエリは実装担当作成（author バイアス）", "トークン数は文字数からの概算", "LLM 生成成功率は未測定"],
    }


if __name__ == "__main__":
    base = Path(__file__).resolve().parent / "reflexion_memory"
    print(json.dumps(evaluate(base / "gotchas.jsonl", base / "eval_queries.jsonl"), ensure_ascii=False, indent=2))
