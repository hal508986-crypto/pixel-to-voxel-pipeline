# P3.1 / P3.2 開始時点の固定記録

## ソースと作業ツリー

- 対象ブランチ: `main`（開始時点で `origin/main` と一致）
- Git commit SHA: `73bfb56c720c8cfdc70d94117c4d15a9890fb561`
- Git tree SHA: `ab0d8f508cca86316e00ebf30791e0cfdb66000c`
- 開始時点の未コミット差分: なし
- 添付 `character_creator_p3.zip`: 4,647,907 bytes
- 添付 SHA-256: `6BC011B4F574CA8EC8D2A4FFE01556D6BF0A28E8FFB68AA06379A89E2C7A7EAF`
- ZIP と展開した読取専用スナップショットは変更していない。P3 の元レポート、知識索引、主な C++ ベンチマーク CSV はこの文書の隣に保存した。

ZIP 内 manifest の commit/tree SHA は開始時の本家 checkout と一致する。

入力ZIPでは README、manifest、P2.1/P3レポート、knowledge index、`docs/` 全技術文書、CMake設定、`runtime/include/`、`runtime/shaders/`、crowd benchmarkアプリ、C++テスト、raw/summaryベンチマークを確認した。本家側では AGENTS.md、正式 `voxel_base3h_ref` と16ボーン/4モーション定義、`viewer/src/voxel_instancing.h`、GLB/スキニング/アニメーション経路、パレット・環境表現・箱庭実装、CMakeとraylib依存を確認した。

## 実機環境

| 項目 | 実測値 |
|---|---|
| OS | Windows 11 Home, build 26100 |
| CPU | Intel Core i7-10700, 8 cores / 16 threads |
| RAM | 31.82 GiB |
| GPU | NVIDIA GeForce RTX 3070, 8,192 MiB |
| NVIDIA driver | 610.88（Windows driver version 32.0.16.1088） |
| MSVC | 19.44.35225（MSVC toolset 14.44.35207） |
| raylib | 5.5.0（既存 repository SDK） |
| Python | 3.12.10（repository venv） |
| Node.js | 26.13.1 |
| CMake | システム PATH には未導入。隔離した一時ツール領域で 3.31.6 を使用 |
| OpenGL context | 群衆アプリの初回起動時に renderer/version/capabilities を追記する |

ハードウェアは依頼の想定（Windows 11 / i7-10700 / 32GB / RTX 3070 8GB）と一致する。CUDA は使用していない。

## 変更前の再現

- P3 C++ ランタイムテスト: **PASS**（MSVC Release `/O2`、全項目。PCG32 1000/1000、合成集計 36/36、バイナリ破損検知を含む）
- P2.1 Python 回帰テスト: **PASS 4/4**（ZIP の requirements に従い `jsonschema` を一時依存領域へ追加後）
- 付属 JavaScript 1000 seed テスト: **未通過**。Node.js 26 の Windows file URL を POSIX pathname として処理し、`C:\\C:\\...` 形式の誤ったルートを作る。P3.1 でテストのパス解決を修正し、凍結 ZIP は変更しない。
- CPU 群衆ベンチマーク: 付属 C++ ソースを MSVC `/O2` でビルドして完走。Windows 実行結果は `benchmarks/baseline-windows-msvc/` に保存。原報告の Linux GCC `-O3` 結果とはコンパイラ・CPU が異なる。

P3 の元ベンチマークは OpenGL 描画を発行しない。GPU時間・GPUメモリ常駐量は実測せず、CPU側のシミュレーション値と推定列である。R4 は R0〜R3 と異なる分散配置・カリングを使うため、元 CSV の R0〜R4 を公平な同条件比較として扱わない。
