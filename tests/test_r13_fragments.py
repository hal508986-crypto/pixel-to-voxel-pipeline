"""R13-S03: 分離成分→剛体クラスタ（Compound Box）・極小破片の演出降格・占有/質量収支。"""
import unittest

import numpy as np

from scripts.r13_destructible.fragments import (FragmentConfig, box_cover, build_fragments, inertia_tensor,
                                                split_connected_clusters)
from scripts.r13_destructible.materials import material_ids_by_name

M = material_ids_by_name()
T = 24


def comp_from_mask(mask, dims):
    c = np.argwhere(mask)
    idx = c[:, 0] + dims[0] * (c[:, 1] + dims[1] * c[:, 2])
    return np.sort(idx)


def payload(idx, mat="masonry_stone"):
    return np.full(idx.shape, 1, np.uint8), np.full(idx.shape, M[mat], np.uint8)


def is_connected6(coords):
    s = {tuple(c) for c in coords.tolist()}
    start = next(iter(s))
    seen, st = {start}, [start]
    while st:
        x, y, z = st.pop()
        for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
            n = (x + d[0], y + d[1], z + d[2])
            if n in s and n not in seen:
                seen.add(n); st.append(n)
    return len(seen) == len(s)


class BoxCoverTest(unittest.TestCase):
    def test_l_shape_cover_is_exact_and_disjoint(self):
        m = np.zeros((6, 6, 3), bool)
        m[0:6, 0:2, :] = True
        m[0:2, 2:6, :] = True
        boxes = box_cover(np.argwhere(m))
        vox = set()
        for lo, hi in boxes:
            for x in range(lo[0], hi[0] + 1):
                for y in range(lo[1], hi[1] + 1):
                    for z in range(lo[2], hi[2] + 1):
                        self.assertNotIn((x, y, z), vox)
                        vox.add((x, y, z))
        self.assertEqual(vox, {tuple(c) for c in np.argwhere(m).tolist()})
        self.assertLessEqual(len(boxes), 3)


class InertiaTest(unittest.TestCase):
    def test_cube_inertia_matches_analytic(self):
        n = 4
        coords = np.argwhere(np.ones((n, n, n), bool)).astype(float)
        mass = np.full(len(coords), 2.0)
        I = inertia_tensor(coords, mass, voxel_size=1.0)
        M_tot, a = 2.0 * n ** 3, float(n)
        self.assertAlmostEqual(I[0, 0], M_tot * (a * a + a * a) / 12, places=6)
        self.assertAlmostEqual(I[0, 1], 0.0, places=9)


class ClusterTest(unittest.TestCase):
    def test_big_slab_splits_into_connected_bounded_clusters(self):
        m = np.zeros((40, 20, 4), bool)
        m[:, :, :3] = True            # 2400 vox の屋根相当
        coords = np.argwhere(m)
        groups = split_connected_clusters(coords, max_voxels=512)
        self.assertGreater(len(groups), 1)
        self.assertEqual(sum(len(g) for g in groups), len(coords))
        self.assertTrue(all(len(g) <= 512 for g in groups))
        self.assertTrue(all(is_connected6(coords[g]) for g in groups))
        self.assertEqual(len(np.unique(np.concatenate(groups))), len(coords))

    def test_not_one_body_per_voxel(self):
        m = np.zeros((40, 20, 4), bool)
        m[:, :, :3] = True
        dims = (40, 20, 4)
        frags = build_fragments([comp_from_mask(m, dims)], [payload(comp_from_mask(m, dims))], dims, T,
                                FragmentConfig(max_cluster_voxels=512))
        self.assertLess(len(frags.bodies), 40)
        self.assertEqual(sum(len(b.voxel_idx) for b in frags.bodies), 2400)


class AdaptiveClusterTest(unittest.TestCase):
    def test_large_collapse_keeps_mass_in_bodies_not_particles(self):
        dims = (60, 40, 20)
        m = np.ones(dims, bool)
        idx = comp_from_mask(m, dims)
        f = build_fragments([idx], [payload(idx)], dims, T, FragmentConfig(max_bodies=32))
        self.assertLessEqual(len(f.bodies), 32)
        self.assertEqual(f.particle_voxel_count, 0)
        self.assertEqual(sum(len(b.voxel_idx) for b in f.bodies), idx.size)


class BuildFragmentsTest(unittest.TestCase):
    def test_tiny_pieces_become_particles_not_bodies(self):
        dims = (10, 10, 10)
        m = np.zeros(dims, bool)
        m[1, 1, 1] = m[1, 1, 2] = m[1, 1, 3] = True
        idx = comp_from_mask(m, dims)
        f = build_fragments([idx], [payload(idx)], dims, T, FragmentConfig())
        self.assertEqual(len(f.bodies), 0)
        self.assertEqual(f.particle_voxel_count, 3)

    def test_body_cap_demotes_overflow_with_exact_accounting(self):
        dims = (60, 6, 6)
        comps, pays = [], []
        for k in range(10):
            m = np.zeros(dims, bool)
            m[k * 6:k * 6 + 4, 0:4, 0:4] = True
            idx = comp_from_mask(m, dims)
            comps.append(idx); pays.append(payload(idx))
        f = build_fragments(comps, pays, dims, T, FragmentConfig(max_bodies=4))
        self.assertEqual(len(f.bodies), 4)
        total = sum(c.size for c in comps)
        self.assertEqual(sum(len(b.voxel_idx) for b in f.bodies) + f.particle_voxel_count, total)
        all_idx = np.concatenate([b.voxel_idx for b in f.bodies] + [f.particle_idx])
        self.assertEqual(len(np.unique(all_idx)), total)  # 二重計上なし

    def test_mass_and_com(self):
        dims = (8, 8, 8)
        m = np.zeros(dims, bool)
        m[2:6, 2:6, 2:6] = True
        idx = comp_from_mask(m, dims)
        f = build_fragments([idx], [payload(idx, "masonry_stone")], dims, T, FragmentConfig())
        b = f.bodies[0]
        self.assertAlmostEqual(b.mass_kg, 64 * 2400 * (1 / T) ** 3, places=6)
        self.assertTrue(np.allclose(b.com_vox, [3.5, 3.5, 3.5]))
        self.assertGreater(len(b.boxes), 0)
        self.assertEqual(len(b.boxes), 1)


if __name__ == "__main__":
    unittest.main()
