"""手打ちドット絵の正射影ビュー（正面・側面・上面）から静的プロップのボクセルを作る。

軸: x=正面の幅, y=奥行き(0が手前), z=高さ。各ビューは行0が上端。
  front : 列=x, 行=z（上が高い）
  side  : 列=y（左端が手前 y=0）, 行=z
  top   : 列=x, 行=y（最上段が奥 y=D-1）
"""

import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

TRANSPARENT = "."
SECTIONS = ("front", "side", "top", "depth")


def parse_prop_text(text: str) -> Dict:
    """`[front]` `[side]` `[top]` `[depth]` の区分を持つ手打ちドット絵テキストを読む。"""
    parsed: Dict = {}
    section = None
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        if line.startswith("#") and section is None:
            continue
        match = re.fullmatch(r"\[(\w+)\]", line.strip())
        if match:
            section = match.group(1)
            if section not in SECTIONS:
                raise ValueError(f"未知の区分 [{section}]")
            parsed[section] = {} if section == "depth" else []
            continue
        if section is None:
            raise ValueError(f"区分の外に行があります: {line!r}")
        if section == "depth":
            m = re.fullmatch(r"\s*(\S)\s*=\s*(\d+)\s*-\s*(\d+)\s*", line)
            if not m:
                raise ValueError(f"depth の書式が不正: {line!r}")
            parsed["depth"][m.group(1)] = (int(m.group(2)), int(m.group(3)))
        else:
            row, repeat = line.strip(), 1
            m = re.fullmatch(r"(\S+)\s+\*(\d+)", row)  # 「行 *N」でN行ぶん繰り返す
            if m:
                row, repeat = m.group(1), int(m.group(2))
                if repeat < 1:
                    raise ValueError(f"繰り返し回数は1以上: {line!r}")
            parsed[section].extend([row] * repeat)
    for name in ("front", "side", "top"):
        rows = parsed.get(name)
        if rows and len({len(r) for r in rows}) != 1:
            raise ValueError(f"{name} の行幅が揃っていません: {sorted({len(r) for r in rows})}")
    return parsed


def rows_to_indices(rows: Sequence[str], legend: Dict[str, int]) -> np.ndarray:
    out = np.zeros((len(rows), len(rows[0])), dtype=np.uint8)
    for r, row in enumerate(rows):
        for c, ch in enumerate(row):
            if ch == TRANSPARENT:
                continue
            if ch not in legend:
                raise ValueError(f"凡例にない文字 {ch!r} (行{r} 列{c})")
            out[r, c] = legend[ch]
    return out


def write_png_indices(indices: np.ndarray, palette: Sequence[Tuple[int, int, int]], path: Path,
                      scale: int = 1) -> None:
    """パレット番号配列を透過RGBAのPNGに書く（0=透明、番号は1始まり）。"""
    h, w = indices.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    for i, rgb in enumerate(palette, 1):
        rgba[indices == i] = (*rgb, 255)
    image = Image.fromarray(rgba, "RGBA")
    if scale > 1:
        image = image.resize((w * scale, h * scale), Image.NEAREST)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    image.save(path)


def read_png_indices(path: Path, palette: Sequence[Tuple[int, int, int]]) -> np.ndarray:
    rgba = np.asarray(Image.open(path).convert("RGBA"))
    lookup = {tuple(rgb): i for i, rgb in enumerate(palette, 1)}
    out = np.zeros(rgba.shape[:2], dtype=np.uint8)
    for (r, c), px in np.ndenumerate(rgba[..., 3] > 0):
        if px:
            key = tuple(int(v) for v in rgba[r, c, :3])
            if key not in lookup:
                raise ValueError(f"パレット外の色 {key} ({path} 行{r} 列{c})")
            out[r, c] = lookup[key]
    return out


def _xz(front: np.ndarray) -> np.ndarray:
    return front[::-1].T  # [x, z]


def _yz(side: np.ndarray) -> np.ndarray:
    return side[::-1].T  # [y, z]


def _xy(top: np.ndarray) -> np.ndarray:
    return top[::-1].T  # [x, y]


def voxelize_views(
    front: np.ndarray,
    side: np.ndarray,
    top: Optional[np.ndarray] = None,
    depth: Optional[Dict[int, Tuple[int, int]]] = None,
) -> np.ndarray:
    """ビューの輪郭の交差（Visual Hull）で形を決め、各面に元絵の色を貼る。

    depth を渡すと、正面の指定色の画素は y が範囲内の位置にだけボクセルを残す（背板や凹みの表現）。
    色の優先順位: 正面 > 上面 > 側面（x最大側）> 内部（正面色で埋める）。
    """
    if front.shape[0] != side.shape[0]:
        raise ValueError(f"front と side の高さが違います: {front.shape[0]} != {side.shape[0]}")
    fx, sy = _xz(front), _yz(side)
    width, height = fx.shape
    depth_y = sy.shape[0]
    hull = (fx > 0)[:, None, :] & (sy > 0)[None, :, :]
    if top is not None:
        if top.shape != (depth_y, width):
            raise ValueError(f"top の大きさが (奥行き{depth_y}, 幅{width}) と違います: {top.shape}")
        hull &= (_xy(top) > 0)[:, :, None]
    for color, (y0, y1) in (depth or {}).items():
        columns = fx == color
        for x, z in zip(*np.nonzero(columns)):
            hull[x, :y0, z] = False
            hull[x, y1 + 1:, z] = False

    checks = [("front", hull.any(axis=1), fx > 0), ("side", hull.any(axis=0), sy > 0)]
    if top is not None:
        checks.append(("top", hull.any(axis=2), _xy(top) > 0))
    for name, got, want in checks:
        if not np.array_equal(got, want):
            extra = int((want & ~got).sum())
            raise ValueError(f"{name} ビューの輪郭が他のビューと矛盾しています（描いたのに立体に無い画素 {extra} 個）")

    grid = np.zeros((width, depth_y, height), dtype=np.uint8)
    xs, ys, zs = np.nonzero(hull)
    grid[xs, ys, zs] = fx[xs, zs]
    for y, z in zip(*np.nonzero(hull.any(axis=0))):
        x = np.nonzero(hull[:, y, z])[0].max()
        grid[x, y, z] = sy[y, z]
    if top is not None:
        tx = _xy(top)
        for x, y in zip(*np.nonzero(hull.any(axis=2))):
            z = np.nonzero(hull[x, y, :])[0].max()
            grid[x, y, z] = tx[x, y]
    for x, z in zip(*np.nonzero(hull.any(axis=1))):
        y = np.nonzero(hull[x, :, z])[0].min()
        grid[x, y, z] = fx[x, z]
    return grid
