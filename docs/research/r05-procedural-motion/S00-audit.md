# R05 S00 — 現行 main 差分・既存資産・境界の監査

- 実装担当の監査日: 2026-12-13
- 研究基準 SHA: `6aecfcbd43cee0aaa90e8e72d576753023acba22`（固定）
- 調査・初期実装は研究基準 `6aecfcb` 系列で実施。`dd57174`（Masspack M1.1・キャラクリ）は後から `3861982` で取り込み、全テストを再実行した。`6aecfcb..main` で `scripts/` `configs/` の差分は無く（変更は `research/masspack_m1/` `tools/` `docs/`）、R05 が触る領域との衝突なし
- 研究資料は管理者保管（非公開）。本リポジトリには出典の要約だけを残し、リンク・識別子・生成バイナリは収録しない。

## 1. 研究値の扱い

研究報告の数値（IK 誤差、足滑り、ベイク削減率、決定論ハッシュ等）は **未再現の報告値**。再現はスライスごとに自前実装のテストで行い、各スライスの報告に結果を書く。
研究の PoC は `/working_dir/...` 固定パスと研究用プロキシ素体（箱メッシュ GLB 生成器）に依存しており、そのままは動かない。**PoC は移植元の参考であり、コードを丸ごと取り込まない**。
特に研究用 `VoxelRigGLBExporter`（箱メッシュ素体の書き出し）と種族プロキシ契約 JSON は、正式素体の置換になるため `scripts/motion/` へ持ち込まない。

## 2. 既存資産と再利用判断

| 既存 | 内容 | 判断 |
| --- | --- | --- |
| `scripts/gltf_rig_eval.py` | `load_rig` / `Rig` / `Clip` / `Channel`、FK（`pose_world`）、頂点スキニング、四元数ヘルパー、剛体ボクセル再構成 | **正本として再利用**。契約アダプタ・メトリクスはこの Rig を入力にする。四元数の独自実装は最小限（IK 内部のみ） |
| `scripts/anim_simplify.py` | レバー長重み付きの誤差上限付き疎キー化。端点・攻撃ピーク・極値保持 | **再利用**。PoC の RDP は二重実装になるので採用しない。ベイカーは密クリップを `Clip` に変換して `simplify_clip` に渡す |
| `scripts/patch_glb_animations.py` | `anim-edit-v1` / `anim-patch-v1` でメッシュ・スキン・IBM・サンプラーを無改変にしてアニメだけ差し替え、Khronos 検証まで実行 | **出力経路として再利用**。ベイカーは `anim-edit-v1` 文書を作るだけにし、独自の GLB ライターは持たない |
| `scripts/build_ibuki_v2.py::_leg_ik/_arm_ik`, `build_enemy_golem.py::ik_leg_keys` | キャラ固有の局所 IK（ビルダー内に埋め込み） | **置換しない・触らない**。共通 IK は新規の `scripts/motion/ik.py`。既存ビルダーの移行は S05 以降の任意事項 |
| `scripts/audit_animation.py` v1.5 | 上限チェック中心。静止バイアスの下限なし | **既定挙動を変更しない**。R05 の動作特有指標は `scripts/motion/metrics.py` に独立実装し、R06 側から任意に呼べる形にする |
| `scripts/humanoid_rig3h.py`, `configs/voxel_base3h_ref_animations.json` | 手動キーフレーム方式の正本 | **維持**。Idle/Walk/Dash/Jump は無改変（回帰テストで固定） |

## 3. 正式素体 `voxel_base3h_ref` の契約確認

- 16 ジョイント（Root, Pelvis, Spine, Head, 腕 L/R×3, 脚 L/R×3）。`Ponytail` / `Cape` / `Weapon_R` / `Offhand_L` は `optional_sockets`（JSON 上のピボット定義）のみで、**main の正式 GLB には骨として出力されない**（`build_voxel_base3h_ref.py` は `OPTIONAL_SOCKETS` をメタ情報に書くだけ）。
- 結論: main には複数節の髪・マント骨を持つ正式素体が存在しない。**`dd57174` 取り込み後に再確認済み**: Masspack M1.1 の髪・アクセサリは `Head` / `Spine` に剛体バインドされる静的パーツ（`Ponytail` / `Cape` ソケット基準）で、揺れ用の鎖ボーンは出力しない。S02 は (a) ソルバー単体＋合成フィクスチャ（テスト内で骨ノードを追加した GLB）で検証し、(b) 正式素体への適用は「対象骨が GLB に存在する場合のみ有効、無ければ明示エラー」とする。髪 PR #7（`bake_sway`）は未マージのため取り込まない。
- ジョイントのレスト回転: 全リポジトリの `outputs/**/*.glb` のうちリグ付き 368 本を走査し、レスト回転が恒等でないものは 8 本（旧 phase5/6 の実験 GLB、各 1 ノード）。正式素体は全ノード恒等。IK のチェーン→四元数変換は恒等レストを前提にするため、**非恒等レストは黙って誤角度を出さず例外にする**。
- 座標規約: ボクセル Z-up/-Y 前 → glTF Y-up/+Z 前。X 符号は保存されるため、膝曲げ = +X、肘曲げ = −X（AGENTS.md）。IK の回帰テストでこの符号を固定する。

## 4. 境界・競合

- **R06 (#12)**: 変更は `tests/verify_all_glbs.py`、`research/p3_crowd/scripts/validate.py`、docs のみ。R05 はこれらを変更しない。動作生成特有の指標（動的貫通増分・隣接剛体ギャップ・地形基準の接地・意図別静止バイアス）は R05 の `scripts/motion/metrics.py`、共通ゲート本体は R06。
- **髪 PR #7 / 武器 PR #8**: 未マージ。依存しない。マージ後に任意アダプタで接続する。
- **R01 / R11 / R10**: 未完成前提で、接続点（契約のレスト位置更新、パラメータ空間、地形高さ関数の注入）だけを設計に残す。

## 5. 合流ゲート（S04 / S05）

- `git ls-remote` で確認した時点で、モンスター素体研究に相当するブランチ・マージ済み成果は存在しない。
- よって **S04・S05 はブロック中**（延期ではなく前提未成立）。独立基盤（S01〜S03）の成果を保存し、PR は Draft を維持する。研究用プロキシは正式採用しない。

## 6. 環境メモ

- worktree には `.venv/` と `external/`（gitignore）が無い。`external` は main リポジトリへのディレクトリジャンクション、Python は main の `.venv` を使用する。
- 既存テストのベースライン（実装前）: `test_patch_glb_animations.py` `test_humanoid_base3h.py` `test_procedural_skeleton.py` `test_dragon_rig.py` → 54 passed / 30 skipped（スキップは worktree に `outputs/` が無いことによる）。
- 新規依存なし（numpy / pygltflib / pillow は `requirements.txt` 済み）。

## 7. 配置方針の注記

最新 main の AGENTS.md は「新規研究は `research/<snake_case>/`、本家 `scripts/` を直接改変しない」としている。本 PR は親 PR の計画（`scripts/motion/`）に従い **新規ファイルの追加のみ**で既存スクリプトは変更していないが、再利用基盤（`scripts/motion/` と `scripts/motion_eval.py`）を `research/` 配下へ移すかはレビューで判断してほしい（移す場合は import パスの置換のみ）。
