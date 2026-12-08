# 先行調査 #4 — 大量配置を前提とする動的ボクセル環境アセット

調査日: 2026-12-08 / ベース: main `0fa384b03f313d32cfa1f9ded84d73a2d6311aee`。本書は調査・設計候補であり、採用済み仕様や実測結果ではない。実装順・合否基準は [ロードマップ](voxel-environment-fx-roadmap.md)、コード利用条件は [ライセンス調査](voxel-environment-fx-license-review.md) を参照。

## 1. 問いと結論

24 vox/tile を維持して数百〜数千の配置を行う環境で、GLBの細密化や全個体のスキニングを避けつつ、時間変化・光・環境反応で画面品質を改善できるか。対象は海・川・滝・マグマ・風・植生・雨・雪・宝箱・鉱石。物理的な流体計算や破壊可能なボクセル世界を前提としない。

仮説: 静的メッシュの共有＋GPU側の共通時刻・ワールド座標・少数のマテリアル分類＋上限付きVFXが有力。GLBファイルサイズ、描画頂点数、CPU更新、バッチ分断、フラグメントコストは別々の指標であり、ファイルの共有だけではGPU負荷は消えない。逆に、シェーダー化も無料ではない。特に半透明・画面全体のポスト処理・動的シャドウ・多灯化は画面占有率に応じて高価になる。

## 2. 現行リポジトリ監査（main に限定）

| 確認対象 | 現状 | 意味・課題 |
|---|---|---|
| [configs/srpg_tile_schema.json](../configs/srpg_tile_schema.json) | 1m/tile、24 vox、段差0.5m、河川幅0.5m・水面Y=-0.125m、N/E/S/Wビット | 水面と岸の契約を保持。回転後の流向・接続・高低差をテストする |
| [scripts/srpg_terrain_builder.py](../scripts/srpg_terrain_builder.py) | `build_river_tile` は水量をボクセル形状と静的パレットの白波・流れ筋として生成。滝も別ビルダー | 既存形状を再利用し、水面/岸/滝面を意味的に識別できる情報を生成時に追加。色だけから逆推定しない |
| [scripts/build_interactive_chests.py](../scripts/build_interactive_chests.py) / [configs/interactive_prop_chest.json](../configs/interactive_prop_chest.json) | 3ランク、Root/Base/Lid_Hinge/Loot_Core の4ボーン、Closed/Open/Opened/Close | 既存のリグと0.8秒のOpenを再利用。全配置を常時アニメーション評価しない。Open中だけ動的経路、静止時はポーズをキャッシュする候補 |
| [viewer/src/main.cpp](../viewer/src/main.cpp) / [voxel_instanced.vs](../viewer/shaders/voxel_instanced.vs) / [voxel_lit.fs](../viewer/shaders/voxel_lit.fs) | ShaderBundle、DrawAssetInstanced、raylib DrawMeshInstanced、useSkinning 分岐、Cel lighting を確認 | READMEにある永続VBO・静的専用経路・動的ライト等をこの公開ソースで同一機能として確認できていない。過去の実測をそのまま現在のベースラインにしない |
| [viewer/src/glb_vfx_player.h](../viewer/src/glb_vfx_player.h) | ClipMeta、GLB extras loop、MaterialEmissive、ノードTRS有無の取得 | 発光/クリップの既存パーサを再利用候補に。拡張強度とマテリアルアニメーション対応は未確認 |
| [viewer/src/hd2d_p4_pipeline.inl](../viewer/src/hd2d_p4_pipeline.inl) / [hd2d_terrain_instanced.vs](../viewer/shaders/hd2d_terrain_instanced.vs) | TerrainGroup、属性location=10のインスタンス行列、太陽深度→不透明→半透明→DoF→最近傍拡大 | 同じ環境マテリアル契約を両レンダラーに適用。ただし初期は一方で実装、他方は回帰・後続。影/深度/法線の整合を保つ |
| [viewer/src/hd2d_frame_stats.h](../viewer/src/hd2d_frame_stats.h) / [hd2d_hybrid_field.inl](../viewer/src/hd2d_hybrid_field.inl) | p50/p95/p99/1% low、GPU timer、GPU bytes 推定、submit_ms | ベンチマーク基盤を流用。GPU query の同期ストールを避ける測定も別途用意 |
| [docs/voxel-quality-findings.md](voxel-quality-findings.md) / [README.md](../README.md) | 過去実績: 30×30 山岳45.5→160.2 FPS、フル76.7 FPS、60×60洞窟2,988配置・広域VFX最大1,512 vox/8 draws | 報告値であり今回の再測定ではない。描画条件・公開ソース差をPhase E0で確定。3×3チャンク/u16上限、Greedy Meshing、24 vox規約を維持 |
| [viewer/CMakeLists.txt](../viewer/CMakeLists.txt) | C++17/raylib5.5、quarter_viewer・HD2D関連ターゲット | OpenGL 3.3/GLSL330を最低条件とし、compute shader必須化や別エンジン導入を初期スコープ外とする |

AGENTS.md と品質レポートに列挙される一部の過去制作スクリプト/描画機能は今回取得したmainのツリーと一致しない。ローカル専用資産や過去実装の所在は未確認。実装担当は利用可能な実コード・ビルド・テストを先に確定すること。PR #3（非ボクセルGLB/PAC）は調査時点で未マージなので依存しない。

## 3. 既存研究・技術資料（コード移植の許諾とは別）

探索経路A: 水面/植生/ノイズの原典 → GPU Gems、SIGGRAPH公式講演概要、JCGT著者リポジトリ。探索経路B: ボクセルゲームの実装事例 → Minecraftの画風例、Godot Voxel Toolsの流体仕様、raylibの描画例 → glTF規格。論文本文の全精読や比較実験は未実施。

| 一次資料・実践例 | 知見 | 適用・限界 |
|---|---|---|
| Mark Finch, [Effective Water Simulation from Physical Models](https://developer.nvidia.com/gpugems/gpugems/part-i-natural-effects/chapter-1-effective-water-simulation-physical-models), GPU Gems 1 (2004) | 複数の波を合成し、GPU上で水面と法線を時間変化させる | 海・湖に2〜4波程度から。粗いGLB面では頂点変位は不足し得るため色/法線先行。波の連続性を世界座標で保証 |
| Alex Vlachos, [Water Flow in Portal 2](https://advances.realtimerendering.com/s2010/index.html), SIGGRAPH 2010 | 流向を利用した水面表現とアート制作工程（公式講演概要を確認） | 河川の接続マスクから流向場を作り、二相サンプリングの候補を検証。講演資料のコードは転載しない |
| [GPU-Generated Procedural Wind Animations for Trees](https://developer.nvidia.com/gpugems/gpugems3/part-i-geometry/chapter-6-gpu-generated-procedural-wind-animations-trees), GPU Gems 3 (2007) | 頂点シェーダー側で風アニメーションとインスタンシングを両立 | 全樹木へ骨格を持たせず、部位/高さマスクと共通風場。幹の接地、剛体感、影・境界ボックスに注意 |
| Tiago Sousa, [Vegetation Procedural Animation and Shading in Crysis](https://developer.nvidia.com/gpugems/gpugems3/part-iii-rendering/chapter-16-vegetation-procedural-animation-and-shading-crysis), GPU Gems 3 (2007) | 大量植生の主揺れと詳細揺れの分離 | 低周波の幹・枝、局所的な葉。ボクセルでは連結した葉塊を動かし、グリッドの視覚的一貫性を比較 |
| Gustavson & McEwan, [Tiling Simplex Noise and Flow Noise in Two and Three Dimensions](https://jcgt.org/published/0011/01/02/), JCGT 11(1), 2022 / [著者実装](https://github.com/stegu/psrdnoise) | タイル化可能なノイズ・回転勾配による流動的な模様、GLSL実装 | マグマ・水・雲の模様に候補。周期境界と時間ループは別問題。高コストな多オクターブは測定して制限 |
| Daniel Ilett, [Voronoi Lava](https://danielilett.com/2023-06-20-tut7-2-voronoi-lava/) (2023) | セル境界を高温部として表現するスタイライズド溶岩 | 既存の周期Voronoi地殻に発光と時間変化を追加。流体物理の再現ではない |
| [Godot Voxel Tools: Blocky terrains](https://voxel-tools.readthedocs.io/en/latest/blocky_terrain/) | VoxelBlockyModelFluidと流向・水位・シェーダーの分離 | ボクセル流体のデータ設計を参考にする。Godot依存の実装を直接導入する必要はない |
| [Complementary Reimagined](https://www.complementary.dev/reimagined/) | ボクセルの造形を維持した描画品質向上の視覚的先行例 | 独自ライセンスのため参考名称・一般的な効果の分類に限る。コード・素材を取り込まない |
| [Effekseer 公式概要](https://effekseer.github.io/Help_Tool/en/overview.html) / [raylib examples](https://www.raylib.com/examples.html) | エフェクト制作とランタイムの分離、シェーダー・インスタンシング・ポスト処理の実践例 | 既存VFXを優先し、必要なら限定的に導入を比較 |

水・植生のGPU化には直接的な先例がある。雨・雪の画面品質、ボクセル限定の発光表現、現在のGLSL330環境での性能優位はこの調査では未実証。E0〜E7のA/B実験で検証する。

## 4. 表現方式の選択（推奨仮説）

| 対象 | 低負荷の基本方式 | リッチ化（上限付き） | 避ける初期案 |
|---|---|---|---|
| 海・湖 | 共有水面、ワールド座標波紋、量子化した色/法線 | 岸マスク白波、浅瀬模様、微小な頂点変位 | タイルごとの水シミュレーション、毎タイル反射カメラ |
| 川・滝 | 流向属性、連続位相、岸と落差の固定マスク | 落水地点の局所飛沫、白波、流向二相ブレンド | 接続不整合、全水面を透明多層にする |
| マグマ | 不透明、Voronoi境界＋低周波ノイズ、発光マスク | 少数の気泡/火の粉、共有ブルーム | 全マスにライト・粒子エミッタ |
| 草・木・旗 | 共有風ベクトル、インスタンス種、根元固定 | 葉塊の剛体的揺れ、少量落ち葉 | 全植生に骨格・毎フレームメッシュ更新 |
| 雨・雪 | カメラ/可視チャンク周辺に共通パーティクルプール | 接地飛沫、濡れ/積雪の共有係数、限定足跡 | マップ全域・全タイル常時発生 |
| 宝箱 | 既存リグ、Closed/Openedの静止ポーズ再利用 | Openに合わせた光漏れ・粒子、少数の局所ライト | 全箱の常時スキニング、開封毎の新規GLB生成 |
| 鉱石・水晶 | 不透明発光マスク、視線依存の粗いハイライト | 疎な時間差の輝き、採掘イベント破片 | 全結晶に点光源・多層透明材質 |

## 5. GLBと専用ランタイムの境界

- [glTF 2.0](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html): 形状、ノード、スキン、TRS/モーフのキー、静的emissiveFactor/Texture。アニメーション開始、イベントやループはランタイム側の契約。
- [KHR_materials_emissive_strength](https://github.com/KhronosGroup/glTF/tree/main/extensions/2.0/Khronos/KHR_materials_emissive_strength): 強度倍率。実際の照明やブルームを自動保証しない。
- [KHR_animation_pointer](https://github.com/KhronosGroup/glTF/tree/main/extensions/2.0/Khronos/KHR_animation_pointer) と [KHR_texture_transform](https://github.com/KhronosGroup/glTF/tree/main/extensions/2.0/Khronos/KHR_texture_transform): 対応実装なら一部の材質プロパティやUV変換をアニメーション可能。raylib5.5側の対応は未検証なので必須にしない。
- 独自シェーダー・天候・パーティクル・イベントは標準GLBだけでは完結しない。まず versioned JSON sidecar と許可されたマテリアルID、名前付きアンカーを使い、任意コードの読み込みは行わない。標準GLB単体で静的フォールバックを成立させる。

## 6. 判断

高精細化を完全に禁止するのでなく、画面を占める面積・再利用数・見た目の寄与で配分する。単体GLBの品質より、同一地形を配置した実機シーンの比較を合否の中心に据える。研究資料は既存手法を説明するもので、このリポジトリでの性能・品質を保証しない。
