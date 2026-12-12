import json
import io

from PIL import Image

from fastapi.testclient import TestClient

from tools.character_creator import app as service


def local_client():
    client = TestClient(service.app)
    client.headers.update({"Origin": "http://testserver"})
    return client


def test_service_lists_100_assets_and_preserves_p2_and_m1():
    client = TestClient(service.app)
    response = client.get("/api/catalog")
    assert response.status_code == 200
    data = response.json()
    assert len(data["assets"]) == 100
    ids = {item["asset_id"] for item in data["assets"]}
    assert {"back_pack", "hair_short", "upper_cuirass"}.issubset(ids)
    assert {"hair_001", "face_001", "outfit_001", "acc_001"}.issubset(ids)


def test_same_origin_operations_work_without_a_token_but_reject_cross_origin():
    client = TestClient(service.app)
    origin = "http://testserver"
    palette = client.post("/api/palette.png", headers={"Origin": origin}, json={"colors": {}})
    assert palette.status_code == 200

    random = client.post(
        "/api/random",
        headers={"Origin": origin},
        json={"seed": 31, "job_id": "villager", "locked_parts": {}},
    )
    assert random.status_code == 200, random.text

    cross_origin = client.post(
        "/api/palette.png",
        headers={"Origin": "http://attacker.invalid", "Host": "testserver"},
        json={"colors": {}},
    )
    assert cross_origin.status_code == 403


def test_palette_endpoint_changes_only_small_palette_image():
    client = local_client()
    response = client.post("/api/palette.png", json={"colors": {"Hair": "#C8322A"}})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(response.content) < 10_000
    image = Image.open(io.BytesIO(response.content)).convert("RGBA")
    assert len({image.getpixel((index, 0)) for index in range(16, 20)}) == 1


def test_composition_cache_key_changes_when_palette_revision_changes(monkeypatch):
    rows = [("hair_001", "asset-rev"), ("face_001", "face-rev")]
    monkeypatch.setattr(service, "compute_file_json_revision", lambda _path: "palette-flat-v1")
    flat_key = service._composition_cache_key("catalog-rev", rows)
    monkeypatch.setattr(service, "compute_file_json_revision", lambda _path: "palette-old-v0")
    old_key = service._composition_cache_key("catalog-rev", rows)
    assert flat_key != old_key


def test_random_character_is_seed_reproducible():
    client = local_client()
    request = {"seed": 2048, "job_id": "villager", "new_only": True, "locked_parts": {"hair": None}}
    first = client.post("/api/random", json=request)
    second = client.post("/api/random", json=request)
    assert first.status_code == 200, first.text
    assert first.json() == second.json()
    assert first.json()["seed"] == 2048
    assert first.json()["revisions"]["palette_revision"] == service.compute_file_json_revision(service.PALETTE_PATH)


def test_catalog_exposes_material_audit_state(tmp_path, monkeypatch):
    audit_path = tmp_path / "motion_audit_summary.json"
    audit_path.write_text(json.dumps({"cases": [
        {"case_id": "single_hair_001", "case_type": "single_asset", "status": "audited", "material_errors": 1, "material_warnings": 0},
        {"case_id": "single_hair_002", "case_type": "single_asset", "status": "audited", "material_errors": 0, "material_warnings": 0},
    ]}), encoding="utf-8")
    monkeypatch.setattr(service, "MOTION_AUDIT_PATH", audit_path)
    data = TestClient(service.app).get("/api/catalog").json()
    rows = {item["asset_id"]: item for item in data["assets"]}
    assert rows["hair_001"]["audit_status"] == "error"
    assert rows["hair_002"]["audit_status"] == "passed"
