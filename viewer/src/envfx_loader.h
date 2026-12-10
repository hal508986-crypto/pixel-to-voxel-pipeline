#pragma once

#include "glb_vfx_player.h"

#include <array>
#include <cmath>
#include <cstring>
#include <iostream>
#include <limits>
#include <unordered_set>

namespace envfx {

enum class EnvFxMaterialClass { Static = 0, EmissiveOre = 1, EmissiveCrystal = 2, Magma = 3, Water = 4, Waterfall = 5, Foliage = 6, Grass = 7 };

struct GrassParams {
    std::array<Vector3, 6> palette{};
    size_t count = 0;
};

struct FoliageParams {
    std::array<float, 4> fix{};
    std::array<float, 4> shape{};
    Vector3 crown{};
    std::array<Vector3, 6> pivots{};
    size_t count = 0;
};

enum class WaterShape { Straight, Corner, Junction, Cross, End, Waterfall, Lake, LakeShore, LakeInner, JunctionEast };

struct WaterParams {
    WaterShape shape = WaterShape::Straight;
    float speed = 0.15f, foamWidth = 0.08f, sign = 1.0f;
};

struct EnvFxMaterialParams {
    std::array<float, 4> p0{0.4f, 0.65f, 0.2f, 0.25f};  // 発光、周波数、振幅、鏡面
    std::array<float, 4> p1{4.0f, 0.9f, 24.0f, 0.0f};   // 階調数、輝度上限、量子化、品質
    std::array<float, 4> p2{0.22f, 0.60f, 1.37f, 0.14f}; // 流速、地殻率、セル密度、割れ目幅
    std::array<float, 4> p3{1.0f, 0.0f, 8.0f, 0.0f};    // 流向 XZ、時刻量子化 Hz、予備
    std::array<float, 3> tint{1.0f, 1.0f, 1.0f};
};

struct Surface {
    EnvFxMaterialClass kind = EnvFxMaterialClass::Static;
    EnvFxMaterialParams params;
    WaterParams water;
    FoliageParams foliage;
    GrassParams grass;
    bool flatHorizontal = false; // ロード後にメッシュの頂点と法線から判定する。
};

inline bool IsWater(EnvFxMaterialClass kind) {
    return kind == EnvFxMaterialClass::Water || kind == EnvFxMaterialClass::Waterfall;
}

using glb_vfx::JsonParser;
using glb_vfx::JsonVal;
using Path = std::filesystem::path;

enum class ChestState { Closed, Opening, Opened, Closing };
enum class EventKind { Glow, Burst, Light, Spray };
inline constexpr std::array<const char*, 4> StateNames{"Closed", "Opening", "Opened", "Closing"};
inline constexpr std::array<const char*, 4> ClipNames{"Closed", "Open", "Opened", "Close"};
inline constexpr std::array<double, 4> ClipDurations{0.8, 0.8, 1.6, 0.56};

struct Anchor {
    std::string name, bone;
    Vector3 position{};
    bool boneLocal = false;
};

struct Event {
    std::string id, clip;
    ChestState state{};
    EventKind kind{};
    size_t anchor = 0;
    double time = 0, period = 0;
    float duration = 0.5f, life = 0.8f, intensity = 1, radius = 0.03f;
    float speed = 1, spread = 0.7f, gravity = -1.4f;
    Vector3 color{1, 1, 1};
    size_t count = 0;
    uint32_t seedSalt = 0;
    bool loop = false;
};

struct AssetSidecar {
    std::vector<Surface> surfaces;
    std::vector<Anchor> anchors;
    std::vector<Event> events;
};

inline bool Finite(double value) {
    // MSVC の /fp:fast でも IEEE 754 の非有限値を確実に検出する。
    uint64_t bits;
    std::memcpy(&bits, &value, sizeof(bits));
    return (bits & 0x7ff0000000000000ULL) != 0x7ff0000000000000ULL;
}

inline bool Index(const JsonVal* number, size_t limit, size_t& value) {
    if (!number || !number->IsNumber() || !Finite(number->num) || number->num < 0 ||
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
        {"flow_speed", 0, 2, params.p2[0]}, {"crust_ratio", 0, 1, params.p2[1]},
        {"voronoi_scale", 0.5, 4, params.p2[2]}, {"edge_width", 0.02, 0.4, params.p2[3]},
        {"time_quantize_hz", 1, 30, params.p3[2]},
    };
    const auto read = [](const JsonVal& value, double min, double max, float& dest) {
        if (!value.IsNumber() || !Finite(value.num) || value.num < min || value.num > max) return false;
        dest = static_cast<float>(value.num);
        return true;
    };
    for (const auto& [key, value] : json.obj) {
        if (key == "flow_dir") {
            if (!value.IsArray() || value.arr.size() != 2 ||
                !read(value.arr[0], -1, 1, params.p3[0]) ||
                !read(value.arr[1], -1, 1, params.p3[1])) return false;
            const double x = value.arr[0].num, z = value.arr[1].num;
            const double magnitude = std::max(std::abs(x), std::abs(z));
            if (magnitude == 0.0) return false;
            // 正規化前に float へ落とすと極小の方向がゼロになる。
            if (magnitude < std::numeric_limits<float>::min()) {
                params.p3[0] = static_cast<float>(x / magnitude);
                params.p3[1] = static_cast<float>(z / magnitude);
            }
            continue;
        }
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

inline bool ReadWaterParams(const JsonVal& json, WaterParams& params) {
    if (!json.IsObject()) return false;
    constexpr std::array<const char*, 10> names{"river_straight", "river_corner", "river_t_junction",
        "river_cross", "river_end", "river_waterfall", "lake_water_deep", "lake_water_shore_straight",
        "lake_water_shore_inner", "river_t_merge_east"};
    const auto shape = json.GetString("water_shape");
    const auto found = std::find(names.begin(), names.end(), shape);
    if (found == names.end()) return false;
    params.shape = static_cast<WaterShape>(found - names.begin());
    for (const auto& [key, value] : json.obj) {
        if (key == "water_shape") continue;
        if (!value.IsNumber() || !Finite(value.num)) return false;
        const double v = value.num;
        if (key == "flow_speed_mps" && v >= 0 && v <= 2) params.speed = float(v);
        else if (key == "shore_foam_width_m" && v >= 0 && v <= 0.25) params.foamWidth = float(v);
        else if (key == "flow_sign" && (v == -1 || v == 1)) params.sign = float(v);
        else if (key != "wave_amp_m" || v != 0) return false;
    }
    return params.shape != WaterShape::Waterfall || params.sign == 1;
}

inline bool BindSurfaces(const JsonVal& glb, const JsonVal& bindings, const std::string& material,
                         const EnvFxMaterialParams& params, const WaterParams& water, const FoliageParams& foliage,
                         const GrassParams& grass,
                         std::vector<Surface>& dest) {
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
    const bool isWater = material == "water";
    const bool waterfall = isWater && water.shape == WaterShape::Waterfall;
    const std::string effect = isWater ? "water_surface" : material == "magma" ? "magma_surface" : material;
    bool hasEffect = false, hasCurtain = false;
    for (const auto& binding : bindings.arr) {
        size_t m, p;
        if (binding.obj.size() != 3 || !Index(binding.Get("mesh"), layout.size(), m) ||
            !Index(binding.Get("primitive"), layout[m].size(), p)) return false;
        auto& primitive = layout[m][p];
        if (!primitive.triangle || primitive.bound) return false;
        primitive.bound = true;
        const std::string semantic = binding.GetString("semantic");
        if (semantic == (isWater ? "solid_bank" : "solid_rock")) continue;
        if (waterfall && semantic == "waterfall_surface") {
            primitive.surface.kind = EnvFxMaterialClass::Waterfall;
            primitive.surface.water = water;
            hasCurtain = true;
            continue;
        }
        if (material == "static" || semantic != effect) return false;
        if (semantic == "magma_surface") primitive.surface.kind = EnvFxMaterialClass::Magma;
        else if (semantic == "emissive_ore") primitive.surface.kind = EnvFxMaterialClass::EmissiveOre;
        else if (isWater) primitive.surface.kind = EnvFxMaterialClass::Water;
        else if (material == "foliage") {
            primitive.surface.kind = EnvFxMaterialClass::Foliage;
            primitive.surface.foliage = foliage;
        }
        else if (semantic == "emissive_crystal") primitive.surface.kind = EnvFxMaterialClass::EmissiveCrystal;
        else if (semantic == "grass") {
            primitive.surface.kind = EnvFxMaterialClass::Grass;
            primitive.surface.grass = grass;
        } else return false;
        primitive.surface.params = params;
        primitive.surface.water = water;
        hasEffect = true;
    }
    if (material != "static" && !hasEffect) return false;
    if (waterfall && !hasCurtain) return false;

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

inline bool ReadVector(const JsonVal* value, Vector3& out) {
    if (!value || !value->IsArray() || value->arr.size() != 3) return false;
    for (const auto& axis : value->arr)
        if (!axis.IsNumber() || !Finite(axis.num) || std::abs(axis.num) > std::numeric_limits<float>::max())
            return false;
    out = {float(value->arr[0].num), float(value->arr[1].num), float(value->arr[2].num)};
    return true;
}

inline bool ReadGrassParams(const JsonVal& parameters, GrassParams& out) {
    if (!parameters.IsObject() || parameters.obj.size() != 1) return false;
    const auto* grass = parameters.Get("grass");
    if (!grass || !grass->IsObject() || grass->obj.size() != 1) return false;
    const auto* palette = grass->Get("palette");
    if (!palette || !palette->IsArray() || palette->arr.size() < 2 || palette->arr.size() > 6) return false;
    out.count = palette->arr.size();
    for (size_t i = 0; i < out.count; ++i) {
        const auto& color = palette->arr[i];
        if (!color.IsArray() || color.arr.size() != 3) return false;
        for (const auto& component : color.arr)
            if (!component.IsNumber() || !Finite(component.num) || component.num < 0 || component.num > 255 ||
                std::floor(component.num) != component.num) return false;
        for (size_t j = 0; j < i; ++j)
            if (color.arr[0].num == palette->arr[j].arr[0].num &&
                color.arr[1].num == palette->arr[j].arr[1].num &&
                color.arr[2].num == palette->arr[j].arr[2].num) return false;
        out.palette[i] = {float(color.arr[0].num / 255.0), float(color.arr[1].num / 255.0),
                          float(color.arr[2].num / 255.0)};
    }
    return true;
}

inline bool ReadFoliageParams(const JsonVal& parameters, double density, FoliageParams& out) {
    const auto* value = parameters.Get("foliage");
    if (parameters.obj.size() != 1 || !value || !value->IsObject() || value->obj.size() != 9) return false;
    const auto read = [&](const char* key, double low, double high, float& field) {
        const auto* number = value->Get(key);
        if (!number || !number->IsNumber() || !Finite(number->num) || number->num < low || number->num > high)
            return false;
        field = float(number->num);
        return true;
    };
    const auto fixed = value->GetString("fixed_edge");
    if (fixed != "ground" && fixed != "top") return false;
    out.fix[2] = fixed == "ground" ? 1.0f : -1.0f;
    if (!read("fixed_y", -16, 16, out.fix[0]) || !read("release_m", 0.04, 4, out.fix[1]) ||
        !read("max_angle_deg", 0, 12, out.fix[3]) || !read("stiffness", 0, 1, out.shape[0]) ||
        !read("max_sway_m", 0.01, 0.6, out.shape[1])) return false;
    out.fix[3] *= DEG2RAD;
    size_t seed = 0;
    if (!Index(value->Get("seed"), 65536, seed) || density > 64) return false;
    out.shape[2] = float(seed);
    out.shape[3] = float(density);
    const auto pivot = [](const JsonVal* vector, Vector3& p) {
        return ReadVector(vector, p) && std::abs(p.x) <= 16 && std::abs(p.y) <= 16 && std::abs(p.z) <= 16;
    };
    if (!pivot(value->Get("crown_pivot"), out.crown)) return false;
    const auto* clusters = value->Get("clusters");
    if (!clusters || !clusters->IsArray() || clusters->arr.empty() || clusters->arr.size() > out.pivots.size())
        return false;
    out.count = clusters->arr.size();
    for (size_t i = 0; i < out.count; ++i)
        if (!pivot(&clusters->arr[i], out.pivots[i])) return false;
    return true;
}

inline std::unordered_set<std::string> JointNames(const JsonVal& glb) {
    std::unordered_set<std::string> result;
    const auto* skins = glb.Get("skins");
    const auto* nodes = glb.Get("nodes");
    if (!skins || !skins->IsArray() || !nodes || !nodes->IsArray()) return result;
    for (const auto& skin : skins->arr) {
        const auto* joints = skin.Get("joints");
        if (!joints || !joints->IsArray()) continue;
        for (const auto& joint : joints->arr) {
            size_t index;
            if (Index(&joint, nodes->arr.size(), index))
                result.insert(nodes->arr[index].GetString("name"));
        }
    }
    return result;
}

inline double ClipDuration(const JsonVal& glb, const std::string& name) {
    const auto* clips = glb.Get("animations");
    const auto* accessors = glb.Get("accessors");
    if (!clips || !clips->IsArray() || !accessors || !accessors->IsArray()) return 0;
    for (const auto& clip : clips->arr) {
        if (clip.GetString("name") != name) continue;
        const auto* samplers = clip.Get("samplers");
        if (!samplers || !samplers->IsArray()) return 0;
        double duration = 0;
        for (const auto& sampler : samplers->arr) {
            size_t index;
            if (!Index(sampler.Get("input"), accessors->arr.size(), index)) return 0;
            const auto* max = accessors->arr[index].Get("max");
            if (!max || !max->IsArray() || max->arr.size() != 1 ||
                !max->arr[0].IsNumber() || !Finite(max->arr[0].num)) return 0;
            duration = std::max(duration, max->arr[0].num);
        }
        return duration;
    }
    return 0;
}

inline bool ReadAnchors(const JsonVal& data, const JsonVal& glb, std::vector<Anchor>& anchors) {
    const auto joints = JointNames(glb);
    std::unordered_set<std::string> names;
    for (const auto& entry : data.arr) {
        Anchor anchor;
        anchor.name = entry.GetString("name");
        if (anchor.name.empty() || !names.insert(anchor.name).second ||
            !ReadVector(entry.Get("position"), anchor.position)) return false;
        if (const auto* bone = entry.Get("bone")) {
            if (!bone->IsString() || bone->str.empty() || !joints.count(bone->str)) return false;
            anchor.bone = bone->str;
        }
        anchor.boneLocal = !anchor.bone.empty();
        if (const auto* space = entry.Get("space")) {
            if (!space->IsString() || (space->str != "asset_local" && space->str != "bone_local")) return false;
            anchor.boneLocal = space->str == "bone_local";
        }
        if (entry.obj.size() != 2u + bool(entry.Get("bone")) + bool(entry.Get("space")) ||
            (anchor.boneLocal && anchor.bone.empty())) return false;
        anchors.push_back(std::move(anchor));
    }
    return true;
}

inline bool ReadEvents(const JsonVal& data, const JsonVal& glb, AssetSidecar& sidecar, bool waterfall) {
    static constexpr std::array<const char*, 4> kinds{"glow", "burst", "light", "spray"};
    std::unordered_set<std::string> ids;
    for (const auto& entry : data.arr) {
        Event ev;
        const auto name = entry.GetString("anchor");
        const auto anchor = std::find_if(sidecar.anchors.begin(), sidecar.anchors.end(),
            [&](const Anchor& a) { return name == a.name; });
        const auto* time = entry.Get("time");
        if (anchor == sidecar.anchors.end() || !time || !time->IsNumber() || !Finite(time->num) || time->num < 0)
            return false;
        if (entry.obj.size() == 2) continue; // E1 の時刻メタデータ
        ev.id = entry.GetString("id");
        const auto state = entry.GetString("state");
        const auto kind = entry.GetString("kind");
        const auto s = std::find(StateNames.begin(), StateNames.end(), state);
        const auto k = std::find(kinds.begin(), kinds.end(), kind);
        if (ev.id.empty() || !ids.insert(ev.id).second || k == kinds.end()) return false;
        ev.kind = static_cast<EventKind>(k - kinds.begin());
        ev.anchor = static_cast<size_t>(anchor - sidecar.anchors.begin());
        ev.time = time->num;
        const auto* clip = entry.Get("clip");
        const bool spray = ev.kind == EventKind::Spray;
        const auto* period = entry.Get("period");
        if (spray) {
            if (!waterfall || anchor->boneLocal || !anchor->bone.empty() || clip || entry.Get("state") ||
                !period || !period->IsNumber() || !Finite(period->num) || period->num <= 0) return false;
            ev.period = period->num;
        } else {
            if (s == StateNames.end() || period) return false;
            ev.state = static_cast<ChestState>(s - StateNames.begin());
            ev.clip = clip ? entry.GetString("clip") : ClipNames[static_cast<size_t>(ev.state)];
            ev.period = ClipDuration(glb, ev.clip);
            if (ev.clip.empty() || ev.period <= 0 || ev.time > ev.period) return false;
        }
        struct Field { const char* name; float& out; bool positive; bool signedValue = false; };
        const Field fields[] = {
            {"duration", ev.duration, true}, {"life", ev.life, true}, {"radius", ev.radius, true},
            {"intensity", ev.intensity, false}, {"speed", ev.speed, false},
            {"spread", ev.spread, false}, {"gravity", ev.gravity, false, true},
        };
        for (const auto& [key, value] : entry.obj) {
            if (key == "id" || key == "state" || key == "kind" || key == "anchor" ||
                key == "time" || key == "clip" || key == "period") continue;
            if (key == "color") {
                if (!ReadVector(&value, ev.color)) return false;
            } else if (key == "loop") {
                if (!value.IsBool()) return false;
                ev.loop = value.b;
            } else if (key == "count" || key == "seed_salt") {
                if (!value.IsNumber() || !Finite(value.num) || std::floor(value.num) != value.num) return false;
                if (key == "count") {
                    if (value.num < 0) return false;
                    ev.count = static_cast<size_t>(std::min(value.num, 1024.0));
                } else {
                    ev.seedSalt = static_cast<uint32_t>(static_cast<int64_t>(std::fmod(value.num, 4294967296.0)));
                }
            } else {
                const auto f = std::find_if(std::begin(fields), std::end(fields), [&](const Field& v) { return key == v.name; });
                if (f == std::end(fields) || !value.IsNumber() || !Finite(value.num) ||
                    std::abs(value.num) > std::numeric_limits<float>::max() ||
                    (!f->signedValue && value.num < 0) || (f->positive && static_cast<float>(value.num) <= 0)) return false;
                f->out = static_cast<float>(value.num);
            }
        }
        if (spray && (!ev.loop || ev.life > static_cast<float>(ev.period))) return false;
        sidecar.events.push_back(std::move(ev));
    }
    return true;
}

inline const char* ParseSidecar(const JsonVal& json, const JsonVal& glb, int rayMeshCount, AssetSidecar& out) {
    out = {};
    AssetSidecar candidate;
    const auto* version = json.Get("schema_version");
    if (!version || !version->IsNumber() || !Finite(version->num) || version->num != 1.0) return "unsupported schema_version";
    const auto material = json.GetString("material_class");
    if (material != "static" && material != "emissive_ore" && material != "emissive_crystal" &&
        material != "magma" && material != "water" && material != "foliage" && material != "grass")
        return "unknown material_class";
    const auto* density = json.Get("voxel_density");
    const auto* bindings = json.Get("surface_bindings");
    const auto* parameters = json.Get("parameters");
    const auto* anchors = json.Get("anchors");
    const auto* events = json.Get("events");
    const auto objectArray = [](const JsonVal* value) {
        return value && value->IsArray() && std::all_of(value->arr.begin(), value->arr.end(),
            [](const JsonVal& entry) { return entry.IsObject(); });
    };
    if (json.obj.size() != 8 || json.GetString("asset_id").empty() ||
        !density || !density->IsNumber() || !Finite(density->num) || density->num <= 0 ||
        !objectArray(bindings) || !objectArray(anchors) || !objectArray(events))
        return "invalid sidecar fields";
    EnvFxMaterialParams params;
    WaterParams water;
    FoliageParams foliage;
    GrassParams grass;
    if (!parameters || (material == "water"
        ? density->num != 24 || !ReadWaterParams(*parameters, water)
        : material == "foliage" ? !ReadFoliageParams(*parameters, density->num, foliage)
        : material == "grass" ? !ReadGrassParams(*parameters, grass)
        : !ReadParams(*parameters, params))) return "invalid material parameters";
    candidate.surfaces.resize(static_cast<size_t>(std::max(0, rayMeshCount)));
    if (!BindSurfaces(glb, *bindings, material, params, water, foliage, grass, candidate.surfaces))
        return "surface bindings do not match GLB primitives";
    if (!ReadAnchors(*anchors, glb, candidate.anchors) ||
        !ReadEvents(*events, glb, candidate, material == "water" && water.shape == WaterShape::Waterfall))
        return "anchor or event does not match the schema or GLB";
    out = std::move(candidate);
    return nullptr;
}

inline AssetSidecar LoadAssetSidecar(const Path& glb, const Path& root, int rayMeshCount, bool warnMissing = true,
                                    const std::string& assetId = {}) {
    if (assetId.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") !=
        std::string::npos) return {};
    auto name = assetId.empty() ? glb.stem() : Path(assetId);
    name += ".envfx.json";
    Path sidecar = glb.parent_path() / name;
    std::error_code ec;
    const auto warn = [&](const char* reason) {
        std::cerr << "[ENVFX WARNING] " << sidecar.string() << ": " << reason << "; using static material\n";
        return AssetSidecar{};
    };
    if (!std::filesystem::exists(sidecar, ec) && !ec) {
        sidecar = root / "configs" / "envfx" / name;
        if (!std::filesystem::exists(sidecar, ec) && !ec) return warnMissing ? warn("sidecar missing") : AssetSidecar{};
    }
    std::ifstream file(sidecar, std::ios::binary | std::ios::ate);
    if (!file) return warn("sidecar unreadable");
    const auto length = file.tellg();
    JsonVal json;
    if (length <= 0 || length > 256 * 1024 || !file.seekg(0) ||
        !ReadJson(file, static_cast<size_t>(length), json) || !json.IsObject()) return warn("invalid JSON");
    JsonVal glbJson;
    if (!ReadGlbJson(glb, glbJson)) return warn("invalid GLB JSON");
    AssetSidecar result;
    const auto material = json.GetString("material_class");
    if (!assetId.empty() && (json.GetString("asset_id") != assetId || (material != "water" && material != "foliage" && material != "grass")))
        return warn("incorrect environment asset variant");
    if (const auto* error = ParseSidecar(json, glbJson, rayMeshCount, result)) return warn(error);
    return result;
}

inline std::vector<Surface> LoadSurfaces(const Path& glb, const Path& root, int rayMeshCount) {
    return LoadAssetSidecar(glb, root, rayMeshCount, false).surfaces;
}

}  // namespace envfx
