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
uniform vec3 pointLightPos1;
uniform vec3 pointLightColor1;
uniform float pointLightPower1;

uniform int enableShadow;
uniform mat4 lightVP;
uniform sampler2D shadowMap;
uniform float shadowTexelSize;
uniform int caveMood;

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

vec3 evalPointLight(vec3 p, vec3 n, vec3 lp, vec3 lc, float power)
{
    if (power <= 0.001) return vec3(0.0);
    vec3 toL = lp - p;
    float d = length(toL);
    vec3 ldir = toL / max(d, 0.001);
    float ndl = clamp(dot(n, ldir) * 0.72 + 0.28, 0.0, 1.0);
    float att = power / (1.0 + 0.55 * d + 0.42 * d * d);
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
    if (pointLightPower0 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos0, pointLightColor0, pointLightPower0);
    if (pointLightPower1 > 0.001) ptLight += evalPointLight(fragPosition, n, pointLightPos1, pointLightColor1, pointLightPower1);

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
    finalColor = vec4(lit, base.a);
}
