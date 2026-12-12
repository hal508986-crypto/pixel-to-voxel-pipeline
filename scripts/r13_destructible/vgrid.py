"""`.vgrid` バイナリ: 視覚ID・物理材質ID・フラグの3配列を持つ可変ボクセルの初期状態。

レイアウト(リトルエンディアン):
  'VGRD' | u32 version(=1) | u32 sx sy sz | u32 nsec |
  nsec × { u8 id(1=visual,2=material,3=flags) | u32 raw_len | u32 enc_len | u8 enc(0=raw,1=rle) | bytes }
配列順は x が最速: index = x + sx*(y + sy*z)（numpy では arr.transpose(2,1,0).ravel()）。
RLE は (u16 run_len, u8 value) の繰り返し。flags: bit0=アンカー, bit1=保護(非破壊), bit2=初期健全性により張り出し判定を免除。
"""
from __future__ import annotations

import struct
from typing import Tuple

import numpy as np

MAGIC = b"VGRD"
VERSION = 1
SEC_VISUAL, SEC_MATERIAL, SEC_FLAGS = 1, 2, 3
FLAG_ANCHOR, FLAG_PROTECTED, FLAG_EXEMPT = 1, 2, 4


class VgridError(ValueError):
    pass


def rle_encode(data: np.ndarray) -> bytes:
    a = np.ascontiguousarray(data, dtype=np.uint8).ravel()
    if a.size == 0:
        return b""
    change = np.flatnonzero(np.diff(a)) + 1
    starts = np.concatenate(([0], change))
    lens = np.diff(np.concatenate((starts, [a.size])))
    out = bytearray()
    for s, n in zip(starts, lens):
        v, n = int(a[s]), int(n)
        while n > 0:
            r = min(n, 0xFFFF)
            out += struct.pack("<HB", r, v)
            n -= r
    return bytes(out)


def rle_decode(blob: bytes, expected: int) -> np.ndarray:
    if len(blob) % 3:
        raise VgridError("RLE長が3の倍数でない")
    arr = np.frombuffer(blob, np.uint8).reshape(-1, 3)
    runs = arr[:, 0].astype(np.uint32) | (arr[:, 1].astype(np.uint32) << 8)
    if int(runs.sum()) != expected:
        raise VgridError(f"RLE展開長 {int(runs.sum())} != 期待 {expected}")
    return np.repeat(arr[:, 2], runs)


def _linear(a: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(a.transpose(2, 1, 0)).ravel()


def pack_vgrid(visual: np.ndarray, material: np.ndarray, flags: np.ndarray, compress: bool = True) -> bytes:
    if not (visual.shape == material.shape == flags.shape) or visual.ndim != 3:
        raise VgridError("3配列の形状が一致しない")
    sx, sy, sz = visual.shape
    out = bytearray(MAGIC + struct.pack("<IIIII", VERSION, sx, sy, sz, 3))
    for sid, arr in ((SEC_VISUAL, visual), (SEC_MATERIAL, material), (SEC_FLAGS, flags)):
        raw = _linear(arr.astype(np.uint8))
        enc, body = (1, rle_encode(raw)) if compress else (0, raw.tobytes())
        out += struct.pack("<BIIB", sid, raw.size, len(body), enc) + body
    return bytes(out)


def unpack_vgrid(blob: bytes) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    if len(blob) < 24 or blob[:4] != MAGIC:
        raise VgridError("マジック不一致または短すぎる")
    version, sx, sy, sz, nsec = struct.unpack_from("<IIIII", blob, 4)
    if version != VERSION:
        raise VgridError(f"未対応バージョン {version}")
    if not (0 < sx <= 1023 and 0 < sy <= 1023 and 0 < sz <= 1023):
        raise VgridError("寸法が範囲外")
    pos, secs = 24, {}
    for _ in range(nsec):
        if pos + 10 > len(blob):
            raise VgridError("セクションヘッダ切れ")
        sid, raw_len, enc_len, enc = struct.unpack_from("<BIIB", blob, pos)
        pos += 10
        if pos + enc_len > len(blob):
            raise VgridError("セクション本体切れ")
        body = blob[pos:pos + enc_len]
        pos += enc_len
        if raw_len != sx * sy * sz:
            raise VgridError("raw_len が寸法と不一致")
        if enc == 1:
            data = rle_decode(body, raw_len)
        elif enc == 0 and enc_len == raw_len:
            data = np.frombuffer(body, np.uint8)
        else:
            raise VgridError("不明な符号化")
        secs[sid] = data.reshape(sz, sy, sx).transpose(2, 1, 0).copy()
    if pos != len(blob):
        raise VgridError("末尾に余剰バイト")
    if set(secs) != {SEC_VISUAL, SEC_MATERIAL, SEC_FLAGS}:
        raise VgridError("必須セクション不足")
    return secs[SEC_VISUAL], secs[SEC_MATERIAL], secs[SEC_FLAGS]
