"""異種モデル 2 段パイプライン用：厳密分離型ブラインド監査パッケージ生成。

ディレクトリ構成:
- blind/    : 一次視覚観察専用（数値・合否・元パス・モデル名・修正意図を一切含めない）
- evidence/ : 一次観察確定後に開く機械監査資料（R06 + 真のキー間検証 + コード連動 Reflexion + 要約ブリーフ）
- private/  : ローカル管理用の対応表（匿名候補 ID <-> 元ファイルパス・A/B 左右マッピング）
"""
from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path
from typing import Any, Sequence

from research.r06_qa import reflexion as rf
from research.r06_qa.gate import evaluate_asset

from .glb_rig import RigGLB
from .verify import compare_models, verify_model

ROOT = Path(__file__).resolve().parents[2]
GOTCHAS_JSONL = ROOT / "research" / "r06_qa" / "reflexion_memory" / "gotchas.jsonl"
VIEWER_EXE = ROOT / "viewer" / "build" / "quarter_viewer.exe"

# 所見コード -> 優先 Reflexion レコード ID の直接対応
_CODE_TO_GOTCHA: dict[str, list[str]] = {
    "L3_ARM_TORSO_PENETRATION": ["FAIL-ANIM-022"],
    "L3_WEAPON_TORSO_PENETRATION": ["FAIL-ANIM-022"],
    "L3_ARM_HEAD_PENETRATION": ["FAIL-ANIM-014", "FAIL-ANIM-022"],
    "L3_WEAPON_HEAD_PENETRATION": ["FAIL-ANIM-014", "FAIL-ANIM-022"],
    "L3_SHALLOW_SWING_ARC": ["FAIL-ANIM-023"],
    "L3_AUDIT_SELF_COLLISION": ["FAIL-ANIM-022"],
    "L3_AUDIT_GROUND_PENETRATION": ["FAIL-ANIM-024"],
    "L3_AUDIT_BOTH_FEET_AIRBORNE": ["FAIL-ANIM-015"],
}


def _query_reflexion_for_evidence(
    r06_report: dict[str, Any],
    v96_report: dict[str, Any],
    *,
    asset_type: str = "character_combat",
    top_k: int = 4,
) -> tuple[list[dict[str, Any]], str]:
    """所見コードの直接マッピング＋BM25 検索で該当する過去失敗知識だけを抽出する（所見ゼロ時は空）。"""
    if not GOTCHAS_JSONL.exists():
        return [], ""
    records = rf.load_records(GOTCHAS_JSONL)
    store = rf.MemoryStore(records)
    eligible = {r["failure_id"]: r for r in store.eligible({"asset_type": asset_type, "context_flags": []})}

    all_findings = (
        r06_report.get("hard_failures", [])
        + r06_report.get("warnings", [])
        + r06_report.get("shadow_findings", [])
    )
    direct_ids: list[str] = []
    for f in all_findings:
        for gid in _CODE_TO_GOTCHA.get(f["code"], []):
            if gid in eligible and gid not in direct_ids:
                direct_ids.append(gid)

    # verify_subframes 側の把持差分・床クリアランス退行も直接マッピング
    for cstats in v96_report.get("clips", {}).values():
        gd = cstats.get("grip_delta_vox")
        if gd is not None and gd > 0.05 and "FAIL-ANIM-024" in eligible and "FAIL-ANIM-024" not in direct_ids:
            direct_ids.append("FAIL-ANIM-024")
        y0, y1 = cstats.get("weapon_min_y_orig"), cstats.get("weapon_min_y_new")
        if y0 is not None and y1 is not None and y1 < y0 - 0.5 and "FAIL-ANIM-024" in eligible and "FAIL-ANIM-024" not in direct_ids:
            direct_ids.append("FAIL-ANIM-024")

    if not all_findings and not direct_ids:
        return [], ""

    selected: list[dict[str, Any]] = [eligible[gid] for gid in direct_ids[:top_k]]
    if len(selected) < top_k:
        query_parts = list(dict.fromkeys(f["code"] for f in all_findings)) + [f["message"] for f in all_findings[:12]]
        bm25_hits = store.retrieve(" ".join(query_parts), {"asset_type": asset_type, "context_flags": []}, top_k=top_k)
        seen = {r["failure_id"] for r in selected}
        for r in bm25_hits:
            if r["failure_id"] not in seen:
                selected.append(r)
                seen.add(r["failure_id"])
            if len(selected) >= top_k:
                break

    text, _ = store.format_injection(selected)
    return selected, text


def _pick_combat_capture_targets(
    rig: RigGLB,
    r06_report: dict[str, Any],
    clips: Sequence[str] | None = None,
    max_clips: int = 3,
) -> list[tuple[int, str, int]]:
    """実戦闘クリップ（基本 4 動作以外を優先）の注目フレーム（イベント打点 or 貫通最悪 or 中間フレーム）を選ぶ。"""
    base = {"Idle", "Walk", "Dash", "Jump"}
    anim_names = [a["name"] for a in rig.gltf.get("animations", [])]
    name_to_idx = {nm: i for i, nm in enumerate(anim_names)}
    l3_clips = r06_report.get("layers", {}).get("L3", {}).get("metrics", {}).get("clips", {})

    if clips:
        chosen = [c for c in clips if c in name_to_idx]
    else:
        combat = [nm for nm in anim_names if nm not in base]
        # 重度貫通・大振り・Heavy を優先して上位 max_clips 件を選定
        def _priority(nm: str) -> tuple[int, float]:
            cm = l3_clips.get(nm, {})
            is_heavy = 1 if "heavy" in nm.lower() else 0
            pen = int(cm.get("arm_spine_max_vox", 0)) + int(cm.get("wpn_spine_max_vox", 0))
            arc = float(cm.get("swing_arc_span_deg", 0.0))
            return (is_heavy, pen + arc)

        chosen = sorted(combat, key=_priority, reverse=True)[:max_clips] if combat else anim_names[:1]

    targets: list[tuple[int, str, int]] = []
    for nm in chosen:
        idx = name_to_idx[nm]
        dur = rig.clips[nm][0]
        cm = l3_clips.get(nm, {})
        # 貫通最悪フレーム、またはイベント時刻、またはクリップ中盤（45%）を選択
        ev = rig.clip_events.get(nm, [])
        if int(cm.get("arm_spine_max_vox", 0)) > 0:
            frame = int(cm.get("arm_spine_worst_frame", 0))
        elif ev and isinstance(ev[0], dict) and ("frame" in ev[0] or "time_s" in ev[0]):
            frame = int(round(ev[0]["frame"])) if "frame" in ev[0] else int(round(float(ev[0]["time_s"]) * 24.0))
        else:
            frame = max(1, int(round(dur * 24.0 * 0.45)))
        targets.append((idx, nm, frame))
    return targets


def _capture_blind_combat_shots(
    cand_glb: Path,
    blind_dir: Path,
    targets: list[tuple[int, str, int]],
    orig_glb: Path | None = None,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """匿名ブラインド一次観察用の実戦闘クリップ画像を撮影する（左右をランダム化・対照は private へ分離）。"""
    if not VIEWER_EXE.exists() or not targets:
        return [], {}
    rng = random.Random(seed)
    shots: list[dict[str, Any]] = []
    mapping: dict[str, Any] = {}

    for slot_i, (clip_idx, clip_name, frame_24) in enumerate(targets, start=1):
        slot_id = f"clip_{slot_i:02d}"
        if orig_glb is not None and orig_glb.exists():
            swap = rng.choice([False, True])
            left_path, right_path = (cand_glb, orig_glb) if swap else (orig_glb, cand_glb)
            lineup_arg = f"{left_path.resolve()},{right_path.resolve()}"
            mapping[slot_id] = {
                "clip_name": clip_name,
                "clip_index": clip_idx,
                "frame_24fps": frame_24,
                "left": "candidate" if swap else "baseline",
                "right": "baseline" if swap else "candidate",
            }
        else:
            lineup_arg = str(cand_glb.resolve())
            mapping[slot_id] = {
                "clip_name": clip_name,
                "clip_index": clip_idx,
                "frame_24fps": frame_24,
                "single": "candidate",
            }

        for view_tag, yaw, pitch in (("main", "-45", "20"), ("reverse", "135", "20")):
            fname = f"{slot_id}_{view_tag}.png"
            out_png = blind_dir / fname
            cmd = [
                str(VIEWER_EXE),
                "--lineup", lineup_arg,
                "--clip", str(clip_idx),
                "--anim-frame", str(frame_24),
                "--anim-fps", "24",
                "--cam-yaw", yaw,
                "--cam-pitch", pitch,
                "--preserve-scale",
                "--out", str(out_png.resolve()),
            ]
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30)
            if p.returncode == 0 and out_png.exists():
                shots.append({"slot": slot_id, "view": view_tag, "file": fname, "frame_24fps": frame_24})
    return shots, mapping


def build_audit_pack(
    candidate_glb: str | Path,
    out_dir: str | Path,
    *,
    profile: str = "humanoid_combat_2h",
    orig_glb: str | Path | None = None,
    clips: Sequence[str] | None = None,
    run_khronos: bool = True,
    capture_viewer: bool = False,
    task_label: str = "匿名戦闘演技候補",
    two_hand: bool | None = None,
) -> dict[str, Any]:
    """blind/・evidence/・private/ の 3 層へ厳密分離した監査パッケージ一式を生成する。"""
    cand = Path(candidate_glb)
    odir = Path(out_dir)
    blind_dir = odir / "blind"
    ev_dir = odir / "evidence"
    priv_dir = odir / "private"
    for d in (blind_dir, ev_dir, priv_dir):
        d.mkdir(parents=True, exist_ok=True)

    r06 = evaluate_asset(cand, profile, run_khronos=run_khronos)
    # 匿名化: asset 名・パスに制作元情報が出ないよう候補 ID に置換したコピーを evidence へ保存
    r06_anon = json.loads(json.dumps(r06))
    r06_anon["asset_id"] = "candidate_01"
    (ev_dir / "r06_report.json").write_text(json.dumps(r06_anon, indent=2, ensure_ascii=False), encoding="utf-8")

    check_2h = (profile == "humanoid_combat_2h") if two_hand is None else bool(two_hand)
    if orig_glb:
        v96 = compare_models(orig_glb, cand, clips=clips, subframe_hz=96.0, check_two_hand=check_2h, anonymize_paths=True)
    else:
        v96 = verify_model(cand, clips=clips, subframe_hz=96.0)
        v96["glb"] = "candidate_01"
    (ev_dir / "verify_subframes.json").write_text(json.dumps(v96, indent=2, ensure_ascii=False), encoding="utf-8")

    recs, reflexion_md = _query_reflexion_for_evidence(r06, v96)
    (ev_dir / "reflexion_hints.md").write_text(reflexion_md or "（該当する過去失敗知識なし）\n", encoding="utf-8")

    rig = RigGLB(cand)
    capture_targets = _pick_combat_capture_targets(rig, r06, clips=clips)
    shots, pair_mapping = _capture_blind_combat_shots(
        cand, blind_dir, capture_targets, Path(orig_glb) if orig_glb else None
    ) if capture_viewer else ([], {})

    # 1) blind/ — 数値・合否・元パス・変更意図を一切入れない一次視覚観察用
    shot_list = "\n".join(f"- `{s['file']}`（{s['slot']} / {s['view']} 視点）" for s in shots) or "- （別途 64px 比較ストリップ／動画をここへ配置）"
    blind_instructions = "\n".join([
        "# 一次視覚観察指示（ブラインド）",
        "",
        "このディレクトリには数値監査・合否・制作意図を意図的に含めていません。",
        "必ず `evidence/` を開く前に、以下を `observation_template.json` へ記録してください。",
        "",
        "## 対象画像・動画",
        shot_list,
        "",
        "## 記録項目",
        "1. 左右（または単体）の第一印象：動作の方向、打点の読み取りやすさ、腕・武器と胴体/頭部の重なり。",
        "2. 反対視点（`reverse`）での逆転・関節分離・浮きの有無。",
        "3. 左右比較がある場合：どちらが優れているか／同等か／判定不能か（根拠となる部位・フレームを事実ベースで記載）。",
        "4. 人間による採否判断の代行は書かないこと。",
    ])
    (blind_dir / "instructions.md").write_text(blind_instructions, encoding="utf-8")
    (blind_dir / "observation_template.json").write_text(json.dumps({
        "blind_only_confirmed": False,
        "slots": {
            f"clip_{i:02d}": {
                "preference": "left | right | tie | undecidable",
                "observed_facts": [],
                "reverse_view_issues": [],
                "suspected_causes": [],
            }
            for i in range(1, max(2, len(capture_targets) + 1))
        },
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    # 2) evidence/ — 一次観察確定後に開く数値照合ブリーフ
    l3_metrics = r06.get("layers", {}).get("L3", {}).get("metrics", {})
    l3_clips = l3_metrics.get("clips", {})
    rows = []
    for cname, cm in l3_clips.items():
        if clips and cname not in clips:
            continue
        rows.append(
            f"| `{cname}` | {cm.get('arm_spine_max_vox', '-')} | {cm.get('arm_head_max_vox', '-')} | "
            f"{cm.get('wpn_spine_max_vox', '-')} | {cm.get('wpn_head_max_vox', '-')} | "
            f"{cm.get('swing_arc_span_deg', '-')}° | {cm.get('swing_peak_deg_s', '-')}°/s |"
        )
    clip_table = "\n".join(rows) if rows else "| （対象クリップなし） | - | - | - | - | - | - |"

    hard_lines = [f"- `{f['code']}`: {f['message']}" for f in r06.get("hard_failures", [])]
    shadow_lines = [f"- `{f['code']}`: {f['message']}" for f in r06.get("shadow_findings", [])]

    brief = "\n".join([
        "# 数値照合ブリーフ（一次観察の確定後に開封）",
        "",
        f"- **課題ラベル**: {task_label}",
        f"- **評価プロファイル**: `{profile}`",
        f"- **overall_pass**: `{r06.get('overall_pass')}` / `hard_failures`: {len(hard_lines)}（基本4動作由来: {l3_metrics.get('audit_base_clip_errors', 0)}、戦闘クリップ由来: {l3_metrics.get('audit_combat_clip_errors', 0)}） / `warnings`: {len(r06.get('warnings', []))} / `shadow_findings`: {len(shadow_lines)}",
        "",
        "## Hard Failures",
        *(hard_lines or ["- なし"]),
        "",
        "## Shadow Findings（貫通・スイング弧・静止バイアス等）",
        *(shadow_lines or ["- なし"]),
        "",
        "## クリップ別 L3 実測値（depth >= 2）",
        "| Clip | `arm>Spine` (vox) | `arm>Head` | `wpn>Spine` | `wpn>Head` | `swing_arc` | `peak_ω` |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
        clip_table,
        "",
        reflexion_md or "",
    ])
    (ev_dir / "reviewer_brief.md").write_text(brief, encoding="utf-8")

    # 3) private/ — ローカル管理用の対応表（監査者へは渡さない）
    (priv_dir / "pair_mapping.json").write_text(json.dumps(pair_mapping, indent=2, ensure_ascii=False), encoding="utf-8")
    (priv_dir / "generation_manifest.json").write_text(json.dumps({
        "candidate_glb": str(cand),
        "baseline_glb": str(orig_glb) if orig_glb else None,
        "profile": profile,
        "two_hand_checked": check_2h,
        "capture_targets": [{"clip_index": i, "clip_name": n, "frame_24fps": f} for i, n, f in capture_targets],
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "out_dir": str(odir),
        "blind_dir": str(blind_dir),
        "evidence_dir": str(ev_dir),
        "private_dir": str(priv_dir),
        "overall_pass": r06.get("overall_pass"),
        "hard_failures": len(hard_lines),
        "audit_base_clip_errors": l3_metrics.get("audit_base_clip_errors", 0),
        "audit_combat_clip_errors": l3_metrics.get("audit_combat_clip_errors", 0),
        "warnings": len(r06.get("warnings", [])),
        "shadow_findings": len(shadow_lines),
        "reflexion_hits": [r["failure_id"] for r in recs],
        "blind_shots": [s["file"] for s in shots],
    }
