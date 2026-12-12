import json

from tools.character_creator.rebuild import discover_specs


def test_spec_files_are_the_discovery_source(tmp_path):
    root = tmp_path / "categories"
    spec_dir = root / "hair" / "specs"
    spec_dir.mkdir(parents=True)
    original = {"asset_id": "hair_001", "category": "hair", "slot": "hair", "params": {"length": 3}}
    (spec_dir / "hair_001.spec.json").write_text(json.dumps(original), encoding="utf-8")
    edited = discover_specs(root, category="hair")
    assert edited[0]["params"]["length"] == 3

    original["params"]["length"] = 7
    (spec_dir / "hair_001.spec.json").write_text(json.dumps(original), encoding="utf-8")
    edited = discover_specs(root, category="hair")
    assert edited[0]["params"]["length"] == 7


def test_spec_discovery_rejects_id_mismatch_and_duplicate(tmp_path):
    root = tmp_path / "categories"
    for category in ("hair", "face"):
        folder = root / category / "specs"
        folder.mkdir(parents=True)
        (folder / "same.spec.json").write_text(json.dumps({"asset_id": "hair_001", "category": category}), encoding="utf-8")
    try:
        discover_specs(root)
    except ValueError as exc:
        assert any(term in str(exc).lower() for term in ("duplicate", "category", "mismatch"))
    else:
        raise AssertionError("duplicate or invalid spec unexpectedly accepted")
