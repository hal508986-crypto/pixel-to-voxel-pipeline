# 再現手順と統合案

参照先は [pixel-to-voxel-pipeline の固定コミット](https://github.com/hal508986-crypto/pixel-to-voxel-pipeline/tree/6aecfcbd43cee0aaa90e8e72d576753023acba22)。履歴、共通素体、研究原本、AGENTS.mdは変更していない。共通コードには元のライセンス表示を[同梱](voxel-combat-animation-skill/LICENSE)した。原本や依存パッケージの配布条件はそれぞれ別に確認する。

## Skillだけを試す

ZIPを展開し、voxel-combat-animation-skill を作業ディレクトリとする。SKILL.mdを入口にするか、任意の制作環境からreferencesの必要なファイルだけを読む。既存Skillの自動インストールや上書きは行わない。動作確認環境はWindows、Python 3.12.10、requirements.txt記載の各版。別の仮想環境で次を実行する。

```
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python examples/example.py
```

11テストは曲線、微分、保持、変位配分、投影、連結性、一定速度、支持、サブフレームの変位、倍率と復元、異常入力を含む。例は合図の制御点を使う。実GLBとOpenGLは不要。撮影にはOpenGL 3.3のスタンドアロンコンテキスト、動画抽出にはimageio-ffmpegが必要。描画は現行Windows環境で確認し、別のGPUやヘッドレスLinuxの画素一致は未検証。GLBの前提と実行例は[技術監査](voxel-combat-animation-skill/references/technical_audit.md)と[入口](voxel-combat-animation-skill/SKILL.md)を参照。

## 研究一式を再検査する

統合ZIPを展開し、その中の voxel_combat_animation_knowledge_distillation を作業ディレクトリとする。Pythonの -O は使用しない。記録済みの表・リンク・証拠パス・再生成ログ・感度の関係は、標準ライブラリだけで次のように確認できる。

```
python research/check.py
```

これは収録結果の整合性検査。ファイル自体のSHA-256はルートのSHA256SUMSを参照する。再集計するとファイルが変わるので、再実行には配布物の作業コピーを用いる。

## 実データからの再実行

1. [保存先一覧](ADOPTION.md)の3 ZIPと、各ZIPから同名フォルダを展開したものを統合フォルダの隣に置く。別の親に置く場合はその親を環境変数 VOXEL_STUDIES に絶対パスで指定する。命名は sources/locations.json の各キーと完全に合わせる。Driveが自動付加した連番は取り除く。ZIPは inventory の整合性検査用で、原本の中にある過去のZIPを再度展開する必要はない。
2. 展開済み入力のコードは信頼できる原本か確認する。研究原本への書き込みは行わず、再生成は一時ディレクトリに隔離する。実行対象のコードをサンドボックス化する機能はない。
3. 下記のコマンドで再実行する。表と図を作り直す。文章と判断記録は自動更新しないので、差を確認したあとで編集する。

```
python -m pip install -r voxel-combat-animation-skill/requirements.txt
python research/run.py
```

|研究用スクリプト|入力と出力|
|---|---|
|inventory|各原本のSHA256SUMS、ZIP内の目録とCRC、ローカルファイルを照合。sourcesに索引を作成|
|analyze、phases、angles|GLB、原画、密キー、既存監査、npzからクリップ・イベント・軌跡・区間・画像表と比較画像を作成|
|sensitivity、contracts|代表3本で時刻ずれと許可窓の対照を再測定。Mの前端差も撮影|
|media|3研究の版別映像から代表時刻の前後を抽出。全編は各原本のshowcaseとreviews内|
|curves、chart|補間値と2つの単独HTMLを再構築。CDN・サーバー不要|
|replay|Mのmotion、Pのbuild、Sのanimateを含む必要なコード・入力だけを一時コピー。共通rigとcraftの式に差し替え、R1・finalの構造、表示用頂点、イベント、行列、描画を原本と比較|
|evidence、check|人手で整理した台帳をCSV・JSON化し、参照、総数、データの一致を検査|

replay の置換は現行版の式の表記に依存する。別バージョンに対して差し替えの網羅性は保証しない。検査は192Hzで最大行列要素差0.001未満、同一主視点・24fpsで1フレーム当たり差分4画素未満の回帰用設定。今回は全組0画素だった。単一レンダラーに共通する不具合は除外できない。制作時のC++検査、Khronos検証、衝突検査をここで再実行するものではない。

任意の再梱包は python research/package.py で行う。親フォルダに同名ZIPがあれば停止するため、別の作業コピーを別の親へ置く。2つのZIPは個別に展開して全ファイルを照合し、Skillのテストまたは統合の記録検査を再実行する。

## 共通化の境界

|分類|現在の範囲|職種ごとに決めること|
|---|---|---|
|実装済み・原本再生で照合|rigの格納・補間、craftの曲線、renderとinspect_poseの描画|人体の主要姿勢、見せたい時刻、接続の取り方|
|実装済み・単体または限定例で確認|原画ベクトルのベイク、変位配分、Root差分、支持窓、投影・速度、変形契約、比較画像|制御点の意味、支持脚、測定点、許可区間と上限。台帳の値は対照候補として試す|
|研究バッチ限定|Mの部位中心、PとSの先端座標、既存npzとの照合、版別の原画名の読み替え|モデル固有のノード順、計測軸、単位|
|未共通化|両手拘束、足裏IK、衝突解消、職種ごとの武器契約、再生ビューワー、C++・Khronosの起動|Mのmotion.py、Pのmotion.pyとbuild.py、Sのmotion.pyとanimate.py、各原本の監査・viewerを参照。未対応形式を自動変換しない|

## 既存リポジトリへの統合案と優先順位

1. **優先度1　証拠を凍結**。将来の別ブランチで docs/research/voxel-combat-animation/ に採用記録、研究レポート、証拠台帳と再集計コードを置く。大容量原本はDriveへの参照とハッシュを維持。非公開資料へのリンクの公開範囲を事前確認する。
2. **優先度2　技術移植の盲検試験**。[計画](TRANSFER.md)に沿い、未知動作と未知の小道具を事前登録。先に短い左右入替試験で評価者の一致と所要時間を測る。入力漏洩があれば比較をやり直す。
3. **優先度3　互換と表示**。32pxの直接描画と縮小描画、倍率ありとなしを同一時刻でC++・別ローダー間比較し、表示の差と骨格の差を切り分ける。
4. **優先度4　共通部品化**。Skillは独立した単位で保持。scriptsへの組込みが必要なら既存ビルダーと名前空間を分け、各研究に薄い変換層を設ける。普段のCIは単体テスト、許可された入力とGPUがある環境だけで再生回帰・複数視点比較を行う。既存の生成器を置換する前に職種ごとの旧版・採用版を再照合する。
5. **優先度5　適用境界**。頭身、非対称な体格、別のカメラ、異なる表示倍率で再試験。一般化するのは再現できた判断だけに限定する。
