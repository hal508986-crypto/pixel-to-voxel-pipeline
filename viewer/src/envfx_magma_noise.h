#pragma once

#include "raylib.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <utility>
#include <vector>

namespace envfx {

struct MagmaNoise {
    static constexpr int Size = 256, Period = 16;
    Texture2D texture{};
    std::array<int, 256> edgeCdf{};
    std::vector<unsigned char> gustBytes;   // B チャンネル（突風）の CPU 側の写し。E5b-1 の風の CPU 計算が使う。

    // GL に触れずにピクセル（RGBA8）と辺の CDF を作る。E5b-1: 風の突風（B チャンネル）を CPU 側にも残すため、Load と単体テストで共有する。
    static std::vector<unsigned char> Generate(std::array<int, 256>& edgeCdf)
    {
        std::vector<unsigned char> pixels(Size * Size * 4);
        edgeCdf.fill(0);
        for (int z = 0; z < Size; ++z)
        {
            for (int x = 0; x < Size; ++x)
            {
                const float px = (x + 0.5f) * Period / Size;
                const float pz = (z + 0.5f) * Period / Size;
                const auto [edge, phase] = Voronoi(px, pz);
                const auto i = (z * Size + x) * 4;
                pixels[i] = Byte(edge);
                pixels[i + 1] = phase;
                pixels[i + 2] = Byte(Noise(px / 4, pz / 4, 3));
                pixels[i + 3] = Byte(Noise(px / 4, pz / 4, 4));
                ++edgeCdf[pixels[i]];
            }
        }
        for (size_t i = 1; i < edgeCdf.size(); ++i) edgeCdf[i] += edgeCdf[i - 1];
        return pixels;
    }

    bool Load()
    {
        auto pixels = Generate(edgeCdf);
        gustBytes.resize(size_t(Size) * Size);
        for (size_t i = 0; i < gustBytes.size(); ++i) gustBytes[i] = pixels[i * 4 + 2];
        Image image{pixels.data(), Size, Size, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8};
        texture = LoadTextureFromImage(image);
        if (!texture.id) return false;
        // G のセル ID を境界で混ぜない。画面ではワールドの論理ボクセル単位で読む。
        SetTextureFilter(texture, TEXTURE_FILTER_POINT);
        SetTextureWrap(texture, TEXTURE_WRAP_REPEAT);
        return true;
    }

    std::array<float, 3> Cutoffs(float ratio, float edgeWidth) const
    {
        // 割れ目の面積から距離閾値を引く。幅は割れ目内の高温域の広さを調整する。
        const float hot = 1.0f - ratio;
        const float width = edgeWidth / 0.14f;
        return {Quantile(hot), Quantile(hot * std::min(0.94f, 0.66f * width)),
            Quantile(hot * std::min(0.88f, 0.25f * width))};
    }

private:
    static float Random(int x, int z, uint32_t salt, int period)
    {
        const uint32_t key = (x & (period - 1)) + (z & (period - 1)) * 4096u + salt * 16777216u;
        const uint32_t state = key * 747796405u + 2891336453u;
        const uint32_t word = ((state >> ((state >> 28u) + 4u)) ^ state) * 277803737u;
        return float(((word >> 22u) ^ word) >> 8u) / 16777216.0f;
    }

    static unsigned char CellPhase(int x, int z)
    {
        // 奇数の乗算と右シフト XOR は 8 bit の全単射。16×16 セルの位相が重複しない。
        uint32_t cell = (x & (Period - 1)) + (z & (Period - 1)) * Period;
        cell = (cell * 157u + 53u) & 255u;
        cell ^= cell >> 4u;
        return static_cast<unsigned char>(cell * 197u + 123u);
    }

    static std::pair<float, unsigned char> Voronoi(float x, float z)
    {
        const int ix = static_cast<int>(x), iz = static_cast<int>(z);
        float nearest = 16.0f, second = 16.0f;
        unsigned char phase = 0;
        for (int j = iz - 1; j <= iz + 1; ++j)
        {
            for (int i = ix - 1; i <= ix + 1; ++i)
            {
                const float dx = i + 0.5f + 0.85f * (Random(i, j, 0, Period) - 0.5f) - x;
                const float dz = j + 0.5f + 0.85f * (Random(i, j, 1, Period) - 0.5f) - z;
                const float d = dx * dx + dz * dz;
                second = std::min(second, std::max(nearest, d));
                if (d < nearest)
                {
                    nearest = d;
                    phase = CellPhase(i, j);
                }
            }
        }
        return {std::sqrt(second) - std::sqrt(nearest), phase};
    }

    static float Noise(float x, float z, uint32_t salt)
    {
        const int ix = static_cast<int>(x), iz = static_cast<int>(z);
        const auto weight = [](float f) { return f * f * (3 - 2 * f); };
        const auto mix = [](float a, float b, float w) { return a + (b - a) * w; };
        const float wx = weight(x - ix), wz = weight(z - iz);
        const float a = mix(Random(ix, iz, salt, 4), Random(ix + 1, iz, salt, 4), wx);
        const float b = mix(Random(ix, iz + 1, salt, 4), Random(ix + 1, iz + 1, salt, 4), wx);
        return mix(a, b, wz);
    }

    static unsigned char Byte(float value)
    {
        return static_cast<unsigned char>(std::round(std::clamp(value, 0.0f, 1.0f) * 255.0f));
    }

    float Quantile(float fraction) const
    {
        const auto rank = static_cast<int>(fraction * Size * Size);
        const auto bin = std::lower_bound(edgeCdf.begin(), edgeCdf.end(), rank) - edgeCdf.begin();
        return (static_cast<float>(bin) + 0.5f) / 255.0f;
    }
};

}
