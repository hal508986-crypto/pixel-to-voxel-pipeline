// Python GLBとの正規化メッシュ比較用にC++メッシュの頂点・三角形・BBoxを書き出す。
#include "asset_registry.hpp"
#include "character_composer.hpp"

#include <array>
#include <cstring>
#include <fstream>
#include <iostream>
#include <string>
#include <vector>

static void write_u32(std::ofstream& out, uint32_t value) {
    const uint8_t bytes[4] = {static_cast<uint8_t>(value), static_cast<uint8_t>(value >> 8),
                              static_cast<uint8_t>(value >> 16), static_cast<uint8_t>(value >> 24)};
    out.write(reinterpret_cast<const char*>(bytes), sizeof(bytes));
}

int main(int argc, char** argv) {
    if (argc < 3) {
        std::cerr << "usage: dump_preset_meshes <p3_project_root> <output.bin>\n";
        return 2;
    }
    const std::string root = argv[1];
    std::ofstream out(argv[2], std::ios::binary | std::ios::trunc);
    if (!out) return 3;
    static_assert(sizeof(vx::Vertex) == 36, "P3 Vertex binary dump format changed");
    const char magic[8] = {'P', '3', 'M', 'E', 'S', 'H', '1', '\0'};
    out.write(magic, sizeof(magic));
    const std::array<std::string, 6> presets = {"preset_adventurer", "preset_artisan", "preset_knight",
                                                "preset_merchant", "preset_scout", "preset_villager"};
    write_u32(out, static_cast<uint32_t>(presets.size()));
    vx::AssetRegistry registry;
    registry.load_from_project(root);
    for (const auto& name : presets) {
        const vx::JsonValue preset = vx::load_json_file(root + "/presets/" + name + ".json");
        std::vector<std::string> part_ids;
        for (const auto& pair : preset.at("parts").obj) {
            if (!pair.second.is_null()) part_ids.push_back(pair.second.as_str());
        }
        const vx::ComposedVoxelState composed = vx::CharacterComposer::compose_voxels(registry, part_ids);
        const vx::CharacterMesh mesh = vx::CharacterComposer::build_mesh(registry, composed, 0, vx::LodStrategy::None_LOD0);
        char fixed_name[32]{};
        std::memcpy(fixed_name, name.data(), std::min(name.size(), sizeof(fixed_name) - 1));
        out.write(fixed_name, sizeof(fixed_name));
        write_u32(out, static_cast<uint32_t>(mesh.vertices.size()));
        write_u32(out, static_cast<uint32_t>(mesh.indices.size()));
        for (float value : mesh.bbox_min) out.write(reinterpret_cast<const char*>(&value), sizeof(value));
        for (float value : mesh.bbox_max) out.write(reinterpret_cast<const char*>(&value), sizeof(value));
        out.write(reinterpret_cast<const char*>(mesh.vertices.data()),
                  static_cast<std::streamsize>(mesh.vertices.size() * sizeof(vx::Vertex)));
        for (uint32_t index : mesh.indices) write_u32(out, index);
        std::cout << name << ": " << mesh.vertices.size() << " vertices / " << mesh.indices.size() / 3 << " triangles\n";
    }
    return out.good() ? 0 : 4;
}
