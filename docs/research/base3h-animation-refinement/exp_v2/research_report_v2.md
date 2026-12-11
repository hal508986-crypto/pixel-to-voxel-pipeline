# 追加研究レポート：3頭身ボクセル素体 (`voxel_base3h_ref`) Dash アニメーション品質改善 (v2)

**実験日時:** 2026-12-11 (JST)  
**対象アセット:** `voxel_base3h_ref` (`70.0 vox/m`, `24 fps`, 16ボーン剛体スキニング, `Y-up / +Z forward / Y=0.0`)  
**参照正本:** `hal508986-crypto/pixel-to-voxel-pipeline` (`main` @ `eab9e9c`) ＋ 前回最良統合版 (`exp_v2/baseline1/` = 前回 Round 4 Best)  
**実験方針:** `Idle` (48f) / `Walk` (24f) / `Jump` (28f) および素体メッシュ・骨格・パレット・ソケットは **100% 維持** し、**`Dash` クリップのみ**を重点的に改善。

---

## 1. エグゼクティブサマリ

前回の Round 4 最良統合版（**Baseline 1**）は、`Dash` の接地足滑り量を初期正本（**Baseline 0**）の `20.3583 vox` から `0.0951 vox` まで劇的に削減し数値監査を通過していたが、人間による実機・ビューワー確認では **「まだ動作に違和感が残る」** という評価であった。

本研究では、Veloren・KayKit・Animation Mentor・Kovar/Holden/UE5 Pose Warping の知見を統合し、Dash 専用 12 項目評価ルーブリック（`fixed-dash-v2`）のもとで **3 種類の独立した演技候補（Natural Run / Dynamic Sprint / Stylized RPG Dash）** を主要ポーズ（Blocking）から設計・事前評価し、独立評価エージェント（Agent B）との A/B 反復改善（Round 1〜3）を実施した。

その結果、最終統合版（**Final Best = Round 3**）は以下を達成した：
- **Agent B Dash 12項目総合スコア:** `5.15` (Baseline 0) → `5.45` (Baseline 1) → **`8.73 / 10.0`**（全12項目 `>= 8.3`、欠陥ゼロで収束）
- **頭部安定性（Head）:** 上下移動量 `6.815 vox` (Baseline 1) → **`3.157 vox`**（**-53.7%**）、Pitch 変動幅 `3.70°` → **`0.77°`**、Roll 変動幅 `6.29°` → **`1.00°`**
- **自然な前傾・シルエット:** 過剰な猫背 `37.57°` (Baseline 1) → **`29.75°`**（KayKit `Running_A` の `29.0°` と整合）、スイング脚引き上げ高 `12.6 vox`、蹴り出し足首ロール `+36°..+42°`
- **実移動整合性:** 推奨速度 `1.7972 m/s`（ストライド `1.1981 m` = `83.87 vox`）において累積足滑り `0.1734 vox`、`0.8x`〜`1.2x` でも破綻なし
- **完全回帰保証:** `Idle` / `Walk` / `Jump` の全チャンネルが Baseline 1 と **誤差 `0.000000` で完全一致**、Khronos `0e/0w`、`audit_animation.py` `0e/0w`、自己衝突 `0`、角速度スナップ `0`

---

## 2. 先行研究・参照資料の調査とライセンス確認

| 資料名 | URL / リポジトリ | ライセンス | 調査・参照結果と本研究への活用 |
|---|---|---|---|
| **Veloren** (`run.rs`, Devblog 13) | https://veloren.net/blog/devblog-13/ <br> https://github.com/veloren/veloren/blob/master/voxygen/anim/src/character/run.rs | **GPLv3** | コード転載は一切行わず数学・設計原理のみ参照。非正弦波シェーピング（Passing通過の鋭敏化）、2倍周波数の上下動、頭部逆回転による視線安定、骨盤/胸郭の逆回旋、楕円手先軌跡を応用。 |
| **KayKit Adventures 1.0** (`Knight.glb`) | https://github.com/KayKit-Game-Assets/KayKit-Character-Pack-Adventures-1.0 | **CC0 (Public Domain)** | 実際に `Running_A` (0.800s) / `Running_B` (1.067s) を解析・比較参照。`Running_A` の胸郭前傾 `29.0°`、頭部ワールド Pitch `14.2°±0.4°`（逆回転固定）、スイング膝屈曲 `145.1°`、胸郭ヨー回旋 `±16.8°` を 3 頭身比率へ翻案。 |
| **animated-asset-skill** | https://github.com/rehan-remade/animated-asset-skill | **MIT** | `retargeting.md` と `retarget_lib.py` を調査。ワールド回転合わせ、チビ体型の骨盤/脚連動、頭部の肩埋没回避、接地クランプの数値ガードを参照。 |
| **Animation Mentor** (Dynamic Run Cycles) | https://www.animationmentor.com/blog/animating-dynamic-run-cycles/ | 技術記事 (HTTP 200) | **Blocking → Mirroring → Breakdown → Splining → Polish** の5段階工程を採用。補間前に主要ポーズのコンタクトシートを出力し Agent B による事前視覚評価を実施。 |
| **足滑り補正・IK・Pose Warping** | https://theorangeduck.com/page/inverse-kinematics-foot-locking <br> https://research.cs.wisc.edu/graphics/Gallery/kovar.vol/Cleanup/ <br> https://dev.epicgames.com/documentation/unreal-engine/pose-warping-in-unreal-engine | 技術記事・論文・公式Docs (すべて HTTP 200) | Holden のソフト伸展クランプ（膝ポップ防止）、Kovar の接地境界スムージング、UE5 Stride Warping の **±15〜20% (`0.8x`〜`1.2x`)** 整合レンジを検証基準に採用。 |

すべての参照URLで HTTP 200 を確認し、取得できなかった資料はなかった。ライセンスに違反するコード・データの転載は行っていない。

---

## 3. Baseline 0 / Baseline 1 の再検証と「違和感」の原因特定

### 3.1 前回足滑り量 `0.0951 vox` の同一条件再確認
`exp_v2/scripts/exp_v2_audit.py` により `exp_v2/baseline1/voxel_base3h_ref.glb` を前回と同一条件（`70.0 vox/m`, `24 fps`, 接地閾値 `<= 0.6 vox`）で再計測した結果、以下が完全に再現された：
- `Dash` 累積足滑り最大値: **`0.0951 vox`**（平均ステップ滑り `0.0433 vox`、推定ベルト速度 `1.5379 m/s`）
- `Khronos`: `0 errors / 0 warnings`、`audit_animation.py`: `0 errors / 0 warnings`

### 3.2 数値は良好なのに人間が違和感を覚えた 4 大原因 (Agent B 診断)
Agent B による Baseline 1 の独立評価（総合 **`5.45 / 10.0` 不合格**）により、以下の 4 点が特定された：
1. **縮こまった「ウサギ跳び（Bunny-hop）」歩幅:** 足滑りを `0.0951 vox` まで抑え込む過程で足の前後可動域 (`foot_z_range`) が `38.6 vox` (Baseline 0) → `28.8 vox` に圧縮され、蹴り出し (`Push-off`) で後ろ脚が伸び切らず常に膝が曲がったまま小刻みに跳ねる印象になっていた。
2. **過剰な上下動と滞空プラトー:** 両足滞空フレームが **`8 / 16` フレーム (50%)**、CoM 上下振幅が **`5.772 vox`** に膨らみ、ポゴスティック的な縦跳ねが発生。さらに遊脚が `~5.8–6.0 vox` の高さで 4〜5 フレーム水平に停滞していた。
3. **過剰な前傾（猫背）と不安定な頭部:** 胸郭前傾が平均 **`37.57°`**（最大 `40.66°`）と深すぎてクォータービューでシルエットが潰れ、同時に頭部の縦揺れが **`6.815 vox`**（Baseline 0 比 +49%）、Roll 揺れ **`6.29°`** に悪化していた。
4. **正弦波的な単調タイミングと狭い腕振り:** 脚・腕が単純な正弦波に近く Passing→Push-off のキレに欠け、腕が胴体前方で小さく固まっていた。

---

## 4. Dash 専用 12 項目評価ルーブリック (`fixed-dash-v2`)

Experiment v2 の開始前に `exp_v2/rubric_dash_v2.json` として以下 12 項目（各 0〜10 点、均等平均、合格基準: 平均 `>= 7.5` かつ全項目 `>= 6.0` ＋ 全技術ゲート通過）を固定した：
1. `sense_of_speed` (疾走感) / 2. `forward_lean` (前傾姿勢) / 3. `head_stability` (頭部の安定性) / 4. `push_off` (蹴り出し) / 5. `knee_ankle` (膝・足首) / 6. `upper_body_coupling` (上半身の連動) / 7. `stance_and_flight` (接地と滞空) / 8. `timing_contrast` (緩急) / 9. `stylized_appeal` (デフォルメ表現) / 10. `readability` (視認性) / 11. `world_motion_feel` (移動感) / 12. `game_practicality` (ゲーム実用性)

---

## 5. 3種類の初期候補と Blocking 事前評価 (Stage 1 & Round 1)

| 候補 | 演技コンセプト | 周期 | 位相配分 (L/R) | 特徴 |
|---|---|---|---|---|
| **Cand A: Natural Run** | 汎用NPCにも対応する自然で安定した走行 | 20f (`0.833s`) | Contact(0/10)→Down(2/12)→Passing(4/14)→Push-off(6/16)→Flight(8/18) | 控えめな前傾 (`23.1°`)、極めて安定した頭部 (`7.49°` Pitch)、自然な腕振り、上下動抑制 |
| **Cand B: Dynamic Sprint** | プレイヤー操作の気持ちよさを重視した力強いスプリント | 16f (`0.667s`) | Contact(0/8)→Down(1/9)→Passing(3/11)→Push-off(5/13)→Flight(6/14) | 明瞭な前傾 (`29.7°`)、深い遊脚引き上げ (`125–150°` 膝屈曲)、体幹逆回旋、コンパクトな腕振り |
| **Cand C: Stylized RPG Dash** | 3頭身の可愛さと疾走感を誇張したデフォルメダッシュ | 14f (`0.583s`) | Contact(0/7)→Down(1/8)→Passing(2/9)→Push-off(4/11)→Flight(5/12) | 1f Down スクワッシュと 2f Flight 滞空、大きく開いたクォータービュー腕弧、最速リズム (`2.00 m/s`) |

**Blocking 事前評価の発見:** 補間前に出力した `keyposes_cand{A,B,C}.png` に対する Agent B 評価 (`round1_keypose_eval.json`) により、**3候補すべてで Push-off 時の支持脚膝が `54.9°–57.2°` 曲がったまま伸びていない**という共通欠陥と、Cand B の前腕抱え込み・Cand C の過剰バウンスが補間前に発見・修正された。

---

## 6. 反復改善ループ (Round 1 → Round 3) と評価スコア推移

| 評価項目 | Baseline 0 | Baseline 1 | R1 Cand A | R1 Cand B | R1 Cand C | Round 2 | **Round 3 (Final Best)** |
|---|---:|---:|---:|---:|---:|---:|---:|
| `sense_of_speed` (疾走感) | 5.5 | 5.2 | 6.0 | 7.8 | 8.6 | 8.3 | **8.7** |
| `forward_lean` (前傾姿勢) | 6.8 | 5.4 | 8.2 | 8.3 | 8.1 | 8.6 | **8.7** |
| `head_stability` (頭部の安定性) | 6.5 | 4.8 | 8.6 | 7.7 | 7.1 | 9.0 | **9.0** |
| `push_off` (蹴り出し) | 5.0 | 4.8 | 6.2 | 7.3 | 7.5 | 7.6 | **8.4** |
| `knee_ankle` (膝・足首) | 5.2 | 4.6 | 7.0 | 7.6 | 6.8 | 7.8 | **8.5** |
| `upper_body_coupling` (上半身の連動) | 5.0 | 5.6 | 7.4 | 7.5 | 7.6 | 8.5 | **8.7** |
| `stance_and_flight` (接地と滞空) | 4.8 | 4.5 | 7.8 | 8.2 | 8.0 | 8.5 | **8.7** |
| `timing_contrast` (緩急) | 4.5 | 5.0 | 6.2 | 7.4 | 7.7 | 7.7 | **8.3** |
| `stylized_appeal` (デフォルメ表現) | 5.5 | 5.4 | 6.5 | 7.8 | 8.4 | 8.2 | **8.6** |
| `readability` (視認性) | 6.0 | 5.5 | 6.8 | 7.7 | 8.4 | 8.5 | **8.8** |
| `world_motion_feel` (移動感) | 2.5 | 8.4 | 8.8 | 9.0 | 8.6 | 9.2 | **9.2** |
| `game_practicality` (ゲーム実用性) | 4.5 | 6.2 | 8.5 | 8.0 | 6.8 | 8.9 | **9.2** |
| **総合平均 (Overall)** | **5.15** | **5.45** | **7.33** | **7.86** | **7.80** | **8.40** | **8.73** |
| **合否判定** | Fail | Fail | Fail | Pass | Pass | Pass | **Pass (Final Best)** |

### ラウンド間の主要改善内容
- **Round 1 → Round 2 (`7.86 → 8.40`):** 最良土台の **Cand B (16f)** をベースに、Cand C の肩スイング・外転角 (`±15°–16°`) を統合してクォータービュー視認性を向上（自己衝突 `0`）、歩幅を `33.58 vox`（`1.77 m/s`）へ拡大しつつ、Cand A の頭部安定・横揺れ抑制を取り込み `head_y_range` を `3.146 vox` へ低減。
- **Round 2 → Round 3 (`8.40 → 8.73`):** 蹴り出し (`Push-off`) での足首底屈ロール (`+36°..+42°`) と膝伸展を強化し、遊脚引き上げ高を `10.5 vox` → `12.6 vox` に引き上げ。さらに `Shin` 最大角速度を `29.565°/f` → `26.968°/f` に抑えてスナップ余裕を確保し、後方振り切り時の肘開き (`-38°`) でシルエットの抜けを完成させた。

---

## 7. 頭部安定性・物理テレメトリ・実移動速度整合性の比較

### 7.1 頭部ワールド回転・上下移動量・身体連動比較
| 指標 | Baseline 0 | Baseline 1 | R1 Cand A | R1 Cand B | R1 Cand C | Round 2 | **Final Best (R3)** |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Head 上下移動量 (`vox`)** | 4.572 | 6.815 | 3.972 | 3.870 | 3.871 | **3.146** | **3.157** |
| **Head Pitch 平均 (`deg`)** | 9.49° | 5.51° | 7.49° | 10.20° | 9.60° | 10.19° | **10.19°** |
| **Head Pitch 変動幅 (`deg`)** | 1.24° | 3.70° | 1.87° | 1.41° | 1.39° | **0.77°** | **0.77°** |
| **Head Yaw 変動幅 (`deg`)** | 1.37° | 4.17° | — | 3.64° | — | **1.57°** | **1.57°** |
| **Spine Pitch 平均 (`deg`)** | 27.62° | 37.57° | 23.05° | 29.73° | 30.15° | 29.75° | **29.75°** |
| **Pelvis Pitch 平均 (`deg`)** | 16.70° | 21.21° | 9.91° | 14.03° | 14.79° | 14.03° | **14.03°** |
| **CoM 上下振幅 (`vox`)** | 3.437 | 5.772 | — | — | — | — | **2.214** |
| **両足滞空フレーム** | 4 / 16 (25%) | 8 / 16 (50%) | 4 / 20 (20%) | 4 / 16 (25%) | 4 / 14 (29%) | 4 / 16 (25%) | **4 / 16 (25%)** |
| **最大角速度 (`deg/f`)** | 23.630 | 26.979 | 22.682 | 29.573 | 33.789 | 29.565 | **26.968** |

### 7.2 実移動速度別（In-Place / 0.8× / 1.0×推奨 / 1.2× / 共通速度 `1.54 m/s`）の整合性 (Final Best)
| 再生・移動モード | 移動速度 (`m/s`) | 1周期進距離 (`m`) | 平均ステップ滑り (`vox`) | 最大ステップ滑り (`vox`) | 最大累積滑り (`vox`) |
|---|---:|---:|---:|---:|---:|
| **In-Place (`0.0×`)** | 0.0000 | 0.0000 | 5.2074 | 5.2605 | 26.0372 |
| **Slow (`0.8×` 推奨)** | 1.4378 | 0.9586 | 1.0140 | 1.0670 | 5.0699 |
| **Recommended (`1.0×`)** | **1.7972** | **1.1982** | **0.0425** | **0.1010** | **0.1731** |
| **Fast (`1.2×` 推奨)** | 2.1566 | 1.4378 | 1.0828 | 1.1494 | 5.4138 |
| **Common Speed (`1.54 m/s`)** | 1.5400 | 1.0267 | 0.7158 | 0.7688 | 3.5789 |

1.0× 推奨速度（`1.7972 m/s`, 周期 `0.6667 s`, ストライド `1.1981 m`）で接地中の足滑りは `0.1734 vox`（`audit_full.json` ベルト計測）と極めて小さく、UE5 Pose Warping の実用目安である ±20% (`0.8×`〜`1.2×`) の範囲でも接地ごとのステップ滑りは `~1.0 vox` 前後に収まり、再生速度スケーリング併用で違和感なくゲーム内移動に追従できる。

---

## 8. 回帰検証および技術ゲート結果

`exp_v2/final_best/voxel_base3h_ref.glb` に対する `exp_v2_audit.py` 検証結果：
- **Khronos `gltf-validator`:** `0 errors / 0 warnings / 0 infos` (**PASS**)
- **構造・メッシュ・骨格・パレット不変性 (`structural_invariance`):** **PASS** (16ボーン、剛体ウェイト100%、NEAREST+CLAMP_TO_EDGE)
- **`Idle` / `Walk` / `Jump` 完全一致回帰 (`non_dash_regression`):** **PASS**（全サンプラーの時刻・出力配列が Baseline 1 と最大誤差 `0.00000000` で完全一致）
- **標準監査 (`audit_animation.py`, 閾値緩和なし):** `0 errors / 0 warnings` (**PASS**、自己衝突 `0`、角速度スナップ `0`)

---

## 9. 発展版ブラウザ比較ビューワー (`voxel_base3h_dash_comparison_viewer_v2.html`)

- **1秒固定バグの根本修正:** v1 では `joints[0]` (`Root`) に回転チャンネルがない場合に `duration = 1.0s` にフォールバックするバグがあったため、全アニメーションチャンネルの最大時刻から正確なクリップ尺を算出するよう修正（`Idle 2.000s (48f)`, `Walk 1.000s (24f)`, `Dash 0.667s (16f) / 0.833s (20f) / 0.583s (14f)`, `Jump 1.167s (28f)`）。
- **追加機能:** 2画面/4画面切替、**位相一致 vs 実時間同期**、**In-Place vs 実移動モード**（スクロールグリッド・1mマーカー・`0.8×/1.0×/1.2×/共通/手動スライダー`）、**Head を含む軌跡描画**、**L/R 接地・空中フェーズ表示**、**gzip+base64 軽量埋め込み (`1.30 MB`)**、**ZIP / GLB ドラッグ＆ドロップ読み込み**。
- **実ブラウザ検証:** Headless Chrome + Selenium にて全4クリップ切替、Cand A (`20f`) 尺表示、4画面表示、実移動切替、ZIPファイル動的読み込み、Console エラー `0` 件を確認済み。

---

## 10. 未解決課題と今後の発展方向
1. **ゲームエンジン側での Stride Warping / 速度連動:** `0.8×`〜`1.2×` を超える加速・減速区間では、UE5 Stride Warping 相当の歩幅スケーリングまたは `Walk`↔`Dash` ブレンドスペースとの組み合わせが有効。
2. **旋回バンク（Turn Tilt）と傾斜対応:** Veloren の `tilt` のように、入力角速度に応じたわずかなロール傾き（±5°〜8°）や段差・斜面での足接地補正をランタイムで加えると箱庭操作感がさらに向上する。
3. **武器・盾装備時バリエーション:** 既存ソケット互換性を保ったまま、片手剣・両手武器装備時の腕振りオフセットバリエーションへの展開が容易な構造を維持している。
