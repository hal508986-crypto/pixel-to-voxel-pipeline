"""E5b-O（輪郭線の再設計・案 A）の単体テスト。

- C++ の純粋ロジック（モード解析・対象の分類・矩形の統合・球の投影）: viewer/tests/outline_targets_test.cpp を cl でビルドして実行する。
"""

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

CPP_TEST = ROOT / "viewer/tests/outline_targets_test.cpp"
BUILD_PS1 = ROOT / "viewer/build_outline_targets_test.ps1"
BUILD_DIR = ROOT / "outputs/envfx/e5bo/build"


def _cpp_names():
    return re.findall(r'Report\("([a-z0-9_]+)"', CPP_TEST.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cpp_results():
    """テスト exe をビルドして実行し、{テスト名: PASS|FAIL} を返す。MSVC が無ければ skip。"""
    if not (ROOT / "viewer/src/outline_targets.h").is_file():
        pytest.fail("viewer/src/outline_targets.h がまだ無い（Red）")
    build = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BUILD_PS1)],
                           capture_output=True, text=True, timeout=300)
    if build.returncode != 0:
        if "MSVC x64 was not found" in build.stdout + build.stderr or "vswhere" in build.stdout + build.stderr:
            pytest.skip("MSVC が無いので C++ の単体テストを飛ばす")
        pytest.fail(f"ビルド失敗:\n{build.stdout}\n{build.stderr}")
    run = subprocess.run([str(BUILD_DIR / "outline_targets_test.exe")], capture_output=True, text=True, timeout=120)
    results = dict(re.findall(r"^TEST (\S+) (PASS|FAIL)", run.stdout, re.MULTILINE))
    results["__stdout__"] = run.stdout
    results["__returncode__"] = run.returncode
    return results


@pytest.mark.parametrize("name", _cpp_names())
def test_cpp_outline_targets(cpp_results, name):
    assert cpp_results.get(name) == "PASS", cpp_results["__stdout__"]


def test_cpp_suite_exits_zero(cpp_results):
    assert cpp_results["__returncode__"] == 0, cpp_results["__stdout__"]


def test_cpp_suite_has_the_required_coverage():
    names = set(_cpp_names())
    required = {"parse_mode_accepts_the_three_names", "default_mode_is_targets", "classify_matrix_role_x_rig_x_flag", "classify_rigged_mechanism_is_not_a_target", "resolve_explicit_role_overrides_rig",
                "merge_caps_count_for_many_inputs", "merge_output_covers_every_input", "project_behind_camera_fails"}
    assert required <= names, required - names


# ---- スケーリング用シーンの生成（計測ランナー） ----

def _flagged(path):
    return [l.split() for l in path.read_text(encoding="utf-8").splitlines() if l and not l.startswith("#") and l.split()[6] == "1"]


@pytest.mark.parametrize("kind,n", [("rigged", 1), ("rigged", 16), ("static", 4), ("static", 64), ("chest", 1), ("chest", 16)])
def test_scale_scene_has_exactly_n_flagged_targets(kind, n):
    import run_envfx_e5bo_bench as runner
    path, _case, _ortho = runner.make_scale_scene(kind, n)
    flagged = _flagged(path)
    assert len(flagged) == n
    if kind == "rigged":
        assert all("ibuki" in p[0] for p in flagged)
    elif kind == "chest":
        assert all("chest_" in p[0] for p in flagged)
    else:
        assert all(any(w in p[0] for w in runner.STATIC_PROPS) for p in flagged)


def test_scale_scene_never_flags_foliage():
    import run_envfx_e5bo_bench as runner
    path, _c, _o = runner.make_scale_scene("static", 64)
    assert not any("tree" in p[0] for p in _flagged(path))


def test_scale_scene_drops_the_original_hero_flag():
    import run_envfx_e5bo_bench as runner
    path, _c, _o = runner.make_scale_scene("static", 1)
    assert not any("ibuki" in p[0] for p in _flagged(path))


# ---- E5b-S Step 0 / D4: 製品設定の記録に、ウォームアップ後の mask・filter の回数を足す ----

def test_product_report_records_post_warmup_outline_calls(tmp_path):
    import run_envfx_e5b0_bench as b0
    import run_envfx_e5bp_bench as bp
    exe = ROOT / "viewer/build/quarter_viewer.exe"
    if not exe.is_file():
        pytest.skip("quarter_viewer.exe がありません")
    bp.EXE["path"] = exe
    target, _ = b0.camera_target("field60", 23)
    info, _rows = bp.run_product("d4", "field_60x60_envfx_e5b0", 23, target, tmp_path, frames=120, extra=("--outline-mode", "targets"))
    # ウォームアップは全モードを一巡する（全インスタンスを描く legacy のサイクルを含む）ので、従来の最大値は通常フレームの値ではない。
    assert info["outline_mask_calls_post_warmup"] == info["outline_mask_calls_last"] > 0
    assert info["outline_filter_calls_post_warmup"] == info["outline_filter_calls_last"] >= 1
    assert info["outline_mask_calls_post_warmup"] < info["outline_mask_calls"]
