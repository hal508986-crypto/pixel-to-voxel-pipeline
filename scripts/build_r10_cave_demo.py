r"""R10-S03: 計画 → 実体化 → nav 照合 → ミニマップ → 実機ビューワー撮影のデモ。

  .\.venv\Scripts\python.exe scripts\build_r10_cave_demo.py --size 24 --seed 7
出力は outputs/r10_demo/ (gitignore 対象)。実機撮影は viewer/build/quarter_viewer.exe を探して使う。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from scripts.r10_spatial import plan as P  # noqa: E402
from scripts.r10_spatial import realize as RZ  # noqa: E402
from scripts.r10_spatial.minimap import render_minimap  # noqa: E402
from scripts.r10_spatial.units import AGENT_PRESETS  # noqa: E402


def find_viewer() -> Path | None:
    for base in (ROOT, ROOT.parent / "pixel-to-voxel-pipeline", *ROOT.parents):
        p = base / "viewer" / "build" / "quarter_viewer.exe"
        if p.exists():
            return p
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--size", type=int, default=24)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="outputs/r10_demo")
    ap.add_argument("--no-render", action="store_true")
    a = ap.parse_args()
    out = (ROOT / a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    plan = P.generate_graph_guided(a.size, a.size, seed=a.seed, corridor_width=3)
    real = RZ.realize(plan, seed=a.seed)
    report = {"seed": a.seed, "size": a.size, "instances": len(real.instances),
              "stairs": len(real.stairs)}
    for name in ("humanoid_base3h", "boss_large"):
        report[name] = RZ.compare_plan_nav(plan, real, AGENT_PRESETS[name])
    render_minimap(plan, scale=10).save(out / "minimap.png")

    glb_dir = out / "glb"
    from build_drpg_cave_60x60 import build_cave_assets  # 既存の洞窟 24-vox タイル
    summ = build_cave_assets(out, skip_existing=True)
    bad = {k: v for k, v in summ.items() if isinstance(v, dict) and v.get("khronos_errors", 0)}
    report["khronos_bad_tiles"] = sorted(bad)
    scene = out / "scene.txt"
    scene.write_text("\n".join(RZ.scene_lines(real, glb_dir.as_posix())) + "\n", encoding="utf-8")

    viewer = None if a.no_render else find_viewer()
    report["viewer"] = str(viewer) if viewer else None
    if viewer:
        png = out / "render.png"
        r = subprocess.run([str(viewer), "--scene", str(scene), "--out", str(png)], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=180)
        report["render_rc"] = r.returncode
        report["render_png"] = str(png) if png.exists() else None
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("humanoid_base3h", "boss_large")}, ensure_ascii=False))
    for n in ("humanoid_base3h", "boss_large"):
        print(n, "agree", report[n]["agree"], "plan_ex", report[n]["plan_entrance_to_exit"], "nav_ex", report[n]["nav_entrance_to_exit"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
