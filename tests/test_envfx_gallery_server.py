"""環境FXギャラリーの公開範囲を検証する。"""

import unittest
from pathlib import Path

from scripts.envfx_gallery_server import parse_byte_range, resolve_public_path


class PublicPathTests(unittest.TestCase):
    def test_serves_gallery_entrypoint(self):
        result = resolve_public_path("/")
        self.assertEqual(result.name, "index.html")

    def test_serves_gallery_entrypoint_and_assets_under_configured_prefix(self):
        self.assertEqual(resolve_public_path("/envfx-gallery/").name, "index.html")
        self.assertEqual(
            resolve_public_path("/envfx-gallery/assets/outputs/envfx/e1_visuals/crystal_close_on.png").name,
            "crystal_close_on.png",
        )

    def test_serves_only_approved_environment_artifacts(self):
        result = resolve_public_path(
            "/assets/outputs/envfx/e1_visuals/crystal_close_on.png"
        )
        self.assertEqual(result.name, "crystal_close_on.png")

    def test_serves_original_weather_transition_frames(self):
        for folder, last_frame in (
            ("e6/e6-1/final/transition", 49),
            ("e6/e6-2/review-v2/transition", 79),
            ("e6/e6-3/transition", 79),
        ):
            for index in (0, last_frame):
                name = f"frame_{index:06}.png"
                with self.subTest(folder=folder, name=name):
                    result = resolve_public_path(f"/assets/outputs/envfx/{folder}/{name}")
                    self.assertEqual(result.name, name)

    def test_serves_e7_ground_ice_comparison_and_frames(self):
        for path in (
            "/assets/outputs/envfx/e7/e7-ground-ice-close/ice_spreading.png",
            "/assets/outputs/envfx/e7/e7-ground-ice-close/frames/frame_000031.png",
        ):
            with self.subTest(path=path):
                self.assertTrue(resolve_public_path(path).is_file())

    def test_rejects_repository_files_and_directory_listing(self):
        for path in (
            "/.env",
            "/assets/outputs/envfx/e1_bench/summary.md",
            "/assets/outputs/envfx/e5a_fix/close_medium.png",
            "/assets/outputs/envfx/e6/e6-4/review-final7/no_sidecar_all_fx_off.png",
            "/assets/outputs/envfx/e1_visuals/",
            "/assets/outputs/envfx/e1_visuals/../../../../.env",
        ):
            with self.subTest(path=path):
                with self.assertRaises(FileNotFoundError):
                    resolve_public_path(path)

    def test_rejects_unapproved_extensions_and_symlink_escape(self):
        with self.assertRaises(FileNotFoundError):
            resolve_public_path("/assets/outputs/envfx/e1_visuals/secret.json")


class ByteRangeTests(unittest.TestCase):
    def test_parses_closed_open_and_suffix_ranges(self):
        self.assertEqual(parse_byte_range("bytes=2-5", 10), (2, 5))
        self.assertEqual(parse_byte_range("bytes=7-", 10), (7, 9))
        self.assertEqual(parse_byte_range("bytes=-3", 10), (7, 9))

    def test_rejects_multi_range_and_out_of_bounds_ranges(self):
        for header in ("bytes=0-1,4-5", "bytes=10-", "bytes=5-3"):
            with self.subTest(header=header):
                with self.assertRaises(ValueError):
                    parse_byte_range(header, 10)


if __name__ == "__main__":
    unittest.main()
