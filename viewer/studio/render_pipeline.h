#pragma once

#include "combat_vfx_runtime.h"
#include "envfx_runtime.h"
#include "../src/voxel_instancing.h"

#include <map>
#include <string>
#include <vector>

namespace studio {

struct StudioShaders {
    Shader lit{};
    Shader instStatic{};
    Shader outline{};

    int litUseSkinLoc = -1;
    int litEnableLitLoc = -1;
    int litCelLoc = -1;
    int litLightDirLoc = -1;
    int litPtPos0Loc = -1, litPtCol0Loc = -1, litPtPow0Loc = -1, litPtRad0Loc = -1;
    int litPtPos1Loc = -1, litPtCol1Loc = -1, litPtPow1Loc = -1, litPtRad1Loc = -1;
    int litCaveMoodLoc = -1;

    int instEnableLitLoc = -1;
    int instCelLoc = -1;
    int instLightDirLoc = -1;
    int instPtPos0Loc = -1, instPtCol0Loc = -1, instPtPow0Loc = -1, instPtRad0Loc = -1;
    int instPtPos1Loc = -1, instPtCol1Loc = -1, instPtPow1Loc = -1, instPtRad1Loc = -1;
    int instCaveMoodLoc = -1;

    int outlineTexelLoc = -1;
    int outlineRadiusLoc = -1;
    int outlineColorLoc = -1;
    int outlineOnlyLoc = -1;

    bool LoadEmbedded();
    void SetPointLight0(Vector3 pos, Vector3 col, float power, float radius) const;
    void SetPointLight1(Vector3 pos, Vector3 col, float power, float radius) const;
    void SetCaveMood(bool cave) const;
    void Unload();
};

struct GroundGrid {
    Mesh cubeMesh{};
    Material mat{};
    PersistentInstanceBuffer bufA;
    PersistentInstanceBuffer bufB;
    bool ready = false;

    void Init();
    void Draw(StudioShaders& sh);
    void Unload();
};

struct LoadedGlbAsset {
    Model model{};
    ModelAnimation* anims = nullptr;
    int animCount = 0;
    BoundingBox bindBounds{};
    bool isStatic = true;
    bool valid = false;
    std::string pathUtf8;
    std::string displayName;
    std::map<int, SweepData> liveSweeps;
};

struct SceneActor {
    std::string glbPathUtf8;
    Vector3 offset{ 0.0f, 0.0f, 0.0f };
    BoundingBox worldBounds{};
    float yawDeg = 0.0f;
};

struct OrbitCameraState {
    Vector3 target{ 0.0f, 0.80f, 0.0f };
    float orthoSize = 2.60f;
    float yawDeg = -45.0f;
    float pitchDeg = 20.0f;

    Camera3D BuildCamera() const;
    void FrameBounds(const BoundingBox& b);
};

struct RenderFrameMetrics {
    int vfxDrawCalls = 0;
    int vfxCubeCount = 0;
    int envDrawCalls = 0;
    int envCubeCount = 0;
    double frameMs = 0.0;
    int charSilhouettePx = 0;
    int vfxOccludingCharPx = 0;
    double charOcclusionRatio = 0.0;
    int vfxVisiblePx = 0;
    double vfxScreenCoverage = 0.0;
    int outlineInkDiffPx = 0;
    int spuriousVfxInkPx = 0;
};

struct StudioRenderer {
    StudioShaders shaders{};
    GroundGrid ground{};
    VfxBuckets vfxBuckets{};
    EnvFxBuckets envBuckets{};

    RenderTexture2D charRt{};
    RenderTexture2D sceneRt{};
    RenderTexture2D pipRt{};
    int rtWidth = 0;
    int rtHeight = 0;

    std::map<std::string, LoadedGlbAsset> modelCache;
    std::map<std::string, SweepData> sweepCache;
    std::map<std::string, VfxSpec> specCache;
    std::map<std::string, EnvFxSpec> envfxCache;

    bool Init(int width, int height);
    void EnsureRenderTargets(int width, int height);
    void UnloadAll();

    LoadedGlbAsset* GetOrLoadModel(const std::string& pathUtf8);
    const SweepData* GetOrLoadSweep(const std::string& pathUtf8);
    const VfxSpec* GetOrLoadVfxSpec(const std::string& pathUtf8);
    const EnvFxSpec* GetOrLoadEnvFxSpec(const std::string& pathUtf8);

    // Ensures live weapon/limb sweep is extracted & cached for (asset, clipIdx).
    const SweepData* GetOrExtractLiveSweep(LoadedGlbAsset& asset, int clipIdx);

    void RenderScene(
        const std::vector<SceneActor>& actors,
        const OrbitCameraState& camState,
        bool outlineEnabled,
        const StylePalette& vfxPalette,
        bool drawVfx,
        bool drawEnvFx,
        bool renderPip,
        int& outVfxDrawCalls,
        int& outEnvDrawCalls);

    // Renders scene + computes silhouette/occlusion/spurious-ink metrics (used by headless verification).
    RenderFrameMetrics CaptureAndMeasure(
        const std::vector<SceneActor>& actors,
        const OrbitCameraState& camState,
        bool outlineEnabled,
        const StylePalette& vfxPalette,
        bool drawVfx,
        bool drawEnvFx);

    bool ExportScenePngUtf8(const std::string& outPngUtf8) const;
    bool ExportTexturePngUtf8(const RenderTexture2D& rt, const std::string& outPngUtf8) const;
};

} // namespace studio
