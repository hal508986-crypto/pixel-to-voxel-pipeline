# P2.1 研究レポート：外部レビュー指摘事項の追補修正と再現性・監査精度の厳格化

- **対象フェーズ**: Phase 2.1（P2 追補修正フェーズ）
- **継承ベースライン**: `character_creator_p1`（凍結）、`character_creator_p2`（凍結）
- **参照リポジトリ**: `https://github.com/hal508986-crypto/pixel-to-voxel-pipeline`
- **参照 Commit SHA**: `73bfb56c720c8cfdc70d94117c4d15a9890fb561`
- **参照 Tree SHA**: `ab0d8f508cca86316e00ebf30791e0cfdb66000c`
- **P2.1 スタンドアロン成果物**: `p2_1/`（および `character_creator_p3/` 全体に統合）

---

## 1. 目的と外部レビュー指摘のソースコード検証

P2 の外部レビューで指摘された 5 項目について、`character_creator_p2` の実コードと実測データから事実関係を確認し、すべてを回帰テスト付きで修正した。

| 指摘番号 | 対象モジュール | P2 実装の事実確認結果 | P2.1 での対応 |
|---|---|---|---|
| **2.1** | `scripts/validate.py` (`fast_audit_composed_character`) | **事実確認：真**。全ボーンペア中の最大重複数を持つ 1 ペアにのみそのペアの閾値を適用しており、閾値の低い別ペアの超過（偽陰性）を見逃す構造だった。また `_COLLISION_PAIRS` と関数内 `check_pairs` に差異があり、コメント上のセル解像度記述も `70 vox/m`（1 vox 量子化）と不整合があった。 | ペア別独立評価 `evaluate_pair_overlaps()` を実装。`max_raw_overlap` と `worst_violation_excess` を分離記録。監査ペア定義を本家 `audit_animation.py` の `adjacent_depth = 2`（骨格グラフ距離 `> 2`）に完全統一（12 ペア）。偽陰性検出のユニットテストを追加。 |
| **2.2** | `scripts/generate_npcs.py`, `viewer/app.js` | **事実確認：真**。Python 側が `random.Random`（Mersenne Twister）、JS 側が `Math.sin` 系の簡易疑似乱数でアルゴリズムが不一致であり、同一シードから別キャラクターが生成されていた。 | 言語非依存仕様（**PCG32** `XSH-RR` + 整数重み累積抽選 + ASCII キー昇順 + 最大 20 回リトライ＆決定論的フォールバック）を策定。Python / JS / C++ の 3 言語で **1,000 / 1,000 シード完全一致**（競合リトライ発生 51 ケース含む）を実証。 |
| **2.3** | `scripts/generate_npcs.py`, `manifest.json` | **事実確認：真**。P2 では `catalog_revision` が静的文字列であり、パーツ造形・パレット・NPC ルールの変更を検知できなかった。 | 正規化セマンティック JSON＋ソート済み非圧縮 NPZ 配列の SHA-256 に基づくコンテンツベース版管理 `scripts/core/revision.py` を実装し、8 種の revision 識別子へ分離。 |
| **2.4** | `scripts/validate.py` 他 | **事実確認：真**。検証スクリプト内に旧作業環境の絶対パスが残存しており、また外部ツール欠如時のステータス分類が厳格でなかった。 | 全ハードコードパスを除去し、相対パス／環境変数／CLI 引数へ統一。外部ツール不在時は `status: "not_executed_missing_tool", pass: false` を返す厳格判定へ変更。 |
| **2.5** | P2 描画負荷試算 | **事実確認：真**。P2 の GLB（`outputs/glb/preset_*.glb` 等）は 1 キャラクターあたり `meshes=1, primitives=15, materials=1`（非 Root 15 ボーン別プリミティブ）で構成されており、未統合描画時の API ドローコールは 10 / 50 / 100 体で `10 / 50 / 100` ではなく **`150 / 750 / 1,500`** が正しい。 | 実 GLB バイナリのプリミティブ数を全件計測し、素朴描画時の実ドローコール数（15 × N）および `viewer_parts/*.glb` の実プリミティブ数を訂正記録。P3 の R0〜R4 設計基準へ反映。 |

---

## 2. 2.1 高速衝突監査器の修正と本家 `audit_animation.py` との整合発見

### 2.1 ペア別独立判定と偽陰性回帰テスト
`scripts/validate.py` に `evaluate_pair_overlaps()` を新設し、以下を機械可読 JSON として出力するよう修正した。
- 各ボーンペアの独立した最大重複セル数（`per_pair_max_overlap`）と許容閾値（`per_pair_limit`）
- 超過量（`excess = max_overlap - limit`）およびクリップ／フレーム単位の違反詳細（`violations`）
- 生の最大重複数ペア（`max_raw_overlap`）と最も重大な違反ペア（`worst_violation`）の明確な区別

回帰テスト `tests/python/test_p2_1_regressions.py` にて、外部レビュー指摘の典型ケース（`Pelvis|Forearm_L: 17 <= 18` かつ `Head|Hand_L: 10 > 8`）を与え、従来の最大値単一評価では見逃されていた違反（`excess = +2`）が確実に `FAIL` 検出されることを実証した。

### 2.2 重要な発見：監査対象ペアと骨格グラフ距離（`adjacent_depth = 2`）
修正過程で、`_COLLISION_PAIRS` に含まれていた `Thigh_L|Thigh_R` および `Forearm_L/R|Spine` を高速監査に含めたところ、本家 `audit_animation.py` では全 6 プリセットが 0 警告で通過するにもかかわらず、P1 972 通りのうち 648 通りが `Thigh_L|Thigh_R`（超過 40〜53 セル）で失敗する事象が発生した。

本家リポジトリ `scripts/audit_animation.py`（256 行目・317 行目）を精査した結果、本家の正式仕様は **`adjacent_depth = 2`**（骨格ツリー上のグラフ距離が 2 以下のペアは近接関節として除外し、距離 `> 2` のペアのみを自己衝突監査対象とする）であり、`Thigh_L — Pelvis — Thigh_R`（距離 2）および `Forearm_L — UpperArm_L — Spine`（距離 2）は仕様上除外対象であることが判明した。

これに基づき、`AUDIT_COLLISION_PAIRS` を骨格距離 `> 2` の **12 ペア**に正式統一し、量子化スケール記述も実装値 `70.0 vox/m`（1 vox セル）へ整合させた。この知見は `docs/collision_audit_guideline.md` に記録している。

---

## 3. 2.2 決定論的乱数仕様（PCG32）と多言語完全一致検証

言語・標準ライブラリ差による再現性崩壊を防ぐため、以下の仕様を策定した（詳細：`docs/deterministic_rng_spec.md`）。

- **PRNG**: PCG32（`XSH-RR`、`multiplier = 6364136223846793005ULL`、`inc = (stream << 1) | 1`）
- **重み付き抽選**: 浮動小数点演算を一切使用せず、重みを整数化（`scale = 10000`）して 64-bit 累積和と `next_bounded(total_weight)` で抽選
- **キー順序**: JSON オブジェクトのキーは常に ASCII 昇順ソート
- **競合回避**: `incompatible_assets` 違反時は最大 20 回リトライし、収束しない場合は決定論的フォールバックで競合パーツを解除

1,000 シード（自動職種抽選 900 件＋明示職種指定 100 件、競合リトライ発生 51 件を含む）のゴールデンベクタ `tests/golden_vectors/npc_rng_1000.json` によるクロス言語検証結果は以下のとおりである。

| 言語実装 | テストコマンド | 一致件数 | 競合リトライ一致 | 結果 |
|---|---|---:|---:|---|
| Python（基準） | `scripts/generate_npcs.py` | 1,000 / 1,000 | 51 / 51 | PASS |
| JavaScript (ESM) | `node tests/javascript/test_rng_1000.mjs` | 1,000 / 1,000 | 51 / 51 | PASS |
| C++17 (Release `-O3`) | `./build/test_p3_runtime .` | 1,000 / 1,000 | 51 / 51 | PASS |

---

## 4. 2.3 コンテンツベース Revision 分離（8 識別子）

`scripts/core/revision.py` により、ファイルタイムスタンプやパス文字列に依存せず、正規化済みセマンティック JSON とソート済み非圧縮 NPZ 配列の SHA-256 から決定論的に算出される 8 識別子へ分離した。

| 識別子 | P2.1 / P3 実測値 | 意味・責務 |
|---|---|---|
| `base_revision` | `73bfb56c720c8cfdc70d94117c4d15a9890fb561` | 参照素体リポジトリ Commit SHA |
| `skeleton_revision` | `e03aac451126acf0` | 16 ボーン骨格 JSON 内容ハッシュ |
| `animation_revision` | `65ac6820a32c203a` | 正式 4 クリップ JSON 内容ハッシュ |
| `catalog_revision` | `7141710130df4db3` | 全 24 モジュラーパーツ NPZ＋メタデータ内容ハッシュ |
| `palette_revision` | `b789983ee3767a32` | `configs/palette.json` 内容ハッシュ |
| `npc_rules_revision` | `ba9078b0e00b098d` | `npc_profiles.json`＋`color_harmonies.json` 内容ハッシュ |
| `generator_version` | `npc_gen_p2.1.0_pcg32` | 決定論的生成アルゴリズム版 |
| `binary_format_version` | `vxbin_v1.0` | P3 ランタイム独自バイナリ形式版 |

---

## 5. 2.4 移植性修正と 2.5 描画負荷試算の訂正

### 5.1 移植性と厳格ステータス判定
- 全スクリプトから `/working_dir/...` 等の絶対パスを完全撤去し、プロジェクトルート相対パスまたは引数解決に統一した。
- Khronos glTF Validator や本家 `audit_animation.py` 等の外部ツールが存在しない環境では、暗黙の `pass` ではなく `status: "not_executed_missing_tool", pass: false` を返し、`tests/python/test_p2_1_regressions.py` でこれを検証した。

### 5.2 GLB プリミティブ数実測に基づくドローコール試算の訂正
P2 で生成したベイク済み GLB（`baseline_ref.glb` および `preset_*.glb`）を実測した結果、全ファイルが **`meshes = 1, primitives = 15, materials = 1`**（非 Root 15 ボーンごとに 1 プリミティブ）であった。したがって、素朴な個別描画（P3 の `R0`）における 1 フレームあたりの API ドローコール数は以下が正しい。

| NPC 数 | P2 誤試算（1 char = 1 DC 仮定） | **P2.1 訂正実測値（15 primitives / GLB）** |
|---:|---:|---:|
| 10 体 | 10 | **150** |
| 50 体 | 50 | **750** |
| 100 体 | 100 | **1,500** |
| 500 体 | 500 | **7,500** |
| 1,000 体 | 1,000 | **15,000** |

また `viewer_parts/*.glb` 側の実プリミティブ数は `base_skin: 15`、`upper_tunic / upper_merchant_vest: 6`、`lower_trousers / lower_work_pants: 5`、`feet_boots / upper_artisan_apron / upper_villager_shirt: 4`、`upper_cuirass / lower_shorts: 3`、`feet_shoes / feet_villager_shoes: 2`、その他 `1` であり、パーツ別 GLB をそのまま重ね描画した場合はさらにドローコールが増大する。

---

## 6. P2.1 再検証結果サマリー（`reports/validation_p2_1.json`）

| 検証項目 | 結果 | 内訳 |
|---|---|---|
| **総合判定 (`overall_pass`)** | **PASS (`true`)** | 全必須項目通過 |
| **回帰テスト (`test_p2_1_regressions.py`)** | **4 / 4 PASS** | 衝突偽陰性、コンテンツハッシュ変化、ツール不在時 FAIL、GLB プリミティブ数 |
| **パーツ＆GLB 検証** | **24 / 24 パーツ, 32 / 32 GLB PASS** | Khronos glTF Validator 全件 `0 errors / 0 warnings` |
| **P1 972 通り互換性** | **PASS (`failed = 0`)** | 直接検証 `324`、同値類保証 `648`、未検証 `0` |
| **P2 拡張監査（全 20,160 通り中）** | **PASS (`failed = 0`)** | 直接検証 `333`、同値類保証 `1,332`（論理カバー `1,665`）、定義済み非互換 `960`、**未検証 `17,535`**（明示維持） |
| **本家 `audit_animation.py` 6 プリセット直接検証** | **6 / 6 PASS** | 全クリップ・全プリセットで自己衝突エラー 0 |
| **NPC 100 人生成（PCG32）** | **PASS** | パーツ組合せ重複なし `99 / 100`、色含む完全ユニーク `100 / 100`、無効組合せ `0`、競合回避リトライ `5` 回 |
