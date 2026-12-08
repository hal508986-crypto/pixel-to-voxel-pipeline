#version 330

in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragWorldPos;
uniform sampler2D texture0;
uniform vec4 colDiffuse;
uniform vec3 camPos;
uniform vec3 camForward;
uniform float depthNear;
uniform float depthFar;
out vec4 finalColor;

void main()
{
    vec4 base = texture(texture0, fragTexCoord) * colDiffuse * fragColor;
    if (base.a < 0.05) discard;
    float d = dot(fragWorldPos - camPos, camForward);
    float t = clamp((d - depthNear) / (depthFar - depthNear), 0.0, 1.0);
    uint q = uint(floor(t * 65535.0 + 0.5));
    finalColor = vec4(float(q >> 8u) / 255.0, float(q & 255u) / 255.0, 0.0, 1.0);
}
