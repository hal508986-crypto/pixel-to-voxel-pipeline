// R13 サイドカー読込（raylib非依存）: <stem>.destruct.json + .vgrid を検証つきで読む。
// 不一致（GLBのSHA-256・vgridのSHA-256・寸法・形式）は ok=false。呼び出し側は静的GLB描画へフォールバックする。
#pragma once
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include "destructible_mesh.h"

namespace r13 {

// ---- SHA-256（FIPS 180-4）
inline std::string Sha256Hex(const uint8_t* data, size_t len) {
    static const uint32_t K[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    uint32_t h[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::vector<uint8_t> m(data, data + len);
    m.push_back(0x80);
    while (m.size() % 64 != 56) m.push_back(0);
    uint64_t bits = uint64_t(len) * 8;
    for (int i = 7; i >= 0; --i) m.push_back(uint8_t(bits >> (8 * i)));
    auto rotr = [](uint32_t x, int n) { return (x >> n) | (x << (32 - n)); };
    for (size_t off = 0; off < m.size(); off += 64) {
        uint32_t w[64];
        for (int i = 0; i < 16; ++i) w[i] = (uint32_t(m[off + 4 * i]) << 24) | (uint32_t(m[off + 4 * i + 1]) << 16) | (uint32_t(m[off + 4 * i + 2]) << 8) | m[off + 4 * i + 3];
        for (int i = 16; i < 64; ++i) {
            uint32_t s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3), s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        uint32_t a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
        for (int i = 0; i < 64; ++i) {
            uint32_t S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25), ch = (e & f) ^ (~e & g), t1 = hh + S1 + ch + K[i] + w[i];
            uint32_t S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22), mj = (a & b) ^ (a & c) ^ (b & c), t2 = S0 + mj;
            hh = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    char out[65];
    for (int i = 0; i < 8; ++i) std::snprintf(out + 8 * i, 9, "%08x", h[i]);
    return std::string(out, 64);
}

// ---- 契約JSONの最小走査（キー名は一意・値は単純型のみ前提。本サイドカー専用）
inline size_t JFind(const std::string& s, const std::string& key, size_t from = 0) { return s.find("\"" + key + "\"", from); }
inline std::string JStr(const std::string& s, const std::string& key, size_t from = 0) {
    size_t k = JFind(s, key, from); if (k == std::string::npos) return "";
    size_t a = s.find('"', s.find(':', k)); size_t b = s.find('"', a + 1); return s.substr(a + 1, b - a - 1);
}
inline double JNum(const std::string& s, const std::string& key, size_t from = 0, double def = 0) {
    size_t k = JFind(s, key, from); if (k == std::string::npos) return def;
    return std::strtod(s.c_str() + s.find(':', k) + 1, nullptr);
}
inline std::vector<double> JArr(const std::string& s, const std::string& key, size_t from = 0) {
    std::vector<double> v; size_t k = JFind(s, key, from); if (k == std::string::npos) return v;
    size_t a = s.find('[', k), b = a; for (int d = 0; b < s.size(); ++b) { if (s[b] == '[') ++d; else if (s[b] == ']' && --d == 0) break; }
    std::string body = s.substr(a + 1, b - a - 1); for (char& c : body) if (c == '[' || c == ']' || c == ',') c = ' ';
    const char* p = body.c_str(); char* e;
    while (true) { double x = std::strtod(p, &e); if (e == p) break; v.push_back(x); p = e; }
    return v;
}

struct LoadedAsset {
    bool ok = false; std::string err;
    std::string assetId, glbPath;
    Vgrid grid; Palette palette; WorldMap wm; int tileVox = 24;
    std::string verification;   // "exact" など
};

inline LoadedAsset LoadSidecar(const std::string& jsonPath) {
    LoadedAsset a;
    std::vector<uint8_t> jb; if (!ReadFile(jsonPath, jb)) { a.err = "sidecar not found"; return a; }
    std::string js(jb.begin(), jb.end());
    if (JStr(js, "schema_version") != "r13.destruct_sidecar.v1") { a.err = "unsupported schema_version"; return a; }
    std::string dir = jsonPath.substr(0, jsonPath.find_last_of("/\\") + 1);
    a.assetId = JStr(js, "asset_id");
    size_t src = JFind(js, "source");
    a.glbPath = dir + JStr(js, "glb_file", src);
    std::vector<uint8_t> glb; if (!ReadFile(a.glbPath, glb)) { a.err = "glb missing"; return a; }
    if (Sha256Hex(glb.data(), glb.size()) != JStr(js, "glb_sha256", src)) { a.err = "GLB SHA-256 mismatch"; return a; }
    size_t vg = JFind(js, "vgrid");
    std::vector<uint8_t> vb; if (!ReadFile(dir + JStr(js, "file", vg), vb)) { a.err = "vgrid missing"; return a; }
    if (Sha256Hex(vb.data(), vb.size()) != JStr(js, "sha256", vg)) { a.err = "vgrid SHA-256 mismatch"; return a; }
    std::string perr; if (!ParseVgrid(vb, a.grid, perr)) { a.err = "vgrid invalid: " + perr; return a; }
    size_t gr = JFind(js, "grid");
    auto dims = JArr(js, "dims", gr);
    if (dims.size() != 3 || int(dims[0]) != a.grid.sx || int(dims[1]) != a.grid.sy || int(dims[2]) != a.grid.sz) { a.err = "dims mismatch"; return a; }
    a.tileVox = int(JNum(js, "tile_vox", gr));
    a.wm.Set(a.grid.sx, a.grid.sy, float(a.tileVox), float(JNum(js, "z_origin", gr)));
    auto pal = JArr(js, "palette");
    for (size_t i = 0; i + 2 < pal.size() && i / 3 + 1 < 256; i += 3) for (int c = 0; c < 3; ++c) a.palette.rgb[i / 3 + 1][c] = uint8_t(pal[i + c]);
    size_t ver = JFind(js, "verification");
    a.verification = JStr(js, "status", ver);
    a.ok = true; return a;
}

}  // namespace r13
