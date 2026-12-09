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


def foliage_offset(point, leaf, rigidity, params, *, time, strength, yaw=0, direction=(1, 0),
                   origin=(0, 0), footprint=0, quality=1, radius=2, scale=1):
    point = np.asarray(point)
    root = _smooth(0, params["release_m"], (point[..., 1] - params["fixed_y"]) *
                   (1 if params["fixed_edge"] == "ground" else -1))
    if not np.any(root) or not strength:
        return np.zeros(point.shape)
    dx, dz = direction = np.array(direction) / np.linalg.norm(direction)
    seed = (np.dot(origin, [0.1031, 0.11369]) + params["seed"] * 0.037) % 1
    wind_time = time * (0.8 + 0.4 * strength)
    phase = wind_time * math.tau / 3.8 - np.dot(origin, direction) * 0.64 + seed * 0.42
    detail = min(1, quality) * rigidity * (1 - _smooth(0.55, 0.95, footprint))
    pulse = 0.43 + 0.57 * np.sin(phase + detail * (leaf * 0.022 - 0.044))
    near, far = (0.77, 1.02) if quality == 0 else (0.73, 0.99)
    fade = 1 - _smooth(near, far, footprint)
    drive = root * fade * strength * (1 - params["stiffness"]) * (0.43 + 0.57 * _gust(origin, direction, wind_time)) * pulse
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
