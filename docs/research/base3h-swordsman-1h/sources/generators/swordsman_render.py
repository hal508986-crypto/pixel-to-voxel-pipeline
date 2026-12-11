#!/usr/bin/env python3
"""片手剣士 GLB 用の多視点レンダラー・コンタクトシート・剣先軌跡・速度グラフ・GIF生成ツール。

全候補・全ラウンドで完全に同一のカメラ・照明・投影・スケール・再生速度(24fps)でレンダリングする。
対応視点: front, side, back, front34, quarter, top
"""
from __future__ import annotations

import argparse
import io
import json
import math
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import imageio.v2 as imageio
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw
from pygltflib import GLTF2

FPS = 24.0
VPM = 70.0

# 統一カメラプリセット: (azimuth_deg from +Z toward +X, elevation_deg, label)
VIEWS: Dict[str, Tuple[float, float, str]] = {
    "front":   (0.0,   6.0,  "Front"),
    "side":    (90.0,  6.0,  "Side-L"),
    "side_r":  (-90.0, 6.0,  "Side-R"),
    "back":    (180.0, 6.0,  "Back"),
    "front34": (35.0,  16.0, "Front-3/4"),
    "quarter": (45.0,  32.0, "Quarter"),
    "quarter_r": (-45.0, 32.0, "Quarter-R"),
    "top":     (0.0,   82.0, "Top"),
}

BONE_EDGES = [
    ("Root", "Pelvis"), ("Pelvis", "Spine"), ("Spine", "Head"),
    ("Spine", "UpperArm_L"), ("UpperArm_L", "Forearm_L"), ("Forearm_L", "Hand_L"),
    ("Spine", "UpperArm_R"), ("UpperArm_R", "Forearm_R"), ("Forearm_R", "Hand_R"),
    ("Hand_R", "Weapon_R"),
    ("Pelvis", "Thigh_L"), ("Thigh_L", "Shin_L"), ("Shin_L", "Foot_L"),
    ("Pelvis", "Thigh_R"), ("Thigh_R", "Shin_R"), ("Shin_R", "Foot_R"),
]


class SwordsmanRenderer:
    """片手剣士 GLB を直交投影＋スタジオライティング＋剣先軌跡オーバーレイで高速描画する。"""

    def __init__(self, glb_path: Path, repo_root: Path):
        scripts_dir = str((repo_root / "scripts").resolve())
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import gltf_rig_eval as rig_eval
        self._rig_eval = rig_eval

        self.glb_path = glb_path
        self.rig = rig_eval.load_rig(glb_path)
        self.gltf = GLTF2().load(str(glb_path))
        blob = self.gltf.binary_blob()

        img_bv = self.gltf.bufferViews[self.gltf.images[0].bufferView]
        pal_img = Image.open(io.BytesIO(blob[img_bv.byteOffset:img_bv.byteOffset + img_bv.byteLength])).convert("RGB")
        self.palette = np.array(pal_img, dtype=np.float32)[0] / 255.0

        self.P = self.rig.positions.astype(np.float64)
        self.dj = self.rig.dominant_joint()
        self.vert_groups = {int(j): np.flatnonzero(self.dj == j) for j in np.unique(self.dj)}
        self.jname = {j: self.rig.names[n] for j, n in enumerate(self.rig.joints)}
        self.name_to_j = {v: k for k, v in self.jname.items()}
        self.name_to_node = {nm: i for i, nm in enumerate(self.rig.names)}

        tris, tri_colors = [], []
        v_offset = 0
        for prim in self.gltf.meshes[0].primitives:
            pos_acc = self.gltf.accessors[prim.attributes.POSITION]
            uv_acc = self.gltf.accessors[prim.attributes.TEXCOORD_0]
            idx_acc = self.gltf.accessors[prim.indices]

            uv_bv = self.gltf.bufferViews[uv_acc.bufferView]
            uvs = np.frombuffer(blob, np.float32, count=uv_acc.count * 2, offset=uv_bv.byteOffset + (uv_acc.byteOffset or 0)).reshape(-1, 2)
            idx_bv = self.gltf.bufferViews[idx_acc.bufferView]
            idxs = np.frombuffer(blob, np.uint16, count=idx_acc.count, offset=idx_bv.byteOffset + (idx_acc.byteOffset or 0)).reshape(-1, 3).astype(np.int32)

            p_idx = np.clip((uvs[idxs[:, 0], 0] * 256.0).astype(np.int32), 0, 255)
            tri_colors.append(self.palette[p_idx])
            tris.append(idxs + v_offset)
            v_offset += pos_acc.count

        self.tris = np.vstack(tris)
        self.tri_colors = np.vstack(tri_colors)

    def pose_mesh(self, clip_name: str, frame_f: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        clip = self.rig.clip_by_name(clip_name)
        t = float(frame_f) / FPS
        W = self._rig_eval.pose_world(self.rig, clip, t)
        SK = self._rig_eval.skin_matrices(self.rig, W)
        V = np.empty_like(self.P)
        for j, idx in self.vert_groups.items():
            V[idx] = self._rig_eval.transform_points(SK[j], self.P[idx])
        jpos = np.array([W[n, :3, 3] for n in self.rig.joints], dtype=np.float64)
        return V, jpos, W

    @staticmethod
    def _camera_basis(az_deg: float, el_deg: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        az, el = math.radians(az_deg), math.radians(el_deg)
        cam_dir = np.array([math.sin(az) * math.cos(el), math.sin(el), math.cos(az) * math.cos(el)], dtype=np.float64)
        up_ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        right = np.cross(up_ref, cam_dir)
        rn = np.linalg.norm(right)
        right = right / rn if rn > 1e-6 else np.array([1.0, 0.0, 0.0])
        up = np.cross(cam_dir, right)
        return right, up, cam_dir

    def project(self, pts: np.ndarray, view: str, size: int = 240, scale_m: float = 2.65, target_y: float = 0.88) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        az, el, _ = VIEWS[view]
        right, up, cam_dir = self._camera_basis(az, el)
        rel = pts - np.array([0.0, target_y, 0.0])
        x = rel @ right
        y = rel @ up
        z = rel @ cam_dir
        px = (x / scale_m + 0.5) * size
        py = (0.5 - y / scale_m) * size
        return px, py, z

    def render_frame(
        self,
        V: np.ndarray,
        jpos: np.ndarray,
        view: str,
        size: int = 240,
        show_bones: bool = False,
        tip_trail: Optional[np.ndarray] = None,
        grip_trail: Optional[np.ndarray] = None,
        bg_color: Tuple[int, int, int] = (240, 244, 248),
        label: Optional[str] = None,
        scale_m: float = 2.65,
    ) -> Image.Image:
        az, el, _ = VIEWS[view]
        _, _, cam_dir = self._camera_basis(az, el)

        img = Image.new("RGB", (size, size), bg_color)
        draw = ImageDraw.Draw(img)

        # 地面グリッド Y=0
        for g in np.linspace(-1.0, 1.0, 9):
            for seg in (np.array([[g, 0.0, -1.0], [g, 0.0, 1.0]]), np.array([[-1.0, 0.0, g], [1.0, 0.0, g]])):
                gx, gy, _ = self.project(seg, view, size, scale_m=scale_m)
                col = (200, 208, 218) if abs(g) > 1e-4 else (160, 174, 192)
                draw.line([(float(gx[0]), float(gy[0])), (float(gx[1]), float(gy[1]))], fill=col, width=1)

        # 接地影
        pel = jpos[self.name_to_j["Pelvis"]]
        sh_ang = np.linspace(0, 2 * math.pi, 24)
        sh_r = 0.24 * max(0.55, 1.0 - max(0.0, pel[1] - 0.57) * 0.6)
        sh_pts = np.stack([pel[0] + sh_r * np.cos(sh_ang), np.zeros_like(sh_ang), pel[2] + sh_r * np.sin(sh_ang)], axis=1)
        sx, sy, _ = self.project(sh_pts, view, size, scale_m=scale_m)
        draw.polygon([(float(sx[i]), float(sy[i])) for i in range(len(sh_ang))], fill=(212, 218, 226))

        # メッシュ描画（Painter's algorithm）
        v0, v1, v2 = V[self.tris[:, 0]], V[self.tris[:, 1]], V[self.tris[:, 2]]
        fn = np.cross(v1 - v0, v2 - v0)
        fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-9)
        vis = (fn @ cam_dir) > 0.0
        if np.any(vis):
            tv0, tv1, tv2 = v0[vis], v1[vis], v2[vis]
            tfn = fn[vis]
            tcol = self.tri_colors[vis]
            order = np.argsort(((tv0 + tv1 + tv2) / 3.0) @ cam_dir)

            l_key = np.array([0.38, 0.78, 0.49], dtype=np.float64); l_key /= np.linalg.norm(l_key)
            l_fill = np.array([-0.5, 0.3, -0.4], dtype=np.float64); l_fill /= np.linalg.norm(l_fill)
            diff = np.clip(tfn @ l_key, 0.0, 1.0) * 0.46 + np.clip(tfn @ l_fill, 0.0, 1.0) * 0.14 + 0.54
            shaded = np.clip(tcol * diff[:, None] * 255.0, 0, 255).astype(np.uint8)

            all_v = np.concatenate([tv0, tv1, tv2], axis=0)
            px, py, _ = self.project(all_v, view, size, scale_m=scale_m)
            nv = len(tv0)
            px0, px1, px2 = px[:nv], px[nv:2 * nv], px[2 * nv:]
            py0, py1, py2 = py[:nv], py[nv:2 * nv], py[2 * nv:]
            for idx in order:
                c = (int(shaded[idx, 0]), int(shaded[idx, 1]), int(shaded[idx, 2]))
                draw.polygon([(float(px0[idx]), float(py0[idx])), (float(px1[idx]), float(py1[idx])), (float(px2[idx]), float(py2[idx]))], fill=c)

        # グリップ軌跡（シアン）
        if grip_trail is not None and len(grip_trail) >= 2:
            tx, ty, _ = self.project(grip_trail, view, size, scale_m=scale_m)
            for i in range(len(grip_trail) - 1):
                draw.line([(float(tx[i]), float(ty[i])), (float(tx[i + 1]), float(ty[i + 1]))], fill=(32, 168, 220), width=2)

        # 剣先軌跡（オレンジ〜クリムゾン）
        if tip_trail is not None and len(tip_trail) >= 2:
            tx, ty, _ = self.project(tip_trail, view, size, scale_m=scale_m)
            n_seg = len(tip_trail) - 1
            for i in range(n_seg):
                u = i / float(max(1, n_seg - 1))
                col = (int(255), int(150 * (1.0 - u) + 30), int(30))
                draw.line([(float(tx[i]), float(ty[i])), (float(tx[i + 1]), float(ty[i + 1]))], fill=col, width=3)
            # 先端ドット
            draw.ellipse([float(tx[-1]) - 3, float(ty[-1]) - 3, float(tx[-1]) + 3, float(ty[-1]) + 3], fill=(230, 20, 40))

        # 骨格オーバーレイ
        if show_bones:
            bx, by, _ = self.project(jpos, view, size, scale_m=scale_m)
            for a, b in BONE_EDGES:
                if a in self.name_to_j and b in self.name_to_j:
                    ia, ib = self.name_to_j[a], self.name_to_j[b]
                    col = (20, 120, 220) if b == "Weapon_R" else (220, 48, 48)
                    draw.line([(float(bx[ia]), float(by[ia])), (float(bx[ib]), float(by[ib]))], fill=col, width=2)
            for j in range(len(jpos)):
                x, y = float(bx[j]), float(by[j])
                draw.ellipse([x - 2.5, y - 2.5, x + 2.5, y + 2.5], fill=(255, 220, 40), outline=(140, 20, 20))

        if label:
            draw.rectangle([0, 0, size, 18], fill=(26, 34, 46))
            draw.text((5, 3), label, fill=(240, 245, 250))
        return img


def render_clip_contact_sheet(
    renderer: SwordsmanRenderer,
    clip_name: str,
    telemetry: Optional[dict],
    out_path: Path,
    views: List[str] = ("quarter", "front", "side", "top"),
    frames_override: Optional[List[Tuple[int, str]]] = None,
    n_cols: int = 8,
    cell_size: int = 192,
    show_bones: bool = False,
    show_trail: bool = True,
    title: str = "",
) -> None:
    clip = renderer.rig.clip_by_name(clip_name)
    n_frames = int(round(clip.duration * FPS))
    if frames_override is not None:
        sample_list = frames_override
    else:
        sample_list = [(int(round(i * n_frames / max(1, n_cols - 1))), f"f{int(round(i * n_frames / max(1, n_cols - 1)))}") for i in range(n_cols)]

    tip_all = np.asarray(telemetry[clip_name]["blade_tip_xyz"], dtype=np.float64) if telemetry and clip_name in telemetry else None
    grip_all = np.asarray(telemetry[clip_name]["grip_xyz"], dtype=np.float64) if telemetry and clip_name in telemetry else None

    header_h = 26 if title else 0
    W = len(sample_list) * cell_size
    H = header_h + len(views) * cell_size
    sheet = Image.new("RGB", (W, H), (22, 28, 36))
    draw = ImageDraw.Draw(sheet)
    if title:
        draw.text((8, 6), title, fill=(240, 245, 250))

    for col_i, (fi, flbl) in enumerate(sample_list):
        V, jpos, _ = renderer.pose_mesh(clip_name, fi)
        t_trail = tip_all[:fi + 1] if (show_trail and tip_all is not None and fi >= 1) else None
        g_trail = grip_all[:fi + 1] if (show_trail and grip_all is not None and fi >= 1) else None
        for row_i, v in enumerate(views):
            lbl = f"{flbl} ({VIEWS[v][2]})"
            tile = renderer.render_frame(V, jpos, v, size=cell_size, show_bones=show_bones, tip_trail=t_trail, grip_trail=g_trail, label=lbl)
            sheet.paste(tile, (col_i * cell_size, header_h + row_i * cell_size))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_path)


def render_clip_gif(
    renderer: SwordsmanRenderer,
    clip_name: str,
    telemetry: Optional[dict],
    out_path: Path,
    views: List[str] = ("quarter", "side", "front"),
    cell_size: int = 200,
    tag: str = "",
    show_trail: bool = True,
) -> None:
    clip = renderer.rig.clip_by_name(clip_name)
    n_frames = int(round(clip.duration * FPS))
    tip_all = np.asarray(telemetry[clip_name]["blade_tip_xyz"], dtype=np.float64) if telemetry and clip_name in telemetry else None
    grip_all = np.asarray(telemetry[clip_name]["grip_xyz"], dtype=np.float64) if telemetry and clip_name in telemetry else None

    frames_imgs = []
    # 非ループクリップは終端ポーズを少しホールドして視認性を高める
    f_seq = list(range(n_frames + 1)) if not clip.loop else list(range(n_frames))
    if not clip.loop:
        f_seq += [n_frames] * 6

    for fi in f_seq:
        V, jpos, _ = renderer.pose_mesh(clip_name, fi)
        t_trail = tip_all[max(0, fi - 8):fi + 1] if (show_trail and tip_all is not None and fi >= 1) else None
        g_trail = grip_all[max(0, fi - 8):fi + 1] if (show_trail and grip_all is not None and fi >= 1) else None
        strip = Image.new("RGB", (len(views) * cell_size, cell_size), (240, 244, 248))
        for i, v in enumerate(views):
            lbl = f"{tag} {clip_name} f{fi:02d}/{n_frames} ({VIEWS[v][2]})"
            tile = renderer.render_frame(V, jpos, v, size=cell_size, tip_trail=t_trail, grip_trail=g_trail, label=lbl)
            strip.paste(tile, (i * cell_size, 0))
        frames_imgs.append(np.array(strip))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    imageio.mimsave(out_path, frames_imgs, duration=1000.0 / FPS, loop=0)


def render_blade_speed_summary(telemetry: dict, out_path: Path, title: str = "") -> None:
    """全攻撃・防御クリップの剣先速度グラフを1枚の図にまとめる。"""
    attack_clips = [c for c in ("Sword_Slash_01", "Sword_Slash_02", "Sword_Slash_03", "Sword_Combo", "Sword_Thrust", "Sword_Guard") if c in telemetry]
    if not attack_clips:
        return
    fig, axes = plt.subplots(2, 3, figsize=(13, 6.5), dpi=110)
    axes = axes.flatten()
    for idx, cname in enumerate(attack_clips):
        ax = axes[idx]
        spd = telemetry[cname]["blade_tip_speed_m_s"]
        xs = np.arange(1, len(spd) + 1)
        ax.plot(xs, spd, color="#e6452e", linewidth=2.0, label="Blade Tip Speed (m/s)")
        ax.fill_between(xs, 0, spd, color="#e6452e", alpha=0.16)
        if spd:
            pk_i = int(np.argmax(spd))
            ax.scatter([xs[pk_i]], [spd[pk_i]], color="#b01020", zorder=5)
            ax.annotate(f"Peak {spd[pk_i]:.1f} m/s (f{xs[pk_i]})", xy=(xs[pk_i], spd[pk_i]),
                        xytext=(4, 4), textcoords="offset points", fontsize=8)
        ax.set_title(cname, fontsize=10, fontweight="bold")
        ax.set_xlabel("Frame (24fps)", fontsize=8)
        ax.set_ylabel("m/s", fontsize=8)
        ax.grid(True, alpha=0.3)
        ax.set_ylim(0, max(12.0, (max(spd) if spd else 1.0) * 1.18))
    for j in range(len(attack_clips), len(axes)):
        axes[j].axis("off")
    if title:
        fig.suptitle(title, fontsize=12, fontweight="bold")
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def render_preview_bundle(glb_path: Path, telemetry_path: Path, repo_root: Path, out_dir: Path, tag: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    renderer = SwordsmanRenderer(glb_path, repo_root)
    telemetry = json.loads(telemetry_path.read_text(encoding="utf-8"))

    target_clips = [
        "Sword_Idle", "Sword_Walk", "Sword_Dash",
        "Sword_Slash_01", "Sword_Slash_02", "Sword_Slash_03",
        "Sword_Combo", "Sword_Thrust", "Sword_Guard",
    ]
    for cname in target_clips:
        if renderer.rig.clip_by_name(cname) is None:
            continue
        is_atk = cname in ("Sword_Slash_01", "Sword_Slash_02", "Sword_Slash_03", "Sword_Combo", "Sword_Thrust")
        n_cols = 10 if cname == "Sword_Combo" else 7
        views = ["quarter", "front", "side", "top"] if is_atk else ["quarter", "front", "side"]
        render_clip_contact_sheet(
            renderer, cname, telemetry, out_dir / f"sheet_{cname}.png",
            views=views, n_cols=n_cols, cell_size=176, show_bones=False, show_trail=is_atk,
            title=f"{tag} | {cname}",
        )
    # 代表クリップのGIFと速度グラフ
    for cname in ("Sword_Idle", "Sword_Slash_01", "Sword_Combo", "Sword_Thrust", "Sword_Guard"):
        if renderer.rig.clip_by_name(cname) is not None:
            is_atk = cname not in ("Sword_Idle", "Sword_Guard")
            render_clip_gif(renderer, cname, telemetry, out_dir / f"anim_{cname}.gif",
                            views=["quarter", "side", "front"], cell_size=180, tag=tag, show_trail=is_atk)
    render_blade_speed_summary(telemetry, out_dir / "blade_speed_graphs.png", title=f"{tag} - Blade Tip Speed Profiles")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--glb", type=Path, required=True)
    parser.add_argument("--telemetry", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--tag", type=str, default="Swordsman")
    args = parser.parse_args()
    render_preview_bundle(args.glb, args.telemetry, args.repo_root, args.out_dir, args.tag)
    print(f"Rendered preview bundle for {args.tag} -> {args.out_dir}")
