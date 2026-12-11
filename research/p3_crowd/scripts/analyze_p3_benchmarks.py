#!/usr/bin/env python3
"""Aggregate P3 C++ Release benchmark CSVs and generate visual PNG comparison sheets."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "benchmarks" / "raw"
SUM_DIR = ROOT / "benchmarks" / "summaries"
PREV_DIR = ROOT / "previews"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def build_visual_sheets() -> None:
    PREV_DIR.mkdir(parents=True, exist_ok=True)

    # Convert individual PPMs to PNG
    for ppm in sorted(PREV_DIR.glob("*.ppm")):
        img = Image.open(ppm)
        img.save(ppm.with_suffix(".png"))

    # 1. LOD0 / LOD1 / LOD2 at 32px / 64px / 96px / 128px comparison sheet
    lods = [0, 1, 2]
    scales = [32, 64, 96, 128]
    lod_imgs = {l: Image.open(PREV_DIR / f"p3_lod{l}_128.png").convert("RGB") for l in lods}

    cell = 136
    pad = 12
    header_h = 34
    left_w = 80
    W = left_w + len(scales) * (cell + pad) + pad
    H = header_h + len(lods) * (cell + pad) + pad
    sheet = Image.new("RGB", (W, H), (24, 28, 36))
    draw = ImageDraw.Draw(sheet)

    for ci, sc in enumerate(scales):
        x0 = left_w + pad + ci * (cell + pad)
        draw.text((x0 + 42, 10), f"{sc}px", fill=(230, 236, 245))

    for ri, l in enumerate(lods):
        y0 = header_h + pad + ri * (cell + pad)
        draw.text((12, y0 + 58), f"LOD {l}", fill=(230, 236, 245))
        src = lod_imgs[l]
        for ci, sc in enumerate(scales):
            x0 = left_w + pad + ci * (cell + pad)
            # Downsample to target screen height, then nearest-upscale to 128x128 so pixel legibility is clear
            down = src.resize((sc, sc), Image.Resampling.BILINEAR)
            up = down.resize((128, 128), Image.Resampling.NEAREST)
            sheet.paste(up, (x0 + 4, y0 + 4))
            draw.rectangle([x0 + 3, y0 + 3, x0 + 132, y0 + 132], outline=(70, 80, 96), width=1)

    sheet.save(PREV_DIR / "p3_lod_scales_32_64_96_128.png")

    # 2. Crowd 10 / 50 / 100 comparison sheet
    crowd_counts = [10, 50, 100]
    c_imgs = [Image.open(PREV_DIR / f"p3_crowd_{n}.png").convert("RGB") for n in crowd_counts]
    cw, ch = c_imgs[0].size
    tw = cw * 3 + pad * 4
    th = ch + header_h + pad * 2
    csheet = Image.new("RGB", (tw, th), (20, 24, 32))
    cdraw = ImageDraw.Draw(csheet)
    for i, (n, im) in enumerate(zip(crowd_counts, c_imgs)):
        x0 = pad + i * (cw + pad)
        cdraw.text((x0 + 10, 10), f"Software Rasterizer Quarter-View: {n} NPCs (CaseC, 640x360)", fill=(235, 240, 248))
        csheet.paste(im, (x0, header_h + pad))
    csheet.save(PREV_DIR / "p3_crowd_comparison.png")


def aggregate() -> dict:
    SUM_DIR.mkdir(parents=True, exist_ok=True)
    lod_rows = read_csv(RAW_DIR / "lod_study.csv")
    crowd_rows = read_csv(RAW_DIR / "crowd_scaling.csv")
    anim_rows = read_csv(RAW_DIR / "animation_opt.csv")
    sw_rows = read_csv(RAW_DIR / "software_rasterizer.csv")
    pal_rows = read_csv(RAW_DIR / "palette_strategies.csv")

    # Summarize LOD by (lod_level, strategy) averaged over 6 presets
    lod_agg: dict[str, dict] = {}
    for r in lod_rows:
        key = f"LOD{r['lod_level']}_{r['strategy']}"
        g = lod_agg.setdefault(key, {
            "lod_level": int(r["lod_level"]),
            "strategy": r["strategy"],
            "n": 0,
            "verts_sum": 0,
            "tris_sum": 0,
            "tri_ratio_sum": 0.0,
            "mesh_ms_sum": 0.0,
            "gpu_kb_sum": 0.0,
            "foot_y_minin": 999.0,
            "foot_y_minax": -999.0,
        })
        g["n"] += 1
        g["verts_sum"] += int(r["vertices"])
        g["tris_sum"] += int(r["triangles"])
        g["tri_ratio_sum"] += float(r["tri_ratio_vs_lod0"])
        g["mesh_ms_sum"] += float(r["mesh_ms"])
        g["gpu_kb_sum"] += float(r["gpu_kb"])
        my = float(r["foot_y_min"])
        g["foot_y_minin"] = min(g["foot_y_minin"], my)
        g["foot_y_minax"] = max(g["foot_y_minax"], my)

    lod_summary = []
    for k, g in lod_agg.items():
        n = g["n"]
        lod_summary.append({
            "lod_level": g["lod_level"],
            "strategy": g["strategy"],
            "avg_vertices": round(g["verts_sum"] / n, 1),
            "avg_triangles": round(g["tris_sum"] / n, 1),
            "avg_tri_ratio_vs_lod0": round(g["tri_ratio_sum"] / n, 4),
            "avg_mesh_ms": round(g["mesh_ms_sum"] / n, 3),
            "avg_gpu_kb": round(g["gpu_kb_sum"] / n, 2),
            "min_y_range_m": [round(g["foot_y_minin"], 4), round(g["foot_y_minax"], 4)],
        })

    # Key crowd snapshots for 10, 50, 100, 250, 500, 1000
    crowd_key = [
        r for r in crowd_rows
        if int(r["count"]) in (1, 10, 50, 100, 250, 500, 1000)
    ]

    summary = {
        "lod_summary_6_presets_avg": lod_summary,
        "crowd_scaling_rows": len(crowd_rows),
        "animation_opt": anim_rows,
        "software_rasterizer": sw_rows,
        "palette_strategies": pal_rows,
        "crowd_100_500_1000_highlights": [
            r for r in crowd_key if int(r["count"]) in (100, 500, 1000)
        ],
    }

    (SUM_DIR / "p3_benchmark_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Also emit concise markdown summary table
    lines = [
        "# P3 Release (-O3) Benchmark Summary",
        "",
        "## 1. LOD0 / LOD1 / LOD2 Study (6 Presets Average)",
        "| LOD | Strategy | Avg Verts | Avg Tris | Tri Ratio vs LOD0 | Avg Mesh ms | Avg GPU KB | Min Y (m) |",
        "|---:|---|---:|---:|---:|---:|---:|---|",
    ]
    for ls in lod_summary:
        lines.append(
            f"| LOD{ls['lod_level']} | `{ls['strategy']}` | {ls['avg_vertices']} | {ls['avg_triangles']} | "
            f"{ls['avg_tri_ratio_vs_lod0']:.3f} | {ls['avg_mesh_ms']:.3f} | {ls['avg_gpu_kb']:.2f} | "
            f"{ls['min_y_range_m'][0]:.4f}..{ls['min_y_range_m'][1]:.4f} |"
        )
    lines += [
        "",
        "## 2. Crowd Scaling Highlights (100 / 500 / 1000 NPCs)",
        "| N | Case | Layout | RenderPath | Unique Meshes | Cache Hit | Build ms | Mesh GPU KB | Pal GPU KB | Draw Calls | Drawn Tris | CPU Mean ms | CPU P95 ms | CPU P99 ms |",
        "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in summary["crowd_100_500_1000_highlights"]:
        lines.append(
            f"| {r['count']} | {r['case']} | {r['layout']} | {r['render_path']} | {r['unique_meshes']} | "
            f"{float(r['cache_hit_rate'])*100:.1f}% | {float(r['compose_mesh_ms']):.1f} | "
            f"{float(r['mesh_gpu_kb']):.1f} | {float(r['palette_gpu_kb']):.1f} | "
            f"{r['api_draw_calls']} | {r['drawn_tris']} | "
            f"{float(r['cpu_mean_ms']):.4f} | {float(r['cpu_p95_ms']):.4f} | {float(r['cpu_p99_ms']):.4f} |"
        )

    lines += [
        "",
        "## 3. Animation Optimization A/B Study (CaseC Dispersed)",
        "| N | AnimMode | Visible | AnimEval | Anim Mean ms | Total CPU Mean ms | CPU P95 ms | CPU P99 ms |",
        "|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for r in anim_rows:
        lines.append(
            f"| {r['count']} | {r['anim_mode']} | {r['visible_npcs']} | {r['anim_eval_npcs']} | "
            f"{float(r['anim_mean_ms']):.4f} | {float(r['total_cpu_mean_ms']):.4f} | "
            f"{float(r['total_cpu_p95_ms']):.4f} | {float(r['total_cpu_p99_ms']):.4f} |"
        )

    lines += [
        "",
        "## 4. CPU Software Rasterizer Verification (NOT Hardware GPU FPS)",
        "| N | Resolution | SW Raster ms | SW FPS Equiv | Note |",
        "|---:|---|---:|---:|---|",
    ]
    for r in sw_rows:
        lines.append(
            f"| {r['count']} | {r['resolution']} | {r['sw_raster_ms']} | {r['sw_fps_equiv']} | {r['note']} |"
        )

    (SUM_DIR / "p3_benchmark_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    build_visual_sheets()
    s = aggregate()
    print((SUM_DIR / "p3_benchmark_summary.md").read_text(encoding="utf-8"))
