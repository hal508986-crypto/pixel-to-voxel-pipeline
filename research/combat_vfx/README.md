# research/combat_vfx — 3頭身ボクセル戦闘 VFX 隔離研究モジュール (Phase 0〜2)

本家 `scripts/`・`viewer/`・`configs/`・他 `research/*` を変更せず、3頭身リグ付き GLB（70 vox/m・16 ボーン・2px 3D インク）向けの戦闘 VFX を検証するための隔離モジュールです。

## 構成

- `extract_sweep.py`: `research.combat_motion_core.glb_rig.RigGLB` を読み取り利用し、`Weapon_R`／`Bow_L`／素手四肢ボーン（`--bone auto | Hand_R | Hand_L | Foot_R | Foot_L`）の実頂点から `base_local` / `tip_local` / `bow_anchor` / `guard_anchor` と 96Hz スイープ JSON（`.sweep.json`）を抽出（スケールトラック対応）。
- `schema/vfx_schema_v1.json` / `spec.py` / `specs/*.vfx.json`: 宣言的 VFX スキーマ v1.0（既存 6 種 `SweepRibbon`, `ImpactBurst`, `GuardSpark`, `GuardBarrier`, `CastCircle`, `GroundShockwave` ＋ Phase 2 新 4 種 `ThrustLine`, `LimbSmear`, `ArrowTrail`, `DrawGather`）と **全 6 職種**（片手剣 `swordsman_v2`・両手槍 `spearman_v2`・片手斧 `axe_1h_v2`・武闘家 `martial_artist_v3`・弓使い `archer_v2`・魔導士 `mage_v2`）仕様。未知 `schema_version` やファイル欠落時は無 VFX 静的フォールバックを返します。
- `vfx_gate.py`: V0（構造・`k/70m` 量子化・NaN/Inf ゼロ）/ V1（スイープ幾何 `jump_ratio <= 4.0`）/ V3（時間窓同期）/ V5（`DC <= 8`, `cubes <= 3000`, `char_occlusion_ratio <= 0.35`, `spurious_vfx_ink_px == 0`）の品質ゲート。
- `budget_scan.py`: `vfx_poc0.exe --batch` によるクリップ全アクティブフレームのピーク予算走査（`peak_cubes`, `peak_draw_calls`, `peak_char_occlusion_ratio`, `p95_frame_ms`, `all_frames_pass_v5`）。
- `vfx_qd.py`: `research.r11_qd.qd.archive.GridArchive` を再利用した 2D MAP-Elites VFX 形状探索（BD1: `char_occlusion_ratio` × BD2: `vfx_screen_coverage`、代表 3 案 `cleanest` / `balanced` / `dynamic` 出力・自動台帳記録）。
- `vfx_audit_pack.py`: 厳密 3 層分離（`blind/`・`evidence/`・`private/`）による VFX 版ブラインド監査パック生成と `verify_blind_isolation` リーク検査。
- `vfx_ledger.py`: `runs/vfx_<job>/attempt_XXXX/` への不変追記台帳（`meta.json` 最後確定・ローカル絶対パス非保存・SHA-256 記録）と決定論失敗蒸留（`vfx_priors.json`）。
- `__main__.py`: CLI（`list-clips`, `extract-sweep`, `validate-spec`, `gate`, `ledger-record`, `ledger-distill`, `budget-scan`, `vfx-qd`, `vfx-audit-pack`）。
- `sandbox/vfx_poc0.cpp` / `sandbox/build_sandbox.ps1`: C++17 + raylib 5.5 隔離 VFX サンドボックス（`--batch <jobs.jsonl>` 高速連続処理・全 10 イベント種別・`vfx_screen_coverage` 計測対応）。
- `tests/test_combat_vfx.py`: 全 6 職種仕様・素手/弓スイープ・新 4 種別スキーマ・V0〜V5 ゲート・台帳不変性・`budget_scan`・`vfx_qd`・`vfx_audit_pack` リーク防止の回帰テスト。

## CLI 例

```powershell
# サンドボックスを PoC-2 出力先へビルド
powershell -ExecutionPolicy Bypass -File research/combat_vfx/sandbox/build_sandbox.ps1 --out-dir outputs/combat_vfx_poc2/build

# クリップ一覧・96Hz スイープ抽出（素手職は --bone auto / Hand_R / Foot_R 対応）
.venv/Scripts/python.exe -m research.combat_vfx list-clips --glb outputs/combat_vfx_poc2/inputs/voxel_base3h_martial_artist_v3.glb
.venv/Scripts/python.exe -m research.combat_vfx extract-sweep --glb outputs/combat_vfx_poc2/inputs/voxel_base3h_martial_artist_v3.glb --clip Martial_Punch --bone auto --out outputs/combat_vfx_poc2/sweeps/martial_punch.sweep.json

# 全フレーム自動ピーク予算走査
.venv/Scripts/python.exe -m research.combat_vfx budget-scan --glb outputs/combat_vfx_poc2/inputs/voxel_base3h_swordsman_v2.glb --sweep outputs/combat_vfx_poc2/sweeps/swordsman__Sword_Slash_01.sweep.json --spec research/combat_vfx/specs/swordsman_v2.vfx.json --out outputs/combat_vfx_poc2/budget_scans/swordsman.json

# R11 QD VFX 形状探索
.venv/Scripts/python.exe -m research.combat_vfx vfx-qd --glb outputs/combat_vfx_poc2/inputs/voxel_base3h_swordsman_v2.glb --sweep outputs/combat_vfx_poc2/sweeps/swordsman__Sword_Slash_01.sweep.json --spec research/combat_vfx/specs/swordsman_v2.vfx.json --clip Sword_Slash_01 --frame 10.0 --out-dir outputs/combat_vfx_poc2/qd_swordsman

# 3 層ブラインド監査パック生成
.venv/Scripts/python.exe -m research.combat_vfx vfx-audit-pack --pairs-json pairs.json --out-dir outputs/combat_vfx_poc2/vfx_review_pack
```

## テスト

```powershell
.venv/Scripts/pytest.exe research/combat_vfx/tests -q
```
