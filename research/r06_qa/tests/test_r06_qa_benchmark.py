import numpy as np

from research.r06_qa import benchmark as b


def test_split_is_deterministic_and_balanced_enough():
    ids = [f"case_{i}" for i in range(200)]
    s = [b.split_of(i) for i in ids]
    assert s == [b.split_of(i) for i in ids]
    assert 60 < s.count("dev") < 140


def test_dedupe_collapses_identical_bytes(tmp_path):
    (tmp_path / "a.glb").write_bytes(b"x"); (tmp_path / "b.glb").write_bytes(b"x"); (tmp_path / "c.glb").write_bytes(b"y")
    keep, dups = b.dedupe([{"id": n, "path": tmp_path / f"{n}.glb"} for n in "abc"])
    assert [k["id"] for k in keep] == ["a", "c"] and dups == [("b", "a")]


def test_spearman_known_values():
    assert abs(b.spearman([1, 2, 3, 4], [1, 2, 3, 4]) - 1) < 1e-9
    assert abs(b.spearman([1, 2, 3, 4], [4, 3, 2, 1]) + 1) < 1e-9
    assert abs(b.spearman([1, 2, 2, 4], [1, 3, 2, 4]) - 0.9486832980505138) < 1e-6


def test_summarize_counts_with_denominators():
    rows = [
        {"label": "clean", "split": "dev", "existing_gate_fail": False, "r06_flagged": True, "defect_type": None},
        {"label": "clean", "split": "heldout", "existing_gate_fail": False, "r06_flagged": False, "defect_type": None},
        {"label": "defect", "split": "dev", "existing_gate_fail": False, "r06_flagged": True, "defect_type": "mixel"},
        {"label": "defect", "split": "heldout", "existing_gate_fail": True, "r06_flagged": True, "defect_type": "mixel"},
    ]
    s = b.summarize(rows)
    assert s["all"]["clean_n"] == 2 and s["all"]["r06_flagged"] == {"fp": 1, "tp": 2}
    assert s["dev"]["existing"] == {"fp": 0, "tp": 0} and s["heldout"]["existing"] == {"fp": 0, "tp": 1}
    assert s["by_defect_type"]["mixel"] == {"n": 2, "existing": 1, "r06": 2}
