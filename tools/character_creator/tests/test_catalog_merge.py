import pytest

from tools.character_creator.catalog import CatalogConflictError, merge_catalog_entries


def test_merge_keeps_all_existing_assets_and_adds_new_pack():
    old = [{"asset_id": f"p2_{n:02d}", "revision": "p2-r"} for n in range(24)]
    new = [{"asset_id": f"m1_{n:03d}", "revision": "m1-r"} for n in range(76)]
    merged = merge_catalog_entries(old, new)
    assert len(merged) == 100
    assert {item["asset_id"] for item in old}.issubset({item["asset_id"] for item in merged})


def test_merge_rejects_conflicting_asset_ids():
    old = [{"asset_id": "hair_001", "revision": "old"}]
    new = [{"asset_id": "hair_001", "revision": "new"}]
    with pytest.raises(CatalogConflictError, match="hair_001"):
        merge_catalog_entries(old, new)
