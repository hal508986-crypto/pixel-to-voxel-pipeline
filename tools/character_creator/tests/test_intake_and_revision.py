import json
import zipfile

import pytest

from tools.character_creator.intake import PackValidationError, inspect_zip, safe_extract
from tools.character_creator.revision import compute_asset_revision


def test_zip_traversal_is_rejected(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("pack/../../outside.txt", "bad")

    with pytest.raises(PackValidationError, match="path"):
        inspect_zip(archive)


def test_duplicate_normalized_paths_are_rejected(tmp_path):
    archive = tmp_path / "duplicate.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("pack/a.txt", "one")
        zf.writestr("pack\\a.txt", "two")

    with pytest.raises(PackValidationError, match="duplicate"):
        inspect_zip(archive)


def test_extract_stays_inside_destination(tmp_path):
    archive = tmp_path / "safe.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("pack/file.txt", "safe")
    info = inspect_zip(archive)
    extracted = safe_extract(archive, tmp_path / "stage", info=info)
    assert (extracted / "pack" / "file.txt").read_text(encoding="utf-8") == "safe"
    assert not (tmp_path / "outside.txt").exists()


def test_revision_covers_semantics_and_generator_code():
    spec = {"asset_id": "hair_001", "slot": "hair", "compose_mode": "attachment", "priority": 10,
            "params": {"length": 3}, "hide_mask": [[1, 2, 3]], "palette_behavior": {"hair": "main"}}
    metadata = {"asset_id": "hair_001", "slot": "hair", "compose_mode": "attachment", "priority": 10,
                "bones": ["Head"], "coordinate_spaces": ["body_world"], "conflicts": {"incompatible_assets": []}}
    geometry = {"coords": [[0, 1, 2]], "mat_id": [3], "bias": [0.0], "fixed_pal": [0], "bone_id": [1],
                "space_id": [0], "hide_coords": [[1, 2, 3]], "hide_bone_id": [255], "hide_space_id": [0]}
    base = compute_asset_revision(spec, metadata, geometry, b"generator-v1", "common-v1")
    changed = dict(spec, priority=11)
    assert compute_asset_revision(changed, metadata, geometry, b"generator-v1", "common-v1") != base
    assert compute_asset_revision(spec, metadata, geometry, b"generator-v2", "common-v1") != base
    assert compute_asset_revision(spec, metadata, geometry, b"generator-v1", "common-v2") != base


def test_revision_covers_hidden_voxels_and_palette_definition():
    spec = {"asset_id": "hair_001", "params": {}, "palette_behavior": {"hair": "main"}}
    metadata = {"asset_id": "hair_001", "slot": "hair", "compose_mode": "attachment", "priority": 10,
                "bones": ["Head"], "coordinate_spaces": ["body_world"], "conflicts": {}}
    geometry = {"coords": [], "mat_id": [], "bias": [], "fixed_pal": [], "bone_id": [], "space_id": [],
                "hide_coords": [[1, 2, 3]], "hide_bone_id": [255], "hide_space_id": [0]}
    base = compute_asset_revision(spec, metadata, geometry, b"generator", "common-v1")
    geometry["hide_coords"] = [[1, 2, 4]]
    assert compute_asset_revision(spec, metadata, geometry, b"generator", "common-v1") != base
    geometry["hide_coords"] = [[1, 2, 3]]
    spec["palette_behavior"] = {"hair": "alternate"}
    assert compute_asset_revision(spec, metadata, geometry, b"generator", "common-v1") != base
