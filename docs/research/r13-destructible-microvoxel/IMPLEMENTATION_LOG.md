# R13 実装ログ（スライスごとの採否・実測・未検証）

- 研究基準SHA: `6aecfcbd43cee0aaa90e8e72d576753023acba22`（固定）
- 実装基準: 着手時の `origin/main` = `dd57174`（マージ直前に再監査して追記する）
- 方針: 研究資料のPoCコードは参照のみ（ライセンス表記がないため複写せず、テスト先行で自前再実装）。
  資料内の数値は「報告値」として扱い、本ブランチで再測定した値だけを実測として記載する。

## S00 監査・既存アセット選定

- 研究PoC付属テスト 6本のうち 5 本は再現できた。残り1本（GLBバイナリヘッダ検証）は研究環境の生成物パスに依存して失敗した。原因調査は本実装に不要のため記録のみ。
- 既存の高品質アセットは港町v3（24 vox/tile・数式生成）から選定: `crate`, `barrel`, `lamp`, `cottage_s`, `cottage_l`, `chapel`, `lighthouse`, `pier`（＋地形タイル）。
- **生成時占有の取得経路**: 各GLBは `export_static_voxel_glb` が同時に書く `.vox`（パレット番号のuint8占有配列）から作られる。GLB→占有の逆変換は不要で、`.vox` を正本とする（`occupancy: generator_vox_exact`）。GLBだけからの復元は仮定しない。
- **AO**: v3 の `_export` は `ao_strength` を渡さないためAOなし。動的メッシュ側でAO再現は不要（AOありアセットは別契約が必要）。

## S01 サイドカー契約・外観一致の検証（完了）

実装: `scripts/r13_destructible/{faces,vgrid,materials,sidecar}.py`、`configs/destructible_{schema,materials,asset_profiles}_v1.json`、`scripts/build_r13_sidecars.py`。
テスト: `tests/test_r13_{faces,vgrid,sidecar}.py`（19件）。

### 実測: GLB 単位面集合 == 占有面集合（位置・向き・RGB）

GLB の全三角形を単位面へ展開（Froxel color-atlas の UV からテクセル色を取得）し、`.vox` 由来の露出面集合と照合した。
座標写像は `world X=(bx-Sx/2)/T`, `world Z=-(by-Sy/2)/T`, `world Y=(bz-z_origin)/T`（`z_origin` = 占有最小z + top_z）。

| asset | dims | 面数 | missing / extra / color_mismatch |
| --- | --- | --- | --- |
| crate | 24×24×15 | 1,350 | 0 / 0 / 0 |
| barrel | 24×24×18 | 1,408 | 0 / 0 / 0 |
| lamp | 24×24×50 | 1,392 | 0 / 0 / 0 |
| cottage_s | 48×48×53 | 13,136 | 0 / 0 / 0 |
| cottage_l | 72×72×73 | 28,108 | 0 / 0 / 0 |
| chapel | 72×96×103 | 46,280 | 0 / 0 / 0 |
| lighthouse | 72×72×168 | 26,184 | 0 / 0 / 0 |
| pier | 48×96×24 | 13,104 | 0 / 0 / 0 |
| terrain_c0_r0 / c9_r9 | 72×72×61 | 27,648 / 21,240 | 0 / 0 / 0 |

つまり、占有から面を再生成すれば静的GLBと「面単位で同一の外観」になる。サイドカー作成時にこの照合を必須とし、不一致なら `SidecarRejected`（静的フォールバック）にする。
ミューテーション検査として、写像を1voxずらす・占有を1voxいじる場合は検出される（テスト済み）。

### 契約の要点
- GLB・VOXのバイナリは無変更（SHA-256をサイドカーに記録し、読込時に不一致なら拒否）。サイドカーが無い・不正なら静的描画。
- `.vgrid`: 視覚ID（生成時パレット番号）・物理材質ID・フラグ（アンカー/保護）の3配列。x最速順・RLE。形式/長さ/寸法/余剰バイトを検証。
- 物理材質とアンカーは `destructible_asset_profiles_v1.json` の明示指定のみ。色から自動推定せず、床 z=0 を無条件アンカーにしない（宣言した資産のみ）。

### 未検証・制約
- GLBのみからの近似経路（`glb_approx`）は未実装。必要になった場合は内部充填・材質の誤差を明示した上で別途追加する。現時点では「サイドカー無し＝静的維持」。
- AOつきGLB、スケルトン付きGLB、非恒等ノード変換のGLBは対象外（面集合展開が例外で拒否する）。
