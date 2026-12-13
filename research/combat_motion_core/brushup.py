"""3 頭身両手持ち貫通回避ブラッシュアップパス（汎用クリップ対応・ループ厳密保持・変位契約検証）。

肩・肘・手首の制御されたオフセットと、両手把持を維持した水平前方押し出しを行い、
極ベクトル＋特異点連続法線継承付き解析 2-bone IK で両腕を再解決する。
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from .glb_rig import ARM_BONES, SIDES, BodyVolume, RigGLB, write_updated_tracks
from .ik import solve_arm_two_bone


@dataclass(frozen=True)
class BrushupConfig:
    sh_fwd_vox: float = 10.0
    sh_out_vox: float = 6.0
    sh_up_vox: float = 0.0
    gap_elbow_vox: float = 4.0
    gap_wrist_vox: float = 2.0
    dmax_vox: float = 16.0
    step_vox: float = 1.0
    outward: float = 0.5
    arm_ok_vox: float = 4.0
    wpn_weight: float = 0.3
    lam: float = 0.0
    smooth_sec: float = 0.10


PRESETS: dict[str, BrushupConfig] = {
    # 大剣・大斧など重量両手武器の胸貫通を大幅に削減する設定（肩実変位 ~11.66 vox；専用変位契約を併用すること）
    "two_hand_clear": BrushupConfig(
        sh_fwd_vox=10.0, sh_out_vox=6.0, sh_up_vox=0.0,
        gap_elbow_vox=4.0, gap_wrist_vox=2.0, dmax_vox=16.0, outward=0.5,
    ),
    # 関節ギャップを抑えつつ貫通を軽減する設定（肩実変位 ~5.0 vox；両手槍・細身武器向け）
    "two_hand_tight": BrushupConfig(
        sh_fwd_vox=4.0, sh_out_vox=3.0, sh_up_vox=0.0,
        gap_elbow_vox=2.0, gap_wrist_vox=1.5, dmax_vox=10.0, outward=0.4,
    ),
}


def _apply_offsets(rig: RigGLB, T: np.ndarray, cfg: BrushupConfig) -> np.ndarray:
    Ts = T.copy()
    vpm = rig.vpm
    sh_fwd = cfg.sh_fwd_vox / vpm
    sh_out = cfg.sh_out_vox / vpm
    sh_up = cfg.sh_up_vox / vpm
    gap_e = cfg.gap_elbow_vox / vpm
    gap_w = cfg.gap_wrist_vox / vpm
    for side, (u, f, h) in SIDES.items():
        ju = rig.ix[u]
        sign = 1.0 if side == "L" else -1.0
        Ts[ju] = Ts[ju] + np.array([sign * sh_out, sh_up, sh_fwd], dtype=np.float64)
        for nm, gp in ((f, gap_e), (h, gap_w)):
            j = rig.ix[nm]
            base = rig.restT[j] if np.allclose(Ts[j], rig.restT[j]) else Ts[j]
            L = float(np.linalg.norm(base))
            if L > 1e-9:
                Ts[j] = base * (1.0 + gp / L)
    return Ts


def _intrusion_score(body: BodyVolume, skin: np.ndarray) -> tuple[int, int]:
    arm = 0
    for a in ARM_BONES:
        for tg in ("Spine", "Head"):
            arm += body.intrude(skin, a, tg, min_depth=2)[0]
    wpn = 0
    if "Weapon_R" in body.g.ix:
        for tg in ("Spine", "Head"):
            wpn += body.intrude(skin, "Weapon_R", tg, min_depth=2)[0]
    return arm, wpn


def _smooth_push_series(d: np.ndarray, loop: bool, win: int) -> np.ndarray:
    """最大値膨張＋ガウス平滑。ループクリップでは重複する終端キーを除いて周期平滑化し、最後に終端＝始端を復元する。"""
    n = len(d)
    if n <= 2 or win <= 0:
        return d.copy()
    if loop and n >= 3:
        core = d[:-1]
        m = len(core)
        w = min(win, max(1, m - 1))
        ext = np.concatenate([core[-w:], core, core[:w]])
        mx = np.array([ext[i:i + 2 * w + 1].max() for i in range(m)], dtype=np.float64)
        sigma = max(w / 2.0, 1.0)
        k = np.exp(-0.5 * (np.arange(-w, w + 1) / sigma) ** 2)
        k /= k.sum()
        ext2 = np.concatenate([mx[-w:], mx, mx[:w]])
        sm = np.convolve(ext2, k, "valid")
        return np.concatenate([sm, sm[:1]])

    w = min(win, max(1, n - 1))
    ext = np.concatenate([np.full(w, d[0]), d, np.full(w, d[-1])])
    mx = np.array([ext[i:i + 2 * w + 1].max() for i in range(n)], dtype=np.float64)
    sigma = max(w / 2.0, 1.0)
    k = np.exp(-0.5 * (np.arange(-w, w + 1) / sigma) ** 2)
    k /= k.sum()
    ext2 = np.concatenate([np.full(w, mx[0]), mx, np.full(w, mx[-1])])
    return np.convolve(ext2, k, "valid")


def _default_combat_clips(rig: RigGLB) -> list[str]:
    base = {"Idle", "Walk", "Dash", "Jump"}
    return [nm for nm in rig.clips if nm not in base]


def _uniform_times_if_sparse(rig: RigGLB, clip: str, min_fps: float = 24.0) -> np.ndarray:
    ts = rig.clip_sample_times(clip, fallback_fps=min_fps, joints=list(ARM_BONES))
    dur = rig.clips[clip][0]
    if dur <= 1e-6:
        return ts
    diffs = np.diff(ts)
    if len(diffs) == 0 or float(diffs.max()) > (1.0 / min_fps) * 1.15:
        n = max(2, int(round(dur * min_fps)) + 1)
        return np.linspace(0.0, dur, n)
    return ts


def _check_displacement_contract(
    rig: RigGLB,
    clip_name: str,
    times: np.ndarray,
    Ts_arr: np.ndarray,
    contract_doc: dict[str, Any],
) -> list[dict[str, Any]]:
    """変位契約（templates/contract.json 互換形式）に対して合成変位量を照合し、超過箇所を返す。"""
    windows = [w for w in contract_doc.get("offset_windows", []) if w.get("clip") in (clip_name, "*", None)]
    restore_frames = {float(f) for f in contract_doc.get("restore_frames", [])}
    violations: list[dict[str, Any]] = []
    for nm in ARM_BONES:
        j = rig.ix[nm]
        rest = rig.restT[j]
        worst_over = 0.0
        worst_f = 0.0
        for k, t in enumerate(times):
            fr = float(t) * 24.0
            disp_vox = float(np.linalg.norm(Ts_arr[k, j] - rest)) * rig.vpm
            if any(abs(fr - rf) < 1e-4 for rf in restore_frames):
                allowed = 0.0
            else:
                allowed = 0.0
                for w in windows:
                    if w.get("joint") in (nm, "*") and float(w.get("start_f", -1e9)) <= fr <= float(w.get("end_f", 1e9)):
                        allowed = max(allowed, float(w.get("max_vox", 0.0)))
            over = disp_vox - allowed
            if over > worst_over + 1e-5:
                worst_over = over
                worst_f = fr
        if worst_over > 1e-4:
            violations.append({
                "clip": clip_name,
                "joint": nm,
                "max_over_vox": round(worst_over, 4),
                "worst_frame_24fps": round(worst_f, 2),
            })
    return violations


def run_brushup(
    in_glb: str | Path,
    out_glb: str | Path,
    *,
    config: BrushupConfig | None = None,
    clips: Sequence[str] | None = None,
    contract_path: str | Path | None = None,
    report_path: str | Path | None = None,
    vox_per_meter: float = 70.0,
) -> dict[str, Any]:
    """指定クリップ群へ両手持ち胸貫通回避ブラッシュアップを適用し、非破壊 GLB を書き出す。"""
    cfg = config or PRESETS["two_hand_clear"]
    rig = RigGLB(in_glb, vox_per_meter=vox_per_meter)
    body = BodyVolume(rig)
    target_clips = list(clips) if clips else _default_combat_clips(rig)
    fwd_cands = np.arange(0.0, cfg.dmax_vox + 1e-6, cfg.step_vox)

    contract_doc = json.loads(Path(contract_path).read_text(encoding="utf-8")) if contract_path else None
    all_contract_violations: list[dict[str, Any]] = []

    track_updates: dict[str, dict[str, Any]] = {}
    clip_reports: dict[str, Any] = {}

    for name in target_clips:
        if name not in rig.clips:
            raise KeyError(f"クリップが見つかりません: {name}（候補: {sorted(rig.clips)}）")
        if rig.clip_has_scale.get(name):
            raise ValueError(f"非単位スケールトラックを含むクリップは両手 IK ブラッシュアップ対象外です: {name}")
        dur, _ = rig.clips[name]
        times = _uniform_times_if_sparse(rig, name)
        loop = rig.is_loop(name)
        best = np.zeros(len(times), dtype=np.float64)

        for k, t in enumerate(times):
            T0, R0, S0 = rig.local_trs(name, float(t))
            W0 = rig.world(T0, R0, S0)
            Ts = _apply_offsets(rig, T0, cfg)
            W_ref = rig.world(Ts, R0, S0)
            sp = W0[rig.ix["Spine"]]
            fwd = sp[:3, 2] * np.array([1.0, 0.0, 1.0])
            fn = float(np.linalg.norm(fwd))
            fwd = fwd / fn if fn > 1e-6 else np.array([0.0, 0.0, 1.0])

            H0 = {s: W0[rig.ix[SIDES[s][2]]][:3, 3].copy() for s in ("L", "R")}
            Rh0 = {s: W0[rig.ix[SIDES[s][2]]][:3, :3].copy() for s in ("L", "R")}

            choice: tuple[float, float] | None = None
            for dv in fwd_cands:
                push = fwd * (float(dv) / rig.vpm)
                Rn = R0.copy()
                ok_both = True
                for s in ("L", "R"):
                    res = solve_arm_two_bone(rig, Ts, Rn, W_ref, s, H0[s] + push, Rh0[s], outward=cfg.outward)
                    ok_both &= res.reached
                if not ok_both:
                    continue
                skin = rig.world(Ts, Rn, S0) @ rig.ibm
                arm, wpn = _intrusion_score(body, skin)
                sc = arm + cfg.wpn_weight * wpn + cfg.lam * float(dv)
                if choice is None or sc < choice[1] - 1.0:
                    choice = (float(dv), sc)
                if arm + cfg.wpn_weight * wpn <= cfg.arm_ok_vox:
                    choice = (float(dv), sc)
                    break
            best[k] = choice[0] if choice is not None else 0.0

        win = max(4, int(round(cfg.smooth_sec * (len(times) - 1) / max(dur, 1e-6))))
        ds = _smooth_push_series(best, loop, win)

        Rs, Ts_all = [], []
        reach_clamped = 0
        reach_vals: list[float] = []
        max_fk_err_vox = 0.0
        final_arm_max = 0
        final_wpn_max = 0
        prev_normals: dict[str, np.ndarray | None] = {"L": None, "R": None}

        for k, t in enumerate(times):
            T0, R0, S0 = rig.local_trs(name, float(t))
            W0 = rig.world(T0, R0, S0)
            Ts = _apply_offsets(rig, T0, cfg)
            W_ref = rig.world(Ts, R0, S0)
            sp = W0[rig.ix["Spine"]]
            fwd = sp[:3, 2] * np.array([1.0, 0.0, 1.0])
            fn = float(np.linalg.norm(fwd))
            fwd = fwd / fn if fn > 1e-6 else np.array([0.0, 0.0, 1.0])

            H0 = {s: W0[rig.ix[SIDES[s][2]]][:3, 3].copy() for s in ("L", "R")}
            Rh0 = {s: W0[rig.ix[SIDES[s][2]]][:3, :3].copy() for s in ("L", "R")}

            dv = float(ds[k])
            Rn = R0.copy()
            rmax = 0.0
            fk_err_m = 0.0
            ok_both = True
            cur_normals: dict[str, np.ndarray | None] = {"L": None, "R": None}
            while True:
                push = fwd * (dv / rig.vpm)
                Rn = R0.copy()
                ok_both = True
                rmax = 0.0
                fk_err_m = 0.0
                for s in ("L", "R"):
                    res = solve_arm_two_bone(
                        rig, Ts, Rn, W_ref, s, H0[s] + push, Rh0[s],
                        outward=cfg.outward, prev_bend_normal=prev_normals[s],
                    )
                    ok_both &= res.reached
                    rmax = max(rmax, res.reach_ratio)
                    fk_err_m = max(fk_err_m, res.pos_error_m)
                    cur_normals[s] = res.bend_normal
                if ok_both or dv <= 0.0:
                    break
                dv = max(0.0, dv - 0.25)
            prev_normals = cur_normals
            if not ok_both:
                reach_clamped += 1
            reach_vals.append(rmax)
            max_fk_err_vox = max(max_fk_err_vox, fk_err_m * rig.vpm)
            ds[k] = dv
            skin_final = rig.world(Ts, Rn, S0) @ rig.ibm
            fa, fw = _intrusion_score(body, skin_final)
            final_arm_max = max(final_arm_max, fa)
            final_wpn_max = max(final_wpn_max, fw)
            Rs.append(Rn)
            Ts_all.append(Ts)

        Rs_arr = np.asarray(Rs, dtype=np.float64)
        Ts_arr = np.asarray(Ts_all, dtype=np.float64)
        # ループクリップの始終端厳密一致を復元
        if loop and len(Rs_arr) >= 2:
            for nm in ARM_BONES:
                j = rig.ix[nm]
                Rs_arr[-1, j] = Rs_arr[0, j]
                Ts_arr[-1, j] = Ts_arr[0, j]

        if contract_doc is not None:
            all_contract_violations.extend(_check_displacement_contract(rig, name, times, Ts_arr, contract_doc))

        arm_indices = [rig.ix[nm] for nm in ARM_BONES]
        track_updates[name] = {
            "times": times,
            "rotations": {j: Rs_arr[:, j] for j in arm_indices},
            "translations": {j: Ts_arr[:, j] for j in arm_indices},
        }
        clip_reports[name] = {
            "samples": int(len(times)),
            "loop": bool(loop),
            "push_max_vox": round(float(ds.max()), 2),
            "push_mean_vox": round(float(ds.mean()), 2),
            "reach_clamped_samples": int(reach_clamped),
            "reach_ratio_max": round(float(max(reach_vals)), 3) if reach_vals else 0.0,
            "reach_ratio_mean": round(float(np.mean(reach_vals)), 3) if reach_vals else 0.0,
            "max_fk_pos_error_vox": round(float(max_fk_err_vox), 4),
            "final_arm_intrusion_max_vox": int(final_arm_max),
            "final_wpn_intrusion_max_vox": int(final_wpn_max),
        }

    write_updated_tracks(rig, out_glb, track_updates)
    report = {
        "input_glb": str(in_glb),
        "output_glb": str(out_glb),
        "config": asdict(cfg),
        "shoulder_displacement_vox": round(float(np.hypot(cfg.sh_fwd_vox, cfg.sh_out_vox)), 3),
        "contract_status": "verified" if contract_doc is not None else "unverified (no --contract supplied)",
        "contract_violations": all_contract_violations,
        "clips": clip_reports,
    }
    if report_path:
        rp = Path(report_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report
