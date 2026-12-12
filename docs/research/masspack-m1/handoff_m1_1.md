# M1.1 引き継ぎ

## 正本

- 素材specと再生成器: `research/masspack_m1/`
- Python/C++合成・乱数・animation audit: `research/p3_crowd/` と `scripts/audit_animation.py`
- Web/API/CLI: `tools/character_creator/`
- 統合ローカルカタログ: `assets/character_creator/catalog/`（`.gitignore` 対象のため再生成・配置方法を利用者環境で確認）
- 受入規格と運用: このディレクトリ内の `asset_pack_spec.md`、`intake_pipeline.md`、`web_viewer_operations.md`
- 素材別レビュー結果: `outputs/character_creator/reviews.json`

## 現在のM1状態

M1はP2の既存24素材を保持し、新規76素材を加えた100素材のローカルカタログへ統合済みです。結果は `docs/research/masspack-m1/research_report_m1_1.md` と `knowledge_index.json` を参照してください。Webレビューの `review_state` は未確認のまま保持し、機械統合済み状態と人手の視覚確認を区別します。M1 ZIPの再stageは同一SHAとして重複登録を抑止します。

検証時はtailnet内限定でHTTPSのhealth APIが200を返しました。接続先の確認手順は `web_viewer_operations.md` にあります。スマートフォンとの疎通は確認済みですが、Safari実機確認は残っています。

## 次に進めること

1. 起動中サービスは `status.ps1`、停止・再起動は `stop.ps1` / `start.ps1` で確認する。
2. ブラウザの「接続する」でローカルアクセスキーを入力し、ステージング素材、職業、色、Idle/Walk/Dash/Jumpを人手で確認する。
3. iPhone Safariで利用環境のServe URL、アクセス制限、3D操作、レビュー保存を実機確認する。
4. 7つの素材固有warningを確認し、素体基準errorと分けたうえで、必要な形状調整を素材spec/generatorへ反映する。
5. C++ runtimeにM1の100素材manifestを一括でロードする試験を追加する。現在のPython/C++ mesh parity 6件はP3基準presetのみ。
6. M1.1で未実装と記録した機能（比較用LOD UI、screen-size LOD hysteresis、Web上の同期処理改善、配布用Windows Release bundle）を別スライスで完了する。

生成器の新規カテゴリ追加は、ローカルAPIと安全レビューを先に実装する。受領ZIPだけで arbitrary code を実行できるように変更しない。正式採用操作はユーザーがレビューを終えた後だけ行う。Pushは別途明示許可が必要です。
