"""M1素材単体・職業プリセット・決定論的NPCの正式4モーション監査。"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
P3_SCRIPTS = REPO_ROOT / "research" / "p3_crowd" / "scripts"
AUDIT_SCRIPTS = REPO_ROOT / "scripts"
for path in (str(AUDIT_SCRIPTS), str(P3_SCRIPTS)):
    if path not in sys.path:
        sys.path.insert(0, path)

from audit_animation import audit_glb
from compose_character import EquipmentConflictError, compose_character
from core.deterministic_rng import build_incompatible_map, generate_npc_deterministic
from export_glb import export_composed_character_glb
from report_path_utils import make_audit_glb_path_relative


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run(output_dir: Path, *, include_single_assets: bool = True, reuse_existing_glb: bool = False) -> dict[str, Any]:
    pointer = _read(REPO_ROOT / "assets" / "character_creator" / "catalog" / "current.json")
    catalog_dir = REPO_ROOT / "assets" / "character_creator" / "catalog" / pointer["catalog_dir"]
    catalog = _read(catalog_dir / "catalog.json")
    m1_entries = [item for item in catalog["assets"] if item["pack_id"] == "masspack_m1"]
    metas = {item["asset_id"]: _read(catalog_dir / "parts" / f"{item['asset_id']}.meta.json") for item in catalog["assets"]}
    harmonies = _read(REPO_ROOT / "research" / "p3_crowd" / "configs" / "color_harmonies.json")
    profiles = _read(REPO_ROOT / "research" / "masspack_m1" / "configs" / "npc_profiles_m1.json")
    incompat = build_incompatible_map(metas)
    revisions = {"catalog_revision": catalog["catalog_revision"], "base_revision": "73bfb56c720c",
                 "skeleton_revision": "73bfb56c720c", "animation_revision": "73bfb56c720c",
                 "palette_revision": "6ee850591e97"}
    presets_root = REPO_ROOT / "research" / "masspack_m1" / "presets"
    work = Path(output_dir).resolve()
    glb_root = work / "glb"
    glb_root.mkdir(parents=True, exist_ok=True)
    base_glb = glb_root / "formal_base_no_parts.glb"
    base_composed = compose_character([], parts_dir=catalog_dir / "parts", repo_root=REPO_ROOT)
    export_composed_character_glb(base_composed, base_glb, repo_root=REPO_ROOT)
    base_audit = make_audit_glb_path_relative(
        audit_glb(base_glb, vox_per_meter=70.0, airborne_clips=["Jump"]), REPO_ROOT
    )
    base_audit_path = work / "per_case" / "formal_base_no_parts.json"
    _write(base_audit_path, base_audit)
    base_findings = {
        (item["clip"], item["metric"], item["bone_or_pair"], item["severity"], item["observed"])
        for item in base_audit["findings"]
    }
    results: list[dict[str, Any]] = []

    def evaluate(case_id: str, parts: dict[str, str | None] | list[str], case_type: str) -> None:
        flat = [value for value in parts.values() if value] if isinstance(parts, dict) else list(parts)
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", case_id)
        glb_path = glb_root / f"{safe_id}.glb"
        row: dict[str, Any] = {"case_id": case_id, "case_type": case_type, "parts": flat}
        try:
            if not (reuse_existing_glb and glb_path.is_file()):
                composed = compose_character(flat, parts_dir=catalog_dir / "parts", repo_root=REPO_ROOT)
                export_composed_character_glb(composed, glb_path, repo_root=REPO_ROOT)
            audit = make_audit_glb_path_relative(
                audit_glb(glb_path, vox_per_meter=70.0, airborne_clips=["Jump"]), REPO_ROOT
            )
            audit_path = work / "per_case" / f"{safe_id}.json"
            _write(audit_path, audit)
            inherited = [item for item in audit["findings"] if
                         (item["clip"], item["metric"], item["bone_or_pair"], item["severity"], item["observed"]) in base_findings]
            material_findings = [item for item in audit["findings"] if item not in inherited]
            row.update({"status": "audited", "glb": str(glb_path.relative_to(REPO_ROOT)),
                        "audit": str(audit_path.relative_to(REPO_ROOT)), "clips": audit["summary"]["clips"],
                        "errors": audit["summary"]["errors"], "warnings": audit["summary"]["warnings"],
                        "inherited_base_errors": sum(item["severity"] == "error" for item in inherited),
                        "material_errors": sum(item["severity"] == "error" for item in material_findings),
                        "material_warnings": sum(item["severity"] == "warning" for item in material_findings),
                        "material_findings": material_findings,
                        "unverified": audit["unverified"]})
        except (EquipmentConflictError, KeyError, ValueError) as exc:
            row.update({"status": "composition_rejected", "reason": str(exc)})
        results.append(row)

    if include_single_assets:
        # 各新素材を他の同slot素材なしで素体へ単体装着し、全正式クリップを監査する。
        for entry in sorted(m1_entries, key=lambda item: item["asset_id"]):
            evaluate(f"single_{entry['asset_id']}", [entry["asset_id"]], "single_asset")

    # M1に含まれる8つの完成職業プリセットをそのまま監査する。
    for preset_path in sorted(presets_root.glob("preset_m1_*.json")):
        preset = _read(preset_path)
        evaluate(preset["preset_id"], preset["parts"], "job_preset")

    # 全職業から固定seedで1人ずつ選び、乱数生成後の完成構成も監査する。
    for index, job_id in enumerate(sorted(profiles["profiles"])):
        npc = generate_npc_deterministic(20261212 + index, job_id, profiles, harmonies, incompat, revisions)
        evaluate(f"random_{job_id}_{npc['npc_id']}", npc["parts"], "deterministic_random_npc")

    # タグ上の帽子適合髪と長髪・背中装備の代表的な組み合わせを追加する。
    hairs = [item for item in m1_entries if item["slot"] == "hair"]
    hats = [item for item in m1_entries if item["slot"] == "headwear"]
    backs = [item for item in m1_entries if item["slot"] == "back"]
    hat_friendly = [item for item in hairs if "hat_friendly" in item.get("interference_tags", [])]
    long_hair = [item for item in hairs if any("long" in str(tag).lower() for tag in item.get("silhouette_tags", []) + item.get("style_tags", []))]
    for hat in hats[:4]:
        match = next((hair for hair in hat_friendly if hat["asset_id"] not in incompat.get(hair["asset_id"], set())), None)
        if match:
            evaluate(f"hat_{hat['asset_id']}_{match['asset_id']}", [hat["asset_id"], match["asset_id"]], "hat_hair_pair")
    for hair in long_hair[:4]:
        match = next((back for back in backs if back["asset_id"] not in incompat.get(hair["asset_id"], set())), None)
        if match:
            evaluate(f"longhair_{hair['asset_id']}_{match['asset_id']}", [hair["asset_id"], match["asset_id"]], "longhair_back_pair")

    totals = {"cases": len(results), "audited": sum(row["status"] == "audited" for row in results),
              "composition_rejected": sum(row["status"] == "composition_rejected" for row in results),
              "errors": sum(row.get("errors", 0) for row in results),
              "warnings": sum(row.get("warnings", 0) for row in results),
              "inherited_base_errors": sum(row.get("inherited_base_errors", 0) for row in results),
              "material_errors": sum(row.get("material_errors", 0) for row in results),
              "material_warnings": sum(row.get("material_warnings", 0) for row in results),
              "not_audited_asset_ids": [row["case_id"] for row in results if row["status"] != "audited"]}
    report = {"schema": "pixel-to-voxel-pipeline/m1-motion-audit-v1", "created_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "catalog_revision": catalog["catalog_revision"], "reference": "voxel_base3h_ref / 16-bone skeleton / Idle, Walk, Dash, Jump",
              "method": "scripts/audit_animation.py; 70 vox/m; Jump marked as one-shot airborne; all other clips use authored loop metadata",
              "baseline": {"case_id": "formal_base_no_parts", "glb": str(base_glb.relative_to(REPO_ROOT)),
                           "audit": str(base_audit_path.relative_to(REPO_ROOT)), "summary": base_audit["summary"],
                           "findings": base_audit["findings"], "unverified": base_audit["unverified"]},
              "totals": totals, "cases": results,
              "coverage_note": "Single-asset tests and selected job/random/targeted pairs only; unenumerated pairwise combinations remain unverified."}
    _write(work / "motion_audit_summary.json", report)
    _write(REPO_ROOT / "outputs" / "character_creator" / "motion_audit_summary.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=REPO_ROOT / "research" / "masspack_m1" / "reports" / "m1_1_motion_audit")
    parser.add_argument("--skip-single-assets", action="store_true")
    parser.add_argument("--reuse-existing-glb", action="store_true")
    args = parser.parse_args()
    report = run(args.output_dir, include_single_assets=not args.skip_single_assets, reuse_existing_glb=args.reuse_existing_glb)
    print(json.dumps({"output_dir": str(args.output_dir), "totals": report["totals"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
