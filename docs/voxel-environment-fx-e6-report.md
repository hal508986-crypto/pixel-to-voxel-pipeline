# E6 天候 FX 総合検証レポート

更新: 2026-12-11。対象は E6-1 雨、E6-2 雪、E6-3 霧の承認済み実装と E6-4 実マップ複合検証。E7 は未着手。

## 成果物

- [E6-4 8秒複合遷移GIF](../outputs/envfx/e6/e6-4/review-final7/composite_transition_8s.gif)（640×360、10fps、80フレーム、6,004,965 byte）。晴れ→雨＋霧→雨の収束→通常雪→吹雪＋霧→晴れを30×30実マップで確認する。状態ごとの参照PNGも同じフォルダーに保存した。
- [雨＋霧の近景](../outputs/envfx/e6/e6-4/review-final7/near_rain_fog_roof_river.png)では屋根・橋・川・池・キャラクター・箱型小物・旗を確認。[E5b-2風対応アセット＋雨の2.4秒GIF](../outputs/envfx/e6/e6-4/review-final7/e5b2_wind_rain_2.4s.gif)と[吹雪近景](../outputs/envfx/e6/e6-4/review-final7/near_blizzard_fog_unit_chest.png)も追加した。
- [E6-3 洞窟回転GIF](../outputs/envfx/e6/e6-4/review-final7/cave_camera_rotation.gif)（6秒、1.55MiB）。洞窟内の鉱石・水面・靄を含む既存回転検品を再利用。
- [E6-4出力フォルダー](../outputs/envfx/e6/e6-4/review-final7/) に1280×720のON/OFF静止画、強い天候sidecarの全FX OFF対照、sceneとweather sidecar、連番PNG、生GIFを保存。以前の `built-final5` も保持。
- [遷移起動bat](../launch_envfx_e6_4_transition.bat) は新規出力先へ同じ撮影を実行し、完成した遷移GIFを開く。[既存起動bat](../launch_envfx_e6_4_viewer.bat) は30×30の雨＋霧を対話起動する。
- [複合キャプチャ再生成](../scripts/capture_e6_4_envfx.py)、[近景追加撮影](../scripts/capture_e6_4_closeups.py)、[短時間ベンチ再生成](../scripts/run_envfx_e6_4_bench.py)。キャプチャは空の出力先を指定し、近景スクリプトには同じ出力先を渡す。連番は時刻を進め、静止画参照だけを `--envfx-time` で固定する。
- GIF撮影は実機シーンの連番入出力を使うため自動化可能な画像差分と別に目視で確認する。
- ESCAPE: E6-4キャプチャ・計測スクリプトのUI連携テスト / 理由: C++ビューワー起動と出力画像・ベンチCSVに依存する外部I/O / 後追い: 両スクリプトを実行してPNG/GIFとJSON/CSVを生成し、寸法・容量・画像差分・計測値を確認。純粋なロジックの自動テストは追加していない。

再生成:

```powershell
.\viewer\build.ps1
.\.venv\Scripts\python.exe scripts\capture_e6_4_envfx.py outputs\envfx\e6\e6-4-next
.\.venv\Scripts\python.exe scripts\capture_e6_4_closeups.py outputs\envfx\e6\e6-4-next
.\.venv\Scripts\python.exe scripts\run_envfx_e6_4_bench.py outputs\envfx\e6\e6-4\bench-next
```

撮影スクリプトは既存30×30・60×60・洞窟のシーンを複製し、sidecarだけを出力先に作る。元sceneやE5bの出力は変更しない。GIFは8秒・10fps・640×360で、10MiB以下。回転GIFは既存のE6-3素材を複製する。

同じ複合遷移を目視確認するときは `launch_envfx_e6_4_transition.bat` を実行する。毎回 `%RANDOM%` を含む出力先を使うため前回成果物を上書きしない。

## 既存段の確定結果

- [E6-1 雨報告](voxel-environment-fx-e6-1-report.md): 港町v3、雨粒・遮蔽・地面飛沫・水面波紋。屋根、滝、岸、既存滝飛沫との単独比較を収録。
- [E6-2 雪報告](voxel-environment-fx-e6-2-report.md): 30×30山岳・森林、通常雪から吹雪への遷移、共有粒子上限648の比例配分、屋内・洞窟で降雪を抑制。
- [E6-3 霧報告](voxel-environment-fx-e6-3-report.md): 屋外低層靄、洞窟、雨＋霧・吹雪＋霧、正投影の高さ層、輪郭・HUDの個別確認。
- [E5b-2 草・麦・旗の報告](voxel-environment-fx-e5b2-report.md) とその出力（`outputs/envfx/e5b2/grass/`、`wheat/`、`banner/`）を共有風の基準として再利用。

## E6-4 実マップ検証

### 使用シーン

| 対象 | 再利用したシーンと確認範囲 |
|---|---|
| 30×30 | `outputs/envfx/scenes/field_30x30_envfx.scene`。木、草地、麦畑、旗、川、橋、建物、ユニット、箱型小物を含む。遷移GIFと雨＋霧ON/OFFで使用。 |
| 60×60 | `outputs/envfx/scenes/field_60x60_envfx_e5b0.scene`。雪＋霧ON/OFF静止画と性能計測で使用。 |
| 近景・混在アセット | `outputs/envfx/e5b2/wheat/field_30.scene` を使い、麦と木のEnvFX指定、旗sidecarを含む複製sceneを追加撮影した。雨＋霧近景は屋根、橋、川、水面、ユニット、箱を同じ画面に収める。 |
| 洞窟 | `outputs/envfx/scenes/cave_60x60_envfx.scene`。既存E6-3の回転GIFと、今回の靄ON/OFFで鉱石・水面・低い靄を確認。 |

30×30 GIFは注視点を `(15, 0.8, 15)` から `(16, 0.8, 15)` へ1マスだけパンし、正投影幅を32→24に寄せる。最終フレーム79（7.9秒）でも中央のユニットが画面内に残る。固定視点参照は晴天0.0秒、雨＋霧2.0秒、雨収束3.1秒、雪4.2秒、吹雪＋霧6.2秒、晴天7.8秒。設定値は各遷移で、雨0.72・風4m/s（0.6秒開始）、霧0.25→0.55（1.7秒開始）、雨雪霧を0へ収束（2.8秒開始）、雪0.58・風4m/s（3.5秒開始）、雪1.0・風8m/s（4.7秒開始）、霧0.55（5.8秒開始）、晴天へ復帰（6.8秒開始）。参照画像と80フレームGIFで雨雪の描画を確認した。近景雨画像では橋・屋根・川・池とキャラクター・小物の輪郭を、E5b-2 field30では木・麦のsidecarと追加した旗sidecarを含む雨・霧・風を確認した。草の風単独確認は既存[E5b-2草GIF](../outputs/envfx/e5b2/grass/grass_off_left_wind_right.gif)を再利用する。今回、草の変位を雨と同時に定量追跡したわけではない。

受け面・屋根遮蔽の根拠は既存[E6-1雨報告](voxel-environment-fx-e6-1-report.md)、[遮蔽と地面飛沫](voxel-environment-fx-e6-1-shelter.md)、[水面波紋](voxel-environment-fx-e6-1-ripple.md)を参照する。屋根下の矩形遮蔽と地面受け面は港町近景で確認済み。湖面では `waters` の受け面あり/なしを比較し、波紋は水面だけに出て岸・滝面・屋根下では出ない。今回の近景では川と池へ雨が重なる画を追加したが、川・湖・滝・遮蔽・受け面すべての組合せを同一フレームで確認したとは扱わない。

### RGB対照とカメラ・UI

- 連番の確認点は時刻0.0/2.0/3.1/4.2/6.2/7.8秒に対応するframe `000000` / `000020` / `000031` / `000042` / `000062` / `000078`。同時刻の固定視点参照PNGは `ref_clear_start` / `ref_rain_fog` / `ref_rain_clearing` / `ref_snow` / `ref_blizzard_fog` / `ref_clear_end`。
- 乾燥sidecarの旧比較は保持。新たに強雨（1.0）・濃霧（0.8）・強風（10m/s）のsidecarを付けた `--envfx 0` と sidecarなし `--envfx 0` を同じscene・時刻0.91・画角・解像度で比較した。`wet_all_fx_off.png` と `no_sidecar_all_fx_off.png` は1280×720 RGBで変更画素0、最大RGB差0。sidecarに強い天候が設定されてもマスターOFFで描画されない。
- 天候のみOFFは他の描画経路を維持し、同じsidecarとカメラで撮影。雨＋霧ON/OFFは415,690画素、最大RGB差125。雪＋霧は640,772画素、最大RGB差171。洞窟靄ON/OFFは720,237画素、最大RGB差84。画素差は天候の視認性指標で、天候だけの占有率ではない。
- HUDはビューワーのシーン診断ヘッダーであり、ゲーム専用HUDや戦闘VFXを必須条件として扱わない。近景の輪郭・HUD確認はE6-3個別結果を参照する。宝箱のアニメーションは今回未確認。
- カメラの回転は洞窟回転GIF、パンとズームは30×30遷移GIFで目視。画面内の主要な粒子継ぎ目や切替時の大きな消失は認めなかった。粒子ID連続性や最大容量の到達テストは既存単体テストと個別段の記録を根拠とし、今回マップ全域で新たに数え直したものではない。

## 短時間 UHD 630 複合性能比較

同じ実行ファイルで `full_fx`（影・DoF=2・Haze）、1280×720、VSync OFF、UHD 630、表示29Hz、各180測定フレーム＋30ウォームアップ。雨＋霧と雪＋霧をそれぞれ短くON→天候のみOFFで一度ずつ測定した。ABBAや長時間計測は行っていない。

| シーン・状態 | GPU p95 ms | frame p95 ms | CPU submit p95 ms | Post p95 ms |
|---|---:|---:|---:|---:|
| 30×30 雨＋霧 ON | 8.672 | 10.194 | 2.736 | 2.363 |
| 30×30 天候 OFF | 8.355 | 9.321 | 3.342 | 2.143 |
| 60×60 雪＋霧 ON | 15.828 | 17.250 | 8.106 | 2.510 |
| 60×60 天候 OFF | 15.586 | 16.998 | 6.868 | 2.378 |

複合ON/OFFの GPU p95 差は30×30で+0.317ms、60×60で+0.241ms。frame p95差はそれぞれ+0.873ms、+0.252ms。Post p95差は+0.219ms、+0.131ms。60×60のframe p95は17.25msで60fpsの16.67msを超えるが、33.33msの30fps予算内。実際の表示は29Hzで、60Hz表示の達成を示す計測ではない。短時間の一対比較なので差の再現性は未確定。GPUパスとフレームの増分を環境差として記録し、表現密度は変更していない。

JSON/CSVの生データは `outputs/envfx/e6/e6-4/bench-short/`。雨雪粒子の専用数・画面占有率は既存ベンチ列にないため数値化できていない。`draw_calls.envfx_particles` は既存共有プールの計数で雨雪を含まない。降水上限は雨雪共通648、地面飛沫96、波紋32。宝箱・滝の既存共有枠256/512/1024とは独立。

## 設定・sidecar・風の適用ガイド

天候は `<scene>.weather.json` に任意で置く。既存scene、GLB、材質sidecarに天候情報がなくても読み込み必須にはならない。`schema_version: 1`、`environment: outdoor|indoor|cave`、初期値と必要なら遷移、霧層、屋根遮蔽、受け面を指定する。例:

```json
{
  "schema_version": 1,
  "environment": "outdoor",
  "initial": {"rain": 0.55, "snow": 0, "fog": 0.25, "wind_speed": 4, "wind_yaw": 25},
  "fog_layer": {
    "reference_visibility_m": 42,
    "height_min_m": 0.15,
    "height_max_m": 2.4,
    "base_height_m": 0,
    "color": [0.60, 0.70, 0.76]
  }
}
```

強度は0〜1。雨・雪・霧は個別に強度を指定し、同じ時刻に複数設定すると複合天候になる。遷移には `time`、`duration`、`target` を使う。プリセットに風が明示されていなければ既存風を使う。天候側に風を指定した場合はその同じ `WindFrame` が木・草・麦・旗・雨・雪へ渡る。対話中の風操作や明示CLI指定がある場合はそれが全効果へ一緒に反映される。`--weather-off` は天候だけを止め、植生など既存EnvFXを維持する。`--envfx 0` は全FXマスターOFF。

既存マップへ適用する場合はsidecarを隣接配置し、`environment`を決め、晴天・既定風でRGB対照を撮ってから風・雨雪霧を段階的に追加する。屋根は矩形の高さ範囲、雨の受け面は地表・水面の領域と実測高さをscene座標で指定する。屋内・洞窟では降水を止め、必要な高さ帯だけ低層靄を設定する。新バイオームではまず既存マップの素材・ライティングを維持し、色・視程・高さ帯・遮蔽だけを調整する。新天候（砂塵、花弁、落葉、灰など）は雨雪共通の時刻・風・固定粒子枠・決定的なセル配置を再利用し、粒子の形状・落下曲線・寿命・密度を追加プロファイルで定義する。新規ランタイム依存や素材の移植は不要。

## 回帰・未検証・E7申し送り

- `viewer/build.ps1` で `quarter_viewer.exe` と `quarter_viewer_dgpu.exe` をビルド成功。
- `envfx_weather_test`、`envfx_precipitation_test`、`envfx_rain_shelter_test`、`envfx_rain_test`、`envfx_ripple_test`、`envfx_fog_test` はすべて成功。
- E6-1〜E6-3の個別報告にあるHaze/DoF、屋根、飛沫、波紋、屋内・洞窟、輪郭の回帰を保持。今回これら既存の個別画像とマップ場面の全組合せを再撮影したわけではない。
- E7・後続ゲーム制作への申し送りはE6計画 §6 に合わせる: 濡れ・積雪・凍結・足跡・泥・永続水たまり、天候によるゲームルール、HD-2D、ワールドストリーミング、本格気象シミュレーション。60Hz環境・長時間ABBA・雨雪固有の画面占有率/粒子数計測はE6-4の未確認・計測課題として記録し、計画にない同一画面のゲームHUD/戦闘VFX条件はE7必須へ昇格させない。
