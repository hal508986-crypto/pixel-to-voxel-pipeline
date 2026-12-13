"""L3 拡張: ボクセル体積の自己貫通（腕/武器→胴体・頭部）とスイング弧角を計測する。

- 2D 半開エッジ規則による厳密な閉ボクセル占有復元を正本実装として提供し、
  `research/combat_motion_core/glb_rig.py` からも同一関数を再利用する（共有対角線 XOR 欠落ゼロ）。
- 採用済み 3 素体（片手剣士 v2 / 武闘家 v3 / 両手槍兵 v2）および大剣スキル転移比較の厳密再実測に基づき、
  数値ゲート全通過でも見逃されやすい「腕→胸めり込み」「武器→胴体・頭貫通」「振り技の浅い弧角」を
  Shadow Mode 指標として検出する。
- Spine / Head や腕ボーンを持たない非人型リグでは安全にスキップする。
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .schema import Finding

L = "L3"
ARM_BONES = ("UpperArm_L", "Forearm_L", "Hand_L", "UpperArm_R", "Forearm_R", "Hand_R")
TORSO_TARGETS = ("Spine", "Head")
SHOULDER_EXCL_VOX = 7.0  # 肩ソケット近傍（バインド空間ピボットから 7 vox 以内）の接触は構造上不可避として除外
MAX_VOXEL_GRID_EXTENT = 256  # 異常メッシュのメモリ爆発防止上限

_HEAVY_WORDS = ("heavy",)
_SWING_WORDS = ("slash", "sweep", "swing", "cleave")
_THRUST_WORDS = ("thrust", "lunge", "poke", "jab")
_STRIKE_WORDS = ("punch", "palm", "uppercut", "kick", "strike")
_COMBO_WORDS = ("combo",)
_GUARD_WORDS = ("guard", "block")


def classify_action_kind(clip_name: str) -> str:
    """攻撃・演技種別を移動種別と独立して分類する（DashSlash / JumpSlash / Combo 等の取りこぼし防止）。"""
    n = clip_name.lower()
    if any(w in n for w in _GUARD_WORDS):
        return "guard"
    if any(w in n for w in _THRUST_WORDS):
        return "thrust"
    if any(w in n for w in _HEAVY_WORDS):
        return "heavy"
    if any(w in n for w in _SWING_WORDS):
        return "swing"
    if any(w in n for w in _COMBO_WORDS):
        return "combo"
    if any(w in n for w in _STRIKE_WORDS):
        return "strike"
    return "none"


def classify_swing_kind(clip_name: str) -> str:
    """振り弧下限評価の対象種別を返す（'heavy' / 'swing' / 'none'）。突き・防御・移動単体は 'none'。"""
    ak = classify_action_kind(clip_name)
    if ak == "heavy":
        return "heavy"
    if ak in ("swing", "combo"):
        return "swing"
    return "none"


def _point_in_tri_half_open(py: np.ndarray, pz: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """半開エッジ（+Z 方向レイ）による厳密な 2D 三角形内外判定。

    共有対角線上の点（2 三角形が辺を共有する場合）でも厳密にどちらか一方の三角形だけに含まれるため、
    四角形メッシュの対角線分割・頂点順序・回転に依存せず XOR 欠落がゼロになる。
    """
    inside = np.zeros(py.shape, dtype=bool)
    verts = (a, b, c)
    for i in range(3):
        y1, z1 = float(verts[i][0]), float(verts[i][1])
        y2, z2 = float(verts[(i + 1) % 3][0]), float(verts[(i + 1) % 3][1])
        if y1 == y2:
            continue
        cross_y = (y1 > py) != (y2 > py)
        if not np.any(cross_y):
            continue
        z_int = z1 + (py - y1) * ((z2 - z1) / (y2 - y1))
        inside ^= cross_y & (pz < z_int)
    return inside


def voxel_occupancy_for_joint(positions: np.ndarray, joints0: np.ndarray, indices: np.ndarray,
                              joint_idx: int, vox_per_meter: float,
                              max_extent: int = MAX_VOXEL_GRID_EXTENT) -> np.ndarray:
    """単一ボーンに剛体所属する閉ボクセル表面から、内部ボクセル中心座標 (N, 3) [m] を厳密復元する。"""
    if len(indices) == 0:
        return np.zeros((0, 3), dtype=np.float64)
    j0 = joints0[:, 0] if joints0.ndim == 2 else joints0
    tri = indices[j0[indices[:, 0]] == joint_idx]
    if len(tri) == 0:
        return np.zeros((0, 3), dtype=np.float64)
    pts = positions[tri]  # (n, 3, 3)
    n = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
    norms = np.linalg.norm(n, axis=1)
    valid = norms > 1e-12
    if not np.any(valid):
        return np.zeros((0, 3), dtype=np.float64)
    pts = pts[valid]
    n = n[valid] / norms[valid][:, None]

    # 直交 3 軸基底を抽出
    ax = [n[0]]
    for v in n:
        if all(abs(float(np.dot(v, a))) < 0.1 for a in ax):
            ax.append(v)
        if len(ax) == 3:
            break
    if len(ax) < 3:
        return np.zeros((0, 3), dtype=np.float64)

    B = np.array(ax, dtype=np.float64)
    B = B * np.sign(B[np.arange(3), np.argmax(np.abs(B), axis=1)])[:, None]
    B = B[np.argsort(np.argmax(np.abs(B), axis=1))]

    q = (pts @ B.T) * float(vox_per_meter)
    q0 = q.reshape(-1, 3).min(axis=0)
    q = np.round((q - q0) * 2.0) / 2.0
    lo = np.floor(q.reshape(-1, 3).min(axis=0))
    hi = np.ceil(q.reshape(-1, 3).max(axis=0))
    if np.any(hi - lo > max_extent):
        return np.zeros((0, 3), dtype=np.float64)

    xs = np.arange(lo[0] + 0.5, hi[0], 1.0)
    ys = np.arange(lo[1] + 0.5, hi[1], 1.0)
    zs = np.arange(lo[2] + 0.5, hi[2], 1.0)
    if len(xs) == 0 or len(ys) == 0 or len(zs) == 0:
        return np.zeros((0, 3), dtype=np.float64)

    occ = np.zeros((len(xs), len(ys), len(zs)), dtype=bool)
    xn = np.all(np.abs(q[:, :, 0] - q[:, :1, 0]) < 1e-6, axis=1)
    Y, Z = np.meshgrid(ys, zs, indexing="ij")
    for t in q[xn]:
        a, b, c = t[:, 1:]
        y0, y1 = float(t[:, 1].min()), float(t[:, 1].max())
        z0, z1 = float(t[:, 2].min()), float(t[:, 2].max())
        # 半開エッジ判定のため境界をわずかに含めて候補抽出
        iy = (ys >= y0 - 1e-6) & (ys <= y1 + 1e-6)
        iz = (zs >= z0 - 1e-6) & (zs <= z1 + 1e-6)
        if not iy.any() or not iz.any():
            continue
        inside = _point_in_tri_half_open(Y[np.ix_(iy, iz)], Z[np.ix_(iy, iz)], a, b, c)
        if not inside.any():
            continue
        ix = xs < t[0, 0]
        if not ix.any():
            continue
        sub = occ[np.ix_(ix, iy, iz)]
        sub ^= inside[None]
        occ[np.ix_(ix, iy, iz)] = sub

    X3, Y3, Z3 = np.meshgrid(xs, ys, zs, indexing="ij")
    centers = np.stack([X3[occ], Y3[occ], Z3[occ]], axis=1) + q0
    return (centers @ B) / float(vox_per_meter)


def _erode_depth_grid(pts: np.ndarray, vox_per_meter: float) -> tuple[np.ndarray, np.ndarray]:
    """ボクセル中心群から 6-近傍侵食による表面深度グリッド (lo, D) を構築する。"""
    c = np.round(pts * vox_per_meter - 0.5).astype(int)
    lo = c.min(axis=0) - 1
    G = np.zeros(tuple(c.max(axis=0) - lo + 2), dtype=np.int32)
    G[tuple((c - lo).T)] = 1
    D = G.copy()
    cur = G.astype(bool)
    while cur.any():
        e = cur.copy()
        for ax in range(3):
            for s in (1, -1):
                e &= np.roll(cur, s, ax)
        cur = e
        D[cur] += 1
    return lo, D


class BodyOccupancy:
    """gltf_rig_eval.Rig から人型貫通計測に必要なボーン占有と深度グリッドを保持する。"""

    def __init__(self, rig, vox_per_meter: float = 70.0):
        self.rig = rig
        self.vpm = float(vox_per_meter)
        self.name_to_node: dict[str, int] = {rig.names[n]: n for n in rig.joints if rig.names[n]}
        self.node_to_jidx: dict[int, int] = {n: i for i, n in enumerate(rig.joints)}
        self.occ: dict[str, np.ndarray] = {}
        self.grids: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self.arm_bones: list[str] = []
        self.has_weapon: bool = False
        self.wpn_axis_local: np.ndarray | None = None
        self.shoulder_pivots: dict[str, np.ndarray] = {}

        if not self._has_required_bones():
            return

        needed = [b for b in (*TORSO_TARGETS, *ARM_BONES, "Weapon_R") if b in self.name_to_node]
        pos = np.asarray(rig.positions, dtype=np.float64)
        j0 = np.asarray(rig.joints0, dtype=np.int64)
        idx = np.asarray(rig.triangles, dtype=np.int64).reshape(-1, 3)

        for name in needed:
            jidx = self.node_to_jidx[self.name_to_node[name]]
            pts = voxel_occupancy_for_joint(pos, j0, idx, jidx, self.vpm)
            self.occ[name] = pts
            if name in TORSO_TARGETS and len(pts) > 0:
                self.grids[name] = _erode_depth_grid(pts, self.vpm)
            if name.startswith("UpperArm"):
                piv = np.linalg.inv(rig.ibm[jidx])[:3, 3]
                self.shoulder_pivots[name] = piv

        self.arm_bones = [b for b in ARM_BONES if len(self.occ.get(b, [])) > 0]
        if "Weapon_R" in self.occ and len(self.occ["Weapon_R"]) > 0:
            self.has_weapon = True
            jidx = self.node_to_jidx[self.name_to_node["Weapon_R"]]
            ibm = rig.ibm[jidx]
            pts = self.occ["Weapon_R"]
            loc = (ibm[:3, :3] @ pts.T).T + ibm[:3, 3]
            centered = loc - loc.mean(axis=0)
            if len(centered) >= 3:
                _, _, vh = np.linalg.svd(centered, full_matrices=False)
                ax = vh[0].copy()
                if float(np.dot(loc.mean(axis=0), ax)) < 0:
                    ax = -ax
                norm = float(np.linalg.norm(ax))
                if norm > 1e-9:
                    self.wpn_axis_local = ax / norm

    def _has_required_bones(self) -> bool:
        return "Spine" in self.name_to_node and any(b in self.name_to_node for b in ARM_BONES)

    @property
    def ready(self) -> bool:
        return "Spine" in self.grids and bool(self.arm_bones)

    def intrude_vox(self, world_mats: dict[int, np.ndarray], part: str, target: str,
                    min_depth: int = 2) -> tuple[int, int]:
        """part のボクセルが target 内部（深度 >= min_depth）へ侵入しているボクセル数と最大深度を返す。"""
        if part not in self.occ or target not in self.grids:
            return 0, 0
        pts = self.occ[part]
        if len(pts) == 0:
            return 0, 0
        pn = self.name_to_node[part]
        tn = self.name_to_node[target]
        pj = self.node_to_jidx[pn]
        tj = self.node_to_jidx[tn]
        skin_p = world_mats[pn] @ self.rig.ibm[pj]
        skin_t = world_mats[tn] @ self.rig.ibm[tj]

        w = (skin_p[:3, :3] @ pts.T).T + skin_p[:3, 3]
        ti = np.linalg.inv(skin_t)
        b = (ti[:3, :3] @ w.T).T + ti[:3, 3]
        lo, D = self.grids[target]
        c = np.floor(b * self.vpm).astype(int) - lo
        ok = np.all((c >= 0) & (c < np.array(D.shape)), axis=1)
        if not np.any(ok):
            return 0, 0
        d = np.zeros(len(c), dtype=np.int32)
        d[ok] = D[tuple(c[ok].T)]
        if part.startswith("UpperArm") and target == "Spine" and part in self.shoulder_pivots:
            near = np.linalg.norm(pts - self.shoulder_pivots[part], axis=1) * self.vpm < SHOULDER_EXCL_VOX
            d[near] = 0
        return int((d >= min_depth).sum()), int(d.max())


def _select_active_limb_pair(body: BodyOccupancy, world_series: list[dict[int, np.ndarray]],
                             clip_name: str) -> tuple[int | None, int | None, str]:
    """素手クリップ向けに最も大きく動いている主動肢（右手/左手/右足/左足）を選択する。"""
    n = clip_name.lower()
    if "kick" in n:
        candidates = (("Thigh_R", "Foot_R"), ("Thigh_L", "Foot_L"))
    else:
        candidates = (("UpperArm_R", "Hand_R"), ("UpperArm_L", "Hand_L"))
    best_pair: tuple[int | None, int | None, str] = (None, None, "none")
    best_span = -1.0
    for root_name, tip_name in candidates:
        rn = body.name_to_node.get(root_name)
        tn = body.name_to_node.get(tip_name)
        if rn is None or tn is None:
            continue
        dirs = []
        for W in world_series:
            v = W[tn][:3, 3] - W[rn][:3, 3]
            nv = float(np.linalg.norm(v))
            if nv > 1e-6:
                dirs.append(v / nv)
        if len(dirs) >= 2:
            D = np.asarray(dirs, dtype=np.float64)
            span = float(math.degrees(math.acos(float(np.clip((D @ D.T).min(), -1.0, 1.0)))))
            if span > best_span:
                best_span = span
                best_pair = (rn, tn, tip_name)
    return best_pair


def evaluate_clip_penetration_and_arc(body: BodyOccupancy, world_series: list[dict[int, np.ndarray]],
                                      clip_name: str, fps: float = 24.0) -> dict[str, Any]:
    """サンプリング済みワールド行列列から貫通量・スイング弧角・解放ピーク角速度を集計する。"""
    if not body.ready or not world_series:
        return {}

    arm_sp_max, arm_sp_f = 0, 0
    arm_hd_max, arm_hd_f = 0, 0
    wpn_sp_max, wpn_sp_f = 0, 0
    wpn_hd_max, wpn_hd_f = 0, 0
    dirs: list[np.ndarray] = []

    wpn_node = body.name_to_node.get("Weapon_R")
    active_root, active_tip, active_effector = (None, None, "Weapon_R")
    if not (body.has_weapon and body.wpn_axis_local is not None and wpn_node is not None):
        active_root, active_tip, active_effector = _select_active_limb_pair(body, world_series, clip_name)

    for f_idx, W in enumerate(world_series):
        a_sp = sum(body.intrude_vox(W, a, "Spine")[0] for a in body.arm_bones)
        if a_sp > arm_sp_max:
            arm_sp_max, arm_sp_f = a_sp, f_idx
        if "Head" in body.grids:
            a_hd = sum(body.intrude_vox(W, a, "Head")[0] for a in body.arm_bones)
            if a_hd > arm_hd_max:
                arm_hd_max, arm_hd_f = a_hd, f_idx
        if body.has_weapon:
            w_sp = body.intrude_vox(W, "Weapon_R", "Spine")[0]
            if w_sp > wpn_sp_max:
                wpn_sp_max, wpn_sp_f = w_sp, f_idx
            if "Head" in body.grids:
                w_hd = body.intrude_vox(W, "Weapon_R", "Head")[0]
                if w_hd > wpn_hd_max:
                    wpn_hd_max, wpn_hd_f = w_hd, f_idx

        if body.has_weapon and body.wpn_axis_local is not None and wpn_node is not None:
            v = W[wpn_node][:3, :3] @ body.wpn_axis_local
        elif active_root is not None and active_tip is not None:
            v = W[active_tip][:3, 3] - W[active_root][:3, 3]
        else:
            v = None
        if v is not None:
            nv = float(np.linalg.norm(v))
            if nv > 1e-6:
                dirs.append(v / nv)

    span_deg, cum_deg, peak_omega_deg_s, peak_median_ratio = 0.0, 0.0, 0.0, 0.0
    if len(dirs) >= 2:
        D = np.asarray(dirs, dtype=np.float64)
        dots = np.clip(D @ D.T, -1.0, 1.0)
        span_deg = float(math.degrees(math.acos(float(dots.min()))))
        step_dots = np.clip(np.sum(D[:-1] * D[1:], axis=1), -1.0, 1.0)
        step_deg = np.degrees(np.arccos(step_dots))
        cum_deg = float(step_deg.sum())
        omega_deg_s = step_deg * float(fps)
        peak_omega_deg_s = float(omega_deg_s.max())
        med = float(np.median(omega_deg_s))
        peak_median_ratio = round(peak_omega_deg_s / max(med, 1.0), 2)

    return {
        "arm_spine_max_vox": int(arm_sp_max),
        "arm_spine_worst_frame": int(arm_sp_f),
        "arm_head_max_vox": int(arm_hd_max),
        "arm_head_worst_frame": int(arm_hd_f),
        "wpn_spine_max_vox": int(wpn_sp_max),
        "wpn_spine_worst_frame": int(wpn_sp_f),
        "wpn_head_max_vox": int(wpn_hd_max),
        "wpn_head_worst_frame": int(wpn_hd_f),
        "action_kind": classify_action_kind(clip_name),
        "swing_kind": classify_swing_kind(clip_name),
        "active_effector": active_effector,
        "swing_arc_span_deg": round(span_deg, 1),
        "swing_arc_cum_deg": round(cum_deg, 1),
        "swing_peak_deg_s": round(peak_omega_deg_s, 1),
        "swing_snap_ratio": peak_median_ratio,
        "sample_fps": float(fps),
    }


def penetration_and_arc_findings(clip_name: str, stats: dict[str, Any],
                                 thresholds: dict[str, Any]) -> list[Finding]:
    """貫通体積・スイング弧角の Shadow Mode 所見を返す。"""
    if not stats or not thresholds:
        return []
    out: list[Finding] = []

    arm_sp_lim = thresholds.get("arm_spine_max_vox")
    if arm_sp_lim is not None and stats["arm_spine_max_vox"] > arm_sp_lim:
        out.append(Finding(
            "L3_ARM_TORSO_PENETRATION", L, "shadow",
            f"{clip_name}: 腕→胴体めり込み {stats['arm_spine_max_vox']} vox > {arm_sp_lim} vox (@f{stats['arm_spine_worst_frame']})",
            float(stats["arm_spine_max_vox"]), float(arm_sp_lim),
        ))

    arm_hd_lim = thresholds.get("arm_head_max_vox")
    if arm_hd_lim is not None and stats["arm_head_max_vox"] > arm_hd_lim:
        out.append(Finding(
            "L3_ARM_HEAD_PENETRATION", L, "shadow",
            f"{clip_name}: 腕→頭部貫通 {stats['arm_head_max_vox']} vox > {arm_hd_lim} vox (@f{stats['arm_head_worst_frame']})",
            float(stats["arm_head_max_vox"]), float(arm_hd_lim),
        ))

    wpn_sp_lim = thresholds.get("wpn_spine_max_vox")
    if wpn_sp_lim is not None and stats["wpn_spine_max_vox"] > wpn_sp_lim:
        out.append(Finding(
            "L3_WEAPON_TORSO_PENETRATION", L, "shadow",
            f"{clip_name}: 武器→胴体貫通 {stats['wpn_spine_max_vox']} vox > {wpn_sp_lim} vox (@f{stats['wpn_spine_worst_frame']})",
            float(stats["wpn_spine_max_vox"]), float(wpn_sp_lim),
        ))

    wpn_hd_lim = thresholds.get("wpn_head_max_vox")
    if wpn_hd_lim is not None and stats["wpn_head_max_vox"] > wpn_hd_lim:
        out.append(Finding(
            "L3_WEAPON_HEAD_PENETRATION", L, "shadow",
            f"{clip_name}: 武器→頭部貫通 {stats['wpn_head_max_vox']} vox > {wpn_hd_lim} vox (@f{stats['wpn_head_worst_frame']})",
            float(stats["wpn_head_max_vox"]), float(wpn_hd_lim),
        ))

    sk = stats.get("swing_kind", "none")
    if sk == "heavy":
        lim = thresholds.get("heavy_swing_min_deg")
        if lim is not None and stats["swing_arc_span_deg"] < lim:
            out.append(Finding(
                "L3_SHALLOW_SWING_ARC", L, "shadow",
                f"{clip_name}(heavy): スイング弧角 {stats['swing_arc_span_deg']:.1f}° < {lim:.1f}°（振りかぶり・振り抜きが浅い）",
                float(stats["swing_arc_span_deg"]), float(lim),
            ))
        plim = thresholds.get("heavy_peak_omega_min_deg_s")
        if plim is not None and stats.get("swing_peak_deg_s", 0.0) < plim:
            out.append(Finding(
                "L3_LOW_SWING_PEAK_SPEED", L, "shadow",
                f"{clip_name}(heavy): 解放ピーク角速度 {stats.get('swing_peak_deg_s', 0.0):.1f}°/s < {plim:.1f}°/s（振り抜きのキレ・溜め解放不足）",
                float(stats.get("swing_peak_deg_s", 0.0)), float(plim),
            ))
    elif sk == "swing":
        lim = thresholds.get("swing_min_deg")
        if lim is not None and stats["swing_arc_span_deg"] < lim:
            out.append(Finding(
                "L3_SHALLOW_SWING_ARC", L, "shadow",
                f"{clip_name}(swing): スイング弧角 {stats['swing_arc_span_deg']:.1f}° < {lim:.1f}°（振りが浅い）",
                float(stats["swing_arc_span_deg"]), float(lim),
            ))
    return out
