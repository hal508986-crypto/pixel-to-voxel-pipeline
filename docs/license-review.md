# Phase 0: ライセンス監査記録 (`license-review.md`)

調査日: 2026-12-04  
目的: 本パイプラインで利用・参照する外部 OSS・モデル・論文のライセンス条件を確認し、将来の商用 C++ ゲーム開発への適合性を明確化する。

## 1. 採用・導入コンポーネント

| 名称 | ソース / バージョン | ライセンス | 商用利用 | 義務・制約事項 |
|---|---|---|---|---|
| **Froxel** | `theromis/Froxel` `v0.4.0` (`10ef3dcb`) | **MIT License** (Copyright (c) 2026 Roman Vasilyev) | **可** | 再配布時の著作権表示・MIT ライセンス全文保持。バイナリ利用による出力アセット（`.vox` / `.glb` / `.png`）へのライセンス伝播なし。 |
| **pixel-Asset-converter** | ローカル `<PAC_ROOT>` (`527b7050`) | **MIT License** | **可** | 著作権表示保持。依存パッケージ監査結果は同リポジトリ `NOTICE.txt` に記載済み。入力画像の生成元規約は別途確認が必要。 |
| **Python 評価環境パッケージ** | `numpy` (BSD-3), `pillow` (MIT-CMU), `psutil` (BSD-3), `trimesh` (MIT), `pygltflib` (MIT) | パーミッシブ系 (MIT / BSD) | **可** | 検証スクリプト専用（ゲーム実行バイナリには非同梱）。 |

## 2. Phase 2 以降で連携予定の既存ローカル環境

| 名称 | ソース / バージョン | ライセンス | 商用利用 | 注意事項 |
|---|---|---|---|---|
| **ComfyUI** | ローカル `v0.47.0` (`4ff9e843`) | **GPL-3.0** | ツールとしての利用は可（生成アセットに GPL は原則非伝播） | ComfyUI 本体を改変再配布しない限り問題なし。API 経由の別プロセス呼び出しとして分離する。 |
| **ComfyUI-BEN3** (ノード実装) | ローカル `cfce04a1` | **MIT License** | **可** | S3OD (MIT) / DPT (MIT) 由来コードを含む。 |
| **BEN3 モデル重み (`ben3_fp16.safetensors`)** | `PramaLLC/BEN3` / `StudioYebisu-ship-it/BEN3-safetensors-ComfyUI` | **DINOv3 License** (Meta, 2025-08-19 改定) | **条件付き可**（商用禁止条項なし、ただし第 1 条の制限あり） | ① 再配布時は DINOv3 License 全文同梱必須、② 研究成果の公表時は DINOv3 の謝辞記載必須、③ 輸出管理・軍事用途禁止、④ Meta に対する特許訴訟提起時のライセンス終了条項あり。重み自体はゲームに同梱せず、ローカル前処理ツールとしてのみ利用する。 |
| **Depth Anything V2 Small** (Phase 3.1 導入済み) | `depth-anything/Depth-Anything-V2-Small-hf` (`model.safetensors`, `external/hf_cache/`) | **Apache-2.0** (HF API `license:apache-2.0` 実測確認済み) | **可** | Apache-2.0 の ViT-Small のみ分離キャッシュへ導入。CC-BY-NC-4.0 制限のある Base/Large 重みは未導入・禁止。 |
| **RD Flow 64** (Phase 2 方式 D2 比較用) | ローカルキャッシュ `Retro-Diffusion/rd-flow-64` (`417cbc4a`) | **RD Flow 64 Model License v1.0** (Astropulse, LLC) | **重み自体は非商用限定 / 生成画像は商用利用可** | モデル重み自体の商用利用・組み込み・有料サービス提供・出力画像による他モデル学習は禁止。個人・研究用途での比較検証に留め、商用量産パイプラインでは商用許諾モデル（または商用契約）を使用する。 |
| **SDXL / Illustrious / Control-LoRA Canny / FlatColor LoRA** (Phase 2 既存 ComfyUI モデル) | ローカル `ComfyUI/models/{checkpoints,controlnet,loras,vae}` | 各モデル固有（Fair AI Public License 1.0-SD / CreativeML Open RAIL++-M / 個別 LoRA 規約） | **個別規約要確認** | 既存ローカル資産を読み取り専用で利用（新規モデル追加なし）。商用量産前に採用チェックポイント・LoRA 単体の最新ライセンスを再確認すること。 |

## 3. 比較対象・先行研究（不採用または知見参照のみ）

| 名称 | ライセンス | 判定 | 理由 |
|---|---|---|---|
| **Voxify3D (`yichuanH/Voxify3D_official`)** | **Software Copyright License for Non-Commercial Scientific Research Purposes**（商用利用明示禁止）+ 非商用限定 PixelArt 重み | **コード・重みの流用禁止（知見のみ参考）** | LICENSE 第 2 条で商用製品・商用目的研究での利用が全面禁止されている。論文本文（arXiv:2512.07834, CC BY 4.0）の学術的知見のみ参考とする。 |
| **Pixel Ortho (`IvRogoz/pixel-ortho`)** | **LICENSE ファイルなし（無許諾 / All Rights Reserved）** | **不採用（コード流用禁止）** | ライセンス未宣言のため改変・流用不可。公開 README の仕様確認のみ。 |
| **sprite2model (`Coldensjo/sprite2model`)** | **MIT License** | **比較参考（現時点では未導入）** | 商用利用可能なライセンスだが、6 視点・深度・リギング対応の Froxel が主軸となるため Phase 0 比較に留める。 |
| **PixZels** | **プロプライエタリ（有料ソフト）** | **不採用** | ソース非公開・CLI/MCP 自動化不可。 |

## 4. 監査結論

Phase 0〜1 で使用するすべてのソフトウェア（Froxel v0.4.0、Python 検証スタック）は **MIT / BSD 系のパーミッシブライセンスのみ** で構成されており、商用利用制限のあるコードや重みは一切含まれない。Phase 2〜3 で画像生成モデル・深度推定モデルを追加導入する際は、モデル重み単体のライセンス（特に CC-BY-NC 系や非商用制限）を都度本ドキュメントへ追記・承認してから導入する。
