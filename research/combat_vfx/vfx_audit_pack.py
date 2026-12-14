"""VFX 版 3 層ブラインド監査パック生成（blind / evidence / private 厳密分離）。"""
from __future__ import annotations

import copy
import json
import random
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .spec import load_vfx_spec
from .vfx_gate import evaluate_vfx_gate

_ABS_PATH_RE = re.compile(r"(?:[A-Za-z]:[/\\]|/Users/|/home/|\\\\[A-Za-z0-9_.-]+)")

# blind/ 配下で一切禁止するリーク語彙（合否・ゲート記号・数値指標・元職種名・パラメータ名・代表ラベル）
FORBIDDEN_BLIND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("abs_path", _ABS_PATH_RE),
    ("gate_stage", re.compile(r"\bV[0135]\b")),
    ("pass_fail_token", re.compile(r"\b(?:passed|failed|budget_ok|overall_pass|valid_rate)\b", re.IGNORECASE)),
    ("metric_key", re.compile(
        r"\b(?:char_occlusion_ratio|vfx_cube_count|vfx_draw_calls|spurious_vfx_ink_px|"
        r"vfx_screen_coverage|vfx_visible_px|peak_cubes|peak_draw_calls|all_frames_pass_v5)\b"
    )),
    ("param_key", re.compile(
        r"\b(?:thickness_vox|trail_window_s|tail_lod_step_vox|spark_scale_vox|ring_radius_vox|quantize_step_vox)\b"
    )),
    ("rep_label", re.compile(r"\b(?:cleanest|balanced|dynamic)\b", re.IGNORECASE)),
    ("class_or_file", re.compile(
        r"(?:swordsman|spearman|axe_1h|martial_artist|archer|mage_v2|\.vfx\.json|\.sweep\.json|\.glb)",
        re.IGNORECASE,
    )),
)


def verify_blind_isolation(blind_dir: str | Path) -> dict[str, Any]:
    """`blind/` 配下の全ファイル名およびテキスト内容を走査し、情報漏洩件数を検証する。"""
    bdir = Path(blind_dir)
    if not bdir.exists():
        return {"clean": False, "leak_count": 1, "leaks": ["blind_dir_missing"]}

    leaks: list[dict[str, str]] = []
    for p in sorted(bdir.rglob("*")):
        rel = str(p.relative_to(bdir)).replace("\\", "/")
        for pat_name, rx in FORBIDDEN_BLIND_PATTERNS:
            if rx.search(rel):
                leaks.append({"file": rel, "kind": f"filename:{pat_name}", "match": rel})
        if p.is_file() and p.suffix.lower() in (".md", ".json", ".txt", ".jsonl", ".html", ".csv"):
            txt = p.read_text(encoding="utf-8", errors="replace")
            for pat_name, rx in FORBIDDEN_BLIND_PATTERNS:
                m = rx.search(txt)
                if m:
                    leaks.append({"file": rel, "kind": pat_name, "match": m.group(0)})

    return {
        "clean": len(leaks) == 0,
        "leak_count": len(leaks),
        "leaks": leaks,
    }


def _make_side_by_side_pair(
    left_png: Path,
    right_png: Path,
    out_full: Path,
    out_64px: Path,
) -> None:
    """左右 2 枚のレンダリング PNG を匿名比較画像（原寸版 + 64px 縮小版）として合成する。"""
    im_l = Image.open(left_png).convert("RGBA")
    im_r = Image.open(right_png).convert("RGBA")

    # キャラ周辺の視認性を高めるため中央領域をクロップせず全体比率を保った横並び＋セパレータ
    w = max(im_l.width, im_r.width)
    h = max(im_l.height, im_r.height)
    gap = 12
    canvas = Image.new("RGBA", (w * 2 + gap, h), (22, 26, 36, 255))
    canvas.paste(im_l, (0, 0))
    canvas.paste(im_r, (w + gap, 0))

    draw = ImageDraw.Draw(canvas)
    draw.rectangle([w, 0, w + gap - 1, h - 1], fill=(70, 82, 104, 255))
    draw.text((16, 12), "LEFT", fill=(235, 242, 255, 255))
    draw.text((w + gap + 16, 12), "RIGHT", fill=(235, 242, 255, 255))

    out_full.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_full)

    # 64px 高のピクセルアート相当縮小版（各側を 114x64 近傍へ最近傍縮小して横並び）
    sub_h = 64
    sub_w = max(64, int(round(w * (sub_h / float(h)))))
    s_l = im_l.resize((sub_w, sub_h), Image.Resampling.NEAREST)
    s_r = im_r.resize((sub_w, sub_h), Image.Resampling.NEAREST)
    c64 = Image.new("RGBA", (sub_w * 2 + 4, sub_h), (22, 26, 36, 255))
    c64.paste(s_l, (0, 0))
    c64.paste(s_r, (sub_w + 4, 0))
    c64.save(out_64px)


def _anonymize_obj(obj: Any, alias_map: dict[str, str]) -> Any:
    if isinstance(obj, str):
        out = obj
        for orig, alias in alias_map.items():
            if orig:
                out = out.replace(orig, alias)
        if _ABS_PATH_RE.search(out):
            out = Path(out).name
        return out
    if isinstance(obj, list):
        return [_anonymize_obj(x, alias_map) for x in obj]
    if isinstance(obj, dict):
        return {k: _anonymize_obj(v, alias_map) for k, v in obj.items()}
    return copy.deepcopy(obj)


def build_vfx_audit_pack(
    pairs: list[dict[str, Any]],
    out_dir: str | Path,
    *,
    seed: int = 42,
    budget_scan_summary: dict[str, Any] | None = None,
    priors_doc: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """VFX 比較ペアから `blind/ evidence/ private/` の 3 層監査パックを生成する。

    `pairs` の各要素は以下を受け取る:
      - `candidate_a`: `{"label": str, "png": Path|str, "spec": Path|str (任意), "metrics": dict (任意)}`
      - `candidate_b`: `{"label": str, "png": Path|str, "spec": Path|str (任意), "metrics": dict (任意)}`
      - `sweep`: `Path|str` (任意: V1/V3 ゲート用)
      - `note`: str (private 用メモ、任意)
    """
    if not pairs:
        raise ValueError("pairs must contain at least 1 A/B pair")

    odir = Path(out_dir)
    blind_dir = odir / "blind"
    ev_dir = odir / "evidence"
    priv_dir = odir / "private"
    for d in (blind_dir, ev_dir, priv_dir):
        d.mkdir(parents=True, exist_ok=True)

    rng = random.Random(seed)
    pair_mapping: dict[str, Any] = {}
    blind_files: list[dict[str, Any]] = []
    gate_cases: list[dict[str, Any]] = []
    alias_map: dict[str, str] = {}

    for idx, pair in enumerate(pairs, start=1):
        slot_id = f"pair_{idx:02d}"
        ca = pair["candidate_a"]
        cb = pair["candidate_b"]
        swap = rng.choice([False, True])
        left_c, right_c = (cb, ca) if swap else (ca, cb)

        alias_left = f"{slot_id}_left"
        alias_right = f"{slot_id}_right"
        alias_map[str(left_c.get("label", ""))] = alias_left
        alias_map[str(right_c.get("label", ""))] = alias_right

        left_png = Path(left_c["png"])
        right_png = Path(right_c["png"])
        full_name = f"{slot_id}_full.png"
        px64_name = f"{slot_id}_64px.png"
        _make_side_by_side_pair(left_png, right_png, blind_dir / full_name, blind_dir / px64_name)

        blind_files.append({
            "slot": slot_id,
            "full_png": full_name,
            "px64_png": px64_name,
        })

        pair_mapping[slot_id] = {
            "left": {
                "label": str(left_c.get("label", "candidate_a")),
                "png_name": left_png.name,
                "spec_name": Path(left_c["spec"]).name if left_c.get("spec") else None,
            },
            "right": {
                "label": str(right_c.get("label", "candidate_b")),
                "png_name": right_png.name,
                "spec_name": Path(right_c["spec"]).name if right_c.get("spec") else None,
            },
            "swapped": swap,
            "note": str(pair.get("note", "")),
        }

        # Evidence: evaluate V0-V5 anonymously if spec/metrics provided
        sw_obj = None
        if pair.get("sweep") and Path(pair["sweep"]).exists():
            sw_obj = json.loads(Path(pair["sweep"]).read_text(encoding="utf-8"))
        for side_name, cand in (("left", left_c), ("right", right_c)):
            sp_obj = load_vfx_spec(cand["spec"]) if cand.get("spec") else None
            m_obj = cand.get("metrics")
            if sp_obj is not None or m_obj is not None:
                sw_map = {sw_obj["clip"]: sw_obj} if (sw_obj is not None and sp_obj is not None) else None
                m_list = [m_obj] if m_obj is not None else None
                rep = evaluate_vfx_gate(spec=sp_obj, sweeps_by_clip=sw_map, metrics_list=m_list)
                gate_cases.append({
                    "slot": slot_id,
                    "side": side_name,
                    "candidate_alias": f"{slot_id}_{side_name}",
                    "passed": rep["passed"],
                    "failures": _anonymize_obj(rep["failures"], alias_map),
                    "metrics": _anonymize_obj(m_obj, alias_map) if m_obj else None,
                })

    # 1) blind/ — strictly clean instructions + 4-question observation template
    shot_lines = "\n".join(
        f"- `{bf['slot']}`: 原寸 `{bf['full_png']}` / 64px縮小 `{bf['px64_png']}`"
        for bf in blind_files
    )
    instructions = "\n".join([
        "# 一次視覚観察指示（ブラインド）",
        "",
        "このフォルダには機械評価・数値指標・生成条件を意図的に含めていません。",
        "必ず `evidence/` を開く前に、各ペアの原寸画像と 64px 縮小画像を見比べて `observation_template.json` を記入してください。",
        "",
        "## 対象比較画像",
        shot_lines,
        "",
        "## 確認する 4 項目",
        "1. 動作判別 (`motion_readability`): キャラの攻撃方向・姿勢・打点が瞬時に読み取れるか。",
        "2. ボクセル粒度調和 (`voxel_granularity_harmony`): 素体の 1/70m 粒度とエフェクトの塊感・階調が馴染んでいるか。",
        "3. アウトライン清浄度 (`outline_cleanliness`): キャラの 2px 外周線や輪郭に黒飛び・汚れ・過度な遮蔽がないか。",
        "4. A/B 選好 (`preference`): `left` / `right` / `tie` / `undecidable` とその視覚的根拠。",
        "",
        "※ 採否の最終決定は人間レビューで行い、ここでは観察事実のみを記録してください。",
    ]) + "\n"
    (blind_dir / "instructions.md").write_text(instructions, encoding="utf-8")

    template = {
        "blind_only_confirmed": False,
        "pairs": {
            bf["slot"]: {
                "motion_readability": "clear_left | clear_right | both_clear | unclear",
                "voxel_granularity_harmony": "left_better | right_better | equal | poor",
                "outline_cleanliness": "clean_both | left_cleaner | right_cleaner | dirty",
                "preference": "left | right | tie | undecidable",
                "observed_facts": [],
            }
            for bf in blind_files
        },
    }
    (blind_dir / "observation_template.json").write_text(
        json.dumps(template, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # 2) evidence/ — anonymized mechanical audit results
    (ev_dir / "v0_v5_gate_summary.json").write_text(
        json.dumps({"cases": gate_cases}, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if budget_scan_summary is not None:
        anon_budget = _anonymize_obj(budget_scan_summary, alias_map)
        (ev_dir / "budget_scan_summary.json").write_text(
            json.dumps(anon_budget, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    if priors_doc is not None:
        anon_priors = _anonymize_obj(priors_doc, alias_map)
        (ev_dir / "vfx_priors_summary.json").write_text(
            json.dumps(anon_priors, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    brief_lines = [
        "# VFX 数値照合ブリーフ（一次観察の確定後に開封）",
        "",
        f"- 比較ペア数: {len(pairs)}",
        f"- V0〜V5 ゲート検証ケース数: {len(gate_cases)}",
        "",
        "| Alias | Passed | Draw Calls | Cubes | Occ Ratio | Screen Cov | Spurious Ink |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for gc in gate_cases:
        m = gc.get("metrics") or {}
        brief_lines.append(
            f"| `{gc['candidate_alias']}` | `{gc['passed']}` | {m.get('vfx_draw_calls', '-')} | "
            f"{m.get('vfx_cube_count', '-')} | {m.get('char_occlusion_ratio', '-')} | "
            f"{m.get('vfx_screen_coverage', '-')} | {m.get('spurious_vfx_ink_px', '-')} |"
        )
    (ev_dir / "reviewer_brief.md").write_text("\n".join(brief_lines) + "\n", encoding="utf-8")

    # 3) private/ — mapping & generation manifest (never exposed to blind reviewer)
    (priv_dir / "pair_mapping.json").write_text(
        json.dumps(pair_mapping, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    manifest = {
        "schema_version": "vfx-audit-pack-v1",
        "seed": seed,
        "pair_count": len(pairs),
        "pairs": [
            {
                "slot": f"pair_{i:02d}",
                "candidate_a_label": str(p["candidate_a"].get("label", "")),
                "candidate_b_label": str(p["candidate_b"].get("label", "")),
                "note": str(p.get("note", "")),
            }
            for i, p in enumerate(pairs, start=1)
        ],
    }
    (priv_dir / "generation_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    isolation = verify_blind_isolation(blind_dir)
    return {
        "out_dir": str(odir),
        "blind_dir": str(blind_dir),
        "evidence_dir": str(ev_dir),
        "private_dir": str(priv_dir),
        "pair_count": len(pairs),
        "blind_files": blind_files,
        "blind_isolation": isolation,
    }
