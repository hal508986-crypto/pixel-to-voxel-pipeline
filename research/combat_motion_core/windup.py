"""強攻撃振りかぶり強化エンベロープ（mode='prepare_only' 既定で接触・回収を厳密不変保持）。

- mode='prepare_only'（既定）: 準備区間（keys_24fps）だけを変更し、打点以降および全エンベロープ 0 の時刻は
  元の局所回転を一切再計算せずそのまま保持する。
- mode='prepare_and_impact': 準備区間に加え、打点時の前傾・押し込み（hit_lean_deg / hit_push_vox）も明示適用する。
  この場合も全エンベロープ 0 の保護区間は元姿勢を完全保持する。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .glb_rig import ARM_BONES, SIDES, RigGLB, write_updated_tracks
from .ik import mat3_to_quat, solve_arm_two_bone


@dataclass(frozen=True)
class HeavyWindupConfig:
    mode: str = "prepare_only"  # "prepare_only" | "prepare_and_impact"
    cock_deg: float = 55.0
    lift_deg: float = 25.0
    lean_deg: float = 10.0
    hit_lean_deg: float = 8.0
    twist_deg: float = 0.0
    side_vox: float = 0.0
    hit_push_vox: float = 0.0
    blade_yaw_deg: float = 0.0
    outward: float = 0.5
    keys_24fps: tuple[float, float, float, float] = (1.0, 12.0, 18.0, 23.0)
    cock_keys_24fps: tuple[float, float, float, float] | None = None


def _smoothstep(x: float) -> float:
    x = float(np.clip(x, 0.0, 1.0))
    return x * x * (3.0 - 2.0 * x)


def _rx(deg: float) -> np.ndarray:
    a = np.radians(deg)
    c, s = float(np.cos(a)), float(np.sin(a))
    return np.array([[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]], dtype=np.float64)


def _ry(deg: float) -> np.ndarray:
    a = np.radians(deg)
    c, s = float(np.cos(a)), float(np.sin(a))
    return np.array([[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]], dtype=np.float64)


def _envelope(f: float, k: tuple[float, float, float, float]) -> float:
    a, b, c, d = k
    if f <= a or f >= d:
        return 0.0
    if f < b:
        return _smoothstep((f - a) / max(b - a, 1e-6))
    if f <= c:
        return 1.0
    return 1.0 - _smoothstep((f - c) / max(d - c, 1e-6))


def run_heavy_windup(
    in_glb: str | Path,
    out_glb: str | Path,
    clip_name: str,
    *,
    config: HeavyWindupConfig | None = None,
    report_path: str | Path | None = None,
    vox_per_meter: float = 70.0,
) -> dict[str, Any]:
    """指定した強攻撃クリップの振りかぶり（および mode により打点前傾）を強化し、非破壊 GLB を書き出す。"""
    cfg = config or HeavyWindupConfig()
    if cfg.mode not in ("prepare_only", "prepare_and_impact"):
        raise ValueError(f"未対応 mode です: {cfg.mode!r}（'prepare_only' または 'prepare_and_impact'）")

    rig = RigGLB(in_glb, vox_per_meter=vox_per_meter)
    if clip_name not in rig.clips:
        raise KeyError(f"クリップが見つかりません: {clip_name}（候補: {sorted(rig.clips)}）")
    if rig.clip_has_scale.get(clip_name):
        raise ValueError(f"非単位スケールトラックを含むクリップは windup 対象外です: {clip_name}")

    out_joint_names = ("Spine", "Head", *ARM_BONES)
    times = rig.clip_sample_times(clip_name, fallback_fps=24.0, joints=list(out_joint_names))
    loop = rig.is_loop(clip_name)
    keys = cfg.keys_24fps
    cock_keys = cfg.cock_keys_24fps or keys
    hit_keys = (keys[2] + 2.0, keys[3] + 1.0, keys[3] + 9.0, keys[3] + 20.0)

    Rs = []
    reach_vals: list[float] = []
    max_fk_err_vox = 0.0
    fails = 0
    untouched_samples = 0
    prev_normals: dict[str, np.ndarray | None] = {"L": None, "R": None}

    js = rig.ix["Spine"]
    jh = rig.ix["Head"]
    jp = rig.parent[js]

    for t in times:
        fr = float(t) * 24.0
        w = _envelope(fr, keys)
        wc = _envelope(fr, cock_keys)
        hl = _envelope(fr, hit_keys) if cfg.mode == "prepare_and_impact" else 0.0

        T, R, S = rig.local_trs(clip_name, float(t))
        # 全エンベロープが 0 の保護区間（始端・prepare_only の打点以降・回収終端）は元姿勢を完全不変保持
        if w <= 0.0 and wc <= 0.0 and hl <= 0.0:
            untouched_samples += 1
            Rs.append(R.copy())
            prev_normals = {"L": None, "R": None}
            continue

        W0 = rig.world(T, R, S)
        R = R.copy()

        # 上体の反らし・ひねり・（mode='prepare_and_impact' 時のみ）打点前傾
        Wsp = W0[js][:3, :3]
        Wpar = W0[jp][:3, :3] if jp >= 0 else np.eye(3, dtype=np.float64)
        Rt = _ry(-cfg.twist_deg * w)
        newsp = Rt @ _rx(-cfg.lean_deg * w + cfg.hit_lean_deg * hl) @ Wsp
        R[js] = mat3_to_quat(Wpar.T @ newsp)

        newhead = _rx(0.5 * cfg.lean_deg * w - 0.5 * cfg.hit_lean_deg * hl) @ W0[jh][:3, :3]
        R[jh] = mat3_to_quat(newsp.T @ newhead)

        W1 = rig.world(T, R, S)
        spo = W0[js][:3, 3]
        fwd = W0[js][:3, 2] * np.array([1.0, 0.0, 1.0])
        fn = float(np.linalg.norm(fwd))
        fwd = fwd / fn if fn > 1e-6 else np.array([0.0, 0.0, 1.0])

        hr = W0[rig.ix["Hand_R"]]
        hlft = W0[rig.ix["Hand_L"]]
        gc = 0.5 * (hr[:3, 3] + hlft[:3, 3])
        sc = 0.5 * (W1[rig.ix["UpperArm_L"]][:3, 3] + W1[rig.ix["UpperArm_R"]][:3, 3])
        Rc = _ry(cfg.blade_yaw_deg * wc) @ _rx(-cfg.cock_deg * wc)
        Rl = _rx(-cfg.lift_deg * w)

        def _move(M: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            p = Rc @ (M[:3, 3] - gc) + gc
            p = Rl @ (p - sc) + sc
            p = p + np.array([-cfg.side_vox * w / rig.vpm, 0.0, 0.0])
            c1 = Rl @ (gc - sc) + sc + np.array([-cfg.side_vox * w / rig.vpm, 0.0, 0.0])
            p = p + (Rt @ (c1 - spo) + spo - c1)
            p = p + fwd * (cfg.hit_push_vox * hl / rig.vpm)
            return p, Rl @ Rc @ M[:3, :3]

        ok_all = True
        rmax = 0.0
        for s in ("R", "L"):
            Ht, Rht = _move(W0[rig.ix[SIDES[s][2]]])
            res = solve_arm_two_bone(
                rig, T, R, W1, s, Ht, Rht,
                outward=cfg.outward, prev_bend_normal=prev_normals[s],
            )
            ok_all &= res.reached
            rmax = max(rmax, res.reach_ratio)
            max_fk_err_vox = max(max_fk_err_vox, res.pos_error_m * rig.vpm)
            prev_normals[s] = res.bend_normal
            W1 = rig.world(T, R, S)
        if not ok_all:
            fails += 1
        reach_vals.append(rmax)
        Rs.append(R)

    Rs_arr = np.asarray(Rs, dtype=np.float64)
    out_joints = [rig.ix[n] for n in out_joint_names]
    if loop and len(Rs_arr) >= 2:
        for j in out_joints:
            Rs_arr[-1, j] = Rs_arr[0, j]

    write_updated_tracks(rig, out_glb, {
        clip_name: {
            "times": times,
            "rotations": {j: Rs_arr[:, j] for j in out_joints},
        },
    })

    report = {
        "input_glb": str(in_glb),
        "output_glb": str(out_glb),
        "clip": clip_name,
        "mode": cfg.mode,
        "loop": bool(loop),
        "config": asdict(cfg),
        "total_samples": int(len(times)),
        "untouched_protected_samples": int(untouched_samples),
        "reach_fail_samples": int(fails),
        "reach_ratio_max": round(float(max(reach_vals)), 3) if reach_vals else 0.0,
        "max_fk_pos_error_vox": round(float(max_fk_err_vox), 4),
        "clip_events": rig.clip_events.get(clip_name, []),
    }
    if report_path:
        rp = Path(report_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
