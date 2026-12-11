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

#if !defined(ENVFX) && !defined(ENVFX_MAGMA) && !defined(ENVFX_WATER) && !defined(ENVFX_GRASS)
uniform float groundWetness;
uniform float groundSnowAccumulation;
uniform float groundFreeze;
uniform int groundWetCount;
uniform vec4 groundWetAreas[16];
uniform vec4 groundWetHeights[16];
uniform int groundWaterCount;
uniform vec4 groundWaterAreas[16];
uniform vec4 groundWaterHeights[16];
uniform int groundShelterCount;
uniform vec4 groundShelterMin[16];
uniform vec4 groundShelterMax[16];
uniform vec4 groundWetView;
uniform int groundFootstepCount;
uniform vec4 groundFootsteps[32];
uniform float groundFootstepFades[32];
uniform vec4 groundFootstepBounds;

bool receivesGroundWetness(vec3 n)
{
    if (n.y < 0.85) return false;
    bool ground = false;
    for (int i = 0; i < groundWetCount; ++i)
    {
        vec4 area = groundWetAreas[i];
        if (abs(fragPosition.y - groundWetHeights[i].x) <= 0.025 &&
            fragPosition.x >= area.x && fragPosition.x <= area.y &&
            fragPosition.z >= area.z && fragPosition.z <= area.w)
        {
            ground = true;
            break;
        }
    }
    if (!ground) return false;
    for (int i = 0; i < groundWaterCount; ++i)
    {
        vec4 area = groundWaterAreas[i];
        if (abs(fragPosition.y - groundWaterHeights[i].x) <= 0.025 &&
            fragPosition.x >= area.x && fragPosition.x <= area.y &&
            fragPosition.z >= area.z && fragPosition.z <= area.w) return false;
    }
    for (int i = 0; i < groundShelterCount; ++i)
        if (fragPosition.x >= groundShelterMin[i].x && fragPosition.x <= groundShelterMax[i].x &&
            fragPosition.y <= groundShelterMax[i].y &&
            fragPosition.z >= groundShelterMin[i].z && fragPosition.z <= groundShelterMax[i].z) return false;
    return true;
}

float groundSnowNoise()
{
    // 約8cmのワールド固定セル。カメラやフレームを動かしても模様は地表に留まる。
    vec2 cell = floor(fragPosition.xz * 12.0);
    return fract(sin(dot(cell, vec2(127.1, 311.7))) * 43758.5453);
}

vec3 applyGroundSurfaceWeather(vec3 lit, vec3 n)
{
    float wet = clamp(groundWetness, 0.0, 1.0);
    float snow = clamp(groundSnowAccumulation, 0.0, 1.0);
    float ice = clamp(groundFreeze, 0.0, 1.0);
    if (wet <= 0.0001 && snow <= 0.0001 && ice <= 0.0001) return lit;
    if (!receivesGroundWetness(n)) return lit;

    float coverage = 0.0;
    if (snow > 0.0001)
    {
        float grain = groundSnowNoise();
        coverage = smoothstep(grain - 0.12, grain + 0.12, snow);
    }
    wet *= 1.0 - coverage;
    // 雪が積もったセルの下に氷を描かず、雪の白い被覆を優先する。
    ice *= 1.0 - coverage;
    if (wet > 0.0001)
    {
        vec3 viewDelta = groundWetView.xyz - fragPosition * groundWetView.w;
        vec3 eye = viewDelta * inversesqrt(max(dot(viewDelta, viewDelta), 1e-6));
        float facing = max(dot(n, eye), 0.0);
        float sheen = pow(facing, 16.0) * 0.045 * wet;
        lit = lit * (1.0 - 0.12 * wet) + vec3(sheen);
    }
    if (coverage > 0.0001)
    {
        // 材質色を残して地形の色分け・凹凸・陰影を読み取れる薄い雪化粧にする。
        vec3 snowShade = vec3(0.79, 0.84, 0.91) * (0.82 + 0.18 * max(n.y, 0.0));
        lit = mix(lit, snowShade, 0.68 * coverage);
    }
    if (ice > 0.0001)
    {
        vec2 cell = floor(fragPosition.xz * 19.0);
        float crystal = smoothstep(0.88, 0.97, fract(sin(dot(cell, vec2(41.7, 289.3))) * 15731.743));
        vec3 iceTint = vec3(0.72, 0.83, 0.98);
        lit = mix(lit, max(lit, vec3(0.22, 0.28, 0.36)), 0.025 * ice);
        lit = mix(lit, iceTint, 0.18 * ice);
        vec3 viewDelta = groundWetView.xyz - fragPosition * groundWetView.w;
        vec3 eye = viewDelta * inversesqrt(max(dot(viewDelta, viewDelta), 1e-6));
        float facing = max(dot(n, eye), 0.0);
        float sheen = pow(facing, 24.0) * 0.10 * ice;
        lit += vec3(sheen) + vec3(0.025, 0.04, 0.065) * crystal * ice;
    }
    // 足跡は雪のある露天地表にだけ重ねる。中心・向きはワールド固定で時刻から濃度を評価する。
    if (snow > 0.0001 && coverage > 0.0001 &&
        fragPosition.x >= groundFootstepBounds.x && fragPosition.x <= groundFootstepBounds.y &&
        fragPosition.z >= groundFootstepBounds.z && fragPosition.z <= groundFootstepBounds.w)
    {
        float print = 0.0;
        for (int i = 0; i < groundFootstepCount; ++i)
        {
            vec4 step = groundFootsteps[i];
            vec2 delta = fragPosition.xz - step.xy;
            float c = cos(step.w), s = sin(step.w);
            vec2 local = vec2(delta.x * c - delta.y * s, delta.x * s + delta.y * c);
            float radius = length(local / vec2(0.075, 0.155));
            float sole = 1.0 - smoothstep(0.72, 1.0, radius);
            print = max(print, sole * groundFootstepFades[i]);
        }
        lit = mix(lit, vec3(0.42, 0.52, 0.65), 0.52 * coverage * print);
    }
    return lit;
}
#endif

uniform int enableShadow;
uniform mat4 lightVP;
uniform sampler2D shadowMap;
uniform float shadowTexelSize;
uniform int caveMood;

#ifdef ENVFX_GRASS
uniform vec3 grassPalette[6];
uniform int grassCount;
uniform vec4 grassWind;

vec3 grassColor(vec3 original)
{
    float phase = dot(fragPosition.xz, grassWind.xy) * 2.4 - grassWind.w;
    float detail = 1.0 - smoothstep(0.8, 1.6, fwidth(phase));
    float wave = sin(phase) * min(grassWind.z, 1.0) * detail;
    int shift = wave > 0.25 ? 1 : (wave < -0.25 ? -1 : 0);
    for (int i = 0; i < grassCount; ++i)
        if (all(lessThan(abs(original - grassPalette[i]), vec3(0.5 / 255.0))))
            return grassPalette[clamp(i + shift, 0, grassCount - 1)];
    return original;
}
#endif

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

#ifdef ENVFX_WATER
uniform sampler2D magmaNoiseTex; // E3 と同じ周期テクスチャを共有する。
uniform vec4 waterShape; // 形状、符号、岸フォーム幅、水面移流の有無
uniform vec4 waterTime;  // 二相移流位相、遠景の位相、滝の下降距離、正投影の水平面フットプリント
uniform int waterRippleCount;
uniform vec4 waterRippleCenterRadius[32]; // ワールド X/Y/Z と半径
uniform float waterRippleAlpha[32];

// srpg_terrain_builder.SRPG_PALETTE と procedural_lakeside_tiles の照明前 RGB。
const vec3 riverRamp[4] = vec3[4](vec3(24, 72, 122), vec3(38, 114, 168),
                                vec3(74, 164, 212), vec3(194, 236, 248));
const vec3 lakeRamp[4] = vec3[4](vec3(32, 106, 146), vec3(44, 134, 168),
                               vec3(58, 158, 178), vec3(156, 222, 232));

vec4 waterNoise(vec2 uv)
{
#ifdef ENVFX_WATER_DEEP
    // 共有ノイズは 1 mip。深水面ではテクスチャ座標の暗黙の微分も省く。
    return textureLod(magmaNoiseTex, uv, 0.0);
#else
    return texture(magmaNoiseTex, uv);
#endif
}

// 遠景・中距離の平均色。OFF の GLB に焼かれた面積比（川: 暗 32.9 / 中 48.5 / 明 15.2 / 泡 3.4 %、
// 湖: #216c92 29.5 / #2d89a8 32.8 / #3ca1b2 21.4 / #5bbabc 8.6 / #a1e2e8 7.0 %）から求めた面積加重平均。
// 近景の 4 色ランプも同じ面積比へ合わせてあるので、ズームしても平均色は動かない。
const vec3 riverMean = vec3(44.2, 111.9, 162.2);
const vec3 lakeMean = vec3(56.0, 142.0, 168.0);
// 岸の 1 vox 泡線が占める面積の目安。泡線を別に描く距離では、水面側からその分を引いて平均を保つ。
const float riverFoamShare = 0.10;
const float lakeFoamShare = 0.03;

// 洞窟 mood の平均発光（OFF の発光式 × 面積加重、0.52 込み）。川・湖の順。
const vec3 waterMeanGlow[2] = vec3[2](vec3(0.0261, 0.0643, 0.0876), vec3(0.0104, 0.0297, 0.0347));

vec3 waterSwell(bool lake, vec2 world)
{
    float swell = waterNoise(world * (0.52 / 16.0) + vec2(waterTime.y, 0.0)).b;
    // 遠景では 1 vox の模様を平均色へ落とし、低周波のうねりだけを残す。
    return (lake ? lakeMean : riverMean) * (0.95 + 0.09 * swell);
}

#ifndef ENVFX_WATER_FAR
// 岸の泡線を別に描く距離（footprint < 1.65）で、模様が溶けていく先の水色。
vec3 waterBody(bool lake, vec2 world, vec3 foam, float footprint)
{
    float share = lake ? lakeFoamShare : riverFoamShare;
    vec3 swell = waterSwell(lake, world);
    return mix(swell, (swell - share * foam) / (1.0 - share), 1.0 - smoothstep(1.61, 1.65, footprint));
}

// 二相の移流を混ぜるとき、B（低周波）は分散を保って閾値が位相に依存しないようにする。
// R（割れ目距離）は 0 付近に偏るため、正規化すると負になる。単純に混ぜる。
vec2 waterBlend(vec2 a, vec2 b, float w)
{
    const float muB = 0.5351;  // 共有ノイズ B の平均（256² から計算）
    float blendedB = (mix(a.y, b.y, w) - muB) / sqrt(w * w + (1.0 - w) * (1.0 - w)) + muB;
    return vec2(mix(a.x, b.x, w), clamp(blendedB, 0.0, 1.0));
}

// 川の模様の周期（1 周期 0.667 m）を 4 m 以内で繰り返さないよう、量子化済みの座標を非整合な周期で歪める。
vec2 waterWarp(vec2 q)
{
    const float tau = 6.2831853;
    return 0.125 * vec2(sin(tau * (q.x / 3.1 + q.y / 4.7) + 0.7), sin(tau * (q.x / 5.3 - q.y / 3.7) + 2.1));
}
#endif

#ifndef ENVFX_WATER_FAR
in vec3 waterLocal;
flat in vec2 waterAxisX;

vec3 waterfallColor()
{
    // 滝の幅方向は段の奥行きから独立させ、縦長の筋を一相で流す。
    vec2 world = vec2(dot(fragPosition.xz, waterAxisX), fragPosition.y);
    vec2 q = floor(world * 24.0 + 1e-4) / 24.0;
    float fall = waterNoise((q + vec2(0.0, waterTime.z)) * vec2(14.0, 5.5) / 16.0).r;
    // 上下 1 vox は SRPG_PALETTE の白泡で固定する。
    if (waterLocal.y >= 0.375 - 1.0/24.0 || waterLocal.y <= -0.125 + 1.0/24.0 || fall >= 0.28)
        return vec3(238, 250, 255);
    return fall < 0.12 ? riverRamp[2] : riverRamp[3];
}

// 北・東・南・西。河川の開口は最外周 3 vox で断面も速度も隣のタイルと揃える。
const vec2 riverEdges[4] = vec2[4](vec2(0,-1), vec2(1,0), vec2(0,1), vec2(-1,0));
const int riverMasks[6] = int[6](5, 3, 11, 15, 4, 5);
const int riverInflows[6] = int[6](1, 1, 1, 9, 0, 1);

vec2 riverField(int shape, vec2 p, out float bank)
{
    // T 字の N/W 合流 → E。断面は既存の T 字を共有する。
    bool mergeEast = shape == 9;
    if (mergeEast) shape = 2;
    if (shape == 0 || shape == 5)
    {
        bank = 0.25 - abs(p.x);
        return vec2(0, 1);
    }
    int mask = riverMasks[shape], inflow = mergeEast ? 9 : riverInflows[shape];
    float nearest = 2.0, edgeAlong = -1.0, edgeSide = 0.0;
    vec2 blended = vec2(0), edgeFlow = vec2(0);
    float weightSum = 0.0;
    for (int i = 0; i < 4; ++i)
    {
        int bit = 1 << i;
        if ((mask & bit) == 0) continue;
        vec2 edge = riverEdges[i];
        float along = dot(p, edge), across = abs(dot(p, vec2(-edge.y, edge.x)));
        nearest = min(nearest, length(vec2(across, min(0.0, along))));
        vec2 flow = (inflow & bit) != 0 ? -edge : edge;
        // 合流点では開口までの距離の逆二乗で方向を混ぜ、中央の速度を落とす。
        vec2 toEdge = p - 0.5 * edge;
        float weight = 1.0 / (0.015625 + dot(toEdge, toEdge));
        blended += weight * flow;
        weightSum += weight;
        if (along > edgeAlong) { edgeAlong = along; edgeFlow = flow; edgeSide = across; }
    }
    if (edgeAlong >= 0.375)
    {
        bank = 0.25 - edgeSide;
        return edgeFlow;
    }
    vec2 flow = vec2(0, 1);
    if (shape == 1)
    {
        vec2 arc = p - vec2(0.5, -0.5);
        nearest = abs(length(arc) - 0.5);
        flow = normalize(vec2(arc.y, -arc.x));
    }
    else if (shape == 2 || shape == 3)
        flow = blended / weightSum * smoothstep(0.04, 0.27, length(p));
    else if (shape == 4)
        flow = p / max(length(p), 1e-5) * smoothstep(0.015, 0.12, length(p));
    float edgeBlend = smoothstep(0.26, 0.375, edgeAlong);
    // 曲がりの岸は実際の円弧で測る。直線への切替は開口の最外周に限る。
    bank = shape == 1 ? 0.25 - nearest : mix(0.25 - nearest, 0.25 - edgeSide, edgeBlend);
    return mix(flow, edgeFlow, edgeBlend);
}

float lakeBank(int shape, vec2 p)
{
    if (shape == 6) return 1.0;
    // 湖岸ビルダーの 24 vox 距離場。外縁の距離は接続する岸と共有する。
    vec2 cell = vec2(p.x + 0.5, 0.5 - p.y) * 24.0 - 0.5;
    float edge = min(min(cell.x, cell.y), 23.0 - max(cell.x, cell.y));
    float wiggle = clamp(edge / 4.0, 0.0, 1.0) *
        (0.95 * sin(cell.x * 0.42 + cell.y * 0.29) + 0.65 * cos(cell.y * 0.37 - cell.x * 0.21));
    float distance = shape == 7 ? p.y : 0.5 - length(p - vec2(0.5, 0.5));
    if (shape == 8 && p.x >= 0.375) distance = mix(distance, p.y, smoothstep(0.375, 0.475, p.x));
    if (shape == 8 && p.y >= 0.375) distance = mix(distance, p.x, smoothstep(0.375, 0.475, p.y));
    return distance - wiggle / 24.0;
}

vec3 waterDetail(bool lake, vec2 world)
{
#ifndef ENVFX_WATER_DEEP
    if (waterTime.z >= 0.0) return waterfallColor();
#endif
    float footprint = waterTime.w;
    if (footprint <= 0.0)
        footprint = 24.0 * max(length(dFdx(world)), length(dFdy(world)));
    if (footprint >= 1.65) return waterSwell(lake, world);
    vec2 q = floor(world * 24.0 + 1e-4) / 24.0;
#ifdef ENVFX_WATER_DEEP
    // 岸を持たない水平湖面は、湖岸・河川の距離場を評価しない。
    float bank = 1.0;
    vec2 flow = vec2(0.8, 0.6) * waterShape.y;
#else
    int shape = int(waterShape.x);
    vec2 p = (floor(clamp(waterLocal.xz, vec2(-0.49999), vec2(0.49999)) * 24.0 + 1e-4) + 0.5) / 24.0;
    float bank;
    vec2 flow;
    if (lake)
    {
        flow = vec2(0.8, 0.6) * waterShape.y;
        bank = lakeBank(shape, p);
    }
    else
    {
        vec2 localFlow = riverField(shape, p, bank) * waterShape.y;
        flow = mat2(waterAxisX, vec2(-waterAxisX.y, waterAxisX.x)) * localFlow;
    }
#endif
    if (bank < 1.0/24.0)
    {
        vec3 foam = lake ? vec3(206, 240, 246) : riverRamp[3];
        // 1 vox の泡線は footprint 1.61 まで色を保ち、1.65 で平均色へ溶かす（ortho 約 24 まで線として残る）。
        return mix(foam, waterSwell(lake, world), smoothstep(1.61, 1.65, footprint));
    }
    // 湖は横長のグリントになるよう、奥行き方向を細かく読む。
    vec2 frequency = (lake ? vec2(1.55, 6.2) : vec2(28.8)) / 16.0;
    // 細い川でもテクスチャ全体を横切るよう、川の模様は 31° 回して読む（面積比が位置に依存しない）。
    mat2 turn = lake ? mat2(1.0, 0.0, 0.0, 1.0) : mat2(0.857, 0.515, -0.515, 0.857);
    vec2 uv = turn * (q * frequency + (lake ? vec2(0.0) : waterWarp(q)));
    vec2 noise;
    if (waterShape.w < 0.5)
        noise = waterNoise(uv).rb;
    else
    {
        float a = waterTime.x, b = fract(a + 0.5);
        vec2 travel = turn * (flow * frequency * 0.5);
        noise = waterBlend(waterNoise(uv - a * travel).rb, waterNoise(uv - b * travel).rb, abs(2.0 * a - 1.0));
    }
    float dark = lake ? 0.55 : 0.38;
    float bright = lake ? 0.60 : 0.85;
    vec3 nearColor;
    // 湖岸は設定幅の内側を割れ目距離で間引いた泡にする。川は岸の 1 vox 線だけ。
    bool foam = lake && bank < waterShape.z && noise.x < 0.12;
    if (foam || noise.x > (lake ? 0.62 : 0.90))
        nearColor = lake ? lakeRamp[3] : riverRamp[3];
    else if (noise.y < dark)
        nearColor = lake ? lakeRamp[0] : riverRamp[0];
    else if (noise.y < bright)
        nearColor = lake ? lakeRamp[1] : riverRamp[1];
    else
        nearColor = lake ? lakeRamp[2] : riverRamp[2];
    if (footprint <= 0.85) return nearColor;
    vec3 foamColor = lake ? vec3(206, 240, 246) : riverRamp[3];
    return mix(nearColor, waterBody(lake, world, foamColor, footprint), smoothstep(0.85, 1.65, footprint));
}
#endif

float waterRippleAmount(bool lake, vec2 world)
{
    float amount = 0.0;
#ifdef ENVFX_WATER_FAR
    // 遠景シェーダーは岸距離場を省くため、岸形状では波紋を出さない。
    if (int(waterShape.x) != 6) return 0.0;
#endif
#if !defined(ENVFX_WATER_DEEP) && !defined(ENVFX_WATER_FAR)
    int shape = int(waterShape.x);
    vec2 p = (floor(clamp(waterLocal.xz, vec2(-0.49999), vec2(0.49999)) * 24.0 + 1e-4) + 0.5) / 24.0;
    float bank;
    if (lake) bank = lakeBank(shape, p);
    else riverField(shape, p, bank);
    if (bank < 1.0/24.0) return 0.0;
#endif
    for (int i = 0; i < waterRippleCount; ++i)
    {
        vec4 ripple = waterRippleCenterRadius[i];
        if (abs(fragPosition.y - ripple.y) > 0.015) continue;
        float distanceToCenter = length(world - ripple.xz);
        float width = max(0.035, fwidth(distanceToCenter) * 1.25);
        float ring = 1.0 - smoothstep(width, width * 2.0, abs(distanceToCenter - ripple.w));
        amount = max(amount, ring * waterRippleAlpha[i]);
    }
    return amount;
}
#endif

void main()
{
    vec4 texel = texture(texture0, fragTexCoord);
#ifdef ENVFX_GRASS
    texel.rgb = grassColor(texel.rgb);
#endif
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
#ifdef ENVFX_WATER
#ifdef ENVFX_WATER_DEEP
    bool lake = true;
#else
    bool lake = waterShape.x >= 6.0 && waterShape.x <= 8.0;
#endif
#ifdef ENVFX_WATER_FAR
    base.rgb = waterSwell(lake, fragPosition.xz) / 255.0;
#else
    base.rgb = waterDetail(lake, fragPosition.xz) / 255.0;
#endif
    if (waterRippleCount > 0 && n.y > 0.7 && waterTime.z < 0.0)
    {
        float ripple = waterRippleAmount(lake, fragPosition.xz);
        base.rgb = mix(base.rgb, vec3(0.65, 0.89, 1.0), ripple * 0.42);
    }
    base.a = 1.0;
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

#ifdef ENVFX_WATER
    bool top = ndotl > 0.38 || n.y > 0.7;
    bool middle = ndotl > -0.05;
    vec3 shade;
    if (caveMood != 0)
    {
        shade = top ? vec3(0.76, 0.79, 0.89) : middle ? vec3(0.60, 0.63, 0.74) : vec3(0.42, 0.45, 0.56);
        shade = mix(vec3(0.32, 0.34, 0.46), shade, shadowVis) + ptLight;
    }
    else
    {
        shade = top ? vec3(1.03, 1.02, 1.00) : middle ? vec3(0.91, 0.90, 0.94) : vec3(0.74, 0.72, 0.80);
        shade = mix(vec3(0.66, 0.68, 0.80), shade, shadowVis) + ptLight;
    }
    vec3 waterLit = base.rgb * shade;
    if (caveMood != 0)
    {
        // OFF の洞窟照明と同じ発光項を、ランプで選んだ色へ当てる（明るく鮮やかな色ほど強く光る）。
        float maxC = max(base.r, max(base.g, base.b));
        float sat = maxC - min(base.r, min(base.g, base.b));
        vec3 glow = base.rgb * (smoothstep(0.36, 0.62, sat) * smoothstep(0.55, 0.82, maxC) * 0.52);
        // 近景は色ごとの発光。平均色へ溶ける距離では、4〜5 色の面積加重で求めた平均発光へ寄せる
        // （平均色にかけた発光は、各色の発光の平均より小さくなるため）。滝は近景のまま。
        float glowBlend = 1.0;
#ifndef ENVFX_WATER_FAR
        float glowFootprint = waterTime.w;
        if (glowFootprint <= 0.0)
            glowFootprint = 24.0 * max(length(dFdx(fragPosition.xz)), length(dFdy(fragPosition.xz)));
        glowBlend = smoothstep(0.85, 1.65, glowFootprint);
#ifndef ENVFX_WATER_DEEP
        if (waterTime.z >= 0.0) glowBlend = 0.0;
#endif
#endif
        waterLit += mix(glow, lake ? waterMeanGlow[1] : waterMeanGlow[0], glowBlend);
        // 白飛び（いずれかのチャンネル ≥ 250）を出さないよう、成分ごとのソフトニーで 0.975 未満に収める。
        // 明部は OFF の発光より少し抑えられるが、knee 以下の色と滝の白（輝度 215 超）は変わらない。
        const float waterCap = 0.975, waterKnee = 0.88;
        vec3 waterExcess = max(waterLit - vec3(waterKnee), vec3(0.0));
        waterLit = min(waterLit, vec3(waterKnee)) + (waterCap - waterKnee) * waterExcess / (vec3(waterCap - waterKnee) + waterExcess);
    }
    finalColor = vec4(clamp(waterLit, 0.0, 1.0), 1.0);
#elif defined(ENVFX_MAGMA)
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
        vec3 lit = base.rgb * (shade + ptLight);
#if !defined(ENVFX) && !defined(ENVFX_MAGMA) && !defined(ENVFX_WATER) && !defined(ENVFX_GRASS)
        lit = applyGroundSurfaceWeather(lit, n);
#endif
        finalColor = vec4(clamp(lit, 0.0, 1.0), base.a);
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
#if !defined(ENVFX) && !defined(ENVFX_MAGMA) && !defined(ENVFX_WATER) && !defined(ENVFX_GRASS)
    lit = applyGroundSurfaceWeather(lit, n);
#endif
#ifdef ENVFX
    if (envfxActive()) lit = applyEnvfx(lit, base.rgb, n, ndotl, lit, 1.0, 0.0);
#endif
    finalColor = vec4(lit, base.a);
#endif
}
