// R13 C++テスト共通: CHECKマクロと、ゴールデンJSON用の超小型走査。
#pragma once
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

static int g_fail = 0;
#define CHECK(c, ...) do { if (!(c)) { ++g_fail; std::printf("FAIL %s:%d ", __FILE__, __LINE__); std::printf(__VA_ARGS__); std::printf("\n"); } } while (0)

// 超小型JSON走査: キー以降の整数列を読む。ゴールデン専用。
static std::string Slurp(const std::string& p) { std::ifstream f(p); std::stringstream ss; ss << f.rdbuf(); return ss.str(); }
static std::vector<long long> IntsAfter(const std::string& s, size_t& pos, const char* key, char open = '[', char close = ']') {
    size_t k = s.find(key, pos);
    std::vector<long long> v;
    if (k == std::string::npos) return v;
    size_t a = s.find(open, k), b = a;
    for (int depth = 0; b < s.size(); ++b) {   // 入れ子対応の閉じ括弧探索
        if (s[b] == open) ++depth;
        else if (s[b] == close && --depth == 0) break;
    }
    std::string body = s.substr(a + 1, b - a - 1);
    for (char& c : body) if (c == '[' || c == ']' || c == ',') c = ' ';
    std::stringstream ss(body); long long x;
    while (ss >> x) v.push_back(x);
    pos = b;
    return v;
}
[[maybe_unused]] static std::string StrAfter(const std::string& s, size_t& pos, const char* key) {
    size_t k = s.find(key, pos); size_t a = s.find('"', s.find(':', k)); size_t b = s.find('"', a + 1);
    pos = b; return s.substr(a + 1, b - a - 1);
}
static long long NumAfter(const std::string& s, size_t& pos, const char* key) {
    size_t k = s.find(key, pos); size_t a = s.find(':', k) + 1; char* e; long long v = std::strtoll(s.c_str() + a, &e, 10);
    pos = size_t(e - s.c_str()); return v;
}
[[maybe_unused]] static std::string Hex(uint64_t h) { char b[32]; std::snprintf(b, sizeof b, "%016llx", (unsigned long long)h); return b; }
static double DblAfter(const std::string& s, size_t& pos, const char* key) {
    size_t k = s.find(key, pos); size_t a = s.find(':', k) + 1; char* e; double v = std::strtod(s.c_str() + a, &e);
    pos = size_t(e - s.c_str()); return v;
}
