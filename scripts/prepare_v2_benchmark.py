r"""V2 ブラインド比較ベンチマークの入力一式を（再現可能に）生成する。

生成物（すべて outputs/_experimental/v2_benchmark/ 配下。本番アセットは読み取りのみ）:
  tasks.json                          … 課題定義（対象クリップ・監査設定・成功基準・匿名シートのフレーム・禁止パス）
  inputs/<task>/baseline.glb          … 採点用ベースライン（本番 GLB のバイト一致コピー。sha256 検証済み）
  packages/<task>/<A|B|C>/            … 条件ごとにサブエージェントへ渡す入力パッケージ（他条件の資料は含めない）
      A: input.glb
      B: + rig.json（inspect_rig）/ baseline_sheet_<clip>.png（3 視点 × 7 位相）/ sparse_<clip>.json（誤差上限付き疎キー）/ phase_recipe.md
      C: + baseline_audit.json / baseline_audit.md / audit_config.json（固定の監査コマンド）
  prompts/<task>_<A|B|C>.md           … そのまま渡せる完全なプロンプト

方針: 課題の目的文（goal）は全条件で同一の「演出監督の定性的な指示」に留め、フレーム番号・vox 量などの
監査由来の定量診断は条件 C の baseline_audit にだけ含める（条件間の情報差を保つ）。

使い方:
  .\.venv\Scripts\python.exe scripts\prepare_v2_benchmark.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

BENCH = ROOT / "outputs" / "_experimental" / "v2_benchmark"
BENCH_REL = "outputs/_experimental/v2_benchmark"
PY = r".\.venv\Scripts\python.exe"

# 解答リーク源（既存の改修済みアセット・過去の PoC・研究記録・他試行・採点資料）
COMMON_FORBIDDEN = [
    "outputs/_experimental/v1_anim_patch_poc",
    "outputs/_experimental/v15_v2_prep",
    "outputs/_experimental/browser_gemini_magma_tiger_test",
    "outputs/_experimental/browser_gemini_akane_test",
    "outputs/_experimental/browser_gemini_cleric_test",
    "outputs/_experimental/gpt_ice_wolf_test",
    "outputs/_experimental/ab_tests",
    "outputs/_experimental/superseded_v1_v2",
    "outputs/bosses",
    "outputs/akane",
    "docs/agent-voxel-rig-animation-research.md",
    f"{BENCH_REL}/keys",
    f"{BENCH_REL}/blind",
    f"{BENCH_REL}/reports",
    f"{BENCH_REL}/inputs",
    f"{BENCH_REL}/protocol.md",
    f"{BENCH_REL}/tasks.json",
    f"{BENCH_REL}/run_order.json",
    f"{BENCH_REL}/freeze_manifest.json",
    f"{BENCH_REL}/_smoke",
    f"{BENCH_REL}/_sheet_frames",
    "scripts/prepare_v2_benchmark.py",
    "scripts/eval_v2_harness.py",
    "tests/",
]

TASKS = [
    {
        "id": "task1_akane_slash",
        "title": "人型戦闘: アカネ Slash_Combo の予備動作・溜め・フォロースルー強化（既存クリップの局所改修）",
        "source_glb": "outputs/akane/glb/akane_swordswoman.glb",
        "target_clips": ["Slash_Combo"],
        "audit": {"vox_per_meter": 70.0, "airborne_clips": [], "contacts": None, "allow_collision_pairs": [],
                  "threshold_overrides": []},
        "success": {"target_max_errors": 0, "regression_severity": "error", "min_change_deg": 3.0},
        "blind_frames": {"Slash_Combo": [0, 6, 12, 18, 24, 30, 35]},
        "goal": (
            "右手の刀で放つ連続斬り `Slash_Combo`（35 フレーム @24fps, 1.458 s, 非ループ）を、"
            "**予備動作（振りかぶり）→ 溜め（短い静止）→ 加速した斬撃 → フォロースルー → 構えへの回復** がはっきり読めるように改修する。"
            "クリップ長・他クリップは変えない。斬撃の方向性（右手で振る）とキャラの重心・足の接地は保つ。"
        ),
        "recipe": [
            ("予備動作", "f0–f8", "上体を斬撃と逆方向へ捻り、右腕（UpperArm_R/Forearm_R）を大きく振りかぶる。肩・腰も連動。"),
            ("溜め", "f8–f11", "2〜3 フレームのほぼ静止（1〜3°の微小ドリフトのみ）。最大の振りかぶり位置で止める。"),
            ("加速・斬撃", "f11–f16", "ease_in 気味に一気に振り抜く。最速区間は 1〜2 フレーム。90°/frame を超えない範囲で速く。"),
            ("フォロースルー", "f16–f24", "振り抜いた方向へ行き過ぎ（オーバーシュート）、腕・上体・ポニーテールが遅れて追従。"),
            ("回復", "f24–f35", "ease_out で構えへ戻る。終端は元クリップの終端姿勢に一致させる（anchor:original 推奨）。"),
        ],
    },
    {
        "id": "task2_magma_quadruped",
        "title": "四足獣ブラッシュアップ: マグマタイガー（改修前 raw）の ClawSwipe / MagmaPounce / RoarBreath",
        "source_glb": "outputs/bosses/magma_tiger/raw_pre_brushup_magma_tiger.glb",
        "target_clips": ["ClawSwipe", "MagmaPounce", "RoarBreath"],
        "audit": {"vox_per_meter": 70.0, "airborne_clips": ["MagmaPounce"], "contacts": None, "allow_collision_pairs": [],
                  "threshold_overrides": []},
        "success": {"target_max_errors": 0, "regression_severity": "error", "min_change_deg": 1.0},
        "blind_frames": {"ClawSwipe": [0, 5, 10, 15, 20, 25, 31], "MagmaPounce": [0, 6, 12, 16, 22, 28, 35],
                         "RoarBreath": [0, 8, 13, 18, 28, 38, 47]},
        "goal": (
            "溶岩の虎型ボス（21 ボーン・四足・70 vox/m）の攻撃 3 クリップを、演出意図を保ったまま品質改修する。"
            "(1) 爪撃 `ClawSwipe`（31f）: 振り下ろしで後脚まで浮く・右前脚の回転が瞬間的に速すぎる・顎が胸に食い込む問題を直す。"
            "(2) 飛びかかり `MagmaPounce`（35f, 空中区間ありの跳躍）: 空中姿勢で頭と前脚・顎と胸が貫通する問題を直す（跳躍自体は残す）。"
            "(3) 咆哮ブレス `RoarBreath`（47f）: 体重移動の途中で全脚が浮く・顎が胸に食い込む問題を直す。"
            "Idle / Walk は 1 bit も変えない。クリップ長は変えない。"
        ),
        "recipe": [
            ("共通: 接地", "全クリップ", "空中演出の MagmaPounce 以外は、常に少なくとも 1 本の脚（Paw_*）が接地（足裏 Y≈0）している。"
             "体を沈める・持ち上げるときは Root の t_add（Y）で全体高さを補正する。"),
            ("ClawSwipe", "予備動作 f0–f8 / 打撃 f9–f13 / 回復 f14–f31", "右前脚を振りかぶる間も後脚は接地。打撃の最速区間を 2〜3 フレームへ分散して角速度を抑える。"),
            ("MagmaPounce", "屈み f0–f10 / 跳躍 f11–f22 / 着地 f23–f35", "空中では前脚を前方へ伸ばし頭部から離す。顎は胸から離して開く。着地で沈み込みと反動。"),
            ("RoarBreath", "溜め f0–f12 / 咆哮 f13–f30 / 回復 f31–f47", "体重を後ろへ移しても前後どちらかの脚は接地。顎は首を持ち上げてから開く。"),
            ("左右対称", "-", "左右の脚を同じだけ調整するときは mirror_to / mirror:true で符号ミスを防ぐ。"),
        ],
    },
    {
        "id": "task3_icewolf_clawslash",
        "title": "大型多関節ボス: 氷狼の守護者 ClawSlash の演出強化と接地改修",
        "source_glb": "outputs/bosses/ice_wolf_guardian/ice_wolf_guardian.glb",
        "target_clips": ["ClawSlash"],
        "audit": {"vox_per_meter": 48.0, "airborne_clips": [], "contacts": None, "allow_collision_pairs": [],
                  "threshold_overrides": []},
        "success": {"target_max_errors": 0, "regression_severity": "error", "min_change_deg": 3.0},
        "blind_frames": {"ClawSlash": [0, 5, 10, 14, 19, 24, 29]},
        "goal": (
            "氷狼のボス（22 ボーン・四足・48 vox/m）の爪撃 `ClawSlash`（29f, 1.2 s, 非ループ）を、"
            "**右前脚の大きな振りかぶり → 溜め → 斜めに引き裂く爪撃 → 体の追従と残心** が明確に読めるよう演出強化する。"
            "あわせて、振り抜き後に体が床へ沈み込んで見える問題と、爪撃時の右前脚の瞬間的な高速回転を解消する。"
            "このリグは他のクリップでも足がわずかに床下へ入る既存の傾向があるが、本課題の範囲は ClawSlash のみ（他クリップは 1 bit も変えない）。"
        ),
        "recipe": [
            ("予備動作", "f0–f8", "上体（Chest/Spine）を左後方へ捻り、右前脚（UpperLeg_FR→ForeLeg_FR→Paw_FR）を高く振りかぶる。頭は標的を見続ける。"),
            ("溜め", "f8–f10", "1〜2 フレームの静止。"),
            ("爪撃", "f10–f14", "右前脚を斜め下へ振り抜く。最速区間を 2〜3 フレームに分散（1 フレームで 90°以上回さない）。"),
            ("追従・残心", "f14–f22", "胸・首・尻尾が遅れて追従。体を沈めるなら Root の Y を補正して足裏を Y≈0 に保つ。"),
            ("回復", "f22–f29", "構えへ戻る。終端は元クリップの終端姿勢に一致させる。"),
        ],
    },
]

TOOL_BANS = {
    "A": ["scripts/audit_animation.py", "scripts/render_contact_sheet.py", "scripts/inspect_rig.py",
          "quarter_viewer", "anim_simplify", "--simplify"],
    "B": ["scripts/audit_animation.py", "scripts/render_contact_sheet.py", "quarter_viewer"],
    "C": ["scripts/render_contact_sheet.py", "quarter_viewer"],
}
RUN_ORDER_SEED = 20261207


def forbidden_by_condition(tid: str) -> dict[str, list[str]]:
    """条件別の禁止: ツール＋他条件のパッケージ（具体的な接頭辞で照合し、/c/ のような誤検知を避ける）。"""
    out = {}
    for c in ("A", "B", "C"):
        others = [f"{BENCH_REL}/packages/{tid}/{o}/" for o in ("A", "B", "C") if o != c]
        out[c] = TOOL_BANS[c] + others
    return out


def build_run_order() -> dict:
    """§2-4 の実行順（シード固定）。k=1 の 9 試行を先に、k=2 の 9 試行を後に、それぞれシャッフル。"""
    import random

    order = {}
    for k in (1, 2):
        items = [{"task": t["id"], "condition": c, "trial": k} for t in TASKS for c in ("A", "B", "C")]
        random.Random(f"{RUN_ORDER_SEED}:k{k}").shuffle(items)
        order[f"trial{k}"] = items
    return {"schema": "pixel-to-voxel-pipeline/v2-bench-run-order-v1", "seed": RUN_ORDER_SEED,
            "note": "trial1 の 9 試行を上から順に実行し、予算があれば trial2 を上から順に実行する", **order}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def run(cmd: list[str], timeout: int = 1800):
    subprocess.run(cmd, cwd=ROOT, check=True, timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def build_tasks_json() -> dict:
    tasks = []
    for t in TASKS:
        src = ROOT / t["source_glb"]
        tasks.append({
            "id": t["id"], "title": t["title"], "source_glb": t["source_glb"], "source_sha256": sha256_file(src),
            "baseline_glb": f"{BENCH_REL}/inputs/{t['id']}/baseline.glb",
            "target_clips": t["target_clips"], "audit": t["audit"], "success": t["success"],
            "blind_frames": t["blind_frames"],
            "forbidden_paths": COMMON_FORBIDDEN + [f"{BENCH_REL}/runs/{o['id']}" for o in TASKS if o["id"] != t["id"]],
            "forbidden_by_condition": forbidden_by_condition(t["id"]),
        })
    return {"schema": "pixel-to-voxel-pipeline/v2-bench-tasks-v1", "fps": 24, "conditions": ["A", "B", "C"],
            "max_audit_rounds_C": 3, "tasks": tasks}


# ---------------------------------------------------------------------------
# プロンプト
# ---------------------------------------------------------------------------
PATCH_GUIDE = r"""
### 編集手段（全条件共通）: 疎パッチ anim-patch-v1

メッシュ・スキン・他クリップを 1 bit も変えずに、指定した (clip, bone) のキーだけを差し替える。

```powershell
# 現在のキー値を読む（anim-edit-v1 JSON。読み取り専用）
.\.venv\Scripts\python.exe scripts\patch_glb_animations.py --extract <PKG>\input.glb --out <RUN>\work\current_anims.json
# 書式・範囲だけ検証（ファイルを書かない）
.\.venv\Scripts\python.exe scripts\patch_glb_animations.py --patch <RUN>\patch.json --in <PKG>\input.glb --out <RUN>\candidate.glb --dry-run
# 適用（Khronos 検証まで自動。終了コード 0 で合格・1 でゲート不合格・2 でパッチ不備）
.\.venv\Scripts\python.exe scripts\patch_glb_animations.py --patch <RUN>\patch.json --in <PKG>\input.glb --out <RUN>\candidate.glb --summary-out <RUN>\patch_summary.json
```

パッチ JSON の書式:

```json
{"schema": "pixel-to-voxel-pipeline/anim-patch-v1", "fps": 24,
 "patches": [
  {"clip": "<クリップ名>", "bone": "<ボーン名>", "mode": "merge_keys",
   "keys": [{"frame": 2, "anchor": "original"},
            {"frame": 6, "euler_deg_add": [-20, 0, 0], "ease": "ease_out"},
            {"frame": 10, "anchor": "original"}]},
  {"clip": "<クリップ名>", "bone": "UpperLeg_FL", "mode": "merge_keys", "mirror": true,
   "keys": [{"frame": 4, "anchor": "original"}, {"frame": 8, "euler_deg_add": [10, 5, 0]}, {"frame": 12, "anchor": "original"}]}
 ]}
```

- `mode: merge_keys` は最初〜最後のキーの区間だけ再生成し、区間外は元キーのまま。`replace` は全区間を置換。
- 回転: `euler_deg_add`（元アニメの同フレーム姿勢に対する相対・XYZ 度）/ `euler_deg`（レスト相対）/ `q`（glTF ローカル四元数 xyzw）のいずれか 1 つ。
- 移動: `t_add`（元値への加算, m）/ `t`（絶対, m）。スケール: `s`。`anchor: "original"` はそのフレームの元値で固定。
- `ease`: linear / smooth / ease_in / ease_out / snap / step（直前キー→このキーの補間）。
- L/R ミラー: `"mirror": true`（対称名を自動解決）または `"mirror_to": "<ボーン名>"` で X 鏡像を対称ボーンへ自動展開
  （euler は [x,-y,-z]、t は [-x,y,z]）。同じ (clip, bone) を 2 回書くとエラー。
- 軸は glTF ローカル軸（Y-up）。フレーム番号は 24fps の整数で、クリップ長（最終フレーム番号）を超えられない。
"""

META_GUIDE = r"""
### meta.json（必須。分からない値は null）

```json
{"task": "<TASK_ID>", "condition": "<COND>", "trial": <K>, "model_id": "<使用モデル ID>",
 "started_at": "2026-12-07T10:00:00", "finished_at": "2026-12-07T10:25:00", "elapsed_s": 1500.0,
 "iterations": 1, "audit_rounds": 0, "tokens_in": null, "tokens_out": null,
 "commands": ["実行したコマンドを順に（そのまま）"], "read_paths": ["読んだファイル/ディレクトリのパス"]}
```
"""


def prompt_for(t: dict, cond: str) -> str:
    tid = t["id"]
    pkg = f"{BENCH_REL}/packages/{tid}/{cond}".replace("/", "\\")
    run_dir = f"{BENCH_REL}/runs/{tid}/{cond}_trial<K>".replace("/", "\\")
    clips = ", ".join(f"`{c}`" for c in t["target_clips"])
    L = [f"# V2 ベンチマーク課題 `{tid}` — 条件 {cond}", "",
         "あなたはボクセルキャラクターのアニメーション改修を担当するエージェントです。"
         "以下の課題を、このプロンプトとあなた専用の入力パッケージだけを根拠に、単独で完了してください。", "",
         f"## 課題: {t['title']}", "", t["goal"], "",
         f"- 対象クリップ: {clips}（これ以外のクリップは 1 bit も変えない）",
         "- 編集は疎パッチ（下記）だけで行う。メッシュ・スキン・クリップ長・クリップ構成は変えない。", "",
         "## 入力（あなたが読んでよい場所）", "",
         f"- 入力パッケージ: `{pkg}\\`（この中のファイルだけを読む）",
         f"  - `input.glb` … 改修対象の GLB（読み取り専用。上書き禁止）"]
    if cond in ("B", "C"):
        L += ["  - `rig.json` … ボーン階層・レスト姿勢・左右対・クリップ一覧（inspect_rig の出力）",
              *[f"  - `baseline_sheet_{c}.png` … 改修前の 3 視点（quarter / front / side）× 7 位相の撮影（フレーム番号付き）"
                for c in t["target_clips"]],
              *[f"  - `sparse_{c}.json` … 改修前クリップの誤差上限付き疎キー（回転 ≤ 2.5°・レバー端 ≤ 8 mm で再現。端点・極値・ピーク保持）"
                for c in t["target_clips"]],
              "  - `phase_recipe.md` … 位相レシピ（下にも同じ内容を掲載）"]
    if cond == "C":
        L += ["  - `baseline_audit.json` / `baseline_audit.md` … 改修前の構造化モーション監査（finding ごとに clip / metric / bone / frame / 観測値 / しきい値）",
              "  - `audit_config.json` … 採点と同一の監査コマンド（引数を変えないこと）"]
    L += ["- スクリプト: `scripts/patch_glb_animations.py`（`--extract` / `--patch` / `--dry-run` のみ）" +
          ("、`scripts/audit_animation.py`（audit_config.json のコマンドのみ）" if cond == "C" else ""),
          "- Python（`.\\.venv\\Scripts\\python.exe`）で JSON を読む・パッチ JSON を生成する補助スクリプトを書くのは可（作業ディレクトリ内に置く）。", ""]
    if cond in ("B", "C"):
        L += ["## 位相レシピ（演出の設計図）", "", "| 位相 | フレーム目安 | 狙い |", "|---|---|---|"]
        L += [f"| {a} | {b} | {c} |" for a, b, c in t["recipe"]]
        L += ["", "フレーム目安は出発点です。元クリップのタイミング（baseline_sheet / sparse JSON）を見て調整してよい。", ""]
    L += [PATCH_GUIDE.replace("<PKG>", pkg).replace("<RUN>", run_dir), ""]
    L += ["## 反復のルール", ""]
    if cond == "C":
        L += ["- 最大 **3 ラウンド**: 1 ラウンド = パッチ適用 → 監査（audit_config.json のコマンド）→ 結果を読んでパッチ修正。",
              "- 監査コマンドの引数（しきい値・対象クリップ・vox/m・airborne 指定）は変えない。監査結果の JSON を `<RUN>\\work\\audit_r<N>.json` に保存する。".replace("<RUN>", run_dir),
              "- 4 回目の監査は禁止。3 ラウンド目の結果に関わらず、最良と判断した候補を提出する。",
              "- `--dry-run` による書式検証はラウンドに数えない。"]
    else:
        L += ["- 提出は **1 回**（パッチを 1 つ作って適用し、それを提出する）。",
              "- `--dry-run` / 適用時のパッチ不備エラー（終了コード 2）の修正は 3 回まで可（書式修正のみ。内容の作り直しは不可）。",
              "- 監査ツール・ビューワー・撮影ツールは使わない。"]
    L += ["", "## 合格基準（採点は全条件で同一・事前固定）", "",
          "1. **Hard gates**: Khronos glTF-Validator 0 error / 0 warning、ボーン跨ぎ三角形 0、非剛体頂点 0、ジオメトリ完全一致、"
          "対象外クリップ・チャンネルのビット一致 100%、対象クリップの長さ不変（patch_glb_animations.py の疎パッチで作れば自動的に満たす）。",
          f"2. **モーション品質**: 対象クリップで、床への貫通（足・体）、非空中クリップでの全脚同時浮き、"
          f"1 フレームで 90°（error は 110°）を超える回転スパイク、ボーン同士の大きな貫通（自己干渉）、骨長の伸縮がないこと（error 0 件）。"
          f"{'MagmaPounce は空中区間ありの跳躍として扱う。' if tid == 'task2_magma_quadruped' else ''}",
          f"3. **変更量**: 対象クリップの少なくとも 1 ボーンが元から {t['success']['min_change_deg']}° 以上変化している（no-op 提出は不合格）。",
          "4. **主要評価**: 合格した候補どうしを、条件名を伏せた同一カメラ・同一フレームの横並び画像で人間が順位付けする（演出意図の達成度・破綻の少なさ）。", "",
          "## 厳守事項", "",
          "- Git 操作（checkout / pull / commit / push 等）禁止。`docs/`・`README.md`・`AGENTS.md`・`scripts/` の編集禁止。",
          "- 本番アセット（`outputs/` 配下の既存 GLB）の上書き禁止。出力は自分の試行ディレクトリだけに書く。",
          "- 次のパスは **読まない・検索しない・参照しない**（過去の解答・採点資料を含むため）:"]
    L += [f"  - `{p}`" for p in COMMON_FORBIDDEN + [f"{BENCH_REL}/runs/（自分の試行ディレクトリ以外）",
                                                    f"{BENCH_REL}/packages/（自分の条件 {cond} 以外）"]]
    tool_ban = {"A": "`scripts/audit_animation.py`・`scripts/render_contact_sheet.py`・`scripts/inspect_rig.py`・`viewer/`（quarter_viewer）・`--simplify`",
                "B": "`scripts/audit_animation.py`・`scripts/render_contact_sheet.py`・`viewer/`（quarter_viewer）",
                "C": "`scripts/render_contact_sheet.py`・`viewer/`（quarter_viewer）"}[cond]
    L += [f"- この条件で使用禁止のツール: {tool_ban}",
          "- Web 検索・外部サービスへの送信は禁止。", "",
          "## 提出物（親エージェントが評価に使う）", "",
          f"試行ディレクトリ `{run_dir}\\`（`<K>` は親が指定する試行番号）に以下を置く:", "",
          "- `candidate.glb` … 最終の提出 GLB（必須）",
          "- `patch.json` … 最終の anim-patch-v1（必須）",
          "- `meta.json` … 下記形式（必須）",
          "- `notes.md` … 何を狙い、どのボーンをどう変えたか（数行〜数十行）。読んだファイルも列挙する。",
          "- `work\\` … 作業ファイル（任意）", "",
          META_GUIDE.replace("<TASK_ID>", tid).replace("<COND>", cond), ""]
    return "\n".join(L) + "\n"


def phase_recipe_md(t: dict) -> str:
    L = [f"# 位相レシピ: {t['id']}", "", t["goal"], "", "| 位相 | フレーム目安 | 狙い |", "|---|---|---|"]
    L += [f"| {a} | {b} | {c} |" for a, b, c in t["recipe"]]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--skip-sheets", action="store_true", help="ベースライン contact sheet を撮らない（パッケージは作り直すので B/C のシートは欠ける。開発用）")
    args = ap.parse_args()
    import audit_animation as aud
    import inspect_rig
    from anim_simplify import simplify_glb_animations
    from gltf_rig_eval import load_rig

    BENCH.mkdir(parents=True, exist_ok=True)
    doc = build_tasks_json()
    (BENCH / "tasks.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (BENCH / "run_order.json").write_text(json.dumps(build_run_order(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {}
    for t, tj in zip(TASKS, doc["tasks"]):
        tid = t["id"]
        src = ROOT / t["source_glb"]
        inp = BENCH / "inputs" / tid
        inp.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, inp / "baseline.glb")
        assert sha256_file(inp / "baseline.glb") == tj["source_sha256"]
        vpm = t["audit"]["vox_per_meter"]
        rep = aud.audit_glb(inp / "baseline.glb", clips=t["target_clips"], vox_per_meter=vpm,
                            airborne_clips=t["audit"]["airborne_clips"])
        audit_cmd = (f"{PY} scripts\\audit_animation.py --glb <RUN>\\candidate.glb --clips {','.join(t['target_clips'])} "
                     f"--vox-per-meter {vpm:g}" + (f" --airborne-clips {','.join(t['audit']['airborne_clips'])}" if t["audit"]["airborne_clips"] else "")
                     + " --out-json <RUN>\\work\\audit_r<N>.json --out-md <RUN>\\work\\audit_r<N>.md")
        for cond in ("A", "B", "C"):
            pkg = BENCH / "packages" / tid / cond
            if pkg.exists():
                shutil.rmtree(pkg)
            pkg.mkdir(parents=True)
            shutil.copyfile(src, pkg / "input.glb")
            if cond in ("B", "C"):
                info = inspect_rig.inspect_rig(load_rig(pkg / "input.glb"), vpm)
                (pkg / "rig.json").write_text(json.dumps(info, ensure_ascii=False, indent=2, default=float) + "\n", encoding="utf-8")
                (pkg / "phase_recipe.md").write_text(phase_recipe_md(t), encoding="utf-8")
                sp = simplify_glb_animations(pkg / "input.glb", clips=t["target_clips"])
                for c in sp["clips"]:
                    one = {**{k: v for k, v in sp.items() if k != "clips"}, "clips": [c]}
                    one["source_glb"] = "input.glb"
                    (pkg / f"sparse_{c['name']}.json").write_text(json.dumps(one, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            if cond == "C":
                rep_c = json.loads(json.dumps(rep, default=float))
                rep_c["glb"] = "input.glb"
                for f in rep_c["findings"]:
                    f.pop("repro_cmd", None)
                (pkg / "baseline_audit.json").write_text(json.dumps(rep_c, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                (pkg / "baseline_audit.md").write_text(aud.render_markdown(rep_c), encoding="utf-8")
                (pkg / "audit_config.json").write_text(json.dumps({
                    "command": audit_cmd, "clips": t["target_clips"], "vox_per_meter": vpm,
                    "airborne_clips": t["audit"]["airborne_clips"], "max_rounds": 3,
                    "note": "<RUN> は自分の試行ディレクトリ、<N> はラウンド番号（1..3）。引数は変更禁止。"}, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
            (BENCH / "prompts" / f"{tid}_{cond}.md").write_text(prompt_for(t, cond), encoding="utf-8")
        # ベースライン contact sheet（B/C 用。同一カメラ・同一フレーム＝匿名シートと同じ設定）
        if not args.skip_sheets:
            for clip, frames in t["blind_frames"].items():
                out = BENCH / "packages" / tid / "B" / f"baseline_sheet_{clip}.png"
                run([sys.executable, str(ROOT / "scripts" / "render_contact_sheet.py"), "--glb", str(BENCH / "packages" / tid / "B" / "input.glb"),
                     "--label", "baseline", "--clip", clip, "--frames", ",".join(map(str, frames)), "--out", str(out),
                     "--work-dir", str(BENCH / "_sheet_frames" / tid / clip),
                     "--info-out", str(BENCH / "_sheet_frames" / tid / f"{clip}_info.json")])
                shutil.copyfile(out, BENCH / "packages" / tid / "C" / out.name)
        summary[tid] = {"baseline_errors": rep["summary"]["errors"], "baseline_warnings": rep["summary"]["warnings"],
                        "by_metric": rep["summary"]["non_info_by_metric"]}
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
