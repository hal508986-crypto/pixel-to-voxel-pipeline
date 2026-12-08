#version 330
#include "hd2d_lighting.glsl"

in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragWorldPos;
in vec3 fragWorldNormal;
uniform sampler2D texture0;
uniform vec4 colDiffuse;
uniform int diagnostic;
uniform vec3 objectColor;
out vec4 finalColor;

void main()
{
    vec4 base = texture(texture0, fragTexCoord) * colDiffuse * fragColor;
    if (base.a < 0.5) discard;
    finalColor = diagnostic != 0 ? vec4(objectColor, 1.0) :
        vec4(mixedLighting(base.rgb, fragWorldPos, normalize(fragWorldNormal)), 1.0);
}
