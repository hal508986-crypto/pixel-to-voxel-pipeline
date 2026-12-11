// GLB比較用にC++ランタイムのFKスキン行列を全キーとサブフレームで出力する。
#include "animation_system.hpp"
#include "asset_registry.hpp"

#include <algorithm>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <set>
#include <string>

int main(int argc, char** argv) {
    if (argc < 3) {
        std::cerr << "usage: dump_animation_fk_samples <p3_project_root> <output.csv>\n";
        return 2;
    }
    const std::string root = argv[1];
    const std::string output_path = argv[2];
    vx::AssetRegistry registry;
    registry.load_from_project(root);
    std::ofstream out(output_path, std::ios::binary | std::ios::trunc);
    if (!out) {
        std::cerr << "cannot create sample CSV: " << output_path << '\n';
        return 3;
    }
    out << "clip,time_sec,bone_id";
    for (int i = 0; i < 16; ++i) out << ",m" << i;
    out << '\n' << std::setprecision(9);

    for (size_t ci = 0; ci < registry.animations.clips.size(); ++ci) {
        const auto& clip = registry.animations.clips[ci];
        std::set<float> samples{0.0f, clip.duration};
        for (const auto& channel : clip.channels) {
            for (float time : channel.times) samples.insert(time);
            for (size_t i = 0; i + 1 < channel.times.size(); ++i) {
                samples.insert((channel.times[i] + channel.times[i + 1]) * 0.5f);
            }
        }
        for (float time : samples) {
            vx::BoneMatrices16 matrices{};
            vx::evaluate_fk_skin_matrices(registry.skeleton, registry.animations,
                                          static_cast<int>(ci), time, matrices);
            for (int bone = 0; bone < vx::NUM_BONES; ++bone) {
                out << clip.name << ',' << time << ',' << bone;
                for (float value : matrices[bone].m) out << ',' << value;
                out << '\n';
            }
        }
    }
    std::cout << "Wrote FK sample matrices for " << registry.animations.clips.size() << " clips to " << output_path << '\n';
    return 0;
}
