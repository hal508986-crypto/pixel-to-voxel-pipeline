#include "envfx_runtime.h"
#include "win_platform.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <sstream>

namespace fs = std::filesystem;

namespace studio {

namespace {

constexpr float kEnvVox70 = 1.0f / 70.0f;
constexpr float kEnvVox24 = 1.0f / 24.0f;

std::string ToLowerAscii(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

inline uint32_t HashU32(uint32_t v) {
    v ^= v >> 16;
    v *= 0x7feb352dU;
    v ^= v >> 15;
    v *= 0x846ca68bU;
    return v ^ (v >> 16);
}

inline float Hash01(uint32_t v) {
    return static_cast<float>(HashU32(v) >> 8) / 16777216.0f;
}

inline float QuantizeVal(float x, float voxSize) {
    return std::round(x / voxSize) * voxSize;
}

inline Vector3 QuantizeVec3(Vector3 p, float voxSize) {
    return { QuantizeVal(p.x, voxSize), QuantizeVal(p.y, voxSize), QuantizeVal(p.z, voxSize) };
}

inline float SnapAngle45(float rad) {
    constexpr float kStep = PI * 0.25f;
    return std::round(rad / kStep) * kStep;
}

// Lightweight token extractor for *.envfx.json so envfx_runtime stays self-contained.
std::string ExtractJsonStringField(const std::string& src, const std::string& key) {
    std::string pat = "\"" + key + "\"";
    size_t pos = src.find(pat);
    if (pos == std::string::npos) return {};
    pos = src.find(':', pos + pat.size());
    if (pos == std::string::npos) return {};
    size_t q1 = src.find('"', pos + 1);
    if (q1 == std::string::npos) return {};
    size_t q2 = src.find('"', q1 + 1);
    if (q2 == std::string::npos) return {};
    return src.substr(q1 + 1, q2 - q1 - 1);
}

double ExtractJsonNumberField(const std::string& src, const std::string& key, double defVal) {
    std::string pat = "\"" + key + "\"";
    size_t pos = src.find(pat);
    if (pos == std::string::npos) return defVal;
    pos = src.find(':', pos + pat.size());
    if (pos == std::string::npos) return defVal;
    size_t cur = pos + 1;
    while (cur < src.size() && (src[cur] == ' ' || src[cur] == '\t' || src[cur] == '\r' || src[cur] == '\n')) ++cur;
    if (cur >= src.size() || (!std::isdigit(static_cast<unsigned char>(src[cur])) && src[cur] != '-')) return defVal;
    return std::strtod(src.c_str() + cur, nullptr);
}

} // namespace

const char* EnvFxPresetName(EnvFxPreset p) {
    switch (p) {
        case EnvFxPreset::None:          return "None";
        case EnvFxPreset::FireAndEmbers: return "Fire&Embers";
        case EnvFxPreset::WaterRipple:   return "WaterRipple";
        case EnvFxPreset::Mist:          return "Mist";
        case EnvFxPreset::WindLeaves:    return "WindLeaves";
        case EnvFxPreset::Rain:          return "Rain";
        case EnvFxPreset::Snow:          return "Snow";
    }
    return "None";
}

EnvFxPreset ParseEnvFxPreset(const std::string& s) {
    std::string lo = ToLowerAscii(s);
    if (lo == "fire" || lo == "embers" || lo == "fire&embers" || lo == "fire_embers") return EnvFxPreset::FireAndEmbers;
    if (lo == "water" || lo == "ripple" || lo == "waterripple" || lo == "water_ripple") return EnvFxPreset::WaterRipple;
    if (lo == "mist" || lo == "fog") return EnvFxPreset::Mist;
    if (lo == "leaves" || lo == "wind" || lo == "windleaves" || lo == "wind_leaves") return EnvFxPreset::WindLeaves;
    if (lo == "rain") return EnvFxPreset::Rain;
    if (lo == "snow") return EnvFxPreset::Snow;
    return EnvFxPreset::None;
}

EnvFxSpec LoadEnvFxSpecUtf8(const std::string& pathUtf8) {
    EnvFxSpec sp{};
    std::ifstream ifs(fs::path(Utf8ToWide(pathUtf8)), std::ios::binary);
    if (!ifs) {
        sp.fallback = true;
        sp.warning = "ENVFX_READ_FAILED";
        return sp;
    }
    std::ostringstream oss;
    oss << ifs.rdbuf();
    std::string text = oss.str();

    double sv = ExtractJsonNumberField(text, "schema_version", -1.0);
    if (std::abs(sv - 1.0) > 1e-3) {
        sp.fallback = true;
        sp.warning = "ENVFX_UNKNOWN_SCHEMA_FALLBACK";
        return sp;
    }

    sp.valid = true;
    sp.assetId = ExtractJsonStringField(text, "asset_id");
    sp.materialClass = ExtractJsonStringField(text, "material_class");
    sp.voxelDensity = static_cast<float>(ExtractJsonNumberField(text, "voxel_density", 24.0));

    if (sp.materialClass == "magma" || sp.materialClass == "emissive_ore") {
        sp.suggestedPreset = EnvFxPreset::FireAndEmbers;
    } else if (sp.materialClass == "water") {
        sp.suggestedPreset = EnvFxPreset::WaterRipple;
    } else if (sp.materialClass == "foliage" || sp.materialClass == "grass") {
        sp.suggestedPreset = EnvFxPreset::WindLeaves;
    } else if (sp.materialClass == "emissive_crystal") {
        sp.suggestedPreset = EnvFxPreset::Mist;
    } else if (text.find("\"spray\"") != std::string::npos || text.find("\"burst\"") != std::string::npos) {
        sp.suggestedPreset = EnvFxPreset::FireAndEmbers;
    } else {
        sp.suggestedPreset = EnvFxPreset::None;
    }
    return sp;
}

void EnvFxBuckets::Init() {
    if (ready) return;
    cubeMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
    cubeMat = LoadMaterialDefault();
    for (int i = 0; i < 4; ++i) bufs[i].Reserve(512);
    ready = true;
}

void EnvFxBuckets::Clear() {
    for (int i = 0; i < 4; ++i) matrices[i].clear();
}

int EnvFxBuckets::TotalCubes() const {
    int n = 0;
    for (int i = 0; i < 4; ++i) n += static_cast<int>(matrices[i].size());
    return n;
}

void EnvFxBuckets::AddBox(int bucket, Vector3 center, Vector3 scale, Vector3 rotRad) {
    if (bucket < 0 || bucket >= 4) return;
    Matrix m = MatrixMultiply(
        MatrixMultiply(MatrixScale(scale.x, scale.y, scale.z), MatrixRotateXYZ(rotRad)),
        MatrixTranslate(center.x, center.y, center.z));
    matrices[bucket].push_back(MatrixToFloatV(m));
}

int EnvFxBuckets::Draw(Shader instStaticShader, int instEnableLitLoc) {
    if (!ready) return 0;
    int drawCalls = 0;
    for (int i = 0; i < 4; ++i) {
        if (matrices[i].empty()) continue;
        int litVal = lit[i] ? 1 : 0;
        SetShaderValue(instStaticShader, instEnableLitLoc, &litVal, SHADER_UNIFORM_INT);
        InstancedDrawPass pass;
        pass.Begin(instStaticShader);
        bufs[i].UploadFloat16(matrices[i], true);
        cubeMat.maps[MATERIAL_MAP_DIFFUSE].color = colors[i];
        drawCalls += pass.DrawMeshPersistentCulled(cubeMesh, cubeMat, bufs[i], nullptr, 0x7Fu);
        pass.End();
    }
    int on = 1;
    SetShaderValue(instStaticShader, instEnableLitLoc, &on, SHADER_UNIFORM_INT);
    return drawCalls;
}

void EnvFxBuckets::Unload() {
    if (!ready) return;
    for (int i = 0; i < 4; ++i) bufs[i].Unload();
    UnloadMesh(cubeMesh);
    cubeMat.shader.id = rlGetShaderIdDefault();
    UnloadMaterial(cubeMat);
    ready = false;
}

EnvFxResult BuildEnvFxParticles(
    EnvFxPreset preset,
    const EnvFxSpec* spec,
    const BoundingBox& focusBounds,
    float timeSec,
    uint32_t seed,
    EnvFxBuckets& outBuckets)
{
    outBuckets.Clear();
    EnvFxResult res{};
    if (preset == EnvFxPreset::None) return res;

    Vector3 center{
        0.5f * (focusBounds.min.x + focusBounds.max.x),
        0.5f * (focusBounds.min.y + focusBounds.max.y),
        0.5f * (focusBounds.min.z + focusBounds.max.z)
    };
    Vector3 ext{
        std::max(0.6f, focusBounds.max.x - focusBounds.min.x),
        std::max(0.8f, focusBounds.max.y - focusBounds.min.y),
        std::max(0.6f, focusBounds.max.z - focusBounds.min.z)
    };
    float radius = std::max(1.2f, 0.75f * std::max(ext.x, ext.z));
    if (spec != nullptr && !spec->anchors.empty()) {
        center = spec->anchors[0].position;
    }

    if (preset == EnvFxPreset::FireAndEmbers) {
        outBuckets.colors[0] = { 255, 246, 188, 255 }; // Hot yellow-white core
        outBuckets.colors[1] = { 255, 162,  46, 255 }; // Bright amber flame
        outBuckets.colors[2] = { 226,  72,  26, 255 }; // Crimson ember
        outBuckets.colors[3] = {  92,  82,  88, 255 }; // Ash/smoke puff (lit)
        outBuckets.lit[0] = false;
        outBuckets.lit[1] = false;
        outBuckets.lit[2] = false;
        outBuckets.lit[3] = true;

        // Place flame/ember origin near upper-mid lantern/brazier height or surrounding brazier ring
        Vector3 fireCenter = { center.x, std::max(0.25f, focusBounds.min.y + ext.y * 0.56f), center.z };
        const int nFlames = 28;
        for (int i = 0; i < nFlames; ++i) {
            uint32_t h = HashU32(seed ^ (i * 0x9e3779b9U));
            float phase = std::fmod(Hash01(h + 1) + timeSec * (0.75f + 0.45f * Hash01(h + 2)), 1.0f);
            float ang = Hash01(h + 3) * 2.0f * PI + phase * 1.4f;
            float r = (0.04f + 0.22f * Hash01(h + 4)) * (1.0f - 0.5f * phase);
            Vector3 p{
                fireCenter.x + std::cos(ang) * r,
                fireCenter.y + (phase - 0.15f) * (ext.y * 0.55f + 0.35f),
                fireCenter.z + std::sin(ang) * r
            };
            p = QuantizeVec3(p, kEnvVox70);
            int szVox = (phase < 0.35f) ? 2 : 1;
            float sz = szVox * kEnvVox70;
            int b = (phase < 0.22f) ? 0 : ((phase < 0.58f) ? 1 : ((phase < 0.85f) ? 2 : 3));
            outBuckets.AddBox(b, p, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
        }

        // Drifting outer embers around the whole asset
        const int nEmbers = 56;
        for (int i = 0; i < nEmbers; ++i) {
            uint32_t h = HashU32(seed ^ 0x517cc1b7U ^ (i * 0x85ebca6bU));
            float phase = std::fmod(Hash01(h + 1) + timeSec * (0.28f + 0.22f * Hash01(h + 2)), 1.0f);
            float ang = Hash01(h + 3) * 2.0f * PI + std::sin(timeSec * 1.2f + i) * 0.35f;
            float r = (0.35f + 0.75f * Hash01(h + 4)) * radius;
            Vector3 p{
                center.x + std::cos(ang) * r,
                std::max(kEnvVox70, focusBounds.min.y + phase * (ext.y + 0.85f)),
                center.z + std::sin(ang) * r
            };
            p = QuantizeVec3(p, kEnvVox70);
            float sz = ((i % 4 == 0) ? 2 : 1) * kEnvVox70;
            int b = (i % 5 == 0) ? 0 : ((i % 2 == 0) ? 1 : 2);
            outBuckets.AddBox(b, p, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
        }

        res.hasPointLight = true;
        res.pointLightPos = fireCenter;
        res.pointLightCol = { 1.0f, 0.58f, 0.22f };
        res.pointLightPower = 1.65f + 0.25f * std::sin(timeSec * 11.0f);
        res.pointLightRadius = std::max(2.6f, radius * 2.2f);
    } else if (preset == EnvFxPreset::WaterRipple) {
        outBuckets.colors[0] = { 216, 246, 255, 255 }; // Foam crest
        outBuckets.colors[1] = {  86, 192, 236, 255 }; // Bright ripple
        outBuckets.colors[2] = {  44, 134, 186, 255 }; // Deep ripple
        outBuckets.colors[3] = { 164, 230, 248, 255 }; // Splash droplets
        outBuckets.lit[0] = false;
        outBuckets.lit[1] = false;
        outBuckets.lit[2] = true;
        outBuckets.lit[3] = false;

        const float yFloor = kEnvVox24 * 0.5f;
        const int nCenters = 3;
        for (int c = 0; c < nCenters; ++c) {
            uint32_t h = HashU32(seed ^ (c * 0xc2b2ae35U));
            float angC = Hash01(h) * 2.0f * PI;
            float distC = (c == 0) ? 0.0f : (0.45f + 0.45f * Hash01(h + 1)) * radius;
            float cx = center.x + std::cos(angC) * distC;
            float cz = center.z + std::sin(angC) * distC;
            float phase = std::fmod(Hash01(h + 2) + timeSec * 0.55f, 1.0f);
            float rRing = (0.18f + phase * 0.85f * radius);
            int steps = std::max(18, static_cast<int>(rRing * 28.0f));
            for (int k = 0; k < steps; ++k) {
                if ((k % 5) == 4) continue;
                float ang = (2.0f * PI * k) / steps;
                Vector3 rp = QuantizeVec3({ cx + std::cos(ang) * rRing, yFloor, cz + std::sin(ang) * rRing }, kEnvVox24);
                int b = (phase < 0.35f) ? 0 : ((phase < 0.7f) ? 1 : 2);
                outBuckets.AddBox(b, rp, { kEnvVox24, kEnvVox24 * 0.35f, kEnvVox24 }, {});
            }
        }
        // Water droplets rising gently
        for (int i = 0; i < 24; ++i) {
            uint32_t h = HashU32(seed ^ 0x33112244U ^ (i * 0x9e3779b9U));
            float phase = std::fmod(Hash01(h + 1) + timeSec * 0.65f, 1.0f);
            float ang = Hash01(h + 2) * 2.0f * PI;
            float r = (0.25f + 0.75f * Hash01(h + 3)) * radius;
            float y = std::sin(phase * PI) * 0.28f + kEnvVox70;
            Vector3 p = QuantizeVec3({ center.x + std::cos(ang) * r, y, center.z + std::sin(ang) * r }, kEnvVox70);
            outBuckets.AddBox(3, p, { kEnvVox70, kEnvVox70, kEnvVox70 }, {});
        }
        res.hasPointLight = true;
        res.pointLightPos = { center.x, 0.35f, center.z };
        res.pointLightCol = { 0.45f, 0.84f, 1.0f };
        res.pointLightPower = 0.85f;
        res.pointLightRadius = 2.8f;
    } else if (preset == EnvFxPreset::Mist) {
        outBuckets.colors[0] = { 212, 224, 240, 255 };
        outBuckets.colors[1] = { 176, 194, 218, 255 };
        outBuckets.colors[2] = { 142, 162, 188, 255 };
        outBuckets.colors[3] = { 112, 132, 162, 255 };
        for (int i = 0; i < 4; ++i) outBuckets.lit[i] = true;

        const int nPuffs = 68;
        for (int i = 0; i < nPuffs; ++i) {
            uint32_t h = HashU32(seed ^ (i * 0x9e3779b9U));
            float drift = timeSec * (0.14f + 0.10f * Hash01(h + 1));
            float px = center.x + (Hash01(h + 2) - 0.5f) * radius * 2.6f + std::sin(drift + i * 0.5f) * 0.25f;
            float pz = center.z + (Hash01(h + 3) - 0.5f) * radius * 2.6f + std::cos(drift * 0.8f + i) * 0.25f;
            float py = std::max(kEnvVox24, focusBounds.min.y + Hash01(h + 4) * std::min(0.65f, ext.y * 0.45f));
            Vector3 p = QuantizeVec3({ px, py, pz }, kEnvVox24);
            float w = (2 + (i % 3)) * kEnvVox24;
            float hBox = kEnvVox24;
            outBuckets.AddBox(i % 4, p, { w, hBox, w }, { 0.0f, SnapAngle45(Hash01(h + 5) * PI), 0.0f });
        }
    } else if (preset == EnvFxPreset::WindLeaves) {
        outBuckets.colors[0] = { 146, 214,  86, 255 }; // Fresh sunlit leaf
        outBuckets.colors[1] = {  86, 168,  68, 255 }; // Emerald leaf
        outBuckets.colors[2] = { 218, 152,  58, 255 }; // Autumn gold leaf
        outBuckets.colors[3] = { 188,  92,  48, 255 }; // Russet leaf
        for (int i = 0; i < 4; ++i) outBuckets.lit[i] = true;

        const int nLeaves = 72;
        float span = std::max(2.4f, radius * 2.2f);
        for (int i = 0; i < nLeaves; ++i) {
            uint32_t h = HashU32(seed ^ (i * 0x85ebca6bU));
            float phase = std::fmod(Hash01(h + 1) + timeSec * (0.16f + 0.10f * Hash01(h + 2)), 1.0f);
            float x = center.x + (phase - 0.5f) * span * 1.4f;
            float z = center.z + (Hash01(h + 3) - 0.5f) * span + std::sin(timeSec * 1.8f + i) * 0.22f;
            float y = std::max(kEnvVox70, focusBounds.min.y + 0.12f + (1.0f - phase * 0.45f) * (ext.y + 0.55f) + std::sin(timeSec * 2.5f + i * 0.7f) * 0.14f);
            Vector3 p = QuantizeVec3({ x, y, z }, kEnvVox70);
            float rotY = SnapAngle45(timeSec * 2.2f + Hash01(h + 4) * 6.28f);
            float rotZ = SnapAngle45(std::sin(timeSec * 3.0f + i) * 0.8f);
            outBuckets.AddBox(i % 4, p, { 2.0f * kEnvVox70, kEnvVox70, 2.0f * kEnvVox70 }, { 0.0f, rotY, rotZ });
        }
    } else if (preset == EnvFxPreset::Rain) {
        outBuckets.colors[0] = { 214, 236, 255, 255 }; // Bright streak
        outBuckets.colors[1] = { 150, 198, 242, 255 }; // Mid streak
        outBuckets.colors[2] = { 104, 154, 212, 255 }; // Shadow streak
        outBuckets.colors[3] = { 222, 242, 255, 255 }; // Ground splash
        outBuckets.lit[0] = false;
        outBuckets.lit[1] = false;
        outBuckets.lit[2] = true;
        outBuckets.lit[3] = false;

        const float span = std::max(2.6f, radius * 2.3f);
        const float topH = std::max(2.6f, ext.y + 1.4f);
        const int nDrops = 160;
        for (int i = 0; i < nDrops; ++i) {
            uint32_t h = HashU32(seed ^ (i * 0x9e3779b9U));
            float phase = std::fmod(Hash01(h + 1) + timeSec * 1.65f, 1.0f);
            float baseX = center.x + (Hash01(h + 2) - 0.5f) * span;
            float baseZ = center.z + (Hash01(h + 3) - 0.5f) * span;
            float y = (1.0f - phase) * topH;
            float windShift = phase * 0.22f;
            Vector3 p = QuantizeVec3({ baseX + windShift, std::max(0.06f, y), baseZ + windShift * 0.4f }, kEnvVox70);
            float len = (6 + (i % 4) * 2) * kEnvVox70;
            outBuckets.AddBox(i % 3, p, { kEnvVox70, len, kEnvVox70 }, { 0.0f, 0.0f, -0.09f });

            if (phase > 0.90f) {
                Vector3 sp = QuantizeVec3({ baseX + 0.22f, kEnvVox70, baseZ + 0.09f }, kEnvVox70);
                outBuckets.AddBox(3, sp, { 2.0f * kEnvVox70, kEnvVox70, 2.0f * kEnvVox70 }, {});
            }
        }
    } else if (preset == EnvFxPreset::Snow) {
        outBuckets.colors[0] = { 248, 252, 255, 255 };
        outBuckets.colors[1] = { 220, 234, 248, 255 };
        outBuckets.colors[2] = { 188, 210, 234, 255 };
        outBuckets.colors[3] = { 236, 244, 255, 255 };
        for (int i = 0; i < 4; ++i) outBuckets.lit[i] = true;
        outBuckets.lit[0] = false;

        const float span = std::max(2.6f, radius * 2.4f);
        const float topH = std::max(2.6f, ext.y + 1.4f);
        const int nFlakes = 150;
        for (int i = 0; i < nFlakes; ++i) {
            uint32_t h = HashU32(seed ^ (i * 0xc2b2ae35U));
            float phase = std::fmod(Hash01(h + 1) + timeSec * (0.14f + 0.08f * Hash01(h + 2)), 1.0f);
            float sway = std::sin(timeSec * 1.4f + Hash01(h + 3) * 6.28f) * 0.16f;
            float x = center.x + (Hash01(h + 4) - 0.5f) * span + sway + phase * 0.18f;
            float z = center.z + (Hash01(h + 5) - 0.5f) * span - sway * 0.55f;
            float y = std::max(kEnvVox70, (1.0f - phase) * topH);
            Vector3 p = QuantizeVec3({ x, y, z }, kEnvVox70);
            float sz = ((i % 4 == 0) ? 2 : 1) * kEnvVox70;
            outBuckets.AddBox(i % 4, p, { sz, sz, sz }, { 0.0f, SnapAngle45(Hash01(h + 6) * PI), 0.0f });
        }
    }

    res.cubeCount = outBuckets.TotalCubes();
    return res;
}

} // namespace studio
