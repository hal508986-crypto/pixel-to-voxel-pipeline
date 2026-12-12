# 3頭身ボクセル両手槍兵 v2

まず viewer.html をダウンロードし、ChromeまたはEdgeの新しい版でローカルファイルとして開く。インターネット接続不要。Driveのプレビュー内ではスクリプトが動かない場合がある。WebGL2 と DecompressionStream が必要。表示が重いときは7候補に絞った inline.html、または showcase.mp4 と slow.mp4 を使う。

## 比較の見どころ

1. 「初版と採用版」で Spear_Combo を等速で再生し、初段から次の動作に移る間を確認する。
2. 「固定と採用版」で Spear_Lunge を「打点へ」で止め、両方を同じ角度から見る。ドラッグで回転、左右キーでコマ送り、スペースで再生・停止。
3. Spear_JumpAttack で「短槍と長槍」を選び、0.25倍速で31〜37fを見る。骨格・軌跡は検査用の表示だけに用いる。
4. 完全版の左右セレクターで same と fit の方式比較、各ラウンドを選択できる。R1〜R4とsame_Aには既知の破綻がある。詳細は REPORT.md を参照。

## ファイル案内

| ファイル | 内容 |
|---|---|
| models/final.glb | 標準の採用版。0〜3が基本、4〜15が槍兵 |
| models/runtime.glb | C++向け。スケールなしの採用版と同じ内容 |
| models/fixed.glb | 固定長用に再調整した版 |
| models/short.glb、long.glb | それぞれ再ベイクしたキャラクター。Driveでの個別名は spearman_short、spearman_long |
| props | 単体GLBのshort、standard、longと計測点のcontract.json。Driveの個別名は spear_ で始まる |
| models/blocking.glb、R1〜R4、same_*、fit_* | 原画、反復、同条件実験、個別調整実験 |
| data | skeleton.json、transitions.json、各版の密キー、原画、動作イベント、Root、誇張契約とテレメトリ |
| plates | blocking、comparison、control、tuned、sizes、C++実機画像、viewsの8方向シート |
| reviews | 各版の監査、実画素CSV、重なり、評価、ブラウザ・再生成ログ、比較動画 |
| baseline | 武闘家v3の採用記録と元のZIP。槍兵のビルド入力には含めない |

data/final.json の seconds は秒、tracks のキーは関節番号とTRS種別。translation はm、rotation はxyzw。*_poses.json では時間は24 fps換算、位置はvox、角度は度。*_root.json の root_vox はGLBにベイク済みなので二重に適用しない。*_contract.json の range_vox は順に片腕の変位上限、肩への配分率、左手の拡大率増分。profiles.json は生成した設定の写し。原画の初期値は poses.py、版ごとの差分は revisions.py、補間とベイク頻度は build.py、IKとプロファイルは motion.py で変更できる。

*_telemetry.npz は実GLBから768 Hzで計測した倍精度配列。元のGLBのfloat32精度を超えて復元するものではない。接頭辞は Spear_ を除くクリップ名。seconds の各時刻に対し tip、butt、center、root、grip_L/R、palm_L/R はワールド位置vox、axis は単位方向、interval と slide はvox。

```python
import numpy as np
with np.load("data/final_telemetry.npz") as t:
    i = np.argmin(abs(t["Combo_seconds"] - 18/24))
    print(t["Combo_tip"][i], t["Combo_palm_L"][i])
```

## 再生成

配布物のコピーを展開してそのルートで実行する。再生成するとコピー内の同名出力が更新される。Windows、Python 3.12、Node.js 26で検証。アニメーションの入力は input/voxel_base3h_ref.glb と同梱のPythonソース。上流への接続やFroxelでの再構築は不要。configs と input のビルダーは出典確認用で、共通素体をゼロから作り直す場合は参照リポジトリの同一コミットと依存環境を使用する。元のMITライセンスとThree.jsのライセンスを input に同梱した。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe rebuild.py --models-only
```

全監査・描画・動画・HTMLにはOpenGLのスタンドアロンコンテキストとNode依存が必要。以下は完全ビルド。依存の初回インストールにはネット接続が必要。

```powershell
npm ci
.\.venv\Scripts\python.exe rebuild.py
```

C++とブラウザの検査を含める場合は、既存の quarter_viewer.exe を指定する。Chromeが必要。Edgeの場合は BROWSER_CHANNEL を msedge にする。

```powershell
npm install --no-save playwright-core@1.66.0
.\.venv\Scripts\python.exe rebuild.py --browser --quarter-viewer ../pixel-to-voxel-pipeline/viewer/build/quarter_viewer.exe
```

reproduce.py は一時フォルダで入力とコードからGLBを再生成して照合する。test_game.py は生成済み監査も使う。完全ビルド末尾で両方が実行される。レビュー所見、採用記録と報告書は人手で管理する記録で、自動生成されない。配布時のハッシュは SHA256SUMS。package_study.py は親フォルダに新しいZIPを作り、展開内容のダイジェストを再確認する。既存の同名ZIPがある場合は停止する。
