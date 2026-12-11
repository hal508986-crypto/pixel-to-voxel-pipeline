#pragma once
// MeshCache: color-independent shared geometry cache keyed on revisions + sorted parts + LOD + strategy.

#include "character_composer.hpp"
#include "vx_types.hpp"

#include <algorithm>
#include <memory>
#include <sstream>
#include <string>
#include <utility>
#include <unordered_map>
#include <vector>

namespace vx {

struct MeshCacheStats {
    uint64_t hits = 0;
    uint64_t misses = 0;
    uint64_t evictions = 0;
    double total_compose_ms = 0.0;
    double total_mesh_ms = 0.0;
    size_t entries = 0;
    size_t total_cpu_bytes = 0;
    size_t total_gpu_bytes = 0;
    size_t live_meshes = 0;
    size_t externally_referenced_meshes = 0;
    size_t external_reference_count = 0;
    size_t live_cpu_bytes = 0;
    size_t uncached_live_meshes = 0;

    double hit_rate() const {
        uint64_t tot = hits + misses;
        return tot == 0 ? 0.0 : static_cast<double>(hits) / static_cast<double>(tot);
    }
};

class MeshCache {
public:
    explicit MeshCache(size_t max_entries = 512) : max_entries_(std::max<size_t>(1, max_entries)) {}

    static std::string make_key(
        const AssetRegistry& reg,
        const std::vector<std::string>& part_ids,
        int lod_level,
        LodStrategy strategy,
        const std::string& meshing_mode = "greedy_bone_v1"
    ) {
        std::vector<std::string> sorted;
        for (const auto& p : part_ids) {
            if (!p.empty() && p != "none") sorted.push_back(p);
        }
        std::sort(sorted.begin(), sorted.end());

        std::ostringstream ss;
        ss << "b=" << reg.base_revision
           << "|c=" << reg.catalog_revision
           << "|m=" << meshing_mode
           << "|l=" << lod_level
           << "|s=" << static_cast<int>(strategy)
           << "|p=";
        for (size_t i = 0; i < sorted.size(); ++i) {
            if (i > 0) ss << ",";
            ss << sorted[i];
            auto it = reg.parts.find(sorted[i]);
            if (it != reg.parts.end()) ss << "@" << it->second.revision;
        }
        return ss.str();
    }

    std::shared_ptr<CharacterMesh> get_or_build(
        const AssetRegistry& reg,
        const std::vector<std::string>& part_ids,
        int lod_level = 0,
        LodStrategy strategy = LodStrategy::None_LOD0
    ) {
        std::string key = make_key(reg, part_ids, lod_level, strategy);
        auto it = cache_.find(key);
        if (it != cache_.end()) {
            stats_.hits++;
            touch_key(key);
            return it->second;
        }
        stats_.misses++;

        while (cache_.size() >= max_entries_ && !insertion_order_.empty()) evict_lru();

        ComposedVoxelState comp = CharacterComposer::compose_voxels(reg, part_ids);
        auto mesh = std::make_shared<CharacterMesh>(
            CharacterComposer::build_mesh(reg, comp, lod_level, strategy)
        );
        mesh->cache_key = key;

        stats_.total_compose_ms += mesh->compose_ms;
        stats_.total_mesh_ms += mesh->mesh_ms;
        stats_.total_cpu_bytes += mesh->cpu_bytes();
        stats_.total_gpu_bytes += mesh->gpu_bytes();
        cache_[key] = mesh;
        insertion_order_.push_back(key);
        weak_registry_.emplace_back(key, mesh);
        stats_.entries = cache_.size();
        update_lifetime_stats();
        return mesh;
    }

    void clear() {
        stats_.evictions += cache_.size();
        cache_.clear();
        insertion_order_.clear();
        stats_.entries = 0;
        stats_.total_cpu_bytes = 0;
        stats_.total_gpu_bytes = 0;
        stats_.entries = 0;
        update_lifetime_stats();
    }

    void set_max_entries(size_t max_entries) {
        max_entries_ = std::max<size_t>(1, max_entries);
        while (cache_.size() > max_entries_ && !insertion_order_.empty()) evict_lru();
        stats_.entries = cache_.size();
        update_lifetime_stats();
    }

    size_t max_entries() const { return max_entries_; }
    const MeshCacheStats& stats() { update_lifetime_stats(); return stats_; }

private:
    void touch_key(const std::string& key) {
        auto it = std::find(insertion_order_.begin(), insertion_order_.end(), key);
        if (it != insertion_order_.end()) insertion_order_.erase(it);
        insertion_order_.push_back(key);
    }

    void evict_lru() {
        const std::string key = insertion_order_.front();
        insertion_order_.erase(insertion_order_.begin());
        auto it = cache_.find(key);
        if (it == cache_.end()) return;
        stats_.total_cpu_bytes -= it->second->cpu_bytes();
        stats_.total_gpu_bytes -= it->second->gpu_bytes();
        cache_.erase(it);
        ++stats_.evictions;
    }

    void update_lifetime_stats() {
        stats_.entries = cache_.size();
        stats_.live_meshes = 0;
        stats_.externally_referenced_meshes = 0;
        stats_.external_reference_count = 0;
        stats_.live_cpu_bytes = 0;
        stats_.uncached_live_meshes = 0;
        auto out = weak_registry_.begin();
        for (auto it = weak_registry_.begin(); it != weak_registry_.end(); ++it) {
            auto mesh = it->second.lock();
            if (!mesh) continue;
            *out++ = *it;
            ++stats_.live_meshes;
            stats_.live_cpu_bytes += mesh->cpu_bytes();
            const auto cached = cache_.find(it->first);
            const bool cache_owns = cached != cache_.end() && cached->second.get() == mesh.get();
            const size_t baseline_refs = cache_owns ? 2 : 1; // ローカル参照＋キャッシュ参照
            const size_t refs = static_cast<size_t>(mesh.use_count()) > baseline_refs
                ? static_cast<size_t>(mesh.use_count()) - baseline_refs : 0;
            if (refs > 0) {
                ++stats_.externally_referenced_meshes;
                stats_.external_reference_count += refs;
            }
            if (!cache_owns) ++stats_.uncached_live_meshes;
        }
        weak_registry_.erase(out, weak_registry_.end());
    }

    size_t max_entries_;
    std::unordered_map<std::string, std::shared_ptr<CharacterMesh>> cache_;
    std::vector<std::string> insertion_order_;
    std::vector<std::pair<std::string, std::weak_ptr<CharacterMesh>>> weak_registry_;
    MeshCacheStats stats_;
};

} // namespace vx
