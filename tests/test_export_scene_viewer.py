import base64
import json
import tempfile
import unittest
from pathlib import Path

from scripts.export_scene_viewer import build_viewer_html


def make_scene(tmp):
    (tmp / "glb").mkdir()
    (tmp / "glb" / "a.glb").write_bytes(b"glTF-a")
    (tmp / "glb" / "b.glb").write_bytes(b"glTF-b")
    layout = {
        "assets": [{"id": "a", "glb": "glb/a.glb"}, {"id": "b", "glb": "glb/b.glb"}],
        "placements": [
            {"asset": "a", "x": 1.5, "y": 0.0, "z": 2.0, "yaw": 0},
            {"asset": "a", "x": 3.5, "y": 0.5, "z": 2.0, "yaw": 90},
            {"asset": "b", "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0},
        ],
        "width": 4, "depth": 3, "title": "テスト",
    }
    (tmp / "layout.json").write_text(json.dumps(layout), encoding="utf-8")


class ViewerHtmlTest(unittest.TestCase):
    def test_each_glb_is_embedded_once_and_placements_are_listed(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            make_scene(tmp)
            html = build_viewer_html(tmp, "テスト")
        self.assertEqual(html.count(base64.b64encode(b"glTF-a").decode()), 1)
        self.assertEqual(html.count(base64.b64encode(b"glTF-b").decode()), 1)
        self.assertIn('"yaw": 90', html)
        self.assertIn("<title>テスト</title>", html)

    def test_page_pins_three_version_and_uses_orthographic_nearest_look(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            make_scene(tmp)
            html = build_viewer_html(tmp, "x")
        self.assertRegex(html, r"three@0\.\d+\.\d+")
        self.assertIn("OrthographicCamera", html)
        self.assertIn("OrbitControls", html)

    def test_units_are_embedded_with_animation_controls(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            make_scene(tmp)
            (tmp / "glb" / "u.glb").write_bytes(b"glTF-unit")
            layout = json.loads((tmp / "layout.json").read_text(encoding="utf-8"))
            layout["units"] = [{"id": "u", "glb": "glb/u.glb", "x": 1.0, "y": 0.0, "z": 1.0, "yaw": 0,
                                "scale": 0.8, "clips": ["Idle", "Walk", "Attack"]}]
            (tmp / "layout.json").write_text(json.dumps(layout), encoding="utf-8")
            html = build_viewer_html(tmp, "x")
        self.assertEqual(html.count(base64.b64encode(b"glTF-unit").decode()), 1)
        self.assertIn("AnimationMixer", html)
        self.assertIn('"clips": ["Idle", "Walk", "Attack"]', html)

    def test_missing_glb_raises(self):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            make_scene(tmp)
            (tmp / "glb" / "b.glb").unlink()
            with self.assertRaises(FileNotFoundError):
                build_viewer_html(tmp, "x")


if __name__ == "__main__":
    unittest.main()
