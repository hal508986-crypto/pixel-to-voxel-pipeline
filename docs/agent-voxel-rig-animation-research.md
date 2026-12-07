# エージェント駆動ボクセルリグアニメーション：先行調査と検証計画

調査日: 2026-12-07（V0–V3 完了反映: 2026-12-08）  
ステータス: **V0–V3 検証完了**。条件 C の閉ループを [GLB/VFX プレイブック §1.4](procedural-glb-and-vfx-playbook.md#14-既存リグ付き-glb-のアニメーション修正手付け編集フローblender-要否の判断) へ正式採用。

## 0. 目的と結論

本リポジトリのコード駆動ボクセル造形・剛体リグ・GLB 出力を、既存のリグ付きモデルに対するエージェント駆動のモーション生成／ブラッシュアップへ発展させる。別途開発された自前のボクセルリグアニメーションエディター（[agent-gemini-voxel-task-brief.md](agent-gemini-voxel-task-brief.md) で参照される `tools\launch_anim_editor.bat`・`tools/anim_editor.html`・`scripts/patch_glb_animations.py`、公開ツリーではローカル未追跡）への応用も視野に入れ、V0 棚卸しと V1 最小 PoC で実装契約を確認した。

Blender、Blockbench 等をエージェントに操作させる既存 Skill から、DCC 固有の操作ではなく、身体力学・タイミング・動作レシピ・情報表現・品質検証・反復修正の知識を抽出する。Blender 導入、学習済みモーション生成モデル、外部 API、MCP の採用は前提としない。

最優先の検証対象は以下。

1. GenRA: 任意の既存リグを LLM に説明し、疎なキーフレームを生成／編集させる。
2. Scenario Blender Animation Skill: モーション計測と診断をエージェントへ返す。
3. Rig Motion Skill: Minecraft / Roblox に近い剛体デフォルメ表現の演技・制作・検品。
4. 本リポジトリの既存 IK / FK ゲート・補間・実機キャプチャと上記を統合し、追加効果を比較する。

設計の中心は **意図 → 主要ポーズ → 補間／IK → 数値監査 → 実機視覚監査 → 局所修正**。検証結果に基づき、既存ガイドライン追記か独立 Skill 化かを決める。

## 1. 現行リポジトリとの差分（先に確認する）

既存の正本は [AGENTS.md](../AGENTS.md)、[GLB/VFX プレイブック](procedural-glb-and-vfx-playbook.md) §1.2–1.4、[ボクセル資産規約](voxel-asset-guideline.md)、[ゲーム統合契約](../INTEGRATION_GUIDE.md)。本メモはこれらを置き換えない。

| 領域 | 現行資料・公開ツリーから確認できること | 本調査で検討する差分 |
| --- | --- | --- |
| 骨格 | [common_skeleton_humanoid.json](../configs/common_skeleton_humanoid.json): 20 ボーン、剛体 binding、武器・左手装備の attach 分離 | 任意骨格の意味付け、局所軸、可動域、足裏・握り・翼／尾の制御点の記述 |
| アニメーション | [common_animations_humanoid.json](../configs/common_animations_humanoid.json)、[weapon_animations.json](../configs/weapon_animations.json) | 動作意図・位相・接地区間・イベントを持つ疎な編集パッチ、既存クリップの部分修正 |
| 補間・IK | プレイブック §1.3 は 24 fps 展開、区間別 easing、解析的 2 ボーン IK、武器ワールドエイムを記載 | 既存手法を優先。足滑り、ループ速度、任意多関節等の不足分だけ追加 |
| FK 監査 | §1.3 は床沈み、両足浮き、武器床抜け、武器／髪の干渉、回転暴れを記載 | 接地フラグに依存した監査、意図的接触と禁止接触の区別、時刻・ボーン別診断 |
| 実機 | [README](../README.md) / AGENTS の quarter_viewer、ラインナップ、攻撃ピーク撮影 | 全位相の contact sheet、固定カメラ、軌跡可視化、比較評価 |
| GLB | 剛体ウェイト、Greedy Meshing、NEAREST + CLAMP_TO_EDGE、extras.loop、uint16 分割、Khronos 0/0 | アニメーションだけを変更した場合に非対象データが保存されるかの回帰試験 |

**公開ツリーと文書の差異:** 調査時の main の scripts/・configs/ 一覧には、プレイブックが参照する humanoid_rig3h.py、build_ibuki_v2.py、build_enemy_golem.py、build_enemy_wyvern.py、build_enemy_slime_v2.py 等や humanoid_base3h 系設定が見当たらなかった。文書記載を実装済み／実行可能とみなさず、別ブランチ・別リポジトリ・ローカル資産の所在と利用許可を確認すること。公開済みの rig_builder.py、run_phase6_mesh_opt.py、tests/verify_all_glbs.py 等から実際の契約を棚卸しする。既存文書の密度ティア・座標規約を勝手に変更しない。

## 2. 調査地図と出典一覧

探索経路: (A) Blender / Blockbench の Agent Skills → 剛体キャラクター向け知識、(B) 任意リグの LLM 制御 → GenRA → 生成表現・編集、(C) ゲーム技術 → IK・接地補正・ランタイム。

以下は参照候補。優先度 P0 は先に原文・ライセンス・実装を確認するもの、P1 は比較・補助、P2 は将来の研究。公開リポジトリであることと OSS として再利用可能であることは同義ではない。

### 2.1 Agent Skills / 実践知

| ID | 一次資料・URL | 抽出したい知識 | 優先度 |
| --- | --- | --- | --- |
| S1 | [Pro 3D Animator](https://github.com/matinsizen/ai-3d-animator-skill) | Three.js / Blender にまたがる動作設計、リグ付き例、Skill の知識分割 | P1 |
| S2 | [Rig Motion Skill](https://github.com/TheAstrayDev/rig-motion-skill) | Roblox R6 / Minecraft、Blockbench、演技、VFX/SFX、成果物検証。剛体表現に近い | P0 |
| S3 | [Blender Agent Skills](https://github.com/EL4CTEO/blender-skills) | リグ、モーション、ループ、リターゲティング、ゲーム出力の知識 | P1 |
| S4 | [Scenario Agent Skills](https://github.com/scenario-labs/skills) / [Blender Animation Skill 候補](https://github.com/scenario-labs/skills/tree/main/skills/dcc/blender/scenario-blender-animation) | ブロッキング、軌跡・接地の計測、レビューと修正サイクル | P0 |
| S5 | [Blender Character Skill](https://github.com/JCaraballo113/agent-skills/tree/main/skills/blender-character) / [ANIMATION.md 候補](https://github.com/JCaraballo113/agent-skills/blob/main/skills/blender-character/ANIMATION.md) | 四足歩行、尾の位相差、再現可能なスクリプトと検品 | P1 |
| S6 | [arjun988/blender-skills](https://github.com/arjun988/blender-skills) | 戦闘モーションのレシピ候補 | P1 |
| S7 | [iamducnhat/blender-engineering](https://github.com/iamducnhat/blender-engineering) | 意図とランタイム表現の分離候補 | P1 |
| S8 | [llm-art-pipeline](https://github.com/Ensrick/llm-art-pipeline) | エージェントによる制作・検品パイプライン候補 | P1 |
| S9 | [Blender Studio Pipeline](https://studio.blender.org/pipeline/) | プロの制作工程、レビューの観点 | P1 |

S1/S2/S4 のルートページは文書化時にも再閲覧。S5 は再閲覧時にアクセスできなかった。S3/S5–S9 および深いファイルパスは前回調査の参照先・探索候補であり、再確認・コミット固定が必要。個々の Skill の効果や実績を確認済みとはみなさない。

### 2.2 LLM によるリグ制御・モーション生成研究

- R1: [GenRA: End-to-end Framework for LLM-Driven Animation of Rigged 3D Models](https://macpaw.github.io/GenRA/) — MacPaw AI & Research（Andrii Yaroshevych, Pavlo Kryven, Mariya Hirna, Maksym Shamrai）。[実装](https://github.com/MacPaw/GenRA)、[研究機関解説](https://research.macpaw.com/projects/genra)。論文・データへのリンクは公式プロジェクトページから辿る。P0。
- R2: [UniMate（arXiv:2609.05415、前回調査の候補）](https://arxiv.org/abs/2609.05415) — 任意骨格に対するモーション生成研究の候補。書誌・実装・利用条件の再確認が必要。P2。
- 比較対象 Puppeteer は GenRA の論文・参考文献から一次資料へ辿る。前回調査で挙がった 2023 年頃の Microsoft Research の関連研究は正確な書誌を確定できていないため、根拠には使用しない。

### 2.3 エンジン非依存アルゴリズム・規格

| ID | 出典 | 適用候補 |
| --- | --- | --- |
| T1 | [ozz-animation](https://github.com/guillaumeblanc/ozz-animation) / [公式サイト](https://guillaumeblanc.github.io/ozz-animation/) | C++ 骨格アニメーション、サンプリング、ブレンド、Two Bone / Aim IK。現行 raylib 実装と比較し必要時のみ採用 |
| T2 | [The Orange Duck](https://theorangeduck.com/) / [Inverse Kinematics and Foot Locking](https://theorangeduck.com/page/inverse-kinematics-foot-locking) | Daniel Holden の実践知。足のロック、接地補正、モーションの数理 |
| T3 | [FABRIK](https://www.andreasaristidou.com/FABRIK.html) | Aristidou & Lasenby (2011): 多関節 IK。既存の解析的 2 ボーン IK では不足する首・尾等に限定して比較 |
| T4 | [Footskate Cleanup](https://research.cs.wisc.edu/graphics/Gallery/kovar.vol/Cleanup/) | Kovar, Schreiner & Gleicher (2002): 足滑り補正の古典的研究 |
| T5 | [Blockbench Animation Expressions](https://blockbench.net/wiki/guides/animation-expressions/) | 数式で定義する動作。対応式・座標系を確認 |
| T6 | [Bedrock Wiki: Math-Based Animations](https://wiki.bedrock.dev/visuals/math-based-animations) | Minecraft 系の関数・位相によるアニメーション（コミュニティ資料） |
| T7 | [Khronos glTF 2.0 Specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) / [Validator](https://github.com/KhronosGroup/glTF-Validator) | TRS、アニメーション sampler / channel / interpolation、Quaternion、出力規約 |

T1–T7 は前回調査・既存規格への参照。アルゴリズムの導入前に原典と対象バージョンを固定し、サンプルコード・データの個別ライセンスも確認する。

### 2.4 ライセンス方針

本リポジトリは MIT。既存の [THIRD_PARTY_LICENSES.md](../THIRD_PARTY_LICENSES.md) と [license-review.md](license-review.md) に従う。V0 監査で確定した P0 候補の権利状態は以下のとおり。

- **R1 GenRA**（commit `5f4ffb8`）: **Apache-2.0 + Commons Clause**（`Sell` 禁止・非 OSS）。商用利用・販売の妨げとなるため **コード流用不可・抽象知見のみ参照** とする。
- **S2 Rig Motion Skill**（commit `2367d01`）: **ライセンス未設定**（README にて明示、既定で全権利留保）。転載・改変不可のため **リンク参照のみ** とする。
- **S4 Scenario Blender Animation Skill**（repo `65cdc36` / skill `bbcf395`）: **MIT** を確認済み（ただし `bpy` 依存のため、診断指標の考え方のみ採用し numpy で独自実装する）。
- S1・T1 を含むその他は、実際の導入前に対象 revision の LICENSE・NOTICE・個別ファイルを必ず再確認する。論文、コード、モデル、データセット、デモ素材の権利は別々に扱う。

原文の Skill・プロンプト・コードを丸ごとコピーせず、原則・数式・事実を理解して独自の実装と説明にする。採用時は upstream URL、commit SHA/tag、対象パス、ライセンス、必要な表示・配布条件を台帳に記録する。権利が不明な場合はリンクによる参照に留める。外部ソースや素材の無断取り込みは行わない。

## 3. GenRA から移植する概念（最優先）

公式プロジェクトページ（R1）によると、GenRA は既存の USD リグ付き資産に対して、専用の追加学習やリターゲティングを必要とせず、マルチモーダル LLM を使って動作を生成・修正する。骨格階層とバインド姿勢、複数視点のレンダー、言語指示、必要に応じて間引いた既存動作を入力し、バインド姿勢を基準とした疎な関節キーフレームを出力する。補間して元資産へ書き戻す。本リポジトリで USD や GenRA 本体を導入する必要はない。

公式ページの報告値: 40 資産・1,080 件のブラインド判断で Puppeteer に対する引き分け考慮の選好率 74.5%。前回調査で報告された内訳（5 関節以下 76%、6–24 関節 78%、25 以上 62%、デフォルメ 72% 等）や GPT-5.4-medium の中央値 120 秒・0.09 USD は、論文の表と評価条件を再確認してから引用すること。本結果は特定の比較対象・実験設定での人間の選好であり、本ボクセル資産での品質・成功率・費用を保証しない。

### 入力コンテキスト（提案）

- rig_id、rig_revision/hash、ボーンの一意 ID・名前・親 ID・意味的役割、レスト局所 TRS、ワールド位置、ボーン長、可動軸・範囲、左右対応、接地・装備 attach・末端制御点。
- 座標系、長さの単位、vox/m、前方と up、回転順序、局所回転が絶対値かレスト相対か、Quaternion の順序、ルートモーションの扱い。
- 正面・側面・背面・クォータービューのレスト画像。ボーン名／軸を重ねた画像と無装飾画像を分離。
- 動作の目的、ゲーム上の役割、持続時間、loop、有効判定時刻、接地意図、意図的な干渉、視点、既存クリップの保持条件。
- 既存モーションの代表ポーズ、キーフレーム、診断結果。間引き誤差を制御し、攻撃ピーク・接地境界・イベントは消さない。

既存 Froxel 設定は +X がモデル左、-Y が前、+Z が上、Z=0 が地面。XYZ intrinsic degrees の記述がある。GLB 出力は別座標系なので、[プレイブック](procedural-glb-and-vfx-playbook.md) §1.2 の変換を正本とし、任意エディターの軸や単位を推測しない。単一軸、左右鏡像、親子回転の fixture で往復変換を検証する。

### 出力・編集契約（提案）

LLM は 24 fps 全フレーム値の列挙ではなく、主要ポーズ、制御点、タイミング、補間意図と制約を出力する。エディター／ビルダーが補間、FK、IK、制約処理、必要に応じたベイクを担当する。既存クリップの改修では編集対象ボーン・区間を明示し、対象外のチャンネルは保持する。既存 JSON との adapter を優先し、互換性のない形式を無断導入しない。

以下は仕様ではなく motion-intent の設計例。pose_ref はリグ固有のポーズ定義／ターゲットへ解決する必要がある。

```json
{
  "schema_version": "proposal-0",
  "rig_id": "humanoid_example",
  "clip": "heavy_slash",
  "duration_s": 0.8,
  "loop": false,
  "root_motion": "in_place",
  "intent": "heavy downward sword strike",
  "phases": [
    {"time_s": 0.00, "pose_ref": "guard"},
    {"time_s": 0.25, "pose_ref": "windup"},
    {"time_s": 0.35, "pose_ref": "impact"},
    {"time_s": 0.48, "pose_ref": "follow_through"},
    {"time_s": 0.80, "pose_ref": "guard"}
  ],
  "contacts": [
    {"effector": "Foot_L", "start_s": 0.0, "end_s": 0.48, "mode": "locked"}
  ],
  "events": [
    {"time_s": 0.31, "type": "vfx", "id": "slash_arc"},
    {"time_s": 0.35, "type": "hit", "id": "primary"}
  ]
}
```

実際のキーは bone_id、time_s、局所 TRS または明示されたレスト相対 TRS、区間補間法で表現。ベイク後は glTF の LINEAR/STEP/CUBICSPLINE の仕様に従う。回転の正規化と符号連続性を処理し、q と -q が同一姿勢であることを考慮する。Euler のアンラップと Quaternion の最短弧補間は異なる問題であり、意図的な 360° 回転は中間キー等で表現する。非一様スケールと親子変換には既存ランタイムの制約を適用する。

## 4. DCC 非依存のアニメーション制作ルール候補

### 4.1 工程

1. Intent: 動作の目的・重さ・攻撃方向・ゲーム視点・尺を定義。
2. Blocking: 主姿勢を STEP 等で確認。武器のシルエット、重心、軸足、接地、攻撃の弧を先に決める。
3. Breakdown: 中間ポーズで体幹→肩→腕→武器、尾／髪／翼などの遅れを設計。
4. Splining: 緩急補間、接地 IK、可動域。ヒット時刻と VFX/SFX を同期。
5. Polish: 数値監査、クォータービューと側面の連続画像、実時間再生、回帰比較。問題箇所のみ修正。

アニメーションの 12 原則のうち、特に anticipation（予備動作）、timing/spacing（時間と移動量）、follow through（余韻）、overlap（部位ごとの時間差）、arcs（弧）、exaggeration（誇張）、staging（視認性）を剛体ボクセル用に活かす。柔軟メッシュの変形を前提にしない。スクワッシュ等は対応リグだけに許可する。

### 4.2 動作レシピ

| 動作 | 位相の例 | 検品観点 |
| --- | --- | --- |
| Idle | 呼吸・重心移動・復帰 | 小さな二次動作、姿勢と速度のループ連続性 |
| Walk | 接地・沈み・通過・上昇（左右） | 歩幅・接地期間・root 速度・足滑り |
| Run | 接地・蹴り出し・空中・着地 | 意図した浮遊、前傾、着地の重さ |
| Slash | 構え・溜め・打撃・振り抜き・復帰 | 体幹連動、武器軌跡、攻撃判定とピーク |
| Thrust / Bow | 狙い・蓄積・解放・復帰 | 方向と握り、両手／武器の制約 |
| Cast | 構え・蓄積・解放・余韻 | 身体→杖→VFX の因果と時刻 |
| Hit / Death | 衝撃・支持喪失・減衰／静止 | 被弾方向、床との接触、最後の姿勢 |
| Jump | 沈み・踏切・空中・着地 | 空中は接地ゲート適用外、着地直後のめり込み |
| Quadruped | 歩容別の脚位相、胴体揺れ | 支持脚、脚ごとの接地、頭と尾の相殺 |
| Dragon | 溜め・後脚軸起こし・踏込・前脚攻撃・収束 | 胸の捻り、軸足、肘／爪、翼・尾の遅れ |
| Flight | 翼の打ち下ろし・引き上げ・滑空 | 翼の階層、胴体バウンス、地面クリアランス |

レシピは動作の文法であって角度の固定テンプレートではない。四足大型敵の近接についてはプレイブック §1.3 の既存知見を優先する。片腕だけを動かすのではなく全身の重量移動と攻撃軌跡を検証する。

### 4.3 数式モーション

尾や髪・翼・呼吸等は関数として生成する候補。例えば尾の i 番目の関節に、局所基準角 b_i と振幅 A_i、周波数 f、位相差 phi を使い、

`theta_i(t) = b_i + A_i * sin(2*pi*f*t - i*phi)`

と定義する。A_i を先端ほど大きくする例、主動作に対して遅延させる例を検証する。親子階層で回転は累積するため先端の実移動量を FK で確認する。周期 T=1/f の整数倍をクリップ長に取るか連続時間で評価し、loop seam を確認。歩行は単純な sinusoid だけで完成とみなさず接地制御を併用する。

式入力を実装する場合は安全な式パーサ／許可関数・パラメータ、有限値、範囲、計算量を制限し、外部エージェント入力を eval/exec しない。式を GLB へベイクする場合はサンプリングとイベント時刻を固定し、ランタイムとの差をテストする。

## 5. 品質評価とエージェントへのフィードバック

現行ゲートの上に追加する候補。閾値は以下の定義をもとに fixture で決め、既存数値を根拠なく変更しない。vox/m が異なるアセットの比較には実寸とモデル高 H 正規化の両方を記録する。

| 指標 | 測定方法 | 注意 |
| --- | --- | --- |
| Bone length / rigidity | FK 関節間距離のレストとの差、剛体ウェイトと骨格の不変性 | 許可された scale / translation は別扱い |
| Joint limit | 局所回転の許可範囲、ヒンジ軸逸脱 | リグ固有の制約。Euler 各軸の単純 clamp が常に正しいとは限らない |
| Foot sliding | lock 区間の足裏世界位置の水平変位・速度（root 移動込み） | in-place なら仮想ルート軌道／ベルト速度で評価 |
| Ground penetration | 接地面より下の足裏・武器・ボクセル最下点 | 飛行・ジャンプ・意図的な地面衝撃は別規約 |
| Self collision | FK 変換後の衝突ペア、深さ／セル数と時刻 | 握り、隣接関節、衣装など許可リストを区別。セル量子化は近似 |
| Rotation / speed spike | 符号に依存しない相対 Quaternion 角と角速度、必要なら角加速度 | 既存の 110°/frame 等は fps 依存。snap は意図と照合 |
| Loop seam | 最初と最後の TRS・末端位置・速度差 | root-motion loop は累積変位を差し引く。STEP は意図した場合のみ |
| Weapon arc | 先端・握りの軌跡、接線速度、意図した打撃位置と時刻 | 速度だけで迫力は評価できない |
| Event sync | hit/VFX/SFX/接地イベントと対応するポーズ・ピークの時刻差 | ゲーム側で利用可能か確認 |
| Silhouette / weight / staging | 固定カメラの連続画像＋実時間再生で視覚レビュー | LLM 視覚評価は補助。人間レビューと分離し、単一スコアに依存しない |

既存プレイブック §1.3 の例（足最下点 >= -1.5 vox、両足浮き <= 1.0 vox、武器最下点 >= 0 vox、武器干渉 <= 6 セル、髪干渉 <= 40 セル、最大回転 <= 110°/frame）は現行記載の文脈に限定する。すべての骨格・全位相への普遍的な基準ではない。24 fps のチェックだけでフレーム間の衝突がゼロとは断定しない。高速度区間・補間曲線の極値・イベント境界を追加サンプリングする。

診断は pass/fail だけでなく、clip、metric、bone/pair、time_s、observed、threshold、unit、phase、severity、許可された例外、再現コマンド、証拠画像を返す。例えば lock 区間の足滑りなら時刻と足 ID を返し、対象区間の IK 目標を修正させる。修正対象外クリップの退行テストも実行する。

## 6. エディター／CLI／MCP の候補契約

まず現行編集形式と操作を棚卸しする。下記は新規 API を要求するものではなく、エージェントから同等の機能を使えるか判断するための一覧。

| 能力名の例 | 入出力・責務 |
| --- | --- |
| inspect_rig / get_bone_constraints | 読取専用、骨格・局所軸・単位・意味・制限・revision |
| inspect_clip / sample_pose | 既存キー・補間・時刻・イベント・FK 結果 |
| create_clip / set_keyframe / set_curve | スキーマ検査済みの局所編集、対象 revision と範囲を指定 |
| mirror_pose / apply_procedural_motion | リグ固有の左右対応・許可された式 |
| solve_ik | effector、target、pole、座標空間、到達不能時の診断 |
| trace_bone_path | 時系列の局所／世界位置、速度、接地状態 |
| render_contact_sheet | 固定解像度・視点・時刻指定、ポーズ／ボーン注釈 |
| audit_animation | 指標・違反時刻・証拠・例外の構造化レポート |
| export_glb | 非対象資産を保存し、既存出荷ゲートを通す |

初手は CLI または直接 JSON を編集する adapter で十分。GUI 操作を LLM に模倣させることや MCP の導入は必須でない。編集はコピー／作業ブランチで行い、入力 revision 検査、dry-run、diff、undo/rollback、パス制限を用意する。外部エージェントがプロジェクトファイルに任意コードを埋め込まないよう、検証済みのデータ形式を使う。公開リポジトリへモデル API の秘密鍵・私有アセットを入れない。

GLB の直接修正時は animations 配列だけでなく参照する accessor、bufferView、buffer の更新も必要。既存 mesh・material・texture/sampler・skin・inverse bind・node hierarchy・rigid weights を意味的に比較し、不変を検証する。バイナリ全体のハッシュ一致は期待しない。extras.loop と uint16 分割を保持し、Khronos 0 errors / 0 warnings、既存ゲート、実機を通す。

## 7. 後続エージェント向け検証計画

各段階は独立してレビュー可能にし、失敗時は次に進まない。下記は未実行。

### V0 — 一次資料と現行契約の棚卸し（完了: 2026-12-07）

- [x] P0 の R1/S2/S4 を原文・ソースで読み、実装の入口・データ形式・品質指標・ライセンスを確定（§2.4 に反映）。
- [x] 参照先の存在・revision・LICENSE・対象パス・採否・根拠を記録。
- [x] 公開 main とローカル未追跡エディター／リグ実装（`tools/anim_editor.html`, `scripts/patch_glb_animations.py`, `scripts/humanoid_rig3h.py`, `scripts/build_ibuki_v2.py` 等）の機能マトリクスを作成し、往復実測（Khronos 0/0）を実施。
- [x] プレイブック参照ファイルと公開ツリーの差異を解決（ローカル未追跡資産として所在確認）し、最小 PoC 対象を確定。

### V1 — 同一リグでの最小 PoC（完了: 2026-12-07）

- [x] 既存の人型（`akane_swordswoman.glb`・オラクル照合に `ibuki_v2.glb` 全 7 クリップ）を基準とし、別コピーへ部分パッチ（`Slash_Combo` 3 ボーン）を適用。
- [x] `inspect_rig`・`patch_glb_animations --patch --dry-run`（対象外チャンネル生バイト完全保持）・汎用 GLB 監査器 `audit_animation`・3 視点 × 5 位相 `render_contact_sheet` をローカル実装。
- [x] 単一軸・親子・左右ミラー・Quaternion 符号・ループ境界の合成 fixture＋実アセット往復＋オラクル照合テスト（37/37 PASS）を検証。
- [x] 既存メッシュ／骨格／テクスチャ・剛体 binding・対象外クリップを保持し、Khronos 0/0 と実機 contact sheet で確認。v1 案の刀身頭部貫通（73 セル）を監査で自動却下し、v2 案で 0 新規エラーを確認。

### V2 — LLM と診断の比較（完了: 2026-12-08）

事前凍結プロトコル（74 ファイル SHA256 凍結、`manifest_ok: True`）・同一モデル（Claude Opus 5.5・`effort: medium`）・履歴非共有の独立サブエージェントで、`trial1` 全 9 試行（人型 `akane` `Slash_Combo` / 四足 `magma_tiger` raw 3 クリップ / 大型ボス `ice_wolf_guardian` `ClawSlash` × 条件 A/B/C）を実施し、機械集計と `keys/` 開封前の匿名 3 視点 × 7 位相 contact sheet 比較を完了した。

| 条件 | Hard Gate | タスク成功率 (error 0) | 平均監査 err / warn | ブラインド AI 平均順位 (1=最良) | 実稼働時間平均 *(注)* |
| --- | :---: | :---: | :---: | :---: | :---: |
| **A (baseline)** | 100% (3/3) | 66.7% (2/3) | 0.67 / 0.33 | 1.50 *(Task 1 は error 2 で FAIL)* | 775 s |
| **B (+構造・視点・レシピ)** | 100% (3/3) | 66.7% (2/3) | 1.33 / 0.00 | 2.50 | ~810 s |
| **C (+`audit_animation` & 反復)** | **100% (3/3)** | **100.0% (3/3)** | **0.00 / 0.00** | **2.00** | **~587 s** *(0.72× of B)* |

*(注) `task2/C` の壁時計値には API 5 時間レート制限のスヌーズ待機（約 9000s）が含まれるため、実稼働時間は待機時間を除外して算出。*

**V2 から確定した 3 つの実測知見**:
1. **条件 C の明確な有効性（事前基準 §5 全項目 PASS）**: 全 3 課題で唯一 `error 0 / warning 0` を 100% 達成。A/B は監査禁止の代わりに自前 FK スクリプトを毎回書き直して時間を消費し、それでも `task1` で刀身の自己干渉（2〜4 error）を見逃した。統一監査器を渡す条件 C は精度が高く実稼働も最速だった。
2. **条件 B の不採用（固定フレーム表の害）**: 既存クリップ改修に対して固定のフレーム範囲表（`phase_recipe`）を与えると、Task 1 の 2 段コンボの 2 段目をレシピに合わせて削除してしまう逆効果が出た（目視順位 B `2.50` < A `1.50`）。既存クリップ改修では、まず実クリップの疎キーから元のビート構造を読むべきである。
3. **数値監査 0/0 の盲点（グッドハート対策）**: Task 2 の条件 C は 1 ラウンド目で `0 error / 0 warning` を達成して停止したため、前脚接地・後脚浮き（16 vox）という元クリップの癖を残した。実運用では数値監査ループの最後に **1 回の `render_contact_sheet --frame-time` 実機目視ゲート** を必ず組み合わせる必要がある。

### V3 — Skill / ガイドライン化の判断（決定: 2026-12-08）

- [x] A→B→C の追加効果を確認し、効果が負だった「既存クリップへの固定フレーム表の押し付け」を廃止。
- [x] 再現可能な標準閉ループを **[GLB/VFX プレイブック §1.4](procedural-glb-and-vfx-playbook.md)** へ正式追記する方針を決定（価値の源泉は文章レシピではなく CLI 閉ループであるため、座標・しきい値の二重管理を招く独立 Skill の新設は現時点で見送る）。
- [x] ライセンス確認済み（GenRA はコード流用不可・抽象知見のみ、Rig Motion はリンク参照のみ、Scenario は MIT 思想のみ独自実装）かつ 75 件の自動回帰テスト＋実機 contact sheet で検証完了。

Skill 化する場合の構成例（本 PR では作成しない）:

```text
voxel-rig-animation/
  SKILL.md
  references/
    animation-principles.md
    rig-context-and-coordinate-contract.md
    humanoid-and-combat-motion.md
    quadruped-and-dragon-motion.md
    procedural-motion-and-interpolation.md
    quality-gates-and-vfx-sync.md
  recipes/
    idle.json
    walk.json
    heavy-slash.json
    dragon-flight.json
  schemas/
    rig-context.schema.json
    motion-patch.schema.json
  scripts/
    audit-animation.py
    render-preview.py
```

SKILL.md は工程・参照先・実行条件・停止条件・失敗時の修正方法に絞る。数値・座標・GLB 仕様は既存正本へリンクし、scripts は既存コマンドを再利用する。機能の実装と品質検証を先に行い、Skill の文章だけで品質向上を主張しない。

## 8. 未解決事項・禁止する早合点

- GenRA は既存資産保存・言語編集の有力な先行例だが、自前エディターのフォーマット、剛体ボクセル、ゲーム用ヒットイベントへの適用は未検証。
- 既存資料の報告値と実際に公開されているコードを混同しない。先行 Skill のデモの見栄えは、同一条件での比較結果ではない。
- 参照先の深いパス・ライセンス・版をすべて再監査したわけではない。今回の再確認は GenRA 公式ページ・実装、S1/S2/S4 のルートに限る。その他は調査候補として残した。
- 本 PR は docs のみ。外部 OSS のインストール、動作試験、コード転載、GLB 生成、エディターの変更、Skill の追加は実施していない。
- 目標は Blender の再実装ではなく、現行のコード駆動パイプラインで必要な動作品質を再現可能にすること。高品質な動作の成立に必要なリグ分割そのものが不足する場合は、モーション調整と分けて骨格／パーツ構造を見直す。
