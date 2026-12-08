# Voxel → Animated Pixel → HD-2D風 Hybrid：実装ロードマップ

設計日: 2026-12-08  
状態: 提案・全フェーズ未着手  
関連: [先行調査 #2](voxel-to-hd2d-research.md)、[リグ研究 #1](agent-voxel-rig-animation-research.md)、[GLB/VFXプレイブック](procedural-glb-and-vfx-playbook.md)、[統合ガイド](../INTEGRATION_GUIDE.md)。

## 0. ゴール・境界・実施規則

同一のプロシージャル造形/リグ付きGLBを正本として、従来2Dゲーム向けスプライト、動的照明付きスプライト、既存3Dシーンとの混合描画、任意タイミングの2D/3D切替を実現する。既存ボクセル表現を置換しない。既存の Phase 1–8 と混同しないよう実装タスクIDは HD2D-P1〜P5 とする。

- Windows x64 / C++17 / raylib 5.5 / OpenGL 3.3を維持。Blender・Godot・Unityへの移行、学習モデル、外部APIは必須にしない。
- 既存GLBの密度、骨格、座標、Khronos 0/0ゲートを変えない。GLBを読み取り専用とし派生物は別ディレクトリに出力。元データのハッシュを保存。
- 既存ビューワーの描画・リグの共有化は最小限とし、既定モードの挙動を保つ。既存CLIとベンチマークを回帰検証。
- 各フェーズを独立した実装PRにする。受入ゲート合格・画像確認・計測結果・未解決事項の記録後に次へ進む。未測定を合格扱いしない。
- 数値は下記の初期提案であり実測値ではない。調整する場合は理由と比較結果を記録。Phase 1で基準を確定する。
- 作業開始前の棚卸し: 公開ツリー/ローカルの差、実行可能なGLB・クリップ、ビルド手順、raylib 5.5のAPI、GPUとOpenGL上限。剣士、長槍または弓兵、四足モンスター、発光/浮遊敵、樹木/壁/階段を可能なら用意。非公開資産を無断コミットしない。再現用に権利確認済みの簡易フィクスチャも作る。

## 1. 共通データ・座標・レンダリング契約（提案）

正本 → sprite_baker（オフスクリーン）→ RGBA/補助マップ+manifest → sprite renderer → 既存シーン/ゲーム。

候補構成（新規実装時に確定する。今回はdocsのみ）:

- viewer/src/sprite_baker.cpp: バッチCLI、共通モデルロード・スキニング。
- viewer/shaders/sprite_{albedo,normal,depth,relight}.fs: パスごとに独立、後から必要ならMRT化。
- configs/sprite_render_profiles.json: カメラ、出力解像度、投影倍率、パレット、フィルタ。
- scripts/export_sprites.py: 連続バッチ、manifest検査、contact sheet。
- outputs/sprites/<asset>/<profile>/: 派生PNG、atlas、manifest、検証ログ（生成物は原則git管理外）。

### 1.1 カメラとピボット

- GLBは右手系Y-up、正面+Z、接地Y=0を前提に現物を監査。原点/スケールの正規化は一度だけ。
- 正投影。yawは正面方向を0°とし、8方向は45°刻み。回転符号と名前を軸マーカーのテストで確定する。上下仰角は現行クォータービューに合わせる（候補30°〜35.264°）。
- 全アセット共通のpixels-per-meterと固定ピボットを採用。32/48/64/96pxの比較は基準人型の画面上の高さの目標で、出力canvasサイズとは区別。大型ボスや武器は余白・canvas拡大で対応し、フレームごとの自動拡大縮小は禁止。
- 足元原点は全フレーム共通。空中モンスターは基準地面と見た目の浮遊オフセットを区別する。武器の全軌跡からクリップ単位で余白を確定し、切れを許さない。
- GPU RTのY反転は1回だけ。PNGの原点は左上、座標はpixel center基準。全補助マップのサンプリング位置・矩形・ピボットは一致。

### 1.2 パスとフォーマット

| 出力 | 初期仕様 |
| --- | --- |
| color/albedo | RGBA8 PNG、色はsRGBとして宣言、alphaは0/255（MVP）。既存AO焼込み色なら bakedColor と明記。照明付きプレビューは別出力 |
| normal | RGB8 PNG、カメラ基底の単位法線を N*0.5+0.5 で格納。linear dataとして扱い、alphaはcolor参照。復号後正規化 |
| depth | 初期案は16bit grayscale PNG、またはR/Gへの明示的16bitパック。正投影のカメラ方向の線形距離を固定near/farで正規化。読込経路でビット深度保持を検証 |
| AO | 独立に取得可能な場合のみR8。取得不能なら省略、焼込み済みの色へ二重適用しない |
| emissive/material/bone ID | P3以降の任意拡張。素材の定義がない場合は推測で生成しない |

法線・深度・IDはsRGB変換、減色、線形フィルタ、ディザ、PNG最適化による値変換を禁止。輪郭ピクセルは別マスク、または近傍表面と対応する補助値を明示する。色/深度で異なる可視面を選ばない。全パス同一姿勢・同一投影・同一カバレッジを保持。初期はMSAAなし・同一サンプル位置の複数パス。

manifest（schema version付きJSON）必須項目: source GLB SHA-256、baker version/commit、profile hash、座標/単位、pixel-per-meter、canvas W/H、pivot XY、camera基底・投影・yaw/elevation、depth near/far/encoding、色空間、map種別、clip name/duration/loop、fps、frame timestamps、方向、atlas page/rect、root motion方針、イベント、装備variant、AO焼込み有無。生成に必要な入力を記録し、同一入力/同一環境の再現性を検証する。

### 1.3 CLIイメージ（未実装）

    sprite_baker.exe --model swordsman.glb --profile quarter64 --directions 8 --fps 12 --maps color,normal,depth --out outputs/sprites/swordsman

最初は固定グリッドatlas + JSON。全マップで同一レイアウト。1px以上のpadding/gutterを検討し、隣接フレームからの色混入をテストする。NEAREST + CLAMP_TO_EDGE、mipmapなしを基本。必要になればstb_rect_packを監査後採用。

## 2. HD2D-P1 — Voxel to Sprite（静止画）

目的: 現行GLBの低解像度投影でドット絵として成立するか。ここでルックとサイズの基準を確定する。

### 実装スライス
- P1-S01: 実行環境とfixtureの棚卸し、既存 quarter_viewer のビルド/代表キャプチャ、回帰ベースライン。shader/FBOとスキニング経路確認。
- P1-S02: 独立CLIまたはviewerの独立モードで透明背景RT、固定正投影・固定ppm・ピボット、PNG出力、GLB入力ハッシュとmanifest。32/48/64/96px相当を4方向出力。
- P1-S03: 表現A=unlit＋固定palette、B=既存cel、C=高解像度からのcoverage-aware縮小＋減色、D=1px輪郭。色のみ減色、alpha境界を明確に。過度な輪郭で顔が潰れない設定を比較。ディザは原則off。
- P1-S04: 同一元モデル/姿勢のcontact sheet（原寸・整数倍拡大）、pixel cluster/顔・武器・足元の目視評価、profile決定。任意でVoxel2Pixel/Godot Pixel Rendererを別ツールとして比較。

### 成果物・ゲート
- [ ] 剣士1体と別形状1体、4解像度×4方向。透明PNGと再現用profile/manifest。
- [ ] alpha二値、余白切れ0、色数が設定上限内（減色有効時）、固定接地点誤差≤1論理px、Y反転/左右反転0。
- [ ] 同環境で再実行したデコード済みpixel hash一致（非決定的処理がある場合は記録して修正）。
- [ ] 原寸で顔・武器・シルエットが判別可能。人の目視承認と設定値の記録。
- [ ] 既存GLBハッシュ不変・validator 0/0、既存viewer回帰合格。

## 3. HD2D-P2 — Animated Sprite（8方向＋全モーション）

目的: 元のリグを活かしてアニメーションスプライトを量産する。

### 実装スライス
- P2-S01: GLBから実際のclip名/長さ/loopを取得、時間サンプリングとGPUスキニングの一致。初期12fps、比較8/16/24fps。ループの終端重複を避け、非ループは終端含有方針を明記。Idle/Walk/Attackを必須、Damage/Deathは存在時のみ。
- P2-S02: 8方向×各フレーム、武器/髪/装備込みの固定canvas、clipの最大投影範囲と共通ピボット。root motionをモデル内か外部移動か明示し二重適用を防止。
- P2-S03: atlas生成、フレームduration、イベント（impact/footstep等、既存定義または明示的な手入力）、preview再生、direction indexの規約。既存クリップを勝手に改変しない。
- P2-S04: 静止画と動作のちらつき検証。ピクセルグリッドの安定化、固定カメラ、輪郭の時間的一貫性、フレーム間の色パレット固定。足接地区間のみ足滑り評価。浮遊/ジャンプは別扱い。

### 成果物・ゲート
- [ ] 人型2種（異なる武器）、非人型1種を8方向で出力、欠損・フレーム矩形重複・切れ0。
- [ ] source姿勢/時間とmanifest一致、ループ継ぎ目の余計な重複なし、非ループ終端再生正常。
- [ ] 固定ピボット、接地区間の追加投影誤差≤1px（元GLBの足滑りと区別）。意図したジャンプ/浮遊を失わない。
- [ ] 静止ポーズの連続フレーム差0。動作中のalpha/輪郭変動をcontact sheet/GIFで比較し、顔・武器の瞬間消失を目視検査。
- [ ] 元GLBのアニメイベント時刻と出力イベントの誤差が1表示フレーム以内。実行時イベントは連続ゲーム時間で管理。
- [ ] アトラス使用量、ベイク秒数、GPU制限・最大ページ数を記録。

## 4. HD2D-P3 — Relightable Sprite（法線・深度）

目的: 平面スプライトに3D形状由来の光と表面情報を持たせる。P3では固定視点での材質・受光を完成させ、シーン遮蔽はP4で統合する。

### 実装スライス
- P3-S01: color / normal / linear depthの独立shader pass。GLBにAOが焼込み済みか診断。法線に正しいスキニングとinverse-transpose（必要時）を適用し、カメラ基底に変換。
- P3-S02: normal mapとworld lightを共通座標に変換、Lambert/半球ambient/3段階celを比較。点光源位置はピクセルの深度から復元したworld positionを使う。影やspecularの精密さは別途評価。
- P3-S03: 透過・輪郭、深度量子化、色空間のテスト。箱/球/斜面の既知の法線と深度を用いて左右/上下の符号を検証。単層深度と真の3Dを同じ投影で比較。
- P3-S04: 同じキャラに松明、移動光源、魔法VFXを当てる。必要ならemissive/material ID、AOの独立パスを追加。既存VFX光源と描画粒子を区別。

### 成果物・ゲート
- [ ] color/normal/depthで全方向・全フレームの矩形、pixel origin、可視マスク一致。欠損・NaN/Infなし。
- [ ] 既知の軸法線の復号角度誤差≤2°（RGB8量子化を含む）、深度は参照値に対して≤1量子化ステップを基本。実機GPUの誤差を記録。
- [ ] 同一面に対して逆方向の光が正しく陰になる。移動光源で鎧・髪の面の向きが認識できる。AO二重適用なし。
- [ ] 単層深度の見えない背面/視点変化の限界を記録。未対応のマップをmanifestで必須にしない。
- [ ] 3D直接描画と並列比較、画質差の記録、P4への入力契約確定。

## 5. HD2D-P4 — HD-2D風 Mixed Rendering（3D地形＋2Dキャラ）

目的: 既存quarter_viewerの地形・影・DoF・VFXに深度付きキャラクターを統合。

### 実装スライス
- P4-S01: 既存3Dシーンにカメラ平面と整合するsprite quadを配置。固定カメラ・正投影を前提に、方向に応じたatlas frameとpivotを適用。常時カメラ正対の板の向きとキャラの向きを混同しない。
- P4-S02: opaque/alpha-cutoutの同一深度バッファへの描画。sprite fragmentごとに深度からworld位置を復元しclip z/wをOpenGL window depthへ変換してgl_FragDepthへ出力。距離をそのまま代入しない。色/alphaと同じpixel center。通常の板深度との比較。
- P4-S03: 影の受光と投射を別々に実装。まずcontact shadow、次に必要な場合GLBのshadow-only proxy/簡易meshを比較。光源からの深度をカメラ深度と混同しない。透明VFXはdepth test on/write offを基本、順序を検証。
- P4-S04: pixel-perfect描画（整数倍率/固定論理解像度/カメラsnap）、3D背景のみ高解像度＋sprite低解像度方式と全シーン低解像度方式を比較。DoF/bloom/hazeがalpha境界を汚さないように処理順を評価。UIは最終解像度で描画。
- P4-S05: 森/洞窟の最小ジオラマから30×30/60×60シーンへ。1/10/100体、9×9 VFXの同条件計測。spriteのquad/atlas batchingは必要に応じて導入。

### 成果物・ゲート
- [ ] 木・壁・階段・橋・複数spriteで前後関係を検証（立ち位置による前/後、部分遮蔽、交差、別高度、浮遊）。既知の深度順序テスト誤り0。
- [ ] 輪郭の透明部分が地形を遮蔽しない。影・DoF・VFXの前後関係を目視承認。
- [ ] 固定カメラでの再描画差0、1論理px単位の移動時のちらつき比較。任意カメラ回転はP5で扱う。
- [ ] RTX3070級と利用可能なiGPUで1280×720、同一シーン・体数・VFX・影・画質設定、VSync条件を固定し平均/p95/p99 frame ms、1% low、draw calls、VRAM、atlas量、GPU時間を記録。60fps（p95≤16.67ms）を初期目標とするが達成の保証はしない。
- [ ] 既存3Dモードとの同条件A/B結果に基づき採用判断。速度が下がっても画質価値と原因を明示し、無理に優位性を主張しない。

## 6. HD2D-P5 — Hybrid Rendering（同一キャラの2D↔3D）

目的: 通常時はスプライト、必殺技・カットイン・カメラ回転時はGLBという表現を実証。選択可能な描画方式として提供する。

### 実装スライス
- P5-S01: キャラID、GLB hash、装備variant、clip time、world transform、向き、root motion、イベント履歴を共通状態化。rendererは表示専用で戦闘/当たり判定/イベント処理を持たない。
- P5-S02: sprite/GLB renderer切替を同じ状態・アニメーション時刻で行う。切替の同期誤差、pivot、視覚サイズ、パレット、光、影を比較。任意角のカメラに対する単層spriteの破綻を避け、3Dへ切替後にカメラを回す。
- P5-S03: 必殺技カットインのデモ。通常→攻撃予備動作→3D切替→既存VFX→復帰。cut、短時間のマスク/フラッシュ等を比較し、両方の描画が重なるときのdepthとshadowを制御。イベントは一度だけ実行。
- P5-S04: 実験的な距離LOD、複数体、asset streaming。方向変化のhysteresisと切替閾値を検証。必要時はリアルタイム低解像度3Dを第3モードとして比較。装備組合せ爆発を防ぐため優先variantのみベイク、未知variantは3D fallback。
- P5-S05: 自動回帰/ベンチ、再生成手順、運用ガイド。採否を決め、成果が十分なら既存プレイブックへ正式反映またはSkill化。一般的なゲームエンジン化は範囲外。

### 成果物・ゲート
- [ ] 同じキャラのIdle/Walk/Attack中に往復切替、足元と接地姿勢の投影差≤1論理px（同一カメラ・同一方向で比較）、任意カメラは3Dで処理。
- [ ] アニメーション時刻、root transform、武器装備、パレット、体力等のゲーム状態が維持される。100回往復でイベント欠損/二重発火/状態リセット0。
- [ ] 通常→必殺技→通常の録画、切替時の光/影/輪郭/スケールの違和感を目視確認。読み込み待ち/VRAM上限時は安全なfallback。
- [ ] 同条件で3Dのみ/2Dのみ/HybridのGPU/CPU時間・VRAMを比較。切替時スパイクを別記。60fps目標、既存3Dモード回帰合格。
- [ ] 生成規約、manifest、テスト、サンプル、採否判断が揃い、第三者が再現できる。未解決事項は明示。

## 7. 共通テストと容量設計

初期見積例：8方向×5クリップ×平均8フレーム=320フレーム。64×64、4 mapを全てRGBA8で展開すると約20 MiB（320×4096×4×4 bytes）、padding/ページ余白/圧縮/アセットvariantは別。実際のclip長とfpsで計算する。GPUの最大texture size、ページ切替コスト、VRAM、ディスクPNG圧縮率を個別に記録。巨大武器やボスは別profileにする。

必須検証ログ: source hash、git SHA、GPU/driver/OS/GL version、解像度、fps、方向/姿勢、設定hash、ベイク時間、最大テクスチャ寸法、出力bytes、回帰結果、原寸/拡大contact sheet、実機録画。負のテストとして欠損GLB、clipなし、壊れたatlas/manifest、GPU上限超過、異なるsource hashを扱う。

| リスク | 対策 / 判断時期 |
| --- | --- |
| 低解像度で顔・武器が潰れる | Ph1でprofileと輪郭を決める。必要なら元の造形にLOD差分 |
| frame jitter/接地ぶれ | Ph2で固定ppm/pivot、時間とピクセルグリッド検証 |
| AO焼込みと再照明の衝突 | Ph3でraw albedoの有無を監査、bakedColorモード |
| 単層深度の限界・影の不一致 | Ph4固定投影、shadow proxy。多層impostorは必要性を確認後 |
| atlas/装備variant容量 | Ph2/5で予算とLRU、優先variant、3D fallback |
| raylibバージョン差・GL状態漏れ | Ph1/4で5.5のヘッダ/実機確認、FBO/viewport/depth/blend復元 |
| 2D/3D切替のイベント重複 | Ph5で単一時刻・単一イベントディスパッチャ |

## 8. 最終成果物・実行順序

P1 → P2 → P3 → P4 → P5。各PRは前フェーズの検証ログへリンクし、変更範囲・再現コマンド・失敗事例・画像/計測・次フェーズの前提を記載する。P1でルックが成立しない場合は解像度/造形の見直しを先に行う。P3の深度が不十分ならP4は通常sprite＋影proxyの限定版を比較し、P5はP4の機能ゲートと状態同期ゲートを満たしてから進む。

今回のdocs PRは調査とロードマップのみ。新CLI、shader、設定、依存、テスト、アセットのいずれも追加していない。実装と実機検証は後続の各フェーズで行う。
