"""R06-S01 FN-10 回帰: verify_all_glbs が min_y(接地) を実際に検査すること。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verify_all_glbs as v


def test_grounded_passes_within_tolerance():
    v.assert_grounded("a.glb", 0.0)
    v.assert_grounded("a.glb", 5e-5)


def test_floor_penetration_fails():
    with pytest.raises(AssertionError, match="a.glb"):
        v.assert_grounded("a.glb", -0.3)


def test_floating_fails_unless_allowlisted():
    with pytest.raises(AssertionError):
        v.assert_grounded("fly.glb", 0.5)
    v.assert_grounded("fly.glb", 0.5, ungrounded_allowlist={"fly.glb"})


def test_no_vertices_inf_fails():
    with pytest.raises(AssertionError):
        v.assert_grounded("empty.glb", float("inf"))
