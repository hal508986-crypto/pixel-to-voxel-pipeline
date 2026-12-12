# ボクセルキャラクターの露出肌色ルール

## 目的

顔、首、腕、手、太腿、脛などの露出肌を清潔で読み取りやすく表示する。写実的な陰影や肌の微細な色差を目標にせず、髪や衣装の立体感は既存のAO表現で保つ。

## 合成時の規則

- 露出肌は共通マテリアル `MAT_SKIN = 1` とパレットカテゴリ `Skin` を使う。
- 既定の肌色は `palette.json` の `Skin.shade_mode = "flat"` と `flat_palette_index = 18` に従う。
- 肌のパレット選択には局所AO、法線シェード、素材bias、dither、乱数変調を使わない。
- パレット番号16〜19は基準肌色の同一RGBへ設定する。旧GLBが肌ランプの別番号を保持していても、まだらな色差を再表示しない。
- 固定色パレットで明示された目、眉、口、頬などの顔パーツはMAT_SKINと分離して維持する。
- 髪、布、革、金属は従来の4段階ランプと局所AOを維持する。

影色が必要な素材を将来追加するときは、カテゴリ共通の自動シェードへ戻さず、素材の形状に結びついた一段だけの明示的な影を別途評価する。影を入れる場合もベース色との差は弱く保ち、顔や露出部へ細かい点状パターンを追加しない。

## 実装箇所

- `research/p3_crowd/configs/palette.json`: 肌のフラットシェード指定と基準palette ID。
- `research/p3_crowd/scripts/core/palette.py`: Python合成と256×1パレット生成。
- `research/p3_crowd/runtime/include/asset_registry.hpp`: palette規則の読み込み。
- `research/p3_crowd/runtime/include/character_composer.hpp`: C++合成時に肌AO/bias量子化を無効化。
- `research/p3_crowd/runtime/include/palette_runtime.hpp`: C++配色変更時も肌色ランプを同じ基準色へ揃える。
- `tools/character_creator/app.py`: NPC定義に現在のpalette revisionを記録する。

## WebGL表示時の照明

GLBのパレットUVでは肌色が256×1テクスチャの16〜19番に対応する。paletteを単色化しただけでは、Three.js `MeshStandardMaterial` の面ごとの法線照明が顔へ細かい明暗を作ることを画面で確認した。このため `tools/character_creator/web/skin_flat_shader.mjs` は `map_fragment` 直後に肌paletteの色を保存し、通常の描画計算後にpalette色へ戻す。肌UVだけを対象とするので、衣装・髪・革などのAOと面照明はそのまま残る。

シェーダーは肌palette予約域の中心値を含む `u ∈ [16/256, 20/256)` を使う。GLBのpalette UV配置と共通paletteの256列を変更する場合は、範囲判定・単体テスト・画面確認を更新する。将来palette indexを再割り当てする場合は、正式素材だけでなく保存済みGLBとの互換性も確認する。

## 検証

合成回帰テストでは、肌のbiasを大きく振った入力でも露出肌palette IDが18だけであること、固定顔色が保持されること、衣装が通常のAOランプを使うことを確認する。正式素体とP2 24素材を含む36合成ケースについて、新しい肌方針専用の配列ハッシュ・palette合計をPython/C++で照合する。従来のP3ゴールデンは比較履歴として残す。Webシェーダー単体テストはpalette UVによる肌判定、色の取得・ライティング差し替え、キャッシュキー、想定外シェーダー構造の拒否を確認する。

視覚確認では正式カタログとステージングカタログを別々に表示し、Idle / Walk / Dash / Jumpで顔・腕・手・脚を確認する。PC 1280×800と393×852のスマートフォン相当viewportでスクリーンショットを保存する。`screenshots/skin_before_*.png` と `screenshots/skin_after_official_*.png` は修正前後の比較、`screenshots/skin_after_staged_*.png` はステージング素材の確認画像である。正式カタログは100素材のまま、ステージング画像だけに表示される `face_skin_review` は描画確認用の一時素材で、正式採用していない。viewportエミュレーションはSafari実機試験の代替ではない。
