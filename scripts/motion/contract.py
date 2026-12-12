"""SkeletonContract: 正式素体（GLB / Rig）から読む骨格契約アダプタ。

骨格の正本は素体側（GLB）。ここは階層・レスト位置・FK を提供する読み取り専用ビューで、
種族固有の骨格を複製・共通化しない。IK / 二次動作 / メトリクスが共通に使う。

前提: スキン対象ジョイントのレスト回転が恒等、レストスケールが 1。
満たさない素体は黙って誤角度を出さず ContractError にする。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gltf_rig_eval import Rig, load_rig  # noqa: E402

from . import qmath  # noqa: E402


class ContractError(ValueError):
    """素体がモーション基盤の前提（恒等レスト回転など）を満たさない。"""


@dataclass
class SkeletonContract:
    names: list[str]
    parents: dict[str, str | None]
    rest_local_t: dict[str, np.ndarray]
    rest_world_pos: dict[str, np.ndarray]
    source: str = ""
    _children: dict[str, list[str]] = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------ 構築
    @classmethod
    def from_glb(cls, path: Path | str) -> "SkeletonContract":
        return cls.from_rig(load_rig(Path(path)))

    @classmethod
    def from_rig(cls, rig: Rig, *, tol: float = 1e-6) -> "SkeletonContract":
        joint_nodes = list(rig.joints)
        jset = set(joint_nodes)
        names = [rig.names[n] for n in joint_nodes]
        if len(set(names)) != len(names):
            raise ContractError("ジョイント名が重複しています")
        for n in joint_nodes:
            nm = rig.names[n]
            if rig.rest_matrix[n] is not None:
                raise ContractError(f"{nm}: node.matrix 指定のレストは未対応（TRS 分解済みの素体のみ）")
            if qmath.angle_deg(rig.rest_q[n], qmath.IDENTITY) > 1e-4:
                raise ContractError(f"{nm}: レスト回転が恒等ではありません（IK のチェーン→四元数変換は恒等レスト前提）")
            if np.abs(np.asarray(rig.rest_s[n]) - 1.0).max() > tol:
                raise ContractError(f"{nm}: レストスケールが 1 ではありません")
        parents: dict[str, str | None] = {}
        rest_t: dict[str, np.ndarray] = {}
        world: dict[str, np.ndarray] = {}
        for n in rig.order:
            if n not in jset:
                continue
            nm = rig.names[n]
            p = rig.parents[n]
            pname = rig.names[p] if p >= 0 and p in jset else None
            parents[nm] = pname
            rest_t[nm] = np.asarray(rig.rest_t[n], dtype=np.float64)
            world[nm] = rest_t[nm] + (world[pname] if pname else 0.0)
        ordered = [nm for nm in (rig.names[n] for n in rig.order if n in jset)]
        c = cls(names=ordered, parents=parents, rest_local_t=rest_t, rest_world_pos=world, source=str(rig.path.name))
        c._children = {nm: [] for nm in ordered}
        for nm in ordered:
            if parents[nm]:
                c._children[parents[nm]].append(nm)
        return c

    # ------------------------------------------------------------ 照会
    def parent_of(self, name: str) -> str | None:
        return self.parents[name]

    def children_of(self, name: str) -> list[str]:
        return list(self._children[name])

    def rest_world(self, name: str) -> np.ndarray:
        return self.rest_world_pos[name].copy()

    def length(self, name: str) -> float:
        """ボーン長 = 最初の子までの距離（葉は 0）。"""
        ch = self._children[name]
        return float(np.linalg.norm(self.rest_world_pos[ch[0]] - self.rest_world_pos[name])) if ch else 0.0

    # ------------------------------------------------------------ FK
    def fk(self, rot: dict[str, np.ndarray], trans: dict[str, np.ndarray] | None = None):
        """ローカル回転（既定は恒等）とローカル移動（既定はレスト）から全ボーンのワールド位置・回転を返す。"""
        trans = trans or {}
        pos: dict[str, np.ndarray] = {}
        wrot: dict[str, np.ndarray] = {}
        for nm in self.names:
            q = qmath.qnorm(rot[nm]) if nm in rot else qmath.IDENTITY
            t = np.asarray(trans[nm], dtype=np.float64) if nm in trans else self.rest_local_t[nm]
            p = self.parents[nm]
            if p is None:
                pos[nm], wrot[nm] = t.copy(), q
            else:
                pos[nm] = pos[p] + qmath.rotate(wrot[p], t)
                wrot[nm] = qmath.qnorm(qmath.mul(wrot[p], q))
        return pos, wrot
