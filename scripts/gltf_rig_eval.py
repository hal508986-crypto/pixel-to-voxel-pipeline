"""リグ付き GLB の読込・glTF 準拠アニメーションサンプリング・FK・剛体スキニング・格子整列ボクセル復元の共通コア。

`inspect_rig.py` / `audit_animation.py` / `render_contact_sheet.py` / `patch_glb_animations.py --patch` が共用する。
Froxel 前データ（.vox / パーツ配列）は不要で、GLB 単体から評価できることを設計目標とする。

座標規約: glTF（メートル・Y-up・接地面 Y=0）。ボクセル単位への換算は `vox_per_meter` を掛ける。
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from pygltflib import GLTF2

import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from run_phase6_mesh_opt import _read_accessor_np  # noqa: E402

# 既知のボクセル密度（`docs/voxel-asset-guideline.md` の 24/60/70/96 vox/m 系統＋汎用値）
KNOWN_VOX_PER_METER = (8.0, 16.0, 24.0, 32.0, 48.0, 60.0, 64.0, 70.0, 72.0, 80.0, 96.0, 128.0)


# ---------------------------------------------------------------------------
# クォータニオン（glTF 規約 [x, y, z, w]）
# ---------------------------------------------------------------------------
def q_normalize(q) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    n = float(np.linalg.norm(q))
    if n < 1e-12:
        return np.array([0.0, 0.0, 0.0, 1.0])
    return q / n


def q_mul(a, b) -> np.ndarray:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    ], dtype=np.float64)


def q_conj(q) -> np.ndarray:
    return np.array([-q[0], -q[1], -q[2], q[3]], dtype=np.float64)


def q_slerp(a, b, w: float) -> np.ndarray:
    """最短経路の球面線形補間（glTF LINEAR 回転の標準実装と同じ符号処理）。"""
    a = q_normalize(a)
    b = q_normalize(b)
    dot = float(np.dot(a, b))
    if dot < 0.0:
        b = -b
        dot = -dot
    if dot > 0.9995:
        return q_normalize(a + w * (b - a))
    th0 = math.acos(min(1.0, dot))
    s0 = math.sin(th0)
    th = th0 * w
    return q_normalize((math.cos(th) - dot * math.sin(th) / s0) * a + (math.sin(th) / s0) * b)


def q_angle_deg(a, b) -> float:
    """符号非依存（q と -q を同一視）の相対回転角（度）。"""
    d = abs(float(np.dot(q_normalize(a), q_normalize(b))))
    return math.degrees(2.0 * math.acos(min(1.0, d)))


def q_to_mat3(q) -> np.ndarray:
    x, y, z, w = q_normalize(q)
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ], dtype=np.float64)


def mat3_to_q(m: np.ndarray) -> np.ndarray:
    """回転行列（スケール除去済み）→ クォータニオン。"""
    t = float(np.trace(m))
    if t > 0.0:
        s = math.sqrt(t + 1.0) * 2.0
        q = [(m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s, 0.25 * s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2.0
        q = [0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s, (m[2, 1] - m[1, 2]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2.0
        q = [(m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s, (m[0, 2] - m[2, 0]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2.0
        q = [(m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s, (m[1, 0] - m[0, 1]) / s]
    return q_normalize(q)


def q_log_vec(q) -> np.ndarray:
    """回転ベクトル（軸×角度[rad]、最短経路）。"""
    q = q_normalize(q)
    if q[3] < 0.0:
        q = -q
    v = q[:3]
    s = float(np.linalg.norm(v))
    if s < 1e-12:
        return np.zeros(3)
    ang = 2.0 * math.atan2(s, q[3])
    return v / s * ang


def euler_xyz_deg_to_q(rx: float, ry: float, rz: float) -> np.ndarray:
    """XYZ Euler（度）→ クォータニオン。`run_phase5_rig_anim.euler_xyz_to_quat` と同一規約（q = qz*qy*qx）。"""
    from run_phase5_rig_anim import euler_xyz_to_quat

    return q_normalize(euler_xyz_to_quat(float(rx), float(ry), float(rz)))


def trs_matrix(t, q, s) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = q_to_mat3(q) * np.asarray(s, dtype=np.float64)[None, :]
    m[:3, 3] = t
    return m


# ---------------------------------------------------------------------------
# L/R ミラー命名規則
# ---------------------------------------------------------------------------
_SIDE_RULES = (
    (re.compile(r"^(.*[_.\-\s])L$"), "L", "R"),
    (re.compile(r"^(.*[_.\-\s])R$"), "R", "L"),
    (re.compile(r"^(.*[_.\-\s])l$"), "l", "r"),
    (re.compile(r"^(.*[_.\-\s])r$"), "r", "l"),
    (re.compile(r"^(.*)Left$"), "Left", "Right"),
    (re.compile(r"^(.*)Right$"), "Right", "Left"),
    (re.compile(r"^(.*)left$"), "left", "right"),
    (re.compile(r"^(.*)right$"), "right", "left"),
)
_INFIX_RULES = (
    # Wing_L_Upper ↔ Wing_R_Upper
    (re.compile(r"^(.*[_.\-])L([_.\-].*)$"), "L", "R"),
    (re.compile(r"^(.*[_.\-])R([_.\-].*)$"), "R", "L"),
    # Leg_FL ↔ Leg_FR（四足の前後＋左右）
    (re.compile(r"^(.*[_.\-][FBMfbm])L()$"), "L", "R"),
    (re.compile(r"^(.*[_.\-][FBMfbm])R()$"), "R", "L"),
)
_PREFIX_RULES = (
    (re.compile(r"^L([_.\-\s].*)$"), "L", "R"),
    (re.compile(r"^R([_.\-\s].*)$"), "R", "L"),
    (re.compile(r"^Left(.*)$"), "Left", "Right"),
    (re.compile(r"^Right(.*)$"), "Right", "Left"),
)


def side_of(name: str) -> str | None:
    """ボーン名の左右（'L' / 'R' / None）。"""
    for rx, a, _ in _SIDE_RULES:
        if rx.match(name):
            return "L" if a.lower().startswith("l") else "R"
    for rx, a, _ in _INFIX_RULES + _PREFIX_RULES:
        if rx.match(name):
            return "L" if a.lower().startswith("l") else "R"
    return None


def mirror_name(name: str) -> str | None:
    """L/R 規則に基づく対となるボーン名（規則外なら None）。"""
    for rx, a, b in _SIDE_RULES:
        m = rx.match(name)
        if m:
            return m.group(1) + b
    for rx, a, b in _INFIX_RULES:
        m = rx.match(name)
        if m:
            return m.group(1) + b + m.group(2)
    for rx, a, b in _PREFIX_RULES:
        m = rx.match(name)
        if m:
            return b + m.group(1)
    return None


# ---------------------------------------------------------------------------
# データ構造
# ---------------------------------------------------------------------------
@dataclass
class Channel:
    node: int
    path: str  # translation / rotation / scale / weights
    times: np.ndarray  # (K,) float64（float32 の厳密値）
    values: np.ndarray  # (K, n) または CUBICSPLINE は (3K, n)
    interpolation: str
    sampler_index: int


@dataclass
class Clip:
    index: int
    name: str
    duration: float
    loop: bool | None  # extras.loop が無い場合 None
    channels: list[Channel]

    def key_times(self) -> np.ndarray:
        """全チャンネル共通の入力時刻（最長チャンネルの時刻列）。"""
        best = max(self.channels, key=lambda c: len(c.times)) if self.channels else None
        return best.times.copy() if best is not None else np.array([0.0])


@dataclass
class Rig:
    path: Path
    gltf: GLTF2
    blob: bytes
    sha256: str
    file_size: int
    names: list[str]
    parents: list[int]  # -1 = ルート
    children: list[list[int]]
    order: list[int]  # 親→子のトポロジカル順
    rest_t: np.ndarray
    rest_q: np.ndarray
    rest_s: np.ndarray
    rest_matrix: list[np.ndarray | None]  # node.matrix 指定ノード（TRS 非分解）
    joints: list[int]  # skin.joints（joint index → node index）
    ibm: np.ndarray  # (J, 4, 4)
    positions: np.ndarray  # (V, 3) バインド空間
    joints0: np.ndarray  # (V, 4) joint index
    weights0: np.ndarray  # (V, 4)
    triangles: np.ndarray  # (F, 3) 頂点 index（positions 連結後）
    clips: list[Clip] = field(default_factory=list)

    @property
    def joint_of_node(self) -> dict[int, int]:
        return {n: j for j, n in enumerate(self.joints)}

    def node_index(self, name: str) -> int | None:
        for j_node in self.joints:
            if self.names[j_node] == name:
                return j_node
        for i, nm in enumerate(self.names):
            if nm == name:
                return i
        return None

    def clip_by_name(self, name: str) -> Clip | None:
        for c in self.clips:
            if c.name == name:
                return c
        return None

    def dominant_joint(self) -> np.ndarray:
        """頂点ごとの支配ジョイント（`JOINTS_0[:,0]`、剛体バインド前提）。"""
        return self.joints0[:, 0].astype(np.int64)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_rig(path: Path | str) -> Rig:
    path = Path(path)
    gltf = GLTF2().load(str(path))
    blob = gltf.binary_blob() or b""
    nodes = gltf.nodes or []
    n = len(nodes)
    parents = [-1] * n
    children: list[list[int]] = [[] for _ in range(n)]
    for i, node in enumerate(nodes):
        for c in (node.children or []):
            parents[c] = i
            children[i].append(c)
    order: list[int] = []
    seen: set[int] = set()

    def dfs(i: int):
        if i in seen:
            return
        seen.add(i)
        order.append(i)
        for c in children[i]:
            dfs(c)

    for i in range(n):
        if parents[i] == -1:
            dfs(i)

    rest_t = np.zeros((n, 3))
    rest_q = np.tile([0.0, 0.0, 0.0, 1.0], (n, 1))
    rest_s = np.ones((n, 3))
    rest_matrix: list[np.ndarray | None] = [None] * n
    for i, node in enumerate(nodes):
        if node.matrix is not None and len(node.matrix) == 16 and node.matrix != [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]:
            m = np.asarray(node.matrix, dtype=np.float64).reshape(4, 4).T
            rest_matrix[i] = m
            rest_t[i] = m[:3, 3]
            sc = np.linalg.norm(m[:3, :3], axis=0)
            rest_s[i] = sc
            rest_q[i] = mat3_to_q(m[:3, :3] / np.where(sc > 1e-12, sc, 1.0)[None, :])
        else:
            if node.translation is not None:
                rest_t[i] = node.translation
            if node.rotation is not None:
                rest_q[i] = q_normalize(node.rotation)
            if node.scale is not None:
                rest_s[i] = node.scale

    if gltf.skins:
        skin = gltf.skins[0]
        joints = list(skin.joints)
        if skin.inverseBindMatrices is not None:
            ibm = _read_accessor_np(gltf, blob, skin.inverseBindMatrices).astype(np.float64).reshape(-1, 4, 4)
            ibm = np.transpose(ibm, (0, 2, 1))  # glTF は列優先
        else:
            ibm = np.tile(np.eye(4), (len(joints), 1, 1))
    else:
        joints, ibm = [], np.zeros((0, 4, 4))

    pos_l, j_l, w_l, tri_l = [], [], [], []
    base = 0
    for mesh in (gltf.meshes or []):
        for prim in (mesh.primitives or []):
            if prim.attributes.POSITION is None:
                continue
            p = _read_accessor_np(gltf, blob, prim.attributes.POSITION).astype(np.float64)
            cnt = len(p)
            if prim.attributes.JOINTS_0 is not None:
                jj = _read_accessor_np(gltf, blob, prim.attributes.JOINTS_0).astype(np.int64)
                ww = _read_accessor_np(gltf, blob, prim.attributes.WEIGHTS_0).astype(np.float64)
            else:
                jj = np.zeros((cnt, 4), dtype=np.int64)
                ww = np.zeros((cnt, 4))
                ww[:, 0] = 1.0
            if prim.indices is not None:
                idx = _read_accessor_np(gltf, blob, prim.indices).astype(np.int64).reshape(-1)
            else:
                idx = np.arange(cnt, dtype=np.int64)
            mode = 4 if prim.mode is None else prim.mode
            if mode == 4:
                tri_l.append(idx.reshape(-1, 3) + base)
            pos_l.append(p)
            j_l.append(jj)
            w_l.append(ww)
            base += cnt
    positions = np.concatenate(pos_l) if pos_l else np.zeros((0, 3))
    joints0 = np.concatenate(j_l) if j_l else np.zeros((0, 4), dtype=np.int64)
    weights0 = np.concatenate(w_l) if w_l else np.zeros((0, 4))
    triangles = np.concatenate(tri_l) if tri_l else np.zeros((0, 3), dtype=np.int64)

    rig = Rig(
        path=path, gltf=gltf, blob=blob, sha256=file_sha256(path), file_size=path.stat().st_size,
        names=[nd.name or f"Node_{i}" for i, nd in enumerate(nodes)], parents=parents, children=children, order=order,
        rest_t=rest_t, rest_q=rest_q, rest_s=rest_s, rest_matrix=rest_matrix,
        joints=joints, ibm=ibm, positions=positions, joints0=joints0, weights0=weights0, triangles=triangles,
    )
    rig.clips = _load_clips(gltf, blob)
    return rig


def _load_clips(gltf: GLTF2, blob: bytes) -> list[Clip]:
    clips = []
    for ai, anim in enumerate(gltf.animations or []):
        chans = []
        dur = 0.0
        for ch in anim.channels:
            if ch.target.node is None:
                continue
            smp = anim.samplers[ch.sampler]
            times = _read_accessor_np(gltf, blob, smp.input).astype(np.float64).reshape(-1)
            vals = _read_accessor_np(gltf, blob, smp.output).astype(np.float64)
            if vals.ndim == 1:
                vals = vals.reshape(len(vals), -1)
            interp = smp.interpolation or "LINEAR"
            chans.append(Channel(ch.target.node, ch.target.path, times, vals, interp, ch.sampler))
            if len(times):
                dur = max(dur, float(times[-1]))
        extras = anim.extras if isinstance(anim.extras, dict) else {}
        loop = extras.get("loop") if "loop" in extras else None
        clips.append(Clip(ai, anim.name or f"Clip_{ai}", dur, None if loop is None else bool(loop), chans))
    return clips


# ---------------------------------------------------------------------------
# サンプリング・FK
# ---------------------------------------------------------------------------
def sample_channel(ch: Channel, t: float) -> np.ndarray:
    """glTF 2.0 準拠（LINEAR / STEP / CUBICSPLINE）でチャンネル値を時刻 t に評価する。"""
    times = ch.times
    is_rot = ch.path == "rotation"
    k = len(times)
    if ch.interpolation == "CUBICSPLINE":
        vals = ch.values.reshape(k, 3, -1)
        if t <= times[0]:
            v = vals[0, 1]
        elif t >= times[-1]:
            v = vals[-1, 1]
        else:
            i = int(np.searchsorted(times, t, side="right") - 1)
            td = float(times[i + 1] - times[i])
            s = (t - float(times[i])) / td
            p0, m0 = vals[i, 1], vals[i, 2] * td
            p1, m1 = vals[i + 1, 1], vals[i + 1, 0] * td
            s2, s3 = s * s, s * s * s
            v = (2 * s3 - 3 * s2 + 1) * p0 + (s3 - 2 * s2 + s) * m0 + (-2 * s3 + 3 * s2) * p1 + (s3 - s2) * m1
        return q_normalize(v) if is_rot else np.asarray(v, dtype=np.float64)
    vals = ch.values
    if t <= times[0] or k == 1:
        v = vals[0]
    elif t >= times[-1]:
        v = vals[-1]
    else:
        i = int(np.searchsorted(times, t, side="right") - 1)
        if ch.interpolation == "STEP":
            v = vals[i]
        else:
            td = float(times[i + 1] - times[i])
            u = (t - float(times[i])) / td if td > 0 else 0.0
            if is_rot:
                return q_slerp(vals[i], vals[i + 1], u)
            v = vals[i] + (vals[i + 1] - vals[i]) * u
    return q_normalize(v) if is_rot else np.asarray(v, dtype=np.float64)


def local_pose(rig: Rig, clip: Clip | None, t: float):
    """全ノードのローカル TRS（レスト値をチャンネルで上書き）。"""
    T = rig.rest_t.copy()
    Q = rig.rest_q.copy()
    S = rig.rest_s.copy()
    animated: set[int] = set()
    if clip is not None:
        for ch in clip.channels:
            if ch.path == "translation":
                T[ch.node] = sample_channel(ch, t)
            elif ch.path == "rotation":
                Q[ch.node] = sample_channel(ch, t)
            elif ch.path == "scale":
                S[ch.node] = sample_channel(ch, t)
            else:
                continue
            animated.add(ch.node)
    return T, Q, S, animated


def world_matrices(rig: Rig, T, Q, S, animated: set[int] | None = None) -> np.ndarray:
    n = len(rig.names)
    W = np.zeros((n, 4, 4))
    animated = animated or set()
    for i in rig.order:
        if rig.rest_matrix[i] is not None and i not in animated:
            local = rig.rest_matrix[i]
        else:
            local = trs_matrix(T[i], Q[i], S[i])
        p = rig.parents[i]
        W[i] = local if p < 0 else W[p] @ local
    return W


def pose_world(rig: Rig, clip: Clip | None, t: float) -> np.ndarray:
    T, Q, S, anim = local_pose(rig, clip, t)
    return world_matrices(rig, T, Q, S, anim)


def world_rotation_q(W: np.ndarray, node: int) -> np.ndarray:
    m = W[node, :3, :3]
    sc = np.linalg.norm(m, axis=0)
    return mat3_to_q(m / np.where(sc > 1e-12, sc, 1.0)[None, :])


def skin_matrices(rig: Rig, W: np.ndarray) -> np.ndarray:
    return np.stack([W[n] @ rig.ibm[j] for j, n in enumerate(rig.joints)]) if rig.joints else np.zeros((0, 4, 4))


def transform_points(M: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return pts @ M[:3, :3].T + M[:3, 3]


def skin_vertices(rig: Rig, SK: np.ndarray, rigid_only: bool = False) -> np.ndarray:
    """線形ブレンドスキニング（剛体バインドなら JOINTS_0[:,0] のみで厳密）。"""
    P = rig.positions
    out = np.zeros_like(P)
    if rigid_only or np.all(rig.weights0[:, 0] >= 1.0 - 1e-6):
        dj = rig.dominant_joint()
        for j in np.unique(dj):
            m = dj == j
            out[m] = transform_points(SK[j], P[m])
        return out
    for k in range(4):
        w = rig.weights0[:, k]
        nz = w > 0
        if not nz.any():
            continue
        jj = rig.joints0[:, k]
        for j in np.unique(jj[nz]):
            m = nz & (jj == j)
            out[m] += w[m, None] * transform_points(SK[j], P[m])
    return out


# ---------------------------------------------------------------------------
# 格子整列判定・ボクセル復元
# ---------------------------------------------------------------------------
def grid_alignment(positions: np.ndarray, vox_per_meter: float, tol: float = 2e-3):
    """頂点が vox_per_meter 格子に整列しているか判定し、軸ごとの格子位相（0..1）を返す。"""
    if len(positions) == 0:
        return False, np.zeros(3), float("inf")
    g = positions * vox_per_meter
    frac = np.zeros(3)
    worst = 0.0
    for a in range(3):
        f = np.mod(g[:, a], 1.0)
        # 位相の代表値（0 と 1 の境界をまたぐ値を折り返して中央値）
        ref = float(np.median(np.where(f > 0.5, f - 1.0, f)))
        frac[a] = ref % 1.0
        d = g[:, a] - frac[a]
        err = float(np.max(np.abs(d - np.round(d))))
        worst = max(worst, err)
    return worst <= tol, frac, worst


def estimate_vox_per_meter(positions: np.ndarray) -> float | None:
    """既知の密度候補のうち、頂点が格子整列する最小値を返す（該当なしは None）。"""
    sample = positions[:: max(1, len(positions) // 20000)]
    for vpm in KNOWN_VOX_PER_METER:
        ok, _, _ = grid_alignment(sample, vpm)
        if ok:
            # 実頂点全体でも確認
            if grid_alignment(positions, vpm)[0]:
                return vpm
    return None


@dataclass
class VoxelRecon:
    method: str  # "grid_solid"（格子整列・閉曲面のパリティ充填）/ "vertex_samples"（フォールバック）
    vox_per_meter: float
    frac: np.ndarray  # 格子位相（vox 単位）
    points: dict[int, np.ndarray]  # joint index → バインド空間のボクセル中心（m）
    note: str = ""


def reconstruct_bone_voxels(rig: Rig, vox_per_meter: float) -> VoxelRecon:
    """ボーン別ボクセル中心をバインド空間で復元する。

    格子整列した閉曲面メッシュ（Froxel 出力）なら、垂直（±Y 法線）面の上下でパリティ充填して
    ソリッドボクセルを厳密に復元する。整列しない外部 GLB では頂点＋三角形重心を点群として使う。
    """
    aligned, frac, worst = grid_alignment(rig.positions, vox_per_meter)
    dj = rig.dominant_joint()
    tri = rig.triangles
    tri_joint = dj[tri[:, 0]] if len(tri) else np.zeros(0, dtype=np.int64)
    points: dict[int, np.ndarray] = {}
    if not aligned:
        for j in np.unique(dj):
            vm = dj == j
            pts = [rig.positions[vm]]
            tm = tri_joint == j
            if tm.any():
                pts.append(rig.positions[tri[tm]].mean(axis=1))
            points[int(j)] = np.concatenate(pts)
        return VoxelRecon("vertex_samples", vox_per_meter, frac, points,
                          note=f"格子非整列（最大誤差 {worst:.4f} vox）のため頂点＋三角形重心で近似")

    g = rig.positions * vox_per_meter - frac  # 格子角が整数になる座標
    note_parts = []
    for j in np.unique(tri_joint):
        tris = g[tri[tri_joint == j]]  # (F, 3, 3)
        n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        horiz = (np.abs(n[:, 1]) > 1e-6) & (np.abs(n[:, 0]) < 1e-6) & (np.abs(n[:, 2]) < 1e-6)
        ht = tris[horiz]
        hn = n[horiz, 1]
        if len(ht) == 0:
            continue
        lo = np.floor(ht.reshape(-1, 3).min(axis=0)).astype(np.int64)
        hi = np.ceil(ht.reshape(-1, 3).max(axis=0)).astype(np.int64)
        dims = hi - lo + 1
        bottom = np.zeros(dims, dtype=bool)
        top = np.zeros(dims, dtype=bool)
        for t3, ny in zip(ht, hn):
            y = int(round(float(t3[0, 1]))) - lo[1]
            x0, x1 = int(math.floor(t3[:, 0].min())), int(math.ceil(t3[:, 0].max()))
            z0, z1 = int(math.floor(t3[:, 2].min())), int(math.ceil(t3[:, 2].max()))
            xs = np.arange(x0, x1) + 0.5
            zs = np.arange(z0, z1) + 0.5
            if len(xs) == 0 or len(zs) == 0:
                continue
            X, Z = np.meshgrid(xs, zs, indexing="ij")
            inside = _point_in_tri_xz(X, Z, t3)
            if not inside.any():
                continue
            ii = (X[inside] - 0.5).astype(np.int64) - lo[0]
            kk = (Z[inside] - 0.5).astype(np.int64) - lo[2]
            if ny < 0:
                bottom[ii, y, kk] = True  # 下面（外向き -Y）= ここから上がソリッド
            else:
                top[ii, y, kk] = True
        wind = np.cumsum(bottom.astype(np.int32) - top.astype(np.int32), axis=1)
        occ = wind > 0
        if (wind < 0).any() or (wind > 1).any():
            note_parts.append(f"joint{int(j)}: パリティ異常（非閉曲面の疑い）")
        cells = np.argwhere(occ) + lo
        centers = cells.astype(np.float64) + 0.5
        points[int(j)] = (centers + frac) / vox_per_meter
    return VoxelRecon("grid_solid", vox_per_meter, frac, points, note="; ".join(note_parts))


def _point_in_tri_xz(X: np.ndarray, Z: np.ndarray, t3: np.ndarray, eps: float = 1e-9) -> np.ndarray:
    (ax, _, az), (bx, _, bz), (cx, _, cz) = t3
    d1 = (X - bx) * (az - bz) - (ax - bx) * (Z - bz)
    d2 = (X - cx) * (bz - cz) - (bx - cx) * (Z - cz)
    d3 = (X - ax) * (cz - az) - (cx - ax) * (Z - az)
    neg = (d1 < -eps) | (d2 < -eps) | (d3 < -eps)
    pos = (d1 > eps) | (d2 > eps) | (d3 > eps)
    return ~(neg & pos)


def cell_keys(grid_pts: np.ndarray) -> np.ndarray:
    """格子座標（vox）→ 1 vox セルの一意キー。"""
    ci = np.floor(grid_pts).astype(np.int64) + (1 << 20)
    return (ci[:, 0] << 42) | (ci[:, 1] << 21) | ci[:, 2]


def bone_depths(rig: Rig) -> dict[int, int]:
    """skin ジョイントの階層深さ（ジョイント集合内での親をたどる）。"""
    jset = set(rig.joints)
    depth: dict[int, int] = {}
    for n in rig.order:
        if n not in jset:
            continue
        p = rig.parents[n]
        while p >= 0 and p not in jset:
            p = rig.parents[p]
        depth[n] = 0 if p < 0 else depth.get(p, 0) + 1
    return depth


def joint_parent(rig: Rig, node: int) -> int:
    """ジョイント集合内での親ノード（無ければ -1）。"""
    jset = set(rig.joints)
    p = rig.parents[node]
    while p >= 0 and p not in jset:
        p = rig.parents[p]
    return p
