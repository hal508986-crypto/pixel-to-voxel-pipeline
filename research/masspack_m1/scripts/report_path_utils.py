"""研究レポート内の生成物パスをリポジトリ相対に正規化する。"""
from __future__ import annotations

from pathlib import Path


def make_audit_glb_path_relative(audit: dict, repository_root: Path) -> dict:
    """監査結果のGLB参照を相対パスへ変え、リポジトリ外の参照を拒否する。"""
    if not isinstance(audit.get("glb"), str):
        raise ValueError("Animation audit result must contain a GLB path")

    root = repository_root.resolve()
    glb_path = Path(audit["glb"]).resolve()
    try:
        portable_path = glb_path.relative_to(root).as_posix()
    except ValueError as exc:
        raise ValueError("Animation audit GLB must be inside the repository") from exc

    result = dict(audit)
    result["glb"] = portable_path
    return result
