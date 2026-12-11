#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include "sysinfo.h"
#include "voxel_vfx.h"
#include "voxel_instancing.h"
#include "voxel_postfx.h"
#include "char_creator.h"
#include "action_lab.h"
#include "envfx_bench.h"
#include "frame_pacing.h"
#include "outline_targets.h"
#include "shadow_cull.h"
#include "envfx_foliage.h"
#include "envfx_chest.h"
#include "envfx_magma_noise.h"
#include "envfx_preset.h"
#include "envfx_precipitation_draw.h"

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
#include <limits>
#include <numeric>
#include <sstream>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

namespace fs = std::filesystem;

#if defined(_WIN32) && defined(ENVFX_REQUEST_DGPU)
extern "C" {
__declspec(dllexport) unsigned long NvOptimusEnablement = 1;
__declspec(dllexport) int AmdPowerXpressRequestHighPerformance = 1;
}
#endif

static bool gNoCaptureHud = false;

// E5b-1: --wind-verify の結果（行列と風データの対応を、実際に詰め直した配列で照合した件数）。終了時に 1 行出す。
static struct WindVerifyReport
{
    long long checked = 0, failed = 0;
    bool active = false;
    ~WindVerifyReport()
    {
        if (active) std::cout << "[WIND VERIFY] checked=" << checked << " failed=" << failed << std::endl;
    }
} gWindVerify;
static bool gWindRing = true;   // 風の VBO の輪番（--wind-ring 0 で 1 本の使い回し）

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
    Vector3 localCenter{ 0.0f, 0.0f, 0.0f };
    float boundingRadius = 1.0f;
    Matrix baseTransform = MatrixIdentity();
    float targetHeight = 1.8f;
    int totalTriangles = 0;
    int totalVertices = 0;
    int totalMeshes = 0;
    int boneCount = 0;
    std::vector<VoxelFaceBuckets> faceBuckets;
    std::vector<unsigned int> foliageIndexBuffers;
    std::vector<envfx::Surface> envfxSurfaces;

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

        // Skip redundant second GLB disk parse on static (unrigged) meshes
        if (model.boneCount > 0)
        {
            anims = LoadModelAnimations(filePath.c_str(), &animCount);
        }
        else
        {
            anims = nullptr;
            animCount = 0;
        }
        rawBounds = GetModelBoundingBox(model);
        localCenter = {
            0.5f * (rawBounds.min.x + rawBounds.max.x),
            0.5f * (rawBounds.min.y + rawBounds.max.y),
            0.5f * (rawBounds.min.z + rawBounds.max.z)
        };
        Vector3 halfExt = {
            0.5f * (rawBounds.max.x - rawBounds.min.x),
            0.5f * (rawBounds.max.y - rawBounds.min.y),
            0.5f * (rawBounds.max.z - rawBounds.min.z)
        };
        boundingRadius = std::max(0.05f, Vector3Length(halfExt));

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

        // Lossless 6-direction axis-aligned voxel face bucketing for static meshes
        faceBuckets.clear();
        if (boneCount == 0 && model.meshCount > 0)
        {
            faceBuckets.resize(static_cast<size_t>(model.meshCount));
            for (int i = 0; i < model.meshCount; ++i)
            {
                VoxelFaceBuckets::BuildInPlace(model.meshes[i], faceBuckets[static_cast<size_t>(i)]);
            }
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
        for (const auto id : foliageIndexBuffers) rlUnloadVertexBuffer(id);
        foliageIndexBuffers.clear();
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

static bool IsFlatHorizontalMesh(const Mesh& mesh)
{
    if (!mesh.vertices || !mesh.normals || mesh.vertexCount == 0) return false;
    const float height = mesh.vertices[1];
    for (int i = 0; i < mesh.vertexCount; ++i)
    {
        const float* n = &mesh.normals[i * 3];
        if (mesh.vertices[i * 3 + 1] != height || n[0] != 0 || n[1] != 1 || n[2] != 0) return false;
    }
    return true;
}

struct ShaderBundle
{
    int envfxEnabledLoc = -1, envfxClassLoc = -1, envfxTimeLoc = -1;
    int envfxParams0Loc = -1, envfxParams1Loc = -1, envfxTintLoc = -1, envfxViewLoc = -1;
    int wetnessLoc = -1, snowAccumulationLoc = -1, groundFreezeLoc = -1, wetGroundCountLoc = -1, wetGroundsLoc = -1, wetGroundYLoc = -1;
    int wetWaterCountLoc = -1, wetWatersLoc = -1, wetWaterYLoc = -1;
    int wetShelterCountLoc = -1, wetShelterMinLoc = -1, wetShelterMaxLoc = -1, wetViewLoc = -1;
    int groundFootstepCountLoc = -1, groundFootstepsLoc = -1, groundFootstepFadesLoc = -1, groundFootstepBoundsLoc = -1;
    static constexpr int WetRegionLimit = 16;
    static constexpr int FootstepLimit = 32;
    mutable bool groundSurfaceWeatherWasActive = false;
    Shader instancedStaticEnvfx{};
    struct MagmaShader {
        Shader shader{};
        int noise = -1, shape = -1, motion = -1, cutoffs = -1, light = -1;
    };
    MagmaShader instancedStaticMagma, instancedStaticMagmaFar;
    struct WaterShader {
        Shader shader{};
        int noise = -1, shape = -1, time = -1;
        int rippleCount = -1, rippleCenterRadius = -1, rippleAlpha = -1;
    };
    WaterShader instancedStaticWater, instancedStaticWaterDeep, instancedStaticWaterFar;
    Shader instancedStaticGrass{};
    int grassPaletteLoc = -1, grassCountLoc = -1, grassWindLoc = -1;
    // E5b-1: 風の方式（W1〜W4）ごとの樹冠シェーダー。起動時に必要な方式だけ読み込む（windImplMask の bit = 方式番号）。
    std::array<envfx::FoliageShader, 5> foliageLitSet, foliageShadowSet, foliageMaskSet;
    envfx::WindImpl windImpl = envfx::WindImpl::W1;   // 今のフレームで使う方式（ベンチの A/B では条件ごとに切り替える）
    envfx::FoliageShader& FoliageLit() { return foliageLitSet[static_cast<size_t>(windImpl)]; }
    envfx::FoliageShader& FoliageShadow() { return foliageShadowSet[static_cast<size_t>(windImpl)]; }
    envfx::FoliageShader& FoliageMask() { return foliageMaskSet[static_cast<size_t>(windImpl)]; }
    envfx::WindSampler windSampler;
    envfx::MagmaNoise magmaNoise;
    bool envfxLive = false;
    struct FxLighting {
        Shader shader;
        int enabled, cel, cave, shadow, vp, shadowMap, shadowTexel;
        std::array<int, 6> points;
    };
    std::vector<FxLighting> fxLighting;

    void SetEnvfxFrame(const Camera3D& camera, float elapsed) const
    {
        const bool perspective = camera.projection == CAMERA_PERSPECTIVE;
        const Vector3 eye = perspective ? camera.position : Vector3Subtract(camera.position, camera.target);
        const float view[]{eye.x, eye.y, eye.z, perspective ? 1.0f : 0.0f};
        rlSetUniform(envfxTimeLoc, &elapsed, SHADER_UNIFORM_FLOAT, 1);
        rlSetUniform(envfxViewLoc, view, SHADER_UNIFORM_VEC4, 1);
    }

    void SetGroundSurfaceWeather(const envfx::WeatherConfig& weather, const Camera3D& camera,
                                 double time, bool enabled) const
    {
        const bool wetnessEnabled = weather.groundWetnessEnabled;
        const bool snowEnabled = weather.groundSnowEnabled;
        const bool iceEnabled = weather.groundIceEnabled;
        const bool footprintsEnabled = weather.groundFootprintsEnabled;
        const bool hasSurfaceWeather = wetnessEnabled || snowEnabled || iceEnabled || footprintsEnabled;
        const bool supported = hasSurfaceWeather && !weather.grounds.empty() &&
            weather.grounds.size() <= WetRegionLimit && weather.waters.size() <= WetRegionLimit &&
            weather.shelters.size() <= WetRegionLimit;
        if (!enabled || !supported || weather.environment != "outdoor") {
            if (groundSurfaceWeatherWasActive) {
                const float wetness = 0.0f;
                const float snow = 0.0f;
                const float ice = 0.0f;
                const int count = 0;
                SetShaderValue(instancedStatic, wetnessLoc, &wetness, SHADER_UNIFORM_FLOAT);
                SetShaderValue(instancedStatic, snowAccumulationLoc, &snow, SHADER_UNIFORM_FLOAT);
                SetShaderValue(instancedStatic, groundFreezeLoc, &ice, SHADER_UNIFORM_FLOAT);
                SetShaderValue(instancedStatic, wetGroundCountLoc, &count, SHADER_UNIFORM_INT);
                SetShaderValue(instancedStatic, wetWaterCountLoc, &count, SHADER_UNIFORM_INT);
                SetShaderValue(instancedStatic, wetShelterCountLoc, &count, SHADER_UNIFORM_INT);
                SetShaderValue(instancedStatic, groundFootstepCountLoc, &count, SHADER_UNIFORM_INT);
            }
            groundSurfaceWeatherWasActive = false;
            return;
        }
        groundSurfaceWeatherWasActive = true;
        const int groundCount = static_cast<int>(weather.grounds.size());
        const int waterCount = static_cast<int>(weather.waters.size());
        const int shelterCount = static_cast<int>(weather.shelters.size());
        std::array<std::array<float, 4>, FootstepLimit> footsteps{};
        std::array<float, FootstepLimit> footstepFades{};
        int footstepCount = 0;
        float footprintMinX = std::numeric_limits<float>::max();
        float footprintMaxX = std::numeric_limits<float>::lowest();
        float footprintMinZ = std::numeric_limits<float>::max();
        float footprintMaxZ = std::numeric_limits<float>::lowest();
        if (footprintsEnabled && snowEnabled) {
            for (const auto& step : weather.footsteps) {
                if (footstepCount >= FootstepLimit) break;
                const double fade = envfx::FootstepFadeAt(time, step.time);
                if (fade <= 0.0) continue;
                footsteps[static_cast<size_t>(footstepCount)] = {
                    float(step.x), float(step.z), float(step.y), float(step.yaw * PI / 180.0)};
                footstepFades[static_cast<size_t>(footstepCount)] = float(fade);
                footprintMinX = std::min(footprintMinX, float(step.x) - 0.20f);
                footprintMaxX = std::max(footprintMaxX, float(step.x) + 0.20f);
                footprintMinZ = std::min(footprintMinZ, float(step.z) - 0.20f);
                footprintMaxZ = std::max(footprintMaxZ, float(step.z) + 0.20f);
                ++footstepCount;
            }
        }
        SetShaderValue(instancedStatic, groundFootstepCountLoc, &footstepCount, SHADER_UNIFORM_INT);
        const float footprintBounds[]{footprintMinX, footprintMaxX, footprintMinZ, footprintMaxZ};
        SetShaderValue(instancedStatic, groundFootstepBoundsLoc, footprintBounds, SHADER_UNIFORM_VEC4);
        if (footstepCount > 0) {
            SetShaderValueV(instancedStatic, groundFootstepsLoc, footsteps[0].data(), SHADER_UNIFORM_VEC4, footstepCount);
            SetShaderValueV(instancedStatic, groundFootstepFadesLoc, footstepFades.data(), SHADER_UNIFORM_FLOAT, footstepCount);
        }
        const float wetness = wetnessEnabled && groundCount > 0
            ? static_cast<float>(weather.timeline.WetnessAt(time)) : 0.0f;
        const float snow = snowEnabled && groundCount > 0
            ? static_cast<float>(weather.timeline.SnowAccumulationAt(time)) : 0.0f;
        const float ice = iceEnabled && groundCount > 0
            ? static_cast<float>(weather.timeline.GroundFreezeAt(time)) : 0.0f;
        SetShaderValue(instancedStatic, wetnessLoc, &wetness, SHADER_UNIFORM_FLOAT);
        SetShaderValue(instancedStatic, snowAccumulationLoc, &snow, SHADER_UNIFORM_FLOAT);
        SetShaderValue(instancedStatic, groundFreezeLoc, &ice, SHADER_UNIFORM_FLOAT);
        SetShaderValue(instancedStatic, wetGroundCountLoc, &groundCount, SHADER_UNIFORM_INT);
        SetShaderValue(instancedStatic, wetWaterCountLoc, &waterCount, SHADER_UNIFORM_INT);
        SetShaderValue(instancedStatic, wetShelterCountLoc, &shelterCount, SHADER_UNIFORM_INT);

        std::array<std::array<float, 4>, WetRegionLimit> grounds{}, groundY{}, waters{}, waterY{};
        std::array<std::array<float, 4>, WetRegionLimit> shelterMin{}, shelterMax{};
        for (int i = 0; i < groundCount; ++i) {
            const auto& g = weather.grounds[static_cast<size_t>(i)];
            grounds[static_cast<size_t>(i)] = {float(g.minX), float(g.maxX), float(g.minZ), float(g.maxZ)};
            groundY[static_cast<size_t>(i)][0] = float(g.y);
        }
        for (int i = 0; i < waterCount; ++i) {
            const auto& w = weather.waters[static_cast<size_t>(i)];
            waters[static_cast<size_t>(i)] = {float(w.minX), float(w.maxX), float(w.minZ), float(w.maxZ)};
            waterY[static_cast<size_t>(i)][0] = float(w.y);
        }
        for (int i = 0; i < shelterCount; ++i) {
            const auto& box = weather.shelters[static_cast<size_t>(i)];
            shelterMin[static_cast<size_t>(i)] = {float(box.min[0]), float(box.min[1]), float(box.min[2]), 0.0f};
            shelterMax[static_cast<size_t>(i)] = {float(box.max[0]), float(box.max[1]), float(box.max[2]), 0.0f};
        }
        if (groundCount > 0) {
            SetShaderValueV(instancedStatic, wetGroundsLoc, grounds[0].data(), SHADER_UNIFORM_VEC4, groundCount);
            SetShaderValueV(instancedStatic, wetGroundYLoc, groundY[0].data(), SHADER_UNIFORM_VEC4, groundCount);
        }
        if (waterCount > 0) {
            SetShaderValueV(instancedStatic, wetWatersLoc, waters[0].data(), SHADER_UNIFORM_VEC4, waterCount);
            SetShaderValueV(instancedStatic, wetWaterYLoc, waterY[0].data(), SHADER_UNIFORM_VEC4, waterCount);
        }
        if (shelterCount > 0) {
            SetShaderValueV(instancedStatic, wetShelterMinLoc, shelterMin[0].data(), SHADER_UNIFORM_VEC4, shelterCount);
            SetShaderValueV(instancedStatic, wetShelterMaxLoc, shelterMax[0].data(), SHADER_UNIFORM_VEC4, shelterCount);
        }
        const bool perspective = camera.projection == CAMERA_PERSPECTIVE;
        const Vector3 eye = perspective ? camera.position : Vector3Subtract(camera.position, camera.target);
        const float view[]{eye.x, eye.y, eye.z, perspective ? 1.0f : 0.0f};
        SetShaderValue(instancedStatic, wetViewLoc, view, SHADER_UNIFORM_VEC4);
    }

    // 対話モード用にマグマのシェーダー選択と鉱石・水晶の描画を切り替える。
    void SetEnvfxEnabled(bool on)
    {
        envfxLive = on;
        if (envfxEnabledLoc < 0) return;
        const int v = on ? 1 : 0;
        SetShaderValue(instancedStaticEnvfx, envfxEnabledLoc, &v, SHADER_UNIFORM_INT);
    }

    void SetEnvfxSurface(const envfx::Surface* surface, float quality) const
    {
        const int kind = surface ? static_cast<int>(surface->kind) : 0;
        rlSetUniform(envfxClassLoc, &kind, SHADER_UNIFORM_INT, 1);
        if (kind == 0) return;
        auto p1 = surface->params.p1;
        p1[3] = quality;
        rlSetUniform(envfxParams0Loc, surface->params.p0.data(), SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(envfxParams1Loc, p1.data(), SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(envfxTintLoc, surface->params.tint.data(), SHADER_UNIFORM_VEC3, 1);
    }

    void SetMagmaSurface(const MagmaShader& shader, const envfx::Surface& surface, float quality, double elapsed) const
    {
        const auto& params = surface.params;
        const auto& p2 = params.p2;
        const auto& p3 = params.p3;
        const double hz = p3[2];
        const double tq = elapsed <= std::numeric_limits<double>::max() / hz
            ? std::floor(elapsed * hz) / hz : elapsed;
        const double rate = double(p2[0]) * p2[2] / std::hypot(double(p3[0]), double(p3[1]));
        // 倍精度で周期内に折り返す。移流と脈動は独立した時計を使う。
        const auto travel = [tq](double speed) {
            return speed == 0.0 ? 0.0f : float(std::fmod(tq, envfx::MagmaNoise::Period / std::abs(speed)) * speed);
        };
        const float motion[]{travel(rate * p3[0]), travel(rate * p3[1]), float(std::fmod(tq, 1.75) / 1.75)};
        const float shape[]{p2[1], p2[2], params.p1[2], quality};
        const float light[]{params.p0[0] * (0.2126f * params.tint[0] + 0.7152f * params.tint[1] +
            0.0722f * params.tint[2]), params.p1[1]};
        rlSetUniform(shader.shape, shape, SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(shader.motion, motion, SHADER_UNIFORM_VEC3, 1);
        rlSetUniform(shader.light, light, SHADER_UNIFORM_VEC2, 1);
        if (shader.cutoffs >= 0)
        {
            const auto cutoffs = magmaNoise.Cutoffs(p2[1], p2[3]);
            rlSetUniform(shader.cutoffs, cutoffs.data(), SHADER_UNIFORM_VEC3, 1);
        }
    }

    void SetWaterSurface(const WaterShader& shader, const envfx::Surface& surface, bool animated,
                         double elapsed, float footprint) const
    {
        const bool curtain = surface.kind == envfx::EnvFxMaterialClass::Waterfall;
        const auto& water = surface.water;
        const double period = animated && !curtain && water.speed > 0.0 ? 0.5 / water.speed : 0.0;
        const float shape[]{float(water.shape), water.sign, water.foamWidth, animated ? 1.0f : 0.0f};
        // 周期の端で両側から同じ texel を読むよう、位相を約 1/8000 周期刻みにそろえる。
        const double phase = period > 0.0 ? std::fmod(elapsed, period) / period : 0.0;
        const float snappedPhase = float(std::round(phase * 8192.0) / 8192.0);
        // 1/24 m ずつ 8 Hz で下降し、ノイズの縦周期で折り返す。
        const float fall = curtain && animated && water.speed > 0.0
            ? float(std::fmod(std::floor(elapsed * 8.0) / 24.0, 16.0 / 5.5)) : 0.0f;
        const float time[]{snappedPhase, water.speed > 0.0 ? float(std::fmod(elapsed, 24.0) / 24.0) : 0.0f,
            curtain ? fall : -1.0f, surface.flatHorizontal ? footprint : 0.0f};
        rlSetUniform(shader.shape, shape, SHADER_UNIFORM_VEC4, 1);
        rlSetUniform(shader.time, time, SHADER_UNIFORM_VEC4, 1);
    }

    void SetWaterRipples(const WaterShader& shader, const std::vector<envfx::WaterRipple>& ripples) const
    {
        const int count = static_cast<int>(std::min(ripples.size(), envfx::kWaterRippleLimit));
        rlSetUniform(shader.rippleCount, &count, SHADER_UNIFORM_INT, 1);
        if (count <= 0) return;
        std::array<std::array<float, 4>, envfx::kWaterRippleLimit> centers{};
        std::array<float, envfx::kWaterRippleLimit> alpha{};
        for (int i = 0; i < count; ++i)
        {
            const auto& ripple = ripples[static_cast<size_t>(i)];
            centers[static_cast<size_t>(i)] = {ripple.x, ripple.y, ripple.z, ripple.radius};
            alpha[static_cast<size_t>(i)] = ripple.alpha;
        }
        rlSetUniform(shader.rippleCenterRadius, centers.data(), SHADER_UNIFORM_VEC4, count);
        rlSetUniform(shader.rippleAlpha, alpha.data(), SHADER_UNIFORM_FLOAT, count);
    }

    void BindFlowNoise(int location) const
    {
        constexpr int slot = 2;  // 0 は GLB パレット、1 はシャドウマップ。
        rlActiveTextureSlot(slot);
        rlEnableTexture(magmaNoise.texture.id);
        rlActiveTextureSlot(0);
        rlSetUniform(location, &slot, SHADER_UNIFORM_INT, 1);
    }

    Shader lit{};
    int litUseSkinningLoc = -1;
    int litEnableLightingLoc = -1;
    int litCelShadingLoc = -1;
    int litLightDirLoc = -1;
    int litPtPos0Loc = -1, litPtCol0Loc = -1, litPtPow0Loc = -1;
    int litPtPos1Loc = -1, litPtCol1Loc = -1, litPtPow1Loc = -1;
    struct PointLightExtra { int radius0, radius1, caveFill; };
    std::vector<PointLightExtra> pointLightExtras;
    std::array<float, 2> cachedLightRadii{};
    std::array<float, 16> cachedCaveFill{};
    int litEnableShadowLoc = -1, litLightVPLoc = -1, litShadowMapLoc = -1, litShadowTexelLoc = -1, litCaveMoodLoc = -1;

    Shader instanced{};
    int instUseSkinningLoc = -1;
    int instEnableLightingLoc = -1;
    int instCelShadingLoc = -1;
    int instLightDirLoc = -1;
    int instPtPos0Loc = -1, instPtCol0Loc = -1, instPtPow0Loc = -1;
    int instPtPos1Loc = -1, instPtCol1Loc = -1, instPtPow1Loc = -1;
    int instEnableShadowLoc = -1, instLightVPLoc = -1, instShadowMapLoc = -1, instShadowTexelLoc = -1, instCaveMoodLoc = -1;

    // Ultra-lean skinning-free static instanced shader (no boneMatrices[64], no skinning branch)
    Shader instancedStatic{};
    int instStatEnableLightingLoc = -1;
    int instStatCelShadingLoc = -1;
    int instStatLightDirLoc = -1;
    int instStatPtPos0Loc = -1, instStatPtCol0Loc = -1, instStatPtPow0Loc = -1;
    int instStatPtPos1Loc = -1, instStatPtCol1Loc = -1, instStatPtPow1Loc = -1;
    int instStatEnableShadowLoc = -1, instStatLightVPLoc = -1, instStatShadowMapLoc = -1, instStatShadowTexelLoc = -1, instStatCaveMoodLoc = -1;

    // Dedicated depth-only shadow-map shaders
    Shader shadowDepthStatic{};
    Shader shadowDepthSkin{};
    int shadowSkinUseLoc = -1;

    // Unit-focused Tilt-Shift DoF + Atmospheric Haze post-process shader
    Shader dofPost{};
    int dofDepthTexLoc = -1;
    int dofTexelLoc = -1;
    int dofLevelLoc = -1;
    int dofIsPerspLoc = -1;
    int dofZNearLoc = -1;
    int dofZFarLoc = -1;
    int dofFocusDistLoc = -1;
    int dofFocusBandLoc = -1;
    int dofFocusRangeLoc = -1;
    int dofMaxBlurLoc = -1;
    int dofEnableHazeLoc = -1;
    int dofHazeColorLoc = -1;
    int dofWeatherHazeLoc = -1;
    int dofInverseViewProjectionLoc = -1;
    int dofFogColorLoc = -1, dofFogDensityLoc = -1, dofFogVisibilityLoc = -1;
    int dofFogHeightMinLoc = -1, dofFogHeightMaxLoc = -1, dofFogBaseHeightLoc = -1;

    Shader outline{};
    int outlineTexelLoc = -1;
    int outlineRadiusLoc = -1;
    int outlineColorLoc = -1;
    int outlineOnlyLoc = -1;
    // E5b-O: 輪郭マスク用（本描画と同じ頂点シェーダー + scene_outline_mask.fs）。lit 版は骨付き・単体描画、inst 版は静的バッチ（インスタンス）。
    Shader outlineMaskLit{}, outlineMaskInst{};
    int outlineMaskSkinLoc = -1, outlineMaskSelectedLoc = -1, outlineMaskInstSelectedLoc = -1;

    Vector3 lightDirUnit{ 0.43f, 0.76f, 0.49f };

    // Uniform state caches to eliminate redundant glUniform calls
    int cachedLitSkin = -1;
    int cachedInstSkin = -1;
    int cachedLitEnable = -1;
    int cachedInstEnable = -1;
    int cachedCel = -1;
    int cachedShadow = -1;

    bool Load(const fs::path& shaderDir, bool envfxEnabled, bool lowWind, unsigned windImplMask = 1u << 1)
    {
        std::string litVs = (shaderDir / "voxel_lit.vs").string();
        std::string instVs = (shaderDir / "voxel_instanced.vs").string();
        std::string instStaticVs = (shaderDir / "voxel_instanced_static.vs").string();
        std::string litFs = (shaderDir / "voxel_lit.fs").string();
        std::string outlineFs = (shaderDir / "outline_post.fs").string();
        std::string shadowStatVs = (shaderDir / "shadow_depth_static.vs").string();
        std::string shadowSkinVs = (shaderDir / "shadow_depth.vs").string();
        std::string shadowFs = (shaderDir / "shadow_depth.fs").string();
        std::string dofFs = (shaderDir / "dof_post.fs").string();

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
        litPtPos0Loc = GetShaderLocation(lit, "pointLightPos0");
        litPtCol0Loc = GetShaderLocation(lit, "pointLightColor0");
        litPtPow0Loc = GetShaderLocation(lit, "pointLightPower0");
        litPtPos1Loc = GetShaderLocation(lit, "pointLightPos1");
        litPtCol1Loc = GetShaderLocation(lit, "pointLightColor1");
        litPtPow1Loc = GetShaderLocation(lit, "pointLightPower1");
        litEnableShadowLoc = GetShaderLocation(lit, "enableShadow");
        litLightVPLoc = GetShaderLocation(lit, "lightVP");
        litShadowMapLoc = GetShaderLocation(lit, "shadowMap");
        litShadowTexelLoc = GetShaderLocation(lit, "shadowTexelSize");
        litCaveMoodLoc = GetShaderLocation(lit, "caveMood");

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
        instPtPos0Loc = GetShaderLocation(instanced, "pointLightPos0");
        instPtCol0Loc = GetShaderLocation(instanced, "pointLightColor0");
        instPtPow0Loc = GetShaderLocation(instanced, "pointLightPower0");
        instPtPos1Loc = GetShaderLocation(instanced, "pointLightPos1");
        instPtCol1Loc = GetShaderLocation(instanced, "pointLightColor1");
        instPtPow1Loc = GetShaderLocation(instanced, "pointLightPower1");
        instEnableShadowLoc = GetShaderLocation(instanced, "enableShadow");
        instLightVPLoc = GetShaderLocation(instanced, "lightVP");
        instShadowMapLoc = GetShaderLocation(instanced, "shadowMap");
        instShadowTexelLoc = GetShaderLocation(instanced, "shadowTexelSize");
        instCaveMoodLoc = GetShaderLocation(instanced, "caveMood");

        instancedStatic = LoadShader(instStaticVs.c_str(), litFs.c_str());
        wetnessLoc = GetShaderLocation(instancedStatic, "groundWetness");
        snowAccumulationLoc = GetShaderLocation(instancedStatic, "groundSnowAccumulation");
        groundFreezeLoc = GetShaderLocation(instancedStatic, "groundFreeze");
        groundFootstepCountLoc = GetShaderLocation(instancedStatic, "groundFootstepCount");
        groundFootstepsLoc = GetShaderLocation(instancedStatic, "groundFootsteps");
        groundFootstepFadesLoc = GetShaderLocation(instancedStatic, "groundFootstepFades");
        groundFootstepBoundsLoc = GetShaderLocation(instancedStatic, "groundFootstepBounds");
        wetGroundCountLoc = GetShaderLocation(instancedStatic, "groundWetCount");
        wetGroundsLoc = GetShaderLocation(instancedStatic, "groundWetAreas");
        wetGroundYLoc = GetShaderLocation(instancedStatic, "groundWetHeights");
        wetWaterCountLoc = GetShaderLocation(instancedStatic, "groundWaterCount");
        wetWatersLoc = GetShaderLocation(instancedStatic, "groundWaterAreas");
        wetWaterYLoc = GetShaderLocation(instancedStatic, "groundWaterHeights");
        wetShelterCountLoc = GetShaderLocation(instancedStatic, "groundShelterCount");
        wetShelterMinLoc = GetShaderLocation(instancedStatic, "groundShelterMin");
        wetShelterMaxLoc = GetShaderLocation(instancedStatic, "groundShelterMax");
        wetViewLoc = GetShaderLocation(instancedStatic, "groundWetView");
        if (envfxEnabled)
        {
            char* vs = LoadFileText(instStaticVs.c_str());
            char* fsText = LoadFileText(litFs.c_str());
            const std::string source = fsText ? fsText : "";
            const auto firstLine = source.find('\n');
            if (vs && firstLine != std::string::npos)
            {
                auto loadFx = [&](const char* define, bool vertexDefine = false) {
                    auto variant = source;
                    variant.insert(firstLine + 1, define);
                    std::string vertex = vs;
                    if (vertexDefine) vertex.insert(vertex.find('\n') + 1, define);
                    return LoadShaderFromMemory(vertex.c_str(), variant.c_str());
                };
                instancedStaticEnvfx = loadFx("#define ENVFX 1\n");
                instancedStaticMagma.shader = loadFx("#define ENVFX_MAGMA 1\n");
                instancedStaticMagmaFar.shader = loadFx("#define ENVFX_MAGMA 1\n#define ENVFX_MAGMA_FAR 1\n");
                instancedStaticWater.shader = loadFx("#define ENVFX_WATER 1\n", true);
                instancedStaticWaterDeep.shader = loadFx("#define ENVFX_WATER 1\n#define ENVFX_WATER_DEEP 1\n", true);
                instancedStaticWaterFar.shader = loadFx("#define ENVFX_WATER 1\n#define ENVFX_WATER_FAR 1\n", true);
                instancedStaticGrass = loadFx("#define ENVFX_GRASS 1\n");
            }
            for (int impl = 1; impl <= 4; ++impl)
            {
                if (!(windImplMask & (1u << impl))) continue;
                const auto i = static_cast<size_t>(impl);
                foliageLitSet[i].Load(instStaticVs, litFs, lowWind, impl);
                foliageShadowSet[i].Load(shadowStatVs, shadowFs, lowWind, impl);
                foliageMaskSet[i].Load(instStaticVs, shaderDir / "scene_outline_mask.fs", lowWind, impl);
                if (!foliageLitSet[i].shader.id || !foliageShadowSet[i].shader.id || !foliageMaskSet[i].shader.id) return false;
            }
            if (vs) UnloadFileText(vs);
            if (fsText) UnloadFileText(fsText);
            std::vector<Shader> fxShaders{instancedStaticEnvfx, instancedStaticMagma.shader, instancedStaticMagmaFar.shader,
                                          instancedStaticWater.shader, instancedStaticWaterDeep.shader, instancedStaticWaterFar.shader, instancedStaticGrass};
            for (const auto& lit : foliageLitSet) if (lit.shader.id) fxShaders.push_back(lit.shader);
            for (auto& shader : fxShaders)
            {
                if (!shader.id || shader.id == rlGetShaderIdDefault()) return false;
                auto location = [&](const char* name) { return GetShaderLocation(shader, name); };
                shader.locs[SHADER_LOC_MATRIX_MVP] = location("mvp");
                shader.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(shader, "instanceTransform");
                fxLighting.push_back({shader, location("enableLighting"), location("celShading"), location("caveMood"),
                    location("enableShadow"), location("lightVP"), location("shadowMap"), location("shadowTexelSize"),
                    {location("pointLightPos0"), location("pointLightColor0"), location("pointLightPower0"),
                     location("pointLightPos1"), location("pointLightColor1"), location("pointLightPower1")}});
            }
            envfxEnabledLoc = GetShaderLocation(instancedStaticEnvfx, "envfxEnabled");
            envfxClassLoc = GetShaderLocation(instancedStaticEnvfx, "envfxMaterialClass");
            envfxTimeLoc = GetShaderLocation(instancedStaticEnvfx, "envfxTime");
            envfxParams0Loc = GetShaderLocation(instancedStaticEnvfx, "envfxParams0");
            envfxParams1Loc = GetShaderLocation(instancedStaticEnvfx, "envfxParams1");
            envfxTintLoc = GetShaderLocation(instancedStaticEnvfx, "envfxTint");
            envfxViewLoc = GetShaderLocation(instancedStaticEnvfx, "envfxView");
            for (auto* magma : {&instancedStaticMagma, &instancedStaticMagmaFar})
            {
                magma->noise = GetShaderLocation(magma->shader, "magmaNoiseTex");
                magma->shape = GetShaderLocation(magma->shader, "magmaShape");
                magma->motion = GetShaderLocation(magma->shader, "magmaMotion");
                magma->light = GetShaderLocation(magma->shader, "magmaLight");
            }
            instancedStaticMagma.cutoffs = GetShaderLocation(instancedStaticMagma.shader, "magmaCutoffs");
            grassPaletteLoc = GetShaderLocation(instancedStaticGrass, "grassPalette");
            grassCountLoc = GetShaderLocation(instancedStaticGrass, "grassCount");
            grassWindLoc = GetShaderLocation(instancedStaticGrass, "grassWind");
            for (auto* water : {&instancedStaticWater, &instancedStaticWaterDeep, &instancedStaticWaterFar})
            {
                water->noise = GetShaderLocation(water->shader, "magmaNoiseTex");
                water->shape = GetShaderLocation(water->shader, "waterShape");
                water->time = GetShaderLocation(water->shader, "waterTime");
                water->rippleCount = GetShaderLocation(water->shader, "waterRippleCount");
                water->rippleCenterRadius = GetShaderLocation(water->shader, "waterRippleCenterRadius");
                water->rippleAlpha = GetShaderLocation(water->shader, "waterRippleAlpha");
            }
            SetEnvfxEnabled(true);
        }
        instancedStatic.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(instancedStatic, "mvp");
        instancedStatic.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(instancedStatic, "instanceTransform");
        instStatEnableLightingLoc = GetShaderLocation(instancedStatic, "enableLighting");
        instStatCelShadingLoc = GetShaderLocation(instancedStatic, "celShading");
        instStatLightDirLoc = GetShaderLocation(instancedStatic, "lightDir");
        instStatPtPos0Loc = GetShaderLocation(instancedStatic, "pointLightPos0");
        instStatPtCol0Loc = GetShaderLocation(instancedStatic, "pointLightColor0");
        instStatPtPow0Loc = GetShaderLocation(instancedStatic, "pointLightPower0");
        instStatPtPos1Loc = GetShaderLocation(instancedStatic, "pointLightPos1");
        instStatPtCol1Loc = GetShaderLocation(instancedStatic, "pointLightColor1");
        instStatPtPow1Loc = GetShaderLocation(instancedStatic, "pointLightPower1");
        instStatEnableShadowLoc = GetShaderLocation(instancedStatic, "enableShadow");
        instStatLightVPLoc = GetShaderLocation(instancedStatic, "lightVP");
        instStatShadowMapLoc = GetShaderLocation(instancedStatic, "shadowMap");
        instStatShadowTexelLoc = GetShaderLocation(instancedStatic, "shadowTexelSize");
        instStatCaveMoodLoc = GetShaderLocation(instancedStatic, "caveMood");
        auto locateLightExtras = [&](Shader shader) {
            pointLightExtras.push_back({GetShaderLocation(shader, "pointLightRadius0"),
                GetShaderLocation(shader, "pointLightRadius1"), GetShaderLocation(shader, "caveFillLights[0]")});
        };
        for (const auto& shader : {lit, instanced, instancedStatic}) locateLightExtras(shader);
        for (const auto& fx : fxLighting) locateLightExtras(fx.shader);

        shadowDepthStatic = LoadShader(shadowStatVs.c_str(), shadowFs.c_str());
        shadowDepthStatic.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(shadowDepthStatic, "mvp");
        shadowDepthStatic.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(shadowDepthStatic, "instanceTransform");

        shadowDepthSkin = LoadShader(shadowSkinVs.c_str(), shadowFs.c_str());
        shadowDepthSkin.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(shadowDepthSkin, "mvp");
        shadowDepthSkin.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(shadowDepthSkin, "vertexBoneIds");
        shadowDepthSkin.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(shadowDepthSkin, "vertexBoneWeights");
        shadowDepthSkin.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(shadowDepthSkin, "boneMatrices");
        shadowSkinUseLoc = GetShaderLocation(shadowDepthSkin, "useSkinning");

        dofPost = LoadShader(nullptr, dofFs.c_str());
        dofDepthTexLoc = GetShaderLocation(dofPost, "depthTex");
        dofTexelLoc = GetShaderLocation(dofPost, "texelSize");
        dofLevelLoc = GetShaderLocation(dofPost, "dofLevel");
        dofIsPerspLoc = GetShaderLocation(dofPost, "isPerspective");
        dofZNearLoc = GetShaderLocation(dofPost, "zNear");
        dofZFarLoc = GetShaderLocation(dofPost, "zFar");
        dofFocusDistLoc = GetShaderLocation(dofPost, "focusDistM");
        dofFocusBandLoc = GetShaderLocation(dofPost, "focusBandM");
        dofFocusRangeLoc = GetShaderLocation(dofPost, "focusRangeM");
        dofMaxBlurLoc = GetShaderLocation(dofPost, "maxBlurPx");
        dofEnableHazeLoc = GetShaderLocation(dofPost, "enableHaze");
        dofHazeColorLoc = GetShaderLocation(dofPost, "hazeColor");
        dofWeatherHazeLoc = GetShaderLocation(dofPost, "weatherHaze");
        dofInverseViewProjectionLoc = GetShaderLocation(dofPost, "inverseViewProjection");
        dofFogColorLoc = GetShaderLocation(dofPost, "fogColor");
        dofFogDensityLoc = GetShaderLocation(dofPost, "fogDensity");
        dofFogVisibilityLoc = GetShaderLocation(dofPost, "fogReferenceVisibility");
        dofFogHeightMinLoc = GetShaderLocation(dofPost, "fogHeightMin");
        dofFogHeightMaxLoc = GetShaderLocation(dofPost, "fogHeightMax");
        dofFogBaseHeightLoc = GetShaderLocation(dofPost, "fogBaseHeight");

        {
            const std::string maskFs = (shaderDir / "scene_outline_mask.fs").string();
            outlineMaskLit = LoadShader(litVs.c_str(), maskFs.c_str());
            outlineMaskLit.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(outlineMaskLit, "vertexBoneIds");
            outlineMaskLit.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(outlineMaskLit, "vertexBoneWeights");
            outlineMaskLit.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(outlineMaskLit, "boneMatrices");
            outlineMaskSkinLoc = GetShaderLocation(outlineMaskLit, "useSkinning");
            outlineMaskSelectedLoc = GetShaderLocation(outlineMaskLit, "outlineSelected");
            outlineMaskInst = LoadShader(instStaticVs.c_str(), maskFs.c_str());
            outlineMaskInst.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(outlineMaskInst, "mvp");
            outlineMaskInst.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(outlineMaskInst, "instanceTransform");
            outlineMaskInstSelectedLoc = GetShaderLocation(outlineMaskInst, "outlineSelected");
        }
        outline = LoadShader(nullptr, outlineFs.c_str());
        outlineOnlyLoc = GetShaderLocation(outline, "outlineOnly");
        outlineTexelLoc = GetShaderLocation(outline, "texelSize");
        outlineRadiusLoc = GetShaderLocation(outline, "outlineRadius");
        outlineColorLoc = GetShaderLocation(outline, "outlineColor");

        // Pre-normalize directional light on CPU (shader assumes unit-length lightDir)
        lightDirUnit = Vector3Normalize({ 0.48f, 0.85f, 0.55f });
        float lightDir[3] = { lightDirUnit.x, lightDirUnit.y, lightDirUnit.z };
        int on = 1;
        int off = 0;
        int shadowSlot = 1;
        float defShadowTexel = 1.0f / 2048.0f;

        SetShaderValue(lit, litLightDirLoc, lightDir, SHADER_UNIFORM_VEC3);
        SetShaderValue(lit, litEnableLightingLoc, &on, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litCelShadingLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litUseSkinningLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litEnableShadowLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litShadowMapLoc, &shadowSlot, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litShadowTexelLoc, &defShadowTexel, SHADER_UNIFORM_FLOAT);
        SetShaderValue(lit, litCaveMoodLoc, &off, SHADER_UNIFORM_INT);

        SetShaderValue(instanced, instLightDirLoc, lightDir, SHADER_UNIFORM_VEC3);
        SetShaderValue(instanced, instEnableLightingLoc, &on, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instCelShadingLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instUseSkinningLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instEnableShadowLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instShadowMapLoc, &shadowSlot, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instShadowTexelLoc, &defShadowTexel, SHADER_UNIFORM_FLOAT);
        SetShaderValue(instanced, instCaveMoodLoc, &off, SHADER_UNIFORM_INT);

        SetShaderValue(instancedStatic, instStatLightDirLoc, lightDir, SHADER_UNIFORM_VEC3);
        SetShaderValue(instancedStatic, instStatEnableLightingLoc, &on, SHADER_UNIFORM_INT);
        SetShaderValue(instancedStatic, instStatCelShadingLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(instancedStatic, instStatEnableShadowLoc, &off, SHADER_UNIFORM_INT);
        SetShaderValue(instancedStatic, instStatShadowMapLoc, &shadowSlot, SHADER_UNIFORM_INT);
        SetShaderValue(instancedStatic, instStatShadowTexelLoc, &defShadowTexel, SHADER_UNIFORM_FLOAT);
        SetShaderValue(instancedStatic, instStatCaveMoodLoc, &off, SHADER_UNIFORM_INT);
        for (const auto& fx : fxLighting)
        {
            SetShaderValue(fx.shader, GetShaderLocation(fx.shader, "lightDir"), lightDir, SHADER_UNIFORM_VEC3);
            SetShaderValue(fx.shader, fx.enabled, &on, SHADER_UNIFORM_INT);
            SetShaderValue(fx.shader, fx.shadowMap, &shadowSlot, SHADER_UNIFORM_INT);
            SetShaderValue(fx.shader, fx.shadowTexel, &defShadowTexel, SHADER_UNIFORM_FLOAT);
        }

        int depthSlot = 1;
        float hazeCol[3] = { 0.42f, 0.50f, 0.64f };
        SetShaderValue(dofPost, dofDepthTexLoc, &depthSlot, SHADER_UNIFORM_INT);
        SetShaderValue(dofPost, dofHazeColorLoc, hazeCol, SHADER_UNIFORM_VEC3);

        cachedLitSkin = 0;
        cachedInstSkin = 0;
        cachedLitEnable = 1;
        cachedInstEnable = 1;
        cachedCel = 0;
        cachedShadow = 0;

        float inkCol[4] = { 18.0f / 255.0f, 10.0f / 255.0f, 22.0f / 255.0f, 1.0f };
        float radius = 2.0f;
        SetShaderValue(outline, outlineColorLoc, inkCol, SHADER_UNIFORM_VEC4);
        SetShaderValue(outline, outlineRadiusLoc, &radius, SHADER_UNIFORM_FLOAT);
        ClearPointLights();

        return (lit.id > 0 && instanced.id > 0 && instancedStatic.id > 0 &&
                shadowDepthStatic.id > 0 && shadowDepthSkin.id > 0 && dofPost.id > 0 && outline.id > 0);
    }

    void SetPointLights(Vector3 pos0, Vector3 col0, float pow0, Vector3 pos1, Vector3 col1, float pow1,
                        float radius0 = 0, float radius1 = 0, const std::array<envfx::LocalLight, 2>& cave = {})
    {
        float p0[3] = { pos0.x, pos0.y, pos0.z };
        float c0[3] = { col0.x, col0.y, col0.z };
        float p1[3] = { pos1.x, pos1.y, pos1.z };
        float c1[3] = { col1.x, col1.y, col1.z };
        auto apply = [&](Shader sh, int lp0, int lc0, int lpw0, int lp1, int lc1, int lpw1) {
            if (lp0 >= 0) SetShaderValue(sh, lp0, p0, SHADER_UNIFORM_VEC3);
            if (lc0 >= 0) SetShaderValue(sh, lc0, c0, SHADER_UNIFORM_VEC3);
            if (lpw0 >= 0) SetShaderValue(sh, lpw0, &pow0, SHADER_UNIFORM_FLOAT);
            if (lp1 >= 0) SetShaderValue(sh, lp1, p1, SHADER_UNIFORM_VEC3);
            if (lc1 >= 0) SetShaderValue(sh, lc1, c1, SHADER_UNIFORM_VEC3);
            if (lpw1 >= 0) SetShaderValue(sh, lpw1, &pow1, SHADER_UNIFORM_FLOAT);
        };
        apply(lit, litPtPos0Loc, litPtCol0Loc, litPtPow0Loc, litPtPos1Loc, litPtCol1Loc, litPtPow1Loc);
        apply(instanced, instPtPos0Loc, instPtCol0Loc, instPtPow0Loc, instPtPos1Loc, instPtCol1Loc, instPtPow1Loc);
        apply(instancedStatic, instStatPtPos0Loc, instStatPtCol0Loc, instStatPtPow0Loc, instStatPtPos1Loc, instStatPtCol1Loc, instStatPtPow1Loc);
        for (const auto& fx : fxLighting)
        {
            const auto& p = fx.points;
            apply(fx.shader, p[0], p[1], p[2], p[3], p[4], p[5]);
        }

        const std::array<float, 2> radii{radius0, radius1};
        const auto& a = cave[0];
        const auto& b = cave[1];
        const std::array<float, 16> fill{a.position.x, a.position.y, a.position.z, a.power,
            a.color.x, a.color.y, a.color.z, 0, b.position.x, b.position.y, b.position.z, b.power,
            b.color.x, b.color.y, b.color.z, 0};
        if (radii == cachedLightRadii && fill == cachedCaveFill) return;
        size_t shaderIndex = 0;
        auto applyExtra = [&](Shader shader) {
            const auto loc = pointLightExtras[shaderIndex++];
            if (radii != cachedLightRadii)
            {
                SetShaderValue(shader, loc.radius0, &radius0, SHADER_UNIFORM_FLOAT);
                SetShaderValue(shader, loc.radius1, &radius1, SHADER_UNIFORM_FLOAT);
            }
            if (fill != cachedCaveFill)
                SetShaderValueV(shader, loc.caveFill, fill.data(), SHADER_UNIFORM_VEC4, 4);
        };
        for (const auto& shader : {lit, instanced, instancedStatic}) applyExtra(shader);
        for (const auto& fx : fxLighting) applyExtra(fx.shader);
        cachedLightRadii = radii;
        cachedCaveFill = fill;
    }

    void ClearPointLights()
    {
        SetPointLights({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, { 0, 0, 0 }, { 0, 0, 0 }, 0.0f);
    }

    void SetLitSkinning(int useSkin)
    {
        if (cachedLitSkin == useSkin) return;
        cachedLitSkin = useSkin;
        SetShaderValue(lit, litUseSkinningLoc, &useSkin, SHADER_UNIFORM_INT);
    }

    void SetInstSkinning(int useSkin)
    {
        if (cachedInstSkin == useSkin) return;
        cachedInstSkin = useSkin;
        SetShaderValue(instanced, instUseSkinningLoc, &useSkin, SHADER_UNIFORM_INT);
    }

    void SetInstLighting(bool enabled)
    {
        int val = enabled ? 1 : 0;
        if (cachedInstEnable == val) return;
        cachedInstEnable = val;
        SetShaderValue(instanced, instEnableLightingLoc, &val, SHADER_UNIFORM_INT);
    }

    void SetLighting(bool enabled)
    {
        int val = enabled ? 1 : 0;
        if (cachedLitEnable != val)
        {
            cachedLitEnable = val;
            SetShaderValue(lit, litEnableLightingLoc, &val, SHADER_UNIFORM_INT);
        }
        if (cachedInstEnable != val)
        {
            cachedInstEnable = val;
            SetShaderValue(instanced, instEnableLightingLoc, &val, SHADER_UNIFORM_INT);
            SetShaderValue(instancedStatic, instStatEnableLightingLoc, &val, SHADER_UNIFORM_INT);
            for (const auto& fx : fxLighting) SetShaderValue(fx.shader, fx.enabled, &val, SHADER_UNIFORM_INT);
        }
    }

    void SetCelShading(bool enabled)
    {
        int val = enabled ? 1 : 0;
        if (cachedCel == val) return;
        cachedCel = val;
        SetShaderValue(lit, litCelShadingLoc, &val, SHADER_UNIFORM_INT);
        SetShaderValue(instanced, instCelShadingLoc, &val, SHADER_UNIFORM_INT);
        SetShaderValue(instancedStatic, instStatCelShadingLoc, &val, SHADER_UNIFORM_INT);
        for (const auto& fx : fxLighting) SetShaderValue(fx.shader, fx.cel, &val, SHADER_UNIFORM_INT);
    }

    void SetCaveMood(bool cave)
    {
        int val = cave ? 1 : 0;
        if (litCaveMoodLoc >= 0) SetShaderValue(lit, litCaveMoodLoc, &val, SHADER_UNIFORM_INT);
        if (instCaveMoodLoc >= 0) SetShaderValue(instanced, instCaveMoodLoc, &val, SHADER_UNIFORM_INT);
        if (instStatCaveMoodLoc >= 0) SetShaderValue(instancedStatic, instStatCaveMoodLoc, &val, SHADER_UNIFORM_INT);
        for (const auto& fx : fxLighting) SetShaderValue(fx.shader, fx.cave, &val, SHADER_UNIFORM_INT);
        float hazeCol[3] = { cave ? 0.045f : 0.42f, cave ? 0.055f : 0.50f, cave ? 0.095f : 0.64f };
        if (dofHazeColorLoc >= 0) SetShaderValue(dofPost, dofHazeColorLoc, hazeCol, SHADER_UNIFORM_VEC3);
    }

    void SetShadowEnabled(bool enabled)
    {
        int val = enabled ? 1 : 0;
        if (cachedShadow == val) return;
        cachedShadow = val;
        if (litEnableShadowLoc >= 0) SetShaderValue(lit, litEnableShadowLoc, &val, SHADER_UNIFORM_INT);
        if (instEnableShadowLoc >= 0) SetShaderValue(instanced, instEnableShadowLoc, &val, SHADER_UNIFORM_INT);
        if (instStatEnableShadowLoc >= 0) SetShaderValue(instancedStatic, instStatEnableShadowLoc, &val, SHADER_UNIFORM_INT);
        for (const auto& fx : fxLighting) SetShaderValue(fx.shader, fx.shadow, &val, SHADER_UNIFORM_INT);
    }

    void BindShadowMap(const Matrix& lightVP, unsigned int depthTexId, int mapSize)
    {
        float texel = 1.0f / static_cast<float>(std::max(1, mapSize));
        int slot = 1;
        rlActiveTextureSlot(1);
        rlEnableTexture(depthTexId);
        rlActiveTextureSlot(0);

        auto upload = [&](Shader sh, int vpLoc, int mapLoc, int texLoc) {
            if (vpLoc >= 0) SetShaderValueMatrix(sh, vpLoc, lightVP);
            if (mapLoc >= 0) SetShaderValue(sh, mapLoc, &slot, SHADER_UNIFORM_INT);
            if (texLoc >= 0) SetShaderValue(sh, texLoc, &texel, SHADER_UNIFORM_FLOAT);
        };
        upload(lit, litLightVPLoc, litShadowMapLoc, litShadowTexelLoc);
        upload(instanced, instLightVPLoc, instShadowMapLoc, instShadowTexelLoc);
        upload(instancedStatic, instStatLightVPLoc, instStatShadowMapLoc, instStatShadowTexelLoc);
        for (const auto& fx : fxLighting) upload(fx.shader, fx.vp, fx.shadowMap, fx.shadowTexel);
    }

    void Unload()
    {
        if (lit.id > 0) UnloadShader(lit);
        if (instanced.id > 0) UnloadShader(instanced);
        if (instancedStatic.id > 0) UnloadShader(instancedStatic);
        if (instancedStaticEnvfx.id > 0) UnloadShader(instancedStaticEnvfx);
        if (instancedStaticMagma.shader.id > 0) UnloadShader(instancedStaticMagma.shader);
        if (instancedStaticMagmaFar.shader.id > 0) UnloadShader(instancedStaticMagmaFar.shader);
        if (instancedStaticWater.shader.id > 0) UnloadShader(instancedStaticWater.shader);
        if (instancedStaticWaterDeep.shader.id > 0) UnloadShader(instancedStaticWaterDeep.shader);
        if (instancedStaticWaterFar.shader.id > 0) UnloadShader(instancedStaticWaterFar.shader);
        if (instancedStaticGrass.id > 0) UnloadShader(instancedStaticGrass);
        for (auto& set : {&foliageLitSet, &foliageShadowSet, &foliageMaskSet})
            for (auto& shader : *set) shader.Unload();
        windSampler.Unload();
        if (magmaNoise.texture.id > 0) UnloadTexture(magmaNoise.texture);
        if (shadowDepthStatic.id > 0) UnloadShader(shadowDepthStatic);
        if (shadowDepthSkin.id > 0) UnloadShader(shadowDepthSkin);
        if (dofPost.id > 0) UnloadShader(dofPost);
        if (outline.id > 0) UnloadShader(outline);
        if (outlineMaskLit.id > 0) UnloadShader(outlineMaskLit);
        if (outlineMaskInst.id > 0) UnloadShader(outlineMaskInst);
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

// Third-Person Over-Shoulder Camera (yawDeg matches GLB facing: 0=+Z, 90=+X, 180=-Z)
static Camera3D MakeTpsCamera(Vector3 heroFootPos, float viewYawDeg, float pitchDeg, float dist)
{
    Camera3D cam{};
    float yr = viewYawDeg * DEG2RAD;
    float pr = std::clamp(pitchDeg, 6.0f, 68.0f) * DEG2RAD;
    Vector3 fwd = { std::sin(yr), 0.0f, std::cos(yr) };
    Vector3 pivot = { heroFootPos.x, heroFootPos.y + 0.92f, heroFootPos.z };
    cam.position = {
        pivot.x - fwd.x * (dist * std::cos(pr)),
        pivot.y + dist * std::sin(pr),
        pivot.z - fwd.z * (dist * std::cos(pr))
    };
    cam.target = { pivot.x + fwd.x * 0.9f, pivot.y + 0.08f, pivot.z + fwd.z * 0.9f };
    cam.up = { 0.0f, 1.0f, 0.0f };
    cam.fovy = 52.0f;
    cam.projection = CAMERA_PERSPECTIVE;
    return cam;
}

// First-Person Eye-Level Camera (3-head chibi eye level = y + 1.06m!)
static Camera3D MakeFpsCamera(Vector3 heroFootPos, float viewYawDeg, float pitchDeg)
{
    Camera3D cam{};
    float yr = viewYawDeg * DEG2RAD;
    float pr = std::clamp(pitchDeg, -45.0f, 55.0f) * DEG2RAD;
    Vector3 fwd3 = { std::sin(yr) * std::cos(pr), std::sin(pr), std::cos(yr) * std::cos(pr) };
    cam.position = { heroFootPos.x, heroFootPos.y + 1.06f, heroFootPos.z };
    cam.target = Vector3Add(cam.position, fwd3);
    cam.up = { 0.0f, 1.0f, 0.0f };
    cam.fovy = 68.0f;
    cam.projection = CAMERA_PERSPECTIVE;
    return cam;
}

static float LerpAngleDeg(float a, float b, float t)
{
    float diff = std::fmod(b - a + 540.0f, 360.0f) - 180.0f;
    return a + diff * std::clamp(t, 0.0f, 1.0f);
}

// Persistent GPU ground checkerboard renderer (1,024 draw calls -> 2 instanced draw calls)
struct QuarterGroundCache
{
    bool ready = false;
    Mesh tileMesh{};
    Material tileMat{};
    PersistentInstanceBuffer bufA;
    PersistentInstanceBuffer bufB;
    int cachedHalfCells = -1;
    float cachedStep = -1.0f;

    void EnsureMesh()
    {
        if (ready) return;
        tileMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
        tileMat = LoadMaterialDefault();
        ready = true;
    }

    void EnsureGrid(int halfCells, float step)
    {
        EnsureMesh();
        if (cachedHalfCells == halfCells && std::fabs(cachedStep - step) < 1e-4f) return;
        cachedHalfCells = halfCells;
        cachedStep = step;

        std::vector<float16> xA, xB;
        size_t perBucket = static_cast<size_t>(halfCells * halfCells * 2);
        xA.reserve(perBucket);
        xB.reserve(perBucket);
        Matrix sc = MatrixScale(step * 0.98f, 0.04f, step * 0.98f);
        for (int ix = -halfCells; ix < halfCells; ++ix)
        {
            for (int iz = -halfCells; iz < halfCells; ++iz)
            {
                Matrix m = MatrixMultiply(sc, MatrixTranslate((ix + 0.5f) * step, -0.02f, (iz + 0.5f) * step));
                if (((ix + iz) & 1) == 0) xA.push_back(MatrixToFloatV(m));
                else xB.push_back(MatrixToFloatV(m));
            }
        }
        bufA.UploadFloat16(xA, false);
        bufB.UploadFloat16(xB, false);
    }

    void Draw(ShaderBundle& shaders, float extent, float step, bool litMode)
    {
        int halfCells = static_cast<int>(std::ceil(extent / step));
        Color cA = { 44, 50, 62, 255 };
        Color cB = { 52, 59, 73, 255 };
        if (!litMode && halfCells > 16)
        {
            DrawPlane({ 0.0f, -0.01f, 0.0f }, { extent * 2.2f, extent * 2.2f }, cA);
            DrawGrid(std::min(halfCells * 2, 60), step * 2.0f);
            return;
        }
        int clampedHalf = std::min(16, halfCells);
        EnsureGrid(clampedHalf, step);

        bool prevLit = (shaders.cachedInstEnable != 0);
        shaders.SetInstSkinning(0);
        shaders.SetInstLighting(litMode);

        InstancedDrawPass pass;
        pass.Begin(shaders.instanced);
        tileMat.maps[MATERIAL_MAP_DIFFUSE].color = cA;
        pass.DrawMeshPersistent(tileMesh, tileMat, bufA);
        tileMat.maps[MATERIAL_MAP_DIFFUSE].color = cB;
        pass.DrawMeshPersistent(tileMesh, tileMat, bufB);
        pass.End();

        shaders.SetInstLighting(prevLit);
    }

    void Unload()
    {
        bufA.Unload();
        bufB.Unload();
        if (ready)
        {
            UnloadMesh(tileMesh);
            tileMat.shader.id = rlGetShaderIdDefault();
            UnloadMaterial(tileMat);
            ready = false;
        }
        cachedHalfCells = -1;
        cachedStep = -1.0f;
    }
};

static QuarterGroundCache gQuarterGround;
static PersistentInstanceBuffer gSharedInstBuf;

static void UnloadGlobalRenderCaches()
{
    gQuarterGround.Unload();
    gSharedInstBuf.Unload();
}

static void DrawQuarterGround(ShaderBundle& shaders, float extent, float step)
{
    gQuarterGround.Draw(shaders, extent, step, false);
}

static void DrawQuarterGroundLit(ShaderBundle& shaders, float extent, float step)
{
    gQuarterGround.Draw(shaders, extent, step, true);
}

// raylib 5.5 の glTF ローダーはアニメーションを GLTF_ANIMDELAY=17ms 間隔でベイクする: frameCount = int(dur*1000/17)+1
// --frame-time / --anim-frame はこの間隔で隣接ベイクフレームを補間し、秒指定の厳密な時刻で姿勢化する (exact time)
static float gAnimBakeDtSec = 0.017f;

struct FrameTimeSample
{
    int frameCount = 1;
    int f0 = 0;
    int f1 = 0;
    float alpha = 0.0f;
    float tEff = 0.0f; // 実際に姿勢化した時刻。末尾ベイクフレームを越える要求はそこへ clamp
};

// 指定時刻 tSec のボーン姿勢を、隣接 2 ベイクフレームの補間で適用する: translation/scale=Lerp, rotation=Slerp
static FrameTimeSample PoseModelAtTime(Model& model, const ModelAnimation& anim, float tSec)
{
    FrameTimeSample s;
    s.frameCount = std::max(1, anim.frameCount);
    if (anim.boneCount <= 0 || anim.framePoses == nullptr || anim.bones == nullptr) return s;
    const float maxT = (s.frameCount - 1) * gAnimBakeDtSec;
    s.tEff = std::clamp(tSec, 0.0f, maxT);
    const float fpos = (gAnimBakeDtSec > 0.0f) ? (s.tEff / gAnimBakeDtSec) : 0.0f;
    s.f0 = std::clamp(static_cast<int>(std::floor(fpos + 1e-4f)), 0, s.frameCount - 1);
    s.f1 = std::min(s.f0 + 1, s.frameCount - 1);
    s.alpha = (s.f1 > s.f0) ? std::clamp(fpos - static_cast<float>(s.f0), 0.0f, 1.0f) : 0.0f;
    if (s.alpha < 1e-4f) s.alpha = 0.0f;
    std::vector<Transform> row(static_cast<size_t>(anim.boneCount));
    for (int b = 0; b < anim.boneCount; ++b)
    {
        const Transform& a = anim.framePoses[s.f0][b];
        const Transform& c = anim.framePoses[s.f1][b];
        if (s.alpha == 0.0f) { row[b] = a; continue; } // 格子点は旧 --anim-frac と同一姿勢を保証 (bit exact)
        row[b].translation = Vector3Lerp(a.translation, c.translation, s.alpha);
        row[b].rotation = QuaternionSlerp(a.rotation, c.rotation, s.alpha);
        row[b].scale = Vector3Lerp(a.scale, c.scale, s.alpha);
    }
    Transform* rows[1] = { row.data() };
    ModelAnimation tmp = anim;
    tmp.frameCount = 1;
    tmp.framePoses = rows;
    UpdateModelAnimationBones(model, tmp, 0);
    return s;
}

static void DrawAssetSingle(
    LoadedAsset& asset,
    ShaderBundle& shaders,
    const Matrix& worldTransform,
    bool gpuSkin)
{
    int useSkin = (gpuSkin && asset.boneCount > 0) ? 1 : 0;
    shaders.SetLitSkinning(useSkin);
    Matrix full = MatrixMultiply(asset.baseTransform, worldTransform);

    for (int m = 0; m < asset.model.meshCount; ++m)
    {
        Material mat = asset.model.materials[asset.model.meshMaterial[m]];
        mat.shader = shaders.lit;
        DrawMesh(asset.model.meshes[m], mat, full);
    }
}

static void DrawAssetSinglePalette(
    LoadedAsset& asset,
    ShaderBundle& shaders,
    const Matrix& worldTransform,
    bool gpuSkin,
    Texture2D overridePaletteTex)
{
    int useSkin = (gpuSkin && asset.boneCount > 0) ? 1 : 0;
    shaders.SetLitSkinning(useSkin);
    Matrix full = MatrixMultiply(asset.baseTransform, worldTransform);

    for (int m = 0; m < asset.model.meshCount; ++m)
    {
        Material mat = asset.model.materials[asset.model.meshMaterial[m]];
        mat.shader = shaders.lit;
        Texture2D origTex = mat.maps[MATERIAL_MAP_DIFFUSE].texture;
        if (overridePaletteTex.id > 0) mat.maps[MATERIAL_MAP_DIFFUSE].texture = overridePaletteTex;
        DrawMesh(asset.model.meshes[m], mat, full);
        mat.maps[MATERIAL_MAP_DIFFUSE].texture = origTex;
    }
}

static void DrawAssetSingleTinted(
    LoadedAsset& asset,
    ShaderBundle& shaders,
    const Matrix& worldTransform,
    bool gpuSkin,
    Texture2D overrideTex,
    Color tint,
    bool lit)
{
    int useSkin = (gpuSkin && asset.boneCount > 0) ? 1 : 0;
    shaders.SetLitSkinning(useSkin);
    shaders.SetLighting(lit);
    Matrix full = MatrixMultiply(asset.baseTransform, worldTransform);

    for (int m = 0; m < asset.model.meshCount; ++m)
    {
        Material mat = asset.model.materials[asset.model.meshMaterial[m]];
        mat.shader = shaders.lit;
        Texture2D origTex = mat.maps[MATERIAL_MAP_DIFFUSE].texture;
        Color origCol = mat.maps[MATERIAL_MAP_DIFFUSE].color;
        if (overrideTex.id > 0) mat.maps[MATERIAL_MAP_DIFFUSE].texture = overrideTex;
        mat.maps[MATERIAL_MAP_DIFFUSE].color = tint;
        DrawMesh(asset.model.meshes[m], mat, full);
        mat.maps[MATERIAL_MAP_DIFFUSE].texture = origTex;
        mat.maps[MATERIAL_MAP_DIFFUSE].color = origCol;
    }
    shaders.SetLighting(true);
}

static void DrawAssetShadowSingle(
    LoadedAsset& asset,
    ShaderBundle& shaders,
    const Matrix& worldTransform,
    bool gpuSkin)
{
    int useSkin = (gpuSkin && asset.boneCount > 0) ? 1 : 0;
    SetShaderValue(shaders.shadowDepthSkin, shaders.shadowSkinUseLoc, &useSkin, SHADER_UNIFORM_INT);
    Matrix full = MatrixMultiply(asset.baseTransform, worldTransform);
    for (int m = 0; m < asset.model.meshCount; ++m)
    {
        Material mat = asset.model.materials[asset.model.meshMaterial[m]];
        mat.shader = shaders.shadowDepthSkin;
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
    shaders.SetInstSkinning(useSkin);
    gSharedInstBuf.Upload(fullTransforms, true);

    InstancedDrawPass pass;
    pass.Begin(shaders.instanced);
    for (int m = 0; m < asset.model.meshCount; ++m)
    {
        Mesh& mesh = asset.model.meshes[m];
        Material& mat = asset.model.materials[asset.model.meshMaterial[m]];
        pass.DrawMeshPersistent(mesh, mat, gSharedInstBuf, -1, useSkin != 0);
    }
    pass.End();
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
        DrawQuarterGround(shaders, std::max(6.0f, cols * spacing * 0.65f), 1.5f);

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
    ShaderBundle& shaders,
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
    DrawQuarterGround(shaders, groundExtent, groundStep);
    drawScene();
    EndMode3D();

    if (!gNoCaptureHud)
    {
        DrawRectangle(14, 14, 780, 62, { 14, 18, 26, 220 });
        DrawText(title.c_str(), 26, 22, 20, RAYWHITE);
        DrawText(subtitle.c_str(), 26, 48, 16, { 160, 225, 190, 255 });
    }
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
    const std::function<void()>& drawModels,
    const std::function<void()>& afterOutline3D = nullptr,
    bool litGround = false)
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
        if (litGround) DrawQuarterGroundLit(shaders, groundExtent, groundStep);
        else DrawQuarterGround(shaders, groundExtent, groundStep);
        EndMode3D();
    }

    BeginShaderMode(shaders.outline);
    Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(charRt.texture.width), -static_cast<float>(charRt.texture.height) };
    DrawTextureRec(charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
    EndShaderMode();

    if (afterOutline3D)
    {
        // Depth pre-pass for models so post-outline voxel VFX & additive glow occlude accurately without getting black ink dots
        BeginMode3D(cam);
        rlDrawRenderBatchActive();
        rlColorMask(false, false, false, false);
        drawModels();
        rlDrawRenderBatchActive();
        rlColorMask(true, true, true, true);
        afterOutline3D();
        EndMode3D();
    }

    if (!gNoCaptureHud)
    {
        DrawRectangle(14, 14, 860, 62, { 14, 18, 26, 220 });
        DrawText(title.c_str(), 26, 22, 20, RAYWHITE);
        DrawText(subtitle.c_str(), 26, 48, 16, { 160, 225, 190, 255 });
    }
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
    envfx::Options envOptions;
    pacing::PacingConfig pacingCfg; // E5b-P: 製品の対話ループのペーシング（in-flight cap・FPS 上限・fence 実験フラグ）
    bool autoPhase7 = false;
    bool autoPhase8 = false;
    bool tacticsDemo = false;
    bool benchScene = false;
    bool benchVfx = false;
    bool charCreatorMode = false;
    int creatorPresetArg = 0;
    bool actionLabMode = false;
    int actionShotArg = 0;
    std::string customModelPath;
    std::string lineupPathsArg;
    std::string sceneFileArg;
    fs::path cliEnvironmentPreset;
    std::string outPngArg;
    std::string titleArg = "Voxel Lineup Verification";
    std::string subtitleArg;
    int lineupClip = 0;
    float lineupAnimFrac = 0.0f;
    float lineupFrameTime = -1.0f; // --frame-time 秒 / --anim-frame を --anim-fps で割った秒。>=0 なら --anim-frac より優先 (priority)
    float lineupAnimFps = 24.0f;
    int lineupAnimFrame = -1;
    float lineupCamYaw = 35.0f;
    float lineupCamPitch = 30.0f;
    float lineupModelYaw = 0.0f;
    float lineupSpacing = 2.0f;
    float lineupOrtho = 0.0f;
    Vector3 camTargetArg = { 0.0f, 0.85f, 0.0f };
    bool hasCamTargetArg = false;
    bool lineupPreserveScale = false;
    std::string vfxModeArg;
    bool cliShadow = false;
    bool cliSceneOutline = false;
    outline::Mode cliOutlineMode = outline::DefaultMode(); // E5b-O: --outline-mode targets|legacy|off（既定 targets）
    bool cliOutlineAb = false;                              // ベンチ専用: --bench-outline-ab A,B（ABBA の条件 A / B の輪郭モード）
    outline::Mode cliOutlineAbA = outline::Mode::Off, cliOutlineAbB = outline::Mode::Targets;
    int cliShadowSize = 2048;                               // E5b-S: --shadow-size N（影の解像度。画質を変える。診断と比較用。既定 2048）
    shadowcull::Options cliShadowOpt = shadowcull::DefaultOptions(); // E5b-S: --shadow-opt none|all|cull（影の最適化。画質を変えないものだけ）
    bool cliShadowAb = false;                               // ベンチ専用: --bench-shadow-ab A,B（ABBA の条件 A / B の影オプション）
    shadowcull::Options cliShadowAbA, cliShadowAbB;
    // E5b-1: 風の方式。--wind-impl w1|w2|w3|w4（既定 w4 = CPU 計算 + インスタンス属性）、ベンチの A/B は --bench-wind-impl-ab A,B（off = FX OFF の W0）。
    envfx::WindImpl cliWindImpl = envfx::WindImpl::W1;   // 既定は E5a（W1）。W4 は GPU が重いので opt-in（--wind-impl w4）
    bool cliWindImplAb = false;
    envfx::WindImpl cliWindImplAbA = envfx::WindImpl::Off, cliWindImplAbB = envfx::WindImpl::W4;
    bool cliWindVerify = false;                             // 行列と風データの対応を、実際に詰め直した配列で毎フレーム照合する（検証用）
    int cliDofLevel = 0;
    bool cliHaze = false;
    float cliVfxFrac = 0.50f;
    int cliFocusUnit = 0;
    bool cliCaveMood = false;
    int cliCamMode = 0; // 0=Quarter(Ortho), 1=TPS(Persp), 2=FPS(Persp)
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
        try
        {
            if (envOptions.Parse(arg, i, argc, argv) || pacingCfg.Parse(arg, i, argc, argv)) continue;
        }
        catch (const std::invalid_argument& error)
        {
            std::cerr << "[ERROR] " << error.what() << "\n";
            return 1;
        }
        if (arg == "--auto-phase7") autoPhase7 = true;
        else if (arg == "--auto-phase8") autoPhase8 = true;
        else if (arg == "--tactics-demo") tacticsDemo = true;
        else if (arg == "--bench-scene") benchScene = true;
        else if (arg == "--bench-vfx") benchVfx = true;
        else if (arg == "--char-creator") charCreatorMode = true;
        else if (arg == "--creator-preset" && i + 1 < argc) creatorPresetArg = std::stoi(argv[++i]);
        else if (arg == "--action-lab") actionLabMode = true;
        else if (arg == "--action-shot" && i + 1 < argc) actionShotArg = std::stoi(argv[++i]);
        else if (arg == "--model" && i + 1 < argc) customModelPath = argv[++i];
        else if (arg == "--lineup" && i + 1 < argc) lineupPathsArg = argv[++i];
        else if (arg == "--scene" && i + 1 < argc) sceneFileArg = argv[++i];
        else if (arg == "--env-preset" && i + 1 < argc) cliEnvironmentPreset = argv[++i];
        else if (arg == "--out" && i + 1 < argc) outPngArg = argv[++i];
        else if (arg == "--title" && i + 1 < argc) titleArg = argv[++i];
        else if (arg == "--subtitle" && i + 1 < argc) subtitleArg = argv[++i];
        else if (arg == "--clip" && i + 1 < argc) lineupClip = std::stoi(argv[++i]);
        else if (arg == "--anim-frac" && i + 1 < argc) lineupAnimFrac = std::stof(argv[++i]);
        else if (arg == "--frame-time" && i + 1 < argc) lineupFrameTime = std::max(0.0f, std::stof(argv[++i]));
        else if (arg == "--anim-frame" && i + 1 < argc) lineupAnimFrame = std::max(0, std::stoi(argv[++i]));
        else if (arg == "--anim-fps" && i + 1 < argc) lineupAnimFps = std::max(1.0f, std::stof(argv[++i]));
        else if (arg == "--anim-bake-dt" && i + 1 < argc) gAnimBakeDtSec = std::max(1e-4f, std::stof(argv[++i]));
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
        else if (arg == "--vfx" && i + 1 < argc) vfxModeArg = argv[++i];
        else if (arg == "--shadow") cliShadow = true;
        else if (arg == "--scene-outline") cliSceneOutline = true;
        else if (arg == "--outline-mode" && i + 1 < argc)
        {
            if (!outline::ParseMode(argv[++i], cliOutlineMode))
            {
                std::cerr << "[ERROR] invalid value for --outline-mode (targets|legacy|off)\n";
                return 1;
            }
        }
        else if (arg == "--bench-outline-ab" && i + 1 < argc)
        {
            if (!outline::ParseModePair(argv[++i], cliOutlineAbA, cliOutlineAbB))
            {
                std::cerr << "[ERROR] invalid value for --bench-outline-ab (e.g. off,targets)\n";
                return 1;
            }
            cliOutlineAb = true;
        }
        else if (arg == "--shadow-size" && i + 1 < argc) cliShadowSize = std::clamp(std::stoi(argv[++i]), 256, 4096);
        else if (arg == "--shadow-opt" && i + 1 < argc)
        {
            if (!shadowcull::ParseOptions(argv[++i], cliShadowOpt))
            {
                std::cerr << "[ERROR] invalid value for --shadow-opt (none|all|cull)\n";
                return 1;
            }
        }
        else if (arg == "--bench-shadow-ab" && i + 1 < argc)
        {
            if (!shadowcull::ParseOptionsPair(argv[++i], cliShadowAbA, cliShadowAbB))
            {
                std::cerr << "[ERROR] invalid value for --bench-shadow-ab (e.g. base,cull)\n";
                return 1;
            }
            cliShadowAb = true;
        }
        else if (arg == "--wind-ring" && i + 1 < argc)
            gWindRing = std::string_view(argv[++i]) != "0";   // 風の VBO を 3 本で輪番にするか（既定 ON。0 = 1 本の使い回し）
        else if (arg == "--wind-impl" && i + 1 < argc)
        {
            if (!envfx::ParseWindImpl(argv[++i], cliWindImpl) || cliWindImpl == envfx::WindImpl::Off)
            {
                std::cerr << "[ERROR] invalid value for --wind-impl (w1|w2|w3|w4)\n";
                return 1;
            }
        }
        else if (arg == "--bench-wind-impl-ab" && i + 1 < argc)
        {
            if (!envfx::ParseWindImplPair(argv[++i], cliWindImplAbA, cliWindImplAbB))
            {
                std::cerr << "[ERROR] invalid value for --bench-wind-impl-ab (e.g. off,w4 / w1,w4)\n";
                return 1;
            }
            cliWindImplAb = true;
        }
        else if (arg == "--wind-verify") cliWindVerify = true;
        else if (arg == "--dof" && i + 1 < argc) cliDofLevel = std::clamp(std::stoi(argv[++i]), 0, 3);
        else if (arg == "--haze") cliHaze = true;
        else if (arg == "--vfx-frac" && i + 1 < argc) cliVfxFrac = std::clamp(std::stof(argv[++i]), 0.0f, 1.0f);
        else if (arg == "--focus-unit" && i + 1 < argc) cliFocusUnit = std::max(0, std::stoi(argv[++i]));
        else if (arg == "--mood" && i + 1 < argc) { std::string m = argv[++i]; cliCaveMood = (m == "cave" || m == "dungeon"); }
        else if (arg == "--cam-mode" && i + 1 < argc)
        {
            std::string cm = argv[++i];
            if (cm == "tps") cliCamMode = 1;
            else if (cm == "fps") cliCamMode = 2;
            else cliCamMode = 0;
        }
        else if (arg == "--root" && i + 1 < argc) repoRoot = argv[++i];
    }

    const bool lineupMode = !lineupPathsArg.empty();
    const bool sceneMode = !sceneFileArg.empty();
    if (envOptions.bench && (!sceneMode || benchScene || benchVfx || actionLabMode || charCreatorMode))
    {
        std::cerr << "[ERROR] --envfx-bench requires --scene and its own benchmark run\n";
        return 1;
    }
    if (envOptions.windAB && (!envOptions.bench || !envOptions.enabled || envOptions.frames < 2 || envOptions.windSpeed == 0))
    {
        std::cerr << "[ERROR] --bench-wind-ab requires --envfx-bench, active wind and at least two frames\n";
        return 1;
    }
    if (envOptions.abbaBlocks > 0 && (!envOptions.bench || envOptions.windAB || envOptions.segmentFrames <= envOptions.discardFrames ||
        (!envOptions.abbaSame && !cliOutlineAb && !cliShadowAb && !cliWindImplAb && (!envOptions.enabled || envOptions.windSpeed == 0))))
    {
        std::cerr << "[ERROR] --bench-abba requires --envfx-bench, active wind (or --bench-aa / --bench-outline-ab), no --bench-wind-ab, and segment frames > discard\n";
        return 1;
    }
    gNoCaptureHud = envOptions.noHud;
    if (envOptions.captureFrames && (!sceneMode || benchScene || benchVfx || envOptions.bench))
    {
        std::cerr << "[ERROR] --capture-seq requires scene capture mode\n";
        return 1;
    }
    const bool sceneInteractive = sceneMode && outPngArg.empty() && !envOptions.captureFrames && !benchScene && !benchVfx && !envOptions.bench;
    const bool creatorInteractive = charCreatorMode && outPngArg.empty();
    const bool actionInteractive = actionLabMode && outPngArg.empty();
    const int screenW = 1280;
    const int screenH = 720;

    SetTraceLogLevel(LOG_WARNING);
    SetConfigFlags(FLAG_MSAA_4X_HINT | (envOptions.bench && envOptions.vsync ? FLAG_VSYNC_HINT : 0));
    InitWindow(screenW, screenH, "pixel-to-voxel-pipeline C++ Quarter-View Viewer (raylib 5.5 / OpenGL 3.3)");
    const int swapInterval = envOptions.bench ? envfx::SetBenchVsync(envOptions.vsync) : -1;
    // E5b-P: シーンの対話ビューだけ、ペーシング設定の FPS 上限（既定 60、--pacing legacy / --fps-cap 0 で上限なし）を使う。
    const int interactiveFpsCap = sceneInteractive ? pacingCfg.ResolvedFpsCap() : 60;
    SetTargetFPS((autoPhase7 || autoPhase8 || tacticsDemo || lineupMode || (sceneMode && !sceneInteractive) || (charCreatorMode && !creatorInteractive) || (actionLabMode && !actionInteractive)) ? 0 : interactiveFpsCap);

    // E5b-1: 風の属性（location 14。15 は E6/E7 用に予約）が使えない GPU では、E5a の経路（W1: 頂点ごとの計算）へ戻す。
    const bool windAttributeOk = envfx::WindAttributeSupported(GetViewerGlInteger(0x8869)); // GL_MAX_VERTEX_ATTRIBS
    if (!windAttributeOk)
    {
        std::cerr << "[ENVFX WARNING] GL_MAX_VERTEX_ATTRIBS < 16; wind falls back to the per-vertex E5a path (W1)\n";
        if (cliWindImpl == envfx::WindImpl::W4) cliWindImpl = envfx::WindImpl::W1;
        if (cliWindImplAbA == envfx::WindImpl::W4) cliWindImplAbA = envfx::WindImpl::W1;
        if (cliWindImplAbB == envfx::WindImpl::W4) cliWindImplAbB = envfx::WindImpl::W1;
    }
    unsigned windImplMask = 0;   // 読み込む方式（bit = 方式番号）
    for (const auto impl : cliWindImplAb ? std::array<envfx::WindImpl, 2>{cliWindImplAbA, cliWindImplAbB}
                                          : std::array<envfx::WindImpl, 2>{cliWindImpl, cliWindImpl})
        if (impl != envfx::WindImpl::Off) windImplMask |= 1u << static_cast<int>(impl);
    if (windImplMask == 0) windImplMask = 1u << static_cast<int>(cliWindImpl);

    ShaderBundle shaders;
    shaders.windImpl = cliWindImplAb && cliWindImplAbA != envfx::WindImpl::Off ? cliWindImplAbA : (cliWindImplAb ? cliWindImplAbB : cliWindImpl);
    if (!shaders.Load(repoRoot / "viewer" / "shaders", sceneMode && envOptions.enabled, envOptions.quality == "low", windImplMask))
    {
        std::cerr << "[ERROR] Failed to load shaders.\n";
        UnloadGlobalRenderCaches();
        CloseWindow();
        return 1;
    }

    if (actionLabMode)
    {
        using namespace action_lab;

        auto t0 = std::chrono::steady_clock::now();
        LoadedAsset ibukiA, hildeA, floorA, brazierA, archA;
        LoadedAsset enemyAssets[ENEMY_KIND_COUNT];
        static const char* kEnemyPaths[ENEMY_KIND_COUNT] = {
            "outputs/enemies/slime_v2/glb/slime_v2.glb",
            "outputs/enemies/skeleton_spear/glb/skeleton_spear.glb",
            "outputs/enemies/zombie/glb/zombie.glb",
            "outputs/enemies/golem/glb/golem.glb",
            "outputs/enemies/wyvern/glb/wyvern.glb"
        };
        static const char* kEnemyIds[ENEMY_KIND_COUNT] = { "slime_v2", "skeleton_spear", "zombie", "golem", "wyvern" };
        bool ok =
            ibukiA.Load("ibuki_v2", "Ibuki v2", (repoRoot / "outputs/ibuki_v2/glb/ibuki_v2.glb").string(), 1.0f) &&
            hildeA.Load("hilde", "Hilde", (repoRoot / "outputs/hilde/glb/hilde.glb").string(), 1.0f) &&
            floorA.Load("floor", "Floor", (repoRoot / "outputs/drpg_cave_60x60/glb/cave_floor_flagged.glb").string(), 1.0f) &&
            brazierA.Load("brazier", "Brazier", (repoRoot / "outputs/drpg_cave_60x60/glb/cave_brazier.glb").string(), 1.0f) &&
            archA.Load("arch", "Arch", (repoRoot / "outputs/drpg_cave_60x60/glb/cave_ruin_arch.glb").string(), 1.0f);
        for (int ei = 0; ei < ENEMY_KIND_COUNT && ok; ++ei)
        {
            ok = ok && enemyAssets[ei].Load(kEnemyIds[ei], kEnemyIds[ei], (repoRoot / kEnemyPaths[ei]).string(), 1.0f);
            enemyAssets[ei].baseTransform = MatrixIdentity();
        }
        if (!ok)
        {
            std::cerr << "[ERROR] Failed to load Action Lab assets.\n";
            UnloadGlobalRenderCaches();
            shaders.Unload();
            CloseWindow();
            return 1;
        }
        ibukiA.baseTransform = MatrixIdentity();
        hildeA.baseTransform = MatrixIdentity();
        floorA.baseTransform = MatrixIdentity();
        brazierA.baseTransform = MatrixIdentity();
        archA.baseTransform = MatrixIdentity();

        // Build persistent GPU-instanced circular stone battle arena (only 3 static draw calls!)
        std::vector<float16> floorPacked, brazierPacked, archPacked;
        for (int gx = -9; gx <= 9; ++gx)
        {
            for (int gz = -9; gz <= 9; ++gz)
            {
                if (std::hypot(static_cast<float>(gx), static_cast<float>(gz)) > 9.4f) continue;
                int rotQ = ((gx * 73 + gz * 37) & 3);
                // cave_floor_flagged.glb already has its walkable top surface at exact Y = 0.0 (minY=-0.5, maxY=0.0)!
                Matrix m = MatrixMultiply(MatrixRotateY(rotQ * 90.0f * DEG2RAD), MatrixTranslate(static_cast<float>(gx), 0.0f, static_cast<float>(gz)));
                floorPacked.push_back(MatrixToFloatV(m));
            }
        }
        for (int k = 0; k < 8; ++k)
        {
            float a = k * (2.0f * PI / 8.0f) + 0.39f;
            float r = 7.4f;
            Matrix m = MatrixTranslate(std::cos(a) * r, 0.0f, std::sin(a) * r);
            brazierPacked.push_back(MatrixToFloatV(m));
        }
        for (int k = 0; k < 4; ++k)
        {
            float a = k * (0.5f * PI);
            float r = 7.8f;
            Matrix m = MatrixMultiply(MatrixRotateY(-a), MatrixTranslate(std::cos(a) * r, 0.0f, std::sin(a) * r));
            archPacked.push_back(MatrixToFloatV(m));
        }
        PersistentInstanceBuffer floorBuf, brazierBuf, archBuf;
        floorBuf.UploadFloat16(floorPacked, false);
        brazierBuf.UploadFloat16(brazierPacked, false);
        archBuf.UploadFloat16(archPacked, false);

        // 1x1 pure white texture for crisp hit-flash & glowing afterimage ghosts!
        Image wImg = GenImageColor(2, 2, WHITE);
        Texture2D whiteTex = LoadTextureFromImage(wImg);
        UnloadImage(wImg);
        SetTextureFilter(whiteTex, TEXTURE_FILTER_POINT);

        // Official 1536x512 Mystic Arte cut-in textures (Ibuki & Hilde)
        Texture2D cutinTex[2]{};
        auto loadCutinTex = [&](int idx, const char* rel) {
            fs::path p = repoRoot / rel;
            if (fs::exists(p))
            {
                cutinTex[idx] = LoadTexture(p.string().c_str());
                if (cutinTex[idx].id > 0)
                {
                    SetTextureFilter(cutinTex[idx], TEXTURE_FILTER_BILINEAR);
                    SetTextureWrap(cutinTex[idx], TEXTURE_WRAP_CLAMP);
                }
            }
        };
        loadCutinTex(0, "outputs/action_lab/cutin_ibuki.png");
        loadCutinTex(1, "outputs/action_lab/cutin_hilde.png");

        ShadowMapTarget shadowMap;
        shadowMap.Load(2048);
        SceneVfxController vfxCtrl;
        vfxCtrl.Init();
        ActionSparkRenderer sparkRend;
        sparkRend.Init();

        ActionCombatLab lab;
        lab.Init(20261207u);
        Vector3 activeVfxOrigin{};
        float activeVfxYaw = 180.0f;
        lab.onTriggerVfx = [&](int vfxKind, Vector3 origin, float yawDeg) {
            activeVfxOrigin = origin;
            activeVfxYaw = yawDeg;
            vfxCtrl.Trigger(vfxKind, false);
        };

        auto t1 = std::chrono::steady_clock::now();
        std::cout << "[ACTION LAB] Ready in " << std::fixed << std::setprecision(1)
                  << std::chrono::duration<double, std::milli>(t1 - t0).count() << " ms\n";

        auto drawArenaStatic = [&](Shader& sh, bool shadowPass) {
            InstancedDrawPass pass;
            pass.Begin(sh);
            auto emit = [&](LoadedAsset& a, PersistentInstanceBuffer& buf) {
                for (int m = 0; m < a.model.meshCount; ++m)
                {
                    Material& mat = a.model.materials[a.model.meshMaterial[m]];
                    pass.DrawMeshPersistent(a.model.meshes[m], mat, buf);
                }
            };
            emit(floorA, floorBuf);
            emit(brazierA, brazierBuf);
            emit(archA, archBuf);
            pass.End();
            (void)shadowPass;
        };

        auto poseAsset = [](LoadedAsset& a, int clipIdx, float animT, float fixedFrac) {
            if (a.animCount <= 0) return;
            int c = std::clamp(clipIdx, 0, a.animCount - 1);
            int fc = std::max(1, a.anims[c].frameCount);
            int fr = (fixedFrac >= 0.0f)
                ? std::clamp(static_cast<int>(std::round(fixedFrac * (fc - 1))), 0, fc - 1)
                : (static_cast<int>(animT * 36.0f) % fc);
            UpdateModelAnimationBones(a.model, a.anims[c], fr);
        };

        auto drawHeroAndEnemies = [&](bool shadowOnly) {
            // Active Hero
            LoadedAsset& heroA = (lab.player.heroIdx == 0) ? ibukiA : hildeA;
            poseAsset(heroA, lab.player.clip, lab.player.moveAnimT, lab.player.clipFrac);
            Matrix hWorld = MatrixMultiply(MatrixRotateY(lab.player.yawDeg * DEG2RAD), MatrixTranslate(lab.player.pos.x, lab.player.pos.y, lab.player.pos.z));
            if (shadowOnly) DrawAssetShadowSingle(heroA, shaders, hWorld, true);
            else DrawAssetSingle(heroA, shaders, hWorld, true);

            // Enemies (all 5 Claude-built species with crisp hit-shake jitter & white impact flash!)
            for (const auto& e : lab.enemies)
            {
                if (!e.alive) continue;
                int kIdx = std::clamp(e.kind, 0, ENEMY_KIND_COUNT - 1);
                LoadedAsset& ea = enemyAssets[kIdx];
                poseAsset(ea, e.clip, e.animT, e.stunTimer > 0.0f ? 0.15f : -1.0f);
                float jx = (e.hitShakeTimer > 0.0f) ? (std::sin(e.hitShakeTimer * 180.0f) * 0.075f) : 0.0f;
                float jz = (e.hitShakeTimer > 0.0f) ? (std::cos(e.hitShakeTimer * 155.0f) * 0.075f) : 0.0f;
                // Tilt backward slightly when launched into the air!
                float airPitch = (e.pos.y > 0.08f) ? std::clamp(-e.vel.y * 4.5f, -35.0f, 35.0f) : 0.0f;
                Matrix ew = MatrixMultiply(
                    MatrixMultiply(MatrixRotateX(airPitch * DEG2RAD), MatrixRotateY(e.yawDeg * DEG2RAD)),
                    MatrixTranslate(e.pos.x + jx, e.pos.y, e.pos.z + jz));
                if (shadowOnly)
                {
                    DrawAssetShadowSingle(ea, shaders, ew, true);
                }
                else if (e.flashTimer > 0.0f && lab.feel.afterimageFlash)
                {
                    // Pure unlit white impact flash (classic action RPG hit feedback!)
                    DrawAssetSingleTinted(ea, shaders, ew, true, whiteTex, { 255, 250, 240, 255 }, false);
                }
                else
                {
                    DrawAssetSingle(ea, shaders, ew, true);
                }
            }

            // Glowing translucent afterimage ghosts (additive energy silhouettes!)
            if (!shadowOnly && lab.feel.afterimageFlash)
            {
                rlDrawRenderBatchActive();
                rlDisableDepthMask();
                BeginBlendMode(BLEND_ADDITIVE);
                for (const auto& g : lab.ghosts)
                {
                    if (!g.alive) continue;
                    float f = std::max(0.0f, 1.0f - g.age / g.life);
                    LoadedAsset& ga = (g.heroType == 0) ? ibukiA : hildeA;
                    int c = std::clamp(g.clip, 0, std::max(0, ga.animCount - 1));
                    int fc = std::max(1, ga.anims[c].frameCount);
                    UpdateModelAnimationBones(ga.model, ga.anims[c], std::clamp(g.frame, 0, fc - 1));
                    Matrix gw = MatrixMultiply(MatrixRotateY(g.yawDeg * DEG2RAD), MatrixTranslate(g.pos.x, g.pos.y, g.pos.z));
                    Color gt = {
                        static_cast<unsigned char>(g.tint.r * f * 0.75f),
                        static_cast<unsigned char>(g.tint.g * f * 0.75f),
                        static_cast<unsigned char>(g.tint.b * f * 0.75f),
                        static_cast<unsigned char>(210 * f)
                    };
                    DrawAssetSingleTinted(ga, shaders, gw, true, whiteTex, gt, false);
                }
                rlDrawRenderBatchActive();
                EndBlendMode();
                rlEnableDepthMask();
            }
        };

        auto renderActionShadow = [&]() {
            if (!shadowMap.target.loaded) return;
            rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
            Camera3D lcam = shadowMap.BuildLightCamera({ lab.player.pos.x * 0.4f, 0.5f, lab.player.pos.z * 0.4f }, shaders.lightDirUnit, 18.0f);
            BeginTextureMode(shadowMap.target.rt);
            rlClearScreenBuffers();
            rlColorMask(false, false, false, false);
            BeginMode3D(lcam);
            shadowMap.lightVP = MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection());
            drawArenaStatic(shaders.shadowDepthStatic, true);
            drawHeroAndEnemies(true);
            EndMode3D();
            rlDrawRenderBatchActive();
            rlColorMask(true, true, true, true);
            EndTextureMode();
        };

        auto drawCombatHudOverlay = [&](const Camera3D& cam, bool showHelp) {
            // 1. Floating 3D -> 2D enemy HP bars & bouncing Tales-style damage numbers!
            for (const auto& e : lab.enemies)
            {
                if (!e.alive) continue;
                float barY = (e.kind == ENEMY_SLIME) ? 1.05f : ((e.kind == ENEMY_GOLEM || e.kind == ENEMY_WYVERN) ? 2.50f : 1.75f);
                Vector2 hpScr = GetWorldToScreen({ e.pos.x, e.pos.y + barY, e.pos.z }, cam);
                if (hpScr.x > 0 && hpScr.x < screenW && hpScr.y > 0 && hpScr.y < screenH)
                {
                    float frac = std::clamp(e.hp / e.maxHp, 0.0f, 1.0f);
                    int bw = 44, bh = 5;
                    int bx = static_cast<int>(hpScr.x) - bw / 2;
                    int by = static_cast<int>(hpScr.y);
                    DrawRectangle(bx - 1, by - 1, bw + 2, bh + 2, { 10, 12, 18, 210 });
                    DrawRectangle(bx, by, static_cast<int>(bw * frac), bh, e.markedForDelayed ? Color{ 255, 64, 128, 255 } : Color{ 235, 76, 86, 255 });
                }
            }
            for (const auto& dp : lab.popups)
            {
                Vector2 sc = GetWorldToScreen(dp.worldPos, cam);
                float t = dp.age / dp.life;
                float alpha = std::clamp(1.0f - std::max(0.0f, (t - 0.55f) / 0.45f), 0.0f, 1.0f);
                float pop = (t < 0.14f) ? (1.45f - 0.45f * (t / 0.14f)) : 1.0f;
                int fSz = static_cast<int>((dp.mystic ? 34 : (dp.critical ? 28 : 20)) * pop);
                Color col = dp.mystic ? Color{ 255, 118, 152, static_cast<unsigned char>(255 * alpha) }
                          : (dp.critical ? Color{ 255, 224, 96, static_cast<unsigned char>(255 * alpha) }
                                         : Color{ 255, 255, 255, static_cast<unsigned char>(255 * alpha) });
                const char* numTxt = TextFormat("%d", dp.amount);
                int tw = MeasureText(numTxt, fSz);
                int px = static_cast<int>(sc.x + dp.vx * t) - tw / 2;
                int py = static_cast<int>(sc.y) - fSz / 2;
                DrawText(numTxt, px + 2, py + 2, fSz, { 12, 8, 18, static_cast<unsigned char>(235 * alpha) });
                DrawText(numTxt, px, py, fSz, col);
                if (dp.tag != nullptr)
                {
                    int tSz = 13;
                    int ttw = MeasureText(dp.tag, tSz);
                    DrawText(dp.tag, px + (tw - ttw) / 2 + 1, py - 14, tSz, { 10, 8, 16, static_cast<unsigned char>(220 * alpha) });
                    DrawText(dp.tag, px + (tw - ttw) / 2, py - 15, tSz, col);
                }
            }

            // 2. Impact screen flash
            if (lab.screenFlashAlpha > 0.01f)
            {
                DrawRectangle(0, 0, screenW, screenH, {
                    lab.screenFlashCol.r, lab.screenFlashCol.g, lab.screenFlashCol.b,
                    static_cast<unsigned char>(std::clamp(lab.screenFlashAlpha, 0.0f, 0.45f) * 255.0f)
                });
            }

            // 3. Cinematic Mystic Arte letterbox bars & OFFICIAL 2D ANIME CUT-IN!
            if (lab.letterboxAmt > 0.01f)
            {
                int barH = static_cast<int>(76.0f * lab.letterboxAmt);
                DrawRectangle(0, 0, screenW, barH, { 6, 6, 10, 245 });
                DrawRectangle(0, screenH - barH, screenW, barH, { 6, 6, 10, 245 });
                DrawRectangle(0, barH, screenW, 2, lab.arteBannerCol);
                DrawRectangle(0, screenH - barH - 2, screenW, 2, lab.arteBannerCol);
            }

            if (lab.cutinActive)
            {
                const float k = std::clamp(lab.cutinProgress, 0.0f, 1.0f);
                const bool isIbuki = (lab.player.heroIdx == 0);
                const Color accent = isIbuki ? Color{ 255, 56, 94, 255 } : Color{ 72, 222, 255, 255 };
                const Color accentSoft = isIbuki ? Color{ 255, 160, 182, 255 } : Color{ 195, 246, 255, 255 };

                // Snap open (0..0.16), dramatic Ken-Burns hold (0.16..0.84), razor-slice exit (0.84..1.0)
                float openAmt = 1.0f;
                float slideX = 0.0f;
                float alpha = 1.0f;
                if (k < 0.16f)
                {
                    float u = k / 0.16f;
                    float ease = 1.0f - std::pow(1.0f - u, 4.0f);
                    openAmt = ease;
                    slideX = (1.0f - ease) * 380.0f;
                    alpha = std::min(1.0f, u * 1.6f);
                }
                else if (k > 0.84f)
                {
                    float u = (k - 0.84f) / 0.16f;
                    float ease = u * u * u;
                    openAmt = std::max(0.0f, 1.0f - ease);
                    slideX = -ease * 420.0f;
                    alpha = std::max(0.0f, 1.0f - ease);
                }
                else
                {
                    // Subtle dynamic slow pan during hold so the character feels intensely alive!
                    float hu = (k - 0.16f) / 0.68f;
                    slideX = (0.5f - hu) * 28.0f;
                }

                // Dim the 3D arena dramatically behind the cut-in band
                DrawRectangle(0, 0, screenW, screenH, { 5, 6, 12, static_cast<unsigned char>(195 * alpha) });

                const float maxBandH = 384.0f;
                const float bandH = std::max(4.0f, maxBandH * openAmt);
                const float bandY = (static_cast<float>(screenH) - bandH) * 0.5f - 8.0f;

                // Outer glowing aura bars above & below the cut-in band
                DrawRectangle(0, static_cast<int>(bandY - 14), screenW, 14, { accent.r, accent.g, accent.b, static_cast<unsigned char>(70 * alpha) });
                DrawRectangle(0, static_cast<int>(bandY + bandH), screenW, 14, { accent.r, accent.g, accent.b, static_cast<unsigned char>(70 * alpha) });

                // Official 1536x512 artwork rendered with scissor-clipped height + subtle Ken Burns zoom!
                Texture2D& ct = cutinTex[isIbuki ? 0 : 1];
                if (ct.id > 0)
                {
                    BeginScissorMode(0, static_cast<int>(bandY), screenW, static_cast<int>(bandH));
                    DrawRectangle(0, static_cast<int>(bandY), screenW, static_cast<int>(bandH), { 8, 8, 12, 255 });

                    // Fit 3:1 image across 1280px with crisp 1.00 -> 1.07 slow zoom
                    float zoom = 1.01f + 0.065f * k;
                    float drawW = static_cast<float>(screenW) * zoom;
                    float drawH = drawW * (static_cast<float>(ct.height) / static_cast<float>(ct.width));
                    float drawX = (static_cast<float>(screenW) - drawW) * 0.5f + slideX;
                    float drawY = (static_cast<float>(screenH) - drawH) * 0.5f - 8.0f;
                    Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(ct.width), static_cast<float>(ct.height) };
                    Rectangle dstRec = { drawX, drawY, drawW, drawH };
                    DrawTexturePro(ct, srcRec, dstRec, { 0.0f, 0.0f }, 0.0f, { 255, 255, 255, static_cast<unsigned char>(255 * alpha) });

                    // High-speed anime action streaks rushing across the top & bottom of the cut-in!
                    for (int s = 0; s < 14; ++s)
                    {
                        float phase = std::fmod(k * (3.6f + (s % 4) * 0.9f) + s * 0.23f, 1.0f);
                        float sx = static_cast<float>(screenW) * (1.25f - phase * 1.85f);
                        float sw = 180.0f + (s % 3) * 140.0f;
                        float sy = (s % 2 == 0)
                            ? (bandY + 8.0f + (s * 17) % 44)
                            : (bandY + bandH - 14.0f - (s * 19) % 44);
                        float sh = (s % 3 == 0) ? 4.0f : 2.0f;
                        Color sc = (s % 3 == 0) ? Color{ 255, 255, 255, static_cast<unsigned char>(190 * alpha) }
                                                : Color{ accent.r, accent.g, accent.b, static_cast<unsigned char>(165 * alpha) };
                        DrawRectangle(static_cast<int>(sx), static_cast<int>(sy), static_cast<int>(sw), static_cast<int>(sh), sc);
                    }

                    // Crisp entry impact flash bloom right inside the band
                    if (k < 0.24f)
                    {
                        float fa = (1.0f - k / 0.24f) * 0.55f;
                        DrawRectangle(0, static_cast<int>(bandY), screenW, static_cast<int>(bandH),
                            { accentSoft.r, accentSoft.g, accentSoft.b, static_cast<unsigned char>(fa * 255.0f) });
                    }
                    EndScissorMode();
                }

                // Razor-sharp double framing lines (white core + crimson/azure glow)
                DrawRectangle(0, static_cast<int>(bandY - 4), screenW, 4, { accent.r, accent.g, accent.b, static_cast<unsigned char>(240 * alpha) });
                DrawRectangle(0, static_cast<int>(bandY - 1), screenW, 2, { 255, 255, 255, static_cast<unsigned char>(245 * alpha) });
                DrawRectangle(0, static_cast<int>(bandY + bandH), screenW, 4, { accent.r, accent.g, accent.b, static_cast<unsigned char>(240 * alpha) });
                DrawRectangle(0, static_cast<int>(bandY + bandH - 1), screenW, 2, { 255, 255, 255, static_cast<unsigned char>(245 * alpha) });

                // Delayed dramatic typography slam-in along bottom edge of cut-in
                if (k >= 0.12f && k <= 0.90f)
                {
                    float tu = std::clamp((k - 0.12f) / 0.14f, 0.0f, 1.0f);
                    float te = 1.0f - std::pow(1.0f - tu, 3.0f);
                    int tx = 48 - static_cast<int>((1.0f - te) * 180.0f);
                    int ty = static_cast<int>(bandY + bandH) - 78;
                    const char* subTag = isIbuki ? "MYSTIC ARTE  //  001 IBUKI" : "MYSTIC ARTE  //  002 HILDE";
                    const char* mainTitle = isIbuki ? "CRIMSON ECLIPSE" : "AZURE JUDGEMENT";
                    DrawRectangle(tx - 16, ty - 8, 490, 74, { 6, 8, 14, static_cast<unsigned char>(205 * alpha * te) });
                    DrawRectangle(tx - 16, ty - 8, 6, 74, { accent.r, accent.g, accent.b, static_cast<unsigned char>(255 * alpha * te) });
                    DrawText(subTag, tx + 2, ty + 2, 15, { accentSoft.r, accentSoft.g, accentSoft.b, static_cast<unsigned char>(245 * alpha * te) });
                    DrawText(mainTitle, tx + 3, ty + 23, 36, { 10, 6, 14, static_cast<unsigned char>(240 * alpha * te) });
                    DrawText(mainTitle, tx, ty + 20, 36, { 255, 250, 245, static_cast<unsigned char>(255 * alpha * te) });
                }
            }

            // 4. Tales-style Arte Name Banner (hidden during full-band cut-in so typography never doubles up!)
            if (lab.arteBannerTimer > 0.0f && !lab.cutinActive)
            {
                float a = std::clamp(lab.arteBannerTimer * 2.5f, 0.0f, 1.0f);
                int by = screenH - 134;
                DrawRectangle(screenW / 2 - 330, by, 660, 54, { 10, 12, 20, static_cast<unsigned char>(225 * a) });
                DrawRectangle(screenW / 2 - 330, by, 6, 54, { lab.arteBannerCol.r, lab.arteBannerCol.g, lab.arteBannerCol.b, static_cast<unsigned char>(255 * a) });
                int tw = MeasureText(lab.arteBannerTitle.c_str(), 22);
                DrawText(lab.arteBannerTitle.c_str(), screenW / 2 - tw / 2, by + 6, 22,
                    { 255, 248, 240, static_cast<unsigned char>(255 * a) });
                int sw = MeasureText(lab.arteBannerSub.c_str(), 13);
                DrawText(lab.arteBannerSub.c_str(), screenW / 2 - sw / 2, by + 33, 13,
                    { lab.arteBannerCol.r, lab.arteBannerCol.g, lab.arteBannerCol.b, static_cast<unsigned char>(240 * a) });
            }

            // 5. Tales-style Combo Counter (Top-Right!)
            if (lab.comboHits > 0)
            {
                int bx = screenW - 280;
                int by = (lab.letterboxAmt > 0.3f) ? 88 : 22;
                DrawRectangle(bx, by, 260, 84, { 10, 14, 24, 215 });
                DrawRectangle(bx, by, 5, 84, (lab.player.heroIdx == 0) ? Color{ 255, 68, 102, 255 } : Color{ 78, 224, 255, 255 });
                int hSz = static_cast<int>(36 * lab.comboPopScale);
                DrawText(TextFormat("%d", lab.comboHits), bx + 18, by + 8, hSz, { 255, 226, 98, 255 });
                DrawText("HITS!", bx + 18 + MeasureText(TextFormat("%d", lab.comboHits), hSz) + 8, by + 22, 18, RAYWHITE);
                DrawText(TextFormat("TOTAL  %d DMG", lab.comboDamage), bx + 18, by + 56, 16, { 165, 232, 205, 255 });
            }

            // 6. Top-Left Action Feel Lab Controls & F1-F4 Toggle Badges (auto-hidden during cut-in for pure cinema!)
            if (showHelp && !lab.cutinActive)
            {
                int ty = (lab.letterboxAmt > 0.3f) ? 84 : 12;
                DrawRectangle(12, ty, 780, 108, { 10, 14, 22, 218 });
                DrawText(TextFormat("ACTION FEEL LAB | Hero [Tab]: %s | FPS: %d | TimeScale: %.2fx%s",
                    lab.player.heroIdx == 0 ? "IBUKI (Crimson Oni)" : "HILDE (Former Hero)",
                    GetFPS(), lab.timeScale, (lab.hitstopTimer > 0.0f && lab.feel.hitstop) ? " [HITSTOP!]" : ""),
                    22, ty + 10, 16, RAYWHITE);
                DrawText("L-Click / J: 3-Hit Combo | R-Click / K: Iai Dash (Delayed Boom!) | L: Spear Launch | Space: MYSTIC ARTE",
                    22, ty + 36, 13, { 255, 212, 138, 255 });
                DrawText("WASD: Move | Shift: Dodge Step | P: Camera Mode | R: Reset Enemies | F12: Screenshot",
                    22, ty + 56, 13, LIGHTGRAY);

                auto drawBadge = [&](int x, const char* txt, bool on) {
                    DrawRectangle(x, ty + 78, 182, 22, on ? Color{ 34, 92, 68, 235 } : Color{ 84, 34, 42, 235 });
                    DrawText(txt, x + 8, ty + 82, 13, on ? Color{ 190, 255, 220, 255 } : Color{ 255, 175, 185, 255 });
                };
                drawBadge(22,  TextFormat("F1 Hitstop: %s", lab.feel.hitstop ? "ON" : "OFF"), lab.feel.hitstop);
                drawBadge(210, TextFormat("F2 CamFX:   %s", lab.feel.cameraFx ? "ON" : "OFF"), lab.feel.cameraFx);
                drawBadge(398, TextFormat("F3 Slow-Mo: %s", lab.feel.slowMoTiming ? "ON" : "OFF"), lab.feel.slowMoTiming);
                drawBadge(586, TextFormat("F4 Ghost/Fl:%s", lab.feel.afterimageFlash ? "ON" : "OFF"), lab.feel.afterimageFlash);
            }
        };

        auto buildActionCamera = [&](int camStyle, float baseYaw, float basePitch, float baseOrtho) -> Camera3D {
            Vector3 desiredFocus = { lab.player.pos.x * 0.55f, 0.85f, lab.player.pos.z * 0.55f - 0.3f };
            Vector3 focus = Vector3Lerp(desiredFocus, lab.camFocusOverride, lab.camFocusBlend);
            focus = Vector3Add(focus, lab.GetCameraShakeOffset());

            if (camStyle == 0)
            {
                // Tales-of-inspired dynamic perspective action camera!
                float dist = std::clamp(8.8f + lab.camZoomBias, 3.8f, 13.5f);
                float yaw = (baseYaw + lab.camYawOffset) * DEG2RAD;
                float pitch = std::clamp(basePitch + lab.camPitchOffset, 10.0f, 52.0f) * DEG2RAD;
                Camera3D cam{};
                cam.target = focus;
                cam.position = {
                    focus.x + std::sin(yaw) * std::cos(pitch) * dist,
                    focus.y + std::sin(pitch) * dist,
                    focus.z + std::cos(yaw) * std::cos(pitch) * dist
                };
                cam.up = { 0.0f, 1.0f, 0.0f };
                cam.fovy = 38.0f;
                cam.projection = CAMERA_PERSPECTIVE;
                return cam;
            }
            return MakeQuarterViewCamera(focus, std::clamp(baseOrtho + lab.camZoomBias * 0.85f, 3.6f, 16.0f),
                baseYaw + lab.camYawOffset, std::clamp(basePitch + lab.camPitchOffset, 14.0f, 68.0f));
        };

        if (!outPngArg.empty())
        {
            // Headless showcase verification capture for --action-shot 1..6 (5=Ibuki Cut-In, 6=Hilde Cut-In!)
            int shotId = std::clamp(actionShotArg > 0 ? actionShotArg : 1, 1, 6);
            lab.SimulateShowcasePreset(shotId);
            // Step VFX to peak visual frame alongside combat state!
            if (vfxCtrl.active)
            {
                for (int k = 0; k < 20; ++k) vfxCtrl.Step(1.0f / 60.0f, activeVfxOrigin, activeVfxYaw);
            }
            shaders.SetLighting(true);
            shaders.SetCelShading(true);
            shaders.SetCaveMood(lab.darkBackdropAmt > 0.25f);
            if (vfxCtrl.active)
            {
                shaders.SetPointLights(vfxCtrl.lightPos0, vfxCtrl.lightCol0, vfxCtrl.lightPow0,
                                       vfxCtrl.lightPos1, vfxCtrl.lightCol1, vfxCtrl.lightPow1);
            }
            else
            {
                shaders.SetPointLights({ lab.player.pos.x, 1.8f, lab.player.pos.z }, { 1.0f, 0.72f, 0.42f }, 1.6f,
                                       { 0.0f, 2.2f, -1.0f }, { 0.42f, 0.78f, 1.0f }, 1.2f);
            }

            renderActionShadow();
            Camera3D cam = buildActionCamera(0, 26.0f, 22.0f, 9.5f);
            RenderTexture2D capRt = LoadRenderTexture(screenW, screenH);
            fs::create_directories(fs::path(outPngArg).parent_path());

            BeginTextureMode(capRt);
            ClearBackground(lab.darkBackdropAmt > 0.25f ? Color{ 8, 9, 16, 255 } : Color{ 20, 24, 36, 255 });
            rlSetClipPlanes(0.10f, 160.0f);
            shaders.SetShadowEnabled(true);
            shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);
            BeginMode3D(cam);
            drawArenaStatic(shaders.instancedStatic, false);
            DrawFlatRing3D(lab.player.pos.x, 0.02f, lab.player.pos.z, 0.42f, 0.49f, { 110, 224, 255, 220 });
            drawHeroAndEnemies(false);
            if (vfxCtrl.active) vfxCtrl.Draw(shaders.instancedStatic, shaders.instStatEnableLightingLoc, true, cam);
            sparkRend.Draw(lab.sparks, shaders.instancedStatic, shaders.instStatEnableLightingLoc, true);
            EndMode3D();
            rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
            rlActiveTextureSlot(1); rlDisableTexture(); rlActiveTextureSlot(0);
            shaders.SetShadowEnabled(false);
            drawCombatHudOverlay(cam, true);
            EndTextureMode();

            WaitGpuFinish();
            Image img = LoadImageFromTexture(capRt.texture);
            ImageFlipVertical(&img);
            ExportImage(img, outPngArg.c_str());
            UnloadImage(img);
            UnloadRenderTexture(capRt);
            std::cout << "[CAPTURE] Saved " << outPngArg << " (hits=" << lab.comboHits << ", dmg=" << lab.comboDamage << ")\n";
        }
        else
        {
            // Interactive Tales-of / Action RPG Feel Lab!
            int camStyle = 0; // 0=Dynamic Tales Perspective, 1=Quarter Ortho
            float camYaw = 24.0f;
            float camPitch = 23.0f;
            float camOrtho = 9.5f;
            shaders.SetLighting(true);
            shaders.SetCelShading(true);

            while (!WindowShouldClose())
            {
                float realDt = std::min(GetFrameTime(), 0.05f);

                // Feel toggles F1..F4 for instant A/B comparison!
                if (IsKeyPressed(KEY_F1)) lab.feel.hitstop = !lab.feel.hitstop;
                if (IsKeyPressed(KEY_F2)) lab.feel.cameraFx = !lab.feel.cameraFx;
                if (IsKeyPressed(KEY_F3)) lab.feel.slowMoTiming = !lab.feel.slowMoTiming;
                if (IsKeyPressed(KEY_F4)) lab.feel.afterimageFlash = !lab.feel.afterimageFlash;
                if (IsKeyPressed(KEY_P))  camStyle = (camStyle + 1) % 2;
                if (IsKeyPressed(KEY_TAB)) lab.player.heroIdx = (lab.player.heroIdx + 1) % 2;
                if (IsKeyPressed(KEY_R))  { lab.ResetArena(); vfxCtrl.Stop(); }
                if (IsKeyPressed(KEY_F12)) TakeScreenshot("action_lab_shot.png");

                if (IsKeyDown(KEY_Q)) camYaw -= 75.0f * realDt;
                if (IsKeyDown(KEY_E)) camYaw += 75.0f * realDt;
                float wheel = GetMouseWheelMove();
                if (std::fabs(wheel) > 0.001f) camOrtho = std::clamp(camOrtho * (1.0f - wheel * 0.1f), 4.5f, 16.0f);

                // Camera-relative WASD movement
                float inF = (IsKeyDown(KEY_W) || IsKeyDown(KEY_UP) ? 1.0f : 0.0f) - (IsKeyDown(KEY_S) || IsKeyDown(KEY_DOWN) ? 1.0f : 0.0f);
                float inR = (IsKeyDown(KEY_D) || IsKeyDown(KEY_RIGHT) ? 1.0f : 0.0f) - (IsKeyDown(KEY_A) || IsKeyDown(KEY_LEFT) ? 1.0f : 0.0f);
                float cyr = camYaw * DEG2RAD;
                Vector3 fwdC = { -std::sin(cyr), 0.0f, -std::cos(cyr) };
                Vector3 rightC = { std::cos(cyr), 0.0f, -std::sin(cyr) };
                Vector3 moveDir = Vector3Add(Vector3Scale(fwdC, inF), Vector3Scale(rightC, inR));

                // Action inputs (Mouse + Keyboard both supported!)
                if (IsMouseButtonPressed(MOUSE_BUTTON_LEFT) || IsKeyPressed(KEY_J) || IsKeyPressed(KEY_Z)) lab.RequestComboAttack();
                if (IsMouseButtonPressed(MOUSE_BUTTON_RIGHT) || IsKeyPressed(KEY_K) || IsKeyPressed(KEY_X)) lab.RequestIaiDash();
                if (IsKeyPressed(KEY_L) || IsKeyPressed(KEY_C)) lab.RequestSpearWave();
                if (IsKeyPressed(KEY_SPACE) || IsKeyPressed(KEY_U)) lab.RequestMysticArte();
                if (IsKeyPressed(KEY_LEFT_SHIFT) || IsKeyPressed(KEY_RIGHT_SHIFT)) lab.RequestDodge(moveDir);

                lab.Step(realDt, moveDir);

                // Step active VFX synchronized with combat timescale & hitstop!
                if (vfxCtrl.active)
                {
                    float vfxDt = (lab.feel.hitstop && lab.hitstopTimer > 0.0f) ? (realDt * 0.08f) : (realDt * (lab.feel.slowMoTiming ? lab.timeScale : 1.0f));
                    vfxCtrl.Step(vfxDt, activeVfxOrigin, activeVfxYaw);
                    shaders.SetPointLights(vfxCtrl.lightPos0, vfxCtrl.lightCol0, vfxCtrl.lightPow0,
                                           vfxCtrl.lightPos1, vfxCtrl.lightCol1, vfxCtrl.lightPow1);
                }
                else
                {
                    shaders.SetPointLights(
                        { lab.player.pos.x, 1.8f, lab.player.pos.z }, { 1.0f, 0.72f, 0.42f }, 1.65f,
                        { 0.0f, 2.2f, -1.0f }, { 0.42f, 0.78f, 1.0f }, 1.15f);
                }

                shaders.SetCaveMood(lab.darkBackdropAmt > 0.25f);
                renderActionShadow();
                Camera3D cam = buildActionCamera(camStyle, camYaw, camPitch, camOrtho);

                BeginDrawing();
                Color bgCol = (lab.darkBackdropAmt > 0.25f) ? Color{ 7, 8, 14, 255 } : Color{ 20, 24, 36, 255 };
                ClearBackground(bgCol);
                rlSetClipPlanes(camStyle == 0 ? 0.10f : static_cast<float>(RL_CULL_DISTANCE_NEAR),
                                camStyle == 0 ? 160.0f : static_cast<float>(RL_CULL_DISTANCE_FAR));
                shaders.SetShadowEnabled(true);
                shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);

                BeginMode3D(cam);
                drawArenaStatic(shaders.instancedStatic, false);
                DrawFlatRing3D(lab.player.pos.x, 0.02f, lab.player.pos.z, 0.42f, 0.49f,
                    lab.player.heroIdx == 0 ? Color{ 255, 86, 118, 220 } : Color{ 96, 224, 255, 220 });
                drawHeroAndEnemies(false);
                if (vfxCtrl.active) vfxCtrl.Draw(shaders.instancedStatic, shaders.instStatEnableLightingLoc, true, cam);
                sparkRend.Draw(lab.sparks, shaders.instancedStatic, shaders.instStatEnableLightingLoc, true);
                EndMode3D();

                rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
                rlActiveTextureSlot(1); rlDisableTexture(); rlActiveTextureSlot(0);
                shaders.SetShadowEnabled(false);

                drawCombatHudOverlay(cam, true);
                EndDrawing();
            }
            shaders.SetCaveMood(false);
            shaders.ClearPointLights();
        }

        sparkRend.Unload();
        vfxCtrl.Unload();
        shadowMap.Unload();
        if (whiteTex.id > 0) UnloadTexture(whiteTex);
        for (int i = 0; i < 2; ++i) if (cutinTex[i].id > 0) UnloadTexture(cutinTex[i]);
        floorBuf.Unload(); brazierBuf.Unload(); archBuf.Unload();
        ibukiA.Unload(); hildeA.Unload();
        for (int ei = 0; ei < ENEMY_KIND_COUNT; ++ei) enemyAssets[ei].Unload();
        floorA.Unload(); brazierA.Unload(); archA.Unload();
        UnloadGlobalRenderCaches();
        shaders.Unload();
        CloseWindow();
        return 0;
    }

    if (charCreatorMode)
    {
        using namespace char_creator;

        auto loadPartList = [&](const std::vector<NamedPart>& catalog) -> std::vector<LoadedAsset> {
            std::vector<LoadedAsset> list(catalog.size());
            for (size_t i = 0; i < catalog.size(); ++i)
            {
                if (catalog[i].relPath.empty()) continue;
                fs::path p = repoRoot / catalog[i].relPath;
                if (!list[i].Load(catalog[i].id, catalog[i].label, p.string(), 1.0f))
                {
                    std::cerr << "[ERROR] Failed to load modular part: " << p.string() << "\n";
                }
                list[i].baseTransform = MatrixIdentity();
            }
            return list;
        };

        auto tLoad0 = std::chrono::steady_clock::now();
        std::vector<LoadedAsset> bodyAssets    = loadPartList(BodyCatalog());
        std::vector<LoadedAsset> hairAssets    = loadPartList(HairCatalog());
        std::vector<LoadedAsset> headAccAssets = loadPartList(HeadAccCatalog());
        std::vector<LoadedAsset> backAssets    = loadPartList(BackCatalog());
        std::vector<LoadedAsset> wpnRAssets    = loadPartList(WeaponRCatalog());
        std::vector<LoadedAsset> offLAssets    = loadPartList(OffhandLCatalog());

        struct BodySockets
        {
            int head = -1, spine = -1, handR = -1, handL = -1;
        };
        std::vector<BodySockets> sockets(bodyAssets.size());
        for (size_t i = 0; i < bodyAssets.size(); ++i)
        {
            if (!bodyAssets[i].loaded) continue;
            sockets[i].head  = FindBoneIndex(bodyAssets[i].model, "Head");
            sockets[i].spine = FindBoneIndex(bodyAssets[i].model, "Spine");
            sockets[i].handR = FindBoneIndex(bodyAssets[i].model, "Hand_R");
            sockets[i].handL = FindBoneIndex(bodyAssets[i].model, "Hand_L");
        }
        auto tLoad1 = std::chrono::steady_clock::now();
        std::cout << "[CHAR CREATOR] Loaded 36 modular parts in "
                  << std::fixed << std::setprecision(1)
                  << std::chrono::duration<double, std::milli>(tLoad1 - tLoad0).count() << " ms\n";

        // Dynamic 256x1 NEAREST palette texture updated in < 0.01ms whenever any color swatch changes!
        Color palPixels[256]{};
        Image palImg = GenImageColor(256, 1, BLANK);
        Texture2D dynPalTex = LoadTextureFromImage(palImg);
        UnloadImage(palImg);
        SetTextureFilter(dynPalTex, TEXTURE_FILTER_POINT);
        SetTextureWrap(dynPalTex, TEXTURE_WRAP_CLAMP);

        CreatorBuild build = JobPresets()[std::clamp(creatorPresetArg, 0, static_cast<int>(JobPresets().size()) - 1)].build;
        int activePreset = std::clamp(creatorPresetArg, 0, static_cast<int>(JobPresets().size()) - 1);
        int curVfxKind = JobPresets()[activePreset].vfxKind;
        bool paletteDirty = true;
        auto refreshPalette = [&]() {
            FillDynamicPalette(build, palPixels);
            UpdateTexture(dynPalTex, palPixels);
            paletteDirty = false;
        };
        refreshPalette();

        ShadowMapTarget shadowMap;
        shadowMap.Load(2048);
        SceneVfxController studioVfx;
        studioVfx.Init();

        shaders.SetLighting(true);
        shaders.SetCelShading(true);
        shaders.SetCaveMood(false);

        auto drawModularRig = [&](const CreatorBuild& b, const Matrix& world, int animMode, float animTimeSec, float fixedFrac, bool shadowOnly) {
            if (b.body < 0 || b.body >= static_cast<int>(bodyAssets.size()) || !bodyAssets[b.body].loaded) return;
            LoadedAsset& body = bodyAssets[b.body];
            const BodySockets& sk = sockets[b.body];

            int clipIdx = 0;
            if (animMode == 1) clipIdx = 1; // Walk
            else if (animMode == 2) clipIdx = ResolveCombatClip(b);
            clipIdx = std::clamp(clipIdx, 0, std::max(0, body.animCount - 1));

            int fr = 0;
            if (body.animCount > 0)
            {
                int fc = std::max(1, body.anims[clipIdx].frameCount);
                fr = (fixedFrac >= 0.0f)
                    ? std::clamp(static_cast<int>(std::round(fixedFrac * (fc - 1))), 0, fc - 1)
                    : (static_cast<int>(animTimeSec * 24.0f) % fc);
                UpdateModelAnimationBones(body.model, body.anims[clipIdx], fr);
            }

            if (shadowOnly) DrawAssetShadowSingle(body, shaders, world, true);
            else DrawAssetSinglePalette(body, shaders, world, true, dynPalTex);

            auto drawAttached = [&](LoadedAsset& part, int boneIdx) {
                if (!part.loaded || boneIdx < 0 || body.animCount <= 0) return;
                Matrix bm = BonePoseMatrix(body.anims[clipIdx].framePoses[fr][boneIdx]);
                Matrix pw = MatrixMultiply(bm, world);
                if (shadowOnly) DrawAssetShadowSingle(part, shaders, pw, false);
                else DrawAssetSinglePalette(part, shaders, pw, false, dynPalTex);
            };

            drawAttached(hairAssets[b.hair], sk.head);
            drawAttached(headAccAssets[b.headAcc], sk.head);
            drawAttached(backAssets[b.back], sk.spine);
            drawAttached(wpnRAssets[b.weaponR], sk.handR);
            drawAttached(offLAssets[b.offhandL], sk.handL);
        };

        auto renderStudioShadow = [&](const CreatorBuild& b, int animMode, float animTimeSec, float fixedFrac, float charYawDeg) {
            if (!shadowMap.target.loaded) return;
            Matrix charWorld = MatrixRotateY(charYawDeg * DEG2RAD);
            rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
            Camera3D lcam = shadowMap.BuildLightCamera({ 0.0f, 0.7f, 0.0f }, shaders.lightDirUnit, 7.5f);
            BeginTextureMode(shadowMap.target.rt);
            rlClearScreenBuffers();
            rlColorMask(false, false, false, false);
            BeginMode3D(lcam);
            shadowMap.lightVP = MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection());
            drawModularRig(b, charWorld, animMode, animTimeSec, fixedFrac, true);
            EndMode3D();
            rlDrawRenderBatchActive();
            rlColorMask(true, true, true, true);
            EndTextureMode();
        };

        auto drawStudioStage3D = [&](const Camera3D& cam, const CreatorBuild& b, int animMode, float animTimeSec, float fixedFrac, float charYawDeg, bool drawVfxNow) {
            Matrix charWorld = MatrixRotateY(charYawDeg * DEG2RAD);
            if (shadowMap.target.loaded)
            {
                shaders.SetShadowEnabled(true);
                shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);
            }

            BeginMode3D(cam);
            DrawQuarterGroundLit(shaders, 6.0f, 1.0f);
            DrawFlatRing3D(0.0f, 0.015f, 0.0f, 0.56f, 0.64f, { 110, 215, 255, 200 });
            DrawFlatRing3D(0.0f, 0.016f, 0.0f, 0.72f, 0.75f, { 248, 204, 108, 165 });
            drawModularRig(b, charWorld, animMode, animTimeSec, fixedFrac, false);
            if (drawVfxNow && studioVfx.active)
            {
                studioVfx.Draw(shaders.instancedStatic, shaders.instStatEnableLightingLoc, true, cam);
            }
            EndMode3D();

            if (shadowMap.target.loaded)
            {
                rlActiveTextureSlot(1);
                rlDisableTexture();
                rlActiveTextureSlot(0);
            }
            shaders.SetShadowEnabled(false);
        };

        if (!outPngArg.empty())
        {
            // Headless high-res verification capture: either single preset (--creator-preset N) or all 6 presets lineup (--creator-preset -1)
            RenderTexture2D capRt = LoadRenderTexture(screenW, screenH);
            fs::create_directories(fs::path(outPngArg).parent_path());

            if (creatorPresetArg < 0)
            {
                // Render all 6 job presets side-by-side in one showcase render!
                const auto& presets = JobPresets();
                Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.80f, 0.0f }, 5.6f, lineupCamYaw, 22.0f);
                shaders.ClearPointLights();
                BeginTextureMode(capRt);
                ClearBackground({ 26, 32, 46, 255 });
                BeginMode3D(cam);
                DrawQuarterGroundLit(shaders, 10.0f, 1.0f);
                for (size_t pi = 0; pi < presets.size(); ++pi)
                {
                    FillDynamicPalette(presets[pi].build, palPixels);
                    UpdateTexture(dynPalTex, palPixels);
                    float x = (static_cast<float>(pi) - 2.5f) * 1.55f;
                    Matrix w = MatrixMultiply(MatrixRotateY(lineupModelYaw * DEG2RAD), MatrixTranslate(x, 0.0f, 0.0f));
                    DrawFlatRing3D(x, 0.015f, 0.0f, 0.44f, 0.50f, { 110, 215, 255, 190 });
                    drawModularRig(presets[pi].build, w, lineupClip, 0.0f, lineupAnimFrac, false);
                }
                EndMode3D();
                DrawRectangle(14, 14, 960, 62, { 12, 16, 26, 222 });
                DrawText("Modular 3H Character Creator - 6 Job Presets (Dynamic Palette + Bone-Attached Parts)", 24, 22, 19, RAYWHITE);
                DrawText("Left->Right: Holy Paladin | Crimson Oni | Archmage | Forest Ranger | Shadow Rogue | Seraph Valkyrie", 24, 48, 15, { 155, 228, 195, 255 });
                EndTextureMode();
            }
            else
            {
                Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.82f, 0.0f }, (lineupOrtho > 0.1f) ? lineupOrtho : 2.65f, lineupCamYaw, lineupCamPitch);
                bool hasVfx = !vfxModeArg.empty() && ParseSceneVfxKind(vfxModeArg) >= 0;
                if (hasVfx)
                {
                    studioVfx.SimulateToFraction({ 0.0f, 0.0f, 0.0f }, lineupModelYaw, cliVfxFrac, ParseSceneVfxKind(vfxModeArg));
                    shaders.SetPointLights(studioVfx.lightPos0, studioVfx.lightCol0, studioVfx.lightPow0,
                                           studioVfx.lightPos1, studioVfx.lightCol1, studioVfx.lightPow1);
                }
                // Pass 1: Shadow map MUST execute before BeginTextureMode(capRt)!
                renderStudioShadow(build, lineupClip, 0.0f, lineupAnimFrac, lineupModelYaw);

                BeginTextureMode(capRt);
                ClearBackground({ 26, 32, 46, 255 });
                drawStudioStage3D(cam, build, lineupClip, 0.0f, lineupAnimFrac, lineupModelYaw, hasVfx);
                DrawRectangle(14, 14, 820, 62, { 12, 16, 26, 222 });
                DrawText(TextFormat("Character Creator Preset: %s", JobPresets()[activePreset].name), 24, 22, 20, RAYWHITE);
                DrawText(TextFormat("Body: %s | Hair: %s | Head: %s | Back: %s | R: %s | L: %s",
                    BodyCatalog()[build.body].label.c_str(), HairCatalog()[build.hair].label.c_str(),
                    HeadAccCatalog()[build.headAcc].label.c_str(), BackCatalog()[build.back].label.c_str(),
                    WeaponRCatalog()[build.weaponR].label.c_str(), OffhandLCatalog()[build.offhandL].label.c_str()),
                    24, 48, 14, { 155, 228, 195, 255 });
                EndTextureMode();
                shaders.ClearPointLights();
            }

            WaitGpuFinish();
            Image img = LoadImageFromTexture(capRt.texture);
            ImageFlipVertical(&img);
            ExportImage(img, outPngArg.c_str());
            UnloadImage(img);
            UnloadRenderTexture(capRt);
            std::cout << "[CAPTURE] Saved " << outPngArg << "\n";
        }
        else
        {
            // Interactive Real-Time 3D Character Creator Studio!
            float camYaw = 24.0f;
            float camPitch = 18.0f;
            float camOrtho = 2.75f;
            float camTargetY = 0.82f;
            float charYaw = 0.0f;
            bool autoSpin = false;
            int animMode = 0; // 0=Idle, 1=Walk, 2=Combat
            float animT = 0.0f;
            float saveBannerT = 0.0f;
            std::mt19937 rng(20261207u);

            auto applyPreset = [&](int idx) {
                activePreset = std::clamp(idx, 0, static_cast<int>(JobPresets().size()) - 1);
                build = JobPresets()[activePreset].build;
                curVfxKind = JobPresets()[activePreset].vfxKind;
                paletteDirty = true;
            };

            auto randomizeBuild = [&]() {
                auto pick = [&](size_t n) { return static_cast<int>(rng() % n); };
                build.body     = pick(BodyCatalog().size());
                build.hair     = pick(HairCatalog().size());
                build.headAcc  = pick(HeadAccCatalog().size());
                build.back     = pick(BackCatalog().size());
                build.weaponR  = pick(WeaponRCatalog().size());
                build.offhandL = pick(OffhandLCatalog().size());
                build.hairCol  = pick(HairColors().size());
                build.eyeCol   = pick(EyeColors().size());
                build.skinCol  = pick(SkinColors().size());
                build.priCol   = pick(PrimaryColors().size());
                build.secCol   = pick(SecondaryColors().size());
                build.accCol   = pick(AccentColors().size());
                build.metCol   = pick(MetalColors().size());
                build.wpnCol   = pick(WeaponRareColors().size());
                activePreset = -1;
                paletteDirty = true;
            };

            auto uiButton = [&](Rectangle r, const char* txt, Color bg, Color hoverBg, Color txtCol, int fontSize = 14) -> bool {
                Vector2 mp = GetMousePosition();
                bool hov = CheckCollisionPointRec(mp, r);
                DrawRectangleRec(r, hov ? hoverBg : bg);
                DrawRectangleLinesEx(r, 1.0f, hov ? Color{ 165, 225, 255, 255 } : Color{ 68, 82, 108, 220 });
                int tw = MeasureText(txt, fontSize);
                DrawText(txt, static_cast<int>(r.x + (r.width - tw) * 0.5f), static_cast<int>(r.y + (r.height - fontSize) * 0.5f), fontSize, txtCol);
                return hov && IsMouseButtonPressed(MOUSE_BUTTON_LEFT);
            };

            while (!WindowShouldClose())
            {
                float dt = std::min(GetFrameTime(), 0.05f);
                animT += dt;
                if (saveBannerT > 0.0f) saveBannerT = std::max(0.0f, saveBannerT - dt);
                if (autoSpin) charYaw = std::fmod(charYaw + 36.0f * dt, 360.0f);

                // Keyboard shortcuts
                if (IsKeyPressed(KEY_R)) randomizeBuild();
                if (IsKeyPressed(KEY_T)) autoSpin = !autoSpin;
                if (IsKeyPressed(KEY_A)) animMode = (animMode + 1) % 3;
                if (IsKeyPressed(KEY_SPACE))
                {
                    animMode = 2;
                    studioVfx.Trigger(curVfxKind, false);
                }
                if (IsKeyPressed(KEY_ONE))   { animMode = 2; curVfxKind = SVFX_ONI_BURST_1X3; studioVfx.Trigger(curVfxKind, false); }
                if (IsKeyPressed(KEY_TWO))   { animMode = 2; curVfxKind = SVFX_ONI_BURST_3X3; studioVfx.Trigger(curVfxKind, false); }
                if (IsKeyPressed(KEY_THREE)) { animMode = 2; curVfxKind = SVFX_ONI_BURST_5X5; studioVfx.Trigger(curVfxKind, false); }
                if (IsKeyPressed(KEY_FOUR))  { animMode = 2; curVfxKind = SVFX_ONI_BURST_9X9; studioVfx.Trigger(curVfxKind, false); }
                if (IsKeyPressed(KEY_F12)) TakeScreenshot("char_creator_shot.png");

                // 3D viewport orbit & zoom (only when mouse is in center 3D stage area)
                Vector2 mp = GetMousePosition();
                bool inStage = (mp.x > 316.0f && mp.x < screenW - 316.0f);
                if (inStage)
                {
                    Vector2 md = GetMouseDelta();
                    if (IsMouseButtonDown(MOUSE_BUTTON_LEFT))
                    {
                        camYaw -= md.x * 0.45f;
                        camPitch = std::clamp(camPitch + md.y * 0.30f, -6.0f, 65.0f);
                    }
                    if (IsMouseButtonDown(MOUSE_BUTTON_RIGHT))
                    {
                        camTargetY = std::clamp(camTargetY + md.y * 0.004f, 0.35f, 1.35f);
                    }
                    float wheel = GetMouseWheelMove();
                    if (std::fabs(wheel) > 0.001f)
                    {
                        camOrtho = std::clamp(camOrtho * (1.0f - wheel * 0.1f), 1.15f, 9.5f);
                    }
                }
                if (IsKeyDown(KEY_Q)) camYaw -= 70.0f * dt;
                if (IsKeyDown(KEY_E)) camYaw += 70.0f * dt;

                if (paletteDirty) refreshPalette();

                if (studioVfx.active)
                {
                    studioVfx.Step(dt, { 0.0f, 0.0f, 0.0f }, charYaw);
                    shaders.SetPointLights(studioVfx.lightPos0, studioVfx.lightCol0, studioVfx.lightPow0,
                                           studioVfx.lightPos1, studioVfx.lightCol1, studioVfx.lightPow1);
                }
                else
                {
                    shaders.ClearPointLights();
                }

                Camera3D cam = MakeQuarterViewCamera({ 0.0f, camTargetY, 0.0f }, camOrtho, camYaw, camPitch);
                renderStudioShadow(build, animMode, animT, -1.0f, charYaw);

                BeginDrawing();
                ClearBackground({ 24, 30, 44, 255 });
                drawStudioStage3D(cam, build, animMode, animT, -1.0f, charYaw, true);

                // Top studio header (center area)
                DrawRectangle(324, 12, screenW - 648, 52, { 12, 16, 26, 215 });
                DrawRectangleLines(324, 12, screenW - 648, 52, { 64, 84, 118, 220 });
                DrawText("3D VOXEL CHARACTER CREATOR", 342, 20, 18, RAYWHITE);
                DrawText(TextFormat("FPS: %d | Drag: Rotate | Wheel: Zoom | R-Drag: Height | Space: VFX", GetFPS()), 342, 43, 13, { 155, 224, 195, 255 });

                // ==================== LEFT PANEL: MODULAR PARTS ====================
                DrawRectangle(8, 8, 308, screenH - 16, { 12, 16, 26, 232 });
                DrawRectangleLines(8, 8, 308, screenH - 16, { 64, 84, 118, 220 });
                DrawText("MODULAR PARTS", 22, 20, 17, { 248, 214, 112, 255 });
                DrawText("84,672 shapes x Dynamic Palette", 22, 42, 13, { 150, 178, 210, 255 });

                auto drawPartRow = [&](int rowIdx, const char* title, int& val, const std::vector<NamedPart>& cat) {
                    float y = 74.0f + rowIdx * 76.0f;
                    DrawText(TextFormat("%s  (%d/%d)", title, val + 1, static_cast<int>(cat.size())), 22, static_cast<int>(y), 14, { 188, 206, 232, 255 });
                    if (uiButton({ 22, y + 22, 36, 34 }, "<", { 34, 44, 64, 255 }, { 56, 76, 110, 255 }, RAYWHITE, 18))
                    {
                        val = (val + static_cast<int>(cat.size()) - 1) % static_cast<int>(cat.size());
                        activePreset = -1;
                    }
                    DrawRectangle(64, static_cast<int>(y + 22), 196, 34, { 22, 28, 42, 255 });
                    DrawRectangleLines(64, static_cast<int>(y + 22), 196, 34, { 54, 68, 94, 255 });
                    const char* lbl = cat[val].label.c_str();
                    int tw = MeasureText(lbl, 15);
                    DrawText(lbl, 64 + (196 - tw) / 2, static_cast<int>(y + 31), 15, RAYWHITE);
                    if (uiButton({ 266, y + 22, 36, 34 }, ">", { 34, 44, 64, 255 }, { 56, 76, 110, 255 }, RAYWHITE, 18))
                    {
                        val = (val + 1) % static_cast<int>(cat.size());
                        activePreset = -1;
                    }
                };

                drawPartRow(0, "BODY / JOB",    build.body,     BodyCatalog());
                drawPartRow(1, "HAIR STYLE",    build.hair,     HairCatalog());
                drawPartRow(2, "HEAD ACCESSORY",build.headAcc,  HeadAccCatalog());
                drawPartRow(3, "BACK / WINGS",  build.back,     BackCatalog());
                drawPartRow(4, "RIGHT WEAPON",  build.weaponR,  WeaponRCatalog());
                drawPartRow(5, "LEFT OFFHAND",  build.offhandL, OffhandLCatalog());

                if (uiButton({ 22, 548, 280, 42 }, "RANDOMIZE HERO  [R]", { 62, 46, 104, 255 }, { 92, 68, 152, 255 }, RAYWHITE, 15))
                {
                    randomizeBuild();
                }
                if (uiButton({ 22, 602, 280, 40 }, "SAVE BUILD (saved_build.txt)", { 34, 76, 62, 255 }, { 48, 112, 90, 255 }, RAYWHITE, 14))
                {
                    if (SaveBuildFile(repoRoot / "outputs" / "char_creator" / "saved_build.txt", build))
                    {
                        saveBannerT = 2.4f;
                    }
                }
                if (saveBannerT > 0.0f)
                {
                    DrawText("Saved -> outputs/char_creator/saved_build.txt!", 22, 650, 12, { 130, 245, 175, 255 });
                }
                else
                {
                    DrawText("Keys 1-4: Oni Spear 1x3..9x9 | F12: Shot", 22, 652, 12, { 145, 165, 195, 255 });
                }
                DrawText("All 36 parts Khronos 0/0 | Real-time Palette", 22, 676, 12, { 125, 145, 175, 255 });

                // ==================== RIGHT PANEL: PRESETS, COLORS & ACTIONS ====================
                float rx = static_cast<float>(screenW - 316);
                DrawRectangle(static_cast<int>(rx), 8, 308, screenH - 16, { 12, 16, 26, 232 });
                DrawRectangleLines(static_cast<int>(rx), 8, 308, screenH - 16, { 64, 84, 118, 220 });
                DrawText("JOB PRESETS", static_cast<int>(rx) + 14, 20, 16, { 248, 214, 112, 255 });

                const auto& presets = JobPresets();
                for (size_t i = 0; i < presets.size(); ++i)
                {
                    int col = static_cast<int>(i % 2);
                    int row = static_cast<int>(i / 2);
                    Rectangle br = { rx + 14 + col * 142, 44.0f + row * 34.0f, 136, 28 };
                    bool sel = (activePreset == static_cast<int>(i));
                    if (uiButton(br, presets[i].name,
                        sel ? Color{ 58, 96, 152, 255 } : Color{ 30, 38, 56, 255 },
                        { 72, 116, 180, 255 }, RAYWHITE, 13))
                    {
                        applyPreset(static_cast<int>(i));
                    }
                }

                DrawText("REAL-TIME PALETTE SWAP", static_cast<int>(rx) + 14, 158, 16, { 248, 214, 112, 255 });

                auto drawSwatchRow = [&](int rowIdx, const char* label, int& selIdx, const std::vector<Color>& swatches, const char* curName) {
                    float y = 184.0f + rowIdx * 48.0f;
                    DrawText(TextFormat("%s: %s", label, curName), static_cast<int>(rx) + 14, static_cast<int>(y), 13, { 188, 206, 232, 255 });
                    int n = static_cast<int>(swatches.size());
                    float sw = std::min(26.0f, 276.0f / std::max(1, n) - 3.0f);
                    for (int k = 0; k < n; ++k)
                    {
                        Rectangle sr = { rx + 14 + k * (sw + 3.0f), y + 18.0f, sw, 22.0f };
                        DrawRectangleRec(sr, swatches[k]);
                        bool hov = CheckCollisionPointRec(mp, sr);
                        if (k == selIdx) DrawRectangleLinesEx(sr, 2.5f, RAYWHITE);
                        else DrawRectangleLinesEx(sr, 1.0f, hov ? Color{ 170, 225, 255, 255 } : Color{ 20, 24, 34, 220 });
                        if (hov && IsMouseButtonPressed(MOUSE_BUTTON_LEFT))
                        {
                            selIdx = k;
                            paletteDirty = true;
                        }
                    }
                };

                {
                    std::vector<Color> sw;
                    sw.clear(); for (const auto& x : HairColors()) sw.push_back(x.c[2]);
                    drawSwatchRow(0, "Hair", build.hairCol, sw, HairColors()[build.hairCol].name);

                    sw.clear(); for (const auto& x : EyeColors()) sw.push_back(x.iris);
                    drawSwatchRow(1, "Eyes", build.eyeCol, sw, EyeColors()[build.eyeCol].name);

                    sw.clear(); for (const auto& x : SkinColors()) sw.push_back(x.c[1]);
                    drawSwatchRow(2, "Skin", build.skinCol, sw, SkinColors()[build.skinCol].name);

                    sw.clear(); for (const auto& x : PrimaryColors()) sw.push_back(x.c[2]);
                    drawSwatchRow(3, "Cloth", build.priCol, sw, PrimaryColors()[build.priCol].name);

                    sw.clear(); for (const auto& x : SecondaryColors()) sw.push_back(x.c[1]);
                    drawSwatchRow(4, "Under", build.secCol, sw, SecondaryColors()[build.secCol].name);

                    sw.clear(); for (const auto& x : AccentColors()) sw.push_back(x.c[1]);
                    drawSwatchRow(5, "Accent", build.accCol, sw, AccentColors()[build.accCol].name);

                    sw.clear(); for (const auto& x : MetalColors()) sw.push_back(x.c[1]);
                    drawSwatchRow(6, "Armor", build.metCol, sw, MetalColors()[build.metCol].name);

                    sw.clear(); for (const auto& x : WeaponRareColors()) sw.push_back(x.c[2]);
                    drawSwatchRow(7, "Weapon", build.wpnCol, sw, WeaponRareColors()[build.wpnCol].name);
                }

                // Bottom action buttons on right panel
                float ay = 576.0f;
                static const char* kAnimBtns[3] = { "Idle", "Walk", "Attack" };
                for (int a = 0; a < 3; ++a)
                {
                    Rectangle ar = { rx + 14 + a * 95, ay, 89, 32 };
                    bool sel = (animMode == a);
                    if (uiButton(ar, kAnimBtns[a],
                        sel ? Color{ 48, 108, 92, 255 } : Color{ 30, 38, 56, 255 },
                        { 64, 142, 120, 255 }, RAYWHITE, 14))
                    {
                        animMode = a;
                    }
                }
                if (uiButton({ rx + 14, ay + 40, 184, 38 }, "CAST SKILL VFX [Space]", { 138, 34, 54, 255 }, { 188, 48, 74, 255 }, RAYWHITE, 13))
                {
                    animMode = 2;
                    studioVfx.Trigger(curVfxKind, false);
                }
                if (uiButton({ rx + 204, ay + 40, 90, 38 }, autoSpin ? "Spin: ON" : "Spin: OFF",
                    autoSpin ? Color{ 56, 94, 146, 255 } : Color{ 34, 42, 60, 255 },
                    { 76, 122, 186, 255 }, RAYWHITE, 13))
                {
                    autoSpin = !autoSpin;
                }
                if (uiButton({ rx + 14, ay + 86, 280, 34 }, TextFormat("VFX: %s  (Click Next)", GetSceneVfxName(curVfxKind)),
                    { 30, 38, 56, 255 }, { 52, 66, 96, 255 }, { 255, 206, 148, 255 }, 12))
                {
                    curVfxKind = (curVfxKind + 1) % SVFX_COUNT;
                    animMode = 2;
                    studioVfx.Trigger(curVfxKind, false);
                }

                EndDrawing();
            }
            shaders.ClearPointLights();
        }

        studioVfx.Unload();
        shadowMap.Unload();
        if (dynPalTex.id > 0) UnloadTexture(dynPalTex);
        for (auto& a : bodyAssets) a.Unload();
        for (auto& a : hairAssets) a.Unload();
        for (auto& a : headAccAssets) a.Unload();
        for (auto& a : backAssets) a.Unload();
        for (auto& a : wpnRAssets) a.Unload();
        for (auto& a : offLAssets) a.Unload();
        UnloadGlobalRenderCaches();
        shaders.Unload();
        CloseWindow();
        return 0;
    }

    if (sceneMode)
    {
        struct SceneInst
        {
            std::string path;
            std::string envfxAsset;
            float x = 0.0f, y = 0.0f, z = 0.0f;
            float rotY = 0.0f;
            float scale = 1.0f;
            int outline = 0;
            int clip = 0;
            float animFrac = 0.0f;
            std::string role;            // シーン行の任意トークン role=<名前>（輪郭の役割の例外指定。未指定が普通）
            bool outlineTarget = false;  // 役割とフラグから決めた、targets 方式の輪郭の対象（読み込み後に決める）
        };

        auto loadStart = std::chrono::steady_clock::now();
        std::ifstream sf(sceneFileArg);
        if (!sf)
        {
            std::cerr << "[ERROR] Failed to open scene file: " << sceneFileArg << "\n";
            UnloadGlobalRenderCaches();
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
                std::string extension;
                while (iss >> extension)
                {
                    if (extension.rfind("envfx=", 0) == 0) { if (envOptions.enabled) si.envfxAsset = extension.substr(6); }
                    else if (extension.rfind("role=", 0) == 0) si.role = extension.substr(5);
                }
                if (si.scale <= 0.0f) si.scale = 1.0f;
                insts.push_back(si);
            }
        }

        std::unordered_map<std::string, LoadedAsset> cache;
        std::unordered_map<std::string, envfx::AssetSidecar> chestSidecars;
        std::unordered_map<std::string, envfx::AssetSidecar> waterEmitters;
        std::unordered_map<std::string, std::vector<envfx::Surface>> envVariants;
        const auto variantKey = [](const SceneInst& si) { return si.path + "\n" + si.envfxAsset; };
        envfx::ChestSystem chests;
        const bool evaluateChests = envOptions.enabled || !envOptions.chestScript.empty();
        const auto poseChest = +[](Model& model, const ModelAnimation& clip, float time) {
            PoseModelAtTime(model, clip, time);
        };
        bool sceneHasEnvfx = false;
        bool sceneUsesFlowNoise = false;
        bool sceneHasFoliage = false;
        bool sceneHasGrass = false;
        std::unordered_map<const envfx::Surface*, envfx::FoliageBuckets> foliageBuckets;
        const auto prepareSurfaces = [&](std::vector<envfx::Surface>& surfaces, LoadedAsset& asset) {
            const auto& model = asset.model;
            for (size_t i = 0; i < surfaces.size(); ++i)
            {
                auto& surface = surfaces[i];
                sceneHasGrass |= surface.kind == envfx::EnvFxMaterialClass::Grass;
                if (surface.kind == envfx::EnvFxMaterialClass::Foliage)
                {
                    if (!envfx::PrepareFoliage(model.meshes[i], surface.foliage))
                    {
                        std::cerr << "[ENVFX WARNING] invalid foliage TEXCOORD_1; using static material\n";
                        surface = {};
                    }
                    else
                    {
                        sceneHasFoliage = true;
                        sceneUsesFlowNoise = true;
                        if (i < asset.faceBuckets.size())
                        {
                            const auto crown = envfx::MakeFoliageBuckets(model.meshes[i], asset.faceBuckets[i], surface.foliage, false);
                            const auto leaves = envfx::MakeFoliageBuckets(model.meshes[i], asset.faceBuckets[i], surface.foliage, true);
                            if (crown.valid) asset.foliageIndexBuffers.push_back(crown.bufferId);
                            if (leaves.valid) asset.foliageIndexBuffers.push_back(leaves.bufferId);
                            foliageBuckets.emplace(&surface, envfx::FoliageBuckets{crown, leaves});
                        }
                        std::cout << "[ENVFX FOLIAGE] TEXCOORD_1 loaded | vertices="
                                  << model.meshes[i].vertexCount << " | clusters=" << surface.foliage.count << "\n";
                    }
                }
                const bool magma = surface.kind == envfx::EnvFxMaterialClass::Magma;
                const bool water = envfx::IsWater(surface.kind);
                sceneHasEnvfx |= surface.kind != envfx::EnvFxMaterialClass::Static;
                if (magma || water)
                {
                    sceneUsesFlowNoise = true;
                    surface.flatHorizontal = IsFlatHorizontalMesh(model.meshes[i]);
                }
            }
        };
        std::vector<std::string> pathOrder;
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
                    UnloadGlobalRenderCaches();
                    shaders.Unload();
                    CloseWindow();
                    return 1;
                }
                // Scene GLBs are already world-normalized (1.0m tiles, grounded characters)
                la.baseTransform = MatrixIdentity();
                const bool rigged = la.boneCount > 0 && la.animCount > 0;
                if (evaluateChests && rigged)
                {
                    auto sidecar = envfx::LoadAssetSidecar(p, repoRoot, la.model.meshCount,
                        p.stem().string().rfind("chest_", 0) == 0);
                    if (!sidecar.events.empty()) chestSidecars.emplace(si.path, std::move(sidecar));
                }
                else if (envOptions.enabled && !rigged)
                {
                    auto data = envfx::LoadAssetSidecar(p, repoRoot, la.model.meshCount, false);
                    la.envfxSurfaces = std::move(data.surfaces);
                    if (!data.events.empty()) waterEmitters.emplace(si.path + "\n", std::move(data));
                    prepareSurfaces(la.envfxSurfaces, la);
                }
                pathOrder.push_back(si.path);
                cache.emplace(si.path, std::move(la));
            }
            if (!si.envfxAsset.empty())
            {
                const auto key = variantKey(si);
                if (envVariants.find(key) == envVariants.end())
                {
                    auto& asset = cache.at(si.path);
                    const auto path = repoRoot / fs::path(si.path);
                    auto data = envfx::LoadAssetSidecar(path, repoRoot, asset.model.meshCount, true, si.envfxAsset);
                    prepareSurfaces(data.surfaces, asset);
                    envVariants.emplace(key, std::move(data.surfaces));
                    if (!data.events.empty()) waterEmitters.emplace(key, std::move(data));
                }
            }
        }

        if ((sceneUsesFlowNoise && !shaders.magmaNoise.Load()) || (sceneHasFoliage && !shaders.windSampler.Load()))
        {
            std::cerr << "[ERROR] Could not create shared envfx flow noise texture\n";
            for (auto& kv : cache) kv.second.Unload();
            UnloadGlobalRenderCaches();
            shaders.Unload();
            CloseWindow();
            return 1;
        }

        // Build persistent GPU-instanced static batches + rigged instance list (100% lossless!)
        // Heavy static meshes (>= 256 tris) with cardinal 90-deg rotations are grouped by (path, rotSlot)
        // so 6-direction voxel face culling can skip 50% of triangles BEFORE the vertex shader executes!
        struct StaticBatch
        {
            LoadedAsset* asset = nullptr;
            const std::vector<envfx::Surface>* surfaces = nullptr;
            bool uniformRotY = false;
            float batchRotYDeg = 0.0f;
            bool foliage = false;
            bool outlineTarget = false;  // targets 方式の輪郭の対象（役割とフラグで決めたもの。バッチ内は同じ値）
            bool vegetationPass = false; // パス別計測用。FX の ON/OFF に依らず、木・麦・低木の資産を植生として数える。
            int outline = 0;
            std::vector<float16> allPacked;
            std::vector<Vector3> centers;
            std::vector<float> radii;
            PersistentInstanceBuffer fullBuf;
            PersistentInstanceBuffer culledBuf;
            std::vector<float16> visibleScratch;
            std::vector<int> visibleIdx;   // visibleScratch の各スロットが allPacked の何番目か（風データを同じ順序で詰め直すために使う）
            // E5b-1: 風（W4）。メッシュ（= foliage の Surface）ごと。Surface の剛性・seed・密度に依存するのでメッシュ単位で持つ。
            struct MeshWind
            {
                envfx::InstanceWindSet set;
                std::vector<std::array<float, 4>> scratch;
                enum Role { Main = 0, Shadow = 1, Mask = 2 };
                std::array<InstanceAttribBuffer, 3> buffers;   // パスごとに別の VBO（1 フレームの中で同じ VBO を書き直さない）
            };
            std::vector<MeshWind> meshWind;
        };

        std::unordered_map<std::string, size_t> batchIdxMap;
        std::vector<StaticBatch> staticBatches;
        std::vector<SceneInst> riggedInsts;
        SceneWalkGrid walkGrid;
        long long totalTris = 0;
        float maxTreeScale = 1.0f;

        const auto sceneSurfaces = [&](const SceneInst& si, const LoadedAsset& asset) -> const std::vector<envfx::Surface>& {
            return si.envfxAsset.empty() ? asset.envfxSurfaces : envVariants.at(variantKey(si));
        };
        // 輪郭の対象（targets 方式）: アセットの役割（キャラクター・宝箱だけ輪郭あり）と outline フラグで決める。
        // 役割は既存の情報から得る: 宝箱の sidecar、EnvFX sidecar の material_class、骨付きか、任意の role= トークン。名前の部分一致は使わない。
        {
            std::unordered_set<std::string> warnedRoles;
            for (auto& si : insts)
            {
                const LoadedAsset& a = cache.at(si.path);
                outline::RoleHints hints;
                hints.explicitRole = si.role;
                hints.rigged = a.boneCount > 0 && a.animCount > 0;
                hints.chest = hints.rigged && chestSidecars.find(si.path) != chestSidecars.end();
                for (const auto& surface : sceneSurfaces(si, a))
                {
                    if (surface.kind == envfx::EnvFxMaterialClass::Foliage) hints.foliage = true;
                    else if (surface.kind != envfx::EnvFxMaterialClass::Static) hints.envMaterial = true;
                }
                bool badRole = false;
                const outline::Role role = outline::ResolveRole(hints, &badRole);
                if (badRole && warnedRoles.insert(si.role).second)
                    std::cerr << "[OUTLINE WARNING] unknown role=" << si.role << " (ignored)" << std::endl;
                si.outlineTarget = outline::ClassifyTarget(si.outline, role, hints.rigged) != outline::Kind::None;
            }
        }
        for (const auto& si : insts)
        {
            LoadedAsset& a = cache[si.path];
            totalTris += a.totalTriangles;
            bool isRigged = (a.boneCount > 0 && a.animCount > 0);
            walkGrid.RegisterInstance(si.path, si.x, si.y, si.z, isRigged);
            if (isRigged)
            {
                if (evaluateChests)
                {
                    const auto sidecar = chestSidecars.find(si.path);
                    if (sidecar != chestSidecars.end())
                    {
                        const auto initial = static_cast<envfx::ChestState>(std::clamp(si.clip, 0, 3));
                        const double time = std::clamp(si.animFrac, 0.0f, 1.0f) * envfx::ClipDurations[static_cast<size_t>(initial)];
                        if (chests.Add(si.path, a.model, a.anims, a.animCount, sidecar->second,
                            {si.x, si.y, si.z}, si.rotY, si.scale, si.outlineTarget, initial, time)) continue;
                    }
                }
                riggedInsts.push_back(si);
                continue;
            }
            if (const auto found = waterEmitters.find(variantKey(si)); found != waterEmitters.end())
                chests.AddSpray(found->second, si.path, {si.x, si.y, si.z}, si.rotY, si.scale, envOptions.sceneSeed);

            // Detect cardinal 90-degree Y rotation for heavy static voxel meshes
            bool uniformRot = false;
            float normRot = std::fmod(std::fmod(si.rotY, 360.0f) + 360.0f, 360.0f);
            int rotSlot = -1;
            if (a.totalTriangles >= 256)
            {
                int q = static_cast<int>(std::round(normRot / 90.0f)) % 4;
                float qDeg = q * 90.0f;
                float diff = std::fabs(normRot - qDeg);
                if (diff > 180.0f) diff = 360.0f - diff;
                if (diff < 0.1f)
                {
                    uniformRot = true;
                    rotSlot = q;
                }
            }

            std::string batchKey = uniformRot ? (si.path + "#R" + std::to_string(rotSlot)) : si.path;
            if (!si.envfxAsset.empty()) batchKey += "\n" + si.envfxAsset;
            const auto& surfaces = sceneSurfaces(si, a);
            float sway = 0.0f;
            for (const auto& surface : surfaces)
                if (surface.kind == envfx::EnvFxMaterialClass::Foliage)
                    sway = std::max(sway, surface.foliage.shape[1]);
            if (sway > 0.0f) maxTreeScale = std::max(maxTreeScale, si.scale);
            if (si.outline) batchKey += "#outline";
            if (si.outlineTarget) batchKey += "#target";
            auto it = batchIdxMap.find(batchKey);
            if (it == batchIdxMap.end())
            {
                size_t idx = staticBatches.size();
                batchIdxMap.emplace(batchKey, idx);
                StaticBatch sb;
                sb.asset = &a;
                sb.surfaces = &surfaces;
                sb.foliage = sway > 0.0f;
                sb.outlineTarget = si.outlineTarget;
                {
                    const std::string stem = fs::path(si.path).stem().string();
                    sb.vegetationPass = sb.foliage || stem.find("tree") != std::string::npos ||
                        stem.find("wheat") != std::string::npos || stem.find("bush") != std::string::npos;
                }
                sb.outline = si.outline != 0;
                sb.uniformRotY = uniformRot;
                sb.batchRotYDeg = uniformRot ? (rotSlot * 90.0f) : 0.0f;
                staticBatches.push_back(std::move(sb));
                it = batchIdxMap.find(batchKey);
            }
            StaticBatch& sb = staticBatches[it->second];
            Matrix sc = MatrixScale(si.scale, si.scale, si.scale);
            Matrix rot = MatrixRotateY(si.rotY * DEG2RAD);
            Matrix tr = MatrixTranslate(si.x, si.y, si.z);
            Matrix world = MatrixMultiply(MatrixMultiply(sc, rot), tr);
            Matrix full = MatrixMultiply(a.baseTransform, world);
            sb.allPacked.push_back(MatrixToFloatV(full));
            sb.centers.push_back(Vector3Transform(a.localCenter, full));
            sb.radii.push_back((a.boundingRadius + sway) * si.scale + 0.15f);
        }

        for (auto& sb : staticBatches)
        {
            sb.fullBuf.UploadFloat16(sb.allPacked, false);
            if (sb.foliage && (windImplMask & (1u << static_cast<int>(envfx::WindImpl::W4))))
            {
                sb.meshWind.resize(static_cast<size_t>(sb.asset->model.meshCount));
                for (size_t m = 0; m < sb.meshWind.size(); ++m)
                    if (m < sb.surfaces->size() && (*sb.surfaces)[m].kind == envfx::EnvFxMaterialClass::Foliage)
                        sb.meshWind[m].set.Resize(sb.allPacked.size());
            }
        }

        auto loadEnd = std::chrono::steady_clock::now();
        double loadMs = std::chrono::duration<double, std::milli>(loadEnd - loadStart).count();
        std::cout << "[SCENE LOAD] " << insts.size() << " instances (" << cache.size()
                  << " unique GLBs -> " << staticBatches.size() << " static batches + "
                  << riggedInsts.size() << " rigged) | " << totalTris << " tris | "
                  << std::fixed << std::setprecision(1) << loadMs << " ms\n";

        Vector3 target = hasCamTargetArg
            ? camTargetArg
            : Vector3{ 0.5f * (minPt.x + maxPt.x), 0.5f * (minPt.y + maxPt.y) + 0.35f, 0.5f * (minPt.z + maxPt.z) };
        float span = std::max({ 4.0f, maxPt.x - minPt.x + 2.0f, maxPt.z - minPt.z + 2.0f });
        float ortho = (lineupOrtho > 0.1f) ? lineupOrtho : (span * 0.72f);
        Camera3D cam = MakeQuarterViewCamera(target, ortho, lineupCamYaw, lineupCamPitch);

        shaders.SetLighting(true);
        shaders.SetCelShading(true);

        const float envQuality = envOptions.quality == "low" ? 0.0f : (envOptions.quality == "high" ? 2.0f : 1.0f);
        float windSpeed = envOptions.windSpeed;
        envfx::WeatherConfig weather;
        const bool weatherEnabled = envfx::LoadSceneWeather(sceneFileArg, cliEnvironmentPreset,
            envOptions.enabled, envOptions.windSpeed, envOptions.windYaw, weather);
        bool windInteractive = false;
        double windAnchorTime = 0, windAnchorPhase = 0;
        envfx::WeatherState weatherState{};
        envfx::WindFrame wind;
        bool weatherFrameActive = false;
        double weatherFrameTime = 0;
        const auto prepareWind = [&](const Camera3D& eye, double time, bool enabled = true) {
            weatherFrameActive = false;
            if (sceneHasFoliage || sceneHasGrass || weatherEnabled)
            {
                if (weatherEnabled) weatherState = envfx::ResolveWeatherWind(weather.timeline.At(time),
                    envOptions.windSpeedSpecified || windInteractive, windSpeed, envOptions.windYawSpecified, envOptions.windYaw);
                weatherFrameTime = time;
                weatherFrameActive = envfx::PrecipitationActive(weatherEnabled && !envOptions.weatherOff,
                    enabled && shaders.envfxLive, weatherState.rain, weatherState.snow);
                const float speed = weatherEnabled ? float(weatherState.windSpeed) : windSpeed;
                const float yaw = weatherEnabled ? float(weatherState.windYaw) : envOptions.windYaw;
                const double phase = !weatherEnabled ? 0.0 : windInteractive ? windAnchorPhase + (time - windAnchorTime) * (0.8 + 0.05 * speed)
                    : envOptions.windSpeedSpecified ? time * (0.8 + 0.05 * speed) : weather.timeline.WindTime(time);
                wind.Set(eye, float(std::max(1, GetRenderHeight())), time,
                    enabled && shaders.envfxLive ? speed : 0.0f, yaw, envQuality, weatherEnabled && enabled && shaders.envfxLive, phase);
                if (enabled && shaders.envfxLive && speed > 0.0f && shaders.windImpl == envfx::WindImpl::W4)
                    for (auto& sb : staticBatches)
                        if (sb.foliage)
                            for (auto& mw : sb.meshWind) mw.set.NewFrame();
            }
        };
        const auto activeFoliage = [&](const envfx::Surface* surface) {
            return surface && surface->kind == envfx::EnvFxMaterialClass::Foliage && wind.Active(surface->foliage, maxTreeScale);
        };
        const auto beginWind = [&](InstancedDrawPass& pass, const envfx::FoliageShader& shader) {
            pass.Begin(shader.shader);
            shaders.BindFlowNoise(shader.noise);
            shaders.windSampler.Bind();
            shader.Frame(wind);
        };
        const auto visibleBuckets = [&](const LoadedAsset& asset, size_t mesh, const envfx::Surface* moving) {
            if (moving)
            {
                const auto found = foliageBuckets.find(moving);
                if (found == foliageBuckets.end()) return static_cast<const VoxelFaceBuckets*>(nullptr);
                const auto& buckets = wind.Detailed(moving->foliage, maxTreeScale) ? found->second.leaves : found->second.crown;
                return buckets.valid ? &buckets : nullptr;
            }
            return mesh < asset.faceBuckets.size() && asset.faceBuckets[mesh].valid ? &asset.faceBuckets[mesh] : nullptr;
        };
        // ---- E5b-1: 風（W4）。行列を詰め直したのと同じ添字の並び（idx。nullptr = allPacked の全順序）で、風データを詰め直して VBO へ渡す。
        const envfx::GustField gust{shaders.magmaNoise.gustBytes.data(), envfx::MagmaNoise::Size};
        if (cliWindVerify) gWindVerify.active = true;
        const auto buildWind = [&](StaticBatch& sb, size_t m, const envfx::Surface& surface, const std::vector<int>* idx,
                                   StaticBatch::MeshWind::Role role) -> const InstanceAttribBuffer* {
            if (shaders.windImpl != envfx::WindImpl::W4 || m >= sb.meshWind.size()) return nullptr;
            auto& mw = sb.meshWind[m];
            const auto calcStart = envfx::gCpuSections ? envfx::Clock::now() : envfx::Clock::time_point{};
            const auto compute = [&](size_t k) {
                const auto& matrix = sb.allPacked[k];
                return envfx::ComputeInstanceWind(wind, surface.foliage.shape, matrix.v[12], matrix.v[13], matrix.v[14], matrix.v[5], gust).value;
            };
            if (idx) mw.set.Gather(*idx, mw.scratch, compute);
            else mw.set.GatherAll(mw.scratch, compute);
            if (envfx::gCpuSections) envfx::gCpuSections->windCalc += envfx::ElapsedMs(calcStart);
            if (mw.scratch.empty()) return nullptr;
            if (cliWindVerify)
            {
                // 実際に GL へ渡した行列（visibleScratch / allPacked）と、同じスロットの風データが同じ木を指すか。
                const bool sized = idx ? (mw.scratch.size() == idx->size() && sb.visibleScratch.size() == idx->size())
                                       : mw.scratch.size() == sb.allPacked.size();
                gWindVerify.checked += static_cast<long long>(mw.scratch.size());
                if (!sized) gWindVerify.failed += static_cast<long long>(mw.scratch.size());
                else
                    for (size_t i = 0; i < mw.scratch.size(); ++i)
                    {
                        const auto& uploaded = idx ? sb.visibleScratch[i] : sb.allPacked[i];
                        const size_t source = idx ? static_cast<size_t>((*idx)[i]) : i;
                        const bool same = std::memcmp(&uploaded, &sb.allPacked[source], sizeof(float16)) == 0 &&
                            mw.scratch[i][3] == envfx::PositionTag(uploaded.v[12], uploaded.v[14]);
                        if (!same) ++gWindVerify.failed;
                    }
            }
            const auto uploadStart = envfx::gCpuSections ? envfx::Clock::now() : envfx::Clock::time_point{};
            auto& buffer = mw.buffers[role];
            buffer.Upload(&mw.scratch[0][0], static_cast<int>(mw.scratch.size()), gWindRing);
            if (envfx::gCpuSections) envfx::gCpuSections->windUpload += envfx::ElapsedMs(uploadStart);
            return &buffer;
        };
        // W3（インスタンス定数化の近似）: 全インスタンスに、注視点の位置で計算した同じ風を uniform で渡す。
        const auto windConstFor = [&](const envfx::FoliageParams& params) {
            return envfx::ComputeInstanceWind(wind, params.shape, target.x, target.y, target.z, 1.0f, gust).value;
        };
        const bool hasChests = !chests.Empty();
        const bool hasEffects = hasChests || chests.HasSpray();
        if (hasEffects) chests.Init(envOptions.LegacyChestPath(), static_cast<int>(envQuality),
                                   envOptions.sceneSeed, gAnimBakeDtSec, envOptions.enabled);
        if (evaluateChests && !chests.LoadScript(envOptions.chestScript))
        {
            std::cerr << "[ERROR] Invalid chest script: " << envOptions.chestScript << "\n";
            chests.Reset();
            staticBatches.clear();
            for (auto& kv : cache) kv.second.Unload();
            UnloadGlobalRenderCaches();
            shaders.Unload();
            CloseWindow();
            return 1;
        }
        const auto setChestLights = [&](Vector3 focus, const std::array<envfx::LocalLight, 2>& combat,
                                        const std::array<envfx::LocalLight, 2>& cave) {
            chests.PrepareLights(focus);
            const std::array<envfx::LocalLight, 2> none{};
            // 宝箱ライトが洞窟の既存照明を押し出さないよう、必要なときだけ別枠で加算する。
            const int combatCount = (combat[0].power > 0) + (combat[1].power > 0);
            const bool preserveCave = chests.HasLocalLight() && cave[0].power > 0 && combatCount < 2;
            auto fill = preserveCave ? cave : none;
            if (combatCount == 1) fill[1] = {};
            const auto lights = chests.Lights(combat, preserveCave ? none : cave);
            shaders.SetPointLights(lights[0].position, lights[0].color, lights[0].power,
                                   lights[1].position, lights[1].color, lights[1].power,
                                   lights[0].radius, lights[1].radius, fill);
        };
        const int chestSkinLoc = hasChests ? GetShaderLocation(shaders.lit, "useSkinning") : -1;
        const auto drawChestFrame = [&](const Camera3D& eye, const CameraFrustum& frustum, bool cull, double time,
                                       int& dc, int& visible, long long& tris, envfx::DrawCounts* counts = nullptr,
                                       const std::function<void()>& betweenUnitsAndEffects = nullptr) {
            const auto render = hasChests ? chests.Draw(shaders.instancedStatic, shaders.lit, chestSkinLoc,
                cull ? &frustum : nullptr, poseChest, counts != nullptr) : envfx::ChestDraw{};
            envfx::PassDone(envfx::PassUnits);
            // E5b-O: 輪郭マスクは、深度を書く effects（粒子・VFX）より前の深度を使う（手前の粒子がマスクに穴を開けて黒いドットを作らない）。
            if (betweenUnitsAndEffects) betweenUnitsAndEffects();
            const int effects = chests.DrawEffects(eye, frustum, time, shaders.envfxLive);
            envfx::PassDone(envfx::PassVfx);
            dc += render.Calls() + effects;
            visible += render.visible;
            tris += render.triangles;
            if (counts)
            {
                counts->chestStatic = render.staticCalls;
                counts->chestDynamic = render.dynamicCalls;
                counts->duplicateDraws = render.duplicates;
                counts->particles = effects;
            }
        };
        double liveEnvTime = -1.0; // E5b-P: 対話ループが設定する EnvFX の共有時刻（固定時間刻みの表示時刻）。<0 は GetTime()。ベンチ・キャプチャでは使わない。
        const auto chestFrameTime = [&](long long frame) -> double {
            return envOptions.fixedTime >= 0 ? envOptions.fixedTime :
                envOptions.captureStart + std::max(0LL, frame) / envOptions.captureFps;
        };
        std::vector<envfx::WaterRipple> cachedWaterRipples;
        Vector3 cachedRippleTarget{};
        double cachedRippleTime = 0.0, cachedRippleRain = 0.0;
        bool cachedRippleActive = false, cachedRippleFrameValid = false;
        const auto waterRipplesForFrame = [&](const Camera3D& camera, double time) -> const std::vector<envfx::WaterRipple>& {
            const bool active = weatherEnabled && !envOptions.weatherOff && shaders.envfxLive && weatherState.rain > 0.0;
            const float x = camera.target.x, z = camera.target.z;
            if (cachedRippleFrameValid && time == cachedRippleTime && x == cachedRippleTarget.x &&
                z == cachedRippleTarget.z && active == cachedRippleActive &&
                (!active || cachedRippleRain == weatherState.rain)) return cachedWaterRipples;
            cachedRippleFrameValid = true;
            cachedRippleTime = time;
            cachedRippleTarget = camera.target;
            cachedRippleActive = active;
            cachedRippleRain = weatherState.rain;
            cachedWaterRipples = active ? envfx::EvaluateWaterRipples(weather, true, envOptions.sceneSeed,
                time, x, z, weatherState.rain) : std::vector<envfx::WaterRipple>{};
            return cachedWaterRipples;
        };
        const bool captureFoliageCull = !envOptions.modeSpecified || envOptions.mode != "persistent";
        auto drawStaticBatches = [&](const Camera3D& activeCam, const CameraFrustum* frustum, bool faceCull,
                                     int& outDC, int& outVisInsts, long long& outVisTris, envfx::DrawCounts* counts = nullptr,
                                     double captureTime = -1.0, bool foliageOnly = false) {
            // 6-direction parallel face culling is exact for orthographic cameras; perspective cameras rely on hardware backface culling!
            bool effectiveFaceCull = faceCull && (activeCam.projection == CAMERA_ORTHOGRAPHIC);
            InstancedDrawPass pass;
            const envfx::Surface* currentSurface = nullptr;
            double time = 0;
            float flatPixelSize = 0.0f;
            const std::vector<envfx::WaterRipple>* waterRipples = nullptr;
            std::array<bool, 3> waterRipplesUploaded{};
            CameraFrustum foliageFrustum;
            if (!frustum && activeCam.projection == CAMERA_ORTHOGRAPHIC && sceneHasFoliage)
                foliageFrustum = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
            if ((sceneHasEnvfx || weatherEnabled) && shaders.envfxLive)
            {
                time = captureTime >= 0 ? captureTime :
                    (envOptions.fixedTime >= 0 ? envOptions.fixedTime : (liveEnvTime >= 0 ? liveEnvTime : GetTime()));
                waterRipples = &waterRipplesForFrame(activeCam, time);
                // 正投影の水平面では、画面縦方向のワールド幅が最大になる。
                if (sceneUsesFlowNoise && activeCam.projection == CAMERA_ORTHOGRAPHIC && activeCam.up.x == 0 && activeCam.up.z == 0)
                {
                    const Vector3 view = Vector3Normalize(Vector3Subtract(activeCam.position, activeCam.target));
                    if (std::abs(view.y) > 1e-4f)
                        flatPixelSize = activeCam.fovy / (std::max(1, rlGetFramebufferHeight()) * std::abs(view.y));
                }
            }
            for (auto& sb : staticBatches)
            {
                if (foliageOnly && (!sb.foliage || !std::any_of(sb.surfaces->begin(), sb.surfaces->end(),
                    [&](const envfx::Surface& surface) { return activeFoliage(&surface); }))) continue;
                const int totalInBatch = static_cast<int>(sb.allPacked.size());
                if (totalInBatch <= 0) continue;

                const PersistentInstanceBuffer* useBuf = &sb.fullBuf;
                int drawCount = totalInBatch;

                const auto* batchFrustum = frustum ? frustum :
                    (sb.foliage && activeCam.projection == CAMERA_ORTHOGRAPHIC ? &foliageFrustum : nullptr);
                if (batchFrustum != nullptr)
                {
                    const bool gatherWind = sb.foliage && shaders.envfxLive && wind.motion[2] > 0.0f && shaders.windImpl == envfx::WindImpl::W4;
                    const auto cullStart = envfx::gCpuSections ? envfx::Clock::now() : envfx::Clock::time_point{};
                    sb.visibleScratch.clear();
                    if (gatherWind) sb.visibleIdx.clear();
                    if (sb.visibleScratch.capacity() < sb.allPacked.size())
                    {
                        sb.visibleScratch.reserve(sb.allPacked.size());
                    }
                    for (int k = 0; k < totalInBatch; ++k)
                    {
                        if (batchFrustum->IntersectsSphere(sb.centers[k], sb.radii[k]))
                        {
                            sb.visibleScratch.push_back(sb.allPacked[k]);
                            if (gatherWind) sb.visibleIdx.push_back(k);
                        }
                    }
                    drawCount = static_cast<int>(sb.visibleScratch.size());
                    if (envfx::gCpuSections) envfx::gCpuSections->cull += envfx::ElapsedMs(cullStart);
                    if (drawCount <= 0) continue;
                    if (drawCount < totalInBatch)
                    {
                        const auto uploadStart = envfx::gCpuSections ? envfx::Clock::now() : envfx::Clock::time_point{};
                        if (sb.culledBuf.Capacity() < totalInBatch) sb.culledBuf.Reserve(totalInBatch);
                        sb.culledBuf.UploadFloat16(sb.visibleScratch, true);
                        if (envfx::gCpuSections) envfx::gCpuSections->vboUpdate += envfx::ElapsedMs(uploadStart);
                        useBuf = &sb.culledBuf;
                    }
                }
                // 風 VBO の並び: 間引いた行列（culledBuf）を使うときは同じ添字の並び、全部使うとき（fullBuf）は全順序。
                const std::vector<int>* windIdx = useBuf == &sb.culledBuf ? &sb.visibleIdx : nullptr;

                LoadedAsset& a = *sb.asset;
                for (int m = 0; m < a.model.meshCount; ++m)
                {
                    const auto* surface = shaders.envfxLive && !sb.surfaces->empty() ? &(*sb.surfaces)[m] : nullptr;
                    const bool foliage = activeFoliage(surface);
                    if (foliageOnly && !foliage) continue;
                    if (surface && (surface->kind == envfx::EnvFxMaterialClass::Static ||
                        (surface->kind == envfx::EnvFxMaterialClass::Foliage && !foliage))) surface = nullptr;
                    const bool magma = surface && surface->kind == envfx::EnvFxMaterialClass::Magma;
                    const bool water = surface && envfx::IsWater(surface->kind);
                    const bool grass = surface && surface->kind == envfx::EnvFxMaterialClass::Grass && wind.motion[2] > 0.0f;
                    if (surface && surface->kind == envfx::EnvFxMaterialClass::Grass && !grass) surface = nullptr;
                    // GLSL の縮退点 1.65 より余裕を持たせ、切替点の浮動小数点誤差を吸収する。
                    const bool magmaFar = magma && surface->flatHorizontal && flatPixelSize * surface->params.p1[2] >= 1.70f;
                    const auto& magmaShader = magmaFar ? shaders.instancedStaticMagmaFar : shaders.instancedStaticMagma;
                    const bool waterFar = water && surface->flatHorizontal && flatPixelSize * 24.0f >= 1.70f;
                    const bool waterDeep = water && surface->flatHorizontal && surface->water.shape == envfx::WaterShape::Lake;
                    const auto& waterShader = waterFar ? shaders.instancedStaticWaterFar :
                        waterDeep ? shaders.instancedStaticWaterDeep : shaders.instancedStaticWater;
                    const Shader& shader = foliage ? shaders.FoliageLit().shader : magma ? magmaShader.shader :
                        water ? waterShader.shader : grass ? shaders.instancedStaticGrass :
                        surface ? shaders.instancedStaticEnvfx : shaders.instancedStatic;
                    if (pass.shader != &shader)
                    {
                        if (pass.shader) pass.End();
                        shaders.windSampler.Restore();
                        if (foliage) beginWind(pass, shaders.FoliageLit());
                        else pass.Begin(shader);
                        if (&shader == &shaders.instancedStatic)
                            shaders.SetGroundSurfaceWeather(weather, activeCam, time,
                                weatherEnabled && !envOptions.weatherOff && envOptions.enabled && shaders.envfxLive &&
                                (weather.groundWetnessEnabled || weather.groundSnowEnabled || weather.groundIceEnabled || weather.groundFootprintsEnabled));
                        if (magma || water) shaders.BindFlowNoise(magma ? magmaShader.noise : waterShader.noise);
                        if (water)
                        {
                            const size_t variant = waterFar ? 2u : waterDeep ? 1u : 0u;
                            if (!waterRipplesUploaded[variant])
                            {
                                shaders.SetWaterRipples(waterShader, *waterRipples);
                                waterRipplesUploaded[variant] = true;
                            }
                        }
                        else if (grass) SetShaderValue(shader, shaders.grassWindLoc, wind.motion.data(), SHADER_UNIFORM_VEC4);
                        else if (surface && !foliage) shaders.SetEnvfxFrame(activeCam, static_cast<float>(time));
                    }
                    if (surface && surface != currentSurface)
                    {
                        if (foliage)
                        {
                            shaders.FoliageLit().Surface(surface->foliage);
                            if (shaders.windImpl == envfx::WindImpl::W3) shaders.FoliageLit().SetConst(windConstFor(surface->foliage));
                        }
                        else if (grass)
                        {
                            const int count = static_cast<int>(surface->grass.count);
                            SetShaderValue(shader, shaders.grassCountLoc, &count, SHADER_UNIFORM_INT);
                            SetShaderValueV(shader, shaders.grassPaletteLoc, surface->grass.palette.data(), SHADER_UNIFORM_VEC3, count);
                        }
                        else if (magma) shaders.SetMagmaSurface(magmaShader, *surface, envQuality, time);
                        else if (water)
                            shaders.SetWaterSurface(waterShader, *surface, envQuality > 0.0f, time, flatPixelSize * 24.0f);
                        else shaders.SetEnvfxSurface(surface, envQuality);
                    }
                    currentSurface = surface;
                    Material& mat = a.model.materials[a.model.meshMaterial[m]];
                    const bool cullMesh = effectiveFaceCull && (!foliage || envOptions.bench || captureFoliageCull);
                    const VoxelFaceBuckets* fb = cullMesh ? visibleBuckets(a, m, foliage ? surface : nullptr) : nullptr;
                    const uint8_t visMask = fb ? VoxelFaceBuckets::ComputeVisibleMask(
                        activeCam, sb.uniformRotY, sb.batchRotYDeg, fb->facingSlack) : 0x7Fu;
                    envfx::PassEnter(foliage || sb.vegetationPass ? envfx::PassVegetation : envfx::PassTerrain);
                    const InstanceAttribBuffer* windBuf = foliage ? buildWind(sb, static_cast<size_t>(m), *surface, windIdx, StaticBatch::MeshWind::Main) : nullptr;
                    int issued = pass.DrawMeshPersistentCulled(a.model.meshes[m], mat, *useBuf, fb, visMask, drawCount, false, windBuf);
                    if (counts)
                    {
                        (currentSurface ? counts->envfx : counts->opaque) += issued;
                        if (magmaFar) counts->magmaFar += issued;
                        if (waterFar) counts->waterFar += issued;
                    }
                    outDC += issued;
                    long long meshTris = (fb != nullptr) ? fb->CountVisibleTriangles(visMask) : a.model.meshes[m].triangleCount;
                    outVisTris += static_cast<long long>(drawCount) * meshTris;
                }
                outVisInsts += drawCount;
            }
            if (pass.shader) pass.End();
            shaders.windSampler.Restore();
            envfx::PassClose();
        };

        // mask != nullptr: 輪郭対象（outline フラグ付き）の骨付きだけを、本描画と同じ姿勢（riggedInsts・animTimeSec・skipRigIdx）でマスク用シェーダーで描く。
        auto drawRiggedInsts = [&](float animTimeSec, int& outDC, int& outVisInsts, long long& outVisTris, int skipRigIdx = -1,
                                   const Shader* mask = nullptr) {
            for (int ri = 0; ri < static_cast<int>(riggedInsts.size()); ++ri)
            {
                if (ri == skipRigIdx) continue;
                const auto& si = riggedInsts[ri];
                if (mask && !si.outlineTarget) continue;
                LoadedAsset& a = cache[si.path];
                int cIdx = std::clamp(si.clip, 0, a.animCount - 1);
                int fc = std::max(1, a.anims[cIdx].frameCount);
                int fr = 0;
                if (animTimeSec >= 0.0f)
                {
                    fr = static_cast<int>(animTimeSec * 60.0f) % fc;
                }
                else
                {
                    fr = std::clamp(static_cast<int>(std::round(si.animFrac * (fc - 1))), 0, fc - 1);
                }
                UpdateModelAnimationBones(a.model, a.anims[cIdx], fr);
                Matrix sc = MatrixScale(si.scale, si.scale, si.scale);
                Matrix rot = MatrixRotateY(si.rotY * DEG2RAD);
                Matrix tr = MatrixTranslate(si.x, si.y, si.z);
                Matrix world = MatrixMultiply(MatrixMultiply(sc, rot), tr);
                if (mask)
                {
                    const int one = 1;
                    SetShaderValue(*mask, shaders.outlineMaskSkinLoc, &one, SHADER_UNIFORM_INT);
                    SetShaderValue(*mask, shaders.outlineMaskSelectedLoc, &one, SHADER_UNIFORM_INT);
                    const Matrix full = MatrixMultiply(a.baseTransform, world);
                    for (int m = 0; m < a.model.meshCount; ++m)
                    {
                        Material mat = a.model.materials[a.model.meshMaterial[m]];
                        mat.shader = *mask;
                        DrawMesh(a.model.meshes[m], mat, full);
                    }
                }
                else DrawAssetSingle(a, shaders, world, true);
                outDC += a.model.meshCount;
                ++outVisInsts;
                outVisTris += a.totalTriangles;
            }
        };

        // livePose != nullptr（対話ループの legacy 輪郭）: 骨付きは配置時の insts ではなく、現在の riggedInsts の位置・向き・animT のフレームで描く。
        auto drawLegacySingleAll = [&](int& outDC, int& outVisInsts, long long& outVisTris,
                                       const Shader* mask = nullptr, int skipRigIdx = -1,
                                       const std::vector<SceneInst>* livePose = nullptr, float liveAnimSec = -1.0f) {
            const int maskSkinLoc = mask ? GetShaderLocation(*mask, "useSkinning") : -1;
            const int maskSelectedLoc = mask ? GetShaderLocation(*mask, "outlineSelected") : -1;
            int rigIdx = 0;
            for (const auto& siPlaced : insts)
            {
                LoadedAsset& a = cache[siPlaced.path];
                if (hasChests && chests.Owns(a.model)) continue;
                bool useSkin = (a.boneCount > 0 && a.animCount > 0);
                const SceneInst* poseSource = &siPlaced;
                if (useSkin)
                {
                    const int thisRig = rigIdx++;
                    if (thisRig == skipRigIdx) continue;
                    if (livePose && thisRig < static_cast<int>(livePose->size())) poseSource = &(*livePose)[static_cast<size_t>(thisRig)];
                    int cIdx = std::clamp(poseSource->clip, 0, a.animCount - 1);
                    int fc = std::max(1, a.anims[cIdx].frameCount);
                    int fr = (livePose && liveAnimSec >= 0.0f)
                        ? (static_cast<int>(liveAnimSec * 60.0f) % fc)
                        : std::clamp(static_cast<int>(std::round(poseSource->animFrac * (fc - 1))), 0, fc - 1);
                    UpdateModelAnimationBones(a.model, a.anims[cIdx], fr);
                }
                // 輪郭フラグ・資産は配置時のもの、位置・向き・スケールは poseSource。生きている姿勢のとき以外はコピーしない（legacy の費用を変えない）。
                SceneInst liveCopy;
                const SceneInst* sp = &siPlaced;
                if (poseSource != &siPlaced)
                {
                    liveCopy = siPlaced;
                    liveCopy.x = poseSource->x; liveCopy.y = poseSource->y; liveCopy.z = poseSource->z;
                    liveCopy.rotY = poseSource->rotY; liveCopy.scale = poseSource->scale;
                    sp = &liveCopy;
                }
                const SceneInst& si = *sp;
                const auto& surfaces = sceneSurfaces(si, a);
                const bool moving = !useSkin && std::any_of(surfaces.begin(), surfaces.end(),
                    [&](const envfx::Surface& surface) { return activeFoliage(&surface); });
                if (moving && std::all_of(surfaces.begin(), surfaces.end(),
                    [&](const envfx::Surface& surface) { return activeFoliage(&surface); })) continue;
                Matrix sc = MatrixScale(si.scale, si.scale, si.scale);
                Matrix rot = MatrixRotateY(si.rotY * DEG2RAD);
                Matrix tr = MatrixTranslate(si.x, si.y, si.z);
                Matrix world = MatrixMultiply(MatrixMultiply(sc, rot), tr);
                if (mask || moving)
                {
                    if (mask)
                    {
                        int selected = si.outline != 0, skin = useSkin;
                        SetShaderValue(*mask, maskSkinLoc, &skin, SHADER_UNIFORM_INT);
                        SetShaderValue(*mask, maskSelectedLoc, &selected, SHADER_UNIFORM_INT);
                    }
                    else shaders.SetLitSkinning(0);
                    Matrix full = MatrixMultiply(a.baseTransform, world);
                    for (int m = 0; m < a.model.meshCount; ++m)
                    {
                        if (moving && activeFoliage(&surfaces[m])) continue;
                        Material mat = a.model.materials[a.model.meshMaterial[m]];
                        mat.shader = mask ? *mask : shaders.lit;
                        DrawMesh(a.model.meshes[m], mat, full);
                        ++outDC;
                        outVisTris += a.model.meshes[m].triangleCount;
                    }
                    if (!moving) ++outVisInsts;
                    continue;
                }
                else
                {
                    DrawAssetSingle(a, shaders, world, useSkin);
                }
                outDC += a.model.meshCount;
                ++outVisInsts;
                outVisTris += a.totalTriangles;
            }
            if (hasChests && mask) chests.DrawOutline(*mask, maskSkinLoc, maskSelectedLoc, poseChest);
        };

        // ベンチ専用の輪郭線の参考計測用に、シェーダーと RT を 1 回だけ確保して使い回す（--out 経路では nullptr）。
        struct OutlineBenchCache { Shader mask{}; RenderTexture2D target{}, sink{}; };
        // 現行（legacy）の全物体マスク方式。capture == nullptr のときは「現在の描画先」（画面など）へ重ねる。
        // livePose / liveAnimSec: 対話ループでは生きている姿勢で描く。outMaskCalls: マスク描画の draw call 数。
        auto compositeSceneOutline = [&](RenderTexture2D* capture, const Camera3D& camera,
                                         float zNear, float zFar, int skipRigIdx, OutlineBenchCache* cache = nullptr,
                                         const std::vector<SceneInst>* livePose = nullptr, float liveAnimSec = -1.0f,
                                         int* outMaskCalls = nullptr) {
            if (!std::any_of(insts.begin(), insts.end(), [](const SceneInst& si) { return si.outline != 0; }))
                return;
            const auto dir = repoRoot / "viewer" / "shaders";
            Shader mask = cache ? cache->mask : LoadShader((dir / "voxel_lit.vs").string().c_str(),
                                     (dir / "scene_outline_mask.fs").string().c_str());
            if (mask.id == rlGetShaderIdDefault())
                throw std::runtime_error("Could not load scene outline mask shader");
            mask.locs[SHADER_LOC_VERTEX_BONEIDS] = GetShaderLocationAttrib(mask, "vertexBoneIds");
            mask.locs[SHADER_LOC_VERTEX_BONEWEIGHTS] = GetShaderLocationAttrib(mask, "vertexBoneWeights");
            mask.locs[SHADER_LOC_BONE_MATRICES] = GetShaderLocation(mask, "boneMatrices");
            auto target = cache ? cache->target : LoadRenderTexture(capture ? capture->texture.width : screenW, capture ? capture->texture.height : screenH);
            // 対象外の遮蔽物も深度を書き、スクリーン上で見える輪郭を抽出する。
            BeginTextureMode(target);
            ClearBackground(BLANK);
            rlSetClipPlanes(zNear, zFar);
            BeginMode3D(camera);
            rlDisableColorBlend();
            int dc = 0, visible = 0;
            long long tris = 0;
            drawLegacySingleAll(dc, visible, tris, &mask, skipRigIdx, livePose, liveAnimSec);
            if (sceneHasFoliage && wind.motion[2] > 0)
            {
                InstancedDrawPass pass;
                const auto& fx = shaders.FoliageMask();
                const int selectedLoc = GetShaderLocation(fx.shader, "outlineSelected");
                for (auto& sb : staticBatches)
                {
                    for (size_t m = 0; m < sb.surfaces->size(); ++m)
                    {
                        const auto& surface = (*sb.surfaces)[m];
                        if (!activeFoliage(&surface)) continue;
                        if (!pass.shader) beginWind(pass, fx);
                        rlSetUniform(selectedLoc, &sb.outline, SHADER_UNIFORM_INT, 1);
                        fx.Surface(surface.foliage);
                        auto& model = sb.asset->model;
                        // legacy の全物体マスクは全インスタンス（fullBuf）を描くので、風も全順序で渡す。樹木は targets 方式の輪郭対象外（遮蔽は本描画の深度）。
                        const auto* windBuf = buildWind(sb, m, surface, nullptr, StaticBatch::MeshWind::Mask);
                        if (shaders.windImpl == envfx::WindImpl::W3) fx.SetConst(windConstFor(surface.foliage));
                        pass.DrawMeshPersistent(model.meshes[m], model.materials[model.meshMaterial[m]], sb.fullBuf, -1, false, windBuf);
                        ++dc;
                    }
                }
                if (pass.shader) pass.End();
                shaders.windSampler.Restore();
            }
            if (outMaskCalls) *outMaskCalls = dc;
            rlEnableColorBlend();
            EndMode3D();
            rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
            EndTextureMode();
            envfx::PassDone(envfx::PassOutlineMask); // ベンチ以外では何もしない

            const float width = static_cast<float>(target.texture.width);
            const float height = static_cast<float>(target.texture.height);
            const float texel[2] = {1.0f / width, 1.0f / height};
            const float radius = 2.0f;
            const int one = 1, zero = 0;
            const int onlyLoc = GetShaderLocation(shaders.outline, "outlineOnly");
            SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
            SetShaderValue(shaders.outline, shaders.outlineRadiusLoc, &radius, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.outline, onlyLoc, &one, SHADER_UNIFORM_INT);
            if (capture) BeginTextureMode(*capture);
            BeginShaderMode(shaders.outline);
            DrawTextureRec(target.texture, {0, 0, width, -height}, {0, 0}, WHITE);
            EndShaderMode();
            if (capture) EndTextureMode();
            SetShaderValue(shaders.outline, onlyLoc, &zero, SHADER_UNIFORM_INT);
            envfx::PassDone(envfx::PassOutlineFilter);
            if (!cache)
            {
                UnloadRenderTexture(target);
                UnloadShader(mask);
            }
        };

        // Real-time 2048px Tracking Shadow Map + Unit-Focused Depth DoF + Scene Skill/Breath VFX
        ShadowMapTarget shadowMap;
        shadowMap.Load(cliShadowSize);
        DepthRenderTarget sceneRt;
        sceneRt.Load(screenW, screenH);
        SceneVfxController sceneVfx;
        sceneVfx.Init();
        const auto combatLights = [&]() -> std::array<envfx::LocalLight, 2> {
            return {{{sceneVfx.lightPos0, sceneVfx.lightCol0, sceneVfx.lightPow0},
                     {sceneVfx.lightPos1, sceneVfx.lightCol1, sceneVfx.lightPow1}}};
        };

        auto defaultVfxForPath = [](const std::string& p) -> int {
            std::string lp = p;
            std::transform(lp.begin(), lp.end(), lp.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            if (lp.find("hilde") != std::string::npos) return SVFX_AZURE_CROSS;
            if (lp.find("dragon") != std::string::npos) return SVFX_FIRE_BREATH;
            return SVFX_BENITSUKI_SLASH;
        };

        auto isChestPath = [](const std::string& p) -> bool {
            std::string lp = p;
            std::transform(lp.begin(), lp.end(), lp.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
            return lp.find("chest") != std::string::npos;
        };

        // Separate playable/character rigged units from interactive chests
        std::vector<int> heroUnitIndices;
        std::vector<int> chestIndices;
        for (int ri = 0; ri < static_cast<int>(riggedInsts.size()); ++ri)
        {
            if (isChestPath(riggedInsts[ri].path)) chestIndices.push_back(ri);
            else heroUnitIndices.push_back(ri);
        }
        if (heroUnitIndices.empty())
        {
            for (int ri = 0; ri < static_cast<int>(riggedInsts.size()); ++ri) heroUnitIndices.push_back(ri);
        }

        // ======== E5b-S 影パスの最適化（画質を変えない）========
        // cull: 影が画面に届かない caster（光の方向へ地面まで伸ばした影が、カメラの見える範囲と交わらない物）を影パスから外す。
        //       光の視錐台（shadowSpan の正方形）に入っていても、その影が画面に映らないなら影の深度は結果に影響しない。
        shadowcull::Options shadowOpts = cliShadowOpt;   // 今のフレームの設定（ベンチの A/B では条件ごとに差し替える）
        struct ShadowStats   // 1 回の影パスの内訳（計測用）。static = 静的バッチ、rigged = 骨付き（ユニット）
        {
            long long staticTotal = 0, staticInLightBox = 0, staticDrawn = 0;
            long long riggedTotal = 0, riggedDrawn = 0;
        } shadowStats;
        shadowcull::ViewVolume shadowView;
        bool shadowViewValid = false;
        float shadowGroundY = -1.0f;
        {   // 地面の高さ: シーンで最も低い面（配置の y + 資産の最も低い頂点 × スケール）より少し下。受け手はこれより下に無い。
            float lowest = 1e9f;
            for (const auto& si : insts)
            {
                const BoundingBox box = GetModelBoundingBox(cache.at(si.path).model);
                lowest = std::min(lowest, si.y + std::min(0.0f, box.min.y) * si.scale);
            }
            shadowGroundY = (lowest > 1e8f ? 0.0f : lowest) - 0.25f;
        }
        const auto setShadowView = [&](const Camera3D& viewCam) {
            shadowViewValid = true;
            if (viewCam.projection == CAMERA_ORTHOGRAPHIC)
            {
                const OrthoFrustum f = OrthoFrustum::FromCamera(viewCam, screenW, screenH);
                shadowView.kind = shadowcull::ViewVolume::Kind::Ortho;
                shadowView.origin = {f.origin.x, f.origin.y, f.origin.z};
                shadowView.right = {f.right.x, f.right.y, f.right.z};
                shadowView.up = {f.up.x, f.up.y, f.up.z};
                shadowView.halfW = f.halfW;
                shadowView.halfH = f.halfH;
            }
            else
            {   // 透視: 左右・上下の 4 平面（奥行きは無限として扱う。保守側）
                const Matrix proj = MatrixPerspective(viewCam.fovy * DEG2RAD, static_cast<double>(screenW) / screenH, 0.05, 1000.0);
                const CameraFrustum f = CameraFrustum::FromViewProj(MatrixMultiply(GetCameraMatrix(viewCam), proj));
                shadowView.kind = shadowcull::ViewVolume::Kind::Planes;
                shadowView.planeCount = 4;
                for (int i = 0; i < 4; ++i) shadowView.planes[static_cast<size_t>(i)] = {f.planes[i].x, f.planes[i].y, f.planes[i].z, f.planes[i].w};
            }
        };
        const auto shadowSweepNeeded = [&](Vector3 center, float radius) {
            const Vector3 l = Vector3Normalize(shaders.lightDirUnit);
            return shadowcull::ShadowReachesView(shadowView, {center.x, center.y, center.z}, radius, {l.x, l.y, l.z}, shadowGroundY, 80.0f);
        };

        auto drawStaticShadowBatches = [&](const Camera3D& lcam, const OrthoFrustum& lfr,
                                           envfx::DrawCounts* counts, long long& tris) {
            InstancedDrawPass pass;
            for (auto& sb : staticBatches)
            {
                const int totalInBatch = static_cast<int>(sb.allPacked.size());
                if (totalInBatch <= 0) continue;

                const bool gatherWind = sb.foliage && shaders.envfxLive && wind.motion[2] > 0.0f && shaders.windImpl == envfx::WindImpl::W4;
                sb.visibleScratch.clear();
                if (gatherWind) sb.visibleIdx.clear();
                if (sb.visibleScratch.capacity() < sb.allPacked.size()) sb.visibleScratch.reserve(sb.allPacked.size());
                const bool sweep = shadowOpts.cull && shadowViewValid;
                shadowStats.staticTotal += totalInBatch;
                for (int k = 0; k < totalInBatch; ++k)
                {
                    if (!lfr.IntersectsSphere(sb.centers[k], sb.radii[k])) continue;
                    ++shadowStats.staticInLightBox;
                    if (sweep && !shadowSweepNeeded(sb.centers[k], sb.radii[k])) continue;
                    sb.visibleScratch.push_back(sb.allPacked[k]);
                    if (gatherWind) sb.visibleIdx.push_back(k);
                }
                int drawCount = static_cast<int>(sb.visibleScratch.size());
                if (drawCount <= 0) continue;
                shadowStats.staticDrawn += drawCount;
                const PersistentInstanceBuffer* useBuf = &sb.fullBuf;
                if (drawCount < totalInBatch)
                {
                    if (sb.culledBuf.Capacity() < totalInBatch) sb.culledBuf.Reserve(totalInBatch);
                    sb.culledBuf.UploadFloat16(sb.visibleScratch, true);
                    useBuf = &sb.culledBuf;
                }
                // 影パスの風 VBO も、行列の詰め直しと同じ並び（カリングで除外した木を抜いた添字）で作る。
                const std::vector<int>* windIdx = useBuf == &sb.culledBuf ? &sb.visibleIdx : nullptr;

                LoadedAsset& a = *sb.asset;
                // Only sun-facing voxel faces need to cast depth (cuts shadow pass tris by ~40-50%!)
                for (int m = 0; m < a.model.meshCount; ++m)
                {
                    const auto* surface = sb.surfaces->empty() ? nullptr : &(*sb.surfaces)[m];
                    const bool foliage = activeFoliage(surface);
                    const Shader& shader = foliage ? shaders.FoliageShadow().shader : shaders.shadowDepthStatic;
                    if (pass.shader != &shader)
                    {
                        if (pass.shader) pass.End();
                        shaders.windSampler.Restore();
                        if (foliage) beginWind(pass, shaders.FoliageShadow());
                        else pass.Begin(shader);
                    }
                    if (foliage)
                    {
                        shaders.FoliageShadow().Surface(surface->foliage);
                        if (shaders.windImpl == envfx::WindImpl::W3) shaders.FoliageShadow().SetConst(windConstFor(surface->foliage));
                    }
                    Material& mat = a.model.materials[a.model.meshMaterial[m]];
                    const VoxelFaceBuckets* fb = (!foliage || envOptions.bench || captureFoliageCull)
                        ? visibleBuckets(a, m, foliage ? surface : nullptr) : nullptr;
                    const uint8_t visMask = fb ? VoxelFaceBuckets::ComputeVisibleMask(
                        lcam, sb.uniformRotY, sb.batchRotYDeg, fb->facingSlack) : 0x7Fu;
                    const InstanceAttribBuffer* windBuf = foliage ? buildWind(sb, static_cast<size_t>(m), *surface, windIdx, StaticBatch::MeshWind::Shadow) : nullptr;
                    const int issued = pass.DrawMeshPersistentCulled(a.model.meshes[m], mat, *useBuf, fb, visMask, drawCount, false, windBuf);
                    if (counts)
                    {
                        counts->shadow += issued;
                        tris += static_cast<long long>(drawCount) *
                            (fb ? fb->CountVisibleTriangles(visMask) : a.model.meshes[m].triangleCount);
                    }
                }
            }
            if (pass.shader) pass.End();
            shaders.windSampler.Restore();
        };

        auto renderShadowPass = [&](Vector3 focusCenter, float shadowSpan, float animTimeSec,
                                    envfx::DrawCounts* counts = nullptr, long long* triangles = nullptr) {
            if (!shadowMap.target.loaded) return;
            long long tris = 0;
            shadowStats = {};
            rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
            Camera3D lcam = shadowMap.BuildLightCamera(focusCenter, shaders.lightDirUnit, shadowSpan);
            OrthoFrustum lfr = OrthoFrustum::FromCamera(lcam, shadowMap.size, shadowMap.size);

            BeginTextureMode(shadowMap.target.rt);
            rlClearScreenBuffers();
            rlColorMask(false, false, false, false);
            BeginMode3D(lcam);
            // Capture exact OpenGL light VP matrix used by BeginMode3D (zero drift!)
            shadowMap.lightVP = MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection());
            drawStaticShadowBatches(lcam, lfr, counts, tris);
            if (hasChests)
            {
                const auto draw = chests.Draw(shaders.shadowDepthStatic, shaders.shadowDepthSkin,
                                              shaders.shadowSkinUseLoc, &lfr, poseChest);
                if (counts) counts->shadow += draw.Calls();
                tris += draw.triangles;
            }

            // Rigged characters cast real-time animated shadows
            int skinOn = 1;
            SetShaderValue(shaders.shadowDepthSkin, shaders.shadowSkinUseLoc, &skinOn, SHADER_UNIFORM_INT);
            for (const auto& si : riggedInsts)
            {
                if (shadowOpts.skipShadowRigs) break;   // 診断（ベンチ専用）
                LoadedAsset& a = cache[si.path];
                ++shadowStats.riggedTotal;
                Matrix sc = MatrixScale(si.scale, si.scale, si.scale);
                Matrix rot = MatrixRotateY(si.rotY * DEG2RAD);
                Matrix tr = MatrixTranslate(si.x, si.y, si.z);
                Matrix world = MatrixMultiply(MatrixMultiply(sc, rot), tr);
                Matrix full = MatrixMultiply(a.baseTransform, world);
                if (shadowOpts.cull)
                {   // 攻撃などで基本姿勢の外へ出るので、輪郭の矩形と同じ余裕（1.75 倍 + 0.4 m）を取った外接球で判定する。
                    const Vector3 center = Vector3Transform(a.localCenter, full);
                    const float radius = a.boundingRadius * si.scale * 1.75f + 0.4f;
                    if (!lfr.IntersectsSphere(center, radius)) continue;
                    if (shadowViewValid && !shadowSweepNeeded(center, radius)) continue;
                }
                ++shadowStats.riggedDrawn;
                int cIdx = std::clamp(si.clip, 0, a.animCount - 1);
                int fc = std::max(1, a.anims[cIdx].frameCount);
                int fr = (animTimeSec >= 0.0f)
                    ? (static_cast<int>(animTimeSec * 60.0f) % fc)
                    : std::clamp(static_cast<int>(std::round(si.animFrac * (fc - 1))), 0, fc - 1);
                UpdateModelAnimationBones(a.model, a.anims[cIdx], fr);
                for (int m = 0; m < a.model.meshCount; ++m)
                {
                    Material mat = a.model.materials[a.model.meshMaterial[m]];
                    mat.shader = shaders.shadowDepthSkin;
                    DrawMesh(a.model.meshes[m], mat, full);
                }
                if (counts) counts->shadow += a.model.meshCount;
                if (triangles) tris += a.totalTriangles;
            }
            EndMode3D();
            rlDrawRenderBatchActive();
            rlColorMask(true, true, true, true);
            EndTextureMode();
            if (triangles) *triangles = tris;
            shadowViewValid = false;  // ビューは呼び出しごとに setShadowView で渡す（古いカメラのまま次の呼び出しで間引かない）
        };

        auto presentSceneWithDoF = [&](const DepthRenderTarget& srcRt, const Camera3D& activeCam, Vector3 focusWorld, int dofLvl, bool hazeOn, float zNear, float zFar, float overrideFocusDistM = -1.0f, float weatherHaze = 0.0f, float fogDensity = 0.0f) {
            float texel[2] = { 1.0f / static_cast<float>(srcRt.rt.texture.width), 1.0f / static_cast<float>(srcRt.rt.texture.height) };
            int isPersp = (activeCam.projection == CAMERA_PERSPECTIVE) ? 1 : 0;
            float fDistM = (overrideFocusDistM > 0.0f) ? overrideFocusDistM : ComputeFocusDistanceMeters(activeCam, focusWorld);
            float fBand = 4.2f, fRange = 14.0f, maxBlur = 0.0f;
            if (isPersp)
            {
                if (dofLvl == 1)      { fBand = 3.6f; fRange = 16.0f; maxBlur = 2.4f; }
                else if (dofLvl == 2) { fBand = 2.6f; fRange = 12.0f; maxBlur = 4.2f; }
                else if (dofLvl >= 3) { fBand = 1.8f; fRange =  8.5f; maxBlur = 6.5f; }
            }
            else
            {
                if (dofLvl == 1)      { fBand = 4.2f; fRange = 15.0f; maxBlur = 2.6f; }
                else if (dofLvl == 2) { fBand = 3.0f; fRange = 11.5f; maxBlur = 4.6f; }
                else if (dofLvl >= 3) { fBand = 2.2f; fRange =  8.5f; maxBlur = 7.2f; }
            }
            int hz = hazeOn ? 1 : 0;

            const float aspect = static_cast<float>(srcRt.rt.texture.width) / static_cast<float>(srcRt.rt.texture.height);
            const Matrix view = MatrixLookAt(activeCam.position, activeCam.target, activeCam.up);
            const Matrix projection = isPersp
                ? MatrixPerspective(activeCam.fovy * DEG2RAD, aspect, zNear, zFar)
                : MatrixOrtho(-activeCam.fovy * aspect * 0.5, activeCam.fovy * aspect * 0.5,
                              -activeCam.fovy * 0.5, activeCam.fovy * 0.5, zNear, zFar);
            Matrix inverseViewProjection{};
            if (hazeOn && fogDensity > 0.0f && weather.fogLayer.referenceVisibilityM > 0.0)
                inverseViewProjection = MatrixInvert(MatrixMultiply(view, projection));
            const float fogColor[3] = { float(weather.fogLayer.color[0]), float(weather.fogLayer.color[1]), float(weather.fogLayer.color[2]) };
            const float fogVisibility = float(weather.fogLayer.referenceVisibilityM);
            const float fogHeightMin = float(weather.fogLayer.heightMinM);
            const float fogHeightMax = float(weather.fogLayer.heightMaxM);
            const float fogBaseHeight = float(weather.fogLayer.baseHeightM);

            SetShaderValue(shaders.dofPost, shaders.dofTexelLoc, texel, SHADER_UNIFORM_VEC2);
            SetShaderValue(shaders.dofPost, shaders.dofLevelLoc, &dofLvl, SHADER_UNIFORM_INT);
            SetShaderValue(shaders.dofPost, shaders.dofIsPerspLoc, &isPersp, SHADER_UNIFORM_INT);
            SetShaderValue(shaders.dofPost, shaders.dofZNearLoc, &zNear, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofZFarLoc, &zFar, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofFocusDistLoc, &fDistM, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofFocusBandLoc, &fBand, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofFocusRangeLoc, &fRange, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofMaxBlurLoc, &maxBlur, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofEnableHazeLoc, &hz, SHADER_UNIFORM_INT);
            SetShaderValue(shaders.dofPost, shaders.dofWeatherHazeLoc, &weatherHaze, SHADER_UNIFORM_FLOAT);
            if (hazeOn && fogDensity > 0.0f && weather.fogLayer.referenceVisibilityM > 0.0)
                SetShaderValueMatrix(shaders.dofPost, shaders.dofInverseViewProjectionLoc, inverseViewProjection);
            SetShaderValue(shaders.dofPost, shaders.dofFogColorLoc, fogColor, SHADER_UNIFORM_VEC3);
            SetShaderValue(shaders.dofPost, shaders.dofFogDensityLoc, &fogDensity, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofFogVisibilityLoc, &fogVisibility, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofFogHeightMinLoc, &fogHeightMin, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofFogHeightMaxLoc, &fogHeightMax, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.dofPost, shaders.dofFogBaseHeightLoc, &fogBaseHeight, SHADER_UNIFORM_FLOAT);

            BeginShaderMode(shaders.dofPost);
            rlActiveTextureSlot(1);
            rlEnableTexture(srcRt.rt.depth.id);
            rlActiveTextureSlot(0);
            Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(srcRt.rt.texture.width), -static_cast<float>(srcRt.rt.texture.height) };
            DrawTextureRec(srcRt.rt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
            rlDrawRenderBatchActive();
            rlActiveTextureSlot(1);
            rlDisableTexture();
            rlActiveTextureSlot(0);
            EndShaderMode();
        };

        // ======== E5b-O 輪郭線 案 A（targets）========
        // 対象物（outline フラグ付きのキャラ・宝箱・静的物。風で揺れる樹木は除く）だけをマスクへ描き、地形・樹木・他の物は描き直さない。
        // マスク用 FBO は本描画の RT（sceneRt）の深度テクスチャを共有し、深度テスト（LEQUAL・書き込みなし・polygon offset）で
        // 手前の地形・樹木・他の物に隠れる部分を落とす。マスクは「ユニット・宝箱の直後、深度を書く effects・VFX の前」に挟む。
        // フィルタは対象の画面矩形（最大 4 枚に統合）だけに scissor をかけた 1 枚の全画面クアッド描きを矩形ごとに行う（対象数に比例して増えない）。
        struct OutlineTargetsState
        {
            unsigned fbo = 0;
            RenderTexture2D rt{};              // texture のみ有効。深度は sceneRt と共有（所有しない）
            int width = 0, height = 0;
            std::vector<outline::PixelRect> filterRects;
            int maskCalls = 0, filterCalls = 0;
            bool ran = false;                  // 今フレームのマスクが描かれた（対象が画面にある）
            bool Ensure(const DepthRenderTarget& scene)
            {
                if (fbo && width == scene.rt.texture.width && height == scene.rt.texture.height) return true;
                Unload();
                width = scene.rt.texture.width;
                height = scene.rt.texture.height;
                rlDrawRenderBatchActive();
                fbo = rlLoadFramebuffer();
                if (!fbo) return false;
                rlEnableFramebuffer(fbo);
                rt.id = fbo;
                rt.texture.id = rlLoadTexture(nullptr, width, height, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8, 1);
                rt.texture.width = width;
                rt.texture.height = height;
                rt.texture.format = PIXELFORMAT_UNCOMPRESSED_R8G8B8A8;
                rt.texture.mipmaps = 1;
                SetTextureFilter(rt.texture, TEXTURE_FILTER_POINT);
                SetTextureWrap(rt.texture, TEXTURE_WRAP_CLAMP);
                rlFramebufferAttach(fbo, rt.texture.id, RL_ATTACHMENT_COLOR_CHANNEL0, RL_ATTACHMENT_TEXTURE2D, 0);
                rlFramebufferAttach(fbo, scene.rt.depth.id, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0);
                const bool ok = rlFramebufferComplete(fbo);
                rlDisableFramebuffer();
                if (!ok) { Unload(); return false; }
                return true;
            }
            void Unload()
            {
                if (fbo)
                {
                    rlEnableFramebuffer(fbo);
                    rlFramebufferAttach(fbo, 0, RL_ATTACHMENT_DEPTH, RL_ATTACHMENT_TEXTURE2D, 0); // 共有の深度を unloadFramebuffer に消させない
                    rlDisableFramebuffer();
                    if (rt.texture.id) rlUnloadTexture(rt.texture.id);
                    rlUnloadFramebuffer(fbo);
                }
                fbo = 0;
                rt = RenderTexture2D{};
                ran = false;
            }
        } outlineTargets;
        constexpr int kOutlineFilterMarginPx = 12;  // 輪郭の半径（最大 3 px）＋姿勢・投影の余裕
        constexpr size_t kOutlineMaxFilterRects = 4;
        const auto outlineTargetExists = [&]() {
            if (std::any_of(riggedInsts.begin(), riggedInsts.end(), [](const SceneInst& si) { return si.outlineTarget; })) return true;
            if (hasChests)
            {
                std::vector<std::pair<Vector3, float>> probe;
                if (chests.OutlinedSpheres(probe) > 0) return true;
            }
            return std::any_of(staticBatches.begin(), staticBatches.end(),
                               [](const StaticBatch& sb) { return sb.outlineTarget && !sb.allPacked.empty(); });
        };
        const bool anyOutlineTarget = outlineTargetExists();
        const bool anyOutlineFlag = std::any_of(insts.begin(), insts.end(), [](const SceneInst& si) { return si.outline != 0; });

        // sceneFbo: 呼び出し時点で束縛されている本描画の FBO（戻すために使う）。animTimeSec / skipRigIdx は本描画と同じ値を渡す。
        const auto outlineTargetsMask = [&](unsigned sceneFbo, float animTimeSec, int skipRigIdx) {
            outlineTargets.ran = false;
            outlineTargets.maskCalls = 0;
            if (!anyOutlineTarget || !sceneRt.loaded || !outlineTargets.Ensure(sceneRt)) return;
            const int w = outlineTargets.width, h = outlineTargets.height;
            const Matrix vp = MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection());
            const float m[16] = {vp.m0, vp.m1, vp.m2, vp.m3, vp.m4, vp.m5, vp.m6, vp.m7, vp.m8, vp.m9, vp.m10, vp.m11, vp.m12, vp.m13, vp.m14, vp.m15};
            std::vector<outline::PixelRect> rects;
            bool fullScreen = false;
            const auto addSphere = [&](Vector3 center, float radius) {
                outline::PixelRect pr;
                if (outline::ProjectSphereRect(m, center.x, center.y, center.z, radius, w, h, pr)) rects.push_back(pr);
                else fullScreen = true; // カメラの後ろ・近平面をまたぐ: 全画面
            };
            for (int ri = 0; ri < static_cast<int>(riggedInsts.size()); ++ri)
            {
                const auto& si = riggedInsts[ri];
                if (ri == skipRigIdx || !si.outlineTarget) continue;
                const LoadedAsset& a = cache[si.path];
                const Matrix full = MatrixMultiply(a.baseTransform, MatrixMultiply(MatrixMultiply(MatrixScale(si.scale, si.scale, si.scale),
                    MatrixRotateY(si.rotY * DEG2RAD)), MatrixTranslate(si.x, si.y, si.z)));
                // 攻撃などの姿勢で武器が基本姿勢の外へ出るので、基本姿勢の外接球を広げる。
                addSphere(Vector3Transform(a.localCenter, full), a.boundingRadius * si.scale * 1.75f + 0.4f);
            }
            if (hasChests)
            {
                std::vector<std::pair<Vector3, float>> spheres;
                chests.OutlinedSpheres(spheres);
                for (const auto& [center, radius] : spheres) addSphere(center, radius);
            }
            for (const auto& sb : staticBatches)
            {
                if (!sb.outlineTarget) continue;
                for (size_t k = 0; k < sb.centers.size(); ++k) addSphere(sb.centers[k], sb.radii[k] + 0.3f);
            }
            std::vector<outline::PixelRect> planned = fullScreen ? std::vector<outline::PixelRect>{{0, 0, w, h}} :
                outline::PlanFilterRects(rects, kOutlineFilterMarginPx, w, h, kOutlineMaxFilterRects);
            if (planned.empty()) return; // 対象は画面の外
            outline::PixelRect box = planned.front();
            for (const auto& r : planned) box = outline::Union(box, r);

            rlDrawRenderBatchActive();
            rlEnableFramebuffer(outlineTargets.fbo);
            rlDisableDepthMask();                       // 共有の深度は読むだけ（書かない。clear も深度には効かない）
            rlEnableScissorTest();
            rlScissor(box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0);
            rlClearColor(0, 0, 0, 0);
            rlClearScreenBuffers();
            rlDisableColorBlend();
            SetViewerPolygonOffset(true, -1.0f, -1.0f); // 別プログラムの深度との比較で、同じ形のゼロ距離の縁に穴が開かないように
            int calls = 0, dcDummy = 0, visDummy = 0;
            long long trisDummy = 0;
            drawRiggedInsts(animTimeSec, dcDummy, visDummy, trisDummy, skipRigIdx, &shaders.outlineMaskLit);
            calls += dcDummy;
            if (hasChests)
                calls += chests.DrawOutline(shaders.outlineMaskLit, shaders.outlineMaskSkinLoc, shaders.outlineMaskSelectedLoc, poseChest, true);
            {
                InstancedDrawPass pass;
                for (auto& sb : staticBatches)
                {
                    if (!sb.outlineTarget || sb.allPacked.empty()) continue;
                    if (!pass.shader) pass.Begin(shaders.outlineMaskInst);
                    const int one = 1;
                    rlSetUniform(shaders.outlineMaskInstSelectedLoc, &one, SHADER_UNIFORM_INT, 1);
                    LoadedAsset& a = *sb.asset;
                    for (int mi = 0; mi < a.model.meshCount; ++mi)
                        calls += pass.DrawMeshPersistentCulled(a.model.meshes[mi], a.model.materials[a.model.meshMaterial[mi]], sb.fullBuf,
                                                               nullptr, 0x7Fu, -1, false);
                }
                if (pass.shader) pass.End();
            }
            rlDrawRenderBatchActive();
            SetViewerPolygonOffset(false, 0.0f, 0.0f);
            rlEnableColorBlend();
            rlDisableScissorTest();
            rlEnableDepthMask();
            rlEnableFramebuffer(sceneFbo);
            outlineTargets.filterRects = std::move(planned);
            outlineTargets.maskCalls = calls;
            outlineTargets.ran = true;
        };

        // 現在の描画先（画面または RT）へ、輪郭（外周のリングだけ。シルエット内部は描かない）を重ねる。DoF の後に呼ぶ。
        const auto outlineTargetsFilter = [&]() {
            outlineTargets.filterCalls = 0;
            if (!outlineTargets.ran) return;
            const float width = static_cast<float>(outlineTargets.width), height = static_cast<float>(outlineTargets.height);
            const float texel[2] = {1.0f / width, 1.0f / height};
            const float radius = 2.0f;
            const int one = 1, zero = 0;
            SetShaderValue(shaders.outline, shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
            SetShaderValue(shaders.outline, shaders.outlineRadiusLoc, &radius, SHADER_UNIFORM_FLOAT);
            SetShaderValue(shaders.outline, shaders.outlineOnlyLoc, &one, SHADER_UNIFORM_INT);
            rlDrawRenderBatchActive();
            BeginShaderMode(shaders.outline);
            rlEnableScissorTest();
            for (const auto& r : outlineTargets.filterRects)
            {
                rlScissor(r.x0, r.y0, r.x1 - r.x0, r.y1 - r.y0);
                DrawTextureRec(outlineTargets.rt.texture, {0, 0, width, -height}, {0, 0}, WHITE);
                rlDrawRenderBatchActive(); // scissor は描画時に効くので、矩形ごとに掃き出す
                ++outlineTargets.filterCalls;
            }
            rlDisableScissorTest();
            EndShaderMode();
            SetShaderValue(shaders.outline, shaders.outlineOnlyLoc, &zero, SHADER_UNIFORM_INT);
        };
        // シーンを DoF なしで画面（または RT）へ写す（targets の深度共有のため、DoF・Haze が OFF でも sceneRt 経由にした場合）。
        const auto presentScenePlain = [&](const DepthRenderTarget& src) {
            const Rectangle srcRec = {0.0f, 0.0f, static_cast<float>(src.rt.texture.width), -static_cast<float>(src.rt.texture.height)};
            DrawTextureRec(src.rt.texture, srcRec, {0.0f, 0.0f}, WHITE);
        };
        envfx::PrecipitationDraw precipitationDraw;
        bool precipitationLoadAttempted = false;
        const auto drawWeather = [&](const Camera3D& camera, float nearPlane, float farPlane,
                                     bool hazeEnabled, float fogDensity) {
            if (!weatherFrameActive || !sceneRt.loaded) return;
            if (!precipitationLoadAttempted) {
                precipitationLoadAttempted = true;
                if (!precipitationDraw.Load()) std::cerr << "[ENVFX WARNING] precipitation shader unavailable\n";
            }
            auto rain = envfx::EvaluateShelteredRain(weather, true, envOptions.sceneSeed, weatherFrameTime,
                camera.target.x, camera.target.z, weatherState.rain,
                wind.motion[0], wind.motion[1], wind.motion[2] * 8.0);
            auto snow = envfx::EvaluateShelteredSnow(weather, true, envOptions.sceneSeed, weatherFrameTime,
                camera.target.x, camera.target.z, weatherState.snow,
                wind.motion[0], wind.motion[1], wind.motion[2] * 8.0);
            auto particles = std::move(rain);
            if (!snow.empty()) particles = envfx::CombinePrecipitation(particles, snow);
            const auto splashes = envfx::EvaluateGroundSplashes(weather, true, envOptions.sceneSeed,
                weatherFrameTime, camera.target.x, camera.target.z, weatherState.rain);
            particles.insert(particles.end(), splashes.begin(), splashes.end());
            const bool fogEnabled = hazeEnabled && weatherEnabled && !envOptions.weatherOff &&
                envOptions.enabled && shaders.envfxLive && fogDensity > 0.0f;
            precipitationDraw.Draw(sceneRt, camera, particles, nearPlane, farPlane,
                fogEnabled, fogDensity, weather.fogLayer);
        };

        int sceneExitCode = 0;
        if (envOptions.bench)
        {
            const bool fullFx = envOptions.mode == "full_fx";
            const bool faceCull = envOptions.mode != "persistent";
            const bool shadows = (fullFx || cliShadow) && shadowMap.target.loaded;
            const int dof = fullFx && cliDofLevel == 0 ? 2 : cliDofLevel;
            const bool haze = fullFx || cliHaze;
            // E5b-O: 輪郭線の条件。--bench-outline は cliOutlineMode（既定 targets）で、--bench-outline-ab A,B は ABBA の条件 A / B ごとのモード。
            const bool benchOutline = envOptions.outline || cliOutlineAb;
            const auto benchModeFor = [&](char cond) -> outline::Mode {
                if (cliOutlineAb) return cond == 'B' ? cliOutlineAbB : cliOutlineAbA;
                return envOptions.outline ? cliOutlineMode : outline::Mode::Off;
            };
            const bool benchNeedsTargets = anyOutlineTarget && benchOutline &&
                (benchModeFor('A') == outline::Mode::Targets || benchModeFor('B') == outline::Mode::Targets);
            const bool benchNeedsLegacy = benchOutline &&
                (benchModeFor('A') == outline::Mode::Legacy || benchModeFor('B') == outline::Mode::Legacy);
            const bool basePost = (dof > 0 || haze || benchNeedsTargets) && sceneRt.loaded;
            const Color bg = cliCaveMood ? Color{9, 11, 18, 255} : Color{30, 38, 52, 255};
            const int focusIdx = heroUnitIndices.empty() ? -1 :
                heroUnitIndices[std::clamp(cliFocusUnit, 0, static_cast<int>(heroUnitIndices.size()) - 1)];
            const Vector3 foot = focusIdx < 0 ? target :
                Vector3{riggedInsts[focusIdx].x, riggedInsts[focusIdx].y, riggedInsts[focusIdx].z};
            const float yaw = focusIdx < 0 ? 180.0f : riggedInsts[focusIdx].rotY;
            const Camera3D benchCam = cliCamMode == 1 ? MakeTpsCamera(foot, yaw + 12.0f, 22.0f, 5.2f) :
                (cliCamMode == 2 ? MakeFpsCamera(foot, yaw, -4.0f) : cam);
            const int skipRig = cliCamMode == 2 ? focusIdx : -1;
            const float zNear = cliCamMode == 0 ? RL_CULL_DISTANCE_NEAR : (cliCamMode == 1 ? 0.10f : 0.08f);
            const float zFar = cliCamMode == 0 ? RL_CULL_DISTANCE_FAR : (cliCamMode == 1 ? 220.0f : 180.0f);
            const Vector3 focus = cliCamMode == 0 && Vector3Distance(benchCam.target, foot) > 10.0f ?
                benchCam.target : Vector3{foot.x, foot.y + 0.85f, foot.z};
            shaders.SetCaveMood(cliCaveMood);
            if (cliCaveMood)
            {
                shaders.SetPointLights(
                    {foot.x, foot.y + 1.95f, foot.z}, {1.0f, 0.74f, 0.42f}, 2.2f,
                    {benchCam.target.x, benchCam.target.y + 1.8f, benchCam.target.z}, {0.42f, 0.78f, 1.0f}, 1.25f);
            }
            shaders.SetShadowEnabled(shadows);

            envfx::GpuTimer timer;
            if (!timer.Supported()) std::cerr << "[ENVFX WARNING] GL_TIME_ELAPSED is unavailable\n";
            envfx::PassTimer passTimer;
            envfx::CpuSections cpuSections;
            OutlineBenchCache outlineCache;
            if (benchNeedsTargets) outlineTargets.Ensure(sceneRt);
            if (benchNeedsLegacy)
            {
                const auto dir = repoRoot / "viewer" / "shaders";
                outlineCache.mask = LoadShader((dir / "voxel_lit.vs").string().c_str(), (dir / "scene_outline_mask.fs").string().c_str());
                outlineCache.target = LoadRenderTexture(screenW, screenH);
                outlineCache.sink = LoadRenderTexture(screenW, screenH);
            }
            envfx::FrameLimiter limiter(envOptions.maxInflight, envOptions.finish, pacingCfg.BenchFencePos(), pacingCfg.ResolvedFenceWait());
            if (envOptions.maxInflight > 0 && !limiter.Supported())
                std::cerr << "[ENVFX WARNING] fence sync is unavailable; --bench-max-inflight is ignored\n";
            if (envOptions.passes && !passTimer.Supported())
                std::cerr << "[ENVFX WARNING] GL_TIMESTAMP is unavailable; per-pass timing is disabled\n";
            if (envOptions.passes && passTimer.Supported()) envfx::gPassTimer = &passTimer;
            envfx::gCpuSections = &cpuSections;
            std::vector<double> frameMs, submitMs;
            int hookTargetsMaskCalls = 0;
            bool hookTargets = false;
            const std::function<void()> benchMaskHook = [&]() {
                if (!hookTargets) return;
                outlineTargetsMask(sceneRt.rt.id, -1.0f, skipRig);
                hookTargetsMaskCalls = outlineTargets.maskCalls;
                envfx::PassDone(envfx::PassOutlineMask);
            };
            int measuredOutlineMask = 0, measuredOutlineFilter = 0;
            envfx::DrawCounts measuredCounts;
            size_t measuredParticles = 0, measuredSpray = 0, measuredPoseBytes = 0;
            int measuredChestStatic = 0, measuredChestDynamic = 0, measuredLights = 0;
            int measuredChestRigs = 0;
            long long measuredTris = 0, measuredShadowTris = 0;
            int measuredVisible = 0;
            const double benchmarkLoadMs = envfx::ElapsedMs(loadStart);
            struct WindSample {
                std::vector<double> frames, cpu;
                envfx::DrawCounts counts;
                long long tris = 0, shadowTris = 0;
            };
            std::array<WindSample, 2> windSamples;
            std::array<decltype(shadowStats), 2> shadowStatsByCond{};  // 条件 A / B ごとの、最後の測定フレームの影パスの内訳
            timer.split = envOptions.windAB;
            // フレームごとの記録。ループ中はメモリへ積むだけで、ファイル I/O はループの後に行う。
            struct TraceRow
            {
                long long frame = 0;
                int block = -1, seg = -1, keep = 0;
                char cond = 'A';
                double frameMs = 0, collect = 0, wind = 0, sim = 0, shadow = 0, main = 0, cull = 0, vbo = 0,
                       post = 0, swap = 0, sync = 0, windCalc = 0, windUpload = 0;
                long long inflight = 0;
            };
            std::vector<TraceRow> trace;
            const bool abba = envOptions.abbaBlocks > 0;
            const long long measuredFrames = abba ?
                static_cast<long long>(envOptions.abbaBlocks) * 4 * envOptions.segmentFrames : envOptions.frames;
            const long long measuredEnd = static_cast<long long>(envOptions.warmup) + measuredFrames;
            const long long end = measuredEnd + (timer.Supported() ? envfx::GpuTimer::Delay : 0);
            trace.reserve(static_cast<size_t>(end));
            const auto benchLoopStart = envfx::Clock::now();
            const double benchCpu0 = GetProcessCpuSeconds();
            SetTargetFPS(envOptions.targetFps); // ベンチ専用の上限（既定 0 = なし）。待ちは EndDrawing 内で行われ cpu_swap に入る。
            for (long long frame = 0; frame < end && !WindowShouldClose(); ++frame)
            {
                const auto frameStart = envfx::Clock::now();
                const bool measure = frame >= envOptions.warmup && frame < measuredEnd;
                // 条件の割り当て。ABBA / BAAB はブロック単位、ウォームアップは A と B を 30 フレームずつ交互に回す。
                TraceRow row;
                row.frame = frame;
                if (abba)
                {
                    if (measure)
                    {
                        const long long local = frame - envOptions.warmup;
                        const long long segment = local / envOptions.segmentFrames;
                        row.block = static_cast<int>(segment / 4);
                        row.seg = static_cast<int>(segment % 4);
                        row.cond = envfx::AbbaCondition(segment);
                        row.keep = (local % envOptions.segmentFrames) >= envOptions.discardFrames;
                    }
                    else if (frame < envOptions.warmup) row.cond = (frame / 30) % 2 ? 'B' : 'A';
                }
                else if (measure)
                {
                    row.block = 0;
                    row.seg = static_cast<int>((frame - envOptions.warmup) / envOptions.segmentFrames);
                    row.keep = 1;
                }
                const size_t windOn = envOptions.windAB ? static_cast<size_t>(frame % 2) : (row.cond == 'B' ? 1 : 0);
                // E5b-1: 風の方式の A/B（--bench-wind-impl-ab）。条件ごとの方式に切り替える。off（W0）は風そのものを止める（FX OFF と同じ静的描画）。
                const envfx::WindImpl implNow = cliWindImplAb ? (row.cond == 'B' ? cliWindImplAbB : cliWindImplAbA) : cliWindImpl;
                if (implNow != envfx::WindImpl::Off) shaders.windImpl = implNow;
                const bool windEnabled = cliWindImplAb ? implNow != envfx::WindImpl::Off :
                    (cliOutlineAb || cliShadowAb) ? true :  // 輪郭の A/B 比較では、風は両条件で ON（輪郭だけを変える）
                    abba ? (row.cond == 'B' && !envOptions.abbaSame) : (!envOptions.windAB || windOn != 0);
                const outline::Mode frameMode = benchOutline ? benchModeFor(row.cond) : outline::Mode::Off;
                shadowOpts = cliShadowAb ? (row.cond == 'B' ? cliShadowAbB : cliShadowAbA) : cliShadowOpt;
                hookTargetsMaskCalls = 0;
                cpuSections = {};
                timer.BeginFrame(frame, measure);
                passTimer.BeginFrame(frame, measure);
                row.collect = envfx::ElapsedMs(frameStart);
                {
                    const long long oldest = timer.OldestPending();
                    row.inflight = oldest < 0 ? 0 : frame - oldest;
                }
                const auto submitStart = envfx::Clock::now();
                auto section = envfx::Clock::now();
                const auto windFrame = envOptions.windAB ? frame / 2 - envOptions.warmup / 2 : frame - envOptions.warmup;
                prepareWind(benchCam, chestFrameTime(windFrame), windEnabled);
                const bool post = basePost || (weatherFrameActive && sceneRt.loaded);
                hookTargets = frameMode == outline::Mode::Targets && post;
                row.wind = envfx::ElapsedMs(section);
                section = envfx::Clock::now();
                envfx::DrawCounts counts;
                int dc = 0, visible = 0;
                long long tris = 0, shadowTris = 0;
                if (hasChests)
                {
                    chests.Update(chestFrameTime(frame - envOptions.warmup), poseChest, measure);
                    std::array<envfx::LocalLight, 2> cave{};
                    if (cliCaveMood) cave = {{{{foot.x, foot.y + 1.95f, foot.z}, {1.0f, 0.74f, 0.42f}, 2.2f},
                        {{benchCam.target.x, benchCam.target.y + 1.8f, benchCam.target.z}, {0.42f, 0.78f, 1.0f}, 1.25f}}};
                    setChestLights(focus, {}, cave);
                }
                row.sim = envfx::ElapsedMs(section);
                section = envfx::Clock::now();
                if (shadows)
                {
                    const float span = cliCamMode == 0 ? std::clamp(benchCam.fovy * 1.65f, 18.0f, 52.0f) : 26.0f;
                    setShadowView(benchCam);
                    renderShadowPass(cliCamMode == 0 ? benchCam.target : foot, span, -1.0f, &counts, &shadowTris);
                    if (measure) shadowStatsByCond[row.cond == 'B' ? 1 : 0] = shadowStats;
                    shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);
                    envfx::PassDone(envfx::PassShadow);
                }
                row.shadow = envfx::ElapsedMs(section);
                section = envfx::Clock::now();
                rlSetClipPlanes(zNear, zFar);
                BeginDrawing();
                if (post) BeginTextureMode(sceneRt.rt);
                ClearBackground(bg);
                BeginMode3D(benchCam);
                const CameraFrustum frustum = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                // full_fx は対話ビューと同じく、全カメラで視錐台カリングを使う（対話ループは useCulling が既定で ON）。
                drawStaticBatches(benchCam, (cliCamMode != 0 || fullFx) ? &frustum : nullptr, faceCull, dc, visible, tris, &counts);
                const int staticDc = dc;
                if (!shadowOpts.skipMainRigs) drawRiggedInsts(-1.0f, dc, visible, tris, skipRig);
                envfx::PassDone(envfx::PassUnits);
                counts.rigged = dc - staticDc;
                if (hasEffects) drawChestFrame(benchCam, frustum, true, chestFrameTime(frame - envOptions.warmup),
                                               dc, visible, tris, &counts, benchMaskHook);
                else benchMaskHook();
                counts.outlineMask = hookTargetsMaskCalls;
                EndMode3D();
                if (post) EndTextureMode();
                if (shadows)
                {
                    rlActiveTextureSlot(1);
                    rlDisableTexture();
                    rlActiveTextureSlot(0);
                }
                row.main = envfx::ElapsedMs(section);
                row.cull = cpuSections.cull;
                row.vbo = cpuSections.vboUpdate;
                row.windCalc = cpuSections.windCalc;      // 影 + 本描画の合計（shadow / main の区間の内数）
                row.windUpload = cpuSections.windUpload;
                section = envfx::Clock::now();
                if (post)
                {
                    ClearBackground(bg);
                    if (dof > 0 || haze) presentSceneWithDoF(sceneRt, benchCam, focus, dof, haze, zNear, zFar,
                        cliCamMode == 2 ? 4.6f : -1.0f,
                        float(envfx::WeatherHazeIntensity(weather, weatherFrameActive, weatherState.snow)),
                        float(envfx::WeatherFogDensity(weather, weatherEnabled && !envOptions.weatherOff && shaders.envfxLive, weatherState.fog)));
                    else presentScenePlain(sceneRt);
                    counts.postprocess = 1;
                    tris += 2;
                    envfx::PassDone(envfx::PassPost);
                }
                if (post) drawWeather(benchCam, zNear, zFar, haze,
                    float(envfx::WeatherFogDensity(weather, weatherEnabled && !envOptions.weatherOff && shaders.envfxLive, weatherState.fog)));
                if (frameMode == outline::Mode::Targets && post)
                {
                    // E5b-O 案 A: 対象の矩形だけにフィルタを掛け、実プレイと同じく画面（デフォルトのフレームバッファ）へ重ねる。
                    outlineTargetsFilter();
                    counts.outlineFilter = outlineTargets.filterCalls;
                    envfx::PassDone(envfx::PassOutlineFilter);
                }
                else if (frameMode == outline::Mode::Legacy && post)
                {
                    // 現行（legacy）の全物体マスク方式をそのまま 1 フレーム分加える。結果は画面に出さず sink RT へ（E5b-0 の参考値と同じ条件）。
                    rlDrawRenderBatchActive();
                    int legacyCalls = 0;
                    compositeSceneOutline(&outlineCache.sink, benchCam, zNear, zFar, skipRig, &outlineCache, nullptr, -1.0f, &legacyCalls);
                    counts.outlineMask = legacyCalls;
                    counts.outlineFilter = 1;
                }
                if (measure)
                {
                    measuredOutlineMask = std::max(measuredOutlineMask, counts.outlineMask);
                    measuredOutlineFilter = std::max(measuredOutlineFilter, counts.outlineFilter);
                }
                rlDrawRenderBatchActive();
                envfx::PassDone(envfx::PassFinal);
                timer.EndFrame();
                limiter.BeforeSwap(); // --fence-pos before のとき、スワップの直前に fence を置く（既定は後。N3 の切り分け用）
                row.post = envfx::ElapsedMs(section);
                const double submit = envfx::ElapsedMs(submitStart);
                section = envfx::Clock::now();
                EndDrawing();
                row.swap = envfx::ElapsedMs(section);
                row.sync = limiter.EndOfFrame();
                row.frameMs = envfx::ElapsedMs(frameStart);
                trace.push_back(row);
                if (measure)
                {
                    frameMs.push_back(row.frameMs);
                    submitMs.push_back(submit);
                    if (envOptions.windAB)
                    {
                        auto& sample = windSamples[windOn];
                        sample.frames.push_back(frameMs.back());
                        sample.cpu.push_back(submit);
                        sample.counts = counts;
                        sample.tris = tris;
                        sample.shadowTris = shadowTris;
                    }
                    measuredCounts = counts;
                    measuredTris = tris;
                    measuredShadowTris = shadowTris;
                    measuredVisible = visible;
                    measuredParticles = std::max(measuredParticles, chests.ParticleCount());
                    measuredSpray = std::max(measuredSpray, chests.SprayCount());
                    if (hasChests)
                    {
                        // 動作系の指標は計測区間のピーク値（終端フレームだけだと開閉サイクル外で 0 になる）。
                        measuredLights = std::max(measuredLights, chests.ActiveLights());
                        measuredChestStatic = chests.StaticCount();
                        measuredChestDynamic = std::max(measuredChestDynamic, chests.DynamicCount());
                        measuredChestRigs = std::max(measuredChestRigs, chests.ActiveRigs());
                        measuredPoseBytes = chests.PoseBytes();
                    }
                }
            }
            rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
            timer.Drain(end);
            passTimer.Drain();
            measuredCounts.outlineMask = measuredOutlineMask;
            measuredCounts.outlineFilter = measuredOutlineFilter;
            if (benchNeedsTargets) outlineTargets.Unload();
            if (benchNeedsLegacy)
            {
                UnloadRenderTexture(outlineCache.sink);
                UnloadRenderTexture(outlineCache.target);
                UnloadShader(outlineCache.mask);
            }
            envfx::gPassTimer = nullptr;
            envfx::gCpuSections = nullptr;

            envfx::MemoryEstimate memory;
            memory.AddTexture(shaders.magmaNoise.texture);
            memory.cpu = insts.capacity() * sizeof(SceneInst) + riggedInsts.capacity() * sizeof(SceneInst)
                + staticBatches.capacity() * sizeof(StaticBatch);
            for (const auto& [path, asset] : cache)
            {
                memory.AddModel(asset.model);
                memory.cpu += sizeof(LoadedAsset) + path.capacity() + asset.envfxSurfaces.capacity() * sizeof(envfx::Surface)
                    + asset.faceBuckets.capacity() * sizeof(VoxelFaceBuckets);
                for (int i = 0; i < asset.animCount; ++i)
                {
                    const auto& anim = asset.anims[i];
                    memory.cpu += sizeof(ModelAnimation) + sizeof(BoneInfo) * anim.boneCount +
                        static_cast<uint64_t>(anim.frameCount) * (sizeof(Transform*) + sizeof(Transform) * anim.boneCount);
                }
            }
            for (const auto& sb : staticBatches)
            {
                memory.cpu += (sb.allPacked.capacity() + sb.visibleScratch.capacity()) * sizeof(float16)
                    + sb.centers.capacity() * sizeof(Vector3) + sb.radii.capacity() * sizeof(float);
                memory.instance += (static_cast<uint64_t>(sb.fullBuf.Capacity()) + sb.culledBuf.Capacity()) * sizeof(float16);
            }
            memory.instance += chests.InstanceBytes();
            for (const auto* targetRt : {&sceneRt, &shadowMap.target})
            {
                if (!targetRt->loaded) continue;
                memory.AddTexture(targetRt->rt.texture);
                memory.texture += uint64_t(targetRt->rt.depth.width) * targetRt->rt.depth.height * 4;
            }

            using envfx::Report;
            const auto num = [](auto value) { return Report::Num(value); };
            Report report;
            report.top = {
                {"scene", fs::path(sceneFileArg).generic_u8string(), true}, {"bench_mode", envOptions.mode, true},
                {"warmup_frames", num(envOptions.warmup)}, {"requested_frames", num(envOptions.frames)},
                {"gpu_vendor", GetViewerGlString(0x1F00), true}, {"gpu_renderer", GetViewerGlString(0x1F01), true},
                {"gl_version", GetViewerGlString(0x1F02), true}, {"load_time_ms", num(benchmarkLoadMs)},
                {"triangles", num(measuredTris + measuredShadowTris)}, {"shadow_triangles", num(measuredShadowTris)},
                {"instances", num(insts.size())}, {"visible_instances", num(measuredVisible)}, {"unique_assets", num(cache.size())},
                {"active_particles", num(measuredParticles)},
                {"active_spray_particles", num(measuredSpray)},
                {"active_rigs", num(riggedInsts.size() + measuredChestRigs - (skipRig >= 0 && !shadows ? 1 : 0))},
                {"active_lights", num(measuredLights)}, {"chest_static", num(measuredChestStatic)},
                {"chest_dynamic", num(measuredChestDynamic)}, {"duplicate_draws", num(measuredCounts.duplicateDraws)},
                {"pose_cache_bytes", num(measuredPoseBytes)}, {"particle_pool_bytes", num(chests.PoolBytes())},
            };
            auto gpu = Report::Stats(timer.samples);
            gpu.insert(gpu.end(), {{"available", timer.Supported() ? "true" : "false"},
                {"delay_frames", num(envfx::GpuTimer::Delay)}, {"max_delay_frames", num(timer.maxDelay)},
                {"skipped_frames", num(timer.skipped)}, {"pending_samples", num(timer.Pending())}});
            report.groups = {
                {"resolution", {{"width", num(GetRenderWidth())}, {"height", num(GetRenderHeight())}}},
                {"vsync", {{"requested", envOptions.vsync ? "true" : "false"}, {"swap_interval", num(swapInterval)}}},
                {"envfx", {{"enabled", envOptions.enabled ? "true" : "false"}, {"quality", envOptions.quality, true},
                    {"time", num(envOptions.fixedTime)}, {"chest_path", envOptions.LegacyChestPath() ? "legacy" : "static_cache", true},
                    {"seed", num(envOptions.sceneSeed)}}},
                {"render_settings", {{"face_cull", faceCull && benchCam.projection == CAMERA_ORTHOGRAPHIC ? "true" : "false"},
                    {"shadow", shadows ? "true" : "false"}, {"dof", num(basePost ? dof : 0)},
                    {"haze", basePost && haze ? "true" : "false"}, {"cave_mood", cliCaveMood ? "true" : "false"},
                    {"camera_mode", num(cliCamMode)}}},
                {"cpu_submit_ms", Report::Stats(submitMs)}, {"gpu_ms", std::move(gpu)}, {"frame_ms", Report::Stats(frameMs)},
                {"draw_calls", {{"shadow_pass", num(measuredCounts.shadow)}, {"opaque_static", num(measuredCounts.opaque)},
                    {"envfx_static", num(measuredCounts.envfx)}, {"magma_far_static", num(measuredCounts.magmaFar)},
                    {"water_far_static", num(measuredCounts.waterFar)},
                    {"rigged", num(measuredCounts.rigged)},
                    {"chest_static", num(measuredCounts.chestStatic)}, {"chest_dynamic", num(measuredCounts.chestDynamic)},
                    {"envfx_particles", num(measuredCounts.particles)},
                    {"outline_mask", num(measuredOutlineMask)}, {"outline_filter", num(measuredOutlineFilter)},
                    {"postprocess", num(measuredCounts.postprocess)}, {"total", num(measuredCounts.Total())}}},
                {"estimated_memory", {{"cpu_bytes", num(memory.cpu)}, {"gpu_mesh_bytes", num(memory.mesh)},
                    {"gpu_texture_bytes", num(memory.texture)}, {"gpu_instance_bytes", num(memory.instance)}}},
            };
            if (envOptions.windAB)
            {
                for (size_t i = 0; i < windSamples.size(); ++i)
                {
                    const std::string name = i == 0 ? "wind_off" : "wind_on";
                    const auto& sample = windSamples[i];
                    report.groups.emplace_back(name + "_gpu_ms", Report::Stats(timer.alternating[i]));
                    report.groups.emplace_back(name + "_frame_ms", Report::Stats(sample.frames));
                    report.groups.emplace_back(name + "_cpu_submit_ms", Report::Stats(sample.cpu));
                    report.groups.emplace_back(name, Report::Fields{
                        {"shadow_calls", num(sample.counts.shadow)}, {"opaque_calls", num(sample.counts.opaque)},
                        {"envfx_calls", num(sample.counts.envfx)}, {"rigged_calls", num(sample.counts.rigged)},
                        {"particle_calls", num(sample.counts.particles)}, {"post_calls", num(sample.counts.postprocess)},
                        {"total_calls", num(sample.counts.Total())},
                        {"main_triangles", num(sample.tris)}, {"shadow_triangles", num(sample.shadowTris)}});
                }
            }
            // フレームごとの記録に、遅れて回収した GPU 時間（全体とパス別）を投入フレームで結び付ける。
            {
                std::vector<double> gpuByFrame(trace.size(), -1.0);
                std::vector<std::array<double, envfx::PassCount>> passByFrame(trace.size());
                std::vector<char> passKnown(trace.size(), 0);
                std::vector<double> startByFrame(trace.size(), -1.0);
                double startBase = -1.0;
                for (const auto& [f, ms] : timer.byFrame)
                    if (f >= 0 && f < static_cast<long long>(trace.size())) gpuByFrame[f] = ms;
                for (const auto& entry : passTimer.results)
                    if (entry.frame >= 0 && entry.frame < static_cast<long long>(trace.size()))
                    {
                        passByFrame[entry.frame] = entry.ms; passKnown[entry.frame] = 1;
                        startByFrame[entry.frame] = entry.startMs;
                        if (startBase < 0 || entry.startMs < startBase) startBase = entry.startMs;
                    }
                for (auto& start : startByFrame) if (start >= 0) start -= startBase;
                std::array<std::vector<double>, envfx::PassCount> passSamples;
                std::vector<double> keptGpu, keptSum, kcollect, kwind, ksim, kshadow, kmain, kcull, kvbo, kpost, kswap, ksync, kinflight, kwindCalc, kwindUpload;
                for (const auto& row : trace)
                {
                    if (!row.keep) continue;
                    const size_t i = static_cast<size_t>(row.frame);
                    if (gpuByFrame[i] >= 0) keptGpu.push_back(gpuByFrame[i]);
                    if (passKnown[i])
                    {
                        double sum = 0;
                        for (int pi = 0; pi < envfx::PassCount; ++pi) { passSamples[pi].push_back(passByFrame[i][pi]); sum += passByFrame[i][pi]; }
                        keptSum.push_back(sum);
                    }
                    kcollect.push_back(row.collect); kwind.push_back(row.wind); ksim.push_back(row.sim);
                    kshadow.push_back(row.shadow); kmain.push_back(row.main); kcull.push_back(row.cull);
                    kvbo.push_back(row.vbo); kpost.push_back(row.post); kswap.push_back(row.swap);
                    ksync.push_back(row.sync); kinflight.push_back(static_cast<double>(row.inflight));
                    kwindCalc.push_back(row.windCalc); kwindUpload.push_back(row.windUpload);
                }
                if (!envOptions.tracePath.empty())
                {
                    std::error_code ec;
                    if (envOptions.tracePath.has_parent_path()) fs::create_directories(envOptions.tracePath.parent_path(), ec);
                    std::ofstream out(envOptions.tracePath, std::ios::binary);
                    out << "frame,block,seg,cond,keep,frame_ms,gpu_ms,inflight,cpu_collect,cpu_wind,cpu_sim,cpu_shadow,"
                           "cpu_main,cpu_cull,cpu_vbo,cpu_post,cpu_swap,cpu_sync,gpu_t0_ms";
                    for (int pi = 0; pi < envfx::PassCount; ++pi) out << ",pass_" << envfx::PassNames[pi] << "_ms";
                    out << ",cpu_windcalc,cpu_windupload";   // E5b-1: 列は末尾に足す（既存の読み手を壊さない）
                    out << "\n";
                    for (const auto& row : trace)
                    {
                        const size_t i = static_cast<size_t>(row.frame);
                        out << row.frame << ',' << row.block << ',' << row.seg << ',' << row.cond << ',' << row.keep << ','
                            << num(row.frameMs) << ',' << num(gpuByFrame[i]) << ',' << row.inflight << ','
                            << num(row.collect) << ',' << num(row.wind) << ',' << num(row.sim) << ',' << num(row.shadow) << ','
                            << num(row.main) << ',' << num(row.cull) << ',' << num(row.vbo) << ',' << num(row.post) << ','
                            << num(row.swap) << ',' << num(row.sync) << ',' << num(startByFrame[i]);
                        for (int pi = 0; pi < envfx::PassCount; ++pi) out << ',' << num(passKnown[i] ? passByFrame[i][pi] : -1.0);
                        out << ',' << num(row.windCalc) << ',' << num(row.windUpload);
                        out << "\n";
                    }
                    if (!out) { std::cerr << "[ERROR] Failed to write " << envOptions.tracePath << "\n"; sceneExitCode = 1; }
                }
                // 実際に各フレームへ割り当てた条件から、ブロックごとの並び（"ABBA,BAAB,…"）を復元する。
                std::string abbaOrder;
                if (abba)
                {
                    std::vector<std::string> blocksOrder(static_cast<size_t>(envOptions.abbaBlocks), std::string(4, '?'));
                    for (const auto& row : trace)
                        if (row.block >= 0 && row.seg >= 0 && row.block < envOptions.abbaBlocks)
                            blocksOrder[static_cast<size_t>(row.block)][static_cast<size_t>(row.seg)] = row.cond;
                    for (size_t b = 0; b < blocksOrder.size(); ++b) abbaOrder += (b ? "," : "") + blocksOrder[b];
                }
                report.groups.emplace_back("bench_config", Report::Fields{
                    {"max_inflight", num(envOptions.maxInflight)}, {"finish", envOptions.finish ? "true" : "false"},
                    {"passes", envOptions.passes && passTimer.Supported() ? "true" : "false"},
                    {"abba_blocks", num(envOptions.abbaBlocks)}, {"aa", envOptions.abbaSame ? "true" : "false"},
                    {"segment_frames", num(envOptions.segmentFrames)}, {"discard_frames", num(envOptions.discardFrames)},
                    {"measured_frames", num(measuredFrames)}, {"target_fps", num(envOptions.targetFps)},
                    {"fence_pos", pacingCfg.BenchFencePos() == pacing::FencePos::After ? "after" : "before", true},
                    {"fence_wait", pacingCfg.ResolvedFenceWait() == pacing::FenceWait::Block ? "block" : (pacingCfg.ResolvedFenceWait() == pacing::FenceWait::Spin ? "spin" : "poll"), true},
                    {"loop_wall_s", num(envfx::ElapsedMs(benchLoopStart) / 1000.0)}, {"loop_process_cpu_s", num(GetProcessCpuSeconds() - benchCpu0)},
                    {"abba_order", abbaOrder, true}, {"outline", benchOutline ? "true" : "false"},
                    {"outline_mode", cliOutlineAb ? std::string("ab") : std::string(outline::ModeName(benchModeFor('A'))), true},
                    {"outline_ab", cliOutlineAb ? std::string(outline::ModeName(cliOutlineAbA)) + "," + outline::ModeName(cliOutlineAbB) : std::string(), true},
                    {"outline_targets_exist", anyOutlineTarget ? "true" : "false"},
                    {"wind_impl_a", cliWindImplAb ? envfx::WindImplName(cliWindImplAbA) : envfx::WindImplName(cliWindImpl), true},
                    {"wind_impl_b", cliWindImplAb ? envfx::WindImplName(cliWindImplAbB) : envfx::WindImplName(cliWindImpl), true},
                    {"wind_impl_ab", cliWindImplAb ? "true" : "false"},
                    {"wind_attribute_supported", windAttributeOk ? "true" : "false"},
                    {"trace", envOptions.tracePath.generic_u8string(), true}});
                {
                    const auto stat = [&](const char* key, size_t cond, long long value) { return Report::Field{std::string(key) + (cond ? "_b" : "_a"), num(value)}; };
                    Report::Fields shadowFields{
                        {"shadow_opt_a", shadowcull::OptionsName(cliShadowAb ? cliShadowAbA : cliShadowOpt), true},
                        {"shadow_opt_b", shadowcull::OptionsName(cliShadowAb ? cliShadowAbB : cliShadowOpt), true},
                        {"shadow_ab", cliShadowAb ? "true" : "false"},
                        {"ground_y", num(shadowGroundY)}};
                    for (size_t c = 0; c < 2; ++c)
                    {
                        const auto& st = shadowStatsByCond[c];
                        shadowFields.push_back(stat("static_total", c, st.staticTotal));
                        shadowFields.push_back(stat("static_in_light_box", c, st.staticInLightBox));
                        shadowFields.push_back(stat("static_drawn", c, st.staticDrawn));
                        shadowFields.push_back(stat("rigged_total", c, st.riggedTotal));
                        shadowFields.push_back(stat("rigged_drawn", c, st.riggedDrawn));
                    }
                    report.groups.emplace_back("shadow_opt", std::move(shadowFields));
                }
                report.groups.emplace_back("gl_info", Report::Fields{
                    {"glsl_version", GetViewerGlString(0x8B8C), true}, {"timestamp_bits", num(passTimer.counterBits)},
                    {"refresh_hz", num(GetMonitorRefreshRate(GetCurrentMonitor()))}});
                report.groups.emplace_back("pass_timer", Report::Fields{
                    {"supported", passTimer.Supported() ? "true" : "false"}, {"frames", num(passTimer.results.size())},
                    {"overflow_marks", num(passTimer.overflow)}, {"skipped_frames", num(passTimer.skipped)},
                    {"max_marks", num(envfx::PassTimer::MaxMarks)}});
                if (envOptions.passes && passTimer.Supported())
                {
                    for (int pi = 0; pi < envfx::PassCount; ++pi)
                        report.groups.emplace_back(std::string("pass_") + envfx::PassNames[pi] + "_ms", Report::Stats(passSamples[pi]));
                    report.groups.emplace_back("pass_sum_ms", Report::Stats(keptSum));
                }
                report.groups.emplace_back("gpu_kept_ms", Report::Stats(keptGpu));
                report.groups.emplace_back("cpu_collect_ms", Report::Stats(kcollect));
                report.groups.emplace_back("cpu_wind_ms", Report::Stats(kwind));
                report.groups.emplace_back("cpu_sim_ms", Report::Stats(ksim));
                report.groups.emplace_back("cpu_shadow_ms", Report::Stats(kshadow));
                report.groups.emplace_back("cpu_main_ms", Report::Stats(kmain));
                report.groups.emplace_back("cpu_cull_ms", Report::Stats(kcull));
                report.groups.emplace_back("cpu_vbo_ms", Report::Stats(kvbo));
                report.groups.emplace_back("cpu_windcalc_ms", Report::Stats(kwindCalc));
                report.groups.emplace_back("cpu_windupload_ms", Report::Stats(kwindUpload));
                report.groups.emplace_back("cpu_post_ms", Report::Stats(kpost));
                report.groups.emplace_back("cpu_swap_ms", Report::Stats(kswap));
                report.groups.emplace_back("cpu_sync_ms", Report::Stats(ksync));
                report.groups.emplace_back("inflight_frames", Report::Stats(kinflight));
            }
            if (!report.Write(envOptions.jsonPath, false))
            {
                std::cerr << "[ERROR] Failed to write " << envOptions.jsonPath << "\n";
                sceneExitCode = 1;
            }
            if (!report.Write(envOptions.csvPath, true))
            {
                std::cerr << "[ERROR] Failed to write " << envOptions.csvPath << "\n";
                sceneExitCode = 1;
            }
            std::cout << "[ENVFX BENCH] " << envOptions.mode << " | frames=" << frameMs.size()
                << " | GPU samples=" << timer.samples.size() << " | DC=" << measuredCounts.Total()
                << " | envfx DC=" << measuredCounts.envfx << "\n";
        }
        else if (benchVfx)
        {
            struct TierBenchSpec
            {
                const char* label;
                int vfxKind; // -1 = none
                int cells;
            };
            static const TierBenchSpec kTiers[5] = {
                { "baseline_no_vfx",   -1,                 0 },
                { "oni_spear_lv1_1x3", SVFX_ONI_BURST_1X3, 3 },
                { "oni_spear_lv2_3x3", SVFX_ONI_BURST_3X3, 9 },
                { "oni_spear_lv3_5x5", SVFX_ONI_BURST_5X5, 25 },
                { "oni_spear_lv4_9x9", SVFX_ONI_BURST_9X9, 81 }
            };

            int focusIdx = heroUnitIndices.empty()
                ? -1
                : heroUnitIndices[std::clamp(cliFocusUnit, 0, static_cast<int>(heroUnitIndices.size()) - 1)];
            Vector3 heroFoot = (focusIdx >= 0)
                ? Vector3{ riggedInsts[focusIdx].x, riggedInsts[focusIdx].y, riggedInsts[focusIdx].z }
                : target;
            Vector3 focusWorld = { heroFoot.x, heroFoot.y + 0.85f, heroFoot.z };
            float heroYaw = (focusIdx >= 0) ? riggedInsts[focusIdx].rotY : 180.0f;

            // Frame the entire 9x9 forward field cleanly so ALL spears are inside the viewport (true worst-case stress!)
            float yr = heroYaw * DEG2RAD;
            Vector3 fwd = { std::sin(yr), 0.0f, std::cos(yr) };
            Vector3 benchTarget = hasCamTargetArg
                ? camTargetArg
                : Vector3Add(heroFoot, Vector3Add(Vector3Scale(fwd, 4.5f), { 0.0f, 0.5f, 0.0f }));
            float benchOrtho = (lineupOrtho > 0.1f) ? lineupOrtho : 13.5f;
            Camera3D bCam = MakeQuarterViewCamera(benchTarget, benchOrtho, lineupCamYaw, lineupCamPitch);
            shaders.SetCaveMood(cliCaveMood);
            Color bgCol = cliCaveMood ? Color{ 9, 11, 18, 255 } : Color{ 30, 38, 52, 255 };

            for (const auto& tier : kTiers)
            {
                const int warmup = 18;
                const int measure = 150;
                std::vector<double> frameMs;
                frameMs.reserve(measure);
                int peakVox = 0;
                long long sumVox = 0;
                int peakVfxDC = 0;
                int lastSceneDC = 0;
                int peakGlows = 0;

                if (tier.vfxKind >= 0)
                {
                    sceneVfx.Trigger(tier.vfxKind, true, 202612u);
                }
                else
                {
                    sceneVfx.Stop();
                }

                WaitGpuFinish();
                auto prev = std::chrono::steady_clock::now();
                for (int it = 0; it < warmup + measure && !WindowShouldClose(); ++it)
                {
                    int dc = 0, vis = 0;
                    long long tris = 0;
                    const float zNear = static_cast<float>(RL_CULL_DISTANCE_NEAR);
                    const float zFar = static_cast<float>(RL_CULL_DISTANCE_FAR);

                    if (tier.vfxKind >= 0)
                    {
                        sceneVfx.Step(1.0f / 60.0f, heroFoot, heroYaw);
                        shaders.SetPointLights(sceneVfx.lightPos0, sceneVfx.lightCol0, sceneVfx.lightPow0,
                                               sceneVfx.lightPos1, sceneVfx.lightCol1, sceneVfx.lightPow1);
                    }
                    else
                    {
                        shaders.ClearPointLights();
                    }

                    if (hasChests)
                    {
                        chests.Update(chestFrameTime(it - warmup), poseChest);
                        setChestLights(focusWorld, tier.vfxKind >= 0 ? combatLights() : std::array<envfx::LocalLight, 2>{}, {});
                    }
                    prepareWind(bCam, chestFrameTime(it - warmup));
                    renderShadowPass(bCam.target, std::clamp(bCam.fovy * 1.65f, 18.0f, 44.0f), -1.0f);
                    shaders.SetShadowEnabled(true);
                    shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);

                    rlSetClipPlanes(zNear, zFar);
                    BeginTextureMode(sceneRt.rt);
                    ClearBackground(bgCol);
                    BeginMode3D(bCam);
                    CameraFrustum cfr = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                    drawStaticBatches(bCam, &cfr, true, dc, vis, tris);
                    drawRiggedInsts(-1.0f, dc, vis, tris);
                    if (hasEffects) drawChestFrame(bCam, cfr, true, chestFrameTime(it - warmup), dc, vis, tris);
                    if (tier.vfxKind >= 0)
                    {
                        sceneVfx.Draw(shaders.instancedStatic, shaders.instStatEnableLightingLoc, true, bCam);
                    }
                    EndMode3D();
                    EndTextureMode();

                    rlActiveTextureSlot(1);
                    rlDisableTexture();
                    rlActiveTextureSlot(0);

                    BeginDrawing();
                    ClearBackground(bgCol);
                    presentSceneWithDoF(sceneRt, bCam, focusWorld, 2, true, zNear, zFar);
                    DrawRectangle(14, 14, 840, 56, { 14, 18, 26, 220 });
                    DrawText(TextFormat("VFX STRESS BENCH: %s (%d cells) | VFX Vox: %d (%d DC)",
                        tier.label, tier.cells, sceneVfx.activeVoxelCount, sceneVfx.lastDrawCalls), 24, 22, 18, RAYWHITE);
                    DrawText(TextFormat("Total DC: %d | Glows: %d | FPS: %d | Full Shadow+DoF+Haze",
                        dc + sceneVfx.lastDrawCalls, sceneVfx.lastGlowCount, GetFPS()), 24, 46, 15, { 150, 225, 185, 255 });
                    EndDrawing();
                    WaitGpuFinish();

                    auto now = std::chrono::steady_clock::now();
                    double ms = std::chrono::duration<double, std::milli>(now - prev).count();
                    prev = now;
                    lastSceneDC = dc;
                    if (it >= warmup)
                    {
                        frameMs.push_back(ms);
                        peakVox = std::max(peakVox, sceneVfx.activeVoxelCount);
                        sumVox += sceneVfx.activeVoxelCount;
                        peakVfxDC = std::max(peakVfxDC, sceneVfx.lastDrawCalls);
                        peakGlows = std::max(peakGlows, sceneVfx.lastGlowCount);
                    }
                }

                double sum = std::accumulate(frameMs.begin(), frameMs.end(), 0.0);
                double avgMs = frameMs.empty() ? 0.0 : (sum / frameMs.size());
                double avgFps = (avgMs > 1e-6) ? (1000.0 / avgMs) : 0.0;
                std::sort(frameMs.begin(), frameMs.end());
                double p95Ms = frameMs.empty() ? 0.0 : frameMs[std::min(frameMs.size() - 1, static_cast<size_t>(frameMs.size() * 0.95))];
                size_t worstN = std::max<size_t>(1, frameMs.size() / 100);
                double worstSum = 0.0;
                for (size_t k = frameMs.size() - worstN; k < frameMs.size(); ++k) worstSum += frameMs[k];
                double p01LowFps = (worstSum > 1e-6) ? (1000.0 / (worstSum / worstN)) : 0.0;
                double avgVox = frameMs.empty() ? 0.0 : (static_cast<double>(sumVox) / frameMs.size());

                std::cout << "[VFX BENCH] " << std::left << std::setw(18) << tier.label
                          << " | cells=" << std::setw(2) << tier.cells
                          << " | peakVox=" << std::setw(4) << peakVox
                          << " | avgVox=" << std::fixed << std::setprecision(0) << std::setw(4) << avgVox
                          << " | vfxDC=" << peakVfxDC
                          << " | totalDC=" << (lastSceneDC + peakVfxDC)
                          << " | glows=" << std::setw(2) << peakGlows
                          << " | avgFPS=" << std::setprecision(1) << avgFps
                          << " | 1%low=" << p01LowFps
                          << " | avgMs=" << std::setprecision(2) << avgMs
                          << " | p95Ms=" << p95Ms << "\n";
            }
            shaders.SetCaveMood(false);
            shaders.SetShadowEnabled(false);
            shaders.ClearPointLights();
        }
        else if (benchScene)
        {
            auto runSceneBench = [&](const char* label, const Camera3D& bCam, bool useInstancing, bool useFaceCull, bool useFrustum, bool useFullFx) -> double {
                const int warmup = 20;
                const int measure = 180;
                std::vector<double> frameMs;
                frameMs.reserve(measure);
                int lastDC = 0, lastVis = 0;
                long long lastTris = 0;

                Vector3 focusPos = target;
                float casterYaw = 90.0f;
                if (!heroUnitIndices.empty())
                {
                    const auto& h0 = riggedInsts[heroUnitIndices[0]];
                    focusPos = { h0.x, h0.y + 0.85f, h0.z };
                    casterYaw = h0.rotY;
                }
                if (useFullFx)
                {
                    sceneVfx.SimulateToFraction(
                        heroUnitIndices.empty() ? target : Vector3{ riggedInsts[heroUnitIndices[0]].x, riggedInsts[heroUnitIndices[0]].y, riggedInsts[heroUnitIndices[0]].z },
                        casterYaw, 0.50f, SVFX_BENITSUKI_SLASH);
                }

                WaitGpuFinish();
                auto prev = std::chrono::steady_clock::now();
                for (int it = 0; it < warmup + measure && !WindowShouldClose(); ++it)
                {
                    int dc = 0, vis = 0;
                    long long tris = 0;
                    const float zNear = static_cast<float>(RL_CULL_DISTANCE_NEAR);
                    const float zFar = static_cast<float>(RL_CULL_DISTANCE_FAR);
                    if (hasChests) chests.Update(chestFrameTime(it - warmup), poseChest);
                    prepareWind(bCam, chestFrameTime(it - warmup));

                    if (useFullFx)
                    {
                        sceneVfx.Step(1.0f / 60.0f,
                            heroUnitIndices.empty() ? target : Vector3{ riggedInsts[heroUnitIndices[0]].x, riggedInsts[heroUnitIndices[0]].y, riggedInsts[heroUnitIndices[0]].z },
                            casterYaw);
                        shaders.SetPointLights(sceneVfx.lightPos0, sceneVfx.lightCol0, sceneVfx.lightPow0,
                                               sceneVfx.lightPos1, sceneVfx.lightCol1, sceneVfx.lightPow1);
                        if (hasChests) setChestLights(focusPos, combatLights(), {});
                        renderShadowPass(bCam.target, std::clamp(bCam.fovy * 1.65f, 18.0f, 44.0f), -1.0f);
                        shaders.SetShadowEnabled(true);
                        shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);

                        rlSetClipPlanes(zNear, zFar);
                        BeginTextureMode(sceneRt.rt);
                        ClearBackground({ 30, 38, 52, 255 });
                        BeginMode3D(bCam);
                        CameraFrustum cfr = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                        drawStaticBatches(bCam, useFrustum ? &cfr : nullptr, useFaceCull, dc, vis, tris);
                        drawRiggedInsts(-1.0f, dc, vis, tris);
                        if (hasEffects) drawChestFrame(bCam, cfr, useFrustum, chestFrameTime(it - warmup), dc, vis, tris);
                        sceneVfx.Draw(shaders.instancedStatic, shaders.instStatEnableLightingLoc, true, bCam);
                        EndMode3D();
                        EndTextureMode();

                        rlActiveTextureSlot(1);
                        rlDisableTexture();
                        rlActiveTextureSlot(0);

                        BeginDrawing();
                        ClearBackground({ 30, 38, 52, 255 });
                        presentSceneWithDoF(sceneRt, bCam, focusPos, 2, true, zNear, zFar);
                        DrawRectangle(14, 14, 760, 56, { 14, 18, 26, 215 });
                        DrawText(TextFormat("SCENE BENCH: %s | DC=%d | Vis=%d/%d", label, dc, vis, static_cast<int>(insts.size())), 24, 22, 18, RAYWHITE);
                        DrawText(TextFormat("Submitted Tris: %lld | FPS: %d | Shadow+DoF+VFX", tris, GetFPS()), 24, 46, 15, { 150, 225, 185, 255 });
                        EndDrawing();
                    }
                    else
                    {
                        shaders.SetShadowEnabled(false);
                        shaders.ClearPointLights();
                        if (hasChests) setChestLights(focusPos, {}, {});
                        rlSetClipPlanes(zNear, zFar);
                        BeginDrawing();
                        ClearBackground({ 30, 38, 52, 255 });
                        BeginMode3D(bCam);
                        if (useInstancing)
                        {
                            CameraFrustum cfr = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                            drawStaticBatches(bCam, useFrustum ? &cfr : nullptr, useFaceCull, dc, vis, tris);
                            drawRiggedInsts(-1.0f, dc, vis, tris);
                        }
                        else
                        {
                            drawLegacySingleAll(dc, vis, tris);
                            drawStaticBatches(bCam, nullptr, useFaceCull, dc, vis, tris, nullptr, -1.0, true);
                        }
                        if (hasEffects)
                        {
                            const auto cfr = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                            drawChestFrame(bCam, cfr, useFrustum, chestFrameTime(it - warmup), dc, vis, tris);
                        }
                        EndMode3D();
                        DrawRectangle(14, 14, 720, 56, { 14, 18, 26, 215 });
                        DrawText(TextFormat("SCENE BENCH: %s | DC=%d | Vis=%d/%d", label, dc, vis, static_cast<int>(insts.size())), 24, 22, 18, RAYWHITE);
                        DrawText(TextFormat("Submitted Tris: %lld | FPS: %d", tris, GetFPS()), 24, 46, 15, { 150, 225, 185, 255 });
                        EndDrawing();
                    }
                    WaitGpuFinish();

                    auto now = std::chrono::steady_clock::now();
                    double ms = std::chrono::duration<double, std::milli>(now - prev).count();
                    prev = now;
                    lastDC = dc;
                    lastVis = vis;
                    lastTris = tris;
                    if (it >= warmup) frameMs.push_back(ms);
                }
                shaders.SetShadowEnabled(false);
                shaders.ClearPointLights();

                double sum = std::accumulate(frameMs.begin(), frameMs.end(), 0.0);
                double avgMs = frameMs.empty() ? 0.0 : (sum / frameMs.size());
                double avgFps = (avgMs > 1e-6) ? (1000.0 / avgMs) : 0.0;
                std::sort(frameMs.begin(), frameMs.end());
                double p95Ms = frameMs.empty() ? 0.0 : frameMs[std::min(frameMs.size() - 1, static_cast<size_t>(frameMs.size() * 0.95))];
                size_t worstN = std::max<size_t>(1, frameMs.size() / 100);
                double worstSum = 0.0;
                for (size_t k = frameMs.size() - worstN; k < frameMs.size(); ++k) worstSum += frameMs[k];
                double p01LowFps = (worstSum > 1e-6) ? (1000.0 / (worstSum / worstN)) : 0.0;

                std::cout << "[SCENE BENCH] " << std::left << std::setw(32) << label
                          << " | DC=" << std::setw(4) << lastDC
                          << " | vis=" << lastVis << "/" << insts.size()
                          << " | tris=" << lastTris
                          << " | avgFPS=" << std::fixed << std::setprecision(1) << avgFps
                          << " | 1%low=" << p01LowFps
                          << " | avgMs=" << std::setprecision(3) << avgMs
                          << " | p95Ms=" << p95Ms << "\n";
                return avgMs;
            };

            double legacyMs = runSceneBench("legacy_single_draw", cam, false, false, false, false);
            double instMs = runSceneBench("persistent_instanced", cam, true, false, false, false);
            double faceMs = runSceneBench("instanced_6dir_face_cull", cam, true, true, false, false);
            Camera3D closeCam = MakeQuarterViewCamera(target, std::min(ortho, 9.5f), lineupCamYaw, lineupCamPitch);
            double culledMs = runSceneBench("inst_face_frustum_zoom", closeCam, true, true, true, false);
            double fullFxMs = runSceneBench("full_shadow_dof_vfx_zoom", closeCam, true, true, true, true);
            std::cout << "[SCENE BENCH SUMMARY] inst_speedup=" << std::fixed << std::setprecision(2)
                      << (instMs > 1e-6 ? legacyMs / instMs : 0.0) << "x"
                      << " | face_cull_speedup=" << (faceMs > 1e-6 ? legacyMs / faceMs : 0.0) << "x"
                      << " | closeup_speedup=" << (culledMs > 1e-6 ? legacyMs / culledMs : 0.0) << "x"
                      << " | full_fx_speedup=" << (fullFxMs > 1e-6 ? legacyMs / fullFxMs : 0.0) << "x\n";
        }
        else if (!outPngArg.empty() || envOptions.captureFrames)
        {
            RenderTexture2D capRt = LoadRenderTexture(screenW, screenH);
            std::string sub = subtitleArg;
            int vfxKind = ParseSceneVfxKind(vfxModeArg);
            int focusIdx = heroUnitIndices.empty()
                ? -1
                : heroUnitIndices[std::clamp(cliFocusUnit, 0, static_cast<int>(heroUnitIndices.size()) - 1)];
            Vector3 heroFoot = (focusIdx >= 0)
                ? Vector3{ riggedInsts[focusIdx].x, riggedInsts[focusIdx].y, riggedInsts[focusIdx].z }
                : target;
            Vector3 focusWorld = { heroFoot.x, heroFoot.y + 0.85f, heroFoot.z };
            float heroYaw = (focusIdx >= 0) ? riggedInsts[focusIdx].rotY : 180.0f;

            Camera3D capCam = cam;
            float zNear = static_cast<float>(RL_CULL_DISTANCE_NEAR);
            float zFar = static_cast<float>(RL_CULL_DISTANCE_FAR);
            int skipRig = -1;
            float overrideDofDist = -1.0f;
            if (cliCamMode == 1)
            {
                capCam = MakeTpsCamera(heroFoot, heroYaw + 12.0f, 22.0f, 5.2f);
                zNear = 0.10f; zFar = 220.0f;
            }
            else if (cliCamMode == 2)
            {
                capCam = MakeFpsCamera(heroFoot, heroYaw, -4.0f);
                zNear = 0.08f; zFar = 180.0f;
                skipRig = focusIdx;
                overrideDofDist = 4.6f;
            }

            Color bgCol = cliCaveMood ? Color{ 9, 11, 18, 255 } : Color{ 30, 38, 52, 255 };

            const auto captureFrame = [&](double envTime, const std::string& output) {
                prepareWind(capCam, envOptions.fixedTime >= 0 ? envOptions.fixedTime : envTime);
                shaders.SetCaveMood(cliCaveMood);
                if (vfxKind >= 0)
                {
                    sceneVfx.SimulateToFraction(heroFoot, heroYaw, cliVfxFrac, vfxKind);
                    shaders.SetPointLights(sceneVfx.lightPos0, sceneVfx.lightCol0, sceneVfx.lightPow0,
                                           sceneVfx.lightPos1, sceneVfx.lightCol1, sceneVfx.lightPow1);
                }
                else if (cliCaveMood)
                {
                    shaders.SetPointLights(
                        { focusWorld.x, focusWorld.y + 1.1f, focusWorld.z }, { 1.0f, 0.74f, 0.42f }, 2.2f,
                        { capCam.target.x, capCam.target.y + 1.8f, capCam.target.z }, { 0.42f, 0.78f, 1.0f }, 1.25f);
                }
                if (hasChests)
                {
                    chests.Update(envTime, poseChest);
                    std::array<envfx::LocalLight, 2> combat{}, cave{};
                    if (vfxKind >= 0) combat = combatLights();
                    if (cliCaveMood) cave = {{{{focusWorld.x, focusWorld.y + 1.1f, focusWorld.z}, {1.0f, 0.74f, 0.42f}, 2.2f},
                        {{capCam.target.x, capCam.target.y + 1.8f, capCam.target.z}, {0.42f, 0.78f, 1.0f}, 1.25f}}};
                    setChestLights(focusWorld, combat, cave);
                }
                if (cliShadow)
                {
                    float sSpan = (cliCamMode == 0) ? std::clamp(capCam.fovy * 1.65f, 18.0f, 52.0f) : 26.0f;
                    setShadowView(capCam);
                    renderShadowPass(cliCamMode == 0 ? capCam.target : heroFoot, sSpan, -1.0f);
                    std::cout << "[SHADOW OPT] " << shadowcull::OptionsName(shadowOpts) << " | static " << shadowStats.staticDrawn << "/"
                              << shadowStats.staticInLightBox << " (of " << shadowStats.staticTotal << ") | rigged " << shadowStats.riggedDrawn
                              << "/" << shadowStats.riggedTotal << "\n";
                    shaders.SetShadowEnabled(true);
                    shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);
                }
                else
                {
                    shaders.SetShadowEnabled(false);
                }

                if (sub.empty())
                {
                    static const char* kCamModeNames[3] = { "Quarter-View", "TPS Follow", "FPS Eye-Level" };
                    std::ostringstream oss;
                    oss << insts.size() << " instances | " << totalTris << " tris | " << kCamModeNames[cliCamMode];
                    if (cliShadow) oss << " | Shadow";
                    if (cliDofLevel > 0) oss << " | DoF L" << cliDofLevel;
                    if (vfxKind >= 0) oss << " | VFX: " << GetSceneVfxName(vfxKind);
                    sub = oss.str();
                }
                int dc = 0, vis = 0;
                long long visTris = 0;
                bool needPost = (cliDofLevel > 0 || cliHaze);
                // E5b-O: targets はシーン深度を共有するので、DoF・Haze が無くても sceneRt 経由にする。
                const bool capTargets = cliSceneOutline && cliOutlineMode == outline::Mode::Targets && anyOutlineTarget && sceneRt.loaded;
                const bool needScene = needPost || capTargets || (weatherFrameActive && sceneRt.loaded);

                rlSetClipPlanes(zNear, zFar);
                BeginTextureMode(needScene ? sceneRt.rt : capRt);
                ClearBackground(bgCol);
                BeginMode3D(capCam);
                CameraFrustum cfr = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                drawStaticBatches(capCam, (cliCamMode != 0) ? &cfr : nullptr, true, dc, vis, visTris,
                                  nullptr, envOptions.captureFrames ? envTime : -1.0);
                drawRiggedInsts(-1.0f, dc, vis, visTris, skipRig);
                const std::function<void()> capMaskHook = [&]() { if (capTargets) outlineTargetsMask(sceneRt.rt.id, -1.0f, skipRig); };
                if (hasEffects) drawChestFrame(capCam, cfr, true, envTime, dc, vis, visTris, nullptr, capMaskHook);
                else capMaskHook();
                if (vfxKind >= 0)
                {
                    sceneVfx.Draw(shaders.instancedStatic, shaders.instStatEnableLightingLoc, true, capCam);
                }
                EndMode3D();
                if (!needScene && !gNoCaptureHud)
                {
                    DrawRectangle(14, 14, 920, 62, { 14, 18, 26, 210 });
                    DrawText(titleArg.c_str(), 26, 22, 20, RAYWHITE);
                    DrawText(sub.c_str(), 26, 48, 15, { 150, 225, 185, 255 });
                }
                EndTextureMode();
                rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);

                if (cliShadow)
                {
                    rlActiveTextureSlot(1);
                    rlDisableTexture();
                    rlActiveTextureSlot(0);
                }

                if (needScene)
                {
                    BeginTextureMode(capRt);
                    ClearBackground(bgCol);
                    Vector3 dofAnchor = (cliCamMode == 0 && Vector3Distance(capCam.target, focusWorld) > 10.0f) ? capCam.target : focusWorld;
                    if (needPost) presentSceneWithDoF(sceneRt, capCam, dofAnchor, cliDofLevel, cliHaze, zNear, zFar, overrideDofDist,
                        float(envfx::WeatherHazeIntensity(weather, weatherFrameActive, weatherState.snow)),
                        float(envfx::WeatherFogDensity(weather, weatherEnabled && !envOptions.weatherOff && shaders.envfxLive, weatherState.fog)));
                    else presentScenePlain(sceneRt);
                    drawWeather(capCam, zNear, zFar, cliHaze,
                        float(envfx::WeatherFogDensity(weather, weatherEnabled && !envOptions.weatherOff && shaders.envfxLive, weatherState.fog)));
                    if (!gNoCaptureHud)
                    {
                        DrawRectangle(14, 14, 920, 62, { 14, 18, 26, 210 });
                        DrawText(titleArg.c_str(), 26, 22, 20, RAYWHITE);
                        DrawText(sub.c_str(), 26, 48, 15, { 150, 225, 185, 255 });
                    }
                    EndTextureMode();
                }

                shaders.SetCaveMood(false);
                shaders.SetShadowEnabled(false);
                shaders.ClearPointLights();
                if (cliSceneOutline && cliOutlineMode == outline::Mode::Legacy) compositeSceneOutline(&capRt, capCam, zNear, zFar, skipRig);
                else if (capTargets)
                {
                    BeginTextureMode(capRt);
                    outlineTargetsFilter();
                    EndTextureMode();
                }

                Image img = LoadImageFromTexture(capRt.texture);
                ImageFlipVertical(&img);
                const bool saved = ExportImage(img, output.c_str());
                UnloadImage(img);
                if (!saved)
                {
                    std::cerr << "[ERROR] Could not save " << output << "\n";
                    return false;
                }
                std::cout << "[CAPTURE] Saved " << output << " (DC=" << dc
                          << ", vfx_vox=" << sceneVfx.activeVoxelCount
                          << ", vfx_dc=" << sceneVfx.lastDrawCalls
                          << ", submitted_tris=" << visTris << "/" << totalTris << ")\n";
                return true;
            };
            const auto directory = envOptions.captureFrames ? envOptions.captureDir : fs::path(outPngArg).parent_path();
            std::error_code captureError;
            if (!directory.empty()) fs::create_directories(directory, captureError);
            if (captureError)
            {
                std::cerr << "[ERROR] Could not create capture directory: " << captureError.message() << "\n";
                sceneExitCode = 1;
            }
            else
            {
                const int frames = std::max(1, envOptions.captureFrames);
                const double start = envOptions.captureFrames || envOptions.fixedTime < 0 ? envOptions.captureStart : envOptions.fixedTime;
                const Vector3 capturePanStart = capCam.target;
                for (int frame = 0; frame < frames; ++frame)
                {
                    if (envOptions.capturePanEndSpecified && frames > 1)
                    {
                        const float progress = float(frame) / float(frames - 1);
                        const Vector3 nextTarget = {
                            Lerp(capturePanStart.x, envOptions.capturePanEnd[0], progress),
                            Lerp(capturePanStart.y, envOptions.capturePanEnd[1], progress),
                            Lerp(capturePanStart.z, envOptions.capturePanEnd[2], progress) };
                        const Vector3 delta = Vector3Subtract(nextTarget, capCam.target);
                        capCam.target = nextTarget;
                        capCam.position = Vector3Add(capCam.position, delta);
                    }
                    if (capCam.projection == CAMERA_ORTHOGRAPHIC && frames > 1 && envOptions.captureOrthoEnd > 0)
                        capCam.fovy = Lerp(cam.fovy, envOptions.captureOrthoEnd, float(frame) / float(frames - 1));
                    const std::string output = envOptions.captureFrames ?
                        (directory / TextFormat("frame_%06d.png", frame)).string() : outPngArg;
                    if (!captureFrame(start + frame / envOptions.captureFps, output))
                    {
                        sceneExitCode = 1;
                        break;
                    }
                    if (envOptions.captureFrames) PollInputEvents();
                }
            }
            UnloadRenderTexture(capRt);
        }
        else
        {
            // Interactive Playable Exploration Mode:
            // - WASD/Arrows move the active character (+ Shift dash, automatic stair climbing & collision, partner AI follow!)
            // - [P] cycles Camera Mode: Quarter-View (Ortho) -> TPS Over-Shoulder -> FPS Eye-Level!
            // - Unit-Tracking DoF + 2048px Tracking Shadow Map + Cave/Day Mood + 8 Unit/Dragon VFX + Chests!
            int camMode = cliCamMode; // 0=Quarter, 1=TPS, 2=FPS
            int heroSlot = heroUnitIndices.empty() ? -1 : std::clamp(cliFocusUnit, 0, static_cast<int>(heroUnitIndices.size()) - 1);
            int focusUnitIdx = (heroSlot >= 0) ? heroUnitIndices[heroSlot] : -1;

            Vector3 curTarget = (focusUnitIdx >= 0)
                ? Vector3{ riggedInsts[focusUnitIdx].x, riggedInsts[focusUnitIdx].y + 0.7f, riggedInsts[focusUnitIdx].z }
                : target;
            float curOrtho = ortho;
            float curYaw = lineupCamYaw;
            float curPitch = lineupCamPitch;
            float viewYaw = (focusUnitIdx >= 0) ? riggedInsts[focusUnitIdx].rotY : 180.0f;
            float tpsPitch = 22.0f;
            float tpsDist = 5.2f;
            float fpsPitch = -4.0f;
            bool quarterFreePan = false;

            bool useInstancing = true;
            bool useFaceCull = true;
            bool useCulling = true;
            bool lightingOn = true;
            bool celOn = true;
            bool shadowOn = true;
            int dofLevel = 2; // 0=OFF, 1=Low, 2=Mid, 3=High
            bool hazeOn = true;
            // E5b-O: 輪郭線のモード（--outline-mode。N キーで targets → legacy → off を切り替える）。起動時が off なら、RT・シェーダーは確保しない。
            outline::Mode outlineModeNow = cliOutlineMode;
            const outline::Mode savedOutlineMode = outlineModeNow;
            OutlineBenchCache outlineLegacyCache;
            bool outlineLegacyReady = false;
            const auto ensureOutlineLegacy = [&]() {
                if (outlineLegacyReady) return;
                const auto dir = repoRoot / "viewer" / "shaders";
                outlineLegacyCache.mask = LoadShader((dir / "voxel_lit.vs").string().c_str(), (dir / "scene_outline_mask.fs").string().c_str());
                outlineLegacyCache.target = LoadRenderTexture(screenW, screenH);
                outlineLegacyReady = true;
            };
            if (outlineModeNow == outline::Mode::Targets && anyOutlineTarget && sceneRt.loaded) outlineTargets.Ensure(sceneRt);
            if (outlineModeNow == outline::Mode::Legacy && anyOutlineFlag) ensureOutlineLegacy();
            int outlineMaskCallsMax = 0, outlineFilterCallsMax = 0;
            // D4: ウォームアップ後だけの回数（ウォームアップは全モードを一巡するので、通常フレームの値は別に持つ）
            int outlineMaskCallsPost = 0, outlineFilterCallsPost = 0, outlineMaskCallsLast = 0, outlineFilterCallsLast = 0;
            bool caveMood = cliCaveMood;
            bool chestsOpened = false;
            bool uncappedFps = false;
            bool envfxLive = envOptions.enabled && (sceneHasEnvfx || weatherEnabled); // [X] で切替

            int curVfxKind = (ParseSceneVfxKind(vfxModeArg) >= 0)
                ? ParseSceneVfxKind(vfxModeArg)
                : ((focusUnitIdx >= 0) ? defaultVfxForPath(riggedInsts[focusUnitIdx].path) : SVFX_BENITSUKI_SLASH);
            bool vfxOn = (ParseSceneVfxKind(vfxModeArg) >= 0);
            if (vfxOn) sceneVfx.Trigger(curVfxKind, true);
            shaders.SetCaveMood(caveMood);

            float animT = 0.0f;
            float attackTimer = 0.0f;

            // ---- E5b-P: 固定時間刻みのシミュレーション + 描画補間 + フレームペーシング ----
            // ゲーム状態（ヒーロー・味方の移動、アニメ状態、攻撃タイマー、VFX の粒子）は 1/60 s の固定刻みで進め、
            // 描画は「前回と今回の姿勢」を alpha で補間する。時刻の純関数（リグのアニメ・風・水・マグマ・宝箱）は補間後の表示時刻を渡す。
            // 視点（カメラ操作・追従）は状態ではなくビューなので、実時間 dt で毎描画フレーム動かす（入力の遅れを増やさない）。
            pacing::FixedStepClock simClock;
            const bool legacyDt = pacingCfg.VariableDt();       // --pacing legacy: 旧既定の可変 dt（固定刻みも補間も使わない）
            double legacyAnimT = 0.0, legacySimTime = 0.0;      // legacy のアニメ時刻とゲーム時間（可変 dt の積算）
            long long legacySteps = 0;
            const double envClockBase = GetTime();
            envfx::FrameLimiter limiter(pacingCfg.ResolvedInflight(), false, pacingCfg.ProductFencePos(), pacingCfg.ResolvedFenceWait());
            if (pacingCfg.ResolvedInflight() > 0 && !limiter.Supported())
                std::cerr << "[WARNING] fence sync is unavailable; --max-inflight is ignored\n";
            struct HeroPose { float x = 0, y = 0, z = 0, rotY = 0; };
            std::vector<HeroPose> prevPose(heroUnitIndices.size()), currPose(heroUnitIndices.size());
            const auto capturePose = [&](std::vector<HeroPose>& out) {
                for (size_t k = 0; k < heroUnitIndices.size(); ++k)
                {
                    const auto& r = riggedInsts[heroUnitIndices[k]];
                    out[k] = { r.x, r.y, r.z, r.rotY };
                }
            };
            const auto applyPose = [&](const std::vector<HeroPose>& from, const std::vector<HeroPose>* to, float alpha) {
                for (size_t k = 0; k < heroUnitIndices.size(); ++k)
                {
                    auto& r = riggedInsts[heroUnitIndices[k]];
                    const HeroPose& a = from[k];
                    const HeroPose& b = to ? (*to)[k] : a;
                    r.x = pacing::Lerp(a.x, b.x, alpha);
                    r.y = pacing::Lerp(a.y, b.y, alpha);
                    r.z = pacing::Lerp(a.z, b.z, alpha);
                    r.rotY = pacing::LerpAngleDeg(a.rotY, b.rotY, alpha);
                }
            };
            capturePose(prevPose);
            capturePose(currPose);
            bool heroMovedSim = false;
            bool showPaceGraph = pacingCfg.graph;
            std::array<float, 240> frameHistory{};
            size_t frameHistoryPos = 0;
            const bool paceReport = pacingCfg.reportFrames > 0;
            envfx::GpuTimer paceGpu;
            envfx::CpuSections paceCpu;
            if (paceReport) envfx::gCpuSections = &paceCpu;
            struct PaceRow
            {
                double frameMs = 0, collect = 0, wind = 0, sim = 0, shadow = 0, main = 0, cull = 0, vbo = 0, post = 0, swap = 0, sync = 0;
                double windCalc = 0, windUpload = 0;
                int steps = 0, inflight = 0;
            };
            std::vector<PaceRow> paceRows;
            if (paceReport) paceRows.reserve(static_cast<size_t>(pacingCfg.reportFrames));
            double paceCpu0 = GetProcessCpuSeconds();
            const auto loopEpoch = envfx::Clock::now();
            auto paceWall0 = loopEpoch;
            long long loopFrame = 0;
            int maxStepsInFrame = 0;

            // ---- E5b-P 検品 C3: ウォームアップ ----
            // 描画ループの最初の K フレームは、ゲーム時間を進めずに描く（ローディング表示の裏）。初回描画の長いフレーム
            // （シェーダー・バッファの初回使用。76〜88 ms）と、初回だけ通る経路（VFX の各種・DoF の各段・洞窟・攻撃/歩行クリップ）を、
            // ここで済ませる。終わったら GPU の仕事を空にして時計・計測の基準を取り直す。統計はその後の全フレームから数える。
            pacing::WarmupTimeline timeline(pacingCfg.ResolvedWarmupFrames());
            constexpr int kWarmupVfxSteps = 30; // 0.5 s 分。Oni 系は startT = 0.05〜0.08 s、breath は口元の発生まで少しかかるので、粒子が出るまで進める
            std::vector<double> warmupMs;
            std::vector<std::pair<int, int>> warmupVfxVoxels; // ウォームアップの各フレームで実際に描かれた VFX の（ボクセル数, ドローコール数）。両方 0 の種類は温まっていない
            const int warmupTotal = pacingCfg.ResolvedWarmupFrames();
            const int savedDof = dofLevel;
            const bool savedHaze = hazeOn, savedCave = caveMood, savedVfxOn = vfxOn;
            const int savedVfxKind = curVfxKind;
            std::vector<int> savedClips;
            for (int hi : heroUnitIndices) savedClips.push_back(riggedInsts[hi].clip);
            for (int ci : chestIndices) savedClips.push_back(riggedInsts[ci].clip);
            double warmupWallMs = 0.0;
            // ---- C5 の実験: 自前の FPS 上限の待ち（最後の N ms をスピン）。未指定なら raylib の SetTargetFPS のまま ----
            pacing::FrameDeadline capDeadline;
            const bool ownFpsWait = pacingCfg.OwnFpsWait() && pacingCfg.ResolvedFpsCap() > 0;
            if (ownFpsWait) SetTargetFPS(0);
            const int swapIntervalNow = envfx::QuerySwapInterval();

            while (!WindowShouldClose())
            {
                const auto loopTop = envfx::Clock::now();
                const bool warming = timeline.Warming();
                const int warmIndex = warmupTotal - timeline.FramesLeft();
                const double realDt = timeline.BeginFrame(std::chrono::duration<double>(loopTop - loopEpoch).count());
                PaceRow paceRow;
                auto lapMark = loopTop;
                const auto lap = [&](double& out) {
                    const auto now = envfx::Clock::now();
                    out = std::chrono::duration<double, std::milli>(now - lapMark).count();
                    lapMark = now;
                };
                if (paceReport && !warming) { paceCpu = {}; paceGpu.BeginFrame(loopFrame, true); }
                lap(paceRow.collect);
                // 前フレームで補間した姿勢を、シミュレーション上の姿勢（今回）へ戻してから、入力・イベント・固定更新を行う。
                applyPose(currPose, nullptr, 0.0f);
                pacing::StepResult stepResult;
                float dt = std::min(static_cast<float>(realDt), 0.05f); // 視点用の実時間 dt（ゲーム状態は固定刻み。legacy は状態にも使う）
                if (legacyDt)
                {
                    // 旧既定: 毎描画フレーム 1 回、可変 dt（上限 0.05 s）で更新する。補間なし（alpha = 1 で今回の姿勢をそのまま使う）。
                    stepResult.steps = warming ? 0 : 1;
                    stepResult.alpha = 1.0;
                    legacyAnimT += dt;
                    animT = static_cast<float>(legacyAnimT);
                }
                else
                {
                    stepResult = simClock.Advance(realDt);
                    animT = static_cast<float>(simClock.DisplayTime());
                }
                paceRow.steps = stepResult.steps;
                if (!warming) maxStepsInFrame = std::max(maxStepsInFrame, stepResult.steps);
                if (warming)
                {
                    // ウォームアップの状態（終わりで元へ戻す）: DoF の各段・洞窟・VFX の全種類・クリップ（待機/歩行/攻撃/宝箱の開閉）。
                    dofLevel = warmIndex % 4;
                    hazeOn = true;
                    caveMood = (warmIndex % 5) == 1;
                    shaders.SetCaveMood(caveMood);
                    curVfxKind = warmIndex % SVFX_COUNT;
                    vfxOn = true;
                    sceneVfx.Trigger(curVfxKind, true);
                    for (int hi : heroUnitIndices) riggedInsts[hi].clip = warmIndex % 3;
                    for (int ci : chestIndices) riggedInsts[ci].clip = (warmIndex % 2) ? 2 : 0;
                    // 輪郭線: targets / legacy / off の各経路（マスク FBO・シェーダー・RT の初回確保を含む）を順に通す。起動時が off のときは通さない。
                    if (savedOutlineMode != outline::Mode::Off)
                    {
                        static const outline::Mode kWarmModes[3] = {outline::Mode::Targets, outline::Mode::Legacy, outline::Mode::Off};
                        outlineModeNow = kWarmModes[warmIndex % 3];
                        if (outlineModeNow == outline::Mode::Legacy && anyOutlineFlag) ensureOutlineLegacy();
                    }
                }

                if (IsKeyPressed(KEY_P))
                {
                    camMode = (camMode + 1) % 3;
                    quarterFreePan = false;
                    if (focusUnitIdx >= 0 && (camMode == 1 || camMode == 2))
                    {
                        viewYaw = riggedInsts[focusUnitIdx].rotY;
                    }
                }
                if (IsKeyPressed(KEY_I)) useInstancing = !useInstancing;
                if (IsKeyPressed(KEY_C)) useFaceCull = !useFaceCull;
                if (IsKeyPressed(KEY_F)) useCulling = !useCulling;
                if (IsKeyPressed(KEY_L)) { lightingOn = !lightingOn; shaders.SetLighting(lightingOn); }
                if (IsKeyPressed(KEY_T)) { celOn = !celOn; shaders.SetCelShading(celOn); }
                if (IsKeyPressed(KEY_G)) shadowOn = !shadowOn;
                if (IsKeyPressed(KEY_D)) dofLevel = (dofLevel + 1) % 4;
                if (IsKeyPressed(KEY_H)) hazeOn = !hazeOn;
                if (IsKeyPressed(KEY_M)) { caveMood = !caveMood; shaders.SetCaveMood(caveMood); }
                if (IsKeyPressed(KEY_U)) { uncappedFps = !uncappedFps; if (!ownFpsWait) SetTargetFPS(uncappedFps ? 0 : (pacingCfg.ResolvedFpsCap() > 0 ? pacingCfg.ResolvedFpsCap() : 60)); }
                if (IsKeyPressed(KEY_F3)) showPaceGraph = !showPaceGraph;
                if (IsKeyPressed(KEY_N))
                {
                    outlineModeNow = outline::NextMode(outlineModeNow);
                    if (outlineModeNow == outline::Mode::Legacy && anyOutlineFlag) ensureOutlineLegacy();
                }
                if (IsKeyPressed(KEY_X) && envOptions.enabled && (sceneHasEnvfx || weatherEnabled)) { envfxLive = !envfxLive; shaders.SetEnvfxEnabled(envfxLive); }
                if ((sceneHasFoliage || sceneHasGrass || weatherEnabled) && IsKeyPressed(KEY_Y)) {
                    const double now = envOptions.fixedTime >= 0 ? envOptions.fixedTime : (legacyDt ? GetTime() : envClockBase + simClock.DisplayTime());
                    if (weatherEnabled) {
                        const float current = windInteractive || envOptions.windSpeedSpecified ? windSpeed : float(weather.timeline.At(now).windSpeed);
                        windAnchorPhase = windInteractive ? windAnchorPhase + (now - windAnchorTime) * (0.8 + 0.05 * windSpeed)
                            : envOptions.windSpeedSpecified ? now * (0.8 + 0.05 * windSpeed) : weather.timeline.WindTime(now);
                        windAnchorTime = now; windInteractive = true; windSpeed = current;
                    }
                    windSpeed = windSpeed <= 0 ? 4.0f : windSpeed < 8.0f ? 8.0f : 0.0f;
                }

                const double envTime = hasEffects ? (legacyDt ? GetTime() - envClockBase : simClock.DisplayTime()) : 0.0;
                if (hasChests && IsKeyPressed(KEY_O)) chests.ToggleAll(envTime);
                if (IsKeyPressed(KEY_O) && !chestIndices.empty())
                {
                    // Toggle nearby chest (< 2.4m) if standing next to one, else toggle all chests!
                    int nearCi = -1;
                    if (focusUnitIdx >= 0)
                    {
                        float bestD = 2.4f;
                        const auto& h = riggedInsts[focusUnitIdx];
                        for (int ci : chestIndices)
                        {
                            float d = std::hypot(riggedInsts[ci].x - h.x, riggedInsts[ci].z - h.z);
                            if (d < bestD) { bestD = d; nearCi = ci; }
                        }
                    }
                    if (nearCi >= 0)
                    {
                        riggedInsts[nearCi].clip = (riggedInsts[nearCi].clip == 2) ? 0 : 2;
                    }
                    else
                    {
                        chestsOpened = !chestsOpened;
                        for (int ci : chestIndices) riggedInsts[ci].clip = chestsOpened ? 2 : 0;
                    }
                }

                if (IsKeyPressed(KEY_TAB) && !heroUnitIndices.empty())
                {
                    heroSlot = (heroSlot + 1) % static_cast<int>(heroUnitIndices.size());
                    focusUnitIdx = heroUnitIndices[heroSlot];
                    curVfxKind = defaultVfxForPath(riggedInsts[focusUnitIdx].path);
                    viewYaw = riggedInsts[focusUnitIdx].rotY;
                    quarterFreePan = false;
                    if (vfxOn) sceneVfx.Trigger(curVfxKind, true);
                }
                auto triggerOniTier = [&](int tierKind) {
                    curVfxKind = tierKind;
                    vfxOn = true;
                    sceneVfx.Trigger(curVfxKind, true);
                    attackTimer = 0.85f;
                    if (focusUnitIdx >= 0) riggedInsts[focusUnitIdx].clip = 2;
                };
                if (IsKeyPressed(KEY_ONE))   triggerOniTier(SVFX_ONI_BURST_1X3);
                if (IsKeyPressed(KEY_TWO))   triggerOniTier(SVFX_ONI_BURST_3X3);
                if (IsKeyPressed(KEY_THREE)) triggerOniTier(SVFX_ONI_BURST_5X5);
                if (IsKeyPressed(KEY_FOUR))  triggerOniTier(SVFX_ONI_BURST_9X9);

                if (IsKeyPressed(KEY_V))
                {
                    vfxOn = !vfxOn;
                    if (vfxOn) sceneVfx.Trigger(curVfxKind, true);
                    else sceneVfx.Stop();
                }
                if (IsKeyPressed(KEY_B))
                {
                    curVfxKind = (curVfxKind + 1) % SVFX_COUNT;
                    vfxOn = true;
                    sceneVfx.Trigger(curVfxKind, true);
                }
                if (IsKeyPressed(KEY_SPACE))
                {
                    vfxOn = true;
                    sceneVfx.Trigger(curVfxKind, false);
                    attackTimer = 0.85f;
                    if (focusUnitIdx >= 0) riggedInsts[focusUnitIdx].clip = 2;
                }
                if (IsKeyPressed(KEY_R))
                {
                    quarterFreePan = false;
                    curOrtho = ortho;
                    curYaw = lineupCamYaw;
                    curPitch = lineupCamPitch;
                    tpsDist = 5.2f; tpsPitch = 22.0f; fpsPitch = -4.0f;
                    if (focusUnitIdx >= 0)
                    {
                        curTarget = { riggedInsts[focusUnitIdx].x, riggedInsts[focusUnitIdx].y + 0.7f, riggedInsts[focusUnitIdx].z };
                        viewYaw = riggedInsts[focusUnitIdx].rotY;
                    }
                }
                if (IsKeyPressed(KEY_F12)) TakeScreenshot("quarter_scene_shot.png");

                // Camera rotation & zoom inputs (mode-aware!)
                Vector2 mDelta = GetMouseDelta();
                if (camMode == 0)
                {
                    if (IsKeyDown(KEY_Q)) curYaw -= 65.0f * dt;
                    if (IsKeyDown(KEY_E)) curYaw += 65.0f * dt;
                    if (IsMouseButtonDown(MOUSE_BUTTON_LEFT))
                    {
                        curYaw -= mDelta.x * 0.35f;
                        curPitch = std::clamp(curPitch + mDelta.y * 0.25f, 14.0f, 80.0f);
                    }
                    if (IsMouseButtonDown(MOUSE_BUTTON_RIGHT) || IsMouseButtonDown(MOUSE_BUTTON_MIDDLE))
                    {
                        quarterFreePan = true;
                        float yr = curYaw * DEG2RAD;
                        Vector3 fwdQ = { -std::sin(yr), 0.0f, -std::cos(yr) };
                        Vector3 rightQ = { std::cos(yr), 0.0f, -std::sin(yr) };
                        float dragScale = curOrtho / static_cast<float>(screenH);
                        curTarget = Vector3Subtract(curTarget, Vector3Scale(rightQ, mDelta.x * dragScale));
                        curTarget = Vector3Add(curTarget, Vector3Scale(fwdQ, mDelta.y * dragScale / std::max(0.25f, std::sin(curPitch * DEG2RAD))));
                    }
                    float wheel = GetMouseWheelMove();
                    if (std::fabs(wheel) > 0.001f) curOrtho = std::clamp(curOrtho * (1.0f - wheel * 0.1f), 2.5f, 95.0f);
                }
                else if (camMode == 1)
                {
                    if (IsKeyDown(KEY_Q)) viewYaw += 85.0f * dt;
                    if (IsKeyDown(KEY_E)) viewYaw -= 85.0f * dt;
                    if (IsMouseButtonDown(MOUSE_BUTTON_LEFT) || IsMouseButtonDown(MOUSE_BUTTON_RIGHT))
                    {
                        viewYaw -= mDelta.x * 0.35f;
                        tpsPitch = std::clamp(tpsPitch + mDelta.y * 0.25f, 6.0f, 68.0f);
                    }
                    float wheel = GetMouseWheelMove();
                    if (std::fabs(wheel) > 0.001f) tpsDist = std::clamp(tpsDist * (1.0f - wheel * 0.1f), 2.2f, 16.0f);
                }
                else // FPS Eye-Level
                {
                    if (IsKeyDown(KEY_Q)) viewYaw += 90.0f * dt;
                    if (IsKeyDown(KEY_E)) viewYaw -= 90.0f * dt;
                    if (IsMouseButtonDown(MOUSE_BUTTON_LEFT) || IsMouseButtonDown(MOUSE_BUTTON_RIGHT))
                    {
                        viewYaw -= mDelta.x * 0.32f;
                        fpsPitch = std::clamp(fpsPitch - mDelta.y * 0.24f, -45.0f, 55.0f);
                    }
                }

                // WASD / Arrow keys: Move the active character! (or pan free camera if no hero exists)
                float inF = (IsKeyDown(KEY_W) || IsKeyDown(KEY_UP) ? 1.0f : 0.0f) - (IsKeyDown(KEY_S) || IsKeyDown(KEY_DOWN) ? 1.0f : 0.0f);
                float inR = (IsKeyDown(KEY_D) || IsKeyDown(KEY_RIGHT) ? 1.0f : 0.0f) - (IsKeyDown(KEY_A) || IsKeyDown(KEY_LEFT) ? 1.0f : 0.0f);
                Vector3 moveFwd{}, moveRight{};
                if (camMode == 0)
                {
                    float yr = curYaw * DEG2RAD;
                    moveFwd = { -std::sin(yr), 0.0f, -std::cos(yr) };
                    moveRight = { std::cos(yr), 0.0f, -std::sin(yr) };
                }
                else
                {
                    float yr = viewYaw * DEG2RAD;
                    moveFwd = { std::sin(yr), 0.0f, std::cos(yr) };
                    moveRight = { -std::cos(yr), 0.0f, std::sin(yr) };
                }

                // 固定刻みのシミュレーション 1 ステップ分（ヒーローの移動・味方の追従・アニメ状態・攻撃タイマー・VFX の粒子）。
                const bool vfxWasOn = vfxOn;
                const auto simulateStep = [&](float stepSec) {
                    if (attackTimer > 0.0f) attackTimer = std::max(0.0f, attackTimer - stepSec);
                    Vector3 stepFoot = curTarget;
                    float stepYaw = viewYaw;
                    if (focusUnitIdx >= 0)
                    {
                        auto& hero = riggedInsts[focusUnitIdx];
                        heroMovedSim = false;
                        if (std::fabs(inF) > 0.01f || std::fabs(inR) > 0.01f)
                        {
                            Vector3 dir = Vector3Add(Vector3Scale(moveFwd, inF), Vector3Scale(moveRight, inR));
                            float dlen = Vector3Length(dir);
                            if (dlen > 1e-4f)
                            {
                                dir = Vector3Scale(dir, 1.0f / dlen);
                                float speed = (IsKeyDown(KEY_LEFT_SHIFT) || IsKeyDown(KEY_RIGHT_SHIFT)) ? 6.2f : 3.6f;
                                heroMovedSim = walkGrid.TryMove(hero.x, hero.z, hero.y, dir.x * speed * stepSec, dir.z * speed * stepSec, stepSec);
                                if (camMode != 2)
                                {
                                    float targetYaw = std::atan2(dir.x, dir.z) * RAD2DEG;
                                    hero.rotY = LerpAngleDeg(hero.rotY, targetYaw, stepSec * 14.0f);
                                }
                                quarterFreePan = false;
                            }
                        }
                        if (camMode == 2)
                        {
                            hero.rotY = viewYaw;
                        }
                        // Automatic animation state machine (Attack > Walk > Idle)
                        if (attackTimer > 0.0f) hero.clip = 2;
                        else hero.clip = heroMovedSim ? 1 : 0;

                        // Partner AI Follow: other party heroes smoothly follow behind the active leader!
                        for (int hi : heroUnitIndices)
                        {
                            if (hi == focusUnitIdx) continue;
                            auto& ally = riggedInsts[hi];
                            float hRad = hero.rotY * DEG2RAD;
                            float goalX = hero.x - std::sin(hRad) * 1.35f;
                            float goalZ = hero.z - std::cos(hRad) * 1.35f;
                            float dx = goalX - ally.x;
                            float dz = goalZ - ally.z;
                            float dist = std::hypot(dx, dz);
                            if (dist > 0.55f)
                            {
                                float spd = std::min(5.8f, 2.4f + dist * 1.3f);
                                bool aMoved = walkGrid.TryMove(ally.x, ally.z, ally.y, (dx / dist) * spd * stepSec, (dz / dist) * spd * stepSec, stepSec);
                                if (aMoved)
                                {
                                    float aYaw = std::atan2(dx, dz) * RAD2DEG;
                                    ally.rotY = LerpAngleDeg(ally.rotY, aYaw, stepSec * 10.0f);
                                    ally.clip = 1;
                                }
                                else
                                {
                                    ally.clip = 0;
                                }
                            }
                            else
                            {
                                ally.clip = 0;
                            }
                        }
                        stepFoot = { hero.x, hero.y, hero.z };
                        stepYaw = hero.rotY;
                    }
                    if (vfxOn)
                    {
                        sceneVfx.Step(stepSec, stepFoot, stepYaw);
                        if (!sceneVfx.active) vfxOn = false;
                    }
                };
                for (int s = 0; s < stepResult.steps; ++s)
                {
                    capturePose(prevPose);
                    simulateStep(legacyDt ? dt : static_cast<float>(simClock.Step()));
                    capturePose(currPose);
                }
                if (legacyDt && stepResult.steps > 0) { ++legacySteps; legacySimTime += dt; }
                if (warming && vfxOn)
                {
                    // ウォームアップ: VFX は Trigger だけでは粒子が出ないので、数ステップ進めて描画経路（粒子・光）まで通す。
                    // ゲーム時間は進めない（simClock は触らない）。
                    const Vector3 warmFoot = focusUnitIdx >= 0
                        ? Vector3{ riggedInsts[focusUnitIdx].x, riggedInsts[focusUnitIdx].y, riggedInsts[focusUnitIdx].z } : curTarget;
                    for (int ws = 0; ws < kWarmupVfxSteps; ++ws) sceneVfx.Step(1.0f / 60.0f, warmFoot, viewYaw);
                }
                // 描画・カメラ追従には、前回と今回の姿勢を alpha で補間した姿勢を使う（ループ先頭でシミュレーション上の姿勢へ戻す）。
                applyPose(prevPose, &currPose, legacyDt ? 1.0f : static_cast<float>(simClock.Alpha()));

                if (focusUnitIdx >= 0)
                {
                    auto& hero = riggedInsts[focusUnitIdx];
                    // Quarter-View camera smoothly tracks the moving character (unless user right-dragged to peek elsewhere)
                    if (camMode == 0 && !quarterFreePan)
                    {
                        Vector3 desired = { hero.x, hero.y + 0.7f, hero.z };
                        float followK = std::min(1.0f, dt * 7.5f);
                        curTarget = Vector3Lerp(curTarget, desired, followK);
                    }
                }
                else
                {
                    float panSpeed = curOrtho * 0.55f * dt;
                    curTarget = Vector3Add(curTarget, Vector3Scale(moveFwd, inF * panSpeed));
                    curTarget = Vector3Add(curTarget, Vector3Scale(moveRight, inR * panSpeed));
                }

                // Build active camera & clip planes for the selected view mode
                Vector3 heroFoot = (focusUnitIdx >= 0)
                    ? Vector3{ riggedInsts[focusUnitIdx].x, riggedInsts[focusUnitIdx].y, riggedInsts[focusUnitIdx].z }
                    : curTarget;
                Vector3 focusWorld = { heroFoot.x, heroFoot.y + 0.85f, heroFoot.z };
                float casterYaw = (focusUnitIdx >= 0) ? riggedInsts[focusUnitIdx].rotY : viewYaw;

                Camera3D liveCam{};
                float zNear = static_cast<float>(RL_CULL_DISTANCE_NEAR);
                float zFar = static_cast<float>(RL_CULL_DISTANCE_FAR);
                int skipRig = -1;
                float overrideDofDist = -1.0f;

                if (camMode == 0)
                {
                    liveCam = MakeQuarterViewCamera(curTarget, curOrtho, curYaw, curPitch);
                }
                else if (camMode == 1)
                {
                    liveCam = MakeTpsCamera(heroFoot, viewYaw, tpsPitch, tpsDist);
                    zNear = 0.10f; zFar = 220.0f;
                }
                else
                {
                    liveCam = MakeFpsCamera(heroFoot, viewYaw, fpsPitch);
                    zNear = 0.08f; zFar = 180.0f;
                    skipRig = focusUnitIdx;
                    overrideDofDist = 4.6f;
                }

                if (hasChests) chests.Update(envTime, poseChest);
                if (vfxWasOn)
                {
                    shaders.SetPointLights(sceneVfx.lightPos0, sceneVfx.lightCol0, sceneVfx.lightPow0,
                                           sceneVfx.lightPos1, sceneVfx.lightCol1, sceneVfx.lightPow1);
                }
                else if (caveMood)
                {
                    float flk = 0.94f + 0.06f * std::sin(animT * 11.0f);
                    Vector3 aimPt = Vector3Add(heroFoot, { std::sin(casterYaw * DEG2RAD) * 2.5f, 1.3f, std::cos(casterYaw * DEG2RAD) * 2.5f });
                    shaders.SetPointLights(
                        { focusWorld.x, focusWorld.y + 0.9f, focusWorld.z }, { 1.0f, 0.74f, 0.42f }, 2.25f * flk,
                        aimPt, { 0.45f, 0.78f, 1.0f }, 1.15f);
                }
                else
                {
                    shaders.ClearPointLights();
                }
                if (hasChests)
                {
                    std::array<envfx::LocalLight, 2> combat{}, cave{};
                    if (vfxWasOn) combat = combatLights();
                    if (caveMood)
                    {
                        const float flicker = 0.94f + 0.06f * std::sin(animT * 11.0f);
                        const Vector3 aim = Vector3Add(heroFoot, {std::sin(casterYaw * DEG2RAD) * 2.5f,
                                                               1.3f, std::cos(casterYaw * DEG2RAD) * 2.5f});
                        cave = {{{{focusWorld.x, focusWorld.y + 0.9f, focusWorld.z}, {1.0f, 0.74f, 0.42f}, 2.25f * flicker},
                                 {aim, {0.45f, 0.78f, 1.0f}, 1.15f}}};
                    }
                    setChestLights(focusWorld, combat, cave);
                }

                Color bgCol = caveMood ? Color{ 9, 11, 18, 255 } : Color{ 30, 38, 52, 255 };
                int dc = 0, vis = 0;
                long long visTris = 0;

                // Pass 1: Real-time tracking 2048px shadow map centered on active hero / target
                liveEnvTime = legacyDt ? GetTime() : envClockBase + simClock.DisplayTime();
                lap(paceRow.sim);
                prepareWind(liveCam, envOptions.fixedTime >= 0 ? envOptions.fixedTime : liveEnvTime);
                lap(paceRow.wind);
                if (shadowOn)
                {
                    Vector3 shadowCenter = (camMode == 0 && quarterFreePan) ? curTarget : heroFoot;
                    float shadowSpan = (camMode == 0) ? std::clamp(curOrtho * 1.65f, 18.0f, 52.0f) : 26.0f;
                    setShadowView(liveCam);
                    renderShadowPass(shadowCenter, shadowSpan, animT);
                    shaders.SetShadowEnabled(true);
                    shaders.BindShadowMap(shadowMap.lightVP, shadowMap.DepthTexId(), shadowMap.size);
                }
                else
                {
                    shaders.SetShadowEnabled(false);
                }
                lap(paceRow.shadow);

                bool needPost = (dofLevel > 0 || hazeOn) && sceneRt.loaded;
                // E5b-O 案 A: 深度の共有のため、DoF・Haze が OFF でも sceneRt 経由にする。instancing OFF（デバッグ）のときは対象外。
                const bool targetsOn = outlineModeNow == outline::Mode::Targets && anyOutlineTarget && sceneRt.loaded && useInstancing;
                const bool needScene = needPost || targetsOn || (weatherFrameActive && sceneRt.loaded);
                const std::function<void()> liveMaskHook = [&]() {
                    if (!targetsOn) return;
                    outlineTargetsMask(sceneRt.rt.id, animT, skipRig);
                };

                // Pass 2: Main 3D scene (exact view-projection frustum culling for ALL 3 camera modes!)
                auto drawMainScene3D = [&]() {
                    rlSetClipPlanes(zNear, zFar);
                    ClearBackground(bgCol);
                    BeginMode3D(liveCam);
                    if (useInstancing)
                    {
                        CameraFrustum cfr = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                        drawStaticBatches(liveCam, useCulling ? &cfr : nullptr, useFaceCull, dc, vis, visTris);
                        drawRiggedInsts(animT, dc, vis, visTris, skipRig);
                    }
                    else
                    {
                        drawLegacySingleAll(dc, vis, visTris);
                        drawStaticBatches(liveCam, nullptr, useFaceCull, dc, vis, visTris, nullptr, envTime, true);
                    }
                    if (hasEffects)
                    {
                        const auto frustum = CameraFrustum::FromViewProj(MatrixMultiply(rlGetMatrixModelview(), rlGetMatrixProjection()));
                        drawChestFrame(liveCam, frustum, useCulling, envTime, dc, vis, visTris, nullptr, liveMaskHook);
                    }
                    else liveMaskHook();
                    if (focusUnitIdx >= 0 && camMode != 2)
                    {
                        DrawFlatRing3D(heroFoot.x, heroFoot.y + 0.03f, heroFoot.z, 0.34f, 0.42f, { 95, 225, 255, 220 });
                    }
                    if (vfxOn)
                    {
                        sceneVfx.Draw(shaders.instancedStatic, shaders.instStatEnableLightingLoc, lightingOn, liveCam);
                    }
                    EndMode3D();
                    rlSetClipPlanes(RL_CULL_DISTANCE_NEAR, RL_CULL_DISTANCE_FAR);
                };

                if (needScene)
                {
                    BeginTextureMode(sceneRt.rt);
                    drawMainScene3D();
                    EndTextureMode();
                }

                if (shadowOn)
                {
                    rlActiveTextureSlot(1);
                    rlDisableTexture();
                    rlActiveTextureSlot(0);
                }

                lap(paceRow.main);
                paceRow.cull = paceCpu.cull;
                paceRow.vbo = paceCpu.vboUpdate;
                paceRow.windCalc = paceCpu.windCalc;
                paceRow.windUpload = paceCpu.windUpload;

                // Pass 3: Present (with Player-Tracking DoF + Haze) & HUD
                BeginDrawing();
                if (needScene)
                {
                    ClearBackground(bgCol);
                    Vector3 dofAnchor = (camMode == 0 && quarterFreePan && Vector3Distance(curTarget, focusWorld) > 10.0f) ? curTarget : focusWorld;
                    if (needPost) presentSceneWithDoF(sceneRt, liveCam, dofAnchor, dofLevel, hazeOn, zNear, zFar, overrideDofDist,
                        float(envfx::WeatherHazeIntensity(weather, weatherFrameActive, weatherState.snow)),
                        float(envfx::WeatherFogDensity(weather, weatherEnabled && !envOptions.weatherOff && shaders.envfxLive, weatherState.fog)));
                    else presentScenePlain(sceneRt);
                    drawWeather(liveCam, zNear, zFar, hazeOn,
                        float(envfx::WeatherFogDensity(weather, weatherEnabled && !envOptions.weatherOff && shaders.envfxLive, weatherState.fog)));
                }
                else
                {
                    drawMainScene3D();
                }
                // 輪郭線（DoF の後・HUD の前）。targets: 対象の矩形だけをフィルタ。legacy: 全物体マスク（比較用）。
                if (targetsOn)
                {
                    outlineTargetsFilter();
                    outlineMaskCallsMax = std::max(outlineMaskCallsMax, outlineTargets.maskCalls);
                    outlineFilterCallsMax = std::max(outlineFilterCallsMax, outlineTargets.filterCalls);
                    if (!warming)
                    {
                        outlineMaskCallsPost = std::max(outlineMaskCallsPost, outlineTargets.maskCalls);
                        outlineFilterCallsPost = std::max(outlineFilterCallsPost, outlineTargets.filterCalls);
                        outlineMaskCallsLast = outlineTargets.maskCalls;
                        outlineFilterCallsLast = outlineTargets.filterCalls;
                    }
                }
                else if (outlineModeNow == outline::Mode::Legacy && anyOutlineFlag && outlineLegacyReady)
                {
                    rlDrawRenderBatchActive();
                    int legacyCalls = 0;
                    compositeSceneOutline(nullptr, liveCam, zNear, zFar, skipRig, &outlineLegacyCache, &riggedInsts, animT, &legacyCalls);
                    outlineMaskCallsMax = std::max(outlineMaskCallsMax, legacyCalls);
                    outlineFilterCallsMax = std::max(outlineFilterCallsMax, 1);
                    if (!warming)
                    {
                        outlineMaskCallsPost = std::max(outlineMaskCallsPost, legacyCalls);
                        outlineFilterCallsPost = std::max(outlineFilterCallsPost, 1);
                        outlineMaskCallsLast = legacyCalls;
                        outlineFilterCallsLast = 1;
                    }
                }

                static const char* kCamLabels[3] = { "QUARTER (Ortho)", "TPS (Follow)", "FPS (Eye-Level)" };
                static const char* kDofLabels[4] = { "OFF", "Low", "Mid", "High" };
                std::string focusName = (focusUnitIdx >= 0)
                    ? fs::path(riggedInsts[focusUnitIdx].path).stem().string()
                    : "Camera";
                DrawRectangle(12, 12, 1080, (sceneHasEnvfx && !envOptions.noHud) ? 162 : 138, { 10, 14, 22, 222 });
                DrawText(TextFormat("Outline [N]: %s%s", outline::ModeName(outlineModeNow),
                                    (outlineModeNow == outline::Mode::Targets && !anyOutlineTarget) ? " (no targets in this scene)" : ""),
                         22, (sceneHasEnvfx && !envOptions.noHud) ? 142 : 118, 15, { 255, 220, 140, 255 });
                DrawText(TextFormat("Cam [P]: %s | Hero [Tab]: %s (%.1f, %.1f) | FPS: %d (%.2f ms) | Mood [M]: %s",
                    kCamLabels[camMode], focusName.c_str(), heroFoot.x, heroFoot.z, GetFPS(), dt * 1000.0f, caveMood ? "CAVE" : "DAY"), 22, 18, 16, RAYWHITE);
                DrawText(TextFormat("Shadow [G]: %s | DoF [D]: %s | VFX [1-4/V/B]: %s | VFX Vox: %d (%d DC) | Total DC: %d",
                    shadowOn ? "ON" : "OFF", kDofLabels[dofLevel],
                    vfxOn ? GetSceneVfxName(curVfxKind) : "OFF",
                    sceneVfx.activeVoxelCount, sceneVfx.lastDrawCalls, dc + sceneVfx.lastDrawCalls), 22, 44, 15, { 150, 225, 185, 255 });
                DrawText("1: Oni 1x3 | 2: Oni 3x3 | 3: Oni 5x5 | 4: Oni 9x9 | Space: One-Shot+Attack | V: Toggle VFX | B: Next VFX | U: Uncap FPS", 22, 70, 14, { 255, 200, 140, 255 });
                DrawText("WASD/Arrows: Move (+Shift Dash) | L-Drag/Q,E: Look/Orbit | Wheel: Zoom | P: Quarter/TPS/FPS | Tab: Switch Hero | O: Chest | R: Reset", 22, 94, 14, { 180, 200, 225, 255 });
                if (sceneHasEnvfx && !envOptions.noHud)
                    DrawText((sceneHasFoliage || sceneHasGrass)
                        ? TextFormat("EnvFX [X]: %s | Wind [Y]: %s (%.1f m/s)", envfxLive ? "ON" : "OFF",
                                     !envfxLive || windSpeed == 0 ? "Calm" : windSpeed >= 8 ? "Strong" : "Normal",
                                     envfxLive ? windSpeed : 0.0f)
                        : TextFormat("EnvFX [X]: %s | emissive ore/crystal pulse (t=%.1fs)",
                                     envfxLive ? "ON" : "OFF", static_cast<float>(GetTime())),
                             22, 118, 15, envfxLive ? Color{ 120, 230, 255, 255 } : Color{ 255, 150, 150, 255 });
                // E5b-P: FPS・フレーム時間のグラフ（F3 で切替。--pace-graph で起動時から表示）
                frameHistory[frameHistoryPos++ % frameHistory.size()] = static_cast<float>(realDt * 1000.0);
                if (showPaceGraph && !envOptions.noHud)
                {
                    const int gx = 12, gh = 100, gw = static_cast<int>(frameHistory.size()) * 2, gy = screenH - gh - 52;
                    DrawRectangle(gx - 6, gy - 30, gw + 12, gh + 82, { 10, 14, 22, 214 });
                    float worst = 0.0f, sum = 0.0f;
                    for (float v : frameHistory) { worst = std::max(worst, v); sum += v; }
                    const float latest = frameHistory[(frameHistoryPos + frameHistory.size() - 1) % frameHistory.size()];
                    DrawText(TextFormat("Frame time (ms)  now %.1f  avg %.1f  worst %.1f  | FPS %d", latest, sum / frameHistory.size(), worst, GetFPS()),
                             gx, gy - 24, 14, RAYWHITE);
                    for (size_t i = 0; i < frameHistory.size(); ++i)
                    {
                        const float v = frameHistory[(frameHistoryPos + i) % frameHistory.size()];
                        const int h = static_cast<int>(std::clamp(v / 50.0f, 0.0f, 1.0f) * gh);
                        const Color c = v <= 17.5f ? Color{ 90, 210, 120, 255 } : (v <= 33.4f ? Color{ 240, 200, 80, 255 } : Color{ 240, 90, 90, 255 });
                        DrawRectangle(gx + static_cast<int>(i) * 2, gy + gh - h, 2, h, c);
                    }
                    DrawLine(gx, gy + gh - static_cast<int>(16.67f / 50.0f * gh), gx + gw, gy + gh - static_cast<int>(16.67f / 50.0f * gh), { 120, 255, 160, 200 });
                    DrawLine(gx, gy + gh - static_cast<int>(33.33f / 50.0f * gh), gx + gw, gy + gh - static_cast<int>(33.33f / 50.0f * gh), { 255, 120, 120, 200 });
                    DrawText("16.7 ms", gx + gw - 52, gy + gh - static_cast<int>(16.67f / 50.0f * gh) - 14, 12, { 120, 255, 160, 255 });
                    DrawText("33.3 ms", gx + gw - 52, gy + gh - static_cast<int>(33.33f / 50.0f * gh) - 14, 12, { 255, 120, 120, 255 });
                    DrawText(TextFormat("Pacing: in-flight cap %d | FPS cap %s | fence %s/%s | sim 60 Hz  steps/frame %d (max %d)  dropped %.0f ms  [F3: graph]",
                                        pacingCfg.ResolvedInflight(),
                                        pacingCfg.ResolvedFpsCap() > 0 ? TextFormat("%d", pacingCfg.ResolvedFpsCap()) : "none",
                                        pacingCfg.ProductFencePos() == pacing::FencePos::After ? "after" : "before",
                                        pacingCfg.ResolvedFenceWait() == pacing::FenceWait::Block ? "block" : (pacingCfg.ResolvedFenceWait() == pacing::FenceWait::Spin ? "spin" : "poll"),
                                        stepResult.steps, maxStepsInFrame, simClock.DroppedSeconds() * 1000.0),
                             gx, gy + gh + 6, 13, { 180, 200, 225, 255 });
                    DrawText(uncappedFps ? "FPS cap: OFF  ([U] to restore)" : "[U] release / restore the FPS cap", gx, gy + gh + 24, 13, { 255, 200, 140, 255 });
                }
                lap(paceRow.post);
                if (warming)
                {
                    // ローディング表示（ウォームアップ中だけ。計測の統計には入らない）。シーンは同じフレームの中で描き終えている
                    // （描画コマンドは出すので温め効果は維持）。その上を不透明の画面で全面に覆い、洞窟ムード・DoF・VFX の切り替え（ちらつき）を見せない。
                    DrawRectangle(0, 0, screenW, screenH, { 10, 14, 22, 255 });
                    const char* loadingText = TextFormat("Loading... %d / %d", warmIndex + 1, warmupTotal);
                    DrawText(loadingText, (screenW - MeasureText(loadingText, 28)) / 2, screenH / 2 - 14, 28, RAYWHITE);
                    warmupVfxVoxels.push_back({ sceneVfx.activeVoxelCount, sceneVfx.lastDrawCalls });
                }
                if (paceReport || pacingCfg.ProductFencePos() == pacing::FencePos::Before)
                {
                    rlDrawRenderBatchActive(); // EndDrawing が最初に行う掃き出しを先に行い、GPU タイマーの終端と fence をスワップの直前に置く
                    if (paceReport && !warming) paceGpu.EndFrame();
                    limiter.BeforeSwap();
                }
                lapMark = envfx::Clock::now();
                EndDrawing();
                if (ownFpsWait && !uncappedFps)
                {
                    // 自前の FPS 上限の待ち: 締め切りの手前までスリープし、最後の N ms だけスピンする（raylib の待ちは EndDrawing の中）。
                    const double period = 1.0 / pacingCfg.ResolvedFpsCap();
                    const auto toSec = [&](envfx::Clock::time_point t) { return std::chrono::duration<double>(t - loopEpoch).count(); };
                    const double deadline = capDeadline.Next(toSec(envfx::Clock::now()), period);
                    const double spinFrom = pacing::SpinStartTime(deadline, pacingCfg.fpsSpinMs.value() / 1000.0);
                    while (toSec(envfx::Clock::now()) < spinFrom)
                    {
                        const double left = spinFrom - toSec(envfx::Clock::now());
                        std::this_thread::sleep_for(std::chrono::duration<double>(std::min(left, 0.001) > 0 ? std::min(left, 0.001) : 0.0));
                    }
                    while (toSec(envfx::Clock::now()) < deadline) { /* スピン */ }
                }
                lap(paceRow.swap);
                paceRow.sync = limiter.EndOfFrame();
                lapMark = envfx::Clock::now();
                if (warming)
                {
                    warmupMs.push_back(std::chrono::duration<double, std::milli>(envfx::Clock::now() - loopTop).count());
                    if (timeline.FramesLeft() == 1)
                    {
                        // 最後のウォームアップフレーム: 状態を元へ戻し、GPU の仕事を空にして、時計と計測の基準を取り直す。
                        dofLevel = savedDof; hazeOn = savedHaze; caveMood = savedCave; shaders.SetCaveMood(caveMood);
                        outlineModeNow = savedOutlineMode;
                        curVfxKind = savedVfxKind;
                        sceneVfx.Stop();
                        vfxOn = savedVfxOn;
                        if (vfxOn) sceneVfx.Trigger(curVfxKind, true);
                        size_t ci = 0;
                        for (int hi : heroUnitIndices) riggedInsts[hi].clip = savedClips[ci++];
                        for (int cj : chestIndices) riggedInsts[cj].clip = savedClips[ci++];
                        WaitGpuFinish();
                        simClock = pacing::FixedStepClock{};
                        legacyAnimT = 0.0;
                        paceWall0 = envfx::Clock::now();
                        paceCpu0 = GetProcessCpuSeconds();
                        warmupWallMs = std::chrono::duration<double, std::milli>(paceWall0 - loopEpoch).count();
                        capDeadline = pacing::FrameDeadline{};
                    }
                    timeline.EndFrame(std::chrono::duration<double>(envfx::Clock::now() - loopEpoch).count());
                    continue; // 統計・フレーム番号には入れない
                }
                if (paceReport)
                {
                    paceRow.frameMs = std::chrono::duration<double, std::milli>(envfx::Clock::now() - loopTop).count();
                    const long long oldest = paceGpu.OldestPending();
                    paceRow.inflight = oldest < 0 ? 0 : static_cast<int>(loopFrame - oldest);
                    paceRows.push_back(paceRow);
                }
                ++loopFrame;
                if (paceReport && loopFrame >= pacingCfg.reportFrames) break;
            }
            envfx::gCpuSections = nullptr;
            if (paceReport)
            {
                // 計測用トレース（E5b-0 のベンチと同じ列。keep は全フレーム 1 = 描画ループ開始直後から数える）と、要約 JSON。
                paceGpu.Drain(loopFrame);
                const double wallSec = std::chrono::duration<double>(envfx::Clock::now() - paceWall0).count();
                const double cpuSec = GetProcessCpuSeconds() - paceCpu0;
                std::vector<double> gpuByFrame(paceRows.size(), -1.0);
                for (const auto& [f, ms] : paceGpu.byFrame)
                    if (f >= 0 && f < static_cast<long long>(paceRows.size())) gpuByFrame[static_cast<size_t>(f)] = ms;
                using envfx::Report;
                const auto numStr = [](auto value) { return Report::Num(value); };
                std::error_code ec;
                if (pacingCfg.reportPath.has_parent_path()) fs::create_directories(pacingCfg.reportPath.parent_path(), ec);
                {
                    std::ofstream out(pacingCfg.reportPath, std::ios::binary);
                    out << "frame,block,seg,cond,keep,frame_ms,gpu_ms,inflight,cpu_collect,cpu_wind,cpu_sim,cpu_shadow,"
                           "cpu_main,cpu_cull,cpu_vbo,cpu_post,cpu_swap,cpu_sync,gpu_t0_ms,steps";
                    for (int pi = 0; pi < envfx::PassCount; ++pi) out << ",pass_" << envfx::PassNames[pi] << "_ms";
                    out << ",cpu_windcalc,cpu_windupload";
                    out << "\n";
                    for (size_t i = 0; i < paceRows.size(); ++i)
                    {
                        const auto& r = paceRows[i];
                        out << i << ",0,0,A,1," << numStr(r.frameMs) << ',' << numStr(gpuByFrame[i]) << ',' << r.inflight << ','
                            << numStr(r.collect) << ',' << numStr(r.wind) << ',' << numStr(r.sim) << ',' << numStr(r.shadow) << ','
                            << numStr(r.main) << ',' << numStr(r.cull) << ',' << numStr(r.vbo) << ',' << numStr(r.post) << ','
                            << numStr(r.swap) << ',' << numStr(r.sync) << ",-1," << r.steps;
                        for (int pi = 0; pi < envfx::PassCount; ++pi) out << ",-1";
                        out << ',' << numStr(r.windCalc) << ',' << numStr(r.windUpload);
                        out << "\n";
                    }
                    if (!out) { std::cerr << "[ERROR] Failed to write " << pacingCfg.reportPath << "\n"; sceneExitCode = 1; }
                }
                std::vector<double> frameVec, gpuVec;
                for (size_t i = 0; i < paceRows.size(); ++i)
                {
                    frameVec.push_back(paceRows[i].frameMs);
                    if (gpuByFrame[i] >= 0) gpuVec.push_back(gpuByFrame[i]);
                }
                std::string warmupMsText, warmupVoxText;
                for (size_t wi = 0; wi < warmupVfxVoxels.size(); ++wi) warmupVoxText += (wi ? ";" : "") + std::to_string(warmupVfxVoxels[wi].first) + "/" + std::to_string(warmupVfxVoxels[wi].second);
                for (size_t wi = 0; wi < warmupMs.size(); ++wi) warmupMsText += (wi ? ";" : "") + std::to_string(warmupMs[wi]);
                Report report;
                report.top = {
                    {"scene", fs::path(sceneFileArg).generic_u8string(), true},
                    {"gpu_renderer", GetViewerGlString(0x1F01), true}, {"gl_version", GetViewerGlString(0x1F02), true},
                    {"loop_frames", numStr(paceRows.size())}, {"wall_s", numStr(wallSec)}, {"process_cpu_s", numStr(cpuSec)},
                    {"process_cpu_utilization", numStr(wallSec > 0 ? cpuSec / wallSec : 0.0)},
                    {"sim_steps", numStr(legacyDt ? legacySteps : simClock.TotalSteps())},
                    {"sim_time_s", numStr(legacyDt ? legacySimTime : simClock.SimTime())},
                    {"sim_to_wall_ratio", numStr(wallSec > 0 ? (legacyDt ? legacySimTime : simClock.SimTime()) / wallSec : 0.0)},
                    {"dropped_s", numStr(simClock.DroppedSeconds())}, {"max_steps_in_frame", numStr(maxStepsInFrame)},
                    {"warmup_frames", numStr(warmupMs.size())}, {"warmup_total_ms", numStr(warmupWallMs)},
                    {"warmup_frame_ms", warmupMsText, true}, {"warmup_vfx_voxels", warmupVoxText, true},
                    {"outline_mode", outline::ModeName(outlineModeNow), true}, {"outline_start_mode", outline::ModeName(savedOutlineMode), true},
                    {"outline_targets_exist", anyOutlineTarget ? "true" : "false"},
                    {"outline_mask_calls", numStr(outlineMaskCallsMax)}, {"outline_filter_calls", numStr(outlineFilterCallsMax)},
                    {"outline_mask_calls_post_warmup", numStr(outlineMaskCallsPost)}, {"outline_filter_calls_post_warmup", numStr(outlineFilterCallsPost)},
                    {"outline_mask_calls_last", numStr(outlineMaskCallsLast)}, {"outline_filter_calls_last", numStr(outlineFilterCallsLast)},
                    {"trace", pacingCfg.reportPath.generic_u8string(), true}};
                report.groups = {
                    {"pace_config", {{"preset", pacingCfg.preset == pacing::Preset::Product ? "product" : (pacingCfg.preset == pacing::Preset::Legacy ? "legacy" : "uncapped"), true},
                        {"swap_interval", numStr(swapIntervalNow)}, {"variable_dt", legacyDt ? "true" : "false"},
                        {"fps_spin_ms", numStr(ownFpsWait ? pacingCfg.fpsSpinMs.value() : -1)},
                        {"warmup_frames_requested", numStr(warmupTotal)},
                        {"max_inflight", numStr(pacingCfg.ResolvedInflight())}, {"fps_cap", numStr(pacingCfg.ResolvedFpsCap())},
                        {"fence_pos", pacingCfg.ProductFencePos() == pacing::FencePos::After ? "after" : "before", true},
                        {"fence_wait", pacingCfg.ResolvedFenceWait() == pacing::FenceWait::Block ? "block" : (pacingCfg.ResolvedFenceWait() == pacing::FenceWait::Spin ? "spin" : "poll"), true},
                        {"envfx", envOptions.enabled ? "true" : "false"}, {"refresh_hz", numStr(GetMonitorRefreshRate(GetCurrentMonitor()))}}},
                    {"frame_ms", Report::Stats(frameVec)}, {"gpu_ms", Report::Stats(gpuVec)}};
                auto jsonPath = pacingCfg.reportPath;
                jsonPath.replace_extension(".json");
                if (!report.Write(jsonPath, false)) { std::cerr << "[ERROR] Failed to write " << jsonPath << "\n"; sceneExitCode = 1; }
                std::cout << "[PACE] frames=" << paceRows.size() << " wall=" << wallSec << "s sim=" << simClock.SimTime()
                          << "s dropped=" << simClock.DroppedSeconds() << "s cpu=" << cpuSec << "s\n";
            }
            shaders.SetCaveMood(false);
            shaders.SetShadowEnabled(false);
            shaders.ClearPointLights();
        }

        // Unload GPU resources BEFORE closing OpenGL context
        sceneVfx.Unload();
        outlineTargets.Unload(); // 共有していた深度（sceneRt）より先に解放する
        precipitationDraw.Unload();
        sceneRt.Unload();
        shadowMap.Unload();
        staticBatches.clear();
        if (hasEffects) chests.Reset();
        for (auto& kv : cache) kv.second.Unload();
        UnloadGlobalRenderCaches();
        shaders.Unload();
        CloseWindow();
        return sceneExitCode;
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
        Vector3 lineupTarget = hasCamTargetArg ? camTargetArg : Vector3{ 0.0f, 0.85f, 0.0f };
        Camera3D cam = MakeQuarterViewCamera(lineupTarget, ortho, lineupCamYaw, lineupCamPitch);

        // --anim-frame N は N / --anim-fps 秒で監査フレーム番号と一致させる。--frame-time が明示されていればそちらを優先 (priority)
        if (lineupFrameTime < 0.0f && lineupAnimFrame >= 0) lineupFrameTime = static_cast<float>(lineupAnimFrame) / lineupAnimFps;
        const bool useFrameTime = (lineupFrameTime >= 0.0f);
        std::vector<bool> frameTimeLogged(static_cast<size_t>(std::max(0, n)), false);

        int vfxPreset = ParseVfxPresetIndex(vfxModeArg);
        BreathVfxSystem vfx;
        if (vfxPreset >= 0 && n > 0)
        {
            vfx.Init();
            vfx.presetIdx = vfxPreset;
            LoadedAsset& a0 = lineupAssets[0];
            float startX = -0.5f * (n - 1) * lineupSpacing;
            Matrix rot = MatrixRotateY(lineupModelYaw * DEG2RAD);
            Matrix pos = MatrixTranslate(startX, 0.0f, 0.0f);
            Matrix full0 = MatrixMultiply(a0.baseTransform, MatrixMultiply(rot, pos));
            const ModelAnimation* animPtr = (a0.animCount > 0) ? &a0.anims[std::clamp(lineupClip, 0, a0.animCount - 1)] : nullptr;
            float durSec = (animPtr != nullptr && animPtr->frameCount > 1) ? ((animPtr->frameCount - 1) / 60.0f) : 3.75f;
            float vfxFrac = lineupAnimFrac;
            if (useFrameTime && animPtr != nullptr && animPtr->frameCount > 1)
                vfxFrac = std::clamp(lineupFrameTime / ((animPtr->frameCount - 1) * gAnimBakeDtSec), 0.0f, 1.0f);
            vfx.SimulateToFraction(a0.model, animPtr, vfxFrac, full0, durSec);
            shaders.SetPointLights(
                vfx.mouthLightPos, vfx.mouthLightColor, vfx.mouthLightPower,
                vfx.groundLightPos, vfx.groundLightColor, vfx.groundLightPower);
        }

        std::string sub = subtitleArg;
        if (sub.empty())
        {
            std::ostringstream oss;
            const char* cnames[] = { "Idle", "Walk", "Attack" };
            oss << n << " models | Clip " << lineupClip << " ("
                << ((lineupClip >= 0 && lineupClip < 3) ? cnames[lineupClip] : "Custom") << ") @ ";
            if (useFrameTime) oss << std::fixed << std::setprecision(4) << lineupFrameTime << "s";
            else oss << std::fixed << std::setprecision(0) << (lineupAnimFrac * 100.0f) << "%";
            oss << " | Cel + 2px 3D Ink Outline"
                << (vfxPreset >= 0 ? (std::string(" | VFX: ") + GetVfxPreset(vfxPreset).name) : "");
            sub = oss.str();
        }
        std::string outPath = outPngArg.empty() ? (repoRoot / "outputs/renders/lineup_capture.png").string() : outPngArg;
        fs::create_directories(fs::path(outPath).parent_path());

        std::function<void()> afterOutline = nullptr;
        if (vfxPreset >= 0)
        {
            afterOutline = [&]() {
                vfx.DrawVoxelsInstanced(shaders.instanced, shaders.instUseSkinningLoc, shaders.instEnableLightingLoc, true);
                shaders.cachedInstSkin = 0;
                shaders.cachedInstEnable = 1;
                vfx.DrawAdditiveGlows(cam);
            };
        }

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
                        if (useFrameTime)
                        {
                            // 厳密時刻撮影: 解決結果を 1 行出力し、呼び出し側 render_contact_sheet.py が 0 フレームずれを機械検証する (exact)
                            FrameTimeSample s = PoseModelAtTime(a.model, a.anims[cIdx], lineupFrameTime);
                            if (!frameTimeLogged[i])
                            {
                                std::cout << "[frame-time] model=" << i << " clip=" << cIdx << " req_t=" << std::fixed << std::setprecision(6)
                                          << lineupFrameTime << " fc=" << s.frameCount << " bake_dt=" << gAnimBakeDtSec
                                          << " f0=" << s.f0 << " f1=" << s.f1 << " alpha=" << s.alpha << " t_eff=" << s.tEff << std::endl;
                                frameTimeLogged[i] = true;
                            }
                        }
                        else
                        {
                            int fr = std::clamp(static_cast<int>(std::round(lineupAnimFrac * (fc - 1))), 0, fc - 1);
                            UpdateModelAnimationBones(a.model, a.anims[cIdx], fr);
                        }
                    }
                    Matrix rot = MatrixRotateY(lineupModelYaw * DEG2RAD);
                    Matrix pos = MatrixTranslate(startX + i * lineupSpacing, 0.0f, 0.0f);
                    Matrix world = MatrixMultiply(rot, pos);
                    DrawAssetSingle(a, shaders, world, useSkin);
                }
            }, afterOutline, vfxPreset >= 0);

        if (vfxPreset >= 0)
        {
            shaders.ClearPointLights();
            vfx.Unload();
        }

        UnloadRenderTexture(capRt);
        UnloadRenderTexture(chrRt);
        for (auto& a : lineupAssets) a.Unload();
        UnloadGlobalRenderCaches();
        shaders.Unload();
        CloseWindow();
        return 0;
    }

    LoadedAsset chibiV2, chibiV2Ao, charGreedy, charAo, charRanger, charLod32, chestAtlas, customAsset;
    const bool loadLegacyDefaults = customModelPath.empty() || autoPhase7 || autoPhase8 || tacticsDemo;
    if (loadLegacyDefaults)
    {
        chibiV2.Load("chibi_v2_greedy_single", "Chibi v2 HQ (32px, 5.9k tris, 21b)", (repoRoot / "outputs/glb/phase8/chibi_v2_greedy_single.glb").string(), 1.85f);
        chibiV2Ao.Load("chibi_v2_greedy_ao", "Chibi v2 HQ+AO (32px, 7.7k tris, 21b)", (repoRoot / "outputs/glb/phase8/chibi_v2_greedy_ao.glb").string(), 1.85f);
        charGreedy.Load("char_greedy_single", "Char1 v1 Greedy (64px, 16k tris, 19b)", (repoRoot / "outputs/glb/phase6/char_greedy_single.glb").string(), 1.85f);
        charAo.Load("char_greedy_ao", "Char1 v1 Greedy+AO (64px, 19.6k tris)", (repoRoot / "outputs/glb/phase6/char_greedy_ao.glb").string(), 1.85f);
        charRanger.Load("emerald_ranger", "Char2 Emerald Ranger (19b)", (repoRoot / "outputs/glb/phase5_emerald_ranger_rigged.glb").string(), 1.85f);
        charLod32.Load("char_lod_32px_static", "Char1 LOD 32px Static", (repoRoot / "outputs/glb/phase6/char_lod_32px_static.glb").string(), 1.85f);
        chestAtlas.Load("chest_greedy_color_atlas", "Chest ColorAtlas (208 tris)", (repoRoot / "outputs/glb/phase6/chest_greedy_color_atlas.glb").string(), 1.05f);
    }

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
        UnloadGlobalRenderCaches();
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

            PersistentInstanceBuffer terrainBufs[kTileCount];
            for (int b = 0; b < kTileCount; ++b)
            {
                if (!batches[b].empty()) terrainBufs[b].Upload(batches[b], false);
            }

            Camera3D cam = MakeQuarterViewCamera({ 0.0f, 0.55f, 0.0f }, orthoSize, camYaw, camPitch);

            auto drawTerrain = [&]() {
                shaders.SetInstSkinning(0);
                InstancedDrawPass pass;
                pass.Begin(shaders.instanced);
                for (int b = 0; b < kTileCount; ++b)
                {
                    if (batches[b].empty()) continue;
                    for (int mi = 0; mi < tileModels[b].meshCount; ++mi)
                    {
                        Material& mat = tileModels[b].materials[tileModels[b].meshMaterial[mi]];
                        pass.DrawMeshPersistent(tileModels[b].meshes[mi], mat, terrainBufs[b]);
                    }
                }
                pass.End();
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
                captureRt, shaders,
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
                    captureRt, shaders,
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
                    captureRt, shaders,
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
        int initVfxPreset = ParseVfxPresetIndex(vfxModeArg);
        bool vfxEnabled = (initVfxPreset >= 0);
        BreathVfxSystem interactiveVfx;
        interactiveVfx.Init();
        interactiveVfx.presetIdx = (initVfxPreset >= 0) ? initVfxPreset : 0;
        interactiveVfx.Reset();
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

        // Cached instance transform arrays (eliminates per-frame heap alloc & matrix rebuilds)
        int cachedGridAsset = -1;
        int cachedGridN = -1;
        float cachedGridYaw = 1e9f;
        std::vector<Matrix> worldOnly;
        std::vector<Matrix> fullXforms;
        std::vector<Matrix> phaseBuckets[4];

        while (!WindowShouldClose())
        {
            float dt = GetFrameTime();
            LoadedAsset* asset = assets[activeAsset];

            if (IsKeyPressed(KEY_M)) { activeAsset = (activeAsset + 1) % static_cast<int>(assets.size()); activeClip = 0; }
            if (IsKeyPressed(KEY_ONE) && asset->animCount >= 1) activeClip = 0;
            if (IsKeyPressed(KEY_TWO) && asset->animCount >= 2) activeClip = 1;
            if (IsKeyPressed(KEY_THREE) && asset->animCount >= 3) activeClip = 2;
            if (IsKeyPressed(KEY_FOUR) && asset->animCount >= 4) activeClip = 3;
            if (IsKeyPressed(KEY_FIVE) && asset->animCount >= 5) activeClip = 4;
            if (IsKeyPressed(KEY_SIX) && asset->animCount >= 6) activeClip = 5;
            if (IsKeyPressed(KEY_SEVEN) && asset->animCount >= 7) activeClip = 6;
            if (IsKeyPressed(KEY_V)) { vfxEnabled = !vfxEnabled; if (!vfxEnabled) { interactiveVfx.Reset(); shaders.ClearPointLights(); } }
            if (IsKeyPressed(KEY_B)) { interactiveVfx.presetIdx = (interactiveVfx.presetIdx + 1) % 4; }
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
            float clipFps = 60.0f;
            float clipDur = std::max(0.25f, static_cast<float>(std::max(1, fc - 1)) / clipFps);
            float clipT = std::fmod(animTime, clipDur);
            int curFrame = static_cast<int>(clipT * clipFps) % fc;

            if (cachedGridAsset != activeAsset || cachedGridN != n || std::fabs(cachedGridYaw - modelYaw) > 1e-5f)
            {
                cachedGridAsset = activeAsset;
                cachedGridN = n;
                cachedGridYaw = modelYaw;
                worldOnly = BuildGridTransforms(asset->baseTransform, n, 1.75f, modelYaw, false);
                fullXforms = BuildGridTransforms(asset->baseTransform, n, 1.75f, modelYaw, true);
                for (int b = 0; b < 4; ++b) phaseBuckets[b].clear();
                for (int i = 0; i < n; ++i) phaseBuckets[i % 4].push_back(fullXforms[i]);
            }

            if (vfxEnabled && n == 1)
            {
                Vector3 mOrigin{}, mDir{};
                const ModelAnimation* animPtr = (asset->animCount > 0) ? &asset->anims[activeClip] : nullptr;
                BreathVfxSystem::GetMuzzleFromBone(asset->model, animPtr, curFrame, fullXforms[0], mOrigin, mDir);
                if (animPlaying) interactiveVfx.Step(std::min(dt, 0.05f), mOrigin, mDir, clipT, clipDur, true);
                shaders.SetPointLights(
                    interactiveVfx.mouthLightPos, interactiveVfx.mouthLightColor, interactiveVfx.mouthLightPower,
                    interactiveVfx.groundLightPos, interactiveVfx.groundLightColor, interactiveVfx.groundLightPower);
            }
            else
            {
                shaders.ClearPointLights();
            }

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
                    for (int b = 0; b < 4; ++b)
                    {
                        if (phaseBuckets[b].empty()) continue;
                        UpdateModelAnimationBones(asset->model, asset->anims[activeClip], (curFrame + (b * fc) / 4) % fc);
                        DrawAssetInstanced(*asset, shaders, phaseBuckets[b], true);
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
            if (vfxEnabled && n == 1) DrawQuarterGroundLit(shaders, std::max(6.0f, orthoSize * 0.7f), 1.0f);
            else DrawQuarterGround(shaders, std::max(6.0f, orthoSize * 0.7f), 1.0f);
            if (!outlineEnabled)
            {
                drawModelsFn();
                if (vfxEnabled && n == 1)
                {
                    interactiveVfx.DrawVoxelsInstanced(shaders.instanced, shaders.instUseSkinningLoc, shaders.instEnableLightingLoc, lightingEnabled);
                    shaders.cachedInstSkin = 0;
                    shaders.cachedInstEnable = lightingEnabled ? 1 : 0;
                    interactiveVfx.DrawAdditiveGlows(cam);
                }
            }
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

                if (vfxEnabled && n == 1)
                {
                    BeginMode3D(cam);
                    rlDrawRenderBatchActive();
                    rlColorMask(false, false, false, false);
                    drawModelsFn();
                    rlDrawRenderBatchActive();
                    rlColorMask(true, true, true, true);
                    interactiveVfx.DrawVoxelsInstanced(shaders.instanced, shaders.instUseSkinningLoc, shaders.instEnableLightingLoc, lightingEnabled);
                    shaders.cachedInstSkin = 0;
                    shaders.cachedInstEnable = lightingEnabled ? 1 : 0;
                    interactiveVfx.DrawAdditiveGlows(cam);
                    EndMode3D();
                }
            }

            const char* modeNames[] = { "Static Instanced", "CPU Skin", "GPU Skin", "GPU Instanced 4-Phase" };
            std::string activeClipName = (asset->animCount > 0 && activeClip < asset->animCount && asset->anims[activeClip].name[0] != '\0')
                ? std::string(asset->anims[activeClip].name)
                : (asset->animCount > 0 ? ("Clip " + std::to_string(activeClip + 1)) : "None");
            DrawRectangle(12, 12, 680, 108, { 14, 18, 26, 215 });
            DrawText(TextFormat("Asset [M]: %s", asset->label.c_str()), 22, 20, 18, RAYWHITE);
            DrawText(TextFormat("FPS: %d (%.2f ms) | Instances [C]: %d | Tris: %lld",
                GetFPS(), dt * 1000.0f, n, static_cast<long long>(asset->totalTriangles) * n), 22, 44, 16, { 140, 225, 175, 255 });
            DrawText(TextFormat("Skin [G]: %s | Clip [1-7]: %s | VFX [V/B]: %s | Outline [O]: %s",
                modeNames[skinMode],
                activeClipName.c_str(),
                vfxEnabled ? GetVfxPreset(interactiveVfx.presetIdx).name : "OFF",
                outlineEnabled ? "ON" : "OFF"), 22, 68, 15, LIGHTGRAY);
            DrawText("A/D: Rotate | R: AutoRot | Q/E: Orbit | Wheel: Zoom | Space: Play | L: Lit | T: Cel", 22, 92, 14, GRAY);

            EndDrawing();
        }
        interactiveVfx.Unload();
        UnloadRenderTexture(interactiveCharRt);
    }

    for (auto* a : assets) a->Unload();
    UnloadGlobalRenderCaches();
    shaders.Unload();
    CloseWindow();
    return 0;
}
