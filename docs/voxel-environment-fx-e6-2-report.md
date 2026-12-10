# E6-2 雪・吹雪 総合検品報告

## 修正

- 雨雪混在の648粒子上限を、入力数に比例した決定的な配分へ変更した。合計が上限以下なら全粒子を保持し、上限を超えるときは最大剰余で配分して各側を均等に間引く。雨または雪だけの場合は従来どおりその側だけを返す。
- 再現テストは、648雨＋1雪で雨647／雪1、3雨＋648雪で雨3／雪645となり、配分の向きを変えても合計648を使い切ることを確認する。雪なしの雨648粒は座標・アルファ・長さを含めて従来画素を保持する。
- 降雪Haze強度の条件を `WeatherHazeIntensity` にまとめた。天候が有効で `environment == outdoor` のときだけ雪強度を返し、それ以外は0。対話・キャプチャ連番・`full_fx` ベンチが同じ判定を使う。
- CLIに連番中のカメラターゲット移動 `--capture-pan-end x,y,z` を追加した。従来の `--capture-ortho-end` と組み合わせて、撮影中にパンとズームを行う。

## テスト・ビルド

- `envfx_precipitation_test.cpp`、`envfx_weather_test.cpp`、`envfx_rain_test.cpp`、`envfx_rain_shelter_test.cpp`、`envfx_ripple_test.cpp` をMSVCでコンパイル・実行し、すべて成功。
- `viewer/build.ps1` で `quarter_viewer.exe` と `quarter_viewer_dgpu.exe` をビルド。
- 屋内・洞窟の各シーンで、雪設定ありと `--weather-off` の同一フレームをRGB比較し、差分なし。屋内・洞窟では雪片と降雪Hazeの両方が消える。
- 雨回帰: 天候設定なしと、雨設定あり＋`--weather-off` の同一画像は差分なし。雨ONはOFFと差分があり、既存雨の描画経路も実行される。
- 遷移映像の80枚目は降雪0の終端。OFF画像との残差は主に樹木の風位相差で、雪粒子は消えている。

## 映像・起動

成果物は既存出力を上書きせず、山岳・森林・河川・ユニットを含む実マップ `srpg_mountain_30x30_2chars.scene` から作成した。

- 4段階比較GIF（8秒、10fps、パン＋ズーム）: `E:/ena-dri/repos/pixel-to-voxel-pipeline/outputs/envfx/e6/e6-2/review-v2/snow_strength_comparison.gif`
- OFF→通常雪→吹雪→晴天の遷移GIF（8秒、10fps、終端まで）: `E:/ena-dri/repos/pixel-to-voxel-pipeline/outputs/envfx/e6/e6-2/review-v2/snow_blizzard_clear_transition.gif`
- 共有用の軽量GIFは同じ出力先の `snow_strength_comparison_preview.gif` と `snow_blizzard_clear_transition_preview.gif`。幅640、5fpsで、どちらも8秒。
- 目視用起動BAT: `E:/ena-dri/repos/pixel-to-voxel-pipeline/launch_envfx_e6_2_viewer.bat`
- 起動BATはレビュー用の山岳シーンを開く。連番の再生成はプロジェクトルートで以下を実行する。出力先には未使用の空ディレクトリを指定する。

```powershell
.\viewer\build.ps1
.\.venv\Scripts\python.exe scripts\capture_e6_2_snow.py outputs\envfx\e6\e6-2\review-next
```

短時間ベンチは次のように空の出力先へ再生成できる。

```powershell
.\.venv\Scripts\python.exe scripts\run_envfx_e6_2_bench.py outputs\envfx\e6\e6-2\bench-next
```

- 目視: OFF／弱／中／強で降雪密度が段階的に増え、強では斜め横流れと落下が見える。近景の通路・橋・ユニットは認識でき、雪片は地形深度で隠れる。吹雪Hazeは遠景側に出て、比較画像では上側遠景の37.1%がHaze ON/OFFで5階調超変化し、中・下側には同閾値の変化がなかった。
- OFF同一フレームとの最大チャンネル差が20を超える画素の割合は、弱0.08%、中0.21%、強0.76%。これは粒子・Haze双方を含む画面差分の近似であり、粒子だけを分離した占有率ではない。
- インタラクティブな雪の固定視点確認は起動BAT、GIFはカメラ移動を確認できる。詳細フレームと屋内チェックは `outputs/envfx/e6/e6-2/review-v2/` に保存。

## 短時間性能比較

既存EnvFXベンチを使い、30×30／60×60実マップの近・標準・遠、各180測定フレーム＋30ウォームアップで雪ON/OFFを測った。シーン、視点、`full_fx`（影・DoF・Haze）、フレームペーシング条件をそろえた。全JSON/CSVと再現スクリプトは `outputs/envfx/e6/e6-2/bench-short/` にある。

| マップ・距離 | GPU p95 ms ON/OFF | フレームp95 ms ON/OFF | CPU main p95 ms ON/OFF |
| --- | ---: | ---: | ---: |
| 30×30 近 | 7.160 / 5.922 | 8.931 / 8.434 | 1.252 / 2.796 |
| 30×30 標準 | 9.049 / 9.005 | 11.820 / 11.544 | 1.549 / 1.652 |
| 30×30 遠 | 8.326 / 8.270 | 10.784 / 10.686 | 1.292 / 1.344 |
| 60×60 近 | 9.283 / 9.270 | 12.028 / 11.820 | 2.711 / 1.429 |
| 60×60 標準 | 12.608 / 12.495 | 16.426 / 15.733 | 5.151 / 2.814 |
| 60×60 遠 | 15.137 / 15.095 | 18.709 / 19.085 | 5.050 / 4.994 |

- GL GPUタイマーとパス別タイマーは利用可能で、GPU計測の未回収・スキップは0。パス別結果は各JSONの `pass_*_ms` を参照。解像度1280×720、OpenGL 3.3、実際に選ばれたレンダラーは `Intel(R) UHD Graphics 630`。PCにはGeForce RTX 3070もあるが、この比較はUHD 630で実行した。CPUはIntel Core i7-10700（8コア／16スレッド）。Windowsの現在のデスクトップモードは3840×2160、EnumDisplaySettingsの周波数値は29Hz（約30Hzモード）。
- vsync OFF、swap interval 0、FPS上限なし、3フレームin-flight、swap直前fence＋block wait。短いON/OFFを順次実行し、長時間ABBAは行っていない。
- 既存 `active_particles`／`active_spray_particles` と `draw_calls.envfx_particles` は宝箱系エフェクトの計測値で、雪粒子を数えない。このため雪粒子数・専用draw数は報告不能。描画負荷の差はGPU／フレーム時間と画面比較で観測した。
- ON/OFFのフレームp95差は絶対値0.10〜0.69ms。雪ONのフレームp95は8.93〜18.71msで、30fpsの33.33ms以内。60fpsの16.67msを超えたのは60×60遠景のON/OFF。GPU p95の増分は30×30近景で+1.24msと0.5msの目安を上回り、残る5条件は+0.12ms以内。この短時間ペアでは増分の再現性と60Hzの実表示は評価していない。

## 仕様上の扱いと残課題

- Hazeの既存ON/OFF設定は引き続き有効。Haze OFFでは雪係数を渡していてもシェーダーがHaze処理自体を行わない。Haze ONかつ降雪0、weather-off、屋内、洞窟では追加の降雪Hazeを0とし、既存の通常Haze設定に従う。
- 30×30山岳・森林を含む実画面で高さ差、遠景、通路、ユニットを確認した。降雪粒子は地形より上の空間から評価し、深度で隠れることを確認。地表への積雪と永続化はE7へ申し送る。
- ベンチの短時間ノイズを除く長時間ABBA、性能改善、他解像度・GPUの計測は未実施。HUDの粒子カウンターは雪用に拡張していない。
