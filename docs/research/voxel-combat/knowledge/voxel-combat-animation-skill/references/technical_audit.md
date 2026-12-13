# 実行・監査・再現

## 実装範囲

Python 3.12 で python -m pip install -r requirements.txt を実行。描画にはOpenGLのスタンドアロンコンテキストが必要。数式・時刻の単体テストにGPUは不要。scripts をPythonの探索パスに追加して使う。

|処理|実装|注意|
|---|---|---|
|制御点、時間、変位|craft.bake、ease、distribute、split_root、support|時刻は24fpsの整数、密度は24の正の整数倍。ベクトル用で四元数の直線補間には使わない|
|実GLB|rig.Model、world、skin、add_clip、save|正式素体と同じ内部表現のみ。worldは秒の配列、skinは単一時刻。位置はvox。書き出しの局所移動はmに変換|
|診断|craft.kinetics、project、islands、check_motion|check_motion は時刻・有限値・回転・バインド・体の局所移動・直交性を点検。contract.audit_model は指定した人体の許可窓と上限を検査|
|撮影|inspect_pose.visual、compare.strip|透明背景の実描画とIDマスク。比較は同名クリップ、同じ絶対フレーム、初期カメラ固定|
|別工程|Khronos検証、衝突・接地IK、二点拘束、ランタイム、インタラクティブ比較|共通実装に含めない。各環境で実行して証拠を残す|

GLBの前提は埋込BIN、先頭16または17ノードが親順のskin joints、レストはtranslationのみ、1メッシュ、ボーンごとに単独ウェイト1のプリミティブ、埋込256色パレット、密なLINEAR、単位70 vox/m。すべての対象関節に2キー以上。一般のglTF、複数スキン、圧縮、外部参照、任意の軸規約には使わない。実行時最適化で並びを変えたファイルは専用ローダーで検査する。

## 変位の機械検査

templates/contract.json をクリップごとに複製し、offset_windows に {"clip":"Cue","joint":"Hand_R","start_f":2,"end_f":6,"max_vox":0.4} の形式で各関節を記入する。allow_scale では max_vox を max_scale に置き換える。許可なしの初期値は変位0、倍率1。restore_frames は復元を要求する時刻の数列。範囲は両端を含み、重複は大きい上限、復元時刻は常に変位0・倍率1を優先。時刻は24fps単位。収縮と非等方拡大は許可しない。

    python scripts/contract.py candidate.glb Cue cue_contract.json

出力は関節・種類ごとの最大超過、発生f。空配列なら検査内で検出なし。人体のSpineからFoot_Rまでを384Hz、許容差1e−5でサンプリングする。Root、Pelvis、追加ノード、支持、方向、画面上の隙間は対象外。窓の間だけの短い変化は密度を増やして検証する。復元フレームを空にした場合、終了姿勢の復元は保証しない。Pythonの最適化オプションでassertを無効にしない。

## 引き渡す前

- バインドは世界行列×逆バインドが単位行列か、重み和・剛体境界・有限値・キー単調性・回転長、共通4本の時刻と値を確認。親ローカル回転は親ワールド回転の逆×目標ワールド回転。glTFはxyzw。再読込後に基準と比較。
- 契約に時間窓、部位、上限、復元フレームを明記。スケールを含むなら AᵀA の対角外でシアーを検査し、対角長と子の位置から伝播も確認。固定版と誇張版は許容条件を分ける。
- 支持は時間窓ごとに足裏の最低Yと、移動を一度だけ加算した足のXZ変位を測る。足ボーン位置が一定でも接触する角が変わる。遊脚・部分クリップ・空中の例外を明示。床への押し戻しで腰が跳ねたら元の脚姿勢を見直す。
- 元のキー列と異なる中間時刻で姿勢と接続を評価。Khronosの出力を保存。C++や実ゲームで再生し、標準プレーヤーとの時刻対応を確認。未実施を合格扱いしない。
- **R06 貫通体積・スイング弧ゲート（リポジトリ統合環境で利用可能）**: 従来の床・頭部・グリップ誤差チェックを通過しても、3頭身素体では「腕の胸めり込み（depth >= 2）」「武器の胴体貫通」「強攻撃の浅い振りかぶり」が見逃される事例がある。リポジトリ統合環境では以下を実行し、hard 所見・Shadow 所見・未検証項目（`audit_unverified`）と各クリップの実測値（`arm_spine_max_vox`, `wpn_spine_max_vox`, `swing_arc_span_deg`）を必ず記録する（hard failure で非 0 終了させる場合は `--enforce` を追加）。Skill 単体配布環境には `research/` が含まれないため、単体環境では本 Skill の `check_motion` / `contract.py` と視覚比較を正本とする。

```
python -m research.r06_qa --glb candidate.glb --profile humanoid_combat_1h   # 片手武装
python -m research.r06_qa --glb candidate.glb --profile humanoid_combat_2h   # 両手武装
```

- 再生成は独立した場所で実行。ハッシュに加えて、親子、頂点配列、再生時間、イベント、ワールド行列、同一画素条件を比較する。
