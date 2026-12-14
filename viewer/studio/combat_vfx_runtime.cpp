#include "combat_vfx_runtime.h"
#include "win_platform.h"
#include "research/combat_vfx/native/arcana_spells.hpp"
#include "research/combat_vfx/native/holy_cross_spell.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <tuple>

namespace fs = std::filesystem;

namespace studio {

namespace {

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

inline int QuantCoord(float x) {
    return static_cast<int>(std::llround(x * 70.0f));
}

inline int FloorDiv(int a, int b) {
    int d = a / b;
    int r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) --d;
    return d;
}

inline float SnapAngle45(float rad) {
    constexpr float kStep = PI * 0.25f;
    return std::round(rad / kStep) * kStep;
}

Vector3 SampleVec3At(const std::vector<float>& times, const std::vector<Vector3>& vals, float t) {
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

void OrthonormalBasis(Vector3 dir, Vector3& uAxis, Vector3& vAxis) {
    Vector3 up = (std::abs(dir.y) < 0.9f) ? Vector3{ 0.0f, 1.0f, 0.0f } : Vector3{ 1.0f, 0.0f, 0.0f };
    uAxis = Vector3Normalize(Vector3CrossProduct(up, dir));
    vAxis = Vector3Normalize(Vector3CrossProduct(dir, uAxis));
}

std::string ToLowerAscii(std::string s) {
    for (char& c : s) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return s;
}

void BuildQuantizedSlash(
    const SweepData& sw,
    float tNow,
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
        if ((i < sw.activeGate.size() && sw.activeGate[i]) ||
            (i < sw.speed.size() && sw.speed[i] >= 0.45f * sw.speedThreshold)) {
            samples.emplace_back(sw.times[i], sw.base[i], sw.tip[i]);
        }
    }
    if (!samples.empty() && std::get<0>(samples.back()) < tNow - 1e-4f) {
        float spdNow = 0.0f;
        if (!sw.speed.empty()) {
            size_t idx = std::min(sw.speed.size() - 1,
                static_cast<size_t>(std::lower_bound(sw.times.begin(), sw.times.end(), tNow) - sw.times.begin()));
            spdNow = sw.speed[idx];
        }
        if (spdNow >= 0.35f * sw.speedThreshold) {
            samples.emplace_back(tNow, SampleVec3At(sw.times, sw.base, tNow), SampleVec3At(sw.times, sw.tip, tNow));
        }
    }
    if (samples.size() < 2) return;

    float tMin = std::get<0>(samples.front());
    float tSpan = std::max(1e-4f, std::get<0>(samples.back()) - tMin);
    int halfThick = thicknessVox / 2;
    float maxSpan = 0.28f + 0.04f * static_cast<float>(std::clamp(thicknessVox, 1, 6));

    using CellKey = std::tuple<int, int, int>;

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
            int nTime = std::max(1, static_cast<int>(std::ceil(stepDist / kVfxVoxSize)));
            for (int kt = 0; kt <= nTime; ++kt) {
                float ft = static_cast<float>(kt) / static_cast<float>(nTime);
                float tCur = ta + (tb - ta) * ft;
                float u = std::clamp((tCur - tMin) / tSpan, 0.0f, 1.0f);
                Vector3 bCur = Vector3Lerp(ba, bb, ft);
                Vector3 pCur = Vector3Lerp(pa, pb, ft);

                float sMin = 0.90f - maxSpan * std::pow(u, 0.72f);
                float bladeLen = Vector3Distance(bCur, pCur);
                int nRad = std::max(2, static_cast<int>(std::ceil(bladeLen * (1.0f - sMin) / kVfxVoxSize)));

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

        Vector3 voxScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
        for (const auto& kv : grid) {
            int ix, iy, iz;
            std::tie(ix, iy, iz) = kv.first;
            vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, voxScale, {});
        }
        return;
    }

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
        int nTime = std::max(1, static_cast<int>(std::ceil(stepDist / kVfxVoxSize)));
        for (int kt = 0; kt <= nTime; ++kt) {
            float ft = static_cast<float>(kt) / static_cast<float>(nTime);
            float tCur = ta + (tb - ta) * ft;
            float u = std::clamp((tCur - tMin) / tSpan, 0.0f, 1.0f);
            Vector3 bCur = Vector3Lerp(ba, bb, ft);
            Vector3 pCur = Vector3Lerp(pa, pb, ft);

            float sMin = 0.90f - maxSpan * std::pow(u, 0.72f);
            float bladeLen = Vector3Distance(bCur, pCur);
            float cellStepM = (u >= kHeadSplitU) ? kVfxVoxSize : (step * kVfxVoxSize * 0.75f);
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
                        putCoarse(gx, gy - 1, gz, 3);
                    }
                }
            }
        }
    }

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

    Vector3 fineScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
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
            vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, fineScale, {});
        }
    }

    float coarseSize = step * kVfxVoxSize;
    Vector3 coarseScale{ coarseSize, coarseSize, coarseSize };
    float centerOff = 0.5f * static_cast<float>(step - 1) * kVfxVoxSize;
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
        int fx = gx * step;
        int fy = gy * step;
        int fz = gz * step;
        if (hasFine(fx, fy, fz) && hasFine(fx + 1, fy, fz) && hasFine(fx, fy, fz + 1) && hasFine(fx + 1, fy, fz + 1)) continue;
        vfx.AddBox(kv.second, { gx * coarseSize + centerOff, gy * coarseSize + centerOff, gz * coarseSize + centerOff }, coarseScale, {});
    }
}

void AddImpactHitstop(
    Vector3 hitPos,
    const std::string& style,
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
        return { QuantCoord(p.x) * kVfxVoxSize, QuantCoord(p.y) * kVfxVoxSize, QuantCoord(p.z) * kVfxVoxSize };
    };
    auto snapSize = [&](float s) -> float {
        int k = std::max(1, static_cast<int>(std::llround(s / kVfxVoxSize)));
        return k * kVfxVoxSize;
    };
    auto snapRot = [&](Vector3 r) -> Vector3 {
        return { SnapAngle45(r.x), SnapAngle45(r.y), SnapAngle45(r.z) };
    };

    Vector3 hp = snapPos(hitPos);
    bool heavy = (style == "axe");

    float realT = std::max(0.0f, hitstopRealT);
    float pulse = hitstopRealPulse ? std::cos(realT * 46.0f) : 1.0f;
    float coreScaleMul = hitstopRealPulse ? (0.85f + 0.35f * pulse) : 1.0f;
    float crossLenMul = hitstopRealPulse ? (1.0f + 0.38f * std::sin(std::min(realT * 25.0f, PI * 0.5f))) : 1.0f;
    float sparkDistMul = hitstopRealPulse ? (1.0f + std::min(0.60f, realT * 8.5f)) : 1.0f;

    float coreSz = snapSize((heavy ? 6 : 4) * kVfxVoxSize * coreScaleMul);
    vfx.AddBox(0, hp, { coreSz, coreSz, coreSz }, snapRot({ 0.0f, PI * 0.25f, 0.0f }));

    float crossLen = snapSize((heavy ? 1.35f : 1.05f) * crossLenMul);
    float crossTh = snapSize(((heavy ? 4 : 3) + (pulse < 0.0f ? 1 : 0)) * kVfxVoxSize);
    float yaw = SnapAngle45(rng.Range(-0.5f, 0.5f) + (pulse < 0.0f ? PI * 0.25f : 0.0f));
    vfx.AddBox(0, hp, { crossLen, crossTh, crossTh }, snapRot({ 0.40f, yaw, 0.75f }));
    vfx.AddBox(1, hp, { crossLen * 0.88f, crossTh, crossTh }, snapRot({ -0.40f, yaw, -0.75f }));

    int sparkCount = heavy ? 26 : 18;
    for (int k = 0; k < sparkCount; ++k) {
        float theta = rng.Range(0.0f, 2.0f * PI);
        float phi = rng.Range(-0.45f, 0.85f);
        float dist = rng.Range(0.14f, heavy ? 0.62f : 0.48f) * sparkDistMul;
        Vector3 dir{ std::cos(phi) * std::cos(theta), std::sin(phi), std::cos(phi) * std::sin(theta) };
        Vector3 rawSp = Vector3Add(hp, Vector3Scale(dir, dist));
        rawSp.y = std::max(kVfxVoxSize, rawSp.y);
        Vector3 spPos = snapPos(rawSp);
        float sz = snapSize(rng.Range(1.5f * kVfxVoxSize, (heavy ? 4.2f : 3.0f) * kVfxVoxSize) * (0.75f + 0.25f * spMul));
        int b = (k % 4 == 0) ? 0 : ((k % 3 == 0) ? 2 : 1);
        vfx.AddBox(b, spPos, { sz * 1.5f, sz, sz }, { 0.0f, SnapAngle45(theta), 0.0f });
    }

    if ((hitstopRealPulse && realT > 0.01f) || overrideRingRadiusVox > 0) {
        int ringRadVox = (overrideRingRadiusVox > 0)
            ? overrideRingRadiusVox
            : std::max(6, static_cast<int>(std::llround(10.0f + realT * 180.0f)));
        int steps = std::max(16, ringRadVox * 2);
        float rVoxSz = std::max(1, std::min(2, spMul)) * kVfxVoxSize;
        for (int i = 0; i < steps; ++i) {
            float ang = (2.0f * PI * i) / steps;
            Vector3 rp = snapPos({
                hp.x + std::cos(ang) * ringRadVox * kVfxVoxSize,
                std::max(kVfxVoxSize, hp.y + std::sin(ang) * ringRadVox * kVfxVoxSize * 0.6f),
                hp.z + std::sin(ang) * ringRadVox * kVfxVoxSize * 0.6f
            });
            vfx.AddBox((i % 2 == 0) ? 0 : 1, rp, { rVoxSz, rVoxSz, rVoxSz }, {});
        }
    }
}

void BuildGuardSpark(Vector3 anchor, const std::string& style, uint32_t seed, VfxBuckets& vfx) {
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

    Vector3 voxScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, voxScale, {});
    }

    int sparkCnt = (style == "archer") ? 14 : 22;
    for (int k = 0; k < sparkCnt; ++k) {
        float ang = rng.Range(0.0f, 2.0f * PI);
        float r = rng.Range(0.14f, 0.44f);
        float zf = rng.Range(0.04f, 0.28f);
        Vector3 p{
            QuantCoord(anchor.x + std::cos(ang) * r) * kVfxVoxSize,
            QuantCoord(anchor.y + std::sin(ang) * r) * kVfxVoxSize,
            QuantCoord(anchor.z + zf) * kVfxVoxSize
        };
        float sz = ((style == "archer") ? ((k % 2 == 0) ? 1 : 2) : ((k % 3 == 0) ? 2 : 3)) * kVfxVoxSize;
        int b = (k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 2);
        vfx.AddBox(b, p, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

void BuildMageBarrier(Vector3 rawAnchor, bool alignForwardZ, float elevationDeg, int radiusVox, VfxBuckets& vfx) {
    Vector3 anchor = rawAnchor;
    if (alignForwardZ) {
        anchor.x = rawAnchor.x * 0.12f;
        anchor.y = std::max(0.88f, rawAnchor.y);
        anchor.z = std::max(0.64f, rawAnchor.z);
    }

    float elevRad = alignForwardZ ? (elevationDeg * DEG2RAD) : 0.0f;
    float cosE = std::cos(elevRad);
    float sinE = std::sin(elevRad);

    std::map<std::tuple<int, int, int>, int> grid;
    auto putLocal = [&](float lxVox, float lyVox, float lzVox, int b) {
        float ry = lyVox * cosE - lzVox * sinE;
        float rz = lyVox * sinE + lzVox * cosE;
        int ix = QuantCoord(anchor.x + lxVox * kVfxVoxSize);
        int iy = QuantCoord(anchor.y + ry * kVfxVoxSize);
        int iz = QuantCoord(anchor.z + rz * kVfxVoxSize);
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    const int R = std::max(8, radiusVox);
    Vector2 hexVerts[6]{};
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

    Vector3 voxScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, voxScale, {});
    }
}

void BuildCastCircle(Vector3 feetCenter, Vector3 staffTip, int radiusVox, int gatherParticles, uint32_t seed, VfxBuckets& vfx) {
    Pcg32 rng(seed ^ 0x3C6EF372u);
    std::map<std::tuple<int, int, int>, int> grid;
    auto put = [&](int ix, int iy, int iz, int b) {
        auto k = std::make_tuple(ix, iy, iz);
        auto it = grid.find(k);
        if (it == grid.end() || b < it->second) grid[k] = b;
    };

    int cx = QuantCoord(feetCenter.x);
    int cz = QuantCoord(feetCenter.z);
    const int floorY = 1;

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

    stampCircle(R + 1, floorY, 3);
    stampCircle(R, floorY, 2);
    stampCircle(R - 1, floorY, 1);
    stampCircle(rInner, floorY, 1);
    stampCircle(rInner - 1, floorY, 2);

    for (int poly = 0; poly < 2; ++poly) {
        float offset = poly * (PI * 0.25f);
        Vector2 pts[4]{};
        for (int k = 0; k < 4; ++k) {
            float ang = offset + k * (PI * 0.5f);
            pts[k] = { std::cos(ang) * (R - 2), std::sin(ang) * (R - 2) };
        }
        for (int k = 0; k < 4; ++k) {
            drawFloorLine(pts[k], pts[(k + 1) % 4], floorY, (poly == 0) ? 1 : 2);
        }
    }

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

    Vector3 voxScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, voxScale, {});
    }

    Vector3 tipSnap{
        QuantCoord(staffTip.x) * kVfxVoxSize,
        QuantCoord(staffTip.y) * kVfxVoxSize,
        QuantCoord(staffTip.z) * kVfxVoxSize
    };
    vfx.AddBox(0, tipSnap, { 3 * kVfxVoxSize, 3 * kVfxVoxSize, 3 * kVfxVoxSize }, { 0.0f, PI * 0.25f, 0.0f });
    vfx.AddBox(1, tipSnap, { 5 * kVfxVoxSize, kVfxVoxSize, kVfxVoxSize }, {});
    vfx.AddBox(1, tipSnap, { kVfxVoxSize, 5 * kVfxVoxSize, kVfxVoxSize }, {});
    vfx.AddBox(1, tipSnap, { kVfxVoxSize, kVfxVoxSize, 5 * kVfxVoxSize }, {});

    for (int k = 0; k < gatherParticles; ++k) {
        float hFrac = rng.Range(0.08f, 0.96f);
        float ang = hFrac * 4.5f + k * (2.0f * PI / std::max(1, gatherParticles));
        float rad = (R * kVfxVoxSize * 0.85f) * (1.0f - hFrac * 0.82f) + rng.Range(-0.04f, 0.04f);
        float px = feetCenter.x + (staffTip.x - feetCenter.x) * (hFrac * hFrac) + std::cos(ang) * rad;
        float pz = feetCenter.z + (staffTip.z - feetCenter.z) * (hFrac * hFrac) + std::sin(ang) * rad;
        float py = std::max(2.0f * kVfxVoxSize, 0.04f + (staffTip.y - 0.04f) * hFrac);
        Vector3 qPos{ QuantCoord(px) * kVfxVoxSize, QuantCoord(py) * kVfxVoxSize, QuantCoord(pz) * kVfxVoxSize };
        float sz = ((hFrac > 0.68f || k % 4 == 0) ? 2 : 1) * kVfxVoxSize;
        int b = (hFrac > 0.72f) ? 0 : ((k % 3 == 0) ? 2 : 1);
        vfx.AddBox(b, qPos, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

void BuildGroundShockwave(Vector3 groundPos, float progress01, int maxRadiusVox, int debrisCount, const std::string& debrisKind, uint32_t seed, VfxBuckets& vfx) {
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

    stampFloorRing(outerR + 2, 1, 3);
    stampFloorRing(outerR + 1, 1, 2);
    stampFloorRing(outerR, 2, 1);
    stampFloorRing(outerR - 1, 2, 0);
    stampFloorRing(innerR, 1, 1);
    stampFloorRing(std::max(3, innerR - 1), 2, 0);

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

    Vector3 voxScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, voxScale, {});
    }

    for (int k = 0; k < debrisCount; ++k) {
        float ang = (2.0f * PI * k) / std::max(1, debrisCount) + rng.Range(-0.18f, 0.18f);
        float radM = rng.Range(0.22f, std::max(0.32f, outerR * kVfxVoxSize * 1.05f));
        float heightM = rng.Range(0.04f, 0.44f);
        Vector3 dp{
            QuantCoord(groundPos.x + std::cos(ang) * radM) * kVfxVoxSize,
            std::max(kVfxVoxSize, QuantCoord(heightM) * kVfxVoxSize),
            QuantCoord(groundPos.z + std::sin(ang) * radM) * kVfxVoxSize
        };
        float sz = ((k % 3 == 0) ? 3 : 2) * kVfxVoxSize;
        int bucket = 4;
        if (debrisKind == "arcane_crystal" && (k % 4 == 0)) bucket = 1;
        else if (k % 5 == 4) bucket = 5;
        Vector3 rot = (debrisKind == "arcane_crystal")
            ? Vector3{ SnapAngle45(rng.Range(-0.5f, 0.5f)), SnapAngle45(ang), 0.0f }
            : Vector3{ 0.0f, SnapAngle45(ang), 0.0f };
        vfx.AddBox(bucket, dp, { sz, sz, sz }, rot);
    }
}

void BuildThrustLine(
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
        Vector3 center = Vector3Add(tip, Vector3Scale(dir, s * kVfxVoxSize));
        int localR = (s >= 0 && s <= fwdLen * 2 / 3) ? halfT : ((s > fwdLen * 5 / 6) ? 0 : std::max(0, halfT - 1));
        for (int du = -localR; du <= localR; ++du) {
            for (int dv = -localR; dv <= localR; ++dv) {
                if (std::abs(du) + std::abs(dv) > localR + 1) continue;
                Vector3 p = Vector3Add(center, Vector3Add(Vector3Scale(uAxis, du * kVfxVoxSize), Vector3Scale(vAxis, dv * kVfxVoxSize)));
                int b = 2;
                if (du == 0 && dv == 0 && s >= -2) b = 0;
                else if (std::abs(du) + std::abs(dv) <= 1 && tNorm > 0.25f) b = 1;
                else if (dv < 0 || s < 0) b = 3;
                put(QuantCoord(p.x), QuantCoord(p.y), QuantCoord(p.z), b);
            }
        }
    }

    auto stampBeamRing = [&](Vector3 origin, int radVox, int bucket) {
        int steps = std::max(16, radVox * 6);
        for (int i = 0; i < steps; ++i) {
            float ang = (2.0f * PI * i) / steps;
            Vector3 p = Vector3Add(origin, Vector3Add(
                Vector3Scale(uAxis, std::cos(ang) * radVox * kVfxVoxSize),
                Vector3Scale(vAxis, std::sin(ang) * radVox * kVfxVoxSize)));
            put(QuantCoord(p.x), QuantCoord(p.y), QuantCoord(p.z), bucket);
        }
    };
    stampBeamRing(tip, std::max(5, thicknessVox * 3), 1);
    stampBeamRing(Vector3Add(tip, Vector3Scale(dir, fwdLen * 0.35f * kVfxVoxSize)), std::max(4, thicknessVox * 2), 0);

    Vector3 voxScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, voxScale, {});
    }

    int spSzVox = std::max(1, sparkScaleVox);
    for (int k = 0; k < debrisCount; ++k) {
        float distM = rng.Range(0.10f, fwdLen * kVfxVoxSize * 1.25f);
        float ang = rng.Range(0.0f, 2.0f * PI);
        float radM = rng.Range(0.04f, 0.24f);
        Vector3 raw = Vector3Add(
            Vector3Add(tip, Vector3Scale(dir, distM)),
            Vector3Add(Vector3Scale(uAxis, std::cos(ang) * radM), Vector3Scale(vAxis, std::sin(ang) * radM)));
        raw.y = std::max(kVfxVoxSize, raw.y);
        Vector3 qPos{ QuantCoord(raw.x) * kVfxVoxSize, QuantCoord(raw.y) * kVfxVoxSize, QuantCoord(raw.z) * kVfxVoxSize };
        float sx = (spSzVox + 1) * kVfxVoxSize;
        float sy = spSzVox * kVfxVoxSize;
        int b = (k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 4);
        vfx.AddBox(b, qPos, { sy, sy, sx }, { 0.0f, SnapAngle45(std::atan2(dir.x, dir.z)), 0.0f });
    }
}

void BuildLimbSmear(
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
        if ((i < sw.activeGate.size() && sw.activeGate[i]) ||
            (i < sw.speed.size() && sw.speed[i] >= 0.20f * sw.speedThreshold)) {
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
        int nT = std::max(2, static_cast<int>(std::ceil(dist / kVfxVoxSize)));
        for (int kt = 0; kt <= nT; ++kt) {
            float ft = static_cast<float>(kt) / static_cast<float>(nT);
            float u = std::clamp(((ta + (tb - ta) * ft) - tMin) / tSpan, 0.0f, 1.0f);
            Vector3 bCur = Vector3Lerp(ba, bb, ft);
            Vector3 pCur = Vector3Lerp(pa, pb, ft);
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
            Vector3Scale(uAx, std::cos(ang) * ringR * kVfxVoxSize),
            Vector3Scale(vAx, std::sin(ang) * ringR * kVfxVoxSize)));
        rp.y = std::max(kVfxVoxSize, rp.y);
        putFine(QuantCoord(rp.x), QuantCoord(rp.y), QuantCoord(rp.z), (i % 3 == 0) ? 0 : 1);
        Vector3 rpOut = Vector3Add(tipNow, Vector3Add(
            Vector3Scale(uAx, std::cos(ang) * (ringR + 1) * kVfxVoxSize),
            Vector3Scale(vAx, std::sin(ang) * (ringR + 1) * kVfxVoxSize)));
        rpOut.y = std::max(kVfxVoxSize, rpOut.y);
        putFine(QuantCoord(rpOut.x), QuantCoord(rpOut.y), QuantCoord(rpOut.z), 3);
    }

    Vector3 fineScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
    for (const auto& kv : fineGrid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, fineScale, {});
    }
    if (tailLodStepVox > 1) {
        float cSz = step * kVfxVoxSize;
        Vector3 coarseScale{ cSz, cSz, cSz };
        float cOff = 0.5f * static_cast<float>(step - 1) * kVfxVoxSize;
        for (const auto& kv : coarseGrid) {
            int gx, gy, gz;
            std::tie(gx, gy, gz) = kv.first;
            vfx.AddBox(kv.second, { gx * cSz + cOff, gy * cSz + cOff, gz * cSz + cOff }, coarseScale, {});
        }
    }

    Pcg32 rng(seed ^ 0x3A21F00Du);
    int spMul = std::max(1, sparkScaleVox);
    for (int k = 0; k < flashCount; ++k) {
        float ang = rng.Range(0.0f, 2.0f * PI);
        float rad = rng.Range(0.06f, 0.34f);
        float zOff = rng.Range(-0.10f, 0.16f);
        Vector3 fp = Vector3Add(tipNow, Vector3Add(
            Vector3Scale(mDir, zOff),
            Vector3Add(Vector3Scale(uAx, std::cos(ang) * rad), Vector3Scale(vAx, std::sin(ang) * rad))));
        fp.y = std::max(kVfxVoxSize, fp.y);
        Vector3 qPos{ QuantCoord(fp.x) * kVfxVoxSize, QuantCoord(fp.y) * kVfxVoxSize, QuantCoord(fp.z) * kVfxVoxSize };
        float sz = ((k % 3 == 0) ? (2 * spMul) : spMul) * kVfxVoxSize;
        vfx.AddBox((k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 2), qPos, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

void BuildArrowTrail(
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

    int fwdVox = std::max(10, lengthVox);
    int halfT = std::max(0, (thicknessVox - 1) / 2);
    for (int s = -6; s <= fwdVox; ++s) {
        Vector3 p = Vector3Add(tip, Vector3Scale(dir, s * kVfxVoxSize));
        int r = (s >= 0 && s <= fwdVox / 2) ? halfT : 0;
        for (int du = -r; du <= r; ++du) {
            for (int dv = -r; dv <= r; ++dv) {
                Vector3 q = Vector3Add(p, Vector3Add(Vector3Scale(uAx, du * kVfxVoxSize), Vector3Scale(vAx, dv * kVfxVoxSize)));
                int b = (du == 0 && dv == 0 && s >= 0) ? 0 : ((s > fwdVox * 2 / 3) ? 2 : 1);
                put(QuantCoord(q.x), QuantCoord(q.y), QuantCoord(q.z), b);
            }
        }
    }

    int nRings = std::clamp(sampleCount, 2, 8);
    float trailLenM = std::max(0.35f, trailWindowSec * 8.5f);
    for (int rIdx = 0; rIdx < nRings; ++rIdx) {
        float frac = static_cast<float>(rIdx + 1) / static_cast<float>(nRings);
        Vector3 rCenter = Vector3Subtract(tip, Vector3Scale(dir, frac * trailLenM));
        int radVox = std::max(3, 7 - rIdx);
        int steps = std::max(14, radVox * 6);
        for (int i = 0; i < steps; ++i) {
            if ((i % 4) == 3) continue;
            float ang = (2.0f * PI * i) / steps + frac * 0.4f;
            Vector3 rp = Vector3Add(rCenter, Vector3Add(
                Vector3Scale(uAx, std::cos(ang) * radVox * kVfxVoxSize),
                Vector3Scale(vAx, std::sin(ang) * radVox * kVfxVoxSize)));
            int b = (rIdx == 0) ? 0 : ((rIdx < 3) ? 1 : 2);
            put(QuantCoord(rp.x), QuantCoord(rp.y), QuantCoord(rp.z), b);
        }
    }

    Vector3 voxScale{ kVfxVoxSize, kVfxVoxSize, kVfxVoxSize };
    for (const auto& kv : grid) {
        int ix, iy, iz;
        std::tie(ix, iy, iz) = kv.first;
        vfx.AddBox(kv.second, { ix * kVfxVoxSize, iy * kVfxVoxSize, iz * kVfxVoxSize }, voxScale, {});
    }

    Pcg32 rng(seed ^ 0x4B1D2025u);
    int spMul = std::max(1, sparkScaleVox);
    Vector3 headPos = Vector3Add(tip, Vector3Scale(dir, fwdVox * 0.65f * kVfxVoxSize));
    for (int k = 0; k < impactSparks; ++k) {
        float ang = (2.0f * PI * k) / std::max(1, impactSparks) + rng.Range(-0.2f, 0.2f);
        float rad = rng.Range(0.06f, 0.26f);
        float fwd = rng.Range(-0.12f, 0.14f);
        Vector3 sp = Vector3Add(headPos, Vector3Add(
            Vector3Scale(dir, fwd),
            Vector3Add(Vector3Scale(uAx, std::cos(ang) * rad), Vector3Scale(vAx, std::sin(ang) * rad))));
        sp.y = std::max(kVfxVoxSize, sp.y);
        Vector3 qPos{ QuantCoord(sp.x) * kVfxVoxSize, QuantCoord(sp.y) * kVfxVoxSize, QuantCoord(sp.z) * kVfxVoxSize };
        float sz = spMul * kVfxVoxSize;
        vfx.AddBox((k % 3 == 0) ? 0 : ((k % 2 == 0) ? 1 : 4), qPos, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

void BuildDrawGather(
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
    Vector3 focusSnap{ QuantCoord(focus.x) * kVfxVoxSize, QuantCoord(focus.y) * kVfxVoxSize, QuantCoord(focus.z) * kVfxVoxSize };

    int glSz = std::max(1, sparkScaleVox);
    vfx.AddBox(0, focusSnap, { 2 * glSz * kVfxVoxSize, 2 * glSz * kVfxVoxSize, 2 * glSz * kVfxVoxSize }, { 0.0f, PI * 0.25f, 0.0f });
    vfx.AddBox(1, focusSnap, { 5 * kVfxVoxSize, kVfxVoxSize, kVfxVoxSize }, {});
    vfx.AddBox(1, focusSnap, { kVfxVoxSize, 5 * kVfxVoxSize, kVfxVoxSize }, {});

    int ringR = std::max(5, static_cast<int>(std::llround(radiusVox * (0.45f + 0.35f * (1.0f - p)))));
    int rSteps = std::max(16, ringR * 3);
    for (int i = 0; i < rSteps; ++i) {
        if ((i % 3) == 2) continue;
        float ang = (2.0f * PI * i) / rSteps + p * 1.6f;
        Vector3 rp{
            QuantCoord(focus.x + std::cos(ang) * ringR * kVfxVoxSize * 0.35f) * kVfxVoxSize,
            std::max(kVfxVoxSize, QuantCoord(focus.y + std::sin(ang) * ringR * kVfxVoxSize) * kVfxVoxSize),
            QuantCoord(focus.z + std::sin(ang) * ringR * kVfxVoxSize * 0.45f) * kVfxVoxSize
        };
        vfx.AddBox((i % 2 == 0) ? 1 : 2, rp, { kVfxVoxSize, kVfxVoxSize, kVfxVoxSize }, {});
    }

    float maxR = std::max(6, radiusVox) * kVfxVoxSize;
    for (int k = 0; k < gatherParticles; ++k) {
        float phase = std::fmod(rng.Next01() + p * 0.85f, 1.0f);
        float rad = maxR * (1.0f - phase * 0.85f);
        float ang = phase * 5.2f + k * (2.0f * PI / std::max(1, gatherParticles));
        float yOff = rng.Range(-0.22f, 0.22f) * (1.0f - phase * 0.7f);
        Vector3 gp{
            QuantCoord(focus.x + std::cos(ang) * rad) * kVfxVoxSize,
            std::max(kVfxVoxSize, QuantCoord(focus.y + yOff) * kVfxVoxSize),
            QuantCoord(focus.z + std::sin(ang) * rad) * kVfxVoxSize
        };
        int b = (phase > 0.72f) ? 0 : ((k % 3 == 0) ? 4 : ((k % 2 == 0) ? 1 : 2));
        float sz = ((phase > 0.55f || k % 3 == 0) ? std::max(2, glSz) : 1) * kVfxVoxSize;
        vfx.AddBox(b, gp, { sz, sz, sz }, { 0.0f, SnapAngle45(ang), 0.0f });
    }
}

Vector3 ResolveAnchor(const std::string& mode, const SweepData& sw, bool hasSweep, float tNow) {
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

int FindBoneByName(const Model& model, const char* targetName) {
    if (!model.bones || model.boneCount <= 0) return -1;
    std::string targetLow = ToLowerAscii(targetName);
    for (int b = 0; b < model.boneCount; ++b) {
        if (ToLowerAscii(model.bones[b].name) == targetLow) return b;
    }
    for (int b = 0; b < model.boneCount; ++b) {
        if (ToLowerAscii(model.bones[b].name).find(targetLow) != std::string::npos) return b;
    }
    return -1;
}

bool ComputeBoneBindEndpoints(const Model& model, int boneIdx, int& outMeshIdx, Vector3& outBaseBind, Vector3& outTipBind) {
    outMeshIdx = -1;
    if (boneIdx < 0 || boneIdx >= model.boneCount) return false;

    std::vector<Vector3> pts;
    int bestMesh = -1;
    size_t bestMeshVerts = 0;

    for (int m = 0; m < model.meshCount; ++m) {
        const Mesh& mesh = model.meshes[m];
        if (!mesh.vertices || !mesh.boneIds || !mesh.boneWeights || !mesh.boneMatrices) continue;
        std::vector<Vector3> mPts;
        for (int v = 0; v < mesh.vertexCount; ++v) {
            int bestB = -1;
            float bestW = 0.25f;
            for (int k = 0; k < 4; ++k) {
                float w = mesh.boneWeights[v * 4 + k];
                int bid = static_cast<int>(mesh.boneIds[v * 4 + k]);
                if (w > bestW) {
                    bestW = w;
                    bestB = bid;
                }
            }
            if (bestB == boneIdx) {
                mPts.push_back({ mesh.vertices[v * 3 + 0], mesh.vertices[v * 3 + 1], mesh.vertices[v * 3 + 2] });
            }
        }
        if (mPts.size() > bestMeshVerts) {
            bestMeshVerts = mPts.size();
            bestMesh = m;
            pts = std::move(mPts);
        }
    }

    if (bestMesh < 0 || pts.size() < 3) {
        // Fallback: use first skinned mesh + bone bindPose translation
        for (int m = 0; m < model.meshCount; ++m) {
            if (model.meshes[m].boneMatrices != nullptr) {
                outMeshIdx = m;
                Vector3 jPos = model.bindPose ? model.bindPose[boneIdx].translation : Vector3{ 0, 0, 0 };
                outBaseBind = jPos;
                outTipBind = { jPos.x, jPos.y + 0.35f, jPos.z + 0.35f };
                return true;
            }
        }
        return false;
    }

    outMeshIdx = bestMesh;
    Vector3 mean{ 0, 0, 0 };
    for (const Vector3& p : pts) mean = Vector3Add(mean, p);
    mean = Vector3Scale(mean, 1.0f / static_cast<float>(pts.size()));

    Vector3 origin = model.bindPose ? model.bindPose[boneIdx].translation : mean;
    Vector3 axis = Vector3Subtract(mean, origin);
    if (Vector3Length(axis) < 1e-4f) {
        float bestD = -1.0f;
        Vector3 farPt = mean;
        for (const Vector3& p : pts) {
            float d = Vector3DistanceSqr(p, mean);
            if (d > bestD) { bestD = d; farPt = p; }
        }
        axis = Vector3Subtract(farPt, mean);
    }
    if (Vector3Length(axis) < 1e-5f) axis = { 0.0f, 1.0f, 0.0f };
    axis = Vector3Normalize(axis);

    float minP = 1e9f, maxP = -1e9f;
    for (const Vector3& p : pts) {
        float pr = Vector3DotProduct(p, axis);
        minP = std::min(minP, pr);
        maxP = std::max(maxP, pr);
    }
    const float eps = 2.0f / 70.0f;
    Vector3 bSum{ 0, 0, 0 }, tSum{ 0, 0, 0 };
    int bCnt = 0, tCnt = 0;
    for (const Vector3& p : pts) {
        float pr = Vector3DotProduct(p, axis);
        if (pr <= minP + eps) { bSum = Vector3Add(bSum, p); ++bCnt; }
        if (pr >= maxP - eps) { tSum = Vector3Add(tSum, p); ++tCnt; }
    }
    outBaseBind = (bCnt > 0) ? Vector3Scale(bSum, 1.0f / static_cast<float>(bCnt)) : mean;
    outTipBind = (tCnt > 0) ? Vector3Scale(tSum, 1.0f / static_cast<float>(tCnt)) : mean;
    if (Vector3Distance(outBaseBind, outTipBind) < 0.04f) {
        outTipBind = Vector3Add(outBaseBind, Vector3Scale(axis, 0.25f));
    }
    return true;
}

} // namespace

const char* VfxStyleModeName(VfxStyleMode m) {
    switch (m) {
        case VfxStyleMode::Auto:    return "Auto";
        case VfxStyleMode::Sword:   return "Sword";
        case VfxStyleMode::Spear:   return "Spear";
        case VfxStyleMode::Axe:     return "Axe";
        case VfxStyleMode::Martial: return "Martial";
        case VfxStyleMode::Archer:  return "Archer";
        case VfxStyleMode::Mage:    return "Mage";
        case VfxStyleMode::Off:     return "Off";
    }
    return "Auto";
}

VfxStyleMode ParseVfxStyleMode(const std::string& s) {
    std::string lo = ToLowerAscii(s);
    if (lo == "sword") return VfxStyleMode::Sword;
    if (lo == "spear") return VfxStyleMode::Spear;
    if (lo == "axe") return VfxStyleMode::Axe;
    if (lo == "martial") return VfxStyleMode::Martial;
    if (lo == "archer") return VfxStyleMode::Archer;
    if (lo == "mage") return VfxStyleMode::Mage;
    if (lo == "off" || lo == "none") return VfxStyleMode::Off;
    return VfxStyleMode::Auto;
}

const char* ArcanaSpellModeName(ArcanaSpellMode m) {
    switch (m) {
        case ArcanaSpellMode::None:      return "Off";
        case ArcanaSpellMode::Phoenix:   return "Phoenix";
        case ArcanaSpellMode::Glacier:   return "Glacier";
        case ArcanaSpellMode::Thunder:   return "Thunder";
        case ArcanaSpellMode::Eclipse:   return "Eclipse";
        case ArcanaSpellMode::HolyCross: return "HolyCross";
    }
    return "Off";
}

const char* ArcanaSpellAoeLabel(ArcanaSpellMode m) {
    switch (m) {
        case ArcanaSpellMode::Phoenix:   return arcana::GetSpellMeta(arcana::Phoenix).aoeLabel;
        case ArcanaSpellMode::Glacier:   return arcana::GetSpellMeta(arcana::Glacier).aoeLabel;
        case ArcanaSpellMode::Thunder:   return arcana::GetSpellMeta(arcana::Thunder).aoeLabel;
        case ArcanaSpellMode::Eclipse:   return arcana::GetSpellMeta(arcana::Eclipse).aoeLabel;
        case ArcanaSpellMode::HolyCross: return holy_cross::GetSpellMeta().aoeLabel;
        default: return "";
    }
}

ArcanaSpellMode ParseArcanaSpellMode(const std::string& s) {
    std::string lo = ToLowerAscii(s);
    if (lo == "phoenix" || lo == "fire" || lo == "1") return ArcanaSpellMode::Phoenix;
    if (lo == "glacier" || lo == "ice" || lo == "2") return ArcanaSpellMode::Glacier;
    if (lo == "thunder" || lo == "lightning" || lo == "3") return ArcanaSpellMode::Thunder;
    if (lo == "eclipse" || lo == "void" || lo == "4") return ArcanaSpellMode::Eclipse;
    if (lo == "holycross" || lo == "holy" || lo == "cross" || lo == "5") return ArcanaSpellMode::HolyCross;
    return ArcanaSpellMode::None;
}

StylePalette GetStylePalette(const std::string& style) {
    StylePalette sp{};
    sp.litBucket[0] = false;
    sp.litBucket[1] = false;
    sp.litBucket[2] = false;
    sp.litBucket[3] = false;
    sp.litBucket[4] = true;
    sp.litBucket[5] = true;
    sp.litBucket[6] = true;
    sp.litBucket[7] = true;

    if (style == "axe") {
        sp.buckets[0] = { 255, 250, 224, 255 };
        sp.buckets[1] = { 255, 168,  42, 255 };
        sp.buckets[2] = { 224,  84,  28, 255 };
        sp.buckets[3] = {  68,  28,  20, 255 };
        sp.buckets[4] = { 104,  82,  62, 255 };
        sp.buckets[5] = { 132, 118, 110, 255 };
        sp.ribbonThickVox = 5;
        sp.trailWindowSec = 0.115f;
    } else if (style == "mage") {
        sp.buckets[0] = { 242, 255, 255, 255 };
        sp.buckets[1] = {  92, 184, 255, 255 };
        sp.buckets[2] = {  68, 108, 236, 255 };
        sp.buckets[3] = {  28,  28,  78, 255 };
        sp.buckets[4] = { 128, 178, 240, 255 };
        sp.buckets[5] = { 172, 206, 246, 255 };
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.105f;
    } else if (style == "spear") {
        sp.buckets[0] = { 244, 252, 255, 255 };
        sp.buckets[1] = { 138, 218, 255, 255 };
        sp.buckets[2] = {  62, 146, 232, 255 };
        sp.buckets[3] = {  22,  44,  92, 255 };
        sp.buckets[4] = { 170, 198, 224, 255 };
        sp.buckets[5] = { 198, 222, 242, 255 };
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.085f;
    } else if (style == "martial") {
        sp.buckets[0] = { 255, 248, 212, 255 };
        sp.buckets[1] = { 255, 148,  52, 255 };
        sp.buckets[2] = { 224,  52,  44, 255 };
        sp.buckets[3] = {  76,  20,  26, 255 };
        sp.buckets[4] = { 166, 134, 106, 255 };
        sp.buckets[5] = { 212, 178, 144, 255 };
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.090f;
    } else if (style == "archer") {
        sp.buckets[0] = { 248, 255, 222, 255 };
        sp.buckets[1] = { 112, 238, 152, 255 };
        sp.buckets[2] = {  42, 176, 112, 255 };
        sp.buckets[3] = {  18,  60,  44, 255 };
        sp.buckets[4] = { 196, 212, 136, 255 };
        sp.buckets[5] = { 192, 232, 200, 255 };
        sp.ribbonThickVox = 2;
        sp.trailWindowSec = 0.080f;
    } else {
        sp.buckets[0] = { 245, 255, 255, 255 };
        sp.buckets[1] = {  76, 232, 255, 255 };
        sp.buckets[2] = {  34, 152, 235, 255 };
        sp.buckets[3] = {  20,  48,  98, 255 };
        sp.buckets[4] = { 150, 180, 210, 255 };
        sp.buckets[5] = { 180, 210, 236, 255 };
        sp.ribbonThickVox = 3;
        sp.trailWindowSec = 0.095f;
    }
    return sp;
}

void VfxBuckets::Init() {
    if (ready) return;
    cubeMesh = GenMeshCube(1.0f, 1.0f, 1.0f);
    cubeMat = LoadMaterialDefault();
    for (int i = 0; i < kVfxBucketCount; ++i) bufs[i].Reserve(1024);
    ready = true;
}

void VfxBuckets::Clear() {
    for (int i = 0; i < kVfxBucketCount; ++i) matrices[i].clear();
}

int VfxBuckets::TotalCubes() const {
    int n = 0;
    for (int i = 0; i < kVfxBucketCount; ++i) n += static_cast<int>(matrices[i].size());
    return n;
}

void VfxBuckets::AddBox(int bucket, Vector3 center, Vector3 scale, Vector3 rotRad) {
    if (bucket < 0 || bucket >= kVfxBucketCount) return;
    Matrix m = MatrixMultiply(
        MatrixMultiply(MatrixScale(scale.x, scale.y, scale.z), MatrixRotateXYZ(rotRad)),
        MatrixTranslate(center.x, center.y, center.z));
    matrices[bucket].push_back(MatrixToFloatV(m));
}

void VfxBuckets::AddBoxAxis(int bucket, Vector3 center, Vector3 scale, Vector3 localAxisY, int quarterTurns) {
    if (bucket < 0 || bucket >= kVfxBucketCount) return;
    Vector3 ax = Vector3Normalize(localAxisY);
    if (Vector3LengthSqr(ax) < 1e-6f) ax = { 0.0f, 1.0f, 0.0f };
    // Handoff invariant: rotate(+Y -> localAxisY) FIRST, then quarterTurns * 90deg yaw SECOND.
    Quaternion qLocal = QuaternionIdentity();
    if (ax.y < -0.9999f) {
        qLocal = QuaternionFromAxisAngle({ 1.0f, 0.0f, 0.0f }, PI);
    } else if (ax.y < 0.999999f) {
        qLocal = QuaternionFromVector3ToVector3({ 0.0f, 1.0f, 0.0f }, ax);
    }
    int turns = quarterTurns & 3;
    Quaternion qFinal = (turns != 0)
        ? QuaternionMultiply(QuaternionFromAxisAngle({ 0.0f, 1.0f, 0.0f }, turns * 0.5f * PI), qLocal)
        : qLocal;
    Matrix m = MatrixMultiply(
        MatrixMultiply(MatrixScale(scale.x, scale.y, scale.z), QuaternionToMatrix(qFinal)),
        MatrixTranslate(center.x, center.y, center.z));
    matrices[bucket].push_back(MatrixToFloatV(m));
}

int VfxBuckets::Draw(Shader instStaticShader, int instEnableLitLoc, const StylePalette& pal) {
    if (!ready) return 0;
    int drawCalls = 0;
    for (int i = 0; i < kVfxBucketCount; ++i) {
        if (matrices[i].empty()) continue;
        int litVal = pal.litBucket[i] ? 1 : 0;
        SetShaderValue(instStaticShader, instEnableLitLoc, &litVal, SHADER_UNIFORM_INT);
        InstancedDrawPass pass;
        pass.Begin(instStaticShader);
        bufs[i].UploadFloat16(matrices[i], true);
        cubeMat.maps[MATERIAL_MAP_DIFFUSE].color = pal.buckets[i];
        drawCalls += pass.DrawMeshPersistentCulled(cubeMesh, cubeMat, bufs[i], nullptr, 0x7Fu);
        pass.End();
    }
    int on = 1;
    SetShaderValue(instStaticShader, instEnableLitLoc, &on, SHADER_UNIFORM_INT);
    return drawCalls;
}

void VfxBuckets::Unload() {
    if (!ready) return;
    for (int i = 0; i < kVfxBucketCount; ++i) bufs[i].Unload();
    UnloadMesh(cubeMesh);
    cubeMat.shader.id = rlGetShaderIdDefault();
    UnloadMaterial(cubeMat);
    ready = false;
}

bool LoadSweepJsonUtf8(const std::string& pathUtf8, SweepData& out) {
    std::ifstream ifs(fs::path(Utf8ToWide(pathUtf8)), std::ios::binary);
    if (!ifs) return false;
    std::ostringstream oss;
    oss << ifs.rdbuf();
    JsonScanner sc(oss.str());
    return sc.ParseSweep(out);
}

VfxSpec LoadVfxSpecUtf8(const std::string& pathUtf8) {
    VfxSpec sp{};
    std::ifstream ifs(fs::path(Utf8ToWide(pathUtf8)), std::ios::binary);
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

void PoseModelAtTime(Model& model, const ModelAnimation& anim, float tSec) {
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

bool ExtractLiveSweepFromModel(
    Model& model,
    const ModelAnimation& anim,
    int clipIndex,
    SweepData& outSweep)
{
    outSweep = SweepData{};
    if (model.boneCount <= 0 || anim.frameCount <= 1 || anim.boneCount <= 0) return false;

    const char* candidateNames[] = { "Weapon_R", "Hand_R", "Hand_L", "Foot_R", "Foot_L" };
    struct CandInfo {
        int boneIdx = -1;
        int meshIdx = -1;
        Vector3 baseBind{};
        Vector3 tipBind{};
        std::string name;
    };
    std::vector<CandInfo> cands;
    for (const char* nm : candidateNames) {
        int bi = FindBoneByName(model, nm);
        if (bi < 0) continue;
        int mi = -1;
        Vector3 bBind{}, tBind{};
        if (ComputeBoneBindEndpoints(model, bi, mi, bBind, tBind)) {
            cands.push_back({ bi, mi, bBind, tBind, model.bones[bi].name });
            if (std::string(nm) == "Weapon_R") {
                // Weapon_R found with vertices/matrices; prioritize it unless it barely moves
                break;
            }
        }
    }
    if (cands.empty()) return false;

    constexpr float kBakeDt = 0.017f;
    const float duration = std::max(0.05f, (anim.frameCount - 1) * kBakeDt);
    const float hz = 96.0f;
    const int nSamples = std::max(4, static_cast<int>(std::ceil(duration * hz)) + 1);

    auto sampleCandidate = [&](const CandInfo& c) -> SweepData {
        SweepData sw{};
        sw.clip = anim.name;
        sw.clipIndex = clipIndex;
        sw.hz = hz;
        sw.duration = duration;
        sw.voxPerMeter = 70.0f;
        sw.isLiveExtracted = true;
        sw.sourceBoneName = c.name;
        sw.times.resize(static_cast<size_t>(nSamples));
        sw.tip.resize(static_cast<size_t>(nSamples));
        sw.base.resize(static_cast<size_t>(nSamples));
        sw.weaponScale.resize(static_cast<size_t>(nSamples), 1.0f);
        sw.speed.resize(static_cast<size_t>(nSamples), 0.0f);
        sw.activeGate.resize(static_cast<size_t>(nSamples), false);

        for (int k = 0; k < nSamples; ++k) {
            float t = (duration * static_cast<float>(k)) / static_cast<float>(nSamples - 1);
            sw.times[k] = t;
            PoseModelAtTime(model, anim, t);
            Matrix M = model.meshes[c.meshIdx].boneMatrices[c.boneIdx];
            float c0 = std::sqrt(M.m0 * M.m0 + M.m1 * M.m1 + M.m2 * M.m2);
            float c1 = std::sqrt(M.m4 * M.m4 + M.m5 * M.m5 + M.m6 * M.m6);
            float c2 = std::sqrt(M.m8 * M.m8 + M.m9 * M.m9 + M.m10 * M.m10);
            float sc = std::min({ c0, c1, c2 });
            sw.weaponScale[k] = sc;
            sw.base[k] = Vector3Transform(c.baseBind, M);
            sw.tip[k] = Vector3Transform(c.tipBind, M);
        }

        float maxSpd = 0.0f;
        size_t peakIdx = 0;
        for (int k = 1; k < nSamples; ++k) {
            float dt = std::max(1e-5f, sw.times[k] - sw.times[k - 1]);
            float spd = Vector3Distance(sw.tip[k], sw.tip[k - 1]) / dt;
            if (sw.weaponScale[k] < 0.05f || sw.weaponScale[k - 1] < 0.05f) spd = 0.0f;
            sw.speed[k] = spd;
            if (spd > maxSpd) {
                maxSpd = spd;
                peakIdx = static_cast<size_t>(k);
            }
        }
        sw.speed[0] = (nSamples > 1) ? sw.speed[1] : 0.0f;
        sw.peakSpeed = maxSpd;
        sw.peakT = sw.times[peakIdx];
        sw.peakFrame24 = sw.peakT * 24.0f;
        sw.speedThreshold = std::max(2.2f, maxSpd * 0.42f);
        for (int k = 0; k < nSamples; ++k) {
            sw.activeGate[k] = (sw.speed[k] >= sw.speedThreshold) && (sw.weaponScale[k] >= 0.25f);
        }
        sw.guardAnchor = { 0.0f, 0.90f, 0.58f };
        sw.bowAnchor = { 0.05f, 0.92f, 0.48f };
        return sw;
    };

    SweepData best = sampleCandidate(cands[0]);
    for (size_t i = 1; i < cands.size(); ++i) {
        SweepData alt = sampleCandidate(cands[i]);
        if (alt.peakSpeed > best.peakSpeed + 0.1f) {
            best = std::move(alt);
        }
    }

    // Check Hand_L for bow_anchor if available
    int handL = FindBoneByName(model, "Hand_L");
    if (handL >= 0) {
        int mi = -1;
        Vector3 bL{}, tL{};
        if (ComputeBoneBindEndpoints(model, handL, mi, bL, tL)) {
            PoseModelAtTime(model, anim, best.peakT);
            Matrix ML = model.meshes[mi].boneMatrices[handL];
            best.bowAnchor = Vector3Transform(tL, ML);
        }
    }

    outSweep = std::move(best);
    return true;
}

VfxEvalResult EvaluateCombatVfx(
    const VfxSpec* spec,
    const SweepData* sweep,
    const VfxEvalParams& params,
    VfxBuckets& outBuckets)
{
    outBuckets.Clear();
    VfxEvalResult res{};
    if (params.styleMode == VfxStyleMode::Off) {
        return res;
    }

    const bool hasSweep = (sweep != nullptr && !sweep->times.empty());
    const float tNow = params.frame24 / 24.0f;

    std::string chosenStyle = "sword";
    if (params.styleMode != VfxStyleMode::Auto) {
        chosenStyle = ToLowerAscii(VfxStyleModeName(params.styleMode));
    } else if (!params.guessedStyle.empty()) {
        chosenStyle = params.guessedStyle;
    }

    auto setLightIfStronger = [&](Vector3 pos, const StylePalette& p, float power, float radius) {
        if (power > res.pointLightPower) {
            res.hasPointLight = true;
            res.pointLightPos = pos;
            res.pointLightCol = { p.buckets[1].r / 255.0f, p.buckets[1].g / 255.0f, p.buckets[1].b / 255.0f };
            res.pointLightPower = power;
            res.pointLightRadius = radius;
        }
    };

    if (spec != nullptr) {
        res.budgetMaxDrawCalls = spec->maxDrawCalls;
        res.budgetMaxCubes = spec->maxCubes;
        res.budgetMaxCharOcclusion = spec->maxCharOcclusionRatio;
        if (spec->fallback) {
            res.specFallbackWarning = true;
            res.warning = spec->warning;
            res.activePalette = GetStylePalette(chosenStyle);
            return res;
        }

        // Check if spec has matching events for this clip
        bool anyClipMatch = false;
        for (const auto& ev : spec->events) {
            if (params.clipName.empty() || ev.clip == params.clipName) {
                anyClipMatch = true;
                break;
            }
        }

        if (anyClipMatch) {
            res.usedSpec = true;
            res.activePalette = GetStylePalette(chosenStyle);
            int lodStepDefault = params.tailLodEnabled ? 2 : 1;

            for (VfxEventSpec ev : spec->events) {
                if (!params.clipName.empty() && ev.clip != params.clipName) continue;
                std::string effStyle = (params.styleMode != VfxStyleMode::Auto) ? chosenStyle : ev.style;
                StylePalette pal = GetStylePalette(effStyle);
                res.activePalette = pal;
                int lodStep = params.tailLodEnabled ? ev.tailLodStepVox : 1;
                (void)lodStepDefault;

                if (ev.kind == "SweepRibbon") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (params.frame24 >= ev.startFrame24 - 1e-3f && params.frame24 <= ev.endFrame24 + 1e-3f);
                    }
                    if (!active || !hasSweep) continue;
                    BuildQuantizedSlash(*sweep, tNow, ev.thicknessVox, ev.trailWindowS, lodStep, outBuckets);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "ImpactBurst") {
                    if (!params.hitstopEnabled) continue;
                    if (std::abs(params.frame24 - ev.triggerFrame24) > 1.25f) continue;
                    Vector3 hp = ResolveAnchor(ev.anchorMode, *sweep, hasSweep, tNow);
                    AddImpactHitstop(hp, effStyle, params.seed, params.hitstopRealT, ev.hitstopRealPulse,
                                     outBuckets, ev.sparkScaleVox, 0);
                    float pulse = ev.hitstopRealPulse ? (0.75f + 0.65f * std::abs(std::cos(params.hitstopRealT * 46.0f))) : 1.0f;
                    setLightIfStronger(hp, pal, 2.2f * pulse, 2.4f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "GuardSpark") {
                    if (std::abs(params.frame24 - ev.triggerFrame24) > 4.0f) continue;
                    Vector3 gp = ResolveAnchor("guard_anchor", *sweep, hasSweep, tNow);
                    BuildGuardSpark(gp, effStyle, params.seed, outBuckets);
                    setLightIfStronger(gp, pal, 1.6f, 2.0f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "GuardBarrier") {
                    if (std::abs(params.frame24 - ev.triggerFrame24) > 4.0f) continue;
                    Vector3 gp = ResolveAnchor("guard_anchor", *sweep, hasSweep, tNow);
                    BuildMageBarrier(gp, ev.alignForwardZ, ev.elevationDeg, ev.radiusVox, outBuckets);
                    setLightIfStronger(gp, pal, 1.8f, 2.2f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "CastCircle") {
                    if (params.frame24 < ev.triggerFrame24 - 1e-3f || params.frame24 > ev.triggerFrame24 + ev.durationFrames24 + 1e-3f) continue;
                    Vector3 feet = ResolveAnchor(ev.anchorMode, *sweep, hasSweep, tNow);
                    Vector3 tip = hasSweep ? SampleVec3At(sweep->times, sweep->tip, tNow) : Vector3{ -0.25f, 1.85f, -0.45f };
                    BuildCastCircle(feet, tip, ev.radiusVox, ev.gatherParticles, params.seed, outBuckets);
                    setLightIfStronger(tip, pal, 2.1f, 2.4f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "GroundShockwave") {
                    if (params.frame24 < ev.triggerFrame24 - 1e-3f || params.frame24 > ev.triggerFrame24 + ev.durationFrames24 + 1e-3f) continue;
                    Vector3 gPos = ResolveAnchor(ev.anchorMode, *sweep, hasSweep, tNow);
                    float age = std::max(0.0f, params.frame24 - ev.triggerFrame24);
                    float prog = 0.34f + 0.66f * std::clamp(age / std::max(1.0f, ev.durationFrames24), 0.0f, 1.0f);
                    BuildGroundShockwave(gPos, prog, ev.maxRadiusVox, ev.debrisCount, ev.debrisKind, params.seed, outBuckets);
                    setLightIfStronger({ gPos.x, 0.25f, gPos.z }, pal, 1.9f, 2.4f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "ThrustLine") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (params.frame24 >= ev.startFrame24 - 1e-3f && params.frame24 <= ev.endFrame24 + 1e-3f);
                    } else {
                        active = (std::abs(params.frame24 - ev.triggerFrame24) <= ev.trailWindowS * 24.0f + 0.5f);
                    }
                    if (!active || !hasSweep) continue;
                    BuildThrustLine(*sweep, tNow, ev.thicknessVox, ev.lengthVox, lodStep, ev.debrisCount, ev.sparkScaleVox, params.seed, outBuckets);
                    Vector3 tp = SampleVec3At(sweep->times, sweep->tip, tNow);
                    setLightIfStronger(tp, pal, 2.0f, 2.2f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "LimbSmear") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (params.frame24 >= ev.startFrame24 - 1e-3f && params.frame24 <= ev.endFrame24 + 1e-3f);
                    } else {
                        active = (std::abs(params.frame24 - ev.triggerFrame24) <= ev.trailWindowS * 24.0f + 0.5f);
                    }
                    if (!active || !hasSweep) continue;
                    BuildLimbSmear(*sweep, tNow, ev.thicknessVox, ev.trailWindowS, lodStep, ev.ringRadiusVox, ev.flashCount, ev.sparkScaleVox, params.seed, outBuckets);
                    Vector3 tp = SampleVec3At(sweep->times, sweep->tip, tNow);
                    setLightIfStronger(tp, pal, 2.0f, 2.2f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "ArrowTrail") {
                    bool active = true;
                    if (ev.startFrame24 >= 0.0f && ev.endFrame24 >= 0.0f) {
                        active = (params.frame24 >= ev.startFrame24 - 1e-3f && params.frame24 <= ev.endFrame24 + 1e-3f);
                    } else {
                        active = (std::abs(params.frame24 - ev.triggerFrame24) <= ev.trailWindowS * 24.0f + 0.5f);
                    }
                    if (!active || !hasSweep) continue;
                    BuildArrowTrail(*sweep, tNow, ev.thicknessVox, ev.trailWindowS, ev.sampleCount, ev.lengthVox, ev.impactSparks, ev.sparkScaleVox, params.seed, outBuckets);
                    Vector3 tp = SampleVec3At(sweep->times, sweep->tip, tNow);
                    setLightIfStronger(tp, pal, 1.9f, 2.2f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                } else if (ev.kind == "DrawGather") {
                    float f0 = (ev.startFrame24 >= 0.0f) ? ev.startFrame24 : ev.triggerFrame24;
                    float f1 = (ev.endFrame24 >= 0.0f) ? ev.endFrame24 : (ev.triggerFrame24 + ev.durationFrames24);
                    if (params.frame24 < f0 - 1e-3f || params.frame24 > f1 + 1e-3f) continue;
                    float prog = std::clamp((params.frame24 - f0) / std::max(1.0f, f1 - f0), 0.0f, 1.0f);
                    Vector3 bow = ResolveAnchor(ev.anchorMode, *sweep, hasSweep, tNow);
                    Vector3 tip = hasSweep ? SampleVec3At(sweep->times, sweep->tip, tNow) : bow;
                    BuildDrawGather(bow, tip, prog, ev.radiusVox, ev.gatherParticles, ev.sparkScaleVox, params.seed, outBuckets);
                    setLightIfStronger(tip, pal, 1.8f, 2.0f);
                    res.activeEvents.push_back(ev.id + ":" + ev.kind);
                }
            }
            res.cubeCount = outBuckets.TotalCubes();
            return res;
        }
    }

    // Sidecar-less Live Trajectory VFX fallback
    if (!hasSweep) {
        res.activePalette = GetStylePalette(chosenStyle);
        return res;
    }

    res.usedLiveFallback = true;
    StylePalette pal = GetStylePalette(chosenStyle);
    res.activePalette = pal;
    const int lodStep = params.tailLodEnabled ? 2 : 1;
    std::string clipLow = ToLowerAscii(params.clipName);

    const bool isGuard = (clipLow.find("guard") != std::string::npos || clipLow.find("block") != std::string::npos);
    const bool isCast = (clipLow.find("cast") != std::string::npos || clipLow.find("spell") != std::string::npos);
    const bool isSlam = (clipLow.find("slam") != std::string::npos || clipLow.find("stomp") != std::string::npos);
    const bool isThrust = (clipLow.find("thrust") != std::string::npos || clipLow.find("lunge") != std::string::npos ||
                           (chosenStyle == "spear" && clipLow.find("sweep") == std::string::npos && sweep->peakSpeed >= 2.0f));
    const bool isArcher = (chosenStyle == "archer" || clipLow.find("shot") != std::string::npos || clipLow.find("arrow") != std::string::npos);
    const bool isMartial = (chosenStyle == "martial" || clipLow.find("punch") != std::string::npos ||
                            clipLow.find("kick") != std::string::npos || clipLow.find("palm") != std::string::npos);

    const float peakF = sweep->peakFrame24;
    const float durF = sweep->duration * 24.0f;

    if (isGuard) {
        float trigF = std::clamp(durF * 0.48f, 4.0f, std::max(6.0f, durF - 2.0f));
        if (std::abs(params.frame24 - trigF) <= 6.0f) {
            if (chosenStyle == "mage") {
                BuildMageBarrier(sweep->guardAnchor, true, 8.0f, 26, outBuckets);
                setLightIfStronger(sweep->guardAnchor, pal, 1.8f, 2.2f);
                res.activeEvents.push_back("live:GuardBarrier");
            } else {
                BuildGuardSpark(sweep->guardAnchor, chosenStyle, params.seed, outBuckets);
                setLightIfStronger(sweep->guardAnchor, pal, 1.6f, 2.0f);
                res.activeEvents.push_back("live:GuardSpark");
            }
        }
    } else if (isCast) {
        float startF = std::max(2.0f, peakF - 8.0f);
        if (params.frame24 >= startF && params.frame24 <= peakF + 6.0f) {
            Vector3 tip = SampleVec3At(sweep->times, sweep->tip, tNow);
            BuildCastCircle({ 0.0f, 0.0f, 0.0f }, tip, 36, 24, params.seed, outBuckets);
            setLightIfStronger(tip, pal, 2.0f, 2.4f);
            res.activeEvents.push_back("live:CastCircle");
        }
        BuildQuantizedSlash(*sweep, tNow, pal.ribbonThickVox, pal.trailWindowSec, lodStep, outBuckets);
    } else if (isArcher) {
        if (sweep->peakSpeed >= 1.5f) {
            if (params.frame24 < peakF - 1.0f && params.frame24 >= std::max(2.0f, peakF - 12.0f)) {
                float f0 = std::max(2.0f, peakF - 12.0f);
                float prog = std::clamp((params.frame24 - f0) / std::max(1.0f, peakF - f0), 0.0f, 1.0f);
                Vector3 tip = SampleVec3At(sweep->times, sweep->tip, tNow);
                BuildDrawGather(sweep->bowAnchor, tip, prog, 16, 22, 1, params.seed, outBuckets);
                setLightIfStronger(tip, pal, 1.6f, 2.0f);
                res.activeEvents.push_back("live:DrawGather");
            } else if (params.frame24 >= peakF - 1.0f && params.frame24 <= peakF + 6.0f) {
                BuildArrowTrail(*sweep, tNow, pal.ribbonThickVox, pal.trailWindowSec, 5, 36, 10, 1, params.seed, outBuckets);
                Vector3 tip = SampleVec3At(sweep->times, sweep->tip, tNow);
                setLightIfStronger(tip, pal, 1.9f, 2.2f);
                res.activeEvents.push_back("live:ArrowTrail");
            }
        }
    } else if (isThrust && sweep->peakSpeed >= 2.2f) {
        if (std::abs(params.frame24 - peakF) <= 3.5f) {
            BuildThrustLine(*sweep, tNow, pal.ribbonThickVox, 42, lodStep, 14, 1, params.seed, outBuckets);
            Vector3 tip = SampleVec3At(sweep->times, sweep->tip, tNow);
            setLightIfStronger(tip, pal, 2.0f, 2.2f);
            res.activeEvents.push_back("live:ThrustLine");
        }
    } else if (isMartial && sweep->peakSpeed >= 2.0f) {
        int beforeCubes = outBuckets.TotalCubes();
        BuildLimbSmear(*sweep, tNow, pal.ribbonThickVox, pal.trailWindowSec, lodStep, 14, 10, 1, params.seed, outBuckets);
        if (outBuckets.TotalCubes() > beforeCubes) {
            Vector3 tip = SampleVec3At(sweep->times, sweep->tip, tNow);
            setLightIfStronger(tip, pal, 1.9f, 2.2f);
            res.activeEvents.push_back("live:LimbSmear");
        }
        if (params.hitstopEnabled && std::abs(params.frame24 - peakF) <= 1.25f) {
            Vector3 hp = SampleVec3At(sweep->times, sweep->tip, tNow);
            AddImpactHitstop(hp, chosenStyle, params.seed, params.hitstopRealT, true, outBuckets);
            setLightIfStronger(hp, pal, 2.2f, 2.4f);
            res.activeEvents.push_back("live:ImpactBurst");
        }
    } else {
        // General speed-gated quantized weapon slash ribbon (stays silent on Idle/Walk!)
        if (sweep->peakSpeed >= 2.2f) {
            int beforeCubes = outBuckets.TotalCubes();
            BuildQuantizedSlash(*sweep, tNow, pal.ribbonThickVox, pal.trailWindowSec, lodStep, outBuckets);
            if (outBuckets.TotalCubes() > beforeCubes) {
                Vector3 tip = SampleVec3At(sweep->times, sweep->tip, tNow);
                setLightIfStronger(tip, pal, 1.8f, 2.2f);
                res.activeEvents.push_back("live:SweepRibbon");
            }
            if (isSlam && params.frame24 >= peakF && params.frame24 <= peakF + 8.0f) {
                Vector3 tip = SampleVec3At(sweep->times, sweep->tip, tNow);
                float prog = 0.34f + 0.66f * std::clamp((params.frame24 - peakF) / 8.0f, 0.0f, 1.0f);
                BuildGroundShockwave({ tip.x, 0.0f, tip.z }, prog, 52, 16, (chosenStyle == "mage") ? "arcane_crystal" : "earth_clod", params.seed, outBuckets);
                res.activeEvents.push_back("live:GroundShockwave");
            }
            if (params.hitstopEnabled && sweep->peakSpeed >= 3.2f && std::abs(params.frame24 - peakF) <= 1.1f) {
                Vector3 hp = SampleVec3At(sweep->times, sweep->tip, tNow);
                AddImpactHitstop(hp, chosenStyle, params.seed, params.hitstopRealT, true, outBuckets);
                setLightIfStronger(hp, pal, 2.2f, 2.4f);
                res.activeEvents.push_back("live:ImpactBurst");
            }
        }
    }

    res.cubeCount = outBuckets.TotalCubes();
    return res;
}

VfxEvalResult EvaluateArcanaSpellVfx(
    ArcanaSpellMode mode,
    float frame24,
    Vector3 origin,
    int quarterTurns,
    bool showTileFootprint,
    VfxBuckets& outBuckets)
{
    VfxEvalResult res{};
    res.budgetMaxDrawCalls = 8;
    res.budgetMaxCubes = arcana::maxBoxes;
    res.budgetMaxCharOcclusion = 0.35f;

    if (mode == ArcanaSpellMode::None) return res;

    float castF = arcana::castF;
    float hitF = arcana::hitF;
    float endF = arcana::endF;
    float lastHitF = hitF;
    float lightPeak = 0.0f;
    Vector3 lightTarget = origin;
    const float barLen = 62.0f * kVfxVoxSize;
    const float barThick = 2.0f * kVfxVoxSize;
    const float barHalfOff = 30.0f * kVfxVoxSize;
    const float barY = 2.0f * kVfxVoxSize;

    auto processTileHit = [&](float hitFrame24, int dx, int dz) {
        lastHitF = std::max(lastHitF, hitFrame24);
        combat_vfx::RotateTileXZ(dx, dz, quarterTurns);
        Vector3 tc{ origin.x + static_cast<float>(dx), origin.y, origin.z + static_cast<float>(dz) };
        float delta = frame24 - hitFrame24;
        if (delta >= 0.0f) {
            float p = std::exp(-0.18f * delta);
            if (p >= lightPeak) {
                lightPeak = p;
                lightTarget = tc;
            }
        }
        if (showTileFootprint && frame24 > 0.0f && frame24 < endF && outBuckets.TotalCubes() + 4 <= res.budgetMaxCubes) {
            int bin = (delta >= 0.0f && delta < 4.0f) ? 0 : ((delta < 0.0f) ? 2 : 1);
            outBuckets.AddBox(bin, { tc.x, tc.y + barY, tc.z - barHalfOff }, { barLen, kVfxVoxSize, barThick }, {});
            outBuckets.AddBox(bin, { tc.x, tc.y + barY, tc.z + barHalfOff }, { barLen, kVfxVoxSize, barThick }, {});
            outBuckets.AddBox(bin, { tc.x - barHalfOff, tc.y + barY, tc.z }, { barThick, kVfxVoxSize, barLen }, {});
            outBuckets.AddBox(bin, { tc.x + barHalfOff, tc.y + barY, tc.z }, { barThick, kVfxVoxSize, barLen }, {});
        }
    };

    const char* displayName = "";
    Vector3 lightRgb{};

    if (mode == ArcanaSpellMode::HolyCross) {
        const holy_cross::SpellMeta& meta = holy_cross::GetSpellMeta();
        res.budgetMaxCubes = combat_vfx::kDefaultMaxCubes;
        castF = holy_cross::kCastF;
        hitF = holy_cross::kHitF;
        endF = holy_cross::kEndF;
        lastHitF = hitF;
        displayName = meta.displayName;
        lightRgb = { meta.lightColor.r / 255.0f, meta.lightColor.g / 255.0f, meta.lightColor.b / 255.0f };

        StylePalette pal{};
        for (int i = 0; i < kVfxBucketCount; ++i) {
            pal.buckets[i] = { meta.palette[i].r, meta.palette[i].g, meta.palette[i].b, 255 };
            pal.litBucket[i] = (i >= 5);
        }
        res.activePalette = pal;
        res.usedSpec = true;

        combat_vfx::FrameBuffer<> scratch{};
        bool ok = holy_cross::Emit(scratch, frame24, { origin.x, origin.y, origin.z }, quarterTurns,
            [&](const combat_vfx::UnpackedBox& inst, int turn) {
                outBuckets.AddBoxAxis(
                    static_cast<int>(inst.bucket),
                    { inst.center.x, inst.center.y, inst.center.z },
                    { inst.size.x, inst.size.y, inst.size.z },
                    { inst.axis.x, inst.axis.y, inst.axis.z },
                    turn);
            });
        if (!ok) {
            res.warning = "ARCANA_FRAME_OVERFLOW_OR_INVALID";
        }
        holy_cross::Impacts([&](combat_vfx::TileHit h) {
            processTileHit(h.frame24, h.dx, h.dz);
        });
    } else {
        arcana::Spell sp = arcana::Phoenix;
        switch (mode) {
            case ArcanaSpellMode::Phoenix: sp = arcana::Phoenix; break;
            case ArcanaSpellMode::Glacier: sp = arcana::Glacier; break;
            case ArcanaSpellMode::Thunder: sp = arcana::Thunder; break;
            case ArcanaSpellMode::Eclipse: sp = arcana::Eclipse; break;
            default: return res;
        }

        const arcana::SpellMeta& meta = arcana::GetSpellMeta(sp);
        displayName = meta.displayName;
        lightRgb = { meta.lightColor.r / 255.0f, meta.lightColor.g / 255.0f, meta.lightColor.b / 255.0f };

        StylePalette pal{};
        for (int i = 0; i < kVfxBucketCount; ++i) {
            pal.buckets[i] = { meta.palette[i].r, meta.palette[i].g, meta.palette[i].b, 255 };
            pal.litBucket[i] = (i >= 5);
        }
        res.activePalette = pal;
        res.usedSpec = true;

        arcana::Frame scratch{};
        bool ok = arcana::emit(scratch, sp, frame24, { origin.x, origin.y, origin.z }, quarterTurns,
            [&](const arcana::Instance& inst, int turn) {
                outBuckets.AddBoxAxis(
                    static_cast<int>(inst.bucket),
                    { inst.center.x, inst.center.y, inst.center.z },
                    { inst.size.x, inst.size.y, inst.size.z },
                    { inst.axis.x, inst.axis.y, inst.axis.z },
                    turn);
            });
        if (!ok) {
            res.warning = "ARCANA_FRAME_OVERFLOW_OR_INVALID";
        }
        arcana::impacts(sp, [&](arcana::Hit h) {
            processTileHit(h.frame24, h.dx, h.dz);
        });
    }

    float fade = arcana::smooth(3.0f, 25.0f, frame24) * (1.0f - arcana::smooth(45.0f, 66.0f, frame24));
    float endFade = std::clamp((endF - frame24) / 8.0f, 0.0f, 1.0f);
    float power = (1.8f * fade + 2.4f * lightPeak) * endFade;
    if (power > 0.05f) {
        res.hasPointLight = true;
        res.pointLightPos = { lightTarget.x, origin.y + 1.75f, lightTarget.z };
        res.pointLightCol = lightRgb;
        res.pointLightPower = power;
        res.pointLightRadius = 6.5f;
    }

    const char* phase = (frame24 < castF) ? "Cast"
        : (frame24 < hitF) ? "Release"
        : (frame24 < lastHitF + 5.0f) ? "Impact"
        : (frame24 < lastHitF + 22.0f) ? "Bloom" : "Afterglow";
    res.activeEvents.push_back(std::string("Arcana:") + displayName + " [" + phase + "]");
    res.cubeCount = outBuckets.TotalCubes();
    return res;
}

} // namespace studio
