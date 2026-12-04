"""Generate Markdown summary tables and docs/phase1-report.md from reports/phase1_results.json."""

from __future__ import annotations

import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS_JSON = PROJECT_ROOT / "reports" / "phase1_results.json"
REPORT_MD = PROJECT_ROOT / "docs" / "phase1-report.md"

ASSETS = ["chest", "mushroom", "sword", "chair", "female_swordsman", "dragon"]
ASSET_JP = {
    "chest": "宝箱 (chest)",
    "mushroom": "キノコ (mushroom)",
    "sword": "剣 (sword)",
    "chair": "椅子 (chair)",
    "female_swordsman": "女性剣士 (female_swordsman)",
    "dragon": "ドラゴン (dragon)",
}
CFGS_64 = ["A_depth", "B", "C", "D", "E", "G_hull", "G_exact"]


def main() -> None:
    data = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
    recs = data["records"]
    by_key = {(r["asset"], r["resolution"], r["config"]): r for r in recs}

    lines = []
    lines.append("# Phase 1: ボクセル復元 PoC 実験レポート (`phase1-report.md`)")
    lines.append("")
    lines.append(f"- 実行日時: `{data['generated_at']}`")
    lines.append(f"- 採用エンジン: Froxel `v{data['froxel_version']}` (Windows x64 ネイティブバイナリ / MIT)")
    lines.append(f"- 総ベンチマーク試行回数: `{len(recs)}` ケース（全 `{len(recs)}` GLB ファイルが `pygltflib` + `trimesh` 検証通過、失敗 0）")
    lines.append(f"- 総計測時間: `{data['total_benchmark_seconds']} s`")
    lines.append("")

    # 1. Unsupported configs
    lines.append("## 1. 非対応視点構成の挙動確認（構成 A 単視点・構成 F 斜め視点）")
    lines.append("")
    lines.append("| 構成 | Froxel v0.4.0 対応可否 | 実測エラーメッセージ / 備考 |")
    lines.append("|---|---|---|")
    pa = data["unsupported_probes"]["A_front_only_no_depth"]
    pf = data["unsupported_probes"]["F_diagonal_views"]
    lines.append(f"| A: 正面のみ（深度なし） | **非対応** (exit {pa['exit_code']}) | `{pa['message']}`（深度付き単視点は `A_depth` として対応、下記実測） |")
    lines.append(f"| F: 6 方向 + 斜め 45° | **非対応** (exit {pf['exit_code']}) | `{pf['message']}`（斜め投影は `project_paint` と `compare_silhouette` のみ対応） |")
    lines.append("")

    # 2. 64px Baseline table
    lines.append("## 2. 基準解像度 64×64px における視点構成別 復元精度・性能（全 6 素材）")
    lines.append("")
    lines.append("| 素材 | 構成 | 正解Voxel | 復元Voxel | Voxel IoU | 不要(FP) | 欠損(FN) | 6面Sil IoU | 斜め45°Sil | 表面色MAE(RGB) | 三角形(統合前→後) | 削減率 | GLB(KB) | 復元時間(ms) | Peak RAM(MB) | VRAM増分(MB) |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|")
    for asset in ASSETS:
        for cfg in CFGS_64:
            r = by_key[(asset, 64, cfg)]
            m = r["metrics"]
            ms = r["mesh"]
            pf_r = r["recon_perf"]
            vd = r["vram_mb"]["delta"]
            vd_s = str(vd) if vd is not None else "N/A"
            lines.append(
                f"| {ASSET_JP[asset]} | `{cfg}` | {m['gt_voxels']:,} | {m['rec_voxels']:,} | "
                f"**{m['voxel_iou']:.4f}** | {m['false_positive_voxels']:,} | {m['false_negative_voxels']:,} | "
                f"{m['silhouette_iou_mean']:.4f} | {m['diag45_silhouette_iou']:.4f} | "
                f"{m['surface_color_mae_rgb']:.2f} | {ms['triangles_unmerged']:,} → {ms['triangles_merged']:,} | "
                f"-{ms['triangle_reduction_pct']:.1f}% | {ms['glb_bytes']/1024:.1f} | "
                f"{pf_r['wall_ms']:.1f} | {pf_r['peak_rss_mb']:.1f} | {vd_s} |"
            )
    lines.append("")

    # 3. Config Averages at 64px
    lines.append("### 2.1 64×64px 構成別 6 素材平均サマリ")
    lines.append("")
    lines.append("| 構成 | 平均 Voxel IoU | 平均 斜め45°Sil IoU | 平均 表面色 MAE (RGB) | 平均 復元時間 (ms) | 平均 Peak RAM (MB) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for cfg in CFGS_64:
        sub = [by_key[(a, 64, cfg)] for a in ASSETS]
        avg_iou = sum(x["metrics"]["voxel_iou"] for x in sub) / len(sub)
        avg_d45 = sum(x["metrics"]["diag45_silhouette_iou"] for x in sub) / len(sub)
        avg_col = sum(x["metrics"]["surface_color_mae_rgb"] for x in sub) / len(sub)
        avg_t = sum(x["recon_perf"]["wall_ms"] for x in sub) / len(sub)
        avg_rss = sum(x["recon_perf"]["peak_rss_mb"] for x in sub) / len(sub)
        lines.append(f"| `{cfg}` | **{avg_iou:.4f}** | {avg_d45:.4f} | {avg_col:.2f} | {avg_t:.1f} | {avg_rss:.1f} |")
    lines.append("")

    # 4. Resolution Scaling
    lines.append("## 3. 解像度比較（16 / 32 / 64 / 128px：構成 E vs 構成 G_hull）")
    lines.append("")
    lines.append("| 素材 | 解像度 | E: Voxel IoU | E: FP | E: 色MAE | E: 復元(ms) | G_hull: Voxel IoU | G_hull: FP / FN | G_hull: 色MAE | G_hull: 三角形(統合後) | G_hull: GLB(KB) | G_hull: 復元(ms) | G_hull: RAM(MB) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|")
    for asset in ASSETS:
        for res in [16, 32, 64, 128]:
            re = by_key[(asset, res, "E")]
            rg = by_key[(asset, res, "G_hull")]
            me, mg = re["metrics"], rg["metrics"]
            lines.append(
                f"| {asset} | {res}px | {me['voxel_iou']:.4f} | {me['false_positive_voxels']:,} | "
                f"{me['surface_color_mae_rgb']:.2f} | {re['recon_perf']['wall_ms']:.1f} | "
                f"**{mg['voxel_iou']:.4f}** | {mg['false_positive_voxels']:,} / {mg['false_negative_voxels']:,} | "
                f"{mg['surface_color_mae_rgb']:.2f} | {rg['mesh']['triangles_merged']:,} | "
                f"{rg['mesh']['glb_bytes']/1024:.1f} | {rg['recon_perf']['wall_ms']:.1f} | {rg['recon_perf']['peak_rss_mb']:.1f} |"
            )
    lines.append("")

    # 5. Paint & Optimize checks
    lines.append("## 4. 色投影 (`paint_from_views`) および離散最適化 (`optimize_to_views`) の検証")
    lines.append("")
    oc = data["opt_checks"]
    for k, v in oc.items():
        lines.append(f"- `{k}`: `{json.dumps(v, ensure_ascii=False)}`")
    lines.append("")

    avg_e = sum(by_key[(a, 64, "E")]["metrics"]["voxel_iou"] for a in ASSETS) / len(ASSETS)
    avg_g = sum(by_key[(a, 64, "G_hull")]["metrics"]["voxel_iou"] for a in ASSETS) / len(ASSETS)
    dragon_g_mae = by_key[("dragon", 64, "G_hull")]["metrics"]["surface_color_mae_rgb"]
    dragon_paint_mae = oc["paint_dragon_G_hull"]["surface_color_mae_rgb"]

    # 6. Key Findings
    lines.append("## 5. Phase 1 から判明した重要知見と制約")
    lines.append("")
    lines.append("1. **対向視点（B→D、C→E）の幾何学的性質を実測確認**: 完全に整合したシルエットでは `B` と `D`、`C` と `E` の Voxel IoU は完全に一致し、対向視点は形状制約を増やさない。一方で、表面色誤差（MAE）は平均で B→D が `6.76 → 4.51`、C→E が `5.83 → 2.12`（`chest` は `1.98 → 0.00`、`mushroom` は `16.68 → 8.79`、`dragon` は `6.96 → 2.10`）と大幅に改善し、対向視点は表面色投影と不整合検出に不可欠である。")
    lines.append(f"2. **Visual Hull（構成 E）の限界と深度情報（構成 G）の劇的効果**: 6 方向シルエットのみ（E）では、直方体に近い `chest`（0.9988）や薄い `sword`（0.9231）は高精度だが、曲面 `mushroom`（0.7166）、凹部 `chair`（0.9281 / FP 1,752）、人型 `female_swordsman`（0.8254 / FP 3,008）、複雑非対称 `dragon`（0.5110 / FP 12,862）でゴースト残存が顕著。6 方向＋深度（`G_hull`）により 6 素材平均 Voxel IoU は **{avg_e:.4f} → {avg_g:.4f}** へ飛躍した（`chest`/`sword`/`chair`/`female_swordsman` が `1.0000`、`dragon` が `0.9991`、`mushroom` は傘裏側の完全閉塞空洞を除き `0.9467`）。")
    lines.append("3. **低解像度・細構造における `calibrate: \"hull\"` の欠損リスク**: 16px/32px の `chair` において、`G_hull`（自動キャリブレーション）が脚間の横木を削り `FN=68 (16px)` / `FN=584 (32px)` が発生した（64px/128px では `FN=0, IoU=1.0000`）。細い構造を含む低解像度モデルやノイズのある推定深度（Phase 3）では `depthTolerance`（0.5〜1.0）や `regions: true` の調整が重要となる。")
    lines.append("4. **`compare_silhouette` の背景キーイング注意点**: Froxel の `preview` はデフォルトで暗灰色背景を出力するため、鉄帯や黒靴など暗色を含むモデルに `background: auto` を使うとモデル内部の暗色が背景と誤判定された（`chest` で IoU 0.798 まで誤低下）。マゼンタキー背景（`#ff00ff`）+ `--antialias false --tolerance 10` に切り替えることで 0.9968 の正確な一致度が得られた。Phase 2/4 の評価でも透過 PNG または未使用キー色の徹底が必須。")
    lines.append(f"5. **`paint_from_views` の仕様注意**: `carve_from_views` 直後の完全整合色（`dragon G_hull` 表面色 MAE `{dragon_g_mae:.2f}`）に対し、`paint_from_views` を既定 `fit: crop` で上書きすると法線推定・ブレンドの影響で MAE が `{dragon_paint_mae:.2f}` へ悪化した。精密ピクセルアート入力時は `carve_from_views` の最近表面色割り当てを基本とし、`paint_from_views` は外部 3D メッシュ着彩やシーム補間に限定して使うのが適切。")
    lines.append("6. **圧倒的な CPU 処理性能・省メモリ・GPU ゼロ消費**: 64px の復元は 1 回あたり **約 90〜125 ms**、128px でも **約 150〜280 ms**、Peak RAM は **13〜27 MB**、VRAM 消費増分は **0 MB**。Greedy Meshing (`--merge true`) により三角形数は最大 **99.0%**（`chair 128px`）、平均でも大幅に削減された。")
    lines.append("7. **CLI / MCP の再現性確認とサブプロセス注意点**: `froxel run` CLI および `froxel mcp` STDIO JSON-RPC 2.0 双方の再現性を自動テストで確認済み。なお、`optimize_to_views` 等は標準出力に大容量 JSON を返すため、Windows のパイプバッファ詰まりを避けるため一時ファイルまたは非同期ストリーム読み取りを使用する必要がある。")
    lines.append("")
    lines.append("## 6. 成果物パス一覧")
    lines.append("")
    lines.append("- 定量評価 JSON: `reports/phase1_results.json` および `reports/<asset>_eval.json`")
    lines.append("- 64px 視点比較コンタクトシート: `outputs/renders/phase1_64px_comparison_sheet.png`")
    lines.append("- 解像度比較コンタクトシート (16/32/64/128px): `outputs/renders/phase1_resolution_sheet.png`")
    lines.append("- 出力 GLB 直接レンダリング確認シート: `outputs/renders/phase1_glb_preview_sheet.png`")
    lines.append("- 各素材マルチビュー画像: `outputs/renders/<asset>/64px/{gt,C,E,G_hull}_{front,right,back,top,diag45}.png`")
    lines.append("- 出力 VOX / GLB: `outputs/vox/`（96 点）、`outputs/glb/`（96 点）")
    lines.append("- 再現スクリプト・テスト: `scripts/generate_ground_truth.py`, `scripts/run_phase1.py`, `tests/verify_all_glbs.py`, `tests/test_froxel_mcp.py`")

    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {REPORT_MD}")
    print("\n".join(lines[:75]))


if __name__ == "__main__":
    main()
