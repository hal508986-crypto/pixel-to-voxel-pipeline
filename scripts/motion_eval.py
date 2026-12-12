r"""R05 動作特有の評価を GLB に対して実行する CLI（読み取り専用）。

  .\.venv\Scripts\python.exe scripts\motion_eval.py --glb outputs\voxel_base3h_ref\voxel_base3h_ref.glb --out report.json

クリップごとに 動作強度 / 静止バイアス（意図は --intent で指定、既定 locomotion）/ 隣接剛体の関節口開き /
接地区間の足滑り を出力する。合否ゲートではなく計測レポート（共通ゲートは R06 の責務）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import gltf_rig_eval as gre  # noqa: E402
from motion import metrics  # noqa: E402


def adjacent_pairs(rig) -> list[tuple[str, str]]:
    """頂点を持つボーンとその親（頂点を持つ場合）の対。"""
    has = {rig.names[rig.joints[j]] for j in set(rig.dominant_joint().tolist())}
    pairs = []
    for n in rig.joints:
        p = rig.parents[n]
        if p >= 0 and rig.names[n] in has and rig.names[p] in has:
            pairs.append((rig.names[p], rig.names[n]))
    return pairs


def evaluate(glb: Path, clips: list[str] | None = None, intents: dict | None = None, feet=("Foot_L", "Foot_R"),
             samples: int = 8) -> dict:
    rig = gre.load_rig(glb)
    pairs = adjacent_pairs(rig)
    intents = intents or {}
    out = {"glb": glb.name, "sha256": rig.sha256, "pairs": [f"{a}-{b}" for a, b in pairs], "clips": {}}
    for c in rig.clips:
        if clips and c.name not in clips:
            continue
        inten = metrics.motion_intensity(rig, c)
        intent = intents.get(c.name, "locomotion")
        gaps = metrics.clip_gap_report(rig, c, pairs, samples=samples)["pairs"]
        slide = metrics.stance_slide(rig, c, [f for f in feet if rig.node_index(f) is not None])
        out["clips"][c.name] = {
            "intensity": inten, "static_bias": metrics.static_bias_flag(inten, intent),
            "joint_opening_max_m": {k: round(v["max_increase_m"], 5) for k, v in gaps.items()},
            "stance_slide_max_m": round(slide["max_residual_m"], 5), "stance_contact_frames": slide["contact_frames"],
        }
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--glb", type=Path, required=True)
    ap.add_argument("--clips", nargs="*")
    ap.add_argument("--intent", nargs="*", default=[], metavar="CLIP=INTENT", help="例: Idle=idle Dash=attack")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    rep = evaluate(a.glb, a.clips, dict(x.split("=", 1) for x in a.intent))
    text = json.dumps(rep, ensure_ascii=False, indent=2)
    if a.out:
        a.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
