# ボクセルから HD-2D 風表現へ：先行調査 #2

調査日: 2026-12-08  
状態: 調査・設計提案（未実装・未計測）。実装計画は [ロードマップ](voxel-to-hd2d-roadmap.md) を参照。

## 0. Research Question / 検証対象

既存のコード駆動ボクセル造形・リグ・GLB・C++17/raylib 5.5 の描画基盤から、従来の2Dドット絵、動的照明付きスプライト、3D地形との混合描画、2D/3D切替へ派生できるか。HD-2Dは既存作品の表現を指す参考語として扱い、その固有の資産・商標・実装を複製しない。

| ID | 検証対象 | 調査段階の判断 |
| --- | --- | --- |
| C1 | 3Dリグのモーションから2Dドット絵を生成できるか | 支持：商用事例・OSSあり |
| C2 | ボクセルから固定視点のピクセルアセットを作れるか | 支持：既存ライブラリあり |
| C3 | 真の形状から生成した法線・深度でスプライトに照明・遮蔽を適用できるか | 原理は支持。現行環境での精度・画質は未検証 |
| C4 | 3D地形と2Dキャラを既存描画系で統合できるか | 部分支持：要FBO・深度・影の実装検証 |
| C5 | 同じ正本から2D/3Dを動的に切替可能か | 設計仮説。視覚差・イベント同期・性能は未検証 |

## 1. 調査地図と芋づる探索

### A. 商用制作事例からの経路
- OCTOPATH TRAVELER → 3D背景、スプライト、ライティング・ポスト処理・遮蔽の設計 → 混合描画。
- Dead Cells → 3Dリグで動作制作 → 低解像度フレームと法線マップ → トゥーン照明 → 自動スプライトベイク。
- 両者の目的を区別する。前者はゲームの描画表現、後者は素材制作工程。組み合わせは本プロジェクト独自の検証案。

### B. OSS・グラフィックス実装からの経路
- Voxel2Pixel → 固定カメラ・パレット制約 → 既存GLBの逆方向投影。
- Godot Pixel Renderer → SubViewport、フレーム単位の透過PNG → オフスクリーンベイクと比較基準。
- Laigter → 2D画像から法線・視差などを推定 → 既存3Dモデルの幾何から直接取得する方法との比較。
- GPU Gems 3 → True Impostors → 深度層付き板ポリゴン → 単一視点深度から着手し、視点変化の限界を評価。
- David Holland → t3ssel8r の実践例 → 低解像度3D輪郭・ピクセル安定性 → 固定視点ベイクとリアルタイム低解像度3Dの比較。
- raylib公式例 → FBO、深度テクスチャ、混合描画 → 現行C++での実装候補。

主要な場は Game Developer、Unreal Fest、GPU Gems、GitHub の実装README・ソース、Godot/Unity系の個人開発者技術記事。検索語: 3D to pixel art, voxel to sprite, sprite baking, pixel-perfect 3D rendering, pixel snapping, palette quantization, relightable sprite, depth impostor, volumetric sprite, orthographic sprite, depth-aware compositing.

今回の再確認は公開一次資料中心。論文の網羅的な被引用追跡、Reddit全件調査、OSSのビルドや固定コミット監査は未実施。2経路で主要原理の根拠は得られたが、画質・性能に関する飽和や実証は主張しない。

## 2. 一次資料と採用判断

| ID | 資料（種別） | 得られる知見 / 適用 |
| --- | --- | --- |
| R1 | [Dead Cells: Art Design Deep Dive](https://www.gamedeveloper.com/production/art-design-deep-dive-using-a-3d-pipeline-for-2d-animation-in-i-dead-cells-i-)（開発者本人） | 各3DアニメーションフレームのPNGと法線を出力しトゥーンシェーダーで照明。手描き風の画質、動きと低解像度の調整。Ph1–3 |
| R2 | [OCTOPATH TRAVELER 開発講演（UNREAL FEST EAST 2018）](https://docswell.com/s/EpicGamesJapan/KXPWY5-UE4_UFE2018_ACQUIRE_OCTOPATHTRAVELER)（公式、[講演動画](https://www.youtube.com/watch?v=UPzeHX3VaHY)） | 3Dシーンとピクセル表現の共存、照明・遮蔽・ポスト処理の設計参考。Ph4。UE4への移行は不要 |
| R3 | [David Holland: 3D Pixel Art Rendering](https://www.davidhol.land/articles/3d-pixel-art-rendering/)（本人、2024-09-24） | 深度・法線を利用する輪郭表現、低解像度リアルタイム描画の問題。Godot 4.3ベースの独自ビルドという条件に注意。Ph1/4/5 |
| R4 | [Eric Risser: GPU Gems 3, Ch.21 True Impostors](https://developer.nvidia.com/gpugems/gpugems3/part-iv-image-effects/chapter-21-true-impostors)（技術書、2007） | 複数深度層とシェーダー内レイキャスト。単層深度スプライトと同一ではない。Ph4以降の研究、MVP不要 |
| R5 | [glTF 2.0仕様](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)（公式規格） | 座標、色空間、スキン、アニメーションサンプラー、補間。現行契約を維持 |

## 3. OSS候補とライセンス

優先度 P0 = 既存基盤/最初に比較、P1 = 外部比較・必要時採用、P2 = 将来研究。ライセンス表示の確認は導入承認ではない。コード取り込み前にバージョン/commit SHA、LICENSE、依存物・サンプル資産の権利、NOTICEを別途監査し、[既存ライセンス一覧](../THIRD_PARTY_LICENSES.md) を更新する。今回はコードも依存関係も追加しない。

| ID | OSS / 公式URL | ライセンス表示・位置づけ | 用途 |
| --- | --- | --- | --- |
| O1 | [raylib](https://github.com/raysan5/raylib/tree/5.5), [公式例](https://www.raylib.com/examples.html), [hybrid rendering](https://github.com/raysan5/raylib/blob/master/examples/shaders/shaders_hybrid_rendering.c), [depth rendering](https://github.com/raysan5/raylib/blob/master/examples/shaders/shaders_depth_rendering.c) | zlib系、P0・既存。例はmasterであり5.5同梱/API互換を未確認 | FBO、深度テクスチャ、深度出力、オフスクリーンキャプチャ |
| O2 | [BenMcLean/Voxel2Pixel](https://github.com/BenMcLean/Voxel2Pixel) | MIT表示、C#、P0・比較。WebフロントのImageSharpは別ライセンス | 固定視点、パレット、ボクセル投影、アトラス。C++への依存追加よりアルゴリズム比較 |
| O3 | [bukkbeek/GodotPixelRenderer](https://github.com/bukkbeek/GodotPixelRenderer) | MIT表示、P0・比較。サンプル資産は別確認 | 3DアニメのPNG出力、解像度・エフェクト、透過、法線等の候補機能（対象版で要確認） |
| O4 | [azagaya/Laigter](https://github.com/azagaya/laigter) | GPL-3.0表示、P1・独立ツール比較限定 | 2Dから推定するnormal/parallax/specular/occlusion。MIT本体にコードを直接取り込まない |
| O5 | [stb_rect_pack](https://github.com/nothings/stb/blob/master/stb_rect_pack.h) | MITまたはpublic domain表記、P1・必要時のみ | 可変サイズアトラス。初期は固定グリッドで十分 |
| O6 | [Pillow](https://github.com/python-pillow/Pillow), [Image.quantize](https://pillow.readthedocs.io/en/stable/reference/Image.html#PIL.Image.Image.quantize) | 既存Python環境を確認、ライセンス・任意バックエンド別確認、P1 | PNG検査、contact sheet、減色比較。法線/深度には減色を適用しない |
| O7 | [Khronos glTF-Validator](https://github.com/KhronosGroup/glTF-Validator) | Apache-2.0、P0・既存 | GLB正本の0 errors/0 warnings維持 |

O2・O3・O4のルートREADMEとライセンス表示は再閲覧済み。O1のmaster例は参照可能だが、5.5のタグ内例の閲覧に失敗したため、実装時にローカルヘッダ・rlglを確認し、必要な最小コードだけを独自実装する。O5の単体ヘッダは公開元を確認。O6・O7は既存環境/公式規格への参照で、今回のバージョン固定は未実施。

## 4. 現行リポジトリの転用範囲

| 現行箇所 | 確認結果・差分 |
| --- | --- |
| [viewer/src/main.cpp](../viewer/src/main.cpp) | 正投影、RenderTexture2D、LoadImageFromTexture、ExportImage、キャラ専用RT、--clip/--anim-frac等が存在。固定低解像度/透明背景/一括全方向/複数マップは新設 |
| [voxel_lit.fs](../viewer/shaders/voxel_lit.fs) | fragNormal / fragPosition / fragColor を受け、セル照明と半球環境光を処理。材質色・法線・深度専用パスへの分離候補 |
| [voxel_lit.vs](../viewer/shaders/voxel_lit.vs) | 既存スキニング経路を再利用候補。法線変換と座標空間はテストで確認 |
| [outline_post.fs](../viewer/shaders/outline_post.fs) | 既存輪郭処理を比較対象にする。論理px単位の別実装が必要か検証 |
| [viewer/CMakeLists.txt](../viewer/CMakeLists.txt) | C++17、raylib 5.5、OpenGL。別CLIを追加する場合も同じ環境を維持 |
| [sprite委譲規約](agent-sprite-delegation-prompt.md) | 40/64px、色数、接地、武器分離の既存知見。ただし入力4面図規約と出力スプライト規約は別物 |
| [リグ研究 #1](agent-voxel-rig-animation-research.md) | モーションの数値/視覚監査と改修サイクルを流用。再度リグを作り直さない |

既存文書にはボーン数、密度、実装ファイルの公開状況に年代差がある。最新の [GLB/VFXプレイブック](procedural-glb-and-vfx-playbook.md) と実ファイル、入力GLBの実測を優先し、骨格数やクリップ長をハードコードしない。70 vox/m、約99 vox標準人型、24 vox/tile地形という現行密度ティアは変更せず、出力pxとは独立に扱う。ローカル未追跡モデルやスクリプトは存在確認の上で使用し、公開リポジトリから再現できない場合はテストフィクスチャを別途用意する。

## 5. 技術仮説と未解決事項

- 正本のプロシージャル定義/GLBから2D RGBA、補助マップ、元の3D GLBを派生する。ドット絵を再入力してGLBを作り直す必要はない。
- 高精細GLBを小さな画面に投影すると細部が省略される可能性がある。顔・武器の欠落、ジャギー、動作中のちらつきは実測しないと判断できない。
- 色と法線から照明を計算できるが、既存GLBのCOLOR_0やパレットにAOが焼かれている場合、真のalbedoとAOを完全に復元できない。別出力がない場合は明記し、二重陰影を回避する。
- 単層深度は固定投影の可視面のみ。隠面や任意視点を復元しない。視点差、斜めからの光、影の投射形状は別問題。
- スプライトの受光、シーンへの投影影、シーンからの遮蔽、DoFは別々の機能として検証する。必要に応じて影専用プロキシを使う。
- HD-2D風の魅力、パフォーマンス優位、2D/3D切替の違和感の低減は未実証。比較用スクリーンショット、接地・イベント計測、GPUフレーム時間、アトラス容量を記録して採否を決める。
- 非ボクセルの手描きスプライトにも適用できるかは別研究。今回の対象は既存ボクセルGLBを正本とする経路に限定する。

結論: C1–C2は先行事例が明確、C3–C4は原理と参照実装がある。C5は新規統合仮説。raylibで小さく実装し、各フェーズで実測して進む。
