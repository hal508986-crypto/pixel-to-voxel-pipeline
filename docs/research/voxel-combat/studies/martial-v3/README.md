# 間合い ｜ 三頭身ボクセル武闘家

無彩色の正式素体で、静止から打点までの加速と拳・足の読みやすさを研究した独立パック。外部への公開や本体への組み込みはしていません。

## 最初に見るもの

- [スマートフォン用動画](showcase.mp4)　全12技を約14.71秒で再生。H.264、960×960、24fps、音声なし。
- [単独ビューワー](viewer.html)　ダウンロードして最近のChromeで開く。ネット接続は不要。初版と採用版で打点が異なるので、姿勢比較には「打点同期」→「打点へ」、テンポ比較には「実時間同期」を使う。1コマは24fps換算。共通倍率は左右の表示領域から一度決まり、ポーズによる自動ズームは行わない。
- [研究レポート](REPORT.md)　採用理由、失敗例、検証範囲、参考資料。
- [重点5技の比較](plates/rounds.png) ／ [通常速度の比較](reviews/before_after.mp4) ／ [両視点の4倍スロー](reviews/slow.mp4)

## GLBの選び方

| ファイル | 用途 |
|---|---|
| [final.glb](models/final.glb) | 採用版。標準glTF再生向け。末端の拡大と関節の微小な平行移動を併用。動画とHTMLの採用版はこちら。 |
| [runtime.glb](models/runtime.glb) | リポジトリの quarter_viewer.exe 用。採用版と全移動・回転キーが一致。scaleトラックを省く。 |
| [fixed.glb](models/fixed.glb) | 骨長固定。Pelvisの移動と関節回転だけで再生する。 |
| R1～R4 | 制作過程。監査で落ちた箇所も保存。 |
| blocking | 原画を順番に並べた検討用。演技時間は無効。 |

**quarter_viewer.exe では runtime.glb を選択してください。** この環境では final.glb の末端拡大時に拳などが離れます。[実機の採用版](plates/cpp_final.png) と [互換版](plates/cpp_runtime.png) の同角度比較を参照。ほかのゲームエンジンで同じ症状が出るかは未確認です。

## 再生成

入力は同梱の input/voxel_base3h_ref.glb 。上流 [main の確認時点](https://github.com/hal508986-crypto/pixel-to-voxel-pipeline/tree/6aecfcbd43cee0aaa90e8e72d576753023acba22) の公式ビルダーと設定から別の場所に再生成して SHA-256 が一致したものです。正式な骨格・基本モーションは configs/ に同梱。公式素体の再生成が必要な場合だけ次を実行します。

```powershell
python input/build_voxel_base3h_ref.py --out-dir reference_check
Get-FileHash reference_check/voxel_base3h_ref.glb
```

期待値は 1b5c7b4305480a4ded5e560e2b8f3a74f88b58aff3c6028421863d84140e9b05。基本4クリップはこの入力をそのまま保持します。元リポジトリ、Froxel、Blender、外部モデルは武闘家の再生成に不要です。

Windows、Python 3.12、Node 26、OpenGL 3.3 以上で検証。パックを展開し、コピーした作業用フォルダをカレントにします。同名の研究出力は再生成されます。依存パッケージの初回取得には通信が必要です。

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt
& $py rebuild.py --models-only
npm ci
& $py rebuild.py
```

- 先頭の --models-only は GLB と定義のみを再生成する独立したコマンド。全工程だけを実行するときは省略可。別フォルダで20 GLBと77定義ファイルを再生成し、バイト一致を確認。
- 全工程は GLB、Khronos、研究監査、画像、動画、HTML、単体テストを更新。研究者の文章・独立評価・当時の実機画像は生成工程の外に置く。動画のバイナリはドライバやフォント、エンコーダに依存。
- 追加のChromeテストは Chrome と `npm install --no-save playwright-core@1.66.0` を用意して `node browser_test.cjs`、`node playback.cjs`。前者はUI、後者は各動画の等速デコード再生。ブラウザを閉じるまで自動で行う。
- 実機の再撮影は `python cpp_capture.py <quarter_viewer.exeのパス>`。C++プロジェクトは上流の viewer/build.ps1 で構築。撮影時のバイナリは同梱しない。
- `python -m unittest test_study` は既存のファイルを対象に検査する。技術監査は `python audit.py final fixed runtime`、Khronosは `node validate.cjs`。

## データの読み方

- poses.py と revisions.py が原画と版ごとの差分。motion.py でタイムシートをサンプルし、脚IK、全身FK、誇張量、局所TRSを生成。rig.py がGLBの読み書きと再生を担う。
- data/各版_poses.json は主要ポーズ、timelineの整数は24fps。body は骨盤の高さ・前後・左右、胸の向き・前傾・横傾、骨盤の向き、視線の下向き角。腕と脚の列は poses.py 冒頭を参照。大文字 L/R は腕、小文字 l/r は脚。
- data/各版.json は密キー。時刻は秒、移動はm、回転はxyzw、スケールは倍率。名前に Martial_ を付けるとGLBクリップ名になる。data/各版_root.json は原地再生時の骨盤座標列と外部速度。Root は原点で固定。+Yが上、+Zが正面。Martial_Dashのみ外部で毎秒1.5m前進を想定。攻撃時の踏み込み・跳躍はPelvisに含む。攻撃の移動量を二重加算しない。
- profiles.json と data/各版_contract.json は許可値と区間。詳細は研究レポート。reviews/各版.json は384Hz監査、reviews/khronos.json は公式検査。rig.py の読み込み時にも法線と剛体ウェイトを検査する。
- plates/views の版名・技・サイズ別PNGは上段が斜め前2方向と斜め後2方向、下段が両側面・正面・背面。reviews/projection.csv は攻撃末端の比較。reviews/raster.json は連続コマの孤立部分検査。
- input/LICENSE は上流MIT、input/THREE-LICENSE.txt は単独ビューワーに組み込んだ Three.js のMIT表示。参考ゲームの画像・音源・動画、第三者モーションは含まない。
