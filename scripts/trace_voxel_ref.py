"""参考画像（等角ボクセルアートの正面・側面・上面）を格子へ写し取り、手打ち用の4面図 .txt の下書きにする補助。

Claude が目で読み取る手作業の代わりに、色を最近傍の凡例文字へ分類し、3面の輪郭が矛盾しないよう
Visual Hull へ収縮させる。出来た .txt は人（エージェント）が直す前提の下書き。
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

BG = np.array([17, 27, 46])
# 参考画像の代表色 → 凡例文字（葉: H=ハイライト M=明 l=中 m=暗 / 幹: B=明 k=中 b=暗）
PROTOTYPES = {"H": (190, 225, 70), "M": (95, 170, 45), "l": (60, 125, 40), "m": (28, 78, 30),
              "B": (150, 92, 56), "k": (112, 68, 42), "b": (72, 42, 30)}
CHARS = list(PROTOTYPES)
PROTO = np.array([PROTOTYPES[c] for c in CHARS], dtype=float)


def classify(img: Image.Image) -> np.ndarray:
    """画素ごとに文字 index（-1=背景）。"""
    a = np.asarray(img.convert("RGB"), dtype=float)
    out = np.argmin(((a[:, :, None, :] - PROTO[None, None]) ** 2).sum(-1), axis=2)
    out[np.linalg.norm(a - BG, axis=2) < 40] = -1
    return out


def to_grid(cls: np.ndarray, w: int, h: int) -> np.ndarray:
    """外接矩形を w x h へ縮小（セル内の多数決。背景が過半なら空）。"""
    ys, xs = np.nonzero(cls >= 0)
    cls = cls[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    H, W = cls.shape
    grid = np.full((h, w), -1, dtype=int)
    for r in range(h):
        for c in range(w):
            cell = cls[r * H // h:max((r + 1) * H // h, r * H // h + 1), c * W // w:max((c + 1) * W // w, c * W // w + 1)]
            filled = cell[cell >= 0]
            if filled.size * 2 > cell.size:
                grid[r, c] = np.bincount(filled, minlength=len(CHARS)).argmax()
    return grid


def make_consistent(front, side, top):
    """front[z,x] / side[z,y] / top[行,x]（True=描いた）を Visual Hull の射影まで収縮して矛盾をなくす。
    上面は行0=奥（y が大きい側）なので、y 軸に合わせて上下を反転して扱う。"""
    top = top[::-1]
    for _ in range(50):
        hull = front.T[:, None, :] & side.T[None, :, :] & top.T[:, :, None]  # [x,y,z]
        nf, ns, nt = hull.any(axis=1).T, hull.any(axis=0).T, hull.any(axis=2).T
        if (nf == front).all() and (ns == side).all() and (nt == top).all():
            return front, side, top[::-1]
        front, side, top = nf, ns, nt
    return front, side, top[::-1]


def text(grid, keep, pad=0):
    return ["." * pad + "".join(CHARS[v] if keep[r, c] else "." for c, v in enumerate(row)) + "." * pad
            for r, row in enumerate(grid)]


def trace(ref_dir: Path, name: str, w: int, d: int, h: int, pad_w: int, out: Path, header: str):
    views = {k: to_grid(classify(Image.open(ref_dir / f"{name}_{k}.png")), *dim)
             for k, dim in (("front", (w, h)), ("side", (d, h)), ("top", (w, d)))}
    keep = make_consistent(*(views[k] >= 0 for k in ("front", "side", "top")))
    lines = [header]
    for k, kp in zip(("front", "side", "top"), keep):
        lines.append(f"[{k}]")
        lines += text(views[k], kp, pad_w if k != "side" else 0)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    trace(root / "outputs" / "tree_ab" / "reference", "tree_voxel_art_gpt", 28, 24, 36, 2,
          root / "configs" / "harbor_town_pixel_art" / "tree_b.txt",
          "# 木B 32 x 24 x 36 vox。GPT 参考画像（outputs/tree_ab/reference）を scripts/trace_voxel_ref.py で格子へ写し取った下書き。")
    print("ok")
