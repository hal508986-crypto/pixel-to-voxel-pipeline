# 多言語決定論的乱数仕様（PCG32）

## 1. 背景（P2.1 課題 2.2）
言語標準の PRNG（Python `random.Random`、JS `Math.random` / `Math.sin`、C++ `std::mt19937`）や浮動小数点重み和は、処理系差で同一シードから別キャラクターを生成してしまう。これを根絶するため、以下の完全決定論仕様を策定した。

## 2. アルゴリズム規約
1. **PRNG コア**: PCG32（`XSH-RR`）
   - 状態遷移: `state = (state * 6364136223846793005ULL + inc) & 0xFFFFFFFFFFFFFFFFULL`
   - ストリーム定数: `inc = ((stream << 1) | 1ULL) & 0xFFFFFFFFFFFFFFFFULL`（既定 `stream = 54`）
   - 初期化: `state = 0; next_u32(); state += initstate; next_u32();`
   - 出力: `xorshifted = ((oldstate >> 18) ^ oldstate) >> 27`, `rot = oldstate >> 59`, 右回転 `(xorshifted >> rot) | (xorshifted << ((-rot) & 31))`
2. **有界整数抽選 `next_bounded(bound)`**: 剰余バイアス除去（`threshold = (-bound) % bound` を棄却再試行）。
3. **整数重み抽選**: 浮動小数点重み `w` を `round(w * 10000)` の 64-bit 整数へ変換し、ASCII キー昇順に累積和をとって `next_bounded(total_weight)` で選択。
4. **競合回避ループ**: `incompatible_assets` 衝突時は最大 20 回リトライし、未解消なら決定論的フォールバックで競合スロットを `none` へ解除。

## 3. 検証結果
ゴールデンベクタ `tests/golden_vectors/npc_rng_1000.json`（自動職種 900＋明示職種 100、競合リトライ 51 件）に対し、Python / JavaScript (Node ESM) / C++17 (Release `-O3`) の **3 言語すべてで 1,000 / 1,000 完全一致**を達成した。
