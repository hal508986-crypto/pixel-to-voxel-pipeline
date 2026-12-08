#version 330

// 頂点属性なしで画面全体を覆う三角形を作る（ポスト処理用）。
void main()
{
    vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
