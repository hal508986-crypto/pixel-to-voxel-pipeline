// R13 簡易剛体（raylib/外部物理非依存）: 破片(剛体)と 静的ボクセル/地面 の接触のみ。破片同士は衝突しない。
// 接触は「破片表面サンプル点 vs 静的ボリュームの占有」。逐次インパルス(摩擦・反発)＋位置補正、スリープ。決定論(固定dt)。
// Jolt等の採否判断のための基準実装でもある（docs の実測参照）。
#pragma once
#include <algorithm>
#include <array>
#include <cmath>
#include <unordered_set>
#include <vector>

#include "destructible_frag.h"
#include "destructible_mesh.h"

namespace r13 {

struct V3 { double x = 0, y = 0, z = 0; };
inline V3 operator+(V3 a, V3 b) { return {a.x + b.x, a.y + b.y, a.z + b.z}; }
inline V3 operator-(V3 a, V3 b) { return {a.x - b.x, a.y - b.y, a.z - b.z}; }
inline V3 operator*(V3 a, double s) { return {a.x * s, a.y * s, a.z * s}; }
inline double Dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline V3 Cross(V3 a, V3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
struct Quat { double w = 1, x = 0, y = 0, z = 0; };
inline Quat Mul(Quat a, Quat b) {
    return {a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z, a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
            a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x, a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w};
}
inline V3 Rotate(const Quat& q, V3 v) {
    V3 u{q.x, q.y, q.z}; V3 t = Cross(u, v) * 2.0; return v + t * q.w + Cross(u, t);
}
inline Quat Conj(Quat q) { return {q.w, -q.x, -q.y, -q.z}; }

struct Mat3 { double m[3][3] = {}; };
inline V3 MulM(const Mat3& a, V3 v) { return {a.m[0][0] * v.x + a.m[0][1] * v.y + a.m[0][2] * v.z, a.m[1][0] * v.x + a.m[1][1] * v.y + a.m[1][2] * v.z, a.m[2][0] * v.x + a.m[2][1] * v.y + a.m[2][2] * v.z}; }
inline Mat3 Inverse(const Mat3& a) {
    const auto& m = a.m;
    double c00 = m[1][1] * m[2][2] - m[1][2] * m[2][1], c01 = m[1][2] * m[2][0] - m[1][0] * m[2][2], c02 = m[1][0] * m[2][1] - m[1][1] * m[2][0];
    double det = m[0][0] * c00 + m[0][1] * c01 + m[0][2] * c02;
    Mat3 r; double id = 1.0 / det;
    r.m[0][0] = c00 * id; r.m[1][0] = c01 * id; r.m[2][0] = c02 * id;
    r.m[0][1] = (m[0][2] * m[2][1] - m[0][1] * m[2][2]) * id; r.m[1][1] = (m[0][0] * m[2][2] - m[0][2] * m[2][0]) * id; r.m[2][1] = (m[0][1] * m[2][0] - m[0][0] * m[2][1]) * id;
    r.m[0][2] = (m[0][1] * m[1][2] - m[0][2] * m[1][1]) * id; r.m[1][2] = (m[0][2] * m[1][0] - m[0][0] * m[1][2]) * id; r.m[2][2] = (m[0][0] * m[1][1] - m[0][1] * m[1][0]) * id;
    return r;
}

struct PhysBody {
    double mass = 1; Mat3 invIbody;
    V3 pos, v, w; Quat q;
    std::vector<V3> pts;          // COM基準・ボディ局所(メートル)
    bool asleep = false; double sleepT = 0, age = 0;
    int bodyIndex = -1;           // FragmentSet.bodies の添字
    V3 comWorld0;                 // 生成時のCOMワールド位置（描画の原点合わせ）
};

struct PhysWorld {
    const Volume* vol = nullptr; WorldMap wm; int tileVox = 24;
    double groundY = 0, gravity = -9.81, mu = 0.6, restitution = 0.12;
    std::vector<PhysBody> bodies;
    int iterations = 12;

    // ボクセル境界座標→ワールド / ワールド→ボクセル境界座標
    V3 BoundaryToWorld(double bx, double by, double bz) const { float o[3]; wm.ToWorld(float(bx), float(by), float(bz), o); return {o[0], o[1], o[2]}; }
    void WorldToBoundary(V3 p, double b[3]) const { b[0] = p.x * wm.T + wm.hx; b[1] = wm.hy - p.z * wm.T; b[2] = p.y * wm.T + wm.zOrigin; }

    // ボクセル軸→ワールド軸（x→+X, y→-Z, z→+Y）。ベクトル/テンソル回転用。
    static V3 VoxToWorldDir(V3 a) { return {a.x, a.z, -a.y}; }

    PhysBody MakeBody(const Body& b, int bodyIndex, size_t maxPts = 160) const {
        PhysBody pb; pb.bodyIndex = bodyIndex; pb.mass = b.massKg;
        Mat3 P; P.m[0][0] = 1; P.m[1][2] = 1; P.m[2][1] = -1;  // world = P * vox
        Mat3 I, IW;
        for (int a = 0; a < 3; ++a) for (int c = 0; c < 3; ++c) I.m[a][c] = b.inertia[a][c];
        for (int a = 0; a < 3; ++a) for (int c = 0; c < 3; ++c) { double s = 0; for (int k = 0; k < 3; ++k) for (int l = 0; l < 3; ++l) s += P.m[a][k] * I.m[k][l] * P.m[c][l]; IW.m[a][c] = s; }
        pb.invIbody = Inverse(IW);
        V3 comVox{b.com[0] + 0.5, b.com[1] + 0.5, b.com[2] + 0.5};
        pb.pos = BoundaryToWorld(comVox.x, comVox.y, comVox.z); pb.comWorld0 = pb.pos;
        std::unordered_set<uint64_t> set;
        auto key = [](int x, int y, int z) { return (uint64_t(x + 1) << 40) ^ (uint64_t(y + 1) << 20) ^ uint64_t(z + 1); };
        for (auto& c : b.coords) set.insert(key(c[0], c[1], c[2]));
        std::vector<V3> faces;
        static const int D[6][3] = {{-1, 0, 0}, {1, 0, 0}, {0, -1, 0}, {0, 1, 0}, {0, 0, -1}, {0, 0, 1}};
        for (auto& c : b.coords) for (auto& d : D) {
            if (set.count(key(c[0] + d[0], c[1] + d[1], c[2] + d[2]))) continue;
            V3 fp = BoundaryToWorld(c[0] + 0.5 + 0.5 * d[0], c[1] + 0.5 + 0.5 * d[1], c[2] + 0.5 + 0.5 * d[2]);
            faces.push_back(fp - pb.pos);
        }
        size_t stride = std::max<size_t>(1, faces.size() / maxPts);
        for (size_t i = 0; i < faces.size(); i += stride) pb.pts.push_back(faces[i]);
        return pb;
    }

    bool SolidAtWorld(V3 p, int cell[3]) const {
        double b[3]; WorldToBoundary(p, b);
        cell[0] = int(std::floor(b[0])); cell[1] = int(std::floor(b[1])); cell[2] = int(std::floor(b[2]));
        return vol && vol->Solid(cell[0], cell[1], cell[2]);
    }

    struct Contact { V3 r, n; double depth; };

    // 静的ボクセル内の点の押し出し方向（空の隣接面のうち貫入が最小のもの）。
    bool VoxelPush(V3 p, V3& n, double& depth) const {
        int c[3]; if (!SolidAtWorld(p, c)) return false;
        double b[3]; WorldToBoundary(p, b);
        double best = 1e9; int bf = -1;
        static const int D[6][3] = {{-1, 0, 0}, {1, 0, 0}, {0, -1, 0}, {0, 1, 0}, {0, 0, -1}, {0, 0, 1}};
        for (int f = 0; f < 6; ++f) {
            int ax = f / 2, dir = f % 2;
            if (vol->Solid(c[0] + D[f][0], c[1] + D[f][1], c[2] + D[f][2])) continue;
            double d = dir ? (c[ax] + 1 - b[ax]) : (b[ax] - c[ax]);
            if (d < best) { best = d; bf = f; }
        }
        if (bf < 0) { n = {0, 1, 0}; depth = 1.0 / tileVox; return true; }
        int ax = bf / 2; double sg = (bf % 2) ? 1.0 : -1.0;
        V3 nv{0, 0, 0}; (ax == 0 ? nv.x : ax == 1 ? nv.y : nv.z) = sg;
        n = VoxToWorldDir(nv); depth = best / tileVox; return true;
    }

    void Wake() { for (auto& b : bodies) { b.asleep = false; b.sleepT = 0; } }

    void StepBody(PhysBody& b, double dt) {
        b.age += dt;
        b.v.y += gravity * dt;
        b.v = b.v * (1.0 - 0.02 * dt); b.w = b.w * (1.0 - 0.15 * dt);
        // 接触の収集
        std::vector<Contact> cs;
        Mat3 Rm; { // q → 回転行列
            const Quat& q = b.q; double xx = q.x * q.x, yy = q.y * q.y, zz = q.z * q.z, xy = q.x * q.y, xz = q.x * q.z, yz = q.y * q.z, wx = q.w * q.x, wy = q.w * q.y, wz = q.w * q.z;
            Rm.m[0][0] = 1 - 2 * (yy + zz); Rm.m[0][1] = 2 * (xy - wz); Rm.m[0][2] = 2 * (xz + wy);
            Rm.m[1][0] = 2 * (xy + wz); Rm.m[1][1] = 1 - 2 * (xx + zz); Rm.m[1][2] = 2 * (yz - wx);
            Rm.m[2][0] = 2 * (xz - wy); Rm.m[2][1] = 2 * (yz + wx); Rm.m[2][2] = 1 - 2 * (xx + yy); }
        Mat3 invI; { Mat3 t; for (int i = 0; i < 3; ++i) for (int j = 0; j < 3; ++j) { double s = 0; for (int k = 0; k < 3; ++k) s += Rm.m[i][k] * b.invIbody.m[k][j]; t.m[i][j] = s; }
            for (int i = 0; i < 3; ++i) for (int j = 0; j < 3; ++j) { double s = 0; for (int k = 0; k < 3; ++k) s += t.m[i][k] * Rm.m[j][k]; invI.m[i][j] = s; } }
        for (const V3& lp : b.pts) {
            V3 r = Rotate(b.q, lp); V3 p = b.pos + r;
            if (p.y < groundY) cs.push_back({r, {0, 1, 0}, groundY - p.y});
            V3 n; double d;
            if (VoxelPush(p, n, d)) cs.push_back({r, n, d});
        }
        double invM = 1.0 / b.mass;
        // 逐次インパルス（累積インパルスのクランプ）。反発は衝突前の法線速度から決める。バイアスで貫入を速度として解消。
        struct Row { V3 r, n, t1, t2; double kn, k1, k2, accN = 0, acc1 = 0, acc2 = 0, bias = 0; };
        std::vector<Row> rows; rows.reserve(cs.size());
        double slop = 0.25 / tileVox;
        for (const Contact& c : cs) {
            Row w; w.r = c.r; w.n = c.n;
            V3 ref = std::fabs(c.n.y) < 0.9 ? V3{0, 1, 0} : V3{1, 0, 0};
            V3 t1 = Cross(c.n, ref); t1 = t1 * (1.0 / std::sqrt(Dot(t1, t1))); V3 t2 = Cross(c.n, t1);
            w.t1 = t1; w.t2 = t2;
            auto eff = [&](V3 d) { V3 rd = Cross(c.r, d); return 1.0 / (invM + Dot(rd, MulM(invI, rd))); };
            w.kn = eff(c.n); w.k1 = eff(t1); w.k2 = eff(t2);
            double vn0 = Dot(b.v + Cross(b.w, c.r), c.n);
            double bounce = (vn0 < -1.0) ? -restitution * vn0 : 0.0;
            w.bias = std::max(bounce, std::min(2.0, 0.2 / dt * std::max(0.0, c.depth - slop)));
            rows.push_back(w);
        }
        auto apply = [&](const Row& w, V3 d, double j) { V3 imp = d * j; b.v = b.v + imp * invM; b.w = b.w + MulM(invI, Cross(w.r, imp)); };
        for (int it = 0; it < iterations; ++it) for (Row& w : rows) {
            double vt1 = Dot(b.v + Cross(b.w, w.r), w.t1), vt2 = Dot(b.v + Cross(b.w, w.r), w.t2);
            double d1 = -vt1 * w.k1, d2 = -vt2 * w.k2;
            double lim = mu * w.accN;
            double n1 = std::max(-lim, std::min(lim, w.acc1 + d1)), n2 = std::max(-lim, std::min(lim, w.acc2 + d2));
            apply(w, w.t1, n1 - w.acc1); apply(w, w.t2, n2 - w.acc2); w.acc1 = n1; w.acc2 = n2;
            double vn = Dot(b.v + Cross(b.w, w.r), w.n);
            double dn = (w.bias - vn) * w.kn;
            double nn = std::max(0.0, w.accN + dn);
            apply(w, w.n, nn - w.accN); w.accN = nn;
        }
        b.pos = b.pos + b.v * dt;
        Quat dq = Mul({0, b.w.x * dt * 0.5, b.w.y * dt * 0.5, b.w.z * dt * 0.5}, b.q);
        b.q = {b.q.w + dq.w, b.q.x + dq.x, b.q.y + dq.y, b.q.z + dq.z};
        double ql = std::sqrt(b.q.w * b.q.w + b.q.x * b.q.x + b.q.y * b.q.y + b.q.z * b.q.z);
        b.q = {b.q.w / ql, b.q.x / ql, b.q.y / ql, b.q.z / ql};
        double ke = Dot(b.v, b.v) + 0.05 * Dot(b.w, b.w);
        if (ke < 0.02 && !cs.empty()) { b.sleepT += dt; if (b.sleepT > 0.6) { b.asleep = true; b.v = {}; b.w = {}; } } else b.sleepT = 0;
    }

    void Step(double dt) { for (auto& b : bodies) if (!b.asleep) StepBody(b, dt); }
    int Active() const { int n = 0; for (auto& b : bodies) n += !b.asleep; return n; }
};

}  // namespace r13
