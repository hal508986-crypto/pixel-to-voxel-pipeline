# R01-S03 — オプション C++17/OpenMP バックエンド（Windows/MSVC 実測）

- 実施: 2026-12-13 / 環境: Windows 11、MSVC 2022 (v14.44)、Python 3.12.10、NumPy 2.5.5、16 論理スレッド
- 再現: `.\.venv\Scripts\python.exe -m voxel_ir.bench --repeats 5`（結果 JSON は `--out` で保存。`outputs/` は gitignore）
- 実装: `voxel_ir/native/vm.cpp`、`voxel_ir/backend_cpp.py`、選択 API `voxel_ir/api.py`（`--backend auto|numpy|cpp`）

## 方式（PoC からの変更点）

PoC の C++ VM は NumPy と意味が異なる箇所を黙って無視していたため、**移植せず仕様を揃えて作り直した**:

| PoC の問題 | 本実装 |
| --- | --- |
| rotate/scale/taper/bend/array/noise/shell/bevel/paint_only/custom_op を無視 | 対応外は `CppUnsupported`。`auto` は **理由つきで NumPy に戻す**。`cpp` 指定は例外 |
| トップレベルを最短距離合成（NumPy は order 順の上書き） | レイヤ単位で NumPy と同じ上書き規則 |
| ボーン ID 採番・mirror の左右入替が異なる | `prepare()` を NumPy と共通化し採番を一致。ボーン入替を実装 |
| morphology の保護パレット集合が空 | `finalize()` を共通化 |
| custom_op をスキップ | 連続する SDF レイヤを C++、custom_op は Python で順序どおり挟む |
| g++/.so 前提 | `vswhere → vcvars64 → cl /utf-8 /O2 /openmp /fp:precise /LD`（既存 viewer のビルド規約に合わせた）。FMA 縮約禁止 |

対応範囲: box / ellipsoid / capsule / cylinder / cone / torus、translate・rotate・scale、mirror(x/y/z)、shell・bevel、union・smooth_union・difference・smooth_subtract・intersection、paint_only、custom_op（Python 併用）。
対応外（NumPy へ）: wedge / extrude / sweep、taper / bend / array / noise、複数 mirror。

## 一致検証（tests/test_voxel_ir_cpp.py）

- 手書きコーパス 9 件 + ランダム IR 60 件（シード固定）で、占有・パレット ID・ボーン ID が **NumPy と完全一致**（SHA-256 一致）。
- ボーン左右入替が空振りでないこと、custom_op を挟んだ順序、非対応演算の例外/フォールバックを検証。
- 注意: 一致は「この Windows/MSVC 環境でのテスト入力に対する経験的な事実」で、浮動小数の一般的な保証ではない。コンパイラ・CPU・OS を変えたら再検証する。

## 性能（同一 IR・同一格子・評価のみ。ビルド/エクスポート/描画は含まない）

| 解像度 | NumPy 中央値 | C++ 中央値 | 速度比 | NumPy Python 側ピーク | C++ Python 側ピーク | 一致 |
| --- | --- | --- | --- | --- | --- | --- |
| 64×80×64 (0.33M) | 102.2 ms | 28.5 ms | 3.6× | 23.1 MB | 1.3 MB | 一致 |
| 96×112×96 (1.03M) | 290.1 ms | 49.1 ms | 5.9× | 72.9 MB | 4.0 MB | 一致 |
| 160³ (4.10M) | 1091.0 ms | 115.6 ms | 9.4× | 289.1 MB | 15.6 MB | 一致 |

- 初回 DLL ビルド: 約 1.4 秒（ハッシュキーでキャッシュ。`voxel_ir/_build/` は gitignore）。
- 研究報告（Linux/g++）の 12.4× と方向は一致するが、値は環境依存。メモリは tracemalloc の Python/NumPy 確保分のみ（C++ 内部作業域は含まない）。

## 判断

- **採用（オプション）**: 速度・メモリとも有意で、一致検証も通ったため。ただし **既定は NumPy 参照のまま**、`auto` でも結果は同一なので利用者の出力は変わらない。MSVC が無い環境ではテストは skip、`auto` は NumPy に戻る。
- 恩恵が大きいのは高解像度（96 vox/m 級・160³ 以上）と、パラメータ探索（R11）の大量評価。24 vox/tile 級の小資産では差が体感できない。
- Linux/g++ ビルド経路は同じソースだが **未検証**。
