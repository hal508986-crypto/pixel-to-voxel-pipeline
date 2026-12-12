# R01-S00 — 研究再現・現行 main 差分・採否条件（監査記録）

- 実施: 2026-12-13 / 実装担当
- 研究基準 SHA: `6aecfcbd43cee0aaa90e8e72d576753023acba22`（履歴として固定）
- 実装基準 SHA: `dd571749b1a6827ee16117d22bb988170b654d28`（実装開始時の `main`。差分は 2 コミット: base3h 戦闘研究公開、Masspack M1.1 ＋ P3 パレット同値検査）
- 原資料（最終報告書・PoC・実験コード・生成アセット）は管理者保管の非公開資料。本リポジトリには出典を伏せたうえで、再現に必要な最小コードのみ **自前テスト付きで再実装** して収録する。

## 1. 再現で分かったこと

| 項目 | 結果 | 実装への影響 |
| --- | --- | --- |
| PoC テスト 9 件 | **そのままは再現不可**: 入力が `outputs/<番号>_*/` の固定レイアウト前提、`manifold3d` 未導入で import 失敗 | PoC のテストは流用せず、同じ主張を検証する自前テストを `tests/test_voxel_ir_*.py` に新設 |
| C++ バックエンド | PoC は `g++ -fPIC -fopenmp` → `.so` 前提。この PC には g++ がなく **MSVC のみ**（既存 `viewer/build.ps1` と同じ vswhere/vcvars64 経路） | S03 は `cl /O2 /std:c++17 /openmp /LD` の DLL ビルドに移植。「ビット一致」「12.4 倍」は Linux 値であり Windows 実測まで主張しない |
| Khronos 検証 | main には `external/gltf-validator` と `inspect_glb_deep()` がある | S02 の出力は既存 `inspect_glb_deep()` を必ず通す |
| `manifold3d` | 未導入。smooth_union 非対応で占有一致度が低い（報告値 IoU 0.95） | **依存に入れない**（必須でない）。研究記録のみ |
| Fidget | rustc 不在で未実測（報告どおり） | 未検証のまま。採用対象外 |
| IR バージョン | 報告書は v1.1 だが同梱スキーマは `ir_version: const "1.0"` | スキーマを `1.0`/`1.1` 両受理に修正 |

## 2. PoC コード監査で見つけた欠陥（S01 で修正済み・テストで固定）

1. **mirror が `translate` 付きノードで左右対を作らない**: PoC は自ノードの `translate` 後に折り返すため、`transform.translate` を持つ `mirror` ノード（研究の armor・golem・slime・wyvern の IR の大半）は片側のみ生成され、ボーン左右入替も半分に誤適用される。研究報告の A/B 数値（特に armor・golem）は、この欠陥の影響を受けている可能性があり、**S04 の A/B は修正後の評価器で取り直す**。→ 親空間で先に折り返す仕様に修正。
2. **式評価に資源上限がない**: `9 ** 9 ** 9` 等で CPU/メモリを枯渇でき、文字列定数・ゼロ除算・非有限値も素通り。→ 式長 512・AST 深さ 32・指数 ≤ 64・結果の有限性/絶対値上限を追加。
3. **アンカー解決が実エラーを「循環」と誤報**: 任意の式エラーを握りつぶして再試行していた。→ 未解決参照のみ再試行し、実エラーは伝播。
4. **パラメータの範囲・未知キー検査がない**: `min`/`max` を無視、未知の上書きキーを黙殺。→ 範囲違反と未知キーをエラー化。
5. **格子サイズ・ノード数・入れ子・array 回数の上限がない**: → `MAX_GRID_CELLS`（8M）等を追加。
6. **custom_op 引数の評価が全例外を握りつぶす**: → 素の識別子のみリテラル扱い、式エラーは伝播。
7. **同梱 custom_op はアセット専用の手書き Python**（slime 顔・樹木・wyvern 翼膜）。JSON から呼べるだけで、IR の宣言的な利点（編集耐性）は得られない。→ S04 で「汎用化できるもの」だけ検討し、専用ロジックは既存 Python 側に残す。

## 3. 現行 main との整合

- 座標系: IR は Y-up/+Z 前、既存 `scripts/vox_io.py` は Z-up/-Y 前（Froxel 規約）。変換は S02 で明示的に行い、往復テストで固定する。
- 既存のビルダー出力は「uint8 パレット index の 3D 配列 → `vox_io.write_vox` → Froxel `export_mesh`」。IR 出力も **この既存経路へ合流** させる（PoC の独自 GLB 書き出しは主経路にしない）。
- 武器の比較基準: PR #8（武器 7 種＋剣 4 本）は未マージで main に存在しない。武器 A/B は main にある `voxel_base3h_ref` / 片手剣士 v1 の `Weapon_R` 系と、main にあるプロップ系ビルダーを基準にする。建築は `procedural_building.py` / `procedural_castle.py`、プロップは `procedural_props.py`、スライムは `procedural_slime.py`。
- 追加依存: `jsonschema`（MIT）、`scipy`（BSD-3-Clause）。いずれも開発環境の venv に既存だが `requirements.txt` には無かったため、`voxel_ir` 用の任意依存として明記する（既存ビルダーは影響を受けない）。

## 4. 既存テストのベースライン（変更前・この worktree）

`pytest tests -q`（約 115 秒）: **659 passed / 182 failed / 148 errors / 82 skipped**。
失敗・エラーの大半は、git 管理外の生成物（`viewer/build/*.exe`、`outputs/`）が新規 worktree に無いことによる `FileNotFoundError`（スプライト/HD-2D/EnvFX 系）。R01 は既存ファイルを変更しないため、回帰判定は「変更前後で失敗集合が増えないこと」で行う（最終スライスで再実行して比較）。

## 5. 採否条件（初期。S04 の実測で調整）

| 技術 | 採用条件 | 不採用時 |
| --- | --- | --- |
| Voxel IR + NumPy 参照 | 小規模サンプルが決定論的に再現し、既存 Khronos/rigid 品質ゲートを通る | 研究記録のみ |
| C++17/OpenMP | MSVC で NumPy と占有・色・ボーンが一致し、**同条件で有意に高速**。未対応演算は NumPy にフォールバック | 任意機能のまま既定にしない |
| Hybrid custom_op | 汎用化でき、宣言的編集の利点が残る | 既存 Python を維持 |
| 実資産置換 | 4 方向シルエット IoU ≥ 0.80（武器・建築）、編集 ROI 外差分 < 0.5%、目視で既存品質同等 | **既存方式を維持**（防具・複雑モンスターは置換しない） |
