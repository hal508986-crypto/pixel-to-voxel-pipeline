# E6-1 水面波紋

雨の受け面 `waters` を `EvaluateWaterRipples` でカメラ中心・共通シーン時刻・雨量から一度評価し、通常・深水・遠景の各 E4 水面シェーダーへ最大32件渡す。複数の静的描画パスが同じカメラと時刻を使う場合は評価結果を再利用する。候補はカメラに近い順で上限を適用し、広い水域の画面外候補が枠を占めない。遮蔽箱は波紋の最大半径分だけ XZ を広げ、屋根端から輪がはみ出すのを抑える。

シェーダーは上向き面、受け面と同じ高さ、既存の水面形状マスクを満たす画素だけに小さな輪を合成する。近景は E4 の岸距離場と泡マスクを使い、岸・垂直面・滝カーテンは除外する。遠景シェーダーは岸距離場を省くため、波紋対象を岸のない湖面に限定する。波紋数が0ならシェーダーのループへ入らず、雨 OFF・雨量0・受け面なしでは波紋による RGB 加算はない。

## 確認

- `envfx_weather_test`、`envfx_rain_test`、`envfx_rain_shelter_test`、`envfx_precipitation_test`、`envfx_ripple_test` を MSVC C++17 で実行。
- `viewer/build.ps1` で `quarter_viewer.exe` と `quarter_viewer_dgpu.exe` をビルド。
- 既存 E4 の湖面・岸タイルで雨条件を固定し、`waters` だけを切り替えた6秒・10 fps・1280×720の比較 GIF を実行生成。画素差の存在、GIF 10 MiB 以下を生成スクリプトで検査する。屋根遮蔽・滝カーテン・遠景シェーダー・EnvFX OFF のフレームも同じ成果物に保存。

再生成:

```powershell
.\.venv\Scripts\python.exe scripts\capture_e6_1_ripple.py outputs\envfx\e6\e6-1\ripple-water-reviewed
```

フレーム、設定、ログ、GIF は `outputs/envfx/e6/e6-1/ripple-water-reviewed/` にある。GIF は水面の輪を確認できる一方、輪は淡く、縮小表示では見落としやすい。実機確認は RTX 3070 上の同梱 C++ ビューワーで行った。別 GPU の性能計測は今回の対象外。
