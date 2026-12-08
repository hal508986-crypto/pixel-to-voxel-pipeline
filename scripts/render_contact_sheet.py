r"""修正前後の GLB を C++ クォータービュー実機（非対話キャプチャ）で 3 視点 × 5 位相撮影し、ラベル付き格子 PNG に合成する。

クリップ名 → クリップ番号を GLB から直接解決し（比較する全 GLB で同名・同番号であることを検証）、
`quarter_viewer.exe` の範囲外 clamp で別クリップを撮ってしまう事故を構造的に防ぐ。
ビューワーは必ず `--lineup ... --preserve-scale --out ...` の非対話モードで 1 枚ずつ起動し、タイムアウトで確実に終了させる。

使い方:
  .\.venv\Scripts\python.exe scripts\render_contact_sheet.py ^
      --glb outputs\akane\glb\akane_swordswoman.glb --glb outputs\_experimental\v1_anim_patch_poc\patched.glb ^
      --clip Slash_Combo --frames 2,4,6,8,10 --out outputs\_experimental\v1_anim_patch_poc\contact_sheet.png
  （位相指定は --fracs 0,0.25,0.5,0.75,1 / --peak-frac 0.4 / --frames のいずれか）

V1.5: 既定で viewer の `--frame-time <秒>` を使い、監査フレーム（24fps）と 0 フレームずれで厳密撮影する。
  viewer が出力する `[frame-time] ... t_eff=...` 行を受け取り、ベイクフレーム数（raylib: 17ms 間隔）と
  |t_eff*24 - frame| < 0.5（格子内は t_eff == 要求時刻）を毎回検証する。行が無ければ旧 viewer として停止する。
  旧挙動（--anim-frac の最寄りベイクフレーム丸め）は --legacy-frac で使える。
  3 体以上の横並び（匿名比較など）は、姿勢化した足場の大きさから視点ごとに spacing / ortho / 切り出し幅を自動算出する。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

from PIL import Image, ImageDraw
from pygltflib import GLTF2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run_phase6_mesh_opt import _read_accessor_np  # noqa: E402

VIEWER = ROOT / "viewer" / "build" / "quarter_viewer.exe"

# (ラベル, cam_yaw, cam_pitch, model_yaw)。側面はモデルを回して 2 体が奥行きで重ならないようにする
VIEWS = (
    ("quarter", 30.0, 20.0, 0.0),
    ("front", 0.0, 6.0, 0.0),
    ("side", 0.0, 6.0, -90.0),
)
VIEWER_TIMEOUT_S = 60
ASPECT = 1280.0 / 720.0  # quarter_viewer のキャプチャ解像度
BAKE_DT_S = 0.017  # raylib 5.5 GLTF_ANIMDELAY（17ms 間隔でベイク）
_FT_RX = re.compile(r"^\[frame-time\]\s+(.*)$", re.M)
_FT_INT = {"model", "clip", "fc", "f0", "f1"}


def parse_frame_time_lines(text: str) -> list[dict]:
    """viewer stdout の `[frame-time] k=v ...` 行を dict 列にする。"""
    rows = []
    for m in _FT_RX.finditer(text or ""):
        row = {}
        for kv in m.group(1).split():
            if "=" in kv:
                k, v = kv.split("=", 1)
                row[k] = int(v) if k in _FT_INT else float(v)
        rows.append(row)
    return rows


def expected_bake_frames(duration_s: float, bake_dt: float = BAKE_DT_S) -> int:
    """raylib の glTF ベイクフレーム数（float32 で int(dur*1000/17)+1）。"""
    return int(np.float32(duration_s) * np.float32(1000.0) / np.float32(bake_dt * 1000.0)) + 1


def verify_frame_time(rows: list[dict], *, n_models: int, frame: float, fps: float, durations: list[float],
                      bake_dt: float = BAKE_DT_S) -> None:
    """撮影時刻が監査フレームと 0 フレームずれで一致したことを検証する（不一致は RuntimeError）。"""
    if len(rows) < n_models:
        raise RuntimeError("viewer が [frame-time] 行を出力しませんでした。--frame-time 未対応の古い quarter_viewer.exe です。"
                           "viewer/build.ps1 で再ビルドしてください（旧挙動は --legacy-frac）")
    req_t = frame / fps
    for r in rows[:n_models]:
        dur = durations[r["model"]] if r["model"] < len(durations) else durations[0]
        fc_exp = expected_bake_frames(dur, bake_dt)
        if r["fc"] != fc_exp:
            raise RuntimeError(f"ベイクフレーム数が想定と不一致です（model {r['model']}: viewer fc={r['fc']} / 期待 {fc_exp}）。"
                               f"raylib のベイク間隔が {bake_dt * 1000:g}ms でない可能性があります")
        if abs(r["t_eff"] * fps - frame) >= 0.5:
            raise RuntimeError(f"撮影フレームがずれています（model {r['model']}: t_eff={r['t_eff']:.6f}s = "
                               f"{r['t_eff'] * fps:.3f}f / 要求 {frame}f）")
        if req_t <= (r["fc"] - 1) * bake_dt and abs(r["t_eff"] - req_t) > 1e-4:
            raise RuntimeError(f"撮影時刻がずれています（model {r['model']}: t_eff={r['t_eff']:.6f}s / 要求 {req_t:.6f}s）")


def posed_extents(glbs: list[Path], clip: str, times: list[float]) -> dict[str, float]:
    """全 GLB・全撮影時刻の姿勢化頂点から、レスト bbox 中心まわりの足場幅（x/z, 中心対称）と高さを求める。"""
    from gltf_rig_eval import load_rig, pose_world, skin_matrices, skin_vertices

    ex = {"x": 0.0, "z": 0.0, "h": 0.0}
    for g in glbs:
        rig = load_rig(g)
        P = rig.positions
        cx, cz = 0.5 * (P[:, 0].min() + P[:, 0].max()), 0.5 * (P[:, 2].min() + P[:, 2].max())
        c = rig.clip_by_name(clip)
        for t in times:
            V = skin_vertices(rig, skin_matrices(rig, pose_world(rig, c, float(t))))
            ex["x"] = max(ex["x"], 2.0 * float(np.abs(V[:, 0] - cx).max()))
            ex["z"] = max(ex["z"], 2.0 * float(np.abs(V[:, 2] - cz).max()))
            ex["h"] = max(ex["h"], float(V[:, 1].max() - min(0.0, float(V[:, 1].min()))))
    return ex


def view_layout(n: int, extents: dict[str, float], view, user_spacing: float = 1.0) -> dict[str, float]:
    """視点ごとの spacing / ortho と、横並び全体が画面に占める幅の割合（切り出し幅の算出用）。"""
    label, _, _, myaw = view
    if label == "side" or abs(abs(myaw) - 90.0) < 1e-3:
        fp = extents["z"]
    elif label == "front":
        fp = extents["x"]
    else:
        fp = math.hypot(extents["x"], extents["z"])
    spacing = max(user_spacing, fp * 1.15) if n > 1 else user_spacing
    content_w = (n - 1) * spacing + fp
    ortho = max(extents["h"] * 1.55, 1.2, content_w * 1.1 / ASPECT)
    return {"spacing": spacing, "ortho": ortho, "content_frac": min(1.0, content_w / (ortho * ASPECT)), "footprint": fp}


def clip_table(glb: Path) -> tuple[list[str], dict[str, float], float]:
    """GLB のクリップ名一覧・クリップ長（秒）・モデル高（m）を返す。"""
    g = GLTF2().load(str(glb))
    names = [a.name or f"Clip_{i}" for i, a in enumerate(g.animations or [])]
    blob = g.binary_blob()
    durs = {}
    for a in g.animations or []:
        durs[a.name] = max(float(_read_accessor_np(g, blob, a.samplers[c.sampler].input)[-1]) for c in a.channels)
    # モデル全体の高さ（全 primitive の bbox 合併。primitive 単体の高さではない）
    ymin, ymax = float("inf"), float("-inf")
    for m in g.meshes or []:
        for p in m.primitives:
            acc = g.accessors[p.attributes.POSITION]
            if acc.max is not None and acc.min is not None:
                ymin, ymax = min(ymin, float(acc.min[1])), max(ymax, float(acc.max[1]))
    hmax = (ymax - ymin) if ymax > ymin else 1.0
    return names, durs, hmax


def resolve_clip_index(glbs: list[Path], clip: str) -> int:
    """全 GLB でクリップ名が同じ番号に存在することを確認して番号を返す（不一致・不在は例外）。"""
    idx = None
    for g in glbs:
        names, _, _ = clip_table(g)
        if clip not in names:
            raise ValueError(f"{g.name} にクリップ '{clip}' がありません（利用可能: {names}）")
        i = names.index(clip)
        if idx is None:
            idx = i
        elif idx != i:
            raise ValueError(f"クリップ '{clip}' の番号が GLB 間で一致しません（{idx} vs {i} @ {g.name}）")
    return int(idx)


def phase_fracs(args, frames_total: int) -> list[tuple[str, float]]:
    if args.frames:
        fr = [int(x) for x in args.frames.split(",")]
        bad = [f for f in fr if f < 0 or f > frames_total]
        if bad:
            raise ValueError(f"--frames {bad} がクリップ範囲 0..{frames_total} 外です")
        return [(f"f{f}", f / frames_total) for f in fr]
    if args.fracs:
        fs = [float(x) for x in args.fracs.split(",")]
    elif args.peak_frac is not None:
        p = args.peak_frac
        fs = [min(1.0, max(0.0, p + d)) for d in (-0.2, -0.1, 0.0, 0.1, 0.2)]
    else:
        fs = [0.0, 0.25, 0.5, 0.75, 1.0]
    return [(f"f{round(f * frames_total)}", f) for f in fs]


def capture(glbs: list[Path], clip_idx: int, frac: float | None, view, ortho: float, target_y: float, spacing: float,
            title: str, subtitle: str, out: Path, time_s: float | None = None, cmd_log: list | None = None) -> list[dict]:
    """1 枚撮影する。time_s 指定時は --frame-time（厳密時刻）、未指定なら旧 --anim-frac。[frame-time] 行を返す。"""
    _, yaw, pitch, myaw = view
    phase = ["--frame-time", f"{time_s:.6f}"] if time_s is not None else ["--anim-frac", f"{frac:.4f}"]
    cmd = [
        str(VIEWER), "--root", str(ROOT), "--lineup", ",".join(str(g) for g in glbs), "--preserve-scale",
        "--clip", str(clip_idx), *phase, "--cam-yaw", f"{yaw:g}", "--cam-pitch", f"{pitch:g}",
        "--model-yaw", f"{myaw:g}", "--spacing", f"{spacing:g}", "--ortho", f"{ortho:.3f}",
        "--cam-target", f"0,{target_y:.3f},0", "--title", title, "--subtitle", subtitle, "--out", str(out),
    ]
    if out.exists():
        out.unlink()
    # stdout はパイプ詰まり防止のため一時ファイルへ逃がしてから読む（AGENTS.md 規約）
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        subprocess.run(cmd, cwd=ROOT, check=True, timeout=VIEWER_TIMEOUT_S, stdout=fo, stderr=fe)
        fo.seek(0)
        text = fo.read().decode("utf-8", errors="replace")
    if not out.exists():
        raise RuntimeError(f"ビューワーが PNG を出力しませんでした: {out}")
    if cmd_log is not None:
        cmd_log.append(cmd)
    return parse_frame_time_lines(text)


def compose(cells: dict, views, phases, labels: list[str], out: Path, header: str, cell_w: int = 420,
            content_frac: float = 0.0):
    """cells[(view, phase_label)] = PNG パス → 行=視点・列=位相の格子 PNG。"""
    sample = Image.open(next(iter(cells.values())))
    W, H = sample.size
    half = min(0.5, max(0.32, content_frac / 2.0 + 0.03))  # 2 体なら従来どおり 18〜82%、横並びが広ければ広げる
    crop = (int(W * (0.5 - half)), int(H * 0.11), int(W * (0.5 + half)), H)  # タイトル帯を除いた中央
    cw = cell_w
    ch = int(cw * (crop[3] - crop[1]) / (crop[2] - crop[0]))
    lab_h, head_h, side_w = 26, 54, 92
    sheet = Image.new("RGB", (side_w + cw * len(phases), head_h + (ch + lab_h) * len(views)), (24, 27, 38))
    d = ImageDraw.Draw(sheet)
    d.text((10, 8), header, fill=(242, 240, 232))
    d.text((10, 28), "  |  ".join(f"{i + 1}: {lb}" for i, lb in enumerate(labels)) + "   (left -> right in each cell)",
           fill=(170, 200, 255))
    for vi, view in enumerate(views):
        y0 = head_h + vi * (ch + lab_h)
        d.text((10, y0 + ch // 2), view[0], fill=(242, 240, 232))
        for pi, (plab, frac) in enumerate(phases):
            x0 = side_w + pi * cw
            with Image.open(cells[(view[0], plab)]) as im:
                sheet.paste(im.crop(crop).resize((cw, ch), Image.NEAREST), (x0, y0))
            d.rectangle([x0, y0 + ch, x0 + cw, y0 + ch + lab_h], fill=(18, 21, 30))
            d.text((x0 + 8, y0 + ch + 6), f"{view[0]} | {plab} (frac {frac:.3f})", fill=(230, 230, 220))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--glb", action="append", required=True, help="比較する GLB（左から順。2 個まで推奨）")
    ap.add_argument("--label", action="append", default=None, help="各 GLB のラベル（--glb と同数）")
    ap.add_argument("--clip", required=True, help="クリップ名（番号ではなく名前で指定）")
    ap.add_argument("--frames", default=None, help="撮影フレーム（カンマ区切り, 24fps）")
    ap.add_argument("--fracs", default=None, help="撮影位相 0..1（カンマ区切り）")
    ap.add_argument("--peak-frac", type=float, default=None, help="ピーク位相を中心に ±0.1/±0.2 の 5 位相")
    ap.add_argument("--out", required=True)
    ap.add_argument("--work-dir", default=None, help="個別キャプチャの保存先（既定: <out>_frames/）")
    ap.add_argument("--spacing", type=float, default=1.0, help="最小 spacing（3 体以上・大型は足場から自動拡大）")
    ap.add_argument("--legacy-frac", action="store_true", help="旧挙動: --anim-frac（ベイクフレーム丸め）で撮影")
    ap.add_argument("--info-out", default=None, help="撮影情報 JSON の保存先（既定: <work-dir>/contact_sheet_info.json）")
    args = ap.parse_args()

    if not VIEWER.exists():
        sys.exit(f"ビューワーが見つかりません: {VIEWER}（viewer/build.ps1 でビルド）")
    glbs = [Path(g).resolve() for g in args.glb]
    labels = args.label or [g.stem for g in glbs]
    if len(labels) != len(glbs):
        sys.exit("--label は --glb と同数指定してください")
    t0 = time.perf_counter()
    clip_idx = resolve_clip_index(glbs, args.clip)
    _, durs, height = clip_table(glbs[0])
    durations = [clip_table(g)[1][args.clip] for g in glbs]
    frames_total = max(1, int(round(durs[args.clip] * 24)))
    phases = phase_fracs(args, frames_total)
    out = Path(args.out).resolve()
    work = Path(args.work_dir).resolve() if args.work_dir else out.with_name(out.stem + "_frames")
    work.mkdir(parents=True, exist_ok=True)
    # 撮影時刻: --frames は f/24 秒ちょうど、--fracs / --peak-frac は frac × クリップ長
    times = [(f * durs[args.clip]) for _, f in phases]
    if args.frames:
        times = [int(x) / 24.0 for x in args.frames.split(",")]
    ext = posed_extents(glbs, args.clip, times)
    ext["h"] = max(ext["h"], height)
    target_y = height * 0.56
    layouts = {v[0]: view_layout(len(glbs), ext, v, args.spacing) for v in VIEWS}
    cells, cmds, ft_rows = {}, [], []
    for view in VIEWS:
        lay = layouts[view[0]]
        for (plab, frac), t in zip(phases, times):
            png = work / f"{args.clip}_{view[0]}_{plab}.png"
            log: list = []
            rows = capture(glbs, clip_idx, frac, view, lay["ortho"], target_y, lay["spacing"],
                           f"{args.clip} | {view[0]} | {plab}", " vs ".join(labels), png,
                           time_s=None if args.legacy_frac else t, cmd_log=log)
            if not args.legacy_frac:
                verify_frame_time(rows, n_models=len(glbs), frame=t * 24.0, fps=24.0, durations=durations)
                ft_rows.append({"view": view[0], "phase": plab, "req_frame": round(t * 24.0, 4), "rows": rows})
            cells[(view[0], plab)] = png
            cmds.append(subprocess.list2cmdline(log[0]))
    header = f"{args.clip} (clip #{clip_idx}, {frames_total} frames @24fps)  |  {' vs '.join(labels)}"
    compose(cells, VIEWS, phases, labels, out, header, content_frac=max(l["content_frac"] for l in layouts.values()))
    elapsed = time.perf_counter() - t0
    repro = subprocess.list2cmdline([".\\.venv\\Scripts\\python.exe", "scripts\\render_contact_sheet.py", *sys.argv[1:]])
    info = {"out": str(out), "clip": args.clip, "clip_index": clip_idx, "frames_total": frames_total,
            "phases": phases, "views": [v[0] for v in VIEWS], "captures": len(cells), "elapsed_s": round(elapsed, 2),
            "repro_cmd": repro, "viewer_cmd_example": cmds[0],
            "capture_mode": "legacy_anim_frac" if args.legacy_frac else "frame_time_exact",
            "layouts": layouts, "extents": ext, "frame_time_verified": ft_rows}
    info_p = Path(args.info_out) if args.info_out else work / "contact_sheet_info.json"
    info_p.parent.mkdir(parents=True, exist_ok=True)
    info_p.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
