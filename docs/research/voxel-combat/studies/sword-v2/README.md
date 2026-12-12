# 片手剣士 v2　再生と再生成

viewer.html を端末に保存し、新しい Chrome または Edge で開く。ネットワーク不要。WebGL2 と DecompressionStream を使用する。初期表示は左が既存 v1、右が採用 v2。inline.html は軽量化した7候補版。動画は showcase.mp4 が等速、slow.mp4 が1/4倍速、reviews/comparison.mp4 が旧9本の同時再生。

## 見比べる順序

1. 実時間同期・等速で Sword_Combo を見る。長さの違うクリップは短い方が終端で待つ。
2. 打点同期で Sword_Slash_01 を選んで「打点へ」、そこから1コマ戻る。速度グラフは左右同じ縦倍率で横軸は各クリップの全長。橙が打点、白が現在時刻。左のv1は比較用に打点を推定した。
3. Sword_Dash、Swordsman_DashSlash の順で比較する。追加技のないv1は固定版に切り替わる。空中技は画角を広げる。ドラッグで両方回転、スペースで再生停止、左右キーで1コマ。拡大時に画面が狭いと像の一部が切れる。
4. 先端・刃元と斬撃面は検査用。面はGLBの計測ノードを192 Hzで評価し打点前3f〜後2fを結んだもの。物理的な衝突形状ではない。

## ファイル

- models/v1.glb は main の保存定義から再生成した既存版。final.glb は採用版でC++と共用。fixed.glb は個別調整した固定長版。short / long は各サイズ用、raw_short / raw_long は補正なし。R1〜R4、same_A〜D、fit_A〜D は比較用で失敗案を含む。blocking は原画確認用。
- props に単体GLBと計測定義、data に skeleton.json と transitions.json がある。密キーは data/版名.json。tracks はジョイント番号とTRS種別を連結したキー、秒、局所移動m、回転xyzw。*_poses の時刻は24fps、位置はvox、角度は度。*_contract の cap は片腕変位上限vox・肩への比率・目標方向の補正係数。*_root の root_vox はGLB内のRoot移動。external_mps だけをゲーム側で加算する。
- *_telemetry.npz は非丸めfloat64配列。元のGLBはfloat32。計測点の位置はワールドvox、速度はvox/s、回転は3×3、角速度はrad/s。先頭は Slash_01 など共通接頭辞を除いたクリップ名。
- reviews に監査結果、各版の動画、選定記録、実画素の検出座標、速度と投影量がある。plates に8方向シート、比較表、C++画像。研究の結論は REPORT.md、移植可能な判断基準は PRINCIPLES.md。
- baseline に採用記録、槍兵v2原本ZIP、片手剣士v1の定義と当時のコード。槍兵ZIPには武闘家v3原本も保存。Driveに単体掲載した剣は sword_、装備済み短・長版は swordsman_ で始まる。

```python
import numpy as np
with np.load('data/final_telemetry.npz') as z:
    i = np.argmin(abs(z['Combo_seconds'] - 17/24))
    print(z['Combo_tip'][i], z['Combo_rotation'][i], z['Combo_tip_velocity'][i])
```

## 作り直す

展開したコピーのルートで実行する。同名の生成物を更新するので保存原本で実行しない。Windows、Python 3.12、Node.js 26で確認。入力は input の正式GLBとビルダー、configs、baseline/v1/animations.json、baseline/sources/generators の既存ジェネレーター、およびトップ階層のソース。上流や基準ZIPへのアクセスは不要。上流とThree.jsのライセンスは input に同梱。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe rebuild.py --models-only
```

全再生成には OpenGL コンテキストとNode依存が必要。初回の依存インストールにネット接続を使う。

```powershell
npm ci
.\.venv\Scripts\python.exe rebuild.py
```

ブラウザとC++の実機検査も行う場合は次を使う。Chromeまたは BROWSER_CHANNEL=msedge が必要。実行ファイルの位置は環境に合わせる。

```powershell
npm install --no-save playwright-core@1.66.0
.\.venv\Scripts\python.exe rebuild.py --browser --quarter-viewer ../pixel-to-voxel-pipeline/viewer/build/quarter_viewer.exe
```

reproduce.py は一時ディレクトリで再生成し構造・形状・時間・関節行列を比較する。全ビルドの末尾で test_game.py も実行する。選定所見と報告書は記録として保持する。package_study.py は親ディレクトリに新しいZIPを作成し内容を照合する。同名のZIPが存在すれば停止する。
