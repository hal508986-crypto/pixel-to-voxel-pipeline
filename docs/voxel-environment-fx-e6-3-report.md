# E6-3 霧・地表靄 実装・検証報告

## 実装

- `WeatherState.fog` と `WeatherTimeline` の既存 0..1 値をシーン時刻から評価し、既存 `dof_post.fs` の Haze 合成に追加した。全画面描画パスやランタイム依存は増やしていない。
- `.weather.json` に任意の `fog_layer` を追加した。既存 sidecar は変更不要で、未指定時は視程42m、高さ帯0.0..2.2m、基準高さ0m、色`[0.62, 0.70, 0.76]`を使う。
- 追加契約の例:

```json
{
  "schema_version": 1,
  "environment": "outdoor",
  "initial": { "fog": 0.55 },
  "fog_layer": {
    "reference_visibility_m": 42,
    "height_min_m": 0.15,
    "height_max_m": 2.4,
    "base_height_m": 0,
    "color": [0.60, 0.70, 0.76]
  }
}
```

- Post に渡す逆 View-Projection 行列は描画先の縦横比と現在の Camera3D から作る。透視・正投影の両方で各深度画素と near-plane 点を復元し、視線区間が高さ帯を通る長さと距離から Beer-Lambert 型の透過率を計算する。正投影でも霧層はワールド Y に固定される。
- 深度1.0以上の未描画背景では復元・霧合成をしない。密度0は霧分岐を通らず、従来 Haze はそのまま。キャラクター・宝箱の輪郭と HUD は従来どおりポスト後に描画される。
- Haze の既存トグルを維持し、Haze OFF では天候霧も停止する（DoF は独立して継続）。EnvFX マスター OFF、`--weather-off`、天候 sidecar 無効時も天候霧密度を0にする。雨・雪は共有天候時刻を使い、吹雪の既存 `weatherHaze` 係数も従来どおり残る。
- 対話表示、`--capture-seq`、`full_fx` ベンチが共通 `presentSceneWithDoF` を使う。霧の逆 View-Projection 行列は Haze ON・密度正の場合だけ逆行列化・アップロードする。
- 雨・雪粒子は既存の深度遮蔽シェーダーで画素深度をワールド位置へ復元し、シーンと同じ高さ層・距離・色・密度係数で減衰する。密度0／霧無効時は粒子 RGB を変更しない。追加パスや依存はない。

## 自動検証

- `viewer/tests/envfx_fog_test.cpp`: 同次座標復元、透視投影の near/far 距離拡大、正投影の画素別位置と一定奥行き、垂直・水平・ゼロ長視線、層内距離、密度・距離単調性、density 0、sidecar 範囲、weather OFF を確認。
- 水平・層内は有限の視線区間全体、水平・層外は0、境界上は層内、境界直上のほぼ水平線は層外、非水平線は区間端までに入った交差長を返す。C++参照と GLSL の許容差・区間端点処理を揃えた。
- MSVC C++17 で `envfx_fog_test`、`envfx_weather_test`、`envfx_precipitation_test`、`envfx_rain_test`、`envfx_rain_shelter_test`、`envfx_ripple_test` をコンパイル・実行し成功。
- `viewer/build.ps1` で `quarter_viewer.exe` と `quarter_viewer_dgpu.exe` をビルド。洞窟シーンの連番撮影と雨・雪の霧併用キャプチャで GLSL 330 の霧・粒子シェーダーと深度テクスチャ経路を確認した。降水ログに粒子シェーダーのロード失敗はない。
- density 0 の計算は透過率1を返し、シェーダー側も霧合成の条件分岐に入らない。

## 実画面キャプチャ

- 山岳森林・河川・ユニット・宝箱を含む `srpg_mountain_30x30_2chars.scene` を使用。1280×720、正投影12m→7.5m、カメラターゲット移動8m、80フレーム・10fpsで連番を取得した。
- 幅640×高さ360、8秒・5fpsの GIF は各10MiB未満。OFF／弱／中／強 GIF は約6.4MiB、発生・濃化・消散 GIF は約7.2MiB。
- [OFF／弱／中／強 GIF](../outputs/envfx/e6/e6-3/fog_strength_comparison.gif)
- [靄の発生・消散 GIF](../outputs/envfx/e6/e6-3/fog_on_off_transition.gif)
- 生 PNG 連番、4強度の先頭 PNG、雨＋霧・吹雪＋霧・低い高さ帯の PNG、`.scene` と sidecar、再生成スクリプトは `outputs/envfx/e6/e6-3/` に保存。
- 画面では強度に応じた遠景の減衰が増え、近景のキャラクターと宝箱は形を読み取れる。雨・吹雪の併用シーンも同じ Post 経路で撮影した。
- 既存60×60洞窟マップを使い、水場と発光結晶を含むカメラ方位回転を撮影。別の近景画像で操作キャラクター、輪郭、HUDと発光を確認した。霧ON/OFF比較を同条件で取得し、霧ONは OFF に対して 561,146画素が変化、最大チャンネル差99。
- 同じ1280×720・カメラ・シーン・時刻（0.91）・明示風速0／風向0で密度0、`--weather-off`、Haze OFF、`--envfx 0`をそれぞれ対照比較。4ペアすべて変更画素0、最大RGB差0。差分は `outputs/envfx/e6/e6-3/review-final/rgb_comparison.json`。
- 雨／雪は明示時刻0.91・風速8・風向25を揃え、霧ONと密度0を撮影した。生画像とシェーダーログは `outputs/envfx/e6/e6-3/precipitation-review-v2/` に保存した。[雨・吹雪と霧の比較GIF](../outputs/envfx/e6/e6-3/precipitation-review-v2/precipitation_fog_comparison.gif)
- 追加GIF（いずれも幅640px、10MiB未満）:
  - 同じ洞窟地表を6秒・2fpsで回転表示する。[洞窟のカメラ回転GIF](../outputs/envfx/e6/e6-3/review-final/cave_fog_camera_rotation.gif)
  - 同じカメラと時刻で霧ON/OFFを切り替える。[洞窟の霧ON/OFF比較GIF](../outputs/envfx/e6/e6-3/review-final/cave_fog_on_off.gif)
- HUDを含む近景キャプチャは `outputs/envfx/e6/e6-3/review-final/cave_fog_near_party.png`。起動batは回転GIFの先頭と同じ視点で洞窟を開く。[起動bat](../launch_envfx_e6_3_fog.bat)
- 再生成は出力先が空の状態で行う:

```powershell
.\viewer\build.ps1
.\.venv\Scripts\python.exe scripts\capture_e6_3_fog.py outputs\envfx\e6\e6-3-next
.\.venv\Scripts\python.exe scripts\review_e6_3_fog.py outputs\envfx\e6\e6-3\review-next
.\.venv\Scripts\python.exe scripts\capture_e6_3_fog_particles.py outputs\envfx\e6\e6-3\precipitation-next
```

## 短時間性能計測

- 30×30／60×60の屋外フィールドで各180計測フレーム（30 warmup）、霧単独ON/OFF、Haze ON・DoF OFF、明示風速0。1280×720、VSync OFF。Intel UHD Graphics 630、Intel GL 31.0.101.2145、GLSL 3.30、計測時の表示は29 Hz。

| マップ / 視点 | GPU p95 ON/OFF (ms) | フレーム p95 ON/OFF (ms) | CPU submit p95 ON/OFF (ms) | Post p95 ON/OFF (ms) | Post差 (ms) |
|---|---:|---:|---:|---:|---:|
| 30×30 / 近 (ortho 7) | 4.651 / 3.335 | 5.753 / 4.291 | 1.600 / 1.094 | 1.039 / 0.401 | 0.639 |
| 30×30 / 標準 (16) | 4.678 / 4.354 | 6.380 / 5.895 | 2.804 / 1.777 | 0.629 / 0.332 | 0.297 |
| 30×30 / 遠 (23) | 4.687 / 4.452 | 6.538 / 6.180 | 2.592 / 2.587 | 0.508 / 0.311 | 0.197 |
| 60×60 / 近 (7) | 6.400 / 6.119 | 8.437 / 7.872 | 2.994 / 1.947 | 0.686 / 0.350 | 0.336 |
| 60×60 / 標準 (16) | 7.777 / 7.239 | 9.998 / 9.244 | 2.853 / 3.123 | 0.675 / 0.344 | 0.331 |
| 60×60 / 遠 (23) | 10.215 / 9.481 | 12.349 / 11.632 | 3.124 / 2.155 | 0.686 / 0.346 | 0.340 |

- 霧Post差は5/6条件で0.5ms以内、30×30近景は0.639msで目標超過。過剰な最適化はせず、この近景値を残す。最大フレームp95 12.349msは30fps予算33.33ms・60fps予算16.67msの両方以内（短時間計測、VSync OFF）。CPU main p95最大2.873ms。
- 詳細JSON/CSVは `outputs/envfx/e6/e6-3/bench-fog-optimized/`。再計測コマンド: `.\.venv\Scripts\python.exe scripts\run_envfx_e6_3_fog_bench.py outputs\envfx\e6\e6-3\bench-fog-next`。
- 全フレームRGBハッシュ比較、実機の30/60fps長時間計測、別解像度・別ドライバーでの計測は未実施。E6-4／E7は未着手。
