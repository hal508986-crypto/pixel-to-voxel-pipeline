"""16-Byte 量子化 Box16 ABI・ステートレス演出関数・96Hz 決定論/残留ゼロ検証ユーティリティ。

ARCANA 四境魔術録の 16-byte Box 契約および `(prev24, cur24]` SRPG タイル着弾分離パターンを
`research/combat_vfx/` 共通の Python 検証・プロトタイピング基盤へ移植したモジュール。
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

VOX_PER_METER = 70.0
MAX_BUCKETS = 8
DEFAULT_MAX_CUBES = 3000
BOX16_STRUCT = struct.Struct("<3h3H3bB")
assert BOX16_STRUCT.size == 16


@dataclass(frozen=True)
class Box16:
    x: int
    y: int
    z: int
    sx: int
    sy: int
    sz: int
    ax: int
    ay: int
    az: int
    bucket: int

    def to_bytes(self) -> bytes:
        return BOX16_STRUCT.pack(
            self.x, self.y, self.z,
            self.sx, self.sy, self.sz,
            self.ax, self.ay, self.az,
            self.bucket,
        )

    @classmethod
    def from_bytes(cls, raw: bytes, offset: int = 0) -> "Box16":
        return cls(*BOX16_STRUCT.unpack_from(raw, offset))


def clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def smoothstep(a: float, b: float, x: float) -> float:
    t = clamp01((x - a) / (b - a))
    return t * t * (3.0 - 2.0 * t)


def window(x: float, a: float, b: float, c: float, d: float) -> float:
    """台形エンベロープ: [a..b] で立ち上がり、[b..c] 維持、[c..d] 収束。"""
    return smoothstep(a, b, x) * (1.0 - smoothstep(c, d, x))


def ease_out3(t: float) -> float:
    u = 1.0 - clamp01(t)
    return 1.0 - u * u * u


def hash01(seed: int) -> float:
    """インデックス直結のステートレス決定論 PRNG ([0, 1))。"""
    s = seed & 0xFFFFFFFF
    s ^= s >> 16
    s = (s * 0x7FEB352D) & 0xFFFFFFFF
    s ^= s >> 15
    s = (s * 0x846CA68B) & 0xFFFFFFFF
    s ^= s >> 16
    return float(s & 0xFFFFFF) / 16777216.0


def pack_box16(
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    bucket: int,
    axis: tuple[float, float, float] = (0.0, 1.0, 0.0),
    *,
    vpm: float = VOX_PER_METER,
) -> Box16:
    """浮動小数座標・寸法を 1/70m 整数格子と +Y 半球単位軸へパックする。"""
    vals = (*center, *size, *axis)
    if any(not math.isfinite(float(v)) for v in vals):
        raise ValueError("Non-finite value in pack_box16")
    if bucket < 0 or bucket >= MAX_BUCKETS:
        raise ValueError(f"Bucket out of range [0, {MAX_BUCKETS - 1}]: {bucket}")

    ax, ay, az = float(axis[0]), float(axis[1]), float(axis[2])
    n = math.sqrt(ax * ax + ay * ay + az * az)
    if n > 1e-6:
        ax, ay, az = ax / n, ay / n, az / n
    else:
        ax, ay, az = 0.0, 1.0, 0.0
    if ay < 0.0:
        ax, ay, az = -ax, -ay, -az

    def q_pos(v: float) -> int:
        return max(-32000, min(32000, int(round(float(v) * vpm))))

    def q_size(v: float) -> int:
        return max(1, min(65000, int(round(float(v) * vpm))))

    return Box16(
        x=q_pos(center[0]),
        y=q_pos(center[1]),
        z=q_pos(center[2]),
        sx=q_size(size[0]),
        sy=q_size(size[1]),
        sz=q_size(size[2]),
        ax=max(-127, min(127, int(round(ax * 127.0)))),
        ay=max(-127, min(127, int(round(ay * 127.0)))),
        az=max(-127, min(127, int(round(az * 127.0)))),
        bucket=int(bucket),
    )


def unpack_box16(box: Box16, *, vpm: float = VOX_PER_METER) -> dict[str, object]:
    """Box16 をワールド単位の center / size / axis / bucket へ復元する。"""
    ax, ay, az = box.ax / 127.0, box.ay / 127.0, box.az / 127.0
    n = math.sqrt(ax * ax + ay * ay + az * az)
    if n > 1e-6:
        ax, ay, az = ax / n, ay / n, az / n
    else:
        ax, ay, az = 0.0, 1.0, 0.0
    return {
        "center": (box.x / vpm, box.y / vpm, box.z / vpm),
        "size": (box.sx / vpm, box.sy / vpm, box.sz / vpm),
        "axis": (ax, ay, az),
        "bucket": box.bucket,
    }


def rotate_tile_xz(dx: int, dz: int, quarter_turns: int) -> tuple[int, int]:
    t = quarter_turns & 3
    if t == 1:
        return (-dz, dx)
    if t == 2:
        return (-dx, -dz)
    if t == 3:
        return (dz, -dx)
    return (dx, dz)


def crossed_hits(
    hits: Iterable[tuple[float, int, int]],
    prev_frame_24: float,
    cur_frame_24: float,
    quarter_turns: int = 0,
) -> list[tuple[float, int, int]]:
    """半開区間 (prev_frame_24, cur_frame_24] を横切った着弾タイルだけを返す（巻き戻し無効）。"""
    if cur_frame_24 <= prev_frame_24:
        return []
    out: list[tuple[float, int, int]] = []
    for hf, dx, dz in hits:
        if prev_frame_24 < hf <= cur_frame_24:
            rx, rz = rotate_tile_xz(dx, dz, quarter_turns)
            out.append((hf, rx, rz))
    return out


def check_vfx_stream_invariants(
    sample_fn: Callable[[float], Sequence[Box16]],
    *,
    end_frame_24: float = 72.0,
    hz: float = 96.0,
    max_cubes: int = DEFAULT_MAX_CUBES,
    max_buckets: int = MAX_BUCKETS,
    max_axis_len_err: float = 0.015,
    require_clean_recovery: bool = True,
) -> dict[str, object]:
    """96Hz 二重サンプリング決定論・始終点残留ゼロ・Box16 構造/容量不変条件を検証する。"""
    steps = max(1, int(round(end_frame_24 * (hz / 24.0))))
    failures: list[str] = []
    peak_cubes = 0
    peak_buckets = 0
    peak_frame_24 = 0.0

    for j in range(steps + 1):
        f24 = (end_frame_24 * j) / steps
        a = list(sample_fn(f24))
        b = list(sample_fn(f24))
        if a != b:
            failures.append(f"STREAM_NON_DETERMINISTIC:f24={f24:.3f}")
            break
        if require_clean_recovery and j in (0, steps) and len(a) != 0:
            failures.append(f"STREAM_LINGERING_BOXES:f24={f24:.3f},count={len(a)}")
        if len(a) > max_cubes:
            failures.append(f"STREAM_CUBE_OVERFLOW:f24={f24:.3f},count={len(a)}>{max_cubes}")

        used_bins: set[int] = set()
        for idx, box in enumerate(a):
            if box.sx < 1 or box.sy < 1 or box.sz < 1:
                failures.append(f"STREAM_ZERO_SIZE:f24={f24:.3f},idx={idx}")
                break
            if box.bucket < 0 or box.bucket >= MAX_BUCKETS:
                failures.append(f"STREAM_BAD_BUCKET:f24={f24:.3f},idx={idx},bucket={box.bucket}")
                break
            ax_len = math.sqrt((box.ax / 127.0) ** 2 + (box.ay / 127.0) ** 2 + (box.az / 127.0) ** 2)
            if abs(ax_len - 1.0) > max_axis_len_err:
                failures.append(f"STREAM_BAD_AXIS_NORM:f24={f24:.3f},idx={idx},len={ax_len:.4f}")
                break
            used_bins.add(box.bucket)

        if len(used_bins) > max_buckets:
            failures.append(f"STREAM_BUCKET_OVERFLOW:f24={f24:.3f},buckets={len(used_bins)}>{max_buckets}")

        if len(a) > peak_cubes:
            peak_cubes = len(a)
            peak_frame_24 = f24
        peak_buckets = max(peak_buckets, len(used_bins))

    return {
        "passed": len(failures) == 0,
        "steps_checked": steps + 1,
        "peak_cubes": peak_cubes,
        "peak_frame_24": peak_frame_24,
        "peak_buckets": peak_buckets,
        "failures": failures,
    }
