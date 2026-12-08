#version 330

// P4-S05: 同じアトラスページのスプライトを 1 回の instanced draw にまとめる。
// 1 体ごとの値（アンカー・焼き込み原点・セル矩形・ID 色）はインスタンス属性で渡す。
layout(location = 0) in vec2 corner;
layout(location = 1) in vec4 anchorOrigin;
layout(location = 2) in vec4 instanceCell;
layout(location = 3) in vec4 instanceId;

uniform mat4 sceneViewProj;
uniform vec3 camRight;
uniform vec3 camUp;
uniform vec2 pivot;
uniform float ppm;

out vec2 cellPixel;
flat out vec4 spriteAnchor;
flat out vec4 spriteCell;
flat out vec3 spriteId;

void main()
{
    cellPixel = corner * instanceCell.zw;
    spriteAnchor = anchorOrigin;
    spriteCell = instanceCell;
    spriteId = instanceId.rgb;
    vec2 offset = (cellPixel - 0.5 - pivot) / ppm;
    gl_Position = sceneViewProj * vec4(anchorOrigin.xyz + offset.x * camRight - offset.y * camUp, 1.0);
}
