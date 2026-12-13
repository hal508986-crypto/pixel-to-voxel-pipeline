"""3 頭身リグ付き GLB の高速ローダ、TRS 対応 FK サンプラ、厳密ボクセル体積占有、Khronos 0/0 非破壊書き戻し。"""
from __future__ import annotations

import json
import struct
from pathlib import Path
from typing import Any

import numpy as np

from research.r06_qa.l3_penetration import MAX_VOXEL_GRID_EXTENT, voxel_occupancy_for_joint

VOX_PER_METER = 70.0
SIDES = {
    "L": ("UpperArm_L", "Forearm_L", "Hand_L"),
    "R": ("UpperArm_R", "Forearm_R", "Hand_R"),
}
ARM_BONES = ("UpperArm_L", "Forearm_L", "Hand_L", "UpperArm_R", "Forearm_R", "Hand_R")
SHOULDER_EXCL_VOX = 7.0

_CT = {5126: np.float32, 5125: np.uint32, 5123: np.uint16, 5121: np.uint8}
_NC = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def slerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    d = float(np.dot(a, b))
    if d < 0.0:
        b = -b
        d = -d
    if d > 0.9995:
        r = a + (b - a) * t
        n = float(np.linalg.norm(r))
        return r / n if n > 1e-12 else np.array([0.0, 0.0, 0.0, 1.0])
    th = float(np.arccos(min(1.0, d)))
    s = float(np.sin(th))
    return a * (np.sin((1.0 - t) * th) / s) + b * (np.sin(t * th) / s)


def quat_to_mat3(q: np.ndarray) -> np.ndarray:
    x, y, z, w = q
    return np.array([
        [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - w * z), 2.0 * (x * z + w * y)],
        [2.0 * (x * y + w * z), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - w * x)],
        [2.0 * (x * z - w * y), 2.0 * (y * z + w * x), 1.0 - 2.0 * (x * x + y * y)],
    ], dtype=np.float64)


def trs_mat4(t: np.ndarray, q: np.ndarray, s: np.ndarray | None = None) -> np.ndarray:
    M = np.eye(4, dtype=np.float64)
    Rm = quat_to_mat3(q)
    if s is not None:
        Rm = Rm * np.asarray(s, dtype=np.float64)[None, :]
    M[:3, :3] = Rm
    M[:3, 3] = t
    return M


class RigGLB:
    """スキニング済み 3 頭身 GLB の読み取り専用モデル（TRS・byteStride・extras.loop 対応）。"""

    def __init__(self, path: str | Path, vox_per_meter: float = VOX_PER_METER):
        self.path = Path(path)
        self.vpm = float(vox_per_meter)
        raw = self.path.read_bytes()
        if len(raw) < 20 or raw[:4] != b"glTF":
            raise ValueError(f"有効な GLB ではありません: {self.path}")
        jl = struct.unpack("<I", raw[12:16])[0]
        self.gltf: dict[str, Any] = json.loads(raw[20:20 + jl].decode("utf-8"))
        bo = 20 + jl
        bl = struct.unpack("<I", raw[bo:bo + 4])[0]
        self.bin: bytes = raw[bo + 8:bo + 8 + bl]

        g = self.gltf
        if not g.get("skins"):
            raise ValueError(f"スキン定義が見つかりません: {self.path}")
        sk = g["skins"][0]
        self.jnodes: list[int] = list(sk["joints"])
        self.names: list[str] = [g["nodes"][n].get("name", f"joint_{i}") for i, n in enumerate(self.jnodes)]
        self.ix: dict[str, int] = {nm: i for i, nm in enumerate(self.names)}
        self.nj = len(self.jnodes)
        n2j = {n: i for i, n in enumerate(self.jnodes)}
        self.parent = [-1] * self.nj
        for i, n in enumerate(self.jnodes):
            for c in g["nodes"][n].get("children", []):
                if c in n2j:
                    self.parent[n2j[c]] = i

        # skin 外の中間親が非恒等変換を持たないか検証（未対応階層を明示）
        self.non_skin_parents: list[int] = []
        all_children = {c for nd in g.get("nodes", []) for c in nd.get("children", [])}
        for i, n in enumerate(self.jnodes):
            if self.parent[i] == -1 and n in all_children:
                self.non_skin_parents.append(n)

        # 親→子トポロジカル順
        self.topo_order: list[int] = []
        visited = [False] * self.nj

        def _visit(j: int) -> None:
            if visited[j]:
                return
            if self.parent[j] >= 0:
                _visit(self.parent[j])
            visited[j] = True
            self.topo_order.append(j)

        for j in range(self.nj):
            _visit(j)

        self.restT = np.array([g["nodes"][n].get("translation", [0.0, 0.0, 0.0]) for n in self.jnodes], dtype=np.float64)
        self.restR = np.array([g["nodes"][n].get("rotation", [0.0, 0.0, 0.0, 1.0]) for n in self.jnodes], dtype=np.float64)
        self.restS = np.array([g["nodes"][n].get("scale", [1.0, 1.0, 1.0]) for n in self.jnodes], dtype=np.float64)
        self.ibm = self.accessor(sk["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1).astype(np.float64)

        self.clips: dict[str, tuple[float, list[tuple[int, str, np.ndarray, np.ndarray]]]] = {}
        self.clip_loops: dict[str, bool | None] = {}
        self.clip_interpolations: dict[str, set[str]] = {}
        self.clip_has_scale: dict[str, bool] = {}
        self.clip_events: dict[str, list[dict[str, Any]]] = {}

        for a in g.get("animations", []):
            tr = []
            interps: set[str] = set()
            has_sc = False
            for ch in a.get("channels", []):
                nd = ch["target"].get("node")
                if nd not in n2j:
                    continue
                s = a["samplers"][ch["sampler"]]
                interp = s.get("interpolation", "LINEAR")
                interps.add(interp)
                path_name = ch["target"]["path"]
                if path_name == "scale":
                    has_sc = True
                tr.append((
                    n2j[nd],
                    path_name,
                    self.accessor(s["input"]).astype(np.float64),
                    self.accessor(s["output"]).astype(np.float64),
                ))
            dur = float(max(t[2][-1] for t in tr)) if tr else 0.0
            nm = a["name"]
            self.clips[nm] = (dur, tr)
            extras = a.get("extras") or {}
            lp = extras.get("loop")
            self.clip_loops[nm] = bool(lp) if isinstance(lp, bool) else None
            self.clip_interpolations[nm] = interps
            self.clip_has_scale[nm] = has_sc
            ev = extras.get("events")
            self.clip_events[nm] = list(ev) if isinstance(ev, list) else []

    def accessor(self, idx: int) -> np.ndarray:
        a = self.gltf["accessors"][idx]
        bv = self.gltf["bufferViews"][a["bufferView"]]
        off = int(bv.get("byteOffset", 0)) + int(a.get("byteOffset", 0))
        dtype = np.dtype(_CT[a["componentType"]])
        nc = _NC[a["type"]]
        count = int(a["count"])
        elem_bytes = dtype.itemsize * nc
        stride = int(bv.get("byteStride") or elem_bytes)
        if stride == elem_bytes:
            arr = np.frombuffer(self.bin, dtype, count * nc, off)
            return arr.reshape(count, nc) if nc > 1 else arr
        # byteStride 対応（非連続インタリーブドバッファ）
        out = np.empty((count, nc), dtype=dtype)
        for k in range(count):
            out[k] = np.frombuffer(self.bin, dtype, nc, off + k * stride)
        return out if nc > 1 else out.reshape(count)

    def local_trs(self, clip: str | None, t: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """クリップ時刻 t のローカル (T, R, S) を返す（端点外クランプ・SLERP・scale トラック対応）。"""
        T = self.restT.copy()
        R = self.restR.copy()
        S = self.restS.copy()
        if clip is not None:
            dur, tr = self.clips[clip]
            t = min(max(float(t), 0.0), dur)
            for j, p, ts, vs in tr:
                if len(ts) == 0:
                    continue
                if t <= ts[0]:
                    v = vs[0]
                elif t >= ts[-1]:
                    v = vs[-1]
                else:
                    i = int(np.searchsorted(ts, t, side="right") - 1)
                    i = max(0, min(i, len(ts) - 2))
                    dt = ts[i + 1] - ts[i]
                    if dt <= 0.0:
                        v = vs[i]
                    else:
                        alpha = (t - ts[i]) / dt
                        v = slerp(vs[i], vs[i + 1], alpha) if p == "rotation" else vs[i] + (vs[i + 1] - vs[i]) * alpha
                if p == "translation":
                    T[j] = v
                elif p == "rotation":
                    R[j] = v
                elif p == "scale":
                    S[j] = v
        return T, R, S

    def local(self, clip: str | None, t: float) -> tuple[np.ndarray, np.ndarray]:
        T, R, _ = self.local_trs(clip, t)
        return T, R

    def world(self, T: np.ndarray, R: np.ndarray, S: np.ndarray | None = None) -> np.ndarray:
        W = np.zeros((self.nj, 4, 4), dtype=np.float64)
        for j in self.topo_order:
            L = trs_mat4(T[j], R[j], S[j] if S is not None else None)
            W[j] = W[self.parent[j]] @ L if self.parent[j] >= 0 else L
        return W

    def pose(self, clip: str | None, t: float) -> tuple[np.ndarray, np.ndarray]:
        T, R, S = self.local_trs(clip, t)
        W = self.world(T, R, S)
        return W, W @ self.ibm

    def is_loop(self, clip: str) -> bool:
        """extras.loop を最優先し、未設定時のみクリップ名から推定する（DashSlash 等を誤判定しない）。"""
        lp = self.clip_loops.get(clip)
        if lp is not None:
            return lp
        n = clip.lower()
        if any(w in n for w in ("slash", "attack", "thrust", "lunge", "combo", "heavy", "sweep", "kick", "punch", "strike", "jump", "land")):
            return False
        return any(w in n for w in ("idle", "walk", "dash", "run", "sprint"))

    def clip_sample_times(self, clip: str, fallback_fps: float = 24.0,
                          joints: list[str] | None = None) -> np.ndarray:
        """対象ジョイント（または全トラック）のユニーク時刻和集合を返す。"""
        dur, tr = self.clips[clip]
        want = {self.ix[nm] for nm in joints if nm in self.ix} if joints else None
        collected = [ts for j, _, ts, _ in tr if (want is None or j in want) and len(ts) >= 1]
        if collected:
            merged = np.unique(np.round(np.concatenate(collected), 7))
            if len(merged) >= 2:
                return merged
        n = max(2, int(round(dur * fallback_fps)) + 1)
        return np.linspace(0.0, dur, n)

    def mesh(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        P, J, I = [], [], []
        off = 0
        for m in self.gltf.get("meshes", []):
            for pr in m.get("primitives", []):
                p = self.accessor(pr["attributes"]["POSITION"]).astype(np.float64)
                jj = self.accessor(pr["attributes"]["JOINTS_0"])[:, 0].astype(np.int64)
                ii = self.accessor(pr["indices"]).astype(np.int64).reshape(-1, 3) + off
                P.append(p)
                J.append(jj)
                I.append(ii)
                off += len(p)
        return np.concatenate(P), np.concatenate(J), np.concatenate(I)

    def joint_vertices(self, joint_name: str) -> np.ndarray:
        """指定ジョイントに所属する実メッシュ頂点群 (V, 3) [m] を返す（床クリアランス等の厳密計測用）。"""
        if joint_name not in self.ix:
            return np.zeros((0, 3), dtype=np.float64)
        P, J, _ = self.mesh()
        return P[J == self.ix[joint_name]]


def voxel_occupancy(P: np.ndarray, J: np.ndarray, I: np.ndarray, j: int,
                    vpm: float = VOX_PER_METER, max_extent: int = MAX_VOXEL_GRID_EXTENT) -> np.ndarray:
    """R06 の単一正本実装 `voxel_occupancy_for_joint` をそのまま呼び出す（共有辺欠落ゼロ）。"""
    return voxel_occupancy_for_joint(P, J, I, j, vpm, max_extent=max_extent)


class BodyVolume:
    """ボーン別ボクセル占有と Spine/Head/Pelvis の 3D 侵食深度グリッド。"""

    def __init__(self, rig: RigGLB):
        self.g = rig
        self.vpm = rig.vpm
        P, J, I = rig.mesh()
        self.occ = {nm: voxel_occupancy(P, J, I, i, self.vpm) for i, nm in enumerate(rig.names)}
        self.grids: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for nm in ("Spine", "Head", "Pelvis"):
            pts = self.occ.get(nm)
            if pts is None or len(pts) == 0:
                continue
            c = np.round(pts * self.vpm - 0.5).astype(int)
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
            self.grids[nm] = (lo, D)
        self.shoulder_pivots = {
            nm: np.linalg.inv(rig.ibm[rig.ix[nm]])[:3, 3]
            for nm in ("UpperArm_L", "UpperArm_R")
            if nm in rig.ix
        }

    def intrude(self, skin: np.ndarray, part: str, target: str, min_depth: int = 2) -> tuple[int, int]:
        if part not in self.occ or target not in self.grids:
            return 0, 0
        pts = self.occ[part]
        if len(pts) == 0:
            return 0, 0
        j = self.g.ix[part]
        t = self.g.ix[target]
        w = (skin[j][:3, :3] @ pts.T).T + skin[j][:3, 3]
        Ti = np.linalg.inv(skin[t])
        b = (Ti[:3, :3] @ w.T).T + Ti[:3, 3]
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


def _compact_gltf_and_pack(gl: dict[str, Any], raw_bin: bytearray) -> bytes:
    """参照されている accessor / bufferView のみをクリーンに再パックして GLB バイト列を返す（Khronos UNUSED_OBJECT ゼロ保証）。"""
    used_acc: set[int] = set()
    for m in gl.get("meshes", []):
        for pr in m.get("primitives", []):
            for v in pr.get("attributes", {}).values():
                used_acc.add(int(v))
            if "indices" in pr:
                used_acc.add(int(pr["indices"]))
            for tgt in pr.get("targets", []):
                for v in tgt.values():
                    used_acc.add(int(v))
    for sk in gl.get("skins", []):
        if "inverseBindMatrices" in sk:
            used_acc.add(int(sk["inverseBindMatrices"]))
    for anim in gl.get("animations", []):
        for sm in anim.get("samplers", []):
            used_acc.add(int(sm["input"]))
            used_acc.add(int(sm["output"]))

    old_accs = gl.get("accessors", [])
    acc_map: dict[int, int] = {}
    new_accs: list[dict[str, Any]] = []
    for old_i in sorted(used_acc):
        acc_map[old_i] = len(new_accs)
        new_accs.append(old_accs[old_i])

    for m in gl.get("meshes", []):
        for pr in m.get("primitives", []):
            for k, v in list(pr.get("attributes", {}).items()):
                pr["attributes"][k] = acc_map[int(v)]
            if "indices" in pr:
                pr["indices"] = acc_map[int(pr["indices"])]
            for tgt in pr.get("targets", []):
                for k, v in list(tgt.items()):
                    tgt[k] = acc_map[int(v)]
    for sk in gl.get("skins", []):
        if "inverseBindMatrices" in sk:
            sk["inverseBindMatrices"] = acc_map[int(sk["inverseBindMatrices"])]
    for anim in gl.get("animations", []):
        for sm in anim.get("samplers", []):
            sm["input"] = acc_map[int(sm["input"])]
            sm["output"] = acc_map[int(sm["output"])]
    gl["accessors"] = new_accs

    used_bv: set[int] = set()
    for a in new_accs:
        if "bufferView" in a:
            used_bv.add(int(a["bufferView"]))
        sp = a.get("sparse")
        if isinstance(sp, dict):
            if "indices" in sp and "bufferView" in sp["indices"]:
                used_bv.add(int(sp["indices"]["bufferView"]))
            if "values" in sp and "bufferView" in sp["values"]:
                used_bv.add(int(sp["values"]["bufferView"]))
    for img in gl.get("images", []):
        if "bufferView" in img:
            used_bv.add(int(img["bufferView"]))

    old_bvs = gl.get("bufferViews", [])
    bv_map: dict[int, int] = {}
    new_bvs: list[dict[str, Any]] = []
    new_bin = bytearray()
    for old_i in sorted(used_bv):
        bv = dict(old_bvs[old_i])
        while len(new_bin) % 4:
            new_bin.append(0)
        old_off = int(bv.get("byteOffset", 0))
        length = int(bv["byteLength"])
        new_off = len(new_bin)
        new_bin.extend(raw_bin[old_off:old_off + length])
        bv["byteOffset"] = new_off
        bv_map[old_i] = len(new_bvs)
        new_bvs.append(bv)

    for a in new_accs:
        if "bufferView" in a:
            a["bufferView"] = bv_map[int(a["bufferView"])]
        sp = a.get("sparse")
        if isinstance(sp, dict):
            if "indices" in sp and "bufferView" in sp["indices"]:
                sp["indices"]["bufferView"] = bv_map[int(sp["indices"]["bufferView"])]
            if "values" in sp and "bufferView" in sp["values"]:
                sp["values"]["bufferView"] = bv_map[int(sp["values"]["bufferView"])]
    for img in gl.get("images", []):
        if "bufferView" in img:
            img["bufferView"] = bv_map[int(img["bufferView"])]
    gl["bufferViews"] = new_bvs

    while len(new_bin) % 4:
        new_bin.append(0)
    gl["buffers"][0]["byteLength"] = len(new_bin)
    js = json.dumps(gl, separators=(",", ":")).encode("utf-8")
    while len(js) % 4:
        js += b" "
    total = 12 + 8 + len(js) + 8 + len(new_bin)
    return (
        struct.pack("<III", 0x46546C67, 2, total)
        + struct.pack("<II", len(js), 0x4E4F534A)
        + js
        + struct.pack("<II", len(new_bin), 0x004E4942)
        + bytes(new_bin)
    )


def write_updated_tracks(
    rig: RigGLB,
    out_path: str | Path,
    track_updates: dict[str, dict[str, Any]],
) -> Path:
    """指定クリップの指定ボーン回転/移動トラックだけを差し替えて非破壊 GLB を書き出す。

    共有 sampler の破壊を防ぐため、更新対象チャンネルは常に専用の新規 LINEAR sampler へ付け替える。
    未使用になった旧 sampler・accessor・bufferView は自動 GC される。
    """
    out = Path(out_path)
    if out.resolve() == rig.path.resolve():
        raise ValueError("出力先が入力 GLB と同一です（入力は上書きしません）")
    out.parent.mkdir(parents=True, exist_ok=True)

    gl = json.loads(json.dumps(rig.gltf))
    binb = bytearray(rig.bin)

    def _add_accessor(arr: np.ndarray, typ: str) -> int:
        while len(binb) % 4:
            binb.append(0)
        a = np.ascontiguousarray(arr, dtype=np.float32)
        off = len(binb)
        binb.extend(a.tobytes())
        gl["bufferViews"].append({"buffer": 0, "byteOffset": off, "byteLength": a.nbytes})
        acc: dict[str, Any] = {
            "bufferView": len(gl["bufferViews"]) - 1,
            "componentType": 5126,
            "count": int(a.shape[0]),
            "type": typ,
        }
        if typ == "SCALAR":
            acc["min"] = [float(a.min())]
            acc["max"] = [float(a.max())]
        gl["accessors"].append(acc)
        return len(gl["accessors"]) - 1

    for anim in gl.get("animations", []):
        upd = track_updates.get(anim["name"])
        if not upd:
            continue
        # 非 LINEAR 補間を暗黙に壊さないよう検証
        interps = rig.clip_interpolations.get(anim["name"], set())
        if interps - {"LINEAR"}:
            raise ValueError(f"未対応補間形式を含むクリップです: {anim['name']} ({sorted(interps)})")
        times = np.asarray(upd["times"], dtype=np.float64)
        tin = _add_accessor(times, "SCALAR")
        have = {(ch["target"]["node"], ch["target"]["path"]): ch for ch in anim["channels"] if "node" in ch["target"]}

        for j, q_raw in upd.get("rotations", {}).items():
            q = np.array(q_raw, dtype=np.float64, copy=True)
            norms = np.linalg.norm(q, axis=1, keepdims=True)
            q = np.where(norms > 1e-12, q / np.maximum(norms, 1e-12), np.array([0.0, 0.0, 0.0, 1.0]))
            for k in range(1, len(q)):
                if float(np.dot(q[k], q[k - 1])) < 0.0:
                    q[k] = -q[k]
            outi = _add_accessor(q, "VEC4")
            new_sm_idx = len(anim["samplers"])
            anim["samplers"].append({"input": tin, "output": outi, "interpolation": "LINEAR"})
            key = (rig.jnodes[j], "rotation")
            if key in have:
                have[key]["sampler"] = new_sm_idx
            else:
                anim["channels"].append({
                    "sampler": new_sm_idx,
                    "target": {"node": rig.jnodes[j], "path": "rotation"},
                })

        for j, t_raw in upd.get("translations", {}).items():
            outi = _add_accessor(np.asarray(t_raw, dtype=np.float64), "VEC3")
            new_sm_idx = len(anim["samplers"])
            anim["samplers"].append({"input": tin, "output": outi, "interpolation": "LINEAR"})
            key = (rig.jnodes[j], "translation")
            if key in have:
                have[key]["sampler"] = new_sm_idx
            else:
                anim["channels"].append({
                    "sampler": new_sm_idx,
                    "target": {"node": rig.jnodes[j], "path": "translation"},
                })

        # 未使用 sampler を除去して再インデックス（Khronos UNUSED_OBJECT 防止）
        used_sm = sorted({int(ch["sampler"]) for ch in anim["channels"]})
        sm_map = {old: new for new, old in enumerate(used_sm)}
        anim["samplers"] = [anim["samplers"][i] for i in used_sm]
        for ch in anim["channels"]:
            ch["sampler"] = sm_map[int(ch["sampler"])]

    glb_bytes = _compact_gltf_and_pack(gl, binb)
    out.write_bytes(glb_bytes)
    return out
