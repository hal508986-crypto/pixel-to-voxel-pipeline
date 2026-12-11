# ベンチマーク計測プロトコルと再現手順

## 1. 再現コマンド（Linux / g++ 12.2.0）
```bash
# 1. P2.1 Python 回帰テスト + JS 1,000 シード検証
python3 tests/python/test_p2_1_regressions.py
node tests/javascript/test_rng_1000.mjs

# 2. C++17 単体・バイナリ・3 言語 RNG・Python vs C++ 合成等価性テスト
make test

# 3. Release (-O3) 群衆・LOD・アニメーション・ソフトラスタライザ計測
make bench

# 4. CSV 集計と PNG 視覚比較シート生成
python3 scripts/analyze_p3_benchmarks.py
```

## 2. 計測条件規約
- コンパイルフラグ: `-std=c++17 -O3 -Wall -Wextra`（Debug 計測は禁止）。
- 各条件で **10 フレームウォームアップ＋60 フレーム計測**を行い、`mean / median / p95 / p99` を `benchmarks/raw/*.csv` に保存。
- **厳格区分**: (1) CPU 論理・更新実測、(2) CPU ソフトウェアラスタライザ実測（`640×360` 幾何検証用）、(3) 実機 GPU 理論見積の 3 者を絶対に混同しない。
