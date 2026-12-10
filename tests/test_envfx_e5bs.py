"""E5b-S: ユニットを含むゲートシーン（D1）の生成と、計測ランナーの純ロジック。"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import envfx_e5bs_scenes as sc  # noqa: E402

BASE = ROOT / "outputs/envfx/scenes/field_60x60_envfx_e5b0.scene"
pytestmark = pytest.mark.skipif(not BASE.is_file(), reason="基底シーン（outputs/envfx/scenes）がない")


def _lines():
    return BASE.read_text(encoding="utf-8").splitlines()


def test_unit_scene_has_12_units_and_3_chests_all_outlined():
    rows = sc.parse_scene(sc.unit_scene_lines(_lines()))
    units = [p for p in rows if any(p[0] == u for u, _ in sc.UNITS)]
    chests = [p for p in rows if p[0] in sc.CHESTS]
    assert len(units) == 12 and len(chests) == 3
    assert all(p[6] == "1" for p in units + chests)
    assert sum(1 for _, c in sc.UNITS if c == "hero") == 6 and sum(1 for _, c in sc.UNITS if c == "mass") == 6


def test_unit_scene_keeps_the_base_map_without_the_old_hero():
    base = sc.parse_scene(_lines())
    rows = sc.parse_scene(sc.unit_scene_lines(_lines()))
    old = [p for p in base if "ibuki" in p[0]]
    assert len(old) == 1  # 基底には元のヒーローが 1 体ある
    static_rows = [p for p in rows if not any(p[0] == u for u, _ in sc.UNITS) and p[0] not in sc.CHESTS]
    assert len(static_rows) == len([p for p in base if "ibuki" not in p[0]])


def test_slots_are_free_flat_tiles_on_a_two_metre_lattice_without_overlap():
    rows = sc.parse_scene(_lines())
    free = sc.free_flat_cells([p for p in rows if "ibuki" not in p[0]])
    slots = sc.pick_slots(free, 15)
    assert len(set(slots)) == 15 and all(s in free for s in slots)
    assert all(x % 2 == 0 and z % 2 == 0 for x, z in slots)


def test_slots_are_closest_to_the_center_first_and_deterministic():
    free = {(x, z) for x in range(0, 41) for z in range(0, 41)}
    a = sc.pick_slots(free, 5, center=(20.0, 20.0))
    assert a == sc.pick_slots(free, 5, center=(20.0, 20.0))
    assert a[0] == (20, 20)
    assert sorted(((x - 20) ** 2 + (z - 20) ** 2) for x, z in a) == [((x - 20) ** 2 + (z - 20) ** 2) for x, z in a]


def test_pick_slots_raises_when_the_map_is_too_small():
    with pytest.raises(ValueError):
        sc.pick_slots({(0, 0), (2, 0)}, 3)


def test_unit_glbs_exist():
    for path, _ in sc.UNITS:
        assert (ROOT / path).is_file(), path
    for path in sc.CHESTS:
        assert (ROOT / path).is_file(), path


def test_cost_scenes_have_the_expected_counts_and_classes():
    for name, (unit_list, chest_list) in sc.COST_SCENES.items():
        rows = sc.parse_scene(sc.unit_scene_lines(_lines(), unit_list, chest_list))
        units = [p for p in rows if any(p[0] == u for u, _ in sc.UNITS)]
        chests = [p for p in rows if p[0] in sc.CHESTS]
        assert len(units) == len(unit_list) and len(chests) == len(chest_list), name
        assert all(p[6] == "1" for p in units + chests)
    assert {c for _, c in sc.class_units("hero")} == {"hero"} and {c for _, c in sc.class_units("mass")} == {"mass"}
    assert len(sc.class_units("hero")) == 12 and len(sc.class_units("mass")) == 12


def test_runner_labels_include_case_and_batch_so_batches_never_overwrite_each_other():
    """指摘 2: バッチ（サイズの組・タイムスタンプ）の識別子が違えば、case・ortho・条件が同じでもラベルが衝突しない。"""
    import run_envfx_e5bs_bench as rb

    a = rb.abba_tag("field60", 7, "base,cull", None, "0101_000000")
    b = rb.abba_tag("field60", 7, "base,cull", None, "0101_000100")
    assert a != b and "field60" in a and "0101_000000" in a
    # 同じ --tag を共有しても、case が違えば衝突しない（過去の cull タグの衝突の再現）
    assert rb.abba_tag("units", 23, "base,cull", "cull", "X") != rb.abba_tag("field60", 23, "base,cull", "cull", "X")
    r1 = rb.resolution_label("units", 16, 2048, 0, "1024_0101_000000")
    r2 = rb.resolution_label("units", 16, 2048, 0, "1536_0101_000500")
    assert r1 != r2 and "2048" in r1 and "units" in r1
    assert rb.batch_id(1024) .startswith("1024_")


def test_display_state_has_all_keys_and_sane_values_on_windows():
    import envfx_display_state as ds

    state = ds.capture()
    assert set(state) == set(ds.KEYS)
    if sys.platform == "win32":
        assert state["display_hz"] and state["display_hz"] >= 1
        assert state["display_width"] and state["display_height"]
        assert state["idle_seconds"] is not None and state["idle_seconds"] >= 0
