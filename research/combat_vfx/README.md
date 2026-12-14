# research/combat_vfx — 3頭身ボクセル戦闘 VFX 隔離研究モジュール (PoC-0 / PoC-1)

本家 `scripts/`・`viewer/`・`configs/` を変更せず、3頭身リグ付き GLB（70 vox/m・16 ボーン・2px 3D インク）向けの戦闘 VFX を検証するための隔離モジュールです。

## 構成

- `extract_sweep.py`: `research.combat_motion_core.glb_rig.RigGLB` を読み取り利用し、`Weapon_R` 実頂点から `base_local` / `tip_local` を自動同定して 96Hz スイープ JSON（`.sweep.json`）を抽出。
- `schema/vfx_schema_v1.json` / `spec.py` / `specs/*.vfx.json`: 宣言的 VFX スキーマ v1.0（`SweepRibbon`, `ImpactBurst`, `GuardSpark`, `GuardBarrier`, `CastCircle`, `GroundShockwave`）と 3 職種（片手剣・片手斧・魔導士）仕様。未知 `schema_version` やファイル欠落時は例外で落とさず `{"fallback": True, "warning": "VFX_UNKNOWN_SCHEMA_FALLBACK", "events": []}` の無 VFX 静的フォールバックを返します。
- `vfx_gate.py`: V0（構造・`k/70m` 量子化・NaN/Inf ゼロ）/ V1（スイープ幾何 `jump_ratio <= 4.0`）/ V3（時間窓同期）/ V5（`DC <= 8`, `cubes <= 3000`, `char_occlusion_ratio <= 0.35`, `spurious_vfx_ink_px == 0`）の品質ゲート。
- `vfx_ledger.py`: `runs/vfx_<job>/attempt_XXXX/` への不変追記台帳（`meta.json` 最後確定・ローカル絶対パス非保存・SHA-256 記録）と決定論失敗蒸留（`vfx_priors.json` + 人間レビュー待ち `gotcha_candidates`）。
- `__main__.py`: CLI（`list-clips`, `extract-sweep`, `validate-spec`, `gate`, `ledger-record`, `ledger-distill`）。
- `sandbox/vfx_poc0.cpp` / `sandbox/build_sandbox.ps1`: C++17 + raylib 5.5 隔離 VFX サンドボックス。`--out-dir` で出力先を指定し、`--spec` / `--clip-name` / `--tail-lod 0|1` / `--hitstop-real-t` に対応。
- `tests/test_combat_vfx.py`: スイープ抽出・3 職種仕様・未知版フォールバック・V0〜V5 ゲート正常/異常検出・台帳不変性＆蒸留決定論性の回帰テスト。

## CLI 例

```powershell
# サンドボックスを PoC-1 出力先へビルド
powershell -ExecutionPolicy Bypass -File research/combat_vfx/sandbox/build_sandbox.ps1 --out-dir outputs/combat_vfx_poc1/build

# クリップ一覧・96Hz スイープ抽出
.venv/Scripts/python.exe -m research.combat_vfx list-clips --glb outputs/combat_vfx_poc0/inputs/voxel_base3h_axe_1h_v2.glb
.venv/Scripts/python.exe -m research.combat_vfx extract-sweep --glb outputs/combat_vfx_poc0/inputs/voxel_base3h_axe_1h_v2.glb --clip Axe_Cleave --out outputs/combat_vfx_poc1/sweeps/axe_cleave.sweep.json --hz 96

# 宣言仕様の検証・V0-V5 品質ゲート
.venv/Scripts/python.exe -m research.combat_vfx validate-spec --spec research/combat_vfx/specs/axe_1h_v2.vfx.json
.venv/Scripts/python.exe -m research.combat_vfx gate --spec research/combat_vfx/specs/axe_1h_v2.vfx.json --sweep outputs/combat_vfx_poc1/sweeps/axe_cleave.sweep.json --metrics outputs/combat_vfx_poc1/renders/raw/axe_cleave_lod1.json

# 不変台帳への記録と失敗蒸留
.venv/Scripts/python.exe -m research.combat_vfx ledger-record --ledger outputs/combat_vfx_poc1/ledger --job axe_1h_v2 --spec research/combat_vfx/specs/axe_1h_v2.vfx.json --eval-json evals.json
.venv/Scripts/python.exe -m research.combat_vfx ledger-distill --ledger outputs/combat_vfx_poc1/ledger --out outputs/combat_vfx_poc1/ledger/vfx_priors.json
```

## テスト

```powershell
.venv/Scripts/pytest.exe research/combat_vfx/tests -q
```
