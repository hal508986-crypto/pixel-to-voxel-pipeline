#!/usr/bin/env python3
"""3頭身ボクセル片手剣士 標準リグ・戦闘モーション研究 再生成スクリプト (rebuild.py)。

ハードコードされた絶対パスを一切含まず、相対パスのみで
Weapon(sword_1h.glb) -> Baseline -> Blocking -> Round 1 -> Round 2 -> Round 3 -> Final Best (+武器交換テスト) -> 比較ビューワー
を一括または段階的に再生成・検証できる。

使用例:
  python3 sources/rebuild.py --repo ../repo --verify-final
  python3 sources/rebuild.py --repo ../repo --all
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SOURCES_DIR = Path(__file__).resolve().parent
GEN_DIR = SOURCES_DIR / "generators"
RESEARCH_ROOT = SOURCES_DIR.parent


def _run(cmd: list[str], cwd: Path) -> None:
    print(f"[rebuild] RUN: {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=str(cwd))
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}")


def main() -> None:
    ap = argparse.ArgumentParser(description="3頭身ボクセル片手剣士 研究成果物 再生成ツール")
    ap.add_argument(
        "--repo",
        default=str(RESEARCH_ROOT.parent / "repo"),
        help="pixel-to-voxel-pipeline クローンディレクトリへのパス",
    )
    ap.add_argument("--all", action="store_true", help="Weapon + 全ステージ (Baseline〜Final Best) + Viewer を再生成")
    ap.add_argument("--verify-final", action="store_true", help="Weapon + Round 3 + Final Best (+武器交換テスト) + Viewer を再生成・検証")
    ap.add_argument("--no-render", action="store_true", help="プレビューPNGレンダリングを省略して高速実行")
    args = ap.parse_args()

    repo_root = Path(args.repo).resolve()
    if not (repo_root / "scripts" / "build_voxel_base3h_ref.py").exists():
        raise FileNotFoundError(
            f"pixel-to-voxel-pipeline リポジトリが見つかりません: {repo_root}\n"
            f"--repo オプションで有効なリポジトリパスを指定してください。"
        )

    py = sys.executable
    extra = ["--no-render"] if args.no_render else []

    if args.all:
        _run([py, str(GEN_DIR / "weapon_sword_1h.py"), "--repo-root", str(repo_root), "--out-glb", str(RESEARCH_ROOT / "final_best" / "sword_1h.glb"), "--out-json", str(RESEARCH_ROOT / "final_best" / "weapon_definition.json")], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "gen_baseline.py"), "--repo", str(repo_root), "--out", str(RESEARCH_ROOT / "baseline"), *extra], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "gen_blocking_candidates.py"), "--repo", str(repo_root), "--out", str(RESEARCH_ROOT / "blocking"), *extra], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "gen_round1.py"), "--repo", str(repo_root), "--out", str(RESEARCH_ROOT / "round_01"), *extra], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "gen_round2.py"), "--repo", str(repo_root), "--out", str(RESEARCH_ROOT / "round_02"), *extra], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "gen_round3.py"), "--repo", str(repo_root), "--out", str(RESEARCH_ROOT / "round_03"), *extra], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "gen_final_best.py"), "--repo", str(repo_root), "--research", str(RESEARCH_ROOT), "--out", str(RESEARCH_ROOT / "final_best"), *extra], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "build_swordsman_viewer.py"), "--research", str(RESEARCH_ROOT), "--out", str(RESEARCH_ROOT / "viewer" / "comparison_viewer.html")], RESEARCH_ROOT)
    else:
        # デフォルト / --verify-final: 武器 + Final Best (+武器交換テスト) + Viewer の再生成・検証
        _run([py, str(GEN_DIR / "weapon_sword_1h.py"), "--repo-root", str(repo_root), "--out-glb", str(RESEARCH_ROOT / "final_best" / "sword_1h.glb"), "--out-json", str(RESEARCH_ROOT / "final_best" / "weapon_definition.json")], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "gen_final_best.py"), "--repo", str(repo_root), "--research", str(RESEARCH_ROOT), "--out", str(RESEARCH_ROOT / "final_best"), *extra], RESEARCH_ROOT)
        _run([py, str(GEN_DIR / "build_swordsman_viewer.py"), "--research", str(RESEARCH_ROOT), "--out", str(RESEARCH_ROOT / "viewer" / "comparison_viewer.html")], RESEARCH_ROOT)

    audit_path = RESEARCH_ROOT / "final_best" / "audit.json"
    if audit_path.exists():
        aud = json.loads(audit_path.read_text(encoding="utf-8"))
        print("[rebuild] FINAL TECHNICAL GATES:", json.dumps(aud["gates"], ensure_ascii=False))
        if not aud["gates"].get("all_technical_gates_pass"):
            raise RuntimeError("Final Best technical gates failed!")
    print("[rebuild] ALL DONE SUCCESSFULLY.")


if __name__ == "__main__":
    main()
