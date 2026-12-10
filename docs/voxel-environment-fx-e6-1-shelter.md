# E6-1 雨の遮蔽と地面飛沫

`<scene>.weather.json` v1 に任意の `shelters` と `grounds` を追加できる。座標はワールド座標。`shelters` は `{"min":[x,y,z],"max":[x,y,z]}` の配列で、屋根下の空間を箱全体で指定する。箱に触れる雨線は全体を除外する。`grounds` は `{"min_x":0,"max_x":1,"min_z":0,"max_z":1,"y":0}` の配列で、露出した地面だけを指定する。水面や滝は含めない。箱の最小値は最大値より小さく、数値は有限でなければならない。未知項目や不正値は従来どおり設定全体を拒否する。屋内・洞窟は雨と地面飛沫を出さない。

飛沫は地面受け面、カメラ周囲のセル、seed、時刻から決め、寿命は 0.24 秒、上限は 96 個。雨と同じ深度参照描画を使い、宝箱・滝・戦闘の粒子枠は使わない。

## 再撮影

`outputs/envfx/e6/e6-1/shelter-check/quarter_viewer.exe` は今回のソースを MSVC C++17 で別ビルドした実行ファイル。既存の港町 v3 GLB と Python venv / Pillow が必要。既存成果物を保護するため、次のコマンドは未使用の出力先を指定する。

```powershell
.\.venv\Scripts\python.exe scripts\capture_e6_1_shelter.py outputs\envfx\e6\e6-1\shelter-check\capture-new
```

正投影、画角 7、ターゲット `(7, 0.7, 10.5)`、雨強度 1、10 fps・60 フレーム。同時刻・同強度で遮蔽なし／ありを並べる。GIF は 1280×380、6 秒。遮蔽領域と地面の指定は撮影スクリプトに記載する。

関連 C++ テストは `envfx_rain_shelter_test`、`envfx_weather_test`、`envfx_rain_test`、`envfx_precipitation_test`。MSVC C++17 で raylib の include ディレクトリを指定して個別にコンパイル・実行した。

屋台と露天の同時表示、および雨の描画は確認できるが、比較 GIF の縮小画面では地面飛沫と屋根下の差が小さく、目視で十分に判別できるとは確認できていない。雨の深度や遮蔽の見え方はカメラ方向にも依存する。E4 の水面波紋、既存 FX との複合実画面検証、性能評価は未実施。
