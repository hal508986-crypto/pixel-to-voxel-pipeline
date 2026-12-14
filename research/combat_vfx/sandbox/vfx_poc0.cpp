#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"
#include "voxel_instancing.h"

#include <algorithm>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <tuple>
#include <vector>

namespace fs = std::filesystem;

extern "C" void __stdcall glFinish(void);

namespace {

constexpr float kVoxSize = 1.0f / 70.0f;
constexpr int kWidth = 1280;
constexpr int kHeight = 720;

struct Pcg32 {
    uint64_t state = 0x853c49e6748fea9bULL;
    uint64_t inc = 0xda3e39cb94b95bdbULL;

    explicit Pcg32(uint64_t seed) {
        state = 0U;
        inc = (seed << 1u) | 1u;
        NextU32();
        state += seed + 0x9e3779b97f4a7c15ULL;
        NextU32();
    }

    uint32_t NextU32() {
        uint64_t old = state;
        state = old * 6364136223846793005ULL + inc;
        uint32_t xorshifted = static_cast<uint32_t>(((old >> 18u) ^ old) >> 27u);
        uint32_t rot = static_cast<uint32_t>(old >> 59u);
        return (xorshifted >> rot) | (xorshifted << ((-rot) & 31u));
    }

    float Next01() {
        return static_cast<float>(NextU32() >> 8) / 16777216.0f;
    }

    float Range(float a, float b) { return a + (b - a) * Next01(); }
};

struct SweepData {
    std::string clip;
    int clipIndex = 0;
    float hz = 96.0f;
    float duration = 1.0f;
    float voxPerMeter = 70.0f;
    float speedThreshold = 2.5f;
    float peakT = 0.0f;
    float peakFrame24 = 0.0f;
    Vector3 guardAnchor{ 0.0f, 0.9f, 0.45f };
    Vector3 bowAnchor{ 0.05f, 0.88f, 0.45f };
    std::vector<float> times;
    std::vector<Vector3> tip;
    std::vector<Vector3> base;
    std::vector<Vector3> bowPos;
    std::vector<float> weaponScale;
    std::vector<float> speed;
    std::vector<bool> activeGate;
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

struct JsonValue {
    enum Type { JNull, JBool, JNumber, JString, JArray, JObject };
    Type type = JNull;
    bool boolVal = false;
    double numVal = 0.0;
    std::string strVal;
    std::vector<JsonValue> arrVal;
    std::map<std::string, JsonValue> objVal;

    const JsonValue* Get(const std::string& k) const {
        if (type != JObject) return nullptr;
        auto it = objVal.find(k);
        return (it != objVal.end()) ? &it->second : nullptr;
    }

    std::string GetStr(const std::string& k, const std::string& def = "") const {
        const JsonValue* v = Get(k);
        return (v && v->type == JString) ? v->strVal : def;
    }

    double GetNum(const std::string& k, double def = 0.0) const {
        const JsonValue* v = Get(k);
        return (v && v->type == JNumber) ? v->numVal : def;
    }

    int GetInt(const std::string& k, int def = 0) const {
        const JsonValue* v = Get(k);
        return (v && v->type == JNumber) ? static_cast<int>(std::llround(v->numVal)) : def;
    }

    bool GetBool(const std::string& k, bool def = false) const {
        const JsonValue* v = Get(k);
        return (v && v->type == JBool) ? v->boolVal : def;
    }
};

// Minimal deterministic JSON reader for .sweep.json and .vfx.json
class JsonScanner {
public:
    explicit JsonScanner(std::string src) : s_(std::move(src)) {}

    bool ParseValue(JsonValue& out) {
        SkipWs();
        char c = Peek();
        if (c == '"') {
            out.type = JsonValue::JString;
            return ParseString(out.strVal);
        }
        if (c == '{') {
            out.type = JsonValue::JObject;
            ++pos_;
            SkipWs();
            if (Peek() == '}') { ++pos_; return true; }
            while (pos_ < s_.size()) {
                std::string k;
                if (!ParseString(k) || !Consume(':')) return false;
                JsonValue v;
                if (!ParseValue(v)) return false;
                out.objVal[std::move(k)] = std::move(v);
                SkipWs();
                if (Peek() == ',') { ++pos_; continue; }
                if (Peek() == '}') { ++pos_; return true; }
                return false;
            }
            return false;
        }
        if (c == '[') {
            out.type = JsonValue::JArray;
            ++pos_;
            SkipWs();
            if (Peek() == ']') { ++pos_; return true; }
            while (pos_ < s_.size()) {
                JsonValue v;
                if (!ParseValue(v)) return false;
                out.arrVal.push_back(std::move(v));
                SkipWs();
                if (Peek() == ',') { ++pos_; continue; }
                if (Peek() == ']') { ++pos_; return true; }
                return false;
            }
            return false;
        }
        if (c == 't' || c == 'f') {
            out.type = JsonValue::JBool;
            return ParseBool(out.boolVal);
        }
        if (s_.compare(pos_, 4, "null") == 0) {
            pos_ += 4;
            out.type = JsonValue::JNull;
            return true;
        }
        out.type = JsonValue::JNumber;
        return ParseNumber(out.numVal);
    }

    bool ParseSweep(SweepData& out) {
        SkipWs();
        if (!Consume('{')) return false;
        while (pos_ < s_.size()) {
            SkipWs();
            if (Peek() == '}') { ++pos_; return true; }
            std::string key;
            if (!ParseString(key)) return false;
            SkipWs();
            if (!Consume(':')) return false;
            SkipWs();
            if (key == "clip") {
                if (!ParseString(out.clip)) return false;
            } else if (key == "clip_index") {
                double v = 0; if (!ParseNumber(v)) return false; out.clipIndex = static_cast<int>(v);
            } else if (key == "hz") {
                double v = 0; if (!ParseNumber(v)) return false; out.hz = static_cast<float>(v);
            } else if (key == "duration") {
                double v = 0; if (!ParseNumber(v)) return false; out.duration = static_cast<float>(v);
            } else if (key == "vox_per_meter") {
                double v = 0; if (!ParseNumber(v)) return false; out.voxPerMeter = static_cast<float>(v);
            } else if (key == "speed_threshold_m_s") {
                double v = 0; if (!ParseNumber(v)) return false; out.speedThreshold = static_cast<float>(v);
            } else if (key == "peak_t") {
                double v = 0; if (!ParseNumber(v)) return false; out.peakT = static_cast<float>(v);
            } else if (key == "peak_frame_24") {
                double v = 0; if (!ParseNumber(v)) return false; out.peakFrame24 = static_cast<float>(v);
            } else if (key == "guard_anchor") {
                if (!ParseVec3(out.guardAnchor)) return false;
            } else if (key == "bow_anchor") {
                if (!ParseVec3(out.bowAnchor)) return false;
            } else if (key == "times") {
                if (!ParseFloatArray(out.times)) return false;
            } else if (key == "weapon_scale") {
                if (!ParseFloatArray(out.weaponScale)) return false;
            } else if (key == "speed_m_s") {
                if (!ParseFloatArray(out.speed)) return false;
            } else if (key == "active_gate") {
                if (!ParseBoolArray(out.activeGate)) return false;
            } else if (key == "tip") {
                if (!ParseVec3Array(out.tip)) return false;
            } else if (key == "base") {
                if (!ParseVec3Array(out.base)) return false;
            } else if (key == "bow_pos") {
                if (!ParseVec3Array(out.bowPos)) return false;
            } else {
                if (!SkipValue()) return false;
            }
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == '}') { ++pos_; return true; }
            return false;
        }
        return false;
    }

private:
    std::string s_;
    size_t pos_ = 0;

    void SkipWs() {
        while (pos_ < s_.size() && (s_[pos_] == ' ' || s_[pos_] == '\t' || s_[pos_] == '\r' || s_[pos_] == '\n')) {
            ++pos_;
        }
    }
    char Peek() const { return pos_ < s_.size() ? s_[pos_] : '\0'; }
    bool Consume(char ch) {
        SkipWs();
        if (Peek() == ch) { ++pos_; return true; }
        return false;
    }

    bool ParseString(std::string& out) {
        SkipWs();
        if (Peek() != '"') return false;
        ++pos_;
        out.clear();
        while (pos_ < s_.size()) {
            char c = s_[pos_++];
            if (c == '"') return true;
            if (c == '\\' && pos_ < s_.size()) {
                char esc = s_[pos_++];
                out.push_back(esc);
            } else {
                out.push_back(c);
            }
        }
        return false;
    }

    bool ParseNumber(double& out) {
        SkipWs();
        size_t start = pos_;
        if (Peek() == '-') ++pos_;
        while (pos_ < s_.size() && (std::isdigit(static_cast<unsigned char>(s_[pos_])) || s_[pos_] == '.' ||
               s_[pos_] == 'e' || s_[pos_] == 'E' || s_[pos_] == '+' || s_[pos_] == '-')) {
            if ((s_[pos_] == '+' || s_[pos_] == '-') && s_[pos_ - 1] != 'e' && s_[pos_ - 1] != 'E') break;
            ++pos_;
        }
        if (pos_ == start) return false;
        out = std::strtod(s_.substr(start, pos_ - start).c_str(), nullptr);
        return true;
    }

    bool ParseBool(bool& out) {
        SkipWs();
        if (s_.compare(pos_, 4, "true") == 0) { pos_ += 4; out = true; return true; }
        if (s_.compare(pos_, 5, "false") == 0) { pos_ += 5; out = false; return true; }
        return false;
    }

    bool ParseVec3(Vector3& out) {
        if (!Consume('[')) return false;
        double x = 0, y = 0, z = 0;
        if (!ParseNumber(x) || !Consume(',') || !ParseNumber(y) || !Consume(',') || !ParseNumber(z) || !Consume(']')) {
            return false;
        }
        out = { static_cast<float>(x), static_cast<float>(y), static_cast<float>(z) };
        return true;
    }

    bool ParseFloatArray(std::vector<float>& out) {
        out.clear();
        if (!Consume('[')) return false;
        SkipWs();
        if (Peek() == ']') { ++pos_; return true; }
        while (pos_ < s_.size()) {
            double v = 0;
            if (!ParseNumber(v)) return false;
            out.push_back(static_cast<float>(v));
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == ']') { ++pos_; return true; }
            return false;
        }
        return false;
    }

    bool ParseBoolArray(std::vector<bool>& out) {
        out.clear();
        if (!Consume('[')) return false;
        SkipWs();
        if (Peek() == ']') { ++pos_; return true; }
        while (pos_ < s_.size()) {
            bool b = false;
            if (!ParseBool(b)) return false;
            out.push_back(b);
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == ']') { ++pos_; return true; }
            return false;
        }
        return false;
    }

    bool ParseVec3Array(std::vector<Vector3>& out) {
        out.clear();
        if (!Consume('[')) return false;
        SkipWs();
        if (Peek() == ']') { ++pos_; return true; }
        while (pos_ < s_.size()) {
            Vector3 v{};
            if (!ParseVec3(v)) return false;
            out.push_back(v);
            SkipWs();
            if (Peek() == ',') { ++pos_; continue; }
            if (Peek() == ']') { ++pos_; return true; }
            return false;
        }
        return false;
    }

    bool SkipValue() {
        SkipWs();
        char c = Peek();
        if (c == '"') { std::string tmp; return ParseString(tmp); }
        if (c == '{') {
            ++pos_;
            SkipWs();
            if (Peek() == '}') { ++pos_; return true; }
            while (pos_ < s_.size()) {
                std::string k;
                if (!ParseString(k) || !Consume(':') || !SkipValue()) return false;
                SkipWs();
                if (Peek() == ',') { ++pos_; continue; }
                if (Peek() == '}') { ++pos_; return true; }
                return false;
            }
            return false;
        }
        if (c == '[') {
            ++pos_;
            SkipWs();
            if (Peek() == ']') { ++pos_; return true; }
            while (pos_ < s_.size()) {
                if (!SkipValue()) return false;
                SkipWs();
                if (Peek() == ',') { ++pos_; continue; }
                if (Peek() == ']') { ++pos_; return true; }
                return false;
            }
            return false;
        }
        if (c == 't' || c == 'f') { bool b = false; return ParseBool(b); }
        if (s_.compare(pos_, 4, "null") == 0) { pos_ += 4; return true; }
        double num = 0;
        return ParseNumber(num);
    }
};

static bool LoadSweepJson(const fs::path& path, SweepData& out) {
    std::ifstream ifs(path);
    if (!ifs) return false;
    std::ostringstream oss;
    oss << ifs.rdbuf();
    JsonScanner sc(oss.str());
    return sc.ParseSweep(out);
}

static VfxSpec LoadVfxSpec(const fs::path& path) {
    VfxSpec sp{};
    std::ifstream ifs(path);
    if (!ifs) {
        sp.fallback = true;
        sp.warning = "VFX_UNKNOWN_SCHEMA_FALLBACK";
        return sp;
    }
    std::ostringstream oss;
    oss << ifs.rdbuf();
    JsonValue root;
    JsonScanner sc(oss.str());
    if (!sc.ParseValue(root) || root.type != JsonValue::JObject) {
        sp.fallback = true;
        sp.warning = "VFX_UNKNOWN_SCHEMA_FALLBACK";
        return sp;
    }
    sp.schemaVersion = root.GetStr("schema_version");
    if (sp.schemaVersion != "1.0") {
        sp.fallback = true;
        sp.warning = "VFX_UNKNOWN_SCHEMA_FALLBACK";
        return sp;
    }
    sp.assetId = root.GetStr("asset_id");
    sp.voxPerMeter = static_cast<float>(root.GetNum("vox_per_meter", 70.0));
    if (const JsonValue* b = root.Get("budget")) {
        sp.maxDrawCalls = b->GetInt("max_draw_calls", 8);
        sp.maxCubes = b->GetInt("max_cubes", 3000);
        sp.maxCharOcclusionRatio = static_cast<float>(b->GetNum("max_char_occlusion_ratio", 0.35));
    }
    if (const JsonValue* evs = root.Get("events")) {
        if (evs->type == JsonValue::JArray) {
            for (const JsonValue& item : evs->arrVal) {
                if (item.type != JsonValue::JObject) continue;
                VfxEventSpec ev{};
                ev.id = item.GetStr("id");
                ev.clip = item.GetStr("clip");
                ev.kind = item.GetStr("kind");
                ev.style = item.GetStr("style", "sword");
                ev.triggerFrame24 = static_cast<float>(item.GetNum("trigger_frame_24", 0.0));
                ev.startFrame24 = static_cast<float>(item.GetNum("start_frame_24", -1.0));
                ev.endFrame24 = static_cast<float>(item.GetNum("end_frame_24", -1.0));
                ev.quantizeStepVox = std::max(1, item.GetInt("quantize_step_vox", 1));
                ev.tailLodStepVox = std::max(1, item.GetInt("tail_lod_step_vox", 2));
                ev.thicknessVox = std::max(1, item.GetInt("thickness_vox", (ev.style == "axe") ? 5 : 3));
                ev.trailWindowS = static_cast<float>(item.GetNum("trail_window_s", (ev.style == "axe") ? 0.115 : 0.095));
                ev.hitstopMs = static_cast<float>(item.GetNum("hitstop_ms", 60.0));
                ev.hitstopRealPulse = item.GetBool("hitstop_real_pulse", true);
                ev.anchorMode = item.GetStr("anchor_mode", "weapon_tip");
                ev.alignForwardZ = item.GetBool("align_forward_z", true);
                ev.elevationDeg = static_cast<float>(item.GetNum("elevation_deg", 8.0));
                ev.radiusVox = std::max(4, item.GetInt("radius_vox", (ev.kind == "CastCircle") ? 42 : 26));
                ev.gatherParticles = std::max(0, item.GetInt("gather_particles", 28));
                ev.durationFrames24 = static_cast<float>(item.GetNum("duration_frames_24", (ev.kind == "CastCircle") ? 12.0 : 8.0));
                ev.maxRadiusVox = std::max(8, item.GetInt("max_radius_vox", 56));
                ev.debrisCount = std::max(0, item.GetInt("debris_count", 16));
                ev.debrisKind = item.GetStr("debris_kind", (ev.style == "mage") ? "arcane_crystal" : "earth_clod");
                ev.lengthVox = std::max(4, item.GetInt("length_vox", 42));
                ev.ringRadiusVox = std::max(4, item.GetInt("ring_radius_vox", 14));
                ev.flashCount = std::max(0, item.GetInt("flash_count", 10));
                ev.sampleCount = std::clamp(item.GetInt("sample_count", 5), 2, 16);
                ev.impactSparks = std::max(0, item.GetInt("impact_sparks", 10));
                ev.sparkScaleVox = std::max(1, item.GetInt("spark_scale_vox", 1));
                ev.limbBone = item.GetStr("limb_bone", "auto");
                sp.events.push_back(std::move(ev));
            }
        }
    }
    return sp;
}

struct StylePalette {
    Color buckets[6]; // 0:core, 1:primary, 2:mid, 3:dark_rim, 4:debris_lit, 5:smoke_lit
    bool litBucket[6];
    int ribbonThickVox;
    float trailWindowSec;
};

static StylePalette GetStylePalette(const std::string& style) {
    StylePalette sp{};
    sp.litBucket[0] = false;
    sp.litBucket[1] = false;
    sp.litBucket[2] = false;
    sp.litBucket[3] = false;
    sp.litBucket[4] = true;
    sp.litBucket[5] = true;

    if (style == "axe") {
        sp.buckets[0] = { 255, 250, 224, 255 }; // Incandescent white-gold
        sp.buckets[1] = { 255, 168,  42, 255 }; // Heavy amber
        sp.buckets[2] = { 224,  84,  28, 255 }; // Ember orange-red
        sp.buckets[3] = {  68,  28,  20, 255 }; // Dark umber rim
        sp.buckets[4] = { 104,  82,  62, 255 }; // Earth clod debris (lit)
        sp.buckets[5] = { 132, 118, 110, 255 }; // Dust smoke (lit)
        sp.ribbonThickVox = 5;
        sp.trailWindowSec = 0.115f;
    } else if (style == "mage") {
        sp.buckets[0] = { 242, 255, 255, 255 }; // Arcane white-cyan core
        sp.buckets[1] = {  92, 184, 255, 255 }; // Azure crystal
        sp.buckets[2] = {  68, 108, 236, 255 }; // Royal arcane blue
        sp.buckets[3] = {  28,  28,  78, 255 }; // Deep indigo rim
        sp.buckets[4] = { 128, 178, 240, 255 }; // Crystal shard (lit)
        sp.buckets[5] = { 172, 206, 246, 255 }; // Arcane mist (lit)
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.105f;
    } else if (style == "spear") {
        sp.buckets[0] = { 244, 252, 255, 255 }; // Silver-white core
        sp.buckets[1] = { 138, 218, 255, 255 }; // Ice-silver blue
        sp.buckets[2] = {  62, 146, 232, 255 }; // Steel azure mid
        sp.buckets[3] = {  22,  44,  92, 255 }; // Deep steel rim
        sp.buckets[4] = { 170, 198, 224, 255 }; // Pierced metal spark (lit)
        sp.buckets[5] = { 198, 222, 242, 255 }; // Thrust wake mist (lit)
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.085f;
    } else if (style == "martial") {
        sp.buckets[0] = { 255, 248, 212, 255 }; // Bright gold-white core
        sp.buckets[1] = { 255, 148,  52, 255 }; // Fiery amber-gold
        sp.buckets[2] = { 224,  52,  44, 255 }; // Crimson strike mid
        sp.buckets[3] = {  76,  20,  26, 255 }; // Dark crimson rim
        sp.buckets[4] = { 166, 134, 106, 255 }; // Dust clod (lit)
        sp.buckets[5] = { 212, 178, 144, 255 }; // Ki haze (lit)
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.090f;
    } else if (style == "archer") {
        sp.buckets[0] = { 248, 255, 222, 255 }; // Gold-white tip glint
        sp.buckets[1] = { 112, 238, 152, 255 }; // Emerald wind primary
        sp.buckets[2] = {  42, 176, 112, 255 }; // Forest jade mid
        sp.buckets[3] = {  18,  60,  44, 255 }; // Deep emerald rim
        sp.buckets[4] = { 196, 212, 136, 255 }; // Gold-green spark (lit)
        sp.buckets[5] = { 192, 232, 200, 255 }; // Wind wisp (lit)
        sp.ribbonThickVox = 2;
        sp.trailWindowSec = 0.080f;
    } else { // sword
        sp.buckets[0] = { 245, 255, 255, 255 }; // White-hot cyan core
        sp.buckets[1] = {  76, 232, 255, 255 }; // Cyan primary
        sp.buckets[2] = {  34, 152, 235, 255 }; // Deep sky mid
        sp.buckets[3] = {  20,  48,  98, 255 }; // Dark navy rim
        sp.buckets[4] = { 150, 180, 210, 255 }; // Metal/stone spark
        sp.buckets[5] = { 180, 210, 236, 255 }; // Pale haze
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.095f;
    }
    return sp;
}

static Camera3D MakeOrthoCam(Vector3 target, float orthoSize, float yawDeg, float pitchDeg) {
    Camera3D cam{};
    float yaw = yawDeg * DEG2RAD;
    float pitch = pitchDeg * DEG2RAD;
    float dist = 30.0f;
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

static void PoseModelAtTime(Model& model, const ModelAnimation& anim, float tSec) {
    int frameCount = std::max(1, anim.frameCount);
    if (anim.boneCount <= 0 || anim.framePoses == nullptr || anim.bones == nullptr) return;
    constexpr float kBakeDt = 0.017f;
    float maxT = (frameCount - 1) * kBakeDt;
    float tEff = std::clamp(tSec, 0.0f, maxT);
    float fpos = tEff / kBakeDt;
    int f0 = std::clamp(static_cast<int>(std::floor(fpos + 1e-4f)), 0, frameCount - 1);
    int f1 = std::min(f0 + 1, frameCount - 1);
    float alpha = (f1 > f0) ? std::clamp(fpos - static_cast<float>(f0), 0.0f, 1.0f) : 0.0f;
    if (alpha < 1e-4f) alpha = 0.0f;
    std::vector<Transform> row(static_cast<size_t>(anim.boneCount));
    for (int b = 0; b < anim.boneCount; ++b) {
        const Transform& a = anim.framePoses[f0][b];
        const Transform& c = anim.framePoses[f1][b];
        if (alpha == 0.0f) { row[b] = a; continue; }
        row[b].translation = Vector3Lerp(a.translation, c.translation, alpha);
        row[b].rotation = QuaternionSlerp(a.rotation, c.rotation, alpha);
        row[b].scale = Vector3Lerp(a.scale, c.scale, alpha);
    }
    Transform* rows[1] = { row.data() };
    ModelAnimation tmp = anim;
    tmp.frameCount = 1;
    tmp.framePoses = rows;
    UpdateModelAnimationBones(model, tmp, 0);
}

struct ShaderSet {
    Shader lit{};
    Shader instStatic{};
    Shader outline{};

    int litUseSkinLoc = -1;
    int litEnableLitLoc = -1;
    int litCelLoc = -1;
    int litLightDirLoc = -1;
    int litPtPos0Loc = -1, litPtCol0Loc = -1, litPtPow0Loc = -1, litPtRad0Loc = -1;
    int litEnableShadowLoc = -1, litCaveMoodLoc = -1;

    int instEnableLitLoc = -1;
    int instCelLoc = -1;
    int instLightDirLoc = -1;
    int instEnableShadowLoc = -1, instCaveMoodLoc = -1;

    int outlineTexelLoc = -1;
    int outlineRadiusLoc = -1;
    int outlineColorLoc = -1;
    int outlineOnlyLoc = -1;

    bool Load(const fs::path& shaderDir) {
        std::string litVs = (shaderDir / "voxel_lit.vs").string();
        std::string litFs = (shaderDir / "voxel_lit.fs").string();
        std::string instVs = (shaderDir / "voxel_instanced_static.vs").string();
        std::string outFs = (shaderDir / "outline_post.fs").string();

        lit = LoadShader(litVs.c_str(), litFs.c_str());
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
        litEnableShadowLoc = GetShaderLocation(lit, "enableShadow");
        litCaveMoodLoc = GetShaderLocation(lit, "caveMood");

        instStatic = LoadShader(instVs.c_str(), litFs.c_str());
        instStatic.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(instStatic, "mvp");
        instStatic.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocationAttrib(instStatic, "instanceTransform");
        instEnableLitLoc = GetShaderLocation(instStatic, "enableLighting");
        instCelLoc = GetShaderLocation(instStatic, "celShading");
        instLightDirLoc = GetShaderLocation(instStatic, "lightDir");
        instEnableShadowLoc = GetShaderLocation(instStatic, "enableShadow");
        instCaveMoodLoc = GetShaderLocation(instStatic, "caveMood");

        outline = LoadShader(nullptr, outFs.c_str());
        outlineTexelLoc = GetShaderLocation(outline, "texelSize");
        outlineRadiusLoc = GetShaderLocation(outline, "outlineRadius");
        outlineColorLoc = GetShaderLocation(outline, "outlineColor");
        outlineOnlyLoc = GetShaderLocation(outline, "outlineOnly");

        if (!lit.id || !instStatic.id || !outline.id) return false;

        Vector3 lightDir = Vector3Normalize({ 0.43f, 0.76f, 0.49f });
        float ld[3] = { lightDir.x, lightDir.y, lightDir.z };
        int zero = 0, one = 1;

        SetShaderValue(lit, litEnableLitLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litCelLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litEnableShadowLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litCaveMoodLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(lit, litLightDirLoc, ld, SHADER_UNIFORM_VEC3);

        SetShaderValue(instStatic, instEnableLitLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instCelLoc, &one, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instEnableShadowLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instCaveMoodLoc, &zero, SHADER_UNIFORM_INT);
        SetShaderValue(instStatic, instLightDirLoc, ld, SHADER_UNIFORM_VEC3);

        float outCol[4] = { 18.0f / 255.0f, 10.0f / 255.0f, 22.0f / 255.0f, 1.0f };
        float outRad = 2.0f;
        SetShaderValue(outline, outlineColorLoc, outCol, SHADER_UNIFORM_VEC4);
        SetShaderValue(outline, outlineRadiusLoc, &outRad, SHADER_UNIFORM_FLOAT);
        SetShaderValue(outline, outlineOnlyLoc, &zero, SHADER_UNIFORM_INT);
        return true;
    }

    void SetPointLight0(Vector3 pos, Vector3 col, float power, float radius) const {
        float p[3] = { pos.x, pos.y, pos.z };
        float c[3] = { col.x, col.y, col.z };
        SetShaderValue(lit, litPtPos0Loc, p, SHADER_UNIFORM_VEC3);
        SetShaderValue(lit, litPtCol0Loc, c, SHADER_UNIFORM_VEC3);
        SetShaderValue(lit, litPtPow0Loc, &power, SHADER_UNIFORM_FLOAT);
        SetShaderValue(lit, litPtRad0Loc, &radius, SHADER_UNIFORM_FLOAT);
    }

    void Unload() const {
        if (lit.id) UnloadShader(lit);
        if (instStatic.id) UnloadShader(instStatic);
        if (outline.id) UnloadShader(outline);
    }
};

struct GroundGrid {
    Mesh cubeMesh{};
    Material mat{};
    PersistentInstanceBuffer bufA;
    PersistentInstanceBuffer bufB;

    void Init() {
        cubeMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
        mat = LoadMaterialDefault();
        std::vector<float16> xA, xB;
        float step = 0.5f;
        int half = 8;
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
    }

    void Draw(ShaderSet& sh) {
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

    void Unload() {
        bufA.Unload();
        bufB.Unload();
        UnloadMesh(cubeMesh);
        mat.shader.id = rlGetShaderIdDefault();
        UnloadMaterial(mat);
    }
};

struct VfxBuckets {
    std::vector<float16> matrices[6];
    Mesh cubeMesh{};
    Material cubeMat{};
    PersistentInstanceBuffer bufs[6];
    bool ready = false;

    void Init() {
        if (ready) return;
        cubeMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
        cubeMat = LoadMaterialDefault();
        for (int i = 0; i < 6; ++i) bufs[i].Reserve(1024);
        ready = true;
    }

    void Clear() {
        for (int i = 0; i < 6; ++i) matrices[i].clear();
    }

    int TotalCubes() const {
        int n = 0;
        for (int i = 0; i < 6; ++i) n += static_cast<int>(matrices[i].size());
        return n;
    }

    void AddBox(int bucket, Vector3 center, Vector3 scale, Vector3 rotRad) {
        if (bucket < 0 || bucket >= 6) return;
        Matrix m = MatrixMultiply(
            MatrixMultiply(MatrixScale(scale.x, scale.y, scale.z), MatrixRotateXYZ(rotRad)),
            MatrixTranslate(center.x, center.y, center.z));
        matrices[bucket].push_back(MatrixToFloatV(m));
    }

    int Draw(ShaderSet& sh, const StylePalette& pal) {
        int drawCalls = 0;
        for (int i = 0; i < 6; ++i) {
            if (matrices[i].empty()) continue;
            int litVal = pal.litBucket[i] ? 1 : 0;
            SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &litVal, SHADER_UNIFORM_INT);
            InstancedDrawPass pass;
            pass.Begin(sh.instStatic);
            bufs[i].UploadFloat16(matrices[i], true);
            cubeMat.maps[MATERIAL_MAP_DIFFUSE].color = pal.buckets[i];
            drawCalls += pass.DrawMeshPersistentCulled(cubeMesh, cubeMat, bufs[i], nullptr, 0x7Fu);
            pass.End();
        }
        int on = 1;
        SetShaderValue(sh.instStatic, sh.instEnableLitLoc, &on, SHADER_UNIFORM_INT);
        return drawCalls;
    }

    void Unload() {
        if (!ready) return;
        for (int i = 0; i < 6; ++i) bufs[i].Unload();
        UnloadMesh(cubeMesh);
        cubeMat.shader.id = rlGetShaderIdDefault();
        UnloadMaterial(cubeMat);
        ready = false;
    }
};

static inline int QuantCoord(float x) {
    return static_cast<int>(std::llround(x * 70.0f));
}

static inline int FloorDiv(int a, int b) {
    int d = a / b;
    int r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) --d;
    return d;
}

static inline float SnapAngle45(float rad) {
    constexpr float kStep = PI * 0.25f;
    return std::round(rad / kStep) * kStep;
}

static Vector3 SampleVec3At(const std::vector<float>& times, const std::vector<Vector3>& vals, float t) {
    if (vals.empty()) return {};
    if (t <= times.front() || vals.size() == 1) return vals.front();
    if (t >= times.back()) return vals.back();
    auto it = std::upper_bound(times.begin(), times.end(), t);
    size_t i1 = static_cast<size_t>(it - times.begin());
    size_t i0 = i1 - 1;
    float dt = std::max(1e-6f, times[i1] - times[i0]);
    float a = std::clamp((t - times[i0]) / dt, 0.0f, 1.0f);
    return Vector3Lerp(vals[i0], vals[i1], a);
}

// Smooth ribbon geometry for --quantize 0 comparison
struct SmoothRibbonMesh {
    std::vector<Vector3> basePts;
    std::vector<Vector3> tipPts;
    std::vector<float> ages; // 0=tail .. 1=head
};

static void DrawSmoothRibbon(const SmoothRibbonMesh& rib, const StylePalette& pal, int& drawCalls) {
    if (rib.tipPts.size() < 2) return;
    rlDrawRenderBatchActive();
    rlDisableBackfaceCulling();
    rlDisableDepthMask();
    BeginBlendMode(BLEND_ALPHA);
    auto emitStrip = [&](float sStart, float sEnd, Color col, float alphaStart, float alphaEnd) {
        rlBegin(RL_TRIANGLES);
        for (size_t i = 0; i + 1 < rib.tipPts.size(); ++i) {
            float u0 = rib.ages[i];
            float u1 = rib.ages[i + 1];
            Vector3 p0a = Vector3Lerp(rib.basePts[i], rib.tipPts[i], sStart);
            Vector3 p0b = Vector3Lerp(rib.basePts[i], rib.tipPts[i], sEnd);
            Vector3 p1a = Vector3Lerp(rib.basePts[i + 1], rib.tipPts[i + 1], sStart);
            Vector3 p1b = Vector3Lerp(rib.basePts[i + 1], rib.tipPts[i + 1], sEnd);
            p0a = Vector3Lerp(p0b, p0a, 0.25f + 0.75f * u0);
            p1a = Vector3Lerp(p1b, p1a, 0.25f + 0.75f * u1);

            uint8_t a0 = static_cast<uint8_t>(std::clamp(alphaStart + (alphaEnd - alphaStart) * u0, 0.0f, 255.0f));
            uint8_t a1 = static_cast<uint8_t>(std::clamp(alphaStart + (alphaEnd - alphaStart) * u1, 0.0f, 255.0f));

            rlColor4ub(col.r, col.g, col.b, a0); rlVertex3f(p0a.x, p0a.y, p0a.z);
            rlColor4ub(col.r, col.g, col.b, a0); rlVertex3f(p0b.x, p0b.y, p0b.z);
            rlColor4ub(col.r, col.g, col.b, a1); rlVertex3f(p1b.x, p1b.y, p1b.z);

            rlColor4ub(col.r, col.g, col.b, a0); rlVertex3f(p0a.x, p0a.y, p0a.z);
            rlColor4ub(col.r, col.g, col.b, a1); rlVertex3f(p1b.x, p1b.y, p1b.z);
            rlColor4ub(col.r, col.g, col.b, a1); rlVertex3f(p1a.x, p1a.y, p1a.z);
        }
        rlEnd();
        rlDrawRenderBatchActive();
        ++drawCalls;
    };

    emitStrip(0.52f, 1.00f, pal.buckets[2], 70.0f, 200.0f);
    emitStrip(0.68f, 1.00f, pal.buckets[1], 110.0f, 240.0f);
    emitStrip(0.86f, 1.00f, pal.buckets[0], 150.0f, 255.0f);
    EndBlendMode();
    rlEnableDepthMask();
    rlEnableBackfaceCulling();
}

static void BuildQuantizedSlash(
    const SweepData& sw,
    float tNow,
    const StylePalette& pal,
    int thicknessVox,
    float trailWindowSec,
    int tailLodStepVox,
    VfxBuckets& vfx)
{
    if (sw.times.empty()) return;
    float tStart = std::max(0.0f, tNow - trailWindowSec);
    std::vector<std::tuple<float, Vector3, Vector3>> samples;
    for (size_t i = 0; i < sw.times.size(); ++i) {
        if (sw.times[i] < tStart || sw.times[i] > tNow) continue;
        if (sw.activeGate[i] || sw.speed[i] >= 0.45f * sw.speedThreshold) {
            samples.emplace_back(sw.times[i], sw.base[i], sw.tip[i]);
        }
    }
    if (!samples.empty() && std::get<0>(samples.back()) < tNow - 1e-4f) {
        samples.emplace_back(tNow, SampleVec3At(sw.times, sw.base, tNow), SampleVec3At(sw.times, sw.tip, tNow));
    }
    if (samples.size() < 2) return;

    float tMin = std::get<0>(samples.front());
    float tSpan = std::max(1e-4f, std::get<0>(samples.back()) - tMin);
    int halfThick = thicknessVox / 2;
    float maxSpan = 0.28f + 0.04f * static_cast<float>(std::clamp(thicknessVox, 1, 6));

    using CellKey = std::tuple<int, int, int>;

    // Legacy PoC-0 mode when tailLodStepVox <= 1 (no hollow culling, uniform 1/70m grid)
    if (tailLodStepVox <= 1) {
        std::map<CellKey, int> grid;
        auto putCell = [&](int ix, int iy, int iz, int bucket) {
            auto key = std::make_tuple(ix, iy, iz);
            auto it = grid.find(key);
            if (it == grid.end() || bucket < it->second) grid[key] = bucket;
        };

        for (size_t i = 0; i + 1 < samples.size(); ++i) {
            float ta = std::get<0>(samples[i]);
            float tb = std::get<0>(samples[i + 1]);
            Vector3 ba = std::get<1>(samples[i]);
            Vector3 pa = std::get<2>(samples[i]);
            Vector3 bb = std::get<1>(samples[i + 1]);
            Vector3 pb = std::get<2>(samples[i + 1]);

            float stepDist = std::max(Vector3Distance(pa, pb), Vector3Distance(ba, bb));
            int nTime = std::max(1, static_cast<int>(std::ceil(stepDist / kVoxSize)));
            for (int kt = 0; kt <= nTime; ++kt) {
                float ft = static_cast<float>(kt) / static_cast<float>(nTime);
                float tCur = ta + (tb - ta) * ft;
                float u = std::clamp((tCur - tMin) / tSpan, 0.0f, 1.0f);
                Vector3 bCur = Vector3Lerp(ba, bb, ft);
                Vector3 pCur = Vector3Lerp(pa, pb, ft);

                float sMin = 0.90f - maxSpan * std::pow(u, 0.72f);
                float bladeLen = Vector3Distance(bCur, pCur);
                int nRad = std::max(2, static_cast<int>(std::ceil(bladeLen * (1.0f - sMin) / kVoxSize)));

                for (int kr = 0; kr <= nRad; ++kr) {
                    float sNorm = static_cast<float>(kr) / static_cast<float>(nRad);
                    float s = sMin + (1.0f - sMin) * sNorm;
                    Vector3 pos = Vector3Lerp(bCur, pCur, s);
                    int cx = QuantCoord(pos.x);
                    int cy = QuantCoord(pos.y);
                    int cz = QuantCoord(pos.z);

                    int bucket = 2;
                    if (u > 0.62f && sNorm > 0.62f) bucket = 0;
                    else if (u > 0.28f && sNorm > 0.25f) bucket = 1;
                    else if (u < 0.14f || sNorm < 0.10f) bucket = 3;

                    int localHalf = (u > 0.55f && sNorm > 0.50f) ? halfThick : std::max(0, halfThick - 1);
                    for (int dy = -localHalf; dy <= localHalf; ++dy) {
                        int bCell = (std::abs(dy) == localHalf && localHalf >= 2 && bucket > 0) ? std::min(3, bucket + 1) : bucket;
                        putCell(cx, cy + dy, cz, bCell);
                    }
                }
            }
        }

        std::vector<CellKey> rimCells;
        for (const auto& kv : grid) {
            if (kv.second == 2) {
                int ix, iy, iz;
                std::tie(ix, iy, iz) = kv.first;
                auto below = std::make_tuple(ix, iy - 1, iz);
                if (grid.find(below) == grid.end()) rimCells.push_back(below);
            }
        }
        for (const auto& nb : rimCells) {
            putCell(std::get<0>(nb), std::get<1>(nb), std::get<2>(nb), 3);
        }

        Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
        for (const auto& kv : grid) {
            int ix, iy, iz;
            std::tie(ix, iy, iz) = kv.first;
            vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
        }
        return;
    }

    // Phase 1 Cell-Count LOD:
    // - Leading 35% (u >= 0.65): 1/70m fine cells + 6-neighbor hollow shell culling
    // - Trailing 65% (u < 0.65): coarse (tailLodStepVox / 70m) cells + single-shell thickness
    constexpr float kHeadSplitU = 0.65f;
    const int step = std::max(2, tailLodStepVox);
    std::map<CellKey, int> fineGrid;
    std::map<CellKey, int> coarseGrid;

    auto putFine = [&](int ix, int iy, int iz, int bucket) {
        auto key = std::make_tuple(ix, iy, iz);
        auto it = fineGrid.find(key);
        if (it == fineGrid.end() || bucket < it->second) fineGrid[key] = bucket;
    };
    auto putCoarse = [&](int ix, int iy, int iz, int bucket) {
        auto key = std::make_tuple(ix, iy, iz);
        auto it = coarseGrid.find(key);
        if (it == coarseGrid.end() || bucket < it->second) coarseGrid[key] = bucket;
    };

    for (size_t i = 0; i + 1 < samples.size(); ++i) {
        float ta = std::get<0>(samples[i]);
        float tb = std::get<0>(samples[i + 1]);
        Vector3 ba = std::get<1>(samples[i]);
        Vector3 pa = std::get<2>(samples[i]);
        Vector3 bb = std::get<1>(samples[i + 1]);
        Vector3 pb = std::get<2>(samples[i + 1]);

        float stepDist = std::max(Vector3Distance(pa, pb), Vector3Distance(ba, bb));
        int nTime = std::max(1, static_cast<int>(std::ceil(stepDist / kVoxSize)));
        for (int kt = 0; kt <= nTime; ++kt) {
            float ft = static_cast<float>(kt) / static_cast<float>(nTime);
            float tCur = ta + (tb - ta) * ft;
            float u = std::clamp((tCur - tMin) / tSpan, 0.0f, 1.0f);
            Vector3 bCur = Vector3Lerp(ba, bb, ft);
            Vector3 pCur = Vector3Lerp(pa, pb, ft);

            float sMin = 0.90f - maxSpan * std::pow(u, 0.72f);
            float bladeLen = Vector3Distance(bCur, pCur);
            float cellStepM = (u >= kHeadSplitU) ? kVoxSize : (step * kVoxSize * 0.75f);
            int nRad = std::max(2, static_cast<int>(std::ceil(bladeLen * (1.0f - sMin) / cellStepM)));

            for (int kr = 0; kr <= nRad; ++kr) {
                float sNorm = static_cast<float>(kr) / static_cast<float>(nRad);
                float s = sMin + (1.0f - sMin) * sNorm;
                Vector3 pos = Vector3Lerp(bCur, pCur, s);
                int cx = QuantCoord(pos.x);
                int cy = QuantCoord(pos.y);
                int cz = QuantCoord(pos.z);

                int bucket = 2;
                if (u > 0.62f && sNorm > 0.62f) bucket = 0;
                else if (u > 0.28f && sNorm > 0.25f) bucket = 1;
                else if (u < 0.14f || sNorm < 0.10f) bucket = 3;

                if (u >= kHeadSplitU) {
                    // Fine 1/70m head: crisp 1-vox sheet with thickness-scaled crest + seam bridge
                    putFine(cx, cy, cz, bucket);
                    if (u <= kHeadSplitU + 0.04f) {
                        putFine(cx, cy - 1, cz, std::min(3, bucket + (bucket == 2 ? 1 : 0)));
                    }
                    int extraY = std::max(0, (thicknessVox - 2) / 2);
                    if (extraY > 0 && u > 0.78f && sNorm > 0.56f) {
                        for (int dy = 1; dy <= extraY; ++dy) {
                            putFine(cx, cy + dy, cz, bucket);
                            if (thicknessVox >= 5) {
                                putFine(cx, cy - dy, cz, std::min(3, bucket + 1));
                            }
                        }
                    }
                } else {
                    int gx = FloorDiv(cx, step);
                    int gy = FloorDiv(cy, step);
                    int gz = FloorDiv(cz, step);
                    putCoarse(gx, gy, gz, bucket);
                    if (bucket == 2 && (u < 0.25f || sNorm < 0.18f)) {
                        // Subtle coarse dark rim below trailing edge
                        putCoarse(gx, gy - 1, gz, 3);
                    }
                }
            }
        }
    }

    // Fine 1/70m outer-bottom dark rim (only along midtone boundary)
    std::vector<CellKey> rimCells;
    for (const auto& kv : fineGrid) {
        if (kv.second == 2) {
            int ix, iy, iz;
            std::tie(ix, iy, iz) = kv.first;
            auto below = std::make_tuple(ix, iy - 1, iz);
            if (fineGrid.find(below) == fineGrid.end()) rimCells.push_back(below);
        }
    }
    for (const auto& nb : rimCells) {
        putFine(std::get<0>(nb), std::get<1>(nb), std::get<2>(nb), 3);
    }

    // Hollow shell thinning on fineGrid: drop 6-neighbor enclosed interior cubes
    Vector3 fineScale{ kVoxSize, kVoxSize, kVoxSize };
    auto hasFine = [&](int x, int y, int z) {
        return fineGrid.find(std::make_tuple(x, y, z)) != fineGrid.end();
    };
    for (const auto& kv : fineGrid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        bool interior = hasFine(ix + 1, iy, iz) && hasFine(ix - 1, iy, iz) &&
                        hasFine(ix, iy + 1, iz) && hasFine(ix, iy - 1, iz) &&
                        hasFine(ix, iy, iz + 1) && hasFine(ix, iy, iz - 1);
        if (!interior) {
            vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, fineScale, {});
        }
    }

    // Coarse 2/70m tail cubes (hollow-culled and skipped where fineGrid already covers the block)
    float coarseSize = step * kVoxSize;
    Vector3 coarseScale{ coarseSize, coarseSize, coarseSize };
    float centerOff = 0.5f * static_cast<float>(step - 1) * kVoxSize;
    auto hasCoarse = [&](int x, int y, int z) {
        return coarseGrid.find(std::make_tuple(x, y, z)) != coarseGrid.end();
    };
    for (const auto& kv : coarseGrid) {
        int gx, gy, gz;
        std::tie(gx, gy, gz) = kv.first;
        bool interior = hasCoarse(gx + 1, gy, gz) && hasCoarse(gx - 1, gy, gz) &&
                        hasCoarse(gx, gy + 1, gz) && hasCoarse(gx, gy - 1, gz) &&
                        hasCoarse(gx, gy, gz + 1) && hasCoarse(gx, gy, gz - 1);
        if (interior) continue;
        // Keep coarse cell unless all 4 horizontal fine corners in that layer are already populated
        int fx = gx * step;
        int fy = gy * step;
        int fz = gz * step;
        if (hasFine(fx, fy, fz) && hasFine(fx + 1, fy, fz) && hasFine(fx, fy, fz + 1) && hasFine(fx + 1, fy, fz + 1)) continue;
        Vector3 cPos{
            gx * coarseSize + centerOff,
            gy * coarseSize + centerOff,
            gz * coarseSize + centerOff
        };
        vfx.AddBox(kv.second, cPos, coarseScale, {});
    }
}

static void BuildSmoothSlashData(const SweepData& sw, float tNow, float trailWindowSec, SmoothRibbonMesh& out) {
    out.basePts.clear();
    out.tipPts.clear();
    out.ages.clear();
    float tStart = std::max(0.0f, tNow - trailWindowSec);
    std::vector<float> ts;
    for (size_t i = 0; i < sw.times.size(); ++i) {
        if (sw.times[i] < tStart || sw.times[i] > tNow) continue;
        if (sw.activeGate[i] || sw.speed[i] >= 0.45f * sw.speedThreshold) {
            ts.push_back(sw.times[i]);
        }
    }
    if (ts.empty()) return;
    if (ts.back() < tNow - 1e-4f) ts.push_back(tNow);
    float t0 = ts.front();
    float span = std::max(1e-4f, ts.back() - t0);
    for (float t : ts) {
        out.basePts.push_back(SampleVec3At(sw.times, sw.base, t));
        out.tipPts.push_back(SampleVec3At(sw.times, sw.tip, t));
        out.ages.push_back(std::clamp((t - t0) / span, 0.0f, 1.0f));
    }
}

static void AddImpactHitstop(
    Vector3 hitPos,
    const std::string& style,
    bool quantize,
    uint32_t seed,
    float hitstopRealT,
    bool hitstopRealPulse,
    VfxBuckets& vfx,
    int sparkScaleVox = 1,
    int overrideRingRadiusVox = 0)
{
    Pcg32 rng(seed ^ 0x9E3779B9u);
    int spMul = std::max(1, sparkScaleVox);
    auto snapPos = [&](Vector3 p) -> Vector3 {
        if (!quantize) return p;
        return {
            QuantCoord(p.x) * kVoxSize,
            QuantCoord(p.y) * kVoxSize,
            QuantCoord(p.z) * kVoxSize
        };
    };
    auto snapSize = [&](float s) -> float {
        if (!quantize) return s;
        int k = std::max(1, static_cast<int>(std::llround(s / kVoxSize)));
        return k * kVoxSize;
    };
    auto snapRot = [&](Vector3 r) -> Vector3 {
        if (!quantize) return r;
        return { SnapAngle45(r.x), SnapAngle45(r.y), SnapAngle45(r.z) };
    };

    Vector3 hp = snapPos(hitPos);
    bool heavy = (style == "axe");

    // Real-time breathing pulse during frozen hitstop frame
    float realT = std::max(0.0f, hitstopRealT);
    float pulse = hitstopRealPulse ? std::cos(realT * 46.0f) : 1.0f; // +1 at 0.00s -> -0.93 at 0.06s
    float coreScaleMul = hitstopRealPulse ? (0.85f + 0.35f * pulse) : 1.0f;
    float crossLenMul = hitstopRealPulse ? (1.0f + 0.38f * std::sin(std::min(realT * 25.0f, PI * 0.5f))) : 1.0f;
    float sparkDistMul = hitstopRealPulse ? (1.0f + std::min(0.60f, realT * 8.5f)) : 1.0f;

    // 1) White-hot impact flash core cubes at contact point
    float coreSz = snapSize((heavy ? 6 : 4) * kVoxSize * coreScaleMul);
    vfx.AddBox(0, hp, { coreSz, coreSz, coreSz }, snapRot({ 0.0f, PI * 0.25f, 0.0f }));

    // 2) Ultra-thin X-cross slash ribbons (breathes & pulses in real time during hitstop)
    float crossLen = snapSize((heavy ? 1.35f : 1.05f) * crossLenMul);
    float crossTh = snapSize(((heavy ? 4 : 3) + (pulse < 0.0f ? 1 : 0)) * kVoxSize);
    float yaw = quantize ? SnapAngle45(rng.Range(-0.5f, 0.5f) + (pulse < 0.0f ? PI * 0.25f : 0.0f)) : rng.Range(0.0f, 6.28f);
    vfx.AddBox(0, hp, { crossLen, crossTh, crossTh }, snapRot({ 0.40f, yaw, 0.75f }));
    vfx.AddBox(1, hp, { crossLen * 0.88f, crossTh, crossTh }, snapRot({ -0.40f, yaw, -0.75f }));

    // 3) Quantized radial hit sparks (expand outward with hitstopRealT)
    int sparkCount = heavy ? 26 : 18;
    for (int k = 0; k < sparkCount; ++k) {
        float theta = rng.Range(0.0f, 2.0f * PI);
        float phi = rng.Range(-0.45f, 0.85f);
        float dist = rng.Range(0.14f, heavy ? 0.62f : 0.48f) * sparkDistMul;
        Vector3 dir = {
            std::cos(phi) * std::cos(theta),
            std::sin(phi),
            std::cos(phi) * std::sin(theta)
        };
        Vector3 rawSp = Vector3Add(hp, Vector3Scale(dir, dist));
        rawSp.y = std::max(kVoxSize, rawSp.y);
        Vector3 spPos = snapPos(rawSp);
        float sz = snapSize(rng.Range(1.5f * kVoxSize, (heavy ? 4.2f : 3.0f) * kVoxSize) * (0.75f + 0.25f * spMul));
        int b = (k % 4 == 0) ? 0 : ((k % 3 == 0) ? 2 : 1);
        Vector3 rot = quantize ? Vector3{ 0.0f, SnapAngle45(theta), 0.0f }
                               : Vector3{ rng.Range(0, 6.28f), rng.Range(0, 6.28f), rng.Range(0, 6.28f) };
        vfx.AddBox(b, spPos, { sz * 1.5f, sz, sz }, rot);
    }

    // Secondary quantized hitstop pulse ring when hitstopRealT > 0.01s or overrideRingRadiusVox > 0
    if ((hitstopRealPulse && realT > 0.01f) || overrideRingRadiusVox > 0) {
        int ringRadVox = (overrideRingRadiusVox > 0)
            ? overrideRingRadiusVox
            : std::max(6, static_cast<int>(std::llround(10.0f + realT * 180.0f)));
        int steps = std::max(16, ringRadVox * 2);
        float rVoxSz = std::max(1, std::min(2, spMul)) * kVoxSize;
        for (int i = 0; i < steps; ++i) {
            float ang = (2.0f * PI * i) / steps;
            Vector3 rp = snapPos({
                hp.x + std::cos(ang) * ringRadVox * kVoxSize,
                std::max(kVoxSize, hp.y + std::sin(ang) * ringRadVox * kVoxSize * 0.6f),
                hp.z + std::sin(ang) * ringRadVox * kVoxSize * 0.6f
            });
            vfx.AddBox((i % 2 == 0) ? 0 : 1, rp, { rVoxSz, rVoxSz, rVoxSz }, {});
        }
    }
}

static void BuildGuardSpark(Vector3 anchor, const std::string& style, const StylePalette& pal, uint32_t seed, VfxBuckets& vfx) {
    Pcg32 rng(seed ^ 0x517cc1b7u);
    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    int ax = QuantCoord(anchor.x);
    int ay = QuantCoord(anchor.y);
    int az = QuantCoord(anchor.z);

    auto stampRing = [&](int radVox, int zOff, int b, bool windSwirl = false) {
        int steps = std::max(16, radVox * 8);
        for (int i = 0; i < steps; ++i) {
            if (windSwirl && ((i / 5) % 4 == 3)) continue;
            float ang = (2.0f * PI * i) / steps;
            int dx = static_cast<int>(std::llround(std::cos(ang) * radVox));
            int dy = static_cast<int>(std::llround(std::sin(ang) * radVox));
            put(ax + dx, ay + dy, az + zOff, b);
        }
    };

    if (style == "archer") {
        // Light emerald-gold wind ring for Archer_Guard
        stampRing(10, 1, 0, true);
        stampRing(14, 1, 1, true);
        stampRing(17, 0, 2, false);
        stampRing(18, 0, 3, true);
    } else {
        stampRing(4, 1, 0);
        stampRing(9, 1, 1);
        stampRing(14, 0, 2);
        stampRing(15, 0, 3);

        for (int d = -6; d <= 6; ++d) {
            put(ax + d, ay, az + 2, 0);
            put(ax, ay + d, az + 2, 0);
        }
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }

    int sparkCnt = (style == "archer") ? 14 : 22;
    for (int k = 0; k < sparkCnt; ++k) {
        float ang = rng.Range(0.0f, 2.0f * PI);
        float r = rng.Range(0.14f, 0.44f);
        float zf = rng.Range(0.04f, 0.28f);
        Vector3 p = {
            QuantCoord(anchor.x + std::cos(ang) * r) * kVoxSize,
            QuantCoord(anchor.y + std::sin(ang) * r) * kVoxSize,
            QuantCoord(anchor.z + zf) * kVoxSize
        };
        float sz = ((style == "archer") ? ((k % 2 == 0) ? 1 : 2) : ((k % 3 == 0) ? 2 : 3)) * kVoxSize;
        int b = (k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 2);
        vfx.AddBox(b, p, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
    (void)pal;
}

static void BuildMageBarrier(
    Vector3 rawAnchor,
    bool alignForwardZ,
    float elevationDeg,
    int radiusVox,
    uint32_t seed,
    VfxBuckets& vfx)
{
    (void)seed;
    Vector3 anchor = rawAnchor;
    if (alignForwardZ) {
        // Center horizontally in front of character torso along +Z
        anchor.x = rawAnchor.x * 0.12f;
        anchor.y = std::max(0.88f, rawAnchor.y);
        anchor.z = std::max(0.64f, rawAnchor.z);
    }

    float elevRad = alignForwardZ ? (elevationDeg * DEG2RAD) : 0.0f;
    float cosE = std::cos(elevRad);
    float sinE = std::sin(elevRad);

    std::map<std::tuple<int, int, int>, int> grid;
    auto putLocal = [&](float lxVox, float lyVox, float lzVox, int b) {
        // Rotate around X so normal tilts slightly upward (+sinE in Y, +cosE in Z)
        float ry = lyVox * cosE - lzVox * sinE;
        float rz = lyVox * sinE + lzVox * cosE;
        int ix = QuantCoord(anchor.x + lxVox * kVoxSize);
        int iy = QuantCoord(anchor.y + ry * kVoxSize);
        int iz = QuantCoord(anchor.z + rz * kVoxSize);
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    const int R = std::max(8, radiusVox);
    Vector2 hexVerts[6];
    for (int k = 0; k < 6; ++k) {
        float ang = (PI / 6.0f) + k * (PI / 3.0f);
        hexVerts[k] = { std::cos(ang) * R, std::sin(ang) * R };
    }

    auto drawLine = [&](Vector2 a, Vector2 b, float zOff, int bucket, int thick = 1) {
        int steps = std::max(4, static_cast<int>(std::ceil(Vector2Distance(a, b) * 1.5f)));
        for (int s = 0; s <= steps; ++s) {
            float t = static_cast<float>(s) / steps;
            float dx = a.x + (b.x - a.x) * t;
            float dy = a.y + (b.y - a.y) * t;
            putLocal(dx, dy, zOff, bucket);
            if (thick > 1) {
                putLocal(dx + 1.0f, dy, zOff, bucket);
                putLocal(dx, dy + 1.0f, zOff, bucket);
            }
        }
    };

    for (int k = 0; k < 6; ++k) {
        Vector2 a = hexVerts[k];
        Vector2 b = hexVerts[(k + 1) % 6];
        drawLine(a, b, 0.0f, 2, 2);
        drawLine({ a.x * 1.07f, a.y * 1.07f }, { b.x * 1.07f, b.y * 1.07f }, 0.0f, 3, 1);
        drawLine({ a.x * 0.62f, a.y * 0.62f }, { b.x * 0.62f, b.y * 0.62f }, 1.0f, 1, 1);
        drawLine({ a.x * 0.28f, a.y * 0.28f }, a, 0.0f, 2, 1);
    }

    for (int k = 0; k < 6; ++k) {
        Vector2 a = { hexVerts[k].x * 0.28f, hexVerts[k].y * 0.28f };
        Vector2 b = { hexVerts[(k + 1) % 6].x * 0.28f, hexVerts[(k + 1) % 6].y * 0.28f };
        drawLine(a, b, 2.0f, 0, 1);
    }
    for (int d = -4; d <= 4; ++d) {
        putLocal(static_cast<float>(d), 0.0f, 2.0f, 0);
        putLocal(0.0f, static_cast<float>(d), 2.0f, 0);
    }

    for (int k = 0; k < 6; ++k) {
        putLocal(hexVerts[k].x, hexVerts[k].y, 1.0f, 0);
        putLocal(hexVerts[k].x + 1.0f, hexVerts[k].y, 1.0f, 1);
        putLocal(hexVerts[k].x - 1.0f, hexVerts[k].y, 1.0f, 1);
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }
}

static void BuildCastCircle(
    Vector3 feetCenter,
    Vector3 staffTip,
    int radiusVox,
    int gatherParticles,
    uint32_t seed,
    VfxBuckets& vfx)
{
    Pcg32 rng(seed ^ 0x3C6EF372u);
    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    int cx = QuantCoord(feetCenter.x);
    int cz = QuantCoord(feetCenter.z);
    const int floorY = 1; // y = 1/70m above ground grid

    auto stampCircle = [&](int rVox, int iy, int bucket) {
        int steps = std::max(32, rVox * 8);
        for (int i = 0; i < steps; ++i) {
            float ang = (2.0f * PI * i) / steps;
            int dx = static_cast<int>(std::llround(std::cos(ang) * rVox));
            int dz = static_cast<int>(std::llround(std::sin(ang) * rVox));
            put(cx + dx, iy, cz + dz, bucket);
        }
    };

    auto drawFloorLine = [&](Vector2 a, Vector2 b, int iy, int bucket) {
        int steps = std::max(6, static_cast<int>(std::ceil(Vector2Distance(a, b) * 1.5f)));
        for (int s = 0; s <= steps; ++s) {
            float t = static_cast<float>(s) / steps;
            int dx = static_cast<int>(std::llround(a.x + (b.x - a.x) * t));
            int dz = static_cast<int>(std::llround(a.y + (b.y - a.y) * t));
            put(cx + dx, iy, cz + dz, bucket);
        }
    };

    int R = std::max(14, radiusVox);
    int rInner = std::max(8, static_cast<int>(std::llround(R * 0.62f)));

    // Double quantized floor rings + outer dark rim
    stampCircle(R + 1, floorY, 3);
    stampCircle(R, floorY, 2);
    stampCircle(R - 1, floorY, 1);
    stampCircle(rInner, floorY, 1);
    stampCircle(rInner - 1, floorY, 2);

    // Inscribed rotated squares (8-point rune star) between inner and outer rings
    for (int poly = 0; poly < 2; ++poly) {
        float offset = poly * (PI * 0.25f);
        Vector2 pts[4];
        for (int k = 0; k < 4; ++k) {
            float ang = offset + k * (PI * 0.5f);
            pts[k] = { std::cos(ang) * (R - 2), std::sin(ang) * (R - 2) };
        }
        for (int k = 0; k < 4; ++k) {
            drawFloorLine(pts[k], pts[(k + 1) % 4], floorY, (poly == 0) ? 1 : 2);
        }
    }

    // 8 cardinal/diagonal rune nodes glowing slightly raised at y = 2/70m
    for (int k = 0; k < 8; ++k) {
        float ang = k * (PI * 0.25f);
        int nx = cx + static_cast<int>(std::llround(std::cos(ang) * (R - 4)));
        int nz = cz + static_cast<int>(std::llround(std::sin(ang) * (R - 4)));
        put(nx, floorY + 1, nz, 0);
        put(nx + 1, floorY, nz, 0);
        put(nx - 1, floorY, nz, 0);
        put(nx, floorY, nz + 1, 0);
        put(nx, floorY, nz - 1, 0);
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }

    // Staff-tip focal core + converging rising mana cubes
    Vector3 tipSnap{
        QuantCoord(staffTip.x) * kVoxSize,
        QuantCoord(staffTip.y) * kVoxSize,
        QuantCoord(staffTip.z) * kVoxSize
    };
    vfx.AddBox(0, tipSnap, { 3 * kVoxSize, 3 * kVoxSize, 3 * kVoxSize }, { 0.0f, PI * 0.25f, 0.0f });
    vfx.AddBox(1, tipSnap, { 5 * kVoxSize, kVoxSize, kVoxSize }, {});
    vfx.AddBox(1, tipSnap, { kVoxSize, 5 * kVoxSize, kVoxSize }, {});
    vfx.AddBox(1, tipSnap, { kVoxSize, kVoxSize, 5 * kVoxSize }, {});

    for (int k = 0; k < gatherParticles; ++k) {
        float hFrac = rng.Range(0.08f, 0.96f); // 0=floor circle -> 1=staff tip
        float ang = hFrac * 4.5f + k * (2.0f * PI / std::max(1, gatherParticles));
        float rad = (R * kVoxSize * 0.85f) * (1.0f - hFrac * 0.82f) + rng.Range(-0.04f, 0.04f);
        float px = feetCenter.x + (staffTip.x - feetCenter.x) * (hFrac * hFrac) + std::cos(ang) * rad;
        float pz = feetCenter.z + (staffTip.z - feetCenter.z) * (hFrac * hFrac) + std::sin(ang) * rad;
        float py = std::max(2.0f * kVoxSize, 0.04f + (staffTip.y - 0.04f) * hFrac);
        Vector3 qPos{
            QuantCoord(px) * kVoxSize,
            QuantCoord(py) * kVoxSize,
            QuantCoord(pz) * kVoxSize
        };
        int szVox = (hFrac > 0.68f || k % 4 == 0) ? 2 : 1;
        float sz = szVox * kVoxSize;
        int b = (hFrac > 0.72f) ? 0 : ((k % 3 == 0) ? 2 : 1);
        vfx.AddBox(b, qPos, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

static void BuildGroundShockwave(
    Vector3 groundPos,
    float progress01,
    int maxRadiusVox,
    int debrisCount,
    const std::string& debrisKind,
    uint32_t seed,
    VfxBuckets& vfx)
{
    Pcg32 rng(seed ^ 0xA5A55A5Au);
    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    int gx = QuantCoord(groundPos.x);
    int gz = QuantCoord(groundPos.z);

    float p = std::clamp(progress01, 0.25f, 1.0f);
    int outerR = std::max(10, static_cast<int>(std::llround(maxRadiusVox * p)));
    int innerR = std::max(5, static_cast<int>(std::llround(outerR * 0.56f)));

    auto stampFloorRing = [&](int rVox, int iy, int b) {
        int steps = std::max(28, rVox * 8);
        for (int i = 0; i < steps; ++i) {
            float ang = (2.0f * PI * i) / steps;
            int dx = static_cast<int>(std::llround(std::cos(ang) * rVox));
            int dz = static_cast<int>(std::llround(std::sin(ang) * rVox));
            put(gx + dx, iy, gz + dz, b);
        }
    };

    // Impact crater flash & expanding double wave crest
    stampFloorRing(outerR + 2, 1, 3); // dark rim
    stampFloorRing(outerR + 1, 1, 2); // mid wash
    stampFloorRing(outerR, 2, 1);     // raised wave crest
    stampFloorRing(outerR - 1, 2, 0); // bright leading crest
    stampFloorRing(innerR, 1, 1);
    stampFloorRing(std::max(3, innerR - 1), 2, 0);

    // 8 radial quantized shock spokes / fissures
    for (int k = 0; k < 8; ++k) {
        float ang = k * (PI * 0.25f) + 0.15f;
        int spokeLen = outerR + 6;
        for (int r = 3; r <= spokeLen; ++r) {
            int dx = static_cast<int>(std::llround(std::cos(ang) * r));
            int dz = static_cast<int>(std::llround(std::sin(ang) * r));
            int b = (r < innerR) ? 0 : ((r <= outerR) ? 1 : 3);
            put(gx + dx, (r <= outerR) ? 2 : 1, gz + dz, b);
        }
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }

    // Outward flying quantized debris (lit earth clods or arcane crystals) + dust/mist puffs
    for (int k = 0; k < debrisCount; ++k) {
        float ang = (2.0f * PI * k) / std::max(1, debrisCount) + rng.Range(-0.18f, 0.18f);
        float radM = rng.Range(0.22f, std::max(0.32f, outerR * kVoxSize * 1.05f));
        float heightM = rng.Range(0.04f, 0.44f);
        Vector3 dp{
            QuantCoord(groundPos.x + std::cos(ang) * radM) * kVoxSize,
            std::max(kVoxSize, QuantCoord(heightM) * kVoxSize),
            QuantCoord(groundPos.z + std::sin(ang) * radM) * kVoxSize
        };
        int szVox = (k % 3 == 0) ? 3 : 2;
        float sz = szVox * kVoxSize;
        int bucket = 4; // lit debris
        if (debrisKind == "arcane_crystal" && (k % 4 == 0)) bucket = 1;
        else if (k % 5 == 4) bucket = 5; // lit dust/mist
        Vector3 rot = (debrisKind == "arcane_crystal")
            ? Vector3{ SnapAngle45(rng.Range(-0.5f, 0.5f)), SnapAngle45(ang), 0.0f }
            : Vector3{ 0.0f, SnapAngle45(ang), 0.0f };
        vfx.AddBox(bucket, dp, { sz, sz, sz }, rot);
    }
}

static void OrthonormalBasis(Vector3 dir, Vector3& uAxis, Vector3& vAxis) {
    Vector3 up = (std::abs(dir.y) < 0.9f) ? Vector3{ 0.0f, 1.0f, 0.0f } : Vector3{ 1.0f, 0.0f, 0.0f };
    uAxis = Vector3Normalize(Vector3CrossProduct(up, dir));
    vAxis = Vector3Normalize(Vector3CrossProduct(dir, uAxis));
}

static void BuildThrustLine(
    const SweepData& sw,
    float tNow,
    int thicknessVox,
    int lengthVox,
    int tailLodStepVox,
    int debrisCount,
    int sparkScaleVox,
    uint32_t seed,
    VfxBuckets& vfx)
{
    if (sw.times.empty()) return;
    Vector3 tip = SampleVec3At(sw.times, sw.tip, tNow);
    Vector3 base = SampleVec3At(sw.times, sw.base, tNow);
    Vector3 diff = Vector3Subtract(tip, base);
    float len = Vector3Length(diff);
    Vector3 dir = (len > 1e-5f) ? Vector3Scale(diff, 1.0f / len) : Vector3{ 0.0f, 0.0f, 1.0f };
    Vector3 uAxis{}, vAxis{};
    OrthonormalBasis(dir, uAxis, vAxis);

    Pcg32 rng(seed ^ 0x71E91337u);
    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    const int fwdLen = std::max(12, lengthVox);
    const int backLen = std::max(8, fwdLen / 3);
    const int halfT = std::max(1, thicknessVox / 2);
    const int wakeStep = std::max(1, tailLodStepVox);

    for (int s = -backLen; s <= fwdLen; ++s) {
        if (s < 0 && (wakeStep > 1) && ((-s) % wakeStep != 0)) continue;
        float tNorm = static_cast<float>(s + backLen) / static_cast<float>(fwdLen + backLen);
        Vector3 center = Vector3Add(tip, Vector3Scale(dir, s * kVoxSize));
        int localR = (s >= 0 && s <= fwdLen * 2 / 3) ? halfT : ((s > fwdLen * 5 / 6) ? 0 : std::max(0, halfT - 1));
        for (int du = -localR; du <= localR; ++du) {
            for (int dv = -localR; dv <= localR; ++dv) {
                if (std::abs(du) + std::abs(dv) > localR + 1) continue;
                Vector3 p = Vector3Add(center, Vector3Add(Vector3Scale(uAxis, du * kVoxSize), Vector3Scale(vAxis, dv * kVoxSize)));
                int ix = QuantCoord(p.x);
                int iy = QuantCoord(p.y);
                int iz = QuantCoord(p.z);
                int b = 2;
                if (du == 0 && dv == 0 && s >= -2) b = 0;
                else if (std::abs(du) + std::abs(dv) <= 1 && tNorm > 0.25f) b = 1;
                else if (dv < 0 || s < 0) b = 3;
                put(ix, iy, iz, b);
            }
        }
    }

    // Two quantized piercing shock rings around spear tip & mid-beam
    auto stampBeamRing = [&](Vector3 origin, int radVox, int bucket) {
        int steps = std::max(16, radVox * 6);
        for (int i = 0; i < steps; ++i) {
            float ang = (2.0f * PI * i) / steps;
            Vector3 p = Vector3Add(origin, Vector3Add(
                Vector3Scale(uAxis, std::cos(ang) * radVox * kVoxSize),
                Vector3Scale(vAxis, std::sin(ang) * radVox * kVoxSize)));
            put(QuantCoord(p.x), QuantCoord(p.y), QuantCoord(p.z), bucket);
        }
    };
    stampBeamRing(tip, std::max(5, thicknessVox * 3), 1);
    stampBeamRing(Vector3Add(tip, Vector3Scale(dir, fwdLen * 0.35f * kVoxSize)), std::max(4, thicknessVox * 2), 0);

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }

    // Piercing forward shards past the thrust tip
    int spSzVox = std::max(1, sparkScaleVox);
    for (int k = 0; k < debrisCount; ++k) {
        float distM = rng.Range(0.10f, fwdLen * kVoxSize * 1.25f);
        float ang = rng.Range(0.0f, 2.0f * PI);
        float radM = rng.Range(0.04f, 0.24f);
        Vector3 raw = Vector3Add(
            Vector3Add(tip, Vector3Scale(dir, distM)),
            Vector3Add(Vector3Scale(uAxis, std::cos(ang) * radM), Vector3Scale(vAxis, std::sin(ang) * radM)));
        raw.y = std::max(kVoxSize, raw.y);
        Vector3 qPos{
            QuantCoord(raw.x) * kVoxSize,
            QuantCoord(raw.y) * kVoxSize,
            QuantCoord(raw.z) * kVoxSize
        };
        float sx = (spSzVox + 1) * kVoxSize;
        float sy = spSzVox * kVoxSize;
        int b = (k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 4);
        vfx.AddBox(b, qPos, { sy, sy, sx }, { 0.0f, SnapAngle45(std::atan2(dir.x, dir.z)), 0.0f });
    }
}

static void BuildLimbSmear(
    const SweepData& sw,
    float tNow,
    int thicknessVox,
    float trailWindowSec,
    int tailLodStepVox,
    int ringRadiusVox,
    int flashCount,
    int sparkScaleVox,
    uint32_t seed,
    VfxBuckets& vfx)
{
    if (sw.times.empty()) return;
    float tStart = std::max(0.0f, tNow - trailWindowSec);
    std::vector<std::tuple<float, Vector3, Vector3>> samples;
    for (size_t i = 0; i < sw.times.size(); ++i) {
        if (sw.times[i] < tStart || sw.times[i] > tNow) continue;
        if (sw.activeGate[i] || sw.speed[i] >= 0.20f * sw.speedThreshold) {
            samples.emplace_back(sw.times[i], sw.base[i], sw.tip[i]);
        }
    }
    if (samples.size() < 2) {
        samples.clear();
        for (int k = 0; k <= 6; ++k) {
            float tk = tStart + (tNow - tStart) * (static_cast<float>(k) / 6.0f);
            samples.emplace_back(tk, SampleVec3At(sw.times, sw.base, tk), SampleVec3At(sw.times, sw.tip, tk));
        }
    }

    using CellKey = std::tuple<int, int, int>;
    std::map<CellKey, int> fineGrid;
    std::map<CellKey, int> coarseGrid;
    const int step = std::max(2, tailLodStepVox);
    const float tMin = std::get<0>(samples.front());
    const float tSpan = std::max(1e-4f, std::get<0>(samples.back()) - tMin);
    const int extraHalf = std::max(0, (thicknessVox - 1) / 2);

    auto putFine = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = fineGrid.find(k);
        if (it == fineGrid.end() || b < it->second) fineGrid[k] = b;
    };
    auto putCoarse = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = coarseGrid.find(k);
        if (it == coarseGrid.end() || b < it->second) coarseGrid[k] = b;
    };

    for (size_t i = 0; i + 1 < samples.size(); ++i) {
        float ta = std::get<0>(samples[i]);
        float tb = std::get<0>(samples[i + 1]);
        Vector3 ba = std::get<1>(samples[i]);
        Vector3 pa = std::get<2>(samples[i]);
        Vector3 bb = std::get<1>(samples[i + 1]);
        Vector3 pb = std::get<2>(samples[i + 1]);
        float dist = std::max(Vector3Distance(pa, pb), Vector3Distance(ba, bb));
        int nT = std::max(2, static_cast<int>(std::ceil(dist / kVoxSize)));
        for (int kt = 0; kt <= nT; ++kt) {
            float ft = static_cast<float>(kt) / static_cast<float>(nT);
            float u = std::clamp(((ta + (tb - ta) * ft) - tMin) / tSpan, 0.0f, 1.0f);
            Vector3 bCur = Vector3Lerp(ba, bb, ft);
            Vector3 pCur = Vector3Lerp(pa, pb, ft);
            // Expand radial smear width slightly around limb tip
            Vector3 radialDir = Vector3Subtract(pCur, bCur);
            float rLen = Vector3Length(radialDir);
            Vector3 bSmear = (rLen > 1e-4f) ? Vector3Subtract(pCur, Vector3Scale(radialDir, (0.9f + 0.7f * u) / std::max(0.15f, rLen) * rLen)) : bCur;
            int nR = std::max(3, thicknessVox + 2);
            for (int kr = 0; kr <= nR; ++kr) {
                float sNorm = static_cast<float>(kr) / static_cast<float>(nR);
                Vector3 pos = Vector3Lerp(bSmear, pCur, sNorm);
                int cx = QuantCoord(pos.x);
                int cy = QuantCoord(pos.y);
                int cz = QuantCoord(pos.z);
                int b = 2;
                if (u > 0.65f && sNorm > 0.55f) b = 0;
                else if (u > 0.25f && sNorm > 0.25f) b = 1;
                else if (u < 0.14f) b = 3;

                if (u >= 0.60f || tailLodStepVox <= 1) {
                    for (int dy = -extraHalf; dy <= extraHalf; ++dy) {
                        int bCell = (std::abs(dy) == extraHalf && extraHalf >= 1 && b > 0) ? std::min(3, b + 1) : b;
                        putFine(cx, cy + dy, cz, bCell);
                    }
                } else {
                    putCoarse(FloorDiv(cx, step), FloorDiv(cy, step), FloorDiv(cz, step), b);
                }
            }
        }
    }

    // Ki shock ring around active limb tip perpendicular to motion vector
    Vector3 tipNow = std::get<2>(samples.back());
    Vector3 tipPrev = std::get<2>(samples.front());
    Vector3 motion = Vector3Subtract(tipNow, tipPrev);
    Vector3 mDir = (Vector3Length(motion) > 1e-4f) ? Vector3Normalize(motion) : Vector3{ 0.0f, 0.0f, 1.0f };
    Vector3 uAx{}, vAx{};
    OrthonormalBasis(mDir, uAx, vAx);

    int ringR = std::max(6, ringRadiusVox);
    int rSteps = std::max(20, ringR * 6);
    for (int i = 0; i < rSteps; ++i) {
        float ang = (2.0f * PI * i) / rSteps;
        Vector3 rp = Vector3Add(tipNow, Vector3Add(
            Vector3Scale(uAx, std::cos(ang) * ringR * kVoxSize),
            Vector3Scale(vAx, std::sin(ang) * ringR * kVoxSize)));
        rp.y = std::max(kVoxSize, rp.y);
        putFine(QuantCoord(rp.x), QuantCoord(rp.y), QuantCoord(rp.z), (i % 3 == 0) ? 0 : 1);
        Vector3 rpOut = Vector3Add(tipNow, Vector3Add(
            Vector3Scale(uAx, std::cos(ang) * (ringR + 1) * kVoxSize),
            Vector3Scale(vAx, std::sin(ang) * (ringR + 1) * kVoxSize)));
        rpOut.y = std::max(kVoxSize, rpOut.y);
        putFine(QuantCoord(rpOut.x), QuantCoord(rpOut.y), QuantCoord(rpOut.z), 3);
    }

    Vector3 fineScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : fineGrid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, fineScale, {});
    }
    if (tailLodStepVox > 1) {
        float cSz = step * kVoxSize;
        Vector3 coarseScale{ cSz, cSz, cSz };
        float cOff = 0.5f * static_cast<float>(step - 1) * kVoxSize;
        for (const auto& kv : coarseGrid) {
            int gx, gy, gz;
            std::tie(gx, gy, gz) = kv.first;
            vfx.AddBox(kv.second, { gx * cSz + cOff, gy * cSz + cOff, gz * cSz + cOff }, coarseScale, {});
        }
    }

    // Multi-stage small flash cubes around limb strike point
    Pcg32 rng(seed ^ 0x3A21F00Du);
    int spMul = std::max(1, sparkScaleVox);
    for (int k = 0; k < flashCount; ++k) {
        float ang = rng.Range(0.0f, 2.0f * PI);
        float rad = rng.Range(0.06f, 0.34f);
        float zOff = rng.Range(-0.10f, 0.16f);
        Vector3 fp = Vector3Add(tipNow, Vector3Add(
            Vector3Scale(mDir, zOff),
            Vector3Add(Vector3Scale(uAx, std::cos(ang) * rad), Vector3Scale(vAx, std::sin(ang) * rad))));
        fp.y = std::max(kVoxSize, fp.y);
        Vector3 qPos{
            QuantCoord(fp.x) * kVoxSize,
            QuantCoord(fp.y) * kVoxSize,
            QuantCoord(fp.z) * kVoxSize
        };
        float sz = ((k % 3 == 0) ? (2 * spMul) : spMul) * kVoxSize;
        vfx.AddBox((k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 2), qPos, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

static void BuildArrowTrail(
    const SweepData& sw,
    float tNow,
    int thicknessVox,
    float trailWindowSec,
    int sampleCount,
    int lengthVox,
    int impactSparks,
    int sparkScaleVox,
    uint32_t seed,
    VfxBuckets& vfx)
{
    if (sw.times.empty()) return;
    // Find latest visible arrow pose at or before tNow (when weaponScale >= 0.5)
    size_t bestIdx = 0;
    bool foundVis = false;
    for (size_t i = 0; i < sw.times.size(); ++i) {
        if (sw.times[i] > tNow + 1e-4f) break;
        bool vis = sw.weaponScale.empty() || (i < sw.weaponScale.size() && sw.weaponScale[i] >= 0.5f);
        if (vis) {
            bestIdx = i;
            foundVis = true;
        }
    }
    Vector3 tip = foundVis ? sw.tip[bestIdx] : SampleVec3At(sw.times, sw.tip, tNow);
    Vector3 base = foundVis ? sw.base[bestIdx] : SampleVec3At(sw.times, sw.base, tNow);
    Vector3 diff = Vector3Subtract(tip, base);
    float dLen = Vector3Length(diff);
    Vector3 dir = (dLen > 1e-5f) ? Vector3Scale(diff, 1.0f / dLen) : Vector3{ 0.0f, 0.0f, 1.0f };
    Vector3 uAx{}, vAx{};
    OrthonormalBasis(dir, uAx, vAx);

    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    // 1) Forward quantized wind-piercing arrow streak from tip
    int fwdVox = std::max(10, lengthVox);
    int halfT = std::max(0, (thicknessVox - 1) / 2);
    for (int s = -6; s <= fwdVox; ++s) {
        Vector3 p = Vector3Add(tip, Vector3Scale(dir, s * kVoxSize));
        int r = (s >= 0 && s <= fwdVox / 2) ? halfT : 0;
        for (int du = -r; du <= r; ++du) {
            for (int dv = -r; dv <= r; ++dv) {
                Vector3 q = Vector3Add(p, Vector3Add(Vector3Scale(uAx, du * kVoxSize), Vector3Scale(vAx, dv * kVoxSize)));
                int b = (du == 0 && dv == 0 && s >= 0) ? 0 : ((s > fwdVox * 2 / 3) ? 2 : 1);
                put(QuantCoord(q.x), QuantCoord(q.y), QuantCoord(q.z), b);
            }
        }
    }

    // 2) 4..6 quantized wind-cut trail rings behind arrow tip along flight path
    int nRings = std::clamp(sampleCount, 2, 8);
    float trailLenM = std::max(0.35f, trailWindowSec * 8.5f);
    for (int rIdx = 0; rIdx < nRings; ++rIdx) {
        float frac = static_cast<float>(rIdx + 1) / static_cast<float>(nRings);
        Vector3 rCenter = Vector3Subtract(tip, Vector3Scale(dir, frac * trailLenM));
        int radVox = std::max(3, 7 - rIdx);
        int steps = std::max(14, radVox * 6);
        for (int i = 0; i < steps; ++i) {
            if ((i % 4) == 3) continue; // crisp broken wind-cut arc
            float ang = (2.0f * PI * i) / steps + frac * 0.4f;
            Vector3 rp = Vector3Add(rCenter, Vector3Add(
                Vector3Scale(uAx, std::cos(ang) * radVox * kVoxSize),
                Vector3Scale(vAx, std::sin(ang) * radVox * kVoxSize)));
            int b = (rIdx == 0) ? 0 : ((rIdx < 3) ? 1 : 2);
            put(QuantCoord(rp.x), QuantCoord(rp.y), QuantCoord(rp.z), b);
        }
    }

    Vector3 voxScale{ kVoxSize, kVoxSize, kVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVoxSize, iy * kVoxSize, iz * kVoxSize }, voxScale, {});
    }

    // 3) Small impact/flight wind sparks at arrow head
    Pcg32 rng(seed ^ 0x4B1D2025u);
    int spMul = std::max(1, sparkScaleVox);
    Vector3 headPos = Vector3Add(tip, Vector3Scale(dir, fwdVox * 0.65f * kVoxSize));
    for (int k = 0; k < impactSparks; ++k) {
        float ang = (2.0f * PI * k) / std::max(1, impactSparks) + rng.Range(-0.2f, 0.2f);
        float rad = rng.Range(0.06f, 0.26f);
        float fwd = rng.Range(-0.12f, 0.14f);
        Vector3 sp = Vector3Add(headPos, Vector3Add(
            Vector3Scale(dir, fwd),
            Vector3Add(Vector3Scale(uAx, std::cos(ang) * rad), Vector3Scale(vAx, std::sin(ang) * rad))));
        sp.y = std::max(kVoxSize, sp.y);
        Vector3 qPos{
            QuantCoord(sp.x) * kVoxSize,
            QuantCoord(sp.y) * kVoxSize,
            QuantCoord(sp.z) * kVoxSize
        };
        float sz = spMul * kVoxSize;
        vfx.AddBox((k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 4), qPos, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

static void BuildDrawGather(
    Vector3 bowAnchor,
    Vector3 arrowTip,
    float progress01,
    int radiusVox,
    int gatherParticles,
    int sparkScaleVox,
    uint32_t seed,
    VfxBuckets& vfx)
{
    Pcg32 rng(seed ^ 0x62B8A911u);
    float p = std::clamp(progress01, 0.0f, 1.0f);
    Vector3 focus = Vector3Lerp(bowAnchor, arrowTip, 0.65f);
    Vector3 focusSnap{
        QuantCoord(focus.x) * kVoxSize,
        QuantCoord(focus.y) * kVoxSize,
        QuantCoord(focus.z) * kVoxSize
    };

    // Focal diamond glint + thin quantized charge ring at drawn arrowhead
    int glSz = std::max(1, sparkScaleVox);
    vfx.AddBox(0, focusSnap, { 2 * glSz * kVoxSize, 2 * glSz * kVoxSize, 2 * glSz * kVoxSize }, { 0.0f, PI * 0.25f, 0.0f });
    vfx.AddBox(1, focusSnap, { 5 * kVoxSize, kVoxSize, kVoxSize }, {});
    vfx.AddBox(1, focusSnap, { kVoxSize, 5 * kVoxSize, kVoxSize }, {});

    int ringR = std::max(5, static_cast<int>(std::llround(radiusVox * (0.45f + 0.35f * (1.0f - p)))));
    int rSteps = std::max(16, ringR * 3);
    for (int i = 0; i < rSteps; ++i) {
        if ((i % 3) == 2) continue;
        float ang = (2.0f * PI * i) / rSteps + p * 1.6f;
        Vector3 rp{
            QuantCoord(focus.x + std::cos(ang) * ringR * kVoxSize * 0.35f) * kVoxSize,
            std::max(kVoxSize, QuantCoord(focus.y + std::sin(ang) * ringR * kVoxSize) * kVoxSize),
            QuantCoord(focus.z + std::sin(ang) * ringR * kVoxSize * 0.45f) * kVoxSize
        };
        vfx.AddBox((i % 2 == 0) ? 1 : 2, rp, { kVoxSize, kVoxSize, kVoxSize }, {});
    }

    // Converging quantized wind & gold cubes spiraling inward during bow draw
    float maxR = std::max(6, radiusVox) * kVoxSize;
    for (int k = 0; k < gatherParticles; ++k) {
        float phase = std::fmod(rng.Next01() + p * 0.85f, 1.0f);
        float rad = maxR * (1.0f - phase * 0.85f);
        float ang = phase * 5.2f + k * (2.0f * PI / std::max(1, gatherParticles));
        float yOff = rng.Range(-0.22f, 0.22f) * (1.0f - phase * 0.7f);
        Vector3 gp{
            QuantCoord(focus.x + std::cos(ang) * rad) * kVoxSize,
            std::max(kVoxSize, QuantCoord(focus.y + yOff) * kVoxSize),
            QuantCoord(focus.z + std::sin(ang) * rad) * kVoxSize
        };
        int b = (phase > 0.72f) ? 0 : ((k % 3 == 0) ? 4 : ((k % 2 == 0) ? 1 : 2));
        float sz = ((phase > 0.55f || k % 3 == 0) ? std::max(2, glSz) : 1) * kVoxSize;
        vfx.AddBox(b, gp, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

static bool IsOutlineInk(Color c) {
    return std::abs(static_cast<int>(c.r) - 18) <= 3 &&
           std::abs(static_cast<int>(c.g) - 10) <= 3 &&
           std::abs(static_cast<int>(c.b) - 22) <= 3;
}

static bool ColorsDiffer(Color a, Color b) {
    return std::abs(static_cast<int>(a.r) - static_cast<int>(b.r)) > 4 ||
           std::abs(static_cast<int>(a.g) - static_cast<int>(b.g)) > 4 ||
           std::abs(static_cast<int>(a.b) - static_cast<int>(b.b)) > 4;
}

static void DrawCharModel(const Model& model, ShaderSet& sh) {
    int useSkin = (model.boneCount > 0) ? 1 : 0;
    SetShaderValue(sh.lit, sh.litUseSkinLoc, &useSkin, SHADER_UNIFORM_INT);
    Matrix id = MatrixIdentity();
    for (int m = 0; m < model.meshCount; ++m) {
        Material mat = model.materials[model.meshMaterial[m]];
        mat.shader = sh.lit;
        DrawMesh(model.meshes[m], mat, id);
    }
}

static Vector3 ResolveAnchor(const std::string& mode, const SweepData& sw, bool hasSweep, float tNow) {
    if (!hasSweep) {
        if (mode == "guard_anchor") return { 0.0f, 0.92f, 0.64f };
        return { 0.0f, 0.0f, 0.0f };
    }
    if (mode == "weapon_tip") return SampleVec3At(sw.times, sw.tip, tNow);
    if (mode == "weapon_base") return SampleVec3At(sw.times, sw.base, tNow);
    if (mode == "ground_under_tip") {
        Vector3 p = SampleVec3At(sw.times, sw.tip, tNow);
        return { p.x, 0.0f, p.z };
    }
    if (mode == "ground_under_base") {
        Vector3 p = SampleVec3At(sw.times, sw.base, tNow);
        return { p.x, 0.0f, p.z };
    }
    if (mode == "guard_anchor") return sw.guardAnchor;
    if (mode == "bow_anchor") return sw.bowPos.empty() ? sw.bowAnchor : SampleVec3At(sw.times, sw.bowPos, tNow);
    return { 0.0f, 0.0f, 0.0f };
}

struct JobParams {
    std::string glbPath;
    std::string sweepPath;
    std::string specPath;
    std::string clipNameArg;
    int clipArg = -1;
    float frame24 = 10.0f;
    std::string mode = "slash";
    int quantize = 1;
    int tailLod = -1;
    std::string passMode = "after";
    int hitstop = 0;
    float hitstopRealT = 0.0f;
    std::string style = "sword";
    uint32_t seed = 42;
    float camYaw = -45.0f;
    float camPitch = 20.0f;
    std::string outPng;
    std::string metricsOut;
    std::string tag;
    int overrideThicknessVox = -1;
    float overrideTrailWindowS = -1.0f;
    int overrideTailLodStepVox = -1;
    int overrideSparkScaleVox = -1;
    int overrideRingRadiusVox = -1;
};

struct CachedModelAsset {
    Model model{};
    ModelAnimation* anims = nullptr;
    int animCount = 0;
    bool valid = false;
};

struct CachedRefKey {
    std::string glbPath;
    int clipIdx = -1;
    int frameMilli = 0;
    int yawMilli = 0;
    int pitchMilli = 0;
    int lightPowerMilli = 0;
    int lightPosX = 0;
    int lightPosY = 0;
    int lightPosZ = 0;
    bool operator==(const CachedRefKey& o) const {
        return glbPath == o.glbPath && clipIdx == o.clipIdx &&
               frameMilli == o.frameMilli && yawMilli == o.yawMilli && pitchMilli == o.pitchMilli &&
               lightPowerMilli == o.lightPowerMilli && lightPosX == o.lightPosX &&
               lightPosY == o.lightPosY && lightPosZ == o.lightPosZ;
    }
};

struct RenderContext {
    ShaderSet shaders{};
    GroundGrid ground{};
    VfxBuckets vfx{};
    RenderTexture2D charRt{};
    RenderTexture2D captureRt{};

    std::map<std::string, CachedModelAsset> modelCache;
    std::map<std::string, SweepData> sweepCache;
    std::map<std::string, VfxSpec> specCache;

    bool hasCachedRef = false;
    CachedRefKey refKey{};
    Image charRefImg{};
    Image refImg{};

    void Init(const fs::path& shaderDir) {
        shaders.Load(shaderDir);
        ground.Init();
        vfx.Init();
        charRt = LoadRenderTexture(kWidth, kHeight);
        captureRt = LoadRenderTexture(kWidth, kHeight);
        SetTextureFilter(charRt.texture, TEXTURE_FILTER_POINT);
        SetTextureFilter(captureRt.texture, TEXTURE_FILTER_POINT);
    }

    const CachedModelAsset* GetModel(const std::string& glbPath) {
        auto it = modelCache.find(glbPath);
        if (it != modelCache.end()) return it->second.valid ? &it->second : nullptr;
        CachedModelAsset asset{};
        asset.model = LoadModel(glbPath.c_str());
        if (asset.model.meshCount <= 0) {
            modelCache[glbPath] = asset;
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
            asset.anims = LoadModelAnimations(glbPath.c_str(), &asset.animCount);
        }
        asset.valid = true;
        modelCache[glbPath] = asset;
        return &modelCache[glbPath];
    }

    bool GetSweep(const std::string& path, SweepData& out) {
        auto it = sweepCache.find(path);
        if (it != sweepCache.end()) { out = it->second; return true; }
        SweepData sw{};
        if (!LoadSweepJson(path, sw)) return false;
        sweepCache[path] = sw;
        out = std::move(sw);
        return true;
    }

    VfxSpec GetSpec(const std::string& path) {
        auto it = specCache.find(path);
        if (it != specCache.end()) return it->second;
        VfxSpec sp = LoadVfxSpec(path);
        specCache[path] = sp;
        return sp;
    }

    void UnloadAll() {
        if (hasCachedRef) {
            UnloadImage(charRefImg);
            UnloadImage(refImg);
            hasCachedRef = false;
        }
        UnloadRenderTexture(charRt);
        UnloadRenderTexture(captureRt);
        vfx.Unload();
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
};

static std::string JsonEscape(const std::string& s) {
    std::string out;
    out.reserve(s.size() + 4);
    for (char c : s) {
        if (c == '"' || c == '\\') { out.push_back('\\'); out.push_back(c); }
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else out.push_back(c);
    }
    return out;
}

static bool EvaluateJob(RenderContext& ctx, const JobParams& job, bool isBatch, std::string& outJsonLine) {
    SweepData sweep{};
    bool hasSweep = false;
    if (!job.sweepPath.empty()) {
        if (!ctx.GetSweep(job.sweepPath, sweep)) {
            std::cerr << "[ERROR] Failed to load sweep json: " << job.sweepPath << "\n";
            return false;
        }
        hasSweep = true;
    }

    bool useSpec = !job.specPath.empty();
    VfxSpec spec{};
    if (useSpec) {
        spec = ctx.GetSpec(job.specPath);
        if (spec.fallback && !isBatch) {
            std::cerr << "[WARN] " << spec.warning << ": static no-VFX fallback active for " << job.specPath << "\n";
        }
    }

    const CachedModelAsset* asset = ctx.GetModel(job.glbPath);
    if (!asset) {
        std::cerr << "[ERROR] Failed to load model: " << job.glbPath << "\n";
        return false;
    }
    Model model = asset->model;
    ModelAnimation* anims = asset->anims;
    int animCount = asset->animCount;

    std::string activeClipName = !job.clipNameArg.empty() ? job.clipNameArg : (hasSweep ? sweep.clip : "");
    int clipIdx = (job.clipArg >= 0) ? job.clipArg : (hasSweep ? sweep.clipIndex : 0);
    if (job.clipArg < 0 && !activeClipName.empty() && anims != nullptr) {
        for (int i = 0; i < animCount; ++i) {
            if (activeClipName == anims[i].name) {
                clipIdx = i;
                break;
            }
        }
    }
    if (anims != nullptr && animCount > 0) {
        clipIdx = std::clamp(clipIdx, 0, animCount - 1);
        if (activeClipName.empty()) activeClipName = anims[clipIdx].name;
        PoseModelAtTime(model, anims[clipIdx], job.frame24 / 24.0f);
    }

    ctx.vfx.Clear();
    StylePalette pal = GetStylePalette(job.style);
    float tNow = job.frame24 / 24.0f;
    SmoothRibbonMesh smoothRib{};
    bool drawSmoothRib = false;
    std::vector<std::string> activeEvents;

    ctx.shaders.SetPointLight0({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, 1.0f);
    float bestLightPower = 0.0f;
    Vector3 bestLightPos{ 0, 0, 0 };
    Vector3 bestLightCol{ 0, 0, 0 };
    float bestLightRadius = 1.0f;
    auto setLightIfStronger = [&](Vector3 pos, const StylePalette& p, float power, float radius) {
        if (power > bestLightPower) {
            bestLightPower = power;
            bestLightPos = pos;
            bestLightCol = { p.buckets[1].r / 255.0f, p.buckets[1].g / 255.0f, p.buckets[1].b / 255.0f };
            bestLightRadius = radius;
            ctx.shaders.SetPointLight0(pos, bestLightCol, power, radius);
        }
    };

    if (useSpec) {
        if (!spec.fallback) {
            for (VfxEventSpec ev : spec.events) {
                if (!activeClipName.empty() && ev.clip != activeClipName) continue;
                if (job.overrideThicknessVox > 0) ev.thicknessVox = job.overrideThicknessVox;
                if (job.overrideTrailWindowS > 0.0f) ev.trailWindowS = job.overrideTrailWindowS;
                if (job.overrideTailLodStepVox > 0) ev.tailLodStepVox = job.overrideTailLodStepVox;
                if (job.overrideSparkScaleVox > 0) ev.sparkScaleVox = job.overrideSparkScaleVox;
                if (job.overrideRingRadiusVox > 0) {
                    ev.ringRadiusVox = job.overrideRingRadiusVox;
                    ev.radiusVox = job.overrideRingRadiusVox;
                }
                pal = GetStylePalette(ev.style);

                if (ev.kind == "SweepRibbon") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (job.frame24 >= ev.startFrame24 - 1e-3f && job.frame24 <= ev.endFrame24 + 1e-3f);
                    }
                    if (!active || !hasSweep) continue;
                    int lodStep = (job.tailLod == 0) ? 1 : ev.tailLodStepVox;
                    if (job.quantize != 0) {
                        BuildQuantizedSlash(sweep, tNow, pal, ev.thicknessVox, ev.trailWindowS, lodStep, ctx.vfx);
                    } else {
                        BuildSmoothSlashData(sweep, tNow, ev.trailWindowS, smoothRib);
                        drawSmoothRib = true;
                    }
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "ImpactBurst") {
                    if (std::abs(job.frame24 - ev.triggerFrame24) > 1.25f) continue;
                    Vector3 hp = ResolveAnchor(ev.anchorMode, sweep, hasSweep, tNow);
                    AddImpactHitstop(hp, ev.style, job.quantize != 0, job.seed, job.hitstopRealT, ev.hitstopRealPulse,
                                     ctx.vfx, ev.sparkScaleVox, std::max(0, job.overrideRingRadiusVox));
                    float pulse = ev.hitstopRealPulse ? (0.75f + 0.65f * std::abs(std::cos(job.hitstopRealT * 46.0f))) : 1.0f;
                    setLightIfStronger(hp, pal, 2.2f * pulse, 2.4f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "GuardSpark") {
                    if (std::abs(job.frame24 - ev.triggerFrame24) > 4.0f) continue;
                    Vector3 gp = ResolveAnchor("guard_anchor", sweep, hasSweep, tNow);
                    BuildGuardSpark(gp, ev.style, pal, job.seed, ctx.vfx);
                    setLightIfStronger(gp, pal, 1.6f, 2.0f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "GuardBarrier") {
                    if (std::abs(job.frame24 - ev.triggerFrame24) > 4.0f) continue;
                    Vector3 gp = ResolveAnchor("guard_anchor", sweep, hasSweep, tNow);
                    BuildMageBarrier(gp, ev.alignForwardZ, ev.elevationDeg, ev.radiusVox, job.seed, ctx.vfx);
                    setLightIfStronger(gp, pal, 1.8f, 2.2f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "CastCircle") {
                    if (job.frame24 < ev.triggerFrame24 - 1e-3f || job.frame24 > ev.triggerFrame24 + ev.durationFrames24 + 1e-3f) continue;
                    Vector3 feet = ResolveAnchor(ev.anchorMode, sweep, hasSweep, tNow);
                    Vector3 tip = hasSweep ? SampleVec3At(sweep.times, sweep.tip, tNow) : Vector3{ -0.25f, 1.85f, -0.45f };
                    BuildCastCircle(feet, tip, ev.radiusVox, ev.gatherParticles, job.seed, ctx.vfx);
                    setLightIfStronger(tip, pal, 2.1f, 2.4f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "GroundShockwave") {
                    if (job.frame24 < ev.triggerFrame24 - 1e-3f || job.frame24 > ev.triggerFrame24 + ev.durationFrames24 + 1e-3f) continue;
                    Vector3 gPos = ResolveAnchor(ev.anchorMode, sweep, hasSweep, tNow);
                    float age = std::max(0.0f, job.frame24 - ev.triggerFrame24);
                    float prog = 0.34f + 0.66f * std::clamp(age / std::max(1.0f, ev.durationFrames24), 0.0f, 1.0f);
                    BuildGroundShockwave(gPos, prog, ev.maxRadiusVox, ev.debrisCount, ev.debrisKind, job.seed, ctx.vfx);
                    setLightIfStronger({ gPos.x, 0.25f, gPos.z }, pal, 1.9f, 2.4f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "ThrustLine") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (job.frame24 >= ev.startFrame24 - 1e-3f && job.frame24 <= ev.endFrame24 + 1e-3f);
                    } else {
                        active = (std::abs(job.frame24 - ev.triggerFrame24) <= ev.trailWindowS * 24.0f + 0.5f);
                    }
                    if (!active || !hasSweep) continue;
                    int lodStep = (job.tailLod == 0) ? 1 : ev.tailLodStepVox;
                    BuildThrustLine(sweep, tNow, ev.thicknessVox, ev.lengthVox, lodStep, ev.debrisCount, ev.sparkScaleVox, job.seed, ctx.vfx);
                    Vector3 tp = SampleVec3At(sweep.times, sweep.tip, tNow);
                    setLightIfStronger(tp, pal, 2.0f, 2.2f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "LimbSmear") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (job.frame24 >= ev.startFrame24 - 1e-3f && job.frame24 <= ev.endFrame24 + 1e-3f);
                    } else {
                        active = (std::abs(job.frame24 - ev.triggerFrame24) <= ev.trailWindowS * 24.0f + 0.5f);
                    }
                    if (!active || !hasSweep) continue;
                    int lodStep = (job.tailLod == 0) ? 1 : ev.tailLodStepVox;
                    BuildLimbSmear(sweep, tNow, ev.thicknessVox, ev.trailWindowS, lodStep, ev.ringRadiusVox, ev.flashCount, ev.sparkScaleVox, job.seed, ctx.vfx);
                    Vector3 tp = SampleVec3At(sweep.times, sweep.tip, tNow);
                    setLightIfStronger(tp, pal, 2.0f, 2.2f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "ArrowTrail") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (job.frame24 >= ev.startFrame24 - 1e-3f && job.frame24 <= ev.endFrame24 + 1e-3f);
                    } else {
                        active = (std::abs(job.frame24 - ev.triggerFrame24) <= ev.trailWindowS * 24.0f + 0.5f);
                    }
                    if (!active || !hasSweep) continue;
                    BuildArrowTrail(sweep, tNow, ev.thicknessVox, ev.trailWindowS, ev.sampleCount, ev.lengthVox, ev.impactSparks, ev.sparkScaleVox, job.seed, ctx.vfx);
                    Vector3 tp = SampleVec3At(sweep.times, sweep.tip, tNow);
                    setLightIfStronger(tp, pal, 1.9f, 2.2f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "DrawGather") {
                    float f0 = (ev.startFrame24 >= 0.0f) ? ev.startFrame24 : ev.triggerFrame24;
                    float f1 = (ev.endFrame24 >= 0.0f) ? ev.endFrame24 : (ev.triggerFrame24 + ev.durationFrames24);
                    if (job.frame24 < f0 - 1e-3f || job.frame24 > f1 + 1e-3f) continue;
                    float prog = std::clamp((job.frame24 - f0) / std::max(1.0f, f1 - f0), 0.0f, 1.0f);
                    Vector3 bow = ResolveAnchor(ev.anchorMode, sweep, hasSweep, tNow);
                    Vector3 tip = hasSweep ? SampleVec3At(sweep.times, sweep.tip, tNow) : bow;
                    BuildDrawGather(bow, tip, prog, ev.radiusVox, ev.gatherParticles, ev.sparkScaleVox, job.seed, ctx.vfx);
                    setLightIfStronger(tip, pal, 1.8f, 2.0f);
                    activeEvents.push_back(ev.id + ":" + ev.kind);
                }
            }
        }
    } else {
        int lodStep = (job.tailLod == 0) ? 1 : 2;
        Vector3 hitPoint = hasSweep ? SampleVec3At(sweep.times, sweep.tip, tNow) : Vector3{ 0.0f, 1.0f, 0.5f };

        if (job.mode == "slash") {
            if (job.quantize != 0) {
                BuildQuantizedSlash(sweep, tNow, pal, pal.ribbonThickVox, pal.trailWindowSec, lodStep, ctx.vfx);
            } else {
                BuildSmoothSlashData(sweep, tNow, pal.trailWindowSec, smoothRib);
                drawSmoothRib = true;
            }
            if (job.hitstop != 0) {
                AddImpactHitstop(hitPoint, job.style, job.quantize != 0, job.seed, job.hitstopRealT, true, ctx.vfx);
                float pulse = 0.75f + 0.65f * std::abs(std::cos(job.hitstopRealT * 46.0f));
                setLightIfStronger(hitPoint, pal, 2.2f * pulse, 2.4f);
            }
        } else if (job.mode == "guard_spark") {
            BuildGuardSpark(sweep.guardAnchor, job.style, pal, job.seed, ctx.vfx);
            setLightIfStronger(sweep.guardAnchor, pal, 1.6f, 2.0f);
        } else if (job.mode == "mage_barrier") {
            BuildMageBarrier(sweep.guardAnchor, true, 8.0f, 26, job.seed, ctx.vfx);
            setLightIfStronger(sweep.guardAnchor, pal, 1.8f, 2.2f);
        } else if (job.mode == "cast_circle") {
            Vector3 tip = hasSweep ? SampleVec3At(sweep.times, sweep.tip, tNow) : Vector3{ -0.25f, 1.85f, -0.45f };
            BuildCastCircle({ 0.0f, 0.0f, 0.0f }, tip, 42, 28, job.seed, ctx.vfx);
            setLightIfStronger(tip, pal, 2.1f, 2.4f);
        } else if (job.mode == "ground_shockwave") {
            Vector3 base = hasSweep ? SampleVec3At(sweep.times, sweep.base, tNow) : Vector3{ 0.0f, 0.0f, 0.5f };
            BuildGroundShockwave({ base.x, 0.0f, base.z }, 0.42f, 56, 16, (job.style == "mage") ? "arcane_crystal" : "earth_clod", job.seed, ctx.vfx);
            setLightIfStronger({ base.x, 0.25f, base.z }, pal, 1.9f, 2.4f);
        } else if (job.mode == "thrust_line") {
            BuildThrustLine(sweep, tNow, 2, 44, lodStep, 14, 1, job.seed, ctx.vfx);
        } else if (job.mode == "limb_smear") {
            BuildLimbSmear(sweep, tNow, 3, pal.trailWindowSec, lodStep, 14, 10, 1, job.seed, ctx.vfx);
        } else if (job.mode == "arrow_trail") {
            BuildArrowTrail(sweep, tNow, 2, pal.trailWindowSec, 5, 36, 10, 1, job.seed, ctx.vfx);
        } else if (job.mode == "draw_gather") {
            Vector3 bow = ResolveAnchor("bow_anchor", sweep, hasSweep, tNow);
            BuildDrawGather(bow, hitPoint, 0.65f, 16, 24, 1, job.seed, ctx.vfx);
        }
    }

    Camera3D cam = MakeOrthoCam({ 0.0f, 0.80f, 0.0f }, 2.60f, job.camYaw, job.camPitch);
    auto drawVfx = [&](int& dc) {
        dc = 0;
        if (drawSmoothRib) {
            DrawSmoothRibbon(smoothRib, pal, dc);
        }
        dc += ctx.vfx.Draw(ctx.shaders, pal);
    };

    float texel[2] = { 1.0f / static_cast<float>(kWidth), 1.0f / static_cast<float>(kHeight) };
    SetShaderValue(ctx.shaders.outline, ctx.shaders.outlineTexelLoc, texel, SHADER_UNIFORM_VEC2);
    Rectangle srcRec = { 0.0f, 0.0f, static_cast<float>(kWidth), -static_cast<float>(kHeight) };

    CachedRefKey wantedKey{
        job.glbPath,
        clipIdx,
        static_cast<int>(std::llround(job.frame24 * 1000.0f)),
        static_cast<int>(std::llround(job.camYaw * 1000.0f)),
        static_cast<int>(std::llround(job.camPitch * 1000.0f)),
        static_cast<int>(std::llround(bestLightPower * 1000.0f)),
        static_cast<int>(std::llround(bestLightPos.x * 1000.0f)),
        static_cast<int>(std::llround(bestLightPos.y * 1000.0f)),
        static_cast<int>(std::llround(bestLightPos.z * 1000.0f))
    };

    if (bestLightPower > 0.0f) {
        ctx.shaders.SetPointLight0(bestLightPos, bestLightCol, bestLightPower, bestLightRadius);
    } else {
        ctx.shaders.SetPointLight0({ 0, 0, 0 }, { 0, 0, 0 }, 0.0f, 1.0f);
    }

    if (!ctx.hasCachedRef || !(ctx.refKey == wantedKey)) {
        if (ctx.hasCachedRef) {
            UnloadImage(ctx.charRefImg);
            UnloadImage(ctx.refImg);
            ctx.hasCachedRef = false;
        }
        BeginTextureMode(ctx.charRt);
        ClearBackground({ 0, 0, 0, 0 });
        BeginMode3D(cam);
        DrawCharModel(model, ctx.shaders);
        EndMode3D();
        EndTextureMode();
        glFinish();
        ctx.charRefImg = LoadImageFromTexture(ctx.charRt.texture);
        ImageFlipVertical(&ctx.charRefImg);

        BeginTextureMode(ctx.captureRt);
        ClearBackground({ 34, 42, 58, 255 });
        BeginMode3D(cam);
        ctx.ground.Draw(ctx.shaders);
        EndMode3D();
        BeginShaderMode(ctx.shaders.outline);
        DrawTextureRec(ctx.charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
        EndShaderMode();
        EndTextureMode();
        glFinish();
        ctx.refImg = LoadImageFromTexture(ctx.captureRt.texture);
        ImageFlipVertical(&ctx.refImg);
        ctx.refKey = wantedKey;
        ctx.hasCachedRef = true;
    }

    int vfxDrawCalls = 0;
    auto runFrame = [&]() {
        if (job.passMode == "before") {
            BeginTextureMode(ctx.charRt);
            ClearBackground({ 0, 0, 0, 0 });
            BeginMode3D(cam);
            DrawCharModel(model, ctx.shaders);
            drawVfx(vfxDrawCalls);
            EndMode3D();
            EndTextureMode();

            BeginTextureMode(ctx.captureRt);
            ClearBackground({ 34, 42, 58, 255 });
            BeginMode3D(cam);
            ctx.ground.Draw(ctx.shaders);
            EndMode3D();
            BeginShaderMode(ctx.shaders.outline);
            DrawTextureRec(ctx.charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
            EndShaderMode();
            EndTextureMode();
        } else {
            BeginTextureMode(ctx.charRt);
            ClearBackground({ 0, 0, 0, 0 });
            BeginMode3D(cam);
            DrawCharModel(model, ctx.shaders);
            EndMode3D();
            EndTextureMode();

            BeginTextureMode(ctx.captureRt);
            ClearBackground({ 34, 42, 58, 255 });
            BeginMode3D(cam);
            ctx.ground.Draw(ctx.shaders);
            EndMode3D();
            BeginShaderMode(ctx.shaders.outline);
            DrawTextureRec(ctx.charRt.texture, srcRec, { 0.0f, 0.0f }, WHITE);
            EndShaderMode();

            BeginMode3D(cam);
            rlDrawRenderBatchActive();
            rlColorMask(false, false, false, false);
            DrawCharModel(model, ctx.shaders);
            rlDrawRenderBatchActive();
            rlColorMask(true, true, true, true);
            drawVfx(vfxDrawCalls);
            EndMode3D();
            EndTextureMode();
        }
        glFinish();
    };

    if (!isBatch) runFrame(); // warmup in single-run mode
    auto t0 = std::chrono::steady_clock::now();
    runFrame();
    auto t1 = std::chrono::steady_clock::now();
    double frameMs = std::chrono::duration<double, std::milli>(t1 - t0).count();

    Image outImg = LoadImageFromTexture(ctx.captureRt.texture);
    ImageFlipVertical(&outImg);

    if (!job.outPng.empty()) {
        fs::path outPath(job.outPng);
        if (!outPath.parent_path().empty()) fs::create_directories(outPath.parent_path());
        ExportImage(outImg, job.outPng.c_str());
    }

    Color* cPixels = LoadImageColors(ctx.charRefImg);
    Color* rPixels = LoadImageColors(ctx.refImg);
    Color* oPixels = LoadImageColors(outImg);
    const int totalPx = kWidth * kHeight;
    int charSilhouettePx = 0;
    int vfxOccludingCharPx = 0;
    int vfxVisiblePx = 0;
    int outlineInkDiffPx = 0;
    int spuriousVfxInkPx = 0;

    for (int i = 0; i < totalPx; ++i) {
        bool diff = ColorsDiffer(oPixels[i], rPixels[i]);
        if (diff) ++vfxVisiblePx;
        bool inChar = cPixels[i].a > 128;
        if (inChar) {
            ++charSilhouettePx;
            if (diff) ++vfxOccludingCharPx;
        }
        bool inkRef = IsOutlineInk(rPixels[i]);
        bool inkOut = IsOutlineInk(oPixels[i]);
        if (inkRef != inkOut) {
            ++outlineInkDiffPx;
            if (!inkRef && inkOut) ++spuriousVfxInkPx;
        }
    }

    double charOcclusionRatio = static_cast<double>(vfxOccludingCharPx) / std::max(1, charSilhouettePx);
    double vfxScreenCoverage = static_cast<double>(vfxVisiblePx) / static_cast<double>(totalPx);
    int vfxCubeCount = ctx.vfx.TotalCubes();
    int effectiveTailLod = (job.tailLod == 0) ? 0 : 1;
    bool budgetOk = (vfxDrawCalls <= (useSpec ? spec.maxDrawCalls : 8)) &&
                    (vfxCubeCount <= (useSpec ? spec.maxCubes : 3000)) &&
                    (charOcclusionRatio <= (useSpec ? spec.maxCharOcclusionRatio : 0.35)) &&
                    (spuriousVfxInkPx == 0);

    std::ostringstream json;
    json << std::fixed << std::setprecision(6);
    json << "{\n";
    if (!job.tag.empty()) json << "  \"tag\": \"" << JsonEscape(job.tag) << "\",\n";
    json << "  \"vfx_draw_calls\": " << vfxDrawCalls << ",\n";
    json << "  \"vfx_cube_count\": " << vfxCubeCount << ",\n";
    json << "  \"frame_ms\": " << frameMs << ",\n";
    json << "  \"pass_mode\": \"" << JsonEscape(job.passMode) << "\",\n";
    json << "  \"quantized\": " << (job.quantize != 0 ? "true" : "false") << ",\n";
    json << "  \"tail_lod\": " << effectiveTailLod << ",\n";
    json << "  \"hitstop_real_t\": " << job.hitstopRealT << ",\n";
    json << "  \"fallback\": " << (spec.fallback ? "true" : "false") << ",\n";
    json << "  \"warning\": \"" << JsonEscape(spec.warning) << "\",\n";
    json << "  \"clip\": \"" << JsonEscape(activeClipName) << "\",\n";
    json << "  \"frame_24\": " << job.frame24 << ",\n";
    json << "  \"budget_ok\": " << (budgetOk ? "true" : "false") << ",\n";
    json << "  \"active_events\": [";
    for (size_t i = 0; i < activeEvents.size(); ++i) {
        if (i > 0) json << ", ";
        json << "\"" << JsonEscape(activeEvents[i]) << "\"";
    }
    json << "],\n";
    json << "  \"char_silhouette_px\": " << charSilhouettePx << ",\n";
    json << "  \"vfx_occluding_char_px\": " << vfxOccludingCharPx << ",\n";
    json << "  \"char_occlusion_ratio\": " << charOcclusionRatio << ",\n";
    json << "  \"vfx_visible_px\": " << vfxVisiblePx << ",\n";
    json << "  \"vfx_screen_coverage\": " << vfxScreenCoverage << ",\n";
    json << "  \"outline_ink_diff_px\": " << outlineInkDiffPx << ",\n";
    json << "  \"spurious_vfx_ink_px\": " << spuriousVfxInkPx << "\n";
    json << "}";

    if (!job.metricsOut.empty()) {
        fs::path mp(job.metricsOut);
        if (!mp.parent_path().empty()) fs::create_directories(mp.parent_path());
        std::ofstream mf(mp);
        mf << json.str() << "\n";
    }

    // Compact single-line JSON for --batch output
    std::ostringstream compact;
    compact << std::fixed << std::setprecision(6);
    compact << "{";
    if (!job.tag.empty()) compact << "\"tag\":\"" << JsonEscape(job.tag) << "\",";
    compact << "\"clip\":\"" << JsonEscape(activeClipName) << "\","
            << "\"frame_24\":" << job.frame24 << ","
            << "\"vfx_draw_calls\":" << vfxDrawCalls << ","
            << "\"vfx_cube_count\":" << vfxCubeCount << ","
            << "\"frame_ms\":" << frameMs << ","
            << "\"budget_ok\":" << (budgetOk ? "true" : "false") << ","
            << "\"char_silhouette_px\":" << charSilhouettePx << ","
            << "\"vfx_occluding_char_px\":" << vfxOccludingCharPx << ","
            << "\"char_occlusion_ratio\":" << charOcclusionRatio << ","
            << "\"vfx_visible_px\":" << vfxVisiblePx << ","
            << "\"vfx_screen_coverage\":" << vfxScreenCoverage << ","
            << "\"outline_ink_diff_px\":" << outlineInkDiffPx << ","
            << "\"spurious_vfx_ink_px\":" << spuriousVfxInkPx << ","
            << "\"active_events\":[";
    for (size_t i = 0; i < activeEvents.size(); ++i) {
        if (i > 0) compact << ",";
        compact << "\"" << JsonEscape(activeEvents[i]) << "\"";
    }
    compact << "]}";
    outJsonLine = compact.str();

    if (!isBatch) {
        std::string fname = job.outPng.empty() ? "none" : fs::path(job.outPng).filename().string();
        std::cout << "[VFX_POC2] out=" << fname
                  << " clip=" << activeClipName << " f24=" << job.frame24
                  << " fallback=" << (spec.fallback ? 1 : 0)
                  << " lod=" << effectiveTailLod
                  << " dc=" << vfxDrawCalls << " cubes=" << vfxCubeCount
                  << " occ=" << charOcclusionRatio
                  << " cov=" << vfxScreenCoverage
                  << " spurious_ink=" << spuriousVfxInkPx << " ms=" << frameMs << "\n";
    }

    UnloadImageColors(cPixels);
    UnloadImageColors(rPixels);
    UnloadImageColors(oPixels);
    UnloadImage(outImg);
    return true;
}

} // namespace

int main(int argc, char** argv) {
    JobParams single{};
    std::string batchPath;
    std::string batchOutPath;

    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto next = [&]() -> std::string { return (i + 1 < argc) ? argv[++i] : ""; };
        if (a == "--glb") single.glbPath = next();
        else if (a == "--sweep") single.sweepPath = next();
        else if (a == "--spec") single.specPath = next();
        else if (a == "--clip-name") single.clipNameArg = next();
        else if (a == "--clip") single.clipArg = std::atoi(next().c_str());
        else if (a == "--frame") single.frame24 = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--mode") single.mode = next();
        else if (a == "--quantize") single.quantize = std::atoi(next().c_str());
        else if (a == "--tail-lod") single.tailLod = std::atoi(next().c_str());
        else if (a == "--pass") single.passMode = next();
        else if (a == "--hitstop") single.hitstop = std::atoi(next().c_str());
        else if (a == "--hitstop-real-t") single.hitstopRealT = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--style") single.style = next();
        else if (a == "--seed") single.seed = static_cast<uint32_t>(std::strtoul(next().c_str(), nullptr, 10));
        else if (a == "--cam-yaw") single.camYaw = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--cam-pitch") single.camPitch = static_cast<float>(std::atof(next().c_str()));
        else if (a == "--out") single.outPng = next();
        else if (a == "--metrics-out") single.metricsOut = next();
        else if (a == "--batch") batchPath = next();
        else if (a == "--batch-out") batchOutPath = next();
    }

    if (batchPath.empty() && (single.glbPath.empty() || single.outPng.empty() || (single.sweepPath.empty() && single.specPath.empty()))) {
        std::cerr << "Usage: vfx_poc0 --glb <path> [--sweep <path>] [--spec <*.vfx.json>] "
                  << "[--clip <idx>] [--clip-name <name>] [--frame <24fps>] "
                  << "[--mode slash|guard_spark|mage_barrier|cast_circle|ground_shockwave|thrust_line|limb_smear|arrow_trail|draw_gather] "
                  << "[--quantize 1|0] [--tail-lod 0|1] [--pass after|before] "
                  << "[--hitstop 0|1] [--hitstop-real-t <sec>] [--style sword|axe|mage|spear|martial|archer] "
                  << "[--seed 42] [--cam-yaw -45] [--cam-pitch 20] --out <png> [--metrics-out <json>]\n"
                  << "   or: vfx_poc0 --batch <jobs.jsonl> [--batch-out <results.jsonl>]\n";
        return 1;
    }

    SetTraceLogLevel(LOG_WARNING);
    SetConfigFlags(FLAG_WINDOW_HIDDEN | FLAG_MSAA_4X_HINT);
    InitWindow(kWidth, kHeight, "combat_vfx_poc2");
    SetTargetFPS(60);

    fs::path exeDir = fs::path(argv[0]).parent_path();
    fs::path shaderDir = fs::exists(exeDir / "shaders") ? (exeDir / "shaders") : exeDir;

    RenderContext ctx{};
    ctx.Init(shaderDir);
    if (!ctx.shaders.lit.id || !ctx.shaders.instStatic.id || !ctx.shaders.outline.id) {
        std::cerr << "[ERROR] Failed to load shaders from " << shaderDir.string() << "\n";
        ctx.UnloadAll();
        CloseWindow();
        return 3;
    }

    int exitCode = 0;
    if (!batchPath.empty()) {
        std::ifstream bfs(batchPath);
        if (!bfs) {
            std::cerr << "[ERROR] Failed to open batch file: " << batchPath << "\n";
            ctx.UnloadAll();
            CloseWindow();
            return 2;
        }
        std::ofstream bofs;
        if (!batchOutPath.empty()) {
            fs::path bp(batchOutPath);
            if (!bp.parent_path().empty()) fs::create_directories(bp.parent_path());
            bofs.open(bp);
        }
        std::string line;
        while (std::getline(bfs, line)) {
            if (line.empty()) continue;
            bool onlyWs = true;
            for (char c : line) if (!std::isspace(static_cast<unsigned char>(c))) { onlyWs = false; break; }
            if (onlyWs) continue;
            JsonValue obj;
            JsonScanner sc(line);
            if (!sc.ParseValue(obj) || obj.type != JsonValue::JObject) {
                std::cerr << "[ERROR] Invalid JSONL line in batch\n";
                exitCode = 5;
                break;
            }
            JobParams job{};
            job.glbPath = obj.GetStr("glb");
            job.sweepPath = obj.GetStr("sweep");
            job.specPath = obj.GetStr("spec");
            job.clipNameArg = obj.GetStr("clip_name");
            job.clipArg = obj.GetInt("clip", -1);
            job.frame24 = static_cast<float>(obj.GetNum("frame", 10.0));
            job.mode = obj.GetStr("mode", "slash");
            job.quantize = obj.GetInt("quantize", 1);
            job.tailLod = obj.GetInt("tail_lod", -1);
            job.passMode = obj.GetStr("pass", "after");
            job.hitstop = obj.GetInt("hitstop", 0);
            job.hitstopRealT = static_cast<float>(obj.GetNum("hitstop_real_t", 0.0));
            job.style = obj.GetStr("style", "sword");
            job.seed = static_cast<uint32_t>(std::llround(obj.GetNum("seed", 42.0)));
            job.camYaw = static_cast<float>(obj.GetNum("cam_yaw", -45.0));
            job.camPitch = static_cast<float>(obj.GetNum("cam_pitch", 20.0));
            job.outPng = obj.GetStr("out_png");
            job.metricsOut = obj.GetStr("metrics_out");
            job.tag = obj.GetStr("tag");
            if (const JsonValue* ov = obj.Get("overrides")) {
                job.overrideThicknessVox = ov->GetInt("thickness_vox", -1);
                job.overrideTrailWindowS = static_cast<float>(ov->GetNum("trail_window_s", -1.0));
                job.overrideTailLodStepVox = ov->GetInt("tail_lod_step_vox", -1);
                job.overrideSparkScaleVox = ov->GetInt("spark_scale_vox", -1);
                job.overrideRingRadiusVox = ov->GetInt("ring_radius_vox", -1);
            }
            std::string jsonLine;
            if (!EvaluateJob(ctx, job, true, jsonLine)) {
                exitCode = 4;
                break;
            }
            if (bofs.is_open()) bofs << jsonLine << "\n";
            else std::cout << jsonLine << "\n";
        }
    } else {
        std::string jsonLine;
        if (!EvaluateJob(ctx, single, false, jsonLine)) {
            exitCode = 4;
        }
    }

    ctx.UnloadAll();
    CloseWindow();
    return exitCode;
}
