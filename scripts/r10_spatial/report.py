"""TerrainQualityReport: 構造化された品質レポート（JSON 化可能）。指標の多さは美術品質・面白さを保証しない。"""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

from .plan import DungeonPlan
from .plan_eval import plan_metrics
from .units import AgentProfile, NAV_CELL_M, TILE_M, VOX_PER_M

REPORT_VERSION = "r10-report-1"

UNVERIFIED = [
    "nav 解像度での通行（plan 予測は最終地形を保証しない）",
    "装飾・コライダー配置後の再評価",
    "Khronos 公式検証 / Windows・raylib 実機描画 / FPS",
]


def build_report(plan: DungeonPlan, agents: Sequence[AgentProfile], repair=None,
                 extra_unverified: Sequence[str] = ()) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "version": REPORT_VERSION,
        "plan_version": plan.version,
        "seed": plan.seed,
        "params": dict(plan.params),
        "resolution": {"plan_cell_m": TILE_M, "nav_cell_m": NAV_CELL_M, "render_vox_per_m": VOX_PER_M},
        "plan": {
            "size": list(plan.grid.floor.shape),
            "rooms": len(plan.rooms),
            "portals": len(plan.portals),
            "loops": plan.loop_count(),
            "dead_ends": plan.dead_end_count(),
            "floor_cells": int(plan.grid.floor.sum()),
            "connected": plan.is_connected(),
        },
        "agents": {a.name: plan_metrics(plan, a) for a in agents},
        "unverified": list(UNVERIFIED) + list(extra_unverified),
    }
    if repair is not None:
        out["repair"] = {"success": repair.success, "reason": repair.reason, "changed_cells": repair.changed_cells,
                         "changed_ratio": repair.changed_ratio, "passes": repair.passes,
                         "elapsed_ms": repair.elapsed_ms, "actions": list(repair.actions)}
    return out
