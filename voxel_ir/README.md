# voxel_ir — 宣言的 Voxel IR（R01・オプション機能）

JSON で硬い形状（武器・建築躯体など）を宣言し、パラメータ上書き・決定論的評価・既存パイプラインへの出力を行う。
**既存の命令型ビルダー（`scripts/`）は置換しない。** 採否の根拠は [S04](../docs/research/r01-voxel-ir/S04_ab_results.md)。

## 使い方（プロジェクトルートで）

```powershell
.\.venv\Scripts\python.exe -m pip install -r voxel_ir\requirements.txt   # 任意機能の依存（jsonschema, scipy）
.\.venv\Scripts\python.exe -m voxel_ir inspect assets_ir\samples\tower_sample.ir.json --json
.\.venv\Scripts\python.exe -m voxel_ir build assets_ir\samples\tower_sample.ir.json --param h=20 --out-dir outputs\r01\sample --glb
```

- `build --backend auto|numpy|cpp`（既定 `auto`）: C++ が使えて対応演算のみなら C++、それ以外は **理由つきで NumPy へフォールバック**（`summary.json` の `fallback_reason`）。結果は同一。
- `--glb`: `.vox` → Froxel → 接地/XZ 中央/スケール正規化 → 既存の品質ゲート（Khronos 0/0・法線・cross-bone・rigid）を通した静的 GLB と `.meta.json`（ソケット・パラメータ・SHA-256）を出力。
- 出力先は `outputs/`（gitignore）。アニメーション・骨格付き出力は対象外（キャラクターは既存リグ経路）。

## 構成

| ファイル | 役割 |
| --- | --- |
| `schema/voxel_ir_v1.schema.json` | IR スキーマ（`ir_version` は `1.0`/`1.1`） |
| `expr.py` | ホワイトリスト AST の式評価（長さ 512・深さ 32・指数 ≤64・有限値のみ）、SplitMix32 |
| `backend_numpy.py` | **参照実装（正）**。`prepare`/`finalize` を C++ と共有 |
| `backend_cpp.py`, `native/vm.cpp` | オプション C++17/OpenMP（Windows は MSVC `cl /openmp`）。非対応は `CppUnsupported` |
| `custom_ops.py` | 静的登録の決定論 op（現在は `front_decal` のみ）。未登録 op の任意ロードは不可 |
| `export.py` | 既存 `vox_io`/Froxel/品質ゲートへの接続（座標: IR は Y-up・+Z 前 → vox_io は Z-up・-Y 前） |
| `ab.py`, `bench.py`, `dsl.py` | A/B 指標、NumPy/C++ ベンチ、IR 辞書ヘルパ |

## 安全・上限

`MAX_GRID_CELLS`（8M）・`MAX_NODES`（512）・`MAX_NODE_DEPTH`（16）・`MAX_ARRAY_COUNT`（64）・パラメータの `min`/`max`。
式は `eval`/`exec` を使わない。`custom_op` は `register_custom_op` で静的登録されたもののみ実行される。

## 既知の制約

- 非対応（NumPy のみ）: C++ は wedge/extrude/sweep、taper/bend/array/noise、複数 mirror。
- 繰り返し部品のマクロ/インスタンス化が無い（`dsl.py` ＋生成スクリプトで展開）。
- ボクセル単位のハッシュテクスチャ・数値場（有機形状）は表現しない。
- Linux/g++ ビルド経路は同じソースだが未検証。

## 他の研究との接続境界（実装・依存化はしない）

- R06（品質ゲート/評価）: `inspect --json` のパラメータ/ソケット/パレット、`build` の `summary.json`（SHA-256・体素数・fallback 理由・品質ゲート結果）、`--glb` の `.meta.json` を機械可読入力として使える。
- R11（探索/量産）: `params` の `type/min/max/explorable`、`seed`、決定論 SHA-256、`bench` の評価時間で探索可否と再現性を判断できる。
- いずれも `voxel_ir` が外部へ依存することはなく、無効化はディレクトリを使わないだけでよい（既存コードから import されていない）。

## ロールバック

`voxel_ir/`・`assets_ir/`・`tests/test_voxel_ir_*.py`・`scripts/r01_ab_compare.py`・`docs/research/r01-voxel-ir/` を削除し、`.gitignore` の `voxel_ir/_build/` と `THIRD_PARTY_LICENSES.md` の 2 行を戻せば完全に取り除ける。他ファイルへの変更はない。
