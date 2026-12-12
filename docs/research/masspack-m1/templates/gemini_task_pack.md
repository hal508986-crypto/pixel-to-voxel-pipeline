# Gemini Task用：量産素材パック納品テンプレート

あなたは`pixel-to-voxel-pipeline`のモジュラー型ボクセルキャラクター素材を追加する担当です。最初に `AGENTS.md`、`docs/research/masspack-m1/asset_pack_spec.md`、`intake_pipeline.md`、`ab_evaluation_guide.md`、`research/p3_crowd/README.md`、正式素体仕様を読み、記載された現在のrevisionを確認してください。

## 固定仕様

- 正式素体: `voxel_base3h_ref`
- 16ボーン、正式クリップ `Idle / Walk / Dash / Jump`
- 256×1共通パレット、`vxbin_v1.0`
- Python / JavaScript / C++ PCG32契約と既存の装備互換規則は変更しない
- 既存asset IDを再利用しない。予約されたパック名前空間`<pack_id>`を付ける

## 作業内容

1. 既存カタログを確認し、対象slotと既存ID範囲を記録する。
2. 指定する新素材だけを生成する。旧素材を複製・置換しない。
3. 各素材の `.spec.json` を生成の正本にし、生成コードを素材定義から分離する。
4. 生成パラメータ、compose mode/priority、所属bone、座標space、hide mask、palette/material ID、互換性を明記する。
5. manifestへ含有ファイルの相対パス・サイズ・SHA-256を列挙する。
6. 正式合成器のGLB、A/B比較、縮小画像、レポートを出す。
7. README / handoff / reportに再現コマンド、測定環境、失敗・未検証条件を記録する。

納品ZIPは `docs/research/masspack-m1/asset_pack_spec.md` の構造に従います。共通基盤全体や正式バイナリを複製しません。ZIP内コードは自動実行されないため、生成器は共通API契約に従い、レビュー可能な小さなモジュールにします。

## 評価方式

依頼時に「パック段階A/B」か「個別素材反復改善」かを明記してください。前者はカテゴリ代表の比較であり、全素材を保証しません。後者は対象ID、前revision、変更パラメータ、新revisionの差を必ず残します。視覚評価は採用の自動化ではありません。

提出時に、追加ID/slot一覧、既存ID非変更の根拠、A/B設定、機械検証結果、動的監査範囲、全組合せのうち未検証の部分、生成コマンド、ZIP SHA-256をまとめてください。絶対パス、ユーザー固有設定、tokenを含めないでください。
