import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image
import pytest


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/enemies_hd2d"
ENEMIES = {
    "golem": ("HeavyPunch", "DoubleSlam"),
    "skeleton_spear": ("SpearThrust", "SpearSweep"),
    "slime_v2": ("Tackle", "SlimeSpit"),
    "wyvern": ("TailWhip", "FireballSpit"),
    "zombie": ("ClawSwipe", "FrenzyClaw"),
    "blackflame_dragon": ("Idle", "Roar", "Breath"),
    "magma_tiger": ("ClawSwipe", "MagmaPounce", "RoarBreath"),
    "ice_wolf_guardian": ("IceBreath", "ClawSlash", "Howl", "PounceBite"),
}
EFFECTS = {
    "vfx_blackflame_breath", "vfx_crimson_magic_circle", "vfx_obsidian_flame_pillar",
    "vfx_magma_breath_eruption", "vfx_magma_claw_slash",
}


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def catalog():
    return load(OUT / "enemy_catalog.json")


def test_catalog_bindings(catalog):
    assert (catalog["schema_version"], catalog["ppm"], catalog["elevation"], catalog["fps"]) == (1, 41.625, 30, 12)
    assert catalog["direction_convention"] == "camera_azimuth_not_screen_facing"
    assert len(catalog["enemies"]) == len(ENEMIES)
    assert {e["id"] for e in catalog["enemies"]} == set(ENEMIES)
    assert set(catalog["vfx_assets"]) == EFFECTS
    referenced = set()
    for entry in catalog["enemies"]:
        assert {clip["name"] for clip in entry["clips"] if clip["vfx"]} == set(ENEMIES[entry["id"]])
        for clip in entry["clips"]:
            assert 0 <= clip["peak_time_sec"] <= clip["duration_sec"]
            for binding in clip["vfx"]:
                assert 0 <= binding["trigger_time_sec"] < clip["duration_sec"]
                assert 0 < binding["duration_sec"] <= clip["duration_sec"] - binding["trigger_time_sec"] + 1e-8
                assert binding["blend_mode"] in {"alpha", "additive"}
                assert len(binding["offset_local_xyz"]) == len(binding["light_color_rgb"]) == 3
                assert min(binding["light_color_rgb"]) >= 0 and max(binding["light_color_rgb"]) <= 255
                assert min(binding["scale"], binding["light_intensity"], binding["light_radius"]) > 0
                if binding["kind"] == "baked_glb_vfx":
                    effect = catalog["vfx_assets"][binding["vfx_id"]]
                    referenced.add(binding["vfx_id"])
                    assert binding["vfx_manifest_path"] == effect["manifest_path"]
                    assert binding["vfx_glb_path"] == effect["source_glb"]
                else:
                    assert binding["kind"] == "procedural_pixel_vfx" and binding["preset_type"]
    assert referenced == EFFECTS


def test_boss_binding_timings_and_offsets(catalog):
    entries = {entry["id"]: entry for entry in catalog["enemies"]}
    dragon = load(ROOT / "outputs/bosses/blackflame_dragon/vfx/blackflame_dragon_vfx.json")
    tiger = load(ROOT / "outputs/bosses/magma_tiger/vfx/magma_tiger_vfx.json")
    wolf = load(ROOT / "outputs/bosses/ice_wolf_guardian/ice_wolf_vfx_config.json")
    for enemy, definitions in (("blackflame_dragon", dragon["vfx"]), ("magma_tiger", tiger["skills"]),
                               ("ice_wolf_guardian", wolf["vfx_events"])):
        clips = {clip["name"]: clip for clip in entries[enemy]["clips"]}
        for definition in definitions:
            clip = clips[definition["clip"]]
            binding, = clip["vfx"]
            assert binding["offset_local_xyz"] == definition["origin"]
            assert binding["attach_bone"] == definition["bone"]
            if "aim" in definition:
                assert binding["aim_local_xyz"] == definition["aim"]
            if "vfx_glb" in definition or "glb_asset" in definition:
                glb = definition.get("vfx_glb") or definition["glb_asset"]
                assert binding["vfx_id"] == Path(glb).stem
            start = definition.get("trigger_frac", definition.get("strike_start",
                                       definition.get("aura_start", definition.get("bite_impact"))))
            end = definition.get("end_frac", definition.get("strike_end",
                                     definition.get("aura_end", definition.get("impact_end"))))
            if start is None and enemy != "ice_wolf_guardian":
                start, end = definition.get("charge_end"), definition.get("spray_end")
            if start is not None:
                assert binding["trigger_time_sec"] == pytest.approx(start * clip["duration_sec"])
                assert binding["duration_sec"] == pytest.approx((end - start) * clip["duration_sec"])


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def convert(*args):
    subprocess.run([sys.executable, str(ROOT / "scripts/convert_enemies_hd2d.py"), *map(str, args)],
                   cwd=ROOT, check=True)


@pytest.mark.parametrize("asset_id", [*ENEMIES, *sorted(EFFECTS)])
def test_atlas_contract(catalog, asset_id):
    asset = (next(e for e in catalog["enemies"] if e["id"] == asset_id) if asset_id in ENEMIES
             else catalog["vfx_assets"][asset_id])
    path = OUT / asset["manifest_path"]
    manifest = load(path)
    source = (ROOT / asset["source_glb"]).read_bytes()
    assert manifest["source_glb_sha256"] == asset["source_glb_sha256"] == hashlib.sha256(source).hexdigest()
    json_size = struct.unpack_from("<I", source, 12)[0]
    gltf = json.loads(source[20:20 + json_size])
    assert [c["name"] for c in manifest["clips"]] == [a["name"] for a in gltf["animations"]]
    assert manifest["animation_type"] == ("skinned" if gltf.get("skins") else "node_animated")
    assert (manifest["ppm"], manifest["fps"], manifest["camera"]["elevation"]) == (41.625, 12, 30)
    maps = manifest["maps"]
    assert set(maps) == ({"color", "normal", "depth"} if asset_id in ENEMIES else {"color", "depth"})
    frames = []
    for clip in manifest["clips"]:
        assert [d["yaw"] for d in clip["directions"]] == list(range(0, 360, 45))
        for direction in clip["directions"]:
            steps = max(1, round(clip["duration_sec"] * manifest["fps"]))
            count = steps + int(not clip["loop"])
            assert len(direction["frames"]) == clip["frame_count"] == count
            for index, frame in enumerate(direction["frames"]):
                assert frame["frame_index"] == index
                assert frame["timestamp_sec"] == pytest.approx(index * (clip["duration_sec"] / steps))
            frames.extend(direction["frames"])
    if manifest["animation_type"] == "node_animated":
        assert len({f["sha256_rgba"]["color"] for f in manifest["clips"][0]["directions"][0]["frames"]}) > 2
    assert len(frames) == manifest["atlas"]["total_frames"] == asset["atlas_total_frames"]
    assert manifest["atlas"]["padding_px"] == 2
    assert len({len(m["pages"]) for m in maps.values()}) == 1
    assert {f["page"] for f in frames} == set(range(len(maps["color"]["pages"])))
    visible = False
    for page_index in range(len(maps["color"]["pages"])):
        page_frames = [f for f in frames if f["page"] == page_index]
        for name, info in maps.items():
            page = info["pages"][page_index]
            assert page["index"] == page_index
            with Image.open(path.parent / page["path"]) as image:
                assert image.mode == "RGBA" and max(image.size) <= 4096
                assert ("srgb" in image.info) == (name == "color")
                assert not {"gamma", "icc_profile", "chromaticity"} & image.info.keys()
                pixels = np.asarray(image)
            assert hashlib.sha256(pixels.tobytes()).hexdigest() == page["sha256_rgba"]
            if name == "color":
                alpha = pixels[..., 3]
                assert np.all((alpha == 0) | (alpha == 255))
            else:
                assert np.array_equal(alpha, pixels[..., 3])
            if name == "depth":
                opaque = alpha != 0
                values = pixels[..., 0].astype(np.uint16) * 256 + pixels[..., 1]
                assert not pixels[..., 2].any()
                assert np.all((values[opaque] > 0) & (values[opaque] < 65535))
            used = np.zeros(alpha.shape, dtype=bool)
            for frame in page_frames:
                x, y, w, h = frame["rect"]
                assert (w, h) == (manifest["canvas_width"], manifest["canvas_height"])
                assert 2 <= x <= alpha.shape[1] - w - 2 and 2 <= y <= alpha.shape[0] - h - 2
                assert (x - 2) % (w + 4) == (y - 2) % (h + 4) == 0
                assert not used[y:y+h, x:x+w].any()
                used[y:y+h, x:x+w] = True
                cell = pixels[y:y+h, x:x+w]
                assert not cell[[0, -1], :, 3].any() and not cell[:, [0, -1], 3].any()
                assert hashlib.sha256(cell.tobytes()).hexdigest() == frame["sha256_rgba"][name]
                visible |= bool(cell[..., 3].any())
                if asset_id in ENEMIES:
                    assert cell[..., 3].any()
            assert not pixels[~used].any()
    assert visible


def test_only_slime_is_deterministic(catalog, tmp_path):
    sources = [*catalog["enemies"], *catalog["vfx_assets"].values()]
    before = {a["source_glb"]: sha(ROOT / a["source_glb"]) for a in sources}
    convert("--only", "slime_v2", "--out", tmp_path)
    original = OUT / "slime_v2"
    rerun = tmp_path / "slime_v2"
    assert sorted(p.name for p in original.iterdir()) == sorted(p.name for p in rerun.iterdir())
    for path in original.glob("*.png"):
        assert sha(path) == sha(rerun / path.name)
    manifests = [load(p / "manifest.json") for p in (original, rerun)]
    for manifest in manifests:
        del manifest["bake_seconds"]
    assert manifests[0] == manifests[1]
    assert {path: sha(ROOT / path) for path in before} == before


def test_vfx_paginates_at_custom_limit(tmp_path):
    convert("--only", "vfx_magma_claw_slash", "--out", tmp_path, "--max-page-size", 256, "--fps", 16)
    catalog = load(tmp_path / "enemy_catalog.json")
    effect = catalog["vfx_assets"]["vfx_magma_claw_slash"]
    manifest = load(tmp_path / effect["manifest_path"])
    assert catalog["fps"] == manifest["fps"] == 16
    assert not catalog["enemies"] and effect["atlas_pages"] > 1
    assert effect["frame_count"] == 11 and effect["atlas_total_frames"] == 88
    assert all(max(p["width"], p["height"]) <= 256 for m in manifest["maps"].values() for p in m["pages"])


def test_static_vfx_bakes_bind_pose(tmp_path):
    roster = load(ROOT / "configs/enemy_hd2d_roster.json")
    entry = next(v for v in roster["vfx_assets"] if v["id"] == "vfx_magma_breath_eruption")
    source = (ROOT / entry["source_glb"]).read_bytes()
    size = struct.unpack_from("<I", source, 12)[0]
    doc = json.loads(source[20:20 + size])
    del doc["animations"]
    chunk = json.dumps(doc).encode("utf-8")
    chunk += b" " * (-len(chunk) % 4)
    tail = source[20 + size:]
    path = tmp_path / "static.glb"
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(chunk) + len(tail), len(chunk), b"JSON")
                     + chunk + tail)
    entry.update(id="static_vfx", source_glb=path.as_posix())
    roster_path = tmp_path / "roster.json"
    roster_path.write_text(json.dumps(dict(schema_version=1, enemies=[], vfx_assets=[entry])), encoding="utf-8")
    out = tmp_path / "out"
    convert("--roster", roster_path, "--out", out)
    result = load(out / "enemy_catalog.json")["vfx_assets"]["static_vfx"]
    assert result["animation_type"] == "static"
    assert result["frame_count"] == 1 and result["atlas_total_frames"] == 8
    assert result["source_glb_sha256"] == sha(path)


def test_review_files(catalog):
    for name in ("enemies_8_overview_2x.png", "enemies_vfx_5_sheet_2x.png",
                 "boss_blackflame_dragon_8dir_attack.gif", "boss_magma_tiger_8dir_attack.gif",
                 "enemy_wyvern_8dir_fireball.gif"):
        with Image.open(OUT / "_review" / name) as image:
            image.verify()
        if name.endswith(".gif"):
            with Image.open(OUT / "_review" / name) as image:
                assert image.n_frames > 1
