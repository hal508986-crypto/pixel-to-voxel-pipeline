r"""任意のリグ付き GLB のアニメーションを、Froxel 前データなしで数値監査する CLI。

各フレーム（24fps＋高速度区間・ピーク付近の追加サンプル）でボーンのワールド行列を計算し、
`JOINTS_0[:,0]` と inverseBindMatrices による剛体スキニングでボーン別の頂点・ボクセル点を姿勢化して、
接地・浮き・回転スパイク・ループ継ぎ目・骨長不変・自己干渉・足滑り・ホールドドリフト・スナップを測る。
長さはすべて vox（vox_per_meter 換算）・m・モデル高 H 比の 3 表現で記録する。

使い方:
  .\.venv\Scripts\python.exe scripts\audit_animation.py --glb outputs\ibuki_v2\glb\ibuki_v2.glb
  .\.venv\Scripts\python.exe scripts\audit_animation.py --glb model.glb --clips Walk,Slash_Combo ^
      --vox-per-meter 70 --contacts contacts.json --airborne-clips Jump ^
      --allow-collision-pairs Hand_L:Spine --out-json audit.json --out-md audit.md
  # 接地区間の「雛形」だけを書き出す（監査は推定値で自動判定しない。採用するなら人が確認して --contacts へ渡す）
  .\.venv\Scripts\python.exe scripts\audit_animation.py --glb model.glb --clips Walk --suggest-contacts contacts_draft.json
  # しきい値の上書き（KEY=warning:error）
  .\.venv\Scripts\python.exe scripts\audit_animation.py --glb model.glb --threshold self_collision_cells_accessory=60:200

self_collision の役割別しきい値:
  髪・ポニーテール・マント・鞘・リボン・尻尾などの付属物ボーン（accessory）が絡むペアは
  self_collision_cells_accessory（既定 warn 40 / error 160）、剛体コア同士（core）は self_collision_cells（warn 8 / error 40）。
  --accessory-bones / --accessory-regex で付属物ボーンを明示・置換できる（weapon∩core の定義には影響しない）。

contacts JSON（任意）:
  {"feet": ["Foot_L", "Foot_R"],
   "clips": {"Walk": [{"bone": "Foot_L", "start_frame": 0, "end_frame": 8}]},   # 接地区間（足滑り検査）
   "holds": {"Slash_Combo": [[12, 16]]}}                                         # ホールド区間（ドリフト検査）
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gltf_rig_eval import (  # noqa: E402
    Rig,
    cell_keys,
    estimate_vox_per_meter,
    joint_parent,
    load_rig,
    pose_world,
    q_angle_deg,
    q_conj,
    q_log_vec,
    q_mul,
    reconstruct_bone_voxels,
    side_of,
    skin_matrices,
    transform_points,
    world_rotation_q,
)

FPS = 24.0
ROOT = Path(__file__).resolve().parents[1]
WEAPON_RX = re.compile(r"(?i)(weapon|sword|katana|blade|spear|lance|axe|bow|staff|shield|arrow|hammer|mace|dagger|wand|scythe)")
ACCESSORY_RX = re.compile(r"(?i)(scabbard|sheath|quiver|holster)")
ARM_RX = re.compile(r"(?i)(arm|hand|forearm|shoulder|clavicle|elbow|wrist|finger|thumb)")
FOOT_RX = re.compile(r"(?i)(foot|toe|ankle|paw|hoof)")
# self_collision の役割判定専用（weapon∩core 用の ACCESSORY_RX とは独立。髪はオラクル定義上 weapon_core 側のまま）
COLLISION_ACCESSORY_RX = re.compile(
    r"(?i)(hair|ponytail|braid|cape|cloak|mantle|scarf|ribbon|tassel|skirt|cloth|scabbard|sheath|quiver|tail)")
CONTACT_SUGGEST_SCHEMA = "pixel-to-voxel-pipeline/contacts-suggestion-v1"
LOOP_NAME_HINTS = ("Idle", "Walk", "Run", "Fly", "Loop", "Hop", "Hover")

DEFAULT_THRESHOLDS = {
    "ground_penetration_vox": {"warning": 0.5, "error": 1.5},
    "weapon_ground_penetration_vox": {"warning": 0.25, "error": 1.0},
    "both_feet_airborne_vox": {"warning": 1.0, "error": 3.0},
    "rotation_deg_per_frame": {"warning": 90.0, "error": 110.0},
    "loop_pose_gap_deg": {"warning": 3.0, "error": 15.0},
    "loop_pos_gap_vox": {"warning": 0.75, "error": 3.0},
    "loop_velocity_jump_deg_per_frame": {"warning": 20.0, "error": 45.0},
    "bone_length_drift_vox": {"warning": 0.5, "error": 1.5},
    "self_collision_cells": {"warning": 8, "error": 40},
    "self_collision_cells_accessory": {"warning": 40, "error": 160},
    "weapon_body_overlap_cells": {"warning": 6, "error": 20},
    "foot_slip_vox": {"warning": 1.0, "error": 3.0},
    "hold_drift_deg": {"warning": 2.0, "error": 6.0},
    "auto_hold_drift_deg": {"info": 3.0},
    "snap_deg_per_frame": {"info": 30.0},
    "snap_total_deg": {"info": 60.0},
    "extra_sample_deg_per_frame": 20.0,
}


# ---------------------------------------------------------------------------
# ボーン分類
# ---------------------------------------------------------------------------
def _graph_distance(rig: Rig) -> dict[tuple[int, int], int]:
    nodes = list(rig.joints)
    adj: dict[int, set[int]] = {n: set() for n in nodes}
    for n in nodes:
        p = joint_parent(rig, n)
        if p >= 0:
            adj[n].add(p)
            adj[p].add(n)
    dist = {}
    for s in nodes:
        seen = {s: 0}
        frontier = [s]
        while frontier:
            nxt = []
            for u in frontier:
                for v in adj[u]:
                    if v not in seen:
                        seen[v] = seen[u] + 1
                        nxt.append(v)
            frontier = nxt
        for t, d in seen.items():
            dist[(s, t)] = d
    return dist


def classify_bones(rig: Rig, points: dict[int, np.ndarray], feet_names: list[str] | None = None) -> dict:
    jname = {j: rig.names[n] for j, n in enumerate(rig.joints)}
    has_geo = {j for j, p in points.items() if len(p)}
    weapons = [j for j in has_geo if WEAPON_RX.search(jname[j])]
    accessories = [j for j in has_geo if ACCESSORY_RX.search(jname[j])]
    core = [j for j in has_geo if j not in weapons and j not in accessories and not ARM_RX.search(jname[j])]
    feet: dict[str, list[int]] = {"L": [], "R": []}
    if feet_names:
        for nm in feet_names:
            for j, n in jname.items():
                if n == nm:
                    s = side_of(nm) or ("L" if not feet["L"] else "R")
                    feet[s].append(j)
    else:
        for j in has_geo:
            if FOOT_RX.search(jname[j]):
                s = side_of(jname[j])
                if s:
                    feet[s].append(j)
    return {"weapons": sorted(weapons), "accessories": sorted(accessories), "core": sorted(core),
            "feet": feet, "names": jname}


def collision_role(name: str, accessory_rx: re.Pattern | None = None, accessory_bones: set[str] | frozenset = frozenset()) -> str:
    """self_collision 用のボーン役割（'accessory' = 揺れ物・付属物 / 'core' = 剛体コア）。"""
    if name in accessory_bones:
        return "accessory"
    return "accessory" if (accessory_rx or COLLISION_ACCESSORY_RX).search(name) else "core"


def feet_label(names: list[str]) -> str:
    """both_feet_airborne の対象表記。2 足は従来互換の 'Foot_L+Foot_R'、3 本以上は 'Paws_4(...)' / 'Feet_N(...)'。"""
    if len(names) <= 2:
        return "+".join(names)
    if all(re.search(r"(?i)paw", n) for n in names):
        kind = "Paws"
    elif all(re.search(r"(?i)hoof", n) for n in names):
        kind = "Hooves"
    else:
        kind = "Feet"
    return f"{kind}_{len(names)}({'+'.join(names)})"


def parse_threshold_overrides(items: list[str]) -> dict:
    """CLI の KEY=warning:error（info しきい値は KEY=info）を thresholds 上書き dict に変換する。"""
    out: dict = {}
    for it in items or []:
        if "=" not in it:
            raise ValueError(f"--threshold は KEY=warning:error 形式です: {it}")
        key, val = it.split("=", 1)
        key = key.strip()
        if key not in DEFAULT_THRESHOLDS:
            raise ValueError(f"未知のしきい値キー: {key}（{sorted(DEFAULT_THRESHOLDS)}）")
        base = DEFAULT_THRESHOLDS[key]
        if not isinstance(base, dict):
            out[key] = float(val)
        elif "info" in base and "warning" not in base:
            out[key] = {"info": float(val)}
        else:
            w, e = val.split(":", 1)
            out[key] = {"warning": float(w), "error": float(e)}
    return out


# ---------------------------------------------------------------------------
# 指標ヘルパー
# ---------------------------------------------------------------------------
def _severity(value: float, thr: dict) -> str | None:
    if "error" in thr and value > thr["error"]:
        return "error"
    if "warning" in thr and value > thr["warning"]:
        return "warning"
    if "info" in thr and value > thr["info"]:
        return "info"
    return None


def _ang_vel(q0, q1) -> np.ndarray:
    """q0→q1 のワールド角速度ベクトル（度/ステップ）。"""
    return np.degrees(q_log_vec(q_mul(q1, q_conj(q0))))


def _frame_grid(clip, fps: float) -> np.ndarray:
    n = max(1, int(round(clip.duration * fps)))
    kt = clip.key_times()
    if len(kt) == n + 1 and np.allclose(kt, np.arange(n + 1) / fps, atol=0.5 / fps):
        return kt.astype(np.float64)
    return np.minimum(np.arange(n + 1) / fps, clip.duration)


class _Ctx:
    def __init__(self, glb: Path, vpm: float, height_m: float, thresholds: dict):
        self.glb, self.vpm, self.h, self.thr = glb, vpm, height_m, thresholds
        self.findings: list[dict] = []

    def length_fields(self, vox: float) -> dict:
        m = vox / self.vpm
        return {"observed_vox": round(vox, 4), "observed_m": round(m, 6), "observed_h_ratio": round(m / self.h, 6) if self.h > 0 else None}

    def add(self, clip: str, metric: str, who: str, t: float | None, observed: float, thr_key: str, unit: str,
            severity: str, extra: dict | None = None):
        thr = self.thr[thr_key]
        rel = Path(self.glb)
        try:
            rel = rel.resolve().relative_to(ROOT)
        except ValueError:
            pass
        f = {
            "clip": clip, "metric": metric, "bone_or_pair": who,
            "time_s": None if t is None else round(float(t), 5),
            "frame": None if t is None else round(float(t) * FPS, 3),
            "observed": round(float(observed), 4),
            "threshold": thr.get(severity, thr.get("warning", thr.get("info"))) if isinstance(thr, dict) else thr,
            "unit": unit, "severity": severity,
            "repro_cmd": f".\\.venv\\Scripts\\python.exe scripts\\audit_animation.py --glb {rel} --clips {clip} --vox-per-meter {self.vpm:g}",
        }
        if unit == "vox":
            f.update(self.length_fields(float(observed)))
        if extra:
            f.update(extra)
        self.findings.append(f)


# ---------------------------------------------------------------------------
# 監査本体
# ---------------------------------------------------------------------------
def audit_glb(
    glb: Path | str,
    *,
    clips: list[str] | None = None,
    vox_per_meter: float = 70.0,
    contacts: dict | None = None,
    airborne_clips: list[str] | tuple = (),
    allow_collision_pairs: list[tuple[str, str]] | tuple = (),
    adjacent_depth: int = 2,
    grip_depth: int = 3,
    fps: float = FPS,
    thresholds: dict | None = None,
    accessory_bones: list[str] | tuple = (),
    accessory_regex: str | None = None,
) -> dict:
    t_start = time.perf_counter()
    glb = Path(glb)
    thr = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    contacts = contacts or {}
    rig = load_rig(glb)
    vpm = float(vox_per_meter)
    unverified: list[str] = []
    est = estimate_vox_per_meter(rig.positions)
    if est is not None and abs(est - vpm) > 1e-6:
        unverified.append(f"vox_per_meter: 頂点格子からの推定値 {est:g} が指定値 {vpm:g} と一致しません（vox 換算値は指定値基準）")
    recon = reconstruct_bone_voxels(rig, vpm)
    if recon.method != "grid_solid":
        unverified.append(f"self_collision/weapon_overlap: {recon.note}（セル数は近似）")
    elif recon.note:
        unverified.append(f"voxel_reconstruction: {recon.note}")

    P = rig.positions
    height_m = float(P[:, 1].max() - P[:, 1].min()) if len(P) else 0.0
    ctx = _Ctx(glb, vpm, height_m, thr)
    cls = classify_bones(rig, recon.points, contacts.get("feet"))
    jname = cls["names"]
    name_to_j = {v: k for k, v in jname.items()}
    feet = cls["feet"]
    acc_rx = re.compile(accessory_regex) if accessory_regex else None
    acc_set = frozenset(accessory_bones or ())
    role = {j: collision_role(n, acc_rx, acc_set) for j, n in jname.items()}
    feet_names = [jname[j] for j in sorted(feet["L"] + feet["R"])]
    if not feet["L"] or not feet["R"]:
        unverified.append("both_feet_airborne/ground(foot): 左右の足ボーンを検出できません（--contacts の feet で明示可能）")
    if not cls["weapons"]:
        unverified.append("weapon_body_overlap/weapon_ground: 武器ボーンが見つからないため未検査")

    dj = rig.dominant_joint()
    vert_groups = {int(j): np.flatnonzero(dj == j) for j in np.unique(dj)}
    foot_l_v = np.concatenate([vert_groups.get(j, np.zeros(0, int)) for j in feet["L"]]) if feet["L"] else None
    foot_r_v = np.concatenate([vert_groups.get(j, np.zeros(0, int)) for j in feet["R"]]) if feet["R"] else None
    weapon_v = np.concatenate([vert_groups.get(j, np.zeros(0, int)) for j in cls["weapons"]]) if cls["weapons"] else None

    dist = _graph_distance(rig)
    allow = {frozenset(p) for p in allow_collision_pairs}
    # 握りペア: 武器とその祖先ジョイント（手・前腕・上腕 = grip_depth 段まで）は既定で干渉検査から除外
    grip_pairs = []
    for wj in cls["weapons"]:
        n = rig.joints[wj]
        for _ in range(grip_depth):
            n = joint_parent(rig, n)
            if n < 0:
                break
            grip_pairs.append((jname[wj], rig.names[n]))
            allow.add(frozenset((jname[wj], rig.names[n])))
    geo_joints = sorted(j for j, p in recon.points.items() if len(p))
    pair_ok: set[tuple[int, int]] = set()
    for a in geo_joints:
        for b in geo_joints:
            if a < b and dist.get((rig.joints[a], rig.joints[b]), 99) > adjacent_depth \
                    and frozenset((jname[a], jname[b])) not in allow:
                pair_ok.add((a, b))
    jparent = {j: (rig.joint_of_node.get(joint_parent(rig, n), -1)) for j, n in enumerate(rig.joints)}

    selected = [c for c in rig.clips if not clips or c.name in clips]
    missing = [c for c in (clips or []) if rig.clip_by_name(c) is None]
    if missing:
        raise ValueError(f"未知のクリップ名: {missing}（利用可能: {[c.name for c in rig.clips]}）")

    per_clip: dict[str, dict] = {}
    W_rest = pose_world(rig, None, 0.0)
    rest_len = {j: float(np.linalg.norm(W_rest[n, :3, 3] - W_rest[rig.joints[jparent[j]], :3, 3]))
                for j, n in enumerate(rig.joints) if jparent[j] >= 0}

    for clip in selected:
        cname = clip.name
        loop = clip.loop if clip.loop is not None else (cname in LOOP_NAME_HINTS)
        if clip.loop is None:
            unverified.append(f"{cname}: extras.loop が無いため名前から loop={loop} と推定")
        airborne = cname in airborne_clips
        grid = _frame_grid(clip, fps)
        nG = len(grid)
        Ws = [pose_world(rig, clip, float(t)) for t in grid]
        Qw = np.array([[world_rotation_q(W, n) for n in rig.joints] for W in Ws])  # (nG, J, 4)
        step = np.zeros((max(0, nG - 1), len(rig.joints)))
        for f in range(nG - 1):
            for j in range(len(rig.joints)):
                step[f, j] = q_angle_deg(Qw[f, j], Qw[f + 1, j])
        step_max = step.max(axis=1) if len(step) else np.zeros(0)

        # 追加サンプル（高速度区間・ピーク付近）
        extra_t = []
        if len(step_max):
            fast = set(np.flatnonzero(step_max >= thr["extra_sample_deg_per_frame"]).tolist())
            fast.add(int(np.argmax(step_max)))
            for f in sorted(fast):
                for a in (0.25, 0.5, 0.75):
                    extra_t.append(float(grid[f] + (grid[f + 1] - grid[f]) * a))
        dense_t = np.array(sorted(set(grid.tolist()) | set(extra_t)))
        is_grid = np.isin(dense_t, grid)

        # 姿勢化サンプル評価
        rows = []
        W_cache = {float(t): W for t, W in zip(grid, Ws)}
        for t in dense_t:
            W = W_cache.get(float(t))
            if W is None:
                W = pose_world(rig, clip, float(t))
            SK = skin_matrices(rig, W)
            V = np.zeros_like(P)
            for j, idx in vert_groups.items():
                V[idx] = transform_points(SK[j], P[idx])
            row = {"t": float(t), "min_y": float(V[:, 1].min())}
            row["foot_l"] = float(V[foot_l_v, 1].min()) if foot_l_v is not None and len(foot_l_v) else None
            row["foot_r"] = float(V[foot_r_v, 1].min()) if foot_r_v is not None and len(foot_r_v) else None
            row["weapon"] = float(V[weapon_v, 1].min()) if weapon_v is not None and len(weapon_v) else None
            cells = {}
            pcells = {}
            for j in geo_joints:
                gp = transform_points(SK[j], recon.points[j]) * vpm - recon.frac
                k = cell_keys(gp)
                pcells[j] = k
                cells[j] = np.unique(k)
            if cls["weapons"] and cls["core"]:
                core_cells = np.unique(np.concatenate([cells[j] for j in cls["core"]]))
                wk = np.concatenate([pcells[j] for j in cls["weapons"]])
                row["weapon_core"] = int(np.isin(wk, core_cells).sum())
            else:
                row["weapon_core"] = 0
            row["pairs"] = _pair_overlaps(cells, pair_ok)
            rows.append(row)

        g_rows = [r for r, g in zip(rows, is_grid) if g]
        stats: dict = {"frames": nG - 1, "duration_s": round(clip.duration, 6), "loop": loop,
                       "samples_grid": nG, "samples_extra": int((~is_grid).sum())}

        # --- 接地・浮き ---
        def foot_min(r):
            vals = [v for v in (r["foot_l"], r["foot_r"]) if v is not None]
            return min(vals) if vals else None

        if feet["L"] or feet["R"]:
            fm_grid = [foot_min(r) * vpm for r in g_rows]
            stats["lowest_foot_y_vox"] = round(min(fm_grid), 3)
            stats["max_lowest_foot_y_vox"] = round(max(fm_grid), 3)
            fm_dense = [(foot_min(r) * vpm, r["t"]) for r in rows]
            lo, lo_t = min(fm_dense)
            stats["lowest_foot_y_vox_dense"] = round(lo, 3)
            sev = _severity(-lo, thr["ground_penetration_vox"])
            if sev:
                ctx.add(cname, "ground_penetration", "feet", lo_t, -lo, "ground_penetration_vox", "vox", sev,
                        {"detail": "足の最下点が接地面 Y=0 より下"})
            if feet["L"] and feet["R"] and not airborne:
                hi, hi_t = max(fm_dense)
                sev = _severity(hi, thr["both_feet_airborne_vox"])
                if sev:
                    ctx.add(cname, "both_feet_airborne", feet_label(feet_names), hi_t, hi, "both_feet_airborne_vox", "vox", sev,
                            {"detail": "非 airborne クリップで全ての足が同時に浮いている（最も低い足の高さ）",
                             "feet": feet_names})
        body_lo, body_t = min((r["min_y"] * vpm, r["t"]) for r in rows)
        stats["lowest_body_y_vox"] = round(body_lo, 3)
        sev = _severity(-body_lo, thr["ground_penetration_vox"])
        if sev:
            ctx.add(cname, "ground_penetration", "body", body_t, -body_lo, "ground_penetration_vox", "vox", sev,
                    {"detail": "全身の最下点が接地面より下"})
        if weapon_v is not None:
            w_lo, w_t = min((r["weapon"] * vpm, r["t"]) for r in rows)
            stats["lowest_weapon_y_vox"] = round(w_lo, 3)
            sev = _severity(-w_lo, thr["weapon_ground_penetration_vox"])
            if sev:
                ctx.add(cname, "ground_penetration", "+".join(jname[j] for j in cls["weapons"]), w_t, -w_lo,
                        "weapon_ground_penetration_vox", "vox", sev, {"detail": "武器が床を突き抜けている"})

        # --- 回転スパイク（24fps 格子 deg/frame ＋ 追加サンプル込み deg/s） ---
        if len(step):
            fi, ji = np.unravel_index(int(np.argmax(step)), step.shape)
            stats["max_world_rot_deg_per_frame"] = round(float(step[fi, ji]), 3)
            stats["fastest_bone"] = f"{jname[int(ji)]}@f{int(fi) + 1}"
            rot_nodes = {ch.node for ch in clip.channels if ch.path == "rotation"}
            for j in range(len(rig.joints)):
                # 自前の回転チャンネルを持たない子ボーンは親の回転を継承するだけなので重複報告しない
                if rig.joints[j] not in rot_nodes and jparent[j] >= 0:
                    continue
                f = int(np.argmax(step[:, j]))
                sev = _severity(float(step[f, j]), thr["rotation_deg_per_frame"])
                if sev:
                    ctx.add(cname, "rotation_spike", jname[j], grid[f + 1], float(step[f, j]), "rotation_deg_per_frame",
                            "deg/frame", sev, {"observed_deg_per_s": round(float(step[f, j]) / float(grid[f + 1] - grid[f]), 2)})
        else:
            stats["max_world_rot_deg_per_frame"] = 0.0
        dps = 0.0
        if len(dense_t) > 1:
            Qd = {float(t): Qw[i] for i, t in enumerate(grid)}
            prev_q, prev_t = None, None
            for t in dense_t:
                q = Qd.get(float(t))
                if q is None:
                    W = pose_world(rig, clip, float(t))
                    q = np.array([world_rotation_q(W, n) for n in rig.joints])
                if prev_q is not None and t > prev_t:
                    a = max(q_angle_deg(prev_q[j], q[j]) for j in range(len(rig.joints)))
                    dps = max(dps, a / (t - prev_t))
                prev_q, prev_t = q, t
        stats["max_world_rot_deg_per_s"] = round(dps, 2)
        # 生キーの q/-q 符号反転（補間経路の曖昧さ）
        for ch in clip.channels:
            if ch.path != "rotation" or ch.interpolation == "CUBICSPLINE" or len(ch.values) < 2:
                continue
            d = np.einsum("ij,ij->i", ch.values[1:], ch.values[:-1])
            nflip = int((d < 0).sum())
            if nflip:
                first = int(np.flatnonzero(d < 0)[0]) + 1
                ctx.add(cname, "quat_sign_flip", rig.names[ch.node], ch.times[first], nflip, "snap_deg_per_frame",
                        "count", "info", {"threshold": 0, "detail": "隣接キーの内積が負（最短経路補間なら姿勢は同一）"})

        # --- スナップ（急変遷移のフレーム数） ---
        snaps = []
        if len(step_max):
            hot = step_max >= thr["snap_deg_per_frame"]["info"]
            f = 0
            while f < len(hot):
                if hot[f]:
                    g = f
                    while g + 1 < len(hot) and hot[g + 1]:
                        g += 1
                    j = int(np.argmax(step[f:g + 1].sum(axis=0)))
                    total = q_angle_deg(Qw[f, j], Qw[g + 1, j])
                    snaps.append({"start_frame": f, "end_frame": g + 1, "frames": g - f + 1, "bone": jname[j],
                                  "total_deg": round(total, 2)})
                    if g - f + 1 <= 1 and total >= thr["snap_total_deg"]["info"]:
                        ctx.add(cname, "snap_duration", jname[j], grid[g + 1], g - f + 1, "snap_deg_per_frame", "frames", "info",
                                {"total_deg": round(total, 2), "threshold": 1,
                                 "detail": f"{total:.0f}° の遷移が 1 フレームで完了（意図したスミアでなければ要確認）"})
                    f = g + 1
                else:
                    f += 1
        stats["snaps"] = snaps

        # --- ループ継ぎ目 ---
        if loop and nG >= 3:
            stats["loop_seam"] = _loop_seam(ctx, cname, rig, Ws, Qw, step_max, grid, jname, vpm)

        # --- 骨長不変 ---
        tr_nodes = {ch.node for ch in clip.channels if ch.path in ("translation", "scale")}
        drift_max, drift_who, drift_t, allowed = 0.0, "", 0.0, {}
        for j, n in enumerate(rig.joints):
            pj = jparent[j]
            if pj < 0:
                continue
            pn = rig.joints[pj]
            d = np.array([np.linalg.norm(W[n, :3, 3] - W[pn, :3, 3]) for W in Ws])
            drift = np.abs(d - rest_len[j]) * vpm
            f = int(np.argmax(drift))
            who = f"{jname[pj]}->{jname[j]}"
            if n in tr_nodes or pn in tr_nodes:
                allowed[who] = round(float(drift[f]), 3)
                continue
            if drift[f] > drift_max:
                drift_max, drift_who, drift_t = float(drift[f]), who, float(grid[f])
            sev = _severity(float(drift[f]), thr["bone_length_drift_vox"])
            if sev:
                ctx.add(cname, "bone_length_invariance", who, grid[f], float(drift[f]), "bone_length_drift_vox", "vox", sev)
        stats["max_bone_length_drift_vox"] = round(drift_max, 4)
        stats["bone_length_drift_allowed_tr"] = allowed

        # --- 自己干渉・武器干渉 ---
        stats["max_weapon_body_overlap_cells"] = max((r["weapon_core"] for r in g_rows), default=0)
        w_best = max(rows, key=lambda r: r["weapon_core"])
        stats["max_weapon_body_overlap_cells_dense"] = w_best["weapon_core"]
        if cls["weapons"]:
            sev = _severity(w_best["weapon_core"], thr["weapon_body_overlap_cells"])
            if sev:
                ctx.add(cname, "self_collision", "+".join(jname[j] for j in cls["weapons"]) + "|body_core", w_best["t"],
                        w_best["weapon_core"], "weapon_body_overlap_cells", "cells", sev,
                        {"detail": "武器ボクセルが胴/頭/髪/脚セルへ貫通（build_ibuki_v2 の FK 姿勢ゲートと同定義）",
                         "core_bones": [jname[j] for j in cls["core"]]})
        pair_max: dict[tuple[int, int], tuple[int, float]] = {}
        for r in rows:
            for pr, c in r["pairs"].items():
                if c > pair_max.get(pr, (0, 0.0))[0]:
                    pair_max[pr] = (c, r["t"])
        stats["self_collision_pairs"] = {f"{jname[a]}|{jname[b]}": c for (a, b), (c, _) in sorted(pair_max.items(), key=lambda x: -x[1][0])}
        for (a, b), (c, t) in pair_max.items():
            prole = "accessory" if "accessory" in (role[a], role[b]) else "core"
            tkey = "self_collision_cells_accessory" if prole == "accessory" else "self_collision_cells"
            sev = _severity(c, thr[tkey])
            if sev:
                ctx.add(cname, "self_collision", f"{jname[a]}|{jname[b]}", t, c, tkey, "cells", sev,
                        {"collision_role": prole, "threshold_key": tkey})

        # --- 足滑り（明示された接地区間・ワールド座標） ---
        cl_contacts = (contacts.get("clips") or {}).get(cname)
        if cl_contacts:
            slips = []
            for cdef in cl_contacts:
                j = name_to_j.get(cdef["bone"])
                if j is None:
                    raise ValueError(f"contacts: 未知のボーン {cdef['bone']}")
                f0, f1 = int(cdef["start_frame"]), int(cdef["end_frame"])
                n = rig.joints[j]
                pts = np.array([Ws[f][n, :3, 3] for f in range(max(0, f0), min(nG - 1, f1) + 1)])
                xz = pts[:, [0, 2]]
                disp = np.linalg.norm(xz - xz[0], axis=1) * vpm
                spd = np.linalg.norm(np.diff(xz, axis=0), axis=1) * fps if len(xz) > 1 else np.zeros(1)
                k = int(np.argmax(disp))
                slips.append({"bone": cdef["bone"], "range": [f0, f1], "max_disp_vox": round(float(disp[k]), 3),
                              "max_speed_m_per_s": round(float(spd.max()), 4)})
                sev = _severity(float(disp[k]), thr["foot_slip_vox"])
                if sev:
                    ctx.add(cname, "foot_slip", cdef["bone"], grid[max(0, f0) + k], float(disp[k]), "foot_slip_vox", "vox", sev,
                            {"max_speed_m_per_s": round(float(spd.max()), 4), "contact_range": [f0, f1]})
            stats["foot_slip"] = slips
        # --- ホールドドリフト（明示区間＋自動検出） ---
        holds = []
        for f0, f1 in ((contacts.get("holds") or {}).get(cname) or []):
            f0, f1 = max(0, int(f0)), min(nG - 1, int(f1))
            dev = np.array([[q_angle_deg(Qw[f0, j], Qw[f, j]) for j in range(len(rig.joints))] for f in range(f0, f1 + 1)])
            f, j = np.unravel_index(int(np.argmax(dev)), dev.shape)
            holds.append({"range": [f0, f1], "explicit": True, "max_drift_deg": round(float(dev[f, j]), 3), "bone": jname[int(j)]})
            sev = _severity(float(dev[f, j]), thr["hold_drift_deg"])
            if sev:
                ctx.add(cname, "hold_drift", jname[int(j)], grid[f0 + f], float(dev[f, j]), "hold_drift_deg", "deg", sev,
                        {"hold_range": [f0, f1]})
        if len(step_max):
            still = step_max < 1.0
            f = 0
            while f < len(still):
                if still[f]:
                    g = f
                    while g + 1 < len(still) and still[g + 1]:
                        g += 1
                    if g - f + 1 >= 4:
                        dev = np.array([max(q_angle_deg(Qw[f, j], Qw[k, j]) for j in range(len(rig.joints))) for k in range(f, g + 2)])
                        k = int(np.argmax(dev))
                        holds.append({"range": [f, g + 1], "explicit": False, "max_drift_deg": round(float(dev[k]), 3)})
                        sev = _severity(float(dev[k]), thr["auto_hold_drift_deg"])
                        if sev:
                            ctx.add(cname, "hold_drift", "auto_hold", grid[f + k], float(dev[k]), "auto_hold_drift_deg", "deg", sev,
                                    {"hold_range": [f, g + 1], "detail": "1°/frame 未満の静止区間で累積ドリフト"})
                    f = g + 1
                else:
                    f += 1
        stats["holds"] = holds
        per_clip[cname] = stats

    if not contacts.get("clips"):
        unverified.append("foot_slip: --contacts で接地区間が指定されていないため未検証（root-local の接地推定は行わない）")
    if not contacts.get("holds"):
        unverified.append("hold_drift: 明示ホールド区間なし（自動検出の静止区間のみ info で報告）")

    sev_order = {"error": 0, "warning": 1, "info": 2}
    ctx.findings.sort(key=lambda f: (sev_order[f["severity"]], f["clip"], f["metric"], -abs(f["observed"])))
    counts = {s: sum(1 for f in ctx.findings if f["severity"] == s) for s in sev_order}
    by_metric: dict[str, int] = {}
    for f in ctx.findings:
        if f["severity"] != "info":
            by_metric[f["metric"]] = by_metric.get(f["metric"], 0) + 1
    return {
        "schema": "pixel-to-voxel-pipeline/anim-audit-v1",
        "auditor_version": "v1.5",
        "glb": str(glb),
        "rig_revision": rig.sha256,
        "model_height_m": round(height_m, 6),
        "vox_per_meter": vpm,
        "vox_per_meter_estimated": est,
        "voxel_method": recon.method,
        "fps": fps,
        "bone_roles": {"weapons": [jname[j] for j in cls["weapons"]], "accessories": [jname[j] for j in cls["accessories"]],
                       "weapon_core": [jname[j] for j in cls["core"]],
                       "feet": {s: [jname[j] for j in v] for s, v in feet.items()},
                       "collision_accessory": [jname[j] for j in sorted(jname) if role[j] == "accessory"],
                       "collision_adjacent_depth": adjacent_depth,
                       "grip_pairs_allowed": [f"{a}|{b}" for a, b in grip_pairs]},
        "thresholds": thr,
        "summary": {"clips": [c.name for c in selected], "errors": counts["error"], "warnings": counts["warning"],
                    "infos": counts["info"], "non_info_by_metric": by_metric, "pass": counts["error"] == 0,
                    "elapsed_s": round(time.perf_counter() - t_start, 2)},
        "per_clip_stats": per_clip,
        "findings": ctx.findings,
        "unverified": unverified,
    }


def _pair_overlaps(cells: dict[int, np.ndarray], pair_ok: set[tuple[int, int]]) -> dict[tuple[int, int], int]:
    """ボーン間で共有する 1 vox セル数（対象ペアのみ）。"""
    if not cells:
        return {}
    keys = np.concatenate([c for c in cells.values()])
    ids = np.concatenate([np.full(len(c), j, dtype=np.int64) for j, c in cells.items()])
    order = np.argsort(keys, kind="stable")
    ks, js = keys[order], ids[order]
    dup = np.flatnonzero(ks[1:] == ks[:-1])
    if len(dup) == 0:
        return {}
    out: dict[tuple[int, int], int] = {}
    starts = np.unique(np.concatenate([dup, dup + 1]))
    # 同一セルを共有するボーン集合ごとにペア計上
    grp_start = None
    prev_key = None
    members: list[int] = []
    for i in starts:
        k = ks[i]
        if k != prev_key:
            if len(members) > 1:
                _count_pairs(members, pair_ok, out)
            members = [int(js[i])]
            prev_key = k
        else:
            members.append(int(js[i]))
    if len(members) > 1:
        _count_pairs(members, pair_ok, out)
    del grp_start
    return out


def _count_pairs(members: list[int], pair_ok: set[tuple[int, int]], out: dict):
    ms = sorted(set(members))
    for x in range(len(ms)):
        for y in range(x + 1, len(ms)):
            pr = (ms[x], ms[y])
            if pr in pair_ok:
                out[pr] = out.get(pr, 0) + 1


def _loop_seam(ctx: _Ctx, cname: str, rig: Rig, Ws, Qw, step_max, grid, jname, vpm) -> dict:
    """ループ継ぎ目。端点が閉じている（最終=先頭）か開いている（最終→先頭が 1 ステップ）かを分類して評価する。"""
    thr = ctx.thr
    nJ = len(rig.joints)
    med_step = float(np.median(step_max)) if len(step_max) else 0.0
    gap = max(q_angle_deg(Qw[0, j], Qw[-1, j]) for j in range(nJ))
    pos = np.array([[W[n, :3, 3] for n in rig.joints] for W in (Ws[0], Ws[-1], Ws[1], Ws[-2])])
    closed = gap <= max(0.5, 0.25 * med_step)
    w_start = np.array([_ang_vel(Qw[0, j], Qw[1, j]) for j in range(nJ)])
    w_end = np.array([_ang_vel(Qw[-2, j], Qw[-1, j]) for j in range(nJ)])
    if closed:
        jump = np.linalg.norm(w_end - w_start, axis=1)
        pos_gap = float(np.max(np.linalg.norm(pos[1] - pos[0], axis=1))) * vpm
        pose_gap = gap
    else:
        w_wrap = np.array([_ang_vel(Qw[-1, j], Qw[0, j]) for j in range(nJ)])
        jump = np.maximum(np.linalg.norm(w_wrap - w_end, axis=1), np.linalg.norm(w_start - w_wrap, axis=1))
        # 開いた端点: 折り返し 1 ステップの移動量を、隣接ステップの移動量との差で評価
        wrap_step = np.linalg.norm(pos[0] - pos[1], axis=1)
        neigh = np.maximum(np.linalg.norm(pos[1] - pos[3], axis=1), np.linalg.norm(pos[2] - pos[0], axis=1))
        pos_gap = float(np.max(np.maximum(wrap_step - neigh, 0.0))) * vpm
        pose_gap = max(0.0, gap - max(float(step_max[0]), float(step_max[-1])) if len(step_max) else gap)
    jmax = int(np.argmax(jump))
    res = {"endpoint_convention": "closed" if closed else "open", "endpoint_gap_deg": round(gap, 3),
           "median_step_deg": round(med_step, 3), "pose_gap_deg": round(pose_gap, 3), "pos_gap_vox": round(pos_gap, 3),
           "velocity_jump_deg_per_frame": round(float(jump[jmax]), 3), "velocity_jump_bone": jname[jmax]}
    t_end = float(grid[-1])
    sev = _severity(pose_gap, thr["loop_pose_gap_deg"])
    if sev:
        ctx.add(cname, "loop_seam", "pose", t_end, pose_gap, "loop_pose_gap_deg", "deg", sev, {"detail": res})
    sev = _severity(pos_gap, thr["loop_pos_gap_vox"])
    if sev:
        ctx.add(cname, "loop_seam", "position", t_end, pos_gap, "loop_pos_gap_vox", "vox", sev, {"detail": res})
    sev = _severity(float(jump[jmax]), thr["loop_velocity_jump_deg_per_frame"])
    if sev:
        ctx.add(cname, "loop_seam", jname[jmax], t_end, float(jump[jmax]), "loop_velocity_jump_deg_per_frame", "deg/frame", sev,
                {"detail": res})
    return res


# ---------------------------------------------------------------------------
# 接地区間の雛形（--suggest-contacts）: 監査本体とは独立。推定値で foot_slip を自動判定しない
# ---------------------------------------------------------------------------
def contact_ranges(height_vox_series, speed_vox_per_frame, *, height_vox: float = 0.5,
                   max_speed_vox_per_frame: float | None = None, min_frames: int = 2) -> list[tuple[int, int]]:
    """高さ <= height_vox（かつ速度 <= max_speed）の連続フレーム区間 [(start, end)]（両端含む・min_frames 以上）。"""
    h = np.asarray(height_vox_series, dtype=float)
    mask = h <= height_vox
    if speed_vox_per_frame is not None and max_speed_vox_per_frame is not None:
        mask &= np.asarray(speed_vox_per_frame, dtype=float) <= max_speed_vox_per_frame
    out, f = [], 0
    while f < len(mask):
        if mask[f]:
            g = f
            while g + 1 < len(mask) and mask[g + 1]:
                g += 1
            if g - f + 1 >= min_frames:
                out.append((int(f), int(g)))
            f = g + 1
        else:
            f += 1
    return out


def suggest_contacts(
    glb: Path | str,
    *,
    clips: list[str] | None = None,
    vox_per_meter: float = 70.0,
    feet: list[str] | None = None,
    height_vox: float = 0.5,
    max_speed_vox_per_frame: float | None = 2.0,
    min_frames: int = 2,
    fps: float = FPS,
) -> dict:
    """足ボーンごとの接地高さと水平速度から --contacts 互換の雛形 dict を作る（status=unverified_suggestion）。

    監査（audit_glb）には一切渡さない。採用する場合は人が区間を確認してから --contacts に明示指定する。
    """
    glb = Path(glb)
    rig = load_rig(glb)
    vpm = float(vox_per_meter)
    P = rig.positions
    dj = rig.dominant_joint()
    groups = {int(j): np.flatnonzero(dj == j) for j in np.unique(dj)}
    cls = classify_bones(rig, {j: groups.get(j, np.zeros(0, int)) for j in range(len(rig.joints))}, feet)
    jname = cls["names"]
    foot_js = sorted(cls["feet"]["L"] + cls["feet"]["R"])
    selected = [c for c in rig.clips if not clips or c.name in clips]
    missing = [c for c in (clips or []) if rig.clip_by_name(c) is None]
    if missing:
        raise ValueError(f"未知のクリップ名: {missing}（利用可能: {[c.name for c in rig.clips]}）")
    out_clips: dict[str, list[dict]] = {}
    for clip in selected:
        grid = _frame_grid(clip, fps)
        H = np.zeros((len(grid), len(foot_js)))
        XZ = np.zeros((len(grid), len(foot_js), 2))
        for f, t in enumerate(grid):
            SK = skin_matrices(rig, pose_world(rig, clip, float(t)))
            for k, j in enumerate(foot_js):
                V = transform_points(SK[j], P[groups.get(j, np.zeros(0, int))])
                if len(V):
                    H[f, k] = V[:, 1].min() * vpm
                    XZ[f, k] = V[:, [0, 2]].mean(axis=0)
        ranges = []
        for k, j in enumerate(foot_js):
            sp = np.linalg.norm(np.diff(XZ[:, k], axis=0), axis=1) * vpm
            speed = np.concatenate([sp[:1], sp]) if len(sp) else np.zeros(len(grid))
            for f0, f1 in contact_ranges(H[:, k], speed, height_vox=height_vox,
                                         max_speed_vox_per_frame=max_speed_vox_per_frame, min_frames=min_frames):
                ranges.append({"bone": jname[j], "start_frame": f0, "end_frame": f1,
                               "max_height_vox": round(float(H[f0:f1 + 1, k].max()), 4),
                               "max_speed_vox_per_frame": round(float(speed[f0:f1 + 1].max()), 4)})
        out_clips[clip.name] = ranges
    return {
        "schema": CONTACT_SUGGEST_SCHEMA,
        "status": "unverified_suggestion",
        "note": "推定された接地区間の雛形です。監査は自動採用しません。人が確認・修正してから --contacts に渡してください。",
        "glb": str(glb),
        "rig_revision": rig.sha256,
        "vox_per_meter": vpm,
        "params": {"height_vox": height_vox, "max_speed_vox_per_frame": max_speed_vox_per_frame,
                   "min_frames": min_frames, "fps": fps},
        "feet": [jname[j] for j in foot_js],
        "clips": out_clips,
    }


# ---------------------------------------------------------------------------
# Markdown レポート
# ---------------------------------------------------------------------------
def render_markdown(rep: dict) -> str:
    s = rep["summary"]
    lines = [
        f"# Animation audit: `{Path(rep['glb']).name}`",
        "",
        f"- rig_revision: `{rep['rig_revision']}`",
        f"- model_height_m: {rep['model_height_m']} / vox_per_meter: {rep['vox_per_meter']} (推定 {rep['vox_per_meter_estimated']}) / voxel_method: {rep['voxel_method']}",
        f"- 結果: **{'PASS' if s['pass'] else 'FAIL'}** — error {s['errors']} / warning {s['warnings']} / info {s['infos']}（{s['elapsed_s']} s）",
        "",
        "## クリップ別統計",
        "",
        "| clip | frames | loop | lowest foot (vox) | max lowest foot (vox) | max rot (deg/f) | max rot (deg/s) | weapon∩core (cells) | bone drift (vox) |",
        "|---|---:|:---:|---:|---:|---:|---:|---:|---:|",
    ]
    for c, st in rep["per_clip_stats"].items():
        lines.append(
            f"| {c} | {st['frames']} | {'✓' if st['loop'] else ''} | {st.get('lowest_foot_y_vox', '-')} | {st.get('max_lowest_foot_y_vox', '-')} | "
            f"{st.get('max_world_rot_deg_per_frame', '-')} | {st.get('max_world_rot_deg_per_s', '-')} | "
            f"{st.get('max_weapon_body_overlap_cells', '-')} | {st.get('max_bone_length_drift_vox', '-')} |")
    lines += ["", "## Findings（error / warning）", ""]
    nz = [f for f in rep["findings"] if f["severity"] != "info"]
    if not nz:
        lines.append("なし")
    else:
        lines += ["| severity | clip | metric | bone/pair | frame | observed | threshold | unit |", "|---|---|---|---|---:|---:|---:|---|"]
        for f in nz:
            lines.append(f"| {f['severity']} | {f['clip']} | {f['metric']} | {f['bone_or_pair']} | {f['frame']} | {f['observed']} | {f['threshold']} | {f['unit']} |")
    infos = [f for f in rep["findings"] if f["severity"] == "info"]
    if infos:
        lines += ["", f"<details><summary>info {len(infos)} 件</summary>", ""]
        for f in infos:
            lines.append(f"- {f['clip']} / {f['metric']} / {f['bone_or_pair']} @f{f['frame']}: {f['observed']} {f['unit']}")
        lines += ["", "</details>"]
    lines += ["", "## 未検証項目", ""] + [f"- {u}" for u in rep["unverified"]]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glb", required=True)
    ap.add_argument("--clips", default=None, help="カンマ区切り（省略時は全クリップ）")
    ap.add_argument("--vox-per-meter", type=float, default=70.0)
    ap.add_argument("--contacts", default=None, help="接地区間・ホールド区間・足ボーン指定 JSON")
    ap.add_argument("--airborne-clips", default="", help="両足浮きを許可するクリップ（カンマ区切り）")
    ap.add_argument("--allow-collision-pairs", default="", help="干渉を許可するボーン対 A:B（カンマ区切り）")
    ap.add_argument("--adjacent-depth", type=int, default=2, help="この関節距離以内のボーン対は干渉検査から除外")
    ap.add_argument("--grip-depth", type=int, default=3, help="武器と祖先ジョイント何段までを握りペアとして除外するか（0 で無効）")
    ap.add_argument("--out-json", default=None)
    ap.add_argument("--out-md", default=None)
    ap.add_argument("--fail-on", choices=("error", "warning", "never"), default="never",
                    help="指定 severity 以上の finding があれば終了コード 1")
    ap.add_argument("--threshold", action="append", default=[], help="しきい値上書き KEY=warning:error（複数可）")
    ap.add_argument("--accessory-bones", default="", help="self_collision で accessory 扱いにする追加ボーン（カンマ区切り）")
    ap.add_argument("--accessory-regex", default=None, help="accessory 判定の正規表現（既定の髪/マント/鞘/尻尾等を置換）")
    ap.add_argument("--suggest-contacts", default=None,
                    help="接地区間の雛形 JSON の出力先（監査には使わない。確認後に --contacts へ渡す）")
    ap.add_argument("--suggest-height-vox", type=float, default=0.5)
    ap.add_argument("--suggest-max-speed", type=float, default=2.0, help="接地とみなす最大水平速度 vox/frame（負値で無効）")
    args = ap.parse_args()
    contacts = json.loads(Path(args.contacts).read_text(encoding="utf-8")) if args.contacts else None
    pairs = [tuple(p.split(":", 1)) for p in args.allow_collision_pairs.split(",") if ":" in p]
    rep = audit_glb(
        Path(args.glb),
        clips=[c for c in args.clips.split(",") if c] if args.clips else None,
        vox_per_meter=args.vox_per_meter, contacts=contacts,
        airborne_clips=[c for c in args.airborne_clips.split(",") if c], allow_collision_pairs=pairs,
        adjacent_depth=args.adjacent_depth, grip_depth=args.grip_depth,
        thresholds=parse_threshold_overrides(args.threshold),
        accessory_bones=[b for b in args.accessory_bones.split(",") if b], accessory_regex=args.accessory_regex,
    )
    if args.suggest_contacts:
        sug = suggest_contacts(Path(args.glb), clips=[c for c in args.clips.split(",") if c] if args.clips else None,
                               vox_per_meter=args.vox_per_meter, feet=(contacts or {}).get("feet"),
                               height_vox=args.suggest_height_vox,
                               max_speed_vox_per_frame=args.suggest_max_speed if args.suggest_max_speed >= 0 else None)
        Path(args.suggest_contacts).parent.mkdir(parents=True, exist_ok=True)
        Path(args.suggest_contacts).write_text(json.dumps(sug, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text = json.dumps(rep, ensure_ascii=False, indent=2, default=float) + "\n"
    if args.out_json:
        Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_json).write_text(text, encoding="utf-8")
    if args.out_md:
        Path(args.out_md).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_md).write_text(render_markdown(rep), encoding="utf-8")
    s = rep["summary"]
    print(json.dumps({"glb": rep["glb"], "summary": s, "per_clip": {c: {k: v for k, v in st.items() if not isinstance(v, (dict, list))}
                                                                       for c, st in rep["per_clip_stats"].items()}},
                     ensure_ascii=False, indent=1))
    if (args.fail_on == "error" and s["errors"]) or (args.fail_on == "warning" and (s["errors"] or s["warnings"])):
        sys.exit(1)


if __name__ == "__main__":
    main()
