"""MagicaVoxel .vox binary reader/writer and Froxel-compatible orthographic renderer.

Coordinate convention (matching Froxel v0.4.0 src/tools/silhouette.rs):
  - Grid shape: (Sx, Sy, Sz) with x in [0, Sx), y in [0, Sy), z in [0, Sz).
  - +X: right (when viewing front), +Y: back (model faces -Y), +Z: up (z=0 is ground).
  - Palette index 0 = empty, 1..255 = solid RGBA color.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image


# Froxel Side::axes() exact mapping: [(u_axis, u_sign), (v_axis, v_sign), (d_axis, d_toward_camera)]
VIEW_AXES: Dict[str, Tuple[Tuple[int, int], Tuple[int, int], Tuple[int, int]]] = {
    "front":  ((0,  1), (2, -1), (1, -1)),
    "back":   ((0, -1), (2, -1), (1,  1)),
    "left":   ((1,  1), (2, -1), (0,  1)),
    "right":  ((1, -1), (2, -1), (0, -1)),
    "top":    ((0,  1), (1, -1), (2,  1)),
    "bottom": ((0, -1), (1, -1), (2, -1)),
}


def _pack_chunk(tag: bytes, content: bytes, children: bytes = b"") -> bytes:
    assert len(tag) == 4
    return tag + struct.pack("<II", len(content), len(children)) + content + children


def write_vox(path: Path, grid: np.ndarray, palette: Sequence[Tuple[int, int, int]]) -> None:
    """Write a 3D uint8 voxel grid (Sx, Sy, Sz) and palette (index 1..N) to a MagicaVoxel .vox file.

    Palette slot 0 is empty; palette[0] maps to slot 1, palette[k-1] maps to slot k.
    """
    sx, sy, sz = grid.shape
    if sx > 256 or sy > 256 or sz > 256:
        raise ValueError(f"MagicaVoxel .vox supports max 256 per axis, got {grid.shape}")

    xs, ys, zs = np.nonzero(grid)
    vals = grid[xs, ys, zs]
    n_voxels = len(vals)

    size_content = struct.pack("<III", sx, sy, sz)

    xyzi_buf = bytearray(4 + 4 * n_voxels)
    struct.pack_into("<I", xyzi_buf, 0, n_voxels)
    if n_voxels > 0:
        packed = np.empty((n_voxels, 4), dtype=np.uint8)
        packed[:, 0] = xs.astype(np.uint8)
        packed[:, 1] = ys.astype(np.uint8)
        packed[:, 2] = zs.astype(np.uint8)
        packed[:, 3] = vals.astype(np.uint8)
        xyzi_buf[4:] = packed.tobytes()

    rgba_buf = bytearray(256 * 4)
    for idx in range(255):
        if idx < len(palette):
            r, g, b = palette[idx]
        else:
            r, g, b = (128, 128, 128)
        struct.pack_into("<BBBB", rgba_buf, idx * 4, int(r), int(g), int(b), 255)
    # 256th entry (unused in MV spec, slot 0 is empty)
    struct.pack_into("<BBBB", rgba_buf, 255 * 4, 0, 0, 0, 0)

    children = (
        _pack_chunk(b"SIZE", size_content)
        + _pack_chunk(b"XYZI", bytes(xyzi_buf))
        + _pack_chunk(b"RGBA", bytes(rgba_buf))
    )
    main_chunk = _pack_chunk(b"MAIN", b"", children)

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"VOX ")
        f.write(struct.pack("<I", 150))
        f.write(main_chunk)


def write_empty_palette_vox(path: Path, palette: Sequence[Tuple[int, int, int]]) -> None:
    """Write a minimal .vox with 1 dummy voxel or empty-ready palette; Froxel clears/replaces on carve."""
    # MagicaVoxel requires at least 1x1x1 SIZE; we can leave 0 voxels in XYZI so Froxel loads the palette cleanly.
    grid = np.zeros((1, 1, 1), dtype=np.uint8)
    write_vox(path, grid, palette)


def read_vox(path: Path) -> Tuple[np.ndarray, List[Tuple[int, int, int]], Tuple[int, int, int]]:
    """Read a single-model MagicaVoxel .vox file written by Froxel or write_vox.

    Returns:
      grid: uint8 array of shape (Sx, Sy, Sz) in local model coordinates
      palette: list of 255 (R, G, B) tuples for slots 1..255
      origin: (ox, oy, oz) world cell of local (0, 0, 0) if nTRN is present, else (0, 0, 0)
    """
    data = path.read_bytes()
    if data[:4] != b"VOX ":
        raise ValueError(f"Not a VOX file: {path}")

    pos = 8
    size = (0, 0, 0)
    voxels_raw: List[Tuple[int, int, int, int]] = []
    palette: List[Tuple[int, int, int]] = [(128, 128, 128)] * 255
    trn_translations: List[Tuple[int, int, int]] = []

    def parse_dict(buf: bytes, offset: int) -> Tuple[Dict[str, str], int]:
        count = struct.unpack_from("<I", buf, offset)[0]
        offset += 4
        d: Dict[str, str] = {}
        for _ in range(count):
            klen = struct.unpack_from("<I", buf, offset)[0]
            offset += 4
            k = buf[offset : offset + klen].decode("utf-8", errors="replace")
            offset += klen
            vlen = struct.unpack_from("<I", buf, offset)[0]
            offset += 4
            v = buf[offset : offset + vlen].decode("utf-8", errors="replace")
            offset += vlen
            d[k] = v
        return d, offset

    def parse_chunks(start: int, end: int) -> None:
        nonlocal size, palette
        p = start
        while p + 12 <= end:
            tag = data[p : p + 4]
            content_sz, child_sz = struct.unpack_from("<II", data, p + 4)
            c_start = p + 12
            c_end = c_start + content_sz
            if tag == b"SIZE":
                size = struct.unpack_from("<III", data, c_start)
            elif tag == b"XYZI":
                n = struct.unpack_from("<I", data, c_start)[0]
                arr = np.frombuffer(data, dtype=np.uint8, count=n * 4, offset=c_start + 4).reshape(n, 4)
                for row in arr:
                    voxels_raw.append((int(row[0]), int(row[1]), int(row[2]), int(row[3])))
            elif tag == b"RGBA":
                arr = np.frombuffer(data, dtype=np.uint8, count=256 * 4, offset=c_start).reshape(256, 4)
                palette = [(int(arr[i, 0]), int(arr[i, 1]), int(arr[i, 2])) for i in range(255)]
            elif tag == b"nTRN":
                off = c_start + 4  # node_id
                _, off = parse_dict(data, off)  # node_attrs
                child_id, reserved_id, layer_id, num_frames = struct.unpack_from("<iiii", data, off)
                off += 16
                if num_frames > 0:
                    fdict, off = parse_dict(data, off)
                    if "_t" in fdict:
                        parts = [int(x) for x in fdict["_t"].split()]
                        if len(parts) == 3:
                            trn_translations.append((parts[0], parts[1], parts[2]))
            if child_sz > 0:
                parse_chunks(c_end, c_end + child_sz)
            p = c_end + child_sz

    parse_chunks(pos, len(data))
    sx, sy, sz = size
    grid = np.zeros((sx, sy, sz), dtype=np.uint8)
    for x, y, z, c in voxels_raw:
        if 0 <= x < sx and 0 <= y < sy and 0 <= z < sz:
            grid[x, y, z] = c

    # Reconstruct Froxel world origin from nTRN center translation if present
    origin = (0, 0, 0)
    if trn_translations:
        # Last non-root nTRN is typically the model node (root group has (0,0,0) or omitted)
        tx, ty, tz = trn_translations[-1]
        origin = (tx - sx // 2, ty - sy // 2, tz - sz // 2)
    return grid, palette, origin


def render_orthographic_view(
    grid: np.ndarray,
    palette: Sequence[Tuple[int, int, int]],
    view: str,
) -> Tuple[Image.Image, Image.Image]:
    """Render exact orthographic RGBA color image and grayscale depth map matching Froxel Side::axes().

    Depth encoding:
      - White (255) = nearest (step = 0)
      - Black (0)   = farthest (step = nd)
      - Background  = alpha 0 (transparent RGBA)
    """
    (au, su), (av, sv), (ad, sd) = VIEW_AXES[view]
    dims = grid.shape
    nu, nv, nd = dims[au], dims[av], dims[ad]

    color_img = np.zeros((nv, nu, 4), dtype=np.uint8)
    depth_img = np.zeros((nv, nu, 4), dtype=np.uint8)

    # Permute grid into (u, v, d)
    perm = np.transpose(grid, (au, av, ad))
    if su < 0:
        perm = perm[::-1, :, :]
    if sv < 0:
        perm = perm[:, ::-1, :]
    if sd > 0:
        # Camera at high d -> step=0 is index nd-1
        perm = perm[:, :, ::-1]

    # Now perm has shape (cols=nu, rows=nv, depth=nd), where d=0 is closest to camera
    occupied = perm > 0
    has_hit = occupied.any(axis=2)
    first_step = np.argmax(occupied, axis=2)  # (nu, nv)

    us, vs = np.nonzero(has_hit)
    steps = first_step[us, vs]
    slots = perm[us, vs, steps]

    pal_arr = np.zeros((256, 3), dtype=np.uint8)
    for i, rgb in enumerate(palette[:255]):
        pal_arr[i + 1] = rgb

    rgbs = pal_arr[slots]
    # Note: image array is (row=v, col=u)
    color_img[vs, us, :3] = rgbs
    color_img[vs, us, 3] = 255

    # Exact depth: surface lies at front face of voxel `step`, with near=0, far=nd
    # Map step in [0, nd] -> luma = round(255 * (1 - step / nd))
    luma = np.clip(np.round(255.0 * (1.0 - steps.astype(np.float64) / float(nd))), 0, 255).astype(np.uint8)
    depth_img[vs, us, 0] = luma
    depth_img[vs, us, 1] = luma
    depth_img[vs, us, 2] = luma
    depth_img[vs, us, 3] = 255

    return Image.fromarray(color_img, mode="RGBA"), Image.fromarray(depth_img, mode="RGBA")
