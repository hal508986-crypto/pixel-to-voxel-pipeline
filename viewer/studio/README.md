# Voxel Studio Viewer (`voxel_studio_viewer.exe`)

A standalone, single-executable (`raylib.lib` statically linked, GLSL shaders embedded) voxel asset, combat animation/VFX, and environment FX viewer.

## Features

- **Zero External Runtime Dependencies**: No `raylib.dll` or `shaders/` folder required. Copy `voxel_studio_viewer.exe` anywhere (including cloud-synced drives) and double-click to run.
- **Any Folder + Japanese Path Support**: Native Windows folder picker (`IFileOpenDialog`), single `.glb` picker, and Drag & Drop for folders, `.glb`, `.vfx.json`, `.sweep.json`, and `.envfx.json`. Remembers the last opened folder in `%LOCALAPPDATA%\VoxelStudioViewer\last_dir.txt`.
- **Combat Character + VFX (Phase 0–2) & ARCANA Grand Spells**:
  - Auto-pairs `*.vfx.json` and `*.sweep.json` from the active folder or nearby `specs/` / `sweeps/` / `vfx/` folders.
  - **Sidecar-less Live Trajectory Fallback**: Automatically extracts `Weapon_R` (or `Hand_R/L`, `Foot_R/L`) bone trajectories directly from the GLB in C++ so folders containing only `.glb` files still display quantized `1/70m` slash ribbons, hitstop sparks, guards, thrusts, arrows, and casts.
  - **ARCANA 5 Grand Spells (`M` key / `Spell` button)**: Plays `Phoenix` (13-tile), `Glacier` (7-tile line), `Thunder` (3-point chain), `Eclipse` (3×3 collapse), and `HolyCross` (9-tile cross) in the same `afterOutline3D` 8-bucket instanced pipeline (`<= 8 DC`, `<= 3,000 cubes`, `spuriousInk == 0`), auto-syncing with `Mage_HeavySpell` (`27.0f` cast / `28.25f` impact) and optional SRPG AoE tile markers (`T` key).
  - `afterOutline3D` depth-prepass rendering (`<= 8 DC`, `spuriousInk == 0`).
- **Static Props / MAP / Terrain + Lineup**:
  - Auto-frames camera to model bounding box, suppresses outlines by default on static assets (toggleable with `K`), and supports 2–4 model side-by-side comparison (`+` in browser).
- **Environment FX (EnvFX)**:
  - Reads `*.envfx.json` sidecars or overlays 6 quantized real-time presets (`Fire&Embers`, `WaterRipple`, `Mist`, `WindLeaves`, `Rain`, `Snow`).

## Build

```powershell
powershell -ExecutionPolicy Bypass -File viewer/build_studio.ps1
```

Output: `viewer/build/voxel_studio_viewer.exe`

## Controls & Shortcuts

| Key / Input | Action |
| :--- | :--- |
| `O` | Open Folder dialog |
| `Shift + O` | Open single `.glb` dialog |
| Drag & Drop | Load dropped folder, `.glb`, `.vfx.json`, `.sweep.json`, or `.envfx.json` |
| `Tab` | Toggle left Asset Browser |
| `H` | Toggle all UI overlays |
| `Space` | Play / Pause animation |
| `Left` / `Right` or `,` / `.` | Step previous / next frame (24 fps) |
| `[` / `]` | Previous / Next animation clip |
| `L` | Toggle animation loop |
| `V` | Toggle Combat VFX |
| `M` | Cycle ARCANA Grand Spell (`Off` / `Phoenix` / `Glacier` / `Thunder` / `Eclipse` / `HolyCross`) |
| `T` | Toggle SRPG AoE tile footprint markers (while ARCANA spell is active) |
| `K` | Toggle 2px `#120A16` pixel outline |
| `E` | Cycle EnvFX preset |
| `P` | Toggle 64px nearest-neighbor PiP preview |
| `1` / `2` / `3` / `4` | Camera presets (Quarter / Front / Side / Top) |
| `R` | Reset camera framing to model/lineup bounds |
| `F12` | Save PNG screenshot to `%LOCALAPPDATA%\VoxelStudioViewer\shots\` |
| `LMB Drag` | Orbit camera |
| `RMB / MMB / Shift+LMB Drag` | Pan camera |
| `Mouse Wheel` | Zoom / Scroll asset list |

## Headless Capture CLI

```powershell
voxel_studio_viewer.exe --glb <path.glb> --clip <name|idx> --frame <24fps> `
  [--vfx-spec <*.vfx.json>] [--sweep <*.sweep.json>] [--vfx-style auto|sword|spear|axe|martial|archer|mage|off] `
  [--arcana off|phoenix|glacier|thunder|eclipse|holycross] [--arcana-tiles 0|1] `
  [--envfx none|fire|water|mist|leaves|rain|snow] [--outline 0|1] [--pip 0|1] [--show-ui 0|1] `
  [--cam-yaw -45] [--cam-pitch 20] [--ortho 8.4] --out <out.png> [--metrics-out <metrics.json>]
```
