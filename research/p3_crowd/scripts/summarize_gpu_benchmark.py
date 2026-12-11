#!/usr/bin/env python3
"""実機GPUベンチマークCSVを集計し、比較表とPNGグラフを作る。"""
from __future__ import annotations

import argparse
import csv
import statistics
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

COUNTS = (1, 10, 50, 100, 250, 500, 1000)
CHART_MODES = (
    ("R3_instanced_baseline", "R3 baseline", (65, 138, 230)),
    ("R3_lod_only", "R3 + LOD", (39, 174, 96)),
    ("R3_frustum_cull_only", "R3 + frustum cull", (232, 126, 45)),
    ("R4_combined_lod_cull_pose", "R4 combined", (177, 85, 199)),
)


def aggregate(rows: list[dict[str, str]]) -> list[dict[str, object]]:
    groups: dict[tuple[int, str], list[dict[str, str]]] = {}
    for row in rows:
        groups.setdefault((int(row["npc_count"]), row["mode"]), []).append(row)
    summary = []
    for count in COUNTS:
        for (_, mode), values in sorted(groups.items(), key=lambda item: (item[0][0], item[0][1])):
            if _ != count:
                continue
            summary.append({
                "npc_count": count,
                "mode": mode,
                "repeats": len(values),
                "visible_npcs": round(statistics.mean(float(v["visible_npcs"]) for v in values)),
                "avg_fps": statistics.mean(float(v["avg_fps"]) for v in values),
                "avg_frame_ms": statistics.mean(float(v["avg_frame_ms"]) for v in values),
                "p95_frame_ms": statistics.mean(float(v["p95_frame_ms"]) for v in values),
                "p99_frame_ms": statistics.mean(float(v["p99_frame_ms"]) for v in values),
                "cpu_animation_ms": statistics.mean(float(v["cpu_animation_ms"]) for v in values),
                "cpu_submit_ms": statistics.mean(float(v["cpu_submit_ms"]) for v in values),
                "gpu_elapsed_ms": statistics.mean(float(v["gpu_elapsed_ms"]) for v in values),
                "draw_calls": round(statistics.mean(float(v["draw_calls"]) for v in values)),
                "instances": round(statistics.mean(float(v["instances"]) for v in values)),
                "triangles": round(statistics.mean(float(v["triangles"]) for v in values)),
                "lod0": round(statistics.mean(float(v["lod0"]) for v in values)),
                "lod1": round(statistics.mean(float(v["lod1"]) for v in values)),
                "lod2": round(statistics.mean(float(v["lod2"]) for v in values)),
                "gpu_buffer_alloc_mib": statistics.mean(float(v["gpu_buffer_alloc_mib"]) for v in values),
                "gpu_texture_alloc_mib": statistics.mean(float(v["gpu_texture_alloc_mib"]) for v in values),
                "process_working_set_mib": statistics.mean(float(v["process_working_set_mib"]) for v in values),
            })
    return summary


def load_font(size: int):
    for path in ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arial.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def draw_chart(summary: list[dict[str, object]], output: Path) -> None:
    width, height = 1500, 860
    image = Image.new("RGB", (width, height), (18, 23, 32))
    draw = ImageDraw.Draw(image)
    title_font, label_font, small_font = load_font(30), load_font(19), load_font(15)
    draw.text((48, 28), "P3.2 GPU crowd benchmark — RTX 3070", fill=(239, 243, 248), font=title_font)
    draw.text((50, 75), "Release | 1920×1080 | VSync off | Case C / seed 202600 | mean of 2 runs", fill=(166, 181, 197), font=small_font)

    panels = [
        ("GPU character-pass time (ms)", "gpu_elapsed_ms", 48, 130, 690, 610, "lower is better"),
        ("Whole-frame throughput (FPS)", "avg_fps", 765, 130, 690, 610, "60 FPS reference"),
    ]
    count_labels = [str(v) for v in COUNTS]
    for title, field, x0, y0, panel_w, panel_h, note in panels:
        draw.text((x0, y0 - 33), title, fill=(224, 232, 241), font=label_font)
        draw.text((x0 + panel_w - 180, y0 - 30), note, fill=(144, 158, 175), font=small_font)
        left, right, top, bottom = x0 + 58, x0 + panel_w - 16, y0 + 10, y0 + panel_h - 45
        values = [float(row[field]) for row in summary if row["mode"] in {m[0] for m in CHART_MODES}]
        max_y = max(values) * 1.12 if values else 1.0
        min_y = 0.0
        if field == "gpu_elapsed_ms":
            max_y = max(4.0, max_y)
        else:
            max_y = max(300.0, max_y)
        draw.line((left, top, left, bottom, right, bottom), fill=(91, 107, 125), width=2)
        for tick in range(5):
            y_val = max_y * tick / 4
            y = bottom - (y_val / max_y) * (bottom - top)
            draw.line((left, y, right, y), fill=(43, 53, 68), width=1)
            draw.text((x0 + 4, y - 9), f"{y_val:.1f}", fill=(144, 158, 175), font=small_font)
        xs = [left + i * (right - left) / (len(COUNTS) - 1) for i in range(len(COUNTS))]
        for x, count in zip(xs, count_labels):
            draw.text((x - 15, bottom + 10), count, fill=(174, 187, 202), font=small_font)
        draw.text((x0 + 250, bottom + 34), "NPCs requested", fill=(144, 158, 175), font=small_font)
        if field == "avg_fps":
            y60 = bottom - (60.0 / max_y) * (bottom - top)
            draw.line((left, y60, right, y60), fill=(255, 203, 67), width=2)
            draw.text((right - 90, y60 - 20), "60 FPS", fill=(255, 203, 67), font=small_font)
        for mode, label, color in CHART_MODES:
            selected = {int(row["npc_count"]): float(row[field]) for row in summary if row["mode"] == mode}
            points = []
            for x, count in zip(xs, COUNTS):
                value = selected.get(count, 0.0)
                y = bottom - (value / max_y) * (bottom - top)
                points.append((x, y))
            draw.line(points, fill=color, width=4)
            for x, y in points:
                draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=color)
        legend_y = bottom + 64
        for index, (mode, label, color) in enumerate(CHART_MODES):
            column = index % 2
            row = index // 2
            legend_x = x0 + 72 + column * 300
            yy = legend_y + row * 24
            draw.line((legend_x, yy + 8, legend_x + 30, yy + 8), fill=color, width=4)
            draw.text((legend_x + 40, yy), label, fill=(206, 216, 227), font=small_font)
    image.save(output)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    with args.input.open("r", encoding="utf-8-sig", newline="") as source:
        rows = list(csv.DictReader(source))
    summary = aggregate(rows)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    summary_path = args.out_dir / "p3_2_gpu_summary.csv"
    with summary_path.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)
    image_path = args.out_dir / "p3_2_gpu_benchmark_chart.png"
    draw_chart(summary, image_path)

    lines = [
        "# P3.2 実機GPU比較（Case C / seed 202600）", "",
        "120 sample frames × 2 repeats per mode, 30 warm-up frames, 1920×1080, VSync disabled. FPS is whole-frame FPS; GPU time is OpenGL timer-query time for the character pass. Each row averages the two repeat summaries.", "",
        "| 人数 | 方式 | 表示 | FPS | frame ms avg / P95 / P99 | GPU ms | CPU animation ms | draws | triangles | LOD 0/1/2 |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in summary:
        lines.append(
            f"| {row['npc_count']} | `{row['mode']}` | {row['visible_npcs']} | {row['avg_fps']:.1f} | "
            f"{row['avg_frame_ms']:.3f} / {row['p95_frame_ms']:.3f} / {row['p99_frame_ms']:.3f} | "
            f"{row['gpu_elapsed_ms']:.3f} | {row['cpu_animation_ms']:.3f} | {row['draw_calls']} | "
            f"{row['triangles']} | {row['lod0']}/{row['lod1']}/{row['lod2']} |"
        )
    lines += ["", "PNG chart: `p3_2_gpu_benchmark_chart.png`", ""]
    (args.out_dir / "p3_2_gpu_summary.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"rows={len(rows)} summaries={len(summary)} output={args.out_dir}")


if __name__ == "__main__":
    main()
