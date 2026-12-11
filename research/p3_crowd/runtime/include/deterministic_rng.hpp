#pragma once
// Bit-exact C++17 PCG32 + Integer Weighted NPC Generator
// Matches Python (scripts/core/deterministic_rng.py) and JS (viewer/deterministic_rng.js) 100%.

#include "mini_json.hpp"
#include "vx_types.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <vector>

namespace vx {

constexpr uint64_t DEFAULT_STREAM_ID = 0xDA3E39CB94B95BDBULL;
constexpr int MAX_CONFLICT_ATTEMPTS = 20;
inline const std::array<std::string, NUM_SLOTS> SLOTS_ORDER = {
    "face", "hair", "upper", "lower", "feet", "headwear", "back"
};

class PCG32 {
public:
    explicit PCG32(uint64_t seed, uint64_t stream_id = DEFAULT_STREAM_ID) {
        state_ = 0;
        inc_ = (stream_id << 1u) | 1u;
        next_u32();
        state_ += seed;
        next_u32();
    }

    uint32_t next_u32() {
        uint64_t oldstate = state_;
        state_ = oldstate * 6364136223846793005ULL + inc_;
        uint32_t xorshifted = static_cast<uint32_t>(((oldstate >> 18u) ^ oldstate) >> 27u);
        uint32_t rot = static_cast<uint32_t>(oldstate >> 59u);
        return (xorshifted >> rot) | (xorshifted << ((-rot) & 31u));
    }

    uint32_t next_bounded(uint32_t bound) {
        if (bound <= 1u) return 0u;
        uint32_t threshold = static_cast<uint32_t>((0x100000000ULL - bound) % bound);
        while (true) {
            uint32_t r = next_u32();
            if (r >= threshold) return r % bound;
        }
    }

private:
    uint64_t state_ = 0;
    uint64_t inc_ = 0;
};

inline uint32_t json_to_int_weight(const JsonValue& v) {
    if (v.is_int) return v.ival > 0 ? static_cast<uint32_t>(v.ival) : 0u;
    int64_t r = static_cast<int64_t>(std::llround(v.nval * 1000.0));
    return r > 0 ? static_cast<uint32_t>(r) : 0u;
}

inline std::string weighted_choice_map(PCG32& rng, const JsonValue& obj) {
    // JsonValue::obj is std::map<std::string, JsonValue> -> already ASCII sorted!
    std::vector<std::string> keys;
    std::vector<uint32_t> weights;
    uint32_t total = 0;
    for (const auto& kv : obj.obj) {
        keys.push_back(kv.first);
        uint32_t w = json_to_int_weight(kv.second);
        weights.push_back(w);
        total += w;
    }
    if (total == 0) return keys.empty() ? "" : keys[0];
    uint32_t pick = rng.next_bounded(total);
    uint32_t acc = 0;
    for (size_t i = 0; i < keys.size(); ++i) {
        acc += weights[i];
        if (pick < acc) return keys[i];
    }
    return keys.back();
}

inline const JsonValue& weighted_choice_list(PCG32& rng, const JsonValue& arr) {
    std::vector<uint32_t> weights;
    uint32_t total = 0;
    for (const auto& it : arr.arr) {
        uint32_t w = json_to_int_weight(it.at("weight"));
        weights.push_back(w);
        total += w;
    }
    if (total == 0) return arr.arr[0];
    uint32_t pick = rng.next_bounded(total);
    uint32_t acc = 0;
    for (size_t i = 0; i < arr.arr.size(); ++i) {
        acc += weights[i];
        if (pick < acc) return arr.arr[i];
    }
    return arr.arr.back();
}

class CharacterGenerator {
public:
    void load_configs(
        const std::string& profiles_path,
        const std::string& harmonies_path,
        const std::map<std::string, std::set<std::string>>& incompatible_map
    ) {
        profiles_cfg_ = load_json_file(profiles_path);
        harmonies_cfg_ = load_json_file(harmonies_path);
        incompat_ = incompatible_map;
    }

    CharacterDescriptor generate(uint64_t seed, const std::string& requested_job = "") const {
        PCG32 rng(seed, DEFAULT_STREAM_ID);
        std::string chosen_job = requested_job.empty()
            ? weighted_choice_map(rng, profiles_cfg_.at("population_weights"))
            : requested_job;
        const JsonValue& profile = profiles_cfg_.at("profiles").at(chosen_job);

        std::array<std::string, NUM_SLOTS> selected;
        int retries = 0;
        bool fallback = false;

        for (int attempt = 0; attempt < MAX_CONFLICT_ATTEMPTS; ++attempt) {
            std::array<std::string, NUM_SLOTS> cand;
            for (int s = 0; s < NUM_SLOTS; ++s) {
                std::string ch = weighted_choice_map(rng, profile.at("slots").at(SLOTS_ORDER[s]));
                cand[s] = (ch == "null") ? "" : ch;
            }
            if (!has_incompatibility(cand)) {
                selected = cand;
                break;
            }
            ++retries;
            if (attempt == MAX_CONFLICT_ATTEMPTS - 1) {
                fallback = true;
                cand[5] = ""; // headwear
                if (has_incompatibility(cand)) cand[6] = ""; // back
                selected = cand;
            }
        }

        const JsonValue& skin = weighted_choice_list(rng, harmonies_cfg_.at("skin_tones"));
        const JsonValue& hair = weighted_choice_list(rng, harmonies_cfg_.at("hair_colors"));
        const JsonValue& eye = weighted_choice_list(rng, harmonies_cfg_.at("eye_colors"));
        std::string harmony_id = weighted_choice_map(rng, profile.at("harmonies"));
        const JsonValue& harm = harmonies_cfg_.at("outfit_harmonies").at(harmony_id);

        CharacterDescriptor d;
        char idbuf[32];
        std::snprintf(idbuf, sizeof(idbuf), "npc_%05llu", static_cast<unsigned long long>(seed));
        d.npc_id = idbuf;
        d.job_id = chosen_job;
        d.seed = seed;
        d.harmony_id = harmony_id;
        d.conflict_retries = retries;
        d.fallback_applied = fallback;
        d.parts = selected;
        d.colors["Skin"] = skin.at("hex").as_str();
        d.colors["Hair"] = hair.at("hex").as_str();
        d.colors["Eye"] = eye.at("hex").as_str();
        d.colors["PrimaryCloth"] = harm.at("PrimaryCloth").as_str();
        d.colors["SecondaryCloth"] = harm.at("SecondaryCloth").as_str();
        d.colors["Accent"] = harm.at("Accent").as_str();
        d.colors["Leather"] = harm.at("Leather").as_str();
        d.colors["Metal"] = harm.at("Metal").as_str();
        return d;
    }

private:
    JsonValue profiles_cfg_;
    JsonValue harmonies_cfg_;
    std::map<std::string, std::set<std::string>> incompat_;

    bool has_incompatibility(const std::array<std::string, NUM_SLOTS>& cand) const {
        std::set<std::string> chosen;
        for (const auto& p : cand) if (!p.empty()) chosen.insert(p);
        for (const auto& p : chosen) {
            auto it = incompat_.find(p);
            if (it == incompat_.end()) continue;
            for (const auto& bad : it->second) {
                if (chosen.count(bad)) return true;
            }
        }
        return false;
    }
};

} // namespace vx
