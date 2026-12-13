"""Reflexion 失敗経験メモリ: 検証付きの読み込み・適用除外ガード・BM25 検索・陳腐化検査。

- 記録は「命令」ではなく参照情報。適用条件(apply_when)・除外条件(do_not_apply_when)・根拠・仕様コミットを必須とする。
- 適用除外は構造化トークンの完全一致のみ（部分一致で誤って除外/通過させない）。
- 注入するのは candidate のみ（needs_review は明示指定時のみ、fixed_by_test は決定論テストへ昇格済みなので注入しない）。
- トークン数は文字数からの概算（実トークナイザではない）。
"""
from __future__ import annotations

import json
import math
import re
import subprocess
from collections import Counter
from pathlib import Path

REQUIRED = ("failure_id", "taxonomy", "severity", "asset_types", "symptom", "root_cause", "detection_method", "fix_pattern",
            "related_files", "apply_when", "do_not_apply_when", "evidence", "verification", "lifecycle")
STATUSES = ("candidate", "needs_review", "fixed_by_test", "deprecated")
INJECTABLE = ("candidate",)


def load_records(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in Path(path).read_text(encoding="utf-8").splitlines() if ln.strip()]


def validate_record(rec: dict) -> list[str]:
    errs = [f"missing field: {k}" for k in REQUIRED if k not in rec]
    st = rec.get("verification", {}).get("status") if isinstance(rec.get("verification"), dict) else None
    if "verification" in rec and st not in STATUSES:
        errs.append(f"unknown verification.status: {st!r}")
    ev = rec.get("evidence", {})
    if isinstance(ev, dict) and ("source" not in ev or "spec_commit_sha" not in ev):
        errs.append("evidence needs source and spec_commit_sha")
    return errs


def find_duplicate_ids(recs: list[dict]) -> list[str]:
    c = Counter(r["failure_id"] for r in recs)
    return sorted(k for k, v in c.items() if v > 1)


def check_staleness(rec: dict, repo_root: Path, head: str = "HEAD") -> dict:
    """related_files が現在存在するか、仕様コミット以降に変更されたかを git で検査する（意味的な正しさは検査しない）。"""
    root = Path(repo_root)
    missing = [f for f in rec["related_files"] if not (root / f).exists()]
    changed: list[str] = []
    spec = rec["evidence"]["spec_commit_sha"]
    for f in rec["related_files"]:
        if f in missing:
            continue
        p = subprocess.run(["git", "diff", "--quiet", spec, head, "--", f], cwd=root, capture_output=True)
        if p.returncode == 1:
            changed.append(f)
    return {"missing_files": missing, "changed_files": changed}


def _tok(text: str) -> list[str]:
    text = text.lower()
    out = re.findall(r"[a-z0-9_\-\.]+", text)
    for run in re.findall(r"[぀-ヿ一-鿿]+", text):
        out += [run] if len(run) <= 2 else [run[i:i + 2] for i in range(len(run) - 1)]
    return out


class MemoryStore:
    def __init__(self, records: list[dict]):
        self.records = records
        self._docs = [_tok(self._text(r)) for r in records]
        self._df = Counter(t for d in self._docs for t in set(d))
        self._avgdl = sum(map(len, self._docs)) / max(len(self._docs), 1)

    @staticmethod
    def _text(r: dict) -> str:
        dm = r.get("detection_method") or {}
        return " ".join([
            r["failure_id"], r.get("taxonomy", ""), " ".join(r.get("asset_types", [])),
            " ".join(r.get("tags", [])), " ".join(r.get("trigger_codes", [])),
            str(dm.get("command_or_rule", "")),
            r["symptom"], r["root_cause"], r["fix_pattern"].get("summary", ""), " ".join(r.get("apply_when", [])),
        ])

    def eligible(self, ctx: dict, include_unreviewed: bool = False) -> list[dict]:
        allowed = set(INJECTABLE) | ({"needs_review"} if include_unreviewed else set())
        flags = {f.lower() for f in ctx.get("context_flags", [])}
        want = ctx.get("asset_type", "all")
        out = []
        for r in self.records:
            if r["verification"]["status"] not in allowed:
                continue
            types = r.get("asset_types", ["all"])
            if "all" not in types and want != "all" and want not in types:
                continue
            if flags & {c.lower() for c in r.get("do_not_apply_when", [])}:
                continue
            out.append(r)
        return out

    def retrieve(self, query: str, ctx: dict, top_k: int = 3, include_unreviewed: bool = False) -> list[dict]:
        q = _tok(query)
        elig = self.eligible(ctx, include_unreviewed)
        if not q or not elig:
            return []
        idx = {id(r): i for i, r in enumerate(self.records)}
        N, k1, b = len(self.records), 1.5, 0.75
        scored = []
        for r in elig:
            doc = self._docs[idx[id(r)]]
            tf = Counter(doc)
            s = 0.0
            for t in q:
                if t in tf:
                    idf = math.log(1.0 + (N - self._df[t] + 0.5) / (self._df[t] + 0.5))
                    s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(doc) / max(self._avgdl, 1.0)))
            if s > 0:
                scored.append((s, r))
        scored.sort(key=lambda x: -x[0])
        return [dict(r, _score=round(s, 4)) for s, r in scored[:top_k]]

    @staticmethod
    def format_injection(recs: list[dict]) -> tuple[str, int]:
        if not recs:
            return "", 0
        lines = ["### 過去の失敗知識（参考。記載の適用外条件に当てはまる場合は無視する）"]
        for r in recs:
            lines.append(f"- {r['failure_id']} ({r['severity']}): 症状={r['symptom']} / 対処={r['fix_pattern'].get('summary', '')} / "
                         f"適用外={', '.join(r.get('do_not_apply_when') or ['なし'])}")
        text = "\n".join(lines)
        return text, max(1, int(len(text) / 2.2))  # 概算（日英混在 ≒ 2.2 文字/トークン）


def build_code_to_gotcha_map(records: list[dict]) -> dict[str, list[str]]:
    """PoC-0: gotchas.jsonl の `trigger_codes` から所見コード -> failure_id リストを自動生成する。"""
    mapping: dict[str, list[str]] = {}
    for r in records:
        fid = r["failure_id"]
        for code in r.get("trigger_codes", []):
            bucket = mapping.setdefault(str(code), [])
            if fid not in bucket:
                bucket.append(fid)
    return mapping
