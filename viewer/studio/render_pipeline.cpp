#include "render_pipeline.h"
#include "embedded_shaders.h"
#include "win_platform.h"

#include "rlgl.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>

namespace fs = std::filesystem;

extern "C" void __stdcall glFinish(void);

namespace studio {

namespace {

void DrawModelAtOffset(const Model& model, Vector3 offset, float yawDeg, StudioShaders& sh) {
    int useSkin = (model.boneCount > 0) ? 1 : 0;
    SetShaderValue(sh.lit, sh.litUseSkinLoc, &useSkin, SHADER_UNIFORM_INT);
    Matrix tr = MatrixTranslate(offset.x, offset.y, offset.z);
    if (std::abs(yawDeg) > 1e-3f) {
        tr = MatrixMultiply(MatrixRotateY(yawDeg * DEG2RAD), tr);
    }
    for (int m = 0; m < model.meshCount; ++m) {
        Material mat = model.materials[model.meshMaterial[m]];
        mat.shader = sh.lit;
        DrawMesh(model.meshes[m], mat, tr);
    }
}

bool IsOutlineInk(Color c) {
    return std::abs(static_cast<int>(c.r) - 18) <= 3 &&
           std::abs(static_cast<int>(c.g) - 10) <= 3 &&
           std::abs(static_cast<int>(c.b) - 22) <= 3;
}

bool ColorsDiffer(Color a, Color b) {
    return std::abs(static_cast<int>(a.r) - static_cast<int>(b.r)) > 4 ||
           std::abs(static_cast<int>(a.g) - static_cast<int>(b.g)) > 4 ||
           std::abs(static_cast<int>(a.b) - static_cast<int>(b.b)) > 4;
}

} // namespace

bool StudioShaders::LoadEmbedded() {
    lit = LoadShaderFromMemory(kVoxelLitVs, kVoxelLitFs);
    if (!lit.id) return false;
    lit.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(lit, "mvp");
    lit.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocation(lit, "matModel");
    lit.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(lit, "vertexBoneIds");
    lit.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(lit, "vertexBoneWeights");
    lit.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(lit, "boneMatrices");

    litUseSkinLoc = GetShaderLocation(lit, "useSkinning");
    litEnableLitLoc = GetShaderLocation(lit, "enableLighting");
    litCelLoc = GetShaderLocation(lit, "celShading");
    litLightDirLoc = GetShaderLocation(lit, "lightDir");
    litPtPos0Loc = GetShaderLocation(lit, "pointLightPos0");
    litPtCol0Loc = GetShaderLocation(lit, "pointLightColor0");
    litPtPow0Loc = GetShaderLocation(lit, "pointLightPower0");
    litPtRad0Loc = GetShaderLocation(lit, "pointLightRadius0");
    litPtPos1Loc = GetShaderLocation(lit, "pointLightPos1");
    litPtCol1Loc = GetShaderLocation(lit, "pointLightColor1");
    litPtPow1Loc = GetShaderLocation(lit, "pointLightPower1");
    litPtRad1Loc = GetShaderLocation(lit, "pointLightRadius1");
    litCaveMoodLoc = GetShaderLocation(lit, "caveMood");

    instStatic = LoadShaderFromMemory(kVoxelInstancedStaticVs, kVoxelLitFs);
    if (!instStatic.id) return false;
    instStatic.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(instStatic, "mvp");
    instStatic.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(instStatic, "instanceTransform");

    instEnableLitLoc = GetShaderLocation(instStatic, "enableLighting");
    instCelLoc = GetShaderLocation(instStatic, "celShading");
    instLightDirLoc = GetShaderLocation(instStatic, "lightDir");
    instPtPos0Loc = GetShaderLocation(instStatic, "pointLightPos0");
    instPtCol0Loc = GetShaderLocation(instStatic, "pointLightColor0");
    instPtPow0Loc = GetShaderLocation(instStatic, "pointLightPower0");
    instPtRad0Loc = GetShaderLocation(instStatic, "pointLightRadius0");
    instPtPos1Loc = GetShaderLocation(instStatic, "pointLightPos1");
    instPtCol1Loc = GetShaderLocation(instStatic, "pointLightColor1");
    instPtPow1Loc = GetShaderLocation(instStatic, "pointLightPower1");
    instPtRad1Loc = GetShaderLocation(instStatic, "pointLightRadius1");
    instCaveMoodLoc = GetShaderLocation(instStatic, "caveMood");

    outline = LoadShaderFromMemory(nullptr, kOutlinePostFs);
    if (!outline.id) return false;
    outlineTexelLoc = GetShaderLocation(outline, "texelSize");
    outlineRadiusLoc = GetShaderLocation(outline, "outlineRadius");
    outlineColorLoc = GetShaderLocation(outline, "outlineColor");
    outlineOnlyLoc = GetShaderLocation(outline, "outlineOnly");

    Vector3 lightDir = Vector3Normalize({ 0.43f, 0.76f, 0.49f });
    float ld[3] = { lightDir.x, lightDir.y, lightDir.z };
    int zero = 0, one = 1;

    SetShaderValue(lit, litEnableLitLoc, &one, SHADER_UNIFORM_INT);
    SetShaderValue(lit, litCelLoc, &one, SHADER_UNIFORM_INT);
    SetShaderValue(lit, litCaveMoodLoc, &zero, SHADER_UNIFORM_INT);
    SetShaderValue(lit, litLightDirLoc, ld, SHADER_UNIFORM_VEC3);

    SetShaderValue(instStatic, instEnableLitLoc, &one, SHADER_UNIFORM_INT);
    SetShaderValue(instStatic, instCelLoc, &one, SHADER_UNIFORM_INT);
    SetShaderValue(instStatic, instCaveMoodLoc, &zero, SHADER_UNIFORM_INT);
    SetShaderValue(instStatic, instLightDirLoc, ld, SHADER_UNIFORM_VEC3);

    SetPointLight0({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, 1.0f);
    SetPointLight1({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, 1.0f);

    float outCol[4] = { 18.0f / 255.0f, 10.0f / 255.0f, 22.0f / 255.0f, 1.0f };
    float outRad = 2.0f;
    SetShaderValue(outline, outlineColorLoc, outCol, SHADER_UNIFORM_VEC4);
    SetShaderValue(outline, outlineRadiusLoc, &outRad, SHADER_UNIFORM_FLOAT);
    SetShaderValue(outline, outlineOnlyLoc, &zero, SHADER_UNIFORM_INT);
    return true;
}

void StudioShaders::SetPointLight0(Vector3 pos, Vector3 col, float power, float radius) const {
    float p[3] = { pos.x, pos.y, pos.z };
    float c[3] = { col.x, col.y, col.z };
    SetShaderValue(lit, litPtPos0Loc, p, SHADER_UNIFORM_VEC3);
    SetShaderValue(lit, litPtCol0Loc, c, SHADER_UNIFORM_VEC3);
    SetShaderValue(lit, litPtPow0Loc, &power, SHADER_UNIFORM_FLOAT);
    SetShaderValue(lit, litPtRad0Loc, &radius, SHADER_UNIFORM_FLOAT);

    SetShaderValue(instStatic, instPtPos0Loc, p, SHADER_UNIFORM_VEC3);
    SetShaderValue(instStatic, instPtCol0Loc, c, SHADER_UNIFORM_VEC3);
    SetShaderValue(instStatic, instPtPow0Loc, &power, SHADER_UNIFORM_FLOAT);
    SetShaderValue(instStatic, instPtRad0Loc, &radius, SHADER_UNIFORM_FLOAT);
}

void StudioShaders::SetPointLight1(Vector3 pos, Vector3 col, float power, float radius) const {
    float p[3] = { pos.x, pos.y, pos.z };
    float c[3] = { col.x, col.y, col.z };
    SetShaderValue(lit, litPtPos1Loc, p, SHADER_UNIFORM_VEC3);
    SetShaderValue(lit, litPtCol1Loc, c, SHADER_UNIFORM_VEC3);
    SetShaderValue(lit, litPtPow1Loc, &power, SHADER_UNIFORM_FLOAT);
    SetShaderValue(lit, litPtRad1Loc, &radius, SHADER_UNIFORM_FLOAT);

    SetShaderValue(instStatic, instPtPos1Loc, p, SHADER_UNIFORM_VEC3);
    SetShaderValue(instStatic, instPtCol1Loc, c, SHADER_UNIFORM_VEC3);
    SetShaderValue(instStatic, instPtPow1Loc, &power, SHADER_UNIFORM_FLOAT);
    SetShaderValue(instStatic, instPtRad1Loc, &radius, SHADER_UNIFORM_FLOAT);
}

void StudioShaders::SetCaveMood(bool cave) const {
    int v = cave ? 1 : 0;
    SetShaderValue(lit, litCaveMoodLoc, &v, SHADER_UNIFORM_INT);
    SetShaderValue(instStatic, instCaveMoodLoc, &v, SHADER_UNIFORM_INT);
}

void StudioShaders::Unload() {
    if (lit.id) UnloadShader(lit);
    if (instStatic.id) UnloadShader(instStatic);
    if (outline.id) UnloadShader(outline);
    lit = {};
    instStatic = {};
    outline = {};
}

void GroundGrid::Init() {
    if (ready) return;
    cubeMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
    mat = LoadMaterialDefault();
    std::vector<float16> xA, xB;
    const float step = 0.5f;
    const int half = 12;
    Matrix sc = MatrixScale(step * 0.98f, 0.04f, step * 0.98f);
    for (int ix = -half; ix < half; ++ix) {
        for (int iz = -half; iz < half; ++iz) {
            Matrix m = MatrixMultiply(sc, MatrixTranslate((ix + 0.5f) * step, -0.02f, (iz + 0.5f) * step));
            if (((ix + iz) & 1) == 0) xA.push_back(MatrixToFloatV(m));
            else xB.push_back(MatrixToFloatV(m));
        }
    }
    bufA.UploadFloat16(xA, false);
    bufB.UploadFloat16(xB, false);
    ready = true;
}

void GroundGrid::Draw(StudioShaders& sh) {
    if (!ready) return;
    int off = 0;
    SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &off, SHADER_UNIFORM_INT);
    InstancedDrawPass pass;
    pass.Begin(sh.instStatic);
    mat.maps[MATERIAL_MAP_DIFFUSE].color = { 44, 50, 62, 255 };
    pass.DrawMeshPersistent(cubeMesh, mat, bufA);
    mat.maps[MATERIAL_MAP_DIFFUSE].color = { 52, 59, 73, 255 };
    pass.DrawMeshPersistent(cubeMesh, mat, bufB);
    pass.End();
    int on = 1;
    SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &on, SHADER_UNIFORM_INT);
}

void GroundGrid::Unload() {
    if (!ready) return;
    bufA.Unload();
    bufB.Unload();
    UnloadMesh(cubeMesh);
    mat.shader.id = rlGetShaderIdDefault();
    UnloadMaterial(mat);
    ready = false;
}

Camera3D OrbitCameraState::BuildCamera() const {
    Camera3D cam{};
    float yaw = yawDeg * DEG2RAD;
    float pitch = pitchDeg * DEG2RAD;
    float dist = std::max(18.0f, orthoSize * 12.0f);
    cam.target = target;
    cam.position = {
        target.x + dist * std::cos(pitch) * std::sin(yaw),
        target.y + dist * std::sin(pitch),
        target.z + dist * std::cos(pitch) * std::cos(yaw)
    };
    cam.up = { 0.0f, 1.0f, 0.0f };
    cam.fovy = orthoSize;
    cam.projection = CAMERA_ORTHOGRAPHIC;
    return cam;
}

void OrbitCameraState::FrameBounds(const BoundingBox& b) {
    Vector3 ext{
        std::max(0.1f, b.max.x - b.min.x),
        std::max(0.1f, b.max.y - b.min.y),
        std::max(0.1f, b.max.z - b.min.z)
    };
    target = {
        0.5f * (b.min.x + b.max.x),
        0.5f * (b.min.y + b.max.y),
        0.5f * (b.min.z + b.max.z)
    };
    float maxDim = std::max({ ext.x, ext.y, ext.z });
    if (maxDim < 0.8f) {
        orthoSize = std::max(0.95f, maxDim * 1.95f);
    } else if (maxDim < 2.2f) {
        orthoSize = std::max(2.75f, maxDim * 1.72f);
    } else {
        orthoSize = maxDim * 1.55f;
    }
}

bool StudioRenderer::Init(int width, int height) {
    if (!shaders.LoadEmbedded()) return false;
    ground.Init();
    vfxBuckets.Init();
    envBuckets.Init();
    EnsureRenderTargets(width, height);
    pipRt = LoadRenderTexture(64, 64);
    SetTextureFilter(pipRt.texture, TEXTURE_FILTER_POINT);
    return true;
}

void StudioRenderer::EnsureRenderTargets(int width, int height) {
    int w = std::max(64, width);
    int h = std::max(64, height);
    if (w == rtWidth && h == rtHeight && charRt.id != 0 && sceneRt.id != 0) return;

    if (charRt.id != 0) UnloadRenderTexture(charRt);
    if (sceneRt.id != 0) UnloadRenderTexture(sceneRt);

    charRt = LoadRenderTexture(w, h);
    sceneRt = LoadRenderTexture(w, h);
    SetTextureFilter(charRt.texture, TEXTURE_FILTER_POINT);
    SetTextureFilter(sceneRt.texture, TEXTURE_FILTER_POINT);
    rtWidth = w;
    rtHeight = h;
}

void StudioRenderer::UnloadAll() {
    if (charRt.id != 0) { UnloadRenderTexture(charRt); charRt = {}; }
    if (sceneRt.id != 0) { UnloadRenderTexture(sceneRt); sceneRt = {}; }
    if (pipRt.id != 0) { UnloadRenderTexture(pipRt); pipRt = {}; }
    vfxBuckets.Unload();
    envBuckets.Unload();
    ground.Unload();
    for (auto& kv : modelCache) {
        if (kv.second.anims && kv.second.animCount > 0) {
            UnloadModelAnimations(kv.second.anims, kv.second.animCount);
        }
        if (kv.second.valid) UnloadModel(kv.second.model);
    }
    modelCache.clear();
    shaders.Unload();
}

LoadedGlbAsset* StudioRenderer::GetOrLoadModel(const std::string& pathUtf8) {
    auto it = modelCache.find(pathUtf8);
    if (it != modelCache.end()) return it->second.valid ? &it->second : nullptr;

    LoadedGlbAsset asset{};
    asset.pathUtf8 = pathUtf8;
    asset.displayName = WideToUtf8(fs::path(Utf8ToWide(pathUtf8)).stem().wstring());
    std::string rlPath = Utf8PathToRaylibPath(pathUtf8);
    asset.model = LoadModel(rlPath.c_str());
    if (asset.model.meshCount <= 0) {
        modelCache[pathUtf8] = asset;
        return nullptr;
    }

    for (int i = 0; i < asset.model.materialCount; ++i) {
        Texture2D& tex = asset.model.materials[i].maps[MATERIAL_MAP_DIFFUSE].texture;
        if (tex.id > 0) {
            SetTextureFilter(tex, TEXTURE_FILTER_POINT);
            SetTextureWrap(tex, TEXTURE_WRAP_CLAMP);
        }
    }

    if (asset.model.boneCount > 0) {
        asset.anims = LoadModelAnimations(rlPath.c_str(), &asset.animCount);
    }
    asset.isStatic = (asset.model.boneCount <= 0 || asset.animCount <= 0);
    asset.bindBounds = GetModelBoundingBox(asset.model);
    asset.valid = true;
    modelCache[pathUtf8] = std::move(asset);
    return &modelCache[pathUtf8];
}

const SweepData* StudioRenderer::GetOrLoadSweep(const std::string& pathUtf8) {
    if (pathUtf8.empty()) return nullptr;
    auto it = sweepCache.find(pathUtf8);
    if (it != sweepCache.end()) return &it->second;
    SweepData sw{};
    if (!LoadSweepJsonUtf8(pathUtf8, sw)) return nullptr;
    sweepCache[pathUtf8] = std::move(sw);
    return &sweepCache[pathUtf8];
}

const VfxSpec* StudioRenderer::GetOrLoadVfxSpec(const std::string& pathUtf8) {
    if (pathUtf8.empty()) return nullptr;
    auto it = specCache.find(pathUtf8);
    if (it != specCache.end()) return &it->second;
    VfxSpec sp = LoadVfxSpecUtf8(pathUtf8);
    specCache[pathUtf8] = std::move(sp);
    return &specCache[pathUtf8];
}

const EnvFxSpec* StudioRenderer::GetOrLoadEnvFxSpec(const std::string& pathUtf8) {
    if (pathUtf8.empty()) return nullptr;
    auto it = envfxCache.find(pathUtf8);
    if (it != envfxCache.end()) return &it->second;
    EnvFxSpec sp = LoadEnvFxSpecUtf8(pathUtf8);
    envfxCache[pathUtf8] = std::move(sp);
    return &envfxCache[pathUtf8];
}

const SweepData* StudioRenderer::GetOrExtractLiveSweep(LoadedGlbAsset& asset, int clipIdx) {
    if (!asset.valid || asset.anims == nullptr || asset.animCount <= 0) return nullptr;
    int idx = std::clamp(clipIdx, 0, asset.animCount - 1);
    auto it = asset.liveSweeps.find(idx);
    if (it != asset.liveSweeps.end()) return &it->second;

    SweepData sw{};
    if (!ExtractLiveSweepFromModel(asset.model, asset.anims[idx], idx, sw)) {
        return nullptr;
    }
    asset.liveSweeps[idx] = std::move(sw);
    return &asset.liveSweeps[idx];
}

void StudioRenderer::RenderScene(
    const std::vector<SceneActor>& actors,
    const OrbitCameraState& camState,
    bool outlineEnabled,
    const StylePalette& vfxPalette,
    bool drawVfx,
    bool drawEnvFx,
    bool renderPip,
    int& outVfxDrawCalls,
    int& outEnvDrawCalls)
{
    outVfxDrawCalls = 0;
    outEnvDrawCalls = 0;

    Camera3D cam = camState.BuildCamera();
    const Color bgCol = { 34, 42, 58, 255 };

    auto drawActors = [&]() {
        for (const SceneActor& a : actors) {
            auto it = modelCache.find(a.glbPathUtf8);
            if (it != modelCache.end() && it->second.valid) {
                DrawModelAtOffset(it->second.model, a.offset, a.yawDeg, shaders);
            }
        }
    };

    if (outlineEnabled) {
        float texel[2] = { 1.0f / static_cast<float>(rtWidth), 1.0f / static_cast<float>(rtHeight) };
        float outRad = 2.0f;
        SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
        SetShaderValue(shaders.outline, shaders.outlineRadiusLoc, &outRad, SHADER_UNIFORM_FLOAT);
        Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(rtWidth), -static_cast<float>(rtHeight) };

        BeginTextureMode(charRt);
        ClearBackground({ 0, 0, 0, 0 });
        BeginMode3D(cam);
        drawActors();
        EndMode3D();
        EndTextureMode();

        BeginTextureMode(sceneRt);
        ClearBackground(bgCol);
        BeginMode3D(cam);
        ground.Draw(shaders);
        EndMode3D();
        BeginShaderMode(shaders.outline);
        DrawTextureRec(charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
        EndShaderMode();

        // afterOutline3D: color-mask off depth prepass of actors, then draw VFX & EnvFX
        BeginMode3D(cam);
        rlDrawRenderBatchActive();
        rlColorMask(false, false, false, false);
        drawActors();
        rlDrawRenderBatchActive();
        rlColorMask(true, true, true, true);
        if (drawVfx) outVfxDrawCalls += vfxBuckets.Draw(shaders.instStatic, shaders.instEnableLitLoc, vfxPalette);
        if (drawEnvFx) outEnvDrawCalls += envBuckets.Draw(shaders.instStatic, shaders.instEnableLitLoc);
        EndMode3D();
        EndTextureMode();
    } else {
        BeginTextureMode(sceneRt);
        ClearBackground(bgCol);
        BeginMode3D(cam);
        ground.Draw(shaders);
        drawActors();
        if (drawVfx) outVfxDrawCalls += vfxBuckets.Draw(shaders.instStatic, shaders.instEnableLitLoc, vfxPalette);
        if (drawEnvFx) outEnvDrawCalls += envBuckets.Draw(shaders.instStatic, shaders.instEnableLitLoc);
        EndMode3D();
        EndTextureMode();
    }

    if (renderPip && pipRt.id != 0) {
        Camera3D pipCam = cam;
        BeginTextureMode(pipRt);
        ClearBackground({ 28, 34, 48, 255 });
        BeginMode3D(pipCam);
        ground.Draw(shaders);
        drawActors();
        if (drawVfx) vfxBuckets.Draw(shaders.instStatic, shaders.instEnableLitLoc, vfxPalette);
        if (drawEnvFx) envBuckets.Draw(shaders.instStatic, shaders.instEnableLitLoc);
        EndMode3D();
        EndTextureMode();
    }
}

RenderFrameMetrics StudioRenderer::CaptureAndMeasure(
    const std::vector<SceneActor>& actors,
    const OrbitCameraState& camState,
    bool outlineEnabled,
    const StylePalette& vfxPalette,
    bool drawVfx,
    bool drawEnvFx)
{
    RenderFrameMetrics m{};
    Camera3D cam = camState.BuildCamera();
    const Color bgCol = { 34, 42, 58, 255 };

    auto drawActors = [&]() {
        for (const SceneActor& a : actors) {
            auto it = modelCache.find(a.glbPathUtf8);
            if (it != modelCache.end() && it->second.valid) {
                DrawModelAtOffset(it->second.model, a.offset, a.yawDeg, shaders);
            }
        }
    };

    float texel[2] = { 1.0f / static_cast<float>(rtWidth), 1.0f / static_cast<float>(rtHeight) };
    float outRad = 2.0f;
    SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
    SetShaderValue(shaders.outline, shaders.outlineRadiusLoc, &outRad, SHADER_UNIFORM_FLOAT);
    Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(rtWidth), -static_cast<float>(rtHeight) };

    // Reference pass (without VFX/EnvFX)
    BeginTextureMode(charRt);
    ClearBackground({ 0, 0, 0, 0 });
    BeginMode3D(cam);
    drawActors();
    EndMode3D();
    EndTextureMode();
    glFinish();
    Image charImg = LoadImageFromTexture(charRt.texture);
    ImageFlipVertical(&charImg);

    BeginTextureMode(sceneRt);
    ClearBackground(bgCol);
    BeginMode3D(cam);
    ground.Draw(shaders);
    if (!outlineEnabled) drawActors();
    EndMode3D();
    if (outlineEnabled) {
        BeginShaderMode(shaders.outline);
        DrawTextureRec(charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
        EndShaderMode();
    }
    EndTextureMode();
    glFinish();
    Image refImg = LoadImageFromTexture(sceneRt.texture);
    ImageFlipVertical(&refImg);

    // Timed full scene pass
    auto t0 = std::chrono::steady_clock::now();
    RenderScene(actors, camState, outlineEnabled, vfxPalette, drawVfx, drawEnvFx, true, m.vfxDrawCalls, m.envDrawCalls);
    glFinish();
    auto t1 = std::chrono::steady_clock::now();
    m.frameMs = std::chrono::duration<double, std::milli>(t1 - t0).count();

    Image outImg = LoadImageFromTexture(sceneRt.texture);
    ImageFlipVertical(&outImg);

    Color* cPx = LoadImageColors(charImg);
    Color* rPx = LoadImageColors(refImg);
    Color* oPx = LoadImageColors(outImg);
    const int totalPx = rtWidth * rtHeight;

    for (int i = 0; i < totalPx; ++i) {
        bool diff = ColorsDiffer(oPx[i], rPx[i]);
        if (diff) ++m.vfxVisiblePx;
        if (cPx[i].a > 128) {
            ++m.charSilhouettePx;
            if (diff) ++m.vfxOccludingCharPx;
        }
        bool inkRef = IsOutlineInk(rPx[i]);
        bool inkOut = IsOutlineInk(oPx[i]);
        if (inkRef != inkOut) {
            ++m.outlineInkDiffPx;
            if (!inkRef && inkOut) ++m.spuriousVfxInkPx;
        }
    }

    m.charOcclusionRatio = static_cast<double>(m.vfxOccludingCharPx) / std::max(1, m.charSilhouettePx);
    m.vfxScreenCoverage = static_cast<double>(m.vfxVisiblePx) / static_cast<double>(std::max(1, totalPx));
    m.vfxCubeCount = drawVfx ? vfxBuckets.TotalCubes() : 0;
    m.envCubeCount = drawEnvFx ? envBuckets.TotalCubes() : 0;

    UnloadImageColors(cPx);
    UnloadImageColors(rPx);
    UnloadImageColors(oPx);
    UnloadImage(charImg);
    UnloadImage(refImg);
    UnloadImage(outImg);
    return m;
}

bool StudioRenderer::ExportScenePngUtf8(const std::string& outPngUtf8) const {
    return ExportTexturePngUtf8(sceneRt, outPngUtf8);
}

bool StudioRenderer::ExportTexturePngUtf8(const RenderTexture2D& rt, const std::string& outPngUtf8) const {
    if (rt.id == 0 || outPngUtf8.empty()) return false;
    fs::path p(Utf8ToWide(outPngUtf8));
    if (!p.parent_path().empty()) {
        std::error_code ec;
        fs::create_directories(p.parent_path(), ec);
    }
    glFinish();
    Image img = LoadImageFromTexture(rt.texture);
    ImageFlipVertical(&img);
    std::string rlOut = Utf8PathToRaylibPath(outPngUtf8);
    bool ok = ExportImage(img, rlOut.c_str());
    UnloadImage(img);
    return ok;
}

} // namespace studio
