#version 330

in vec2 fragTexCoord;
out vec4 finalColor;
uniform sampler2D texture0;

#if defined(HYBRID_OUTLINE)
uniform sampler2D sceneDepth;
uniform int drawInk;

void main()
{
    ivec2 p = ivec2(gl_FragCoord.xy);
    vec4 body = texelFetch(texture0, p, 0);
    if (body.a > 0.5) {
        gl_FragDepth = texelFetch(sceneDepth, p, 0).r;
        finalColor = body;
        return;
    }
    if (drawInk == 0) discard;
    const ivec2 cross[4] = ivec2[4](ivec2(-1,0), ivec2(1,0), ivec2(0,-1), ivec2(0,1));
    ivec2 size = textureSize(texture0, 0);
    float nearest = 1.0;
    for (int i = 0; i < 4; ++i) {
        ivec2 q = p + cross[i];
        if (any(lessThan(q, ivec2(0))) || any(greaterThanEqual(q, size))) continue;
        if (texelFetch(texture0, q, 0).a > 0.5)
            nearest = min(nearest, texelFetch(sceneDepth, q, 0).r);
    }
    if (nearest >= 1.0) discard;
    gl_FragDepth = nearest;
    finalColor = vec4(18.0, 10.0, 22.0, 255.0) / 255.0;
}

#elif defined(HYBRID_SPRITE)
uniform sampler2D normalTex;
uniform sampler2D depthTex;
uniform vec4 cell;
uniform vec2 pivot;
uniform vec2 depthRange;
uniform float ppm;
uniform vec3 anchor;
uniform vec3 viewRight;
uniform vec3 viewUp;
uniform vec3 viewForward;
uniform vec3 bakedRight;
uniform vec3 bakedUp;
uniform vec3 bakedForward;
uniform mat4 viewProjection;
uniform int useBakedDepth;

void main()
{
    ivec2 pixel = clamp(ivec2(floor(fragTexCoord * vec2(textureSize(texture0, 0)) - cell.xy)),
                        ivec2(0), ivec2(cell.zw) - 1);
    ivec2 p = pixel + ivec2(cell.xy);
    vec4 base = texelFetch(texture0, p, 0);
    if (base.a < 0.5) discard;
    vec2 bytes = floor(texelFetch(depthTex, p, 0).rg * 255.0 + 0.5);
    float depth = useBakedDepth != 0
        ? mix(depthRange.x, depthRange.y, (bytes.x * 256.0 + bytes.y) / 65535.0) - 8.0 : 0.0;
    vec2 offset = (vec2(pixel) - pivot) / ppm;
    vec3 position = anchor + viewRight * offset.x - viewUp * offset.y + viewForward * depth;
    vec4 projected = viewProjection * vec4(position, 1.0);
    gl_FragDepth = projected.z / projected.w * 0.5 + 0.5;
    vec3 n = texelFetch(normalTex, p, 0).rgb * 2.0 - 1.0;
    vec3 normal = normalize(n.x * bakedRight + n.y * bakedUp - n.z * bakedForward);
    finalColor = vec4(relight(base.rgb, position, normal, celBand(normal), 1.0), 1.0);
}

#elif defined(HYBRID_SHADOW)
uniform float proxyAlpha;

void main()
{
    vec2 p = (fragTexCoord - 0.5) * 4.0;
    float contact = 1.0 - smoothstep(0.28, 1.0, length(p / vec2(0.55, 0.39)));
    vec2 direction = normalize(vec2(-0.428, -0.491));
    vec2 q = p - direction * clamp(dot(p, direction), 0.0, 1.35);
    float proxy = 1.0 - smoothstep(0.30, 1.0, length(q) / 0.37);
    // 単一の地面レシーバーで合成し、同じ画素に影を二重乗算しない。
    float opacity = max(contact * 0.54, proxy * proxyAlpha * 0.34);
    if (opacity <= 0.0) discard;
    finalColor = vec4(0.11, 0.09, 0.16, opacity);
}
#endif
