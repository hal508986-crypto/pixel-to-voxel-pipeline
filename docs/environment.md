# Phase 0: 実行環境調査 (`environment.md`)

調査日: 2026-12-04  
作業ワークスペース（既存環境から完全分離）: `<REPO_ROOT>`

## 1. ハードウェア・OS環境（実測）

| 項目 | 実測値 |
|---|---|
| OS | Microsoft Windows 11 Home (Build 26100, 64-bit) |
| CPU | Intel(R) Core(TM) i7-10700 @ 2.90GHz (8コア / 16スレッド) |
| RAM | 31.83 GB |
| GPU | NVIDIA GeForce RTX 3070 (VRAM 8192 MiB / Driver 610.88) |
| WSL2 | 利用可能（`Ubuntu` 既定 / `Ubuntu-24.04` 登録済み、いずれも調査時 Stopped） |

## 2. 既存ツールチェーン

| ツール | バージョン / パス |
|---|---|
| Git | `2.53.0.windows.2` (`C:\Program Files\Git\cmd\git.exe`) |
| Python | `3.12.10` (`<USER_HOME>\AppData\Local\Python\bin\python.exe`) |
| uv | `0.11.6` (`<USER_HOME>\.local\bin\uv.exe`) |
| Rust / Cargo | `rustc 1.94.1` / `cargo 1.94.1` (`<USER_HOME>\.cargo\bin\`) |
| Node.js / pnpm / bun | Node `v26.13.1`, pnpm `12.14.0`, bun 利用可能 |
| GitHub CLI (`gh`) | インストール済み |

## 3. 新規導入・分離環境

既存プロジェクト（`ComfyUI_windows_portable`, `other local repos`, `pixel-Asset-converter` 等）には一切変更を加えず、`<REPO_ROOT>` 配下に独立環境を構築した。

| コンポーネント | バージョン / ハッシュ | 配置先 |
|---|---|---|
| Froxel Windows x64 公式バイナリ | `v0.4.0` (SHA-256: `0fa68f9d7d3a7421c0ddad70ee38ef9a6501ba0ea347cc6f897e353be277bab` 検証済み) | `external/froxel-bin/v0.4.0/froxel-0.4.0-windows-x64/froxel.exe` |
| Froxel ソースリポジトリ（参照・仕様確認用） | `main` @ `10ef3dcb93ee238e841b09c87da8618141d8d105` (2026-11-30) | `external/Froxel/` |
| 分離 Python 仮想環境 | Python 3.12.13 (`uv venv`) | `.venv/` |
| Python 依存パッケージ | `numpy 2.5.5`, `pillow 13.0.0`, `psutil 7.2.2`, `trimesh 5.2.2`, `pygltflib 1.16.5` | `.venv/` |

## 4. 既存ローカル資産との連携（読み取り専用調査）

Phase 2 以降で連携する既存ローカル資産の所在とバージョンを確認した（Phase 0〜1 では設定・モデル・ワークフローを一切改変しない）。

### 4.1 既存 ComfyUI 環境
- 本体パス: `<COMFYUI_ROOT>\ComfyUI`
- バージョン: `ComfyUI v0.47.0` (`4ff9e8438fef74e5953a852e9ce22b738f0c837a`, 2026-11-30)
- 埋め込み Python / PyTorch: `PyTorch 2.13.0+cu130` (CUDA 13.0 有効)
- 起動状態（調査時）: ポート `8188` は未起動（Phase 2 開始時に既存 API `http://127.0.0.1:8188` へ新規ワークフローを投入する想定）
- 既存 MCP ブリッジ: `<COMFYUI_MCP_ROOT>/server.py`（STDIO MCP 経由で `http://127.0.0.1:8188` の `status` / `queue_prompt` / `wait_for_completion` / `history` / `get_image` / `free_memory` を呼び出し可能。UI ワークフロー JSON を変更せず API 形式 prompt のみ投入する安全設計）

### 4.2 背景透過（BEN3）
- カスタムノード: `<COMFYUI_ROOT>\ComfyUI\custom_nodes\ComfyUI-BEN3` (`cfce04a13e61694af02745df5314a39ccf09498f`)
- ローカルモデル重み: `<COMFYUI_ROOT>\ComfyUI\models\background_removal\ben3_fp16.safetensors` (232,253,756 bytes)
- 備考: 同ディレクトリに `BiRefNet-general.safetensors` 等も共存しているため、Phase 2 の ComfyUI ワークフローでは明示的に `BEN3 Model Loader` + `ben3_fp16.safetensors` + `BEN3 Remove Background (background="transparent")` を指定する。

### 4.3 ピクセルアート正規化（pixel-Asset-converter）
- リポジトリ: `<PAC_ROOT>` (`527b7050762fd59d822cc4bf4385a23bffb54da5`, v0.1.0 準備)
- ComfyUI ノード: `<COMFYUI_ROOT>\ComfyUI\custom_nodes\ComfyUI-PixelAssetConverter`
- CLI / パッケージ名: `pixel-tile` (`pixel-tile-compiler`)
- 機能: 高解像度生成画像の領域解析・減色・64×64 / 128×128 決定論的ピクセルアート化・キャラクターシート分割。Phase 2 の生成画像前処理（疑似ピクセルアートのグリッド復元・減色）にそのまま活用可能。
- また、ネイティブ 64×64 ドット絵生成用の `rd-flow-64` カスタムノードも既存 ComfyUI に導入済み。

## 5. Froxel Windows ネイティブ動作確認結果

- **GUI / CLI / MCP すべて Windows 11 ネイティブで動作を確認**（WSL2 や Docker へのフォールバック不要）。
- `froxel.exe run --list`: 全 MCP ツール一覧を正常出力（終了コード 0）。
- `froxel.exe mcp`: stdin 経由で JSON-RPC 2.0 `initialize` (`protocolVersion: "2025-06-18"`) に対し `{"serverInfo":{"name":"Froxel","version":"0.4.0"}}` を即座に返却。
- 制約事項（Windows 固有）:
  - `froxel mcp` の `reload`（プロセスインプレース置換）は Unix `exec` 前提のため Windows では再起動が必要。
  - デフォルト公式バイナリは `--features clip` を含まない（`optimize_to_views` の CLIP セマンティック項を使う場合のみソースから `--features clip` でビルドし、別途 OpenAI CLIP ViT-B/32 重み 605MB を配置する必要がある）。CPU ベースの形状・色最適化自体は公式バイナリでそのまま動作する。
