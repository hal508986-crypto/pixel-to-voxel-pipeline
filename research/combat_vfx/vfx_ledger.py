"""VFX 向け不変 Run Ledger ＆ 決定論失敗蒸留器（公開リポ境界厳守: 絶対パス非保存）。

- 記録先: `<ledger_root>/runs/vfx_<job>/attempt_XXXX/`
- `meta.json` を最後に 1 回書き込んで確定（確定後は追記専用・不変）。
- `distill_vfx_priors` で失敗率マップ `vfx_priors.json` と人間レビュー待ち `gotcha_candidates` を生成。
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:[/\\]|/Users/|/home/|\\\\[A-Za-z0-9_.-]+)")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _current_git_sha() -> str:
    try:
        p = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=5)
        if p.returncode == 0:
            return p.stdout.strip()
    except Exception:
        pass
    return "unknown"


def _assert_no_abs_paths(obj: Any, where: str = "$") -> None:
    if isinstance(obj, str):
        if _ABS_PATH_RE.search(obj):
            raise ValueError(f"公開境界違反: ローカル絶対パスが検出されました ({where}): {obj!r}")
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            _assert_no_abs_paths(item, f"{where}[{i}]")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_abs_paths(v, f"{where}.{k}")


def _next_attempt_dir(job_dir: Path) -> tuple[str, Path]:
    job_dir.mkdir(parents=True, exist_ok=True)
    existing: list[int] = []
    for p in job_dir.iterdir():
        if p.is_dir() and p.name.startswith("attempt_"):
            try:
                existing.append(int(p.name.split("_", 1)[1]))
            except ValueError:
                pass
    next_num = (max(existing) + 1) if existing else 1
    attempt_id = f"attempt_{next_num:04d}"
    return attempt_id, job_dir / attempt_id


def _atomic_write_json(path: Path, obj: dict[str, Any]) -> None:
    _assert_no_abs_paths(obj, where=path.name)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _sanitize_eval_record(rec: dict[str, Any]) -> dict[str, Any]:
    out = dict(rec)
    for k in list(out.keys()):
        v = out[k]
        if isinstance(v, str) and _ABS_PATH_RE.search(v):
            out[k] = Path(v).name
    if "render_png" in out and isinstance(out["render_png"], str):
        out["render_png"] = Path(out["render_png"]).name
    return out


def record_vfx_run(
    ledger_root: str | Path,
    job: str,
    spec_path: str | Path,
    eval_records: list[dict[str, Any]],
    *,
    glb_path: str | Path | None = None,
    cmd: str = "",
    git_sha: str | None = None,
) -> dict[str, Any]:
    """VFX 評価結果（合格・不合格とも）を `runs/vfx_<job>/attempt_XXXX/` へ不変記録する。"""
    job_norm = job if job.startswith("vfx_") else f"vfx_{job}"
    sp_path = Path(spec_path)
    spec_obj = json.loads(sp_path.read_text(encoding="utf-8")) if sp_path.exists() else {}
    asset_id = str(spec_obj.get("asset_id") or "")

    lroot = Path(ledger_root)
    attempt_id, adir = _next_attempt_dir(lroot / "runs" / job_norm)
    adir.mkdir(parents=True, exist_ok=False)
    run_id = f"{job_norm}/{attempt_id}"

    glb_p = Path(glb_path) if glb_path else None
    request_doc = {
        "run_id": run_id,
        "job": job_norm,
        "attempt_id": attempt_id,
        "asset_id": asset_id,
        "spec_name": sp_path.name,
        "spec_sha256": _sha256_file(sp_path) if sp_path.exists() else None,
        "input_glb_name": glb_p.name if glb_p else None,
        "input_glb_sha256": _sha256_file(glb_p) if (glb_p and glb_p.exists()) else None,
        "git_sha": git_sha or _current_git_sha(),
        "cmd": cmd,
    }
    _atomic_write_json(adir / "request.json", request_doc)

    sanitized_evals = [_sanitize_eval_record(r) for r in eval_records]
    for idx, r in enumerate(sanitized_evals):
        _assert_no_abs_paths(r, where=f"eval_log[{idx}]")

    eval_log_path = adir / "eval_log.jsonl"
    eval_log_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in sanitized_evals) + ("\n" if sanitized_evals else ""),
        encoding="utf-8",
    )

    fail_counter: Counter[str] = Counter()
    passed_count = 0
    for r in sanitized_evals:
        if r.get("passed"):
            passed_count += 1
        for f in r.get("failures", []):
            fail_counter[str(f).split(":", 1)[0]] += 1

    result_doc = {
        "run_id": run_id,
        "asset_id": asset_id,
        "eval_count": len(sanitized_evals),
        "passed_count": passed_count,
        "failed_count": len(sanitized_evals) - passed_count,
        "pass_rate": round(passed_count / max(1, len(sanitized_evals)), 4),
        "failure_counts": dict(fail_counter.most_common()),
    }
    _atomic_write_json(adir / "result.json", result_doc)

    meta_doc = {
        "schema_version": "vfx-ledger-v1",
        "run_id": run_id,
        "committed": True,
        "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "eval_count": len(sanitized_evals),
        "result_sha256": _sha256_file(adir / "result.json"),
        "eval_log_sha256": _sha256_file(eval_log_path),
    }
    _atomic_write_json(adir / "meta.json", meta_doc)
    return {"run_id": run_id, "dir": str(adir), "meta": meta_doc, "result": result_doc}


def load_vfx_run(run_dir: str | Path) -> dict[str, Any]:
    rdir = Path(run_dir)
    meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
    if not meta.get("committed"):
        raise ValueError(f"未確定の VFX run です: {rdir}")
    req = json.loads((rdir / "request.json").read_text(encoding="utf-8"))
    res = json.loads((rdir / "result.json").read_text(encoding="utf-8"))
    evals = [json.loads(ln) for ln in (rdir / "eval_log.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    return {"dir": str(rdir), "meta": meta, "request": req, "result": res, "evals": evals}


def iter_vfx_runs(ledger_root: str | Path, *, asset_id: str | None = None) -> Iterator[dict[str, Any]]:
    runs_root = Path(ledger_root) / "runs"
    if not runs_root.exists():
        return
    for job_dir in sorted(p for p in runs_root.iterdir() if p.is_dir() and p.name.startswith("vfx_")):
        for adir in sorted(p for p in job_dir.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            meta = json.loads((adir / "meta.json").read_text(encoding="utf-8"))
            if not meta.get("committed"):
                continue
            req = json.loads((adir / "request.json").read_text(encoding="utf-8"))
            if asset_id and req.get("asset_id") != asset_id:
                continue
            yield load_vfx_run(adir)


def distill_vfx_priors(
    ledger_root: str | Path,
    *,
    asset_id: str | None = None,
    bins: int = 4,
    out_path: str | Path | None = None,
) -> dict[str, Any]:
    """確定済み VFX Run Ledger から失敗率マップ `vfx_priors.json` とレビュー待ち gotcha 候補を決定論蒸留する。"""
    runs = list(iter_vfx_runs(ledger_root, asset_id=asset_id))
    if not runs:
        raise ValueError(f"確定済み VFX run が見つかりません: {ledger_root}")

    source_run_ids: list[str] = []
    all_evals: list[dict[str, Any]] = []
    fail_reasons: Counter[str] = Counter()
    param_keys_set: set[str] = set()

    for r in runs:
        source_run_ids.append(r["meta"]["run_id"])
        for ev in r["evals"]:
            all_evals.append(ev)
            params = ev.get("params")
            if isinstance(params, dict):
                for k, v in params.items():
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        param_keys_set.add(k)
            if not ev.get("passed", False):
                for f in ev.get("failures", []):
                    fail_reasons[str(f).split(":", 1)[0]] += 1

    param_names = sorted(param_keys_set)
    total_evals = len(all_evals)
    passed_count = sum(1 for e in all_evals if e.get("passed", False))
    overall_valid = float(passed_count / total_evals) if total_evals else 0.0

    dimensions: list[dict[str, Any]] = []
    gotcha_candidates: list[dict[str, Any]] = []

    for pname in param_names:
        vals: list[float] = []
        pflags: list[bool] = []
        for ev in all_evals:
            params = ev.get("params", {})
            if pname in params and isinstance(params[pname], (int, float)) and not isinstance(params[pname], bool):
                vals.append(float(params[pname]))
                pflags.append(bool(ev.get("passed", False)))
        if not vals:
            continue

        arr = np.asarray(vals, dtype=np.float64)
        p_arr = np.asarray(pflags, dtype=bool)
        lo, hi = float(arr.min()), float(arr.max())
        if abs(hi - lo) < 1e-9:
            hi = lo + 1.0
        edges = np.linspace(lo, hi, bins + 1)

        totals, fails, rates = [], [], []
        for b in range(bins):
            if b == bins - 1:
                mask = (arr >= edges[b]) & (arr <= edges[b + 1])
            else:
                mask = (arr >= edges[b]) & (arr < edges[b + 1])
            cnt = int(mask.sum())
            fcnt = int((~p_arr[mask]).sum()) if cnt else 0
            rate = (fcnt + 0.5) / (cnt + 1.0)
            totals.append(cnt)
            fails.append(fcnt)
            rates.append(round(float(rate), 4))

        safe_bins = [b for b, r in enumerate(rates) if r <= 0.4]
        safe_range = (
            [round(float(edges[safe_bins[0]]), 4), round(float(edges[safe_bins[-1] + 1]), 4)]
            if safe_bins
            else [round(lo, 4), round(hi, 4)]
        )
        dimensions.append({
            "name": pname,
            "bounds": [round(lo, 4), round(hi, 4)],
            "bin_edges": [round(float(x), 4) for x in edges],
            "bin_totals": totals,
            "bin_failures": fails,
            "bin_fail_rates": rates,
            "recommended_safe_range": safe_range,
        })

        for b in range(bins):
            if totals[b] >= 2 and (fails[b] / totals[b]) >= 0.75:
                gotcha_candidates.append({
                    "status": "candidate_proposal_only",
                    "parameter": pname,
                    "danger_range": [round(float(edges[b]), 4), round(float(edges[b + 1]), 4)],
                    "observed_fail_rate": round(fails[b] / totals[b], 4),
                    "sample_count": totals[b],
                    "source_runs": source_run_ids,
                })

    doc = {
        "schema_version": "vfx-priors-v1",
        "asset_id_filter": asset_id,
        "source_runs": source_run_ids,
        "total_evals": total_evals,
        "overall_valid_rate": round(overall_valid, 4),
        "failure_summary": dict(sorted(fail_reasons.items())),
        "dimensions": dimensions,
        "gotcha_candidates": gotcha_candidates,
    }
    _assert_no_abs_paths(doc, where="vfx_priors")
    if out_path:
        op = Path(out_path)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    return doc
