"""localhost専用の正式合成・レビューAPI。素材ZIPのPythonコードは実行しない。"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
P3_SCRIPTS = REPO_ROOT / "research" / "p3_crowd" / "scripts"
if str(P3_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(P3_SCRIPTS))

from compose_character import EquipmentConflictError, compose_character
from export_glb import export_composed_character_glb
from core.deterministic_rng import build_incompatible_map, generate_npc_deterministic
from core.palette import build_palette_rgba
from core.revision import compute_file_json_revision

CATALOG_ROOT = REPO_ROOT / "assets" / "character_creator" / "catalog"
DATA_ROOT = REPO_ROOT / "outputs" / "character_creator"
CACHE_ROOT = DATA_ROOT / "cache"
CHARACTERS_ROOT = DATA_ROOT / "characters"
REVIEWS_PATH = DATA_ROOT / "reviews.json"
PALETTE_PATH = REPO_ROOT / "research" / "p3_crowd" / "configs" / "palette.json"
HARMONIES_PATH = REPO_ROOT / "research" / "p3_crowd" / "configs" / "color_harmonies.json"
M1_PROFILES_PATH = REPO_ROOT / "research" / "masspack_m1" / "configs" / "npc_profiles_m1.json"
PRESETS_ROOT = REPO_ROOT / "research" / "masspack_m1" / "presets"
MOTION_AUDIT_PATH = DATA_ROOT / "motion_audit_summary.json"
WEB_ROOT = Path(__file__).resolve().parent / "web"
MAX_JSON_BYTES = 1024 * 1024
MAX_CACHE_BYTES = 256 * 1024 * 1024
MAX_PARALLEL_COMPOSE = 2
_compose_gate = threading.BoundedSemaphore(MAX_PARALLEL_COMPOSE)
_write_lock = threading.RLock()


def _load_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temp, path)


def _allowed_hosts() -> set[str]:
    configured = os.environ.get("CC_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")
    return {item.strip().lower().split(":", 1)[0] for item in configured.split(",") if item.strip()}


def _check_origin(request: Request) -> str:
    origin = request.headers.get("origin", "")
    host = request.headers.get("host", "").lower()
    parsed = urlsplit(origin)
    origin_host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not origin_host or parsed.netloc.lower() != host:
        raise HTTPException(status_code=403, detail="same-origin request required")
    if origin_host not in _allowed_hosts():
        raise HTTPException(status_code=403, detail="origin host is not allowed")
    return origin


def require_same_origin(request: Request) -> str:
    """状態変更APIは許可済みの同一オリジンからだけ受け付ける。"""
    return _check_origin(request)


class PaletteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    colors: dict[str, str] = Field(default_factory=dict)

    @field_validator("colors")
    @classmethod
    def valid_colors(cls, value: dict[str, str]) -> dict[str, str]:
        allowed = {"Skin", "Hair", "Eye", "PrimaryCloth", "SecondaryCloth", "Accent", "Leather", "Metal"}
        if set(value) - allowed:
            raise ValueError("unknown palette channel")
        if any(not re.fullmatch(r"#[0-9A-Fa-f]{6}", color) for color in value.values()):
            raise ValueError("colors must be #RRGGBB")
        return value


class ComposeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parts: dict[str, str | None] = Field(default_factory=dict)
    colors: dict[str, str] = Field(default_factory=dict)


class RandomRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seed: int = 0
    job_id: str | None = None
    pack_id: str | None = None
    new_only: bool = False
    locked_parts: dict[str, str | None] = Field(default_factory=dict)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: str = Field(pattern="^(unreviewed|candidate|needs_work|rejected|hold)$")
    comment: str = Field(default="", max_length=2000)
    scores: dict[str, int] = Field(default_factory=dict)
    checked: bool = True

    @field_validator("scores")
    @classmethod
    def valid_scores(cls, value: dict[str, int]) -> dict[str, int]:
        allowed = {"silhouette", "volume", "visibility", "identity", "harmony", "animation"}
        if set(value) - allowed or any(not 1 <= score <= 5 for score in value.values()):
            raise ValueError("scores must use supported review dimensions and values 1..5")
        return value


class CharacterSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    definition: dict[str, Any]


app = FastAPI(title="Voxel Character Creator", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def request_limits(request: Request, call_next):
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        return Response("invalid content length", status_code=400)
    if length > MAX_JSON_BYTES:
        return Response("request body too large", status_code=413)
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return Response("application/json required", status_code=415)
    return await call_next(request)


def _catalog_path() -> tuple[dict, Path]:
    pointer = _load_json(CATALOG_ROOT / "current.json")
    if not pointer:
        raise HTTPException(status_code=503, detail="catalog is not built")
    revision_dir = (CATALOG_ROOT / pointer["catalog_dir"]).resolve()
    if not revision_dir.is_relative_to(CATALOG_ROOT.resolve()):
        raise HTTPException(status_code=500, detail="invalid local catalog pointer")
    manifest = _load_json(revision_dir / "catalog.json")
    if not manifest or manifest.get("catalog_revision") != pointer.get("catalog_revision"):
        raise HTTPException(status_code=503, detail="catalog pointer is incomplete")
    return manifest, revision_dir


def _asset_data(*, include_staged: bool = False) -> tuple[dict[str, dict], Path, str]:
    manifest, revision_dir = _catalog_path()
    assets = {entry["asset_id"]: dict(entry) for entry in manifest["assets"]}
    if include_staged:
        staged_root = DATA_ROOT / "staged"
        for staged_manifest in staged_root.glob("*/catalog.json"):
            staged = _load_json(staged_manifest, {})
            for entry in staged.get("assets", []):
                assets.setdefault(entry["asset_id"], dict(entry))
    return assets, revision_dir, manifest["catalog_revision"]


def _composition_cache_key(catalog_revision: str, geometry_rows: list[tuple[str, str]]) -> str:
    """素材とパレット規則の両方を含め、合成規則変更後に旧GLBを再利用しない。"""
    identity = {
        "revision": catalog_revision,
        "palette_revision": compute_file_json_revision(PALETTE_PATH),
        "parts": sorted(geometry_rows),
    }
    payload = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _asset_location(asset_id: str, revision_dir: Path, entry: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    """正式またはステージングカタログ内の許可済み素材ファイルを解決する。"""
    candidates = [(revision_dir, entry)]
    for catalog_path in sorted((DATA_ROOT / "staged").glob("*/catalog.json")):
        staged = _load_json(catalog_path, {})
        row = next((item for item in staged.get("assets", []) if item.get("asset_id") == asset_id), None)
        if row and row.get("revision") == entry.get("revision"):
            candidates.append((catalog_path.parent, row))
    for root, row in candidates:
        root = root.resolve()
        meta_path = (root / row.get("meta_path", "")).resolve()
        geometry_path = (root / row.get("geometry_path", "")).resolve()
        if (meta_path.is_relative_to(root) and geometry_path.is_relative_to(root)
                and meta_path.is_file() and geometry_path.is_file()):
            return root, row
    raise HTTPException(status_code=404, detail=f"asset files are unavailable: {asset_id}")


def _metadata_for(asset_id: str, revision_dir: Path, entry: dict[str, Any] | None = None) -> dict:
    if entry is None:
        entry = {"asset_id": asset_id, "meta_path": f"parts/{asset_id}.meta.json",
                 "geometry_path": f"parts/{asset_id}.npz"}
    root, _ = _asset_location(asset_id, revision_dir, entry)
    path = root / entry.get("meta_path", f"parts/{asset_id}.meta.json")
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"asset metadata is unavailable: {asset_id}")
    return _load_json(path, {})


def _review_data() -> dict[str, Any]:
    return _load_json(REVIEWS_PATH, {"schema_version": "1.0.0", "assets": {}})


def _motion_audit_states() -> dict[str, str]:
    report = _load_json(MOTION_AUDIT_PATH, {})
    states: dict[str, str] = {}
    for case in report.get("cases", []):
        if case.get("case_type") != "single_asset" or not str(case.get("case_id", "")).startswith("single_"):
            continue
        asset_id = case["case_id"][len("single_"):]
        if case.get("status") != "audited":
            states[asset_id] = "error"
        elif case.get("material_errors", 0):
            states[asset_id] = "error"
        elif case.get("material_warnings", 0):
            states[asset_id] = "warning"
        else:
            states[asset_id] = "passed"
    return states


def _enforce_assets(parts: dict[str, str | None], assets: dict[str, dict]) -> list[str]:
    if len(parts) > 7:
        raise HTTPException(status_code=422, detail="at most seven equipment slots are allowed")
    selected = []
    for slot, asset_id in parts.items():
        if slot not in {"face", "hair", "upper", "lower", "feet", "headwear", "back"}:
            raise HTTPException(status_code=422, detail=f"unknown slot: {slot}")
        if asset_id is None:
            continue
        entry = assets.get(asset_id)
        if not entry:
            raise HTTPException(status_code=422, detail=f"unknown asset ID: {asset_id}")
        if entry.get("slot") != slot:
            raise HTTPException(status_code=422, detail=f"{asset_id} does not belong to slot {slot}")
        selected.append(asset_id)
    return selected


def _prune_cache() -> None:
    CACHE_ROOT.mkdir(parents=True, exist_ok=True)
    paths = sorted(CACHE_ROOT.glob("*.glb"), key=lambda item: item.stat().st_atime, reverse=True)
    total = sum(path.stat().st_size for path in paths)
    for path in reversed(paths):
        if total <= MAX_CACHE_BYTES:
            break
        try:
            size = path.stat().st_size
            path.unlink()
            total -= size
        except OSError:
            continue


@app.get("/api/health")
def health():
    try:
        manifest, _ = _catalog_path()
        return {"status": "ok", "catalog_revision": manifest["catalog_revision"], "assets": manifest["asset_count"]}
    except HTTPException as exc:
        return {"status": "not_ready", "detail": exc.detail}


@app.get("/rng.js")
def deterministic_rng_module():
    return FileResponse(REPO_ROOT / "research" / "p3_crowd" / "viewer" / "deterministic_rng.js", media_type="text/javascript")


@app.get("/api/catalog")
def get_catalog(include_staged: bool = False, pack_id: str | None = None, new_only: bool = False):
    assets, _, revision = _asset_data(include_staged=include_staged)
    rows = []
    reviews = _review_data()["assets"]
    audit_states = _motion_audit_states()
    for asset_id, entry in sorted(assets.items()):
        if pack_id and entry.get("pack_id") != pack_id:
            continue
        if new_only and entry.get("pack_id") != "masspack_m1":
            continue
        meta = entry.copy()
        meta["asset_id"] = asset_id
        meta["thumbnail_url"] = f"/api/assets/{asset_id}/thumbnail"
        review = reviews.get(asset_id, {})
        meta["review"] = review
        meta["audit_status"] = audit_states.get(asset_id, "unknown")
        rows.append(meta)
    return {"catalog_revision": revision, "assets": rows, "staged_included": include_staged}


@app.get("/api/assets/{asset_id}/thumbnail")
def get_thumbnail(asset_id: str):
    assets, revision_dir, _ = _asset_data(include_staged=True)
    entry = assets.get(asset_id)
    if not entry:
        raise HTTPException(status_code=404, detail="unknown asset ID")
    root, located = _asset_location(asset_id, revision_dir, entry)
    path = (root / located.get("thumbnail_path", "")).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise HTTPException(status_code=404, detail="asset thumbnail is unavailable")
    return FileResponse(path, media_type="image/png", filename=f"{asset_id}.png")


@app.get("/api/assets/{asset_id}")
def get_asset_detail(asset_id: str):
    assets, revision_dir, revision = _asset_data(include_staged=True)
    entry = assets.get(asset_id)
    if not entry:
        raise HTTPException(status_code=404, detail="unknown asset ID")
    result = dict(entry)
    result["catalog_revision"] = revision
    result["metadata"] = _metadata_for(asset_id, revision_dir, entry)
    spec_path = result.get("spec_path")
    if spec_path:
        resolved = (REPO_ROOT / spec_path).resolve()
        if resolved.is_relative_to(REPO_ROOT) and resolved.is_file():
            result["spec"] = _load_json(resolved)
    return result


@app.get("/api/presets")
def get_presets():
    return [
        {"preset_id": preset["preset_id"], "display_name": preset["display_name"], "parts": preset["parts"], "colors": preset.get("colors", {})}
        for path in sorted(PRESETS_ROOT.glob("*.json"))
        if (preset := _load_json(path, {}))
    ]


@app.post("/api/random", dependencies=[Depends(require_same_origin)])
def random_character(payload: RandomRequest):
    assets, revision_dir, catalog_rev = _asset_data(include_staged=bool(payload.pack_id or payload.new_only))
    if payload.pack_id:
        assets = {aid: item for aid, item in assets.items() if item.get("pack_id") == payload.pack_id}
    elif payload.new_only:
        assets = {aid: item for aid, item in assets.items() if item.get("pack_id") == "masspack_m1" or item.get("slot") in ("lower", "feet")}
    p2_profiles = _load_json(M1_PROFILES_PATH, {})
    if not p2_profiles or not p2_profiles.get("profiles"):
        raise HTTPException(status_code=503, detail="NPC generation profiles are unavailable")
    profiles = json.loads(json.dumps(p2_profiles))
    slot_order = ("face", "hair", "upper", "lower", "feet", "headwear", "back")
    jobs = profiles["profiles"]
    for job_id, profile in jobs.items():
        for slot in slot_order:
            weights = dict(profile["slots"].get(slot, {"null": 100}))
            for aid, item in assets.items():
                if item["slot"] == slot and aid not in weights:
                    recommended = job_id in item.get("recommended_jobs", [])
                    weights[aid] = 18 if recommended else 3
            if slot in ("headwear", "back"):
                weights.setdefault("null", 30)
            if payload.new_only and slot in ("lower", "feet"):
                for aid, item in _asset_data()[0].items():
                    if item["slot"] == slot:
                        weights.setdefault(aid, 10)
            weights = {key: weight for key, weight in weights.items() if key == "null" or key in assets}
            profile["slots"][slot] = weights or {"null": 100}
    jobs_name = payload.job_id or ""
    if jobs_name and jobs_name not in jobs:
        raise HTTPException(status_code=422, detail=f"unknown job ID: {jobs_name}")
    base_revision = {"catalog_revision": catalog_rev, "base_revision": "73bfb56c720c", "skeleton_revision": "73bfb56c720c",
                     "animation_revision": "73bfb56c720c", "palette_revision": compute_file_json_revision(PALETTE_PATH)}
    metas = {aid: _metadata_for(aid, revision_dir, item) for aid, item in assets.items()}
    incompat = build_incompatible_map(metas)
    harmonies = _load_json(HARMONIES_PATH, {})
    locked = dict(payload.locked_parts)
    for slot, aid in locked.items():
        if aid is not None and (aid not in assets or assets[aid]["slot"] != slot):
            raise HTTPException(status_code=422, detail=f"invalid locked asset for {slot}")
    for retry in range(24):
        generated = generate_npc_deterministic(
            int(payload.seed) + retry, jobs_name, profiles, harmonies, incompat, base_revision,
        )
        generated["seed"] = int(payload.seed)
        generated["parts"].update(locked)
        if all(not (set([aid for aid in generated["parts"].values() if aid]) & incompat.get(aid, set()))
               for aid in [value for value in generated["parts"].values() if value]):
            generated["parts"] = {slot: generated["parts"].get(slot) for slot in slot_order}
            return generated
    raise HTTPException(status_code=409, detail="locked parts conflict with the requested catalog/job")


@app.post("/api/compose", dependencies=[Depends(require_same_origin)])
def compose(payload: ComposeRequest):
    if not _compose_gate.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="two compositions are already running")
    try:
        assets, revision_dir, revision = _asset_data(include_staged=True)
        selected = _enforce_assets(payload.parts, assets)
        for color in payload.colors.values():
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
                raise HTTPException(status_code=422, detail="invalid palette color")
        geometry_rows = sorted((aid, assets[aid].get("revision", "")) for aid in selected)
        geometry_key = _composition_cache_key(revision, geometry_rows)
        output_path = CACHE_ROOT / f"{geometry_key}.glb"
        cache_hit = output_path.exists()
        if not cache_hit:
            try:
                CACHE_ROOT.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix="compose_", dir=CACHE_ROOT) as temporary:
                    parts_dir = Path(temporary) / "parts"
                    parts_dir.mkdir()
                    for aid in selected:
                        root, located = _asset_location(aid, revision_dir, assets[aid])
                        source_meta = root / located["meta_path"]
                        source_geometry = root / located["geometry_path"]
                        meta = _load_json(source_meta, {})
                        meta["geometry_ref"] = f"{aid}.npz"
                        (parts_dir / f"{aid}.meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
                        shutil.copy2(source_geometry, parts_dir / f"{aid}.npz")
                    composed = compose_character(selected, parts_dir=parts_dir, repo_root=REPO_ROOT)
                    export_composed_character_glb(composed, output_path, repo_root=REPO_ROOT)
            except (EquipmentConflictError, KeyError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
            _prune_cache()
        return {"glb_url": f"/api/cache/{geometry_key}.glb", "geometry_key": geometry_key,
                "catalog_revision": revision, "parts": selected, "glb_bytes": output_path.stat().st_size,
                "cache_hit": cache_hit}
    finally:
        _compose_gate.release()


@app.get("/api/cache/{cache_name}")
def get_cached_glb(cache_name: str):
    if not re.fullmatch(r"[0-9a-f]{64}\.glb", cache_name):
        raise HTTPException(status_code=404, detail="unknown cached model")
    path = CACHE_ROOT / cache_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="cached model has expired")
    return FileResponse(path, media_type="model/gltf-binary", filename="character.glb")


@app.post("/api/palette.png", dependencies=[Depends(require_same_origin)])
def palette_png(payload: PaletteRequest):
    spec = _load_json(PALETTE_PATH, {})
    rgba = build_palette_rgba(payload.colors, spec=spec)
    image = Image.fromarray(np.asarray(rgba, dtype=np.uint8), mode="RGBA")
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return Response(output.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/reviews")
def get_reviews():
    return _review_data()


@app.put("/api/reviews/{asset_id}", dependencies=[Depends(require_same_origin)])
def save_review(asset_id: str, payload: ReviewRequest):
    assets, _, _ = _asset_data(include_staged=True)
    if asset_id not in assets:
        raise HTTPException(status_code=404, detail="unknown asset ID")
    with _write_lock:
        reviews = _review_data()
        reviews["assets"][asset_id] = {**payload.model_dump(), "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        _write_json_atomic(REVIEWS_PATH, reviews)
    return reviews["assets"][asset_id]


@app.get("/api/characters")
def list_characters():
    CHARACTERS_ROOT.mkdir(parents=True, exist_ok=True)
    return [{"name": value["name"], "definition": value["definition"]}
            for path in sorted(CHARACTERS_ROOT.glob("*.json")) if (value := _load_json(path, {}))]


@app.post("/api/characters", dependencies=[Depends(require_same_origin)])
def save_character(payload: CharacterSaveRequest):
    name = payload.name.strip()
    if not re.fullmatch(r"[\w\-ぁ-んァ-ヶ一-龠 ]{1,60}", name, flags=re.UNICODE):
        raise HTTPException(status_code=422, detail="name contains unsupported characters")
    definition = payload.definition
    if set(definition) - {"catalog_revision", "parts", "part_revisions", "colors", "seed", "job_id", "generator_version", "npc_id"}:
        raise HTTPException(status_code=422, detail="character definition contains unsupported fields")
    assets, _, revision = _asset_data(include_staged=True)
    if not isinstance(definition.get("parts"), dict):
        raise HTTPException(status_code=422, detail="parts must be a slot map")
    _enforce_assets(definition["parts"], assets)
    if definition.get("colors"):
        PaletteRequest(colors=definition["colors"])
    definition.setdefault("catalog_revision", revision)
    CHARACTERS_ROOT.mkdir(parents=True, exist_ok=True)
    output = CHARACTERS_ROOT / f"{hashlib.sha256(name.encode('utf-8')).hexdigest()[:24]}.json"
    with _write_lock:
        _write_json_atomic(output, {"name": name, "definition": definition})
    return {"name": name, "definition": definition}


@app.get("/api/export/{cache_name}")
def export_cached_glb(cache_name: str):
    if not re.fullmatch(r"[0-9a-f]{64}\.glb", cache_name):
        raise HTTPException(status_code=404, detail="unknown cached model")
    path = CACHE_ROOT / cache_name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="model is not composed")
    return FileResponse(path, media_type="model/gltf-binary", filename="voxel-character.glb")


@app.get("/api/cache-stats")
def cache_stats():
    files = list(CACHE_ROOT.glob("*.glb")) if CACHE_ROOT.exists() else []
    return {"file_count": len(files), "allocated_bytes": sum(item.stat().st_size for item in files),
            "limit_bytes": MAX_CACHE_BYTES, "compose_slots": MAX_PARALLEL_COMPOSE}


if WEB_ROOT.is_dir():
    app.mount("/vendor", StaticFiles(directory=REPO_ROOT / "viewer" / "live-scene" / "vendor"), name="vendor")
    app.mount("/", StaticFiles(directory=WEB_ROOT, html=True), name="web")
