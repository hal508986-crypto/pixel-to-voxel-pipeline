# E7 環境反応 実装計画

更新: 2026-12-11。E6 の確定契約と [ロードマップ](voxel-environment-fx-roadmap.md) §2・§4、[E6 計画](voxel-environment-fx-e6-plan.md)、[E6 総合報告](voxel-environment-fx-e6-report.md) を基点にする。E7 は天候に応じて地表表現を変える段階。雨による地表濡れ、`ground_snow` の明示 opt-in による積雪・残留・融解に続き、`ground_ice` の明示 opt-in で露天の濡れた地表へ薄氷を加える。水面凍結は含めない。

## 1. 表現と状態の分担

| 表現 | 状態の持ち方 | 今回の扱い |
|---|---|---|
| 濡れ | 雨量と既存 `WeatherTimeline` から時刻ごとに導く共有係数。地表の材質色を保ち、暗さと控えめな艶を加える | 実装する。`grounds` の矩形と高さで対象を限定し、`shelters` の領域と `waters` の地表高で除外する。地表の水平面だけに作用し、雨上がりの乾燥は時刻から再現可能にする |
| 積雪 | 降雪の蓄積と融解を時刻評価する共有係数。露天地表の広がりはワールド固定セルで表す | `ground_snow` 明示 opt-in で実装。初期融解は固定応答であり、気温連動と地形別の局所蓄積は後続判断 |
| 凍結 | `temperature_c` と既存雨濡れから時刻評価する共有係数。地表の青み・明度・控えめな艶・ワールド固定の細かな模様を足す。雪セルでは氷を抑える | `ground_ice` 明示 opt-in で露天の地表薄氷を実装。蓄積・解氷応答は初期固定値。水面凍結、通行・衝突、形状変化は後続 |
| 足跡 | 共有係数では表せない。位置・時刻を持つ疎な状態で地表に描く | 固定時刻の明示接地列を最大32件に制限して実装。実ゲーム歩行イベントとの接続は後続 |
| 泥 | 濡れとは別の素材状態・通行規則を要する可能性がある | ゲーム制作段階で要件を決める |
| 永続水たまり | E6 の短命な水面波紋とは寿命・保持・配置が異なる | E4 水面・シーン編集と併せて後続判断する |

## 2. 小さな実装順

1. **時刻評価の先行テスト**: 雨量の線形遷移から共有濡れ係数を計算する純粋関数を追加する。降雨中は蓄積し、雨量 0 では時間経過に応じて減衰する。初期値は蓄積応答1.5秒・乾燥応答8秒とし、撮影でも同じ値を使う。同じ seed・時刻で同じ値となり、フレーム数や delta time に依存しないことを確認する。
2. **シーン契約の先行テスト**: 既存 `<scene>.weather.json` の `grounds` / `waters` / `shelters` を再利用する。濡れ対象は地表矩形と `y` が一致する上向き面に限定し、屋根箱の水平範囲と天井高、同じ高さにある水面領域を除外する。`ground_wetness` は任意boolの明示 opt-in とし、未設定または `false` なら濡れだけを無効にする。雨・雪・風・既存領域は維持する。bool以外は他の不正sidecar値と同様に sidecar 全体を拒否する。
3. **単一描画経路**: 既存 `voxel_lit` の通常静的マテリアル経路に共有濡れ係数と小さな領域配列を渡す。EnvFXマスターOFF、天候OFF、濡れ0では既存シェーダー出力と同一にする。水・滝・溶岩・鉱石・草木・ユニット・HUDは対象外。GLB、衝突、フルスクリーンパスは変更しない。
4. **実マップ検証**: E6-1港町を複製し、石畳の近景と屋根領域を同じ画面に含める。天候・時刻・seed・カメラを共有し `ground_wetness` のみ OFF/ON にした雨中比較GIF、雨停止後の比較画像、1280×720生フレーム、sidecarと再生成手順を `outputs/envfx/e7/` の新規ディレクトリへ保存する。GIFは5〜10秒、10MiB以下。対応する屋根下ROIでは画素差0、露天石畳ROIでは差分ありを確認する。乾燥時間を短縮する場合は実運用値と試験値を記録し、完全乾燥を観測していない場合はその旨を明記する。
5. **互換・回帰検証**: E6天候・雨粒子・波紋テスト群とビューアービルドを実施する。E6既存雨sidecarと `ground_wetness` 未設定の雨中・雨後画像を比較し、雨・波紋の挙動を維持しつつ地表が染まらないことを確認する。sidecarなし、天候OFF、EnvFX OFFもRGB差0を確認する。
6. **積雪の小さな追加**: `ground_snow` を任意boolで追加し、`WeatherTimeline` から降雪量を時刻評価する。既存 `grounds` / `shelters` / `waters` と水平面判定を再利用し、8cm相当のワールド固定セルへ段階的に積雪を描く。初期値は蓄積応答12秒・停止後の融解応答45秒。気温入力は追加せず、雪の被覆下では地表濡れの暗さ・艶を減衰させる。先行テストで増加・停止後残留・融解・時刻再現・積雪0互換・雨濡れ併用を確認し、積雪・残留・融解の原寸比較を作る。
7. **露天地表の薄氷**: `ground_ice` 任意boolと `temperature_c`（摂氏）の初期値・遷移値を追加する。既存の濡れ係数と `grounds` / `shelters` / `waters` / 上向き法線マスクを使い、凍結は雨濡れ量と氷点下の強さから時刻評価する。初期凍結応答18秒、昇温後の解氷応答12秒。雪被覆下では氷を描かない。静水面を対象に含めず、滝・流れの凍結もしない。進行・残留・解氷・同時刻再現・凍結0互換・入力互換をテストし、同条件の原寸画像と5〜10秒の原寸GIFを保存する。

## 3. 互換性と検品条件

- `WeatherTimeline` の時刻、雨量、seed、既存scene契約を使い、通常表示・`--capture-seq`・ベンチの時刻決定を共有する。フレーム番号を状態の入力にしない。
- `weather.json` 未指定、`ground_wetness` 未設定/false、または `grounds` 未設定では濡れを無効にする。既存雨・粒子・`grounds` / `shelters` / `waters` は維持する。`--weather-off` は濡れを含む天候反応を無効化し、`--envfx 0` は全EnvFXを無効化する。
- `ground_snow` 未設定/false、または `grounds` 未設定では積雪を無効にする。雨濡れの opt-in と独立し、積雪0・設定なしでは従来画像とRGB差0。雪と濡れが共存するとき、雪被覆下の濡れ艶を抑制する。
- `ground_ice` 未設定/false、または `grounds` 未設定では薄氷を無効にする。`temperature_c` は省略時0℃。薄氷は既存 `WetnessAt` と摂氏の氷点下強度を時刻評価し、暖気へ戻ると残留後に融解する。雪被覆下では氷を描かない。水面は今回の対象外とし、既存水面マスクを誤って包括凍結へ流用しない。
- 地表指定があっても、水平水面・滝面・川・湖・鉱石・草木・骨付きユニット・HUDを濡らさない。屋根下は既存 `shelters` の箱で除外する。
- 追加依存、GLSL 330超の機能、新規全画面パス、配置ごとのCPU更新、全タイルGLB再生成はしない。
- UHD 630・720p・約29/30HzとRTX 3070の役割、および30/60fpsの計測目標は [E6 計画](voxel-environment-fx-e6-plan.md) §4を引き継ぐ。今回の短い代表比較で60Hz達成や長時間ABBAを主張しない。
- 積雪の目視承認後は凍結表現へ進め、薄氷の後に固定接地列による足跡検証を行う。ゲーム移動への接続は別途要件を決める。

## 4. 初回実装・検証記録

### 4.1 E6互換 opt-in と近景比較（2026-12-11 完了）

- `ground_wetness` 任意boolを weather v1 に追加。未設定/false は既存E6の雨・領域データをそのまま読み、地表濡れだけOFF。非boolはsidecarを拒否する。
- 2026-12-11 の `envfx_weather_test` で未設定/false/true/文字列/nullを検証。追加前のテストは `groundWetnessEnabled` 不在でコンパイル失敗（Red）、実装後に同テストが成功。
- 撮影スクリプト `scripts/capture_e7_ground_wetness_optin.py` は既存成果物を上書きしない新規出力先を要求し、E6 sidecarの設定なし/opt-in ONで、同時刻雨中GIFと雨後比較画像を生成する。
- 1280×720、固定カメラ・seed・降雨タイムラインで撮影。比較GIFは640×200、8秒、1,837,564 bytes。雨停止4.6秒後のON/OFF画像は全画面69,471画素に差、最大RGB差20。屋根箱内の石畳ROI（world XZ `(5.5, 5.5)`）は16×16画素すべて差0、露天石畳ROI（`(8.5, 2.5)`）は16×16画素すべて差あり。完全乾燥までは待っていない。
- 成果物は [`e7-opt-in`](../outputs/envfx/e7/e7-opt-in/) に新規保存。E6互換 sidecarでの雨中画像・雨後画像も含み、従来の `outputs/envfx/e7/` ファイルは上書きしていない。
- `envfx_weather_test`、`envfx_rain_test`、`envfx_rain_shelter_test`、`envfx_precipitation_test`、`envfx_ripple_test` はすべてMSVCで再コンパイル・実行しPASS。
- 再試行時のWin32_OperatingSystem値は FreeVirtualMemory 14,252,920KiB、FreePhysicalMemory 18,784,900KiB。`viewer/build.ps1` の通常版・dGPU版両方が成功し、C1002は再発しなかった。以前の失敗は同スクリプトのLTCGコンパイルで `C1002: compiler is out of heap space`、当時のFreeVirtualMemory約300MB、FreePhysicalMemory約12.4GiBだった。製品のLTCG設定は変更していない。

2026-12-11 時点の初回実装は雨濡れだけ。`WeatherTimeline` から雨の蓄積と雨後の減衰を時刻評価し、既存 `grounds` / `waters` / `shelters` を通常静的マテリアルのシェーダーへ渡す。EnvFX専用材質、植生、骨付きモデルにはこのシェーダー係数を渡さない。濡れは地表高と上向き法線で限定する。

- [10秒比較GIF](../outputs/envfx/e7/ground_wetness_rain_drydown_10s.gif): 640×360、10fps、2,231,216 bytes。撮影元100枚は `outputs/envfx/e7/frames/`、基準フレームは `ref_dry.png` / `ref_rain.png` / `ref_after_rain_5s.png`。
- [互換 RGB差分](../outputs/envfx/e7/compatibility_rgb_diff.json): 濡れ0、天候OFF、EnvFX OFFの各比較で変更画素0・最大RGB差0。
- [雨上がり濡れ差分](../outputs/envfx/e7/wetness_only_rgb_diff.json): 9.5秒（雨停止約5.3秒後）に同一scene・カメラで天候ON/OFFを比較。30,231画素に最大RGB差10を確認。降水粒子のない時刻にも地表の変化が残る。
- 天候時間・屋根下・水面・高さのC++テストと既存E6天候/降水回帰5本は合格。標準の通常版・dGPU版ビルドと実マップ撮影は成功。
- 初回の規定 `viewer/build.ps1` は2回ともMSVC `C1002: compiler is out of heap space` で失敗したが、空きメモリを確認して再試行した通常版・dGPU版は両方成功した。製品設定は変更していない。短い撮影から性能目標の達成は主張しない。

撮影シーンは既存 [港町v3 E6-1 シーン](../outputs/envfx/e6/e6-1/harbor-town/harbor_town_v3_rain.scene) を複製した。既存の石畳・芝生・建物・水面・ユニットを使い、シーン・GLBは再生成していない。

### 4.2 E7 積雪・残留・融解（2026-12-11 完了）

- `WeatherTimeline::SnowAccumulationAt` を追加。降雪量の線形遷移を時刻から積分し、降雪中は蓄積、降雪ゼロ後は固定45秒応答で指数融解する。初期蓄積応答12秒。温度入力は追加していない。同一時刻の値は描画回数・フレーム間隔に依存しない。
- weather v1 に任意bool `ground_snow` を追加。未設定/false はOFF、非boolはsidecar拒否。雨濡れ opt-in `ground_wetness` と独立し、雪と雨濡れは同時に有効化できる。
- 積雪は既存の通常静的マテリアル描画と地表マスクを再利用する。地表矩形・高さ・上向き法線に加え、屋根の `shelters` と `waters` を除外する。ワールド座標の約8cmセルで被覆を段階表示し、マテリアル色を残した部分合成で石畳模様・道境界を読めるようにする。積雪下では濡れ量を局所被覆率に応じて弱める。個別タイル更新、GLB・衝突・ジオメトリ変更、追加依存、全画面パスはなし。
- `envfx_weather_test` に時刻0/蓄積/止雪後残留/後続融解/同時刻再現/負時刻/雨雪同時入力/`ground_snow` 入力と地表・屋根・水面・高さのマスクを追加。変更前は期待どおり未実装APIとマスクでコンパイル失敗（Red）、実装後PASS。既存 `envfx_rain_test` / `envfx_rain_shelter_test` / `envfx_precipitation_test` / `envfx_ripple_test` もMSVC再コンパイル・実行でPASS。
- `viewer/build.ps1` の通常版・dGPU版が成功。新規撮影は港町v3 E6-1を複製し、石畳・道路・水面・屋根下を同画面で検品。0秒、22秒（降雪中）、36秒（止雪後）、72秒（融解中）のPNGは各1280×720。積雪0比較は変更画素0・最大RGB差0。22秒の雪ON/OFF比較（両方とも濡れON、同時刻・同カメラ）では27,560画素に差があり、最大RGB差125。幾何上の屋根下・水面除外は共通マスクのユニットテストで確認。
- [10秒弱の原寸GIF](../outputs/envfx/e7/e7-snow-final/ground_snow_accumulation_residual_melt_10s.gif): 1280×720、32フレーム、実保存時間9.92秒、3.226fps相当、2,404,972 bytes。32枚は2.5秒ごとの撮影で、GIF内では0〜77.5秒を早送りする。個別PNGは0/22/36/72秒の実時間状態。条件・フレーム数・サイズは [`capture_report.json`](../outputs/envfx/e7/e7-snow-final/capture_report.json)、再生成は [`capture_e7_ground_snow.py`](../scripts/capture_e7_ground_snow.py) に記録。
- UHD 630・1280×720・medium・VSync OFF・30 warmup / 120計測フレーム・finish有効の単発比較を実施。積雪ON GPU平均/p95は5.696/5.846ms、OFFは5.697/5.820ms（差 -0.001/+0.027ms）。フレームp95はON 12.883ms / OFF 13.698ms。この短い比較ではGPU差を明確に観測しないが、単発値なので統計的有意性や長時間性能は主張しない。
- 積雪0、`--weather-off`、`--envfx 0` の雪ON/OFF各比較は変更画素0・最大RGB差0。降雪中と雨濡れを同時に有効化した状態で地表差があり、地形マスクで屋根・水面を除外する。
- 詳細は [`bench_snow_on.json`](../outputs/envfx/e7/e7-snow-final/bench_snow_on.json) / [`bench_snow_off.json`](../outputs/envfx/e7/e7-snow-final/bench_snow_off.json)、[`ground_snow_rgb_diff.json`](../outputs/envfx/e7/e7-snow-final/ground_snow_rgb_diff.json) と [`capture_report.json`](../outputs/envfx/e7/e7-snow-final/capture_report.json)。
- 今回の視覚確認は港町シーン・固定カメラ。気温連動、積雪深による形状変化、屋根・植生・ユニットへの積雪、実ゲームでの歩行・衝突変化は未実装。後続の凍結・足跡へは進んでいない。

### 4.3 E7-2 露天地表の薄氷（2026-12-11 完了）

- `ground_ice` 任意boolと天候状態の `temperature_c`（摂氏、-80〜60）を追加。未設定は薄氷OFF・0℃。温度は `WeatherTimeline` の初期状態・遷移・プリセットに含め、雨・雪・既存天候入力を保持する。
- `WeatherTimeline::GroundFreezeAt` は時刻を0.25秒刻みで評価し、既存の `WetnessAt` と `clamp(-temperature_c / 8, 0, 1)` の積へ18秒応答で近づける。暖気側では12秒応答で融解する。同じ時刻の結果は呼び出し順や描画FPSに依存しない。
- 既存地表描画を共有し、`grounds` / `shelters` / `waters`・高さ・上向き法線のマスクで露天石畳を限定。青み・わずかな明度・控えめな艶・ワールド固定の細かな凍結模様を重ねる。雪セルでは氷を抑え、雪被覆の下へ氷を浮かせない。水面・滝・川の凍結、衝突・通行・破壊・局所状態・足跡、GLB再生成、追加依存はなし。
- `envfx_weather_test` に凍結進行・温度復帰後の残留/融解・時刻再現・負時刻・温度入力と `ground_ice` のbool契約を先行追加し、変更前に未実装APIでRed、変更後にPASSを確認。`envfx_weather_test`、`envfx_rain_test`、`envfx_rain_shelter_test`、`envfx_precipitation_test`、`envfx_ripple_test` を現行コードでMSVC再コンパイルしてすべてPASS。ギャラリー配信にも新E7画像ルートと `/envfx-gallery/` 接頭辞の回帰テストを追加し、全9件PASS。
- `viewer/build.ps1` の通常版・dGPU版とも成功。既存の港町v3 E6-1を複製し、1280×720・近景カメラで撮影。原寸GIFは32フレーム、9.92秒、4,517,994 bytes。GIF内の早送りは0〜77.5秒を2.5秒間隔。状態別PNGは雨で濡れた4秒、氷の広がり22秒、止雨後の残留38秒、昇温後の融解70秒。生成先は新規 [`e7-ground-ice-close`](../outputs/envfx/e7/e7-ground-ice-close/)。
- 22秒・同一シーン/カメラ/雨濡れの `ground_ice` ON/OFFで119,081画素に差、最大RGB差34。露天道路 ROI は17,012画素に差・最大RGB差33、水面内側 ROI と屋根 ROI は双方0差。`--weather-off` と `--envfx 0` は全画面で変更画素0・最大RGB差0。ROI座標は `capture_report.json` に記録した。
- Intel UHD 630・1280×720・medium・VSync OFF・30 warmup/120計測・finish有効の短い単発比較: GPU平均/p95はON 5.680/5.797ms、OFF 5.659/5.789ms。フレームp95はON 13.252ms、OFF 13.071ms。単発計測のため差の有意性や長時間性能は主張しない。生JSONとログは `bench_ice_on/off.*`、詳細は [`capture_report.json`](../outputs/envfx/e7/e7-ground-ice-close/capture_report.json)。
- サイドパネルの環境FXギャラリーにE7項目を追加し、PNG連番・ON/OFF・状態画像を表示。読み取り専用配信のE7許可ディレクトリと `/envfx-gallery/` パスを回帰確認した。ギャラリーのサービスはローカル限定で起動し、Tailscale Serveルートには変更を加えていない。
- 再生成は `.\\viewer\\build.ps1` の後に `.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_ice.py outputs\\envfx\\e7\\e7-ground-ice-next`。ベンチは capture_report の条件に合わせて `quarter_viewer.exe --envfx-bench` を `scenes/harbor_town_v3_ground_ice.scene` と `harbor_town_v3_ground_ice_off.scene` で実行する。完全に融解する時間・気温モデルのゲーム内妥当性・実ゲーム移動時の挙動は未検証。

### 4.4 E7 足跡（2026-12-11 実装・目視確認用）

- 既存のゲーム歩行・接地イベントAPIは見つからなかったため、weather v1 に `ground_footprints: true` と固定時刻の `footsteps` 列を追加した。各イベントは `time` / `x` / `y` / `z` / `yaw` を持ち、時刻順の最大32件に制限する。足跡列は `ground_snow: true` を要求し、接地時刻に積雪量が0.2以上であること、既存 `grounds` / `shelters` / `waters` マスクを通過することを sidecar 読込時に検証する。
- 表示濃度はイベントから4秒間維持し、4〜18秒でsmoothstep減衰、18秒で消える。現在時刻から毎回計算するため、停止・巻戻し・再生で状態を蓄積せず、同じ時刻は同じ画素になる。左右交互の接地はイベント列の左右位置差で表す。描画は既存の静的地表シェーダー内でワールドX/Z・向きを評価し、雪被覆のある水平な露天地表だけに圧雪色を重ねる。カメラ移動で足跡位置は動かない。
- `envfx_weather_test` に時間・寿命・決定性、負時刻、雪opt-in、時刻順、32件上限、積雪なし、屋根下、水面上の拒否、左右交互位置を追加。先に追加したテストは `FootstepFadeAt` とsidecar列の未実装でコンパイル失敗（Red）、実装後にPASS。
- 撮影・再生成スクリプトは [`capture_e7_ground_footprints.py`](../scripts/capture_e7_ground_footprints.py)。既存E6-1港町を複製し、積雪opt-inと0.72秒ごとの左右交互イベント16件を使う。新規成果物は [`e7-footprints-final`](../outputs/envfx/e7/e7-footprints-final/) に出力し、石畳近景の状態PNGを20 / 34 / 43秒で撮影した。原寸GIFは [`ground_footprints_accumulation_fade_7s.gif`](../outputs/envfx/e7/e7-footprints-final/ground_footprints_accumulation_fade_7s.gif)、1280×720・32フレーム・7秒・4,077,795 bytes。代表PNGは [`footprints_fresh.png`](../outputs/envfx/e7/e7-footprints-final/footprints_fresh.png)。
- 同じ20秒・カメラ・天候で足跡opt-inだけを切り替えた比較は3,245画素に差、最大RGB差47。`--weather-off` と `--envfx 0` の各ON/OFF比較はいずれも変更画素0・最大RGB差0。結果は [`footprints_rgb_diff.json`](../outputs/envfx/e7/e7-footprints-final/footprints_rgb_diff.json) と [`footprints_compatibility_rgb_diff.json`](../outputs/envfx/e7/e7-footprints-final/footprints_compatibility_rgb_diff.json)。
- 通常版・dGPU版の `viewer/build.ps1` が成功。関連E6/E7の `envfx_weather_test` / `envfx_rain_test` / `envfx_rain_shelter_test` / `envfx_precipitation_test` / `envfx_ripple_test` はMSVCで再コンパイルして全PASS。
- Intel UHD 630・1280×720・VSync OFF・GPU finish有効・30 warmup / 120計測フレームの短い単発比較では、足跡ON/OFF GPU平均7.986 / 5.793 ms（差 +2.192 ms）、p95 8.230 / 5.974 ms（差 +2.256 ms）、frame p95 15.736 / 11.557 ms（差 +4.179 ms）。この単発では処理時間の増加を観測した。短い1回の比較だけで原因の内訳や長時間性能は断定しない。範囲外のイベント走査を省くワールド境界判定を入れた後の値で、条件・生JSONは `capture_report.json` と `bench_footprints_on/off.json` に記録。
- この映像は固定時刻の明示接地イベント列を検証する入口で、既存ユニットはシーン上で静止し、イベント列の終点を足元に合わせている。ゲームの移動経路・接地イベントには未接続。雪でない地面・屋根下・水面・遮蔽外へのイベントは拒否し、描画側も既存の地表マスクを使う。足跡の凍結、泥、通行・衝突、永続保存は対象外。
- 再生成: `.\\viewer\\build.ps1` の後に `.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_footprints.py outputs\\envfx\\e7\\e7-footprints-next`。計測は同スクリプトがON/OFFの120フレーム比較を保存する。

#### 4.4.1 Walk連動の撮影入口（2026-12-11 追補）

- Solレビューで従来の静止ユニット映像では歩行と足跡の時間同期を確認できないと指摘されたため、撮影スクリプトを修正した。`--capture-seq` の固定scene姿勢を使わず、32フレームそれぞれで港町シーンの `unit_sword.glb` の位置・既存 `Walk` クリップ位相・環境時刻を同じ時刻値から設定する。移動は +X、0.22m/0.72秒、足跡は同じ周期で左右交互。既存GLBとクリップは再生成していない。
- 原寸PNG 32枚から1280×720・32フレーム・7.04秒・4,065,773 bytesのGIFを生成。足元と積雪地表が画面内に入る近景カメラを使用した。GIFは環境時刻7〜45.75秒を早送りし、足跡の生成・保持・消散を表示する。代表フレームは [`walk_review_frame.png`](../outputs/envfx/e7/e7-footprints-walk-final/walk_review_frame.png)、GIFは [`ground_footprints_accumulation_fade_7s.gif`](../outputs/envfx/e7/e7-footprints-walk-final/ground_footprints_accumulation_fade_7s.gif)。同時刻20秒のON/OFF比較は3,489画素に差、最大RGB差47。`--weather-off` / `--envfx 0` は双方とも0画素差。
- 一度目の再生成では比較用OFFシーンだけユニット位置を追従させておらず、`--weather-off`比較に5,655画素差が出た。撮影スクリプトを直し、以降の比較ではON/OFFシーンの配置・姿勢を一致させて0画素差を確認した。失敗出力は別ディレクトリに残し、既存のE7成果物は上書きしていない。
- 簡潔な逆順ペアとして、同じ地表・カメラ・時刻20秒・30 warmup/120計測・finish有効でOFF→ONを計測した。UHD 630のGPU p95はOFF 7.943ms、ON 8.141ms（差 +0.198ms）。以前の単発比較 +2.256ms は再現せず、明確な画素ごとの足跡負荷増分を確定できないため、シェーダー走査の最適化は追加していない。今回も1ペアのため有意性・長時間性能は主張しない。生JSONは `outputs/envfx/e7/e7-footprints-walk-final/bench_footprints_off.json` / `bench_footprints_on.json`。
- 撮影経路は再現可能な検品入口で、実ゲームの `SceneWalkGrid::TryMove`、hero/ally の Attack/Walk/Idle 状態機械や接地イベントには未接続。停止・旋回・空振り時に実ゲームがイベントを抑止する検証も未実施。実ゲーム統合は次工程の計画として残す。E7足跡用sidecarの固定列、ON/OFF、寿命、32件上限、時刻再現は維持する。
- `viewer/build.ps1` 通常版・dGPU版を再ビルドして成功。関連C++テスト5本（`envfx_weather_test`、`envfx_rain_test`、`envfx_rain_shelter_test`、`envfx_precipitation_test`、`envfx_ripple_test`）と撮影スクリプトのPython構文検査がPASS。
- 再生成: `.\\viewer\\build.ps1` の後に `.\\.venv\\Scripts\\python.exe scripts\\capture_e7_ground_footprints.py outputs\\envfx\\e7\\e7-footprints-walk-next`。短いベンチはOFF→ON順に実行する。
