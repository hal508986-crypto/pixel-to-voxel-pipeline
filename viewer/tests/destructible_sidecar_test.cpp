// destructible_sidecar.h: SHA-256 既知解、正常読込、GLB/vgrid改ざん・欠落時の拒否（=静的フォールバック）。
#include <filesystem>

#include "../src/destructible_sidecar.h"
#include "r13_test_util.h"

namespace fs = std::filesystem;
using namespace r13;

int main(int argc, char** argv) {
    if (argc < 2) return 2;
    std::string dir = fs::path(argv[1]).parent_path().string();
    // SHA-256 既知解
    { const char* s = "abc"; CHECK(Sha256Hex((const uint8_t*)s, 3) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", "sha256 abc");
      CHECK(Sha256Hex(nullptr, 0) == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", "sha256 empty");
      std::string m(1000, 'a'); CHECK(Sha256Hex((const uint8_t*)m.data(), m.size()) == "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3", "sha256 1000a"); }
    LoadedAsset a = LoadSidecar(dir + "/crate.destruct.json");
    CHECK(a.ok, "load: %s", a.err.c_str());
    CHECK(a.grid.sx == 24 && a.grid.sy == 24 && a.grid.sz == 15 && a.tileVox == 24, "dims");
    CHECK(a.verification == "exact", "verification %s", a.verification.c_str());
    CHECK(a.palette.rgb[4][0] == 82 && a.palette.rgb[4][1] == 52 && a.palette.rgb[4][2] == 38, "palette[door]");
    { Volume v; v.Init(a.grid); CHECK(v.Occupied() == 3375, "occupied %d", v.Occupied()); }
    // 改ざん: 一時ディレクトリへコピーして1バイト変更
    fs::path tmp = fs::temp_directory_path() / "r13_sidecar_test"; fs::remove_all(tmp); fs::create_directories(tmp);
    for (const char* n : {"crate.destruct.json", "crate.glb", "crate.vgrid"}) fs::copy_file(fs::path(dir) / n, tmp / n);
    { LoadedAsset ok = LoadSidecar((tmp / "crate.destruct.json").string()); CHECK(ok.ok, "copy loads"); }
    { std::fstream f(tmp / "crate.glb", std::ios::in | std::ios::out | std::ios::binary); f.seekp(40); char c; f.read(&c, 1); f.seekp(40); c ^= 1; f.write(&c, 1); }
    { LoadedAsset bad = LoadSidecar((tmp / "crate.destruct.json").string()); CHECK(!bad.ok && bad.err.find("GLB") != std::string::npos, "tampered GLB must be rejected (%s)", bad.err.c_str()); }
    fs::copy_file(fs::path(dir) / "crate.glb", tmp / "crate.glb", fs::copy_options::overwrite_existing);
    { std::fstream f(tmp / "crate.vgrid", std::ios::in | std::ios::out | std::ios::binary); f.seekp(30); char c = 0x7f; f.write(&c, 1); }
    { LoadedAsset bad = LoadSidecar((tmp / "crate.destruct.json").string()); CHECK(!bad.ok, "tampered vgrid must be rejected"); }
    fs::remove(tmp / "crate.vgrid");
    { LoadedAsset bad = LoadSidecar((tmp / "crate.destruct.json").string()); CHECK(!bad.ok, "missing vgrid must be rejected"); }
    { LoadedAsset none = LoadSidecar((tmp / "nothing.destruct.json").string()); CHECK(!none.ok, "missing sidecar -> static"); }
    fs::remove_all(tmp);
    std::printf(g_fail ? "FAILED (%d)\n" : "destructible_sidecar_test OK\n", g_fail);
    return g_fail ? 1 : 0;
}
