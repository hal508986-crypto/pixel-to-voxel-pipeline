# 3 頭身ボクセル戦闘 VFX 制作プレイブック（全エージェント共通ガイド）

本書は、どのエージェントでも（軽量モデルを含む）**商業 SRPG 品質のボクセル戦闘 VFX** を迷わず設計・実装・監査できるようにまとめた共通プレイブックです。

---

## 0. まず選ぶ 2 つの VFX アーキテクチャ

制作したい演出に応じて、最初にどちらの型で作るか決めます。両者は同じ描画パイプライン（`1/70 m` 量子化・最大 `8 DC`・`<= 3,000 cubes`・`afterOutline3D` 深度プリパス）の上で共存します。

| 型 | 向いている演出 | 正本・実装場所 | 検証手段 |
| :--- | :--- | :--- | :--- |
| **Type A: キャラ追従アクション VFX** | 斬撃リボン・刺突線・拳脚スメア・弓チャージ＆矢軌跡・ガード火花＆障壁・小魔法陣・床衝撃波 | `*.vfx.json`＋96Hz `*.sweep.json`（`research/combat_vfx/`） | `python -m research.combat_vfx gate` / `budget-scan` / `voxel_studio_viewer.exe` |
| **Type B: 広域 SRPG 大魔法・ステートレス演出** | 菱形 13 マス・直線 7 マス・多点落雷・3×3 崩壊・召喚獣・必殺奥義 | C++17 `research/combat_vfx/native/voxel_vfx_box16.hpp`（参考実装: `arcana_spells.hpp`）または Python `research/combat_vfx/box16.py` | 96Hz 二重サンプリング＋残留ゼロ検証＋`voxel_studio_viewer.exe --metrics-out` |

---

## 1. 全 VFX 共通の鉄則（破ると一発不合格）

1. **空間量子化 (`1/70 m`)**: すべての箱の位置と寸法は `1/70 m` の整数倍へスナップする（非量子化 Mixel 禁止）。
2. **アウトライン後段 (`afterOutline3D`)**: キャラ専用 RT に 2px `#120A16` 輪郭を引いた後、深度プリパスを敷いてから VFX を描く。VFX に輪郭インクは引かない（`spurious_vfx_ink_px == 0`）。
3. **固定描画予算**: 1 シーン **Draw Call `<= 8`**・**総キューブ数 `<= 3,000`**・**キャラ遮蔽率 `<= 0.35`**。
4. **5+3 明度階層パレット（最重要の画作り規約）**:
   - `bucket 0`: 最高輝度の白芯（Unlit）
   - `bucket 1`: 主発光色（Unlit）
   - `bucket 2`: 副発光・中明度（Unlit）
   - `bucket 3`: 暗い縁・羽軸・影の筋（Unlit）
   - `bucket 4`: 最暗コア・黒球（Unlit）
   - `bucket 5..7`: 飛散する岩片・破片の 3 階調（**Lit**＝ライトを受ける）
   - **鉄則**: 光る色（`0..2`）だけで埋めず、必ず **`bucket 3..4` の暗色コア／影筋** と **`bucket 5..7` の Lit 破片** を混ぜて立体感と輪郭を引き締める。
5. **完全決定論・残留ゼロ**: 時刻 `f24` の純粋関数として組み、始点（`0f`）と終点（`endF`）で必ず `count == 0` に収束させる。

---

## 2. Type A（キャラ追従アクション VFX）の制作手順

1. **96Hz スイープ抽出**:
   ```powershell
   .venv/Scripts/python.exe -m research.combat_vfx extract-sweep --glb <char.glb> --clip <ClipName> --out <out.sweep.json> --bone auto
   ```
   - 素手職（武闘家など）は `--bone Hand_R` / `Foot_R` 等を明示可。
   - 速度ゲートが立ち、`jump_ratio <= 4.0`・NaN ゼロ（V1）であることを確認。
2. **宣言仕様 `*.vfx.json` の記述**（既存 6 職種 `research/combat_vfx/specs/*.vfx.json` を雛形にする）:
   - 利用可能イベント種別: `SweepRibbon`, `ImpactBurst`, `GuardSpark`, `GuardBarrier`, `CastCircle`, `GroundShockwave`, `ThrustLine`, `LimbSmear`, `ArrowTrail`, `DrawGather`。
   - 高速スイングでセル数が 3,000 に近づく場合は `tail_lod_step_vox: 2`（または `3`）を設定して尾のセル数を間引く。
3. **V0/V1/V3 ゲート＆全フレーム予算走査**:
   ```powershell
   .venv/Scripts/python.exe -m research.combat_vfx gate --spec <spec.vfx.json> --sweep <clip.sweep.json>
   .venv/Scripts/python.exe -m research.combat_vfx budget-scan --glb <char.glb> --sweep <clip.sweep.json> --spec <spec.vfx.json>
   ```
4. **実機ビューワー検証**:
   ```powershell
   viewer/build/voxel_studio_viewer.exe --glb <char.glb> --clip <ClipName> --frame <peak_f24> --vfx-spec <spec.vfx.json> --sweep <clip.sweep.json> --out <shot.png> --metrics-out <metrics.json>
   ```

---

## 3. Type B（広域 SRPG 大魔法・ステートレス演出）の制作手順

`research/combat_vfx/native/voxel_vfx_box16.hpp`（参照完成例: `arcana_spells.hpp`）または Python `research/combat_vfx/box16.py` を使います。

### Step 1: タイムラインと SRPG マス着弾表を先に固定する
- 演出コードを書く前に、**ゲーム判定用の着弾表** `impacts()`（例: 詠唱 `27.0f`・初弾 `28.25f`・全尺 `72.0f`、`(frame24, dx, dz)`）を単一正本として決める。
- 着弾判定は必ず半開区間 `(prev24, cur24]`（`CrossedHit` / `crossed_hits`）で問い合わせ、視覚余韻や巻き戻しと完全分離する。

### Step 2: 5 プリミティブ ＋ 2 エンベロープで層を積む
外部メッシュやカメラ追従ビルボードは使わず、次の 5 プリミティブだけで構成する：
- `Put(p, sx, sy, sz, bucket, axis)` — 軸指定直方体（`+Y` 半球へ自動正規化）
- `Cube(p, s, bucket)` — 等方キューブ
- `Line(a, b, w, bucket)` — 継ぎ目を隠す `+0.008m` 重ね付き線分箱
- `Ring(c, r, w, bucket, n, phase, arc, u, v)` — 任意の傾き面上のリング
- `Star(p, r, bucket)` — 直交クロス閃光

時間変化は 2 関数で制御し、乱数は必ず粒子インデックス直結の `Hash01(seed + stride * i)` を使う（他レイヤへの連鎖崩れ防止）：
- `Window(f, a, b, c, d)` — 台形フェードイン／ホールド／フェードアウト
- `EaseOut3(t)` — 初速のキレ＋余韻の粘り

### Step 3: クォータービュー映えの 4 レイヤ構成テンプレート
1. **予兆レイヤ (`1f .. hitF`)**: 術者足元の `summon` 魔法陣＋対象マスのリング／枠（`bucket 1..2`）。
2. **主造形レイヤ (`hitF .. hitF+30f`)**: `kQuarterRight` / `kQuarterFront` 基底（カメラ固定ビルボード禁止）に正対させ、高輝度コア（`0..1`）＋暗色根元／筋（`3..4`）を重ねる。
3. **衝撃波・飛散レイヤ (`hitF .. hitF+22f`)**: 地上リング `wave`＋放物線 `burst`（`bucket 0..2` の閃光と **`bucket 5..7` の Lit 岩片**を混在）。
4. **残光・完全消滅 (`.. endF`)**: `endF` 手前で全エンベロープを 0 に落とし、`f <= 0` と `f >= endF` で **`count == 0`** を保証する。

### Step 4: 回転順不変条件と 96Hz 自動監査
- **描画側の回転順契約**: 非対称断面（翼・結晶）を配置する際は、必ず **①ローカル `+Y → box.axis` 回転 → ②配置 `quarterTurns * 90°` ヨー回転** の順に適用する。
- **96Hz 自動監査（必須）**:
  - Python: `check_v3_stream_and_hits(sample_fn, end_frame_24=72.0, hz=96.0, tile_hits=...)`
  - C++: `research/combat_vfx/native/test_box16_arcana.cpp` と同様に「96Hz 二重サンプリング `memcmp == 0`」「始終点 `count == 0`」「`sx,sy,sz >= 1`」「軸長誤差 `<= 0.015`」「`peak_cubes <= 3000`」「`peak_buckets <= 8`」を検証。
- **実機 V5 画素監査（必須）**:
  ```powershell
  viewer/build/voxel_studio_viewer.exe --glb <mage_v2.glb> --clip Mage_HeavySpell --arcana phoenix --frame 37.5 --out <shot.png> --metrics-out <metrics.json>
  ```
  - 合格基準: `vfx_draw_calls <= 8`, `vfx_cube_count <= 3000`, `spurious_vfx_ink_px == 0`, `char_occlusion_ratio <= 0.35`, `budget_ok == true`、かつ 64px PiP 目視でシルエットが読めること。

---

## 4. 参照コード・関連ドキュメント
- 4 大魔法の設計解説: [vfx-knowledge-arcana-astra.md](vfx-knowledge-arcana-astra.md)
- C++17 共通 Box16 SDK: [voxel_vfx_box16.hpp](../../../research/combat_vfx/native/voxel_vfx_box16.hpp)
- C++17 採用済み大魔法正本（5 術）: [arcana_spells.hpp](../../../research/combat_vfx/native/arcana_spells.hpp)（鳳凰・氷河・雷霆・蝕）· [holy_cross_spell.hpp](../../../research/combat_vfx/native/holy_cross_spell.hpp)（**聖十字 `HolyCross`・十字 9 マス**）
- 単一ファイル WebGL2 光源プレビュー生成: [bake_grand_spells.cpp](../../../research/combat_vfx/native/bake_grand_spells.cpp) · [build_spell_preview_html.py](../../../research/combat_vfx/build_spell_preview_html.py)（`.venv/Scripts/python.exe -m research.combat_vfx.build_spell_preview_html`）
- Python Box16・96Hz 検証: [box16.py](../../../research/combat_vfx/box16.py) · [vfx_gate.py](../../../research/combat_vfx/vfx_gate.py)
- ポータブル実機ビューワー: [viewer/studio/README.md](../../../viewer/studio/README.md)
