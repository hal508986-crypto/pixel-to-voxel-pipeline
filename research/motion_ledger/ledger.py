"""不変 Run Ledger（追記専用・ID 単調増加・meta.json 最後書き出し確定・公開境界厳守）。

- 各試行は `<ledger_root>/runs/<job>/<attempt_XXXX>/` に不変記録として確定する。
- ローカル絶対パスや非公開 URL は一切記録せず、ファイル名と SHA-256 ハッシュのみを残す。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[2]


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


def _next_attempt_dir(job_dir: Path) -> tuple[str, Path]:
    job_dir.mkdir(parents=True, exist_ok=True)
    existing = []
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
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def record_qd_run(
    ledger_root: str | Path,
    job: str,
    qd_out_dir: str | Path,
    *,
    input_glb: str | Path | None = None,
    cmd: str = "",
    git_sha: str | None = None,
) -> dict[str, Any]:
    """`qd-explore` の出力ディレクトリ（qd_summary.json + eval_log.jsonl）を不変 Run Ledger へ確定記録する。"""
    qdir = Path(qd_out_dir)
    summary_path = qdir / "qd_summary.json"
    eval_log_path = qdir / "eval_log.jsonl"
    if not summary_path.exists() or not eval_log_path.exists():
        raise FileNotFoundError(f"qd_summary.json または eval_log.jsonl が見つかりません: {qdir}")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    eval_lines = [ln for ln in eval_log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    fail_counter: Counter[str] = Counter()
    for ln in eval_lines:
        rec = json.loads(ln)
        for f in rec.get("failures", []):
            fail_counter[str(f).split("=", 1)[0]] += 1

    lroot = Path(ledger_root)
    attempt_id, adir = _next_attempt_dir(lroot / "runs" / job)
    adir.mkdir(parents=True, exist_ok=False)
    run_id = f"{job}/{attempt_id}"

    # 公開境界: 絶対パスは書かずファイル名とハッシュのみ
    in_glb_path = Path(input_glb) if input_glb else None
    request_doc = {
        "run_id": run_id,
        "job": job,
        "attempt_id": attempt_id,
        "mode": summary["mode"],
        "clip": summary["clip"],
        "seed": summary["seed"],
        "used_prior": bool(summary.get("used_prior", False)),
        "grid_dims": summary["grid_dims"],
        "keys_24fps": summary["keys_24fps"],
        "input_glb_name": in_glb_path.name if in_glb_path else None,
        "input_glb_sha256": _sha256_file(in_glb_path) if (in_glb_path and in_glb_path.exists()) else None,
        "git_sha": git_sha or _current_git_sha(),
        "cmd": cmd,
    }
    _atomic_write_json(adir / "request.json", request_doc)

    shutil.copy2(eval_log_path, adir / "eval_log.jsonl")

    result_doc = {
        "run_id": run_id,
        "mode": summary["mode"],
        "clip": summary["clip"],
        "param_names": summary.get("param_names", []),
        "param_bounds": summary.get("param_bounds", []),
        "bd_labels": summary.get("bd_labels", []),
        "bd_bounds": summary.get("bd_bounds", []),
        "metrics": summary["metrics"],
        "baseline": summary.get("baseline"),
        "representatives": summary.get("representatives", {}),
        "failure_counts": dict(fail_counter.most_common()),
    }
    _atomic_write_json(adir / "result.json", result_doc)

    # 確定マーカ meta.json を最後に 1 回だけ書き込む（確定後は不変）
    meta_doc = {
        "schema_version": "motion-ledger-v1",
        "run_id": run_id,
        "committed": True,
        "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "eval_count": len(eval_lines),
        "result_sha256": _sha256_file(adir / "result.json"),
        "eval_log_sha256": _sha256_file(adir / "eval_log.jsonl"),
    }
    _atomic_write_json(adir / "meta.json", meta_doc)
    return {"run_id": run_id, "dir": str(adir), "meta": meta_doc, "result": result_doc}


def load_run(run_dir: str | Path) -> dict[str, Any]:
    rdir = Path(run_dir)
    meta = json.loads((rdir / "meta.json").read_text(encoding="utf-8"))
    if not meta.get("committed"):
        raise ValueError(f"未確定の run です: {rdir}")
    req = json.loads((rdir / "request.json").read_text(encoding="utf-8"))
    res = json.loads((rdir / "result.json").read_text(encoding="utf-8"))
    evals = [json.loads(ln) for ln in (rdir / "eval_log.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    return {"dir": str(rdir), "meta": meta, "request": req, "result": res, "evals": evals}


def iter_committed_runs(
    ledger_root: str | Path,
    *,
    mode: str | None = None,
    clip: str | None = None,
) -> Iterator[dict[str, Any]]:
    runs_root = Path(ledger_root) / "runs"
    if not runs_root.exists():
        return
    for job_dir in sorted(p for p in runs_root.iterdir() if p.is_dir()):
        for adir in sorted(p for p in job_dir.iterdir() if p.is_dir() and (p / "meta.json").exists()):
            meta = json.loads((adir / "meta.json").read_text(encoding="utf-8"))
            if not meta.get("committed"):
                continue
            req = json.loads((adir / "request.json").read_text(encoding="utf-8"))
            if mode and req.get("mode") != mode:
                continue
            if clip and req.get("clip") != clip:
                continue
            yield load_run(adir)
