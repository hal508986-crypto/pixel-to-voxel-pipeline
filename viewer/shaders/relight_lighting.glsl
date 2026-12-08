uniform int shadingModel;
uniform vec3 dirLight;
uniform vec3 dirColor;
uniform vec3 ambient;
uniform int pointCount;
uniform vec4 pointPositionRadius[4];
uniform vec4 pointColorIntensity[4];

vec3 hemisphere(vec3 normal)
{
    return mix(vec3(0.46, 0.48, 0.56), vec3(0.66, 0.68, 0.72), normal.y * 0.5 + 0.5);
}

int celBand(vec3 normal)
{
    float facing = dot(normal, dirLight);
    if (facing > 0.38 || normal.y > 0.7) return 2;
    return facing > -0.05 ? 1 : 0;
}

vec3 pointLighting(vec3 position, vec3 normal, float firstPointVisibility)
{
    vec3 result = vec3(0.0);
    for (int i = 0; i < pointCount; ++i)
    {
        vec3 toLight = pointPositionRadius[i].xyz - position;
        float distance2 = dot(toLight, toLight);
        float distance = sqrt(distance2);
        float radius = pointPositionRadius[i].w;
        float cutoff = 1.0 - smoothstep(0.0, radius, distance);
        float diffuse = max(dot(normal, toLight / max(distance, 0.0001)), 0.0);
        float visibility = i == 0 ? firstPointVisibility : 1.0;
        result += pointColorIntensity[i].rgb * pointColorIntensity[i].w * diffuse * visibility *
                  cutoff * cutoff / (1.0 + distance2);
    }
    return result;
}

vec3 relight(vec3 base, vec3 position, vec3 normal, int band, float firstPointVisibility)
{
    if (shadingModel == 3) return base;
    vec3 illumination;
    if (shadingModel == 2)
    {
        const vec3 tones[3] = vec3[3](vec3(0.74, 0.72, 0.80), vec3(0.91, 0.90, 0.94),
                                     vec3(1.03, 1.02, 1.00));
        vec3 hemi = hemisphere(normal);
        illumination = hemi + (tones[band] - hemi) * dirColor;
        // 白色キーの Cel 階調を保ちつつ、半球環境光に応じて弱く補正する。
        illumination += (hemi - hemisphere(vec3(0.0))) * 0.15;
    }
    else
    {
        illumination = (shadingModel == 0 ? ambient : hemisphere(normal)) +
                       max(dot(normal, dirLight), 0.0) * dirColor;
    }
    // 入力の bakedColor に含まれる AO をそのまま保持する。
    return clamp(base * (illumination + pointLighting(position, normal, firstPointVisibility)), 0.0, 1.0);
}
