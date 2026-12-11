# P3.1 回帰修正・C++実機統合研究レポート

## 1. 概要

添付 `character_creator_p3.zip` を変更前基準として凍結し、Windows 11 / MSVC / raylib 5.5 / OpenGL 3.3 環境で既存P3実装を再現・監査した。修正コードと検証アプリは `research/p3_crowd/` に分離し、本家 `viewer/`、正式素体、正式アニメーション定義、P1〜P3の凍結資料は変更していない。

開始時のGit commit/tree、ZIP SHA-256、作業前環境、変更前の再現結果は [baseline-record.md](baseline-record.md) に記録した。ZIP内の文書・manifest・knowledge index・主要CSVは [baseline-p3-reports/](baseline-p3-reports/) にコピーして保持している。

## 2. 修正内容

### 2.1 再生時間・Quaternion補間

- `Idle` / `Walk` / `Dash` はループ、`Jump` はワンショットとする `loop` 属性および `configs/animation_playback.json` サイドカーを追加した。既存GLB・アニメーションデータは変更していない。
- `AnimationPlaybackState` による再生状態、クリップ変更時の時刻リセット、非ループ終端保持、無効なクリップID・空キャッシュへの防御を追加した。
- `PoseCache` はループクリップのみ周回し、ワンショットは終端フレームを保持する。
- 正式GLBのLINEAR回転補間に合わせてShortest-path SLERPを使う。全キー時刻・隣接キー中間時刻・開始/終了を比較し、正式GLBから独立評価したFK/skin行列との最大絶対誤差は `3.7752e-7`（許容値 `2e-5`）。4モーション、3,776行列比較すべて合格。NLERPとの差分だけを独立した性能実験として測ることはしていない。

### 2.2 CPU/GPUメッシュ寿命の分離

`MeshCache` はLRU保持とweak registryを分け、キャッシュ件数・キャッシュ内CPU bytes・生存中CPUメッシュ・キャッシュ外から参照されるメッシュ・未参照生存数を別に取得できる。NPCが`shared_ptr`を保持したままキャッシュから追い出された場合も、生存CPU資産として集計する。GPUハンドルは描画アプリのGPU資源所有者が明示管理し、CPUキャッシュ寿命に結び付けない。GPUバイト数はOpenGLへ要求した割当サイズであり、物理VRAM常駐量とは区別する。

回帰テストには大量NPC、キャッシュ上限、追い出し後の参照、同一メッシュ再取得、LOD、配色行、外部参照保持、および6回のシーン生成/破棄を含めた。GPUドライバーのVRAM常駐量を取得する専用拡張は使用していないため、GPU側リークをプロセスworking setだけから判定していない。

### 2.3 Python/C++合成・メッシング一致

- 36合成fixtureについて、3座標空間・5データフィールドを正規化SHA-256で比較するgolden testを追加した。占有座標、ボーンID、素材ID、固定パレット値、AOバイアス/出力パレットを含む。
- 集計値一致だけに依存せず、Python生成とC++生成の6正式プリセットGLBを列挙順・三角形向きに依存しない多重集合として比較した。頂点位置、法線と頂点属性、三角形幾何、BBoxは全6体で一致した。
- 比較座標を `1e-4 m` 量子化した。70 vox/mで約0.007 voxelに相当し、float32/三角関数の丸めを許容しながら1 voxelの形状差を検出できる設定である。
- 初回比較では差が出た。原因はC++ Greedy Mesherの矩形走査順がPython正本と異なることだった。C++側を正本と同じ順にそろえ、修正前差分も `python_cpp_mesh_comparison_pre_fix.json` に残した。

### 2.4 Windows回帰と実機ビューワー

- Node.jsのWindows `file:` URL解決により付属JSテストが失敗する問題を `fileURLToPath` で修正し、凍結ZIPは変更していない。Python/JavaScript/C++のPCG32 1,000系列は一致した。
- 既存の `viewer/src/voxel_instancing.h` にある永続インスタンスバッファ、インスタンス属性、カメラフラスタムの設計を調査・再利用した。
- 独立raylibアプリでOpenGL 3.3コンテキスト、VAO/VBO/IBO、GLSL、GL_TEXTURE_BUFFERのボーン行列、パレットアトラス、インスタンスデータ、深度テスト、フラスタムカリング、タイマークエリ、明示的GPU解放を実装した。`samplerBuffer` / `GL_RGBA32F` は対象のOpenGL 3.3環境で利用できた。
- 頂点構造は36 byte stride。location 0 position float3 offset 0、1 normal float3 offset 12、2 UV float2 offset 24、3 joint uint8 offset 32、4 palette uint8 offset 33。整数IDは`glVertexAttribIPointer`。instance matrixは10〜13、metadataは14、instance divisorは1。詳細は [integration_guide.md](integration_guide.md)。
- GPU頂点シェーダーがスキニングを実行する。個体ごとのFKポーズと行列のGPU転送はCPU側で行う。

## 3. 検証結果

| 検証 | 結果 |
|---|---|
| CMake Release build | PASS、MSVC 19.44、x64 |
| CTest | PASS 2/2。`p3_runtime` と `p3_1_regressions` |
| Python P2.1回帰 | PASS 4/4 |
| JS PCG32 | PASS 1,000系列および再試行fixture |
| C++ PCG32 / Python・C++合成fixture | PASS。1,000乱数列、36合成fixture |
| 正式GLB FK/skin行列 | PASS 3,776比較、最大誤差 `3.7752e-7` |
| Python/C++正式メッシュ比較 | PASS 6/6 |
| Khronos glTF Validator | PASS 7 GLB、errors 0 / warnings 0 |
| OpenGLシェーダー | PASS。RTX 3070 / OpenGL 3.3で起動・描画・ベンチ完走 |

詳細データは `benchmarks/animation_glb_matrix_comparison.json`、`benchmarks/python_cpp_mesh_comparison.json`、`benchmarks/gltf_validation.json` を参照。

## 4. 互換性

正式 `voxel_base3h_ref`、16ボーン、正式4モーション、24モジュラー素材、256×1共通パレット、`vxbin_v1.0`、PCG32、revision管理、Paint/Overlay/Replace/Attachment、非互換装備ルール、タイトAABB Greedy Meshing、FeaturePreserving LODの契約を維持した。新しいループ指定はサイドカーに置いて従来のバイナリ形式を変えていない。

## 5. 未完了・境界

- 独立アプリで実機統合性を検証した段階であり、本家 `viewer/` への描画経路統合は未実施。raylib/rlgl状態管理との接続は次段階の小さな変更として扱う。
- CPUキャッシュ・シーン寿命の回帰は実施したが、GPUドライバーの常駐VRAM全量やすべてのドライバー上のリークを計測したものではない。
- Quaternion補間は正式GLBとの行列一致で検証した。NLERP対SLERPの個別時間/誤差比較表は作成していない。
- GPU描画はRTX 3070一台、OpenGL 3.3、Windows 11に限定される。

## 6. 再現

ビルド・テスト・起動コマンドは [research/p3_crowd/README.md](../../../research/p3_crowd/README.md)、コード単位の成果は [knowledge_index.json](knowledge_index.json)、再利用向け知見は [reusable_findings.md](reusable_findings.md) を参照。Pythonテスト依存は `research/p3_crowd/requirements-test.txt` に固定し、一時依存フォルダーから読み込める。
