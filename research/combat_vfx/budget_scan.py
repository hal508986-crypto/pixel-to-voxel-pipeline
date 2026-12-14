"""全アクティブフレーム自動ピーク予算走査（`vfx_poc0.exe --batch` 利用）。"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from .spec import load_vfx_spec
from .vfx_gate import check_v5_runtime

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SANDBOX_EXE = REPO_ROOT / "outputs" / "combat_vfx_poc2" / "build" / "vfx_poc0.exe"


def run_batch_jobs(
    sandbox_exe: str | Path,
    jobs: list[dict[str, Any]],
    *,
    work_dir: str | Path | None = None,
    timeout_s: float = 120.0,
) -> list[dict[str, Any]]:
    """`vfx_poc0.exe --batch <jobs.jsonl>` を 1 プロセスで高速実行し、各行の metrics dict を返す。"""
    if not jobs:
        return []
    exe = Path(sandbox_exe).resolve()
    if not exe.exists():
        raise FileNotFoundError(f"サンドボックス実行ファイルが見つかりません: {exe}")

    def _exec_in(wdir: Path) -> list[dict[str, Any]]:
        wdir.mkdir(parents=True, exist_ok=True)
        jobs_file = (wdir / "batch_jobs.jsonl").resolve()
        out_file = (wdir / "batch_results.jsonl").resolve()
        jobs_file.write_text(
            "\n".join(json.dumps(j, ensure_ascii=False) for j in jobs) + "\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [str(exe), "--batch", str(jobs_file), "--batch-out", str(out_file)],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"vfx_poc0 --batch failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
            )
        lines = [ln for ln in out_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
        return [json.loads(ln) for ln in lines]

    if work_dir is not None:
        return _exec_in(Path(work_dir))
    with tempfile.TemporaryDirectory(prefix="combat_vfx_batch_") as tmp:
        return _exec_in(Path(tmp))


def scan_clip_budget(
    glb_path: str | Path,
    sweep_path: str | Path,
    spec_path: str | Path,
    *,
    clip_name: str | None = None,
    step_frames: float = 1.0,
    sandbox_exe: str | Path = DEFAULT_SANDBOX_EXE,
    out_path: str | Path | None = None,
    work_dir: str | Path | None = None,
    runner: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """開始〜終了フレームを `step_frames` 刻みで全走査し、ピーク予算指標と V5 合否を集計する。"""
    if step_frames <= 0.0:
        raise ValueError(f"step_frames must be positive: {step_frames}")

    sw_p = Path(sweep_path)
    sp_p = Path(spec_path)
    glb_p = Path(glb_path)
    sweep = json.loads(sw_p.read_text(encoding="utf-8"))
    spec = load_vfx_spec(sp_p)
    target_clip = clip_name or str(sweep["clip"])
    dur_s = float(sweep["duration"])
    max_f24 = dur_s * 24.0

    frames: list[float] = []
    f = 0.0
    while f <= max_f24 + 1e-4:
        frames.append(round(min(f, max_f24), 4))
        f += step_frames

    jobs = [
        {
            "glb": str(glb_p.resolve()),
            "sweep": str(sw_p.resolve()),
            "spec": str(sp_p.resolve()),
            "clip_name": target_clip,
            "frame": fr,
            "out_png": "",
            "tag": f"{target_clip}_f{fr:.2f}",
        }
        for fr in frames
    ]

    if runner is not None:
        raw_results = runner(jobs)
    else:
        raw_results = run_batch_jobs(sandbox_exe, jobs, work_dir=work_dir)

    budget = spec.get("budget", {})
    violations: list[dict[str, Any]] = []
    per_frame: list[dict[str, Any]] = []

    peak_cubes = 0
    peak_cubes_frame = 0.0
    peak_dc = 0
    peak_occ = 0.0
    peak_ink = 0
    peak_cov = 0.0
    frame_ms_list: list[float] = []

    for m in raw_results:
        fr = float(m.get("frame_24", 0.0))
        cubes = int(m.get("vfx_cube_count", 0))
        dc = int(m.get("vfx_draw_calls", 0))
        occ = float(m.get("char_occlusion_ratio", 0.0))
        ink = int(m.get("spurious_vfx_ink_px", 0))
        cov = float(m.get("vfx_screen_coverage", 0.0))
        fms = float(m.get("frame_ms", 0.0))
        frame_ms_list.append(fms)

        if cubes > peak_cubes:
            peak_cubes = cubes
            peak_cubes_frame = fr
        if dc > peak_dc:
            peak_dc = dc
        if occ > peak_occ:
            peak_occ = occ
        if ink > peak_ink:
            peak_ink = ink
        if cov > peak_cov:
            peak_cov = cov

        v5 = check_v5_runtime(m, budget=budget)
        if not v5["passed"]:
            violations.append({
                "frame_24": fr,
                "failures": v5["failures"],
                "cubes": cubes,
                "draw_calls": dc,
                "char_occlusion_ratio": round(occ, 6),
                "spurious_vfx_ink_px": ink,
            })

        per_frame.append({
            "frame_24": round(fr, 4),
            "vfx_draw_calls": dc,
            "vfx_cube_count": cubes,
            "char_occlusion_ratio": round(occ, 6),
            "vfx_screen_coverage": round(cov, 6),
            "vfx_visible_px": int(m.get("vfx_visible_px", 0)),
            "spurious_vfx_ink_px": ink,
            "frame_ms": round(fms, 4),
            "v5_passed": v5["passed"],
            "active_events": m.get("active_events", []),
        })

    if frame_ms_list:
        sorted_ms = sorted(frame_ms_list)
        idx95 = min(len(sorted_ms) - 1, int(0.95 * (len(sorted_ms) - 1)))
        p95_ms = sorted_ms[idx95]
    else:
        p95_ms = 0.0

    summary: dict[str, Any] = {
        "schema_version": "combat_vfx_budget_scan_v1",
        "asset_id": str(spec.get("asset_id") or glb_p.stem),
        "clip": target_clip,
        "step_frames": float(step_frames),
        "frames_scanned": len(per_frame),
        "peak_cubes": peak_cubes,
        "peak_cubes_frame": round(peak_cubes_frame, 4),
        "peak_draw_calls": peak_dc,
        "peak_char_occlusion_ratio": round(peak_occ, 6),
        "peak_spurious_vfx_ink_px": peak_ink,
        "peak_vfx_screen_coverage": round(peak_cov, 6),
        "p95_frame_ms": round(p95_ms, 4),
        "all_frames_pass_v5": len(violations) == 0,
        "violations": violations,
        "per_frame": per_frame,
    }

    if out_path is not None:
        op = Path(out_path)
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    return summary
