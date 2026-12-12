import importlib.util
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "report_path_utils.py"
SPEC = importlib.util.spec_from_file_location("m1_report_path_utils", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
utils = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(utils)


def test_audit_glb_path_is_repository_relative_and_portable(tmp_path):
    repository = tmp_path / "repo"
    glb = repository / "research" / "masspack_m1" / "sample.glb"
    result = utils.make_audit_glb_path_relative({"glb": str(glb)}, repository)

    assert result == {"glb": "research/masspack_m1/sample.glb"}


def test_audit_glb_path_outside_repository_is_rejected(tmp_path):
    repository = tmp_path / "repo"
    outside = tmp_path / "elsewhere.glb"

    try:
        utils.make_audit_glb_path_relative({"glb": str(outside)}, repository)
    except ValueError:
        pass
    else:
        raise AssertionError("Audit reports must not retain paths outside the repository")
