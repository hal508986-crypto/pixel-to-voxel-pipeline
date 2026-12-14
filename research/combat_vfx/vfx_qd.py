"""R11 GridArchive を再利用した 2D MAP-Elites VFX 形状探索（`--batch` 実測駆動）。"""
from __future__ import annotations

import copy
import html
import json
import math
import random
from pathlib import Path
from typing import Any, Callable

from research.r11_qd.qd.archive import GridArchive

from .budget_scan import DEFAULT_SANDBOX_EXE, run_batch_jobs
from .spec import load_vfx_spec
from .vfx_gate import check_v5_runtime
from .vfx_ledger import distill_vfx_priors, record_vfx_run

BD_BOUNDS = ((0.0, 0.35), (0.002, 0.08))
BD_DIMS = (7, 8)
MIN_VISIBLE_PX = 120

PARAM_BOUNDS = {
    "thickness_vox": (2, 6),
    "trail_window_s": (0.04, 0.14),
    "tail_lod_step_vox": (1, 3),
    "spark_scale_vox": (1, 3),
    "ring_radius_vox": (8, 22),
}


def _sample_initial_params(n: int, rng: random.Random) -> list[dict[str, Any]]:
    """5 次元量子化探索空間から層化＋ランダム候補を生成する。"""
    out: list[dict[str, Any]] = []
    # 決定論的な極値・中間シードを先頭に配置して多様性を確保
    anchors = [
        {"thickness_vox": 2, "trail_window_s": 0.05, "tail_lod_step_vox": 3, "spark_scale_vox": 1, "ring_radius_vox": 8},
        {"thickness_vox": 3, "trail_window_s": 0.085, "tail_lod_step_vox": 2, "spark_scale_vox": 1, "ring_radius_vox": 12},
        {"thickness_vox": 4, "trail_window_s": 0.105, "tail_lod_step_vox": 2, "spark_scale_vox": 2, "ring_radius_vox": 16},
        {"thickness_vox": 5, "trail_window_s": 0.125, "tail_lod_step_vox": 2, "spark_scale_vox": 2, "ring_radius_vox": 20},
        {"thickness_vox": 6, "trail_window_s": 0.140, "tail_lod_step_vox": 2, "spark_scale_vox": 3, "ring_radius_vox": 22},
        {"thickness_vox": 5, "trail_window_s": 0.115, "tail_lod_step_vox": 1, "spark_scale_vox": 2, "ring_radius_vox": 16},
    ]
    for a in anchors:
        if len(out) < n:
            out.append(a)
    while len(out) < n:
        out.append({
            "thickness_vox": rng.randint(*PARAM_BOUNDS["thickness_vox"]),
            "trail_window_s": round(rng.uniform(*PARAM_BOUNDS["trail_window_s"]), 3),
            "tail_lod_step_vox": rng.randint(*PARAM_BOUNDS["tail_lod_step_vox"]),
            "spark_scale_vox": rng.randint(*PARAM_BOUNDS["spark_scale_vox"]),
            "ring_radius_vox": rng.randint(*PARAM_BOUNDS["ring_radius_vox"]),
        })
    return out


def _mutate_params(parent: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """エリート候補を 5 次元量子化空間内で近傍摂動する。"""
    child = dict(parent)
    if rng.random() < 0.7:
        child["thickness_vox"] = max(2, min(6, int(child["thickness_vox"]) + rng.choice([-1, 0, 1])))
    if rng.random() < 0.8:
        tw = float(child["trail_window_s"]) + rng.uniform(-0.025, 0.025)
        child["trail_window_s"] = round(max(0.04, min(0.14, tw)), 3)
    if rng.random() < 0.5:
        child["tail_lod_step_vox"] = rng.choice([1, 2, 2, 3])
    if rng.random() < 0.6:
        child["spark_scale_vox"] = max(1, min(3, int(child["spark_scale_vox"]) + rng.choice([-1, 0, 1])))
    if rng.random() < 0.75:
        child["ring_radius_vox"] = max(8, min(22, int(child["ring_radius_vox"]) + rng.choice([-3, -2, -1, 1, 2, 3])))
    return child


def _compute_fitness(metrics: dict[str, Any]) -> float:
    occ = float(metrics.get("char_occlusion_ratio", 1.0))
    cov = float(metrics.get("vfx_screen_coverage", 0.0))
    cubes = float(metrics.get("vfx_cube_count", 3000))
    f_occ = max(0.0, 1.0 - occ / 0.35)
    f_cov = min(1.0, cov / 0.035)
    f_cube = max(0.0, 1.0 - cubes / 3000.0)
    return round(0.45 * f_occ + 0.35 * f_cov + 0.20 * f_cube, 6)


def _apply_params_to_spec(base_spec: dict[str, Any], clip_name: str, params: dict[str, Any], suffix: str) -> dict[str, Any]:
    sp = copy.deepcopy(base_spec)
    sp["asset_id"] = f"{base_spec.get('asset_id', 'vfx')}_{suffix}"
    for ev in sp.get("events", []):
        if ev.get("clip") != clip_name:
            continue
        kind = ev.get("kind")
        if kind in ("SweepRibbon", "ThrustLine", "LimbSmear", "ArrowTrail"):
            ev["thickness_vox"] = int(params["thickness_vox"])
            ev["trail_window_s"] = float(params["trail_window_s"])
            ev["tail_lod_step_vox"] = int(params["tail_lod_step_vox"])
        if kind == "LimbSmear":
            ev["ring_radius_vox"] = int(params["ring_radius_vox"])
    return sp


def _select_representatives(archive: GridArchive) -> dict[str, dict[str, Any]]:
    """アーカイブ内エリートから cleanest / balanced / dynamic の 3 代表案を選定する。"""
    elites = list(archive.elites().values())
    if not elites:
        return {}

    cleanest = min(elites, key=lambda e: (e.bd[0], -e.fitness))
    dynamic = max(elites, key=lambda e: (e.bd[1], e.fitness))

    used = {cleanest.cell, dynamic.cell}
    pool = [e for e in elites if e.cell not in used] or elites

    occs = sorted(e.bd[0] for e in elites)
    covs = sorted(e.bd[1] for e in elites)
    med_occ = occs[len(occs) // 2]
    med_cov = covs[len(covs) // 2]

    def _bal_key(e: Any) -> tuple[float, float]:
        d = math.hypot((e.bd[0] - med_occ) / 0.35, (e.bd[1] - med_cov) / 0.078)
        return (d, -e.fitness)

    balanced = min(pool, key=_bal_key)

    reps: dict[str, dict[str, Any]] = {}
    for label, elite in (("cleanest", cleanest), ("balanced", balanced), ("dynamic", dynamic)):
        reps[label] = {
            "label": label,
            "cell": list(elite.cell),
            "fitness": round(elite.fitness, 6),
            "bd": {"char_occlusion_ratio": round(elite.bd[0], 6), "vfx_screen_coverage": round(elite.bd[1], 6)},
            "params": elite.payload["params"],
            "metrics": elite.payload["metrics"],
        }
    return reps


def _write_catalog_html(
    out_html: Path,
    summary: dict[str, Any],
    archive: GridArchive,
    rep_png_rel: dict[str, str],
) -> None:
    elites = archive.elites()
    rows, cols = BD_DIMS
    cell_divs: list[str] = []
    for r in range(rows - 1, -1, -1):
        for c in range(cols):
            e = elites.get((r, c))
            if e is None:
                cell_divs.append('<td class="empty">·</td>')
            else:
                fit = e.fitness
                alpha = min(0.95, 0.25 + 0.70 * fit)
                cell_divs.append(
                    f'<td class="filled" style="background:rgba(66,190,245,{alpha:.2f})" '
                    f'title="cell=({r},{c}) occ={e.bd[0]:.3f} cov={e.bd[1]:.4f} fit={fit:.3f}">'
                    f'{fit:.2f}</td>'
                )
    grid_rows_html = []
    for idx_r in range(rows):
        slice_cells = "".join(cell_divs[idx_r * cols:(idx_r + 1) * cols])
        occ_r = rows - 1 - idx_r
        lo_o = BD_BOUNDS[0][0] + occ_r * (BD_BOUNDS[0][1] - BD_BOUNDS[0][0]) / rows
        hi_o = BD_BOUNDS[0][0] + (occ_r + 1) * (BD_BOUNDS[0][1] - BD_BOUNDS[0][0]) / rows
        grid_rows_html.append(f"<tr><th>occ [{lo_o:.2f},{hi_o:.2f})</th>{slice_cells}</tr>")

    rep_cards: list[str] = []
    for label in ("cleanest", "balanced", "dynamic"):
        rep = summary.get("representatives", {}).get(label)
        if not rep:
            continue
        img_tag = f'<img src="{html.escape(rep_png_rel[label])}" alt="{label}">' if label in rep_png_rel else ""
        p = rep["params"]
        m = rep["metrics"]
        rep_cards.append(
            f'<div class="card"><h3>{html.escape(label)}</h3>{img_tag}'
            f'<p>occ={rep["bd"]["char_occlusion_ratio"]:.4f} | cov={rep["bd"]["vfx_screen_coverage"]:.4f} | '
            f'cubes={m.get("vfx_cube_count")} | dc={m.get("vfx_draw_calls")} | fit={rep["fitness"]:.3f}</p>'
            f'<code>thick={p["thickness_vox"]}, win={p["trail_window_s"]}, lod={p["tail_lod_step_vox"]}, '
            f'spark={p["spark_scale_vox"]}, ring={p["ring_radius_vox"]}</code></div>'
        )

    doc = f"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<title>R11 QD VFX Catalog — {html.escape(summary['asset_id'])}</title>
<style>
body {{ font-family: system-ui, sans-serif; background:#141923; color:#e6ecf5; margin:24px; }}
table {{ border-collapse: collapse; margin:16px 0; }}
th, td {{ border:1px solid #2b3548; width:64px; height:42px; text-align:center; font-size:12px; }}
th {{ width:auto; padding:4px 8px; color:#9bb0cc; }}
td.empty {{ color:#4b5870; }}
.cards {{ display:flex; gap:16px; flex-wrap:wrap; }}
.card {{ background:#1d2433; border:1px solid #2f3b52; border-radius:8px; padding:12px; width:360px; }}
.card img {{ width:100%; border-radius:4px; image-rendering:pixelated; }}
code {{ font-size:12px; color:#98e0ff; }}
</style>
</head>
<body>
<h1>R11 QD VFX 形状探索カタログ ({html.escape(summary['asset_id'])} / {html.escape(summary['clip'])} @ f{summary['frame_24']})</h1>
<p>total_evals={summary['total_evals']} | valid_evals={summary['valid_evals']} ({summary['valid_rate']:.1%}) |
elites={summary['archive_metrics']['elites']:.0f}/{summary['archive_metrics']['total_cells']:.0f}
(coverage={summary['archive_metrics']['coverage']:.1%})</p>
<h2>2D Archive (BD1: char_occlusion_ratio × BD2: vfx_screen_coverage [0.002..0.08])</h2>
<table>{''.join(grid_rows_html)}</table>
<h2>代表 3 案 (cleanest / balanced / dynamic)</h2>
<div class="cards">{''.join(rep_cards)}</div>
</body>
</html>
"""
    out_html.write_text(doc, encoding="utf-8")


def run_vfx_qd(
    glb_path: str | Path,
    sweep_path: str | Path,
    spec_path: str | Path,
    out_dir: str | Path,
    *,
    clip_name: str | None = None,
    frame_24: float | None = None,
    n_init: int = 24,
    n_iters: int = 2,
    batch_size: int = 24,
    seed: int = 42,
    sandbox_exe: str | Path = DEFAULT_SANDBOX_EXE,
    ledger_dir: str | Path | None = None,
    render_reps: bool = True,
    evaluator: Callable[[list[dict[str, Any]]], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """`GridArchive` と `--batch` 実測を使った 2D MAP-Elites VFX 形状探索を実行する。"""
    glb_p = Path(glb_path)
    sw_p = Path(sweep_path)
    sp_p = Path(spec_path)
    odir = Path(out_dir)
    odir.mkdir(parents=True, exist_ok=True)

    sweep = json.loads(sw_p.read_text(encoding="utf-8"))
    base_spec = load_vfx_spec(sp_p)
    target_clip = clip_name or str(sweep["clip"])
    target_frame = float(frame_24) if frame_24 is not None else float(sweep.get("peak_frame_24", 10.0))
    budget = base_spec.get("budget", {})

    rng = random.Random(seed)
    archive = GridArchive(dims=BD_DIMS, bounds=BD_BOUNDS)
    eval_logs: list[dict[str, Any]] = []
    ledger_records: list[dict[str, Any]] = []
    seen_keys: set[tuple[Any, ...]] = set()

    def _param_key(p: dict[str, Any]) -> tuple[Any, ...]:
        return (
            int(p["thickness_vox"]),
            round(float(p["trail_window_s"]), 3),
            int(p["tail_lod_step_vox"]),
            int(p["spark_scale_vox"]),
            int(p["ring_radius_vox"]),
        )

    def _eval_batch(param_list: list[dict[str, Any]], phase: str) -> None:
        jobs = []
        for idx, params in enumerate(param_list):
            jobs.append({
                "glb": str(glb_p.resolve()),
                "sweep": str(sw_p.resolve()),
                "spec": str(sp_p.resolve()),
                "clip_name": target_clip,
                "frame": target_frame,
                "seed": seed,
                "out_png": "",
                "tag": f"qd_{phase}_{len(eval_logs) + idx:04d}",
                "overrides": params,
            })
        if evaluator is not None:
            metrics_list = evaluator(jobs)
        else:
            metrics_list = run_batch_jobs(sandbox_exe, jobs, work_dir=odir / "_batch_tmp")

        for params, m in zip(param_list, metrics_list):
            v5 = check_v5_runtime(m, budget=budget)
            vis_px = int(m.get("vfx_visible_px", 0))
            failures = list(v5["failures"])
            if vis_px < MIN_VISIBLE_PX:
                failures.append(f"V5_LOW_VISIBILITY:{vis_px}<{MIN_VISIBLE_PX}")
            valid = len(failures) == 0

            occ = float(m.get("char_occlusion_ratio", 1.0))
            cov = float(m.get("vfx_screen_coverage", 0.0))
            fitness = _compute_fitness(m) if valid else 0.0

            if valid:
                status = archive.add(
                    {"params": params, "metrics": m},
                    fitness=fitness,
                    bd=[occ, cov],
                )
            else:
                status = "invalid"

            rec = {
                "eval_id": len(eval_logs),
                "phase": phase,
                "params": params,
                "valid": valid,
                "archive_status": status,
                "fitness": fitness,
                "failures": failures,
                "bd": {"char_occlusion_ratio": round(occ, 6), "vfx_screen_coverage": round(cov, 6)},
                "metrics": {
                    "vfx_draw_calls": int(m.get("vfx_draw_calls", 0)),
                    "vfx_cube_count": int(m.get("vfx_cube_count", 0)),
                    "char_occlusion_ratio": round(occ, 6),
                    "vfx_screen_coverage": round(cov, 6),
                    "vfx_visible_px": vis_px,
                    "spurious_vfx_ink_px": int(m.get("spurious_vfx_ink_px", 0)),
                    "frame_ms": round(float(m.get("frame_ms", 0.0)), 4),
                },
            }
            eval_logs.append(rec)
            ledger_records.append({
                "tag": f"qd_{rec['eval_id']:04d}",
                "clip": target_clip,
                "frame_24": target_frame,
                "passed": valid,
                "failures": failures,
                "params": params,
                "metrics": rec["metrics"],
            })

    # Phase A: initial stratified batch
    init_cands = _sample_initial_params(n_init, rng)
    for c in init_cands:
        seen_keys.add(_param_key(c))
    _eval_batch(init_cands, "init")

    # Phase B: MAP-Elites mutation batches
    for it in range(n_iters):
        elites = list(archive.elites().values())
        mutated: list[dict[str, Any]] = []
        tries = 0
        while len(mutated) < batch_size and tries < batch_size * 8:
            tries += 1
            if elites:
                parent = rng.choice(elites).payload["params"]
                cand = _mutate_params(parent, rng)
            else:
                cand = _sample_initial_params(1, rng)[0]
            k = _param_key(cand)
            if k not in seen_keys or tries > batch_size * 4:
                seen_keys.add(k)
                mutated.append(cand)
        if mutated:
            _eval_batch(mutated, f"iter_{it + 1}")

    reps = _select_representatives(archive)
    rep_specs_dir = odir / "specs"
    rep_renders_dir = odir / "renders"
    rep_specs_dir.mkdir(parents=True, exist_ok=True)

    rep_png_rel: dict[str, str] = {}
    rep_jobs: list[dict[str, Any]] = []
    for label, rep in reps.items():
        sp_rep = _apply_params_to_spec(base_spec, target_clip, rep["params"], label)
        sp_file = rep_specs_dir / f"rep_{label}.vfx.json"
        sp_file.write_text(json.dumps(sp_rep, indent=2, ensure_ascii=False), encoding="utf-8")
        rep["spec_file"] = sp_file.name
        if render_reps and evaluator is None:
            rep_renders_dir.mkdir(parents=True, exist_ok=True)
            png_path = rep_renders_dir / f"rep_{label}.png"
            rep_png_rel[label] = f"renders/rep_{label}.png"
            rep["render_file"] = f"rep_{label}.png"
            rep_jobs.append({
                "glb": str(glb_p.resolve()),
                "sweep": str(sw_p.resolve()),
                "spec": str(sp_file.resolve()),
                "clip_name": target_clip,
                "frame": target_frame,
                "seed": seed,
                "out_png": str(png_path.resolve()),
                "tag": f"rep_{label}",
                "overrides": rep["params"],
            })

    if rep_jobs:
        run_batch_jobs(sandbox_exe, rep_jobs, work_dir=odir / "_batch_tmp")

    eval_log_path = odir / "eval_log.jsonl"
    eval_log_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in eval_logs) + ("\n" if eval_logs else ""),
        encoding="utf-8",
    )

    valid_evals = sum(1 for r in eval_logs if r["valid"])
    valid_rate = valid_evals / max(1, len(eval_logs))
    arch_m = archive.metrics()

    summary: dict[str, Any] = {
        "schema_version": "combat_vfx_qd_v1",
        "asset_id": str(base_spec.get("asset_id") or glb_p.stem),
        "clip": target_clip,
        "frame_24": round(target_frame, 4),
        "total_evals": len(eval_logs),
        "valid_evals": valid_evals,
        "valid_rate": round(valid_rate, 4),
        "archive_dims": list(BD_DIMS),
        "bd_bounds": [list(BD_BOUNDS[0]), list(BD_BOUNDS[1])],
        "archive_metrics": {k: round(float(v), 6) for k, v in arch_m.items()},
        "archive_counters": dict(archive.counters),
        "representatives": reps,
    }

    # Ledger recording & priors distillation
    l_root = Path(ledger_dir) if ledger_dir is not None else (odir / "ledger")
    led_res = record_vfx_run(
        l_root,
        f"qd_{summary['asset_id']}",
        sp_p,
        ledger_records,
        glb_path=glb_p,
        cmd=f"vfx-qd:{target_clip}@f{target_frame:.2f}",
    )
    priors = distill_vfx_priors(l_root, out_path=l_root / "vfx_priors.json")
    summary["ledger_run_id"] = led_res["run_id"]
    summary["priors_total_evals"] = priors["total_evals"]
    summary["priors_gotcha_count"] = len(priors["gotcha_candidates"])

    (odir / "vfx_qd_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    _write_catalog_html(odir / "vfx_qd_catalog.html", summary, archive, rep_png_rel)
    return summary
