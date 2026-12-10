// 樹冠の風（E5a の式。E5b-1 で「インスタンスごとの項」と「頂点ごとの項」に分けた）。
// ENVFX_WIND_IMPL（FoliageShader::Load が定義する）:
//   1 = W1 E5a そのまま。頂点ごとに突風テクスチャを読み、距離・減衰・位相をすべて頂点で計算する（比較用・属性不足時の退避先）
//   2 = W2 変位なし。foliage 用の描画経路（シェーダー切り替え・面バケット）の固定費だけを測る
//   3 = W3 インスタンス定数化の近似。インスタンスごとの項を uniform 1 本（windConst）で全インスタンスへ同じ値を渡す
//         （位置ごとの違いを捨てて、CPU 計算の理想的な下限に近い GPU 負荷を測る。見た目は正しくない）
//   4 = W4 本実装。インスタンスごとの項は CPU が計算し、頂点属性 location 14（vec4）で渡す（VS が instanceWind を渡す）
// 頂点ごとの項は W3 / W4 で同じ（foliageApply）。W1 と W4 の式は同じで、差は GL の補間精度（突風）だけ。
#ifndef ENVFX_WIND_IMPL
#define ENVFX_WIND_IMPL 1
#endif

uniform sampler2D foliageNoise;
uniform vec4 windMotion;    // 風向 XZ、強度、主周期の位相
uniform vec2 windTravel;
uniform vec4 windEye;       // XYZ はカメラ、W は 1 ピクセル辺りの視野係数
uniform vec4 windLod;       // 正投影の footprint、品質、near、far
uniform vec4 foliageFix;    // 固定 Y、開放幅、固定側の符号、回転上限 rad
uniform vec4 foliageShape;  // 剛性、最大変位 m、樹種 seed、ボクセル密度
uniform vec3 foliageCrown;
uniform vec3 foliagePivots[6];
#if ENVFX_WIND_IMPL == 3
uniform vec4 windConst;     // 全インスタンス共通の {位相の基準, 駆動の基準振幅, detail の係数, 予備}
#endif

vec3 foliageRotationDelta(vec3 value, vec2 dir, float s, float cm1)
{
    float horizontal = dot(value.xz, dir);
    float delta = cm1 * horizontal + s * value.y;
    return vec3(dir.x * delta, cm1 * value.y - s * horizontal, dir.y * delta);
}

#if ENVFX_WIND_IMPL == 3 || ENVFX_WIND_IMPL == 4
// 頂点ごとの項。iw = {位相の基準, 駆動の基準振幅, detail の係数, 位置の印（未使用）}。
void foliageApply(mat4 model, vec3 local, vec2 leaf, vec4 iw, inout vec3 world, inout vec3 normal)
{
    float root = smoothstep(0.0, foliageFix.y, (local.y - foliageFix.x) * foliageFix.z);
    if (root <= 0.0 || iw.y <= 0.0) return;
    float scale = model[1].y;   // 配置行列は一様スケールと Y 軸回転だけを持つ。
    vec3 origin = model[3].xyz;
    vec3 pivot = foliageCrown;
    float phase = iw.x;
#ifndef ENVFX_FOLIAGE_CROWN
    if (iw.z > 0.0)
    {
        float detail = leaf.y * iw.z;
        pivot = mix(pivot, foliagePivots[int(leaf.x)], detail);
        phase += detail * (leaf.x * 0.022 - 0.044);
    }
#endif
    float pulse = 0.43 + 0.57 * sin(phase);
    float drive = root * iw.y * pulse;
    // 半角の tan を小角近似して直交回転を組む。実際の回転角は要求角以下。
    float h = 0.5 * foliageFix.w * drive;
    float s = (2.0 * h) / (1.0 + h * h);
    float cm1 = -h * s;
    vec3 offset = world - origin - mat3(model) * pivot;
    world += foliageRotationDelta(offset, windMotion.xy, s, cm1) +
        vec3(windMotion.x, 0.0, windMotion.y) * (drive * foliageShape.y * 0.06 * scale);
    normal += foliageRotationDelta(normal, windMotion.xy, s, cm1);
}
#endif

// 呼び出し側（頂点シェーダー）が共通の形で呼ぶ。iw は W4 のときだけ意味を持つ（W1 / W2 / W3 は無視する）。
void foliageDeform(mat4 model, vec3 local, vec2 leaf, vec4 iw, inout vec3 world, inout vec3 normal)
{
#if ENVFX_WIND_IMPL == 2
    return;
#elif ENVFX_WIND_IMPL == 3
    foliageApply(model, local, leaf, windConst, world, normal);
#elif ENVFX_WIND_IMPL == 4
    foliageApply(model, local, leaf, iw, world, normal);
#else
    float root = smoothstep(0.0, foliageFix.y, (local.y - foliageFix.x) * foliageFix.z);
    if (root <= 0.0 || windMotion.z <= 0.0) return;
    vec3 origin = model[3].xyz;
    // 配置行列は一様スケールと Y 軸回転だけを持つ。
    float scale = model[1].y;
    float footprint = windEye.w > 0.0
        ? distance(windEye.xyz, origin) * windEye.w * foliageShape.w / scale
        : windLod.x * foliageShape.w / scale;
    float fade = 1.0 - smoothstep(windLod.z, windLod.w, footprint);
    if (fade <= 0.0) return;

    vec2 flow = (origin.xz - windTravel) * (1.0 / 16.0);
    float gust = textureLod(foliageNoise, flow, 0.0).b;
    float seed = fract(dot(origin.xz, vec2(0.1031, 0.11369)) + foliageShape.z * 0.037);
    float phase = windMotion.w - dot(origin.xz, windMotion.xy) * 0.64 + seed * 0.42;
    vec3 pivot = foliageCrown;
#ifndef ENVFX_FOLIAGE_CROWN
    if (windLod.y > 0.0 && footprint < 0.95)
    {
        float detail = leaf.y * (1.0 - smoothstep(0.55, 0.95, footprint));
        pivot = mix(pivot, foliagePivots[int(leaf.x)], detail);
        phase += detail * (leaf.x * 0.022 - 0.044);
    }
#endif
    float pulse = 0.43 + 0.57 * sin(phase);
    float drive = root * fade * windMotion.z * (1.0 - foliageShape.x) * (0.43 + 0.57 * gust) * pulse;
    // 半角の tan を小角近似して直交回転を組む。実際の回転角は要求角以下。
    float h = 0.5 * foliageFix.w * drive;
    float s = (2.0 * h) / (1.0 + h * h);
    float cm1 = -h * s;
    vec3 offset = world - origin - mat3(model) * pivot;
    world += foliageRotationDelta(offset, windMotion.xy, s, cm1) +
        vec3(windMotion.x, 0.0, windMotion.y) * (drive * foliageShape.y * 0.06 * scale);
    normal += foliageRotationDelta(normal, windMotion.xy, s, cm1);
#endif
}
