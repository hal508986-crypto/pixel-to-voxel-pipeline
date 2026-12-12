import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from tools.character_creator import app as service
from tools.character_creator.catalog import build_staged_catalog


def test_staged_asset_is_listed_previewed_and_composed_without_approval(tmp_path, monkeypatch):
    catalog_pointer = json.loads((service.CATALOG_ROOT / "current.json").read_text(encoding="utf-8"))
    official_dir = service.CATALOG_ROOT / catalog_pointer["catalog_dir"]
    official_parts = official_dir / "parts"
    source_meta_path = official_parts / "hair_001.meta.json"
    source_meta = json.loads(source_meta_path.read_text(encoding="utf-8"))

    build_dir = tmp_path / "build"
    parts_dir = build_dir / "parts"
    parts_dir.mkdir(parents=True)
    meta = dict(source_meta)
    meta["asset_id"] = "hair_preview_only"
    meta["revision"] = "previewrev001"
    meta["geometry_ref"] = "hair_preview_only.npz"
    (parts_dir / "hair_preview_only.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    shutil.copy2(official_parts / source_meta["geometry_ref"], parts_dir / meta["geometry_ref"])

    data_root = tmp_path / "data"
    staged_root = data_root / "staged"
    result = build_staged_catalog(
        staged_parts_dir=parts_dir,
        output_root=staged_root,
        pack_id="preview-pack",
        archive_sha256="a" * 64,
    )
    assert result["asset_count"] == 1

    monkeypatch.setattr(service, "DATA_ROOT", data_root)
    monkeypatch.setattr(service, "CACHE_ROOT", data_root / "cache")
    monkeypatch.setattr(service, "REVIEWS_PATH", data_root / "reviews.json")
    client = TestClient(service.app)
    client.headers.update({"Origin": "http://testserver"})

    catalog = client.get("/api/catalog?include_staged=true&pack_id=preview-pack")
    assert catalog.status_code == 200
    assert [item["asset_id"] for item in catalog.json()["assets"]] == ["hair_preview_only"]
    detail = client.get("/api/assets/hair_preview_only")
    assert detail.status_code == 200
    assert detail.json()["metadata"]["asset_id"] == "hair_preview_only"
    thumbnail = client.get("/api/assets/hair_preview_only/thumbnail")
    assert thumbnail.status_code == 200
    assert thumbnail.content[:8] == b"\x89PNG\r\n\x1a\n"

    parts = {"face": "face_standard", "hair": "hair_preview_only", "upper": "upper_villager_shirt",
             "lower": "lower_trousers", "feet": "feet_shoes", "headwear": None, "back": None}
    composed = client.post("/api/compose", json={"parts": parts, "colors": {}})
    assert composed.status_code == 200, composed.text
    assert composed.json()["glb_bytes"] > 0
    assert not result["catalog_revision"] == json.loads((service.CATALOG_ROOT / "current.json").read_text(encoding="utf-8"))["catalog_revision"]
