# 群衆描画プレイブック（R0〜R4 選定指針）

## 1. 描画方式 R0〜R4 の定義
- **R0 (Baseline Individual)**: P2 ベイク済み GLB そのまま（1 体 = 15 ボーンプリミティブ = 15 DC、メッシュ非共有）。
- **R1 (Shared Resources)**: 色非依存 `MeshCache` で形状共有（DC は 15×N のまま）。
- **R2 (Batched Merged)**: 1 キャラクターの 15 ボーンを 1 VBO/IBO（`aBoneIndex` 属性付き）へ統合＋Strategy B パレット（1 体 = 1 DC）。
- **R3 (GPU Instanced)**: 同一形状メッシュを 1 DC で一括インスタンス描画（`PersistentInstanceBuffer` 相当、インスタンス属性に `paletteRow` と `poseOffset`）。
- **R4 (Hybrid LOD + Culling + PoseCache)**: R3 にフラスタム＆距離カリング、LOD0/1/2 自動切替、アニメーション間引き＋PoseCache を統合。

## 2. スケール別推奨構成（実測根拠）
- **〜50 体（イベント・パーティ・小規模戦闘）**: `R2` または `R3`（LOD0 固定で十分、Draw Calls `<= 50`）。
- **100〜250 体（街・拠点）**: `R3` または `R4` + 形状プール 32〜64 種 + Strategy B パレット。
- **500〜1,000 体（大規模箱庭・戦場群衆）**: **`R4_HybridLOD` 必須**。1,000 体 Case C Dispersed 実測で Draw Calls `15,000 → 336`（64 アーキタイプ制限なら `<= 64`）、描画三角形数 `10.14M → 865,916 (-91.5%)`、CPU 平均 **`0.0478 ms`** を達成。
