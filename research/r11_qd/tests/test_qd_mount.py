"""R11-S04: QD 片手剣を正式素体の Weapon_R へ装着し、既存監査（Khronos・骨境界・剛体・基本4モーション不変等）を通す。"""
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
HAVE_TOOLS = (ROOT / "external" / "gltf-validator" / "node_modules" / "gltf-validator").exists()


@unittest.skipUnless(HAVE_TOOLS, "Khronos validator が未導入")
class MountTest(unittest.TestCase):
    def test_default_midpoint_sword_mounts_and_passes_audit(self):
        from research.r11_qd.qd.mount import mount_and_audit
        from research.r11_qd.qd.registry import build
        asset = build("sword1h")[0]().generate(np.full(11, 0.5), 1, asset_id="mid")
        with tempfile.TemporaryDirectory() as d:
            r = mount_and_audit(asset, Path(d), "mid")
        self.assertEqual((r["cross_bone_merged_triangles"], r["non_rigid_vertices"]), (0, 0))
        self.assertEqual((r["khronos_errors"], r["khronos_warnings"]), (0, 0))
        self.assertTrue(r["all_gates_passed"], r["audit_gates"])


if __name__ == "__main__":
    unittest.main()
