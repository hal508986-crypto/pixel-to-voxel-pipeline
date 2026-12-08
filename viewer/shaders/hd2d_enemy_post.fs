#version 330
// 3D GLB を描いた別 FBO を本シーンへ合成し、外周へ #120A16 の縁取り（thickness px）を足す。
uniform sampler2D texture0;
uniform sampler2D sceneDepth;
uniform int thickness;
out vec4 finalColor;

void main()
{
    ivec2 p = ivec2(gl_FragCoord.xy);
    vec4 body = texelFetch(texture0, p, 0);
    if (body.a > 0.5)
    {
        gl_FragDepth = texelFetch(sceneDepth, p, 0).r;
        finalColor = vec4(body.rgb, 1.0);
        return;
    }
    const ivec2 cross[4] = ivec2[4](ivec2(-1,0), ivec2(1,0), ivec2(0,-1), ivec2(0,1));
    ivec2 size = textureSize(texture0, 0);
    float nearest = 1.0;
    for (int i = 0; i < 4; ++i)
    {
        ivec2 q = p + cross[i] * thickness;
        if (any(lessThan(q, ivec2(0))) || any(greaterThanEqual(q, size))) continue;
        if (texelFetch(texture0, q, 0).a > 0.5) nearest = min(nearest, texelFetch(sceneDepth, q, 0).r);
    }
    if (nearest >= 1.0) discard;
    gl_FragDepth = nearest;
    finalColor = vec4(vec3(18.0, 10.0, 22.0) / 255.0, 1.0);
}
