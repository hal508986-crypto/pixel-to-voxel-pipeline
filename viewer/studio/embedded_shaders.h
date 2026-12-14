#pragma once

namespace studio {

inline constexpr const char* kVoxelLitVs = R"GLSL(#version 330

#define MAX_BONE_NUM 64

in vec3 vertexPosition;
in vec2 vertexTexCoord;
in vec3 vertexNormal;
in vec4 vertexColor;
in vec4 vertexBoneIds;
in vec4 vertexBoneWeights;

uniform mat4 mvp;
uniform mat4 matModel;
uniform int useSkinning;
uniform mat4 boneMatrices[MAX_BONE_NUM];

out vec2 fragTexCoord;
out vec4 fragColor;
out vec3 fragNormal;
out vec3 fragPosition;

void main()
{
    vec4 localPos = vec4(vertexPosition, 1.0);
    vec3 localNormal = vertexNormal;

    if (useSkinning != 0)
    {
        int b0 = clamp(int(vertexBoneIds.x + 0.5), 0, MAX_BONE_NUM - 1);
        int b1 = clamp(int(vertexBoneIds.y + 0.5), 0, MAX_BONE_NUM - 1);
        int b2 = clamp(int(vertexBoneIds.z + 0.5), 0, MAX_BONE_NUM - 1);
        int b3 = clamp(int(vertexBoneIds.w + 0.5), 0, MAX_BONE_NUM - 1);

        mat4 skinMat =
            boneMatrices[b0] * vertexBoneWeights.x +
            boneMatrices[b1] * vertexBoneWeights.y +
            boneMatrices[b2] * vertexBoneWeights.z +
            boneMatrices[b3] * vertexBoneWeights.w;

        float wSum = vertexBoneWeights.x + vertexBoneWeights.y + vertexBoneWeights.z + vertexBoneWeights.w;
        if (wSum > 0.0001)
        {
            localPos = skinMat * localPos;
            localNormal = mat3(skinMat) * localNormal;
        }
    }

    vec4 worldPos = matModel * localPos;
    fragPosition = worldPos.xyz;
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    fragNormal = normalize(mat3(matModel) * localNormal);

    gl_Position = mvp * localPos;
}
)GLSL";

inline constexpr const char* kVoxelInstancedStaticVs = R"GLSL(#version 330

layout(location = 0) in vec3 vertexPosition;
layout(location = 1) in vec2 vertexTexCoord;
layout(location = 2) in vec3 vertexNormal;
layout(location = 3) in vec4 vertexColor;
layout(location = 10) in mat4 instanceTransform;

uniform mat4 mvp;

out vec2 fragTexCoord;
out vec4 fragColor;
out vec3 fragNormal;
out vec3 fragPosition;

void main()
{
    vec4 worldPos = instanceTransform * vec4(vertexPosition, 1.0);
    fragNormal = normalize(mat3(instanceTransform) * vertexNormal);
    fragPosition = worldPos.xyz;
    fragTexCoord = vertexTexCoord;
    fragColor = vertexColor;
    gl_Position = mvp * worldPos;
}
)GLSL";

inline constexpr const char* kVoxelLitFs = R"GLSL(#version 330

in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragNormal;
in vec3 fragPosition;

uniform sampler2D texture0;
uniform vec4 colDiffuse;
uniform int enableLighting;
uniform int celShading;
uniform vec3 lightDir;
uniform vec3 pointLightPos0;
uniform vec3 pointLightColor0;
uniform float pointLightPower0;
uniform float pointLightRadius0;
uniform vec3 pointLightPos1;
uniform vec3 pointLightColor1;
uniform float pointLightPower1;
uniform float pointLightRadius1;
uniform int caveMood;

out vec4 finalColor;

vec3 evalPointLight(vec3 p, vec3 n, vec3 lp, vec3 lc, float power, float radius)
{
    if (power <= 0.001) return vec3(0.0);
    vec3 toL = lp - p;
    float d = length(toL);
    bool local = radius > 0.001;
    if (local && d >= radius) return vec3(0.0);
    vec3 ldir = toL / max(d, 0.001);
    float ndl = local ? clamp(dot(n, ldir) * 0.92 + 0.08, 0.0, 1.0)
                      : clamp(dot(n, ldir) * 0.72 + 0.28, 0.0, 1.0);
    float att = power / (1.0 + 0.55 * d + 0.42 * d * d);
    if (local)
    {
        float ratio = d / radius;
        float win = max(0.0, 1.0 - ratio * ratio);
        att *= win * win;
    }
    return lc * (ndl * att);
}

void main()
{
    vec4 texel = texture(texture0, fragTexCoord);
    vec4 base = texel * colDiffuse * fragColor;
    if (base.a < 0.05) discard;

    if (enableLighting == 0)
    {
        finalColor = base;
        return;
    }

    vec3 n = normalize(fragNormal);
    float ndotl = dot(n, lightDir);
    vec3 ptLight = vec3(0.0);
    if (pointLightPower0 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos0, pointLightColor0, pointLightPower0, pointLightRadius0);
    if (pointLightPower1 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos1, pointLightColor1, pointLightPower1, pointLightRadius1);

    if (celShading != 0)
    {
        if (caveMood != 0)
        {
            vec3 shade;
            if (ndotl > 0.38 || n.y > 0.7)      shade = vec3(0.76, 0.79, 0.89);
            else if (ndotl > -0.05)             shade = vec3(0.60, 0.63, 0.74);
            else                                shade = vec3(0.42, 0.45, 0.56);

            float maxC = max(base.r, max(base.g, base.b));
            float minC = min(base.r, min(base.g, base.b));
            float sat = maxC - minC;
            float emissive = smoothstep(0.36, 0.62, sat) * smoothstep(0.55, 0.82, maxC);
            vec3 litCol = base.rgb * (shade + ptLight) + base.rgb * (emissive * 0.52);
            finalColor = vec4(clamp(litCol, 0.0, 1.0), base.a);
            return;
        }

        vec3 shade;
        if (ndotl > 0.38 || n.y > 0.7)      shade = vec3(1.03, 1.02, 1.00);
        else if (ndotl > -0.05)             shade = vec3(0.91, 0.90, 0.94);
        else                                shade = vec3(0.74, 0.72, 0.80);

        vec3 lit = base.rgb * (shade + ptLight);
        finalColor = vec4(clamp(lit, 0.0, 1.0), base.a);
        return;
    }

    float diff = max(ndotl, 0.0);
    float hemi = 0.5 * n.y + 0.5;
    vec3 ambient = mix(vec3(0.46, 0.48, 0.56), vec3(0.66, 0.68, 0.72), hemi);
    vec3 keyLight = vec3(0.56, 0.54, 0.50) * diff;
    vec3 fillDir = normalize(vec3(-0.6, 0.35, -0.7));
    vec3 fillLight = vec3(0.14, 0.16, 0.22) * max(dot(n, fillDir), 0.0);
    vec3 shade = clamp(ambient + keyLight + fillLight + ptLight, vec3(0.0), vec3(1.45));
    finalColor = vec4(clamp(base.rgb * shade, 0.0, 1.0), base.a);
}
)GLSL";

inline constexpr const char* kOutlinePostFs = R"GLSL(#version 330

in vec2 fragTexCoord;
in vec4 fragColor;

uniform sampler2D texture0;
uniform vec2 texelSize;
uniform float outlineRadius;
uniform vec4 outlineColor;
uniform int outlineOnly;

out vec4 finalColor;

void main()
{
    vec4 center = texture(texture0, fragTexCoord);
    if (center.a > 0.5)
    {
        if (outlineOnly != 0) discard;
        finalColor = center;
        return;
    }

    if (outlineRadius <= 0.01)
    {
        discard;
    }

    int r = int(clamp(round(outlineRadius), 1.0, 3.0));
    for (int dy = -r; dy <= r; ++dy)
    {
        for (int dx = -r; dx <= r; ++dx)
        {
            if (dx == 0 && dy == 0) continue;
            if (r >= 2 && (abs(dx) + abs(dy) > r + 1)) continue;
            if (texture(texture0, fragTexCoord + vec2(float(dx), float(dy)) * texelSize).a > 0.5)
            {
                finalColor = outlineColor;
                return;
            }
        }
    }
    discard;
}
)GLSL";

} // namespace studio
