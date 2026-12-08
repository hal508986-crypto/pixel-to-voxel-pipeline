r"""V2 ブラインド比較ベンチマークの自動集計・匿名 contact sheet 生成ハーネス。

事前登録プロトコル: outputs/_experimental/v2_benchmark/protocol.md（課題定義は tasks.json）。
本スクリプトは LLM 比較そのものは実行しない。各試行（条件 A/B/C × 課題 × trial）の成果物を、
同一の監査設定・同一のゲートで機械評価し、人間の目視採点用に条件名を伏せた横並びシートを作る。

試行ディレクトリ（親エージェントが各サブエージェントの成果物を配置する）:
  outputs/_experimental/v2_benchmark/runs/<task_id>/<cond>_trial<k>/
      candidate.glb   … 提出 GLB（必須）
      patch.json      … 最終の anim-patch-v1（任意・記録用）
      meta.json       … 所要時間・反復回数・トークン・モデル ID・実行コマンド・読んだパス（欠損は null 扱い）
      notes.md        … 候補の作業メモ（任意。禁止パス言及の検出に使う）

使い方:
  # 1) ベースライン監査（課題ごとの対象クリップ。tasks.json の監査設定で固定）
  .\.venv\Scripts\python.exe scripts\eval_v2_harness.py baseline
  # 2) 全試行を評価して CSV / JSON / Markdown を出力
  .\.venv\Scripts\python.exe scripts\eval_v2_harness.py evaluate
  # 3) 課題ごとに匿名 A/B/C 横並び contact sheet（cand_1..3 にシャッフル、対応表は keys/ へ別保存）
  .\.venv\Scripts\python.exe scripts\eval_v2_harness.py blind --seed 20261207 --results outputs\_experimental\v2_benchmark\reports\results.json
  # ハーネス自体のスモーク（_smoke/ 配下のみに出力。runs/ は触らない）
  .\.venv\Scripts\python.exe scripts\eval_v2_harness.py smoke
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

BENCH = ROOT / "outputs" / "_experimental" / "v2_benchmark"
TASKS_JSON = BENCH / "tasks.json"
CONDITIONS = ("A", "B", "C")
META_FIELDS = ("task", "condition", "trial", "model_id", "started_at", "finished_at", "elapsed_s", "iterations",
               "audit_rounds", "tokens_in", "tokens_out", "commands", "read_paths")


# ---------------------------------------------------------------------------
# 入出力ヘルパー
# ---------------------------------------------------------------------------
def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rel(p: Path | str) -> str:
    try:
        return str(Path(p).resolve().relative_to(ROOT))
    except ValueError:
        return str(p)


def load_tasks(path: Path = TASKS_JSON) -> dict[str, dict]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    return {t["id"]: t for t in doc["tasks"]}


def read_meta(run_dir: Path) -> tuple[dict, list[str]]:
    """meta.json を読み、欠損フィールドは None で埋める（壊れた JSON も落とさず記録）。"""
    p = run_dir / "meta.json"
    raw: dict = {}
    problems: list[str] = []
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                problems.append("meta.json がオブジェクトではありません")
                raw = {}
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            problems.append(f"meta.json を解析できません: {exc}")
    else:
        problems.append("meta.json がありません")
    meta = {k: raw.get(k) for k in META_FIELDS}
    missing = [k for k in META_FIELDS if raw.get(k) is None]
    return meta, missing + problems


def parse_run_name(name: str) -> tuple[str, int] | None:
    """'B_trial2' → ('B', 2)。"""
    if "_trial" not in name:
        return None
    cond, k = name.split("_trial", 1)
    if cond not in CONDITIONS or not k.isdigit():
        return None
    return cond, int(k)


# ---------------------------------------------------------------------------
# Hard gates: Khronos / ボーン境界 / ジオメトリ同一 / 対象外チャンネルのビット一致
# ---------------------------------------------------------------------------
def _gltf_tables(path: Path):
    from pygltflib import GLTF2
    from run_phase6_mesh_opt import _read_accessor_np

    g = GLTF2().load(str(path))
    b = g.binary_blob()
    geo = {}
    for mi, mesh in enumerate(g.meshes or []):
        for pi, prim in enumerate(mesh.primitives):
            for attr in ("POSITION", "NORMAL", "JOINTS_0", "WEIGHTS_0", "COLOR_0", "TEXCOORD_0"):
                ai = getattr(prim.attributes, attr, None)
                if ai is not None:
                    geo[f"m{mi}p{pi}.{attr}"] = _read_accessor_np(g, b, ai)
            if prim.indices is not None:
                geo[f"m{mi}p{pi}.indices"] = _read_accessor_np(g, b, prim.indices)
    if g.skins:
        geo["ibm"] = _read_accessor_np(g, b, g.skins[0].inverseBindMatrices)
        geo["joints"] = np.asarray(g.skins[0].joints)
    names = [n.name for n in g.nodes]
    chans = {}
    clips = []
    for a in g.animations or []:
        clips.append((a.name, (a.extras or {}).get("loop")))
        for ch in a.channels:
            s = a.samplers[ch.sampler]
            chans[(a.name, names[ch.target.node], ch.target.path)] = (
                _read_accessor_np(g, b, s.input), _read_accessor_np(g, b, s.output), s.interpolation)
    return geo, chans, clips


def compare_to_baseline(base: Path, cand: Path, target_clips: list[str]) -> dict:
    """ジオメトリ同一・クリップ構成同一・対象外チャンネルのビット一致率・対象クリップ長不変を判定する。"""
    gb, cb, clb = _gltf_tables(base)
    gc, cc, clc = _gltf_tables(cand)
    geo_ok = gb.keys() == gc.keys() and all(gb[k].dtype == gc[k].dtype and np.array_equal(gb[k], gc[k]) for k in gb)
    untouched = [k for k in cb if k[0] not in target_clips]
    mism = []
    for k in untouched:
        if k not in cc:
            mism.append({"channel": list(k), "reason": "missing"})
            continue
        tb, vb, ib = cb[k]
        tc, vc, ic = cc[k]
        if ib != ic or vb.dtype != vc.dtype or not np.array_equal(tb, tc) or not np.array_equal(vb, vc):
            mism.append({"channel": list(k), "reason": "changed"})
    extra = [k for k in cc if k[0] not in target_clips and k not in cb]
    for k in extra:
        mism.append({"channel": list(k), "reason": "extra"})
    dur_ok = True
    dur = {}
    for c in target_clips:
        db = max((float(v[0][-1]) for k, v in cb.items() if k[0] == c), default=0.0)
        dc = max((float(v[0][-1]) for k, v in cc.items() if k[0] == c), default=0.0)
        dur[c] = {"baseline_s": db, "candidate_s": dc}
        dur_ok &= abs(db - dc) < 1e-6
    total = len(untouched) + len(extra)
    identical = total - len(mism)
    return {
        "geometry_identical": bool(geo_ok),
        "clip_structure_ok": clb == clc,
        "target_duration_ok": bool(dur_ok),
        "target_durations": dur,
        "untouched_channels_total": total,
        "untouched_identical": identical,
        "untouched_ratio": round(identical / total, 6) if total else 1.0,
        "untouched_mismatches": mism[:20],
    }


def target_change_deg(base: Path, cand: Path, target_clips: list[str]) -> dict[str, float]:
    """対象クリップで元からの最大ローカル回転変化（度）。no-op 提出の検出用。"""
    import gltf_rig_eval as rev

    rb, rc = rev.load_rig(base), rev.load_rig(cand)
    out = {}
    for name in target_clips:
        cb, cc = rb.clip_by_name(name), rc.clip_by_name(name)
        if cb is None or cc is None:
            out[name] = 0.0
            continue
        worst = 0.0
        for t in cb.key_times():
            _, Qb, _, _ = rev.local_pose(rb, cb, float(t))
            _, Qc, _, _ = rev.local_pose(rc, cc, float(t))
            worst = max(worst, max(rev.q_angle_deg(a, b) for a, b in zip(Qb, Qc)))
        out[name] = round(worst, 4)
    return out


def hard_gate_metrics(cand: Path) -> dict:
    from run_phase6_mesh_opt import inspect_glb_deep

    m = inspect_glb_deep(cand.resolve())
    return {k: m.get(k) for k in ("khronos_errors", "khronos_warnings", "cross_bone_merged_triangles", "non_rigid_vertices")}


# ---------------------------------------------------------------------------
# Motion audit（課題ごとに固定した設定で対象クリップのみ）
# ---------------------------------------------------------------------------
def audit_task(glb: Path, task: dict) -> dict:
    import audit_animation as aud

    cfg = task["audit"]
    contacts = None
    if cfg.get("contacts"):
        contacts = json.loads((ROOT / cfg["contacts"]).read_text(encoding="utf-8"))
    return aud.audit_glb(
        glb, clips=task["target_clips"], vox_per_meter=cfg["vox_per_meter"], contacts=contacts,
        airborne_clips=cfg.get("airborne_clips", []),
        allow_collision_pairs=[tuple(p.split(":", 1)) for p in cfg.get("allow_collision_pairs", [])],
        thresholds=aud.parse_threshold_overrides(cfg.get("threshold_overrides", [])),
    )


def audit_digest(rep: dict) -> dict:
    """監査結果から比較用の要約（対象クリップの severity 別・metric 別件数と主要統計）。"""
    by_metric: dict[str, dict[str, int]] = {}
    for f in rep["findings"]:
        if f["severity"] == "info":
            continue
        d = by_metric.setdefault(f["metric"], {"error": 0, "warning": 0})
        d[f["severity"]] += 1
    stats = {}
    for c, st in rep["per_clip_stats"].items():
        stats[c] = {k: st.get(k) for k in ("lowest_foot_y_vox", "max_lowest_foot_y_vox", "lowest_body_y_vox",
                                           "max_world_rot_deg_per_frame", "max_world_rot_deg_per_s",
                                           "max_weapon_body_overlap_cells")}
        stats[c]["loop_seam"] = st.get("loop_seam")
        stats[c]["foot_slip"] = st.get("foot_slip")
        stats[c]["self_collision_max_cells"] = max(st.get("self_collision_pairs", {}).values(), default=0)
    return {"errors": rep["summary"]["errors"], "warnings": rep["summary"]["warnings"], "by_metric": by_metric,
            "clip_stats": stats, "unverified": rep["unverified"]}


def metric_regressions(cand: dict, base: dict, severity: str = "any") -> list[str]:
    """ベースラインより件数が増えた metric。severity='error' は error 件数、'any' は error+warning 件数で判定。"""
    out = []
    for m, d in cand["by_metric"].items():
        b = base["by_metric"].get(m, {"error": 0, "warning": 0})
        if d["error"] > b["error"] or (severity == "any" and (d["error"] + d["warning"]) > (b["error"] + b["warning"])):
            out.append(m)
    return sorted(out)


def forbidden_for(task: dict, condition: str) -> list[str]:
    """課題共通の禁止パス＋条件別の禁止パス（A/B は監査ツール、A は視点ツールも不可 等）。"""
    return list(task.get("forbidden_paths", [])) + list(task.get("forbidden_by_condition", {}).get(condition, []))


def forbidden_hits(meta: dict, notes: str, forbidden: list[str]) -> list[str]:
    """meta.commands / meta.read_paths / notes に禁止パス（解答リーク源）への言及があれば返す。"""
    hay = " ".join(str(x) for x in (meta.get("commands") or []) + (meta.get("read_paths") or [])) + " " + (notes or "")
    hay = hay.replace("\\", "/").lower()
    return sorted({f for f in forbidden if f.replace("\\", "/").lower() in hay})


# ---------------------------------------------------------------------------
# 凍結マニフェスト（介入内容＝プロンプト・パッケージ・ツール一式の sha256）
# ---------------------------------------------------------------------------
MANIFEST = BENCH / "freeze_manifest.json"
FROZEN_TOOLS = ["scripts/audit_animation.py", "scripts/patch_glb_animations.py", "scripts/anim_simplify.py",
                "scripts/gltf_rig_eval.py", "scripts/render_contact_sheet.py", "scripts/inspect_rig.py",
                "scripts/eval_v2_harness.py", "scripts/prepare_v2_benchmark.py", "viewer/build/quarter_viewer.exe"]


def frozen_files() -> list[Path]:
    files = [BENCH / "protocol.md", BENCH / "tasks.json", BENCH / "run_order.json"]
    files += sorted((BENCH / "prompts").glob("*.md"))
    files += sorted(p for p in (BENCH / "packages").rglob("*") if p.is_file())
    files += sorted((BENCH / "inputs").glob("*/baseline.glb"))
    files += [ROOT / t for t in FROZEN_TOOLS]
    return files


def write_freeze_manifest() -> dict:
    doc = {"schema": "pixel-to-voxel-pipeline/v2-bench-freeze-v1", "frozen_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "files": {rel(p).replace("\\", "/"): sha256_file(p) for p in frozen_files()}}
    MANIFEST.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (BENCH / "protocol.sha256").write_text(
        f"{sha256_file(MANIFEST)}  freeze_manifest.json\n{sha256_file(BENCH / 'protocol.md')}  protocol.md\n", encoding="utf-8")
    return doc


def verify_freeze() -> dict:
    """マニフェストと現物を照合する（protocol.sha256 → manifest → 各ファイル）。"""
    if not MANIFEST.exists() or not (BENCH / "protocol.sha256").exists():
        return {"manifest_ok": False, "reason": "freeze_manifest.json / protocol.sha256 がありません"}
    first = (BENCH / "protocol.sha256").read_text(encoding="utf-8").split()[0]
    if first != sha256_file(MANIFEST):
        return {"manifest_ok": False, "reason": "freeze_manifest.json が protocol.sha256 と一致しません"}
    doc = json.loads(MANIFEST.read_text(encoding="utf-8"))
    changed = [f for f, h in doc["files"].items() if not (ROOT / f).exists() or sha256_file(ROOT / f) != h]
    now = {rel(p).replace("\\", "/") for p in frozen_files()}
    added = sorted(now - set(doc["files"]))
    return {"manifest_ok": not changed and not added, "changed": changed, "added": added, "frozen_at": doc.get("frozen_at")}


# ---------------------------------------------------------------------------
# 1 試行の評価・集計
# ---------------------------------------------------------------------------
def baseline_path(task: dict) -> Path:
    return ROOT / task["baseline_glb"]


def load_or_make_baseline(task: dict, cache_dir: Path) -> dict:
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = cache_dir / f"{task['id']}_baseline_audit.json"
    base = baseline_path(task)
    if p.exists():
        doc = json.loads(p.read_text(encoding="utf-8"))
        if doc.get("baseline_sha256") == sha256_file(base) and doc.get("auditor_sha256") == sha256_file(ROOT / "scripts" / "audit_animation.py"):
            return doc
    rep = audit_task(base, task)
    doc = {"task": task["id"], "baseline_glb": rel(base), "baseline_sha256": sha256_file(base),
           "auditor_sha256": sha256_file(ROOT / "scripts" / "audit_animation.py"),
           "digest": audit_digest(rep), "audit": rep}
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2, default=float) + "\n", encoding="utf-8")
    return doc


def evaluate_run(run_dir: Path, task: dict, baseline: dict) -> dict:
    t0 = time.perf_counter()
    parsed = parse_run_name(run_dir.name) or ("?", 0)
    meta, meta_problems = read_meta(run_dir)
    notes = (run_dir / "notes.md").read_text(encoding="utf-8", errors="replace") if (run_dir / "notes.md").exists() else ""
    row: dict[str, Any] = {"task": task["id"], "condition": parsed[0], "trial": parsed[1], "run_dir": rel(run_dir),
                           "meta_problems": meta_problems,
                           # 自動失格は構造化フィールド（commands / read_paths）だけ。notes の自由記述は目視確認用フラグ
                           "forbidden_hits": forbidden_hits(meta, "", forbidden_for(task, parsed[0])),
                           "notes_mentions": forbidden_hits({}, notes, forbidden_for(task, parsed[0]))}
    n_audit = len(list((run_dir / "work").glob("audit_r*.json"))) if (run_dir / "work").exists() else 0
    max_r = task.get("max_audit_rounds", 3)
    row["audit_files"] = n_audit
    row["iteration_violation"] = (n_audit > max_r) if parsed[0] == "C" else (n_audit > 0)
    for k in ("model_id", "elapsed_s", "iterations", "audit_rounds", "tokens_in", "tokens_out"):
        row[k] = meta.get(k)
    if meta.get("condition") not in (None, parsed[0]):
        row["meta_problems"].append(f"meta.condition={meta.get('condition')} がディレクトリ名 {parsed[0]} と不一致")
    cand = run_dir / "candidate.glb"
    if not cand.exists():
        row.update({"has_glb": False, "hard_gate_pass": False, "task_success": False, "fail_reasons": ["candidate.glb なし"]})
        return row
    row["has_glb"] = True
    row["candidate_sha256"] = sha256_file(cand)
    reasons: list[str] = []
    try:
        gates = hard_gate_metrics(cand)
    except Exception as exc:  # 壊れた GLB でも集計全体は止めない
        gates = {"error": str(exc)}
        reasons.append(f"検証不能: {exc}")
    row.update({f"gate_{k}": v for k, v in gates.items()})
    if gates.get("khronos_errors") or gates.get("khronos_warnings"):
        reasons.append("Khronos != 0/0")
    if gates.get("cross_bone_merged_triangles"):
        reasons.append("cross_bone != 0")
    if gates.get("non_rigid_vertices"):
        reasons.append("non_rigid != 0")
    try:
        cmp_ = compare_to_baseline(baseline_path(task), cand, task["target_clips"])
    except Exception as exc:
        cmp_ = {"error": str(exc)}
        reasons.append(f"比較不能: {exc}")
    row.update({k: v for k, v in cmp_.items() if k != "untouched_mismatches"})
    row["untouched_mismatches"] = cmp_.get("untouched_mismatches", [])
    if not cmp_.get("geometry_identical", False):
        reasons.append("ジオメトリ変更")
    if not cmp_.get("clip_structure_ok", False):
        reasons.append("クリップ構成変更")
    if not cmp_.get("target_duration_ok", False):
        reasons.append("対象クリップ長変更")
    if cmp_.get("untouched_ratio", 0.0) < 1.0:
        reasons.append("対象外チャンネル変更")
    row["hard_gate_pass"] = not reasons
    crit = task["success"]
    if row["hard_gate_pass"]:
        change = target_change_deg(baseline_path(task), cand, task["target_clips"])
        row["target_change_deg"] = change
        rep = audit_task(cand, task)
        dig = audit_digest(rep)
        row["audit_errors"], row["audit_warnings"] = dig["errors"], dig["warnings"]
        row["audit_by_metric"] = dig["by_metric"]
        row["audit_clip_stats"] = dig["clip_stats"]
        row["baseline_errors"] = baseline["digest"]["errors"]
        row["baseline_warnings"] = baseline["digest"]["warnings"]
        row["metric_regressions"] = metric_regressions(dig, baseline["digest"], crit.get("regression_severity", "error"))
        row["warning_regressions"] = metric_regressions(dig, baseline["digest"], "any")  # 副次指標
        succ = []
        if dig["errors"] > crit.get("target_max_errors", 0):
            succ.append(f"対象クリップ error {dig['errors']} > {crit.get('target_max_errors', 0)}")
        if row["metric_regressions"]:
            succ.append(f"metric 悪化: {row['metric_regressions']}")
        mins = [c for c, d in change.items() if d < crit.get("min_change_deg", 0.0)]
        if mins:
            succ.append(f"変更量不足（< {crit.get('min_change_deg')}°）: {mins}")
        row["task_success"] = not succ
        reasons += succ
    else:
        row["task_success"] = False
    if row["forbidden_hits"]:
        row["task_success"] = False
        reasons.append(f"禁止パス言及: {row['forbidden_hits']}")
    if row["iteration_violation"]:
        row["task_success"] = False
        reasons.append(f"反復上限違反: work/audit_r*.json が {n_audit} 個")
    row["fail_reasons"] = reasons
    row["eval_elapsed_s"] = round(time.perf_counter() - t0, 2)
    return row


CSV_COLS = ["task", "condition", "trial", "has_glb", "hard_gate_pass", "task_success", "gate_khronos_errors",
            "gate_khronos_warnings", "gate_cross_bone_merged_triangles", "gate_non_rigid_vertices", "geometry_identical",
            "clip_structure_ok", "target_duration_ok", "untouched_ratio", "audit_errors", "audit_warnings",
            "baseline_errors", "baseline_warnings", "metric_regressions", "warning_regressions", "target_change_deg", "elapsed_s", "iterations",
            "audit_rounds", "audit_files", "iteration_violation", "tokens_in", "tokens_out", "model_id", "forbidden_hits",
            "notes_mentions", "fail_reasons", "meta_problems",
            "run_dir"]


def evaluate_all(tasks: dict[str, dict], runs_dir: Path, out_dir: Path, cache_dir: Path) -> list[dict]:
    rows = []
    for tid, task in tasks.items():
        tdir = runs_dir / tid
        if not tdir.exists():
            continue
        base = load_or_make_baseline(task, cache_dir)
        for rd in sorted(p for p in tdir.iterdir() if p.is_dir() and parse_run_name(p.name)):
            rows.append(evaluate_run(rd, task, base))
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = {"schema": "pixel-to-voxel-pipeline/v2-bench-results-v1", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "protocol_sha256": sha256_file(BENCH / "protocol.md") if (BENCH / "protocol.md").exists() else None,
           "tasks_sha256": sha256_file(TASKS_JSON) if TASKS_JSON.exists() else None,
           "auditor_sha256": sha256_file(ROOT / "scripts" / "audit_animation.py"),
           "harness_sha256": sha256_file(Path(__file__)), "freeze": verify_freeze(), "runs_dir": rel(runs_dir), "rows": rows,
           "aggregate": aggregate(rows)}
    (out_dir / "results.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2, default=float) + "\n", encoding="utf-8")
    with open(out_dir / "results.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(r.get(k), ensure_ascii=False) if isinstance(r.get(k), (list, dict)) else r.get(k))
                        for k in CSV_COLS})
    (out_dir / "report.md").write_text(render_report(doc), encoding="utf-8")
    return rows


def aggregate(rows: list[dict]) -> dict:
    """条件別の合格率・平均コスト（課題横断）。"""
    out = {}
    for c in CONDITIONS:
        rs = [r for r in rows if r["condition"] == c]
        if not rs:
            continue

        def mean(key):
            vals = [float(r[key]) for r in rs if isinstance(r.get(key), (int, float))]
            return round(sum(vals) / len(vals), 3) if vals else None

        out[c] = {"runs": len(rs), "hard_gate_pass_rate": round(sum(bool(r.get("hard_gate_pass")) for r in rs) / len(rs), 3),
                  "task_success_rate": round(sum(bool(r.get("task_success")) for r in rs) / len(rs), 3),
                  "mean_audit_errors": mean("audit_errors"), "mean_elapsed_s": mean("elapsed_s"),
                  "mean_iterations": mean("iterations"), "mean_tokens_in": mean("tokens_in"), "mean_tokens_out": mean("tokens_out")}
    return out


def render_report(doc: dict) -> str:
    L = ["# V2 benchmark results", "",
         f"- generated_at: {doc['generated_at']}", f"- protocol_sha256: `{doc['protocol_sha256']}`",
         f"- tasks_sha256: `{doc['tasks_sha256']}` / auditor_sha256: `{doc['auditor_sha256']}`",
         f"- freeze manifest_ok: **{doc['freeze'].get('manifest_ok')}** {doc['freeze'].get('reason', '')}"
         f"{' changed=' + str(doc['freeze'].get('changed')) if doc['freeze'].get('changed') else ''}", "",
         "## 条件別集計", "", "| cond | runs | hard gate | success | mean errors | mean s | mean iter | mean tok in | mean tok out |",
         "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for c, a in doc["aggregate"].items():
        L.append(f"| {c} | {a['runs']} | {a['hard_gate_pass_rate']} | {a['task_success_rate']} | {a['mean_audit_errors']} | "
                 f"{a['mean_elapsed_s']} | {a['mean_iterations']} | {a['mean_tokens_in']} | {a['mean_tokens_out']} |")
    L += ["", "## 試行別", "", "| task | cond | trial | gate | success | err (base) | warn (base) | untouched | regressions | fail reasons |",
          "|---|---|---:|:---:|:---:|---:|---:|---:|---|---|"]
    for r in doc["rows"]:
        L.append(f"| {r['task']} | {r['condition']} | {r['trial']} | {'✓' if r.get('hard_gate_pass') else '✗'} | "
                 f"{'✓' if r.get('task_success') else '✗'} | {r.get('audit_errors', '-')} ({r.get('baseline_errors', '-')}) | "
                 f"{r.get('audit_warnings', '-')} ({r.get('baseline_warnings', '-')}) | {r.get('untouched_ratio', '-')} | "
                 f"{', '.join(r.get('metric_regressions') or []) or '-'} | {'; '.join(r.get('fail_reasons') or []) or '-'} |")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# 匿名 A/B/C 横並び contact sheet
# ---------------------------------------------------------------------------
def blind_assignment(conditions: list[str], seed: int, task_id: str) -> list[str]:
    """課題ごとに独立なシード付きシャッフル（cand_1..n に割り当てる条件の並び）。"""
    order = list(conditions)
    random.Random(f"{seed}:{task_id}").shuffle(order)
    return order


def make_blind_sheets(task: dict, runs_dir: Path, blind_dir: Path, keys_dir: Path, seed: int, trial: int = 1,
                      results: dict | None = None) -> dict:
    """同一カメラ・同一フレームで条件名を伏せた横並びシートを作り、対応表は keys_dir へ別保存する。"""
    tid = task["id"]
    excluded = {}
    avail = []
    for c in CONDITIONS:
        rd = runs_dir / tid / f"{c}_trial{trial}"
        if not (rd / "candidate.glb").exists():
            excluded[c] = "candidate.glb なし"
            continue
        if results is not None:
            row = next((r for r in results.get("rows", []) if r["task"] == tid and r["condition"] == c and r["trial"] == trial), None)
            if row is not None and not row.get("hard_gate_pass"):
                excluded[c] = "hard gate 不合格（プロトコル: 目視採点では最下位扱い）"
                continue
        avail.append(c)
    order = blind_assignment(avail, seed, tid)
    gdir = blind_dir / tid / "glb"
    gdir.mkdir(parents=True, exist_ok=True)
    mapping = {}
    for i, c in enumerate(order, start=1):
        src = runs_dir / tid / f"{c}_trial{trial}" / "candidate.glb"
        dst = gdir / f"cand_{i}.glb"  # ファイル名にも条件名を残さない
        shutil.copyfile(src, dst)
        mapping[f"cand_{i}"] = {"condition": c, "trial": trial, "source": rel(src), "sha256": sha256_file(src)}
    sheets = []
    labels = list(mapping)
    for clip, frames in task["blind_frames"].items():
        out = blind_dir / tid / f"{tid}_{clip}_blind.png"
        cmd = [sys.executable, str(ROOT / "scripts" / "render_contact_sheet.py")]
        for lb in labels:
            cmd += ["--glb", str(gdir / f"{lb}.glb"), "--label", lb]
        cmd += ["--clip", clip, "--frames", ",".join(str(f) for f in frames), "--out", str(out),
                "--work-dir", str(blind_dir / tid / "_frames" / clip),
                "--info-out", str(blind_dir / tid / f"{tid}_{clip}_blind_info.json")]
        if labels:
            subprocess.run(cmd, cwd=ROOT, check=True, timeout=1800, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            sheets.append(rel(out))
    keys_dir.mkdir(parents=True, exist_ok=True)
    key = {"task": tid, "seed": seed, "trial": trial, "mapping": mapping, "excluded": excluded, "sheets": sheets,
           "note": "採点が完了するまで評価者に見せないこと"}
    (keys_dir / f"{tid}_blind_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmpl = blind_dir / tid / "scoring_template.csv"
    with open(tmpl, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["rater", "task", "clip", "candidate", "rank_1_best", "intent_score_1to5", "artifact_score_1to5", "notes"])
        for clip in task["blind_frames"]:
            for lb in labels:
                w.writerow(["", tid, clip, lb, "", "", "", ""])
    return {"task": tid, "candidates": labels, "excluded": list(excluded), "sheets": sheets, "key": rel(keys_dir / f"{tid}_blind_key.json")}


# ---------------------------------------------------------------------------
# スモークテスト（_smoke/ のみ。runs/ は触らない）
# ---------------------------------------------------------------------------
def run_smoke(tasks: dict[str, dict]) -> dict:
    import patch_glb_animations as pga

    smoke = BENCH / "_smoke"
    if smoke.exists():
        shutil.rmtree(smoke)
    task = tasks["task1_akane_slash"]
    base = baseline_path(task)
    tdir = smoke / "runs" / task["id"]
    # A: ベースラインのコピー（ゲート合格・変更量不足で success=False）
    a = tdir / "A_trial1"
    a.mkdir(parents=True)
    shutil.copyfile(base, a / "candidate.glb")
    (a / "meta.json").write_text(json.dumps({"task": task["id"], "condition": "A", "trial": 1, "model_id": "smoke-dummy",
                                             "started_at": "2026-12-07T00:00:00", "finished_at": "2026-12-07T00:01:00",
                                             "elapsed_s": 60.0, "iterations": 1, "audit_rounds": 0, "tokens_in": 1000,
                                             "tokens_out": 200, "commands": ["/c/Users/x/Temp/run.sh"],
                                             "read_paths": ["/c/Users/x/Temp/a.json"]}, indent=2), encoding="utf-8")
    # notes に禁止パス名を「読んでいない」と書いただけでは失格にしない（目視確認フラグのみ）
    (a / "notes.md").write_text("outputs/bosses は読んでいない（禁止パスのため）\n", encoding="utf-8")
    # B: 既存 V1 PoC のパッチ済み GLB（対象チャンネルのみ変化）＋ meta 欠損
    b = tdir / "B_trial1"
    b.mkdir(parents=True)
    shutil.copyfile(ROOT / "outputs" / "_experimental" / "v1_anim_patch_poc" / "patched.glb", b / "candidate.glb")
    (b / "meta.json").write_text(json.dumps({"condition": "B", "elapsed_s": 120.5}), encoding="utf-8")
    # C: 対象外クリップ（Walk）を改変した GLB（対象外チャンネル変更でゲート不合格）＋ 禁止パス言及
    c = tdir / "C_trial1"
    c.mkdir(parents=True)
    pga.apply_anim_patch(base, {"patches": [{"clip": "Walk", "bone": "Spine", "mode": "merge_keys", "keys": [
        {"frame": 2, "anchor": "original"}, {"frame": 6, "euler_deg_add": [8.0, 0.0, 0.0]}, {"frame": 10, "anchor": "original"}]}]},
        c / "candidate.glb", validate=False)
    (c / "meta.json").write_text(json.dumps({"condition": "C", "read_paths": [
        "outputs\\_experimental\\v1_anim_patch_poc\\patch_slash_windup_v2.json"]}), encoding="utf-8")
    (c / "work").mkdir()
    for r in range(1, 5):  # 4 ラウンド分の監査ファイル → 反復上限（3）違反
        (c / "work" / f"audit_r{r}.json").write_text("{}", encoding="utf-8")
    # C_trial2: 壊れた meta.json でも集計は止まらない
    c2 = tdir / "C_trial2"
    c2.mkdir(parents=True)
    shutil.copyfile(base, c2 / "candidate.glb")
    (c2 / "meta.json").write_text("{broken json", encoding="utf-8")

    rows = evaluate_all({task["id"]: task}, smoke / "runs", smoke / "reports", smoke / "cache")
    by = {r["condition"]: r for r in rows if r["trial"] == 1}
    c2r = next(r for r in rows if r["condition"] == "C" and r["trial"] == 2)
    checks = {
        "A_gate_pass": by["A"]["hard_gate_pass"] is True and by["A"]["untouched_ratio"] == 1.0,
        "A_noop_not_success": by["A"]["task_success"] is False and any("変更量不足" in x for x in by["A"]["fail_reasons"]),
        "B_gate_pass_target_only": by["B"]["hard_gate_pass"] is True and by["B"]["untouched_ratio"] == 1.0
                                   and by["B"]["target_change_deg"]["Slash_Combo"] > 2.0,
        "B_meta_missing_is_null": by["B"]["model_id"] is None and "tokens_in" in by["B"]["meta_problems"],
        "C_gate_fail_untouched": by["C"]["hard_gate_pass"] is False and by["C"]["untouched_ratio"] < 1.0
                                 and "対象外チャンネル変更" in by["C"]["fail_reasons"],
        "C2_broken_meta_tolerated": any("解析できません" in x for x in c2r["meta_problems"]) and c2r["hard_gate_pass"] is True,
        "C_forbidden_flagged_from_read_paths": by["C"]["forbidden_hits"] == ["outputs/_experimental/v1_anim_patch_poc"],
        "C_iteration_violation": by["C"]["iteration_violation"] is True and by["C"]["audit_files"] == 4,
        "A_no_false_positive_on_c_drive_paths": by["A"]["forbidden_hits"] == [] and by["A"]["iteration_violation"] is False,
        "A_notes_mention_not_disqualifying": by["A"]["notes_mentions"] == ["outputs/bosses"]
                                             and not any("禁止パス" in x for x in by["A"]["fail_reasons"]),
    }
    blind = make_blind_sheets(task, smoke / "runs", smoke / "blind", smoke / "keys", seed=20261207, trial=1)
    key = json.loads((ROOT / blind["key"]).read_text(encoding="utf-8"))
    checks["blind_labels_anonymous"] = set(key["mapping"]) == {"cand_1", "cand_2", "cand_3"} and all(
        "trial" not in p.name and p.stem.startswith("cand_") for p in (smoke / "blind" / task["id"] / "glb").iterdir())
    checks["blind_sheet_exists"] = all((ROOT / s).exists() for s in blind["sheets"]) and len(blind["sheets"]) == len(task["blind_frames"])
    info = json.loads((smoke / "blind" / task["id"] / f"{task['id']}_Slash_Combo_blind_info.json").read_text(encoding="utf-8"))
    checks["blind_frame_time_exact"] = info["capture_mode"] == "frame_time_exact" and len(info["frame_time_verified"]) == 3 * len(task["blind_frames"]["Slash_Combo"])
    checks["blind_no_condition_names_in_info"] = not any(s in json.dumps(info) for s in ("A_trial", "B_trial", "C_trial"))
    checks["blind_shuffle_deterministic"] = blind_assignment(["A", "B", "C"], 20261207, task["id"]) == [key["mapping"][f"cand_{i}"]["condition"] for i in (1, 2, 3)]
    res = {"checks": checks, "all_pass": all(checks.values()), "blind": blind, "report": rel(smoke / "reports" / "report.md")}
    (smoke / "smoke_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("baseline", "evaluate", "blind", "smoke", "freeze", "verify-freeze"):
        sp = sub.add_parser(name)
        sp.add_argument("--tasks", default=str(TASKS_JSON))
        sp.add_argument("--runs-dir", default=str(BENCH / "runs"))
        sp.add_argument("--out-dir", default=str(BENCH / "reports"))
        sp.add_argument("--cache-dir", default=str(BENCH / "reports" / "baseline_cache"))
        if name == "blind":
            sp.add_argument("--seed", type=int, required=True)
            sp.add_argument("--trial", type=int, default=1)
            sp.add_argument("--blind-dir", default=str(BENCH / "blind"))
            sp.add_argument("--keys-dir", default=str(BENCH / "keys"))
            sp.add_argument("--results", default=None, help="evaluate の results.json（hard gate 不合格を除外）")
            sp.add_argument("--task-ids", default=None)
    args = ap.parse_args()
    tasks = load_tasks(Path(args.tasks))
    if args.cmd == "baseline":
        out = {tid: load_or_make_baseline(t, Path(args.cache_dir))["digest"] for tid, t in tasks.items()}
        print(json.dumps({k: {"errors": v["errors"], "warnings": v["warnings"], "by_metric": v["by_metric"]} for k, v in out.items()},
                         ensure_ascii=False, indent=1))
    elif args.cmd == "evaluate":
        rows = evaluate_all(tasks, Path(args.runs_dir), Path(args.out_dir), Path(args.cache_dir))
        print(json.dumps({"runs": len(rows), "aggregate": aggregate(rows), "report": rel(Path(args.out_dir) / "report.md")},
                         ensure_ascii=False, indent=1))
    elif args.cmd == "blind":
        results = json.loads(Path(args.results).read_text(encoding="utf-8")) if args.results else None
        ids = [t for t in args.task_ids.split(",")] if args.task_ids else list(tasks)
        out = [make_blind_sheets(tasks[t], Path(args.runs_dir), Path(args.blind_dir), Path(args.keys_dir), args.seed, args.trial, results)
               for t in ids]
        print(json.dumps(out, ensure_ascii=False, indent=1))
    elif args.cmd == "freeze":
        doc = write_freeze_manifest()
        print(json.dumps({"files": len(doc["files"]), "manifest": rel(MANIFEST), "verify": verify_freeze()}, ensure_ascii=False, indent=1))
    elif args.cmd == "verify-freeze":
        res = verify_freeze()
        print(json.dumps(res, ensure_ascii=False, indent=1))
        if not res["manifest_ok"]:
            sys.exit(1)
    elif args.cmd == "smoke":
        res = run_smoke(tasks)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        if not res["all_pass"]:
            sys.exit(1)


if __name__ == "__main__":
    main()
