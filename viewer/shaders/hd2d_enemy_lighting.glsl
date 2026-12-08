// 敵ビューワー専用ライティング: Cel3 + 半球環境 + 動的ポイントライト（VFX / 検査用トーチ）。
// 点光源は色相を保ったままソフトキャップし、発光色が敵のドット絵へはっきり乗るようにする。
#include "relight_lighting.glsl"

vec3 enemyLighting(vec3 base, vec3 position, vec3 normal)
{
    const vec3 tones[3] = vec3[3](vec3(0.74, 0.72, 0.80), vec3(0.91, 0.90, 0.94),
                                 vec3(1.03, 1.02, 1.00));
    vec3 hemi = hemisphere(normal);
    vec3 direct = hemi + (tones[celBand(normal)] - hemi) * dirColor;
    direct += (hemi - hemisphere(vec3(0.0))) * 0.15;
    vec3 light = pointLighting(position, normal, 1.0);
    float peak = max(light.r, max(light.g, light.b));
    light *= 0.95 / max(0.95, peak);
    vec3 lit = base * (direct + light) + light * 0.10;
    return lit / max(1.0, max(lit.r, max(lit.g, lit.b)));
}
