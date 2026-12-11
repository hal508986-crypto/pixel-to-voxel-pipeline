# Environment FX E8.3 — 環境エディタ

更新: 2026-12-11。E8.1 preset v1 と weather v1 を編集するローカル Windows UI を追加した。E8計画、E8.1/2のコード・出力・検証記録は変更していない。

## 起動と操作

リポジトリルートの PowerShell から起動する。

```powershell
.\.venv\Scripts\python.exe -m scripts.envfx_editor configs\envfx\presets\field_rain.envpreset.json
```

1. `presetを開く` で `*.envpreset.json` を選ぶ。weather v1 はpresetからの相対参照として開く。
2. 環境区分、初期雨・雪・霧・風速・風向・気温を編集する。既存の遷移を選んで時刻・長さ・遷移先を編集でき、新規遷移は初期値を複製して追加できる。
3. `3D / HD-2D で検証` を押す。現在の編集内容を一時フォルダーへ出し、実際の `quarter_viewer.exe` と `hd2d_hybrid_viewer.exe` に読み込ませて各1280×720で撮影する。検証が通るまで保存ボタンは有効にならず、検証後に編集すれば再び無効になる。成功後は `3D画像を開く` / `HD-2D画像を開く` から原寸PNGを既定の画像アプリで開ける。画像はエディタ起動中に保持し、次の検証・presetの読み直し・エディタ終了時に削除する。
4. `別名で保存…` で出力名と保存先を明示する。`<名前>.envpreset.json` と `<名前>.weather.json` の組を作り、presetは同じフォルダーのweatherを相対参照する。どちらか同名のファイルが既にあれば保存を中断する。入力文書は変更しない。

サンプル設定を再検証し、画像を新しいフォルダーに撮る例:

```powershell
.\.venv\Scripts\python.exe -m scripts.validate_envfx_editor_output `
  --preset outputs\envfx\e8\e8_3\field_editor_demo.envpreset.json `
  --output-dir outputs\envfx\e8\e8_3\preview_again
```

検証出力先には既存のPNGまたは計測JSONを指定しない。上書きはせずエラーで止まる。

## 編集・互換範囲

エディタは E8.1 preset v1 の三フィールドを保ち、weather v1 の環境区分、初期値、既存遷移を編集する。named preset を直接書き換えず、初期値や遷移先がその名前を参照していて変更された場合は、対象のstateだけをweather内の直接指定へ展開する。named preset辞書そのものは保持する。新規遷移は `transitions` 末尾に追加し、最後の時刻より後であることを確認する。

weather JSON全体を読み直して再構築せず、編集対象のキーだけを変更する。省略値、未編集のstateキー、named preset、遷移列の他の項目、`grounds` / `waters` / `shelters` / `footsteps`、地表効果opt-in、`fog_layer`、将来フィールドを保持する。未編集の複雑なweather構成を編集可能なUIへ無理に展開しない。書出し後は必ず既存の両ローダーへ通す。

初期値フォームは読込時のweatherを基準に毎回組み立てる。編集中に値を変更してから元へ戻した場合、元のnamed preset参照・省略キー・その他の初期値を保ち、入力欄どおりの実効値で保存する。初期値と遷移先の浮動小数表示には round-trip 表記を使い、表示と入力を往復しても元の値を丸めない。遷移入力が不正なまま別の遷移を選ぶと、エラーを表示して現在の選択と入力欄を維持する。

| 項目 | 3D quarter viewer | HD-2D P5 Field |
|---|---|---|
| 雨・雪・霧・風 | weather v1 の既存経路で読込・表示 | preset/weather v1を読む。霧だけ表示、雨・雪・風はno-op |
| 気温 | weather v1項目として保持。地表凍結計算等の既存経路で利用 | 設定値として保持するが描画はno-op |
| 環境区分 | weather v1の入力として検証 | 入力として読み込むが、区分別の追加描画はしない |
| 地表・水面・遮蔽・足跡 | sidecarに保存された従来のscene固有データを保持 | 現在no-op。エディタは編集しない |

気象時刻はエディタの検証で2.0秒を使う。preset v1に時刻・quality・camera・seed項目を加えていない。3DとHybridのカメラ・描画パスが異なるため、出力画像は各経路で設定を読めた確認用で、画素比較ではない。エディタと検証スクリプトはローカル起動だけで、読み取り専用Tailscaleビューアーへ編集機能を追加しない。

## 成果物

`outputs/envfx/e8/e8_3/` のデモ設定は `field_rain` を元に作成した。初期霧0.38・雪0.1・気温-2°C、8秒時点で5秒かけて雨0.12・霧0.55・風速2m/sへ移るweather v1である。

- `field_editor_demo.envpreset.json` / `field_editor_demo.weather.json`: 新規presetとweatherのペア
- `field_editor_ui_demo.envpreset.json` / `field_editor_ui_demo.weather.json`: Tk UIから編集・実ローダー検証後に別名保存したペア。保存後の再読込も両ビューアーで検証
- `field30_3d_envfx_editor.png`: 3D実ローダーの読み込みと撮影、1280×720
- `field30_hybrid_envfx_editor.png`: HD-2D P5 Field実ローダーの読み込みと撮影、1280×720
- `field30_hybrid_envfx_editor_benchmark.json`: Hybrid短区間キャプチャの計測記録
- `environment_editor_ui.png`: presetを開き、両ビューアー検証を成功させた後のUI画面。Windowsのウィンドウキャプチャ原寸1592×1188
- `ui_saved_validation/`: UI保存後のpreset/weatherを実ローダーで再読込した3D・Hybrid画像と計測JSON

## 回帰・既知の制限

- `.venv\Scripts\python.exe -m unittest tests.test_envfx_editor -v`: 11件成功。従来の保持・参照・保存ケースに加え、初期値の変更後の巻き戻し、round-trip精度、遷移入力エラー時の選択維持、プレビューの既定画像アプリ起動とセッション寿命を確認。
- `.venv\Scripts\python.exe -m py_compile scripts\envfx_editor.py scripts\envfx_editor_data.py scripts\envfx_editor_validate.py scripts\validate_envfx_editor_output.py tests\test_envfx_editor.py`: 成功。
- `validate_envfx_editor_output` と同じ実ローダー処理で空の `verification_cli/` へ再撮影し、1280×720を確認。
- `field_editor_demo` は quarter viewer と Hybrid の両方で実読込、ENVFX loader warningなし、1280×720キャプチャを確認。Tk UIからも `3D / HD-2D で検証` を操作して成功表示を確認した。
- UIから保存した `field_editor_ui_demo` を別プロセスで再読込し、quarter viewer と Hybrid の両方で再撮影成功、各1280×720を確認。
- レビュー追試 `outputs/envfx/e8/e8_3/review_followup/field_roundtrip.envpreset.json` は初期雨を変更後に元へ戻して別名保存し、再読込後に両実ローダーで各1280×720を撮影した。PNGと計測JSONは同フォルダーの `validation/` にある。
- E8.2の指定P4/P5回帰で記録された `31 passed / 2 failed` は本作業でも保持する。失敗は `test_regression_hashes_unchanged` / `test_source_integrity` の保存baseline `76342fc60eec9b8e29e1ac035a3a3b946dad521b73b004324700d6d73ac70d0a` と、既存quarter viewer `e4ace0562890a6fc02a50873126f9a5da743ac43d7dd3f45d7488c428c33f4f0` のSHA-256不一致としてE8.2報告に記録済み。テスト、baseline、viewer実行ファイルを変更していない。
- 遷移の時刻順、weather全体の範囲、schema、scene masksを含む最終判定は実ローダーが行う。エディタは未知/高度なweather構成を編集しない。named preset辞書自体の編集・削除、地形sidecarやGLBへの書込み、気温・風・降水のHD-2D描画は対象外。
- プレビューPNGはシステム一時領域に保存し、セッション終了時に削除する。後で保管する場合は検証スクリプトの `--output-dir` を指定する。
- E8.2に記録された約29/30Hz機での20フレームHybrid計測は短いsmoke値であり、今回のエディタ評価や長時間性能の主張には転用しない。
- 作業中に `viewer/build_envfx_preset_test.ps1 -OutDir outputs\envfx\e8\e8_3\build` を実行したが、スクリプトは引数を反映せず既定の `outputs/envfx/e8/e8_1/build` を再ビルドした。E8.1の生成済み `envfx_preset_test.exe` / `.obj` の更新時刻・内容が更新され、テスト自体は終了コード0で成功。E8.1/2のソース、契約、画像、記録は編集していない。旧生成物への復旧コピーは見つからなかったため、生成物はそのままにした。
