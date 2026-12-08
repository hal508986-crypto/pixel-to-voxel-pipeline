"""P4 Part 2: 30×30 平原 / 60×60 洞窟 / ジオラマの 2GPU ベンチマークとレビュー画像を作る。

import しても副作用はない（write_scene_spec / benchmark_cases はテストからも使う）。
  .venv/Scripts/python.exe scripts/run_p4_benchmarks_and_visuals.py [--skip-bench] [--skip-visuals]
"""

import argparse
import datetime
import json
import math
from pathlib import Path
import platform
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / "outputs/sprites/p4_review"
CAPTURES = REVIEW / "part2_captures"
VIEWERS = {
    "intel": ROOT / "viewer/build/hd2d_scene_viewer.exe",
    "rtx": ROOT / "viewer/build/hd2d_scene_viewer_dgpu.exe",
}
GPU_NAMES = {"intel": "Intel UHD Graphics 630", "rtx": "NVIDIA GeForce RTX 3070"}
PPM = 41.625
ATLASES = {
    "swordswoman": ["Idle", "Walk", "IaiSlash", "Ready", "FlameSlash"],
    "spearman": ["Idle", "Walk", "SpearGuard", "SpearThrust"],
    "slime": ["Idle", "Hop", "Tackle", "Spit"],
}
BLOCKING_TILES = ("water", "river", "lava", "chasm", "pool", "lily", "stairs")
EXCLUDED_MODELS = ("ibuki", "hilde")  # 洞窟 .scene に含まれる配置済みキャラ（地形ではない）
VFX_COLORS = [[0.21, 0.83, 1.0], [1.0, 0.36, 0.86], [1.0, 0.78, 0.30]]
WARMUP_FRAMES = 30
BENCHMARK_FRAMES = 150


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=1) + "\n", encoding="utf-8")


_BOUNDS = {}


def glb_bounds(path):
    """GLB の POSITION accessor から (min, max) を読む（正規化済み GLB はノード変換なし）。"""
    path = Path(path)
    if path not in _BOUNDS:
        data = path.read_bytes()
        length = struct.unpack("<I", data[12:16])[0]
        gltf = json.loads(data[20:20 + length])
        low, high = [math.inf] * 3, [-math.inf] * 3
        for mesh in gltf["meshes"]:
            for primitive in mesh["primitives"]:
                accessor = gltf["accessors"][primitive["attributes"]["POSITION"]]
                low = [min(a, b) for a, b in zip(low, accessor["min"])]
                high = [max(a, b) for a, b in zip(high, accessor["max"])]
        _BOUNDS[path] = (low, high)
    return _BOUNDS[path]


def field_instances():
    return [dict(model=item["model"], pos=item["pos"], rot_y=item.get("rot_y", 0), scale=item.get("scale", 1))
            for item in read_json(ROOT / "outputs/srpg_field_30x30/scene_cpp.json")["instances"]]


def cave_instances():
    instances = []
    for line in (ROOT / "outputs/drpg_cave_60x60/drpg_cave_60x60.scene").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        model, x, y, z, yaw, scale = line.split()[:6]
        instances.append(dict(model=model, pos=[float(x), float(y), float(z)], rot_y=float(yaw), scale=float(scale)))
    return instances


def ground_map(instances):
    """セルごとの地面高さと歩行可否を、タイル上面とプロップの占有から求める。"""
    tops, top_model, blocked = {}, {}, set()
    for item in instances:
        low, high = glb_bounds(ROOT / item["model"])
        x, y, z = item["pos"]
        scale = item["scale"]
        cell = (round(x), round(z))
        if low[1] < -0.25:  # 地形スラブ（上面が配置高さ）
            top = y + high[1] * scale
            if top >= tops.get(cell, -math.inf):
                tops[cell], top_model[cell] = top, item["model"]
        else:  # プロップ: 占有する全セルを塞ぐ
            reach = max(abs(low[0]), abs(high[0]), abs(low[2]), abs(high[2])) * scale
            for gx in range(math.floor(x - reach + 0.5), math.floor(x + reach + 0.5) + 1):
                for gz in range(math.floor(z - reach + 0.5), math.floor(z + reach + 0.5) + 1):
                    if abs(gx - x) < reach + 0.5 and abs(gz - z) < reach + 0.5:
                        blocked.add((gx, gz))
    walkable = {cell for cell, model in top_model.items()
                if cell not in blocked and not any(word in model for word in BLOCKING_TILES)}
    return tops, walkable


def scene_layout(scene):
    if scene == "field":
        instances = field_instances()
        tops, walkable = ground_map(instances)
        center = (14.5, 14.5)
        focus = min(walkable, key=lambda c: ((c[0] - center[0]) ** 2 + (c[1] - center[1]) ** 2, c))
        extra = dict(camera_yaw=45, sun=[-0.62, 0.72, 0.31], points=[])
    else:
        instances = cave_instances()
        party = next(item for item in instances if "ibuki" in item["model"])
        instances = [item for item in instances if not any(word in item["model"] for word in EXCLUDED_MODELS)]
        tops, walkable = ground_map(instances)
        px, _, pz = party["pos"]
        focus = min(walkable, key=lambda c: ((c[0] - px) ** 2 + (c[1] - pz) ** 2, c))
        lights = [item for item in instances if "brazier" in item["model"] or "torch" in item["model"]]
        lights.sort(key=lambda item: ((item["pos"][0] - focus[0]) ** 2 + (item["pos"][2] - focus[1]) ** 2,
                                      item["pos"][0], item["pos"][2]))
        points = []
        for i, item in enumerate(lights[:4]):  # hd2d_lighting.glsl の点光源上限は 4
            high = glb_bounds(ROOT / item["model"])[1][1] * item["scale"]
            x, y, z = item["pos"]
            points.append(dict(pos=[x, y + high + 0.05, z], color=[1.0, 0.56, 0.22], radius=3.6, power=0.85,
                               flicker=True, phase=round(0.37 * i, 3)))
        extra = dict(camera_yaw=0, sun=[-0.45, 0.80, 0.40], sun_color=[0.50, 0.55, 0.78],
                     clear_color=[0.030, 0.025, 0.050], points=points)
    return instances, tops, walkable, focus, extra


def write_scene_spec(folder, scene, bodies, *, walker=None, vfx=True):
    """30×30 平原（field）/ 60×60 洞窟（cave）の P4 用 scene spec を書いてパスを返す。"""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    instances, tops, walkable, focus, extra = scene_layout(scene)
    fx, fz = focus
    ground = tops[focus]
    ordered = sorted(walkable, key=lambda c: ((c[0] - fx) ** 2 + (c[1] - fz) ** 2, c))
    if bodies <= 25:  # 少人数は 2m 間隔で散らして重なりを避ける
        ordered = [c for c in ordered if (c[0] - fx) % 2 == 0 and (c[1] - fz) % 2 == 0] + ordered
    cells = list(dict.fromkeys(ordered))[:bodies]
    if len(cells) < bodies:
        raise ValueError(f"{scene}: walkable cells are insufficient for {bodies} bodies")
    names = list(ATLASES)
    actors = []
    for i, (gx, gz) in enumerate(cells):
        name = names[i % 3]
        clips = ATLASES[name]
        y = tops[(gx, gz)]
        actors.append(dict(manifest=f"outputs/sprites_relight/{name}/manifest.json", pos=[gx, y, gz], id=i + 1,
                           yaw=45 * ((i * 3) % 8), clip=clips[(i // 3) % len(clips)], time_sec=0,
                           phase=round((i * 0.173) % 1.5, 3), animate=True, ground_y=y,
                           contact_radius=0.50 if name == "slime" else 0.40))
    if walker:
        actors = [walker(fx, ground, fz)]
    rings = []
    if vfx:
        spacing = 1.5 if scene == "field" else 1.0  # 洞窟は床の範囲に収める
        for row in range(9):
            for col in range(9):
                x, z = fx + (col - 4) * spacing, fz + (row - 4) * spacing
                y = tops.get((round(x), round(z)), ground)
                rings.append(dict(pos=[x, y + 0.35, z], radius=0.46, color=VFX_COLORS[(row + col) % 3],
                                  alpha=0.78, animate=True, phase=round(((row * 9 + col) * 0.113) % 1, 3)))
    spec = dict(asset_root=ROOT.as_posix(), width=640, height=360, pixels_per_meter=PPM,
                camera_elevation=30, target=[fx, ground + 0.9, fz], instances=instances, actors=actors,
                rings=rings, dof_focus_band_m=2.5, dof_coc_px_per_m=1.5, dof_max_coc_px=4.0, **extra)
    path = folder / f"{scene}_{bodies}{'_walker' if walker else ''}.json"
    write_json(path, spec)
    return path


def benchmark_cases():
    """(scene, bodies, render_mode, shadow_mode, resolution_mode, dof) の一覧。"""
    cases = []
    for bodies in (1, 10, 100):
        for render, shadow in (("3d", "proxy"), ("sprite", "contact"), ("sprite", "proxy")):
            cases.append(("field", bodies, render, shadow, "mixed_res", True))
        for render, shadow in (("3d", "proxy"), ("sprite", "contact")):
            cases.append(("cave", bodies, render, shadow, "mixed_res", True))
    for resolution in ("mixed_res", "full_lowres"):
        for dof in (False, True):
            cases.append(("diorama", 3, "sprite", "contact", resolution, dof))
    return cases


def diorama_specs():
    folder = CAPTURES / "diorama"
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "scripts/build_p4_depth_diorama.py", "--out", str(folder), "--specs-only"],
                   cwd=ROOT, check=True)
    return folder


def run_viewer(gpu, spec, out, *flags):
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [str(VIEWERS[gpu]), "--scene-spec", str(spec), "--out", str(out), *map(str, flags)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"viewer failed: {' '.join(command)}\n{result.stderr}")
    return read_json(out.with_suffix(".json"))


def case_flags(render, shadow, resolution, dof, ui=True):
    return ["--resolution-mode", resolution, "--render-mode", render, "--shadow-mode", shadow,
            "--dof", int(dof), "--ui", int(ui), "--vsync", 0]


def run_benchmarks():
    folder = CAPTURES / "bench"
    specs = {}
    diorama = diorama_specs()
    rows = []
    for gpu in ("rtx", "intel"):
        for case in benchmark_cases():
            scene, bodies, render, shadow, resolution, dof = case
            if scene == "diorama":
                spec = diorama / "overlap.json"
            else:
                spec = specs.setdefault((scene, bodies), write_scene_spec(folder / "specs", scene, bodies))
            tag = f"{gpu}_{scene}_{bodies}_{render}_{shadow}_{resolution}_{'dof' if dof else 'nodof'}"
            log = run_viewer(gpu, spec, folder / f"{tag}.png", *case_flags(render, shadow, resolution, dof),
                             "--warmup-frames", WARMUP_FRAMES, "--benchmark-frames", BENCHMARK_FRAMES)
            bench = log["benchmark"]
            row = dict(gpu=gpu, gpu_label=GPU_NAMES[gpu], scene=scene, bodies=bodies, render_mode=render,
                       shadow_mode=shadow, resolution_mode=resolution, dof=dof, gpu_info=log["gpu_info"],
                       os=f"{log['os']} ({platform.platform()})", vsync=log["vsync"],
                       vsync_reported=log["vsync_reported"], presentation=log["presentation"],
                       warmup_frames=bench["warmup_frames"], benchmark_frames=bench["benchmark_frames"],
                       avg_ms=bench["avg_ms"], p50_ms=bench["p50_ms"], p95_ms=bench["p95_ms"],
                       p99_ms=bench["p99_ms"], max_ms=bench["max_ms"], fps_avg=bench["fps_avg"],
                       fps_1pct_low=bench["fps_1pct_low"], gpu_time_avg_ms=bench["gpu_time_avg_ms"],
                       gpu_time_p95_ms=bench["gpu_time_p95_ms"], gpu_time_p99_ms=bench["gpu_time_p99_ms"],
                       draw_calls=log["draw_calls"], atlas_vram_mib=log["atlas_vram_mib"],
                       scene_vram_estimate_mib=log["scene_vram_estimate_mib"],
                       vram_breakdown_mib=log["vram_breakdown_mib"], vfx_count=log["vfx_count"],
                       point_lights=log["point_lights"], terrain_instances=log["terrain_instances"],
                       render_size=[log["render_width"], log["render_height"]], prepare_ms=log["prepare_ms"],
                       meets_60fps_p95=bench["p95_ms"] <= 1000 / 60, frame_ms=bench["frame_ms"],
                       gpu_ms=bench["gpu_ms"])
            rows.append(row)
            print(f"{tag}: avg {row['avg_ms']:.2f} p95 {row['p95_ms']:.2f} gpu {row['gpu_time_avg_ms']:.2f} "
                  f"draws {row['draw_calls']['total_draws']}", flush=True)
    report = dict(generated=datetime.datetime.now().isoformat(timespec="seconds"),
                  resolution=[1280, 720], warmup_frames=WARMUP_FRAMES, benchmark_frames=BENCHMARK_FRAMES,
                  dt_sec=1 / 60, method=("offscreen FBO, VSync OFF (wglSwapIntervalEXT(0)), glFinish per frame; "
                                          "CPU wall time includes GPU completion; GPU time via GL_TIME_ELAPSED"),
                  runs=rows)
    write_json(REVIEW / "p4_benchmark.json", report)
    write_markdown(report)
    return report


def fmt(value, digits=2):
    return f"{value:.{digits}f}"


def write_markdown(report):
    rows = report["runs"]

    def find(gpu, scene, bodies, render, shadow, resolution="mixed_res", dof=True):
        return next(r for r in rows if (r["gpu"], r["scene"], r["bodies"], r["render_mode"], r["shadow_mode"],
                                        r["resolution_mode"], r["dof"]) == (gpu, scene, bodies, render, shadow,
                                                                             resolution, dof))

    lines = ["# P4 Part 2 ベンチマーク（30×30 平原 / 60×60 洞窟 / ジオラマ）", "",
             f"- 生成: {report['generated']}　出力 1280×720、VSync OFF（`wglSwapIntervalEXT(0)`、実測値は各行 `vsync_reported`）",
             f"- warmup {report['warmup_frames']} フレーム → 計測 {report['benchmark_frames']} フレーム、"
             "毎フレーム dt=1/60 秒でアニメーション（12fps 量子化）と VFX を進める",
             "- 計測方式: オフスクリーン FBO に描画し毎フレーム `glFinish`。CPU 時間は GPU 完了までを含む"
             "（CPU と GPU の重なりがない保守的な値）。GPU 時間は `GL_TIME_ELAPSED`。表示（Present）は含まない。",
             "- 全ケース: 9×9=81 個のアニメーション半透明 VFX（depth test ON / write OFF、1 draw）、太陽シャドウマップ、"
             "DoF ON、UI ON。洞窟は揺らぐ点光源 4 灯。", ""]
    for scene, title, modes in (("field", "30×30 平原", (("3d", "proxy"), ("sprite", "contact"), ("sprite", "proxy"))),
                                ("cave", "60×60 洞窟", (("3d", "proxy"), ("sprite", "contact")))):
        lines += [f"## {title}", "",
                  "| GPU | 体数 | 方式 | avg ms | p95 ms | p99 ms | 1% low fps | GPU avg ms | GPU p95 ms | "
                  "地形 draws | キャラ draws | 影 draws | VFX draws | 合計 draws | atlas MiB | 推定 VRAM MiB | 60fps(p95) |",
                  "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for gpu in ("rtx", "intel"):
            for bodies in (1, 10, 100):
                for render, shadow in modes:
                    r = find(gpu, scene, bodies, render, shadow)
                    d = r["draw_calls"]
                    label = "3D GLB（実影）" if render == "3d" else f"sprite（{shadow}）"
                    lines.append(f"| {GPU_NAMES[gpu]} | {bodies} | {label} | {fmt(r['avg_ms'])} | {fmt(r['p95_ms'])} | "
                                 f"{fmt(r['p99_ms'])} | {fmt(r['fps_1pct_low'], 1)} | {fmt(r['gpu_time_avg_ms'])} | "
                                 f"{fmt(r['gpu_time_p95_ms'])} | {d['terrain_draws']} | {d['character_draws']} | "
                                 f"{d['shadow_draws']} | {d['vfx_draws']} | {d['total_draws']} | "
                                 f"{fmt(r['atlas_vram_mib'], 1)} | {fmt(r['scene_vram_estimate_mib'], 1)} | "
                                 f"{'OK' if r['meets_60fps_p95'] else 'NG'} |")
        lines.append("")
    lines += ["## ジオラマ: 解像度モード × DoF（3 体、sprite + contact）", "",
              "| GPU | 解像度 | DoF | avg ms | p95 ms | GPU avg ms | 描画解像度 | post draws |",
              "|---|---|---|---|---|---|---|---|"]
    for gpu in ("rtx", "intel"):
        for resolution in ("mixed_res", "full_lowres"):
            for dof in (False, True):
                r = find(gpu, "diorama", 3, "sprite", "contact", resolution, dof)
                lines.append(f"| {GPU_NAMES[gpu]} | {resolution} | {'ON' if dof else 'OFF'} | {fmt(r['avg_ms'])} | "
                             f"{fmt(r['p95_ms'])} | {fmt(r['gpu_time_avg_ms'])} | {r['render_size'][0]}×{r['render_size'][1]} | "
                             f"{r['draw_calls']['post_draws']} |")
    lines += ["", "## 読み方と率直なトレードオフ", ""]
    lines += analysis(find)
    (REVIEW / "p4_benchmark.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def analysis(find):
    out = []
    for gpu in ("rtx", "intel"):
        for scene in ("field", "cave"):
            three, sprite = find(gpu, scene, 100, "3d", "proxy"), find(gpu, scene, 100, "sprite", "contact")
            out.append(f"- {GPU_NAMES[gpu]} / {scene} / 100 体: 3D {fmt(three['avg_ms'])} ms（GPU {fmt(three['gpu_time_avg_ms'])}）"
                       f" vs sprite(contact) {fmt(sprite['avg_ms'])} ms（GPU {fmt(sprite['gpu_time_avg_ms'])}）。"
                       f"キャラ draw は {three['draw_calls']['character_draws']} → {sprite['draw_calls']['character_draws']}、"
                       f"atlas VRAM は 0 → {fmt(sprite['atlas_vram_mib'], 1)} MiB。")
    for gpu in ("rtx", "intel"):
        proxy, contact = find(gpu, "field", 100, "sprite", "proxy"), find(gpu, "field", 100, "sprite", "contact")
        out.append(f"- {GPU_NAMES[gpu]} / field / 100 体の proxy 影: {fmt(proxy['avg_ms'])} ms・影 draws "
                   f"{proxy['draw_calls']['shadow_draws']}（contact は {fmt(contact['avg_ms'])} ms・影 draws "
                   f"{contact['draw_calls']['shadow_draws']}）。proxy は GLB を毎フレーム CPU でポーズし太陽深度へ描くため、"
                   "スプライト化の利点の多くを打ち消す。")
    for gpu in ("rtx", "intel"):
        ok = [f"{scene}/{bodies}体/{'3D' if render == '3d' else 'sprite-' + shadow}"
              for scene, modes in (("field", (("3d", "proxy"), ("sprite", "contact"), ("sprite", "proxy"))),
                                   ("cave", (("3d", "proxy"), ("sprite", "contact"))))
              for bodies in (1, 10, 100) for render, shadow in modes
              if find(gpu, scene, bodies, render, shadow)["meets_60fps_p95"]]
        out.append(f"- {GPU_NAMES[gpu]} で 60fps（p95 ≤ 16.67ms）を満たしたケース: {len(ok)}/15 — " + "、".join(ok))
        off = find(gpu, "diorama", 3, "sprite", "contact", "mixed_res", False)
        on = find(gpu, "diorama", 3, "sprite", "contact", "mixed_res", True)
        low = find(gpu, "diorama", 3, "sprite", "contact", "full_lowres", True)
        out.append(f"- {GPU_NAMES[gpu]} の DoF コスト（ジオラマ GPU 時間）: mixed_res {fmt(off['gpu_time_avg_ms'])} → "
                   f"{fmt(on['gpu_time_avg_ms'])} ms、full_lowres(640×360) で DoF ON は {fmt(low['gpu_time_avg_ms'])} ms。"
                   "24 タップ gather を描画解像度で掛けるため、低解像度描画ほど安い。")
    out += ["- Intel UHD 630 では体数 1 でも 12〜15ms かかり、主因は 1280×720 のフィル（地形の全画面ライティング・"
            "シャドウ PCF・DoF 24 タップ）で、キャラ方式の差はほぼ出ない。体数 100 で初めて方式差が支配的になる。",
            "- スプライトの利点は主に「キャラ draw 数と頂点/スキニング負荷が体数に比例しない」点。一方でスプライトは"
            "1 画素ごとに深度復元・法線ライティングを行うフラグメント負荷と、3 キャラ分のアトラス（色・法線・深度の 3 面）"
            "を常駐させる VRAM を払う。3D GLB 側は GLB が小さく VRAM はほぼ地形と FBO だけ。",
            "- 【注意】GPU 時間はフレーム全体を GL_TIME_ELAPSED で囲んでいるため、CPU のコマンド発行待ちで GPU が"
            "遊んでいる時間も含む。3D 100 体（約 2,700 draw）の RTX「GPU 9ms」はシェーダ/フィルではなく発行律速と読むべき。"
            "フィル主因の説明は draw 数の少ないケース（Intel・1 体など）にだけ当てはまる。",
            "- 【注意】3D 比較対象は最適化していない素朴な実装: 1 体あたり約 13 の未結合メッシュ（100 体で 1,339 draw）、"
            "毎フレーム CPU で sampleTime によるポーズ、instanced skinning なし。メッシュ結合だけでも 3D のキャラ draw は"
            "1 体数回まで減る。100 体での約 10 倍の差はこの素朴な基準に対する上限値で、エンジン同士の公平な比較ではない。",
            "- 【注意】sprite(contact) の推定 VRAM には、接地影の足元高さ前計算のためだけに読み込んだキャラ GLB が含まれる"
            "（出荷用スプライトビルドでは不要）。",
            "- Intel の DoF は描画画素数に比例しない（640×360 でも約 3ms、1280×720 で約 5.3ms 増）。原因は未調査で、"
            "測定値をそのまま記す。",
            "- 地形は両方式とも同じ instanced 描画（モデル×メッシュごとに 1 draw）なので、地形コストは公平に同じ。",
            "- 計測はオフスクリーン・`glFinish` 同期のため実ゲームの表示込みフレーム時間とは異なる。ノート PC の電源・温度状態の"
            "影響も受ける。数値は同一条件の相対比較として読むこと。"]
    return out


# ---------------------------------------------------------------------------
# レビュー画像
# ---------------------------------------------------------------------------

def load(path):
    from PIL import Image
    with Image.open(path) as image:
        return image.convert("RGB")


def labeled_grid(panels, columns, destination, title, label_height=26, margin=10):
    from PIL import Image, ImageDraw
    width, height = panels[0][1].size
    rows = math.ceil(len(panels) / columns)
    canvas = Image.new("RGB", (columns * (width + margin) + margin,
                               40 + rows * (height + label_height + margin)), (16, 19, 29))
    draw = ImageDraw.Draw(canvas)
    draw.text((margin, 12), title, fill=(233, 235, 245))
    for i, (label, image) in enumerate(panels):
        x = margin + (i % columns) * (width + margin)
        y = 40 + (i // columns) * (height + label_height + margin)
        draw.text((x, y + 6), label, fill=(158, 225, 240))
        canvas.paste(image, (x, y + label_height))
    canvas.save(destination)


def res_and_dof_visual(gpu, diorama):
    from PIL import Image
    folder = CAPTURES / "res_dof"
    spec = diorama / "front.json"
    variants = [("mixed_res  DoF OFF", "mixed_res", 0, 0), ("mixed_res  DoF ON", "mixed_res", 1, 0),
                ("full_lowres 640x360 -> 2x  DoF OFF", "full_lowres", 0, 0),
                ("full_lowres DoF ON + sharp 1280x720 UI", "full_lowres", 1, 1)]
    images = []
    for i, (label, resolution, dof, ui) in enumerate(variants):
        path = folder / f"res_dof_{i}.png"
        log = run_viewer(gpu, spec, path, "--resolution-mode", resolution, "--dof", dof, "--ui", ui)
        images.append((label, load(path)))
    # 最初のキャラのアンカー（足元）を基準に、全身と周囲の背景が入る範囲を切り出す
    ax, ay = log["actors"][0]["anchor_screen"]
    sprite_box = (int(ax) - 80, int(ay) - 150, int(ax) + 80, int(ay) - 30)
    panels = [(label, image) for label, image in images]
    # 拡大クロップ: スプライト輪郭（DoF 下）と UI の 1px 線
    ui_box = (0, 0, 320, 60)
    crops = []
    for label, image in images:
        crops.append((label + "  [sprite 4x]", image.crop(sprite_box).resize((640, 480), Image.Resampling.NEAREST)))
    crops.append(("full_lowres + UI  [UI 2x: 1px strokes]", images[3][1].crop(ui_box).resize((640, 120), Image.Resampling.NEAREST)))
    crops.append(("full_lowres no UI  [same region 2x]", images[2][1].crop(ui_box).resize((640, 120), Image.Resampling.NEAREST)))
    labeled_grid(panels, 2, folder / "_panels.png", f"P4-S04 resolution x DoF A/B ({GPU_NAMES[gpu]}, 1280x720)")
    labeled_grid(crops[:4], 4, folder / "_crops.png", "Zoomed sprite edges under DoF (nearest 4x)")
    labeled_grid(crops[4:], 2, folder / "_ui.png", "UI crispness: drawn after the 2x upscale")
    top, middle, bottom = load(folder / "_panels.png"), load(folder / "_crops.png"), load(folder / "_ui.png")
    width = max(top.width, middle.width, bottom.width)
    sheet = Image.new("RGB", (width, top.height + middle.height + bottom.height), (16, 19, 29))
    sheet.paste(top, (0, 0))
    sheet.paste(middle, (0, top.height))
    sheet.paste(bottom, (0, top.height + middle.height))
    sheet.save(REVIEW / "p4_res_and_dof_ab.png")


def scene_ab_visual(gpu, scene, destination, title):
    folder = CAPTURES / scene
    spec = write_scene_spec(folder, scene, 10)
    sprite = folder / f"{scene}_sprite.png"
    direct = folder / f"{scene}_3d.png"
    flags = ["--resolution-mode", "mixed_res", "--dof", 1, "--ui", 1, "--anim-time", 0.75]
    run_viewer(gpu, spec, sprite, *flags, "--render-mode", "sprite", "--shadow-mode", "contact")
    run_viewer(gpu, spec, direct, *flags, "--render-mode", "3d", "--shadow-mode", "proxy")
    labeled_grid([("HD-2D depth-sprite (contact shadow)", load(sprite)), ("Direct 3D GLB (shadow map)", load(direct))],
                 2, destination, title)


def walker_factory(scene_yaw):
    def walker(fx, ground, fz):
        # カメラ右方向へ歩く 1 体（12fps の 1 フレームで 0.4 論理画素進む速さ）
        a = math.radians(scene_yaw)
        right = (math.cos(a), 0.0, -math.sin(a))
        speed = 0.4 / PPM * 12
        yaw = math.degrees(math.atan2(right[0], right[2]))
        return dict(manifest="outputs/sprites_relight/swordswoman/manifest.json", pos=[fx, ground, fz], id=1,
                    yaw=yaw, clip="Walk", time_sec=0, animate=True, ground_y=ground, contact_radius=0.4,
                    velocity=[right[0] * speed, 0, right[2] * speed])
    return walker


def integer_shift_residual(a, b, region):
    """b を a から整数画素だけずらした時の最小誤差（純粋な平行移動なら 0）。"""
    import numpy as np
    top, bottom, left, right = region
    best = None
    pa = a[top:bottom, left:right].astype(np.int16)
    for dy in range(-3, 4):
        for dx in range(-6, 1):
            pb = b[top + dy:bottom + dy, left + dx:right + dx].astype(np.int16)
            error = float(np.abs(pa - pb).mean())
            best = error if best is None else min(best, error)
    return best


def pan_shimmer_visual(gpu):
    import numpy as np
    from PIL import Image, ImageDraw
    folder = CAPTURES / "pan"
    spec = write_scene_spec(folder, "field", 1, walker=walker_factory(45), vfx=False)
    configs = [("mixed_res  snap OFF", "mixed_res", 0), ("mixed_res  snap ON", "mixed_res", 1),
               ("full_lowres  snap OFF", "full_lowres", 0), ("full_lowres  snap ON", "full_lowres", 1)]
    frames = 16
    sequences, metrics = [], {}
    for i, (label, resolution, snap) in enumerate(configs):
        out = folder / f"pan_{i}.png"
        log = run_viewer(gpu, spec, out, "--resolution-mode", resolution, "--camera-snap", snap, "--sequence", frames,
                         "--sequence-dt", 1 / 12, "--pan-step", "0.4,0", "--shadow-mode", "contact")
        anchor = log["actors"][0]["anchor_screen"]
        images = [np.array(load(folder / f"pan_{i}_{k:03}.png")) for k in range(frames)]
        sequences.append((label, images))
        # 背景（上側の帯）だけで、フレーム間が純粋な整数平行移動かを調べる
        residuals = [integer_shift_residual(images[k - 1], images[k], (120, 260, 200, 1080)) for k in range(1, frames)]
        metrics[label] = dict(mean_residual=float(np.mean(residuals)), max_residual=float(np.max(residuals)),
                              pure_shift_frames=int(sum(r == 0 for r in residuals)), pairs=len(residuals))
    # 歩くキャラの足元（カメラが追従するので画面上ほぼ固定）から切り出し範囲を決める
    ax, ay = int(anchor[0]), int(anchor[1])
    box = (ax - 200, ay - 220, ax + 200, ay + 60)
    gif = []
    for k in range(frames):
        canvas = Image.new("RGB", (2 * 400 * 2 + 30, 2 * (280 * 2 + 24) + 10), (16, 19, 29))
        draw = ImageDraw.Draw(canvas)
        for i, (label, images) in enumerate(sequences):
            crop = Image.fromarray(images[k]).crop(box).resize((800, 560), Image.Resampling.NEAREST)
            x, y = 10 + (i % 2) * 810, 4 + (i // 2) * 590
            draw.text((x, y), f"{label}   frame {k}", fill=(233, 235, 245))
            canvas.paste(crop, (x, y + 22))
        gif.append(canvas)
    gif[0].save(REVIEW / "p4_pan_shimmer_compare.gif", save_all=True, append_images=gif[1:], duration=120, loop=0)
    picks = [0, 1, 2, 3]
    sheet_crop = (ax - 80, ay - 190, ax + 80, ay - 70)
    rows = []
    for label, images in sequences:
        rows.append((label, [Image.fromarray(images[k]).crop(sheet_crop).resize((480, 360), Image.Resampling.NEAREST)
                             for k in picks]))
    sheet = Image.new("RGB", (4 * 490 + 10, len(rows) * 390 + 30), (16, 19, 29))
    draw = ImageDraw.Draw(sheet)
    draw.text((10, 8), "1-logical-px pan shimmer: 4 consecutive frames (camera pans 0.4 logical px/frame, walker follows) - nearest 3x",
              fill=(233, 235, 245))
    for r, (label, crops) in enumerate(rows):
        m = metrics[label]
        draw.text((10, 30 + r * 390), f"{label}   bg integer-shift residual mean {m['mean_residual']:.3f} "
                  f"(pure shifts {m['pure_shift_frames']}/{m['pairs']})", fill=(158, 225, 240))
        for c, crop in enumerate(crops):
            sheet.paste(crop, (10 + c * 490, 48 + r * 390))
    sheet.save(REVIEW / "p4_pan_shimmer_sheet.png")
    write_json(CAPTURES / "pan_shimmer_metrics.json", metrics)
    return metrics


def battle_gif(gpu):
    from PIL import Image
    folder = CAPTURES / "battle"
    spec = write_scene_spec(folder, "field", 10)
    frames = 24
    run_viewer(gpu, spec, folder / "battle.png", "--resolution-mode", "mixed_res", "--dof", 1, "--ui", 1,
               "--shadow-mode", "contact", "--sequence", frames, "--sequence-dt", 1 / 12)
    images = [load(folder / f"battle_{k:03}.png").crop((160, 90, 1120, 630)) for k in range(frames)]
    images = [image.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for image in images]
    images[0].save(REVIEW / "p4_field_30x30_battle_anim.gif", save_all=True, append_images=images[1:],
                   duration=83, loop=0)


def make_visuals(gpu="rtx"):
    diorama = diorama_specs()
    res_and_dof_visual(gpu, diorama)
    scene_ab_visual(gpu, "field", REVIEW / "p4_field_30x30_ab.png",
                    f"30x30 Field: 10 animated bodies + 9x9 VFX + shadows + DoF ({GPU_NAMES[gpu]}, 1280x720 mixed_res)")
    scene_ab_visual(gpu, "cave", REVIEW / "p4_cave_60x60_ab.png",
                    f"60x60 Cave: 10 animated bodies + 9x9 VFX + 4 flickering point lights + shadows + DoF ({GPU_NAMES[gpu]})")
    metrics = pan_shimmer_visual(gpu)
    battle_gif(gpu)
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-bench", action="store_true")
    parser.add_argument("--skip-visuals", action="store_true")
    parser.add_argument("--visual-gpu", choices=sorted(VIEWERS), default="rtx")
    args = parser.parse_args()
    CAPTURES.mkdir(parents=True, exist_ok=True)
    if not args.skip_visuals:
        print(json.dumps(make_visuals(args.visual_gpu), indent=1))
    if not args.skip_bench:
        run_benchmarks()


if __name__ == "__main__":
    main()
