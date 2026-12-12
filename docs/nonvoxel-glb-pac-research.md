# 非ボクセルGLB → Pixel Asset / PAC：先行調査 #3 と検証計画

調査日: 2026-12-08  
状態: 検証用静的GLBを制作済み。PAC・raylib互換性・画質比較は未検証。  
前提: [研究 #2](voxel-to-hd2d-research.md)、[最終検証](voxel-to-hd2d-final-report.md)、[正式ガイドライン](voxel-to-pixel-hd2d-guideline.md)。既存Ph1–5を置換しない。

## 0. Research Question

ボクセルを介さない通常の三角形メッシュをコードで生成し、GLBを共通入力として、既存Sprite Bakerと [pixel-Asset-converter (PAC)](https://github.com/hal508986-crypto/pixel-Asset-converter) の画像構造整理を組み合わせれば、単純な低解像度投影より良質な、ゲーム投入可能な多方向Pixel Assetを制作できるか。リアルタイムの画面全体ピクセル化とは区別し、独立した2Dアセットの出力を検証する。

| 検証対象 | 現状 |
|---|---|
| C1 数式・コードから非ボクセルメッシュ/GLBを生成できる | 試作で支持。65部品、15,448三角形、再読み込み成功 |
| C2 現行Sprite Bakerで汎用GLBを扱える | 仮説。非ボクセルの材質・法線・座標・リグを監査 |
| C3 PACで低解像度投影より画質を改善できる | 仮説。固定カメラ・同一ppm・同一パレット予算で比較 |
| C4 3D部位/深度情報で重要ディテールを保護できる | 仮説。PACの既存保護マスクが入口 |
| C5 色・法線・深度・多視点/時間方向の整合性を維持できる | 仮説。色だけの処理とシルエット編集を分ける |

## 1. 芋づる探索の地図

- 経路A（幾何学・メッシュ生成）: parametric surface / surface of revolution / lathe → sweep / loft / extrusion → SDF / implicit surface / marching cubes → CSG / robust mesh boolean → Trimesh、Manifold、ALICE-SDF。形状文法の源流として Müller らの Procedural Modeling of Buildings。
- 経路B（エージェントのコード駆動制作）: LLM-authored mesh / procedural game assets / text DSL → WAM → atelier-mcp → GLB、リグ、スプライト出力と視覚レビューの閉ループ。
- 経路C（既存プロジェクトの接続）: 現行 sprite_baker.cpp → PACの region-aware pixelization → character_detail / palette / temporal stabilization → geometry-aware pixel compilation。
- 主要な場: SIGGRAPH、GitHub、Trimesh/Three.jsのAPI文書、glTF規格。論文の引用網の網羅的追跡や外部OSSの実行比較は未実施。先行実装の存在は本計画の性能・画質を保証しない。

## 2. 一次資料・OSS候補

| ID | URL / 種別 | 確認内容・活用方針 |
|---|---|---|
| R1 | [WAM](https://github.com/elliottdehn/wam)（開発者README、MIT表示） | LLM向けテキスト言語からローポリメッシュ、骨格、モーション、テクスチャ、glTF、ソフトウェア描画を生成。最優先の設計比較。DSLの導入は必須にしない |
| R2 | [atelier-mcp](https://github.com/woohq/atelier-mcp)（開発者README） | Three.js/Playwright、primitive、Boolean、SDF、Marching Cubes、アニメーション、GLB、PNG spritesheet、normal/AO bake。制作と確認ループを参照。APIのライセンス表示が空でLICENSE取得も404だったため利用許諾の確認までコード流用しない |
| R3 | [Trimesh](https://github.com/mikedh/trimesh) / [creation API](https://trimesh.org/trimesh.creation.html) / [glTF export](https://trimesh.org/trimesh.exchange.gltf.html)（公式、MIT表示） | 三角形メッシュ、回転体、掃引、押し出し、法線、GLB出力。今回のfixtureで使用。既存環境へ必須追加しない |
| R4 | [Manifold](https://github.com/elalish/manifold)（公式、Apache-2.0表示） | トポロジー頑健なメッシュBoolean。複数部品の閉曲面性と合成後の閉曲面性を区別。必要時比較 |
| R5 | [ALICE-SDF](https://github.com/ext-sakamoro/ALICE-SDF)（公式README） | SDF tree、Marching Cubes、Dual Contouring等。READMEはProprietaryと表示、GitHub APIはNOASSERTION。OSSとして扱わず、コード導入・流用しない |
| R6 | [Müller et al., Procedural Modeling of Buildings (SIGGRAPH 2006)](https://doi.org/10.1145/1179352.1141931)（論文） | 階層的なshape grammar、建築物生成。MAPへの応用候補 |
| R7 | [glTF 2.0仕様](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) / [Validator](https://github.com/KhronosGroup/glTF-Validator)（公式） | PBR baseColor、skin、node transform、normal、alphaMode等の入力契約 |
| R8 | [Three.js LatheGeometry](https://threejs.org/docs/#api/en/geometries/LatheGeometry) / [TubeGeometry](https://threejs.org/docs/#api/en/geometries/TubeGeometry) / [ExtrudeGeometry](https://threejs.org/docs/#api/en/geometries/ExtrudeGeometry)（公式API） | 回転体、掃引、押し出しのAPI設計比較。エンジン移行は不要 |

R1–R5のリポジトリ情報、R1/R2/R5のREADMEをPR作成時に再確認した。採用前に対象commit、LICENSE、依存・サンプル資産の利用条件を個別に固定し、[既存ライセンス一覧](../THIRD_PARTY_LICENSES.md)に反映する。R2のMITという前回会話での暫定評価は未確認のため撤回する。R5は非OSS扱い。今回は外部ソースをコピーしていない。

## 3. 検証素材：非ボクセル魔道士

[元の生成コード](../tests/fixtures/nonvoxel_mage/build_mage.py)を追加した。Python 3.13.5 / NumPy 2.3.5 / Trimesh 4.11.1 / SciPy 1.17.0 / Pillow 12.3.0で生成。楕円体、リング間の三角形接続、掃引チューブ、曲面シェルから構成し、ボクセル格子・Blender・画像生成AI・外部アセットを使用していない。曲面法線、金縁、目、杖、帽子、左右非対称、マントを比較対象とする。

| 項目 | 値 |
|---|---|
| GLBサイズ | 291,792 bytes |
| 頂点 / 三角形 / 部品 | 7,854 / 15,448 / 65 |
| 材質 | 19種類、PBR baseColorFactor、画像テクスチャなし |
| 座標 | Y-up、正面+Z、地面Y=0、帽子込み全高1.88m |
| リグ・モーション | なし（静止画PoC専用） |
| 検査 | 再読み込み65メッシュ/15,448三角形、有限頂点、全構成部品watertight。部品同士の意図的な交差あり、単一のBoolean union済み形状ではない |
| 元GLB SHA-256 | 2d2a45b9204d230d0ade2820aec8b1d79244dbd0c7fddc2dab589c3ec11fb1d2 |

元の生成環境で別ディレクトリから再生成し、GLBのSHA-256完全一致を確認済み。OS・ライブラリ・BLAS差でバイト一致しない場合はgeometry/material/normal等の比較と理由を記録。Khronos公式validatorは未実行。今回の接続では元バイナリを直接転送できなかったため、Gitには元の生成コードを同一blobで収録し、GLBは別途渡した元ファイルを配置するか、以下の手順で生成する。既存.gitignoreのバイナリ除外方針を変えない。

PowerShell（repo root、fixture用の独立環境。既存venv/PACを変更しない）:

    py -3.13 -m venv .venv/mage_fixture
    $p = '.\.venv\mage_fixture\Scripts\python.exe'
    & $p -m pip install numpy==2.3.5 trimesh==4.11.1 scipy==1.17.0 Pillow==12.3.0
    New-Item -ItemType Directory -Force outputs/nonvoxel_mage | Out-Null
    Copy-Item tests/fixtures/nonvoxel_mage/build_mage.py outputs/nonvoxel_mage/build_mage.py
    & $p outputs/nonvoxel_mage/build_mage.py
    Get-FileHash outputs/nonvoxel_mage/nonvoxel_mage.glb -Algorithm SHA256

生成コードは自身と同じディレクトリにGLB、manifest、320px四方向透過PNG、previewを出力する。CPUプレビューはraylib出力ではなく簡易Lambert系照明。96pxの比較は元キットでは最近傍縮小、PACなし。厳密なA/B比較は同一Sprite Bakerから出力する。

## 4. PAC側の既存コードと接続点

- [既存PAC呼び出しラッパー](../scripts/run_pac_core.py): PAC_ROOTの読み取り専用参照、pre_aligned、共有palette抽出、region/nearest、detail level、baselineとmetrics。
- [PixelTileCompiler](https://github.com/hal508986-crypto/pixel-Asset-converter/blob/main/src/pixel_tile_compiler/pipeline/compiler.py): region map、structural analysis、palette、character detail、cluster/diagonal処理。キャラクター用分岐がすべての一般cleanupを通るとは限らないため実際の分岐を確認。
- [character_detail.py](https://github.com/hal508986-crypto/pixel-Asset-converter/blob/main/src/pixel_tile_compiler/pixelizer/character_detail.py): simplify_character_detail の protected_mask、alpha完全維持、輪郭接触部/高コントラスト部の保護。既存引数はあるが現行ラッパーがGLB由来マスクを渡すわけではない。
- [temporal_stabilize.py](https://github.com/hal508986-crypto/pixel-Asset-converter/blob/main/src/pixel_tile_compiler/pixelizer/temporal_stabilize.py): RGB距離ヒステリシス、既存パレット内の前フレーム色、alpha/輪郭色を保持。同一画素位置の比較であり、物体追跡・動き補償ではない。
- [map/compiler.py](https://github.com/hal508986-crypto/pixel-Asset-converter/blob/main/src/pixel_tile_compiler/map/compiler.py): 周辺コンテキストと共有パレット。将来の4方向MAPベイク候補、今回のPoC範囲外。
- [sprite_baker.cpp](../viewer/src/sprite_baker.cpp): 固定正投影/ppm/pivot、--yaws、--mode/--maps、SSAA、albedo/normal/depth。現行コードはbaseColor textureをPOINT/CLAMPに設定するため通常GLBのテクスチャサンプラーを将来区別する。

Geometry-aware PACは新規提案であり既存機能ではない。既存のPACは無改変の読み取り専用で比較し、効果確認後に別PRで拡張を検討。

## 5. 実装・検証ロードマップ（NVP-P1〜P5）

### P1 — 汎用メッシュ入力と基準画像
- 魔道士GLBの元hash確認、Khronos validator 0/0を確認してから進む。
- 現行Sprite Bakerで静止画。0/45/90/.../315°、仰角30°、既存ppmと固定pivot。32/48/64/96/128px相当の基準高さを比較（キャンバス寸法と本体高さは別）。杖、帽子が切れない余白。レンダラーがリグなしGLBを受け付けない場合は原因を監査しstatic pathを追加する。
- 通常GLBのnode transforms、mesh/material、baseColorFactor、vertex normals、UV、sampler、透明・両面、スキニング非対応の範囲を明記。fixtureにはtexture/alpha/rigがないのでそれらの対応を実証したとしない。
- 例（実際のCLI名は現行実装に合わせる、数値は試験案）:

    viewer\build\sprite_baker.exe --model outputs/nonvoxel_mage/nonvoxel_mage.glb --out outputs/nonvoxel_mage/bake64 --width 128 --height 128 --ppm 41.625 --pivot 64,110 --elevation 30 --yaws 0,45,90,135,180,225,270,315 --maps cel,albedo,normal,depth --depth-near 4 --depth-far 12 --ao-baked none

- ゲート: GLB不変、欠損・切れ・左右反転0、全方向の杖・顔の可読性、補助マップとカバレッジの一致。必要に応じて既存profileの寸法を確認して修正。

### P2 — 直接低解像度 vs PAC
同一カメラ、姿勢、ppm、キャンバス、光、元GLBで比較。倍率4xの高解像度キャプチャでは投影範囲を固定し、論理pixel中心を揃える。独立したCPUプレビューを混ぜない。

| ケース | 処理 |
|---|---|
| A | 既存D_cel_outline / direct低解像度 |
| B | 高解像度 → nearest＋同一予算の減色 |
| C1 | 高解像度 → PAC pre_aligned / region / shared-palette |
| C2 | Aの低解像度albedoにPACの色処理だけを適用（alpha、位置、depth/normalを維持） |

- 16/24/32色、sparse/balanced/detailedを段階的に比較。各方向・比較方式に同じ共有パレットを使う公平比較と、各方式独自に最適化した比較を分ける。
- PAC_ROOTと既存venvを確認。run_pac_core.pyの --inputs/--outputs/--work-dir/--canvas/--palette/--pixelization region/--input-mode pre_aligned/--shared-palette を利用。現行ラッパーは正方形canvas指定で再正規化があり得るので、ピボット変動を計測し、厳密な比較では下位処理を直接利用する。現行PACを変更しない。
- ゲート: 原寸/整数倍contact sheet、palette数、孤立色px数、micro-cluster数、輪郭IoU、重要部位の可視px数、接地差、実行時間。画質は定量指標のみで判断せず、同条件のブラインド目視。低解像度投影との差がなければDを保留。

### P3 — Geometry-aware PAC（仮説検証）
- 高解像度albedo/normal/depth/material or part IDを同一サンプルで出力。魔道士のnamed meshから杖、瞳、帽子縁を識別。IDは整数扱い・補間禁止。
- protected_maskを簡略化に伝える。材質/法線/深度の不連続を越えた色クラスタ結合を抑制。IDは形状境界の手掛かりであり意味的な重要度は別タグで管理。
- 色だけの処理を最初に検証。形状編集ありの場合は、各出力pixelを対応する元可視面サンプルへマッピングし、color/normal/depth/IDに同じ代表面を選ぶ。異なる面の深度平均禁止。法線を色と同じ減色に掛けない。新しい輪郭は最寄り有効面の深度を明記して付与。HDR/linear vs sRGBを区別。
- ゲート: alpha/座標保持ケースのcoverage差0、法線と深度の元対応一致、既存P3/P4深度順序回帰。部位保護の有無を比較し、過剰な細部保護でノイズ化しないこと。

### P4 — アニメーションと入力多様性
- 権利確認済みの非ボクセルrigged GLB（通常のskin weights、UV付き）と、建築/モンスター、低品質AI生成等を別fixtureとして用意。魔道士はstaticなのでアニメーションゲートに使わない。生成AIの品質向上を保証しない。
- 8方向、12/16fps、全clip共有palette、manifest/atlasの既存契約。PACの色安定化をON/OFF比較し、ループ終端・輪郭・本物の動き・部位境界の残像を評価。motion vector/part IDを使う拡張は後続。
- 3D側のスキニング/アニメーション情報と2D側の連続時刻を一致させる。既存Ph5切替・イベントの回帰を実施。

### P5 — 統合と運用判断
- 同一GLBから従来Sprite Baker、PAC静止/連番、geometry-aware版を選択できるprofile/manifestを設計し、既存レンダラーへ再照明用atlasを供給。入力のボクセル/非ボクセルを区別せず、材質やgeometry能力で制限を宣言。
- 高精細マスター(256/512vox)と通常mesh、低密度リアルタイム版、Pixel版の選択を別軸として設計。3D→2D→3Dの見た目の一致はgeometry-aware版で別途比較。
- 既存P5のアトラスVRAM問題（平均約92MiB/asset）を悪化させないこと。圧縮/streamingは独立研究とし、normal/depth量子化の精度を保護。
- 成果物: 再生成コマンド、比較画像、metrics、asset source hash、採用/不採用判断、対応GLB範囲。将来のMAP4方向ベイクやVFXへの展開は別フェーズ。

## 6. 未解決・今回の範囲

今回の変更は研究計画と独立fixture生成コードだけ。既存PAC、Sprite Baker、renderer、依存、既存品質規約の変更なし。GLB作成と同環境再現性は確認済み、公式validator、現行raylibとPACでの実機検証、アニメーション、テクスチャ付きGLB、外部OSSのビルド・導入は未実施。既存の3D→2D変換を守りながら差分を検証する。

コード駆動造形のメリットは入力が数式・形状定義で編集可能であること。Voxel / parametric mesh / SDF / CSGを用途別の造形方式として共存させ、GLBを共通中間表現として扱う。最終的な画風は造形方式だけでなく、Pixelizerの投影・領域・パレット・輪郭制御によって選べるかを研究する。
