# research/combat_vfx — 3頭身ボクセル戦闘 VFX 隔離研究モジュール (PoC-0)

本家 `scripts/`・`viewer/`・`configs/` を変更せず、3頭身リグ付き GLB（70 vox/m・16 ボーン・2px 3D インク）向けの戦闘 VFX を検証するための隔離モジュールです。

## 構成

- `extract_sweep.py` / `__main__.py`: `research.combat_motion_core.glb_rig.RigGLB` を読み取り利用し、`Weapon_R` 実頂点から `base_local` / `tip_local` を自動同定して 96Hz スイープ JSON（`.sweep.json`）を抽出。
- `sandbox/vfx_poc0.cpp` / `sandbox/build_sandbox.ps1`: C++17 + raylib 5.5 隔離 VFX サンドボックス。`viewer/` の既存シェーダ（`voxel_lit.vs` / `voxel_instanced_static.vs` / `voxel_lit.fs` / `outline_post.fs`）を参照コピーし、`outputs/combat_vfx_poc0/build/vfx_poc0.exe` へ独立ビルドする。
- `tests/test_combat_vfx.py`: `extract_sweep` の決定論性・NaN/Inf ゼロ・先端/根元距離正・速度ゲート検出・3職種対応の回帰テスト。

## CLI 例

```powershell
.venv/Scripts/python.exe -m research.combat_vfx list-clips --glb outputs/combat_vfx_poc0/inputs/voxel_base3h_swordsman_v2.glb
.venv/Scripts/python.exe -m research.combat_vfx extract-sweep --glb outputs/combat_vfx_poc0/inputs/voxel_base3h_swordsman_v2.glb --clip Sword_Slash_01 --out outputs/combat_vfx_poc0/sweeps/sword_slash_01.sweep.json --hz 96
```

## テスト

```powershell
.venv/Scripts/pytest.exe research/combat_vfx/tests -q
```
