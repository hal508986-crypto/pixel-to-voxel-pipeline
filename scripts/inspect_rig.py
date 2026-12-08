r"""任意のリグ付き GLB からリグ構造（ボーン階層・レスト TRS・ミラー対・剛体頂点数・クリップ一覧）を構造化 JSON 出力する。

アニメーションの疎パッチ（`patch_glb_animations.py --patch`）や数値監査（`audit_animation.py`）を書く前に、
ボーン名・レスト姿勢・クリップ名/長さを機械可読に確認するための CLI。

使い方:
  .\.venv\Scripts\python.exe scripts\inspect_rig.py --glb outputs\akane\glb\akane_swordswoman.glb
  .\.venv\Scripts\python.exe scripts\inspect_rig.py --glb model.glb --out rig.json --vox-per-meter 70
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gltf_rig_eval import (  # noqa: E402
    Rig,
    bone_depths,
    estimate_vox_per_meter,
    grid_alignment,
    joint_parent,
    load_rig,
    mirror_name,
    pose_world,
)

FPS = 24.0
LOOP_NAME_HINTS = ("Idle", "Walk", "Run", "Fly", "Loop", "Hop", "Hover")


def _r(v, nd: int = 6):
    return [round(float(x), nd) for x in np.asarray(v).reshape(-1)]


def clip_frames(duration: float, fps: float = FPS) -> int:
    return max(1, int(round(duration * fps)))


def inspect_rig(rig: Rig, vox_per_meter: float = 70.0) -> dict:
    """リグ構造を辞書化する（JSON 直列化可能）。"""
    W = pose_world(rig, None, 0.0)
    jset = set(rig.joints)
    joint_of = rig.joint_of_node
    depth = bone_depths(rig)
    dj = rig.dominant_joint()
    counts = np.bincount(dj, minlength=len(rig.joints)) if len(dj) else np.zeros(len(rig.joints), dtype=int)
    names_set = {rig.names[n] for n in rig.joints}

    bones = []
    for n in rig.order:
        if n not in jset:
            continue
        j = joint_of[n]
        p = joint_parent(rig, n)
        wpos = W[n, :3, 3]
        kids = [c for c in rig.joints if joint_parent(rig, c) == n]
        if kids:
            length = max(float(np.linalg.norm(W[c, :3, 3] - wpos)) for c in kids)
            length_src = "child_joint"
        else:
            vm = dj == j
            length = float(np.max(np.linalg.norm(rig.positions[vm] - wpos, axis=1))) if vm.any() else 0.0
            length_src = "mesh_extent" if vm.any() else "none"
        mir = mirror_name(rig.names[n])
        bones.append({
            "name": rig.names[n],
            "node_index": n,
            "joint_index": j,
            "parent": rig.names[p] if p >= 0 else None,
            "depth": depth.get(n, 0),
            "rest_t": _r(rig.rest_t[n]),
            "rest_q": _r(rig.rest_q[n]),
            "rest_s": _r(rig.rest_s[n]),
            "world_pos": _r(wpos),
            "bone_length_m": round(length, 6),
            "bone_length_source": length_src,
            "mirror_pair": mir if (mir and mir in names_set) else None,
            "rigid_vertex_count": int(counts[j]) if j < len(counts) else 0,
        })

    clips = []
    for c in rig.clips:
        animated = sorted({rig.names[ch.node] for ch in c.channels})
        loop = c.loop
        clips.append({
            "index": c.index,
            "name": c.name,
            "duration_s": round(c.duration, 6),
            "frames": clip_frames(c.duration),
            "key_count": int(len(c.key_times())),
            "loop": loop if loop is not None else (c.name in LOOP_NAME_HINTS),
            "loop_source": "extras" if loop is not None else "name_hint",
            "channel_count": len(c.channels),
            "interpolations": sorted({ch.interpolation for ch in c.channels}),
            "animated_bones": animated,
        })

    P = rig.positions
    lo = P.min(axis=0) if len(P) else np.zeros(3)
    hi = P.max(axis=0) if len(P) else np.zeros(3)
    aligned, frac, worst = grid_alignment(P, vox_per_meter)
    est = estimate_vox_per_meter(P)
    rigid = bool(len(rig.weights0) == 0 or np.all(rig.weights0[:, 0] >= 1.0 - 1e-6))
    return {
        "schema": "pixel-to-voxel-pipeline/rig-inspect-v1",
        "glb": str(rig.path),
        "rig_revision": rig.sha256,
        "file_size_bytes": rig.file_size,
        "unit": {"length": "m", "up_axis": "Y-up", "vox_per_meter": vox_per_meter,
                 "vox_per_meter_estimated": est,
                 "grid_aligned": bool(aligned), "grid_phase_vox": _r(frac, 4), "grid_max_error_vox": round(worst, 6)},
        "bounds": {"min": _r(lo), "max": _r(hi), "model_height_m": round(float(hi[1] - lo[1]), 6)},
        "skin": {"joint_count": len(rig.joints), "vertex_count": int(len(P)), "triangle_count": int(len(rig.triangles)),
                 "rigid_binding": rigid},
        "bones": bones,
        "clips": clips,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glb", required=True)
    ap.add_argument("--out", default=None, help="JSON 出力先（省略時は標準出力）")
    ap.add_argument("--vox-per-meter", type=float, default=70.0)
    args = ap.parse_args()
    info = inspect_rig(load_rig(Path(args.glb)), args.vox_per_meter)
    est = info["unit"]["vox_per_meter_estimated"]
    if est is not None and abs(est - args.vox_per_meter) > 1e-6:
        print(f"[warn] 頂点格子から推定した密度 {est} vox/m が指定値 {args.vox_per_meter} と一致しません", file=sys.stderr)
    text = json.dumps(info, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"リグ構造 JSON を出力しました: {args.out}（{len(info['bones'])} bones / {len(info['clips'])} clips）")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
