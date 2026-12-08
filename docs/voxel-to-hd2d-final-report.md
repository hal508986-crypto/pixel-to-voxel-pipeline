# ボクセルから HD-2D への変換　最終検証と運用ガイド

Phase 1–5 の実測と再生成手順をまとめる。制作・実装の規約は [Voxel-to-Pixel / HD-2D ガイドライン](voxel-to-pixel-hd2d-guideline.md) を参照。

固定投影で大人数を表示する場合は `2d_only`、同じ戦場で先頭キャラのカットインやズーム時だけ 3D が必要なら `hybrid` を採用候補とする。少人数で装備差分や任意投影を重視する場合は `3d_only`、アトラスを持たず画面全体を整数倍率のピクセル表現に揃える場合は `3d_lowres` を選ぶ。[P5 実測表](../outputs/sprites/p5_review/p5_benchmark.md)

## 採否と測定条件

- 100 体の p95 は RTX 3070 で `2d_only` 7.48 ms、`hybrid` 7.67 ms、`3d_only` 17.47 ms。UHD 630 では順に 33.43、32.39、59.30 ms。RTX 3070 の 2D 系が 60 fps の目標を満たし、UHD 630 は 100 体で全方式が目標を超えた。
- UHD 630 の 10 体では `3d_lowres` が p95 14.40 ms、`2d_only` が 16.28 ms で 60 fps 目標を満たす一方、**`hybrid` は p95 17.64 ms（1% low 31.3 fps、切替フレーム最大 21.56 ms）で 60 fps に届かない**。低解像度化で画素処理を減らせるが、3D のメッシュ数やポーズ評価は同じなので、100 体の `3d_lowres` は p95 48.03 ms だった。
- VRAM 消費は 2D 系全体で約 303.6 MiB、3D 系で約 27.2 MiB と **約 11 倍の差** がある。2D 系のアトラスは非圧縮 RGBA8 で 1 アセットあたり平均約 92 MiB（3 アセットで約 276.5 MiB）を要するため、多数種ロスターでの `2d_only` / `hybrid` 運用には BC7/ASTC 圧縮またはオンデマンド配信の導入が前提となる。120 MiB の上限では先頭キャラの swordswoman が約 109.9 MiB を使い、他の 2 アセットは 3D に移る。上限対象はアトラスで、地形、モデル、レンダーターゲットの容量を別途確保する。
- カットイン切替演出は固定カメラでの 2D/3D 一致精度が十分高いため、本番既定は **`hard_cut`** を推奨し、`flash_mask` は必殺技強調の任意演出として扱う。
- ベンチは 30×30 Field、1280×720、VSync 0、24 フレーム予熱、180 フレーム計測、全方式で同じ配置・接地影・斬撃 VFX。GPU 計測は `GL_TIME_ELAPSED`、フレーム時間は `glFinish` までの経過時間。定常値と、Hybrid の描画所有権が実際に移ったフレームの値を別々に記録した。各ケースの切替は 2 フレームなので、切替 p95 は今回の測定区間の最大値と一致する。現在の 3D はメッシュ単位の描画で、instanced skinning やメッシュ結合を入れた実装の上限は測っていない。[P5 のフレーム単位ログへの索引](../outputs/sprites/p5_review/p5_benchmark.json)

## 再生成

リポジトリのルートで Windows PowerShell を使う。MSVC x64、raylib 5.5、Node.js と Khronos glTF-Validator、Pillow・NumPy・pytest を含むリポジトリの Python venv、既存の GLB とシーンを用意する。両 GPU の結果を再現する場合は Windows のアプリ別 GPU 設定で通常版を省電力、`_dgpu` 版を高パフォーマンスに割り当てる。スクリプトは実際の `GL_RENDERER` を照合する。

旧ビューアーを初めて用意する環境では `.\viewer\build.ps1` を用いる。Phase 5 の回帰では基準の `quarter_viewer.exe` とその入力を保持し、下記の専用実行ファイルをビルドする。ハッシュ付き回帰の再現には、P1/P4 の baseline に対応する実行ファイルとアセットが必要。

```powershell
.\viewer\build_sprite_baker.ps1
.\viewer\build_sprite_relight.ps1
.\viewer\build_hd2d_scene.ps1
.\viewer\build_hd2d_hybrid.ps1

$py = '.\.venv\Scripts\python.exe'
& $py scripts/export_sprites.py --model outputs/swordswoman/glb/swordswoman.glb outputs/slime/glb/slime.glb
& $py scripts/export_animated_sprites.py --assets swordswoman spearman slime
& $py scripts/export_relight_maps.py --assets swordswoman spearman slime
& $py scripts/build_p3_showcases.py
& $py scripts/run_p4_benchmarks_and_visuals.py
& $py scripts/run_p5_core_checks.py --viewer viewer/build/hd2d_hybrid_viewer_dgpu.exe
& $py scripts/run_p5_benchmarks_and_visuals.py
& $py -m pytest tests/test_sprite_baker_p1.py tests/test_sprite_baker_p2.py tests/test_sprite_baker_p3_maps.py tests/test_sprite_relight_p3.py tests/test_hd2d_mixed_p4_depth.py tests/test_hd2d_mixed_p4.py tests/test_hd2d_hybrid_p5_core.py tests/test_hd2d_hybrid_p5.py
```

対話プレビューのホイールでズーム、左右キーで先頭キャラの向き、X で剣士のカットインを操作する。従来の 3 体カットインは `--interactive` で起動できる。

```powershell
.\viewer\build\hd2d_hybrid_viewer_dgpu.exe --hybrid-mode hybrid --units 10 --vram-budget-mib 120 --lod-enter-3d-fovy 7 --lod-exit-3d-fovy 9 --direction-hysteresis-deg 5
.\viewer\build\hd2d_hybrid_viewer.exe --hybrid-mode 3d_lowres --units 10
.\viewer\build\hd2d_hybrid_viewer_dgpu.exe --hybrid-mode hybrid --verify-lod outputs/sprites/p5_review/p5_scenarios --vram-budget-mib 120
```

## データ契約

| フェーズ | 入力・出力・読み取り条件 |
| --- | --- |
| P1 | 正規化 GLB と `sprite_render_profiles.json` から透過 RGBA8、manifest、原寸・整数倍レビューを作る。固定正投影、共有 ppm、ピボット、方向の基底、source SHA-256、光の座標系を記録する。C1 の輪郭色は `#120A16`。 |
| P2 | `sprite_anim_profiles.json` とアニメ定義からクリップ・ループ・時刻・イベント・方向別アトラス矩形と頁番号を生成する。標準 8 方向・12 fps、セル外のパディング、固定ピボットを使う。ゲーム側イベント時刻には実時刻を保持する。 |
| P3 | 対応する色・法線・深度の RGBA8 ページを同一寸法・同一矩形で提供する。色は unlit/albedo、法線は方向の基底で復元、深度は RG の 16 bit と near/far で復号する。 |
| P4 | シーン指定から地形、アクター、照明、接地影、エフェクトを配置する。固定投影でスプライトの深度を復元し、地形と相互遮蔽を行う。カメラが焼き込み条件から外れる場合の単層深度には制約がある。 |
| P5 | `CharacterState` が asset、装備 variant、source hash、パレット、クリップと時刻、位置、向き、HP/MP を保持する。描画所有権と常駐は別状態。`EventDispatcher` がイベントをキャラとクリップサイクルごとに処理する。登録済みアトラスは `swordswoman:default`、`spearman:default`、`slime:default`。 |

`--roster <JSON>` は `units` 配列を読む。各要素の必須項目は `asset_id` と `world_pos` の 3 要素配列。任意項目は `equipment_variant`、`facing_yaw_deg`、`atlas_loading`。先頭が優先ユニットとなる。既定装備以外のタグはアトラス候補から外れ、登録済み GLB で表示する。見た目まで異なる未ベイク個体の例は `asset_id: "knight96"`。この検証用の `crimson_alt` はタグによる選択の試験で、装備メッシュの生成は行わない。

`atlas_loading: true` は 60 ティックの待機を模擬し、その間もモデルを表示する。GPU アップロードは準備済み判定の後に描画スレッドで実行する。アトラスはキャラ単位で予約し、必要な候補を優先度と最終利用順で選び、残りの容量に最近使った常駐アトラスを保持する。選択理由は `unknown_variant`、`unbaked_asset`、`atlas_loading`、`vram_budget`、`atlas_upload_failed` を区別する。

FOVY は正投影の縦幅で、先頭キャラは 7 m 以下で 3D、9 m 以上で 2D に切り替わる。区間内では現在の LOD を維持する。方向はカメラとの差を 45° ごとに割り当て、各境界を 5° 越えるまで直前の方向を保つ。角度が焼き込み方向に一致しない味方スプライトの深度はビルボード面で扱う。[LOD・フォールバックシナリオ](../outputs/sprites/p5_review/p5_scenarios/scenarios.json)

## 検証記録と修正履歴

最終実行では P1–P5 の 8 ファイルで 163 件合格（既存 157 件、追加 6 件）。両 P5 ビューアーは MSVC の `/W4 /WX` でビルドし、`quarter_viewer.exe` とキャラ・VFX の入力 GLB は SHA-256 が基準値と一致した。対象 5 GLB は Khronos 検証でエラー・警告とも 0 件。[ハッシュと Khronos 検証結果](../outputs/sprites/p5_review/p5_benchmark.json)

| フェーズ | 観測と修正 | 検証記録・レビュー |
| --- | --- | --- |
| P1 | ワールド固定光でカメラを周回すると 180°・270° が逆光になり、ボクセルの段差に縞が出た。ベイク時は光をカメラ方位に合わせて回し、全方向の色とシルエットを比較した。 | [基準ログ](../outputs/sprites/_p1_s01_baseline/report.md) / [Opus 5.5 初回](../outputs/sprites/p1_review/art_review_opus55.md) / [再確認](../outputs/sprites/p1_review/art_review_opus55_recheck.md) |
| P2 | 剣士髪と刀の重なりで一部方向の攻撃が読めなくなった。焼き込み側の方向限定ポーズ補正で露出を確保した。 | [計測](../outputs/sprites/p2_review/p2_metrics.json) / [刀の監査](../outputs/sprites/p2_review/swordswoman_blade_fix_audit.md) / [Opus 5.5 初回](../outputs/sprites/p2_review/art_review_p2_opus55.md) / [再確認](../outputs/sprites/p2_review/art_review_p2_opus55_recheck.md) |
| P3 | 斜め面の法線平滑化はボクセル面の読みやすさを損ねるため採用を見送った。方向基底、法線長、深度、再照明の一致を検証した。 | [計測](../outputs/sprites/p3_review/p3_metrics.json) / [Opus 5.5](../outputs/sprites/p3_review/art_review_p3_opus55.md) |
| P4 | 比較用 3D は未結合メッシュを個別描画する。接地影の 2D は draw が減る一方、影プロキシには 3D 描画とポーズ評価が残る。3 アトラスの常駐容量も計測した。 | [実測表](../outputs/sprites/p4_review/p4_benchmark.md) / [生データ](../outputs/sprites/p4_review/p4_benchmark.json) / [Opus 5.5 Part 1](../outputs/sprites/p4_review/art_review_p4_part1_opus55.md) / [Part 2](../outputs/sprites/p4_review/art_review_p4_part2_opus55.md) |
| P5 | C1 の輪郭と C2 の接地が切替でズレないことを固定投影で比較した。混在パスでは 3D 描画後にスプライトの深度テストを復元した。アトラスが使えない場合もタイムラインを維持し、描画だけを 3D へ移す。 | [Part 1 計測](../outputs/sprites/p5_review/p5_core_metrics.json) / [C1/C2 比較](../outputs/sprites/p5_review/p5_switch_parity_ab.png) / [カットイン](../outputs/sprites/p5_review/p5_cutin_demo_flash_mask.gif) / [4 方式比較](../outputs/sprites/p5_review/p5_four_mode_ab.png) / [LOD・フォールバック](../outputs/sprites/p5_review/p5_fallback_and_lod_sheet.png) / [Opus 5.5 PASS](../outputs/sprites/p5_review/art_review_p5_opus55.md) |

## 未解決・範囲外

- BC7/ASTC 圧縮と、大規模ロスター向けの真のバックグラウンドストリーミング。現在は待機状態と予約・入れ替えを検証している。
- 焼き込み側の斜め法線平滑化。再評価する場合は面の識別性と再照明誤差を同じゲートで確認する。
- 汎用ゲームエンジン化。P5 Field の影は共通の接地影を使い、専用の太陽影・DoF は P4 側の検証を参照する。
- カットイン中に残る背景スプライトは 8 方向のスナップとビルボード平面の深度を使う。回り込み中に方向の切替が見える場合があり、VFX が平面を横切る配置は個別に確認する。
