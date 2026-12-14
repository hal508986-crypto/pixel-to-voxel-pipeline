# 3 頭身素体騎乗用デフォルメ軍馬アセット（`research/mount_horse/`）

正式 3 頭身素体 `voxel_base3h_ref`（`70.0 vox/m`・全高 `1.60 m`・脚長 `34 vox`）に最適化されたデフォルメ軍馬（鹿毛 `bay` / 白毛 `white`）の隔離研究モジュールです。

## 設計の要点
- **密度ティア統一**: `70.0 vox/m` 固定（`voxel_base3h_ref` と Mixel ゼロ整合）。
- **鞍くびれ設計**: 胸・臀部幅 `36 vox` に対して鞍座面を幅 `24 vox`（座面 `z=56 vox = 0.80 m`）へくびれさせ、3 頭身の短い脚でも馬腹を貫通せず鐙へ自然に着地する構造。
- **20 ボーン剛体リグ＋ソケット**: `Root → Pelvis → Spine → Neck → Head`、4 脚×3 節、2 節尻尾に加え、`Spine` 配下に騎乗用ボーン **`Rider_Seat`**（`[48, 69, 62]`）を配置。
- **同期 4 モーション（24fps）**: `Idle`（48f loop）・`Walk`（24f loop・4 拍子常歩）・`Gallop`（16f loop・滞空期あり）・`Jump`（28f one-shot・前脚跳ね上げ跳躍）。

## 生成コマンド
```powershell
.venv/Scripts/python.exe research/mount_horse/build_warhorse.py --out-dir outputs/mount_horse_base3h --coat both
```
出力物:
- `voxel_mount_horse_{bay,white}.glb`（馬単体リグ）
- `voxel_mount_horse_{bay,white}_mounted.glb`（`voxel_base3h_ref` 騎乗同期検証版）
- `voxel_mount_horse_skeleton.json`（20 ボーン＋`Rider_Seat / Stirrup / Rein` ソケット定義）

## 自動テスト
```powershell
.venv/Scripts/pytest.exe research/mount_horse/tests -q
```
