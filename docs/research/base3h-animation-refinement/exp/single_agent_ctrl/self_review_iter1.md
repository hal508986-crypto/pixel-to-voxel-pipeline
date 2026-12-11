# Self-Review — Iter 1 (Single-Agent Control)

## 1. 監査結果サマリ（Baseline → Iter 1）

| 指標 | Baseline | Iter 1 | 判定 / 変化 |
|---|---|---|---|
| Khronos gltf-validator | 0 err / 0 warn | 0 err / 0 warn | PASS |
| structural_invariance | pass=true | pass=true | PASS |
| audit_animation | 3 err / 2 warn | 0 err / 4 warn | FAIL（errorsは全解消、Dashに4 warn残存） |
| Idle stationary slip (vox) | 1.5093 | 0.0001 | 大幅改善（完全接地ロック達成） |
| Walk belt speed (m/s) | -0.2826 (逆行) | +0.5143 | 正常化 |
| Walk max cum belt slip (vox) | 23.9126 | 0.2874 | 98.8% 削減 |
| Dash belt speed (m/s) | 1.6291 | 1.4188 | 適正化 |
| Dash max cum belt slip (vox) | 20.3583 | 0.0904 | 99.6% 削減 |
| Jump stationary slip (vox) | 8.2672 | 1.8941 | 大幅改善（離陸境界の1fのみ残存） |
| Jump max ang vel (°/f) | 49.447 | 55.375 | 悪化（f7-8の腕振り上げが急峻） |

## 2. クリップ別の視覚・数値課題分析

### Idle (48f loop)
- **達成**: 両足IK接地ロックにより `foot_slip = 0.000 vox` を達成。呼吸と体重移動も滑らか。
- **課題**: 側面コンタクトシートを確認すると、骨盤の基準沈み込み（`-1.35〜-1.80 vox`）が深すぎ、常時やや中腰に見える。基準高さを `-0.65〜-1.00 vox` 付近へ引き上げて自然な立ち姿勢にする必要がある。

### Walk (24f loop)
- **達成**: 仮想ベルト速度一定IKにより `max_cumulative_belt_slip_vox = 0.287 vox`、CoMの上下動・左右移動も理論通りの位相（Downで最低、Highで最高）を実現。
- **課題**:
  1. 骨盤高さ（`-3.9〜-1.6 vox`）がやや低く、少し中腰気味のシルエットになっている。
  2. `loop_seam` の `velocity_jump = 9.48°/f` (Foot_R) が残っている（f0/f24 境界での足ピッチ変化の傾き不連続）。

### Dash (16f loop) — **要最優先修正（4 warnings）**
- **達成**: ベルト滑り残差は `0.090 vox` に激減し、滞空期（6f）も明確に出た。
- **課題**:
  1. **Self-collision warnings × 3**: `Thigh_L|Shin_R` (29 cells), `Shin_L|Thigh_R` (29 cells), `Shin_L|Shin_R` (16 cells)。足幅を内側に寄せすぎた点（`x=56/40`）と、スイング脚の過剰な持ち上げ（`lift=11.5 vox`）＋骨盤の深い沈み込み（`-5.0 vox`）により、交差フレーム（f1-2, f9-10）で左右脚が干渉している。
  2. **Loop seam warning (`Thigh_R` 38.18°/f > 20°/f)** および **角速度スパイク (`58.4°/f`)**: スイング脚の過度な折り畳みと f0(=f16) での速度不連続が原因。
  3. 腕の `ua_ry_in = 14°` がやや強すぎて肩周りが窮屈に見える。

### Jump (28f non-loop)
- **達成**: `audit_animation` 上は 0 errors / 0 warnings を達成。放物線滞空もきれいに出ている。
- **課題**:
  1. **離陸時の腕角速度スパイク (`55.4°/f` @ f7-8)**: f6→f8 の2フレームで上腕を 72° 振ったため急激な跳ね上がりになっている。f5〜f12 にかけて連続的に振り上げる設計に変更すべき。
  2. **離陸境界の微小滑り (`max_stationary_slip_vox = 1.89 vox`)**: f8 で右足の高度が 0.6 vox 未満のまま後方移動を開始したため接地滑りと判定された。f8 で確実に離地（>1.5 vox）させる。
  3. 着地直前（f20）の棒立ち感を軽減し、空中頂点での腕の開きをより開放的なシルエットにする。

## 3. Iter 2 への修正方針
1. **Dash**: 足幅を `57.2 / 38.8` へ広げ、膝のわずかな外向き（`±3.5°`）と `lift` 適正化（`8.2 vox`、`sin^2` ベース C1 連続）、骨盤上下振幅の整理（`-3.6〜+1.0 vox`）により、自己衝突 0・`loop_seam < 12°/f`・`max_ang_vel < 32°/f` を狙う。
2. **Jump**: 腕振り上げを f5〜f12 に分散して `max_ang_vel < 26°/f` へ低減。f8 の離地クリアランスを確保して `max_stationary_slip_vox < 0.05 vox` にする。着地前（f18-20）のつま先着地準備と柔らかい吸収を加える。
3. **Walk**: 骨盤高さを引き上げ（`-2.9〜-1.1 vox`）て背筋の伸びた軽快なシルエットにし、足ピッチのC1連続化で `loop_seam` を 4°/f 以下へ抑える。
4. **Idle**: 骨盤高さを `-0.65〜-1.00 vox` に引き上げ、自然な立ち姿＋生き生きとした呼吸と腕・頭の遅れを調整する。
