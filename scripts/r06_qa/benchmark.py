"""R06-S03 ベンチマーク: 同一条件で「既存ゲート」と「R06（shadow 込み）」を比較する。

- 正常: 実アセット（sha256 重複は 1 件に畳む）。異常: 決定論的に注入した欠陥（seed 不要・手順固定）。
- split は case id の sha256 で決定（閾値調整に使ったデータと検証用を機械的に分離）。本ブランチでは閾値を調整していないため、
  両 split を併記する（調整が入った場合に dev でのみ行う）。
- 「既存ゲート」= L0 の既存必須ゲート + audit_animation の error（= R06 レポートの hard のうち L0/L3_AUDIT 由来）。
- 「R06 flagged」= hard / warn / shadow のいずれか 1 件以上。
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from . import defects
from .gate import evaluate_asset


def split_of(case_id: str) -> str:
    return "dev" if int(hashlib.sha256(case_id.encode()).hexdigest(), 16) % 2 == 0 else "heldout"


def sha256_file(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _is_existing_gate(f: dict) -> bool:
    return f["tier"] == "hard" and (f["layer"] == "L0" or f["code"].startswith("L3_AUDIT_"))


def classify(report: dict) -> dict:
    """existing_gate_fail: 既存ゲート（L0 の既存必須ゲート＋audit_animation の生の error）が落とすか。プロファイルでの降格は無関係。
    r06_flagged: hard または shadow が 1 件以上（warn=予算超過などは検出に数えない）。"""
    l3 = report["layers"].get("L3", {}).get("metrics", {})
    existing = any(_is_existing_gate(f) for f in report["hard_failures"] if f["layer"] == "L0") or bool(l3.get("audit_error_codes"))
    flagged = report["hard_failures"] + report["shadow_findings"]
    return {"existing_gate_fail": existing, "r06_flagged": bool(flagged),
            "codes": sorted({f["code"] for f in flagged + report["warnings"]})}


def dedupe(cases: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]:
    seen: dict[str, str] = {}
    keep, dups = [], []
    for c in cases:
        h = sha256_file(c["path"])
        if h in seen:
            dups.append((c["id"], seen[h]))
        else:
            seen[h] = c["id"]
            keep.append({**c, "sha256": h})
    return keep, dups


def estimate_vpm(path) -> float | None:
    from pygltflib import GLTF2
    from . import glb_io
    g = GLTF2().load(str(path))
    return glb_io.estimate_vox_per_meter(g, g.binary_blob())


def timed_eval(path, profile, *, khronos: bool, vpm: float | None = None) -> tuple[dict, dict]:
    """内訳: existing_ms（L0 + 既存 audit）と r06_added_ms（L1 + 運動強度 + L5）を分ける。"""
    t = time.perf_counter()
    rep = evaluate_asset(path, profile, run_khronos=khronos, vox_per_meter=vpm)
    total = (time.perf_counter() - t) * 1000
    L = rep["layers"]
    ev = lambda k: L[k]["elapsed_ms"] if L[k]["status"] == "evaluated" else 0.0  # noqa: E731
    l3 = L["L3"]["metrics"] if L["L3"]["status"] == "evaluated" else {}
    per = {"total_ms": round(total, 1), "L0_ms": ev("L0"), "audit_ms": l3.get("audit_ms", 0.0),
           "existing_ms": round(ev("L0") + l3.get("audit_ms", 0.0), 1),
           "r06_added_ms": round(ev("L1") + l3.get("motion_ms", 0.0) + ev("L5"), 1)}
    return rep, per


def summarize(rows: list[dict]) -> dict:
    """rows: {label:'clean'|'defect', defect_type, split, existing_gate_fail, r06_flagged}"""
    out: dict = {}
    for scope in ("all", "dev", "heldout"):
        sub = [r for r in rows if scope == "all" or r["split"] == scope]
        cl = [r for r in sub if r["label"] == "clean"]
        df = [r for r in sub if r["label"] == "defect"]
        out[scope] = {
            "clean_n": len(cl), "defect_n": len(df),
            "existing": {"fp": sum(r["existing_gate_fail"] for r in cl), "tp": sum(r["existing_gate_fail"] for r in df)},
            "r06_flagged": {"fp": sum(r["r06_flagged"] for r in cl), "tp": sum(r["r06_flagged"] for r in df)},
        }
    by_type: dict = {}
    for r in rows:
        if r["label"] == "defect":
            t = by_type.setdefault(r["defect_type"], {"n": 0, "existing": 0, "r06": 0})
            t["n"] += 1
            t["existing"] += r["existing_gate_fail"]
            t["r06"] += r["r06_flagged"]
    out["by_defect_type"] = by_type
    return out


def spearman(a: list[float], b: list[float]) -> float:
    import numpy as np

    def rank(x):
        order = np.argsort(x, kind="stable")
        r = np.empty(len(x))
        i = 0
        xs = np.asarray(x)[order]
        while i < len(x):
            j = i
            while j + 1 < len(x) and xs[j + 1] == xs[i]:
                j += 1
            r[order[i:j + 1]] = (i + j) / 2.0
            i = j + 1
        return r
    ra, rb = rank(a), rank(b)
    if ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])
