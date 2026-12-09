"""E4（水面）の美術検品用画像を撮影し、outputs/envfx/e4_review/ へ index.md とともに保存する。

固定時刻・同一カメラの OFF/ON、品質比較、5 秒連番（40 枚）、実マップ、湖と川の段差、near/far 切替ズーム。
"""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

import run_envfx_e0_e1_bench as e1
import run_envfx_e4_bench as e4
from build_envfx_water_fixtures import FIXTURE_DIR, asset_path, build_water_fixtures
from envfx_schema import ROOT

OUTPUT = ROOT / "outputs/envfx"
REVIEW = OUTPUT / "e4_review"
SCENES = OUTPUT / "scenes"
QUALITIES = ("low", "medium", "high")
SEQ_FRAMES, SEQ_FPS = 40, 8  # 5 秒
TOPDOWN_GROUPS = ("river_corner", "river_t_junction", "river_cross")
# 水平な水面が遠景シェーダーへ切り替わる ortho（ピッチ 30°、720 px、24 vox/m で 1.70 vox/px）
FAR_ORTHO = 1.70 / 24 * 720 * 0.5
ZOOM_ORTHOS = (12, 18, 23, 25, 26, 28, 32, 40)
BRIDGES = {"west": (6, 17), "center": (14, 18), "east": (26, 18), "falls": (24, 13)}
notes = []  # (相対パス, 説明) を index.md へ


def note(path, text):
    notes.append((path.relative_to(REVIEW).as_posix(), text))


def shot(name, scene, text, *, enabled=True, ortho, target=None, quality=None, outline=False, cave=False,
         pitch=None, yaw=None, time=e1.FIXED_TIME):
    args = ["--ortho", ortho]
    for flag, value in (("--cam-target", target), ("--cam-pitch", pitch), ("--cam-yaw", yaw),
                        ("--envfx-quality", quality)):
        if value is not None:
            args += [flag, value]
    if outline:
        args.extend(("--scene-outline", "--outline-mode", "legacy"))
    dst = REVIEW / f"{name}.png"
    e1.run_viewer(e1.VIEWERS["igpu"], scene, enabled, *args, "--out", dst, time=time, cave=cave)
    if not dst.is_file():
        raise RuntimeError(f"viewer did not write {dst}")
    note(dst, text)
    return dst


def sheet(name, paths, text, labels=None):
    images = [Image.open(p).convert("RGB") for p in paths]
    width, height = images[0].size
    out = Image.new("RGB", (width * len(images), height))
    for i, image in enumerate(images):
        out.paste(image, (i * width, 0))
    dst = REVIEW / f"{name}.png"
    out.save(dst)
    note(dst, text + (f"（左から {' / '.join(labels)}）" if labels else ""))


def sequence(name, scene, text, *, ortho, target, outline=False, pitch=None, yaw=None, count=SEQ_FRAMES):
    directory = REVIEW / name
    directory.mkdir(parents=True, exist_ok=True)
    args = ["--ortho", ortho, "--cam-target", target, "--capture-seq", count, "--capture-fps", SEQ_FPS,
            "--capture-start", 0.0, "--out-dir", directory]
    if pitch is not None:
        args += ["--cam-pitch", pitch]
    if yaw is not None:
        args += ["--cam-yaw", yaw]
    if outline:
        args.extend(("--scene-outline", "--outline-mode", "legacy"))
    e1.run_viewer(e1.VIEWERS["igpu"], scene, True, *args, time=-1, timeout=600)
    frames = sorted(directory.glob("frame_*.png"))
    if len(frames) != count:
        raise RuntimeError(f"{name}: expected {count} frames, got {len(frames)}")
    images = [np.asarray(Image.open(f).convert("RGB")).astype(np.int16) for f in frames]
    diffs = [float(np.abs(a - b).mean()) for a, b in zip(images, images[1:])]
    metrics = dict(frames=len(frames), unique=len({hashlib.sha256(f.read_bytes()).hexdigest() for f in frames}),
                   mean_abs_diff_consecutive=float(np.mean(diffs)), min_abs_diff_consecutive=min(diffs),
                   mean_abs_diff_last_vs_first=float(np.abs(images[-1] - images[0]).mean()))
    (directory / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    stride = count // 8
    picks = frames[::stride]
    thumbs = [Image.open(f).convert("RGB").resize((320, 180)) for f in picks]
    contact = Image.new("RGB", (320 * 4, 180 * 2))
    for i, thumb in enumerate(thumbs[:8]):
        contact.paste(thumb, ((i % 4) * 320, (i // 4) * 180))
    contact_path = REVIEW / f"{name}_contact.png"
    contact.save(contact_path)
    note(directory, f"{text}。{count} 枚 / {SEQ_FPS} fps、t=0.000〜{(count-1)/SEQ_FPS:.3f} s（0.125 s 刻み）。"
                    f"固有フレーム {metrics['unique']}/{len(frames)}、連続差分平均 {metrics['mean_abs_diff_consecutive']:.3f}")
    note(contact_path, f"{name} の {stride} フレームおきの縮小一覧")


def outlined(scene, name):
    rows = []
    for line in scene.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if fields and not fields[0].startswith("#"):
            fields[6] = "1"
        rows.append(" ".join(fields))
    path = SCENES / f"{name}.scene"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def step_scene():
    """川の出口に湖面 2×2 を接続し、水面高の差（川 −3/24 m、湖 −4/24 m）を近接で見る。"""
    river, lake = asset_path(FIXTURE_DIR, "river_straight"), asset_path(FIXTURE_DIR, "lake_water_deep")
    rows = [f"{river.relative_to(ROOT).as_posix()} 0 0 -1 0 1 0 0 0\n"]
    rows += [f"{lake.relative_to(ROOT).as_posix()} {x} 0 {z} 0 1 0 0 0\n" for x in (0, 1) for z in (0, 1)]
    path = SCENES / "water_step.scene"
    path.write_text("".join(rows), encoding="utf-8")
    return path


def opening_flow(directory, shape, turns, reverse):
    """真上連番の各開口で、輝度差分が流路方向へ動いた距離を測る。"""
    luma = np.array((0.2126, 0.7152, 0.0722), dtype=np.float32)
    images = [np.asarray(Image.open(path).convert("RGB")) @ luma
              for path in sorted(directory.glob("frame_*.png"))]
    height, width = images[0].shape
    ppm = height / 2.4
    measurements = []
    for edge in e4.RIVER_EDGES[shape]:
        dx, dz = e4.rotate(e4.EDGE_VECTORS[edge], turns)
        x, y = round(width/2 + dx*0.54*ppm), round(height/2 + dz*0.54*ppm)
        # 開口をまたぐ幅 0.3 m の帯で、固定泡などの静止模様をフレーム差分で落とす。
        if dx:
            frames = np.stack([image[y-45:y+45, x-60:x+60].T for image in images])
        else:
            frames = np.stack([image[y-60:y+60, x-45:x+45] for image in images])
        changes = np.diff(frames, axis=0)
        search = 28
        before = changes[:-2, search:-search]
        before_norm = np.sqrt(np.sum(before**2, axis=(1, 2)))
        candidates = []
        for shift in range(-search, search+1):
            start = search + shift
            after = changes[2:, start:start+before.shape[1]]
            norm = before_norm * np.sqrt(np.sum(after**2, axis=(1, 2)))
            score = np.divide(np.sum(before * after, axis=(1, 2)), norm,
                              out=np.zeros_like(norm), where=norm > 0)
            candidates.append((float(np.mean(score)), shift))
        score, shift = max(candidates, key=lambda item: (item[0], -abs(item[1])))
        upstream = (edge in e4.INFLOWS[shape]) != reverse
        sign = -1 if upstream else 1
        measurements.append(dict(edge=edge, expected=[sign*dx, sign*dz],
                                 px_per_2_frames=[shift*abs(dx), shift*abs(dz)], correlation=score))
    return measurements


def capture_topdown(conn):
    measurements = {}
    for shape in TOPDOWN_GROUPS:
        z = tuple(e4.RIVER_EDGES).index(shape) * 4 - 8
        for turn, direction in enumerate(("forward", "reverse")):
            x = turn * 4 - 6
            name = f"G_topdown_{shape}_{direction}"
            sequence(name, conn, f"{shape} の真上近景・{direction}",
                     ortho=2.4, target=f"{x},-0.125,{z}", pitch=89.9, yaw=0, count=24)
            measurements[name] = opening_flow(REVIEW / name, shape, turn, direction == "reverse")

    vectors = REVIEW / "G_topdown_openings.json"
    vectors.write_text(json.dumps(measurements, indent=2) + "\n", encoding="utf-8")
    note(vectors, "各開口の期待ベクトルと、輝度差分から測った 2 フレーム分の変位（画面右が +X、下が +Z）")

    # 直線から北→東の曲がり、T の西→南、十字の北→南へ連結する。
    chain = SCENES / "water_shape_chain.scene"
    chain.write_text("".join(e4._placement(shape, x, z, turns=turn) for shape, x, z, turn in (
        ("river_straight", 0, -2, 0), ("river_corner", 0, -1, 0),
        ("river_t_junction", 1, -1, 1),
        ("river_cross", 1, 0, 0), ("river_straight", 0, 0, 1),
        ("river_straight", 2, 0, 1), ("river_straight", 1, 1, 0),
    )) + e4._placement("river_straight", 1, -2, reverse=True), encoding="utf-8")
    sequence("G_topdown_shape_chain", chain, "直線・曲がり・T・十字の接続",
             ortho=4.5, target="0.75,-0.125,-0.5", pitch=89.9, yaw=0, count=24)


def capture(scenes):
    REVIEW.mkdir(parents=True, exist_ok=True)
    conn, field = scenes["water_connections"], scenes["field_30x30_envfx"]
    conn_outline = outlined(conn, "water_connections_outline")

    # A. 固定接続シーンの OFF/ON（昼・洞窟、輪郭線あり）
    for mood, cave in (("day", False), ("cave", True)):
        paths = [shot(f"A_connections_{mood}_{state}_outline", conn_outline,
                      f"固定接続シーン（全形状・正流/逆流・湖）{'洞窟' if cave else '昼'} mood・輪郭線あり・{state.upper()}",
                      enabled=state == "on", ortho=24, cave=cave, outline=True) for state in ("off", "on")]
        sheet(f"A_connections_{mood}_off_on_outline", paths, f"固定接続シーン {mood} の OFF | ON", ("OFF", "ON"))

    # B. 品質比較（同一カメラ・近景/遠景）
    cams = {
        "near_river_cross": (conn, 4, "-6,0,4", "十字路の近景"),
        "near_river_corner_t": (conn, 7, "-4,0,-2", "曲がり・T 字の近景"),
        "near_lake_shore": (conn, 3, "0.5,-0.16,12.75", "湖岸とグリントの近景"),
        "near_waterfall": (scenes["waterfall_close"], 3, "-6,0,12", "滝の近景（飛沫）"),
        "far_connections": (conn, 36, None, "固定接続シーン全景（遠景シェーダー）"),
        "far_field": (field, 36, "14.5,0,14.5", "実マップ全景（遠景シェーダー）"),
    }
    for cam, (scene, ortho, target, text) in cams.items():
        paths = [shot(f"B_{cam}_off", scene, f"{text}・OFF", enabled=False, ortho=ortho, target=target)]
        for quality in QUALITIES:
            paths.append(shot(f"B_{cam}_{quality}", scene, f"{text}・品質 {quality}", ortho=ortho, target=target,
                              quality=quality))
        sheet(f"B_{cam}_quality_sheet", paths, f"{text}の品質比較", ("OFF", *QUALITIES))

    # C. 5 秒連番
    sequence("C_seq_river_connections", conn, "河川接続（曲がり・T・十字）の流れ・昼", ortho=12, target="0,0,0")
    sequence("C_seq_waterfall_spray", scenes["waterfall_close"], "滝と飛沫の近接・昼", ortho=3, target="-6,0,12")
    sequence("C_seq_field_quarter", field, "実マップ field_30x30_envfx の quarter-view（滝・橋・合流点）", ortho=7,
             target="24,0.2,14")

    # D. 実マップ OFF/ON
    spots = {"overview": ("14.5,0,14.5", 25, "全景"), "waterfall": ("24,0.15,11", 2.7, "滝の近接")}
    spots |= {f"bridge_{k}": (f"{x},0,{z}", 2.65, f"橋（{k}）の近接") for k, (x, z) in BRIDGES.items()}
    for name, (target, ortho, text) in spots.items():
        paths = [shot(f"D_field_{name}_{state}", field, f"実マップ {text}・{state.upper()}", enabled=state == "on",
                      ortho=ortho, target=target) for state in ("off", "on")]
        sheet(f"D_field_{name}_off_on", paths, f"実マップ {text}の OFF | ON", ("OFF", "ON"))

    # E. 湖と川の段差
    step = step_scene()
    for name, opts, text in (
        ("quarter", dict(ortho=1.6), "既定の quarter-view"),
        ("side_low_yaw0", dict(ortho=1.0, pitch=12, yaw=0), "低い視点・yaw 0"),
        ("side_low_yaw90", dict(ortho=1.0, pitch=12, yaw=90), "低い視点・yaw 90"),
    ):
        paths = [shot(f"E_step_{name}_{state}", step, f"川（−0.125 m）と湖（−0.1667 m）の接続・{text}・{state.upper()}",
                      enabled=state == "on", target="0,-0.15,-0.5", **opts) for state in ("off", "on")]
        sheet(f"E_step_{name}_off_on", paths, f"段差 {text} の OFF | ON", ("OFF", "ON"))

    # F. near/far 切替境界をまたぐズーム連番
    zoom = [shot(f"F_zoom_ortho{ortho:04.1f}", field, f"実マップのズーム ortho={ortho}"
                 f"（遠景切替は ortho≈{FAR_ORTHO:.1f}、{'遠景' if ortho >= FAR_ORTHO else '近景'}シェーダー）",
                 ortho=ortho, target="14,0,17") for ortho in ZOOM_ORTHOS]
    sheet("F_zoom_contact", zoom, "ズーム連番の一覧", [f"ortho {o}" for o in ZOOM_ORTHOS])
    capture_topdown(conn)
    write_index()


def write_index():
    lines = ["# E4 美術検品用画像 一覧", "",
             "撮影条件: `quarter_viewer.exe`（UHD 630）、1280×720、`--envfx-time 0.75`（連番は 0.125 s 刻み）、"
             "品質は明記がなければ medium、輪郭線は `--scene-outline`、洞窟は `--mood cave`。"
             "OFF は `--envfx 0`。自動生成（`scripts/capture_envfx_e4_review.py`）。", "",
             "| ファイル | 内容 |", "|---|---|"]
    lines += [f"| `{path}` | {text} |" for path, text in notes]
    (REVIEW / "index.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    global REVIEW
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=REVIEW,
                        help="撮影結果の出力先（既定: outputs/envfx/e4_review）")
    REVIEW = parser.parse_args().out_dir
    build_water_fixtures()
    scenes = e4.build_scenes()
    scenes["field_30x30_envfx"] = e4.build_field_scene(SCENES)
    capture(scenes)
    print(f"review: {len(list(REVIEW.rglob('*.png')))} PNG in {REVIEW}")


if __name__ == "__main__":
    main()
