#include "envfx_loader.h"
#include <cmath>

int main(int argc, char** argv) {
    if (argc == 3) {
        const auto result = envfx::LoadAssetSidecar(argv[1], argv[2], 2, true, "grass");
        return result.surfaces.size() == 2 && result.surfaces[0].kind == envfx::EnvFxMaterialClass::Grass &&
               result.surfaces[0].grass.count == 2 ? 0 : 1;
    }
    if (argc != 2) return 2;
    std::ifstream file(argv[1], std::ios::binary | std::ios::ate);
    auto length = file.tellg();
    envfx::JsonVal data, glb;
    if (!file.seekg(0) || !envfx::ReadJson(file, static_cast<size_t>(length), data)) return 2;
    const std::string layout = R"({"meshes":[{"primitives":[{},{}]}],"nodes":[{"mesh":0}]})";
    envfx::JsonParser parser(layout.data(), layout.size());
    if (!parser.Parse(glb)) return 2;
    envfx::AssetSidecar result;
    if (envfx::ParseSidecar(data, glb, 2, result)) return 1;
    const auto& surface = result.surfaces[0];
    if (surface.kind != envfx::EnvFxMaterialClass::Grass || surface.grass.count != 2 ||
        std::abs(surface.grass.palette[0].x - 3.0f / 255) > 1e-6f ||
        std::abs(surface.grass.palette[1].y - 1.0f) > 1e-6f ||
        result.surfaces[1].kind != envfx::EnvFxMaterialClass::Static) return 3;
    return 0;
}
