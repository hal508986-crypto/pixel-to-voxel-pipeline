"""End-to-end verification of Froxel v0.4.0 MCP server (JSON-RPC 2.0 over stdio).

Verifies reproducible MCP pipeline:
  1. initialize + notifications/initialized
  2. tools/list (verify all core tools present)
  3. set_palette -> carve_from_views (chest 64px, 6 views + depth) -> save_file
  4. export_mesh (--merge true) -> GLB validation
  5. preview -> PNG output
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Dict

import numpy as np
import pygltflib
import trimesh

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FROXEL_EXE = PROJECT_ROOT / "external" / "froxel-bin" / "v0.4.0" / "froxel-0.4.0-windows-x64" / "froxel.exe"


class FroxelMcpClient:
    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [str(FROXEL_EXE), "mcp"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        self._id = 0

    def request(self, method: str, params: Dict[str, Any] | None = None) -> Dict[str, Any]:
        self._id += 1
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": self._id, "method": method}
        if params is not None:
            msg["params"] = params
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()
        while True:
            line = self.proc.stdout.readline()
            if not line:
                err = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"MCP EOF waiting for {method}. stderr={err}")
            data = json.loads(line)
            if data.get("id") == self._id:
                if "error" in data:
                    raise RuntimeError(f"MCP error in {method}: {data['error']}")
                return data["result"]

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        res = self.request("tools/call", {"name": name, "arguments": arguments})
        if res.get("isError"):
            raise RuntimeError(f"Tool {name} failed: {res}")
        text = res["content"][0]["text"]
        return json.loads(text)

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=10)


def main() -> None:
    gt_dir = PROJECT_ROOT / "assets" / "ground_truth" / "chest" / "64px"
    pal_data = json.loads((gt_dir / "palette.json").read_text(encoding="utf-8"))
    out_dir = PROJECT_ROOT / "experiments" / "mcp_verify"
    out_dir.mkdir(parents=True, exist_ok=True)
    vox_path = out_dir / "chest_mcp.vox"
    glb_path = out_dir / "chest_mcp.glb"
    png_path = out_dir / "chest_mcp_diag45.png"

    client = FroxelMcpClient()
    try:
        init = client.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "pixel-to-voxel-pipeline-test", "version": "0.1.0"},
            },
        )
        print(f"[MCP] Connected: {init['serverInfo']}")

        tools_res = client.request("tools/list", {})
        tool_names = {t["name"] for t in tools_res["tools"]}
        required = {
            "measure_sheet", "pixelate_views", "carve_from_views",
            "project_paint", "paint_from_views", "fit_to_views",
            "compare_silhouette", "optimize_to_views", "export_mesh",
            "add_bone", "bind_object", "add_clip", "set_clip_keys",
        }
        missing = required - tool_names
        assert not missing, f"Missing required MCP tools: {missing}"
        print(f"[MCP] tools/list verified: {len(tool_names)} tools available, all {len(required)} target tools present.")

        # Set exact palette
        entries = [{"index": c["slot"], "color": c["hex"]} for c in pal_data["colors"]]
        client.call_tool("set_palette", {"entries": entries})

        # Carve from 6 views + depth
        views = [
            {
                "view": v,
                "path": str(gt_dir / "views" / f"{v}.png"),
                "background": "alpha",
                "depth": {"path": str(gt_dir / "depth" / f"{v}.png"), "background": "alpha", "calibrate": "hull"},
            }
            for v in ["front", "back", "left", "right", "top", "bottom"]
        ]
        carve = client.call_tool(
            "carve_from_views",
            {
                "views": views,
                "size": [64, 64, 64],
                "origin": [0, 0, 0],
                "slots": [c["slot"] for c in pal_data["colors"]],
            },
        )
        print(f"[MCP] carve_from_views: cells={carve['cells']}, bounds={carve['bounds']}")
        assert carve["cells"] == 59928, f"Expected exact 59928 voxels, got {carve['cells']}"

        # Save .vox
        saved = client.call_tool("save_file", {"path": str(vox_path)})
        print(f"[MCP] save_file: {saved['path']} ({saved['voxels']} voxels)")

        # Export GLB with Greedy Meshing
        exp = client.call_tool("export_mesh", {"path": str(glb_path), "merge": True})
        print(f"[MCP] export_mesh: quads={exp['quads']}, triangles={exp['triangles']}")

        # Render 45-deg preview
        prev = client.call_tool(
            "preview",
            {
                "path": str(png_path),
                "yaw": -45, "pitch": 28,
                "orthographic": True,
                "width": 384, "height": 384,
            },
        )
        print(f"[MCP] preview: {prev['path']} ({prev['width']}x{prev['height']})")

        # Validate GLB externally
        gltf = pygltflib.GLTF2().load(str(glb_path))
        scene = trimesh.load(str(glb_path), force="scene")
        tris = sum(len(g.faces) for g in scene.geometry.values() if isinstance(g, trimesh.Trimesh))
        assert gltf.asset.version == "2.0" and tris == exp["triangles"]
        print(f"[MCP] GLB validated: glTF {gltf.asset.version}, {tris} triangles, {glb_path.stat().st_size} bytes")
        print("[MCP] ALL CHECKS PASSED")
    finally:
        client.close()


if __name__ == "__main__":
    main()
