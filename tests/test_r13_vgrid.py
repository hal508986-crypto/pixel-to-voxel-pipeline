"""R13-S01: .vgrid バイナリ契約（往復・破損検出・範囲検証）。"""
import unittest

import numpy as np

from scripts.r13_destructible.vgrid import VgridError, pack_vgrid, unpack_vgrid, rle_decode, rle_encode


def sample():
    rng = np.random.default_rng(1)
    vis = rng.integers(0, 6, (5, 4, 3), dtype=np.uint8)
    mat = (vis > 0).astype(np.uint8) * 2
    flags = np.zeros_like(vis)
    flags[:, :, 0] = 1
    return vis, mat, flags


class RleTest(unittest.TestCase):
    def test_roundtrip_long_runs_over_u16(self):
        data = np.zeros(70000, dtype=np.uint8)
        data[100:90000 // 2] = 7
        self.assertTrue(np.array_equal(rle_decode(rle_encode(data), data.size), data))


class VgridTest(unittest.TestCase):
    def test_roundtrip(self):
        vis, mat, flags = sample()
        out = unpack_vgrid(pack_vgrid(vis, mat, flags))
        for a, b in zip((vis, mat, flags), out):
            self.assertTrue(np.array_equal(a, b))

    def test_truncated_is_rejected(self):
        vis, mat, flags = sample()
        with self.assertRaises(VgridError):
            unpack_vgrid(pack_vgrid(vis, mat, flags)[:-5])

    def test_bad_magic_is_rejected(self):
        vis, mat, flags = sample()
        blob = bytearray(pack_vgrid(vis, mat, flags))
        blob[0] = 0
        with self.assertRaises(VgridError):
            unpack_vgrid(bytes(blob))

    def test_rle_length_mismatch_is_rejected(self):
        with self.assertRaises(VgridError):
            rle_decode(rle_encode(np.ones(10, np.uint8)), 11)

    def test_shape_mismatch_between_arrays_is_rejected(self):
        vis, mat, flags = sample()
        with self.assertRaises(VgridError):
            pack_vgrid(vis, mat[:, :, :2], flags)


if __name__ == "__main__":
    unittest.main()


class GeneratedHeaderTest(unittest.TestCase):
    def test_cpp_materials_header_is_in_sync_with_json(self):
        import subprocess, sys
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        r = subprocess.run([sys.executable, str(root / "scripts" / "gen_r13_materials_header.py"), "--check"])
        self.assertEqual(r.returncode, 0, "viewer/src/destructible_materials_gen.h が古い: scripts/gen_r13_materials_header.py を実行")
