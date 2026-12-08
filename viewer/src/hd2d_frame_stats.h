#pragma once

// P4-S05 ベンチマークのフレーム時間統計（GL に依存しない純粋関数）。
#include <algorithm>
#include <cmath>
#include <numeric>
#include <vector>

namespace hd2d {

struct FrameStats {
    double avg = 0, p50 = 0, p95 = 0, p99 = 0, max = 0, low1Fps = 0;
};

// 最近傍順位法の百分位（p は 0〜100）。
inline double percentile(std::vector<double> sorted, double p) {
    if (sorted.empty()) return 0;
    std::sort(sorted.begin(), sorted.end());
    const double rank = std::ceil(p / 100.0 * static_cast<double>(sorted.size()));
    const size_t index = static_cast<size_t>(std::clamp(rank, 1.0, static_cast<double>(sorted.size()))) - 1;
    return sorted[index];
}

// 1% low fps は「遅い順に上位 1%（最低 1 フレーム）の平均フレーム時間」の逆数。
inline FrameStats summarize(const std::vector<double> &ms) {
    FrameStats stats;
    if (ms.empty()) return stats;
    std::vector<double> sorted = ms;
    std::sort(sorted.begin(), sorted.end());
    stats.avg = std::accumulate(sorted.begin(), sorted.end(), 0.0) / static_cast<double>(sorted.size());
    stats.p50 = percentile(sorted, 50);
    stats.p95 = percentile(sorted, 95);
    stats.p99 = percentile(sorted, 99);
    stats.max = sorted.back();
    const size_t worst = std::max<size_t>(1, static_cast<size_t>(std::ceil(sorted.size() * 0.01)));
    const double slow = std::accumulate(sorted.end() - static_cast<std::ptrdiff_t>(worst), sorted.end(), 0.0) /
                        static_cast<double>(worst);
    stats.low1Fps = slow > 0 ? 1000.0 / slow : 0;
    return stats;
}

} // namespace hd2d
