# E6-1 雨の承認用成果と検証報告

更新日: 2026-12-10

## 概要

港町v3（23×18マス）を実マップ検証シーンに選定した。建物と屋台の庇、石畳、ユニット、水路、船、灯台を一場面に含む。実マップ雨シーンと6秒ズームGIFを追加し、庇・飛沫・波紋の既存E6-1キャプチャを再利用した。雨の粒子・遮蔽・飛沫・波紋のC++実装に重大な再現不具合は見つけていない。

## 成果物

- 実マップ全景＋カメラズーム（1280×720、10 fps、6秒）: [`harbor_town_rain_camera_move_6s.gif`](../outputs/envfx/e6/e6-1/harbor-town/harbor_town_rain_camera_move_6s.gif)
- 実マップの雨設定: [`harbor_town_v3_rain.scene.weather.json`](../outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene.weather.json)
- 目視起動: [`launch_envfx_e6_1_viewer.bat`](../launch_envfx_e6_1_viewer.bat)
- 再撮影: [`capture_e6_1_harbor.py`](../scripts/capture_e6_1_harbor.py)
- 短時間性能計測: [`run_envfx_e6_1_bench.py`](../scripts/run_envfx_e6_1_bench.py)、集計 [`summary_pairs.json`](../outputs/envfx/e6/e6-1/bench-short/summary_pairs.json)
- 再集計: [`summarize_envfx_e6_1_bench.py`](../scripts/summarize_envfx_e6_1_bench.py)
- 雨OFF/弱/中/強、晴雨遷移: [`rain_comparison.gif`](../outputs/envfx/e6/e6-1/final/rain_comparison.gif)、[`transition_720p.gif`](../outputs/envfx/e6/e6-1/final/transition_720p.gif)
- 石畳飛沫のV字確認（地面あり/なし差分）: [`splash_comparison_720p.gif`](../outputs/envfx/e6/e6-1/splash-v-shape/splash_comparison_720p.gif)
- 庇下の雨遮蔽: [`shelter_comparison.gif`](../outputs/envfx/e6/e6-1/shelter-check/shelter_comparison.gif)
- 水面波紋（watersなし/あり）: [`water_ripple_comparison_720p.gif`](../outputs/envfx/e6/e6-1/ripple-water-reviewed/water_ripple_comparison_720p.gif)

元の6秒・10 fps・1280×720比較GIFは既存 final を再利用した。最終ビューアービルド由来の実マップ雨GIFも新規生成した。近景比較との見た目差が問題になるほどの雨粒・波紋コード変更はなかった。

## 目視確認範囲

実マップGIFは最終 `quarter_viewer.exe` で60フレームを撮影し、全景から港の近中景へ正投影サイズ30から22へ連続ズームすることを先頭・末尾フレームで確認した。雨粒が画面に描画され、建物・市場・水際・ユニットを含む構図である。画面内の雨は全景では細かく、庇直下の判定や飛沫形状をこの縮尺だけで判定しない。

既存のE6-1 C++回帰実行ファイル5本を起動し、`envfx_weather_test`、`envfx_rain_test`、`envfx_rain_shelter_test`、`envfx_precipitation_test`、`envfx_ripple_test` はすべてPASSした。コード修正はしていないため再ビルドは行っていない。実マップ撮影とUHD計測には既存通常ビルド `viewer/build/quarter_viewer.exe` を使用した。

詳細確認は既存GIF／対応するキャプチャに限定した。

- 港町v3の小屋、露店、倉庫の屋根下を雨線の遮蔽領域として設定。庇近景は `shelter-check` の比較で遮蔽あり/なしを確認した。対象は設定した矩形領域で、未設定の裏面・屋根形状を網羅した検証ではない。
- 飛沫は地面受け面の有無によるペアでV字形状と地面接触を確認した。
- 水面波紋はE4湖面タイルで受け面あり/なしを比較し、雨時に水面だけ波紋が現れる。岸・滝カーテン・屋根遮蔽・遠景シェーダー・EnvFX OFFは `ripple-water-reviewed` の単独代表フレームで確認。屋根・滝への波紋はみられなかった。
- 屋根で覆った湖面、滝カーテン、EnvFX OFF の湖面、雨量ゼロの湖面で、`waters` の有無だけを変えた各6フレームを追加撮影した。全ペアで RGB 差0。生PNG、設定、画素数は [`sol-review/pixel_counts.json`](../outputs/envfx/e6/e6-1/sol-review/pixel_counts.json) と同じ出力先に保存した。
- 港町の正投影26で `--weather-off` の有無を比較した6フレームでは、1,608〜1,661画素が変化した。1280×720の0.17〜0.18%に当たり、飛沫なども含む天候による画面差分の推定値として記録する。
- キャラクター／宝箱／戦闘FXの輪郭、滝の既存飛沫、屋内遮蔽をすべて同時に含む実マップ場面は用意されていない。雨・庇・飛沫・波紋は別の代表シーンで確認したため、複合時の視覚判定は限定的。

## 短時間性能ペア

既存E5b-0の計測基盤・既存30×30実マップと60×60タイル複製を使用。各サイズの画角7/16/23を近/標準/遠景とした。各ペアは同じシーン、カメラ、時刻0.91、seed 1337、EnvFX ON、medium、full_fx、1280×720、VSync OFF、in-flight 3、60 warmup＋300計測フレーム。雨量を0.72とし、地面・水面の受け面を設定していないため、空中の雨粒を対象とした。変更した引数は雨を無効化する `--weather-off` のみ。実行順は各画角でON→OFF。GPU実名は Intel(R) UHD Graphics 630、OpenGL 3.3、実表示リフレッシュは29 Hzだった。

| 実マップ複製 | 画角 | GPU p95 ON/OFF ms | Δ GPU p95 ms | frame p95 ON/OFF ms | Δ frame p95 ms | CPU main p95 ON/OFF ms | 粒子カウンター ON/OFF |
|---|---:|---:|---:|---:|---:|---:|---:|
| 30×30 | 近 7 | 15.79 / 15.72 | +0.07 | 24.59 / 23.69 | +0.90 | 2.97 / 2.97 | 0 / 0 |
| 30×30 | 標準 16 | 17.67 / 16.68 | +1.00 | 27.53 / 25.15 | +2.39 | 3.94 / 3.80 | 36 / 36 |
| 30×30 | 遠 23 | 13.22 / 13.72 | −0.50 | 18.57 / 19.04 | −0.47 | 3.11 / 3.00 | 36 / 36 |
| 60×60 | 近 7 | 13.68 / 15.54 | −1.87 | 20.25 / 21.77 | −1.51 | 3.02 / 2.97 | 0 / 0 |
| 60×60 | 標準 16 | 16.41 / 16.01 | +0.39 | 24.68 / 23.32 | +1.36 | 4.90 / 4.85 | 36 / 36 |
| 60×60 | 遠 23 | 22.00 / 18.66 | +3.35 | 29.05 / 24.46 | +4.59 | 4.59 / 3.67 | 72 / 72 |

取得した指標はGPU p95/p99・平均、frame p95/p99・最大、CPU提出時間およびCPU各区間のp95、既存GPUパス時間、描画回数、起動時の表示更新率・GPU情報。雨粒を含む `pass_final_ms` の p95 は ON が0.049〜1.922 ms、OFF が0.001〜0.002 ms。最終パス全体の値で、雨専用GPU時間の内訳は未計測。

`active_particles` は宝箱・滝の共有プール、`active_spray_particles` は滝の飛沫を集計する。表ではON/OFFとも同値で、雨粒数は未計測。`draw_calls.envfx_particles` も既存プールの描画を集計し、雨の四角形バッチは描画回数の集計外。実プレイ時ペーシング分布は未計測。

6ペアのGPU p95差は−1.87〜+3.35 ms。0.5 msの目安を上回ったのは30×30標準の+1.00 msと60×60遠景の+3.35 msだった。各ペアはONからOFFの順で一度だけ計測しており、60×60遠景の差は再測定候補として記録する。雨ONのframe p95は18.57〜29.05 msで、33.33 msの30 fps目安を下回った。60 fpsの16.67 msに対して、GPU p95は雨ONの6条件中2条件で超過した。実表示は29 Hzで、60 Hzでの表示と実プレイ中の安定性は持ち越しとする。

天候は雨粒最大648件、地面飛沫最大96件、波紋最大32件を管理する。宝箱と滝の既存共有プールは品質順に256／512／1024件。今回の港町には宝箱や滝がなく、戦闘VFXを含めた複合高密度時の総負荷は未評価。

## 再生成・起動

```powershell
.\.venv\Scripts\python.exe scripts\capture_e6_1_harbor.py outputs\envfx\e6\e6-1\harbor-town-new
.\.venv\Scripts\python.exe scripts\run_envfx_e6_1_bench.py outputs\envfx\e6\e6-1\bench-short-new
.\.venv\Scripts\python.exe scripts\summarize_envfx_e6_1_bench.py outputs\envfx\e6\e6-1\bench-short-new
```

生成スクリプトには新しい空ディレクトリを指定する。起動はリポジトリルートの `launch_envfx_e6_1_viewer.bat`。起動には通常版ビューワー、港町v3のGLB、既定出力先 `outputs/envfx/e6/e6-1/harbor-town` の雨シーンが必要。雨シーンがなければ `capture_e6_1_harbor.py` を引数なしで実行して生成する。カメラはターゲット `(11, 0.7, 9)`、yaw 45°、pitch 35.264°、正投影26。GIF撮影は同ターゲット・yaw/pitch、正投影30→22、10 fps・60フレーム。雨設定は強度0.72、石畳の地面受け面、水域 y=−0.3、港町v3の小屋・露店・倉庫の遮蔽箱を含む。

## 完了範囲と持ち越し

実マップ用の再現設定、起動bat、カメラ移動GIF、再生成手順、UHD 630の限定計測を追加した。60×60遠景のGPU差、雨粒数・描画回数・専用GPU時間、滝・宝箱・戦闘VFXとの複合代表場面と60 Hz表示検証を持ち越す。
