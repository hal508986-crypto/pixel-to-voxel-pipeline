#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include "sysinfo.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <numeric>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace fs = std::filesystem;

struct LoadedAsset
{
    std::string id;
    std::string label;
    std::string path;
    Model model{};
    ModelAnimation* anims = nullptr;
    int animCount = 0;
    bool loaded = false;

    BoundingBox rawBounds{};
    Matrix baseTransform = MatrixIdentity();
    float targetHeight = 1.8f;
    int totalTriangles = 0;
    int totalVertices = 0;
    int totalMeshes = 0;
    int boneCount = 0;

    bool Load(const std::string& assetId, const std::string& assetLabel, const std::string& filePath, float desiredHeight)
    {
        id = assetId;
        label = assetLabel;
        path = filePath;
        targetHeight = desiredHeight;

        if (!fs::exists(filePath))
        {
            std::cerr << "[ERROR] Asset not found: " << filePath << "\n";
            return false;
        }

        model = LoadModel(filePath.c_str());
        if (model.meshCount <= 0)
        {
            std::cerr << "[ERROR] Failed to load meshes from: " << filePath << "\n";
            return false;
        }

        anims = LoadModelAnimations(filePath.c_str(), &animCount);
        rawBounds = GetModelBoundingBox(model);

        float cx = 0.5f * (rawBounds.min.x + rawBounds.max.x);
        float cz = 0.5f * (rawBounds.min.z + rawBounds.max.z);
        float minY = rawBounds.min.y;
        float h = std::max(0.001f, rawBounds.max.y - rawBounds.min.y);
        float scale = targetHeight / h;

        // Column-vector order: first translate bottom-center to origin, then uniform scale
        Matrix t = MatrixTranslate(-cx, -minY, -cz);
        Matrix s = MatrixScale(scale, scale, scale);
        baseTransform = MatrixMultiply(t, s);

        totalMeshes = model.meshCount;
        totalTriangles = 0;
        totalVertices = 0;
        boneCount = model.boneCount;
        for (int i = 0; i < model.meshCount; ++i)
        {
            totalTriangles += model.meshes[i].triangleCount;
            totalVertices += model.meshes[i].vertexCount;
        }

        // Enforce nearest-neighbor sampling for crisp voxel palette / color-atlas textures
        for (int i = 0; i < model.materialCount; ++i)
        {
            Texture2D& tex = model.materials[i].maps[MATERIAL_MAP_DIFFUSE].texture;
            if (tex.id > 0)
            {
                SetTextureFilter(tex, TEXTURE_FILTER_POINT);
                SetTextureWrap(tex, TEXTURE_WRAP_CLAMP);
            }
        }

        loaded = true;
        return true;
    }

    void Unload()
    {
        if (!loaded) return;
        if (anims && animCount > 0)
        {
            UnloadModelAnimations(anims, animCount);
            anims = nullptr;
            animCount = 0;
        }
        UnloadModel(model);
        loaded = false;
    }
};

struct ShaderBundle
{
    Shader lit{};
    int litUseSkinningLoc = -1;
    int litEnableLightingLoc = -1;
    int litCelShadingLoc = -1;
    int litLightDirLoc = -1;

    Shader instanced{};
    int instUseSkinningLoc = -1;
    int instEnableLightingLoc = -1;
    int instCelShadingLoc = -1;
    int instLightDirLoc = -1;

    Shader outline{};
    int outlineTexelLoc = -1;
    int outlineRadiusLoc = -1;
    int outlineColorLoc = -1;

    bool Load(const fs::path& shaderDir)
    {
        std::string litVs = (shaderDir / "voxel_lit.vs").string();
        std::string instVs = (shaderDir / "voxel_instanced.vs").string();
        std::string litFs = (shaderDir / "voxel_lit.fs").string();
        std::string outlineFs = (shaderDir / "outline_post.fs").string();

        lit = LoadShader(litVs.c_str(), litFs.c_str());
        lit.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(lit, "mvp");
        lit.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocation(lit, "matModel");
        lit.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(lit, "vertexBoneIds");
        lit.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(lit, "vertexBoneWeights");
        lit.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(lit, "boneMatrices");
        litUseSkinningLoc = GetShaderLocation(lit, "useSkinning");
        litEnableLightingLoc = GetShaderLocation(lit, "enableLighting");
        litCelShadingLoc = GetShaderLocation(lit, "celShading");
        litLightDirLoc = GetShaderLocation(lit, "lightDir");

        instanced = LoadShader(instVs.c_str(), litFs.c_str());
        instanced.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(instanced, "mvp");
        instanced.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(instanced, "instanceTransform");
        instanced.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(instanced, "vertexBoneIds");
        instanced.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(instanced, "vertexBoneWeights");
        instanced.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(instanced, "boneMatrices");
        instUseSkinningLoc = GetShaderLocation(instanced, "useSkinning");
        instEnableLightingLoc = GetShaderLocation(instanced, "enableLighting");
        instCelShadingLoc = GetShaderLocation(instanced, "celShading");
        instLightDirLoc = GetShaderLocation(instanced, "lightDir");

        outline = LoadShader(nullptr, outlineFs.c_str());
        outlineTexelLoc = GetShaderLocation(outline, "texelSize");
        outlineRadiusLoc = GetShaderLocation(outline, "outlineRadius");
        outlineColorLoc = GetShaderLocation(outline, "outlineColor");

        float lightDir[3] = { 0.48f, 0.85f, 0.55f };
        int on = 1;
        int off = 0;
        SetShaderValue(lit, litLightDirLoc, lightDir, SHADER_UNIFORM_VEC3);
        SetShaderValue(lit, litEnableLightingLoc, &on, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litCelShadingLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litUseSkinningLoc, &off, SHADER_UNIFORM_INT);

        SetShaderValue(instanced, instLightDirLoc, lightDir, SHADER_UNIFORM_VEC3);
        SetShaderValue(instanced, instEnableLightingLoc, &on, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instCelShadingLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instUseSkinningLoc, &off, SHADER_UNIFORM_INT);

        float inkCol[4] = { 18.0f / 255.0f, 10.0f / 255.0f, 22.0f / 255.0f, 1.0f };
        float radius = 2.0f;
        SetShaderValue(outline, outlineColorLoc, inkCol, SHADER_UNIFORM_VEC4);
        SetShaderValue(outline, outlineRadiusLoc, &radius, SHADER_UNIFORM_FLOAT);

        return (lit.id > 0 && instanced.id > 0 && outline.id > 0);
    }

    void SetLighting(bool enabled)
    {
        int val = enabled ? 1 : 0;
        SetShaderValue(lit, litEnableLightingLoc, &val, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instEnableLightingLoc, &val, SHADER_UNIFORM_INT);
    }

    void SetCelShading(bool enabled)
    {
        int val = enabled ? 1 : 0;
        SetShaderValue(lit, litCelShadingLoc, &val, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instCelShadingLoc, &val, SHADER_UNIFORM_INT);
    }

    void Unload()
    {
        if (lit.id > 0) UnloadShader(lit);
        if (instanced.id > 0) UnloadShader(instanced);
        if (outline.id > 0) UnloadShader(outline);
    }
};

static Camera3D MakeQuarterViewCamera(Vector3 target, float orthoSize, float yawDeg = 45.0f, float pitchDeg = 35.264f)
{
    Camera3D cam{};
    float yaw = yawDeg * DEG2RAD;
    float pitch = pitchDeg * DEG2RAD;
    float dist = 40.0f;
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

static void DrawQuarterGround(float extent, float step)
{
    // Subtle checkerboard / RPG tactics ground tiles
    int halfCells = static_cast<int>(std::ceil(extent / step));
    Color cA = { 44, 50, 62, 255 };
    Color cB = { 52, 59, 73, 255 };
    if (halfCells <= 16)
    {
        for (int ix = -halfCells; ix < halfCells; ++ix)
        {
            for (int iz = -halfCells; iz < halfCells; ++iz)
            {
                Vector3 center = { (ix + 0.5f) * step, -0.02f, (iz + 0.5f) * step };
                Color col = ((ix + iz) & 1) == 0 ? cA : cB;
                DrawCube(center, step * 0.98f, 0.04f, step * 0.98f, col);
            }
        }
    }
    else
    {
        DrawPlane({ 0.0f, -0.01f, 0.0f }, { extent * 2.2f, extent * 2.2f }, cA);
        DrawGrid(std::min(halfCells * 2, 60), step * 2.0f);
    }
}

static void DrawAssetSingle(
    LoadedAsset& asset,
    ShaderBundle& shaders,
    const Matrix& worldTransform,
    bool gpuSkin)
{
    int useSkin = (gpuSkin && asset.boneCount > 0) ? 1 : 0;
    SetShaderValue(shaders.lit, shaders.litUseSkinningLoc, &useSkin, SHADER_UNIFORM_INT);
    Matrix full = MatrixMultiply(asset.baseTransform, worldTransform);

    for (int m = 0; m < asset.model.meshCount; ++m)
    {
        Material mat = asset.model.materials[asset.model.meshMaterial[m]];
        mat.shader = shaders.lit;
        DrawMesh(asset.model.meshes[m], mat, full);
    }
}

static void DrawAssetInstanced(
    LoadedAsset& asset,
    ShaderBundle& shaders,
    const std::vector<Matrix>& fullTransforms,
    bool gpuSkin)
{
    if (fullTransforms.empty()) return;
    int useSkin = (gpuSkin && asset.boneCount > 0) ? 1 : 0;
    SetShaderValue(shaders.instanced, shaders.instUseSkinningLoc, &useSkin, SHADER_UNIFORM_INT);

    for (int m = 0; m < asset.model.meshCount; ++m)
    {
        Mesh& mesh = asset.model.meshes[m];
        Material mat = asset.model.materials[asset.model.meshMaterial[m]];
        mat.shader = shaders.instanced;

        if (useSkin && mesh.boneMatrices != nullptr && mesh.boneCount > 0 &&
            shaders.instanced.locs[SHADER_LOC_BONE_MATRICES] >= 0)
        {
            rlEnableShader(shaders.instanced.id);
            rlSetUniformMatrices(shaders.instanced.locs[SHADER_LOC_BONE_MATRICES], mesh.boneMatrices, mesh.boneCount);
        }

        DrawMeshInstanced(mesh, mat, fullTransforms.data(), static_cast<int>(fullTransforms.size()));
    }
}

static std::vector<Matrix> BuildGridTransforms(const Matrix& baseTransform, int count, float spacing, float yawRad, bool includeBase)
{
    std::vector<Matrix> out;
    out.reserve(count);
    int cols = static_cast<int>(std::ceil(std::sqrt(static_cast<double>(count))));
    int rows = (count + cols - 1) / cols;
    float ox = 0.5f * (cols - 1) * spacing;
    float oz = 0.5f * (rows - 1) * spacing;

    for (int i = 0; i < count; ++i)
    {
        int r = i / cols;
        int c = i % cols;
        float x = c * spacing - ox;
        float z = r * spacing - oz;
        // Slight deterministic facing variation for large crowds so it looks alive
        float localYaw = yawRad + ((count > 1) ? (((i * 37) % 5) - 2) * 0.08f : 0.0f);
        Matrix world = MatrixMultiply(MatrixRotateY(localYaw), MatrixTranslate(x, 0.0f, z));
        out.push_back(includeBase ? MatrixMultiply(baseTransform, world) : world);
    }
    return out;
}

struct BenchResult
{
    std::string scenario_id;
    std::string asset_id;
    std::string render_mode;
    int instance_count = 0;
    bool anim_enabled = false;
    int clip_index = 0;
    std::string clip_name;
    int draw_calls_per_frame = 0;
    long long triangles_per_frame = 0;
    long long vertices_per_frame = 0;
    int measured_frames = 0;
    double elapsed_sec = 0.0;
    double avg_fps = 0.0;
    double min_fps = 0.0;
    double p01_low_fps = 0.0;
    double avg_ms = 0.0;
    double median_ms = 0.0;
    double p95_ms = 0.0;
    double max_ms = 0.0;
    double ram_working_set_mb = 0.0;
    double ram_private_mb = 0.0;
};

static BenchResult RunBenchmarkScenario(
    const std::string& scenarioId,
    LoadedAsset& asset,
    ShaderBundle& shaders,
    int instanceCount,
    const std::string& renderMode, // "static_draw", "cpu_skin", "gpu_skin", "gpu_instanced_static", "gpu_instanced_anim_1phase", "gpu_instanced_anim_4phase"
    int clipIndex,
    int warmupFrames = 30,
    int targetFrames = 180,
    double minDurationSec = 1.8)
{
    BenchResult res{};
    res.scenario_id = scenarioId;
    res.asset_id = asset.id;
    res.render_mode = renderMode;
    res.instance_count = instanceCount;
    res.clip_index = clipIndex;
    res.anim_enabled = (renderMode != "static_draw" && renderMode != "gpu_instanced_static");
    if (asset.animCount > 0 && clipIndex >= 0 && clipIndex < asset.animCount)
    {
        res.clip_name = (asset.anims[clipIndex].name[0] != '\0')
            ? std::string(asset.anims[clipIndex].name)
            : (clipIndex == 0 ? "Idle" : (clipIndex == 1 ? "Walk" : "Attack"));
    }
    else
    {
        res.clip_name = "None";
    }

    float spacing = (asset.targetHeight > 1.2f) ? 1.75f : 1.5f;
    int cols = static_cast<int>(std::ceil(std::sqrt(static_cast<double>(instanceCount))));
    float orthoSize = std::max(3.6f, cols * spacing * 0.92f + 2.2f);
    Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.85f, 0.0f }, orthoSize, 45.0f, 35.264f);

    std::vector<Matrix> worldOnly = BuildGridTransforms(asset.baseTransform, instanceCount, spacing, 0.0f, false);
    std::vector<Matrix> fullTransforms = BuildGridTransforms(asset.baseTransform, instanceCount, spacing, 0.0f, true);

    // Pre-split 4 phase buckets for gpu_instanced_anim_4phase
    std::vector<Matrix> phaseBuckets[4];
    if (renderMode == "gpu_instanced_anim_4phase")
    {
        for (int i = 0; i < instanceCount; ++i)
        {
            phaseBuckets[i % 4].push_back(fullTransforms[i]);
        }
    }

    int drawCallsPerFrame = 0;
    if (renderMode == "gpu_instanced_static" || renderMode == "gpu_instanced_anim_1phase")
    {
        drawCallsPerFrame = asset.totalMeshes;
    }
    else if (renderMode == "gpu_instanced_anim_4phase")
    {
        int nonEmpty = 0;
        for (int b = 0; b < 4; ++b) if (!phaseBuckets[b].empty()) ++nonEmpty;
        drawCallsPerFrame = nonEmpty * asset.totalMeshes;
    }
    else
    {
        drawCallsPerFrame = instanceCount * asset.totalMeshes;
    }

    res.draw_calls_per_frame = drawCallsPerFrame;
    res.triangles_per_frame = static_cast<long long>(asset.totalTriangles) * instanceCount;
    res.vertices_per_frame = static_cast<long long>(asset.totalVertices) * instanceCount;

    int frameCount = (asset.animCount > 0 && clipIndex < asset.animCount) ? std::max(1, asset.anims[clipIndex].frameCount) : 1;

    // Reset pose once for static draws if rigged
    if (!res.anim_enabled && asset.animCount > 0)
    {
        UpdateModelAnimationBones(asset.model, asset.anims[0], 0);
    }

    std::vector<double> frameMs;
    frameMs.reserve(1024);

    auto benchStart = std::chrono::steady_clock::now();
    int totalIter = 0;
    int measured = 0;

    WaitGpuFinish();
    auto prevTime = std::chrono::steady_clock::now();

    while (!WindowShouldClose())
    {
        int baseAnimFrame = (totalIter % frameCount);

        BeginDrawing();
        ClearBackground({ 28, 33, 44, 255 });
        BeginMode3D(cam);
        DrawQuarterGround(std::max(6.0f, cols * spacing * 0.65f), 1.5f);

        if (renderMode == "static_draw")
        {
            bool useRestSkin = (asset.boneCount > 0 && asset.animCount > 0);
            for (int i = 0; i < instanceCount; ++i)
            {
                DrawAssetSingle(asset, shaders, worldOnly[i], useRestSkin);
            }
        }
        else if (renderMode == "cpu_skin")
        {
            for (int i = 0; i < instanceCount; ++i)
            {
                int f = (baseAnimFrame + (i * 7)) % frameCount;
                UpdateModelAnimation(asset.model, asset.anims[clipIndex], f);
                DrawAssetSingle(asset, shaders, worldOnly[i], false);
            }
        }
        else if (renderMode == "gpu_skin")
        {
            for (int i = 0; i < instanceCount; ++i)
            {
                int f = (baseAnimFrame + (i * 7)) % frameCount;
                UpdateModelAnimationBones(asset.model, asset.anims[clipIndex], f);
                DrawAssetSingle(asset, shaders, worldOnly[i], true);
            }
        }
        else if (renderMode == "gpu_instanced_static")
        {
            bool useRestSkin = (asset.boneCount > 0 && asset.animCount > 0);
            DrawAssetInstanced(asset, shaders, fullTransforms, useRestSkin);
        }
        else if (renderMode == "gpu_instanced_anim_1phase")
        {
            UpdateModelAnimationBones(asset.model, asset.anims[clipIndex], baseAnimFrame);
            DrawAssetInstanced(asset, shaders, fullTransforms, true);
        }
        else if (renderMode == "gpu_instanced_anim_4phase")
        {
            for (int b = 0; b < 4; ++b)
            {
                if (phaseBuckets[b].empty()) continue;
                int f = (baseAnimFrame + (b * frameCount) / 4) % frameCount;
                UpdateModelAnimationBones(asset.model, asset.anims[clipIndex], f);
                DrawAssetInstanced(asset, shaders, phaseBuckets[b], true);
            }
        }

        EndMode3D();

        DrawRectangle(12, 12, 540, 62, { 14, 18, 26, 210 });
        DrawText(TextFormat("BENCH: %s | N=%d | %s", scenarioId.c_str(), instanceCount, renderMode.c_str()), 22, 20, 18, RAYWHITE);
        DrawText(TextFormat("Tris/Frame: %lld | DrawCalls: %d | FPS: %d", res.triangles_per_frame, drawCallsPerFrame, GetFPS()), 22, 44, 16, { 140, 220, 170, 255 });
        EndDrawing();

        // Synchronize GPU queue each frame so measured latency reflects true CPU+GPU work without multi-frame command-buffer stalls
        WaitGpuFinish();

        auto now = std::chrono::steady_clock::now();
        double dtMs = std::chrono::duration<double, std::milli>(now - prevTime).count();
        prevTime = now;

        if (totalIter >= warmupFrames)
        {
            if (measured == 0) benchStart = prevTime;
            frameMs.push_back(dtMs);
            ++measured;
        }

        double elapsed = std::chrono::duration<double>(now - benchStart).count();
        if (measured >= targetFrames && elapsed >= minDurationSec)
        {
            break;
        }
        if (measured >= 30 && elapsed >= 4.0)
        {
            break;
        }

        ++totalIter;
    }

    auto benchEnd = std::chrono::steady_clock::now();
    res.elapsed_sec = std::chrono::duration<double>(benchEnd - benchStart).count();
    res.measured_frames = static_cast<int>(frameMs.size());

    if (!frameMs.empty())
    {
        double sumMs = std::accumulate(frameMs.begin(), frameMs.end(), 0.0);
        res.avg_ms = sumMs / frameMs.size();
        res.avg_fps = (res.avg_ms > 1e-6) ? (1000.0 / res.avg_ms) : 0.0;

        std::vector<double> sorted = frameMs;
        std::sort(sorted.begin(), sorted.end());
        res.median_ms = sorted[sorted.size() / 2];
        size_t idx95 = std::min(sorted.size() - 1, static_cast<size_t>(sorted.size() * 0.95));
        size_t idx99 = std::min(sorted.size() - 1, static_cast<size_t>(sorted.size() * 0.99));
        res.p95_ms = sorted[idx95];
        res.max_ms = sorted.back();
        res.min_fps = (res.max_ms > 1e-6) ? (1000.0 / res.max_ms) : 0.0;

        // 1% low FPS = average of slowest 1% frames
        size_t worstCount = std::max<size_t>(1, sorted.size() / 100);
        double worstSum = 0.0;
        for (size_t k = sorted.size() - worstCount; k < sorted.size(); ++k) worstSum += sorted[k];
        double worstAvgMs = worstSum / worstCount;
        res.p01_low_fps = (worstAvgMs > 1e-6) ? (1000.0 / worstAvgMs) : 0.0;
        (void)idx99;
    }

    res.ram_working_set_mb = GetProcessWorkingSetMB();
    res.ram_private_mb = GetProcessPrivateBytesMB();

    std::cout << "[BENCH] " << scenarioId
              << " | N=" << instanceCount
              << " | mode=" << renderMode
              << " | DC=" << res.draw_calls_per_frame
              << " | tris=" << res.triangles_per_frame
              << " | avgFPS=" << std::fixed << std::setprecision(1) << res.avg_fps
              << " | 1%low=" << res.p01_low_fps
              << " | avgMs=" << std::setprecision(2) << res.avg_ms
              << " | p95Ms=" << res.p95_ms
              << "\n";

    return res;
}

static void RenderAndCapture(
    RenderTexture2D& captureRt,
    const std::string& outPng,
    const std::string& title,
    const std::string& subtitle,
    const Camera3D& cam,
    float groundExtent,
    float groundStep,
    const std::function<void()>& drawScene)
{
    // Render cleanly into an offscreen 1280x720 RenderTexture2D to avoid Windows DPI scaling borders
    BeginTextureMode(captureRt);
    ClearBackground({ 30, 36, 48, 255 });
    BeginMode3D(cam);
    DrawQuarterGround(groundExtent, groundStep);
    drawScene();
    EndMode3D();

    DrawRectangle(14, 14, 780, 62, { 14, 18, 26, 220 });
    DrawText(title.c_str(), 26, 22, 20, RAYWHITE);
    DrawText(subtitle.c_str(), 26, 48, 16, { 160, 225, 190, 255 });
    EndTextureMode();
    WaitGpuFinish();

    Image img = LoadImageFromTexture(captureRt.texture);
    ImageFlipVertical(&img);
    ExportImage(img, outPng.c_str());
    UnloadImage(img);
    std::cout << "[CAPTURE] Saved " << outPng << "\n";
}

static std::string JsonEscape(const std::string& s)
{
    std::ostringstream oss;
    for (char c : s)
    {
        if (c == '\\') oss << "\\\\";
        else if (c == '"') oss << "\\\"";
        else if (c == '\n') oss << "\\n";
        else oss << c;
    }
    return oss.str();
}

static void WriteBenchmarkJson(
    const fs::path& outPath,
    int screenW,
    int screenH,
    const std::vector<LoadedAsset*>& assets,
    const std::vector<BenchResult>& results)
{
    fs::create_directories(outPath.parent_path());
    std::ofstream f(outPath, std::ios::binary);
    f << std::fixed << std::setprecision(3);
    f << "{\n";
    f << "  \"viewer\": \"quarter_viewer (C++17 + raylib 5.5 OpenGL 3.3)\",\n";
    f << "  \"resolution\": [" << screenW << ", " << screenH << "],\n";
    f << "  \"camera\": {\n";
    f << "    \"projection\": \"CAMERA_ORTHOGRAPHIC\",\n";
    f << "    \"azimuth_deg\": 45.0,\n";
    f << "    \"elevation_deg\": 35.264\n";
    f << "  },\n";
    f << "  \"assets\": [\n";
    for (size_t i = 0; i < assets.size(); ++i)
    {
        const auto* a = assets[i];
        f << "    {\n";
        f << "      \"id\": \"" << JsonEscape(a->id) << "\",\n";
        f << "      \"label\": \"" << JsonEscape(a->label) << "\",\n";
        f << "      \"path\": \"" << JsonEscape(a->path) << "\",\n";
        f << "      \"meshes\": " << a->totalMeshes << ",\n";
        f << "      \"triangles\": " << a->totalTriangles << ",\n";
        f << "      \"vertices\": " << a->totalVertices << ",\n";
        f << "      \"bones\": " << a->boneCount << ",\n";
        f << "      \"anim_clips\": " << a->animCount << "\n";
        f << "    }" << (i + 1 < assets.size() ? "," : "") << "\n";
    }
    f << "  ],\n";
    f << "  \"benchmarks\": [\n";
    for (size_t i = 0; i < results.size(); ++i)
    {
        const auto& r = results[i];
        f << "    {\n";
        f << "      \"scenario_id\": \"" << JsonEscape(r.scenario_id) << "\",\n";
        f << "      \"asset_id\": \"" << JsonEscape(r.asset_id) << "\",\n";
        f << "      \"render_mode\": \"" << JsonEscape(r.render_mode) << "\",\n";
        f << "      \"instance_count\": " << r.instance_count << ",\n";
        f << "      \"anim_enabled\": " << (r.anim_enabled ? "true" : "false") << ",\n";
        f << "      \"clip_name\": \"" << JsonEscape(r.clip_name) << "\",\n";
        f << "      \"draw_calls_per_frame\": " << r.draw_calls_per_frame << ",\n";
        f << "      \"triangles_per_frame\": " << r.triangles_per_frame << ",\n";
        f << "      \"vertices_per_frame\": " << r.vertices_per_frame << ",\n";
        f << "      \"measured_frames\": " << r.measured_frames << ",\n";
        f << "      \"elapsed_sec\": " << r.elapsed_sec << ",\n";
        f << "      \"avg_fps\": " << r.avg_fps << ",\n";
        f << "      \"min_fps\": " << r.min_fps << ",\n";
        f << "      \"p01_low_fps\": " << r.p01_low_fps << ",\n";
        f << "      \"avg_ms\": " << r.avg_ms << ",\n";
        f << "      \"median_ms\": " << r.median_ms << ",\n";
        f << "      \"p95_ms\": " << r.p95_ms << ",\n";
        f << "      \"max_ms\": " << r.max_ms << ",\n";
        f << "      \"ram_working_set_mb\": " << r.ram_working_set_mb << ",\n";
        f << "      \"ram_private_mb\": " << r.ram_private_mb << "\n";
        f << "    }" << (i + 1 < results.size() ? "," : "") << "\n";
    }
    f << "  ]\n";
    f << "}\n";
    f.close();
    std::cout << "[JSON] Wrote " << outPath.string() << "\n";
}

static void RenderAndCaptureOutlined(
    RenderTexture2D& captureRt,
    RenderTexture2D& charRt,
    ShaderBundle& shaders,
    const std::string& outPng,
    const std::string& title,
    const std::string& subtitle,
    const Camera3D& cam,
    float groundExtent,
    float groundStep,
    float outlineRadiusPx,
    bool brightBg,
    const std::function<void()>& drawModels)
{
    // Pass 1: Render crisp 3D characters/props onto transparent RGBA target
    BeginTextureMode(charRt);
    ClearBackground({ 0, 0, 0, 0 });
    BeginMode3D(cam);
    drawModels();
    EndMode3D();
    EndTextureMode();

    // Pass 2: Render quarter-view tactics ground + composite outlined characters over it
    float texel[2] = { 1.0f / static_cast<float>(charRt.texture.width), 1.0f / static_cast<float>(charRt.texture.height) };
    SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
    SetShaderValue(shaders.outline, shaders.outlineRadiusLoc, &outlineRadiusPx, SHADER_UNIFORM_FLOAT);

    BeginTextureMode(captureRt);
    if (brightBg)
    {
        ClearBackground({ 207, 216, 253, 255 });
    }
    else
    {
        ClearBackground({ 34, 42, 58, 255 });
        BeginMode3D(cam);
        DrawQuarterGround(groundExtent, groundStep);
        EndMode3D();
    }

    BeginShaderMode(shaders.outline);
    Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(charRt.texture.width), -static_cast<float>(charRt.texture.height) };
    DrawTextureRec(charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
    EndShaderMode();

    DrawRectangle(14, 14, 860, 62, { 14, 18, 26, 220 });
    DrawText(title.c_str(), 26, 22, 20, RAYWHITE);
    DrawText(subtitle.c_str(), 26, 48, 16, { 160, 225, 190, 255 });
    EndTextureMode();
    WaitGpuFinish();

    Image img = LoadImageFromTexture(captureRt.texture);
    ImageFlipVertical(&img);
    ExportImage(img, outPng.c_str());
    UnloadImage(img);
    std::cout << "[CAPTURE] Saved " << outPng << "\n";
}

struct TacticsDemoMap
{
    std::string mapId;
    int width = 0;
    int depth = 0;
    std::vector<int> heights;
    std::vector<int> terrains; // 0=normal, 1=blocked, 2=fire, 3=water
    struct Unit { int faction; int gx; int gz; int clsId; };
    std::vector<Unit> units;

    bool Load(const fs::path& txtPath)
    {
        std::ifstream f(txtPath);
        if (!f) return false;
        f >> mapId >> width >> depth;
        heights.resize(width * depth);
        terrains.resize(width * depth);
        for (int gz = 0; gz < depth; ++gz)
        {
            for (int gx = 0; gx < width; ++gx)
            {
                std::string tok;
                f >> tok;
                auto colon = tok.find(':');
                heights[gz * width + gx] = std::stoi(tok.substr(0, colon));
                terrains[gz * width + gx] = std::stoi(tok.substr(colon + 1));
            }
        }
        std::string tag;
        int uCount = 0;
        if (f >> tag >> uCount && tag == "UNITS")
        {
            units.resize(uCount);
            for (int i = 0; i < uCount; ++i)
            {
                f >> units[i].faction >> units[i].gx >> units[i].gz >> units[i].clsId;
            }
        }
        return true;
    }
};

static void DrawFlatRing3D(float cx, float y, float cz, float rIn, float rOut, Color col)
{
    constexpr int segs = 28;
    for (int i = 0; i < segs; ++i)
    {
        float a0 = 2.0f * PI * i / segs;
        float a1 = 2.0f * PI * (i + 1) / segs;
        Vector3 i0{ cx + std::cos(a0) * rIn, y, cz + std::sin(a0) * rIn };
        Vector3 o0{ cx + std::cos(a0) * rOut, y, cz + std::sin(a0) * rOut };
        Vector3 i1{ cx + std::cos(a1) * rIn, y, cz + std::sin(a1) * rIn };
        Vector3 o1{ cx + std::cos(a1) * rOut, y, cz + std::sin(a1) * rOut };
        DrawTriangle3D(i0, i1, o0, col);
        DrawTriangle3D(i1, o1, o0, col);
    }
}

int main(int argc, char** argv)
{
    bool autoPhase7 = false;
    bool autoPhase8 = false;
    bool tacticsDemo = false;
    std::string customModelPath;
    std::string lineupPathsArg;
    std::string sceneFileArg;
    std::string outPngArg;
    std::string titleArg = "Voxel Lineup Verification";
    std::string subtitleArg;
    int lineupClip = 0;
    float lineupAnimFrac = 0.0f;
    float lineupCamYaw = 35.0f;
    float lineupCamPitch = 30.0f;
    float lineupModelYaw = 0.0f;
    float lineupSpacing = 2.0f;
    float lineupOrtho = 0.0f;
    Vector3 camTargetArg = { 0.0f, 0.85f, 0.0f };
    bool hasCamTargetArg = false;
    bool lineupPreserveScale = false;
    fs::path repoRoot = fs::current_path();
    if (!fs::exists(repoRoot / "viewer" / "shaders") && argc > 0 && argv[0] != nullptr)
    {
        fs::path probe = fs::weakly_canonical(fs::path(argv[0])).parent_path();
        for (int depth = 0; depth < 5; ++depth)
        {
            if (fs::exists(probe / "viewer" / "shaders")) { repoRoot = probe; break; }
            if (!probe.has_parent_path() || probe == probe.parent_path()) break;
            probe = probe.parent_path();
        }
    }

    for (int i = 1; i < argc; ++i)
    {
        std::string arg = argv[i];
        if (arg == "--auto-phase7") autoPhase7 = true;
        else if (arg == "--auto-phase8") autoPhase8 = true;
        else if (arg == "--tactics-demo") tacticsDemo = true;
        else if (arg == "--model" && i + 1 < argc) customModelPath = argv[++i];
        else if (arg == "--lineup" && i + 1 < argc) lineupPathsArg = argv[++i];
        else if (arg == "--scene" && i + 1 < argc) sceneFileArg = argv[++i];
        else if (arg == "--out" && i + 1 < argc) outPngArg = argv[++i];
        else if (arg == "--title" && i + 1 < argc) titleArg = argv[++i];
        else if (arg == "--subtitle" && i + 1 < argc) subtitleArg = argv[++i];
        else if (arg == "--clip" && i + 1 < argc) lineupClip = std::stoi(argv[++i]);
        else if (arg == "--anim-frac" && i + 1 < argc) lineupAnimFrac = std::stof(argv[++i]);
        else if (arg == "--cam-yaw" && i + 1 < argc) lineupCamYaw = std::stof(argv[++i]);
        else if (arg == "--cam-pitch" && i + 1 < argc) lineupCamPitch = std::stof(argv[++i]);
        else if (arg == "--cam-target" && i + 1 < argc)
        {
            std::string tstr = argv[++i];
            std::replace(tstr.begin(), tstr.end(), ',', ' ');
            std::istringstream tss(tstr);
            if (tss >> camTargetArg.x >> camTargetArg.y >> camTargetArg.z) hasCamTargetArg = true;
        }
        else if (arg == "--model-yaw" && i + 1 < argc) lineupModelYaw = std::stof(argv[++i]);
        else if (arg == "--spacing" && i + 1 < argc) lineupSpacing = std::stof(argv[++i]);
        else if (arg == "--ortho" && i + 1 < argc) lineupOrtho = std::stof(argv[++i]);
        else if (arg == "--preserve-scale") lineupPreserveScale = true;
        else if (arg == "--root" && i + 1 < argc) repoRoot = argv[++i];
    }

    const bool lineupMode = !lineupPathsArg.empty();
    const bool sceneMode = !sceneFileArg.empty();
    const int screenW = 1280;
    const int screenH = 720;

    SetTraceLogLevel(LOG_WARNING);
    SetConfigFlags(FLAG_MSAA_4X_HINT);
    InitWindow(screenW, screenH, "pixel-to-voxel-pipeline C++ Quarter-View Viewer (raylib 5.5 / OpenGL 3.3)");
    SetTargetFPS((autoPhase7 || autoPhase8 || tacticsDemo || lineupMode || sceneMode) ? 0 : 60);

    ShaderBundle shaders;
    if (!shaders.Load(repoRoot / "viewer" / "shaders"))
    {
        std::cerr << "[ERROR] Failed to load shaders.\n";
        CloseWindow();
        return 1;
    }

    if (sceneMode)
    {
        struct SceneInst
        {
            std::string path;
            float x = 0.0f, y = 0.0f, z = 0.0f;
            float rotY = 0.0f;
            float scale = 1.0f;
            int outline = 0;
            int clip = 0;
            float animFrac = 0.0f;
        };

        std::ifstream sf(sceneFileArg);
        if (!sf)
        {
            std::cerr << "[ERROR] Failed to open scene file: " << sceneFileArg << "\n";
            shaders.Unload();
            CloseWindow();
            return 1;
        }

        std::vector<SceneInst> insts;
        std::string line;
        while (std::getline(sf, line))
        {
            auto hashPos = line.find('#');
            if (hashPos != std::string::npos) line = line.substr(0, hashPos);
            std::istringstream iss(line);
            SceneInst si;
            if (iss >> si.path >> si.x >> si.y >> si.z)
            {
                iss >> si.rotY >> si.scale >> si.outline >> si.clip >> si.animFrac;
                if (si.scale <= 0.0f) si.scale = 1.0f;
                insts.push_back(si);
            }
        }

        std::unordered_map<std::string, LoadedAsset> cache;
        Vector3 minPt{ 1e9f, 1e9f, 1e9f };
        Vector3 maxPt{ -1e9f, -1e9f, -1e9f };
        for (const auto& si : insts)
        {
            minPt.x = std::min(minPt.x, si.x);
            minPt.y = std::min(minPt.y, si.y);
            minPt.z = std::min(minPt.z, si.z);
            maxPt.x = std::max(maxPt.x, si.x);
            maxPt.y = std::max(maxPt.y, si.y);
            maxPt.z = std::max(maxPt.z, si.z);

            if (cache.find(si.path) == cache.end())
            {
                fs::path p(si.path);
                if (!p.is_absolute()) p = repoRoot / p;
                LoadedAsset la;
                if (!la.Load(p.stem().string(), p.stem().string(), p.string(), 1.0f))
                {
                    std::cerr << "[ERROR] Failed to load scene GLB: " << p.string() << "\n";
                    for (auto& kv : cache) kv.second.Unload();
                    shaders.Unload();
                    CloseWindow();
                    return 1;
                }
                // Scene GLBs are already world-normalized (1.0m tiles, grounded characters)
                la.baseTransform = MatrixIdentity();
                cache.emplace(si.path, std::move(la));
            }
        }

        Vector3 target = hasCamTargetArg
            ? camTargetArg
            : Vector3{ 0.5f * (minPt.x + maxPt.x), 0.5f * (minPt.y + maxPt.y) + 0.35f, 0.5f * (minPt.z + maxPt.z) };
        float span = std::max({ 4.0f, maxPt.x - minPt.x + 2.0f, maxPt.z - minPt.z + 2.0f });
        float ortho = (lineupOrtho > 0.1f) ? lineupOrtho : (span * 0.72f);
        Camera3D cam = MakeQuarterViewCamera(target, ortho, lineupCamYaw, lineupCamPitch);

        RenderTexture2D capRt = LoadRenderTexture(screenW, screenH);
        shaders.SetLighting(true);
        shaders.SetCelShading(true);

        long long totalTris = 0;
        for (const auto& si : insts) totalTris += cache[si.path].totalTriangles;

        std::string sub = subtitleArg;
        if (sub.empty())
        {
            std::ostringstream oss;
            oss << insts.size() << " instances (" << cache.size() << " unique GLBs) | "
                << totalTris << " tris | Cel Quarter-View Diorama";
            sub = oss.str();
        }
        std::string outPath = outPngArg.empty() ? (repoRoot / "outputs/renders/scene_capture.png").string() : outPngArg;
        fs::create_directories(fs::path(outPath).parent_path());

        BeginTextureMode(capRt);
        ClearBackground({ 30, 38, 52, 255 });
        BeginMode3D(cam);
        for (const auto& si : insts)
        {
            LoadedAsset& a = cache[si.path];
            bool useSkin = (a.boneCount > 0 && a.animCount > 0);
            if (useSkin)
            {
                int cIdx = std::clamp(si.clip, 0, a.animCount - 1);
                int fc = std::max(1, a.anims[cIdx].frameCount);
                int fr = std::clamp(static_cast<int>(std::round(si.animFrac * (fc - 1))), 0, fc - 1);
                UpdateModelAnimationBones(a.model, a.anims[cIdx], fr);
            }
            Matrix sc = MatrixScale(si.scale, si.scale, si.scale);
            Matrix rot = MatrixRotateY(si.rotY * DEG2RAD);
            Matrix tr = MatrixTranslate(si.x, si.y, si.z);
            // raymath MatrixMultiply(A, B) applies A then B (row-vector convention): scale -> rotate -> translate!
            Matrix world = MatrixMultiply(MatrixMultiply(sc, rot), tr);
            DrawAssetSingle(a, shaders, world, useSkin);
        }
        EndMode3D();

        DrawRectangle(14, 14, 860, 62, { 14, 18, 26, 210 });
        DrawText(titleArg.c_str(), 26, 22, 20, RAYWHITE);
        DrawText(sub.c_str(), 26, 48, 15, { 150, 225, 185, 255 });
        EndTextureMode();

        Image img = LoadImageFromTexture(capRt.texture);
        ImageFlipVertical(&img);
        ExportImage(img, outPath.c_str());
        UnloadImage(img);
        std::cout << "[CAPTURE] Saved " << outPath << "\n";

        UnloadRenderTexture(capRt);
        for (auto& kv : cache) kv.second.Unload();
        shaders.Unload();
        CloseWindow();
        return 0;
    }

    if (lineupMode)
    {
        std::vector<std::string> paths;
        std::stringstream ss(lineupPathsArg);
        std::string item;
        while (std::getline(ss, item, ','))
        {
            if (!item.empty()) paths.push_back(item);
        }
        std::vector<LoadedAsset> lineupAssets(paths.size());
        for (size_t i = 0; i < paths.size(); ++i)
        {
            std::string fname = fs::path(paths[i]).stem().string();
            if (!lineupAssets[i].Load(fname, fname, paths[i], 1.85f))
            {
                std::cerr << "[ERROR] Failed to load lineup GLB: " << paths[i] << "\n";
                shaders.Unload();
                CloseWindow();
                return 1;
            }
            if (lineupPreserveScale)
            {
                float cx = 0.5f * (lineupAssets[i].rawBounds.min.x + lineupAssets[i].rawBounds.max.x);
                float cz = 0.5f * (lineupAssets[i].rawBounds.min.z + lineupAssets[i].rawBounds.max.z);
                float minY = lineupAssets[i].rawBounds.min.y;
                lineupAssets[i].baseTransform = MatrixTranslate(-cx, -minY, -cz);
            }
        }

        RenderTexture2D capRt = LoadRenderTexture(screenW, screenH);
        RenderTexture2D chrRt = LoadRenderTexture(screenW, screenH);
        shaders.SetLighting(true);
        shaders.SetCelShading(true);

        const int n = static_cast<int>(lineupAssets.size());
        float ortho = (lineupOrtho > 0.1f) ? lineupOrtho : std::max(3.6f, n * lineupSpacing * 0.62f + 1.8f);
        Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.85f, 0.0f }, ortho, lineupCamYaw, lineupCamPitch);

        std::string sub = subtitleArg;
        if (sub.empty())
        {
            std::ostringstream oss;
            const char* cnames[] = { "Idle", "Walk", "Attack" };
            oss << n << " models | Clip " << lineupClip << " ("
                << ((lineupClip >= 0 && lineupClip < 3) ? cnames[lineupClip] : "Custom")
                << ") @ " << std::fixed << std::setprecision(0) << (lineupAnimFrac * 100.0f)
                << "% | Cel + 2px 3D Ink Outline";
            sub = oss.str();
        }
        std::string outPath = outPngArg.empty() ? (repoRoot / "outputs/renders/lineup_capture.png").string() : outPngArg;
        fs::create_directories(fs::path(outPath).parent_path());

        RenderAndCaptureOutlined(capRt, chrRt, shaders, outPath, titleArg, sub, cam,
            std::max(7.0f, n * lineupSpacing * 0.75f), 1.0f, 2.0f, false, [&]() {
                float startX = -0.5f * (n - 1) * lineupSpacing;
                for (int i = 0; i < n; ++i)
                {
                    LoadedAsset& a = lineupAssets[i];
                    bool useSkin = (a.boneCount > 0 && a.animCount > 0);
                    if (useSkin)
                    {
                        int cIdx = std::clamp(lineupClip, 0, a.animCount - 1);
                        int fc = std::max(1, a.anims[cIdx].frameCount);
                        int fr = std::clamp(static_cast<int>(std::round(lineupAnimFrac * (fc - 1))), 0, fc - 1);
                        UpdateModelAnimationBones(a.model, a.anims[cIdx], fr);
                    }
                    Matrix rot = MatrixRotateY(lineupModelYaw * DEG2RAD);
                    Matrix pos = MatrixTranslate(startX + i * lineupSpacing, 0.0f, 0.0f);
                    Matrix world = MatrixMultiply(MatrixMultiply(a.baseTransform, rot), pos);
                    DrawAssetSingle(a, shaders, world, useSkin);
                }
            });

        UnloadRenderTexture(capRt);
        UnloadRenderTexture(chrRt);
        for (auto& a : lineupAssets) a.Unload();
        shaders.Unload();
        CloseWindow();
        return 0;
    }

    LoadedAsset chibiV2, chibiV2Ao, charGreedy, charAo, charRanger, charLod32, chestAtlas, customAsset;
    chibiV2.Load("chibi_v2_greedy_single", "Chibi v2 HQ (32px, 5.9k tris, 21b)", (repoRoot / "outputs/glb/phase8/chibi_v2_greedy_single.glb").string(), 1.85f);
    chibiV2Ao.Load("chibi_v2_greedy_ao", "Chibi v2 HQ+AO (32px, 7.7k tris, 21b)", (repoRoot / "outputs/glb/phase8/chibi_v2_greedy_ao.glb").string(), 1.85f);
    charGreedy.Load("char_greedy_single", "Char1 v1 Greedy (64px, 16k tris, 19b)", (repoRoot / "outputs/glb/phase6/char_greedy_single.glb").string(), 1.85f);
    charAo.Load("char_greedy_ao", "Char1 v1 Greedy+AO (64px, 19.6k tris)", (repoRoot / "outputs/glb/phase6/char_greedy_ao.glb").string(), 1.85f);
    charRanger.Load("emerald_ranger", "Char2 Emerald Ranger (19b)", (repoRoot / "outputs/glb/phase5_emerald_ranger_rigged.glb").string(), 1.85f);
    charLod32.Load("char_lod_32px_static", "Char1 LOD 32px Static", (repoRoot / "outputs/glb/phase6/char_lod_32px_static.glb").string(), 1.85f);
    chestAtlas.Load("chest_greedy_color_atlas", "Chest ColorAtlas (208 tris)", (repoRoot / "outputs/glb/phase6/chest_greedy_color_atlas.glb").string(), 1.05f);

    std::vector<LoadedAsset*> assets;
    if (!customModelPath.empty() && customAsset.Load("custom", fs::path(customModelPath).filename().string(), customModelPath, 1.85f))
    {
        assets.push_back(&customAsset);
    }
    if (chibiV2.loaded) assets.push_back(&chibiV2);
    if (chibiV2Ao.loaded) assets.push_back(&chibiV2Ao);
    if (charGreedy.loaded) assets.push_back(&charGreedy);
    if (charAo.loaded) assets.push_back(&charAo);
    if (charRanger.loaded) assets.push_back(&charRanger);
    if (chestAtlas.loaded) assets.push_back(&chestAtlas);
    if (charLod32.loaded) assets.push_back(&charLod32);

    if (assets.empty())
    {
        std::cerr << "[ERROR] No GLB assets loaded.\n";
        shaders.Unload();
        CloseWindow();
        return 1;
    }

    if (tacticsDemo)
    {
        fs::path terrainDir = repoRoot / "outputs/tactics_lab_terrain/glb";
        fs::path mapDir = repoRoot / "outputs/tactics_lab_terrain/demo_maps";
        fs::path outDir = repoRoot / "outputs/renders/tactics_terrain";
        fs::create_directories(outDir);

        // Load all 22 modular terrain variation GLBs directly with ZERO runtime scaling!
        struct TileDef { const char* file; bool allowRot90; };
        static constexpr int kTileCount = 22;
        const TileDef tileDefs[kTileCount] = {
            /* 0..2  h0 grass   */ { "tile_grass_h0.glb", true }, { "tile_grass_h0_flowers.glb", true }, { "tile_grass_h0_pebbles.glb", true },
            /* 3..4  h1 meadow  */ { "tile_meadow_h1.glb", true }, { "tile_meadow_h1_clover.glb", true },
            /* 5..7  h2 stone   */ { "tile_stone_h2.glb", true }, { "tile_stone_h2_cracked.glb", true }, { "tile_stone_h2_bridge.glb", false },
            /* 8..9  h3 citadel */ { "tile_citadel_h3.glb", true }, { "tile_citadel_h3_crest.glb", true },
            /* 10..13 blocked   */ { "tile_blocked.glb", true }, { "tile_blocked_pillar.glb", true }, { "tile_blocked_tree.glb", true }, { "tile_blocked_crate.glb", true },
            /* 14..15 fire      */ { "tile_fire.glb", true }, { "tile_fire_embers.glb", true },
            /* 16..17 water     */ { "tile_water.glb", true }, { "tile_water_lily.glb", true },
            /* 18..19 dirt skrt */ { "tile_cliff_dirt.glb", true }, { "tile_cliff_dirt_roots.glb", true },
            /* 20..21 ston skrt */ { "tile_cliff_stone.glb", true }, { "tile_cliff_stone_moss.glb", true },
        };
        Model tileModels[kTileCount]{};
        int tileTris[kTileCount]{};
        for (int t = 0; t < kTileCount; ++t)
        {
            std::string p = (terrainDir / tileDefs[t].file).string();
            tileModels[t] = LoadModel(p.c_str());
            for (int m = 0; m < tileModels[t].meshCount; ++m) tileTris[t] += tileModels[t].meshes[m].triangleCount;
            for (int m = 0; m < tileModels[t].materialCount; ++m)
            {
                Texture2D& tex = tileModels[t].materials[m].maps[MATERIAL_MAP_DIFFUSE].texture;
                if (tex.id > 0)
                {
                    SetTextureFilter(tex, TEXTURE_FILTER_POINT);
                    SetTextureWrap(tex, TEXTURE_WRAP_CLAMP);
                }
            }
        }

        auto tileHash = [](int gx, int gz, int salt) -> uint32_t {
            uint32_t h = (static_cast<uint32_t>(gx) * 73856093u) ^ (static_cast<uint32_t>(gz) * 19349663u) ^ (static_cast<uint32_t>(salt) * 83492791u);
            h ^= (h >> 16);
            h *= 0x7feb352du;
            h ^= (h >> 15);
            return h;
        };

        // Load all 7 game-native rigged Chibi units at IDENTITY scale (1.0 — zero runtime scaling needed!)
        static constexpr int kUnitClasses = 7;
        const char* unitFiles[kUnitClasses] = {
            "unit_vanguard.glb", "unit_heavy.glb", "unit_lancer.glb", "unit_archer.glb",
            "unit_enemy_guard.glb", "unit_enemy_lancer.glb", "unit_enemy_archer.glb"
        };
        fs::path unitDir = repoRoot / "outputs/tactics_lab_units/glb";
        LoadedAsset unitRoster[kUnitClasses];
        for (int u = 0; u < kUnitClasses; ++u)
        {
            unitRoster[u].Load(unitFiles[u], unitFiles[u], (unitDir / unitFiles[u]).string(), 1.25f);
            // Override baseTransform to pure Identity to PROVE the baked Tactics Lab GLB coordinates work out-of-the-box!
            unitRoster[u].baseTransform = MatrixIdentity();
        }

        RenderTexture2D captureRt = LoadRenderTexture(screenW, screenH);
        RenderTexture2D charRt = LoadRenderTexture(screenW, screenH);
        shaders.SetCelShading(true);

        // 0) Render full 7-Class Tactics Lab Roster Lineup Showcase (Player 4 + Enemy 3, Identity Scale = 1.0!)
        {
            for (int u = 0; u < kUnitClasses; ++u)
            {
                if (unitRoster[u].loaded && unitRoster[u].animCount > 0)
                {
                    UpdateModelAnimationBones(unitRoster[u].model, unitRoster[u].anims[0], 12);
                }
            }
            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.65f, 0.0f }, 4.9f, 34.0f, 28.0f);
            RenderAndCaptureOutlined(
                captureRt, charRt, shaders,
                (outDir / "04_units_roster_lineup.png").string(),
                "Tactics Lab Complete 7-Unit Chibi Roster (Native 1.25m Scale, 21 Bones, Khronos 0 err)",
                "Player: Vanguard | Heavy | Lancer | Archer   ---   Enemy: Guard | Lancer | Archer",
                cam, 7.0f, 1.0f, 2.0f, false,
                [&]() {
                    for (int u = 0; u < kUnitClasses; ++u)
                    {
                        float ox = (static_cast<float>(u) - 3.0f) * 1.18f + (u >= 4 ? 0.25f : -0.15f);
                        float oz = (static_cast<float>(u) - 3.0f) * -0.22f;
                        if (unitRoster[u].loaded)
                        {
                            DrawAssetSingle(unitRoster[u], shaders, MatrixMultiply(MatrixRotateY(0.18f), MatrixTranslate(ox, 0.0f, oz)), true);
                        }
                    }
                });
        }

        auto renderTacticsMap = [&](const std::string& mapName, const std::string& outPng, float camYaw, float camPitch, float orthoSize, bool benchFps) {
            TacticsDemoMap m;
            if (!m.Load(mapDir / (mapName + ".txt")))
            {
                std::cerr << "[ERROR] Cannot load map: " << mapName << "\n";
                return;
            }
            std::vector<Matrix> batches[kTileCount];
            float cx = 0.5f * (m.width - 1);
            float cz = 0.5f * (m.depth - 1);
            constexpr float STEP_H = 0.5f;

            auto isWaterAt = [&](int gx, int gz) -> bool {
                if (gx < 0 || gz < 0 || gx >= m.width || gz >= m.depth) return false;
                return m.terrains[gz * m.width + gx] == 3;
            };

            for (int gz = 0; gz < m.depth; ++gz)
            {
                for (int gx = 0; gx < m.width; ++gx)
                {
                    int h = m.heights[gz * m.width + gx];
                    int terr = m.terrains[gz * m.width + gx];
                    float wx = static_cast<float>(gx) - cx;
                    float wz = static_cast<float>(gz) - cz;
                    float topY = h * STEP_H;

                    uint32_t hv = tileHash(gx, gz, h * 17 + terr * 31);
                    int r100 = static_cast<int>(hv % 100u);
                    bool adjWater = isWaterAt(gx - 1, gz) || isWaterAt(gx + 1, gz) || isWaterAt(gx, gz - 1) || isWaterAt(gx, gz + 1);

                    int capIdx = 0;
                    if (terr == 1) // Blocked: rock / pillar / tree (on h0) / crate
                    {
                        if (h == 0 && r100 < 35) capIdx = 12;      // tree on low meadow
                        else if (r100 < 55)      capIdx = 10;      // boulder
                        else if (r100 < 80)      capIdx = 11;      // ruined pillar
                        else                     capIdx = 13;      // wooden crate barricade
                    }
                    else if (terr == 2) // Fire
                    {
                        capIdx = (r100 < 55) ? 14 : 15;
                    }
                    else if (terr == 3) // Water
                    {
                        capIdx = (r100 < 75) ? 16 : 17;
                    }
                    else // Normal h0..h3
                    {
                        if (h == 0)      capIdx = (r100 < 60) ? 0 : ((r100 < 80) ? 1 : 2);
                        else if (h == 1) capIdx = (r100 < 65) ? 3 : 4;
                        else if (h == 2)
                        {
                            // Smart bridge detection: h2 spanning over water gets timber-reinforced bridge planks!
                            bool bridgeSpan = (isWaterAt(gx - 1, gz) || isWaterAt(gx + 1, gz)) && !isWaterAt(gx, gz - 1) && !isWaterAt(gx, gz + 1);
                            if (bridgeSpan)      capIdx = 7;
                            else if (r100 < 65)  capIdx = 5;
                            else                 capIdx = 6;
                        }
                        else             capIdx = (r100 < 55) ? 8 : 9;
                    }

                    float rotY = tileDefs[capIdx].allowRot90 ? (static_cast<float>((hv >> 8) & 3u) * (PI * 0.5f)) : 0.0f;
                    batches[capIdx].push_back(MatrixMultiply(MatrixRotateY(rotY), MatrixTranslate(wx, topY, wz)));

                    for (int lvl = 0; lvl < h; ++lvl)
                    {
                        uint32_t hs = tileHash(gx, gz, 500 + lvl);
                        int skirtIdx;
                        if (h >= 2 && terr != 1)
                        {
                            skirtIdx = (adjWater || (hs % 100u) < 35u) ? 21 : 20; // mossy stone near water
                        }
                        else
                        {
                            skirtIdx = ((hs % 100u) < 35u) ? 19 : 18;
                        }
                        float sRot = static_cast<float>((hs >> 8) & 3u) * (PI * 0.5f);
                        batches[skirtIdx].push_back(MatrixMultiply(MatrixRotateY(sRot), MatrixTranslate(wx, lvl * STEP_H, wz)));
                    }
                }
            }

            long long totalTerrainTris = 0;
            int terrainDC = 0;
            for (int b = 0; b < kTileCount; ++b)
            {
                if (!batches[b].empty())
                {
                    ++terrainDC;
                    totalTerrainTris += static_cast<long long>(tileTris[b]) * batches[b].size();
                }
            }

            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.55f, 0.0f }, orthoSize, camYaw, camPitch);

            auto drawTerrain = [&]() {
                int noSkin = 0;
                SetShaderValue(shaders.instanced, shaders.instUseSkinningLoc, &noSkin, SHADER_UNIFORM_INT);
                for (int b = 0; b < kTileCount; ++b)
                {
                    if (batches[b].empty()) continue;
                    for (int mi = 0; mi < tileModels[b].meshCount; ++mi)
                    {
                        Material mat = tileModels[b].materials[tileModels[b].meshMaterial[mi]];
                        mat.shader = shaders.instanced;
                        DrawMeshInstanced(tileModels[b].meshes[mi], mat, batches[b].data(), static_cast<int>(batches[b].size()));
                    }
                }
                for (const auto& u : m.units)
                {
                    float wx = static_cast<float>(u.gx) - cx;
                    float wz = static_cast<float>(u.gz) - cz;
                    float wy = m.heights[u.gz * m.width + u.gx] * STEP_H + 0.02f;
                    Color ring = (u.faction == 0) ? Color{ 45, 195, 255, 230 } : Color{ 235, 65, 65, 230 };
                    DrawFlatRing3D(wx, wy, wz, 0.30f, 0.38f, ring);
                }
            };

            auto drawUnits = [&](int frameIdx) {
                for (int u = 0; u < kUnitClasses; ++u)
                {
                    if (unitRoster[u].loaded && unitRoster[u].animCount > 0)
                    {
                        int f = (frameIdx + u * 9) % std::max(1, unitRoster[u].anims[0].frameCount);
                        UpdateModelAnimationBones(unitRoster[u].model, unitRoster[u].anims[0], f);
                    }
                }
                for (size_t ui = 0; ui < m.units.size(); ++ui)
                {
                    const auto& u = m.units[ui];
                    float wx = static_cast<float>(u.gx) - cx;
                    float wz = static_cast<float>(u.gz) - cz;
                    float wy = m.heights[u.gz * m.width + u.gx] * STEP_H;
                    float yaw = (u.faction == 0) ? 0.0f : PI;
                    int cid = std::clamp(u.clsId, 0, kUnitClasses - 1);
                    LoadedAsset& ua = unitRoster[cid];
                    if (ua.loaded)
                    {
                        DrawAssetSingle(ua, shaders, MatrixMultiply(MatrixRotateY(yaw), MatrixTranslate(wx, wy, wz)), true);
                    }
                }
            };

            BeginTextureMode(charRt);
            ClearBackground({ 0, 0, 0, 0 });
            BeginMode3D(cam);
            drawUnits(14);
            EndMode3D();
            EndTextureMode();

            float texel[2] = { 1.0f / screenW, 1.0f / screenH };
            float rad = 1.6f;
            SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
            SetShaderValue(shaders.outline, shaders.outlineRadiusLoc, &rad, SHADER_UNIFORM_FLOAT);

            BeginTextureMode(captureRt);
            ClearBackground({ 24, 30, 42, 255 });
            BeginMode3D(cam);
            drawTerrain();
            EndMode3D();
            BeginShaderMode(shaders.outline);
            DrawTextureRec(charRt.texture, { 0.0f, 0.0f, static_cast<float>(screenW), -static_cast<float>(screenH) }, { 0.0f, 0.0f }, WHITE);
            EndShaderMode();

            DrawRectangle(14, 14, 900, 62, { 14, 18, 26, 220 });
            DrawText(TextFormat("Tactics Lab Terrain Pack v2 (22 Variants): %s (%dx%d)", mapName.c_str(), m.width, m.depth), 26, 22, 20, RAYWHITE);
            DrawText(TextFormat("Terrain: %d DrawCalls, %lld tris (Deterministic Hash + 90deg Rot + Bridge) | Units: %zu",
                terrainDC, totalTerrainTris, m.units.size()), 26, 48, 16, { 160, 225, 190, 255 });
            EndTextureMode();
            WaitGpuFinish();

            Image img = LoadImageFromTexture(captureRt.texture);
            ImageFlipVertical(&img);
            ExportImage(img, (outDir / outPng).string().c_str());
            UnloadImage(img);
            std::cout << "[TACTICS CAPTURE] Saved " << (outDir / outPng).string()
                      << " | terrainDC=" << terrainDC << " terrainTris=" << totalTerrainTris << "\n";

            if (benchFps)
            {
                std::vector<double> fms;
                WaitGpuFinish();
                auto prev = std::chrono::steady_clock::now();
                for (int it = 0; it < 210; ++it)
                {
                    BeginDrawing();
                    ClearBackground({ 24, 30, 42, 255 });
                    BeginMode3D(cam);
                    drawTerrain();
                    drawUnits(it);
                    EndMode3D();
                    EndDrawing();
                    WaitGpuFinish();
                    auto now = std::chrono::steady_clock::now();
                    double dt = std::chrono::duration<double, std::milli>(now - prev).count();
                    prev = now;
                    if (it >= 30) fms.push_back(dt);
                }
                double avg = std::accumulate(fms.begin(), fms.end(), 0.0) / fms.size();
                std::sort(fms.begin(), fms.end());
                double p95 = fms[static_cast<size_t>(fms.size() * 0.95)];
                std::cout << "[TACTICS BENCH] " << mapName
                          << " | terrainDC=" << terrainDC << " terrainTris=" << totalTerrainTris
                          << " | avgFPS=" << std::fixed << std::setprecision(1) << (1000.0 / avg)
                          << " | avgMs=" << std::setprecision(2) << avg << " | p95Ms=" << p95 << "\n";
            }
        };

        renderTacticsMap("exp_cliff_bridge_10x10", "01_exp_cliff_bridge_10x10.png", 45.0f, 35.264f, 9.5f, true);
        renderTacticsMap("test_arena_12x12",       "02_test_arena_12x12.png",       45.0f, 35.264f, 11.2f, true);
        renderTacticsMap("exp_cliff_bridge_10x10", "03_bridge_closeup.png",         38.0f, 30.0f,   5.4f, false);

        for (int t = 0; t < kTileCount; ++t) UnloadModel(tileModels[t]);
        for (int u = 0; u < kUnitClasses; ++u) unitRoster[u].Unload();
        UnloadRenderTexture(charRt);
        UnloadRenderTexture(captureRt);
    }
    else if (autoPhase8 && chibiV2.loaded)
    {
        fs::path capDir = repoRoot / "outputs/renders/phase8";
        fs::create_directories(capDir);
        RenderTexture2D captureRt = LoadRenderTexture(screenW, screenH);
        RenderTexture2D charRt = LoadRenderTexture(screenW, screenH);

        // 1) Side-by-Side Evolution Showcase: v1 (64px) vs v2 Chibi HQ (Cel+Outline) vs v2 Chibi HQ+AO (Cel+Outline) vs Back View
        {
            shaders.SetCelShading(true);
            UpdateModelAnimationBones(charGreedy.model, charGreedy.anims[0], 10);
            UpdateModelAnimationBones(chibiV2.model, chibiV2.anims[0], 10);
            UpdateModelAnimationBones(chibiV2Ao.model, chibiV2Ao.anims[0], 10);

            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.90f, 0.0f }, 4.1f, 36.0f, 30.0f);
            RenderAndCaptureOutlined(
                captureRt, charRt, shaders,
                (capDir / "01_v1_vs_v2_quarterview.png").string(),
                "Phase 8 Quality Upgrade: v1 (64px) -> v2 Chibi HQ (32px, Cel + 2px 3D Ink Outline)",
                "Left->Right: v1 (16k tris) | v2 Chibi Front (5.9k tris) | v2 Chibi+AO (7.7k tris) | v2 Chibi Back (Cape & Ponytail)",
                cam, 6.0f, 1.0f, 2.0f, false,
                [&]() {
                    DrawAssetSingle(charGreedy, shaders, MatrixMultiply(MatrixRotateY(0.18f), MatrixTranslate(-2.40f, 0.0f, 0.45f)), true);
                    DrawAssetSingle(chibiV2,    shaders, MatrixMultiply(MatrixRotateY(0.15f), MatrixTranslate(-0.80f, 0.0f, 0.15f)), true);
                    DrawAssetSingle(chibiV2Ao,  shaders, MatrixMultiply(MatrixRotateY(0.05f), MatrixTranslate( 0.80f, 0.0f, -0.15f)), true);
                    DrawAssetSingle(chibiV2,    shaders, MatrixMultiply(MatrixRotateY(2.65f), MatrixTranslate( 2.35f, 0.0f, -0.45f)), true);
                });
        }

        // 2) Close-up Hero Shots on matching lavender & dark tactics ground (Idle / Walk / Attack)
        {
            shaders.SetCelShading(true);
            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.95f, 0.0f }, 2.65f, 32.0f, 26.0f);
            struct Shot { int clip; float frac; float yaw; bool bright; const char* fname; const char* title; const char* sub; };
            Shot shots[] = {
                { 0, 0.25f, 0.12f, true,  "02_v2_hero_lavender.png", "Chibi v2 HQ: Pixel-Art Style Match (32px Voxel + Cel + 2px Ink Outline)", "chibi_v2_greedy_single.glb | 5,942 tris | 21 bones | 1 DrawCall | Ortho Quarter-View" },
                { 1, 0.25f, 0.18f, false, "03_v2_walk_tactics.png",  "Chibi v2 HQ In-Game Quarter-View: Walk + Ponytail & Cape Bounce", "chibi_v2_greedy_single.glb | Clip 1 (Walk) | Secondary Ponytail & Cape bone motion" },
                { 2, 0.50f, 0.10f, false, "04_v2_attack_tactics.png","Chibi v2 HQ In-Game Quarter-View: Attack Slash + Cape Billow", "chibi_v2_greedy_single.glb | Clip 2 (Attack) | Sword swung via Hand_R -> Weapon_Attach" }
            };
            for (const auto& s : shots)
            {
                int f = static_cast<int>(chibiV2.anims[s.clip].frameCount * s.frac) % chibiV2.anims[s.clip].frameCount;
                UpdateModelAnimationBones(chibiV2.model, chibiV2.anims[s.clip], f);
                RenderAndCaptureOutlined(
                    captureRt, charRt, shaders,
                    (capDir / s.fname).string(), s.title, s.sub, cam, 3.0f, 0.75f, 2.0f, s.bright,
                    [&]() {
                        DrawAssetSingle(chibiV2, shaders, MatrixRotateY(s.yaw), true);
                    });
            }
        }

        // 3) 100 Animated Chibi v2 Squad with 1px crisp pixel-art outline!
        {
            shaders.SetCelShading(true);
            int n = 100;
            float spacing = 1.75f;
            int cols = 10;
            float orthoSize = cols * spacing * 0.90f + 2.2f;
            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.85f, 0.0f }, orthoSize, 45.0f, 35.264f);
            auto xforms = BuildGridTransforms(chibiV2.baseTransform, n, spacing, 0.0f, true);
            RenderAndCaptureOutlined(
                captureRt, charRt, shaders,
                (capDir / "05_v2_crowd_100_outlined.png").string(),
                "Chibi v2 HQ Squad: 100 Animated Characters (Cel + 1px 3D Ink Outline)",
                "chibi_v2_greedy_single.glb | 594,200 tris/frame (2.7x lighter than v1!) | 4 DrawCalls GPU Instanced",
                cam, 12.0f, 1.5f, 1.0f, false,
                [&]() {
                    std::vector<Matrix> buckets[4];
                    for (int i = 0; i < n; ++i) buckets[i % 4].push_back(xforms[i]);
                    int fc = std::max(1, chibiV2.anims[1].frameCount);
                    for (int b = 0; b < 4; ++b)
                    {
                        UpdateModelAnimationBones(chibiV2.model, chibiV2.anims[1], (b * fc) / 4);
                        DrawAssetInstanced(chibiV2, shaders, buckets[b], true);
                    }
                });
        }

        UnloadRenderTexture(charRt);
        UnloadRenderTexture(captureRt);

        // 4) Quantitative FPS Benchmarks for Chibi v2 (5,942 tris!) at 1 / 10 / 100 / 1,000 animated instances!
        shaders.SetCelShading(true);
        std::vector<BenchResult> results;
        results.push_back(RunBenchmarkScenario("chibi_v2_gpu_skin_1", chibiV2, shaders, 1, "gpu_skin", 1));
        results.push_back(RunBenchmarkScenario("chibi_v2_gpu_skin_10", chibiV2, shaders, 10, "gpu_skin", 1));
        results.push_back(RunBenchmarkScenario("chibi_v2_gpu_skin_100", chibiV2, shaders, 100, "gpu_skin", 1));
        results.push_back(RunBenchmarkScenario("chibi_v2_instanced_anim4_100", chibiV2, shaders, 100, "gpu_instanced_anim_4phase", 1));
        results.push_back(RunBenchmarkScenario("chibi_v2_ao_instanced_anim4_100", chibiV2Ao, shaders, 100, "gpu_instanced_anim_4phase", 1));
        results.push_back(RunBenchmarkScenario("chibi_v2_gpu_skin_1000", chibiV2, shaders, 1000, "gpu_skin", 1));
        results.push_back(RunBenchmarkScenario("chibi_v2_instanced_anim4_1000", chibiV2, shaders, 1000, "gpu_instanced_anim_4phase", 1));

        WriteBenchmarkJson(repoRoot / "reports/phase8_cpp_benchmark.json", screenW, screenH, assets, results);
    }
    else if (autoPhase7)
    {
        fs::path capDir = repoRoot / "outputs/renders/phase7";
        fs::create_directories(capDir);
        RenderTexture2D captureRt = LoadRenderTexture(screenW, screenH);

        // 1) Hero Quarter-View Showcase (Char1 Greedy, Char1 AO, Char2 Ranger, Static Chest)
        {
            UpdateModelAnimationBones(charGreedy.model, charGreedy.anims[0], 10);
            UpdateModelAnimationBones(charAo.model, charAo.anims[0], 10);
            UpdateModelAnimationBones(charRanger.model, charRanger.anims[0], 10);

            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.90f, 0.0f }, 4.2f, 38.0f, 32.0f);
            RenderAndCapture(
                captureRt,
                (capDir / "01_quarterview_showcase.png").string(),
                "Phase 7 C++ Quarter-View Showcase (raylib 5.5 / OpenGL 3.3 Ortho)",
                "Left->Right: Char1 Greedy (16k tris, 1DC) | Char1 Greedy+AO | Char2 Ranger (shared rig) | Chest Atlas (208 tris)",
                cam, 6.0f, 1.0f,
                [&]() {
                    DrawAssetSingle(charGreedy, shaders, MatrixMultiply(MatrixRotateY(0.20f), MatrixTranslate(-2.25f, 0.0f, 0.45f)), true);
                    DrawAssetSingle(charAo, shaders, MatrixMultiply(MatrixRotateY(0.10f), MatrixTranslate(-0.75f, 0.0f, 0.15f)), true);
                    DrawAssetSingle(charRanger, shaders, MatrixMultiply(MatrixRotateY(-0.15f), MatrixTranslate(0.85f, 0.0f, -0.15f)), true);
                    DrawAssetSingle(chestAtlas, shaders, MatrixMultiply(MatrixRotateY(-0.35f), MatrixTranslate(2.30f, 0.0f, -0.45f)), false);
                });
        }

        // 2) Close-up Quarter-View Animation Strip (Idle / Walk / Attack) proving C++ native glTF skinning + Weapon_Attach
        {
            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.95f, 0.0f }, 2.75f, 35.0f, 28.0f);
            struct PoseShot { int clip; float frac; const char* fname; const char* title; const char* sub; };
            PoseShot shots[] = {
                { 0, 0.25f, "02_char1_idle.png", "C++ Native glTF GPU Skinning: Idle (Weapon_Attach 48deg Grip)", "char_greedy_single.glb | 19 bones | 16,084 tris | 1 DrawCall | Ortho Quarter-View" },
                { 1, 0.25f, "03_char1_walk.png", "C++ Native glTF GPU Skinning: Walk Stride", "char_greedy_single.glb | Clip 1 (Walk) | Opposite arm/leg swing & knee bend" },
                { 2, 0.50f, "04_char1_attack.png", "C++ Native glTF GPU Skinning: Attack Slash", "char_greedy_single.glb | Clip 2 (Attack) | Sword held & swung via Hand_R -> Weapon_Attach" }
            };
            for (const auto& s : shots)
            {
                int f = static_cast<int>(charGreedy.anims[s.clip].frameCount * s.frac) % charGreedy.anims[s.clip].frameCount;
                UpdateModelAnimationBones(charGreedy.model, charGreedy.anims[s.clip], f);
                RenderAndCapture(
                    captureRt,
                    (capDir / s.fname).string(),
                    s.title, s.sub, cam, 3.0f, 0.75f,
                    [&]() {
                        DrawAssetSingle(charGreedy, shaders, MatrixRotateY(0.15f), true);
                    });
            }
        }

        // 3) Multi-Instance Quarter-View Crowd Captures (10, 100, 1000 Rigged, 1000 LOD)
        {
            auto captureCrowd = [&](LoadedAsset& asset, int n, const std::string& fname, const std::string& title, const std::string& sub, bool anim4Phase) {
                float spacing = 1.75f;
                int cols = static_cast<int>(std::ceil(std::sqrt(static_cast<double>(n))));
                float orthoSize = std::max(4.5f, cols * spacing * 0.90f + 2.2f);
                Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.85f, 0.0f }, orthoSize, 45.0f, 35.264f);
                auto xforms = BuildGridTransforms(asset.baseTransform, n, spacing, 0.0f, true);
                RenderAndCapture(
                    captureRt,
                    (capDir / fname).string(),
                    title, sub, cam, std::max(8.0f, cols * spacing * 0.65f), 1.5f,
                    [&]() {
                        if (anim4Phase && asset.animCount > 1)
                        {
                            std::vector<Matrix> buckets[4];
                            for (int i = 0; i < n; ++i) buckets[i % 4].push_back(xforms[i]);
                            int fc = std::max(1, asset.anims[1].frameCount);
                            for (int b = 0; b < 4; ++b)
                            {
                                UpdateModelAnimationBones(asset.model, asset.anims[1], (b * fc) / 4);
                                DrawAssetInstanced(asset, shaders, buckets[b], true);
                            }
                        }
                        else
                        {
                            DrawAssetInstanced(asset, shaders, xforms, false);
                        }
                    });
            };

            captureCrowd(charGreedy, 10, "05_crowd_10.png",
                "Quarter-View Multi-Instance: 10 Animated Characters",
                "char_greedy_single.glb | Walk 4-phase GPU Instanced | 160,840 tris/frame", true);
            captureCrowd(charGreedy, 100, "06_crowd_100.png",
                "Quarter-View Multi-Instance: 100 Animated Characters",
                "char_greedy_single.glb | Walk 4-phase GPU Instanced (4 DrawCalls) | 1,608,400 tris/frame", true);
            captureCrowd(charGreedy, 1000, "07_crowd_1000_rigged.png",
                "Quarter-View Stress Test: 1,000 Animated Characters (64px Full Detail)",
                "char_greedy_single.glb | Walk 4-phase GPU Instanced (4 DrawCalls) | 16,084,000 tris/frame", true);
            captureCrowd(charLod32, 1000, "08_crowd_1000_lod32.png",
                "Quarter-View Crowd LOD: 1,000 Characters (32px LOD Static)",
                "char_lod_32px_static.glb | 1 DrawCall Instanced | 3,182,000 tris/frame", false);
        }

        UnloadRenderTexture(captureRt);

        // 4) Run Quantitative Benchmarks (uncapped FPS)
        std::vector<BenchResult> results;
        // --- 1 Instance ---
        results.push_back(RunBenchmarkScenario("char1_static_1", charGreedy, shaders, 1, "static_draw", 0));
        results.push_back(RunBenchmarkScenario("char1_cpu_skin_1", charGreedy, shaders, 1, "cpu_skin", 1));
        results.push_back(RunBenchmarkScenario("char1_gpu_skin_1", charGreedy, shaders, 1, "gpu_skin", 1));

        // --- 10 Instances ---
        results.push_back(RunBenchmarkScenario("char1_static_10", charGreedy, shaders, 10, "static_draw", 0));
        results.push_back(RunBenchmarkScenario("char1_cpu_skin_10", charGreedy, shaders, 10, "cpu_skin", 1));
        results.push_back(RunBenchmarkScenario("char1_gpu_skin_10", charGreedy, shaders, 10, "gpu_skin", 1));
        results.push_back(RunBenchmarkScenario("char1_instanced_anim4_10", charGreedy, shaders, 10, "gpu_instanced_anim_4phase", 1));

        // --- 100 Instances ---
        results.push_back(RunBenchmarkScenario("char1_static_100", charGreedy, shaders, 100, "static_draw", 0));
        results.push_back(RunBenchmarkScenario("char1_cpu_skin_100", charGreedy, shaders, 100, "cpu_skin", 1, 10, 40, 1.5));
        results.push_back(RunBenchmarkScenario("char1_gpu_skin_100", charGreedy, shaders, 100, "gpu_skin", 1));
        results.push_back(RunBenchmarkScenario("char1_instanced_anim4_100", charGreedy, shaders, 100, "gpu_instanced_anim_4phase", 1));
        results.push_back(RunBenchmarkScenario("char1_ao_instanced_anim4_100", charAo, shaders, 100, "gpu_instanced_anim_4phase", 1));

        // --- 1,000 Instances ---
        results.push_back(RunBenchmarkScenario("char1_gpu_skin_1000", charGreedy, shaders, 1000, "gpu_skin", 1, 15, 60, 1.5));
        results.push_back(RunBenchmarkScenario("char1_instanced_anim4_1000", charGreedy, shaders, 1000, "gpu_instanced_anim_4phase", 1));
        results.push_back(RunBenchmarkScenario("char1_instanced_static_1000", charGreedy, shaders, 1000, "gpu_instanced_static", 0));
        results.push_back(RunBenchmarkScenario("char1_lod32_instanced_1000", charLod32, shaders, 1000, "gpu_instanced_static", 0));

        // --- Static Prop (Chest 208 tris) ---
        results.push_back(RunBenchmarkScenario("chest_instanced_100", chestAtlas, shaders, 100, "gpu_instanced_static", 0));
        results.push_back(RunBenchmarkScenario("chest_instanced_1000", chestAtlas, shaders, 1000, "gpu_instanced_static", 0));

        WriteBenchmarkJson(repoRoot / "reports/phase7_cpp_benchmark.json", screenW, screenH, assets, results);
    }
    else
    {
        // Interactive Quarter-View Viewer Mode (defaults to Chibi v2 HQ with Cel Shading + 2px 3D Ink Outline!)
        int activeAsset = 0;
        int activeClip = 0;
        bool animPlaying = true;
        bool autoRotate = false;
        bool lightingEnabled = true;
        bool celEnabled = true;
        bool outlineEnabled = true;
        shaders.SetCelShading(celEnabled);
        RenderTexture2D interactiveCharRt = LoadRenderTexture(screenW, screenH);
        int skinMode = 2; // 0=Static, 1=CPU Skin, 2=GPU Skin, 3=GPU Instanced 4-Phase
        int counts[] = { 1, 10, 100, 1000 };
        int countIdx = 0;
        float modelYaw = 0.2f;
        float camYaw = 45.0f;
        float camPitch = 35.264f;
        float orthoSize = 3.6f;
        float animTime = 0.0f;

        while (!WindowShouldClose())
        {
            float dt = GetFrameTime();
            LoadedAsset* asset = assets[activeAsset];

            if (IsKeyPressed(KEY_M)) { activeAsset = (activeAsset + 1) % static_cast<int>(assets.size()); activeClip = 0; }
            if (IsKeyPressed(KEY_ONE) && asset->animCount >= 1) activeClip = 0;
            if (IsKeyPressed(KEY_TWO) && asset->animCount >= 2) activeClip = 1;
            if (IsKeyPressed(KEY_THREE) && asset->animCount >= 3) activeClip = 2;
            if (IsKeyPressed(KEY_SPACE)) animPlaying = !animPlaying;
            if (IsKeyPressed(KEY_R)) autoRotate = !autoRotate;
            if (IsKeyPressed(KEY_L)) { lightingEnabled = !lightingEnabled; shaders.SetLighting(lightingEnabled); }
            if (IsKeyPressed(KEY_T)) { celEnabled = !celEnabled; shaders.SetCelShading(celEnabled); }
            if (IsKeyPressed(KEY_O)) outlineEnabled = !outlineEnabled;
            if (IsKeyPressed(KEY_G)) skinMode = (skinMode + 1) % 4;
            if (IsKeyPressed(KEY_C))
            {
                countIdx = (countIdx + 1) % 4;
                int n = counts[countIdx];
                int cols = static_cast<int>(std::ceil(std::sqrt(static_cast<double>(n))));
                orthoSize = std::max(3.6f, cols * 1.75f * 0.90f + 2.2f);
            }
            if (IsKeyPressed(KEY_F12)) TakeScreenshot("quarter_viewer_shot.png");

            if (IsKeyDown(KEY_A) || IsKeyDown(KEY_LEFT)) modelYaw -= 1.8f * dt;
            if (IsKeyDown(KEY_D) || IsKeyDown(KEY_RIGHT)) modelYaw += 1.8f * dt;
            if (IsKeyDown(KEY_Q)) camYaw -= 45.0f * dt;
            if (IsKeyDown(KEY_E)) camYaw += 45.0f * dt;
            if (autoRotate) modelYaw += 0.7f * dt;

            float wheel = GetMouseWheelMove();
            if (std::abs(wheel) > 0.001f)
            {
                orthoSize = std::clamp(orthoSize * (1.0f - wheel * 0.1f), 1.5f, 80.0f);
            }

            if (animPlaying) animTime += dt;

            int n = counts[countIdx];
            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.9f, 0.0f }, orthoSize, camYaw, camPitch);
            int fc = (asset->animCount > 0) ? std::max(1, asset->anims[activeClip].frameCount) : 1;
            int curFrame = static_cast<int>(animTime * 60.0f) % fc;

            auto worldOnly = BuildGridTransforms(asset->baseTransform, n, 1.75f, modelYaw, false);
            auto fullXforms = BuildGridTransforms(asset->baseTransform, n, 1.75f, modelYaw, true);

            auto drawModelsFn = [&]() {
                if (skinMode == 0 || asset->animCount == 0)
                {
                    bool useRest = (asset->boneCount > 0 && asset->animCount > 0);
                    if (useRest) UpdateModelAnimationBones(asset->model, asset->anims[0], 0);
                    DrawAssetInstanced(*asset, shaders, fullXforms, useRest);
                }
                else if (skinMode == 1)
                {
                    for (int i = 0; i < n; ++i)
                    {
                        UpdateModelAnimation(asset->model, asset->anims[activeClip], (curFrame + i * 7) % fc);
                        DrawAssetSingle(*asset, shaders, worldOnly[i], false);
                    }
                }
                else if (skinMode == 2)
                {
                    for (int i = 0; i < n; ++i)
                    {
                        UpdateModelAnimationBones(asset->model, asset->anims[activeClip], (curFrame + i * 7) % fc);
                        DrawAssetSingle(*asset, shaders, worldOnly[i], true);
                    }
                }
                else
                {
                    std::vector<Matrix> buckets[4];
                    for (int i = 0; i < n; ++i) buckets[i % 4].push_back(fullXforms[i]);
                    for (int b = 0; b < 4; ++b)
                    {
                        if (buckets[b].empty()) continue;
                        UpdateModelAnimationBones(asset->model, asset->anims[activeClip], (curFrame + (b * fc) / 4) % fc);
                        DrawAssetInstanced(*asset, shaders, buckets[b], true);
                    }
                }
            };

            if (outlineEnabled)
            {
                BeginTextureMode(interactiveCharRt);
                ClearBackground({ 0, 0, 0, 0 });
                BeginMode3D(cam);
                drawModelsFn();
                EndMode3D();
                EndTextureMode();
            }

            BeginDrawing();
            ClearBackground({ 28, 34, 46, 255 });
            BeginMode3D(cam);
            DrawQuarterGround(std::max(6.0f, orthoSize * 0.7f), 1.0f);
            if (!outlineEnabled) drawModelsFn();
            EndMode3D();

            if (outlineEnabled)
            {
                float texel[2] = { 1.0f / static_cast<float>(interactiveCharRt.texture.width), 1.0f / static_cast<float>(interactiveCharRt.texture.height) };
                float rad = (n >= 100) ? 1.0f : 2.0f;
                SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
                SetShaderValue(shaders.outline, shaders.outlineRadiusLoc, &rad, SHADER_UNIFORM_FLOAT);
                BeginShaderMode(shaders.outline);
                Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(interactiveCharRt.texture.width), -static_cast<float>(interactiveCharRt.texture.height) };
                DrawTextureRec(interactiveCharRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
                EndShaderMode();
            }

            const char* modeNames[] = { "Static Instanced", "CPU Skin", "GPU Skin", "GPU Instanced 4-Phase" };
            const char* clipNames[] = { "Idle", "Walk", "Attack" };
            DrawRectangle(12, 12, 610, 108, { 14, 18, 26, 215 });
            DrawText(TextFormat("Asset [M]: %s", asset->label.c_str()), 22, 20, 18, RAYWHITE);
            DrawText(TextFormat("FPS: %d (%.2f ms) | Instances [C]: %d | Tris: %lld",
                GetFPS(), dt * 1000.0f, n, static_cast<long long>(asset->totalTriangles) * n), 22, 44, 16, { 140, 225, 175, 255 });
            DrawText(TextFormat("Skin [G]: %s | Clip [1-3]: %s | Cel [T]: %s | Outline [O]: %s",
                modeNames[skinMode],
                (asset->animCount > 0 && activeClip < 3) ? clipNames[activeClip] : "None",
                celEnabled ? "ON" : "OFF",
                outlineEnabled ? "ON" : "OFF"), 22, 68, 15, LIGHTGRAY);
            DrawText("A/D: Rotate | R: AutoRot | Q/E: Orbit | Wheel: Zoom | Space: Play | L: Lit", 22, 92, 14, GRAY);

            EndDrawing();
        }
        UnloadRenderTexture(interactiveCharRt);
    }

    for (auto* a : assets) a->Unload();
    shaders.Unload();
    CloseWindow();
    return 0;
}
