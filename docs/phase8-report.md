# Phase 8: 2頭身ちびドット絵忠実ボクセル化（v2 品質向上パイプライン）レポート (`phase8-report.md`)

実行日: 2026-12-04  
ターゲットリファレンス: ユーザー提供 4 面ドット絵シート（[source_4panel.png](../assets/reference/chibi_v2/source_4panel.png)）

---

## 1. なぜ v1（64px）とリファレンス画像で「雰囲気の差」が出たのか（原因分析）

リファレンス画像を厳密解析（[phase8_extract_and_analyze.py](../scripts/phase8_extract_and_analyze.py)）した結果、目標とするドット絵の気持ちよさを決めていた本質要因は以下の **5 点** でした：

1. **解像度と頭身**: 64px の絵画寄りデフォルメではなく、**高さ 32px（論理ピッチ `16.75px`）・2頭身（頭が全高の約 50%）** の塊感あるピクセル設計。
2. **2D 黒輪郭線（`#120A16`）の扱い（最大の罠）**:
   * 2D ドット絵の外周 1px 黒縁をそのまま 3D 投影すると、正面の黒縁が側面（頬）に、側面の黒縁が正面に焼き付き、3D が黒ススだらけになる。
   * **正解**: **3D 化前に 2D 外周黒縁だけをピーリング（目・襟元など内部の黒アクセントのみ保持）し、3D 描画側でカメラ依存のスクリーンスペース・インクアウトライン（`#120A16`）を掛け直す**。
3. **パーツ分離構造（Visual Hull の癒着回避）**:
   * 比較実装した `v2a_direct_hull`（ピーリング済み 32px スプライトへの素朴な Visual Hull）では、非対称ポニーテールが頭全体に伸びた直方体になり、剣が板状に押し出された。
   * **正解**: `Head` / `Hair` / `Ponytail` / `Torso` / `Cape` / `Pelvis` / `Arm` / `Leg` / `Weapon` を分離構築し、ポニーテールと金縁マント、斜め剣を破綻なく立体化（`v2b_chibi_hq`）。
4. **意図的な 15 色クリーンパレット**: グラデーションや中間色ノイズを排し、金髪ハイライト（クリーム白）・金髪ベース・暖色アンバー影・ピーチ肌・頬チーク・深紅マント・金縁・白チュニック・銀青肩当て・紺スカート・革茶の **15 色** のみで構成。
5. **シェーダー（Cel ライティング + 3D インクアウトライン）**:
   * 通常の Phong 照明は金髪や白チュニックを暗く濁らせるため、**3 段階 Cel シェーディング**（[voxel_lit.fs](../viewer/shaders/voxel_lit.fs)）＋ **2D 透過ターゲット合成による 8 方向スクリーンスペース・アウトライン**（[outline_post.fs](../viewer/shaders/outline_post.fs)）を C++ ビューワーへ実装。ボクセルの 90° 角が割れることなく、全 360° で均一なドット絵風輪郭線を実現。

---

## 2. 品質・データ量・C++ 実測パフォーマンス比較（v1 64px vs v2 32px ちび HQ）

| 指標 | v1 (`char_greedy_single`, 64px) | **v2 (`chibi_v2_greedy_single`, 32px HQ)** | **v2+AO (`chibi_v2_greedy_ao`, 32px HQ)** |
|---|---:|---:|---:|
| 総ボクセル数 | 14,668 | **2,655** | **2,655** |
| 三角形数（1体） | 16,084 | **6,134 (-61.9%)** | **7,830 (-51.3%)** |
| Draw Call | 1 | **1** | **1** |
| パレットテクスチャ | 223 B | **221 B** | **221 B** |
| GLB ファイルサイズ | 1,369 KB | **556 KB (-59.4%)** | **799 KB** |
| ボーン数（共通19＋揺れ2） | 19 | **21 (`+Ponytail`, `+Cape`)** | **21 (`+Ponytail`, `+Cape`)** |
| ボーン跨ぎ統合三角形 | 0 | **0** | **0** |
| Khronos `gltf-validator` | 0 err / 0 warn | **0 err / 0 warn** | **0 err / 0 warn** |
| C++ 10 体アニメ (GPU Skin) | 241.2 FPS | **307.4 FPS (`3.25 ms`)** | — |
| **C++ 100 体アニメ (個別位相 GPU Skin)** | 69.7 FPS | **93.4 FPS (`1% low 78.0`)** | — |
| **C++ 100 体アニメ (4位相 GPU Instanced)** | 80.9 FPS | **105.8 FPS (`1% low 97.9`, `9.45 ms`)** | **98.8 FPS (`1% low 94.3`)** |
| **C++ 1,000 体アニメ (フル詳細 4位相)** | 9.5 FPS | **25.5 FPS (`1% low 24.0`, 2.68倍高速)** | — |

---

## 3. 成果物一覧

* **ネイティブグリッド抽出＆輪郭ピーリング**: [phase8_extract_and_analyze.py](../scripts/phase8_extract_and_analyze.py) / `outputs/renders/phase8_sprite_extraction_sheet.png`
* **v2a (Hull) vs v2b (Chibi HQ) 生成＆検証**: [phase8_build_chibi_v2.py](../scripts/phase8_build_chibi_v2.py) / `outputs/renders/phase8_chibi_v2_froxel_sheet.png`
* **検証済み v2 GLB（Khronos 0 err / 0 warn）**:
  * [chibi_v2_greedy_single.glb](../outputs/glb/phase8/chibi_v2_greedy_single.glb)（標準・推奨）
  * [chibi_v2_greedy_ao.glb](../outputs/glb/phase8/chibi_v2_greedy_ao.glb)（頂点 AO 付き）
* **C++ ビューワー（Cel + 3D インクアウトライン対応）**: [main.cpp](../viewer/src/main.cpp) / [voxel_lit.fs](../viewer/shaders/voxel_lit.fs) / [outline_post.fs](../viewer/shaders/outline_post.fs)
* **C++ 実機比較シート＆計測 JSON**: `outputs/renders/phase8_chibi_v2_cpp_sheet.png` / [phase8_cpp_benchmark.json](../reports/phase8_cpp_benchmark.json)
