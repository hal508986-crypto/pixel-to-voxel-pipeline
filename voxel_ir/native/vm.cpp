// Voxel IR オプション C++17/OpenMP バックエンド（SDF ツリー評価器）。
// NumPy 参照実装 (backend_numpy.py) と同じ float32 演算順序で占有・パレット・ボーンを評価する。
// 対応: box/ellipsoid/capsule/cylinder/cone/torus、translate/rotate/scale、mirror、shell/bevel、
//       union/smooth_union/difference/smooth_subtract/intersection、paint_only。
// 非対応演算は Python 側で CppUnsupported とし、呼び出し側が NumPy へフォールバックする。
// 注意: 浮動小数の再結合・FMA 縮約を禁止して NumPy と同じ丸めを保つ（fp_contract off / fp:precise）。
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>

#ifdef _OPENMP
#include <omp.h>
#endif

#if defined(_MSC_VER)
#pragma fp_contract(off)
#define VIR_EXPORT extern "C" __declspec(dllexport)
#else
#define VIR_EXPORT extern "C"
#endif

extern "C" {

struct VNode {
    int32_t kind;        // 0 = primitive, 1 = csg/group
    int32_t shape;       // 1 box, 2 ellipsoid, 3 capsule, 4 cylinder, 5 cone, 6 torus
    int32_t op;          // 0 union, 1 smooth_union, 2 difference, 3 smooth_subtract, 4 intersection
    int32_t axis;        // 0 x, 1 y, 2 z
    int32_t first_child; // child_idx[] 内の開始位置
    int32_t n_children;
    int32_t pal;         // 継承解決済みパレット ID
    int32_t bone;        // 継承解決済みボーン ID
    int32_t mir_mask;    // bit0 x, bit1 y, bit2 z
    int32_t has_t, has_r, has_s;
    int32_t n_dm;        // 距離モディファイア数 (<= 4)
    int32_t dm_type[4];  // 1 shell, 2 bevel
    int32_t remap;       // 1: mirror x の左側でボーン左右入替を適用
    float piv[3];
    float t[3];
    float R[9];          // 逆回転（転置済み）行列
    float inv_s[3];      // 1 / max(scale, 1e-5) ではなく、除数 max(scale, 1e-5)
    float scale_f;
    float dm_val[4];
    float k;             // smooth_k
    float p[12];         // 形状定数
};

struct VLayer {
    int32_t root;
    int32_t paint_only;
};

}  // extern "C"

struct Out {
    float d;
    uint8_t pal;
    uint8_t bone;
};

static inline float smin_poly(float a, float b, float k) {
    if (k <= 1e-6f) return std::min(a, b);
    float h = std::max(k - std::fabs(a - b), 0.0f) / k;
    return std::min(a, b) - h * h * k * 0.25f;
}

static inline float sq(float v) { return v * v; }

static inline void axes(int axis, float x, float y, float z, float& u, float& v, float& w) {
    if (axis == 0) { u = y; v = z; w = x; }
    else if (axis == 2) { u = x; v = y; w = z; }
    else { u = x; v = z; w = y; }
}

static float prim_sdf(const VNode& n, float x, float y, float z) {
    const float* p = n.p;
    switch (n.shape) {
        case 1: {  // box: p0..2 = max(size*0.5 - r, 0), p3 = r
            float qx = std::fabs(x) - p[0];
            float qy = std::fabs(y) - p[1];
            float qz = std::fabs(z) - p[2];
            float outside = std::sqrt(sq(std::max(qx, 0.0f)) + sq(std::max(qy, 0.0f)) + sq(std::max(qz, 0.0f)));
            float inside = std::min(std::max(qx, std::max(qy, qz)), 0.0f);
            return outside + inside - p[3];
        }
        case 2: {  // ellipsoid: p0..2 = r, p3..5 = r*r, p6 = -min(r)
            float k0 = std::sqrt(sq(x / p[0]) + sq(y / p[1]) + sq(z / p[2]));
            float k1 = std::sqrt(sq(x / p[3]) + sq(y / p[4]) + sq(z / p[5]));
            return (k1 > 1e-6f) ? (k0 * (k0 - 1.0f) / k1) : p[6];
        }
        case 3: {  // capsule: p0..2 = a, p3..5 = b-a, p6 = denom, p7 = radius
            float pax = x - p[0], pay = y - p[1], paz = z - p[2];
            float h = (pax * p[3] + pay * p[4] + paz * p[5]) / p[6];
            h = std::min(std::max(h, 0.0f), 1.0f);
            float dx = pax - p[3] * h, dy = pay - p[4] * h, dz = paz - p[5] * h;
            return std::sqrt(dx * dx + dy * dy + dz * dz) - p[7];
        }
        case 4: {  // cylinder: p0 = hh, p1 = r_bot, p2 = r_top, p3 = max(2hh,1e-6)
            float u, v, w;
            axes(n.axis, x, y, z, u, v, w);
            float t = (w + p[0]) / p[3];
            t = std::min(std::max(t, 0.0f), 1.0f);
            float rad = p[1] * (1.0f - t) + p[2] * t;
            float d_rad = std::sqrt(u * u + v * v) - rad;
            float d_ax = std::fabs(w) - p[0];
            float outside = std::sqrt(sq(std::max(d_rad, 0.0f)) + sq(std::max(d_ax, 0.0f)));
            float inside = std::min(std::max(d_rad, d_ax), 0.0f);
            return outside + inside;
        }
        case 5: {  // cone: p0 = h*0.5, p1 = r, p2 = max(h,1e-6)
            float u, v, w;
            axes(n.axis, x, y, z, u, v, w);
            float t = (w + p[0]) / p[2];
            t = std::min(std::max(t, 0.0f), 1.0f);
            float rad = p[1] * (1.0f - t);
            float d_rad = std::sqrt(u * u + v * v) - rad;
            float d_ax = std::fabs(w) - p[0];
            float outside = std::sqrt(sq(std::max(d_rad, 0.0f)) + sq(std::max(d_ax, 0.0f)));
            float inside = std::min(std::max(d_rad, d_ax), 0.0f);
            return outside + inside;
        }
        case 6: {  // torus: p0 = R, p1 = r
            float u, v, w;
            axes(n.axis, x, y, z, u, v, w);
            float q = std::sqrt(u * u + v * v) - p[0];
            return std::sqrt(q * q + w * w) - p[1];
        }
        default:
            return 1e9f;
    }
}

static Out eval_node(const VNode* nodes, const int32_t* child_idx, const int32_t* remap_pairs,
                     int32_t n_remap, int32_t id, float px, float py, float pz) {
    const VNode& n = nodes[id];
    // 1) mirror は親空間で先に折り返す
    bool mirrored_x = false;
    float mx = px, my = py, mz = pz;
    if (n.mir_mask & 1) { mirrored_x = (mx < n.piv[0]); mx = std::fabs(mx - n.piv[0]) + n.piv[0]; }
    if (n.mir_mask & 2) { my = std::fabs(my - n.piv[1]) + n.piv[1]; }
    if (n.mir_mask & 4) { mz = std::fabs(mz - n.piv[2]) + n.piv[2]; }
    // 2) transform: translate -> rotate -> scale
    float x = mx, y = my, z = mz;
    if (n.has_t) { x = x - n.t[0]; y = y - n.t[1]; z = z - n.t[2]; }
    if (n.has_r) {
        float nx = n.R[0] * x + n.R[1] * y + n.R[2] * z;
        float ny = n.R[3] * x + n.R[4] * y + n.R[5] * z;
        float nz = n.R[6] * x + n.R[7] * y + n.R[8] * z;
        x = nx; y = ny; z = nz;
    }
    if (n.has_s) { x = x / n.inv_s[0]; y = y / n.inv_s[1]; z = z / n.inv_s[2]; }

    Out o;
    if (n.kind == 0) {
        o.d = prim_sdf(n, x, y, z);
        o.pal = (uint8_t)n.pal;
        o.bone = (uint8_t)n.bone;
    } else {
        bool first = true;
        o.d = 0.0f; o.pal = (uint8_t)n.pal; o.bone = (uint8_t)n.bone;
        for (int32_t i = 0; i < n.n_children; ++i) {
            Out c = eval_node(nodes, child_idx, remap_pairs, n_remap, child_idx[n.first_child + i], x, y, z);
            if (first) { o = c; first = false; continue; }
            switch (n.op) {
                case 0:  // union
                    if (c.d <= o.d) { o.d = c.d; o.pal = c.pal; o.bone = c.bone; }
                    break;
                case 1:  // smooth_union
                    {
                        bool take = c.d < o.d;
                        o.d = smin_poly(o.d, c.d, n.k);
                        if (take) { o.pal = c.pal; o.bone = c.bone; }
                    }
                    break;
                case 2:  // difference（親の材質/ボーンを保持）
                    o.d = std::max(o.d, -c.d);
                    break;
                case 3:  // smooth_subtract
                    o.d = -smin_poly(-o.d, c.d, n.k);
                    break;
                case 4:  // intersection
                    if (c.d > o.d) { o.d = c.d; o.pal = c.pal; o.bone = c.bone; }
                    break;
            }
        }
    }
    for (int32_t i = 0; i < n.n_dm; ++i) {
        if (n.dm_type[i] == 1) o.d = std::fabs(o.d) - n.dm_val[i];  // shell
        else if (n.dm_type[i] == 2) o.d = o.d - n.dm_val[i];          // bevel
    }
    o.d = o.d * n.scale_f;
    if (n.remap && mirrored_x) {
        for (int32_t i = 0; i < n_remap; ++i)
            if (o.bone == (uint8_t)remap_pairs[2 * i]) o.bone = (uint8_t)remap_pairs[2 * i + 1];
    }
    return o;
}

VIR_EXPORT int32_t vir_abi_version() { return 1; }

VIR_EXPORT int32_t vir_max_threads() {
#ifdef _OPENMP
    return omp_get_max_threads();
#else
    return 1;
#endif
}

// out_* は呼び出し側が確保し、既存内容（前のレイヤ/custom_op の結果）を保持したまま追記・上書きする。
VIR_EXPORT void vir_eval_layers(const VNode* nodes, const int32_t* child_idx, const int32_t* remap_pairs,
                                int32_t n_remap, const VLayer* layers, int32_t n_layers,
                                int32_t gx, int32_t gy, int32_t gz, float ox, float oy, float oz,
                                uint8_t* occ, uint8_t* pal, uint8_t* bone, int32_t n_threads) {
#ifdef _OPENMP
    if (n_threads > 0) omp_set_num_threads(n_threads);
#endif
    #pragma omp parallel for schedule(static)
    for (int32_t ix = 0; ix < gx; ++ix) {
        float px = ox + (float)ix + 0.5f;
        for (int32_t iy = 0; iy < gy; ++iy) {
            float py = oy + (float)iy + 0.5f;
            int64_t base = ((int64_t)ix * gy + iy) * gz;
            for (int32_t iz = 0; iz < gz; ++iz) {
                float pz = oz + (float)iz + 0.5f;
                int64_t idx = base + iz;
                for (int32_t li = 0; li < n_layers; ++li) {
                    Out o = eval_node(nodes, child_idx, remap_pairs, n_remap, layers[li].root, px, py, pz);
                    if (!(o.d <= 0.0f)) continue;
                    if (layers[li].paint_only) {
                        if (occ[idx]) pal[idx] = o.pal;
                    } else {
                        occ[idx] = 1; pal[idx] = o.pal; bone[idx] = o.bone;
                    }
                }
            }
        }
    }
}
