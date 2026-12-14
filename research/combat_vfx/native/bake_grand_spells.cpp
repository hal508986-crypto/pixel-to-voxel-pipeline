// Bakes all 5 grand voxel spells (ARCANA 01..04 + HolyCross 05) at 48Hz into a compact
// 16-byte Box16 binary stream while asserting 96Hz bit-exact determinism and clean recovery.
// Usage: bake_grand_spells.exe <out_frames.bin>
// Prints JSON spell catalog + budget + hit schedule to stdout.
#include "arcana_spells.hpp"
#include "holy_cross_spell.hpp"

#include <bitset>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {

std::string HexRgb(uint8_t r, uint8_t g, uint8_t b) {
    char buf[8];
    std::snprintf(buf, sizeof(buf), "%02x%02x%02x", r, g, b);
    return std::string(buf);
}

struct BakedSpellMeta {
    std::string id;
    std::string name;
    std::string en;
    std::string shape;
    std::string lightHex;
    std::string paletteHex[8];
    float bloom = 0.86f;
    int peakCubes = 0;
    float peakFrame24 = 0.0f;
    int peakBuckets = 0;
    std::vector<std::tuple<float, int, int>> hits;
};

} // namespace

int main(int argc, char** argv) {
    std::uint16_t little = 1;
    if (*reinterpret_cast<unsigned char*>(&little) != 1 || argc != 2) return 2;

    std::ofstream stream(argv[1], std::ios::binary);
    if (!stream) return 3;

    const char* arcanaNamesJa[4] = { "鳳凰", "氷河", "雷霆", "蝕" };
    const char* arcanaEn[4] = { "Phoenix", "Glacier", "Thunder", "Eclipse" };
    const char* arcanaShape[4] = { "菱形 13マス", "直線 7マス", "3点連鎖", "3×3 9マス" };
    const float arcanaBloom[4] = { 0.86f, 0.72f, 0.85f, 1.02f };

    std::vector<BakedSpellMeta> metas;
    metas.reserve(5);

    // 1..4: ARCANA spells
    for (int i = 0; i < 4; ++i) {
        arcana::Spell s = static_cast<arcana::Spell>(i);
        const arcana::SpellMeta& sm = arcana::GetSpellMeta(s);
        BakedSpellMeta out{};
        out.id = sm.id;
        out.name = arcanaNamesJa[i];
        out.en = arcanaEn[i];
        out.shape = arcanaShape[i];
        out.lightHex = HexRgb(sm.lightColor.r, sm.lightColor.g, sm.lightColor.b);
        out.bloom = arcanaBloom[i];
        for (int b = 0; b < 8; ++b) {
            out.paletteHex[b] = HexRgb(sm.palette[b].r, sm.palette[b].g, sm.palette[b].b);
        }

        arcana::Frame a{}, b{};
        int maxCount = 0, maxBuckets = 0, maxAt = 0;
        for (int j = 0; j <= 288; ++j) {
            const float f24 = j * 0.25f;
            a.sample(s, f24);
            b.sample(s, f24);
            if (a.count != b.count || a.overflow || a.invalid ||
                std::memcmp(a.boxes.data(), b.boxes.data(), static_cast<size_t>(a.count) * sizeof(arcana::Box)) != 0) {
                throw std::runtime_error("ARCANA determinism/overflow check failed");
            }
            if ((j == 0 || j == 288) && a.count != 0) {
                throw std::runtime_error("ARCANA missing clean recovery");
            }
            std::bitset<8> bins;
            for (int k = 0; k < a.count; ++k) {
                const auto& v = a.boxes[k];
                if (!v.sx || !v.sy || !v.sz || v.bucket > 7) throw std::runtime_error("ARCANA bad box");
                float axLen = arcana::norm({ v.ax / 127.0f, v.ay / 127.0f, v.az / 127.0f });
                if (std::abs(axLen - 1.0f) > 0.015f) throw std::runtime_error("ARCANA bad axis");
                bins.set(v.bucket);
            }
            if (maxCount < a.count) { maxCount = a.count; maxAt = j; }
            maxBuckets = std::max(maxBuckets, static_cast<int>(bins.count()));
            if (j % 2 == 0) {
                std::uint16_t cnt = static_cast<std::uint16_t>(a.count);
                stream.write(reinterpret_cast<const char*>(&cnt), 2);
                stream.write(reinterpret_cast<const char*>(a.boxes.data()), static_cast<std::streamsize>(a.count * sizeof(arcana::Box)));
            }
        }
        out.peakCubes = maxCount;
        out.peakFrame24 = maxAt * 0.25f;
        out.peakBuckets = maxBuckets;
        arcana::impacts(s, [&](arcana::Hit h) { out.hits.emplace_back(h.frame24, h.dx, h.dz); });
        metas.push_back(std::move(out));
    }

    // 5: HolyCross (Hydrogen)
    {
        const holy_cross::SpellMeta& hm = holy_cross::GetSpellMeta();
        BakedSpellMeta out{};
        out.id = hm.id;
        out.name = "聖十字";
        out.en = "HolyCross";
        out.shape = "十字 9マス";
        out.lightHex = HexRgb(hm.lightColor.r, hm.lightColor.g, hm.lightColor.b);
        out.bloom = 0.84f;
        for (int b = 0; b < 8; ++b) {
            out.paletteHex[b] = HexRgb(hm.palette[b].r, hm.palette[b].g, hm.palette[b].b);
        }

        combat_vfx::FrameBuffer<> a{}, b{};
        int maxCount = 0, maxBuckets = 0, maxAt = 0;
        for (int j = 0; j <= 288; ++j) {
            const float f24 = j * 0.25f;
            holy_cross::Sample(a, f24);
            holy_cross::Sample(b, f24);
            if (a.count != b.count || a.overflow || a.invalid ||
                std::memcmp(a.boxes.data(), b.boxes.data(), static_cast<size_t>(a.count) * sizeof(combat_vfx::Box16)) != 0) {
                throw std::runtime_error("HolyCross determinism/overflow check failed");
            }
            if ((j == 0 || j == 288) && a.count != 0) {
                throw std::runtime_error("HolyCross missing clean recovery");
            }
            std::bitset<8> bins;
            for (int k = 0; k < a.count; ++k) {
                const auto& v = a.boxes[k];
                if (!v.sx || !v.sy || !v.sz || v.bucket > 7) throw std::runtime_error("HolyCross bad box");
                float axLen = combat_vfx::Norm({ v.ax / 127.0f, v.ay / 127.0f, v.az / 127.0f });
                if (std::abs(axLen - 1.0f) > 0.015f) throw std::runtime_error("HolyCross bad axis");
                bins.set(v.bucket);
            }
            if (maxCount < a.count) { maxCount = a.count; maxAt = j; }
            maxBuckets = std::max(maxBuckets, static_cast<int>(bins.count()));
            if (j % 2 == 0) {
                std::uint16_t cnt = static_cast<std::uint16_t>(a.count);
                stream.write(reinterpret_cast<const char*>(&cnt), 2);
                stream.write(reinterpret_cast<const char*>(a.boxes.data()), static_cast<std::streamsize>(a.count * sizeof(combat_vfx::Box16)));
            }
        }
        out.peakCubes = maxCount;
        out.peakFrame24 = maxAt * 0.25f;
        out.peakBuckets = maxBuckets;
        holy_cross::Impacts([&](combat_vfx::TileHit h) { out.hits.emplace_back(h.frame24, h.dx, h.dz); });
        metas.push_back(std::move(out));
    }

    // Emit compact JSON metadata
    std::cout << "[\n";
    for (size_t i = 0; i < metas.size(); ++i) {
        const auto& m = metas[i];
        if (i) std::cout << ",\n";
        std::cout << "  {\"id\":\"" << m.id << "\",\"name\":\"" << m.name
                  << "\",\"en\":\"" << m.en << "\",\"shape\":\"" << m.shape
                  << "\",\"light\":\"" << m.lightHex << "\",\"bloom\":" << m.bloom
                  << ",\"peakCubes\":" << m.peakCubes << ",\"peakFrame24\":" << m.peakFrame24
                  << ",\"peakBuckets\":" << m.peakBuckets << ",\"palette\":[";
        for (int b = 0; b < 8; ++b) {
            if (b) std::cout << ",";
            std::cout << "\"" << m.paletteHex[b] << "\"";
        }
        std::cout << "],\"hits\":[";
        for (size_t h = 0; h < m.hits.size(); ++h) {
            if (h) std::cout << ",";
            std::cout << "[" << std::get<0>(m.hits[h]) << "," << std::get<1>(m.hits[h]) << "," << std::get<2>(m.hits[h]) << "]";
        }
        std::cout << "]}";
    }
    std::cout << "\n]\n";
    return stream.good() ? 0 : 4;
}
