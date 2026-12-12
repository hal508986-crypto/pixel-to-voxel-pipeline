"""露出肌を清潔な単色で表示し、衣装の陰影を維持する回帰テスト。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from core.palette import MAT_PRIMARY_CLOTH, MAT_SKIN, compute_modular_palette_grid, load_palette_spec


def test_exposed_skin_ignores_local_ao_bias_and_noise_but_clothing_keeps_shading():
    spec = load_palette_spec()
    skin = spec["categories"]["Skin"]
    assert skin["shade_mode"] == "flat"
    skin_base = skin["flat_palette_index"]

    mat = np.zeros((11, 11, 11), dtype=np.uint8)
    mat[2:9, 2:9, 2:9] = MAT_SKIN
    mat[4:8, 4:8, 4:8] = MAT_PRIMARY_CLOTH

    # 顔・手足に入っていた可能性のある局所biasを極端に振っても肌は一定にする。
    bias = np.zeros(mat.shape, dtype=np.float32)
    bias[mat == MAT_SKIN] = np.linspace(-1.0, 1.0, np.count_nonzero(mat == MAT_SKIN))
    bias[mat == MAT_PRIMARY_CLOTH] = np.linspace(-0.8, 0.8, np.count_nonzero(mat == MAT_PRIMARY_CLOTH))
    fixed = np.zeros(mat.shape, dtype=np.uint8)
    fixed[3, 3, 3] = 55

    result = compute_modular_palette_grid(mat, bias, fixed, spec=spec)

    skin_pixels = (mat == MAT_SKIN) & (fixed == 0)
    assert set(np.unique(result[skin_pixels])) == {skin_base}
    assert result[3, 3, 3] == 55  # 顔の瞳・口など固定色は従来どおり優先
    assert len(np.unique(result[mat == MAT_PRIMARY_CLOTH])) >= 2
