import json

import pytest

from tools.character_creator.lifecycle import LifecycleError, register_pack, rollback_catalog, transition_pack


def test_approval_requires_checked_candidate_review(tmp_path):
    from tools.character_creator.cli import require_candidate_reviews

    path = tmp_path / "reviews.json"
    path.write_text(json.dumps({"assets": {"hair_001": {"state": "candidate", "checked": True},
                                "hair_002": {"state": "needs_work", "checked": True}}}), encoding="utf-8")
    try:
        require_candidate_reviews(path, ["hair_001", "hair_002"])
    except LifecycleError as exc:
        assert "hair_002" in str(exc)
    else:
        raise AssertionError("approval unexpectedly accepted an asset without a candidate review")


def test_repeated_pack_hash_is_idempotent(tmp_path):
    registry = tmp_path / "packs.json"
    record = {"pack_id": "demo", "archive_sha256": "a" * 64, "asset_ids": ["hair_999"]}
    first = register_pack(registry, record)
    second = register_pack(registry, record)
    assert first["added"] is True
    assert second["added"] is False
    assert len(json.loads(registry.read_text(encoding="utf-8"))["packs"]) == 1


def test_lifecycle_transitions_are_explicit(tmp_path):
    registry = tmp_path / "packs.json"
    register_pack(registry, {"pack_id": "demo", "archive_sha256": "b" * 64, "asset_ids": []})
    transition_pack(registry, "b" * 64, "staged", reason="validated")
    transition_pack(registry, "b" * 64, "approved", reason="visual review")
    assert json.loads(registry.read_text(encoding="utf-8"))["packs"]["b" * 64]["state"] == "approved"
    with pytest.raises(LifecycleError):
        transition_pack(registry, "b" * 64, "imported")


def test_rollback_switches_catalog_pointer_to_known_revision(tmp_path):
    root = tmp_path / "catalog"
    revisions = root / "revisions"
    for revision in ("catalog_old", "catalog_new"):
        folder = revisions / revision
        folder.mkdir(parents=True)
        (folder / "catalog.json").write_text(json.dumps({"catalog_revision": revision}), encoding="utf-8")
    (root / "current.json").write_text(json.dumps({"catalog_revision": "catalog_new", "catalog_dir": "revisions/catalog_new"}), encoding="utf-8")
    result = rollback_catalog(root, "catalog_old")
    assert result["catalog_revision"] == "catalog_old"
    assert json.loads((root / "current.json").read_text(encoding="utf-8"))["catalog_revision"] == "catalog_old"
