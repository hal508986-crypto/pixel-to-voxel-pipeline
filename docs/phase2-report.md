# Phase 2: ComfyUI 連携・多面図生成比較・前処理パイプライン検証レポート (`phase2-report.md`)

実行日: 2026-12-04  
ターゲットキャラクター: デフォルメ女性剣士（2.5〜3 頭身、中世ファンタジー軽装鎧、明確なポニーテールと顔、A ポーズ・武器分離、フラットライティング）  
固定シード: `20260401`（ComfyUI API `http://127.0.0.1:8188` の既存ワークフロー・設定は一切変更せず、新規 API ワークフローを `workflows/` へ独立保存）

---

## 1. 生成方式（A〜E）の実装構成と結果比較

既存 ComfyUI 環境（`ComfyUI v0.47.0` / RTX 3070 8GB）の資産をそのまま活用し、計 7 パターン（A / B / C / D1 / D2 / E1 / E2）を同一キャラクター DNA・固定シードで生成した。

| 方式 | 実装構成 | 生成視点 | 透過 / 前処理 | 多面図整合スコア | 4視点再投影 IoU | 6視点再投影 IoU | 基準3D IoU | 判定・特徴 |
|---|---|---|---|---:|---:|---:|---:|---|
| **A (`A_sheet`)** | SDXL (`waiIllustriousSDXL_v170` + `FlatColorILf` + `flat_shading`) 1 枚 `1344×768` シート一括生成 | 3 視点検出 (`front`, `side`, `back`) | BEN3 → シート自動分割 → PAC コア (14 色) | **0.8671** | — *(2v: 0.9991)* | — | — | 1 枚生成のため身長・衣装・髪型の一貫性は非常に高い。ただし 4 視点指定に対し 3 視点出力（左向き側面＋腕断面省略表現）となり、上面・下面が欠落。 |
| **B (`B_ref`)** | 正面生成 → 正面画像を img2img 参照 (`denoise 0.72〜0.80`) で他 5 方向生成 | 6 視点 | BEN3 → 共通正規化 → PAC コア (16 色) | 0.7136 | 0.7662 | 0.7003 | — | 単純な img2img では正面ポーズが強く残り、背面・側面・上下へ回転できない。3D 化すると前向きシルエットの塊になる。 |
| **C (`C_illust`)** | 通常フラットイラストを 6 方向個別生成 (`768×768`) → ピクセル化 | 6 視点 | BEN3 → 共通正規化 → PAC コア (16 色) | 0.6212 | 0.6846 | 0.6457 | — | 2D 単体画質は高いが、側面が斜め 3/4 向きになり、背面で頭身が変化、上下面は正面立ち絵になるため 3D 交差で四肢が削れる。 |
| **D1 (`D1_sdxl_pixel`)** | SDXL + `8.0-sprite pixel art style` LoRA + `pixelateX8VAEForSDXL_v10` 直接疑似ドット絵生成 | 6 視点 | BEN3 → グリッド検出 (**8×8px 検出, 強度 0.87**) → PAC コア (16 色) | 0.6671 | 0.6938 | 0.6298 | — | 正確な 8×8 疑似ドット絵を生成できたが、側面のみ台座が勝手に描かれ、手袋色や向きも視点間で不整合。 |
| **D2 (`D2_rdflow64`)** | ローカル `RD Flow 64` ネイティブ 64×64 透過ドット絵直接生成 (`steps=16, guidance=4`) | 6 視点 | 原寸透過維持 → 共通正規化 → PAC 共有パレット (14 色) | **0.8014** | **0.8769** | 0.8386 | — | 構造拘束なしのテキストのみでは最良の 4 視点一貫性（FBLR 復元でも可愛い 3D ちびキャラ化に成功）。ただし上下面は正投影にならず、濃い黒アウトラインが 3D 面に黒い帯として残る。 |
| **E1 (`E1_controlnet_t2i`)** | Phase 1 3D 素体正投影 → SDXL + `control-lora-canny-rank128` (T2I, `strength=0.88`) | 6 視点 | BEN3 → 3D 枠維持 → PAC コア (16 色) | 0.8246 | 0.7824 | 0.6785 | 0.5195 (4v) / 0.4440 (6v) | Canny 輪郭は追従するが、純 T2I のため背面や上下面にも顔や正面要素を描き込みがち（Janus 問題）。 |
| **E2 (`E2_controlnet_anchored`)** | Phase 1 3D 素体正投影 → SDXL + `control-lora-canny-rank128` (`0.88`) + 素体色アンカー img2img (`denoise=0.76`) | **6 視点すべて正投影成立** | BEN3 → 3D 枠維持 → PAC コア (16 色) | **0.9095** | **0.9510** | **0.9395** | **0.7773 (6v)** | **圧倒的最良。全 6 視点（上面の頭頂＋ポニーテール、下面の靴底＋スカート裏含む）が厳密正投影で成立し、Froxel 6 視点復元で理論上限（0.8254）の 94% に到達。全 6 角度の GLB が即座にキャラクターとして破綻なく視認可能。** |

---

## 2. 画像前処理パイプライン（BEN3 + `pixel-Asset-converter` コア）の検証

### 2.1 自動化ステージ（[preprocess_multiview.py](../scripts/preprocess_multiview.py)）
1. **背景透過（BEN3）**: 構築済み `ComfyUI-BEN3`（`ben3_fp16.safetensors`）を RTX 3070 CUDA fp16 で実行（ロード 2.4s、1 枚あたり 0.8〜1.0s）。白背景イラスト・疑似ドット絵から髪の毛・A ポーズの腕隙間・脚間を破綻なく透過切り抜き。
2. **スプライトシート分割**: 連結成分＋列投影で Method A の `1344×768` シートを自動分割（3 視点検出）。
3. **疑似ピクセルグリッド検出**: 色勾配の自己相関ピーク検出により、Method D1（`pixelateX8VAEForSDXL`）の **8×8px グリッドを `pitch_x=8.0, pitch_y=8.0 (strength=0.87 / 0.81)` で自動検出**。
4. **共通スケール・接地原点 (`z=0`) 正規化**: 全視点の身長・接地ライン・水平中心を統一（方式 E1/E2 は 3D 正投影枠を直接維持）。
5. **`pixel-Asset-converter` コア統合（[run_pac_core.py](../scripts/run_pac_core.py)）**: `<PAC_ROOT>` の `PixelTileCompiler`（`purpose="character"`, `pixelization="region"`, `character_input_mode="pre_aligned"`, `detail_level="detailed"`）を読み取り専用で直接呼び出し、領域認識ピクセル化・クラスタ／斜め線整理・全 6 視点の **16 色共有パレット統一** を自動実行。
6. **不整合自動検出**: 正面⇄背面および左⇄右の左右反転シルエット IoU、身長差、幅・奥行き整合、孤立ピクセル数、さらに Froxel `measure_sheet` を実行（E2 で `side length = top length: 2.7% PASS`, `front height = side height: 4.9%`）。

### 2.2 ダウンサンプリング手法の比較（64×64px、生成正面画像 3 種）

| 手法 | 前景画素数 (E2) | 色数 (E2 / C / D1) | 3D 共通スケール維持 | 視覚品質の比較結果 |
|---|---:|---:|---|---|
| 単純 `Nearest` | 1,246 px | 672 / 563 / 918 色 | 可 | 色数が爆発し、エッジのジャギー・色飛びが顕著。 |
| `Bicubic + 16色量子化` | 1,244 px | 16 / 16 / 16 色 | 可 | 補間ボケにより目・襟・ベルト境界が濁り、ピクセルアート特有の明瞭さを喪失。 |
| Froxel `pixelate_views` | **1,923 px (膨張)** | 16 / 13 / 13 色 | **不可（破綻）** | タイトなインク枠を 64×64 全体へ自動引き伸ばしするため、キャラが横太りし視点間の共通スケール契約が壊れる。 |
| **`pixel-Asset-converter` コア (`region` + `pre_aligned` + 共有パレット)** | **1,246 px (完全維持)** | **14〜16 色統一** | **完全維持** | **目・鎧・ベルト・髪境界が最も明瞭かつフラット。共有パレット統一と 3D 座標枠維持を同時達成し、3D 復元入力として最優秀。** |

---

## 3. 3D ボクセル復元・GLB 検証結果

* Phase 2 で生成した **全 25 点の GLB（Phase 1 と合算 121 点）すべてが `pygltflib` + `trimesh` 検証を 0 エラーで通過**。
* 最良モデル **`E2_controlnet_anchored (6v_ALL)`**:
  * ボクセル数: `15,057` / 三角形数（Greedy 統合後）: `11,586` / GLB サイズ: `620 KB` / 復元時間: `88 ms`
  * 6 視点再投影シルエット一致度: **`0.9395`** / Phase 1 3D 素体との Voxel IoU: **`0.7773`**（6 視点 Visual Hull 理論上限 `0.8254` に対し **94.2%**）
  * `froxel run preview --glb` による 6 方向ターンテーブル（正面・斜め前 45°・側面・斜め後 45°・背面・クオータービュー `game`）で、顔・髪・ポニーテール・軽装鎧・分離された腕と脚が破綻なく立体化されていることを確認。

---

## 4. Phase 2 で判明した課題と Phase 3 への引き継ぎ

1. **無拘束生成（B / C / D1）の破綻要因**: 2D 生成 AI 単体では「厳密 90° 側面」や「真上／真下の正投影」を描けず、正面⇄背面の頭身ズレや余計な台座・黒アウトラインが Visual Hull 復元を大きく阻害する。**「軽量 3D 素体（または簡易ブロックアウト）＋ Canny ControlNet ＋ 素体色アンカー（方式 E2）」が量産パイプラインの現実解** であることが実証された。
2. **線画アウトラインのボクセル表面への点状混入**: E2 でもアニメ調イラスト内の細い暗色線画が前髪や鎧表面の点状ノイズとして残る箇所がある。Phase 3 の **深度マップ導入** および **パーツ ID 分離復元**、さらに Phase 4 の **`optimize_to_views` / `recolor` による表面ノイズ除去** で解消する。
3. **Method A（シート一括生成）の補助的有用性**: 3D 素体がない新規デザイン探索（コンセプト確定）段階では、Method A が 1 枚で極めて一貫性の高い三面図を 22 秒で生成できるため、「Method A でデザイン決定 → 簡易 3D 素体合わせ → Method E2 で厳密 6 面生成 → BEN3 → `pixel-Asset-converter` → Froxel」の 2 段構えが最も再現性が高い。
4. **Python 仮想環境分離の注意点**: 複数 `.venv`（`pixel-to-voxel-pipeline`, `pixel-Asset-converter`, ComfyUI 埋め込み Python）をまたぐサブプロセス呼び出しでは `PYTHONHOME`/`PYTHONPATH`/`VIRTUAL_ENV` をクリアしないと Python バージョン不整合（SRE module mismatch）が発生する（修正済み）。

---

## 5. Phase 2 成果物一覧

* **ComfyUI API 検証用ワークフロー（既存環境非改変）**: `workflows/phase2_method_{a_sheet,b_ref,c_illust,d1_pixel,e1_controlnet,e2_controlnet_anchored}.json`, `workflows/phase2_ben3_cutout_template.json`
* **実行スクリプト**: [run_phase2_generate.py](../scripts/run_phase2_generate.py), [run_rdflow64.py](../scripts/run_rdflow64.py), [run_ben3.py](../scripts/run_ben3.py), [run_pac_core.py](../scripts/run_pac_core.py), [preprocess_multiview.py](../scripts/preprocess_multiview.py), [run_phase2_reconstruct.py](../scripts/run_phase2_reconstruct.py)
* **定量評価 JSON**: [phase2_generation_log.json](../reports/phase2_generation_log.json), [phase2_d2_rdflow64_log.json](../reports/phase2_d2_rdflow64_log.json), [phase2_preprocess_metrics.json](../reports/phase2_preprocess_metrics.json), [phase2_reconstruct_results.json](../reports/phase2_reconstruct_results.json)
* **主要レンダリング画像**:
  * `outputs/renders/phase2_input_views_sheet.png`（全 7 パターン前処理済み 64×64 多面図一覧）
  * `outputs/renders/phase2_downscale_comparison.png`（縮小手法比較：`Nearest` / `Bicubic` / `pixel-Asset-converter` / `Froxel`）
  * `outputs/renders/phase2_reconstructed_3d_sheet.png`（全 7 パターンの Froxel 3D 復元比較）
  * `outputs/renders/phase2_e2_glb_turntable.png`（最良モデル E2 の GLB 6 角度ターンテーブル）
* **出力モデル**: `outputs/vox/phase2_*.vox`（25 点）、`outputs/glb/phase2_*.glb`（25 点、全件検証通過）
