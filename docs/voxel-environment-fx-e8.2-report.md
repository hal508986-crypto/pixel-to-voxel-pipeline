# Environment FX E8.2 — Hybrid Field fog addendum

更新: 2026-12-11。E8.1 の契約・計画・生成物を保持したまま、E8.2 の実装差分、適用範囲、実行記録を独立して記録する。

## 実装

- HD-2D Hybrid の P5 Field に `--env-preset <path>`、`--envfx 0|1`、`--envfx-time <seconds>` を追加した。`--envfx` は既定ONだが、プリセット未指定なら何も読み込まず既存画素を保つ。`--envfx 0` はプリセットを読まず、OFF時のレンダリングを維持する。
- E8.1 の preset v1 から既存 weather v1 を読み、指定時刻の `WeatherTimeline` から霧密度を取得する。未知版・破損・参照先不正は警告後に無効果へ戻る。霧密度が0の時刻も描画パスを作らない。
- 対応するのは Field の地形とアクター合成画素に対する高さ付き霧だけ。既存の `fog_layer` と `FogTransmittance` の距離・層長モデルに合わせ、Field のシーン深度からワールド位置を復元して適用する。深度1の背景は変えない。
- Field scene target が深度テクスチャを保持し、輪郭合成でアクター深度を地形深度へ反映した後、色のみのフルスクリーン合成を1回行う。Contact shadow、地形・キャラクターの深度テスト、アクター輪郭、nearest sampling の既存描画順序はそのまま保つ。霧ON時の追加色ターゲットは 1280×720 RGBA8 相当で約3.52 MiB、合成 draw call は1回。
- 雨粒、雪、風、濡れ・積雪・氷、足跡、EnvFX asset sidecar は Hybrid Field では明示的 no-op。3D quarter viewer は既存の全対応経路をそのまま使う。

## 描画経路・比較条件

3D quarter viewer は scene weather と `fog_layer` を読み、深度付きDoF/Haze後段で雨なども描画する。Hybrid Field はpreset内のweather v1から時刻を評価し、Field scene targetの深度付き最終合成で霧だけを処理する。GLSL 330、GL 3.3、既存raylib以外の依存追加なし。

両経路の3D基準には同じ30×30 Field地形と `field_rain.envpreset.json` / 時刻2.0秒を指定した。Hybrid FieldのカメラはP5固定近景と10体Field配置で、3D quarter viewerの正投影幅25・注視点 `(15, 0.8, 15)` は共有していない。表示マップ素材は同じFieldだが、Hybrid専用のField stageと3Dシーンのインスタンス表示、カメラ、解像度・HUDが異なる。画像は効果の適用確認であり、画素比較ではない。seedを使う環境効果はこの霧経路にない。

## 生成物

すべて `outputs/envfx/e8/e8_2/` に原寸 PNG で生成した。

- 3D: `field30_3d_fog_on.png` / `field30_3d_fog_off.png`（1280×720）
- 3D OFF回帰用: `field30_3d_off_regression.png`（E8基準 `field30_3d_all_fx_off.png` と画素一致）
- Hybrid: `hybrid_fog_on.png` / `hybrid_fog_off.png`（1280×720）
- Hybrid の比較用計測: `hybrid_fog_on_bench.json`、`hybrid_fog_off_bench.json`、`hybrid_no_preset_bench.json`
- 単体テスト実行物: `build/envfx_hybrid_fog_test.exe`

HybridのON/OFFは同じビルド、Field、10体、カメラ、キャプチャ frame 128、weather v1時刻2.0秒で撮影した。OFF画像はE8基準 `field30_hd2d_hybrid.png` および同条件でプリセットなしの画像と画素完全一致した。ON/OFFは全921,600画素に差があり、平均絶対RGB差は `(7.45, 5.00, 9.49)`。このweather値での霧は控えめな青みで、霧の切替確認には使えるが、濃霧のアート確認には使っていない。3DのON画像には既存の天候経路による雨も含まれる。3D画像はcapture HUDを非表示にした。3D OFFもE8基準画像と同じ既定HUD条件で別撮影し、比較画素0を確認した。

## 再現手順

リポジトリルートのPowerShellから:

```powershell
.\viewer\build_envfx_hybrid_fog_test.ps1
.\viewer\build_hd2d_hybrid.ps1

$out = 'outputs\envfx\e8\e8_2'
New-Item -ItemType Directory -Force -Path $out | Out-Null
.\viewer\build\hd2d_hybrid_viewer.exe --hybrid-mode hybrid --units 10 --warmup 120 --frames 20 --benchmark "$out\hybrid_fog_on_bench.json" --out "$out\hybrid_fog_on.png" --env-preset configs\envfx\presets\field_rain.envpreset.json --envfx 1 --envfx-time 2.0
.\viewer\build\hd2d_hybrid_viewer.exe --hybrid-mode hybrid --units 10 --warmup 120 --frames 20 --benchmark "$out\hybrid_fog_off_bench.json" --out "$out\hybrid_fog_off.png" --env-preset configs\envfx\presets\field_rain.envpreset.json --envfx 0 --envfx-time 2.0
.\viewer\build\hd2d_hybrid_viewer.exe --hybrid-mode hybrid --units 10 --warmup 120 --frames 20 --benchmark "$out\hybrid_no_preset_bench.json" --out "$out\hybrid_no_preset.png" --envfx 1 --envfx-time 2.0

.\viewer\build\quarter_viewer.exe --scene outputs\envfx\scenes\field_30x30_envfx.scene --env-preset configs\envfx\presets\field_rain.envpreset.json --envfx 1 --haze --dof 0 --envfx-time 2.0 --ortho 25 --cam-target 15,0.8,15 --no-hud --out "$out\field30_3d_fog_on.png"
.\viewer\build\quarter_viewer.exe --scene outputs\envfx\scenes\field_30x30_envfx.scene --env-preset configs\envfx\presets\field_rain.envpreset.json --envfx 0 --dof 0 --outline-mode off --envfx-time 2.0 --ortho 25 --cam-target 15,0.8,15 --no-hud --out "$out\field30_3d_fog_off.png"

.\.venv\Scripts\python.exe -m pytest tests/test_hd2d_mixed_p4_depth.py tests/test_hd2d_mixed_p4.py tests/test_hd2d_hybrid_p5_core.py tests/test_hd2d_hybrid_p5.py
```

## 検証・限界

- `build_envfx_hybrid_fog_test.ps1`: pass。プリセット時刻のweather評価、OFF、不正時刻、指定済みfield presetの読込、不存在presetの無効fallbackを確認。
- `build_hd2d_hybrid.ps1`: 通常版・dGPU版とも `/W4 /WX` で成功。shaderは実際のFieldキャプチャでコンパイル・実行した。
- P4/P5指定pytest: 31 passed / 2 failed。通過したP4深度回帰7件、P5 core回帰4件を含む。失敗した2件は `test_regression_hashes_unchanged` / `test_source_integrity` で、保存baselineが `viewer/build/quarter_viewer.exe` に期待するSHA-256 `76342fc60eec9b8e29e1ac035a3a3b946dad521b73b004324700d6d73ac70d0a` と、実行前から存在していたE8.1側バイナリのSHA-256 `e4ace0562890a6fc02a50873126f9a5da743ac43d7dd3f45d7488c428c33f4f0` の不一致。baselineと既存バイナリは変更していない。
- 20計測フレームの短いUHD 630 smoke（120 warmup、10体、1280×720、VSync設定は既存viewerに従う）で、Hybrid OFFのGPU p95は10.743 ms、ONは11.884 ms、差は+1.141 ms、draw callは899→900。短区間の観測値であり、E8最終ベンチや一般的な性能評価ではない。初回読み込み等を切り離した長時間計測は未実施。
- キャプチャで接地影・アクター輪郭・地形との遮蔽を目視した。P4深度・P5切替回帰の個別テストは上記の通り。UHD 630以外での実機、操作しながらの対話表示、雨雪no-opの視覚回帰、GLSLの全ドライバ互換性、60×60 stress、短いGIFは未確認。
- E8.1契約とE8計画は保護対象として編集せず、このE8.2追補を追加した。環境エディタと最終ベンチは未着手。
