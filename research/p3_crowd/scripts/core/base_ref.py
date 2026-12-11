"""正式素体ビルダー (`build_voxel_base3h_ref.py`) の非破壊再利用ローダー。

元リポジトリの `scripts/build_voxel_base3h_ref.py` を変更せずそのまま import して
`build_body_voxels`, `build_arm_local_voxels`, `greedy_mesh_part`, `rotate_y_vox`,
`build_animation_config`, `sample_track`, `export_glb` 等を再利用する。
元リポジトリが近傍にない配布 ZIP 単体実行時は `baseline/build_voxel_base3h_ref_snapshot.py`
および `baseline/voxel_base3h_ref_animations.json` にフォールバックする。
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from types import ModuleType

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASELINE_DIR = PROJECT_ROOT / "baseline"
BASE_REVISION = "73bfb56c720c8cfdc70d94117c4d15a9890fb561"
TARGET_BASE_ID = "voxel_base3h_ref"

SPACE_BODY_WORLD = 0
SPACE_ARM_LOCAL_L = 1
SPACE_ARM_LOCAL_R = 2
SPACE_NAMES = {
    SPACE_BODY_WORLD: "body_world",
    SPACE_ARM_LOCAL_L: "arm_local_L",
    SPACE_ARM_LOCAL_R: "arm_local_R",
}

_CACHED_MOD: ModuleType | None = None


def _resolve_repo_builder(repo_root: Path | None = None) -> tuple[Path, Path | None]:
    candidates: list[Path] = []
    if repo_root is not None:
        candidates.append(repo_root)
    env_repo = os.environ.get("PIXEL_TO_VOXEL_REPO")
    if env_repo:
        candidates.append(Path(env_repo))
    # 開発ワークスペース上のリポジトリ位置も自動探索
    for parent in PROJECT_ROOT.parents:
        cand = parent / "repo" / "pixel-to-voxel-pipeline"
        if cand.exists():
            candidates.append(cand)
        cand2 = parent / "pixel-to-voxel-pipeline"
        if cand2.exists():
            candidates.append(cand2)

    for root in candidates:
        script = root / "scripts" / "build_voxel_base3h_ref.py"
        anim = root / "configs" / "voxel_base3h_ref_animations.json"
        if script.exists() and anim.exists():
            return script, anim

    snap = BASELINE_DIR / "build_voxel_base3h_ref_snapshot.py"
    snap_anim = BASELINE_DIR / "voxel_base3h_ref_animations.json"
    if snap.exists() and snap_anim.exists():
        return snap, snap_anim
    raise FileNotFoundError("build_voxel_base3h_ref.py が見つかりません。")


def load_base_ref(repo_root: Path | None = None) -> ModuleType:
    """正式素体ビルダーモジュールをロードして返す（キャッシュあり）。"""
    global _CACHED_MOD
    if _CACHED_MOD is not None and repo_root is None:
        return _CACHED_MOD

    script_path, anim_path = _resolve_repo_builder(repo_root)
    spec = importlib.util.spec_from_file_location("voxel_base3h_ref_mod", str(script_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"モジュールのロードに失敗: {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if anim_path is not None:
        mod.ANIMATION_CONFIG = anim_path
    _CACHED_MOD = mod
    return mod


def get_skeleton_config() -> dict:
    path = BASELINE_DIR / "voxel_base3h_ref_skeleton.json"
    if not path.exists():
        path = PROJECT_ROOT / "configs" / "voxel_base3h_ref_skeleton.json"
    return json.loads(path.read_text(encoding="utf-8"))


def get_animation_config(repo_root: Path | None = None) -> dict:
    ref = load_base_ref(repo_root)
    return ref.build_animation_config()


def get_bone_names(repo_root: Path | None = None) -> list[str]:
    ref = load_base_ref(repo_root)
    return [b["name"] for b in ref.BONES]


def get_bone_id_map(repo_root: Path | None = None) -> dict[str, int]:
    return {name: idx for idx, name in enumerate(get_bone_names(repo_root))}


def get_socket_map(repo_root: Path | None = None) -> dict[str, dict]:
    ref = load_base_ref(repo_root)
    return {s["name"]: s for s in ref.OPTIONAL_SOCKETS}
