"""E5b-S: 影パスのカリング判定（viewer/src/shadow_cull.h）の単体テスト。viewer/tests/shadow_cull_test.cpp を cl でビルドして実行する。"""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CPP_TEST = ROOT / "viewer/tests/shadow_cull_test.cpp"
BUILD_PS1 = ROOT / "viewer/build_shadow_cull_test.ps1"
BUILD_DIR = ROOT / "outputs/envfx/e5bs/build"


def _cpp_names():
    return re.findall(r'Report\("([a-z0-9_]+)"', CPP_TEST.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def cpp_results():
    build = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BUILD_PS1)],
                           capture_output=True, text=True, timeout=300)
    if build.returncode != 0:
        if "MSVC x64 was not found" in build.stdout + build.stderr or "vswhere" in build.stdout + build.stderr:
            pytest.skip("MSVC が無いので C++ の単体テストを飛ばす")
        pytest.fail(f"ビルド失敗:\n{build.stdout}\n{build.stderr}")
    run = subprocess.run([str(BUILD_DIR / "shadow_cull_test.exe")], capture_output=True, text=True, timeout=120)
    results = dict(re.findall(r"^TEST (\S+) (PASS|FAIL)", run.stdout, re.MULTILINE))
    results["__stdout__"] = run.stdout
    results["__returncode__"] = run.returncode
    return results


@pytest.mark.parametrize("name", _cpp_names())
def test_cpp_shadow_cull(cpp_results, name):
    assert cpp_results.get(name) == "PASS", cpp_results["__stdout__"]


def test_cpp_suite_exits_zero(cpp_results):
    assert cpp_results["__returncode__"] == 0, cpp_results["__stdout__"]


def test_cpp_suite_has_the_required_coverage():
    names = set(_cpp_names())
    required = {"ortho_never_culls_a_caster_whose_shadow_line_enters_the_view", "ortho_tall_caster_just_outside_whose_shadow_enters_is_needed",
                "planes_low_caster_just_outside_is_not_needed", "shipped_default_enables_every_lossless_option_and_no_diagnostics",
                "parse_diagnostic_toggles",
                "ortho_never_culls_a_caster_whose_bounding_sphere_surface_shadow_enters_the_view",
                "planes_never_culls_a_caster_whose_bounding_sphere_surface_shadow_enters_the_view"}
    assert required <= names, required - names
