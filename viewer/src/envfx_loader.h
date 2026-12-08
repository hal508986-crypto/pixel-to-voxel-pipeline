#pragma once

#include "glb_vfx_player.h"

#include <array>
#include <cmath>
#include <iostream>

namespace envfx {

enum class EnvFxMaterialClass { Static = 0, EmissiveOre = 1, EmissiveCrystal = 2 };

struct EnvFxMaterialParams {
    std::array<float, 4> p0{0.4f, 0.65f, 0.2f, 0.25f};  // 発光、周波数、振幅、鏡面
    std::array<float, 4> p1{4.0f, 0.9f, 24.0f, 0.0f};   // 階調数、輝度上限、量子化、予備
    std::array<float, 3> tint{1.0f, 1.0f, 1.0f};
};

struct Surface {
    EnvFxMaterialClass kind = EnvFxMaterialClass::Static;
    EnvFxMaterialParams params;
};

using glb_vfx::JsonParser;
using glb_vfx::JsonVal;
using Path = std::filesystem::path;

inline bool Index(const JsonVal* number, size_t limit, size_t& value) {
    if (!number || !number->IsNumber() || number->num < 0 ||
        number->num >= static_cast<double>(limit) || std::floor(number->num) != number->num) return false;
    value = static_cast<size_t>(number->num);
    return true;
}

inline bool ReadJson(std::istream& in, size_t bytes, JsonVal& root) {
    std::string json(bytes, '\0');
    return in.read(json.data(), json.size()) && JsonParser(json.data(), json.size()).Parse(root);
}

inline bool ReadGlbJson(const Path& path, JsonVal& root) {
    std::ifstream file(path, std::ios::binary | std::ios::ate);
    const auto bytes = file.tellg();
    if (bytes < 20) return false;
    file.seekg(0);
    std::array<uint32_t, 5> header{};
    if (!file.read(reinterpret_cast<char*>(header.data()), sizeof(header))) return false;
    // GLB 2.0 の先頭 JSON チャンクだけを読む。raylib と同じリトルエンディアン環境。
    return header[0] == 0x46546C67 && header[1] == 2 && header[2] == bytes &&
           header[4] == 0x4E4F534A && header[3] % 4 == 0 && header[3] <= bytes - std::streamoff{20} &&
           header[3] <= 16 * 1024 * 1024 && ReadJson(file, header[3], root);
}

inline bool ReadParams(const JsonVal& json, EnvFxMaterialParams& params) {
    if (!json.IsObject()) return false;
    struct Param { const char* name; double min, max; float& dest; };
    const Param fields[] = {
        {"emissive_intensity", 0, 2, params.p0[0]}, {"pulse_speed_hz", 0, 4, params.p0[1]},
        {"pulse_amp", 0, 0.5, params.p0[2]}, {"specular_strength", 0, 1, params.p0[3]},
        {"specular_steps", 2, 6, params.p1[0]}, {"max_luminance", 0.5, 1.0, params.p1[1]},
        {"world_quantize_vox", 1, 64, params.p1[2]},
    };
    const auto read = [](const JsonVal& value, double min, double max, float& dest) {
        if (!value.IsNumber() || !std::isfinite(value.num) || value.num < min || value.num > max) return false;
        dest = static_cast<float>(value.num);
        return true;
    };
    for (const auto& [key, value] : json.obj) {
        if (key == "tint") {
            if (!value.IsArray() || value.arr.size() != params.tint.size()) return false;
            for (size_t i = 0; i < params.tint.size(); ++i)
                if (!read(value.arr[i], 0, 1.5, params.tint[i])) return false;
            continue;
        }
        const auto field = std::find_if(std::begin(fields), std::end(fields),
            [&](const Param& p) { return key == p.name; });
        if (field == std::end(fields) || !read(value, field->min, field->max, field->dest)) return false;
    }
    return true;
}

inline bool BindSurfaces(const JsonVal& glb, const JsonVal& bindings, const std::string& material,
                         const EnvFxMaterialParams& params, std::vector<Surface>& dest) {
    const auto* meshes = glb.Get("meshes");
    const auto* nodes = glb.Get("nodes");
    if (!meshes || !meshes->IsArray() || !nodes || !nodes->IsArray()) return false;
    struct Primitive { Surface surface; bool triangle; bool bound = false; bool used = false; };
    std::vector<std::vector<Primitive>> layout(meshes->arr.size());
    for (size_t m = 0; m < layout.size(); ++m) {
        const auto* primitives = meshes->arr[m].Get("primitives");
        if (!primitives || !primitives->IsArray()) return false;
        for (const auto& primitive : primitives->arr) {
            if (!primitive.IsObject()) return false;
            const auto* mode = primitive.Get("mode");
            layout[m].push_back({{}, !mode || (mode->IsNumber() && mode->num == 4)});
        }
    }
    bool hasEmission = false;
    for (const auto& binding : bindings.arr) {
        size_t m, p;
        if (binding.obj.size() != 3 || !Index(binding.Get("mesh"), layout.size(), m) ||
            !Index(binding.Get("primitive"), layout[m].size(), p)) return false;
        auto& primitive = layout[m][p];
        if (!primitive.triangle || primitive.bound) return false;
        primitive.bound = true;
        const std::string semantic = binding.GetString("semantic");
        if (semantic == "solid_rock") continue;
        if (material == "static" || semantic != material) return false;
        primitive.surface.kind = semantic == "emissive_ore" ? EnvFxMaterialClass::EmissiveOre : EnvFxMaterialClass::EmissiveCrystal;
        primitive.surface.params = params;
        hasEmission = true;
    }
    if (material != "static" && !hasEmission) return false;

    // raylib 5.5 は全ノードを配列順にたどり、各ノードの三角形プリミティブを順に展開する。
    // 同一 glTF メッシュを参照する複数ノードには同じ分類を割り当てる。
    size_t flat = 0;
    for (const auto& node : nodes->arr) {
        const auto* mesh = node.Get("mesh");
        if (!mesh) continue;
        size_t m;
        if (!Index(mesh, layout.size(), m)) return false;
        for (auto& primitive : layout[m]) {
            if (!primitive.triangle) continue;
            if (flat == dest.size()) return false;
            dest[flat++] = primitive.surface;
            primitive.used = true;
        }
    }
    for (const auto& mesh : layout)
        for (const auto& primitive : mesh)
            if (primitive.bound && !primitive.used) return false;
    return flat == dest.size();
}

// 空配列は全プリミティブが静的であることを表す。
inline std::vector<Surface> LoadSurfaces(const Path& glb, const Path& root, int rayMeshCount) {
    auto name = glb.stem();
    name += ".envfx.json";
    Path sidecar = glb.parent_path() / name;
    std::error_code ec;
    const auto warn = [&](const char* reason) {
        std::cerr << "[ENVFX WARNING] " << sidecar.string() << ": " << reason << "; using static material\n";
        return std::vector<Surface>{};
    };
    if (!std::filesystem::exists(sidecar, ec) && !ec) {
        sidecar = root / "configs" / "envfx" / name;
        if (!std::filesystem::exists(sidecar, ec) && !ec) return {};
    }
    std::ifstream file(sidecar, std::ios::binary | std::ios::ate);
    if (!file) return warn("sidecar unreadable");
    const auto length = file.tellg();
    JsonVal json;
    if (length <= 0 || length > 256 * 1024 || !file.seekg(0) ||
        !ReadJson(file, static_cast<size_t>(length), json) || !json.IsObject()) return warn("invalid JSON");
    const auto* version = json.Get("schema_version");
    if (!version || !version->IsNumber() || version->num != 1.0) return warn("unsupported schema_version");
    const auto material = json.GetString("material_class");
    if (material != "static" && material != "emissive_ore" && material != "emissive_crystal")
        return warn("unknown material_class");
    const auto* density = json.Get("voxel_density");
    const auto* bindings = json.Get("surface_bindings");
    const auto* parameters = json.Get("parameters");
    const auto objectArray = [](const JsonVal* value) {
        return value && value->IsArray() && std::all_of(value->arr.begin(), value->arr.end(),
            [](const JsonVal& entry) { return entry.IsObject(); });
    };
    if (json.obj.size() != 8 || json.GetString("asset_id").empty() ||
        !density || !density->IsNumber() || !std::isfinite(density->num) || density->num <= 0 ||
        !objectArray(bindings) || !objectArray(json.Get("anchors")) || !objectArray(json.Get("events")))
        return warn("invalid sidecar fields");
    EnvFxMaterialParams params;
    if (!parameters || !ReadParams(*parameters, params)) return warn("invalid material parameters");

    JsonVal glbJson;
    std::vector<Surface> surfaces(static_cast<size_t>(rayMeshCount));
    if (!ReadGlbJson(glb, glbJson) || !BindSurfaces(glbJson, *bindings, material, params, surfaces))
        return warn("surface bindings do not match GLB primitives");
    return surfaces;
}

}  // namespace envfx
