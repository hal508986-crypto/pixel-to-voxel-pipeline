// R13 破壊可能ボクセルの実行時コア（raylib非依存・ヘッダのみ）。
// Python参照実装 scripts/r13_destructible/{vgrid,damage,support,volume}.py と同一の整数演算・同一の状態ハッシュ。
// 添字は x最速: idx = x + sx*(y + sy*z)。Mode B（アンカー6近傍連結）のみ実装（Mode Cは研究用Pythonのみ）。
#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <cmath>
#include <cstring>
#include <fstream>
#include <map>
#include <string>
#include <unordered_map>
#include <vector>

#include "destructible_materials_gen.h"

namespace r13 {

constexpr int kChunk = 16;
enum : uint8_t { kFlagAnchor = 1, kFlagProtected = 2, kFlagExempt = 4 };

// ---------------------------------------------------------------- vgrid
struct Vgrid {
    int sx = 0, sy = 0, sz = 0;
    std::vector<uint8_t> visual, material, flags;
};

inline bool DecodeSection(const uint8_t* p, uint32_t encLen, uint32_t rawLen, uint8_t enc, std::vector<uint8_t>& out) {
    out.clear();
    if (enc == 0) {
        if (encLen != rawLen) return false;
        out.assign(p, p + encLen);
        return true;
    }
    if (enc != 1 || encLen % 3) return false;
    out.reserve(rawLen);
    for (uint32_t i = 0; i < encLen; i += 3) {
        uint32_t run = p[i] | (uint32_t(p[i + 1]) << 8);
        if (out.size() + run > rawLen) return false;
        out.insert(out.end(), run, p[i + 2]);
    }
    return out.size() == rawLen;
}

inline bool ParseVgrid(const std::vector<uint8_t>& b, Vgrid& g, std::string& err) {
    auto u32 = [&](size_t o) { uint32_t v; std::memcpy(&v, &b[o], 4); return v; };
    if (b.size() < 24 || std::memcmp(b.data(), "VGRD", 4) != 0) { err = "magic"; return false; }
    if (u32(4) != 1) { err = "version"; return false; }
    g.sx = int(u32(8)); g.sy = int(u32(12)); g.sz = int(u32(16));
    uint32_t nsec = u32(20);
    if (g.sx <= 0 || g.sy <= 0 || g.sz <= 0 || g.sx > 1023 || g.sy > 1023 || g.sz > 1023) { err = "dims"; return false; }
    size_t pos = 24, total = size_t(g.sx) * g.sy * g.sz;
    int got = 0;
    for (uint32_t s = 0; s < nsec; ++s) {
        if (pos + 10 > b.size()) { err = "section header"; return false; }
        uint8_t id = b[pos];
        uint32_t rawLen = u32(pos + 1), encLen = u32(pos + 5);
        uint8_t enc = b[pos + 9];
        pos += 10;
        if (pos + encLen > b.size() || rawLen != total) { err = "section body"; return false; }
        std::vector<uint8_t>* dst = id == 1 ? &g.visual : id == 2 ? &g.material : id == 3 ? &g.flags : nullptr;
        if (!dst || !DecodeSection(&b[pos], encLen, rawLen, enc, *dst)) { err = "section decode"; return false; }
        pos += encLen;
        ++got;
    }
    if (pos != b.size() || got != 3) { err = "trailing/missing"; return false; }
    return true;
}

inline bool ReadFile(const std::string& path, std::vector<uint8_t>& out) {
    std::ifstream f(path, std::ios::binary);
    if (!f) return false;
    out.assign(std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>());
    return true;
}

// ---------------------------------------------------------------- 決定論ダメージ
struct Event {
    int kind = 0;               // 0=sphere 1=box
    int c[3] = {0, 0, 0};       // 1/4 voxel 単位
    int ext[3] = {0, 0, 0};     // sphere: ext[0]=R(1/4 voxel) / box: 半幅
    int64_t power = 0;
};

inline int FloorDiv(int a, int b) { int q = a / b; return (a % b != 0 && ((a < 0) != (b < 0))) ? q - 1 : q; }
inline int Q4(double x) { return int(std::floor(x * 4.0 + 0.5)); }
inline Event SphereEvent(double x, double y, double z, double r, int64_t power) {
    Event e; e.kind = 0; e.c[0] = Q4(x); e.c[1] = Q4(y); e.c[2] = Q4(z); e.ext[0] = Q4(r); e.power = power; return e;
}
inline Event BoxEvent(double x, double y, double z, double hx, double hy, double hz, int64_t power) {
    Event e; e.kind = 1; e.c[0] = Q4(x); e.c[1] = Q4(y); e.c[2] = Q4(z);
    e.ext[0] = Q4(hx); e.ext[1] = Q4(hy); e.ext[2] = Q4(hz); e.power = power; return e;
}

struct Record {
    Event ev;
    std::vector<int> removedByDamage;
    std::vector<std::vector<int>> detached;      // 成分ごとの添字（昇順）
    std::vector<std::vector<std::pair<uint8_t, uint8_t>>> detachedPayload;  // (visual, material)
    std::map<int, std::array<uint8_t, 3>> prior;      // idx -> visual, material, flags
    std::map<int, uint16_t> damagePrior;
    std::vector<std::array<int, 3>> dirtyChunks;      // 重複なし昇順
};

struct Volume {
    int sx = 0, sy = 0, sz = 0;
    std::vector<uint8_t> vis, mat, flags;
    std::vector<uint16_t> dmg;
    std::vector<Record> log;
    int durability[256] = {};
    bool destructible[256] = {};
    int density[256] = {};

    void Init(const Vgrid& g) {
        sx = g.sx; sy = g.sy; sz = g.sz;
        vis = g.visual; mat = g.material; flags = g.flags;
        dmg.assign(vis.size(), 0);
        for (int i = 0; i < kMaterialRowCount; ++i) {
            const MaterialRow& m = kMaterialRows[i];
            durability[m.id] = m.durability; destructible[m.id] = m.destructible; density[m.id] = m.density;
        }
        log.clear();
    }
    size_t Size() const { return vis.size(); }
    int Idx(int x, int y, int z) const { return x + sx * (y + sy * z); }
    bool In(int x, int y, int z) const { return x >= 0 && y >= 0 && z >= 0 && x < sx && y < sy && z < sz; }
    bool Solid(int x, int y, int z) const { return In(x, y, z) && vis[Idx(x, y, z)] != 0; }
    int Occupied() const { int n = 0; for (uint8_t v : vis) n += v != 0; return n; }

    uint64_t Hash() const {
        uint64_t h = 0xCBF29CE484222325ull;
        auto mix = [&](const uint8_t* p, size_t n) { for (size_t i = 0; i < n; ++i) { h ^= p[i]; h *= 0x100000001B3ull; } };
        mix(vis.data(), vis.size()); mix(mat.data(), mat.size()); mix(flags.data(), flags.size());
        for (uint16_t d : dmg) { uint8_t b[2] = {uint8_t(d & 0xFF), uint8_t(d >> 8)}; mix(b, 2); }
        return h;
    }

    void ChunksFor(const std::vector<int>& idx, std::vector<std::array<int, 3>>& out) const {
        std::map<std::array<int, 3>, bool> set;
        for (const auto& c : out) set[c] = true;
        for (int i : idx) {
            int x = i % sx, y = (i / sx) % sy, z = i / (sx * sy);
            int p[3] = {x, y, z}, dims[3] = {sx, sy, sz};
            set[{x / kChunk, y / kChunk, z / kChunk}] = true;
            for (int ax = 0; ax < 3; ++ax) {
                for (int s = -1; s <= 1; s += 2) {
                    int edge = s < 0 ? 0 : kChunk - 1;
                    if (p[ax] % kChunk == edge && p[ax] + s >= 0 && p[ax] + s < dims[ax]) {
                        std::array<int, 3> n = {x / kChunk, y / kChunk, z / kChunk};
                        n[ax] = (p[ax] + s) / kChunk;
                        set[n] = true;
                    }
                }
            }
        }
        out.clear();
        for (const auto& kv : set) out.push_back(kv.first);
    }

    // Python damage.footprint と同一。
    void Footprint(const Event& e, std::vector<int>& idx, std::vector<int64_t>& dm) const {
        idx.clear(); dm.clear();
        int reach, R = 0, H[3] = {0, 0, 0};
        if (e.kind == 0) { R = e.ext[0]; reach = R / 4 + 1; }
        else { for (int a = 0; a < 3; ++a) H[a] = e.ext[a]; reach = std::max({H[0], H[1], H[2]}) / 4 + 1; }
        int lo[3], hi[3], dims[3] = {sx, sy, sz};
        for (int a = 0; a < 3; ++a) {
            lo[a] = std::max(0, FloorDiv(e.c[a], 4) - reach);
            hi[a] = std::min(dims[a] - 1, FloorDiv(e.c[a], 4) + reach + 1);
            if (lo[a] > hi[a]) return;
        }
        for (int z = lo[2]; z <= hi[2]; ++z)
            for (int y = lo[1]; y <= hi[1]; ++y)
                for (int x = lo[0]; x <= hi[0]; ++x) {
                    int64_t px = int64_t(x) * 4 - e.c[0], py = int64_t(y) * 4 - e.c[1], pz = int64_t(z) * 4 - e.c[2];
                    int64_t d = 0;
                    if (e.kind == 0) {
                        int64_t d2 = px * px + py * py + pz * pz;
                        if (R == 0) { if (d2 != 0) continue; d = e.power; }
                        else { if (d2 > int64_t(R) * R) continue; d = e.power * (int64_t(R) * R - d2) / (int64_t(R) * R); }
                    } else {
                        if (std::llabs(px) > H[0] || std::llabs(py) > H[1] || std::llabs(pz) > H[2]) continue;
                        d = e.power;
                    }
                    if (d <= 0) continue;
                    idx.push_back(Idx(x, y, z)); dm.push_back(d);
                }
    }

    void ApplyDamage(const Event& e, Record& rec) {
        std::vector<int> idx; std::vector<int64_t> dd;
        Footprint(e, idx, dd);
        for (size_t k = 0; k < idx.size(); ++k) {
            int i = idx[k];
            if (!vis[i] || !destructible[mat[i]] || (flags[i] & kFlagProtected)) continue;
            rec.damagePrior.emplace(i, dmg[i]);
            int64_t nd = std::min<int64_t>(int64_t(dmg[i]) + dd[k], 65535);
            dmg[i] = uint16_t(nd);
            if (nd >= durability[mat[i]]) {
                rec.prior[i] = {vis[i], mat[i], flags[i]};
                rec.removedByDamage.push_back(i);
                vis[i] = 0; mat[i] = 0; flags[i] = 0;
            }
        }
        std::sort(rec.removedByDamage.begin(), rec.removedByDamage.end());
    }

    // Mode B: アンカーから6近傍で到達できない固体を成分ごとに返す（成分は最小添字順）。
    std::vector<std::vector<int>> UnsupportedComponents() const {
        std::vector<uint8_t> reached(Size(), 0);
        std::vector<int> stack;
        for (size_t i = 0; i < Size(); ++i)
            if (vis[i] && (flags[i] & kFlagAnchor)) { reached[i] = 1; stack.push_back(int(i)); }
        auto neighbors = [&](int i, int out[6]) {
            int x = i % sx, y = (i / sx) % sy, z = i / (sx * sy), n = 0;
            if (x > 0) out[n++] = i - 1; if (x + 1 < sx) out[n++] = i + 1;
            if (y > 0) out[n++] = i - sx; if (y + 1 < sy) out[n++] = i + sx;
            if (z > 0) out[n++] = i - sx * sy; if (z + 1 < sz) out[n++] = i + sx * sy;
            return n;
        };
        while (!stack.empty()) {
            int i = stack.back(); stack.pop_back();
            int nb[6]; int n = neighbors(i, nb);
            for (int k = 0; k < n; ++k) if (vis[nb[k]] && !reached[nb[k]]) { reached[nb[k]] = 1; stack.push_back(nb[k]); }
        }
        std::vector<std::vector<int>> comps;
        std::vector<uint8_t> seen(Size(), 0);
        for (size_t s = 0; s < Size(); ++s) {
            if (!vis[s] || reached[s] || seen[s]) continue;
            std::vector<int> comp; stack.assign(1, int(s)); seen[s] = 1;
            while (!stack.empty()) {
                int i = stack.back(); stack.pop_back(); comp.push_back(i);
                int nb[6]; int n = neighbors(i, nb);
                for (int k = 0; k < n; ++k) if (vis[nb[k]] && !seen[nb[k]]) { seen[nb[k]] = 1; stack.push_back(nb[k]); }
            }
            std::sort(comp.begin(), comp.end());
            comps.push_back(std::move(comp));
        }
        return comps;
    }

    Record& Step(const Event& e) {
        Record rec; rec.ev = e;
        ApplyDamage(e, rec);
        ChunksFor(rec.removedByDamage, rec.dirtyChunks);
        for (auto& comp : UnsupportedComponents()) {
            std::vector<std::pair<uint8_t, uint8_t>> payload;
            for (int i : comp) {
                payload.emplace_back(vis[i], mat[i]);
                rec.prior[i] = {vis[i], mat[i], flags[i]};
                vis[i] = 0; mat[i] = 0; flags[i] = 0;
            }
            ChunksFor(comp, rec.dirtyChunks);
            rec.detachedPayload.push_back(std::move(payload));
            rec.detached.push_back(std::move(comp));
        }
        log.push_back(std::move(rec));
        return log.back();
    }

    bool Undo(std::vector<std::array<int, 3>>* dirty = nullptr) {
        if (log.empty()) return false;
        Record& rec = log.back();
        std::vector<int> touched;
        for (const auto& kv : rec.prior) { vis[kv.first] = kv.second[0]; mat[kv.first] = kv.second[1]; flags[kv.first] = kv.second[2]; touched.push_back(kv.first); }
        for (const auto& kv : rec.damagePrior) dmg[kv.first] = kv.second;
        if (dirty) { dirty->clear(); ChunksFor(touched, *dirty); }
        log.pop_back();
        return true;
    }
};

}  // namespace r13
