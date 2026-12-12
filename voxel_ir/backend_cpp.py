"""オプションの C++17/OpenMP バックエンド（ctypes ブリッジ）。

- Windows: 既存 viewer/build.ps1 と同じく vswhere → vcvars64.bat → `cl /openmp /LD` で DLL を生成。
- それ以外: `g++ -fopenmp -shared`（このリポジトリの Windows 環境では未検証）。
- 非対応の演算は `CppUnsupported` を送出する。黙って無視はしない（呼び出し側が NumPy へ戻す）。
- NumPy 参照実装が正。結果が一致しなければバグとして扱う（tests/test_voxel_ir_cpp.py）。
"""
from __future__ import annotations

import ctypes
import hashlib
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

import numpy as np

from .backend_numpy import (
    CompiledVoxels, Prepared, _rot_matrix_deg, finalize, prepare, run_custom_op,
)
from .expr import eval_expr, eval_vec3

SRC = Path(__file__).resolve().parent / "native" / "vm.cpp"
BUILD_DIR = Path(__file__).resolve().parent / "_build"
ABI_VERSION = 1

SHAPES = {"box": 1, "ellipsoid": 2, "capsule": 3, "cylinder": 4, "cone": 5, "torus": 6}
OPS = {"union": 0, "smooth_union": 1, "difference": 2, "smooth_subtract": 3, "intersection": 4}
AXIS = {"x": 0, "y": 1, "z": 2}


class CppUnsupported(NotImplementedError):
    """C++ バックエンドが扱えない演算（NumPy へフォールバックすべき）。"""


class CppBuildError(RuntimeError):
    """ツールチェーンの不在・ビルド失敗。"""


class VNode(ctypes.Structure):
    _fields_ = [
        ("kind", ctypes.c_int32), ("shape", ctypes.c_int32), ("op", ctypes.c_int32), ("axis", ctypes.c_int32),
        ("first_child", ctypes.c_int32), ("n_children", ctypes.c_int32),
        ("pal", ctypes.c_int32), ("bone", ctypes.c_int32), ("mir_mask", ctypes.c_int32),
        ("has_t", ctypes.c_int32), ("has_r", ctypes.c_int32), ("has_s", ctypes.c_int32),
        ("n_dm", ctypes.c_int32), ("dm_type", ctypes.c_int32 * 4), ("remap", ctypes.c_int32),
        ("piv", ctypes.c_float * 3), ("t", ctypes.c_float * 3), ("R", ctypes.c_float * 9),
        ("inv_s", ctypes.c_float * 3), ("scale_f", ctypes.c_float), ("dm_val", ctypes.c_float * 4),
        ("k", ctypes.c_float), ("p", ctypes.c_float * 12),
    ]


class VLayer(ctypes.Structure):
    _fields_ = [("root", ctypes.c_int32), ("paint_only", ctypes.c_int32)]


# ---------------------------------------------------------------- ビルド/ロード
def _find_vcvars() -> Optional[Path]:
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    vswhere = Path(pf86) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.exists():
        return None
    r = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires",
                        "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                       capture_output=True, text=True, errors="replace")
    root = r.stdout.strip()
    if r.returncode != 0 or not root:
        return None
    p = Path(root) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    return p if p.exists() else None


def _toolchain() -> Tuple[str, Any]:
    if sys.platform == "win32":
        vc = _find_vcvars()
        if vc is None:
            raise CppBuildError("MSVC (vswhere/vcvars64) が見つかりません")
        return "msvc", vc
    gxx = shutil.which("g++")
    if gxx is None:
        raise CppBuildError("g++ が見つかりません")
    return "gxx", gxx


def _lib_path(kind: str) -> Path:
    h = hashlib.sha256(SRC.read_bytes() + kind.encode()).hexdigest()[:12]
    ext = ".dll" if sys.platform == "win32" else ".so"
    return BUILD_DIR / f"voxel_ir_vm_{h}{ext}"


def cpp_available() -> Tuple[bool, str]:
    try:
        _toolchain()
        return True, "ok"
    except CppBuildError as exc:
        return False, str(exc)


def build_library(force: bool = False) -> Path:
    kind, tool = _toolchain()
    out = _lib_path(kind)
    if out.exists() and not force:
        return out
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD_DIR) as td:
        tmp = Path(td) / out.name
        if kind == "msvc":
            bat = Path(td) / "build.bat"
            bat.write_text(
                "@echo off\r\n"
                f'set "PATH=%PATH%;{os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")}'
                '\\Microsoft Visual Studio\\Installer"\r\n'
                f'call "{tool}" >nul\r\n'
                "if errorlevel 1 exit /b 1\r\n"
                f'cl /nologo /utf-8 /O2 /std:c++17 /openmp /fp:precise /LD /EHsc "{SRC}" '
                f'/Fo"{td}\\vm.obj" /Fe"{tmp}" /link /IMPLIB:"{td}\\vm.lib"\r\n',
                encoding="ascii", errors="replace")
            r = subprocess.run(["cmd", "/c", str(bat)], capture_output=True, text=True, errors="replace", cwd=td)
        else:
            r = subprocess.run([tool, "-O3", "-std=c++17", "-fopenmp", "-ffp-contract=off", "-shared", "-fPIC",
                                str(SRC), "-o", str(tmp)], capture_output=True, text=True, errors="replace")
        if r.returncode != 0 or not tmp.exists():
            raise CppBuildError(f"C++ ビルド失敗:\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")
        os.replace(tmp, out)
    return out


_LIB: Optional[ctypes.CDLL] = None


def _lib() -> ctypes.CDLL:
    global _LIB
    if _LIB is None:
        path = build_library()
        lib = ctypes.CDLL(str(path))
        lib.vir_abi_version.restype = ctypes.c_int32
        if lib.vir_abi_version() != ABI_VERSION:
            raise CppBuildError("ABI バージョン不一致。_build を削除して再ビルドしてください")
        lib.vir_eval_layers.argtypes = [
            ctypes.POINTER(VNode), ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32),
            ctypes.c_int32, ctypes.POINTER(VLayer), ctypes.c_int32,
            ctypes.c_int32, ctypes.c_int32, ctypes.c_int32, ctypes.c_float, ctypes.c_float, ctypes.c_float,
            ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_uint8),
            ctypes.c_int32,
        ]
        lib.vir_eval_layers.restype = None
        _LIB = lib
    return _LIB


# ---------------------------------------------------------------- ツリー平坦化
class _Flattener:
    def __init__(self, prep: Prepared) -> None:
        self.prep = prep
        self.nodes: List[VNode] = []
        self.child_idx: List[int] = []
        self.remap_pairs: List[int] = []
        bm = prep.bone_map
        for src, dst in prep.bone_mirror_map.items():
            if src in bm and dst in bm:
                self.remap_pairs += [bm[src], bm[dst]]

    def add(self, node: Dict[str, Any], inh_pal: int, inh_bone: int) -> int:
        prep = self.prep
        params, anchors = prep.params, prep.anchors
        v = VNode()
        pal = prep.pal_map[node["material"]] if "material" in node else inh_pal
        bone = prep.bone_map[node["bone"]] if "bone" in node else inh_bone
        v.pal, v.bone = pal, bone
        v.scale_f = 1.0

        mods = node.get("modifiers", [])
        mirrors = [m for m in mods if m["type"] == "mirror"]
        if len(mirrors) > 1:
            raise CppUnsupported("unsupported: 複数の mirror モディファイア")
        for m in mods:
            if m["type"] not in ("mirror", "shell", "bevel"):
                raise CppUnsupported(f"unsupported modifier: {m['type']}")
        if mirrors:
            m = mirrors[0]
            piv = eval_vec3(m["pivot"], params, anchors) if "pivot" in m else [0.0, 0.0, 0.0]
            for i in range(3):
                v.piv[i] = piv[i]
            mask = 0
            for ax in m.get("axes", []):
                mask |= {"x": 1, "y": 2, "z": 4}[ax]
            v.mir_mask = mask
            v.remap = 1 if (mask & 1 and self.remap_pairs) else 0
        dm = [m for m in mods if m["type"] in ("shell", "bevel")]
        if len(dm) > 4:
            raise CppUnsupported("unsupported: 距離モディファイアが 4 を超える")
        v.n_dm = len(dm)
        for i, m in enumerate(dm):
            if m["type"] == "shell":
                v.dm_type[i] = 1
                v.dm_val[i] = float(eval_expr(m["thickness"], params, anchors)) * 0.5
            else:
                v.dm_type[i] = 2
                v.dm_val[i] = float(eval_expr(m["radius"], params, anchors))

        tf = node.get("transform") or {}
        if "translate" in tf:
            t = eval_vec3(tf["translate"], params, anchors)
            v.has_t = 1
            for i in range(3):
                v.t[i] = t[i]
        if "rotate_deg" in tf:
            rx, ry, rz = eval_vec3(tf["rotate_deg"], params, anchors)
            if abs(rx) > 1e-6 or abs(ry) > 1e-6 or abs(rz) > 1e-6:
                R = _rot_matrix_deg(rx, ry, rz).T
                v.has_r = 1
                for i in range(9):
                    v.R[i] = float(R[i // 3, i % 3])
        if "scale" in tf:
            s = eval_vec3(tf["scale"], params, anchors)
            v.has_s = 1
            for i in range(3):
                v.inv_s[i] = max(s[i], 1e-5)
            v.scale_f = min(s)

        kind = node["kind"]
        if kind == "primitive":
            v.kind = 0
            self._prim(v, node)
            idx = len(self.nodes)
            self.nodes.append(v)
            return idx
        if kind in ("csg", "group"):
            v.kind = 1
            op = node.get("op", "union")
            if op not in OPS:
                raise CppUnsupported(f"unsupported csg op: {op}")
            v.op = OPS[op]
            v.k = float(eval_expr(node.get("smooth_k", 0.0), params, anchors))
            children = sorted(node.get("children", []), key=lambda c: c.get("order", 0))
            if not children:
                raise CppUnsupported("unsupported: 子を持たない csg/group")
            idx = len(self.nodes)
            self.nodes.append(v)  # 先に確保（子は後ろに追加）
            ids = [self.add(c, pal, bone) for c in children]
            v.first_child = len(self.child_idx)
            v.n_children = len(ids)
            self.child_idx += ids
            return idx
        raise CppUnsupported(f"unsupported node kind: {kind}")

    def _prim(self, v: VNode, node: Dict[str, Any]) -> None:
        params, anchors = self.prep.params, self.prep.anchors
        shape = node["shape"]
        if shape not in SHAPES:
            raise CppUnsupported(f"unsupported shape: {shape}")
        v.shape = SHAPES[shape]
        p = v.p
        if shape == "box":
            sx, sy, sz = eval_vec3(node["size"], params, anchors)
            r = float(eval_expr(node.get("round", 0.0), params, anchors))
            p[0], p[1], p[2], p[3] = max(sx * 0.5 - r, 0.0), max(sy * 0.5 - r, 0.0), max(sz * 0.5 - r, 0.0), r
        elif shape == "ellipsoid":
            rx, ry, rz = [max(a, 1e-4) for a in eval_vec3(node["radii"], params, anchors)]
            p[0], p[1], p[2] = rx, ry, rz
            p[3], p[4], p[5] = rx * rx, ry * ry, rz * rz
            p[6] = -min(rx, ry, rz)
        elif shape == "capsule":
            a = eval_vec3(node["a"], params, anchors)
            b = eval_vec3(node["b"], params, anchors)
            rad = float(eval_expr(node["radius"], params, anchors))
            ba = [b[i] - a[i] for i in range(3)]
            for i in range(3):
                p[i], p[3 + i] = a[i], ba[i]
            p[6] = max(ba[0] * ba[0] + ba[1] * ba[1] + ba[2] * ba[2], 1e-8)
            p[7] = rad
        elif shape == "cylinder":
            h = float(eval_expr(node["height"], params, anchors)) * 0.5
            p[0] = h
            p[1] = float(eval_expr(node.get("radius_bottom", node.get("radius", 1.0)), params, anchors))
            p[2] = float(eval_expr(node.get("radius_top", node.get("radius", 1.0)), params, anchors))
            p[3] = max(2.0 * h, 1e-6)
            v.axis = AXIS[node.get("axis", "y")]
        elif shape == "cone":
            h = float(eval_expr(node["height"], params, anchors))
            p[0] = h * 0.5
            p[1] = float(eval_expr(node["radius"], params, anchors))
            p[2] = max(h, 1e-6)
            v.axis = AXIS[node.get("axis", "y")]
        elif shape == "torus":
            p[0] = float(eval_expr(node["major_radius"], params, anchors))
            p[1] = float(eval_expr(node["minor_radius"], params, anchors))
            v.axis = AXIS[node.get("axis", "y")]


def _run_segment(prep: Prepared, fl: _Flattener, layers: List[Tuple[int, bool]], occ_u8, pal_u8, bone_u8,
                 n_threads: int) -> None:
    if not layers:
        return
    lib = _lib()
    nodes = (VNode * len(fl.nodes))(*fl.nodes)
    ci = (ctypes.c_int32 * max(1, len(fl.child_idx)))(*fl.child_idx)
    rp = (ctypes.c_int32 * max(1, len(fl.remap_pairs)))(*fl.remap_pairs)
    lay = (VLayer * len(layers))(*[VLayer(r, 1 if po else 0) for r, po in layers])
    gx, gy, gz = prep.shape
    o = prep.origin_vox
    ptr = lambda a: a.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8))  # noqa: E731
    lib.vir_eval_layers(nodes, ci, rp, len(fl.remap_pairs) // 2, lay, len(layers), gx, gy, gz,
                        float(o[0]), float(o[1]), float(o[2]), ptr(occ_u8), ptr(pal_u8), ptr(bone_u8), n_threads)


def compile_ir_cpp(
    doc: Dict[str, Any],
    param_overrides: Optional[Mapping[str, Any]] = None,
    validate: bool = True,
    n_threads: int = 0,
) -> CompiledVoxels:
    """C++ で SDF レイヤを評価する。custom_op は順序を保ったまま Python 側で挟んで実行する。"""
    prep = prepare(doc, param_overrides, validate)
    fl = _Flattener(prep)
    top = sorted(prep.doc["nodes"], key=lambda n: n.get("order", 0))
    default_bone = prep.bone_map[prep.default_bone]
    # まず全ノードを平坦化（非対応を実行前に検出）
    plan: List[Tuple[str, Any]] = []
    for nd in top:
        if nd["kind"] == "custom_op":
            plan.append(("op", nd))
        else:
            plan.append(("layer", (fl.add(nd, 1, default_bone), bool(nd.get("paint_only", False)))))
    gx, gy, gz = prep.shape
    occ_u8 = np.zeros((gx, gy, gz), dtype=np.uint8)
    pal_u8 = np.zeros((gx, gy, gz), dtype=np.uint8)
    bone_u8 = np.zeros((gx, gy, gz), dtype=np.uint8)
    seg: List[Tuple[int, bool]] = []
    for kind, item in plan:
        if kind == "layer":
            seg.append(item)
            continue
        _run_segment(prep, fl, seg, occ_u8, pal_u8, bone_u8, n_threads)
        seg = []
        occ_b = occ_u8.astype(bool)
        run_custom_op(prep, item, occ_b, pal_u8, bone_u8)
        occ_u8 = occ_b.astype(np.uint8)
    _run_segment(prep, fl, seg, occ_u8, pal_u8, bone_u8, n_threads)
    return finalize(prep, occ_u8.astype(bool), pal_u8, bone_u8)
