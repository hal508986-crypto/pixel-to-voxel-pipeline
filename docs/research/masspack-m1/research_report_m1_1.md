# M1.1 量産素材受入・Webキャラクタークリエイター研究レポート

## 結果の要約

M1 ZIPの安全性・参照revision・ID・生成再現性を検査し、P2の24素材を保持した100素材のローカルカタログを生成した。受入CLI、素材ライフサイクル管理、ローカルWebサービス、PC/スマートフォン向け画面、レビュー機能を実装した。正式素体、16ボーン、4モーション、256色パレット、vxbin_v1.0、PCG32の既存契約は変更していない。

今回の検証はWindows 11 Home、RTX 3070、Tailscale Serveで実施した。P3 C++ Release回帰テスト、Python 32件、Node 2件、GLB 100件、Python/C++メッシュ比較6プリセットが合格した。素材監査は99ケースすべてを実行したが、正式素体由来の基準エラー99件と素材固有の警告7件が残るため、組み合わせ全件を合格扱いにはしていない。

Tailscale ServeのHTTPSルートをtailnet内限定で追加し、PCからhealth APIのHTTP 200を確認した。iPhoneのtailnet疎通は確認したが、Safari実機でページを開く確認は未実施。初回M1.1のPC/モバイル画像は未認証状態の画面で、3D領域は2 trisのプレースホルダーだった。後日の肌色修正検証では認証後の正式合成モデルをPC・モバイル相当viewportで表示し、別途比較画像を保存した。

## 凍結した比較基準

| 項目 | 値 |
|---|---|
| 開始コミット | `6aecfcbd43cee0aaa90e8e72d576753023acba22` |
| 開始tree | `1af2259cff7b2659be14be5723b9e8cefa31bf0b` |
| 開始時ワーキングツリー | clean |
| ZIP | `character_creator_masspack_m1.zip`, 11,197,017 bytes |
| ZIP SHA-256 | `ba475dd480b0633f98ad0018552ec63ec698b50263c076e20ffcd3ffd58b5f3f` |
| ZIP内容 | 481 entries / 56,958,739 expanded bytes |
| 実行環境 | Windows 11 Home 10.0.26100 / Intel Core i7-10700 / RAM 32 GiB / RTX 3070 8 GiB / driver 610.88 / Python 3.12.10 / Node 26.13.1 |

ZIP原本は展開後の凍結コピーを基準に保持した。ローカルの生成物は `outputs/` と `assets/` のgitignore対象に置き、ソース・設定・要約レポートを追跡対象にした。個人情報、認証値、ローカル絶対パスは記録していない。

## 素材監査と正式カタログ

M1新規76素材は髪24、顔12、衣装24、小物16。P2素材24件を削除せず、統合カタログは合計100件となった。

| カテゴリ | 統合数 |
|---|---:|
| 髪 | 30 |
| 顔 | 16 |
| 衣装 | 24 |
| 上衣 | 5 |
| 下衣 | 3 |
| 靴 | 3 |
| 小物 | 19 |
| **合計** | **100** |

パック別はM1 76件、P2 baseline 24件。カタログrevisionは `catalog_5f4df2249854b3a1`。既存ID競合と異なるrevision競合は0件。ID・slot・カテゴリは実データから集計し、同一ID・同一revisionの再登録を冪等扱いにした。M1の帽子適合タグは24髪型中14件であり、納品レポートにあった18件という値を修正した。判定根拠は各specの `interference_tags` にある `hat_friendly`。生成済みlifecycleでは素材stateが `approved`、`review_state` が `unreviewed` と記録されている。ここでのapprovedはこの依頼で行ったカタログ統合状態を指し、ブラウザ上の人手による外観評価が済んだことを意味しない。

CLIは `inspect / validate / stage / rebuild / preview / approve / reject / rollback / list` を提供する。ZIPは481 entriesを走査し、パストラバーサル、リンク、正規化後パス重複はいずれも0件だった。manifest記載480ファイル、76 spec、素体・骨格・モーション・パレットrevisionを検査した。同一ZIPの二度目のstageは `duplicate_ignored`。単体hair_001、髪カテゴリ24件、M1 pack 76件を再生成し、すべてステージングで完了して正式カタログのポインターを変更しないことを確認した。受領ZIP内の実行コードは起動せず、許可済みローカル生成器を監査後に使用する。

## GLB・動的監査・Python/C++メッシュ

Khronos glTF Validator 2.0.0-dev.3.10で100 GLBを検査し、100 pass、error 0、warning 0。監査対象は単体76、職業preset 8、決定論的NPC 8、帽子/髪4、長髪/背中装備3、計99ケース。Idle / Walk / Dash / Jumpを実行し、composition rejectは0。

検出された99 errorsはすべて参照素体のDash中 `both_feet_airborne`（4.1275 vox、約0.058964 m）で、M1パーツに固有のerrorは0。素材固有warningは7件あり、以下の実測結果を残す。

| 素材・組み合わせ | 動作 | 衝突 | 観測 / 閾値 |
|---|---|---|---:|
| hair_011 | Dash | Head / Forearm_R | 9 / 8 cells |
| hair_013 | Dash | Head / Forearm_R | 9 / 8 cells |
| outfit_012 | Idle | Pelvis / Forearm_R | 10 / 8 cells |
| outfit_017 | Idle | Pelvis / Forearm_R | 12 / 8 cells |
| preset_m1_adventurer（outfit_017含む） | Idle | Pelvis / Forearm_R | 12 / 8 cells |
| hair_011 + acc_009 | Dash | Head / Forearm_R | 9 / 8 cells |
| hair_013 + acc_009 | Dash | Head / Forearm_R | 9 / 8 cells |

全素材組み合わせは監査していない。グリッド衝突は三角形/頂点サンプリングで最大約0.498 voxの位置近似誤差があり、武器骨がないため武器衝突・接地、足接触情報がないためfoot slip、明示的hold drift区間は未検証。

`compare_python_cpp_meshes.py` は合否を拡張し、頂点位置・法線・palette ID・bone ID・三角形属性・表裏を保った三角形構成・BBoxを比較する。循環開始位置と列挙順は正規化し、三角形向きを別に検証する。位置の量子化誤差は1e-4 m（70 vox/mで0.007 voxel、1 voxel未満の形状移動を丸めない設定）。C++修正後、P3の6標準presetすべてで頂点/三角形属性、非向き付き形状、winding、BBoxが一致し、反転三角形数0、BBox最大誤差0 mとなった。C++三角形windingの誤りは、voxel→glTF座標変換の行列式が正であることを確認して修正した。

この6 preset比較は従来P3カタログのmesh parity試験であり、M1の76素材すべてを新しいvxbin runtime manifestへロードするC++統合試験ではない。C++ runtime回帰ではP2の24素材、16ボーン、4クリップと36合成golden casesを検証した。M1全100素材のC++ランタイム一括取込みは未実施。

## WebサービスとTailscale

サービスは `127.0.0.1:8191` で待ち受ける。検証時はtailnet内限定のTailscale ServeでHTTPSを確認した。接続先は利用環境の `tailscale serve status` で確認する。

| 用途 | URL |
|---|---|
| PC | `http://127.0.0.1:8191` |
| tailnetスマートフォン | `https://<machine-magicdns>:8191` |

検証時は `curl.exe` でHTTPSのhealth APIがHTTP 200、素材100件を返した。PowerShellの `Invoke-RestMethod` は一度タイムアウトした。スマートフォンとの疎通は確認したが、Safari実機での操作は未確認。初回の画面画像は旧認証画面の記録で、3Dモデルは表示されていない。

Serve有効後にサービスを再起動した際、初版 `start.ps1` がTailscale tailnet IP上のlistenerをlocalhost port競合と誤認した。listener判定を127.0.0.1 / ::1 / wildcardだけに絞り、Tailscale CLIもPATHから解決するよう修正。Serveを維持したまま再起動が成功し、HTTPとHTTPSのhealthが同じcatalog revision / 100素材を返すことを再確認した。

デスクトップ画面は1280×800、モバイル相当の縦画面は393×852 CSS pxで表示を確認。`scrollWidth == clientWidth == 393` で横はみ出しなし。iPhone SafariのUser-Agent / WebGL / safe-area実機検証を代替するものではない。保存画像はキー認証を外す前のUI shell記録で、当時の画面では3Dモデルが表示されていない。

![デスクトップ画面 1280×800](screenshots/desktop-shell.png)

![モバイル縦画面 393×852](screenshots/mobile-393x852-shell.png)

## 検証結果

| 検証 | 結果 |
|---|---|
| Python regression suite | 38 passed、2 warnings（Starlette依存DeprecationWarning、重複ZIP名を作るテストfixtureの警告） |
| Node tests | 5 passed、0 failed（相対パス2、肌シェーダー3） |
| Web JavaScript構文 | `app.js` と肌シェーダーモジュールの `node --check` pass |
| C++17 Release runtime | pass。PCG32 1000/1000、Python/C++ composition 36/36、voxel-space hash 36/36、24 parts / 16 bones / 4 clips |
| P3.1 animation regression | pass |
| P3 Python/C++ mesh parity | 6/6 preset pass、triangle winding反転0 |
| Khronos validator | 100/100 pass、error 0、warning 0 |
| Local service health | HTTP success、100 assets |
| Tailscale HTTPS health | `curl.exe` HTTP 200、100 assets。Serve有効のままサービス再起動後も成功 |
| Mobile viewport | 393×852、横はみ出し0 |
| iPhone Safari実機 | 未確認 |
| M1全100素材のC++ runtimeロード | 未確認 |

再実行例（リポジトリルートから）：

```powershell
.\.venv\Scripts\python.exe -m pytest research\p3_crowd\tests\python tools\character_creator\tests research\masspack_m1\tests -q
node --test research\masspack_m1\tests
node --check tools\character_creator\web\app.js
cmake --build outputs\p3_crowd\build --config Release --target test_p3_runtime test_p3_1_regressions dump_preset_meshes
.\outputs\p3_crowd\build\Release\test_p3_runtime.exe research\p3_crowd
.\outputs\p3_crowd\build\Release\test_p3_1_regressions.exe research\p3_crowd
.\outputs\p3_crowd\build\Release\dump_preset_meshes.exe research\p3_crowd outputs\p3_crowd\preset_meshes.bin
.\.venv\Scripts\python.exe research\p3_crowd\scripts\compare_python_cpp_meshes.py --project-root research\p3_crowd --repo-root . --cpp-dump outputs\p3_crowd\preset_meshes.bin --out-dir outputs\masspack_m1_work\python_cpp_compare --out research\masspack_m1\reports\python_cpp_mesh_comparison.json
curl.exe -fsS "https://<machine-magicdns>:8191/api/health"
```

## 運用

```powershell
.\tools\character_creator\start.ps1
.\tools\character_creator\status.ps1
.\tools\character_creator\stop.ps1
.\tools\character_creator\reload.ps1
```

サービス停止後に再起動する場合は `start.ps1` を再実行する。ログは `outputs/character_creator/service.stdout.log` と `service.stderr.log`。受入CLIは `python -m tools.character_creator.cli`。アプリキーは廃止し、同一オリジン検証とtailnet限定Serveを使用する。サービス停止中、PC停止中、または端末がtailnetへ接続されていない間はスマートフォンから利用できない。

## 変更ファイルの要点

- `research/p3_crowd/runtime/include/character_composer.hpp`: C++メッシュの誤った三角形向きを修正。
- `research/p3_crowd/scripts/compare_python_cpp_meshes.py`: Python/C++比較に法線・palette/bone ID・windingを追加。
- `research/masspack_m1/`: 素材別spec、再生成アダプター、動的監査、glTF検証、パス正規化テスト。
- `tools/character_creator/`: 受入CLI、revision/lifecycle管理、FastAPIサービス、responsive Web UI、Windows運用スクリプト。
- `docs/research/masspack-m1/`: 納品規格、受入手順、A/B評価、運用・引き継ぎ資料、テンプレート。

Git commit / pushは行っていない。

## 追加検証：露出肌の色ムラ修正（2026-12-12）

初回のpalette側修正後にも、ブラウザーで顔の面ごとに色が揺れて見えることを確認した。原因はThree.jsの`MeshStandardMaterial`がGLBの面法線を肌にも適用していたことだった。Python/C++合成器では肌のAO・法線シェード・biasを無効化し、 palette index 16〜19を同じ肌色へ揃えたうえで、WebGL側では同palette UVの最終色だけを照明計算後に復元するシェーダーフックを追加した。これで肌面がほぼ単色になり、髪・衣装の通常照明とAOは維持された。palette revisionを合成キャッシュキーへ含め、古いGLBの誤再利用も防いだ。

正式カタログは100素材のまま合成確認した。ステージング側は視覚確認用の仮素材1件を加えた状態で確認し、画像取得後に一時登録を除去した。両表示とも統計は8,238 tris / 17 drawだった。修正前の9,396 trisはpalette revision導入前のキャッシュGLBだったため、この差を肌シェーダーによる性能改善とは扱わない。

| 確認 | 結果 |
|---|---|
| 肌 palette | 16〜19を同じ色に統一、合成出力は18番。AO/bias強制変動テストでも色は不変 |
| WebGL | UV領域16〜19だけ照明後にalbedoを復元。公式のThree.jsシェーダーを使用するブラウザーで描画し、コンソールエラーなし |
| 衣装・髪 | 従来のAO/面照明が残ることを画像で確認 |
| アニメーション | Idle / Walk / Dash / Jumpを選択して表示。各状態で肌の色分布が一定で、描画エラーなし |
| Python/C++ | Skin向けテストとサービスAPIテストが合格。36ケースの肌palette回帰goldenを追加 |
| viewport | PC 1280×800、モバイル相当393×852。横はみ出しなし。iPhone Safari実機は未試験 |

修正前後と正式・ステージングの画像は[肌色比較スクリーンショット](screenshots/skin_before_desktop.png)、[スマートフォン相当の比較](screenshots/skin_before_mobile.png)、[正式カタログPC](screenshots/skin_after_official_desktop.png)、[正式カタログ縦画面](screenshots/skin_after_official_mobile.png)、[ステージングPC](screenshots/skin_after_staged_desktop.png)、[ステージング縦画面](screenshots/skin_after_staged_mobile.png)に保存した。Walk / Dash / Jumpは同じフォルダーの各画像を参照。

再実行:

```powershell
node --test tools/character_creator/tests/skin_flat_shader.test.mjs
node --check tools/character_creator/web/app.js
.\.venv\Scripts\python.exe -m pytest tools\character_creator\tests\test_service_api.py research\p3_crowd\tests\python\test_skin_palette.py -q
```

## 追加修正：キー入力をなくして初回から合成

30日Cookie方式でも、利用者は初回にアプリキーを入力する必要があり、さらに認証成功後のGLB合成で失敗すると「接続したが起動しない」状態に見えた。そこでアプリキーとセッション機能を削除し、同一オリジンと許可Hostの検証を残した上で、アクセス時に村人プリセットを正式合成するよう変更した。カタログ読込と3D合成の結果を分けて扱い、合成失敗時は画面にエラー通知を出す。

FastAPIテストでは、トークンCookieなしでパレット変更・決定論的生成・ステージング素材合成が成功し、異なるOriginの状態変更は403で拒否されることを確認する。WindowsではTailscale Serveをtailnet限定にし、アプリ本体は`127.0.0.1`へbindする。アプリはtailnetのユーザー単位の書込み権限を検証しないため、このServeへアクセス可能な利用者はレビューや保存定義も変更できる。Tailscale ACLで信頼できる利用者に限定する必要がある。

```powershell
.\.venv\Scripts\python.exe -m pytest tools\character_creator\tests\test_service_api.py tools\character_creator\tests\test_staged_preview.py -q
node --check tools/character_creator/web/app.js
```
