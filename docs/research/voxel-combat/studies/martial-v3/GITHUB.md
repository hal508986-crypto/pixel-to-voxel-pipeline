# GitHub保存用パック: 武闘家 v3

## 目的と対応関係

隣接原本 `voxel_base3h_martial_artist_astra_independent` から、採用アニメーションの再生成コード、定義、判断記録、機械可読の監査結果を保存する。原本は変更せず、画像・生成バイナリを含めない軽量テキスト構成。`SOURCE_INDEX.json` は収録ファイルの原本相対パス・原本SHA-256・パック内SHA-256・サイズを記録し、`SOURCE_SHA256SUMS.txt` は現在のパック内ハッシュ一覧。

原本 `README.md` と `REPORT.md` の相対リンクは、原本を展開したディレクトリ構成を指す。ここに収録していないGLB・動画・HTML等へのリンクはこのパック内では解決しない。原本展開時の参照先として読んでください。

## 主要ファイル

- `REPORT.md`: 採用理由、技ごとの時系列、比較方法、検証限界。
- `README.md`: 元パックの再生成説明とデータ形式。
- `poses.py`, `revisions.py`, `motion.py`, `sequence.py`, `rig.py`: 原画、版差分、補間・リグ・GLB処理。
- `rebuild.py`, `audit.py`, `collision.py`, `raster.py`, `evidence.py`, `test_study.py`: 生成・監査・回帰検査。
- `data/final*.json`: 採用版の密キー、ポーズ、契約、Root定義。`data/runtime*.json` はC++互換版、`data/R4*.json` は採用直前の比較版。
- `configs/`: 正式素体の骨格・基本アニメーション定義。`input/build_voxel_base3h_ref.py` は公式素体ビルダー。
- `reviews/`: 各候補の監査JSONと投影CSV。

## 再生成と制約

定義とコードは収録しているが、原本READMEにある入力 `input/voxel_base3h_ref.glb` はGLB除外方針により含めていない。上流確認時点は `README.md` 記載のコミット。素体を別途再生成する場合は `input/build_voxel_base3h_ref.py` と `configs/` を使い、期待SHA-256 `1b5c7b4305480a4ded5e560e2b8f3a74f88b58aff3c6028421863d84140e9b05` を照合する。作業前に入力GLBを用意し、原本ではなくコピー上で `README.md` の手順を実行する。

共通の再生成・検証手順は [研究README](../../README.md) と [verify.py](../../verify.py) を参照。この共有手順で採用GLBの再生成が成功したことを親作業で確認済み。

この収録では採用版・比較版の密キーJSONも含め、すべての画像、生成GLB、動画、生成HTML、依存ロック・依存物を省いた。原画・実機画像の表示と職種別フォルダ単体でのGLB出力再現は含まれない。`data/*_poses.json`, `*_contract.json`, `*_root.json` は軽量なテキスト定義として残した。Three.jsライセンス表記は `input/THREE-LICENSE.txt` に同梱。

## 選別・検証

原本 `SHA256SUMS` との照合で不一致は0件。原本マニフェスト552件中61件を収録し、491件を省略。収録総量は約0.99 MiB。全画像・GLB・動画・HTML・密キーJSON・実行依存物を省略した。索引にはソースとパック内双方のSHA-256を記録。絶対パスを含むテキスト行は収録対象から検出されなかった。
