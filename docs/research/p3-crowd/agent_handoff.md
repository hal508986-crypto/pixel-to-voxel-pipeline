# P3.1 / P3.2 後続エージェント向け引き継ぎ

## 正本と凍結物

- 元の研究ZIP、レポート、全P3技術文書は `docs/research/p3-crowd/baseline-p3-reports/` で凍結。
- ZIP SHA-256、開始commit/tree SHA、初期環境は `baseline-record.md`。
- 新しい実装は `research/p3_crowd/`、P3.1/P3.2分析は `docs/research/p3-crowd/`。
- 本家 `viewer/` は未変更。独立アプリから段階統合する。

## 重要な結果

- GPUビューワーをRTX 3070 / OpenGL 3.3 / raylib 5.5で実行。R0〜R4を同じ個体群・seed・位置・カメラ・解像度・アニメ位相・照明・VSync条件で比較した。
- 1,000体Case CのR3は153.0 FPS、R4（LOD + cull + PoseCache）は241.4 FPS。ただし表示数が1,000から632へ減る。描画性能と描画対象削減を分けて評価する。
- LOD単独では表示数を維持したままGPUキャラクターパス時間を下げたが、FPSが常に上がるわけではない。バッチ数・CPU発行費用も見る。
- 36のPython/C++合成fixtureを3空間・5フィールドでハッシュ比較。6正式プリセットは頂点属性、位置、三角形集合、BBoxが一致。
- 初回直接メッシュ比較で差分を発見。原因はC++ Greedy Mesherの矩形走査方向。Python正本と走査順を揃えた。
- GPUバッファ量はAPIへ要求したバイト数。GPU常駐VRAM計測値ではない。

## 再現コマンド

`research/p3_crowd/README.md` を参照。主な確認:

```powershell
cmake --build outputs/p3_crowd/build --config Release
ctest --test-dir outputs/p3_crowd/build -C Release --output-on-failure
node research/p3_crowd/tests/javascript/test_rng_1000.mjs
outputs/p3_crowd/build/Release/p3_crowd_viewer_dgpu.exe research/p3_crowd --benchmark
```

## 次に進める作業

1. OpenGLベンチを複数Windowsセッションで再測定し、run数と表示モード別の中央値・信頼区間を増やす。
2. 短時間だけ確保できるGLコンテキスト内でGPUバッファを個別解放・再生成する反復ストレス試験を追加する。プロセスworking setだけをGPUリーク判定に使わない。
3. GPUテクスチャ方式をアトラスのみ／個体別のみで別起動し、同時保持による計測バイアスを除いたメモリ比較を追加する。
4. 画面占有LOD、遅延生成、ワーカースレッド/フレーム予算制御は未比較。生成負荷と描画負荷を別ベンチにする。
5. 同一seed Case Bでインスタンスごとの色を自動キャプチャし、GPUアトラス行と個体色を画像比較する。
6. 本家ビューアーへ統合する場合、まず `PersistentInstanceBuffer` 等を生GL描画バックエンドと結び、raylibの状態キャッシュ・アニメ更新・イベント処理との境界を小さいPRに分けてレビューする。

## 制約

この研究は空グリッド上の描画です。地形、建築、VFX、UI、AI、戦闘、シーン遷移を含む実ゲームのFPSを示しません。100〜1,000体を測定済み。2,000/5,000体、遅延LOD生成、完全な本家ビューアー統合は未実施です。Pushしていません。
