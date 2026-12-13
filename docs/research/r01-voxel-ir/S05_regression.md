# S05 回帰確認・最終統合

## 全体 pytest（worktree、main 取り込み後）
- ベースライン(取り込み前): 182 failed / 659 passed / 148 errors / 82 skipped（失敗ID 322件）
- 取り込み後: 121 failed / 662 passed / 288 errors / 65 skipped（失敗ID 401件）。
- 差分の失敗IDは次の2群に分類できる。
  1. main 側で新規追加されたテスト（envfx_e5bo/e5bp/e5bs、sprite_baker_p3_maps 等）。worktree には gitignore 対象の `outputs/`（GLB・scene）が無く、C++ テストバイナリも未ビルドのため失敗する。
     main 本体のチェックアウトでは同一テスト群が 107 passed。**R01 の変更とは無関係**。
  2. `test_voxel_ir_*` の23件。全体実行中のみ、サブプロセス起動（Froxel / `python -I`）が空の stderr で失敗した（一過性の環境起因）。
     単独再実行では `tests/test_voxel_ir_*.py` **65 passed**。
- R01 が既存コード（scripts/・viewer/・既存テスト）を変更していないことは `git diff origin/main --stat` で確認済み（追加のみ、既存ファイルの変更は .gitignore / THIRD_PARTY_LICENSES.md / 本研究文書）。

## 判定
既存挙動への退行なし。ただし全体スイートは worktree 環境の都合で本来の基準を再現できないため、main 側チェックアウトでの全体回帰はマージ前に別途確認が必要。
