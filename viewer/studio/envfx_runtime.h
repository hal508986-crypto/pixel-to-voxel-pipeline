#pragma once

#include "raylib.h"
#include "../src/voxel_instancing.h"

#include <cstdint>
#include <string>
#include <vector>

namespace studio {

enum class EnvFxPreset {
    None = 0,
    FireAndEmbers = 1,
    WaterRipple = 2,
    Mist = 3,
    WindLeaves = 4,
    Rain = 5,
    Snow = 6
};

const char* EnvFxPresetName(EnvFxPreset p);
EnvFxPreset ParseEnvFxPreset(const std::string& s);

struct EnvFxAnchor {
    std::string name;
    Vector3 position{ 0.0f, 0.0f, 0.0f };
};

struct EnvFxSpec {
    bool valid = false;
    bool fallback = false;
    std::string warning;
    std::string assetId;
    std::string materialClass;
    float voxelDensity = 24.0f;
    EnvFxPreset suggestedPreset = EnvFxPreset::None;
    std::vector<EnvFxAnchor> anchors;
};

EnvFxSpec LoadEnvFxSpecUtf8(const std::string& pathUtf8);

struct EnvFxBuckets {
    std::vector<float16> matrices[4];
    Color colors[4]{};
    bool lit[4]{ false, false, true, true };
    Mesh cubeMesh{};
    Material cubeMat{};
    PersistentInstanceBuffer bufs[4];
    bool ready = false;

    void Init();
    void Clear();
    int TotalCubes() const;
    void AddBox(int bucket, Vector3 center, Vector3 scale, Vector3 rotRad);
    int Draw(Shader instStaticShader, int instEnableLitLoc);
    void Unload();
};

struct EnvFxResult {
    int drawCalls = 0;
    int cubeCount = 0;
    bool hasPointLight = false;
    Vector3 pointLightPos{ 0.0f, 0.0f, 0.0f };
    Vector3 pointLightCol{ 0.0f, 0.0f, 0.0f };
    float pointLightPower = 0.0f;
    float pointLightRadius = 2.5f;
};

EnvFxResult BuildEnvFxParticles(
    EnvFxPreset preset,
    const EnvFxSpec* spec,
    const BoundingBox& focusBounds,
    float timeSec,
    uint32_t seed,
    EnvFxBuckets& outBuckets);

} // namespace studio
