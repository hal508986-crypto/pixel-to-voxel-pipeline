"""他研究向けの境界 API（任意利用。R06 は R01/R11 の完成を前提にしない）。

- quick_feasibility: R11 の探索ループ向け。L1（幾何）のみ・数百 ms 以下。フル評価の代替ではなく、探索後に evaluate_asset で精密再評価する。
- to_feedback: R01 の修正ループ向け。評価レポートを「何を直すか」の構造化リストへ変換する。
"""
from __future__ import annotations

import time

import numpy as np

from . import l1_geometry

# 実装済みコードのみ。対処は提案であり、種族契約・既存規格を優先する。
ACTIONS = {
    "L0_KHRONOS": "GLB を Khronos 0 errors / 0 warnings にする（エクスポート設定・アクセサ min/max を確認）",
    "L0_NORMALS": "法線を単位長にする（NaN/Inf を除去）",
    "L0_CROSS_BONE": "骨境界を跨ぐ面を作らない（ボーン別に頂点を分割して書き出す）",
    "L0_NON_RIGID": "剛体スキニング（重み 1.0）に統一する",
    "L1_GROUNDING": "足元を Y=0 に合わせる（浮遊種族ならプロファイルを monster_floating にする）",
    "L1_MIXEL": "部位の縮尺を整数 vox ピッチに揃える（非整数倍の拡縮・混在解像度をやめる）",
    "L1_FLOATING_COMPONENTS": "分離した部位を隣接部位と格子点を共有させて接続する（意図的な別体ならプロファイルの許容成分数を見直す）",
    "L3_STATIC_BIAS": "クリップの振幅を増やす（Idle は対象外。種族の運動強度が人型と異なるならプロファイルを調整する）",
    "L5_TRIANGLE_BUDGET": "面数を減らす（面の結合・不要な内部面の除去）",
}


def quick_feasibility(verts: np.ndarray, tris: np.ndarray, profile: dict) -> dict:
    t0 = time.perf_counter()
    lr = l1_geometry.evaluate(verts, tris, profile)
    cost = round((time.perf_counter() - t0) * 1000, 2)
    if lr.status == "skipped":
        return {"feasible": None, "reasons": [], "scope": "L1_only", "cost_ms": cost, "note": lr.skipped_reason}
    reasons = [f.code for f in lr.findings]
    return {"feasible": not reasons, "reasons": reasons, "scope": "L1_only", "cost_ms": cost,
            "note": "探索用の軽量判定。Khronos・骨境界・動作は未評価（採用前に evaluate_asset を実行する）"}


def to_feedback(report: dict) -> dict:
    issues = []
    for key, enforced in (("hard_failures", True), ("warnings", False), ("shadow_findings", False), ("advisory", False)):
        for f in report.get(key, []):
            issues.append({"code": f["code"], "layer": f["layer"], "tier": f["tier"], "enforced": enforced and f["tier"] == "hard",
                           "message": f["message"], "value": f.get("value"), "threshold": f.get("threshold"),
                           "action": ACTIONS.get(f["code"])})
    return {"asset_id": report["asset_id"], "profile": report["profile"], "overall_pass": report["overall_pass"],
            "blocking": report["overall_pass"] is not True, "issues": issues, "not_evaluated": report.get("skipped", [])}
