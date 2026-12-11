# Environment FX E8.1 — preset v1 contract

Updated: 2026-12-11. This is the E8.1 implementation note; the E8 plan remains unchanged.

## Data ownership

`*.envpreset.json` is a small, versioned binding for renderers. It records the schema versions to consume and points at one existing weather v1 document. It does not copy rain, snow, fog, wind, named weather presets, or transitions into a second format. The quarter viewer passes the referenced file to the existing weather v1 parser, including its range checks and timeline behavior. EnvFX material parameters continue to come from the existing per-asset `*.envfx.json` v1 sidecars.

The scene owns its map layout and asset placements. The weather v1 document remains the owner of weather state and transitions, plus its current optional scene-local `grounds`, `waters`, `shelters`, and `footsteps` masks/events. Those masks are not copied into the preset. Because weather v1 currently places shared weather values and optional map masks in one document, an instance that contains masks is bound to that scene; sharing it across different maps requires a different scene weather v1 file. E8.1 does not split or migrate the existing weather format.

The preset has no time, quality, sampling, camera, or seed fields in v1. Existing CLI controls remain authoritative for those values. `pixel_sampling` is deferred until both paths have a consumer that can honor it; current nearest-filter initialization remains renderer-specific.

## Format

```json
{
  "schema_version": 1,
  "weather": {
    "schema_version": 1,
    "file": "field_rain.weather.json"
  },
  "envfx_asset_schema_version": 1
}
```

The weather `file` is resolved relative to the preset file. Absolute paths are accepted for local capture workflows. The parser rejects unknown/missing keys, unsupported versions, empty paths, malformed JSON, and invalid referenced weather data. It does not rewrite either input. A representative pair is [field_rain.envpreset.json](../configs/envfx/presets/field_rain.envpreset.json) and [field_rain.weather.json](../configs/envfx/presets/field_rain.weather.json); the weather values match the E6 field reference.

## Quarter viewer selection and fallback

Weather source priority is:

1. `--env-preset <path>` when supplied.
2. `<scene>.envpreset.json` when present.
3. The existing `<scene>.weather.json` sidecar.
4. No weather config, preserving the existing wind defaults.

`--envfx 0` skips all weather/preset loading. Existing per-asset behavior still follows its existing EnvFX switch. `--envfx-time`, `--quality`, wind CLI overrides, camera and outline flags retain their current CLI behavior; this preset adds no overriding values. A selected preset that is missing, malformed, references invalid weather, or has an unknown version is ignored as a whole and returns to the current safe weather fallback. It does not silently fall through to a lower-priority weather file. Legacy scenes with only `.weather.json` continue through the old loader. This step does not change the HD-2D renderer.

## Tests and capture reproduction

From the repository root in PowerShell:

```powershell
.\viewer\build_envfx_preset_test.ps1
.\viewer\build.ps1
```

The unit test covers the v1 envelope and references, relative path resolution, automatic scene preset selection, CLI-over-scene precedence, legacy weather-sidecar-only loading, invalid preset fallback, and EnvFX OFF. To reproduce the image comparison, use the existing 30x30 field scene and its E6 weather sidecar. Keep both images at 1280x720 and use identical executable, camera, time and CLI flags:

```powershell
$out = 'outputs\envfx\e8\e8_1'
Copy-Item outputs\envfx\scenes\field_30x30_envfx.scene "$out\field30.scene"
Copy-Item outputs\envfx\e6\e6-4\scenes\field30.scene.weather.json "$out\field30.scene.weather.json"
viewer\build\quarter_viewer.exe --scene "$out\field30.scene" --envfx 1 --haze --dof 0 --envfx-time 2.0 --ortho 25 --cam-target 15,0.8,15 --out "$out\field30_legacy_weather.png"
viewer\build\quarter_viewer.exe --scene "$out\field30.scene" --env-preset configs\envfx\presets\field_rain.envpreset.json --envfx 1 --haze --dof 0 --envfx-time 2.0 --ortho 25 --cam-target 15,0.8,15 --out "$out\field30_envpreset.png"
```

2026-12-11 の比較では、1280×720 の両 PNG は変更画素0で SHA-256 も一致した。降水は既存の空間・時刻ハッシュを使い、撮影時の `--envfx-seed` は既定値の1337。`field30_envfx_off.png` は E8 の全 FX OFF 基準と画素単位で一致した。未知版のプリセットでは警告を出して天候入力を無効化し、`field30_unknown_preset_fallback.png` を撮影した。30×30 のシーンは1273配置、41 GLB、630430三角形。読み込み時に raylib の u32→u16 インデックス変換警告が出た。変換の影響は未監査。

For E8.2, use the same preset binding with a second renderer and select one supported effect only. Keep grounds/waters/shelters/footsteps attached to the 3D scene's weather v1 sidecar, keep asset placements in the scene, and consume rain/fog/wind from the referenced weather v1. HD-2D still needs a loader and an explicit supported-subset/no-op decision. The current combined weather v1 file limits reuse across maps when it contains scene-local masks; E8.2 must either remain on the same scene or define a compatibility-preserving factoring step before claiming cross-map preset reuse.

E8.1 intentionally stops before HD-2D drawing, environment editing, legacy JSON migration, shared shader integration, and performance benchmarking.
