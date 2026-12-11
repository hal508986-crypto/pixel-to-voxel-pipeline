# 失敗事例・発見したバグ・改善履歴

1. **失敗 1：P2.1 衝突監査ペアへの近接ボーン誤追加（648 / 972 件失敗）**
   - **経緯**: `_COLLISION_PAIRS` に含まれていた `Thigh_L|Thigh_R` と `Forearm_L/R|Spine` をそのまま高速監査へ追加したところ、本家 `audit_animation.py` で全 6 プリセットが 0 警告通過するにもかかわらず、P1 972 通りのうち 648 通りが超過 40〜53 セルで失敗した。
   - **原因と解決**: 本家 `audit_animation.py` の `adjacent_depth = 2`（骨格グラフ距離 `> 2` のみ監査）を確認し、`AUDIT_COLLISION_PAIRS` を距離 `> 2` の 12 ペアへ正式統一することで解決。
2. **失敗 2：初期 C++ Greedy Meshing の 670 ms ボトルネックとベンチマークタイムアウト**
   - **経緯**: 初回 `make bench` が 590 秒でタイムアウト。1 体あたり約 `670 ms` かかっていた。
   - **原因と解決**: 15 ボーンそれぞれで毎回 `96×96×114` 全域を走査していたことが原因。ボーン別タイト AABB 切り出しと `box_blur_3d` 内側分岐除去により、出力ビット完全一致のまま **`34.6 ms`（約 19.4 倍高速化）** へ改善した。
3. **失敗 3：`mini_json.hpp` の一時文字列ダングリング参照**
   - **経緯**: `JsonParser p(ss.str());` が一時オブジェクトへの参照を保持して初回テスト時に `JSON parse error at pos 0` で異常終了。
   - **解決**: `std::string content = ss.str(); JsonParser p(content);` へ修正し解消。
4. **失敗 4：Node.js ESM インポートエラー**
   - **経緯**: `viewer/deterministic_rng.js` を `tests/javascript/test_rng_1000.mjs` から読み込んだ際、ESM モジュール宣言不足で失敗。
   - **解決**: `viewer/package.json`（`{"type": "module"}`）を追加し、1,000 / 1,000 一致検証を通過。
