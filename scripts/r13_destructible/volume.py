"""可変ボクセルボリューム（参照実装）。x最速の線形添字: idx = x + sx*(y + sy*z)。

state_hash は C++ 実装と共通の FNV-1a 64 (visual|material|flags|damage(u16 LE) を x最速順に連結)。
ログは巻き戻し用の疎な差分（除去 voxel の旧値とダメージ旧値のみ）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Set, Tuple

import numpy as np

from . import support
from .damage import DamageEvent
from .materials import load_materials
from .vgrid import FLAG_ANCHOR, FLAG_EXEMPT, FLAG_PROTECTED

CHUNK = 16
FNV_OFFSET, FNV_PRIME, MASK64 = 0xCBF29CE484222325, 0x100000001B3, (1 << 64) - 1


def fnv1a64(data: bytes, h: int = FNV_OFFSET) -> int:
    for b in data:
        h = ((h ^ b) * FNV_PRIME) & MASK64
    return h


@dataclass
class DamageResult:
    removed: np.ndarray                 # 線形添字
    dirty_chunks: Set[Tuple[int, int, int]]


@dataclass
class StepRecord:
    event: DamageEvent
    removed_by_damage: np.ndarray
    detached: List[np.ndarray]          # 成分ごとの線形添字
    dirty_chunks: Set[Tuple[int, int, int]]
    prior: dict = field(default_factory=dict)  # idx -> (visual, material, flags)
    damage_prior: dict = field(default_factory=dict)  # idx -> 旧ダメージ
    detached_payload: List[Tuple[np.ndarray, np.ndarray]] = field(default_factory=list)  # (visual, material)


class MutableVolume:
    def __init__(self, visual, material, flags):
        self.dims = tuple(int(s) for s in visual.shape)
        self.visual = np.asfortranarray(visual, dtype=np.uint8).copy(order="F")
        self.material = np.asfortranarray(material, dtype=np.uint8).copy(order="F")
        self.flags = np.asfortranarray(flags, dtype=np.uint8).copy(order="F")
        self.damage = np.zeros(self.dims, np.uint16, order="F")
        mats = load_materials()
        self._durability = np.zeros(256, np.int64)
        self._cantilever = np.zeros(256, np.int32)
        self._destructible = np.zeros(256, bool)
        for m in mats:
            self._durability[m["id"]] = min(int(m["durability"]), 65535)
            self._cantilever[m["id"]] = m["max_cantilever"]
            self._destructible[m["id"]] = m["destructible"]
        self.log: List[StepRecord] = []

    # --- 基本アクセス -------------------------------------------------------
    def _flat(self, a):
        return a.ravel(order="F")

    def idx(self, x, y, z) -> int:
        return x + self.dims[0] * (y + self.dims[1] * z)

    def coords(self, idx: np.ndarray) -> np.ndarray:
        sx, sy, _ = self.dims
        idx = np.asarray(idx, np.int64)
        return np.stack([idx % sx, (idx // sx) % sy, idx // (sx * sy)], axis=1)

    def is_solid(self, x, y, z) -> bool:
        return bool(self.visual[x, y, z] > 0)

    def occupied_count(self) -> int:
        return int((self.visual > 0).sum())

    def set_voxel(self, x, y, z, visual, material):
        self.visual[x, y, z] = visual
        self.material[x, y, z] = material

    def state_hash(self) -> str:
        h = FNV_OFFSET
        for a in (self.visual, self.material, self.flags):
            h = fnv1a64(self._flat(a).tobytes(), h)
        h = fnv1a64(self._flat(self.damage).astype("<u2").tobytes(), h)
        return f"{h:016x}"

    # --- ダメージ -------------------------------------------------------------
    def _chunks_for(self, idx: np.ndarray) -> Set[Tuple[int, int, int]]:
        out: Set[Tuple[int, int, int]] = set()
        if idx.size == 0:
            return out
        c = self.coords(idx)
        for x, y, z in np.unique(c, axis=0):
            out.add((x // CHUNK, y // CHUNK, z // CHUNK))
            for ax in range(3):  # 面近傍チャンク(Halo)
                p = (x, y, z)[ax]
                for s, edge in ((-1, 0), (1, CHUNK - 1)):
                    if p % CHUNK == edge and 0 <= p + s < self.dims[ax]:
                        n = [x // CHUNK, y // CHUNK, z // CHUNK]
                        n[ax] = (p + s) // CHUNK
                        out.add(tuple(int(v) for v in n))
        return {tuple(int(v) for v in t) for t in out}

    def apply_damage(self, event: DamageEvent, _rec: Optional[StepRecord] = None) -> DamageResult:
        idx, dmg = event.footprint(self.dims)
        vis, mat, fl, dm = (self._flat(self.visual), self._flat(self.material),
                            self._flat(self.flags), self._flat(self.damage))
        ok = (vis[idx] > 0) & self._destructible[mat[idx]] & ((fl[idx] & FLAG_PROTECTED) == 0)
        idx, dmg = idx[ok], dmg[ok]
        if _rec is not None:
            for i in idx.tolist():
                _rec.damage_prior.setdefault(i, int(dm[i]))
        newd = np.minimum(dm[idx].astype(np.int64) + dmg, 65535)
        dm[idx] = newd.astype(np.uint16)
        broken = idx[newd >= self._durability[mat[idx]]]
        if _rec is not None:
            for i in broken.tolist():
                _rec.prior[i] = (int(vis[i]), int(mat[i]), int(fl[i]))
        vis[broken] = 0
        mat[broken] = 0
        fl[broken] = 0
        return DamageResult(broken, self._chunks_for(broken))

    # --- 支持 ---------------------------------------------------------------
    def freeze_baseline_exemptions(self):
        """現状態の張り出し違反を免除フラグにする（初期健全性）。"""
        solid = self.visual > 0
        anchor = (self.flags & FLAG_ANCHOR) != 0
        cant = self._cantilever[self.material]
        viol = support.cantilever_violations(solid, anchor, cant, np.zeros_like(solid))
        self.flags[viol] |= FLAG_EXEMPT

    def evaluate_support(self, mode: str) -> List[np.ndarray]:
        comps = support.evaluate(self.visual > 0, self.flags, self._cantilever[self.material], mode)
        return [c[:, 0] + self.dims[0] * (c[:, 1] + self.dims[1] * c[:, 2]) for c in comps]

    # --- 1イベント: ダメージ→支持→分離 --------------------------------------
    def step(self, event: DamageEvent, mode: str = "B") -> StepRecord:
        rec = StepRecord(event, np.zeros(0, np.int64), [], set())
        res = self.apply_damage(event, rec)
        rec.removed_by_damage = res.removed
        rec.dirty_chunks |= res.dirty_chunks
        vis, mat, fl = self._flat(self.visual), self._flat(self.material), self._flat(self.flags)
        for comp in self.evaluate_support(mode):
            comp = np.sort(comp)
            rec.detached.append(comp)
            rec.detached_payload.append((vis[comp].copy(), mat[comp].copy()))
            for i in comp.tolist():
                rec.prior[i] = (int(vis[i]), int(mat[i]), int(fl[i]))
            vis[comp] = 0
            mat[comp] = 0
            fl[comp] = 0
            rec.dirty_chunks |= self._chunks_for(comp)
        self.log.append(rec)
        return rec

    def undo(self) -> bool:
        if not self.log:
            return False
        rec = self.log.pop()
        vis, mat, fl, dm = (self._flat(self.visual), self._flat(self.material),
                            self._flat(self.flags), self._flat(self.damage))
        for i, (v, m, f) in rec.prior.items():
            vis[i], mat[i], fl[i] = v, m, f
        for i, d in rec.damage_prior.items():
            dm[i] = d
        return True

    def log_size_bytes(self) -> int:
        """疎差分の概算(除去voxel: idx4+値3B, ダメージ: idx4+2B)。"""
        return sum(7 * len(r.prior) + 6 * len(r.damage_prior) for r in self.log)
