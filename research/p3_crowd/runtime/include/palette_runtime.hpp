#pragma once
// PaletteResource & PaletteRuntime: 256x1 RGBA8 palette generator (exact match with Python HSV ramps)
// Supports comparison of Strategy A (per-NPC 256x1 texture), B (2D Atlas 256xN), C (Texture2DArray),
// and D (UBO/SSBO Palette Table). Changing colors NEVER triggers mesh or skeleton rebuild!

#include "mini_json.hpp"
#include "vx_types.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace vx {

enum class PaletteStrategy : uint8_t {
    A_IndividualTexture = 0, // N separate 256x1 RGBA8 textures -> breaks batching per NPC
    B_Atlas2D = 1,           // Single 256xN RGBA8 texture, GL_NEAREST, v = (row + 0.5) / N
    C_TextureArray = 2,      // Single 256x1xN Texture2DArray, integer layer lookup (zero row bleed)
    D_BufferTable = 3,       // SSBO/TBO uint32_t palette[N][256] (integer index, zero filtering bleed)
};

struct RGBA8 { uint8_t r, g, b, a; };
using Palette256 = std::array<RGBA8, 256>;

class PaletteRuntime {
public:
    void load_spec(const std::string& palette_json_path) {
        spec_ = load_json_file(palette_json_path);
    }

    Palette256 build_palette(const std::map<std::string, std::string>& overrides) const {
        Palette256 pal{};
        for (auto& c : pal) c = {0, 0, 0, 255};

        // 1..8 clay compat
        if (spec_.has("clay_compat")) {
            for (const auto& kv : spec_.at("clay_compat").obj) {
                int idx = std::stoi(kv.first);
                if (idx >= 0 && idx < 256) {
                    pal[idx] = {
                        static_cast<uint8_t>(kv.second.arr[0].as_i64()),
                        static_cast<uint8_t>(kv.second.arr[1].as_i64()),
                        static_cast<uint8_t>(kv.second.arr[2].as_i64()),
                        255
                    };
                }
            }
        }

        std::map<std::string, std::string> colors;
        if (spec_.has("default_colors")) {
            for (const auto& kv : spec_.at("default_colors").obj) colors[kv.first] = kv.second.as_str();
        }
        for (const auto& kv : overrides) {
            if (!kv.second.empty()) colors[kv.first] = kv.second;
        }

        const auto& cats = spec_.at("categories");
        for (const auto& kv : cats.obj) {
            const std::string& cat_name = kv.first;
            const auto& cdef = kv.second;
            const auto& idxs = cdef.at("indices").arr;
            if (cat_name == "FixedColor") {
                const auto& fmap = spec_.at("fixed_colors");
                const auto& names = cdef.at("names").arr;
                for (size_t i = 0; i < idxs.size() && i < names.size(); ++i) {
                    std::string nm = names[i].as_str();
                    if (fmap.has(nm)) {
                        pal[idxs[i].as_i64()] = hex_to_rgba(fmap.at(nm).as_str());
                    }
                }
            } else {
                std::string hex = colors.count(cat_name) ? colors[cat_name] : "#CCCCCC";
                std::string prof = cdef.has("ramp_profile") ? cdef.at("ramp_profile").as_str() : "cloth";
                auto ramp = generate_ramp(hex, prof);
                if (cdef.has("shade_mode") && cdef.at("shade_mode").as_str() == "flat") {
                    ramp.fill(ramp[2]);
                }
                for (size_t i = 0; i < idxs.size() && i < 4; ++i) {
                    pal[idxs[i].as_i64()] = ramp[i];
                }
            }
        }
        return pal;
    }

    // Atlas / Buffer storage for N NPCs
    void allocate_crowd_palettes(const std::vector<Palette256>& palettes) {
        crowd_count_ = palettes.size();
        atlas_rgba_.resize(crowd_count_ * 256);
        for (size_t row = 0; row < crowd_count_; ++row) {
            std::copy(palettes[row].begin(), palettes[row].end(), atlas_rgba_.begin() + row * 256);
        }
    }

    // Safe lookup with zero cross-row bleed
    inline RGBA8 sample(size_t row, uint8_t pal_idx) const {
        if (row >= crowd_count_) return {200, 200, 200, 255};
        return atlas_rgba_[row * 256 + pal_idx];
    }

    // Memory footprint comparison (bytes) for N palettes under each strategy
    static size_t estimate_gpu_bytes(size_t n_npcs, PaletteStrategy strat) {
        size_t raw = n_npcs * 256 * 4; // 1 KB per NPC
        switch (strat) {
            case PaletteStrategy::A_IndividualTexture:
                // Each GL texture object has ~4KB driver/alignment overhead on typical GPUs
                return n_npcs * (1024 + 4096);
            case PaletteStrategy::B_Atlas2D: {
                // Single power-of-two or exact height 256xN RGBA8 texture
                return raw + 4096;
            }
            case PaletteStrategy::C_TextureArray:
                return raw + 4096;
            case PaletteStrategy::D_BufferTable:
                return raw; // tightly packed SSBO/TBO
        }
        return raw;
    }

    size_t crowd_count() const { return crowd_count_; }

private:
    JsonValue spec_;
    size_t crowd_count_ = 0;
    std::vector<RGBA8> atlas_rgba_;

    static RGBA8 hex_to_rgba(const std::string& hex) {
        std::string h = (!hex.empty() && hex[0] == '#') ? hex.substr(1) : hex;
        if (h.size() < 6) return {200, 200, 200, 255};
        uint8_t r = static_cast<uint8_t>(std::stoul(h.substr(0, 2), nullptr, 16));
        uint8_t g = static_cast<uint8_t>(std::stoul(h.substr(2, 2), nullptr, 16));
        uint8_t b = static_cast<uint8_t>(std::stoul(h.substr(4, 2), nullptr, 16));
        return {r, g, b, 255};
    }

    static void rgb_to_hsv(float r, float g, float b, float& h, float& s, float& v) {
        float mx = std::max({r, g, b});
        float mn = std::min({r, g, b});
        float d = mx - mn;
        v = mx;
        s = (mx == 0.0f) ? 0.0f : (d / mx);
        if (d == 0.0f) h = 0.0f;
        else if (mx == r) h = std::fmod((g - b) / d + (g < b ? 6.0f : 0.0f), 6.0f) / 6.0f;
        else if (mx == g) h = ((b - r) / d + 2.0f) / 6.0f;
        else h = ((r - g) / d + 4.0f) / 6.0f;
    }

    static RGBA8 hsv_to_rgba(float h, float s, float v) {
        h = h - std::floor(h);
        int i = static_cast<int>(std::floor(h * 6.0f));
        float f = h * 6.0f - i;
        float p = v * (1.0f - s);
        float q = v * (1.0f - f * s);
        float t = v * (1.0f - (1.0f - f) * s);
        float r = 0, g = 0, b = 0;
        switch (i % 6) {
            case 0: r = v; g = t; b = p; break;
            case 1: r = q; g = v; b = p; break;
            case 2: r = p; g = v; b = t; break;
            case 3: r = p; g = q; b = v; break;
            case 4: r = t; g = p; b = v; break;
            case 5: r = v; g = p; b = q; break;
        }
        return {
            static_cast<uint8_t>(std::clamp(static_cast<int>(std::lround(r * 255.0f)), 0, 255)),
            static_cast<uint8_t>(std::clamp(static_cast<int>(std::lround(g * 255.0f)), 0, 255)),
            static_cast<uint8_t>(std::clamp(static_cast<int>(std::lround(b * 255.0f)), 0, 255)),
            255
        };
    }

    static std::array<RGBA8, 4> generate_ramp(const std::string& hex, const std::string& prof) {
        RGBA8 base = hex_to_rgba(hex);
        float h, s, v;
        rgb_to_hsv(base.r / 255.0f, base.g / 255.0f, base.b / 255.0f, h, s, v);
        struct Spec { float dh, ds, vm; };
        Spec sp[4];
        if (prof == "skin") {
            sp[0]={-0.025f,+0.16f,0.72f}; sp[1]={-0.012f,+0.08f,0.86f}; sp[2]={0,0,1.0f}; sp[3]={+0.010f,-0.09f,1.07f};
        } else if (prof == "hair") {
            sp[0]={-0.030f,+0.12f,0.56f}; sp[1]={-0.015f,+0.06f,0.78f}; sp[2]={0,0,1.0f}; sp[3]={+0.018f,-0.10f,1.24f};
        } else if (prof == "eye") {
            sp[0]={-0.020f,+0.05f,0.24f}; sp[1]={-0.015f,+0.10f,0.68f}; sp[2]={0,0,1.0f}; sp[3]={+0.025f,-0.25f,1.38f};
        } else if (prof == "metal") {
            sp[0]={-0.020f,+0.08f,0.50f}; sp[1]={-0.010f,+0.04f,0.76f}; sp[2]={0,0,1.0f}; sp[3]={+0.010f,-0.18f,1.32f};
        } else if (prof == "leather") {
            sp[0]={-0.020f,+0.10f,0.58f}; sp[1]={-0.010f,+0.05f,0.80f}; sp[2]={0,0,1.0f}; sp[3]={+0.015f,-0.08f,1.22f};
        } else if (prof == "accent") {
            sp[0]={-0.020f,+0.10f,0.62f}; sp[1]={-0.010f,+0.05f,0.82f}; sp[2]={0,0,1.0f}; sp[3]={+0.015f,-0.15f,1.25f};
        } else if (prof == "neutral") {
            sp[0]={0,0,0.84f}; sp[1]={0,0,0.98f}; sp[2]={0,0,1.0f}; sp[3]={0,0,0.92f};
        } else {
            sp[0]={-0.025f,+0.10f,0.58f}; sp[1]={-0.012f,+0.05f,0.79f}; sp[2]={0,0,1.0f}; sp[3]={+0.015f,-0.10f,1.22f};
        }
        std::array<RGBA8, 4> out;
        for (int i = 0; i < 4; ++i) {
            float nh = h + sp[i].dh;
            float ns = (s > 0.03f) ? std::clamp(s + sp[i].ds, 0.0f, 1.0f) : s;
            float nv = std::clamp(v * sp[i].vm, 0.0f, 1.0f);
            out[i] = hsv_to_rgba(nh, ns, nv);
        }
        return out;
    }
};

} // namespace vx
