import json
import unittest
from pathlib import Path

import numpy as np

from scripts.humanoid_rig3h import build_clips_from_config, evaluate_fk, quat_rotate, verify_rig_parts
from scripts.procedural_archer import INDEX as ARCHER_INDEX, build_archer, build_archer_parts
from scripts.procedural_heavy_knight import INDEX as KNIGHT_INDEX, build_heavy_knight, build_heavy_knight_parts
from scripts.procedural_mage import INDEX as MAGE_INDEX, build_mage, build_mage_parts
from scripts.procedural_statues import _largest_component


CONFIG = Path(__file__).resolve().parents[1] / "configs"


def _load_job(prefix):
    skel = json.loads((CONFIG / f"{prefix}_skeleton.json").read_text(encoding="utf-8"))
    anim = json.loads((CONFIG / f"{prefix}_animations.json").read_text(encoding="utf-8"))
    return skel["bones"], build_clips_from_config(anim)


class PartyJobsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jobs = {
            "archer": (*_load_job("archer"), build_archer_parts(ARCHER_INDEX), build_archer(ARCHER_INDEX), ARCHER_INDEX),
            "mage": (*_load_job("mage"), build_mage_parts(MAGE_INDEX), build_mage(MAGE_INDEX), MAGE_INDEX),
            "heavy_knight": (*_load_job("heavy_knight"), build_heavy_knight_parts(KNIGHT_INDEX), build_heavy_knight(KNIGHT_INDEX), KNIGHT_INDEX),
        }

    def test_all_three_jobs_grounded_connected_and_rig_valid(self):
        for name, (bones, clips, parts, grid, idx) in self.jobs.items():
            with self.subTest(job=name):
                verify_rig_parts(parts, bones)
                occ_z = np.flatnonzero(grid.any(axis=(0, 1)))
                self.assertEqual(int(occ_z[0]), 0)
                z0 = grid[:, :, 0] > 0
                self.assertGreater(np.count_nonzero(z0[:48, :]), 25)
                self.assertGreater(np.count_nonzero(z0[48:, :]), 25)
                # 抜刀/矢など隠し装備を除いた本体が単一連結成分
                body = np.zeros_like(grid, dtype=bool)
                for pname, g in parts.items():
                    if name == "archer" and pname == "Weapon_R":
                        continue
                    body |= g > 0
                self.assertEqual(_largest_component(body).sum(), body.sum())
                # 全クリップ 24fps・始端＝終端・足首アニメあり
                valid_bones = {b["name"] for b in bones}
                for cname, clip in clips.items():
                    self.assertTrue(clip["bones"].keys() <= valid_bones)
                    self.assertIn("Foot_L", clip["bones"])
                    self.assertIn("Foot_R", clip["bones"])
                    for bname, keys in clip["bones"].items():
                        times = np.array([k["time"] for k in keys])
                        np.testing.assert_allclose(np.diff(times), 1.0 / 24.0)
                        np.testing.assert_allclose(keys[0]["euler"], keys[-1]["euler"], atol=1e-8)
                        np.testing.assert_allclose(keys[0]["offset"], keys[-1]["offset"], atol=1e-8)
                        np.testing.assert_allclose(keys[0]["scale"], keys[-1]["scale"], atol=1e-8)

    def test_archer_signature_details_and_bow_fk(self):
        bones, clips, parts, grid, idx = self.jobs["archer"]
        # エルフ耳が顔左右（x<30 / x>66）へ突出
        head = parts["Head"]
        self.assertGreater(np.count_nonzero(head[:30, :, 72:78]), 4)
        self.assertGreater(np.count_nonzero(head[66:, :, 72:78]), 4)
        # 背負い矢筒＋白羽根、左手リカーブボウ、右手矢が存在
        self.assertGreater((parts["Quiver"] > 0).sum(), 250)
        self.assertGreater((parts["Offhand_L"] > 0).sum(), 200)
        self.assertGreater((parts["Weapon_R"] > 0).sum(), 80)
        # 矢は Idle で極小、BowShoot ピークで瞬間出現
        self.assertLess(clips["Idle"]["bones"]["Weapon_R"][0]["scale"][0], 0.01)
        self.assertGreater(clips["BowShoot"]["bones"]["Weapon_R"][20]["scale"][0], 0.99)
        # BowShoot ピークで弓の上下軸 (+Z) が垂直付近を保ち、矢先 (-Y) が前方を向く
        _, wrot = evaluate_fk(bones, clips["BowShoot"], 20)
        bow_up = quat_rotate(wrot["Offhand_L"], np.array([0.0, 0.0, 1.0]))
        self.assertGreater(bow_up[2], 0.70, f"弓が垂直構えになっていません: {bow_up}")

    def test_mage_signature_details_and_staff_fk(self):
        bones, clips, parts, grid, idx = self.jobs["mage"]
        # 大つばとんがり魔導帽（全高 >= 118 vox・幅 >= 54 vox）と星・エメラルド宝玉
        head = parts["Head"]
        occ_z = np.flatnonzero(head.any(axis=(0, 1)))
        occ_x = np.flatnonzero(head.any(axis=(1, 2)))
        self.assertGreaterEqual(int(occ_z[-1]), 118)
        self.assertGreaterEqual(int(occ_x[-1] - occ_x[0]), 54)
        self.assertGreater(np.count_nonzero(parts["Weapon_R"] == idx["gem_l"]), 10)
        self.assertGreater((parts["Offhand_L"] > 0).sum(), 250)
        # StaffCast ピークで杖先が前方 (-Y) を向く
        staff_axis = np.array([0.0, -0.22, 0.975])
        staff_axis /= np.linalg.norm(staff_axis)
        _, wrot = evaluate_fk(bones, clips["StaffCast"], 22)
        sdir = quat_rotate(wrot["Weapon_R"], staff_axis)
        self.assertLess(sdir[1], -0.45, f"魔導杖が前方を向いていません: {sdir}")

    def test_heavy_knight_signature_details_and_weapons_fk(self):
        bones, clips, parts, grid, idx = self.jobs["heavy_knight"]
        # 深紅羽根飾り・マント・カイト大盾・ブロード大剣が存在
        self.assertGreater((parts["Plume"] > 0).sum(), 400)
        self.assertGreater((parts["Cape"] > 0).sum(), 600)
        self.assertGreater((parts["Offhand_L"] > 0).sum(), 600)
        self.assertGreater((parts["Weapon_R"] > 0).sum(), 400)
        # Guard ピークでカイト大盾の前面 (+X) が正面 (-Y) かつ垂直 (+Z) を向く
        _, wrot_g = evaluate_fk(bones, clips["Guard"], 16)
        sh_face = quat_rotate(wrot_g["Offhand_L"], np.array([1.0, 0.0, 0.0]))
        sh_up = quat_rotate(wrot_g["Offhand_L"], np.array([0.0, 0.0, 1.0]))
        self.assertLess(sh_face[1], -0.75, f"大盾の前面が正面を向いていません: {sh_face}")
        self.assertGreater(sh_up[2], 0.85, f"大盾が垂直に構えられていません: {sh_up}")
        # HeavySlash ピークで大剣が前方 (-Y) を向いている
        sword_axis = np.array([0.0, -0.30, 0.954])
        sword_axis /= np.linalg.norm(sword_axis)
        _, wrot = evaluate_fk(bones, clips["HeavySlash"], 21)
        bdir = quat_rotate(wrot["Weapon_R"], sword_axis)
        self.assertLess(bdir[1], -0.45, f"大剣が前方を向いていません: {bdir}")


if __name__ == "__main__":
    unittest.main()
