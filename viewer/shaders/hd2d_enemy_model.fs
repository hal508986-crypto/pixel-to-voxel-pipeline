#version 330
// 3D GLB 参照描画（A/B 比較用）。スプライトと同じ Cel3 + 動的ポイントライト。
#include "hd2d_enemy_lighting.glsl"

in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragWorldPos;
in vec3 fragWorldNormal;
uniform sampler2D texture0;
uniform vec4 colDiffuse;
out vec4 finalColor;

void main()
{
    vec4 base = texture(texture0, fragTexCoord) * colDiffuse * fragColor;
    if (base.a < 0.05) discard;
    vec3 normal = normalize(fragWorldNormal);
    finalColor = vec4(enemyLighting(base.rgb, fragWorldPos, normal), 1.0);
}
