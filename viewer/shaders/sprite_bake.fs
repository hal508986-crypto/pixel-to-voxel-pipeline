#version 330

in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragNormal;

uniform sampler2D texture0;
uniform vec4 colDiffuse;
uniform int celShading;
uniform int bladeMask;
uniform vec3 lightDir;

out vec4 finalColor;

void main()
{
    vec4 base = texture(texture0, fragTexCoord) * colDiffuse * fragColor;
    if (base.a < 0.05) discard;
    if (bladeMask != 0)
    {
        finalColor = vec4(1.0);
        return;
    }

    // 現行 voxel_lit.fs の通常セル分岐と同じ係数。上面は明るい段に入れる。
    if (celShading != 0)
    {
        vec3 n = dot(fragNormal, fragNormal) > 0.0 ? normalize(fragNormal) : vec3(0.0, 1.0, 0.0);
        float ndotl = dot(n, lightDir);
        vec3 shade;
        if (ndotl > 0.38 || n.y > 0.7) shade = vec3(1.03, 1.02, 1.00);
        else if (ndotl > -0.05) shade = vec3(0.91, 0.90, 0.94);
        else shade = vec3(0.74, 0.72, 0.80);
        base.rgb = clamp(base.rgb * shade, 0.0, 1.0);
    }
    finalColor = vec4(base.rgb, 1.0);
}
