"""R13-S02: 可変ストレージ・ダメージ・支持判定・状態ログ（参照実装, 人工欠陥ベース）。"""
import unittest

import numpy as np

from scripts.r13_destructible.damage import DamageEvent
from scripts.r13_destructible.materials import material_ids_by_name
from scripts.r13_destructible.vgrid import FLAG_ANCHOR, FLAG_PROTECTED
from scripts.r13_destructible.volume import MutableVolume

M = material_ids_by_name()


def make(shape, fill=None, mat="masonry_stone", anchor_z0=True):
    vis = np.zeros(shape, np.uint8)
    material = np.zeros(shape, np.uint8)
    flags = np.zeros(shape, np.uint8)
    if fill is not None:
        vis[fill] = 1
        material[fill] = M[mat]
    if anchor_z0:
        flags[:, :, 0][vis[:, :, 0] > 0] |= FLAG_ANCHOR
    return MutableVolume(vis, material, flags)


class DamageTest(unittest.TestCase):
    def test_sphere_removes_voxels_when_power_exceeds_durability(self):
        v = make((9, 9, 9), (slice(None),) * 3, "soil")  # soil durability=25
        res = v.apply_damage(DamageEvent("sphere", (4, 4, 4), 2.0, 200.0))
        self.assertGreater(res.removed.size, 0)
        self.assertEqual(v.occupied_count(), 9 ** 3 - res.removed.size)
        self.assertFalse(v.is_solid(4, 4, 4))
        self.assertTrue(v.is_solid(0, 0, 8))

    def test_weak_hits_accumulate_damage_then_break(self):
        v = make((5, 5, 5), (slice(None),) * 3, "masonry_stone")  # durability 80
        e = DamageEvent("sphere", (2, 2, 2), 0.6, 50.0)
        self.assertEqual(v.apply_damage(e).removed.size, 0)
        self.assertEqual(v.apply_damage(e).removed.size, 1)

    def test_protected_and_indestructible_are_immune(self):
        v = make((5, 5, 5), (slice(None),) * 3, "masonry_stone")
        v.flags[2, 2, 2] |= FLAG_PROTECTED
        v.material[1, 2, 2] = M["bedrock"]
        res = v.apply_damage(DamageEvent("sphere", (2, 2, 2), 3.0, 1e6))
        self.assertTrue(v.is_solid(2, 2, 2))
        self.assertTrue(v.is_solid(1, 2, 2))
        self.assertGreater(res.removed.size, 0)

    def test_boundary_edit_dirties_neighbour_chunk_halo(self):
        v = make((32, 16, 16), (slice(None),) * 3, "soil")
        res = v.apply_damage(DamageEvent("sphere", (16, 8, 8), 0.4, 1e6))  # x=16 は chunk(1,0,0) の最初
        self.assertIn((1, 0, 0), res.dirty_chunks)
        self.assertIn((0, 0, 0), res.dirty_chunks)

    def test_box_event(self):
        v = make((8, 8, 8), (slice(None),) * 3, "soil")
        res = v.apply_damage(DamageEvent("box", (4, 4, 4), (1.0, 1.0, 1.0), 1e6))
        self.assertEqual(res.removed.size, 27)


class SupportTest(unittest.TestCase):
    def test_intact_structure_has_no_detachment(self):
        v = make((8, 8, 8), (slice(None), slice(None), slice(0, 4)))
        self.assertEqual(v.evaluate_support("B"), [])
        self.assertEqual(v.evaluate_support("C"), [])

    def test_cutting_pillar_detaches_the_beam(self):
        v = make((12, 4, 8), (slice(2, 10), slice(1, 3), slice(0, 6)))
        v.apply_damage(DamageEvent("box", (6, 2, 2), (5, 5, 0.5), 1e6))  # z=2 層を全断
        comps = v.evaluate_support("B")
        self.assertEqual(len(comps), 1)
        self.assertEqual(comps[0].size, 8 * 2 * 3)  # z=3..5 の上部

    def test_diagonal_corner_contact_is_not_support(self):
        v = make((6, 6, 6))
        v.set_voxel(0, 0, 0, 1, M["masonry_stone"]); v.flags[0, 0, 0] |= FLAG_ANCHOR
        v.set_voxel(1, 1, 1, 1, M["masonry_stone"])
        comps = v.evaluate_support("B")
        self.assertEqual(sum(c.size for c in comps), 1)

    def test_cantilever_mode_c_cuts_long_overhang_but_baseline_is_exempt(self):
        v = make((20, 4, 6), (slice(0, 3), slice(0, 4), slice(0, 4)))
        for x in range(3, 15):  # 12vox の張り出し床 (z=3)
            for y in range(4):
                v.set_voxel(x, y, 3, 1, M["masonry_stone"])
        v.freeze_baseline_exemptions()           # 初期状態の違反は免除（初期健全性）
        self.assertEqual(v.evaluate_support("C"), [])
        # 免除された張り出しの根元を1列削っても連結していれば保持
        v2 = make((20, 4, 6), (slice(0, 3), slice(0, 4), slice(0, 4)))
        for x in range(3, 15):
            for y in range(4):
                v2.set_voxel(x, y, 3, 1, M["masonry_stone"])
        comps = v2.evaluate_support("C")        # 免除なし: 張り出し限界(4vox)を超える部分が落ちる
        self.assertGreater(sum(c.size for c in comps), 0)


class StateLogTest(unittest.TestCase):
    def events(self):
        return [DamageEvent("sphere", (6, 2, 2), 1.5, 1e6), DamageEvent("box", (3, 2, 1), (1, 3, 1), 1e6)]

    def fresh(self):
        return make((12, 4, 8), (slice(2, 10), slice(1, 3), slice(0, 6)))

    def test_undo_restores_exact_state_hash(self):
        v = self.fresh()
        h0 = v.state_hash()
        for e in self.events():
            v.step(e, mode="B")
        self.assertNotEqual(v.state_hash(), h0)
        while v.undo():
            pass
        self.assertEqual(v.state_hash(), h0)

    def test_same_events_same_state_deterministic(self):
        a, b = self.fresh(), self.fresh()
        for e in self.events():
            a.step(e, "B"); b.step(e, "B")
        self.assertEqual(a.state_hash(), b.state_hash())

    def test_occupancy_accounting_has_no_double_count(self):
        v = self.fresh()
        n0 = v.occupied_count()
        rec = v.step(DamageEvent("box", (6, 2, 2), (5, 5, 0.5), 1e6), "B")
        removed = rec.removed_by_damage.size
        detached = sum(c.size for c in rec.detached)
        self.assertEqual(v.occupied_count(), n0 - removed - detached)
        self.assertEqual(len(set(rec.removed_by_damage.tolist()) & set(np.concatenate(rec.detached).tolist())), 0)

    def test_log_is_sparse(self):
        v = self.fresh()
        v.step(self.events()[0], "B")
        self.assertLess(v.log_size_bytes(), 4096)


if __name__ == "__main__":
    unittest.main()


class RealAssetSoundnessTest(unittest.TestCase):
    """実アセット（港町v3の生成時占有）で、無損傷時に誤崩落しないことを確認する。"""

    ASSETS = ["crate", "barrel", "lamp", "cottage_s", "cottage_l", "chapel", "lighthouse", "pier"]

    @classmethod
    def setUpClass(cls):
        import os
        from pathlib import Path
        cls.dir = Path(os.environ.get("R13_ASSET_DIR", Path(__file__).resolve().parents[1] / "outputs" / "r13_assets"))

    def _volume(self, name):
        from scripts.r13_destructible.sidecar import load_sidecar
        js = self.dir / f"{name}.destruct.json"
        if not js.exists():
            self.skipTest(f"{js} が無い（scripts/build_r13_sidecars.py で生成）")
        sc = load_sidecar(js)
        return MutableVolume(sc.visual, sc.material, sc.flags)

    def test_intact_assets_do_not_collapse_in_mode_b_and_c_after_baseline_freeze(self):
        for name in self.ASSETS:
            v = self._volume(name)
            self.assertEqual(v.evaluate_support("B"), [], name)
            v.freeze_baseline_exemptions()
            self.assertEqual(v.evaluate_support("C"), [], name)

    def test_mode_c_without_exemption_flags_false_positives_on_intact_assets(self):
        """初期健全性の免除が必要であることの記録（無免除だと無損傷でも張り出し違反が出る）。"""
        v = self._volume("lighthouse")
        self.assertGreater(sum(c.size for c in v.evaluate_support("C")), 0)

    def test_cutting_a_cottage_wall_loses_only_disconnected_parts(self):
        v = self._volume("cottage_s")
        n0 = v.occupied_count()
        rec = v.step(DamageEvent("box", (24, 4, 12), (30, 3, 2), 1e6), "B")
        self.assertEqual(v.occupied_count(), n0 - rec.removed_by_damage.size - sum(c.size for c in rec.detached))
        while v.undo():
            pass
        self.assertEqual(v.occupied_count(), n0)
