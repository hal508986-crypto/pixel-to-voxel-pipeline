// R13 破壊デモ: 既存の高品質GLB（サイドカー付き）を、見た目を保ったまま 破壊・崩落・復元 できる C++/raylib ビューワー。
//  - 未破壊は静的GLB（voxel_lit シェーダ）。初回ダメージで対象個体だけを動的チャンクメッシュへ昇格（--compare で昇格前後を画素比較）。
//  - サイドカーが無い/不一致なら静的GLBのまま（破壊操作は無効）。
//  - 環境VFX: 既存 envfx_precipitation.h の雨評価を再利用（崩れた屋根の穴からは雨が通る）。
// 操作: 左クリック=小ダメージ / 右クリック=大爆発 / C=水平全断 / U=1手戻す / R=全復元 / TAB=次のアセット / W=雨 / Q,E=回転 / F2=スクショ
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <filesystem>
#include <map>
#include <sstream>

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#include "destructible_phys.h"
#include "destructible_sidecar.h"
#include "envfx_precipitation.h"

namespace fs = std::filesystem;
using namespace r13;

namespace {

struct Options {
    std::string assetDir, shaderDir = "viewer/shaders", out = "outputs/r13/demo";
    std::vector<std::string> assets;
    bool headless = false, compare = false, bench = false;
    std::string script, shotPrefix;
    int width = 1280, height = 720;
    double az = 40.0, el = 30.0;
};

double NowMs() { return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now().time_since_epoch()).count(); }
uint32_t Hash32(uint32_t v) { v ^= v >> 16; v *= 0x7feb352dU; v ^= v >> 15; v *= 0x846ca68bU; return v ^ (v >> 16); }
double Unit(uint32_t v) { return double(Hash32(v)) / 4294967296.0; }

Model ModelFromMesh(const MeshData& md, Shader shader) {
    Mesh mesh{};
    mesh.vertexCount = int(md.pos.size() / 3);
    mesh.triangleCount = int(md.idx.size() / 3);
    mesh.vertices = (float*)RL_MALLOC(md.pos.size() * sizeof(float));
    mesh.normals = (float*)RL_MALLOC(md.nrm.size() * sizeof(float));
    mesh.texcoords = (float*)RL_CALLOC(size_t(mesh.vertexCount) * 2, sizeof(float));
    mesh.colors = (unsigned char*)RL_MALLOC(md.col.size());
    mesh.indices = (unsigned short*)RL_MALLOC(md.idx.size() * sizeof(unsigned short));
    std::memcpy(mesh.vertices, md.pos.data(), md.pos.size() * sizeof(float));
    std::memcpy(mesh.normals, md.nrm.data(), md.nrm.size() * sizeof(float));
    std::memcpy(mesh.colors, md.col.data(), md.col.size());
    std::memcpy(mesh.indices, md.idx.data(), md.idx.size() * sizeof(unsigned short));
    UploadMesh(&mesh, false);
    Model m = LoadModelFromMesh(mesh);
    m.materials[0].shader = shader;
    return m;
}

void FreeModel(Model& m) {
    if (m.meshCount == 0) return;
    for (int i = 0; i < m.materialCount; ++i) m.materials[i].shader = Shader{rlGetShaderIdDefault(), rlGetShaderLocsDefault()};
    UnloadModel(m); m = Model{};
}

struct Debris { PhysBody pb; Model model{}; int step = 0; double born = 0; };
struct Dust { Vector3 p, v; Color c; float life, max; };

struct Asset {
    LoadedAsset a; Volume vol; Model stat{}; bool promoted = false, fallback = false;
    std::map<std::array<int, 3>, std::pair<Model, int>> chunks;   // モデル, 面数
    std::vector<Debris> debris; std::vector<Dust> dust;
    PhysWorld phys;
    std::string name; uint64_t hash0 = 0; int occ0 = 0; double lastRemeshMs = 0, lastStepMs = 0;
    long chunkUpdates = 0; int removedTotal = 0, detachedTotal = 0, particleTotal = 0, bodiesTotal = 0;
    Vector3 center{};
    float extent = 3.0f;
};

struct App {
    Options opt; Shader lit{}; int locLight = -1, locEnable = -1, locCel = -1, locShadow = -1;
    std::vector<Asset> assets; int cur = 0; bool rain = false; double rainIntensity = 0.0, simTime = 0;
    bool cel = false; double az = 40, el = 30; std::string toast; double toastT = 0;
    std::vector<double> frameMs;
};

void Toast(App& app, const std::string& s) { app.toast = s; app.toastT = 3.0; std::printf("[r13] %s\n", s.c_str()); }

void SetupShader(App& app) {
    std::string vs = app.opt.shaderDir + "/voxel_lit.vs", fsp = app.opt.shaderDir + "/voxel_lit.fs";
    app.lit = LoadShader(vs.c_str(), fsp.c_str());
    app.lit.locs[SHADER_LOC_MATRIX_MVP] = GetShaderLocation(app.lit, "mvp");
    app.lit.locs[SHADER_LOC_MATRIX_MODEL] = GetShaderLocation(app.lit, "matModel");
    app.locLight = GetShaderLocation(app.lit, "lightDir"); app.locEnable = GetShaderLocation(app.lit, "enableLighting");
    app.locCel = GetShaderLocation(app.lit, "celShading"); app.locShadow = GetShaderLocation(app.lit, "enableShadow");
    Vector3 l = Vector3Normalize({0.48f, 0.85f, 0.55f}); float ld[3] = {l.x, l.y, l.z};
    int on = 1, off = 0; int skin = 0;
    SetShaderValue(app.lit, app.locLight, ld, SHADER_UNIFORM_VEC3);
    SetShaderValue(app.lit, app.locEnable, &on, SHADER_UNIFORM_INT);
    SetShaderValue(app.lit, app.locCel, &off, SHADER_UNIFORM_INT);
    SetShaderValue(app.lit, app.locShadow, &off, SHADER_UNIFORM_INT);
    SetShaderValue(app.lit, GetShaderLocation(app.lit, "useSkinning"), &skin, SHADER_UNIFORM_INT);
}

bool LoadAsset(App& app, const std::string& name) {
    Asset as; as.name = name;
    std::string json = app.opt.assetDir + "/" + name + ".destruct.json";
    as.a = LoadSidecar(json);
    std::string glb = app.opt.assetDir + "/" + name + ".glb";
    if (!as.a.ok) {
        as.fallback = true; Toast(app, name + ": sidecar rejected -> static fallback (" + as.a.err + ")");
        if (!fs::exists(glb)) return false;
    } else glb = as.a.glbPath;
    as.stat = LoadModel(glb.c_str());
    for (int i = 0; i < as.stat.materialCount; ++i) {
        as.stat.materials[i].shader = app.lit;
        if (as.stat.materials[i].maps[MATERIAL_MAP_ALBEDO].texture.id) SetTextureFilter(as.stat.materials[i].maps[MATERIAL_MAP_ALBEDO].texture, TEXTURE_FILTER_POINT);
    }
    BoundingBox bb = GetModelBoundingBox(as.stat);
    as.center = Vector3Scale(Vector3Add(bb.min, bb.max), 0.5f);
    as.extent = std::max({bb.max.x - bb.min.x, bb.max.y - bb.min.y, bb.max.z - bb.min.z});
    if (as.a.ok) {
        as.vol.Init(as.a.grid); as.hash0 = as.vol.Hash(); as.occ0 = as.vol.Occupied();
        as.phys.vol = &as.vol; as.phys.wm = as.a.wm; as.phys.tileVox = as.a.tileVox; as.phys.groundY = 0.0;
    }
    app.assets.push_back(std::move(as));
    return true;
}

// ボリュームの参照が vector 再配置で無効にならないよう、読み込み後に結び直す。
void Rebind(App& app) { for (auto& as : app.assets) if (as.a.ok) as.phys.vol = &as.vol; }

void RemeshChunk(App& app, Asset& as, int cx, int cy, int cz) {
    MeshData md; MeshChunk(as.vol, as.a.palette, as.a.wm, cx, cy, cz, md, false);
    auto& slot = as.chunks[{cx, cy, cz}];
    FreeModel(slot.first);
    slot.second = md.FaceCount();
    if (md.FaceCount() > 0) slot.first = ModelFromMesh(md, app.lit);
    ++as.chunkUpdates;
}

void Promote(App& app, Asset& as) {
    if (as.promoted || as.fallback) return;
    double t0 = NowMs();
    for (int cz = 0; cz < ChunkCount(as.vol.sz); ++cz) for (int cy = 0; cy < ChunkCount(as.vol.sy); ++cy) for (int cx = 0; cx < ChunkCount(as.vol.sx); ++cx)
        RemeshChunk(app, as, cx, cy, cz);
    as.promoted = true;
    Toast(app, as.name + ": promoted to dynamic chunks (" + std::to_string(int(NowMs() - t0)) + " ms, " + std::to_string(as.chunks.size()) + " chunks)");
}

V3 VoxelCenterWorld(const Asset& as, int idx) {
    int x = idx % as.vol.sx, y = (idx / as.vol.sx) % as.vol.sy, z = idx / (as.vol.sx * as.vol.sy);
    return as.phys.BoundaryToWorld(x + 0.5, y + 0.5, z + 0.5);
}

void SpawnDebris(App& app, Asset& as, const Record& rec, const Event& e) {
    FragmentSet fs = BuildFragments(as.vol, rec.detached, rec.detachedPayload, as.a.tileVox);
    V3 blast = as.phys.BoundaryToWorld(e.c[0] / 4.0 + 0.5, e.c[1] / 4.0 + 0.5, e.c[2] / 4.0 + 0.5);
    int step = int(as.vol.log.size());
    for (size_t b = 0; b < fs.bodies.size(); ++b) {
        Debris d; d.step = step; d.born = app.simTime;
        d.pb = as.phys.MakeBody(fs.bodies[b], int(b));
        V3 out = d.pb.pos - blast; double l = std::sqrt(Dot(out, out)) + 1e-6;
        d.pb.v = out * (0.8 / l); d.pb.v.y += 0.5;
        // 局所メッシュ（COM基準）
        const Body& body = fs.bodies[b];
        std::unordered_map<uint64_t, uint8_t> vox;
        auto key = [](int x, int y, int z) { return (uint64_t(x + 1) << 40) ^ (uint64_t(y + 1) << 20) ^ uint64_t(z + 1); };
        for (size_t i = 0; i < body.coords.size(); ++i) vox[key(body.coords[i][0], body.coords[i][1], body.coords[i][2])] = body.visual[i];
        auto at = [&](int x, int y, int z) -> int { auto it = vox.find(key(x, y, z)); return it == vox.end() ? 0 : it->second; };
        int lo[3] = {1 << 30, 1 << 30, 1 << 30}, hi[3] = {-1, -1, -1};
        for (auto& c : body.coords) for (int a = 0; a < 3; ++a) { lo[a] = std::min(lo[a], c[a]); hi[a] = std::max(hi[a], c[a]); }
        float shift[3] = {float(d.pb.comWorld0.x), float(d.pb.comWorld0.y), float(d.pb.comWorld0.z)};
        MeshData md; MeshRegion(at, as.a.palette, as.a.wm, lo[0], hi[0] + 1, lo[1], hi[1] + 1, lo[2], hi[2] + 1, md, false, shift);
        if (md.pos.size() / 3 > 65000) { std::printf("[r13] body mesh too large, skipped\n"); continue; }
        d.model = ModelFromMesh(md, app.lit);
        as.debris.push_back(std::move(d));
    }
    // 演出層: 降格粒子＋ダメージで砕けた破片（上限つき）
    auto addDust = [&](int idx, uint8_t vis, uint32_t salt) {
        V3 p = VoxelCenterWorld(as, idx);
        uint32_t h = Hash32(uint32_t(idx) * 2654435761u ^ salt);
        Dust du; du.p = {float(p.x), float(p.y), float(p.z)};
        du.v = {float((Unit(h) - 0.5) * 2.0), float(0.5 + Unit(h + 1) * 2.0), float((Unit(h + 2) - 0.5) * 2.0)};
        const auto& c = as.a.palette.rgb[vis]; du.c = {c[0], c[1], c[2], 255}; du.max = du.life = float(1.2 + Unit(h + 3) * 1.2);
        as.dust.push_back(du);
    };
    for (size_t i = 0; i < fs.particleIdx.size(); ++i) if (i % std::max<size_t>(1, fs.particleIdx.size() / 400) == 0) addDust(fs.particleIdx[i], fs.particleVisual[i], 11);
    size_t stride = std::max<size_t>(1, rec.removedByDamage.size() / 160);
    for (size_t i = 0; i < rec.removedByDamage.size(); i += stride) addDust(rec.removedByDamage[i], rec.prior.at(rec.removedByDamage[i])[0], 7);
    as.particleTotal += int(fs.particleIdx.size()); as.bodiesTotal += int(fs.bodies.size());
    if ((int)as.dust.size() > 4000) as.dust.erase(as.dust.begin(), as.dust.begin() + (as.dust.size() - 4000));
    while ((int)as.debris.size() > 96) { FreeModel(as.debris.front().model); as.debris.erase(as.debris.begin()); }
}

void ApplyEvent(App& app, Asset& as, const Event& e) {
    if (as.fallback) { Toast(app, "static fallback: destruction disabled"); return; }
    Promote(app, as);
    double t0 = NowMs();
    const Record& rec = as.vol.Step(e);
    double t1 = NowMs();
    for (const auto& ch : rec.dirtyChunks) RemeshChunk(app, as, ch[0], ch[1], ch[2]);
    as.lastRemeshMs = NowMs() - t1; as.lastStepMs = t1 - t0;
    as.removedTotal += int(rec.removedByDamage.size());
    long det = 0; for (auto& c : rec.detached) det += long(c.size());
    as.detachedTotal += int(det);
    SpawnDebris(app, as, rec, e);
    as.phys.Wake();
    char b[160]; std::snprintf(b, sizeof b, "hit: removed %zu, detached %ld in %zu comps (step %.1f ms, remesh %.2f ms/%zu chunks)", rec.removedByDamage.size(), det, rec.detached.size(), as.lastStepMs, as.lastRemeshMs, rec.dirtyChunks.size());
    Toast(app, b);
}

void UndoOne(App& app, Asset& as) {
    if (!as.promoted || as.vol.log.empty()) return;
    int step = int(as.vol.log.size());
    std::vector<std::array<int, 3>> dirty;
    as.vol.Undo(&dirty);
    for (auto& ch : dirty) RemeshChunk(app, as, ch[0], ch[1], ch[2]);
    for (size_t i = as.debris.size(); i-- > 0;) if (as.debris[i].step == step) { FreeModel(as.debris[i].model); as.debris.erase(as.debris.begin() + i); }
    as.phys.Wake();
    Toast(app, "undo -> " + std::to_string(as.vol.log.size()) + " steps left");
}

void RestoreAll(App& app, Asset& as) {
    while (!as.vol.log.empty()) UndoOne(app, as);
    for (auto& d : as.debris) FreeModel(d.model);
    as.debris.clear(); as.dust.clear();
    char b[160]; std::snprintf(b, sizeof b, "restored: hash %016llx (initial %016llx) %s, occupied %d/%d", (unsigned long long)as.vol.Hash(), (unsigned long long)as.hash0, as.vol.Hash() == as.hash0 ? "MATCH" : "MISMATCH", as.vol.Occupied(), as.occ0);
    Toast(app, b);
}

// ボリュームDDA: ワールド光線 → 最初の固体セル（添字）
bool PickVoxel(const Asset& as, Ray ray, int cell[3]) {
    const WorldMap& wm = as.a.wm;
    double o[3] = {ray.position.x * wm.T + wm.hx, wm.hy - ray.position.z * wm.T, ray.position.y * wm.T + wm.zOrigin};
    double d[3] = {ray.direction.x * wm.T, -ray.direction.z * wm.T, ray.direction.y * wm.T};
    int dims[3] = {as.vol.sx, as.vol.sy, as.vol.sz};
    double t0 = 0, t1 = 1e9;
    for (int a = 0; a < 3; ++a) {
        if (std::fabs(d[a]) < 1e-12) { if (o[a] < 0 || o[a] > dims[a]) return false; continue; }
        double ta = (0 - o[a]) / d[a], tb = (dims[a] - o[a]) / d[a]; if (ta > tb) std::swap(ta, tb);
        t0 = std::max(t0, ta); t1 = std::min(t1, tb);
    }
    if (t0 > t1) return false;
    double p[3]; for (int a = 0; a < 3; ++a) p[a] = o[a] + d[a] * (t0 + 1e-6);
    int c[3], step[3]; double tmax[3], tdelta[3];
    for (int a = 0; a < 3; ++a) {
        c[a] = std::min(dims[a] - 1, std::max(0, int(std::floor(p[a]))));
        step[a] = d[a] > 0 ? 1 : -1;
        double next = d[a] > 0 ? c[a] + 1 : c[a];
        tmax[a] = std::fabs(d[a]) < 1e-12 ? 1e30 : (next - p[a]) / d[a]; tdelta[a] = std::fabs(d[a]) < 1e-12 ? 1e30 : std::fabs(1.0 / d[a]);
    }
    for (int it = 0; it < 4096; ++it) {
        if (as.vol.Solid(c[0], c[1], c[2])) { std::memcpy(cell, c, sizeof c); return true; }
        int a = tmax[0] < tmax[1] ? (tmax[0] < tmax[2] ? 0 : 2) : (tmax[1] < tmax[2] ? 1 : 2);
        c[a] += step[a]; tmax[a] += tdelta[a];
        if (c[a] < 0 || c[a] >= dims[a]) return false;
    }
    return false;
}

Camera3D MakeCamera(const Asset& as, double az, double el) {
    Camera3D cam{};
    double r = 30.0, a = az * DEG2RAD, e = el * DEG2RAD;
    cam.target = as.center;
    cam.position = {float(as.center.x + r * std::cos(e) * std::sin(a)), float(as.center.y + r * std::sin(e)), float(as.center.z + r * std::cos(e) * std::cos(a))};
    cam.up = {0, 1, 0}; cam.projection = CAMERA_ORTHOGRAPHIC; cam.fovy = as.extent * 1.45f;
    return cam;
}

void Simulate(App& app, Asset& as, double dt) {
    app.simTime += dt;
    if (!as.promoted) return;
    as.phys.Step(dt);
    for (auto& d : as.debris) (void)d;
    for (auto& p : as.dust) {
        p.life -= float(dt); p.v.y += float(-9.81 * dt); p.p = Vector3Add(p.p, Vector3Scale(p.v, float(dt)));
        if (p.p.y < 0.0f) { p.p.y = 0.0f; p.v = Vector3Scale(p.v, 0.3f); }
    }
    as.dust.erase(std::remove_if(as.dust.begin(), as.dust.end(), [](const Dust& d) { return d.life <= 0; }), as.dust.end());
}

void DrawAsset(App& app, Asset& as, bool forceStatic = false, bool forceDynamic = false) {
    bool dyn = (as.promoted && !forceStatic) || forceDynamic;
    if (!dyn) { DrawModel(as.stat, {0, 0, 0}, 1.0f, WHITE); return; }
    for (auto& kv : as.chunks) if (kv.second.second > 0) DrawModel(kv.second.first, {0, 0, 0}, 1.0f, WHITE);
    for (auto& d : as.debris) {
        if (d.model.meshCount == 0) continue;
        Quaternion q{float(d.pb.q.x), float(d.pb.q.y), float(d.pb.q.z), float(d.pb.q.w)};
        d.model.transform = MatrixMultiply(QuaternionToMatrix(q), MatrixTranslate(float(d.pb.pos.x), float(d.pb.pos.y), float(d.pb.pos.z)));
        DrawModel(d.model, {0, 0, 0}, 1.0f, WHITE);
    }
    float s = 1.6f / float(as.a.tileVox);
    for (auto& p : as.dust) { Color c = p.c; c.a = (unsigned char)(255 * std::max(0.0f, p.life / p.max)); DrawCube(p.p, s, s, s, c); }
}

void DrawRain(App& app, Asset& as) {
    if (app.rainIntensity <= 0.0) return;
    auto rain = envfx::EvaluateRain(1234u, app.simTime, as.center.x, as.center.z, app.rainIntensity, 0.3, 0.1, 1.0);
    for (const auto& p : rain) {
        double rx = p.x - as.center.x, rz = p.z - as.center.z;
        if (std::fabs(rx) > as.extent * 0.9 || std::fabs(rz) > as.extent * 0.9) continue;
        int cell[3];
        if (as.promoted && as.phys.SolidAtWorld({p.x, p.y, p.z}, cell)) continue;  // 残った屋根・壁で雨を遮る（穴からは通る）
        if (!as.promoted && p.y < as.extent * 0.0) continue;
        Color c{190, 215, 255, (unsigned char)(160 * p.alpha)};
        DrawLine3D({p.x, p.y, p.z}, {p.x + p.tiltX, p.y - p.length, p.z + p.tiltZ}, c);
    }
}

void DrawScene(App& app, Asset& as, Camera3D cam, bool staticOnly = false, bool dynamicOnly = false) {
    BeginMode3D(cam);
    DrawAsset(app, as, staticOnly, dynamicOnly);
    DrawRain(app, as);
    EndMode3D();
}

struct ScriptStep { std::string cmd; std::vector<double> a; std::string s; };

std::vector<ScriptStep> ParseScript(const std::string& text) {
    std::vector<ScriptStep> out; std::stringstream ss(text); std::string tok;
    while (std::getline(ss, tok, ';')) {
        if (tok.empty()) continue;
        ScriptStep st; size_t eq = tok.find('=');
        st.cmd = tok.substr(0, eq);
        if (eq != std::string::npos) {
            std::string val = tok.substr(eq + 1); std::stringstream vs(val); std::string v;
            while (std::getline(vs, v, ',')) { char* e; double x = std::strtod(v.c_str(), &e); if (e != v.c_str()) st.a.push_back(x); else st.s = v; }
        }
        out.push_back(st);
    }
    return out;
}

Event SphereAtFraction(const Asset& as, double fx, double fy, double fz, double r, double power) {
    return SphereEvent(fx * (as.vol.sx - 1), fy * (as.vol.sy - 1), fz * (as.vol.sz - 1), r, int64_t(power));
}

void SaveShot(RenderTexture2D rt, const std::string& path) {
    Image img = LoadImageFromTexture(rt.texture); ImageFlipVertical(&img);
    fs::create_directories(fs::path(path).parent_path());
    ExportImage(img, path.c_str()); UnloadImage(img);
}

void DrawHud(App& app, Asset& as, int W) {
    DrawRectangle(0, 0, W, 112, {0, 0, 0, 150});
    char b[256];
    std::snprintf(b, sizeof b, "%s  [%s]  occupied %d/%d  steps %zu  hash %016llx", as.name.c_str(), as.fallback ? "STATIC FALLBACK" : (as.promoted ? "DYNAMIC chunks" : "static GLB (sidecar ok)"),
                  as.a.ok ? as.vol.Occupied() : 0, as.occ0, as.vol.log.size(), (unsigned long long)(as.a.ok ? as.vol.Hash() : 0));
    DrawText(b, 10, 8, 18, WHITE);
    std::snprintf(b, sizeof b, "bodies %zu (active %d)  dust %zu  chunks %zu  last step %.1f ms / remesh %.2f ms  rain %.1f  fps %d", as.debris.size(), as.phys.Active(), as.dust.size(), as.chunks.size(), as.lastStepMs, as.lastRemeshMs, app.rainIntensity, GetFPS());
    DrawText(b, 10, 32, 18, LIGHTGRAY);
    DrawText("LMB hit | RMB blast | C cut | U undo | R restore | TAB asset | W rain | Q/E rotate | F2 shot", 10, 56, 16, GRAY);
    if (app.toastT > 0) DrawText(app.toast.c_str(), 10, 84, 18, YELLOW);
}

int RunCompare(App& app) {
    // 昇格前の静的GLB と 昇格後の動的メッシュ（同一占有）を 同一カメラで描き、画素差を測る。
    fs::create_directories(app.opt.out);
    RenderTexture2D rt = LoadRenderTexture(app.opt.width, app.opt.height);
    int fails = 0; std::string json = "[\n";
    for (auto& as : app.assets) {
        if (as.fallback) continue;
        Promote(app, as);
        for (double az : {45.0, 135.0, 225.0, 315.0, 0.0}) {
            Camera3D cam = MakeCamera(as, az, 30.0);
            Image imgs[2];
            for (int k = 0; k < 2; ++k) {
                BeginTextureMode(rt); ClearBackground({40, 44, 52, 255}); DrawScene(app, as, cam, k == 0, k == 1); EndTextureMode();
                imgs[k] = LoadImageFromTexture(rt.texture);
            }
            Color* a = LoadImageColors(imgs[0]); Color* b = LoadImageColors(imgs[1]);
            const int w = imgs[0].width, h = imgs[0].height;
            long n = long(w) * h, diff = 0, covered = 0, interior = 0; int maxd = 0;
            auto same = [&](long i, long j) { return a[i].r == a[j].r && a[i].g == a[j].g && a[i].b == a[j].b; };
            for (long i = 0; i < n; ++i) {
                bool bg = a[i].r == 40 && a[i].g == 44 && a[i].b == 52; if (!bg) ++covered;
                int d = std::max({std::abs(a[i].r - b[i].r), std::abs(a[i].g - b[i].g), std::abs(a[i].b - b[i].b)});
                if (d == 0) continue;
                ++diff; maxd = std::max(maxd, d);
                // 静的側の8近傍がすべて同色なら「面の内部」。面の境界(エッジ)の1px差はラスタライズの同点規則による。
                int x = int(i % w), y = int(i / w); bool edge = (x == 0 || y == 0 || x == w - 1 || y == h - 1);
                for (int dy = -1; dy <= 1 && !edge; ++dy) for (int dx = -1; dx <= 1; ++dx) if ((dx || dy) && !same(i, i + dy * w + dx)) { edge = true; break; }
                if (!edge) ++interior;
            }
            double ratio = covered ? double(diff) / double(covered) : 0.0;
            std::printf("[compare] %s az=%.0f covered=%ld diff_px=%ld (%.4f%%) interior_diff=%ld max_channel_diff=%d\n", as.name.c_str(), az, covered, diff, ratio * 100.0, interior, maxd);
            char buf[320]; std::snprintf(buf, sizeof buf, "  {\"asset\":\"%s\",\"azimuth\":%.0f,\"covered_px\":%ld,\"diff_px\":%ld,\"interior_diff_px\":%ld,\"max_channel_diff\":%d},\n", as.name.c_str(), az, covered, diff, interior, maxd);
            json += buf; if (interior > 0 || ratio > 2e-3) ++fails;
            if (az == 45.0 || az == 0.0) {
                ImageFlipVertical(&imgs[0]); ImageFlipVertical(&imgs[1]);
                ExportImage(imgs[0], (app.opt.out + "/" + as.name + "_az" + std::to_string(int(az)) + "_static.png").c_str()); ExportImage(imgs[1], (app.opt.out + "/" + as.name + "_az" + std::to_string(int(az)) + "_dynamic.png").c_str());
            }
            UnloadImageColors(a); UnloadImageColors(b); UnloadImage(imgs[0]); UnloadImage(imgs[1]);
        }
    }
    if (json.size() > 3) json.erase(json.size() - 2, 1);
    json += "]\n";
    FILE* f = std::fopen((app.opt.out + "/compare.json").c_str(), "wb"); if (f) { std::fwrite(json.data(), 1, json.size(), f); std::fclose(f); }
    std::printf("[compare] %s\n", fails ? "GATE FAILED (interior diff or >0.2% edge diff)" : "GATE PASSED: no interior diffs, edge diffs <=0.2% of covered pixels");
    return fails ? 1 : 0;
}

}  // namespace

int main(int argc, char** argv) {
    App app; Options& o = app.opt;
    std::string assetsArg;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i]; auto next = [&]() { return i + 1 < argc ? std::string(argv[++i]) : std::string(); };
        if (a == "--asset-dir") o.assetDir = next(); else if (a == "--assets") assetsArg = next(); else if (a == "--shaders") o.shaderDir = next();
        else if (a == "--out") o.out = next(); else if (a == "--headless") o.headless = true; else if (a == "--compare") o.compare = true;
        else if (a == "--script") o.script = next(); else if (a == "--shot-prefix") o.shotPrefix = next(); else if (a == "--bench") o.bench = true;
        else if (a == "--size") { std::sscanf(next().c_str(), "%dx%d", &o.width, &o.height); }
        else if (a == "--az") o.az = std::atof(next().c_str()); else if (a == "--el") o.el = std::atof(next().c_str());
    }
    if (o.assetDir.empty() || assetsArg.empty()) { std::printf("usage: destructible_demo --asset-dir DIR --assets crate,cottage_s [--shaders viewer/shaders] [--compare] [--headless --script \"...\" --shot-prefix P]\n"); return 2; }
    { std::stringstream ss(assetsArg); std::string t; while (std::getline(ss, t, ',')) o.assets.push_back(t); }
    app.az = o.az; app.el = o.el;
    SetTraceLogLevel(LOG_WARNING);
    if (o.headless) SetConfigFlags(FLAG_WINDOW_HIDDEN);
    InitWindow(o.width, o.height, "R13 destructible voxel demo");
    SetTargetFPS(o.headless ? 0 : 60);
    SetupShader(app);
    app.assets.reserve(o.assets.size());
    for (auto& n : o.assets) LoadAsset(app, n);
    Rebind(app);
    if (app.assets.empty()) { std::printf("no assets\n"); CloseWindow(); return 1; }
    int rc = 0;
    RenderTexture2D rt = LoadRenderTexture(o.width, o.height);
    if (o.compare) rc = RunCompare(app);
    else if (!o.script.empty()) {
        // スクリプト実行（決定論）: 1フレーム = 1/60秒（物理は1/120×2）
        Asset& as = app.assets[0]; auto steps = ParseScript(o.script);
        std::vector<double> frameMs, stepMs;
        auto advance = [&](double sec) {
            int frames = int(std::ceil(sec * 60.0));
            for (int f = 0; f < frames; ++f) {
                double t0 = NowMs(); Simulate(app, as, 1.0 / 120); Simulate(app, as, 1.0 / 120);
                BeginTextureMode(rt); ClearBackground({40, 44, 52, 255}); DrawScene(app, as, MakeCamera(as, app.az, app.el)); DrawHud(app, as, o.width); EndTextureMode();
                frameMs.push_back(NowMs() - t0); app.toastT -= 1.0 / 60;
            }
        };
        advance(0.2);
        for (auto& st : steps) {
            if (st.cmd == "wait") advance(st.a.empty() ? 1.0 : st.a[0]);
            else if (st.cmd == "hit" && st.a.size() >= 5) ApplyEvent(app, as, SphereAtFraction(as, st.a[0], st.a[1], st.a[2], st.a[3], st.a[4]));
            else if (st.cmd == "cut" && !st.a.empty()) ApplyEvent(app, as, BoxEvent(as.vol.sx / 2.0, as.vol.sy / 2.0, st.a[0] * (as.vol.sz - 1), as.vol.sx, as.vol.sy, st.a.size() > 1 ? st.a[1] : 1.0, 100000));
            else if (st.cmd == "undo") UndoOne(app, as);
            else if (st.cmd == "restore") RestoreAll(app, as);
            else if (st.cmd == "rain" && !st.a.empty()) app.rainIntensity = st.a[0];
            else if (st.cmd == "az" && !st.a.empty()) app.az = st.a[0];
            else if (st.cmd == "shot") { advance(0.05); SaveShot(rt, o.shotPrefix + "_" + st.s + ".png"); }
        }
        std::sort(frameMs.begin(), frameMs.end());
        if (!frameMs.empty()) std::printf("[bench] %s frames=%zu sim+render(offscreen) p50=%.2f p95=%.2f p99=%.2f max=%.2f ms | bodies=%d dust=%zu removed=%d detached=%d particles=%d chunkUpdates=%ld\n",
            as.name.c_str(), frameMs.size(), frameMs[frameMs.size() / 2], frameMs[size_t(frameMs.size() * 0.95)], frameMs[size_t(frameMs.size() * 0.99)], frameMs.back(), as.bodiesTotal, as.dust.size(), as.removedTotal, as.detachedTotal, as.particleTotal, as.chunkUpdates);
        std::printf("[final] %s occupied %d/%d hash %016llx initial %016llx\n", as.name.c_str(), as.vol.Occupied(), as.occ0, (unsigned long long)as.vol.Hash(), (unsigned long long)as.hash0);
    } else {
        double acc = 0;
        while (!WindowShouldClose()) {
            double dt = std::min(0.05, double(GetFrameTime())); acc += dt; app.toastT -= float(dt);
            Asset& as = app.assets[app.cur];
            if (IsKeyPressed(KEY_TAB)) { app.cur = (app.cur + 1) % int(app.assets.size()); continue; }
            if (IsKeyDown(KEY_Q)) app.az -= 60 * dt; if (IsKeyDown(KEY_E)) app.az += 60 * dt;
            if (IsKeyPressed(KEY_W)) app.rainIntensity = app.rainIntensity > 0 ? 0.0 : 0.7;
            if (IsKeyPressed(KEY_U)) UndoOne(app, as);
            if (IsKeyPressed(KEY_R)) RestoreAll(app, as);
            if (IsKeyPressed(KEY_C) && !as.fallback) { Ray r = GetMouseRay(GetMousePosition(), MakeCamera(as, app.az, app.el)); int c[3]; if (PickVoxel(as, r, c)) ApplyEvent(app, as, BoxEvent(as.vol.sx / 2.0, as.vol.sy / 2.0, c[2], as.vol.sx, as.vol.sy, 1.0, 100000)); }
            bool lmb = IsMouseButtonPressed(MOUSE_BUTTON_LEFT), rmb = IsMouseButtonPressed(MOUSE_BUTTON_RIGHT);
            if ((lmb || rmb) && !as.fallback) {
                Ray r = GetMouseRay(GetMousePosition(), MakeCamera(as, app.az, app.el)); int c[3];
                if (PickVoxel(as, r, c)) ApplyEvent(app, as, lmb ? SphereEvent(c[0], c[1], c[2], 3.0, 600) : SphereEvent(c[0], c[1], c[2], 9.0, 100000));
            }
            while (acc >= 1.0 / 120) { Simulate(app, as, 1.0 / 120); acc -= 1.0 / 120; }
            BeginTextureMode(rt); ClearBackground({40, 44, 52, 255}); DrawScene(app, as, MakeCamera(as, app.az, app.el)); DrawHud(app, as, o.width); EndTextureMode();
            BeginDrawing(); DrawTextureRec(rt.texture, {0, 0, float(o.width), -float(o.height)}, {0, 0}, WHITE); EndDrawing();
            if (IsKeyPressed(KEY_F2)) SaveShot(rt, o.out + "/screenshot_" + as.name + ".png");
        }
    }
    CloseWindow();
    return rc;
}
