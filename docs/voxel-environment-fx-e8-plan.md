# Environment FX E8 計画 — HD-2D 統合と制作導線

2026-12-11 に Environment FX の E8 を E8.0〜E8.3 の成果で締めた。以下の第1〜8節は着手時の監査・基準・計画を記録し、実績と持ち越しは [第9節](#9-e8-の終了記録) にまとめる。

## 1. E8 の目的と既存資産

E1〜E7で増えた環境表現を、既存の3DとHD-2D hybrid双方で扱える制作単位へまとめる。新しいレンダラーを作るのではなく、版管理可能な環境設定を定め、各描画経路が対応できる設定だけを安全に消費する。最終的に制作担当者または第三者エージェントが、新しいバイオームを同じ契約で作成・検品できることを目指す。

再利用できる既存の入口:

- 3D環境アセットは [`configs/envfx_schema_v1.json`](../configs/envfx_schema_v1.json) と `configs/envfx/*.envfx.json` を使う。材質分類、表面パラメータ、アンカー等はGLBから分離した宣言的sidecarにある。
- シーン天候は `scene.weather.json` のweather v1を使う。`presets`、初期状態、遷移、雨・雪・濡れ・凍結・足跡のopt-inがあり、時刻から状態を決定できる。例と回帰は [`envfx_weather_loader.h`](../viewer/src/envfx_weather_loader.h)、[`envfx_weather.h`](../viewer/src/envfx_weather.h)、[`envfx_weather_test.cpp`](../viewer/tests/envfx_weather_test.cpp)。
- HD-2D Phase 4の [`scripts/make_hd2d_presets.py`](../scripts/make_hd2d_presets.py) はdiorama / field / caveのシーン仕様を生成する。これは照明・配置・アクターを含む別形式で、weather v1や環境アセットsidecarの共通エディタではない。
- E6/E7の画像確認用ギャラリーは表示・配信導線として再利用可能。現時点で編集・保存・検証を行う環境エディタではない。
- 追跡コードから共通の環境エディタは見つからなかった。新たな依存を入れる前に既存のJSON形式とギャラリーの閲覧導線を使う。

## 2. 現行基準の撮影と実行条件

現行mainのコードで3Dとhybridをビルドし、同じ30×30 Fieldの地形を使う出力を `outputs/envfx/e8/` に作成した。原寸画像はすべて1280×720 PNG。

| 経路 | 撮影結果 | 条件・観測 |
|---|---|---|
| 3D / EnvFX表示 | [field30_3d_envfx_on.png](../outputs/envfx/e8/field30_3d_envfx_on.png) | `quarter_viewer.exe`、`field_30x30_envfx.scene`、`--envfx 1 --haze --dof 0 --envfx-time 2.0`、正投影幅25、注視点 `(15,0.8,15)`。読み込みログは1273配置、41 GLB、58静的バッチ＋リグ1、読込tri 630,430。 |
| 3D / 全EnvFX OFF | [field30_3d_all_fx_off.png](../outputs/envfx/e8/field30_3d_all_fx_off.png) | 同一scene、時刻、画角で `--envfx 0 --outline-mode off`。このOFF画像は既存基準ではなく今回撮影した比較用で、既知のE6/E7 OFF回帰記録は各報告のRGB差分を参照する。 |
| HD-2D hybrid | [field30_hd2d_hybrid.png](../outputs/envfx/e8/field30_hd2d_hybrid.png) | `hd2d_hybrid_viewer.exe --hybrid-mode hybrid --units 10`。キャラ・接地影を確認する固定近景。P5 fieldレンダラーのカメラと時間進行を使用し、3D全景のカメラは共有していない。地形素材・配置は同じ30×30 Fieldだが、表示条件を一致させた画素比較ではない。 |

撮影前に [`viewer/build.ps1`](../viewer/build.ps1) と [`viewer/build_hd2d_hybrid.ps1`](../viewer/build_hd2d_hybrid.ps1) を実行し、通常版・dGPU版とも成功した。3Dの読み込み時にraylibから一部GLB indexをu32からu16へ変換する警告が出たが、撮影は完了した。警告のデータ影響はこの基準撮影で監査していない。画像生成は実行できた。3D経路のこの撮影ではGPUベンチを取得していないため、FPSを記録しない。

Hybridの短い動作確認値は [field30_hd2d_hybrid_benchmark.json](../outputs/envfx/e8/field30_hd2d_hybrid_benchmark.json)。Intel UHD Graphics 630 / OpenGL 3.3.0 / 1280×720 / VSync OFF、10体、120 warmup・20測定フレーム、通常品質。区間中は9スプライト・1モデル・接地影10、描画callは894〜899。フレームp95 21.350ms、GPU p95 12.222ms。20フレームの短い撮影用ベンチで、アトラス転送も区間に含む。E8合否や定常性能の主張には使わない。既存E6/E7で記録した実表示約29/30Hz・720p UHD 630の測定と、60fps推奨条件を引き続き基準とする。

基準画像は同じ地形でもカメラ・描画負荷・輪郭・照明・環境sidecarが異なる。E8最終比較では同一のmap、カメラ、解像度、seed、環境時刻を設定可能にしてからAB比較する。今回のHybridベンチは近景の初回アトラス転送を含み、3Dのロード/キャプチャログと処理段階も異なるため、draw callやFPSを直接比較しない。

## 3. 描画経路の対応関係と未接続

現行実装の確認先は3Dの [`viewer/src/main.cpp`](../viewer/src/main.cpp)、[`viewer/src/voxel_postfx.h`](../viewer/src/voxel_postfx.h)、[`viewer/src/outline_targets.h`](../viewer/src/outline_targets.h)、[`viewer/shaders/`](../viewer/shaders/) と、Hybridの [`viewer/src/hd2d_hybrid_viewer.cpp`](../viewer/src/hd2d_hybrid_viewer.cpp)、[`viewer/src/hd2d_hybrid_field.inl`](../viewer/src/hd2d_hybrid_field.inl)、[`viewer/src/hd2d_p4_pipeline.inl`](../viewer/src/hd2d_p4_pipeline.inl)、[`viewer/shaders/hd2d_*.fs`](../viewer/shaders/)。

| 項目 | 3D quarter_viewer | HD-2D / P5 hybrid | E8で共有するもの |
|---|---|---|---|
| 影 | 深度shadow map、影用の不透明描画、環境遮蔽とDoF/Haze | Field地形へのcontact影。P4シーン側にはcontact/proxy影があり、Hybridのモデル・sprite切替はshadow proxyをフェードする | 設定名、品質段階、同じ基準シーンと受入画像。影シェーダーやmapは別実装のままにし、Caster範囲・接地・輪郭との関係を双方で確認する |
| 深度 | 3D geometryの深度targetをpost effect・遮蔽に使う | 深度付きspriteが深度値を復元して地形深度へ書き、3Dと相互遮蔽する。キャラ深度targetを輪郭合成にも使う | 深度順序の試験シーン、同じ視点・前後関係、深度精度の許容条件。GPU形式や座標復元実装は各経路で維持 |
| 輪郭 | `outline_targets`のIDマスクとスクリーン空間post outline | Hybrid actorの色・深度を一度合成するoutline pass。HD-2D P4は地形outline mask/postも持つ | 色（`#120A16`）・見え方・対象の設定意図と画像基準。マスク形式や輪郭シェーダーのコード共有はしない |
| 最近傍 | GLBパレット／アトラステクスチャをPoint filterに設定 | Hybrid scene render targetはPoint filter。sprite atlas samplingと整数倍率upscaleもピクセル境界を保持 | presetの`pixel_sampling`設定と、原寸・整数倍率でのにじみなし検証。各Textureの初期化先は別々に監査 |
| 雨・雪・霧・濡れ・凍結・足跡 | weather v1とEnvFX asset sidecarを読み、静的マテリアル、草木、水面、粒子、天候postへ反映 | P5 Hybridは独自Field・actor・VFX rendererであり、weather v1、EnvFX asset sidecar、雨雪粒子、E7 ground stateをロードしていない | 初期は共通の宣言データと時間/品質入力まで。効果の各経路への追加は一種類ずつ、OFF回帰付きで行う |

両方ともOpenGL 3.3 / GLSL 330と画面色・深度の概念は使うが、GLSLプログラム、scene loader、shadow pass、sprite depth復元、マテリアルと天候入力は別経路。共有できるのは宣言設定、時間・品質等の値、テスト条件と受入基準であり、レンダラー内部の状態・uniform・深度バッファはそのまま共通化しない。

## 4. 小さく進めるE8実装順

各段は別々に検品し、前段の出力形式を次段の唯一の入力にする。構成変更はテスト先行とし、全ビューアー書き換えや既存GLBの再生成を避ける。

| 順 | 成果 | 互換条件・ゲート |
|---|---|---|
| E8.0 基準と差分監査 | 本書、3D ON/OFFとHybridの原寸基準、描画経路表 | 完了。現行コードをビルドして実出力を生成。現ベンチは参考値として分離し、既存29/30Hzを新測定と呼ばない |
| E8.1 共通環境プリセットの契約 | 既存weather v1とEnvFX asset v1、HD-2D scene specの責務を整理した版付きpreset。scene固有の地形mask/配置/seedと、共有したい気象・時刻・品質を分離 | まず同じプリセットを3Dへ読み、従来の`scene.weather.json`未指定・値未指定・EnvFX OFFをRGB差0で維持。未知版は既存の安全な静的表示へ戻る。既存JSONを一括移行しない |
| E8.2 共有データのHybrid接続を一効果で実証 | preset ID/共有stateをHybridへ渡し、選んだ単一効果のsupported subsetを表示。カメラ・時刻・seedを固定し3Dと近景を並べる | 雨粒・水面・風など全部は一度に移植しない。E8.1のテストを先に足し、共通時間入力、未対応効果の明示的no-op、`--envfx 0`相当の既定OFFを確認。両render pathで不正データ・未知presetが落ちない |
| E8.3 環境エディタMVP | 共通presetを開く・編集する・検証する・保存する。既存galleryを結果プレビュー表示へ再利用し、3D/Hybridのプレビューを別々に呼ぶ | schema validatorを保存前に実行し、unsupported設定と範囲エラーを表示。エディタは設定値だけを書き、scene/GLB/sidecarの別データを黙って上書きしない。まず環境・プリセット・時間・品質・対応FXの最小項目に限定 |
| E8.4 第三者向けバイオーム制作ブリーフ | 入力scene/4面図と固定条件、生成asset/sidecar/配置、ライセンス・検証コマンド、期待画像を指定する独立briefと小さなサンプル | 24 vox/tile・1m・Y-up・既存Khronos 0 error/0 warning・GLB静的fallbackを維持。アセット、scene設定、presetは別ファイル。任意GLSLや未監査モデルを要求しない。第三者実行者がbriefだけで新バイオームを出力し、Validator/3D/Hybridの記録を返せる |
| E8.5 統合回帰・最終ベンチと総括 | 同じ代表map・視点・天候・時刻で3D/HybridとOFFを比較し、E0〜E8の結果・成果物・残課題を総括 | 影・深度・輪郭・Point samplingを原寸で目視し、画像差と性能を別の判定にする。60×60と配置ストレスも含める。結果をroadmapの目標・実表示条件・例外と照合する |

E8.2の最初の効果はE8.1で対応表とテストを書いてから選ぶ。既存Post/Hazeとの接続が小さいと確認できれば霧を候補とし、地面材質・水面・粒子等の新しい複雑な経路へ先に踏み込まない。小さな統合でも必ず通常表示と全効果OFFの既存画像を比較する。

## 5. ベンチと受け入れ条件

- 既存ロードマップの共通条件を維持する。UHD 630・1280×720を主要な低性能目安、RTX 3070を補足とし、GPU名、実表示リフレッシュレート、VSync、FPS制限、解像度、カメラ、品質、影、DoF、輪郭、時刻、seed、アトラスwarm stateを各結果へ記録する。
- 実機の表示基準は既存の約29/30Hzに合わせた安定30fps（33.33ms以下）。60fps（16.67ms以下）は推奨目標で、約29Hzのモニター上で60Hz達成を主張しない。VSync OFFのGPU/CPU性能計測とVSync ONの表示ペーシング確認を分ける。
- 個別効果のGPU p95増分+0.5msは観測指標として残す。単発・短区間の差だけで閾値超過や最適化原因を断定しない。EnvFX OFFの既存静的経路は同条件の既存画像/RGB差0を互換条件にする。
- 30×30と60×60実マップ、1/100/900/3600相当の対象配置を記録し、同一実行ファイル・解像度・カメラ・時刻・seedでOFF/ONを比較する。初期の最終測定は120 warmup、600以上の測定フレーム×3を目安とし、p50/p95/p99、1% low、CPU submit/sim、GPU全体と取れるpass時間、draw call（pass別）、tri、粒子・rig数、推定メモリ、ロード時間をJSON/CSVへ保存する。計測器によるGPU同期コストも明記する。
- 画像は同じmap・cameraで3DとHybridを並べ、キャラ接地、地形との前後関係、Casterとcontact影、輪郭色・太さ、原寸と整数倍Nearest samplingを確認する。短い動画またはフレーム列で時刻遷移も見て、静止画だけで揺れ・粒子の時間品質を合格にしない。
- 3DのOFF、HD-2DのOFF、未知・欠落preset、未対応効果は既存表示へ戻る。GLSL330維持、Khronos検証、既存sprite bakeのハッシュ、E6/E7テスト群、P4/P5の深度・輪郭・切替テストを最終ゲートに含める。

## 6. E7持ち越しと範囲の境界

E7の濡れ・積雪・薄氷はweather v1の任意opt-inで既存の静的地表シェーダーを使い、各OFF互換と屋根/水面除外を確認済み。足跡は最大32イベントの固定sidecar列で決定的に描画し、Walk姿勢に合わせた撮影入口もある。一方、実ゲームの`SceneWalkGrid::TryMove`、hero/allyのWalk/Attack/Idle状態機械、接地イベントAPIには未接続で、停止・旋回・空振り抑止も未検証。これは不足として明記するが、E8の必須条件へ自動追加しない。E8でゲーム移動接続を行う場合は別要件・別作業単位として合意する。

環境FXのE8ではHD-2Dへ同じ環境契約を導入し、同じマップ上で結果を比較する。Voxel-to-PixelのHD-2D Phase8（sprite bake、Atlas、hybrid LOD等）の完了記録は [`voxel-to-hd2d-final-report.md`](voxel-to-hd2d-final-report.md) に残し、本書のE8成果として数えない。

## 7. 既存段から最終総括へ引き継ぐ記録

最終報告は各段の原本を再集計し、短いベンチ結果を長時間性能へ一般化しない。

| 範囲 | 主な既存成果・参照 |
|---|---|
| E0〜E1 | [`voxel-environment-fx-e0-e1-report.md`](voxel-environment-fx-e0-e1-report.md)、発光・sidecar・静的fallbackと基準計測 |
| E2 | [`voxel-environment-fx-e2-report.md`](voxel-environment-fx-e2-report.md)、宝箱イベントと状態遷移 |
| E3〜E4 | [`voxel-environment-fx-e4-report.md`](voxel-environment-fx-e4-report.md)、マグマ・水・接続・波紋 |
| E5 | [`voxel-environment-fx-e5a-report.md`](voxel-environment-fx-e5a-report.md)、[`voxel-environment-fx-e5b2-report.md`](voxel-environment-fx-e5b2-report.md) などのE5b各報告、植生・風・輪郭・影 |
| E6 | [`voxel-environment-fx-e6-report.md`](voxel-environment-fx-e6-report.md)、雨・雪・霧・30×30/60×60複合検証 |
| E7 | [`voxel-environment-fx-e7-plan.md`](voxel-environment-fx-e7-plan.md)、濡れ・積雪・薄氷・固定足跡・撮影経路と未接続事項 |
| HD-2D Phase 1〜5 | [`voxel-to-hd2d-final-report.md`](voxel-to-hd2d-final-report.md) と [`voxel-to-pixel-hd2d-guideline.md`](voxel-to-pixel-hd2d-guideline.md)、深度・影・outline・nearest・Hybrid切替 |
| E8 | 本書と新規`outputs/envfx/e8/`の基準・統合・最終計測成果。完了後に実測値、適用範囲、未解決事項を追記する |

## 8. 再現コマンド

リポジトリルートのPowerShellで、E8出力先が空であることを確認して実行する。今回の実行は完了済み。

```powershell
.\viewer\build.ps1
.\viewer\build_hd2d_hybrid.ps1

.\viewer\build\quarter_viewer.exe --scene outputs\envfx\scenes\field_30x30_envfx.scene --envfx 1 --haze --dof 0 --envfx-time 2.0 --ortho 25 --cam-target 15,0.8,15 --out outputs\envfx\e8\field30_3d_envfx_on.png
.\viewer\build\quarter_viewer.exe --scene outputs\envfx\scenes\field_30x30_envfx.scene --envfx 0 --dof 0 --outline-mode off --envfx-time 2.0 --ortho 25 --cam-target 15,0.8,15 --out outputs\envfx\e8\field30_3d_all_fx_off.png
.\viewer\build\hd2d_hybrid_viewer.exe --hybrid-mode hybrid --benchmark outputs\envfx\e8\field30_hd2d_hybrid_benchmark.json --out outputs\envfx\e8\field30_hd2d_hybrid.png --units 10 --warmup 120 --frames 20
```

## 9. E8 の終了記録

- E8.0で30×30 Fieldの3DとHD-2D Hybridの基準画像を取得した。画像はローカルの `outputs/envfx/e8/` に保存した。
- E8.1で3Dビューアーに共通環境プリセットを接続した。旧weather sidecarと共通プリセットから得た検証画像はRGB差0だった。[プリセット契約](voxel-environment-fx-e8.1-contract.md)
- E8.2で同じプリセットをHD-2D Hybrid Fieldの高さ付き霧に接続した。霧OFF画像は基準画像と一致した。Hybridの降水・風・地表効果、同一カメラでの両経路の比較は持ち越しとする。[検証報告](voxel-environment-fx-e8.2-report.md)
- E8.3でローカル環境エディタを追加し、設定の編集、検証、別名保存と両ビューアーでの再読込を確認した。既知のP4/P5回帰2件は保存済みの `quarter_viewer.exe` ハッシュと一致せず、合格扱いとしていない。[操作説明と検証記録](voxel-environment-fx-e8.3-editor.md)
- 検品用にPNGギャラリーと、GLB・scene・weather sidecarを読み込むThree.jsライブビューアーを用意した。ライブビューアーの効果は近似表示で、ネイティブ描画の合否や性能判定には各経路の検証記録を使う。[ギャラリー運用](envfx-gallery-operations.md)

E8.4の第三者向けバイオーム制作ブリーフとE8.5の統合回帰・最終ベンチは未実施のまま持ち越す。60×60や多数配置を含む最終性能値は取得していない。
