"""L3: 動作。既存 audit_animation の error/warning を再利用（hard/warn）し、静止バイアスを shadow で追加する。

- audit_animation の `unverified`（足滑りの接地区間未指定など）は消さずに metrics へ残す（= 未検証であることの明示）。
- 運動強度帯は人型 3 頭身の暫定値でのみ有効。profile.motion_bands が null の種族には適用しない。
- Idle は静止バイアスの対象にしない（静かな演技を棄却しない）。
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path

import numpy as np

from .schema import Finding, LayerResult

L = "L3"
_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def classify_clip(name: str) -> str:
    n = name.lower()
    for key, words in (("idle", ("idle",)), ("dash", ("dash", "run", "sprint")), ("walk", ("walk",)), ("jump", ("jump",)),
                       ("guard", ("guard", "block")), ("attack", ("slash", "attack", "thrust", "combo", "swing", "strike", "punch"))):
        if any(w in n for w in words):
            return key
    return "other"


def _q_angle(a: np.ndarray, b: np.ndarray) -> float:
    return 2.0 * math.acos(float(np.clip(abs(np.dot(a, b)), 0.0, 1.0)))


def motion_intensity(rig, clip, fps: float = 24.0) -> dict:
    """MI_omega: 全関節の回転角速度 RMS [rad/s]。MI_disp: 末端のルート相対移動量 [身長/s]。"""
    sys.path.insert(0, str(_SCRIPTS)) if str(_SCRIPTS) not in sys.path else None
    import gltf_rig_eval as gre
    dur = max(float(clip.duration), 1.0 / fps)
    n = max(2, int(round(dur * fps)) + 1)
    times = np.linspace(0.0, dur, n)
    dt = dur / (n - 1)
    Qs, Ws = [], []
    for t in times:
        _, Q, _, _ = gre.local_pose(rig, clip, float(t))
        Qs.append(Q)
        Ws.append(gre.pose_world(rig, clip, float(t)))
    joints = list(rig.joints)
    sq = [(_q_angle(Qs[f][j], Qs[f + 1][j]) / dt) ** 2 for j in joints for f in range(n - 1)]
    mi_omega = math.sqrt(float(np.mean(sq))) if sq else 0.0
    H = max(float(rig.positions[:, 1].max() - rig.positions[:, 1].min()), 0.5)
    root = joints[0] if joints else 0
    ee = [j for j in joints if any(k in (rig.names[j] or "").lower() for k in ("foot", "hand", "head", "weapon", "shin", "forearm"))] or joints[1:]
    disp = 0.0
    for j in ee:
        pts = np.array([Ws[f][j][:3, 3] - Ws[f][root][:3, 3] for f in range(n)])
        disp += float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
    mi_disp = disp / max(len(ee) * H * dur, 1e-6)
    return {"mi_omega_rad_s": round(mi_omega, 4), "mi_disp_h_s": round(mi_disp, 4), "frames": n, "duration_s": round(dur, 3)}


def band_findings(clip_name: str, mi: dict, bands: dict) -> list[Finding]:
    cat = classify_clip(clip_name)
    if cat == "idle":
        return []
    b = bands.get(cat) or bands.get("other")
    if mi["mi_omega_rad_s"] < b["mi_omega_min"] and mi["mi_disp_h_s"] < b["mi_disp_min"]:
        return [Finding("L3_STATIC_BIAS", L, "shadow",
                        f"{clip_name}({cat}): MI_ω={mi['mi_omega_rad_s']:.3f}<{b['mi_omega_min']} かつ MI_disp={mi['mi_disp_h_s']:.3f}<{b['mi_disp_min']}（ほぼ静止）",
                        mi["mi_omega_rad_s"], b["mi_omega_min"])]
    return []


def audit_findings(report: dict) -> list[Finding]:
    out = []
    for f in report["findings"]:
        if f["severity"] == "error":
            tier = "hard"
        elif f["severity"] == "warning":
            tier = "warn"
        else:
            continue
        out.append(Finding(f"L3_AUDIT_{f['metric'].upper()}", L, tier, f"{f['clip']}: {f['metric']}={f['observed']:.3g}", f["observed"]))
    return out


def evaluate(glb: Path, profile: dict, *, audit=None) -> LayerResult:
    t0 = time.perf_counter()
    sys.path.insert(0, str(_SCRIPTS)) if str(_SCRIPTS) not in sys.path else None
    import gltf_rig_eval as gre
    try:
        rig = gre.load_rig(glb)
    except Exception as exc:
        return LayerResult.skipped(L, f"リグを読めない: {type(exc).__name__}: {exc}")
    if not rig.clips:
        return LayerResult.skipped(L, "アニメーションクリップが無い")
    import audit_animation as aa
    airborne = [c.name for c in rig.clips] if "*" in profile.get("airborne_clips", []) else list(profile.get("airborne_clips", []))
    rep = (audit or aa.audit_glb)(glb, vox_per_meter=float(profile["vox_per_meter"]), airborne_clips=airborne)
    t_audit = time.perf_counter() - t0
    fs = audit_findings(rep)
    if not profile.get("existing_audit_hard", True):
        # 既存 audit は人型前提。種族契約が未確定のプロファイルでは hard にせず warn へ降格する（生の error は metrics に残す）
        fs = [Finding(f.code, f.layer, "warn" if f.tier == "hard" else f.tier, f.message, f.value, f.threshold) for f in fs]
    metrics: dict = {"audit_errors": rep["summary"]["errors"], "audit_warnings": rep["summary"]["warnings"],
                     "audit_error_codes": sorted({f["metric"] for f in rep["findings"] if f["severity"] == "error"}),
                     "audit_unverified": rep["unverified"], "audit_ms": round(t_audit * 1000, 1), "clips": {}}
    t_motion = time.perf_counter()
    bands = profile.get("motion_band_table")
    for clip in rig.clips:
        name = clip.name or f"clip_{clip.index}"
        mi = motion_intensity(rig, clip)
        mi["category"] = classify_clip(name)
        metrics["clips"][name] = mi
        if bands:
            fs += band_findings(name, mi, bands)
    metrics["motion_ms"] = round((time.perf_counter() - t_motion) * 1000, 1)
    if not bands:
        metrics["motion_bands"] = "このプロファイルには校正済みの運動強度帯が無いため未評価"
    return LayerResult(L, findings=fs, metrics=metrics, elapsed_ms=(time.perf_counter() - t0) * 1000)
