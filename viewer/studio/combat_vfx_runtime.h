#pragma once

#include "raylib.h"
#include "../src/voxel_instancing.h"

#include <cstdint>
#include <string>
#include <vector>

namespace studio {

constexpr float kVfxVoxSize = 1.0f / 70.0f;
constexpr int kVfxBucketCount = 8;

enum class VfxStyleMode {
    Auto = 0,
    Sword = 1,
    Spear = 2,
    Axe = 3,
    Martial = 4,
    Archer = 5,
    Mage = 6,
    Off = 7
};

enum class ArcanaSpellMode {
    None = 0,
    Phoenix = 1,
    Glacier = 2,
    Thunder = 3,
    Eclipse = 4,
    HolyCross = 5
};

const char* VfxStyleModeName(VfxStyleMode m);
VfxStyleMode ParseVfxStyleMode(const std::string& s);
const char* ArcanaSpellModeName(ArcanaSpellMode m);
const char* ArcanaSpellAoeLabel(ArcanaSpellMode m);
ArcanaSpellMode ParseArcanaSpellMode(const std::string& s);

struct SweepData {
    std::string clip;
    int clipIndex = 0;
    float hz = 96.0f;
    float duration = 1.0f;
    float voxPerMeter = 70.0f;
    float speedThreshold = 2.5f;
    float peakT = 0.0f;
    float peakFrame24 = 0.0f;
    float peakSpeed = 0.0f;
    Vector3 guardAnchor{ 0.0f, 0.9f, 0.45f };
    Vector3 bowAnchor{ 0.05f, 0.88f, 0.45f };
    std::vector<float> times;
    std::vector<Vector3> tip;
    std::vector<Vector3> base;
    std::vector<Vector3> bowPos;
    std::vector<float> weaponScale;
    std::vector<float> speed;
    std::vector<bool> activeGate;
    bool isLiveExtracted = false;
    std::string sourceBoneName;
};

struct VfxEventSpec {
    std::string id;
    std::string clip;
    std::string kind;
    std::string style = "sword";
    float triggerFrame24 = 0.0f;
    float startFrame24 = -1.0f;
    float endFrame24 = -1.0f;
    int quantizeStepVox = 1;
    int tailLodStepVox = 2;
    int thicknessVox = 3;
    float trailWindowS = 0.095f;
    float hitstopMs = 60.0f;
    bool hitstopRealPulse = true;
    std::string anchorMode = "weapon_tip";
    bool alignForwardZ = true;
    float elevationDeg = 8.0f;
    int radiusVox = 26;
    int gatherParticles = 28;
    float durationFrames24 = 8.0f;
    int maxRadiusVox = 56;
    int debrisCount = 16;
    std::string debrisKind = "earth_clod";
    int lengthVox = 42;
    int ringRadiusVox = 14;
    int flashCount = 10;
    int sampleCount = 5;
    int impactSparks = 10;
    int sparkScaleVox = 1;
    std::string limbBone = "auto";
};

struct VfxSpec {
    std::string schemaVersion;
    std::string assetId;
    float voxPerMeter = 70.0f;
    int maxDrawCalls = 8;
    int maxCubes = 3000;
    float maxCharOcclusionRatio = 0.35f;
    bool fallback = false;
    std::string warning;
    std::vector<VfxEventSpec> events;
};

struct StylePalette {
    Color buckets[kVfxBucketCount]{}; // 0..4 unlit, 5..7 lit (legacy 6-bin uses 0..3 unlit, 4..5 lit)
    bool litBucket[kVfxBucketCount]{};
    int ribbonThickVox = 3;
    float trailWindowSec = 0.095f;
};

StylePalette GetStylePalette(const std::string& style);

struct VfxBuckets {
    std::vector<float16> matrices[kVfxBucketCount];
    Mesh cubeMesh{};
    Material cubeMat{};
    PersistentInstanceBuffer bufs[kVfxBucketCount];
    bool ready = false;

    void Init();
    void Clear();
    int TotalCubes() const;
    void AddBox(int bucket, Vector3 center, Vector3 scale, Vector3 rotRad);
    // Applies rotate(+Y -> localAxisY) FIRST, then quarterTurns * 90deg yaw (handoff invariant).
    void AddBoxAxis(int bucket, Vector3 center, Vector3 scale, Vector3 localAxisY, int quarterTurns = 0);
    int Draw(Shader instStaticShader, int instEnableLitLoc, const StylePalette& pal);
    void Unload();
};

bool LoadSweepJsonUtf8(const std::string& pathUtf8, SweepData& out);
VfxSpec LoadVfxSpecUtf8(const std::string& pathUtf8);

// Poses a model smoothly at time tSec (60Hz baked frames -> linear/slerp interpolation).
void PoseModelAtTime(Model& model, const ModelAnimation& anim, float tSec);

// Sidecar-less fallback: samples Weapon_R (or active Hand/Foot limb) bone matrix trajectory at 96Hz.
bool ExtractLiveSweepFromModel(
    Model& model,
    const ModelAnimation& anim,
    int clipIndex,
    SweepData& outSweep);

struct VfxEvalParams {
    VfxStyleMode styleMode = VfxStyleMode::Auto;
    std::string guessedStyle;
    std::string clipName;
    float frame24 = 0.0f;
    float hitstopRealT = 0.0f;
    bool hitstopEnabled = true;
    bool tailLodEnabled = true;
    uint32_t seed = 42;
};

struct VfxEvalResult {
    StylePalette activePalette{};
    std::vector<std::string> activeEvents;
    int cubeCount = 0;
    bool usedSpec = false;
    bool usedLiveFallback = false;
    bool specFallbackWarning = false;
    std::string warning;
    bool hasPointLight = false;
    Vector3 pointLightPos{ 0.0f, 0.0f, 0.0f };
    Vector3 pointLightCol{ 0.0f, 0.0f, 0.0f };
    float pointLightPower = 0.0f;
    float pointLightRadius = 1.0f;
    int budgetMaxDrawCalls = 8;
    int budgetMaxCubes = 3000;
    float budgetMaxCharOcclusion = 0.35f;
};

VfxEvalResult EvaluateCombatVfx(
    const VfxSpec* spec,
    const SweepData* sweep,
    const VfxEvalParams& params,
    VfxBuckets& outBuckets);

VfxEvalResult EvaluateArcanaSpellVfx(
    ArcanaSpellMode mode,
    float frame24,
    Vector3 origin,
    int quarterTurns,
    bool showTileFootprint,
    VfxBuckets& outBuckets);

} // namespace studio
