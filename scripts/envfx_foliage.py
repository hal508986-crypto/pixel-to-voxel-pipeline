"""GLSL の樹冠変位の数値参照。"""

import math

import numpy as np

from envfx_schema import MAGMA_TEXTURE_SIZE, _magma_texture


def _gust(origin, direction, time):
    pixels, _ = _magma_texture()
    x, z = (np.asarray(origin) - direction * time * (math.tau / (3.8 * 0.64))) * (MAGMA_TEXTURE_SIZE / 16) - 0.5
    i, j = math.floor(x), math.floor(z)
    def texel(a, b):
        index = ((b % MAGMA_TEXTURE_SIZE) * MAGMA_TEXTURE_SIZE + a % MAGMA_TEXTURE_SIZE) * 4
        return pixels[index + 2] / 255
    low = texel(i, j) + (x - i) * (texel(i + 1, j) - texel(i, j))
    high = texel(i, j + 1) + (x - i) * (texel(i + 1, j + 1) - texel(i, j + 1))
    return low + (z - j) * (high - low)


def _smooth(lo, hi, value):
    t = np.clip((value - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def instance_wind(origin, params, *, time, strength, direction=(1, 0), footprint=0, quality=1):
    """インスタンスごとに一定の項（E5b-1。CPU で 1 回だけ計算し、頂点属性 location 14 の vec4 で渡す）。

    戻り値 [位相の基準, 駆動の基準振幅, detail の係数, 位置の識別子]。
    - 駆動の基準振幅 = 遠景の減衰 × 風の強さ × (1 − 剛性) × (0.43 + 0.57 × 突風)。0 なら頂点側は何も動かさない。
    - detail の係数 = 品質（0 = low は 0）× (1 − smoothstep(0.55, 0.95, footprint))。頂点の重みを掛けて使う。
    - 位置の識別子 = fract(dot(origin.xz, (0.1031, 0.11369)))。行列と風データの対応を調べるための印（描画では使わない）。
    """
    direction = np.array(direction, dtype=float)
    direction = direction / np.linalg.norm(direction)
    origin = np.asarray(origin, dtype=float)
    tag = float(np.dot(origin, [0.1031, 0.11369]) % 1)
    if not strength:
        return np.array([0.0, 0.0, 0.0, tag])
    seed = (np.dot(origin, [0.1031, 0.11369]) + params["seed"] * 0.037) % 1
    wind_time = time * (0.8 + 0.4 * strength)
    phase = wind_time * math.tau / 3.8 - np.dot(origin, direction) * 0.64 + seed * 0.42
    near, far = (0.77, 1.02) if quality == 0 else (0.73, 0.99)
    fade = 1 - _smooth(near, far, footprint)
    amplitude = fade * strength * (1 - params["stiffness"]) * (0.43 + 0.57 * _gust(origin, direction, wind_time))
    detail = min(1, quality) * (1 - _smooth(0.55, 0.95, footprint)) if footprint < 0.95 else 0.0
    return np.array([phase, amplitude, detail, tag])


def vertex_offset(point, leaf, weight, wind, params, *, direction=(1, 0), yaw=0, radius=2, scale=1):
    """頂点ごとの処理（重み・回転軸・pivot の補間だけ。突風の参照はしない）。`wind` は `instance_wind` の戻り値。"""
    point = np.asarray(point)
    root = _smooth(0, params["release_m"], (point[..., 1] - params["fixed_y"]) *
                   (1 if params["fixed_edge"] == "ground" else -1))
    if not np.any(root) or not wind[1]:
        return np.zeros(point.shape)
    dx, dz = np.array(direction) / np.linalg.norm(direction)
    detail = np.asarray(weight) * wind[2]
    pulse = 0.43 + 0.57 * np.sin(wind[0] + detail * (np.asarray(leaf) * 0.022 - 0.044))
    drive = root * wind[1] * pulse
    maximum = params["max_sway_m"]
    half_tangent = 0.5 * drive * min(math.radians(params["max_angle_deg"]), 0.94 * maximum / radius)
    crown = np.array(params["crown_pivot"])
    pivot = crown + np.asarray(detail)[..., None] * (np.asarray(params["clusters"])[leaf] - crown)
    x, y, z = ((point - pivot) * scale).T
    yaw = math.radians(yaw)
    offset = np.array([x * math.cos(yaw) + z * math.sin(yaw), y, z * math.cos(yaw) - x * math.sin(yaw)])
    sine = 2 * half_tangent / (1 + half_tangent**2)
    cosine_minus_one = -half_tangent * sine
    along = dx * offset[0] + dz * offset[2]
    delta = cosine_minus_one * along + sine * offset[1] + drive * maximum * 0.06 * scale
    return np.array([dx * delta, cosine_minus_one * offset[1] - sine * along, dz * delta]).T


def foliage_offset(point, leaf, rigidity, params, *, time, strength, yaw=0, direction=(1, 0),
                   origin=(0, 0), footprint=0, quality=1, radius=2, scale=1):
    """E5a と同じ引数・結果。インスタンス項と頂点項に分けた合成（E5a の既存テストが分割の等価性を保証する）。"""
    wind = instance_wind(origin, params, time=time, strength=strength, direction=direction,
                         footprint=footprint, quality=quality)
    return vertex_offset(point, leaf, rigidity, wind, params, direction=direction, yaw=yaw, radius=radius, scale=scale)
