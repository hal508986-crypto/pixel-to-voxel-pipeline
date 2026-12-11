"""E8.3 環境エディタのデータ保持・保存契約を検証する。"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.envfx_editor import (
    EnvironmentEditor,
    apply_weather_edits,
    append_transition,
    load_documents,
    save_bundle,
    state_values,
)
from scripts.envfx_editor_data import apply_initial_form, format_number
from scripts.envfx_editor_validate import ValidationPreviewSession


class EnvironmentEditorDocumentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        self.weather = {
            "schema_version": 1,
            "environment": "outdoor",
            "initial": "rainy",
            "presets": {
                "rainy": {"rain": 0.4, "wind_speed": 2.5},
                "clear": {"rain": 0.0, "fog": 0.05},
            },
            "transitions": [
                {"time": 12, "duration": 8, "target": "clear"},
            ],
            "grounds": [{"min_x": 0, "max_x": 4, "min_z": 0, "max_z": 4, "y": 0}],
            "waters": [{"min_x": 2, "max_x": 3, "min_z": 2, "max_z": 3, "y": 0}],
            "shelters": [{"min": [0, 0, 0], "max": [1, 3, 1]}],
            "ground_wetness": True,
            "ground_snow": False,
            "ground_ice": False,
            "ground_footprints": False,
            "fog_layer": {
                "reference_visibility_m": 20,
                "height_min_m": -1,
                "height_max_m": 5,
                "base_height_m": 0,
                "color": [0.5, 0.6, 0.7],
            },
            "x_future_data": {"keep": [1, 2, 3]},
        }
        (self.source / "field.weather.json").write_text(
            json.dumps(self.weather), encoding="utf-8"
        )
        self.preset = {
            "schema_version": 1,
            "weather": {"schema_version": 1, "file": "field.weather.json"},
            "envfx_asset_schema_version": 1,
        }
        (self.source / "field.envpreset.json").write_text(
            json.dumps(self.preset), encoding="utf-8"
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_load_resolves_weather_and_named_initial_state(self):
        docs = load_documents(self.source / "field.envpreset.json")
        self.assertEqual(docs.weather_path, self.source / "field.weather.json")
        self.assertEqual(state_values(docs.weather, docs.weather["initial"])["rain"], 0.4)
        self.assertEqual(docs.weather["initial"], "rainy")

    def test_edit_and_save_preserve_unedited_weather_and_preset_contract(self):
        docs = load_documents(self.source / "field.envpreset.json")
        source_weather_text = docs.weather_path.read_text(encoding="utf-8")
        source_preset_text = docs.preset_path.read_text(encoding="utf-8")
        edited = apply_weather_edits(
            docs.weather,
            environment="cave",
            initial_updates={"rain": 0.7},
            transition_index=0,
            transition_updates={"time": 18, "duration": 11, "state": {"fog": 0.3}},
        )
        destination = self.root / "explicit-output"
        saved_preset, saved_weather = save_bundle(docs.preset, edited, destination, "cave_test")

        reloaded = load_documents(saved_preset)
        self.assertEqual(reloaded.weather["environment"], "cave")
        self.assertEqual(reloaded.weather["initial"]["rain"], 0.7)
        self.assertEqual(reloaded.weather["initial"]["wind_speed"], 2.5)
        self.assertEqual(reloaded.weather["presets"], self.weather["presets"])
        self.assertEqual(reloaded.weather["grounds"], self.weather["grounds"])
        self.assertEqual(reloaded.weather["waters"], self.weather["waters"])
        self.assertEqual(reloaded.weather["shelters"], self.weather["shelters"])
        self.assertEqual(reloaded.weather["fog_layer"], self.weather["fog_layer"])
        self.assertEqual(reloaded.weather["x_future_data"], self.weather["x_future_data"])
        self.assertEqual(reloaded.weather["transitions"][0]["time"], 18)
        self.assertEqual(reloaded.weather["transitions"][0]["duration"], 11)
        self.assertEqual(reloaded.weather["transitions"][0]["target"]["fog"], 0.3)
        self.assertEqual(reloaded.preset["weather"]["file"], saved_weather.name)
        self.assertTrue(saved_weather.is_file())
        self.assertEqual(docs.weather_path.read_text(encoding="utf-8"), source_weather_text)
        self.assertEqual(docs.preset_path.read_text(encoding="utf-8"), source_preset_text)

    def test_save_never_overwrites_existing_output(self):
        docs = load_documents(self.source / "field.envpreset.json")
        destination = self.root / "occupied"
        destination.mkdir()
        existing = destination / "field.envpreset.json"
        existing.write_text("keep", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            save_bundle(docs.preset, docs.weather, destination, "field")
        self.assertEqual(existing.read_text(encoding="utf-8"), "keep")
        self.assertFalse((destination / "field.weather.json").exists())

    def test_missing_reference_and_invalid_json_are_reported(self):
        bad = self.root / "bad.envpreset.json"
        bad.write_text('{"schema_version":1}', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_documents(bad)
        malformed = self.root / "malformed.envpreset.json"
        malformed.write_text("{", encoding="utf-8")
        with self.assertRaises(ValueError):
            load_documents(malformed)

    def test_can_append_a_basic_transition_in_loader_order(self):
        updated = append_transition(self.weather, time_sec=30, duration_sec=6)
        self.assertEqual(updated["transitions"][-1]["time"], 30)
        self.assertEqual(updated["transitions"][-1]["duration"], 6)
        self.assertEqual(updated["transitions"][-1]["target"], self.weather["presets"]["rainy"])
        with self.assertRaises(ValueError):
            append_transition(self.weather, time_sec=12, duration_sec=6)

    def test_rejects_values_outside_weather_v1_ranges(self):
        with self.assertRaises(ValueError):
            apply_weather_edits(self.weather, initial_updates={"rain": 1.1})
        with self.assertRaises(ValueError):
            apply_weather_edits(self.weather, environment="underwater")

    def test_missing_referenced_weather_file_is_reported(self):
        preset = self.root / "missing.envpreset.json"
        preset.write_text(
            json.dumps({
                "schema_version": 1,
                "weather": {"schema_version": 1, "file": "not-here.weather.json"},
                "envfx_asset_schema_version": 1,
            }),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            load_documents(preset)

    def test_reverting_initial_editor_value_restores_named_reference_and_original_value(self):
        original = {
            "schema_version": 1,
            "environment": "outdoor",
            "initial": "rainy",
            "presets": {"rainy": {"rain": 0.2, "fog": 0.123456789}},
            "transitions": [],
        }
        edited = apply_initial_form(
            original, original, "outdoor", {"rain": 0.4, "fog": 0.123456789}
        )
        self.assertEqual(edited["initial"]["rain"], 0.4)
        reverted = apply_initial_form(
            original, edited, "outdoor", {"rain": 0.2, "fog": 0.123456789}
        )
        self.assertEqual(reverted["initial"], "rainy")
        self.assertEqual(reverted["presets"], original["presets"])

    def test_initial_and_transition_values_keep_round_trip_precision(self):
        exact = 0.123456789
        self.assertEqual(float(format_number(exact)), exact)
        original = {
            "schema_version": 1,
            "environment": "outdoor",
            "initial": {"rain": exact},
            "transitions": [{"time": 2, "duration": 3, "target": {"fog": exact}}],
        }
        edited = apply_initial_form(
            original, original, "outdoor", {"rain": float(format_number(exact))}
        )
        self.assertEqual(edited["initial"]["rain"], exact)
        self.assertEqual(edited["transitions"][0]["target"]["fog"], exact)

    def test_validation_previews_are_openable_until_session_closes(self):
        preview = ValidationPreviewSession()
        try:
            output_dir = preview.begin()
            paths = {
                "3d": output_dir / "field30_3d.png",
                "hybrid": output_dir / "field30_hybrid.png",
            }
            for path in paths.values():
                path.write_bytes(b"preview")
            preview.retain(paths)
            self.assertEqual(preview.path("3d"), paths["3d"])
            self.assertEqual(preview.path("hybrid"), paths["hybrid"])
            with patch("scripts.envfx_editor_validate.os.startfile") as startfile:
                self.assertEqual(preview.open("3d"), paths["3d"])
                self.assertEqual(preview.open("hybrid"), paths["hybrid"])
            self.assertEqual(
                [call.args[0] for call in startfile.call_args_list],
                [str(paths["3d"]), str(paths["hybrid"])],
            )
            preview.begin()
            self.assertFalse(paths["3d"].exists())
        finally:
            preview.close()

    def test_invalid_transition_keeps_selection_and_edit_context(self):
        class Selection:
            selected = (1,)
            restored = None

            def curselection(self):
                return self.selected

            def selection_clear(self, *_args):
                self.selected = ()

            def selection_set(self, index):
                self.selected = (index,)
                self.restored = index

        class Status:
            value = ""

            def set(self, value):
                self.value = value

        editor = EnvironmentEditor.__new__(EnvironmentEditor)
        editor.transitions = Selection()
        editor.transition_index = 0
        editor.root = object()
        editor.status = Status()
        editor._commit_transition = lambda show_status=False: (_ for _ in ()).throw(
            ValueError("遷移の時刻は数値で入力してください。")
        )
        with patch("scripts.envfx_editor.messagebox.showerror") as showerror:
            editor._transition_selected()
        self.assertEqual(editor.transitions.curselection(), (0,))
        self.assertEqual(editor.transitions.restored, 0)
        self.assertIn("値を確認", editor.status.value)
        showerror.assert_called_once()


if __name__ == "__main__":
    unittest.main()
