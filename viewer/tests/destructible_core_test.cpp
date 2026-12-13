// destructible_core.h の単体テスト: Python参照実装のゴールデンと状態ハッシュ・除去数・分離成分サイズ・dirtyチャンクが一致すること。
// 使い方: destructible_core_test.exe <synthetic.vgrid> <synthetic_golden.json>
#include <cstdio>
#include <cstdlib>
#include <sstream>

#include "../src/destructible_core.h"
#include "r13_test_util.h"


int main(int argc, char** argv) {
    if (argc < 3) { std::printf("usage: %s synthetic.vgrid golden.json\n", argv[0]); return 2; }
    std::vector<uint8_t> blob; std::string err;
    CHECK(r13::ReadFile(argv[1], blob), "vgrid read");
    r13::Vgrid g; CHECK(r13::ParseVgrid(blob, g, err), "parse %s", err.c_str());
    // 破損検出
    { std::vector<uint8_t> bad(blob.begin(), blob.end() - 4); r13::Vgrid t; std::string e; CHECK(!r13::ParseVgrid(bad, t, e), "truncated must fail"); }
    { std::vector<uint8_t> bad = blob; bad[0] = 0; r13::Vgrid t; std::string e; CHECK(!r13::ParseVgrid(bad, t, e), "bad magic must fail"); }
    r13::Volume v; v.Init(g);
    std::string js = Slurp(argv[2]);
    size_t pos = 0;
    std::string h0 = StrAfter(js, pos, "\"initial_hash\"");
    long long occ0 = NumAfter(js, pos, "\"initial_occupied\"");
    CHECK(Hex(v.Hash()) == h0, "initial hash %s != %s", Hex(v.Hash()).c_str(), h0.c_str());
    CHECK(v.Occupied() == occ0, "initial occupied");
    size_t evStart = js.find("\"events\"");
    pos = evStart;
    int n = 0;
    while (true) {
        size_t k = js.find("\"kind\"", pos);
        if (k == std::string::npos) break;
        pos = k;
        r13::Event e; e.kind = int(NumAfter(js, pos, "\"kind\""));
        auto c = IntsAfter(js, pos, "\"c\""); auto ext = IntsAfter(js, pos, "\"ext\"");
        e.power = NumAfter(js, pos, "\"power\"");
        for (int a = 0; a < 3; ++a) { e.c[a] = int(c[a]); e.ext[a] = int(ext[a]); }
        long long removed = NumAfter(js, pos, "\"removed\"");
        auto sizes = IntsAfter(js, pos, "\"detached_sizes\"");
        auto dirty = IntsAfter(js, pos, "\"dirty_chunks\"");
        std::string hash = StrAfter(js, pos, "\"hash\"");
        long long occ = NumAfter(js, pos, "\"occupied\"");
        const r13::Record& rec = v.Step(e);
        std::vector<long long> got;
        for (auto& comp : rec.detached) got.push_back((long long)comp.size());
        std::sort(got.begin(), got.end());
        CHECK((long long)rec.removedByDamage.size() == removed, "ev%d removed %zu != %lld", n, rec.removedByDamage.size(), removed);
        CHECK(got == sizes, "ev%d detached sizes mismatch", n);
        std::vector<long long> d;
        for (auto& ch : rec.dirtyChunks) { d.push_back(ch[0]); d.push_back(ch[1]); d.push_back(ch[2]); }
        CHECK(d == dirty, "ev%d dirty chunks mismatch (%zu vs %zu)", n, d.size(), dirty.size());
        CHECK(Hex(v.Hash()) == hash, "ev%d state hash %s != %s", n, Hex(v.Hash()).c_str(), hash.c_str());
        CHECK(v.Occupied() == occ, "ev%d occupied", n);
        ++n;
    }
    CHECK(n >= 7, "events parsed %d", n);
    size_t p2 = js.find("\"after_undo_hash\"");
    std::string hu = StrAfter(js, p2, "\"after_undo_hash\"");
    while (v.Undo()) {}
    CHECK(Hex(v.Hash()) == hu, "undo hash");
    CHECK(Hex(v.Hash()) == h0, "undo returns to initial");
    std::printf(g_fail ? "FAILED (%d)\n" : "destructible_core_test OK (%d events)\n", g_fail ? g_fail : n);
    return g_fail ? 1 : 0;
}
