"""探索 CLI。例: python -m research.r11_qd.qd.cli compare --category sword1h --budget 300 --seeds 42,137,2026 --out outputs/qd/sword1h"""
from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

from .algorithms import ALGORITHMS
from .compare import run_comparison, save_comparison, summarize
from .registry import CATEGORIES, build


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="qd", description="R11 Quality-Diversity 探索")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare", help="方式間の公平比較（同一生成器・予算・seed列・Archive）")
    c.add_argument("--category", required=True, choices=sorted(CATEGORIES))
    c.add_argument("--algorithms", default=",".join(ALGORITHMS))
    c.add_argument("--budget", type=int, default=300)
    c.add_argument("--seeds", default="42,137,2026,7,99")
    c.add_argument("--grid", default="10x10")
    c.add_argument("--batch-size", type=int, default=15)
    c.add_argument("--floor", type=float, default=0.20)
    c.add_argument("--out", required=True)
    x = sub.add_parser("export", help="Archive の Elite をレシピから再生成し、既存経路で GLB 出力＋Khronos 検証")
    x.add_argument("--category", required=True, choices=sorted(CATEGORIES))
    x.add_argument("--archive", default=None)
    x.add_argument("--out", required=True)
    x.add_argument("--limit", type=int, default=None)
    m = sub.add_parser("mount", help="片手剣 Elite を正式素体 Weapon_R へ装着して既存監査（全長の最短・最長を必ず含める）")
    m.add_argument("--archive", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--limit", type=int, default=8)
    k = sub.add_parser("catalog", help="比較ビューワー/カタログ HTML を生成（compare の出力ディレクトリから）")
    k.add_argument("--category", required=True, choices=sorted(CATEGORIES))
    k.add_argument("--run-dir", required=True)
    k.add_argument("--out", required=True)
    k.add_argument("--seed", type=int, default=42)
    x.add_argument("--selection", default=None, help="catalog で保存した selection.json を再出力する（--archive 不要）")
    a = ap.parse_args(argv)
    if a.cmd == "catalog":
        from .catalog import build_catalog
        gen, _, _ = build(a.category)
        print(build_catalog(a.category, Path(a.run_dir), gen(), Path(a.out), a.seed))
        return 0
    if a.cmd == "export" and a.selection:
        from .export import export_selection
        gen, _, _ = build(a.category)
        m = export_selection(Path(a.selection), gen(), Path(a.out))
        print(f"exported={m['exported']} all_gates_passed={m['all_gates_passed']}")
        return 0 if m["all_gates_passed"] else 2
    if a.cmd == "mount":
        from .export import regenerate
        from .mount import mount_and_audit
        gen, _, _ = build("sword1h")
        g = gen()
        els = sorted(json.loads(Path(a.archive).read_text(encoding="utf-8"))["elites"], key=lambda e: e["bd"][0])
        step = len(els) / max(1, a.limit)
        sel = {0, len(els) - 1} | {int(i * step) for i in range(a.limit)}
        rows = [mount_and_audit(regenerate(g, els[i]["recipe"], els[i]["content_hash"]), Path(a.out),
                                els[i]["asset_id"]) for i in sorted(sel)]
        Path(a.out).mkdir(parents=True, exist_ok=True)
        (Path(a.out) / "mount_manifest.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        for r in rows:
            print(r["name"], r["weapon_total_len_vox"], "PASS" if r["all_gates_passed"] else
                  "FAIL " + ",".join(k for k, v in r["audit_gates"].items() if not v))
        return 0
    if a.cmd == "export":
        if not a.archive:
            ap.error("--archive か --selection が必要です")
        from .export import export_archive
        gen, _, _ = build(a.category)
        m = export_archive(Path(a.archive), gen(), Path(a.out), a.limit)
        print(f"exported={m['exported']} all_gates_passed={m['all_gates_passed']}")
        return 0 if m["all_gates_passed"] else 2

    gen, ext, ev = build(a.category)
    seeds = [int(s) for s in a.seeds.split(",")]
    dims = tuple(int(x) for x in a.grid.split("x"))
    algos = [s for s in a.algorithms.split(",") if s]
    results = run_comparison(gen, ext, ev, algos, seeds, a.budget, dims, a.batch_size, a.floor)
    meta = {"category": a.category, "budget": a.budget, "seeds": seeds, "grid": list(dims), "floor": a.floor,
            "bd": list(ext().bd_names()), "bd_bounds": ext().bd_bounds(), "python": sys.version.split()[0],
            "platform": platform.platform()}
    save_comparison(results, Path(a.out), meta)
    for algo, row in summarize(results).items():
        print(f"{algo:12s} coverage={row['coverage']['mean']:.3f}±{row['coverage']['std']:.3f} "
              f"qd={row['qd_score']['mean']:.2f} meanfit={row['mean_elite_fitness']['mean']:.3f} "
              f"sil={row['elite_mean_silhouette_distance']['mean']:.3f} ms/eval={row['ms_per_eval']['mean']:.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
