#pragma once

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <array>
#include <vector>

// Persistent GPU instance-matrix VBO wrapper for OpenGL 3.3 / raylib 5.5.
// Eliminates raylib's DrawMeshInstanced per-frame malloc + glGenBuffers + glBufferData + glDeleteBuffers overhead!
class PersistentInstanceBuffer
{
public:
    void Upload(const std::vector<Matrix>& transforms, bool dynamic = false)
    {
        count_ = static_cast<int>(transforms.size());
        if (count_ <= 0) return;

        scratch_.resize(static_cast<size_t>(count_));
        for (int i = 0; i < count_; ++i)
        {
            scratch_[static_cast<size_t>(i)] = MatrixToFloatV(transforms[static_cast<size_t>(i)]);
        }
        UploadRaw(scratch_.data(), count_, dynamic);
    }

    void UploadFloat16(const std::vector<float16>& packed, bool dynamic = true)
    {
        count_ = static_cast<int>(packed.size());
        if (count_ <= 0) return;
        UploadRaw(packed.data(), count_, dynamic);
    }

    void Reserve(int maxInstances)
    {
        if (maxInstances <= capacity_) return;
        Unload();
        capacity_ = maxInstances;
        dynamic_ = true;
        std::vector<float16> zeros(static_cast<size_t>(capacity_));
        vboId_ = rlLoadVertexBuffer(zeros.data(), capacity_ * static_cast<int>(sizeof(float16)), true);
        count_ = 0;
    }

    unsigned int VboId() const { return vboId_; }
    int Count() const { return count_; }
    int Capacity() const { return capacity_; }

    void Unload()
    {
        if (vboId_ > 0)
        {
            rlUnloadVertexBuffer(vboId_);
            vboId_ = 0;
        }
        capacity_ = 0;
        count_ = 0;
    }

    ~PersistentInstanceBuffer() { Unload(); }

    PersistentInstanceBuffer() = default;
    PersistentInstanceBuffer(const PersistentInstanceBuffer&) = delete;
    PersistentInstanceBuffer& operator=(const PersistentInstanceBuffer&) = delete;
    PersistentInstanceBuffer(PersistentInstanceBuffer&& other) noexcept
        : vboId_(other.vboId_), capacity_(other.capacity_), count_(other.count_),
          dynamic_(other.dynamic_), scratch_(std::move(other.scratch_))
    {
        other.vboId_ = 0;
        other.capacity_ = 0;
        other.count_ = 0;
    }
    PersistentInstanceBuffer& operator=(PersistentInstanceBuffer&& other) noexcept
    {
        if (this != &other)
        {
            Unload();
            vboId_ = other.vboId_;
            capacity_ = other.capacity_;
            count_ = other.count_;
            dynamic_ = other.dynamic_;
            scratch_ = std::move(other.scratch_);
            other.vboId_ = 0;
            other.capacity_ = 0;
            other.count_ = 0;
        }
        return *this;
    }

private:
    void UploadRaw(const float16* data, int n, bool dynamic)
    {
        const int bytes = n * static_cast<int>(sizeof(float16));
        if (vboId_ == 0 || n > capacity_ || (dynamic && !dynamic_))
        {
            int prevCap = capacity_;
            Unload();
            capacity_ = dynamic ? std::max(n, prevCap * 2) : n;
            dynamic_ = dynamic;
            if (capacity_ > n)
            {
                std::vector<float16> padded(static_cast<size_t>(capacity_));
                std::copy(data, data + n, padded.begin());
                vboId_ = rlLoadVertexBuffer(padded.data(), capacity_ * static_cast<int>(sizeof(float16)), dynamic);
            }
            else
            {
                vboId_ = rlLoadVertexBuffer(data, bytes, dynamic);
            }
        }
        else
        {
            rlUpdateVertexBuffer(vboId_, data, bytes, 0);
        }
        count_ = n;
    }

    unsigned int vboId_ = 0;
    int capacity_ = 0;
    int count_ = 0;
    bool dynamic_ = false;
    std::vector<float16> scratch_;
};

// E5b-1: インスタンスごとの vec4 属性（風。location 14、divisor 1）の動的 VBO。
// 配置行列のバッファ（PersistentInstanceBuffer）と同じ順序・同じ個数で毎フレーム詰め直す。容量が足りないときだけ作り直す。
class InstanceAttribBuffer
{
public:
    static constexpr unsigned int Location = 14;   // 10〜13 = 配置行列、15 = E6/E7 用に予約
    static constexpr int RingSize = 3;             // 描画中の VBO を直接書き換えないための輪番（in-flight 最大 3 に合わせる）

    // data は count 個の vec4（float 4 つ）。更新の費用（GL へ渡す時間）は呼び出し側が計測する。
    // ring = false なら 1 本の VBO を使い回す（E5b-1 の最初の実装。比較用）。
    void Upload(const float* data, int count, bool ring = true)
    {
        count_ = count;
        if (count <= 0) return;
        const int slots = ring ? RingSize : 1;
        if (vbo_[0] == 0 || count > capacity_ || slots != slots_)
        {
            Unload();
            slots_ = slots;
            capacity_ = std::max(count, 64);
            std::vector<float> zeros(static_cast<size_t>(capacity_) * 4, 0.0f);
            std::copy(data, data + static_cast<size_t>(count) * 4, zeros.begin());
            for (int i = 0; i < slots_; ++i) vbo_[i] = rlLoadVertexBuffer(zeros.data(), capacity_ * 16, true);
            count_ = count;
            current_ = 0;
            return;
        }
        current_ = (current_ + 1) % slots_;
        rlUpdateVertexBuffer(vbo_[current_], data, count * 16, 0);
    }

    unsigned int VboId() const { return vbo_[current_]; }
    int Count() const { return count_; }
    int Capacity() const { return capacity_; }

    void Unload()
    {
        for (auto& id : vbo_)
        {
            if (id > 0) rlUnloadVertexBuffer(id);
            id = 0;
        }
        capacity_ = 0;
        count_ = 0;
        current_ = 0;
    }

    ~InstanceAttribBuffer() { Unload(); }
    InstanceAttribBuffer() = default;
    InstanceAttribBuffer(const InstanceAttribBuffer&) = delete;
    InstanceAttribBuffer& operator=(const InstanceAttribBuffer&) = delete;
    InstanceAttribBuffer(InstanceAttribBuffer&& other) noexcept { Take(other); }
    InstanceAttribBuffer& operator=(InstanceAttribBuffer&& other) noexcept
    {
        if (this != &other)
        {
            Unload();
            Take(other);
        }
        return *this;
    }

private:
    void Take(InstanceAttribBuffer& other)
    {
        vbo_ = other.vbo_;
        capacity_ = other.capacity_;
        count_ = other.count_;
        current_ = other.current_;
        slots_ = other.slots_;
        other.vbo_ = {};
        other.capacity_ = 0;
        other.count_ = 0;
        other.current_ = 0;
    }

    std::array<unsigned int, RingSize> vbo_{};
    int capacity_ = 0;
    int count_ = 0;
    int current_ = 0;
    int slots_ = RingSize;
};

// Orthographic view-volume culler (lossless: conservative bounding sphere test vs ortho camera box).
struct OrthoFrustum
{
    Vector3 origin{};
    Vector3 right{};
    Vector3 up{};
    Vector3 fwd{};
    float halfW = 10.0f;
    float halfH = 10.0f;

    static OrthoFrustum FromCamera(const Camera3D& cam, int viewportW, int viewportH)
    {
        OrthoFrustum f{};
        f.origin = cam.position;
        f.fwd = Vector3Normalize(Vector3Subtract(cam.target, cam.position));
        f.right = Vector3Normalize(Vector3CrossProduct(f.fwd, cam.up));
        f.up = Vector3CrossProduct(f.right, f.fwd);
        float aspect = static_cast<float>(viewportW) / static_cast<float>(std::max(1, viewportH));
        f.halfH = cam.fovy * 0.5f;
        f.halfW = f.halfH * aspect;
        return f;
    }

    bool IntersectsSphere(Vector3 center, float radius) const
    {
        Vector3 d = Vector3Subtract(center, origin);
        float rx = std::fabs(Vector3DotProduct(d, right));
        if (rx > halfW + radius) return false;
        float ry = std::fabs(Vector3DotProduct(d, up));
        if (ry > halfH + radius) return false;
        return true;
    }
};

// Universal 6-plane view frustum culler extracted from OpenGL View*Projection (works for BOTH Ortho & Perspective!).
struct CameraFrustum
{
    Vector4 planes[6]{}; // ax + by + cz + d >= 0 is inside

    static CameraFrustum FromViewProj(const Matrix& vp)
    {
        // Note: raylib Matrix fields m0,m4,m8,m12 are row 0 of column-vector VP (after rlSetUniformMatrix transpose:
        // col0=(m0,m1,m2,m3), col1=(m4,m5,m6,m7), col2=(m8,m9,m10,m11), col3=(m12,m13,m14,m15);
        // therefore row0=(m0,m4,m8,m12), row1=(m1,m5,m9,m13), row2=(m2,m6,m10,m14), row3=(m3,m7,m11,m15)).
        // Wait: MatrixToFloatV outputs {m0,m1,m2,m3, m4,m5,m6,m7, m8,m9,m10,m11, m12,m13,m14,m15},
        // so in GLSL mat4 M, M[col][row] -> row r is (m{r}, m{r+4}, m{r+8}, m{r+12})!
        Vector4 r0 = { vp.m0, vp.m4, vp.m8,  vp.m12 };
        Vector4 r1 = { vp.m1, vp.m5, vp.m9,  vp.m13 };
        Vector4 r2 = { vp.m2, vp.m6, vp.m10, vp.m14 };
        Vector4 r3 = { vp.m3, vp.m7, vp.m11, vp.m15 };

        auto normPlane = [](Vector4 p) -> Vector4 {
            float len = std::sqrt(p.x * p.x + p.y * p.y + p.z * p.z);
            if (len > 1e-6f) { p.x /= len; p.y /= len; p.z /= len; p.w /= len; }
            return p;
        };

        CameraFrustum f{};
        f.planes[0] = normPlane({ r3.x + r0.x, r3.y + r0.y, r3.z + r0.z, r3.w + r0.w }); // Left
        f.planes[1] = normPlane({ r3.x - r0.x, r3.y - r0.y, r3.z - r0.z, r3.w - r0.w }); // Right
        f.planes[2] = normPlane({ r3.x + r1.x, r3.y + r1.y, r3.z + r1.z, r3.w + r1.w }); // Bottom
        f.planes[3] = normPlane({ r3.x - r1.x, r3.y - r1.y, r3.z - r1.z, r3.w - r1.w }); // Top
        f.planes[4] = normPlane({ r3.x + r2.x, r3.y + r2.y, r3.z + r2.z, r3.w + r2.w }); // Near
        f.planes[5] = normPlane({ r3.x - r2.x, r3.y - r2.y, r3.z - r2.z, r3.w - r2.w }); // Far
        return f;
    }

    bool IntersectsSphere(Vector3 c, float radius) const
    {
        for (int i = 0; i < 6; ++i)
        {
            const Vector4& p = planes[i];
            if (p.x * c.x + p.y * c.y + p.z * c.z + p.w < -radius) return false;
        }
        return true;
    }
};

// Lossless 6-direction axis-aligned voxel face index bucketing.
// Sorts a static indexed mesh's EBO in-place into 7 contiguous ranges:
//   0:+X, 1:-X, 2:+Y, 3:-Y, 4:+Z, 5:-Z, 6:Other (non-axis-aligned, always drawn).
// Under an orthographic camera, up to 3 of the 6 directions (50% of all voxel triangles)
// are 100% back-facing and skipped BEFORE the vertex shader even executes!
struct VoxelFaceBuckets
{
    bool valid = false;
    unsigned int bufferId = 0; // 0 の場合はメッシュ自身のインデックスを使う。
    float facingSlack = 0.001f;
    int offset[7] = { 0, 0, 0, 0, 0, 0, 0 }; // index offset (in unsigned short elements)
    int count[7] = { 0, 0, 0, 0, 0, 0, 0 };  // index count (multiple of 3)

    static bool BuildInPlace(Mesh& mesh, VoxelFaceBuckets& out)
    {
        out = VoxelFaceBuckets{};
        if (mesh.indices == nullptr || mesh.vertices == nullptr || mesh.triangleCount <= 0 || mesh.vboId == nullptr)
        {
            return false;
        }
        unsigned int eboId = mesh.vboId[RL_DEFAULT_SHADER_ATTRIB_LOCATION_INDICES];
        if (eboId == 0) return false;

        std::vector<unsigned short> buckets[7];
        const int triCount = mesh.triangleCount;
        for (int b = 0; b < 7; ++b) buckets[b].reserve(static_cast<size_t>(triCount));

        for (int t = 0; t < triCount; ++t)
        {
            unsigned short i0 = mesh.indices[t * 3 + 0];
            unsigned short i1 = mesh.indices[t * 3 + 1];
            unsigned short i2 = mesh.indices[t * 3 + 2];
            Vector3 v0 = { mesh.vertices[i0 * 3 + 0], mesh.vertices[i0 * 3 + 1], mesh.vertices[i0 * 3 + 2] };
            Vector3 v1 = { mesh.vertices[i1 * 3 + 0], mesh.vertices[i1 * 3 + 1], mesh.vertices[i1 * 3 + 2] };
            Vector3 v2 = { mesh.vertices[i2 * 3 + 0], mesh.vertices[i2 * 3 + 1], mesh.vertices[i2 * 3 + 2] };
            Vector3 fn = Vector3CrossProduct(Vector3Subtract(v1, v0), Vector3Subtract(v2, v0));
            float len = Vector3Length(fn);
            int b = 6;
            if (len > 1e-8f)
            {
                fn = Vector3Scale(fn, 1.0f / len);
                bool agreesWithVertNormal = true;
                if (mesh.normals != nullptr)
                {
                    Vector3 vn = { mesh.normals[i0 * 3 + 0], mesh.normals[i0 * 3 + 1], mesh.normals[i0 * 3 + 2] };
                    if (Vector3DotProduct(fn, vn) < 0.95f) agreesWithVertNormal = false;
                }
                if (agreesWithVertNormal)
                {
                    if (std::fabs(fn.x) > 0.99f) b = (fn.x > 0.0f) ? 0 : 1;
                    else if (std::fabs(fn.y) > 0.99f) b = (fn.y > 0.0f) ? 2 : 3;
                    else if (std::fabs(fn.z) > 0.99f) b = (fn.z > 0.0f) ? 4 : 5;
                }
            }
            buckets[b].push_back(i0);
            buckets[b].push_back(i1);
            buckets[b].push_back(i2);
        }

        int cursor = 0;
        for (int b = 0; b < 7; ++b)
        {
            out.offset[b] = cursor;
            out.count[b] = static_cast<int>(buckets[b].size());
            if (out.count[b] > 0)
            {
                std::copy(buckets[b].begin(), buckets[b].end(), mesh.indices + cursor);
                cursor += out.count[b];
            }
        }

        // Upload sorted index buffer to GPU EBO in-place
        rlEnableVertexArray(mesh.vaoId);
        rlUpdateVertexBufferElements(eboId, mesh.indices, triCount * 3 * static_cast<int>(sizeof(unsigned short)), 0);
        rlDisableVertexArray();

        out.valid = true;
        return true;
    }

    static uint8_t ComputeVisibleMask(const Camera3D& cam, bool uniformRotY, float rotYDeg, float slack = 0.001f)
    {
        Vector3 toCam = Vector3Normalize(Vector3Subtract(cam.position, cam.target));
        uint8_t mask = (1u << 6); // Other (non-axis-aligned) is always drawn
        if (toCam.y > -slack) mask |= (1u << 2); // +Y visible
        if (toCam.y <  slack) mask |= (1u << 3); // -Y visible

        if (!uniformRotY)
        {
            // Mixed Y-rotations: draw all 4 horizontal face buckets, still skip invisible Y face (-Y)
            mask |= (1u << 0) | (1u << 1) | (1u << 4) | (1u << 5);
            return mask;
        }

        static const Vector3 kHorizNormals[4] = {
            {  1.0f, 0.0f,  0.0f }, // 0: +X
            { -1.0f, 0.0f,  0.0f }, // 1: -X
            {  0.0f, 0.0f,  1.0f }, // 4: +Z
            {  0.0f, 0.0f, -1.0f }  // 5: -Z
        };
        static const int kHorizBucket[4] = { 0, 1, 4, 5 };
        Matrix rot = MatrixRotateY(rotYDeg * DEG2RAD);
        for (int i = 0; i < 4; ++i)
        {
            Vector3 wn = Vector3Transform(kHorizNormals[i], rot);
            if (Vector3DotProduct(wn, toCam) > -slack)
            {
                mask |= static_cast<uint8_t>(1u << kHorizBucket[i]);
            }
        }
        return mask;
    }

    int CountVisibleTriangles(uint8_t mask) const
    {
        int idxs = 0;
        for (int b = 0; b < 7; ++b)
        {
            if (mask & (1u << b)) idxs += count[b];
        }
        return idxs / 3;
    }
};

// Lightweight state-cached persistent instanced draw pass (zero per-frame VBO churn, minimal GL state changes).
struct InstancedDrawPass
{
    const Shader* shader = nullptr;
    Matrix viewProj{};
    unsigned int lastTexId = 0xFFFFFFFFu;
    int mvpLoc = -1;
    int modelLoc = -1;
    int colDiffLoc = -1;
    int mapDiffLoc = -1;
    int vcolLoc = -1;
    int bonesLoc = -1;

    void Begin(const Shader& sh)
    {
        shader = &sh;
        rlDrawRenderBatchActive();
        rlEnableShader(sh.id);
        Matrix matView = rlGetMatrixModelview();
        Matrix matProj = rlGetMatrixProjection();
        viewProj = MatrixMultiply(matView, matProj);
        mvpLoc = sh.locs[SHADER_LOC_MATRIX_MVP];
        modelLoc = sh.locs[SHADER_LOC_MATRIX_MODEL];
        colDiffLoc = sh.locs[SHADER_LOC_COLOR_DIFFUSE];
        mapDiffLoc = sh.locs[SHADER_LOC_MAP_DIFFUSE];
        vcolLoc = sh.locs[SHADER_LOC_VERTEX_COLOR];
        bonesLoc = sh.locs[SHADER_LOC_BONE_MATRICES];
        if (mvpLoc >= 0) rlSetUniformMatrix(mvpLoc, viewProj);
        lastTexId = 0xFFFFFFFFu;
    }

    void DrawMeshPersistent(const Mesh& mesh, const Material& mat, const PersistentInstanceBuffer& buf, int overrideCount = -1, bool uploadBones = false,
                            const InstanceAttribBuffer* wind = nullptr)
    {
        DrawMeshPersistentCulled(mesh, mat, buf, nullptr, 0x7Fu, overrideCount, uploadBones, wind);
    }

    // Draws persistent instanced mesh with optional 6-direction voxel face-bucket culling (zero redundant state binds!).
    int DrawMeshPersistentCulled(
        const Mesh& mesh,
        const Material& mat,
        const PersistentInstanceBuffer& buf,
        const VoxelFaceBuckets* buckets,
        uint8_t visibleMask,
        int overrideCount = -1,
        bool uploadBones = false,
        const InstanceAttribBuffer* wind = nullptr)
    {
        int count = (overrideCount >= 0) ? overrideCount : buf.Count();
        if (count <= 0 || buf.VboId() == 0 || modelLoc < 0) return 0;

        if (colDiffLoc >= 0)
        {
            Color c = mat.maps[MATERIAL_MAP_DIFFUSE].color;
            float col[4] = { c.r / 255.0f, c.g / 255.0f, c.b / 255.0f, c.a / 255.0f };
            rlSetUniform(colDiffLoc, col, SHADER_UNIFORM_VEC4, 1);
        }

        unsigned int texId = mat.maps[MATERIAL_MAP_DIFFUSE].texture.id;
        if (texId == 0) texId = rlGetTextureIdDefault();
        if (texId != lastTexId)
        {
            int slot = 0;
            rlActiveTextureSlot(0);
            rlEnableTexture(texId);
            if (mapDiffLoc >= 0) rlSetUniform(mapDiffLoc, &slot, SHADER_UNIFORM_INT, 1);
            lastTexId = texId;
        }

        if (uploadBones && mesh.boneMatrices != nullptr && mesh.boneCount > 0 && bonesLoc >= 0)
        {
            rlSetUniformMatrices(bonesLoc, mesh.boneMatrices, mesh.boneCount);
        }

        rlEnableVertexArray(mesh.vaoId);

        if (mesh.colors == nullptr && vcolLoc >= 0)
        {
            static const float kWhite[4] = { 1.0f, 1.0f, 1.0f, 1.0f };
            rlSetVertexAttributeDefault(vcolLoc, kWhite, SHADER_ATTRIB_VEC4, 4);
        }

        rlEnableVertexBuffer(buf.VboId());
        for (int i = 0; i < 4; ++i)
        {
            unsigned int attr = static_cast<unsigned int>(modelLoc + i);
            rlEnableVertexAttribute(attr);
            rlSetVertexAttribute(attr, 4, RL_FLOAT, false, sizeof(float16), i * 4 * static_cast<int>(sizeof(float)));
            rlSetVertexAttributeDivisor(attr, 1);
        }

        // E5b-1: 風の属性。行列と同じ順序・同じ個数のバッファを束ねたときだけ有効にする（足りない個数で描くと範囲外を読む）。
        const bool windBound = wind != nullptr && wind->VboId() != 0 && wind->Count() >= count;
        if (windBound)
        {
            rlEnableVertexBuffer(wind->VboId());
            rlEnableVertexAttribute(InstanceAttribBuffer::Location);
            rlSetVertexAttribute(InstanceAttribBuffer::Location, 4, RL_FLOAT, false, 4 * static_cast<int>(sizeof(float)), 0);
            rlSetVertexAttributeDivisor(InstanceAttribBuffer::Location, 1);
        }

        int drawsIssued = 0;
        if (buckets != nullptr && buckets->valid && mesh.indices != nullptr && visibleMask != 0x7Fu)
        {
            if (buckets->bufferId)
                rlEnableVertexBufferElement(buckets->bufferId);
            // Coalesce contiguous visible buckets into single draw calls!
            int b = 0;
            while (b < 7)
            {
                if (!(visibleMask & (1u << b)) || buckets->count[b] <= 0)
                {
                    ++b;
                    continue;
                }
                int runStart = buckets->offset[b];
                int runCount = buckets->count[b];
                int nextB = b + 1;
                while (nextB < 7 && (buckets->count[nextB] == 0 || (visibleMask & (1u << nextB))))
                {
                    runCount += buckets->count[nextB];
                    ++nextB;
                }
                rlDrawVertexArrayElementsInstanced(runStart, runCount, nullptr, count);
                ++drawsIssued;
                b = nextB;
            }
            if (buckets->bufferId)
                rlEnableVertexBufferElement(mesh.vboId[RL_DEFAULT_SHADER_ATTRIB_LOCATION_INDICES]);
        }
        else if (mesh.indices != nullptr)
        {
            rlDrawVertexArrayElementsInstanced(0, mesh.triangleCount * 3, nullptr, count);
            drawsIssued = 1;
        }
        else
        {
            rlDrawVertexArrayInstanced(0, mesh.vertexCount, count);
            drawsIssued = 1;
        }

        for (int i = 0; i < 4; ++i)
        {
            unsigned int attr = static_cast<unsigned int>(modelLoc + i);
            rlSetVertexAttributeDivisor(attr, 0);
            rlDisableVertexAttribute(attr);
        }
        if (windBound)
        {
            rlSetVertexAttributeDivisor(InstanceAttribBuffer::Location, 0);
            rlDisableVertexAttribute(InstanceAttribBuffer::Location);
        }
        rlDisableVertexBuffer();
        rlDisableVertexArray();
        return drawsIssued;
    }

    void End()
    {
        rlActiveTextureSlot(0);
        rlDisableTexture();
        rlDisableShader();
        shader = nullptr;
    }
};
