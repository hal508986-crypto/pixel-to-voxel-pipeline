#pragma once
// Core C++17 data structures for P3 Modular Voxel Character Runtime (voxel_base3h_ref)

#include <array>
#include <cstdint>
#include <map>
#include <string>
#include <vector>

namespace vx {

constexpr int NUM_BONES = 16;
constexpr int NUM_SLOTS = 7;
constexpr uint8_t SPACE_BODY_WORLD = 0;
constexpr uint8_t SPACE_ARM_LOCAL_L = 1;
constexpr uint8_t SPACE_ARM_LOCAL_R = 2;

enum class ComposeMode : uint8_t {
    Paint = 0,
    Overlay = 1,
    Replace = 2,
    Attachment = 3,
};

enum class LodStrategy : uint8_t {
    None_LOD0 = 0,
    SimpleCoarsen = 1,
    MajorityMaterial = 2,
    SilhouettePriority = 3,
    BoneBoundaryPreserving = 4,
    FeaturePreserving = 5, // Eyes/hair/equipment priority + bone boundary
};

struct Vec3i16 { int16_t x, y, z; };
struct Vec3f { float x, y, z; };
struct Vec4f { float x, y, z, w; };
struct Mat4f { float m[16]; }; // column-major (OpenGL / glTF convention)

// Exact 1:1 mirror of Python PartVoxelData (all 9 arrays preserved without loss)
struct PartVoxelData {
    std::string asset_id;
    std::string revision;
    uint8_t slot_id = 0;
    ComposeMode compose_mode = ComposeMode::Overlay;
    uint16_t priority = 0;

    std::vector<Vec3i16> coords;
    std::vector<uint8_t> mat_id;
    std::vector<float> bias;
    std::vector<uint8_t> fixed_pal;
    std::vector<uint8_t> bone_id;
    std::vector<uint8_t> space_id;

    std::vector<Vec3i16> hide_coords;
    std::vector<uint8_t> hide_bone_id;
    std::vector<uint8_t> hide_space_id;

    std::vector<std::string> incompatible_assets;
};

struct BaseBodyData {
    std::string revision;
    int32_t body_shape[3] = {96, 96, 114};
    int32_t arm_shape[3] = {40, 28, 28};
    float arm_l_origin[3] = {0, 0, 0};
    float arm_r_origin[3] = {0, 0, 0};
    float a_pose_deg = 30.5f;

    std::vector<Vec3i16> coords;
    std::vector<uint8_t> mat_id;
    std::vector<uint8_t> fixed_pal;
    std::vector<uint8_t> bone_id;
    std::vector<uint8_t> space_id;
};

struct BoneDef {
    std::string name;
    int32_t parent_joint = -1;
    Vec3f base_t{0, 0, 0};
    Vec4f base_r{0, 0, 0, 1};
    Vec3f pivot_vox{48, 48, 0};
    Mat4f ibm{}; // column-major
};

struct SkeletonResource {
    std::string revision;
    float vox_per_meter = 70.0f;
    float a_pose_deg = 30.5f;
    std::vector<BoneDef> bones;
};

struct AnimChannel {
    uint32_t joint_idx = 0;
    uint32_t path_type = 0; // 0=translation, 1=rotation
    std::vector<float> times;
    std::vector<float> values; // 3*K or 4*K
};

struct AnimClip {
    std::string name;
    float duration = 0.0f;
    bool loop = true;
    std::vector<AnimChannel> channels;
};

struct AnimationResource {
    std::string revision;
    std::vector<AnimClip> clips;

    int find_clip(const std::string& name) const {
        for (size_t i = 0; i < clips.size(); ++i) {
            if (clips[i].name == name) return static_cast<int>(i);
        }
        return -1;
    }
};

struct CharacterDescriptor {
    std::string npc_id;
    std::string job_id;
    uint64_t seed = 0;
    std::string harmony_id;
    int conflict_retries = 0;
    bool fallback_applied = false;
    // Fixed slot order: face, hair, upper, lower, feet, headwear, back ("" = none)
    std::array<std::string, NUM_SLOTS> parts;
    std::map<std::string, std::string> colors;
};

struct Vertex {
    float px, py, pz;
    float nx, ny, nz;
    float u, v;
    uint8_t joint_id; // rigid 1-bone bind (0..15)
    uint8_t pal_idx;  // 0..255
    uint8_t pad[2];
};

struct MeshPrimitive {
    uint8_t bone_id = 0;
    uint32_t index_offset = 0;
    uint32_t index_count = 0;
};

struct CharacterMesh {
    std::string cache_key;
    int lod_level = 0; // 0=70vox/m, 1=35vox/m, 2=17.5vox/m
    LodStrategy lod_strategy = LodStrategy::None_LOD0;
    std::vector<Vertex> vertices;
    std::vector<uint32_t> indices;
    std::vector<MeshPrimitive> bone_primitives; // per-bone ranges (for R0/R1 vs merged R2/R3)
    float bbox_min[3] = {0, 0, 0};
    float bbox_max[3] = {0, 0, 0};
    double compose_ms = 0.0;
    double mesh_ms = 0.0;

    size_t cpu_bytes() const {
        return vertices.capacity() * sizeof(Vertex) + indices.capacity() * sizeof(uint32_t)
             + bone_primitives.capacity() * sizeof(MeshPrimitive);
    }
    size_t gpu_bytes() const {
        // P3.1 GPU layout uploads Vertex bytes and uint32 indices without repacking.
        return vertices.size() * sizeof(Vertex) + indices.size() * sizeof(uint32_t);
    }
};

} // namespace vx
