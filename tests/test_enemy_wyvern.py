"""浮遊ワイバーン（build_enemy_wyvern）の造形・リグ・常時浮遊ゲートの単体テスト。"""

import unittest

import numpy as np

from scripts.build_enemy_wyvern import (
    BONES,
    CLIP_NAMES,
    INDEX,
    VOX_PER_METER,
    build_wyvern_clips,
    build_wyvern_parts,
    hover_report,
    verify_hover,
)
from scripts.humanoid_rig3h import evaluate_fk, quat_rotate, verify_rig_parts
from scripts.procedural_statues import _largest_component


EXPECTED_BONES = [
    "Root", "Body", "Neck", "Head", "Jaw",
    "WingInner_L", "WingOuter_L", "WingInner_R", "WingOuter_R",
    "Leg_L", "Leg_R", "Tail1", "Tail2", "TailTip",
]


def _world_points(bones, clip, frame, part_points):
    """剛体 FK で各パーツの代表点をワールド（ボクセル空間）へ写す。"""
    wpos, wrot = evaluate_fk(bones, clip, frame)
    pivots = {b["name"]: np.array(b["pivot"], dtype=float) for b in bones}
    return {
        name: np.array([wpos[name] + quat_rotate(wrot[name], p - pivots[name]) for p in pts])
        for name, pts in part_points.items()
    }


class WyvernTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bones = BONES
        cls.clips = build_wyvern_clips()
        cls.parts = build_wyvern_parts()

    def test_skeleton_and_clip_contract(self):
        self.assertEqual([b["name"] for b in self.bones], EXPECTED_BONES)
        parents = {b["name"]: b["parent"] for b in self.bones}
        self.assertIsNone(parents["Root"])
        self.assertEqual(parents["Body"], "Root")
        self.assertEqual(parents["Jaw"], "Head")
        self.assertEqual(parents["WingOuter_L"], "WingInner_L")
        self.assertEqual(parents["TailTip"], "Tail2")
        self.assertEqual(list(self.clips), ["Idle", "Fly", "TailWhip", "FireballSpit"])
        self.assertEqual(list(self.clips), list(CLIP_NAMES))
        self.assertTrue(self.clips["Idle"]["loop"])
        self.assertTrue(self.clips["Fly"]["loop"])
        self.assertFalse(self.clips["TailWhip"]["loop"])
        self.assertFalse(self.clips["FireballSpit"]["loop"])
        # 実機の火炎ブレスは 0.85s まで溜め・2.75s まで噴射なので、それを覆う尺が必要
        self.assertGreaterEqual(self.clips["FireballSpit"]["duration"], 2.9)

    def test_parts_valid_grounded_and_connected(self):
        verify_rig_parts(self.parts, self.bones)
        union = np.zeros_like(next(iter(self.parts.values())), dtype=bool)
        for g in self.parts.values():
            union |= g > 0
        occ_z = np.flatnonzero(union.any(axis=(0, 1)))
        # 正規化スケール（1 vox = 1/70 m）を保証するため、静止姿勢の最下点は z=0
        self.assertEqual(int(occ_z[0]), 0)
        self.assertEqual(_largest_component(union).sum(), union.sum())
        # 翼開長 ~2.5m・全長 ~2.2m
        occ_x = np.flatnonzero(union.any(axis=(1, 2)))
        occ_y = np.flatnonzero(union.any(axis=(0, 2)))
        span = (occ_x[-1] - occ_x[0] + 1) / VOX_PER_METER
        length = (occ_y[-1] - occ_y[0] + 1) / VOX_PER_METER
        self.assertGreater(span, 2.3)
        self.assertLess(span, 2.7)
        self.assertGreater(length, 2.0)
        self.assertLess(length, 2.45)

    def test_palette_details(self):
        gold = [INDEX[n] for n in ("gold_d", "gold_m", "gold_l")]
        teal = [INDEX[n] for n in ("teal_s", "teal_d", "teal_m", "teal_l")]
        membrane = [INDEX[n] for n in ("mem_d", "mem_m", "mem_l")]
        self.assertGreater(np.isin(self.parts["Body"], gold).sum(), 300)
        self.assertGreater(np.isin(self.parts["Body"], teal).sum(), 2000)
        for side in ("L", "R"):
            self.assertGreater(np.isin(self.parts[f"WingInner_{side}"], membrane).sum(), 1500)
            self.assertGreater(np.isin(self.parts[f"WingOuter_{side}"], membrane).sum(), 1500)
        self.assertGreater(np.isin(self.parts["Head"], [INDEX["eye_glow"], INDEX["eye_core"]]).sum(), 8)
        self.assertGreater(np.isin(self.parts["Jaw"], [INDEX["fire_glow"], INDEX["fire_core"]]).sum(), 20)
        self.assertGreater(np.isin(self.parts["Jaw"], [INDEX["tooth"]]).sum(), 6)
        self.assertGreater(np.isin(self.parts["TailTip"], [INDEX["crim_d"], INDEX["crim_m"], INDEX["crim_l"]]).sum(), 60)

    def test_body_hover_offset_on_every_frame(self):
        for cname, clip in self.clips.items():
            self.assertIn("Body", clip["bones"], cname)
            for key in clip["bones"]["Body"]:
                self.assertGreater(key["offset"][2] / VOX_PER_METER, 0.8, cname)

    def test_constant_hover_clearance(self):
        verify_hover(self.parts, self.bones, self.clips)
        report = hover_report(self.parts, self.bones, self.clips)
        for cname, r in report.items():
            self.assertGreaterEqual(r["core_min_m"], 0.85, cname)
            self.assertLessEqual(r["core_min_m"], 1.25, cname)
            self.assertGreaterEqual(r["all_min_m"], 0.6, cname)

    def test_keys_loop_back_to_start(self):
        for cname, clip in self.clips.items():
            for bname, keys in clip["bones"].items():
                times = np.array([k["time"] for k in keys])
                np.testing.assert_allclose(np.diff(times), 1.0 / 24.0)
                for ch in ("euler", "offset", "scale"):
                    np.testing.assert_allclose(keys[0][ch], keys[-1][ch], atol=1e-8, err_msg=f"{cname}/{bname}/{ch}")

    def test_rotation_signs(self):
        pivots = {b["name"]: np.array(b["pivot"], dtype=float) for b in self.bones}

        def tip(name, mode):
            mask = self.parts[name] > 0
            pts = np.argwhere(mask).astype(float) + 0.5
            if mode == "front":
                return pts[np.argmin(pts[:, 1])]
            if mode == "far_x":
                return pts[np.argmax(np.abs(pts[:, 0] - pivots["Body"][0]))]
            if mode == "back":
                return pts[np.argmax(pts[:, 1])]
            raise ValueError(mode)

        idle = self.clips["Idle"]
        spit = self.clips["FireballSpit"]
        whip = self.clips["TailWhip"]
        jaw_tip, head_tip = tip("Jaw", "front"), tip("Head", "front")
        wl, wr = tip("WingOuter_L", "far_x"), tip("WingOuter_R", "far_x")
        tail = tip("TailTip", "back")
        pts = {"Jaw": [jaw_tip], "Head": [head_tip], "WingOuter_L": [wl], "WingOuter_R": [wr], "TailTip": [tail]}

        # 火球吐き: 溜めで頭が持ち上がり、顎先は上顎先より下へ開く
        rest = _world_points(self.bones, spit, 0, pts)
        charge = _world_points(self.bones, spit, int(spit["charge_frame"]), pts)
        self.assertGreater(charge["Head"][0][2] - rest["Head"][0][2], 4.0)
        gap_rest = rest["Head"][0][2] - rest["Jaw"][0][2]
        gap_charge = charge["Head"][0][2] - charge["Jaw"][0][2]
        self.assertGreater(gap_charge - gap_rest, 6.0)

        # 待機羽ばたき: 打ち下ろしで左右の翼端が揃って下がる（左右鏡像）
        up = _world_points(self.bones, idle, int(idle["upstroke_frame"]), pts)
        down = _world_points(self.bones, idle, int(idle["downstroke_frame"]), pts)
        drop_l = up["WingOuter_L"][0][2] - down["WingOuter_L"][0][2]
        drop_r = up["WingOuter_R"][0][2] - down["WingOuter_R"][0][2]
        self.assertGreater(drop_l, 25.0)
        self.assertGreater(drop_r, 25.0)
        self.assertLess(abs(drop_l - drop_r), 3.0)

        # 尾の薙ぎ払い: 溜めと打撃で尾先が左右逆側へ大きく振れる
        coil = _world_points(self.bones, whip, int(whip["coil_frame"]), pts)
        strike = _world_points(self.bones, whip, int(round(whip["peak"] * (len(whip["bones"]["Body"]) - 1))), pts)
        self.assertGreater(abs(coil["TailTip"][0][0] - strike["TailTip"][0][0]), 60.0)


if __name__ == "__main__":
    unittest.main()
