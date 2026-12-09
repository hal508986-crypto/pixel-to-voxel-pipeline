#pragma once
// E5b-O: 輪郭線（案 A）の純粋ロジック。raylib / GL に依存しない（単体テスト: viewer/tests/outline_targets_test.cpp）。
//   - 出力モード（--outline-mode targets|legacy|off）と、ベンチの A/B 条件（--bench-outline-ab A,B）の解析
//   - 対象の分類: SceneInst の outline フラグが対象を決める。ただし風で揺れる植生（樹木）はフラグが付いていても
//     輪郭の対象にしない（遮蔽物としてシーン深度に任せる。計画 §3-7「地形や樹木には輪郭を付けず」）
//   - 画面矩形: 球の投影、拡張、画面への切り詰め、統合（フィルタの scissor 矩形。draw call 数を上限以下に抑える）

#include <algorithm>
#include <cctype>
#include <string>
#include <cmath>
#include <cstddef>
#include <string_view>
#include <vector>

namespace outline {

enum class Mode { Off, Targets, Legacy };

inline Mode DefaultMode() { return Mode::Targets; }

inline bool ParseMode(std::string_view text, Mode& out)
{
    if (text == "targets") out = Mode::Targets;
    else if (text == "legacy") out = Mode::Legacy;
    else if (text == "off") out = Mode::Off;
    else return false;
    return true;
}

inline const char* ModeName(Mode mode)
{
    switch (mode) {
    case Mode::Targets: return "targets";
    case Mode::Legacy: return "legacy";
    default: return "off";
    }
}

// 実行中の切り替え順: targets → legacy → off → targets
inline Mode NextMode(Mode mode)
{
    switch (mode) {
    case Mode::Targets: return Mode::Legacy;
    case Mode::Legacy: return Mode::Off;
    default: return Mode::Targets;
    }
}

// "A,B"（ベンチの ABBA 条件。例: off,targets）。ちょうど 2 つの有効なモード名のときだけ true。
inline bool ParseModePair(std::string_view text, Mode& a, Mode& b)
{
    const auto comma = text.find(',');
    if (comma == std::string_view::npos) return false;
    const auto first = text.substr(0, comma), second = text.substr(comma + 1);
    if (second.find(',') != std::string_view::npos) return false;
    Mode x{}, y{};
    if (!ParseMode(first, x) || !ParseMode(second, y)) return false;
    a = x;
    b = y;
    return true;
}

// 木のアセットか。風で揺れる面を持つ（swaying）か、ファイル名（stem）に "tree" を含む（大文字小文字は問わない）。
// EnvFX が OFF だと揺れの面が作られず swaying は常に false になるので、名前でも判定して、木が輪郭の対象にならないようにする。
inline bool IsTreeAsset(const std::string& stem, bool swaying)
{
    if (swaying) return true;
    std::string lower = stem;
    for (char& c : lower) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    return lower.find("tree") != std::string::npos;
}

enum class Kind { None, Rigged, StaticBatch };

// outlineFlag: シーンファイルの outline 列。rigged: 骨付き（キャラ）。swayingFoliage: 木のアセット（IsTreeAsset）。
inline Kind ClassifyTarget(int outlineFlag, bool rigged, bool swayingFoliage)
{
    if (outlineFlag == 0 || swayingFoliage) return Kind::None;
    return rigged ? Kind::Rigged : Kind::StaticBatch;
}

// 画面矩形（ピクセル、半開区間 [x0,x1) × [y0,y1)、GL 座標: 原点は左下）。
struct PixelRect { int x0 = 0, y0 = 0, x1 = 0, y1 = 0; };

inline bool Empty(const PixelRect& r) { return r.x1 <= r.x0 || r.y1 <= r.y0; }
inline int Area(const PixelRect& r) { return Empty(r) ? 0 : (r.x1 - r.x0) * (r.y1 - r.y0); }
inline PixelRect Expand(const PixelRect& r, int margin) { return {r.x0 - margin, r.y0 - margin, r.x1 + margin, r.y1 + margin}; }
inline PixelRect Clip(const PixelRect& r, int width, int height)
{
    return {std::clamp(r.x0, 0, width), std::clamp(r.y0, 0, height), std::clamp(r.x1, 0, width), std::clamp(r.y1, 0, height)};
}
inline PixelRect Union(const PixelRect& a, const PixelRect& b)
{
    if (Empty(a)) return b;
    if (Empty(b)) return a;
    return {std::min(a.x0, b.x0), std::min(a.y0, b.y0), std::max(a.x1, b.x1), std::max(a.y1, b.y1)};
}
inline bool Overlaps(const PixelRect& a, const PixelRect& b)
{
    return !Empty(a) && !Empty(b) && a.x0 < b.x1 && b.x0 < a.x1 && a.y0 < b.y1 && b.y0 < a.y1;
}

// 重なる矩形を統合し、それでも maxCount を超えるときは、統合による面積の増加が最小の組から順に統合する。
// 出力の数は maxCount 以下（フィルタの draw call 数の上限になる）。すべての入力はどれかの出力に含まれる。
inline std::vector<PixelRect> MergeRects(std::vector<PixelRect> rects, std::size_t maxCount)
{
    maxCount = std::max<std::size_t>(maxCount, 1);
    rects.erase(std::remove_if(rects.begin(), rects.end(), [](const PixelRect& r) { return Empty(r); }), rects.end());
    bool merged = true;
    while (merged) {
        merged = false;
        for (std::size_t i = 0; i < rects.size() && !merged; ++i)
            for (std::size_t j = i + 1; j < rects.size() && !merged; ++j)
                if (Overlaps(rects[i], rects[j])) {
                    rects[i] = Union(rects[i], rects[j]);
                    rects.erase(rects.begin() + static_cast<std::ptrdiff_t>(j));
                    merged = true;
                }
    }
    while (rects.size() > maxCount) {
        std::size_t bestI = 0, bestJ = 1;
        long long bestGrowth = -1;
        for (std::size_t i = 0; i < rects.size(); ++i)
            for (std::size_t j = i + 1; j < rects.size(); ++j) {
                const long long growth = static_cast<long long>(Area(Union(rects[i], rects[j]))) - Area(rects[i]) - Area(rects[j]);
                if (bestGrowth < 0 || growth < bestGrowth) { bestGrowth = growth; bestI = i; bestJ = j; }
            }
        rects[bestI] = Union(rects[bestI], rects[bestJ]);
        rects.erase(rects.begin() + static_cast<std::ptrdiff_t>(bestJ));
        // 統合で新たに重なったものは続けて統合する（ループの先頭で maxCount を再評価）。
        for (bool again = true; again;) {
            again = false;
            for (std::size_t i = 0; i < rects.size() && !again; ++i)
                for (std::size_t j = i + 1; j < rects.size() && !again; ++j)
                    if (Overlaps(rects[i], rects[j])) {
                        rects[i] = Union(rects[i], rects[j]);
                        rects.erase(rects.begin() + static_cast<std::ptrdiff_t>(j));
                        again = true;
                    }
        }
    }
    return rects;
}

// フィルタの scissor 矩形を作る: 余白で広げ、画面に切り詰め、空を除き、maxRects 個以下に統合する。
inline std::vector<PixelRect> PlanFilterRects(const std::vector<PixelRect>& targets, int margin, int width, int height, std::size_t maxRects)
{
    std::vector<PixelRect> rects;
    rects.reserve(targets.size());
    for (const auto& t : targets) {
        const PixelRect r = Clip(Expand(t, margin), width, height);
        if (!Empty(r)) rects.push_back(r);
    }
    return MergeRects(std::move(rects), maxRects);
}

// 球（中心 cx,cy,cz・半径 r）を囲む立方体の 8 隅を、行列 m（raylib の配置 m0..m15。x' = m0*x + m4*y + m8*z + m12。
// 使う行列は MatrixMultiply(modelview, projection)）で投影し、画面矩形（GL 座標）を返す。
// 8 隅のどれかがカメラの後ろ・近平面をまたぐ（w が小さい）ときは false（呼び出し側は全画面にする）。
inline bool ProjectSphereRect(const float* m, float cx, float cy, float cz, float r, int width, int height, PixelRect& out)
{
    float minX = 1e30f, minY = 1e30f, maxX = -1e30f, maxY = -1e30f;
    for (int corner = 0; corner < 8; ++corner) {
        const float x = cx + ((corner & 1) ? r : -r), y = cy + ((corner & 2) ? r : -r), z = cz + ((corner & 4) ? r : -r);
        const float w = m[3] * x + m[7] * y + m[11] * z + m[15];
        if (w <= 1e-4f) return false;
        const float ndcX = (m[0] * x + m[4] * y + m[8] * z + m[12]) / w;
        const float ndcY = (m[1] * x + m[5] * y + m[9] * z + m[13]) / w;
        const float px = (ndcX + 1.0f) * 0.5f * static_cast<float>(width), py = (ndcY + 1.0f) * 0.5f * static_cast<float>(height);
        minX = std::min(minX, px); maxX = std::max(maxX, px);
        minY = std::min(minY, py); maxY = std::max(maxY, py);
    }
    out = {static_cast<int>(std::floor(minX)), static_cast<int>(std::floor(minY)),
           static_cast<int>(std::ceil(maxX)), static_cast<int>(std::ceil(maxY))};
    return true;
}

} // namespace outline
