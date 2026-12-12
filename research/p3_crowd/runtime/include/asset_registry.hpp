#pragma once
// AssetRegistry: loads vxbin_v1.0 (.vxbase, .vxskel, .vxanim, .vxpart) and palette thresholds.

#include "mini_json.hpp"
#include "vx_binary.hpp"
#include "vx_types.hpp"

#include <map>
#include <set>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace vx {

struct PaletteRampRule {
    uint8_t mat_id = 0;
    std::string category;
    std::array<uint8_t, 4> indices{0, 0, 0, 0};
    std::array<float, 3> thresholds{0.0f, 0.0f, 0.0f};
    bool flat = false;
    uint8_t flat_palette_index = 0;
};

class AssetRegistry {
public:
    std::string base_revision;
    std::string catalog_revision;
    std::string skeleton_revision;
    std::string animation_revision;
    std::string palette_revision;

    BaseBodyData base_body;
    SkeletonResource skeleton;
    AnimationResource animations;
    std::map<std::string, PartVoxelData> parts;
    std::map<std::string, std::set<std::string>> incompatible_map;
    std::vector<PaletteRampRule> ramp_rules;

    void load_from_project(const std::string& project_root) {
        std::string bin_dir = project_root + "/outputs/bin";
        {
            std::ifstream primary(bin_dir + "/runtime_manifest.json", std::ios::binary);
            if (!primary.good()) bin_dir = project_root + "/fixtures/bin";
        }
        JsonValue manifest = load_json_file(bin_dir + "/runtime_manifest.json");
        const auto& revs = manifest.at("revisions");
        base_revision = revs.at("base_revision").as_str();
        catalog_revision = revs.at("catalog_revision").as_str();
        skeleton_revision = revs.at("skeleton_revision").as_str();
        animation_revision = revs.at("animation_revision").as_str();
        palette_revision = revs.at("palette_revision").as_str();

        base_body = load_vxbase(bin_dir + "/" + manifest.at("base_bin").as_str());
        skeleton = load_vxskel(bin_dir + "/" + manifest.at("skeleton_bin").as_str());
        animations = load_vxanim(bin_dir + "/" + manifest.at("animation_bin").as_str());

        // vxbin_v1.0 intentionally has no playback-policy field. Keep loop policy
        // in a sidecar so existing binaries remain byte-for-byte compatible.
        std::ifstream playback_file(project_root + "/configs/animation_playback.json", std::ios::binary);
        if (playback_file.good()) {
            JsonValue playback = load_json_file(project_root + "/configs/animation_playback.json");
            if (playback.has("clips")) {
                const JsonValue& policies = playback.at("clips");
                for (auto& clip : animations.clips) {
                    if (policies.has(clip.name) && policies.at(clip.name).has("loop")) {
                        clip.loop = policies.at(clip.name).at("loop").bval;
                    }
                }
            }
        }

        parts.clear();
        incompatible_map.clear();
        for (const auto& pe : manifest.at("parts").arr) {
            std::string aid = pe.at("asset_id").as_str();
            PartVoxelData pv = load_vxpart(bin_dir + "/" + pe.at("bin").as_str());
            if (pe.has("incompatible_assets")) {
                for (const auto& bad : pe.at("incompatible_assets").arr) {
                    pv.incompatible_assets.push_back(bad.as_str());
                    incompatible_map[aid].insert(bad.as_str());
                    incompatible_map[bad.as_str()].insert(aid);
                }
            }
            parts[aid] = std::move(pv);
        }

        // Load palette ramp thresholds from configs/palette.json
        JsonValue pal = load_json_file(project_root + "/configs/palette.json");
        ramp_rules.clear();
        static const std::pair<uint8_t, const char*> kMatCats[] = {
            {1, "Skin"}, {2, "Hair"}, {3, "Eye"}, {4, "EyeWhite"},
            {5, "PrimaryCloth"}, {6, "SecondaryCloth"}, {7, "Accent"},
            {8, "Leather"}, {9, "Metal"},
        };
        const auto& cats = pal.at("categories");
        for (const auto& mc : kMatCats) {
            if (!cats.has(mc.second)) continue;
            const auto& cd = cats.at(mc.second);
            PaletteRampRule rule;
            rule.mat_id = mc.first;
            rule.category = mc.second;
            for (int i = 0; i < 4; ++i) rule.indices[i] = static_cast<uint8_t>(cd.at("indices").arr[i].as_i64());
            for (int i = 0; i < 3; ++i) rule.thresholds[i] = static_cast<float>(cd.at("ramp_thresholds").arr[i].as_double());
            if (cd.has("shade_mode") && cd.at("shade_mode").as_str() == "flat") {
                rule.flat = true;
                rule.flat_palette_index = static_cast<uint8_t>(cd.at("flat_palette_index").as_i64());
            }
            ramp_rules.push_back(rule);
        }
    }

    static BaseBodyData load_vxbase(const std::string& path) {
        VxContainer c = load_vx_container(path, "VXBS");
        ByteReader r(c.payload.data(), c.payload.size());
        BaseBodyData b;
        b.revision = c.revision;
        uint32_t n = r.u32();
        for (int i = 0; i < 3; ++i) b.body_shape[i] = r.i32();
        for (int i = 0; i < 3; ++i) b.arm_shape[i] = r.i32();
        for (int i = 0; i < 3; ++i) b.arm_l_origin[i] = r.f32();
        for (int i = 0; i < 3; ++i) b.arm_r_origin[i] = r.f32();
        b.a_pose_deg = r.f32();

        b.coords.resize(n);
        for (uint32_t i = 0; i < n; ++i) {
            b.coords[i].x = r.i16();
            b.coords[i].y = r.i16();
            b.coords[i].z = r.i16();
        }
        r.align4();
        b.mat_id.resize(n);   r.read_bytes(b.mat_id.data(), n);   r.align4();
        b.fixed_pal.resize(n); r.read_bytes(b.fixed_pal.data(), n); r.align4();
        b.bone_id.resize(n);  r.read_bytes(b.bone_id.data(), n);  r.align4();
        b.space_id.resize(n); r.read_bytes(b.space_id.data(), n); r.align4();
        return b;
    }

    static PartVoxelData load_vxpart(const std::string& path) {
        VxContainer c = load_vx_container(path, "VXPT");
        ByteReader r(c.payload.data(), c.payload.size());
        PartVoxelData p;
        p.revision = c.revision;
        p.asset_id = r.fixed_str(64);
        p.slot_id = r.u8();
        p.compose_mode = static_cast<ComposeMode>(r.u8());
        p.priority = r.u16();
        uint32_t n = r.u32();
        uint32_t m = r.u32();

        p.coords.resize(n);
        for (uint32_t i = 0; i < n; ++i) { p.coords[i].x = r.i16(); p.coords[i].y = r.i16(); p.coords[i].z = r.i16(); }
        r.align4();
        p.mat_id.resize(n);    r.read_bytes(p.mat_id.data(), n);    r.align4();
        p.bias.resize(n);
        for (uint32_t i = 0; i < n; ++i) p.bias[i] = r.f32();
        r.align4();
        p.fixed_pal.resize(n); r.read_bytes(p.fixed_pal.data(), n); r.align4();
        p.bone_id.resize(n);   r.read_bytes(p.bone_id.data(), n);   r.align4();
        p.space_id.resize(n);  r.read_bytes(p.space_id.data(), n);  r.align4();

        p.hide_coords.resize(m);
        for (uint32_t i = 0; i < m; ++i) { p.hide_coords[i].x = r.i16(); p.hide_coords[i].y = r.i16(); p.hide_coords[i].z = r.i16(); }
        r.align4();
        p.hide_bone_id.resize(m);  r.read_bytes(p.hide_bone_id.data(), m);  r.align4();
        p.hide_space_id.resize(m); r.read_bytes(p.hide_space_id.data(), m); r.align4();
        return p;
    }

    static SkeletonResource load_vxskel(const std::string& path) {
        VxContainer c = load_vx_container(path, "VXSK");
        ByteReader r(c.payload.data(), c.payload.size());
        SkeletonResource sk;
        sk.revision = c.revision;
        uint32_t count = r.u32();
        sk.vox_per_meter = r.f32();
        sk.a_pose_deg = r.f32();
        sk.bones.resize(count);
        for (uint32_t i = 0; i < count; ++i) {
            BoneDef& b = sk.bones[i];
            b.name = r.fixed_str(32);
            b.parent_joint = r.i32();
            b.base_t = {r.f32(), r.f32(), r.f32()};
            b.base_r = {r.f32(), r.f32(), r.f32(), r.f32()};
            b.pivot_vox = {r.f32(), r.f32(), r.f32()};
            for (int k = 0; k < 16; ++k) b.ibm.m[k] = r.f32();
        }
        return sk;
    }

    static AnimationResource load_vxanim(const std::string& path) {
        VxContainer c = load_vx_container(path, "VXAN");
        ByteReader r(c.payload.data(), c.payload.size());
        AnimationResource ar;
        ar.revision = c.revision;
        uint32_t clip_count = r.u32();
        ar.clips.resize(clip_count);
        for (uint32_t ci = 0; ci < clip_count; ++ci) {
            AnimClip& cl = ar.clips[ci];
            cl.name = r.fixed_str(32);
            cl.duration = r.f32();
            uint32_t ch_count = r.u32();
            cl.channels.resize(ch_count);
            for (uint32_t k = 0; k < ch_count; ++k) {
                AnimChannel& ch = cl.channels[k];
                ch.joint_idx = r.u32();
                ch.path_type = r.u32();
                uint32_t kc = r.u32();
                ch.times.resize(kc);
                for (uint32_t t = 0; t < kc; ++t) ch.times[t] = r.f32();
                size_t comp = (ch.path_type == 0) ? 3 : 4;
                ch.values.resize(kc * comp);
                for (size_t v = 0; v < kc * comp; ++v) ch.values[v] = r.f32();
            }
        }
        return ar;
    }
};

} // namespace vx
