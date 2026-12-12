# GitHub保存用パック: 両手槍兵 v2

## 目的と対応関係

隣接原本 `voxel_base3h_spearman_v2_astra_independent` から、採用アニメーションの制作コード、定義、研究レポート、監査記録を保存する。原本は変更せず、画像・生成バイナリを含めない軽量テキスト構成。`SOURCE_INDEX.json` は収録ファイルの原本相対パス・原本SHA-256・パック内SHA-256・サイズを記録し、`SOURCE_SHA256SUMS.txt` は現在のパック内ハッシュ一覧。

原本 `README.md` / `REPORT.md` の相対リンクは、原本を展開したディレクトリ構成を参照する。収録していないGLB・動画・HTML・baseline等へのリンクはこのパック内では解決しない。原本展開時の参照先として扱う。

## 主要ファイル

- `REPORT.md`: 動作選択、同条件/個別調整比較、装備長の交換試験、監査と限界。
- `README.md`: 元パックのコマンド、データ形式、依存環境。
- `poses.py`, `revisions.py`, `motion.py`, `build.py`, `rig.py`, `prop.py`: 原画からモーション、装備、GLB出力まで。
- `rebuild.py`, `audit.py`, `analysis_game.py`, `collision.py`, `visual.py`, `test_game.py`: 再生成・評価・検査。
- `data/final*.json`, `data/skeleton.json`, `data/transitions.json`: 採用版と共通契約。`data/R4*` と `data/blocking.json` は比較根拠。
- `configs/`: 正式素体の骨格・基本アニメーション。`input/build_voxel_base3h_ref.py` は正式素体ビルダー。
- `props/contract.json`: 武器寸法と評価点の契約。武器GLBそのものは含めない。
- `reviews/`: JSON監査・再生成要約・CSV投影測定。

## 再生成と制約

採用版の定義・生成コード・`props/contract.json` は収録するが、入力 `input/voxel_base3h_ref.glb`、各種生成GLB、別研究の `baseline/` は含めていない。共通の再生成・検証手順は [研究README](../../README.md) と [verify.py](../../verify.py) を参照。この共有手順で採用GLBの再生成が成功したことを親作業で確認済み。職種別フォルダ単体での原本README再生成とbaseline/v1比較は完結しない。v1比較には原本展開時のbaseline一式が必要。

採用版・比較版を含む全候補の密キーJSON、NPZテレメトリ、画像、生成GLB、動画、HTML/inline HTML、依存ロック・依存物は省略した。槍の寸法契約と軽量なポーズ・イベント・Root定義は保持したが、槍GLBは除外。原画・実機画像の表示やGLB出力の完全な再現は含まれない。Three.jsライセンス表記は `input/THREE-LICENSE.txt` に同梱。

## 選別・検証

収録元ファイルは選別時に原本 `SHA256SUMS` と照合し、不一致は0件。公開パックからGoogle Drive URL/IDを除くため `REPORT.md` の先行研究リンクを説明文に置き換えた。`bundle.cjs` の末尾空行も削除した。この2ファイルでソースSHAとパックSHAが異なり、`SOURCE_INDEX.json` に双方を記録している。原本マニフェスト380件中68件を収録し、312件を省略。収録総量は約0.88 MiB。省略物には3研究共通の正式素体GLB、別研究のbaselineコピー、全画像・生成物・NPZ計測配列・密キーJSON・Web成果物・動画・依存物を含む。絶対パス表記は収録テキストから検出されなかった。
