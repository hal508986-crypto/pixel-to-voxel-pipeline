#version 330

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
uniform vec4 caveFillLights[4];

uniform int enableShadow;
uniform mat4 lightVP;
uniform sampler2D shadowMap;
uniform float shadowTexelSize;
uniform int caveMood;

#ifdef ENVFX
uniform int envfxEnabled;
uniform int envfxMaterialClass;
uniform float envfxTime;
uniform vec4 envfxParams0;
uniform vec4 envfxParams1;
uniform vec3 envfxTint;
uniform vec4 envfxView;

bool envfxActive()
{
    return envfxEnabled != 0 && (envfxMaterialClass == 1 || envfxMaterialClass == 2);
}

vec3 applyEnvfx(vec3 lit, vec3 base, vec3 n, float ndotl, vec3 offColor, float gain, float floorK)
{
    float qVox = envfxParams1.z;
    vec3 cell = floor(fragPosition * qVox + 0.0001) / qVox;
    // ワールド原点を共有する。遠景ではセル模様を平均値に寄せる。
    float footprint = max(length(dFdx(fragPosition)), length(dFdy(fragPosition))) * qVox;
    float detail = 1.0 - smoothstep(0.28, 1.0, footprint);
    float blockVox = envfxParams1.w < 0.5 ? 4.0 : 2.0;
    vec3 block = floor(cell * (qVox / blockVox) + 0.0001);
    // タイル内で呼吸を同期し、面ごとのセルは微小な反射差にだけ使う。
    vec2 tile = floor(fragPosition.xz + 0.5);
    float phase = fract(dot(mod(tile, 251.0), vec2(0.3183099, 0.1414214)));
    float wave = sin(6.2831853 * fract(envfxTime * envfxParams0.y + phase));
    float pulse = 1.0 + envfxParams0.z * wave * mix(0.55, 1.0, detail);

    vec3 viewDelta = envfxView.xyz - fragPosition * envfxView.w;
    vec3 eye = viewDelta * inversesqrt(max(dot(viewDelta, viewDelta), 1e-6));
    float facing = max(dot(n, eye), 0.0);
    float steps = envfxParams1.w < 0.5 ? 2.0 : floor(envfxParams1.x + 0.5);
    float stepped = floor(facing * facing * steps + 0.0001) / steps;
    float glint = mix(facing * facing, stepped, detail);
    float facet = envfxMaterialClass == 2 ? 1.0 : 0.75;
    float localPhase = fract(dot(mod(block, 251.0), vec3(0.3183099, 0.3678794, 0.1414214)));
    float variation = mix(1.0, 0.95 + 0.10 * localPhase, detail);
    float faceLight = mix(0.55, 1.08, clamp(ndotl * 0.5 + 0.5, 0.0, 1.0));
    // 発光は面の明るさに比例して乗せる（暗い面だけが持ち上がって立体感が潰れるのを防ぐ）。
    float boost = gain * faceLight * envfxParams0.x * pulse;
    vec3 color = lit * (1.0 + boost) + base * envfxTint * (envfxParams0.w * facet * glint * variation);
    // 洞窟の暗い側面でも色相を保った自発光フロアを足し、茶色く沈むのを防ぐ（floorK=0 で無効）。
    color += base * envfxTint * (floorK * gain * envfxParams0.x * pulse);

    // 成分ごとにソフトニーをかける。飽和色（橙など）は最大成分が頭打ちでも他成分が伸び、
    // 色相を保ったまま明るい黄みへ寄る（比率固定の圧縮だと橙の明部が全く明るくならない）。
    // 面ごとの明るさで上限を変え、明るい面は cap 近くまで、暗い側面はやや低めで頭打ちにして陰影差を残す。
    float cap = envfxParams1.y;
    float faceCap = cap * mix(0.84, 1.0, clamp(ndotl * 0.5 + 0.5, 0.0, 1.0));
    float knee = faceCap * 0.85;
    vec3 excess = max(color - vec3(knee), vec3(0.0));
    color = min(color, vec3(knee)) + (faceCap - knee) * excess / (vec3(faceCap - knee) + excess);
    return max(color, clamp(offColor, 0.0, 1.0));
}
#endif

out vec4 finalColor;

float evalShadowPCF(vec3 worldPos, vec3 n, float ndotl)
{
    if (enableShadow == 0) return 1.0;
    // Normal-offset + slope bias eliminates voxel shadow acne cleanly
    vec3 biasedPos = worldPos + n * 0.035 + lightDir * 0.02;
    vec4 ls = lightVP * vec4(biasedPos, 1.0);
    vec3 proj = ls.xyz / ls.w;
    proj = proj * 0.5 + 0.5;
    if (proj.x <= 0.002 || proj.x >= 0.998 || proj.y <= 0.002 || proj.y >= 0.998 || proj.z >= 0.999)
    {
        return 1.0;
    }

    float bias = max(0.00045, 0.0012 * (1.0 - max(ndotl, 0.0)));
    float curZ = proj.z - bias;
    float lit = 0.0;
    for (int y = -1; y <= 1; ++y)
    {
        for (int x = -1; x <= 1; ++x)
        {
            float mapZ = texture(shadowMap, proj.xy + vec2(float(x), float(y)) * shadowTexelSize).r;
            lit += (curZ <= mapZ) ? 1.0 : 0.0;
        }
    }
    lit /= 9.0;

    // Soft border fade near shadow frustum edges
    float edge = max(abs(proj.x - 0.5), abs(proj.y - 0.5)) * 2.0;
    float edgeFade = smoothstep(0.88, 1.0, edge);
    return mix(lit, 1.0, edgeFade);
}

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
    float shadowVis = evalShadowPCF(fragPosition, n, ndotl);
    vec3 ptLight = vec3(0.0);
    if (pointLightPower0 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos0, pointLightColor0, pointLightPower0, pointLightRadius0);
    if (pointLightPower1 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos1, pointLightColor1, pointLightPower1, pointLightRadius1);
    if (caveMood != 0 && caveFillLights[0].w > 0.001)
    {
        vec3 fill = evalPointLight(fragPosition, n, caveFillLights[0].xyz, caveFillLights[1].xyz, caveFillLights[0].w, 0.0);
        fill += evalPointLight(fragPosition, n, caveFillLights[2].xyz, caveFillLights[3].xyz, caveFillLights[2].w, 0.0);
        ptLight += fill;
    }

    if (celShading != 0)
    {
        if (caveMood != 0)
        {
            // Subterranean DRPG cave mood: moody cool indigo-slate ambient + auto-emissive glow for flames, lava, crystals & shrooms!
            vec3 shade;
            if (ndotl > 0.38 || n.y > 0.7)      shade = vec3(0.76, 0.79, 0.89);
            else if (ndotl > -0.05)             shade = vec3(0.60, 0.63, 0.74);
            else                                shade = vec3(0.42, 0.45, 0.56);
            vec3 shadowTint = vec3(0.32, 0.34, 0.46);
            shade = mix(min(shade, shadowTint), shade, shadowVis);

            // Detect naturally luminous cave voxels (fire, lava, glowing cyan/amethyst crystals, bioluminescent shrooms)
            float maxC = max(base.r, max(base.g, base.b));
            float minC = min(base.r, min(base.g, base.b));
            float sat = maxC - minC;
            float emissive = smoothstep(0.36, 0.62, sat) * smoothstep(0.55, 0.82, maxC);
            vec3 litCol = base.rgb * (shade + ptLight) + base.rgb * (emissive * 0.52);
#ifdef ENVFX
            if (envfxActive())
            {
                // 鉱石は暗い側面まで温かく光らせる（ゲイン 0.85＋色相を保つフロア）。
                // 水晶は元色が既に高彩度で明部が飽和済みのため、ゲインを抑えて明暗差（立体感）を残す。
                float caveGain = envfxMaterialClass == 2 ? 0.5 : 0.85;
                float caveFloor = envfxMaterialClass == 2 ? 0.0 : 0.06;
                // 従来の色推定は OFF 時の下限として参照する。
                finalColor = vec4(applyEnvfx(litCol, base.rgb, n, ndotl, litCol, caveGain, caveFloor), base.a);
                return;
            }
#endif
            finalColor = vec4(clamp(litCol, 0.0, 1.0), base.a);
            return;
        }
        // Crisp pixel-art hue-preserving cel shading: keeps golden hair & white tunic bright and vibrant!
        vec3 shade;
        if (ndotl > 0.38 || n.y > 0.7)
        {
            shade = vec3(1.03, 1.02, 1.00);          // Bright sunlit plane
        }
        else if (ndotl > -0.05)
        {
            shade = vec3(0.91, 0.90, 0.94);          // Crisp mid-tone side plane
        }
        else
        {
            shade = vec3(0.74, 0.72, 0.80);          // Clean cool-violet pixel-art shadow plane
        }
        // Blend into cool-indigo voxel shadow tint when occluded from sun
        vec3 shadowTint = vec3(0.66, 0.68, 0.80);
        shade = mix(min(shade, shadowTint), shade, shadowVis);
#ifdef ENVFX
        if (envfxActive())
        {
            vec3 lit = base.rgb * (shade + ptLight);
            finalColor = vec4(applyEnvfx(lit, base.rgb, n, ndotl, lit, 1.0, 0.0), base.a);
            return;
        }
#endif
        finalColor = vec4(clamp(base.rgb * (shade + ptLight), 0.0, 1.0), base.a);
        return;
    }

    // Standard quarter-view directional + hemisphere ambient shading
    float diff = max(ndotl, 0.0) * shadowVis;
    float hemi = 0.5 * n.y + 0.5;
    vec3 ambient = mix(vec3(0.46, 0.48, 0.56), vec3(0.66, 0.68, 0.72), hemi);
    vec3 keyLight = vec3(0.56, 0.54, 0.50) * diff;

    vec3 fillDir = normalize(vec3(-0.6, 0.35, -0.7));
    vec3 fillLight = vec3(0.14, 0.16, 0.22) * max(dot(n, fillDir), 0.0);

    vec3 lit = base.rgb * clamp(ambient + keyLight + fillLight + ptLight, vec3(0.0), vec3(1.45));
#ifdef ENVFX
    if (envfxActive()) lit = applyEnvfx(lit, base.rgb, n, ndotl, lit, 1.0, 0.0);
#endif
    finalColor = vec4(lit, base.a);
}
