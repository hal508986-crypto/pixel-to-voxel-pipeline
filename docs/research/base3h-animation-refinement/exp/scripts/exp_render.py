#!/usr/bin/env python3
"""実験用マルチ視点ソフトウェレンダラー・コンタクトシート・GIF・オニオンスキン・軌跡・グラフ生成ツール。

全候補で完全に統一されたカメラ・照明・投影・スケール・再生速度(24fps)でレンダリングする。
視点: front, side, back, front34, quarter
"""
from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Tuple

import imageio.v2 as imageio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from pygltflib import GLTF2

EXP_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = EXP_ROOT.parent / "repo" / "pixel-to-voxel-pipeline"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from gltf_rig_eval import load_rig, pose_world, skin_matrices, transform_points  # noqa: E402

FPS = 24.0
VPM = 70.0

# Uniform camera presets: (azimuth_deg from +Z toward +X, elevation_deg, label)
VIEWS: Dict[str, Tuple[float, float, str]] = {
    "front":   (0.0,   5.0,  "Front"),
    "side":    (90.0,  5.0,  "Side"),
    "back":    (180.0, 5.0,  "Back"),
    "front34": (35.0,  15.0, "Front-3/4"),
    "quarter": (45.0,  30.0, "Quarter"),
}

BONE_EDGES = [
    ("Root", "Pelvis"), ("Pelvis", "Spine"), ("Spine", "Head"),
    ("Spine", "UpperArm_L"), ("UpperArm_L", "Forearm_L"), ("Forearm_L", "Hand_L"),
    ("Spine", "UpperArm_R"), ("UpperArm_R", "Forearm_R"), ("Forearm_R", "Hand_R"),
    ("Pelvis", "Thigh_L"), ("Thigh_L", "Shin_L"), ("Shin_L", "Foot_L"),
    ("Pelvis", "Thigh_R"), ("Thigh_R", "Shin_R"), ("Shin_R", "Foot_R"),
]


class FastGLBRenderer:
    """GLBメッシュを統一された直交投影＋ディレクショナルライティング＋接地グリッドで高速描画する。"""

    def __init__(self, glb_path: Path):
        self.glb_path = glb_path
        self.rig = load_rig(glb_path)
        self.gltf = GLTF2().load(str(glb_path))
        blob = self.gltf.binary_blob()

        # Decode palette PNG
        img_bv = self.gltf.bufferViews[self.gltf.images[0].bufferView]
        pal_img = Image.open(io.BytesIO(blob[img_bv.byteOffset:img_bv.byteOffset + img_bv.byteLength])).convert("RGB")
        self.palette = np.array(pal_img, dtype=np.float32)[0] / 255.0  # (256, 3)

        # Extract per-primitive triangles & colors
        self.P = self.rig.positions.astype(np.float64)
        self.dj = self.rig.dominant_joint()
        self.vert_groups = {int(j): np.flatnonzero(self.dj == j) for j in np.unique(self.dj)}
        self.jname = {j: self.rig.names[n] for j, n in enumerate(self.rig.joints)}
        self.name_to_j = {v: k for k, v in self.jname.items()}

        # Build global triangle index array & face base colors
        tris = []
        tri_colors = []
        v_offset = 0
        for prim in self.gltf.meshes[0].primitives:
            pos_acc = self.gltf.accessors[prim.attributes.POSITION]
            uv_acc = self.gltf.accessors[prim.attributes.TEXCOORD_0]
            idx_acc = self.gltf.accessors[prim.indices]

            uv_bv = self.gltf.bufferViews[uv_acc.bufferView]
            uvs = np.frombuffer(blob, np.float32, count=uv_acc.count * 2, offset=uv_bv.byteOffset + (uv_acc.byteOffset or 0)).reshape(-1, 2)

            idx_bv = self.gltf.bufferViews[idx_acc.bufferView]
            idxs = np.frombuffer(blob, np.uint16, count=idx_acc.count, offset=idx_bv.byteOffset + (idx_acc.byteOffset or 0)).reshape(-1, 3).astype(np.int32)

            # Face color from first vertex UV
            p_idx = np.clip((uvs[idxs[:, 0], 0] * 256.0).astype(np.int32), 0, 255)
            tri_colors.append(self.palette[p_idx])
            tris.append(idxs + v_offset)
            v_offset += pos_acc.count

        self.tris = np.vstack(tris)  # (T, 3)
        self.tri_colors = np.vstack(tri_colors)  # (T, 3)

    def pose_mesh(self, clip_name: str, frame_f: float) -> Tuple[np.ndarray, np.ndarray]:
        clip = self.rig.clip_by_name(clip_name)
        t = float(frame_f) / FPS
        W = pose_world(self.rig, clip, t)
        SK = skin_matrices(self.rig, W)
        V = np.empty_like(self.P)
        for j, idx in self.vert_groups.items():
            V[idx] = transform_points(SK[j], self.P[idx])
        jpos = np.array([W[n, :3, 3] for n in self.rig.joints], dtype=np.float64)
        return V, jpos

    @staticmethod
    def _camera_basis(az_deg: float, el_deg: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        az = math.radians(az_deg)
        el = math.radians(el_deg)
        # Camera looks from dir toward target
        cam_dir = np.array([math.sin(az) * math.cos(el), math.sin(el), math.cos(az) * math.cos(el)], dtype=np.float64)
        up_ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        right = np.cross(up_ref, cam_dir)
        rn = np.linalg.norm(right)
        right = right / rn if rn > 1e-6 else np.array([1.0, 0.0, 0.0])
        up = np.cross(cam_dir, right)
        return right, up, cam_dir

    def project(self, pts: np.ndarray, view: str, size: int = 256, scale_m: float = 2.15, target_y: float = 0.85) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        az, el, _ = VIEWS[view]
        right, up, cam_dir = self._camera_basis(az, el)
        rel = pts - np.array([0.0, target_y, 0.0])
        x = rel @ right
        y = rel @ up
        z = rel @ cam_dir  # larger z = closer to camera
        px = (x / scale_m + 0.5) * size
        py = (0.5 - y / scale_m) * size
        return px, py, z

    def render_frame(
        self,
        V: np.ndarray,
        jpos: np.ndarray,
        view: str,
        size: int = 256,
        show_bones: bool = False,
        bg_color: Tuple[int, int, int] = (242, 245, 249),
        label: str | None = None,
    ) -> Image.Image:
        az, el, _ = VIEWS[view]
        right, up, cam_dir = self._camera_basis(az, el)

        img = Image.new("RGB", (size, size), bg_color)
        draw = ImageDraw.Draw(img)

        # Draw ground grid at Y=0
        grid_pts = []
        for g in np.linspace(-0.8, 0.8, 9):
            p0, p1 = np.array([[g, 0.0, -0.8], [g, 0.0, 0.8]]), np.array([[-0.8, 0.0, g], [0.8, 0.0, g]])
            for seg in (p0, p1):
                gx, gy, _ = self.project(seg, view, size)
                col = (195, 204, 216) if abs(g) > 1e-4 else (160, 174, 192)
                draw.line([(float(gx[0]), float(gy[0])), (float(gx[1]), float(gy[1]))], fill=col, width=1)

        # Soft contact shadow ellipse on Y=0 under pelvis XZ
        pel = jpos[self.name_to_j["Pelvis"]]
        sh_ang = np.linspace(0, 2 * math.pi, 24)
        sh_r = 0.24 * max(0.55, 1.0 - max(0.0, pel[1] - 0.57) * 0.6)
        sh_pts = np.stack([pel[0] + sh_r * np.cos(sh_ang), np.zeros_like(sh_ang), pel[2] + sh_r * np.sin(sh_ang)], axis=1)
        sx, sy, _ = self.project(sh_pts, view, size)
        draw.polygon([(float(sx[i]), float(sy[i])) for i in range(len(sh_ang))], fill=(212, 218, 226))

        # Triangles
        v0 = V[self.tris[:, 0]]
        v1 = V[self.tris[:, 1]]
        v2 = V[self.tris[:, 2]]
        e1 = v1 - v0
        e2 = v2 - v0
        fn = np.cross(e1, e2)
        fn_norm = np.linalg.norm(fn, axis=1, keepdims=True)
        fn = fn / np.maximum(fn_norm, 1e-9)

        # Backface cull: keep faces pointing toward camera
        facing = fn @ cam_dir
        vis = facing > 0.0
        if np.any(vis):
            tv0, tv1, tv2 = v0[vis], v1[vis], v2[vis]
            tfn = fn[vis]
            tcol = self.tri_colors[vis]

            # Painter's algorithm sort by centroid depth (back-to-front)
            cent = (tv0 + tv1 + tv2) / 3.0
            depth = cent @ cam_dir
            order = np.argsort(depth)

            # Lighting: studio key + subtle fill + rim
            l_key = np.array([0.35, 0.80, 0.48], dtype=np.float64)
            l_key /= np.linalg.norm(l_key)
            l_fill = np.array([-0.5, 0.3, -0.4], dtype=np.float64)
            l_fill /= np.linalg.norm(l_fill)
            diff = np.clip(tfn @ l_key, 0.0, 1.0) * 0.48 + np.clip(tfn @ l_fill, 0.0, 1.0) * 0.14 + 0.52
            shaded = np.clip(tcol * diff[:, None] * 255.0, 0, 255).astype(np.uint8)

            # Project all visible triangle vertices
            all_v = np.concatenate([tv0, tv1, tv2], axis=0)
            px, py, _ = self.project(all_v, view, size)
            n_vis = len(tv0)
            px0, px1, px2 = px[:n_vis], px[n_vis:2 * n_vis], px[2 * n_vis:]
            py0, py1, py2 = py[:n_vis], py[n_vis:2 * n_vis], py[2 * n_vis:]

            for idx in order:
                c = (int(shaded[idx, 0]), int(shaded[idx, 1]), int(shaded[idx, 2]))
                draw.polygon(
                    [(float(px0[idx]), float(py0[idx])),
                     (float(px1[idx]), float(py1[idx])),
                     (float(px2[idx]), float(py2[idx]))],
                    fill=c,
                )

        if show_bones:
            bx, by, _ = self.project(jpos, view, size)
            for a, b in BONE_EDGES:
                ia, ib = self.name_to_j[a], self.name_to_j[b]
                draw.line([(float(bx[ia]), float(by[ia])), (float(bx[ib]), float(by[ib]))], fill=(220, 48, 48), width=2)
            for j in range(len(jpos)):
                x, y = float(bx[j]), float(by[j])
                r = 3
                draw.ellipse([x - r, y - r, x + r, y + r], fill=(255, 220, 40), outline=(140, 20, 20))

        if label:
            draw.rectangle([0, 0, size, 18], fill=(30, 38, 48))
            draw.text((6, 3), label, fill=(240, 245, 250))

        return img


def render_contact_sheet(
    renderer: FastGLBRenderer,
    clip_name: str,
    views: List[str],
    out_path: Path,
    n_cols: int = 8,
    cell_size: int = 192,
    show_bones: bool = False,
    title: str = "",
) -> None:
    clip = renderer.rig.clip_by_name(clip_name)
    n_frames = int(round(clip.duration * FPS))
    sample_frames = [int(round(i * n_frames / (n_cols - 1))) for i in range(n_cols)]

    header_h = 26 if title else 0
    W = n_cols * cell_size
    H = header_h + len(views) * cell_size
    sheet = Image.new("RGB", (W, H), (24, 30, 38))
    draw = ImageDraw.Draw(sheet)
    if title:
        draw.text((8, 6), title, fill=(240, 245, 250))

    for f_idx, f in enumerate(sample_frames):
        V, jpos = renderer.pose_mesh(clip_name, f)
        for v_idx, v in enumerate(views):
            lbl = f"{VIEWS[v][2]} f{f}/{n_frames}"
            tile = renderer.render_frame(V, jpos, v, size=cell_size, show_bones=show_bones, label=lbl)
            sheet.paste(tile, (f_idx * cell_size, header_h + v_idx * cell_size))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def render_multiview_gif(
    renderer: FastGLBRenderer,
    clip_name: str,
    views: List[str],
    out_path: Path,
    cell_size: int = 200,
    show_bones: bool = False,
) -> None:
    clip = renderer.rig.clip_by_name(clip_name)
    n_frames = int(round(clip.duration * FPS))
    frames_imgs = []
    # Exclude duplicate end frame for looping clips so GIF playback doesn't double-hold frame 0
    end_f = n_frames if clip.loop else n_frames + 1
    for f in range(end_f):
        V, jpos = renderer.pose_mesh(clip_name, f)
        strip = Image.new("RGB", (len(views) * cell_size, cell_size), (242, 245, 249))
        for i, v in enumerate(views):
            tile = renderer.render_frame(V, jpos, v, size=cell_size, show_bones=show_bones, label=f"{clip_name} | {VIEWS[v][2]} f{f:02d}")
            strip.paste(tile, (i * cell_size, 0))
        frames_imgs.append(np.array(strip))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    imageio.mimsave(out_path, frames_imgs, duration=1000.0 / FPS, loop=0)


def render_onion_and_trajectories(
    renderer: FastGLBRenderer,
    telemetry: dict,
    clip_name: str,
    out_path: Path,
    cell_size: int = 280,
) -> None:
    """側面とクォータービューでオニオンスキン＋ボーン＋手足/重心軌跡を合成描画する。"""
    clip = renderer.rig.clip_by_name(clip_name)
    n_frames = int(round(clip.duration * FPS))
    cd = telemetry["clips"][clip_name]
    ghost_frames = sorted(set(int(round(i * n_frames / 5.0)) for i in range(6)))

    views = ["side", "quarter", "front"]
    canvas = Image.new("RGB", (len(views) * cell_size, cell_size), (242, 245, 249))

    trajs = {
        "Foot_L": (np.array(cd["foot_l_sole_pos_m"]), (220, 40, 40)),
        "Foot_R": (np.array(cd["foot_r_sole_pos_m"]), (40, 100, 220)),
        "Hand_L": (np.array(cd["hand_l_pos_m"]), (230, 140, 20)),
        "Hand_R": (np.array(cd["hand_r_pos_m"]), (30, 170, 90)),
        "CoM":    (np.array(cd["com_pos_m"]), (150, 40, 200)),
    }

    for vi, v in enumerate(views):
        # Blend onion-skin frames
        acc = np.zeros((cell_size, cell_size, 3), dtype=np.float64)
        wsum = 0.0
        for gi, f in enumerate(ghost_frames):
            V, jpos = renderer.pose_mesh(clip_name, f)
            im = np.array(renderer.render_frame(V, jpos, v, size=cell_size, show_bones=(gi == len(ghost_frames) // 2)), dtype=np.float64)
            w = 0.35 if gi != len(ghost_frames) // 2 else 1.0
            acc += im * w
            wsum += w
        blended = Image.fromarray(np.clip(acc / wsum, 0, 255).astype(np.uint8))
        draw = ImageDraw.Draw(blended)

        # Draw trajectories
        for tname, (pts, col) in trajs.items():
            px, py, _ = renderer.project(pts, v, cell_size)
            poly = [(float(px[i]), float(py[i])) for i in range(len(px))]
            if len(poly) > 1:
                draw.line(poly, fill=col, width=2)
            # Mark start frame
            draw.ellipse([poly[0][0] - 3, poly[0][1] - 3, poly[0][0] + 3, poly[0][1] + 3], fill=col)

        draw.rectangle([0, 0, cell_size, 18], fill=(30, 38, 48))
        draw.text((6, 3), f"{clip_name} Onion+Traj ({VIEWS[v][2]})", fill=(240, 245, 250))
        if vi == 0:
            y0 = cell_size - 16
            x0 = 6
            for tname, (_, col) in trajs.items():
                draw.rectangle([x0, y0, x0 + 8, y0 + 8], fill=col)
                draw.text((x0 + 11, y0 - 2), tname, fill=(30, 38, 48))
                x0 += 54

        canvas.paste(blended, (vi * cell_size, 0))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path)


def render_telemetry_graphs(telemetry: dict, clip_name: str, out_path: Path, title_prefix: str = "") -> None:
    cd = telemetry["clips"][clip_name]
    n_frames = cd["frames"]
    f_arr = np.arange(n_frames + 1)

    fig, axes = plt.subplots(2, 2, figsize=(11, 6.5), dpi=120)
    fig.suptitle(f"{title_prefix} {clip_name} - Grounding, Belt Velocity, CoM & Angular Velocity", fontsize=12, fontweight="bold")

    # 1. Foot heights & stance phases
    ax = axes[0, 0]
    ax.plot(f_arr, cd["foot_l_min_y_vox"], "r-o", markersize=3, label="Foot_L min Y (vox)")
    ax.plot(f_arr, cd["foot_r_min_y_vox"], "b-s", markersize=3, label="Foot_R min Y (vox)")
    ax.axhline(0.0, color="k", linewidth=0.8, linestyle="--")
    ax.axhline(0.6, color="gray", linewidth=0.6, linestyle=":")
    for f in range(n_frames):
        if cd["foot_l_stance"][f] and cd["foot_l_stance"][f + 1]:
            ax.axvspan(f, f + 1, color="red", alpha=0.08)
        if cd["foot_r_stance"][f] and cd["foot_r_stance"][f + 1]:
            ax.axvspan(f, f + 1, color="blue", alpha=0.08)
    ax.set_title("Foot Height & Stance Phases")
    ax.set_xlabel("Frame")
    ax.set_ylabel("Height (vox)")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)

    # 2. Foot Z trajectory & velocity (stride / foot-slip)
    ax = axes[0, 1]
    fl_z = np.array(cd["foot_l_sole_pos_m"])[:, 2] * VPM
    fr_z = np.array(cd["foot_r_sole_pos_m"])[:, 2] * VPM
    ax.plot(f_arr, fl_z, "r-o", markersize=3, label="Foot_L Z (vox)")
    ax.plot(f_arr, fr_z, "b-s", markersize=3, label="Foot_R Z (vox)")
    ax.axhline(0.0, color="k", linewidth=0.6, linestyle="--")
    bs = cd["belt_and_slip"]
    subtitle = f"belt={bs.get('estimated_belt_speed_m_s', 0):.2f}m/s, slip={bs.get('max_cumulative_belt_slip_vox', bs.get('max_stationary_slip_vox', 0)):.2f}v"
    ax.set_title(f"Foot Forward/Back Z ({subtitle})", fontsize=9)
    ax.set_xlabel("Frame")
    ax.set_ylabel("Z (+Forward, vox)")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)

    # 3. CoM & Pelvis vertical/lateral shift
    ax = axes[1, 0]
    com = np.array(cd["com_pos_m"]) * VPM
    pel = np.array(cd["pelvis_pos_m"]) * VPM
    ax.plot(f_arr, com[:, 1] - com[0, 1], "m-", linewidth=2, label="CoM dY (vox)")
    ax.plot(f_arr, pel[:, 1] - pel[0, 1], "g--", linewidth=1.5, label="Pelvis dY (vox)")
    ax.plot(f_arr, com[:, 0], "c-.", linewidth=1.5, label="CoM X lateral (vox)")
    ax.axhline(0.0, color="k", linewidth=0.6, linestyle="--")
    ax.set_title("CoM & Pelvis Shift (Vertical / Lateral)")
    ax.set_xlabel("Frame")
    ax.set_ylabel("Displacement (vox)")
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)

    # 4. Joint Angular Velocity (top 5 active bones)
    ax = axes[1, 1]
    av = cd["angular_velocity_deg_per_frame"]
    top_bones = sorted(av.keys(), key=lambda b: max(av[b]) if av[b] else 0.0, reverse=True)[:5]
    f_step = np.arange(1, n_frames + 1)
    for b in top_bones:
        ax.plot(f_step, av[b], marker=".", markersize=3, label=f"{b} (max {max(av[b]):.1f}°)")
    ax.set_title("Top-5 Bone Angular Velocity (deg/frame)")
    ax.set_xlabel("Frame")
    ax.set_ylabel("deg/frame")
    ax.legend(fontsize=7)
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path)
    plt.close(fig)


def render_all_for_candidate(glb_path: Path, telemetry_path: Path, out_dir: Path, tag: str = "") -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    renderer = FastGLBRenderer(glb_path)
    telemetry = json.loads(telemetry_path.read_text(encoding="utf-8"))

    for cname in ("Idle", "Walk", "Dash", "Jump"):
        # 5-view contact sheet (Front, Side, Back, Front-3/4, Quarter)
        render_contact_sheet(
            renderer, cname, ["front", "side", "back", "front34", "quarter"],
            out_dir / f"contact_{cname}.png", n_cols=8, cell_size=160, show_bones=False,
            title=f"{tag} | {cname} - 5-View Contact Sheet"
        )
        # Compact bone-overlay sheet (Side + Quarter)
        render_contact_sheet(
            renderer, cname, ["side", "quarter"],
            out_dir / f"bones_{cname}.png", n_cols=8, cell_size=160, show_bones=True,
            title=f"{tag} | {cname} - Bone Overlay"
        )
        # Synchronized 3-view GIF (Front, Side, Quarter)
        render_multiview_gif(
            renderer, cname, ["front", "side", "quarter"],
            out_dir / f"anim_{cname}.gif", cell_size=192, show_bones=False,
        )
        # Onion skin + trajectories
        render_onion_and_trajectories(
            renderer, telemetry, cname, out_dir / f"onion_{cname}.png", cell_size=260,
        )
        # Telemetry graphs
        render_telemetry_graphs(
            telemetry, cname, out_dir / f"graphs_{cname}.png", title_prefix=tag,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--telemetry", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--tag", type=str, default="Candidate")
    args = parser.parse_args()
    render_all_for_candidate(args.glb, args.telemetry, args.out_dir, tag=args.tag)
    print(f"Rendered all visuals for {args.tag} -> {args.out_dir}")


if __name__ == "__main__":
    main()
