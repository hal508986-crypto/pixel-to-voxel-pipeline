#!/usr/bin/env python3
"""実験用アニメーションビルダーラッパー。

既存リポジトリの `build_voxel_base3h_ref.py` の造形・パレット・骨格・GLBエクスポーターを
一切改変せずに再利用し、外部のアニメーション定義JSON（疎キーまたは24fpsフレームデータ、
あるいはカスタムPythonジェネレーター）から候補GLBとconfigsを生成する。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Dict, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2] / "repo" / "pixel-to-voxel-pipeline"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_voxel_base3h_ref as ref  # noqa: E402


def build_base_meshes() -> Tuple[Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]], Dict[str, np.ndarray]]:
    """正本と完全一致する素体メッシュと足バウンディングコーナーを構築する。"""
    body_parts, _ = ref.build_body_voxels()
    part_meshes_vox: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = {
        name: ref.greedy_mesh_part(grid) for name, grid in body_parts.items()
    }
    bone_pivot = {b["name"]: np.array(b["pivot"], dtype=np.float64) for b in ref.BONES}
    for side, sgn in (("L", +1), ("R", -1)):
        arm_parts, l_origin = ref.build_arm_local_voxels(side)
        sh_piv = bone_pivot[f"UpperArm_{side}"]
        ang = math.radians(-ref.ARM_ANGLE_DEG * sgn)
        for name, grid in arm_parts.items():
            pos, nrm, uv, idx = ref.greedy_mesh_part(grid)
            pos_rot = ref.rotate_y_vox(pos.astype(np.float64) - l_origin, ang) + sh_piv
            nrm_rot = ref.rotate_y_vox(nrm.astype(np.float64), ang)
            part_meshes_vox[name] = (pos_rot.astype(np.float32), nrm_rot.astype(np.float32), uv, idx)

    foot_corners = {}
    for fname in ("Foot_L", "Foot_R"):
        vp = part_meshes_vox[fname][0].astype(np.float64)
        mn, mx = vp.min(axis=0), vp.max(axis=0)
        foot_corners[fname] = np.array(
            [[x, y, z] for x in (mn[0], mx[0]) for y in (mn[1], mx[1]) for z in (mn[2], mx[2])],
            dtype=np.float64,
        )
    return part_meshes_vox, foot_corners


def _catmull_rom_eval(frames_k: np.ndarray, vals_k: np.ndarray, t_eval: np.ndarray, loop: bool) -> np.ndarray:
    """周期/非周期Catmull-Romスプライン評価（オーバーシュート抑制付きCentripetal/Monotone風タンジェント）。"""
    n = len(frames_k)
    if n == 1:
        return np.repeat(vals_k[:1], len(t_eval), axis=0)
    if n == 2:
        u = np.clip((t_eval - frames_k[0]) / max(frames_k[1] - frames_k[0], 1e-9), 0.0, 1.0)
        return vals_k[0] + (vals_k[1] - vals_k[0]) * (u * u * (3.0 - 2.0 * u))[:, None]

    # Compute tangents (slope per frame)
    m = np.zeros_like(vals_k, dtype=np.float64)
    period = frames_k[-1] - frames_k[0]
    for i in range(n):
        if i == 0:
            if loop and np.allclose(vals_k[0], vals_k[-1], atol=1e-5) and n >= 3:
                dt_prev = frames_k[-1] - frames_k[-2]
                dt_next = frames_k[1] - frames_k[0]
                m[i] = 0.5 * ((vals_k[1] - vals_k[0]) / max(dt_next, 1e-9) + (vals_k[-1] - vals_k[-2]) / max(dt_prev, 1e-9))
            else:
                m[i] = (vals_k[1] - vals_k[0]) / max(frames_k[1] - frames_k[0], 1e-9)
        elif i == n - 1:
            if loop and np.allclose(vals_k[0], vals_k[-1], atol=1e-5) and n >= 3:
                m[i] = m[0]
            else:
                m[i] = (vals_k[-1] - vals_k[-2]) / max(frames_k[-1] - frames_k[-2], 1e-9)
        else:
            dt_prev = frames_k[i] - frames_k[i - 1]
            dt_next = frames_k[i + 1] - frames_k[i]
            s_prev = (vals_k[i] - vals_k[i - 1]) / max(dt_prev, 1e-9)
            s_next = (vals_k[i + 1] - vals_k[i]) / max(dt_next, 1e-9)
            m[i] = 0.5 * (s_prev + s_next)

    out = np.zeros((len(t_eval), vals_k.shape[1]), dtype=np.float64)
    for idx_t, tf in enumerate(t_eval):
        if tf <= frames_k[0]:
            out[idx_t] = vals_k[0]
            continue
        if tf >= frames_k[-1]:
            out[idx_t] = vals_k[-1]
            continue
        seg = int(np.searchsorted(frames_k, tf, side="right")) - 1
        seg = max(0, min(seg, n - 2))
        f0, f1 = frames_k[seg], frames_k[seg + 1]
        dt = max(f1 - f0, 1e-9)
        u = (tf - f0) / dt
        u2 = u * u
        u3 = u2 * u
        h00 = 2 * u3 - 3 * u2 + 1
        h10 = u3 - 2 * u2 + u
        h01 = -2 * u3 + 3 * u2
        h11 = u3 - u2
        out[idx_t] = h00 * vals_k[seg] + h10 * dt * m[seg] + h01 * vals_k[seg + 1] + h11 * dt * m[seg + 1]
    return out


def sample_track_extended(keys: list[dict], frames: int, fps: int, loop: bool = False, interp: str = "ease") -> list[dict]:
    """疎キーまたは全フレームキーをサンプリングする。

    interp == "spline": 周期/非周期 Hermite/Catmull-Rom スプライン補間（滑らかな速度連続性）。
    interp == "ease": 既存の区間別イージング補間。
    全フレーム（0..frames）が直接与えられている場合はそのまま採用する。
    """
    if len(keys) == frames + 1 and all(int(k["frame"]) == i for i, k in enumerate(keys)):
        return [
            {
                "time": i / float(fps),
                "euler": [float(v) for v in k.get("euler", (0.0, 0.0, 0.0))],
                "offset": [float(v) for v in k.get("offset", (0.0, 0.0, 0.0))],
            }
            for i, k in enumerate(keys)
        ]

    if interp == "spline":
        t_eval = np.arange(frames + 1, dtype=np.float64)
        frames_k = np.array([float(k["frame"]) for k in keys], dtype=np.float64)
        eulers_k = np.array([k.get("euler", (0.0, 0.0, 0.0)) for k in keys], dtype=np.float64)
        offsets_k = np.array([k.get("offset", (0.0, 0.0, 0.0)) for k in keys], dtype=np.float64)
        e_eval = _catmull_rom_eval(frames_k, eulers_k, t_eval, loop=loop)
        o_eval = _catmull_rom_eval(frames_k, offsets_k, t_eval, loop=loop)
        return [
            {"time": i / float(fps), "euler": e_eval[i].tolist(), "offset": o_eval[i].tolist()}
            for i in range(frames + 1)
        ]

    return ref.sample_track(keys, frames, fps)


def build_from_anim_json(anim_json_path: Path, out_dir: Path, glb_name: str = "voxel_base3h_ref.glb") -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    anim_cfg = json.loads(anim_json_path.read_text(encoding="utf-8"))
    fps = int(anim_cfg.get("fps", 24))

    part_meshes_vox, foot_corners = build_base_meshes()

    clips = {}
    for cname, cdata in anim_cfg["clips"].items():
        frames = int(cdata["frames"])
        loop = bool(cdata["loop"])
        interp = cdata.get("interp", "ease")
        clips[cname] = {
            "frames": frames,
            "duration": frames / float(fps),
            "loop": loop,
            "peak": cdata.get("peak", frames // 2),
            "ground_clamp": bool(cdata.get("ground_clamp", False)),
            "skip_ground_compensate": bool(cdata.get("skip_ground_compensate", False)),
            "bones": {
                bn: sample_track_extended(keys, frames, fps, loop=loop, interp=interp)
                for bn, keys in cdata["bones"].items()
            },
        }

    # Apply ground compensation only to clips that don't opt out (e.g., if IK already grounded precisely,
    # still run floor penetration safety clamp unless explicitly skipped)
    to_comp = {k: v for k, v in clips.items() if not v.get("skip_ground_compensate", False)}
    if to_comp:
        ref.ground_compensate_clips(to_comp, ref.BONES, foot_corners)

    glb_path = out_dir / glb_name
    metrics = ref.export_glb(glb_path, part_meshes_vox, ref.BONES, clips, vox_per_meter=ref.VOX_PER_METER)

    cfg_dir = out_dir / "configs"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    skel_json = {
        "schema_version": "1.0",
        "description": "3頭身リファレンス再現ボクセル素体（voxel_base3h_ref）の16ボーン標準骨格＋拡張ソケット。",
        "grid_shape": list(ref.SHAPE),
        "vox_per_meter": ref.VOX_PER_METER,
        "arm_apose_deg": ref.ARM_ANGLE_DEG,
        "bones": ref.BONES,
        "optional_sockets": ref.OPTIONAL_SOCKETS,
    }
    (cfg_dir / "voxel_base3h_ref_skeleton.json").write_text(
        json.dumps(skel_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (cfg_dir / "voxel_base3h_ref_animations.json").write_text(
        json.dumps(anim_cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--anim-json", type=Path, required=True, help="アニメーション定義JSONパス")
    parser.add_argument("--out-dir", type=Path, required=True, help="出力先ディレクトリ")
    parser.add_argument("--glb-name", type=str, default="voxel_base3h_ref.glb", help="出力GLBファイル名")
    args = parser.parse_args()
    metrics = build_from_anim_json(args.anim_json, args.out_dir, args.glb_name)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
