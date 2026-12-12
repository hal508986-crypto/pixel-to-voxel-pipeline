# Codex向け：納品パック受入監査テンプレート

今回の目的は添付ZIPの監査とステージングです。ユーザーが明示しない限り正式採用、Git commit、Pushを行いません。元ZIPのSHA-256を記録し、凍結保管します。作業前に `git status` を確認し、既存未コミット変更を保持します。

## 読むもの

- `AGENTS.md`
- `docs/research/masspack-m1/asset_pack_spec.md`
- `intake_pipeline.md`、`ab_evaluation_guide.md`
- `docs/research/p3-crowd/knowledge_index.json`
- `research/p3_crowd`の合成・乱数・監査コード
- 納品ZIPのREADME、manifest、schema、各spec、コード、report

## 受入順

1. `cli inspect`とSHA-256、安全性を確認する。
2. `cli validate`でmanifest、schema、素体/骨格/animation/palette revision、ID競合を確認する。
3. 素材固有コードと共通生成コードを静的監査する。未レビューZIPコードを実行しない。
4. `cli stage`で隔離する。同一ZIP二回受入の冪等性を確認する。
5. `.spec.json`から指定素材・カテゴリ・パックをローカル許可済み生成器で再生成する。
6. Python/C++メッシュ比較、glTF Validator、モーション監査とカメラ比較を行う。
7. Web stagingで視覚確認し、レビュー結果・未検証ペアを保存する。
8. 不合格と未実施を明記した監査レポートを作る。

レビューで確認された採用候補のみ、ユーザーの明示操作後に `cli approve` します。`rollback`で戻せることと前のcatalog revisionが残ることを確認します。素材追加によって旧定義やP2素材を削除しません。報告は測定値、推定値、未検証を分け、スクリーンショットとbenchデータが存在する場合のみ実測として扱います。
