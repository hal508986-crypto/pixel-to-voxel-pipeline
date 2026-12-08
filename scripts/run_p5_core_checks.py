"""Phase 5 の実機キャプチャからレビュー画像と測定値を生成する。"""

import argparse
import hashlib
import json
import platform
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
VIEWER = ROOT / "viewer/build/hd2d_hybrid_viewer.exe"
REVIEW = ROOT / "outputs/sprites/p5_review"
ASSETS = ("swordswoman", "spearman", "slime")
MODES = ("hard_cut", "flash_mask")
REPRESENTATIONS = ("sprite2d", "model3d")
INK = (18, 10, 22)
BG = (23, 24, 35)
TEXT = (245, 237, 224)
SECONDARY = (185, 182, 204)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_image(path, mode="RGB"):
    with Image.open(path) as image:
        return image.convert(mode)


def source_hashes():
    result = {}
    for asset in ASSETS:
        manifest = read_json(ROOT / "outputs/sprites_relight" / asset / "manifest.json")
        raw = (ROOT / manifest["source_glb_path"]).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != manifest["source_glb_sha256"]:
            raise ValueError(f"Atlas/GLB SHA-256 mismatch: {asset}")
        result[asset] = digest
    return result


def capture(viewer, flag, dest):
    completed = subprocess.run([viewer, flag, dest], cwd=ROOT, capture_output=True, timeout=140)
    if completed.returncode:
        raise RuntimeError(completed.stderr.decode(errors="replace") +
                           completed.stdout.decode(errors="replace"))


def foot_point(mask):
    rows, cols = np.nonzero(mask)
    if rows.size == 0:
        raise ValueError("Empty character mask")
    row = int(rows.max())
    footprint = cols[rows == row]
    return row, (int(footprint.min()) + int(footprint.max())) / 2


def expected_outline(mask):
    edges = np.zeros_like(mask)
    edges[1:] |= mask[:-1]
    edges[:-1] |= mask[1:]
    edges[:, 1:] |= mask[:, :-1]
    edges[:, :-1] |= mask[:, 1:]
    return edges & ~mask


def luminance(rgb):
    return rgb.astype(np.float64) @ [0.2126, 0.7152, 0.0722]


def laplacian_variance(gray, region):
    laplacian = (gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] +
                 gray[1:-1, 2:] - 4 * gray[1:-1, 1:-1])
    return float(laplacian[region[1:-1, 1:-1]].var())


def measure_parity(directory, index, case):
    paths = [directory / f"{index}_{rep}" for rep in REPRESENTATIONS]
    body = [np.asarray(read_image(p.with_name(p.name + "_mask.png"), "RGBA")) for p in paths]
    ink = [np.asarray(read_image(p.with_name(p.name + "_ink.png"), "RGBA")) for p in paths]
    scene = [read_image(p.with_suffix(".png")) for p in paths]
    masks = [a[:, :, 3] > 127 for a in body]
    feet = [foot_point(mask) for mask in masks]
    outlines = [(image[:, :, 3] > 127) & ~mask for image, mask in zip(ink, masks)]
    verified = all(
        np.array_equal(border, expected_outline(mask)) and np.all(image[border, :3] == INK)
        and np.all(image[mask, 3] == 255)
        for image, mask, border in zip(ink, masks, outlines)
    )
    if not verified:
        raise ValueError(f"Incorrect outline footprint/color for {case['asset']} {case['clip']}")
    area = (ink[0][:, :, 3] > 127) | (ink[1][:, :, 3] > 127)
    common_body = masks[0] & masks[1]
    brightness = [luminance(np.asarray(image)) for image in scene]
    mean = [float(gray[mask].mean()) for gray, mask in zip(brightness, masks)]
    case.update(
        foot_rows_px=[row for row, _ in feet],
        foot_centers_px=[x for _, x in feet],
        foot_row_error_px=abs(feet[0][0] - feet[1][0]),
        foot_center_error_px=abs(feet[0][1] - feet[1][1]),
        silhouette_diff_pixels=int(np.count_nonzero(masks[0] ^ masks[1])),
        outline_width_px=1,
        outline_rgb=list(INK),
        outline_pixels=[int(np.count_nonzero(border)) for border in outlines],
        outline_diff_pixels=int(np.count_nonzero(outlines[0] ^ outlines[1])),
        laplacian_variance_sharpness=[laplacian_variance(gray, area) for gray in brightness],
        mean_luminance=mean,
        mean_luminance_delta=abs(mean[0] - mean[1]),
        mean_absolute_pixel_luminance_delta=float(np.abs(brightness[0] - brightness[1])[common_body].mean()),
    )
    different = np.abs(np.asarray(scene[0], dtype=np.int16) - np.asarray(scene[1], dtype=np.int16))
    diff = Image.fromarray(np.uint8(np.minimum(255, different * 8)))
    return [*scene, diff]


def measure_shadow(directory):
    bg = np.array([109, 122, 94])
    contact = np.asarray(read_image(directory / "shadow_contact.png"))
    proxy = np.asarray(read_image(directory / "shadow_proxy.png"))
    changed = np.any(contact != proxy, axis=2)
    return {
        "contact_pixels": int(np.count_nonzero(np.any(contact != bg, axis=2))),
        "contact_plus_proxy_pixels": int(np.count_nonzero(np.any(proxy != bg, axis=2))),
        "proxy_changed_pixels": int(np.count_nonzero(changed)),
        "max_rgb_step_contact_to_full_proxy": int(np.max(np.abs(contact.astype(np.int16) - proxy))),
    }


def font(size):
    return ImageFont.load_default(size=size)


def parity_sheet(rows, cases, out):
    panel_w, panel_h = 238, 174
    column_x, row_y = 241, 81
    sheet = Image.new("RGB", (column_x + 3 * (panel_w + 10) + 12,
                             row_y + len(rows) * (panel_h + 12) + 4), BG)
    draw = ImageDraw.Draw(sheet)
    draw.text((24, 16), "Phase 5   /   Locked 45° pose parity", fill=TEXT, font=font(24))
    for j, header in enumerate(("SPRITE 2D", "GLB 3D", "ABS DIFF x8")):
        draw.text((column_x + j * (panel_w + 10), 54), header, fill=SECONDARY, font=font(15))
    for i, (triplet, case) in enumerate(zip(rows, cases)):
        top = row_y + i * (panel_h + 12)
        draw.text((24, top + 22), case["clip"], fill=TEXT, font=font(22))
        draw.text((24, top + 54), f"{case['asset']}  /  {case['time_sec']:.3f} s",
                  fill=SECONDARY, font=font(14))
        draw.text((24, top + 82), f"Foot error  y {case['foot_row_error_px']:.1f}  x {case['foot_center_error_px']:.1f} px",
                  fill=TEXT, font=font(14))
        sharp_a, sharp_b = case["laplacian_variance_sharpness"]
        draw.text((24, top + 107), f"Laplacian var.  {sharp_a:.1f}  /  {sharp_b:.1f}",
                  fill=TEXT, font=font(13))
        draw.text((24, top + 131), f"Mean luminance delta  {case['mean_luminance_delta']:.3f}",
                  fill=TEXT, font=font(13))
        for j, image in enumerate(triplet):
            crop = image.crop((258, 156, 377, 243))
            sheet.paste(crop.resize((panel_w, panel_h), Image.Resampling.NEAREST),
                        (column_x + j * (panel_w + 10), top))
    sheet.save(out)


def cutin_strip(directory, cutins, out):
    report = cutins["hard_cut"]
    entry, leave = report["switch_frame"], report["return_frame"]
    frames = (entry - 1, entry, entry + 1, entry + 2, 126, leave - 1, leave)
    labels = ("2D", "Switch", "+1 frame", "+2 frames", "Fire burst", "Return glide", "2D restored")
    w, h, gap, margin, start = 200, 124, 6, 20, 124
    sheet = Image.new("RGB", (start + (w + gap) * len(frames) + 14, 360), BG)
    draw = ImageDraw.Draw(sheet)
    draw.text((margin, 17), "Phase 5   /   FlameSlash cut-in", fill=TEXT, font=font(25))
    for i, mode in enumerate(MODES):
        top = 55 + i * 151
        draw.text((margin, top + 44), mode.replace("_", " ").upper(), fill=TEXT, font=font(16))
        for j, (label, frame) in enumerate(zip(labels, frames)):
            left = start + j * (w + gap)
            shot = read_image(directory / mode / f"{frame}.png").crop((162, 86, 478, 282))
            sheet.paste(shot.resize((w, h), Image.Resampling.LANCZOS), (left, top + 19))
            draw.text((left, top), f"{frame / report['tick_hz']:.2f}s   {label}",
                      fill=SECONDARY, font=font(13))
    sheet.save(out)


def save_gif(directory, report, out):
    paths = sorted(directory.glob("*.png"), key=lambda path: int(path.stem))
    # GIF の10 ms単位に丸めた絶対時刻から各コマの表示時間を求める。
    timings = [round(int(p.stem) * 100 / report["tick_hz"]) * 10 for p in paths]
    durations = [b - a for a, b in zip(timings, timings[1:] + [timings[-1] + 30])]
    pictures = [read_image(p) for p in paths]
    pictures[0].save(out, save_all=True, append_images=pictures[1:], duration=durations,
                     loop=0, disposal=2, optimize=False)


def run(viewer, output):
    output.mkdir(parents=True, exist_ok=True)
    hashes = source_hashes()
    with tempfile.TemporaryDirectory(prefix="hd2d_p5_") as temp:
        work = Path(temp)
        capture(viewer, "--core", work / "core.json")
        capture(viewer, "--capture", work)
        metrics = read_json(work / "render.json")
        metrics["core"] = read_json(work / "core.json")
        metrics["source_glb_sha256"] = source_hashes()
        if hashes != metrics["source_glb_sha256"]:
            raise ValueError("Source GLB changed during the run")
        metrics["git_commit"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
        ).strip()
        metrics["os"] = platform.platform()
        rows = [measure_parity(work, i, case) for i, case in enumerate(metrics["parity"])]
        metrics["shadow"] = measure_shadow(work)
        parity_sheet(rows, metrics["parity"], output / "p5_switch_parity_ab.png")
        cutin_strip(work, metrics["cutins"], output / "p5_cutin_transition_strip.png")
        for mode in MODES:
            save_gif(work / mode, metrics["cutins"][mode], output / f"p5_cutin_demo_{mode}.gif")
        (output / "p5_core_metrics.json").write_text(
            json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
        )
    return metrics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--viewer", type=Path, default=VIEWER)
    parser.add_argument("--out", type=Path, default=REVIEW)
    args = parser.parse_args()
    run(args.viewer.resolve(), args.out.resolve())
    print(args.out.resolve() / "p5_core_metrics.json")


if __name__ == "__main__":
    main()
