# P3.1 / P3.2 モジュラーNPC群衆研究モジュール

添付 `character_creator_p3.zip` の比較基準を保ったまま、本家 checkout 内で独立ビルド・検証できる研究用モジュールです。元 ZIP のレポートは `docs/research/p3-crowd/baseline-p3-reports/` に凍結しています。実装ソースはこのディレクトリに置き、本家 `viewer/` の既存機能は変更していません。

## ビルドとテスト

Visual Studio 2022 / MSVC、CMake 3.20 以上、raylib 5.5 SDK が必要です。レポジトリ内の raylib SDK があれば CMake が検出します。

```powershell
cmake -S research/p3_crowd -B outputs/p3_crowd/build -A x64
cmake --build outputs/p3_crowd/build --config Release
ctest --test-dir outputs/p3_crowd/build -C Release --output-on-failure
node research/p3_crowd/tests/javascript/test_rng_1000.mjs
```

Python回帰テストはリポジトリの `.venv` で実行します。`jsonschema` が必要です。次の例は一時フォルダーへ入れ、Python環境自体には追加しません。

```powershell
$testDeps = Join-Path $env:TEMP 'p3_crowd_test_deps'
New-Item -ItemType Directory -Force $testDeps | Out-Null
.\.venv\Scripts\python.exe -m pip install --target $testDeps -r research/p3_crowd/requirements-test.txt
$env:PYTHONPATH = $testDeps
.\.venv\Scripts\python.exe -m unittest discover -s research/p3_crowd/tests/python -v
```

## 起動

```powershell
outputs/p3_crowd/build/Release/p3_crowd_viewer_dgpu.exe research/p3_crowd --count 100
```

CPUのみの生成・メッシング・ソフトウェアラスタライズ測定:

```powershell
outputs/p3_crowd/build/Release/p3_cpu_benchmark.exe research/p3_crowd
.\.venv\Scripts\python.exe research/p3_crowd/scripts/analyze_p3_benchmarks.py
```

GPUの再現可能な同条件ベンチマーク:

```powershell
outputs/p3_crowd/build/Release/p3_crowd_viewer_dgpu.exe research/p3_crowd --benchmark --benchmark-out docs/research/p3-crowd/benchmarks/p3_2_gpu_benchmark.csv
.\.venv\Scripts\python.exe research/p3_crowd/scripts/summarize_gpu_benchmark.py --input docs/research/p3-crowd/benchmarks/p3_2_gpu_benchmark.csv --out-dir docs/research/p3-crowd/benchmarks
```

ベンチマークは実際のraylibウィンドウとOpenGLコンテキストを作成します。コマンドライン引数なしの起動では、Case A/B/C/D、形状アーキタイプ上限、職業、R0〜R4、LOD、カリング、アニメーション更新方式、個体色、キャッシュ上限、選択を操作できます。操作一覧はビューワー内にも表示します。

## 成果物

- P3.1/P3.2報告、引き継ぎ、統合ガイド: `docs/research/p3-crowd/`
- GPU実機の生CSV、集計、グラフ、OpenGL環境記録: `docs/research/p3-crowd/benchmarks/`
- CPU生CSV・ソフトウェア描画プレビュー: `research/p3_crowd/benchmarks/raw/` と `research/p3_crowd/previews/`
- Release実行ファイル: `outputs/p3_crowd/build/Release/`（Git ignore対象）

GPUバッファ列はアプリケーションが要求したOpenGL割り当てサイズです。GPUの常駐物理メモリ量として扱わないでください。
