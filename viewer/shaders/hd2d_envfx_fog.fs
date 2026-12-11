#version 330

in vec2 fragTexCoord;
out vec4 finalColor;
uniform sampler2D texture0;
uniform sampler2D fogDepth;
uniform mat4 inverseViewProjection;
uniform vec2 renderSize;
uniform vec3 cameraPosition;
uniform vec3 fogColor;
uniform float fogDensity;
uniform float fogReferenceVisibility;
uniform float fogHeightMin;
uniform float fogHeightMax;
uniform float fogBaseHeight;

void main()
{
    ivec2 pixel = ivec2(gl_FragCoord.xy);
    vec4 source = texelFetch(texture0, pixel, 0);
    float depth = texelFetch(fogDepth, pixel, 0).r;
    if (depth >= 0.999999 || fogDensity <= 0.0 || fogReferenceVisibility <= 0.0) {
        finalColor = source;
        return;
    }

    vec2 uv = (vec2(pixel) + vec2(0.5)) / renderSize;
    vec4 worldH = inverseViewProjection * vec4(uv * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0);
    if (abs(worldH.w) < 1e-8) {
        finalColor = source;
        return;
    }
    vec3 world = worldH.xyz / worldH.w;
    vec3 ray = world - cameraPosition;
    float distanceM = length(ray);
    if (distanceM <= 1e-6) {
        finalColor = source;
        return;
    }
    ray /= distanceM;

    float loY = fogBaseHeight + fogHeightMin;
    float hiY = fogBaseHeight + fogHeightMax;
    float layerLength = 0.0;
    if (abs(ray.y) < 1e-5) {
        if (cameraPosition.y >= loY && cameraPosition.y <= hiY) layerLength = distanceM;
    } else {
        float a = (loY - cameraPosition.y) / ray.y;
        float b = (hiY - cameraPosition.y) / ray.y;
        float begin = max(0.0, min(a, b));
        float end = min(distanceM, max(a, b));
        layerLength = max(0.0, end - begin);
    }
    float opticalDepth = clamp(fogDensity, 0.0, 1.0) *
        (distanceM / fogReferenceVisibility + layerLength * 1.8 / fogReferenceVisibility);
    float transmittance = exp(-min(opticalDepth, 20.0));
    finalColor = vec4(mix(fogColor, source.rgb, transmittance), source.a);
}
