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

out vec4 finalColor;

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
    vec3 l = normalize(lightDir);
    float ndotl = dot(n, l);

    if (celShading != 0)
    {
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
        finalColor = vec4(clamp(base.rgb * shade, 0.0, 1.0), base.a);
        return;
    }

    // Standard quarter-view directional + hemisphere ambient shading
    float diff = max(ndotl, 0.0);
    float hemi = 0.5 * n.y + 0.5;
    vec3 ambient = mix(vec3(0.46, 0.48, 0.56), vec3(0.66, 0.68, 0.72), hemi);
    vec3 keyLight = vec3(0.56, 0.54, 0.50) * diff;

    vec3 fillDir = normalize(vec3(-0.6, 0.35, -0.7));
    vec3 fillLight = vec3(0.14, 0.16, 0.22) * max(dot(n, fillDir), 0.0);

    vec3 lit = base.rgb * clamp(ambient + keyLight + fillLight, vec3(0.0), vec3(1.18));
    finalColor = vec4(lit, base.a);
}
