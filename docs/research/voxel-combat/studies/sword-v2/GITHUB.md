# GitHub保存用パック: 片手剣士 v2

## 目的と対応関係

隣接原本 `voxel_base3h_swordsman_v2_astra_independent` から、採用アニメーション生成コード、最終定義、設計判断、監査記録を保存する。原本は変更せず、画像・生成バイナリを含めない軽量テキスト構成。`SOURCE_INDEX.json` は収録ファイルの原本相対パス・原本SHA-256・パック内SHA-256・サイズを記録し、`SOURCE_SHA256SUMS.txt` は現在のパック内ハッシュ一覧。

原本 `README.md` / `REPORT.md` / `PRINCIPLES.md` のリンクは原本を展開したディレクトリ構成への参照である。未収録のGLB・動画・HTML・baseline等へのリンクはこのパック内では解決しない。原本展開時のリンク先として読んでください。

## 主要ファイル

- `REPORT.md`: 採用理由、フレーム選択、A〜D方式比較、サイズ交換試験、検証限界。
- `PRINCIPLES.md`: 武闘家・槍兵・剣士の比較から得た演技設計判断。3職種統合資料の作業版。
- `README.md`: 元パックの再生成・データ説明。
- `poses.py`, `rounds.py`, `animate.py`, `motion.py`, `rig.py`: 原画、補間、リグ、GLB生成。
- `generate.py`, `rebuild.py`, `audit.py`, `coverage.py`, `measure.py`, `study.py`, `visual.py`, `test_game.py`: 出力生成と評価・検査。
- `data/final*.json`, `data/skeleton.json`, `data/transitions.json`: 採用定義と遷移情報。`data/R4*` と `data/blocking.json` は比較根拠。
- `configs/`: 正式素体の骨格・基本アニメーション。`input/build_voxel_base3h_ref.py` は正式素体ビルダー。
- `props/contract.json`: 剣の接続・測定契約。剣GLBは含めない。
- `reviews/`: JSON監査とCSV投影測定。

## 再生成と制約

生成コード、採用定義、`props/contract.json` を収録したが、入力 `input/voxel_base3h_ref.glb` とモデルGLB、`baseline/v1/animations.json`、`baseline/sources/generators/` は含めていない。共通の再生成・検証手順は [研究README](../../README.md) と [verify.py](../../verify.py) を参照。この共有手順で採用GLBの再生成が成功したことを親作業で確認済み。職種別フォルダ単体でのv1比較は完結せず、v1との比較には原本展開時の基準データとジェネレーターが必要。

採用版・比較版を含む全候補の密キーJSON、NPZテレメトリ、画像、生成GLB、動画、HTML、依存ロック・依存物、別研究のbaselineコピーは省略した。軽量なポーズ・イベント・Root定義は保持したが、原画・実機画像の表示やGLB出力の完全な再現は含まれない。Three.jsライセンス表記は `input/THREE-LICENSE.txt` に同梱。

## 選別・検証

原本 `SHA256SUMS` に対する照合不一致は0件。原本マニフェスト593件中83件を収録し、510件を省略。収録総量は約1.18 MiB。省略物は全画像・生成GLB/NPZ/動画/HTML・全候補の密キー・v1 baselineコピー・実行依存物。索引にはソースとパック内双方のSHA-256を記録。収録テキストから絶対パス表記は検出されなかった。
