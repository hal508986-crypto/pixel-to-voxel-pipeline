"""E5b-1: CPU でインスタンスごとの風を事前計算し、インスタンス属性（location 14）で渡す方式のテスト。

契約: Python 参照 = C++ 風関数 = GLSL（W4）の数値が一致し、W1（E5a の頂点ごとの計算）とも許容内で一致する。
"""

import math
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def test_e5b1_gate_uses_period_and_rejects_invalid():
    import run_envfx_e5b1_bench as bench

    budget = dict(gpu_p95=14.8, gpu_p99=15.1, period_p95=15.61, period_p99=16.0)
    assert bench.valid_gate1(budget, {"valid": True})["passed"] is False
    assert bench.valid_gate1(budget, {"valid": False, "reasons": ["汚染"]}) is None


def test_e5b1_gate_runner_records_invalid_and_official_verdict(tmp_path, monkeypatch):
    import argparse
    import json
    import run_envfx_e5b1_bench as bench

    monkeypatch.setattr(bench, "OUT", tmp_path)
    monkeypatch.setattr(bench.bs, "register_units_case", lambda: None)
    monkeypatch.setattr(bench.bs, "scenes", lambda args: None)
    budget = dict(gpu_p95=14.8, gpu_p99=15.1, period_p95=15.61, period_p99=16.0)
    one = dict(gate={"gpu_budget": budget}, gpu={"p95": 14.8, "p99": 15.1}, vsync=0)
    monkeypatch.setattr(bench.b0, "one_run", lambda *a, **kw: one)
    rows = iter([[dict(keep=1, frame_ms=14, gpu_ms=13, cpu_swap=0)],
                 [dict(keep=1, frame_ms=30, gpu_ms=13, cpu_swap=10)]])
    monkeypatch.setattr(bench.stats, "load_trace", lambda path: next(rows))
    bench.gate1_check(argparse.Namespace(case="field60", ortho=23, repeat=1, frames=1))
    result = json.loads(next((tmp_path / "gate1_fxon").glob("summary_*.json")).read_text(encoding="utf-8"))
    assert result[0]["gate1"]["passed"] is False
    assert result[1]["gate1"] is None and result[1]["validity"]["reasons"]


def test_e5b1_cpu_repeated_runs_keep_raw_and_summary(tmp_path, monkeypatch):
    import argparse
    import run_envfx_e5b1_bench as bench

    monkeypatch.setattr(bench, "OUT", tmp_path)
    monkeypatch.setattr(bench.bs, "register_units_case", lambda: None)
    monkeypatch.setattr(bench.bs, "scenes", lambda args: None)
    def run(case, ortho, label, directory, **kwargs):
        directory.mkdir(parents=True, exist_ok=True)
        for suffix in (".csv", ".json"):
            (directory / (label + suffix)).write_text(label, encoding="utf-8")
        return {}, [{"cpu_windcalc": 0, "cpu_windupload": 0}], None, {"valid": True}
    monkeypatch.setattr(bench.bp, "run_scene_valid", run)
    monkeypatch.setattr(bench.bp, "summarize_product", lambda *a, **kw: {})
    args = argparse.Namespace(impls=["w4"], scenes=[("field60", 23)], frames=1)
    bench.cpu(args)
    bench.cpu(args)
    assert len(list((tmp_path / "cpu_fx").glob("*.csv"))) == 4
    assert len(list((tmp_path / "cpu_fx").glob("summary_*.json"))) == 2


def test_e5b1_abba_invalid_is_not_compared(tmp_path, monkeypatch):
    import argparse
    import run_envfx_e5b1_bench as bench

    monkeypatch.setattr(bench, "OUT", tmp_path)
    for name in ("register_units_case", "scenes", "point_outputs"):
        monkeypatch.setattr(bench.bs, name, lambda *a: None)
    monkeypatch.setattr(bench, "register_stress_case", lambda: None)
    monkeypatch.setattr(bench.display, "capture", lambda: {})
    monkeypatch.setattr(bench.b0, "camera_target", lambda *a: ((0, 0, 0), "fixed"))
    monkeypatch.setattr(bench.b0, "save_metadata", lambda *a: None)
    result = dict(draw_calls={}, triangles=0, shadow_triangles=0, vsync={"swap_interval": 0},
                  bench_config=dict(abba_order="ABBA", wind_impl_a="w1", wind_impl_b="w4", wind_attribute_supported=True))
    rows = [dict(block=0, keep=1, frame_ms=30, gpu_ms=10, cpu_swap=10)]
    monkeypatch.setattr(bench.b0, "run_viewer", lambda *a, **kw: (result, rows))
    args = argparse.Namespace(case="field60", ortho=23, pair="w1,w4", tag=None, inflight=3, warmup=1, segment=2, blocks=1, discard=0)
    entry = bench.abba(args)
    assert not entry["validity"]["valid"] and entry["validity"]["reasons"]
    assert "gpu_ms_p95" not in entry


def e5a_reference(point, leaf, rigidity, params, *, time, strength, yaw=0, direction=(1, 0),
                  origin=(0, 0), footprint=0, quality=1, radius=2, scale=1):
    """E5a の `foliage_offset` をそのまま写した凍結コピー（分割後の合成と比べる基準。編集しない）。"""
    from envfx_foliage import _gust, _smooth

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


PARAMS = dict(fixed_edge="ground", fixed_y=0.0, release_m=0.25, max_angle_deg=5.0, stiffness=0.25,
              max_sway_m=0.14, seed=19, crown_pivot=[0.0, 1.0, 0.0],
              clusters=[[0, 1, 0], [0.4, 1.2, 0], [-0.3, 1.1, 0.2], [0.1, 1.4, -0.35], [0.0, 0.9, 0.3], [-0.2, 1.3, -0.1]])


def random_cases(count, seed=5):
    rng = np.random.default_rng(seed)
    for _ in range(count):
        yield dict(
            origin=tuple(rng.uniform(-40, 40, 2)), time=float(rng.uniform(0, 30)), strength=float(rng.uniform(0.1, 1.0)),
            yaw=float(rng.choice([0, 90, 180, 270])), direction=tuple(rng.uniform(-1, 1, 2) + [0.2, 0.2]),
            footprint=float(rng.uniform(0, 1.1)), quality=int(rng.choice([0, 1, 2])), scale=float(rng.uniform(0.7, 1.6)),
            point=rng.uniform([-0.8, -0.1, -0.8], [0.8, 2.2, 0.8], (6, 3)), leaf=rng.integers(0, 6, 6), weight=rng.uniform(0, 1, 6))


def test_instance_vertex_split_matches_e5a_reference():
    """インスタンス項と頂点項に分けた合成が、E5a の式と一致する（分割が式を変えていないことの足場）。"""
    from envfx_foliage import instance_wind, vertex_offset

    for case in random_cases(60):
        kwargs = dict(time=case["time"], strength=case["strength"], yaw=case["yaw"], direction=case["direction"],
                      origin=case["origin"], footprint=case["footprint"], quality=case["quality"], scale=case["scale"])
        wind = instance_wind(case["origin"], PARAMS, time=case["time"], strength=case["strength"],
                             direction=case["direction"], footprint=case["footprint"], quality=case["quality"])
        assert wind.shape == (4,)
        split = vertex_offset(case["point"], case["leaf"], case["weight"], wind, PARAMS,
                              direction=case["direction"], yaw=case["yaw"], scale=case["scale"], radius=2.0)
        reference = e5a_reference(case["point"], case["leaf"], case["weight"], PARAMS, radius=2.0, **kwargs)
        assert np.allclose(split, reference, atol=1e-12, rtol=0), case


def test_instance_wind_zero_when_faded_or_still():
    from envfx_foliage import instance_wind

    still = instance_wind((3, 4), PARAMS, time=1.0, strength=0.0, direction=(1, 0), footprint=0.2, quality=1)
    far = instance_wind((3, 4), PARAMS, time=1.0, strength=1.0, direction=(1, 0), footprint=1.3, quality=1)
    assert still[1] == 0 and far[1] == 0
    low = instance_wind((3, 4), PARAMS, time=1.0, strength=1.0, direction=(1, 0), footprint=0.2, quality=0)
    assert low[2] == 0          # low は detail なし（剛体回転）


# ---------------------------------------------------------------- C++（GL 非依存の風関数）との数値一致

def build_cpp(tmp_path, source, link_raylib=False):
    """MSVC で単体テスト exe をビルドする（既存の envfx_foliage_bounds と同じ方式）。"""
    import os
    import subprocess
    from envfx_schema import ROOT

    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    install = subprocess.check_output([vswhere, "-latest", "-products", "*", "-requires",
                                       "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                       "-property", "installationPath"], text=True).strip()
    vcvars = Path(install) / "VC/Auxiliary/Build/vcvars64.bat"
    raylib = ROOT / "external/raylib/raylib-5.5_win64_msvc16"
    output = tmp_path / (Path(source).stem + ".exe")
    build = (f'call "{vcvars}" >nul && cl /nologo /utf-8 /std:c++17 /O2 /EHsc /MD /I"{raylib / "include"}" /I"{ROOT / "viewer/src"}" '
             f'"{source}" /Fo"{tmp_path}\\\\" /Fe:"{output}"')
    if link_raylib:
        build += f' /link /LIBPATH:"{raylib / "lib"}" raylibdll.lib opengl32.lib'
    env = dict(os.environ, PATH=f"{vswhere.parent}{os.pathsep}{os.environ['PATH']}")
    result = subprocess.run(f"cmd.exe /d /c {build}", cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode == 0, (result.stdout.decode("utf-8", "replace"), result.stderr.decode("utf-8", "replace"))
    return output


@pytest.fixture(scope="module")
def wind_exe(tmp_path_factory):
    from envfx_schema import ROOT

    return build_cpp(tmp_path_factory.mktemp("wind_cpp"), ROOT / "tests/envfx_wind_instance.cpp")


def footprint_reference(eye, origin, scale, density, *, perspective, ortho_world_per_px, fov_per_px):
    """GLSL の footprint（1 ピクセルあたりのボクセル数の目安）。"""
    if perspective:
        return float(np.linalg.norm(np.asarray(eye) - np.asarray(origin))) * fov_per_px * density / scale
    return ortho_world_per_px * density / scale


def test_gust_texture_bytes_match_python(wind_exe):
    """C++ が CPU に残す突風（B チャンネル）のバイト列が、Python の参照テクスチャと一致する。"""
    import subprocess
    from envfx_schema import _magma_texture

    out = subprocess.run([wind_exe, "gust"], capture_output=True, text=True, check=True).stdout.split()
    pixels, _ = _magma_texture()
    expected = [pixels[i * 4 + 2] for i in range(256 * 256)]
    assert len(out) == 256 * 256
    diff = np.abs(np.array([int(v) for v in out]) - np.array(expected))
    # C++ は float32、Python は float64 で生成する。丸めの差は 1 LSB を超えず、ごく少数（実測 1 / 65536 バイト）。
    assert diff.max() <= 1 and np.count_nonzero(diff) <= 16


def test_cpp_instance_wind_matches_python(wind_exe, tmp_path):
    """C++ のインスタンス項（CPU 風計算）が Python 参照と一致する。品質 low/medium・正投影/透視・遠景の減衰を含む。"""
    import subprocess
    from envfx_foliage import instance_wind

    rng = np.random.default_rng(23)
    lines, cases = [], []
    for i in range(400):
        quality = int(rng.choice([0, 1, 2]))
        perspective = bool(rng.integers(0, 2))
        origin = rng.uniform(-45, 45, 3) * [1, 0.05, 1]
        scale = float(rng.uniform(0.7, 1.7))
        speed = float(rng.choice([0.0, 2.0, 4.0, 8.0]))
        yaw = float(rng.uniform(-180, 180))
        time = float(rng.uniform(0, 60))
        eye = rng.uniform(-30, 30, 3) + [0, 25, 0]
        height = 720.0
        fovy = float(rng.uniform(5, 40) if not perspective else rng.uniform(30, 70))
        rigidity, seed_param, density = float(rng.uniform(0, 0.6)), float(rng.integers(0, 30)), float(rng.choice([24.0, 48.0]))
        lines.append(" ".join(f"{v:.9g}" for v in (*origin, scale, speed, yaw, time, quality, int(perspective), *eye, height, fovy,
                                                       rigidity, seed_param, density)))
        cases.append(dict(origin=origin, scale=scale, speed=speed, yaw=yaw, time=time, quality=quality, perspective=perspective,
                          eye=eye, height=height, fovy=fovy, rigidity=rigidity, seed=seed_param, density=density))
    path = tmp_path / "cases.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = subprocess.run([wind_exe, "instance", path], capture_output=True, text=True, check=True).stdout.strip().splitlines()
    assert len(out) == len(cases)
    covered = dict(faded=0, active=0, still=0, detail=0)
    for line, case in zip(out, cases):
        got = np.array([float(v) for v in line.split()])
        fov_per_px = 2 * math.tan(0.5 * math.radians(case["fovy"])) / case["height"]
        ortho_per_px = case["fovy"] / case["height"]
        footprint = footprint_reference(case["eye"], case["origin"], case["scale"], case["density"], perspective=case["perspective"],
                                        ortho_world_per_px=ortho_per_px, fov_per_px=fov_per_px)
        strength = case["speed"] / 8.0
        direction = (math.cos(math.radians(case["yaw"])), math.sin(math.radians(case["yaw"])))
        params = dict(PARAMS, stiffness=case["rigidity"], seed=case["seed"])
        want = instance_wind(case["origin"][[0, 2]], params, time=case["time"],
                             strength=strength, direction=direction, footprint=footprint, quality=case["quality"])
        # 位相は 2π の周期で比べる（C++ は fmod で巻き戻している）。振幅・detail・識別子は直接比べる。
        if strength > 0:   # 風なしのときは footprint を計算せずに戻る
            assert math.isclose(got[4], footprint, rel_tol=2e-5, abs_tol=1e-6), (got, footprint)
        if want[1] == 0:
            assert got[1] == 0
        else:
            assert abs(math.sin(got[0] - want[0])) < 3e-4 + 1e-4 * abs(want[0]), (line, want)
        assert math.isclose(got[1], want[1], rel_tol=1e-3, abs_tol=2e-5), (line, want)
        assert math.isclose(got[2], want[2], rel_tol=1e-3, abs_tol=2e-5)
        assert math.isclose(got[3], want[3], abs_tol=2e-6) or abs(got[3] - want[3]) > 0.999999
        covered["faded" if want[1] == 0 and strength > 0 else "still" if strength == 0 else "active"] += 1
        covered["detail"] += want[2] > 0
    assert all(covered[key] > 10 for key in covered), covered


def test_matrix_and_wind_data_stay_paired_after_culling(wind_exe):
    """本描画・影・全順序・並べ替え・フレームの更新のどれでも、詰め直した行列と風データが同じ木を指す（位置の印で照合）。"""
    import subprocess

    result = subprocess.run([wind_exe, "mapping"], capture_output=True, text=True)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "failures=0" in result.stdout and int(result.stdout.split("checked=")[1].split()[0]) > 1000


# ---------------------------------------------------------------- GLSL（実際のシェーダー）との数値一致

@pytest.fixture(scope="module")
def gl_exe(tmp_path_factory):
    import shutil
    from envfx_schema import ROOT

    folder = tmp_path_factory.mktemp("wind_gl")
    exe = build_cpp(folder, ROOT / "viewer/tests/wind_gl_test.cpp", link_raylib=True)
    shutil.copy(ROOT / "external/raylib/raylib-5.5_win64_msvc16/lib/raylib.dll", folder / "raylib.dll")
    return exe


GL_SCENARIOS = [  # (名前, 正投影なら fovy / 透視なら fovy, perspective, quality, speed)
    ("ortho16_medium", 16.0, 0, 1, 8.0), ("ortho7_medium", 7.0, 0, 1, 4.0), ("ortho23_medium", 23.0, 0, 1, 8.0),
    ("ortho16_low", 16.0, 0, 0, 8.0), ("persp_high", 50.0, 1, 2, 6.0), ("ortho40_far", 40.0, 0, 1, 8.0),
]


def run_gl_harness(gl_exe, tmp_path):
    """各シナリオの頂点を GLSL（W1 と W4）で評価して返す。入力は Python が作り、CPU の風（W4）は harness の C++ が計算する。"""
    import subprocess
    from envfx_schema import ROOT

    rng = np.random.default_rng(101)
    scenarios, text = [], [str(len(GL_SCENARIOS))]
    for name, fovy, perspective, quality, speed in GL_SCENARIOS:
        eye = rng.uniform(-5, 5, 3) + [10, 28, 10]
        height, yaw_wind, time = 720.0, float(rng.uniform(-180, 180)), float(rng.uniform(0, 50))
        density, stiffness, seed_param = 24.0, 0.25, 19.0
        fix = [PARAMS["fixed_y"], PARAMS["release_m"], 1.0, min(math.radians(PARAMS["max_angle_deg"]), 0.94 * PARAMS["max_sway_m"] / 2.0)]
        shape = [stiffness, PARAMS["max_sway_m"], seed_param, density]
        text.append(" ".join(f"{v:.9g}" for v in (*eye, height, fovy, perspective, speed, yaw_wind, time, quality, *fix, *shape,
                                                    *PARAMS["crown_pivot"], *np.ravel(PARAMS["clusters"]))))
        vertices = []
        for _ in range(120):
            origin = rng.uniform(-30, 30, 3) * [1, 0.05, 1] + [10, 0, 10]
            vertices.append(dict(local=rng.uniform([-0.8, -0.1, -0.8], [0.8, 2.2, 0.8]), leaf=int(rng.integers(0, 6)),
                                 weight=float(rng.uniform(0, 1)), origin=origin, yaw=float(rng.choice([0, 90, 180, 270, 33.5])),
                                 scale=float(rng.uniform(0.8, 1.5))))
        text.append(str(len(vertices)))
        for v in vertices:
            text.append(" ".join(f"{x:.9g}" for x in (*v["local"], v["leaf"], v["weight"], *v["origin"], v["yaw"], v["scale"])))
        scenarios.append(dict(name=name, fovy=fovy, perspective=perspective, quality=quality, speed=speed, eye=eye, height=height,
                              yaw_wind=yaw_wind, time=time, density=density, stiffness=stiffness, seed=seed_param, vertices=vertices))
    cases = tmp_path / "gl_cases.txt"
    cases.write_text("\n".join(text) + "\n", encoding="utf-8")
    result = subprocess.run([gl_exe, "--cases", cases, ROOT / "viewer/shaders"], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, (result.stdout[-500:], result.stderr[-2000:])
    rows = [line.split() for line in result.stdout.strip().splitlines()]
    return scenarios, rows


def python_displacement(sc, v):
    from envfx_foliage import instance_wind, vertex_offset

    strength = sc["speed"] / 8.0
    direction = (math.cos(math.radians(sc["yaw_wind"])), math.sin(math.radians(sc["yaw_wind"])))
    fov_per_px = 2 * math.tan(0.5 * math.radians(sc["fovy"])) / sc["height"]
    footprint = footprint_reference(sc["eye"], v["origin"], v["scale"], sc["density"], perspective=bool(sc["perspective"]),
                                    ortho_world_per_px=sc["fovy"] / sc["height"], fov_per_px=fov_per_px)
    params = dict(PARAMS, stiffness=sc["stiffness"], seed=sc["seed"])
    wind = instance_wind(v["origin"][[0, 2]], params, time=sc["time"], strength=strength, direction=direction,
                         footprint=footprint, quality=sc["quality"])
    return vertex_offset(v["local"][None], np.array([v["leaf"]]), np.array([v["weight"]]), wind, params,
                         direction=direction, yaw=v["yaw"], scale=v["scale"], radius=2.0)[0], footprint


def test_glsl_w4_matches_python_and_w1(gl_exe, tmp_path):
    """実際の GLSL: W4（CPU の風 + 頂点の処理）と W1（E5a の頂点ごとの計算）が、Python 参照と一致する。
    許容は ortho 23 の 1 px（約 3 cm）の 1% = 3e-4 m（W1 は GL の補間精度の差を含む）。"""
    scenarios, rows = run_gl_harness(gl_exe, tmp_path)
    assert len(rows) == sum(len(sc["vertices"]) for sc in scenarios)
    worst_w4_py = worst_w1_py = worst_w1_w4 = worst_normal = 0.0
    moving = faded = 0
    index = 0
    for si, sc in enumerate(scenarios):
        for v in sc["vertices"]:
            row = rows[index]
            index += 1
            assert int(row[0]) == si
            w1 = np.array(row[2:8], dtype=float)
            w4 = np.array(row[9:15], dtype=float)
            expected, footprint = python_displacement(sc, v)
            worst_w4_py = max(worst_w4_py, np.abs(w4[:3] - expected).max())
            worst_w1_py = max(worst_w1_py, np.abs(w1[:3] - expected).max())
            worst_w1_w4 = max(worst_w1_w4, np.abs(w1[:3] - w4[:3]).max())
            worst_normal = max(worst_normal, np.abs(w1[3:] - w4[3:]).max())
            moving += np.abs(expected).max() > 1e-4
            faded += footprint >= 0.99 and not np.abs(w4[:3]).any()
    assert moving > 100 and faded > 5       # 動いた頂点と、遠景で完全に減衰した頂点の両方を検査した
    assert worst_w4_py < 1e-4, worst_w4_py      # 同じ式。差は float32 と sin の精度だけ
    assert worst_w1_py < 3e-4, worst_w1_py
    assert worst_w1_w4 < 3e-4, worst_w1_w4
    assert worst_normal < 3e-4, worst_normal
    print(f"GL worst |W4-py|={worst_w4_py:.2e} |W1-py|={worst_w1_py:.2e} |W1-W4|={worst_w1_w4:.2e} normal={worst_normal:.2e} moving={moving}")
