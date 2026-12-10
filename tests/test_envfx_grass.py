"""grass sidecar の Python / C++ 契約。"""

import copy
import json
import os
from pathlib import Path
import subprocess
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from envfx_schema import validate_envfx_sidecar


def sidecar():
    return dict(schema_version=1, asset_id="grass", material_class="grass", voxel_density=24,
                parameters={"grass": {"palette": [[3, 20, 1], [120, 255, 42]]}},
                surface_bindings=[dict(mesh=0, primitive=0, semantic="grass"),
                                  dict(mesh=0, primitive=1, semantic="solid_rock")],
                anchors=[], events=[])


def cases():
    valid = sidecar()
    yield valid, True
    for palette in ([[0, 0, 0]], [[0, 0, 0]] * 2, [[0, 0, 0], [256, 0, 0]],
                    [[0, 0, 0], [-1, 0, 0]], [[0, 0, 0], [1.5, 0, 0]],
                    [[0, 0, 0], [True, 0, 0]], [[0, 0, 0], [1, 2]],
                    [[i, 0, 0] for i in range(7)]):
        data = copy.deepcopy(valid)
        data["parameters"]["grass"]["palette"] = palette
        yield data, False
    for change in ("other_parameters", "other_semantic", "missing_grass", "extra_parameter"):
        data = copy.deepcopy(valid)
        if change == "other_parameters":
            data["material_class"] = "static"
            data["surface_bindings"] = [dict(mesh=0, primitive=0, semantic="solid_rock")]
        elif change == "other_semantic":
            data["material_class"] = "emissive_crystal"
            data["parameters"] = {}
        elif change == "missing_grass":
            data["surface_bindings"] = [data["surface_bindings"][1]]
        else:
            data["parameters"]["pulse_amp"] = 0.1
        yield data, False


@pytest.mark.parametrize("data,valid", list(cases()))
def test_python_contract(data, valid):
    if valid:
        validate_envfx_sidecar(data)
        assert data["parameters"]["grass"]["palette"] == [[3, 20, 1], [120, 255, 42]]
    else:
        with pytest.raises(ValueError):
            validate_envfx_sidecar(data)


def test_cpp_contract(tmp_path):
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    install = subprocess.check_output([vswhere, "-latest", "-products", "*", "-requires",
                                       "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                       "-property", "installationPath"], text=True).strip()
    vcvars = Path(install) / "VC/Auxiliary/Build/vcvars64.bat"
    raylib = ROOT / "external/raylib/raylib-5.5_win64_msvc16/include"
    exe = tmp_path / "grass.exe"
    build = f'call "{vcvars}" && cl /nologo /utf-8 /std:c++17 /EHsc /I"{raylib}" /I"{ROOT / "viewer/src"}" "{ROOT / "tests/envfx_grass.cpp"}" /Fe:"{exe}"'
    env = dict(os.environ, PATH=f"{vswhere.parent}{os.pathsep}{os.environ['PATH']}")
    result = subprocess.run(f"cmd.exe /d /c {build}", cwd=tmp_path, env=env, capture_output=True)
    assert result.returncode == 0, (result.stdout, result.stderr)
    for data, valid in cases():
        path = tmp_path / "input.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        result = subprocess.run([exe, path], capture_output=True)
        assert (result.returncode == 0) == valid, (data, result.stderr)
    layout = json.dumps({"meshes": [{"primitives": [{}, {}]}], "nodes": [{"mesh": 0}]}).encode()
    layout += b" " * (-len(layout) % 4)
    glb = tmp_path / "model.glb"
    glb.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(layout), len(layout), b"JSON") + layout)
    (tmp_path / "grass.envfx.json").write_text(json.dumps(sidecar()), encoding="utf-8")
    assert subprocess.run([exe, glb, tmp_path], capture_output=True).returncode == 0


@pytest.mark.parametrize("name,palette", [
    ("tile_grass_plain", [[54,104,72],[78,138,86],[114,174,102]]),
    ("tile_sakura_grass", [[54,104,72],[78,138,86],[114,174,102]]),
    ("tile_grass_flowers", [[54,104,72],[78,138,86],[114,174,102]]),
    ("tile_meadow_h1", [[92,136,72],[130,172,88],[170,204,114]]),
])
def test_real_grass_sidecars(name, palette):
    data = json.loads((ROOT / "configs/envfx" / f"{name}.envfx.json").read_text(encoding="utf-8"))
    validate_envfx_sidecar(data)
    assert data["parameters"]["grass"]["palette"] == palette
