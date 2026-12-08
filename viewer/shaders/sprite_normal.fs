#version 330

in vec2 fragTexCoord;
in vec4 fragColor;
in vec3 fragWorldNormal;
uniform sampler2D texture0;
uniform vec4 colDiffuse;
uniform vec3 camRight;
uniform vec3 camUp;
uniform vec3 camBack;
out vec4 finalColor;

void main()
{
    vec4 base = texture(texture0, fragTexCoord) * colDiffuse * fragColor;
    if (base.a < 0.05) discard;
    vec3 n = dot(fragWorldNormal, fragWorldNormal) > 0.0
        ? normalize(fragWorldNormal) : vec3(0.0, 1.0, 0.0);
    vec3 nCam = normalize(vec3(dot(n, camRight), dot(n, camUp), dot(n, camBack)));
    finalColor = vec4(nCam * 0.5 + 0.5, 1.0);
}
