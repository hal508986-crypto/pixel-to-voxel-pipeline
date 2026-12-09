"""E5b-O（輪郭線の再設計・案 A）の計測ランナー。E5b-P のランナーと同じ走り方（9 シーン × 3 ゲート）に、輪郭の ABBA と対象数のスケーリングを足す。

使い方（プロジェクトルートで）:
  python scripts/run_envfx_e5bo_bench.py scenes                         # スケーリング用シーンを outputs/envfx/e5bo/scenes に作る
  python scripts/run_envfx_e5bo_bench.py gates [--only field60:23]      # 9 シーン × 3 ゲート（輪郭 ON = targets）
  python scripts/run_envfx_e5bo_bench.py abba --case field60 --ortho 23 --pair off,targets --blocks 10
  python scripts/run_envfx_e5bo_bench.py scale                          # 対象数 1/4/16/64（rigged / 静的 / 宝箱）の mask・filter の費用と draw call
  python scripts/run_envfx_e5bo_bench.py cpu                            # 純 CPU（FPS 上限 0 + スピン）と製品設定の cpu_active（輪郭 off / targets / legacy）

計測条件: iGPU（quarter_viewer.exe）、1280×720、VSync OFF、dGPU 推論なし。結果は outputs/envfx/e5bo/ に保存する。
"""

import argparse
import json
import sys
import time

import envfx_bench_stats as stats
import run_envfx_e5b0_bench as b0
import run_envfx_e5bp_bench as bp
from envfx_schema import ROOT

OUT = ROOT / "outputs/envfx/e5bo"
SCENES = OUT / "scenes"
b0.FIX = OUT / "meta"
bp.OUT = OUT / "main"

write_json = bp.write_json
SCALE_NS = (1, 4, 16, 64)
SCALE_KINDS = ("rigged", "static", "chest")
HERO = "outputs/ibuki_v2/glb/ibuki_v2.glb"
STATIC_PROPS = ("prop_mossy_boulder", "prop_stone_lantern", "prop_wood_fence", "prop_ruin_pillar")


def read_scene(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    return [l for l in lines if l.startswith("#")], [l for l in lines if l and not l.startswith("#")]


def center_of(case, ortho):
    target, _ = b0.camera_target(case, ortho)
    return target[0], target[2]


def make_scale_scene(kind, n):
    """field60（rigged / 静的）か combo（宝箱）の注視点に近い対象を n 個、outline=1 にしたシーン。ヒーロー本人（既存の outline=1）は外す。"""
    case = "combo" if kind == "chest" else "field60"
    ortho = 16 if kind == "chest" else 23
    head, body = read_scene(b0.SCENE_DIR / f"{b0.SCENE_FILES[case]}.scene")
    cx, cz = center_of(case, ortho)
    parts = [l.split() for l in body]
    for p in parts:
        p[6] = "0"  # 既存の outline を全部外す（対象の数を n に揃える）
    if kind == "rigged":
        side = 8
        for i in range(n):
            gx, gz = i % side, i // side
            parts.append([HERO, f"{cx + (gx - side / 2) * 1.6:.3f}", "0.000", f"{cz + (gz - side / 2) * 1.6:.3f}", "0.0", "1.000", "1", "0", "0.000"])
    else:
        words = ("chest_",) if kind == "chest" else STATIC_PROPS
        cand = [p for p in parts if any(w in p[0] for w in words)]
        cand.sort(key=lambda p: (float(p[1]) - cx) ** 2 + (float(p[3]) - cz) ** 2)
        if len(cand) < n:
            raise SystemExit(f"{kind}: 候補 {len(cand)} 個 < {n}")
        for p in cand[:n]:
            p[6] = "1"
    path = SCENES / f"{kind}_{n}.scene"
    SCENES.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join([*head, *(" ".join(p) for p in parts)]) + "\n", encoding="utf-8")
    return path, case, ortho


def scenes(args):
    for kind in SCALE_KINDS:
        for n in SCALE_NS:
            print(make_scale_scene(kind, n)[0])


def gates(args):
    """ゲート 1・2 は輪郭 ON（--bench-outline = targets）のベンチ、ゲート 3 は製品の対話ループ（既定の輪郭 = targets）。"""
    orig, orig_product = b0.one_run, bp.run_product

    def cooled(fn):  # iGPU が連続計測で熱・電力制限により遅くなる（E5b-O の計測で観測）ので、1 回ごとの前に冷ます
        def run(*a, **k):
            if args.cooldown:
                time.sleep(args.cooldown)
            return fn(*a, **k)
        return run

    b0.one_run = cooled(lambda *a, **k: orig(*a, outline=True, **k))
    bp.run_product = cooled(orig_product)
    if args.only:
        wanted = {tuple(o.split(":")) for o in args.only}
        bp.GATE_SCENES[:] = [(c, o) for c, o in bp.GATE_SCENES if (c, str(o)) in wanted]
    bp.OUT = OUT / args.dir
    bp.gates(argparse.Namespace(repeat=args.repeat, frames=args.frames, skip_bench=False, skip_product=args.skip_product,
                                bench_fence_pos="before"))


def abba(args):
    """輪郭モードの ABBA（A = pair の前、B = 後）。GPU p95 / frame p95 の差と、条件ごとの mask・filter の平均時間。"""
    case, ortho = args.case, args.ortho
    scene = SCENES / f"{args.scene}.scene" if args.scene else b0.SCENE_DIR / f"{b0.SCENE_FILES[case]}.scene"
    target, rule = b0.camera_target(case, ortho)
    tag = f"{args.tag or (args.scene or case)}_o{ortho}_{args.pair.replace(',', '_')}"
    result, rows = b0.run_viewer(scene, ortho, target, tag, OUT / "abba", envfx=False, inflight=3, warmup=args.warmup, frames=1,
                                 segment=args.segment, extra=("--bench-abba", args.blocks, "--bench-discard", args.discard,
                                                              "--bench-outline-ab", args.pair))
    entry = dict(case=case, ortho=ortho, scene=str(scene.name), pair=args.pair, blocks=args.blocks, segment_frames=args.segment,
                 target=target, draw_calls=result["draw_calls"],
                 measured_frames=sum(1 for r in rows if r["block"] >= 0),
                 duration_s=sum(float(r["frame_ms"]) for r in rows if r["block"] >= 0) / 1000.0,
                 abba_order=result["bench_config"]["abba_order"], max_inflight=result["bench_config"]["max_inflight"])
    for metric in ("gpu_ms", "frame_ms"):
        for stat in ("p95", "mean"):
            diffs = stats.block_pair_diffs(rows, metric, stat)
            entry[f"{metric}_{stat}"] = dict(t_ci=stats.t_ci(diffs), ci=stats.bootstrap_ci(diffs, seed=11), diffs=diffs)
    for col in ("pass_outline_mask_ms", "pass_outline_filter_ms", "pass_units_ms", "pass_post_ms", "pass_final_ms"):
        per = {}
        for r in rows:
            if int(r["keep"]) and float(r[col]) >= 0:
                per.setdefault(r["cond"], []).append(float(r[col]))
        entry[col] = {c: (sum(v) / len(v) if v else None) for c, v in per.items()}
    # 条件ごとの GPU p95（ブロック内の区間 p95 の平均）
    for cond in ("A", "B"):
        values = [float(r["gpu_ms"]) for r in rows if int(r["keep"]) and r["cond"] == cond and float(r["gpu_ms"]) >= 0]
        entry[f"gpu_p95_{cond}"] = stats.frame_stats(values)["p95"]
    b0.save_metadata(result)
    write_json(OUT / "abba" / f"{tag}.json", entry)
    t = entry["gpu_ms_p95"]["t_ci"]
    print(tag, "gpu p95 A/B", round(entry["gpu_p95_A"], 2), round(entry["gpu_p95_B"], 2), "diff t", [round(t["low"], 3), round(t["high"], 3)],
          "mask", entry["pass_outline_mask_ms"], "filter", entry["pass_outline_filter_ms"], flush=True)
    return entry


def scale(args):
    """対象数 n を 1/4/16/64 と振って、off / targets（ABBA）の差と mask・filter の draw call を記録する。
    legacy は費用が対象数にほとんど依らない（全インスタンスを描く）ので、--legacy-at で指定した kind:n だけ測る。"""
    scenes(args)
    legacy_at = set(args.legacy_at or [])
    for kind in args.kinds:
        for n in args.ns:
            _, case, ortho = make_scale_scene(kind, n)
            pairs = ["off,targets"] + (["off,legacy"] if f"{kind}:{n}" in legacy_at else [])
            for pair in pairs:
                abba(argparse.Namespace(case=case, ortho=ortho, scene=f"{kind}_{n}", tag=f"scale_{kind}_{n}", pair=pair,
                                        blocks=args.blocks if pair == "off,targets" else args.legacy_blocks,
                                        segment=args.segment, discard=60, warmup=120))


def cpu(args):
    """cpu_active を 2 条件（純 CPU = FPS 上限 0 + スピン待ち、製品設定）と、輪郭 off / targets / legacy で。"""
    out = []
    configs = (("pure", 0, "spin"), ("product", 60, "block"))
    for case, ortho in (("combo", 16), ("field60", 23)):
        for mode in ("off", "targets", "legacy"):
            for name, fps, wait in configs:
                label = f"{case}_o{ortho}_{name}_{mode}"
                info, rows, target, validity = bp.run_scene_valid(case, ortho, label, OUT / "cpu", inflight=2, fps=fps, frames=args.frames,
                                                                  fence_wait=wait, extra=("--outline-mode", mode))
                summary = bp.summarize_product(label, info, rows, fps, validity, case=case, ortho=ortho, outline_mode=mode, condition=name)
                summary["cpu_sections"] = {k: stats.frame_stats([float(r[f"cpu_{k}"]) for r in rows]) for k in stats.CPU_SECTIONS}
                out.append(summary)
                print(bp.line(summary), flush=True)
                write_json(OUT / "cpu" / "summary.json", out)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", help="検証用の quarter_viewer.exe")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("scenes"); p.set_defaults(func=scenes)
    p = sub.add_parser("gates"); p.set_defaults(func=gates)
    p.add_argument("--repeat", type=int, default=1); p.add_argument("--frames", type=int, default=3000)
    p.add_argument("--only", nargs="*"); p.add_argument("--skip-product", action="store_true")
    p.add_argument("--cooldown", type=float, default=0.0, help="各計測の前に待つ秒数（iGPU を冷ます）")
    p.add_argument("--dir", default="gates", help="出力先（outputs/envfx/e5bo/<dir>）")
    p = sub.add_parser("abba"); p.set_defaults(func=abba)
    p.add_argument("--case", default="field60"); p.add_argument("--ortho", type=int, default=23)
    p.add_argument("--scene"); p.add_argument("--tag"); p.add_argument("--pair", default="off,targets")
    p.add_argument("--blocks", type=int, default=10); p.add_argument("--segment", type=int, default=600)
    p.add_argument("--discard", type=int, default=60); p.add_argument("--warmup", type=int, default=120)
    p = sub.add_parser("scale"); p.set_defaults(func=scale)
    p.add_argument("--blocks", type=int, default=6); p.add_argument("--legacy-blocks", type=int, default=4)
    p.add_argument("--segment", type=int, default=400)
    p.add_argument("--kinds", nargs="*", default=list(SCALE_KINDS)); p.add_argument("--ns", nargs="*", type=int, default=list(SCALE_NS))
    p.add_argument("--legacy-at", nargs="*", help="legacy も測る kind:n（例 rigged:64）")
    p = sub.add_parser("cpu"); p.set_defaults(func=cpu); p.add_argument("--frames", type=int, default=1800)
    args = parser.parse_args()
    if args.exe:
        b0.VIEWER = args.exe
        bp.EXE["path"] = args.exe
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
