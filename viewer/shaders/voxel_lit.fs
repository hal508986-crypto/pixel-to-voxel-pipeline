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

#ifdef ENVFX_MAGMA
uniform sampler2D magmaNoiseTex;
uniform vec4 magmaShape;  // 地殻率、セル密度、ワールド量子化、品質
uniform vec3 magmaMotion; // 周期内の移流 XZ と脈動位相（周期 1.75 秒）
uniform vec3 magmaCutoffs;
uniform vec2 magmaLight;  // 色を保つ発光係数と最大成分の上限

vec3 magmaSwell(vec2 cell, vec3 crust, vec3 molten, float ratio)
{
    // 遠景の周期を伸ばして回転し、近景のセルと同じ間隔で模様が反復するのを避ける。
    vec2 farCell = mat2(0.37, 0.19, -0.19, 0.37) * cell + vec2(3.0, 2.0) - magmaMotion.xy;
    vec2 swell = texture(magmaNoiseTex, farCell * (1.0 / 16.0)).ba;
    float wave = dot(swell, vec2(0.65, 0.35));
    float level = step(0.52, wave) + step(0.65, wave) - 0.714;
    float extent = min(ratio, 1.0 - ratio);
    return mix(crust, molten, (1.0 - ratio) + 0.53 * extent * level);
}

vec3 applyMagma(vec3 shade, vec3 n)
{
    const vec3 basalt = vec3(42, 26, 32) / 255.0;
    const vec3 red = vec3(184, 38, 20) / 255.0;
    const vec3 orange = vec3(244, 112, 28) / 255.0;
    const vec3 yellow = vec3(255, 214, 88) / 255.0;
    const vec2 inversePeriod = vec2(1.0 / 16.0);
    const vec3 luma = vec3(0.2126, 0.7152, 0.0722);
    float illumination = dot(shade, luma);
    vec3 crust = basalt * min(illumination, magmaLight.y / basalt.r);
    float ratio = magmaShape.x;
    vec2 world = fragPosition.xz;
#ifndef ENVFX_MAGMA_FAR
    float footprint = max(length(dFdx(world)), length(dFdy(world))) * magmaShape.z;
#endif
    if (n.y < 0.7 || ratio >= 1.0) return crust;

    float glow = illumination + magmaLight.x;
    // ピークだけを圧縮し、温度ランプの RGB 比を保つ。
    float peak = max(glow, 1e-5);
    float cap = magmaLight.y;
    float knee = cap * 0.85;
    float excess = max(peak - knee, 0.0);
    glow = min(peak, knee) + (cap - knee) * excess / (cap - knee + excess);
    if (ratio <= 0.0) return yellow * glow;

    vec2 q = (floor(world * magmaShape.z + 1e-4) + 0.5) / magmaShape.z;
    vec2 cell = q * magmaShape.y;
    vec3 molten = (0.34 * red + 0.41 * orange + 0.25 * yellow) * glow;
    // 遠景は割れ目の面積平均に、低周波の三段階のうねりを重ねる。
#ifdef ENVFX_MAGMA_FAR
    return magmaSwell(cell, crust, molten, ratio);
#else
    float detail = 1.0 - smoothstep(0.7, 1.65, footprint);
    vec3 farColor = crust;
    if (detail < 1.0)
    {
        farColor = magmaSwell(cell, crust, molten, ratio);
        if (detail <= 0.0) return farColor;
    }

    cell -= magmaMotion.xy;
    vec4 flow = texture(magmaNoiseTex, cell * inversePeriod);
    vec4 cells = flow;
    if (magmaShape.w >= 0.5)
    {
        // B/A を流れの横ずれとして使い、二つの移流サンプルを弱く重ねる。
        vec2 warp = 0.30 * (flow.ba - 0.5);
        cells = texture(magmaNoiseTex, (cell + warp + 0.035 * (flow.ab - 0.5)) * inversePeriod);
        cells.r = mix(cells.r, flow.r, 0.12);
        if (magmaShape.w >= 1.5)
        {
            vec4 counter = texture(magmaNoiseTex, (cell + 2.0 * magmaMotion.xy + 2.0 * warp) * inversePeriod);
            float fissures = texture(magmaNoiseTex, (cell * 2.0 + vec2(7.1, 5.3) - 2.0 * warp) * inversePeriod).r;
            cells.r = mix(cells.r, counter.r, 0.24) - 0.055 * (1.0 - smoothstep(0.0, 0.10, fissures));
        }
    }
    // G はセル単位の位相。移流が止まっても、割れ目の温度が独立して脈動する。
    float pulse = sin(6.2831853 * (magmaMotion.z + cells.g * (255.0 / 256.0)));
    float edge = cells.r + 0.025 * pulse * (1.0 - abs(2.0 * ratio - 1.0));
    vec3 color = crust;
    if (edge <= magmaCutoffs.x) color = red * glow;
    if (edge <= magmaCutoffs.y) color = orange * glow;
    if (edge <= magmaCutoffs.z) color = yellow * glow;
    return mix(farColor, color, detail);
#endif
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

#ifdef ENVFX_MAGMA_FAR
    // CPU で頂点の Y と上向き法線が一定のメッシュだけを選ぶ。
    vec3 n = vec3(0.0, 1.0, 0.0);
#else
    vec3 n = normalize(fragNormal);
#endif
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

#ifdef ENVFX_MAGMA
    vec3 magmaShade;
    if (celShading != 0)
    {
        bool top = ndotl > 0.38 || n.y > 0.7;
        bool middle = ndotl > -0.05;
        if (caveMood != 0)
        {
            vec3 shade = top ? vec3(0.76, 0.79, 0.89) : middle ? vec3(0.60, 0.63, 0.74) : vec3(0.42, 0.45, 0.56);
            magmaShade = mix(vec3(0.32, 0.34, 0.46), shade, shadowVis) + ptLight;
        }
        else
        {
            vec3 shade = top ? vec3(1.03, 1.02, 1.00) : middle ? vec3(0.91, 0.90, 0.94) : vec3(0.74, 0.72, 0.80);
            magmaShade = mix(vec3(0.66, 0.68, 0.80), shade, shadowVis) + ptLight;
        }
    }
    else
    {
        vec3 ambient = mix(vec3(0.46, 0.48, 0.56), vec3(0.66, 0.68, 0.72), 0.5 * n.y + 0.5);
        vec3 key = vec3(0.56, 0.54, 0.50) * (max(ndotl, 0.0) * shadowVis);
        vec3 fill = vec3(0.14, 0.16, 0.22) * max(dot(n, normalize(vec3(-0.6, 0.35, -0.7))), 0.0);
        magmaShade = clamp(ambient + key + fill + ptLight, 0.0, 1.45);
    }
    finalColor = vec4(applyMagma(magmaShade, n), base.a);
#else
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

    vec3 shade = clamp(ambient + keyLight + fillLight + ptLight, vec3(0.0), vec3(1.45));
    vec3 lit = base.rgb * shade;
#ifdef ENVFX
    if (envfxActive()) lit = applyEnvfx(lit, base.rgb, n, ndotl, lit, 1.0, 0.0);
#endif
    finalColor = vec4(lit, base.a);
#endif
}
