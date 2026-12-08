#pragma once

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#include <algorithm>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <limits>
#include <string>
#include <unordered_map>
#include <vector>

namespace glb_vfx
{

// -----------------------------------------------------------------------------
// Minimal zero-dependency JSON parser for GLB JSON chunks
// -----------------------------------------------------------------------------
struct JsonVal
{
    enum Type { Null, Bool, Number, String, Array, Object };
    Type type = Null;
    bool b = false;
    double num = 0.0;
    std::string str;
    std::vector<JsonVal> arr;
    std::unordered_map<std::string, JsonVal> obj;

    bool IsObject() const { return type == Object; }
    bool IsArray() const { return type == Array; }
    bool IsString() const { return type == String; }
    bool IsNumber() const { return type == Number; }
    bool IsBool() const { return type == Bool; }

    const JsonVal* Get(const char* key) const
    {
        if (type != Object) return nullptr;
        auto it = obj.find(key);
        return (it != obj.end()) ? &it->second : nullptr;
    }

    int GetInt(const char* key, int def = 0) const
    {
        const JsonVal* v = Get(key);
        return (v && v->type == Number) ? static_cast<int>(std::llround(v->num)) : def;
    }

    float GetFloat(const char* key, float def = 0.0f) const
    {
        const JsonVal* v = Get(key);
        return (v && v->type == Number) ? static_cast<float>(v->num) : def;
    }

    std::string GetString(const char* key, const std::string& def = "") const
    {
        const JsonVal* v = Get(key);
        return (v && v->type == String) ? v->str : def;
    }

    bool GetBool(const char* key, bool def = false) const
    {
        const JsonVal* v = Get(key);
        return (v && v->type == Bool) ? v->b : def;
    }
};

class JsonParser
{
public:
    explicit JsonParser(const char* data, size_t len) : s_(data), len_(len), pos_(0) {}

    bool Parse(JsonVal& out)
    {
        if (!ParseValue(out)) return false;
        SkipWs();
        return pos_ == len_;
    }

private:
    const char* s_;
    size_t len_;
    size_t pos_;

    void SkipWs()
    {
        while (pos_ < len_)
        {
            char c = s_[pos_];
            if (c == ' ' || c == '\t' || c == '\r' || c == '\n') ++pos_;
            else break;
        }
    }

    bool ParseValue(JsonVal& out, unsigned depth = 0)
    {
        if (depth >= 64) return false;
        SkipWs();
        if (pos_ >= len_) return false;
        char c = s_[pos_];
        if (c == '{') return ParseObject(out, depth);
        if (c == '[') return ParseArray(out, depth);
        if (c == '"') { out.type = JsonVal::String; return ParseString(out.str); }
        if (c == 't' && pos_ + 4 <= len_ && std::memcmp(s_ + pos_, "true", 4) == 0)
        {
            out.type = JsonVal::Bool; out.b = true; pos_ += 4; return true;
        }
        if (c == 'f' && pos_ + 5 <= len_ && std::memcmp(s_ + pos_, "false", 5) == 0)
        {
            out.type = JsonVal::Bool; out.b = false; pos_ += 5; return true;
        }
        if (c == 'n' && pos_ + 4 <= len_ && std::memcmp(s_ + pos_, "null", 4) == 0)
        {
            out.type = JsonVal::Null; pos_ += 4; return true;
        }
        return ParseNumber(out);
    }

    bool ParseHex(unsigned& code)
    {
        if (len_ - pos_ < 4) return false;
        code = 0;
        for (int i = 0; i < 4; ++i)
        {
            const char h = s_[pos_++];
            code <<= 4;
            if (h >= '0' && h <= '9') code |= h - '0';
            else if (h >= 'a' && h <= 'f') code |= h - 'a' + 10;
            else if (h >= 'A' && h <= 'F') code |= h - 'A' + 10;
            else return false;
        }
        return true;
    }

    bool ParseString(std::string& out)
    {
        if (pos_ >= len_ || s_[pos_] != '"') return false;
        ++pos_;
        out.clear();
        while (pos_ < len_)
        {
            char c = s_[pos_++];
            if (c == '"') return true;
            if (static_cast<unsigned char>(c) < 0x20) return false;
            if (c == '\\')
            {
                if (pos_ >= len_) return false;
                char e = s_[pos_++];
                switch (e)
                {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u':
                    {
                        unsigned code;
                        if (!ParseHex(code)) return false;
                        if (code >= 0xD800 && code <= 0xDBFF)
                        {
                            unsigned low;
                            if (len_ - pos_ < 2 || s_[pos_++] != '\\' || s_[pos_++] != 'u' ||
                                !ParseHex(low) || low < 0xDC00 || low > 0xDFFF) return false;
                            code = 0x10000 + ((code - 0xD800) << 10) + low - 0xDC00;
                        }
                        else if (code >= 0xDC00 && code <= 0xDFFF) return false;
                        if (code < 0x80) out.push_back(static_cast<char>(code));
                        else if (code < 0x800)
                        {
                            out.push_back(static_cast<char>(0xC0 | (code >> 6)));
                            out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
                        }
                        else if (code < 0x10000)
                        {
                            out.push_back(static_cast<char>(0xE0 | (code >> 12)));
                            out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
                            out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
                        }
                        else
                        {
                            out.push_back(static_cast<char>(0xF0 | (code >> 18)));
                            out.push_back(static_cast<char>(0x80 | ((code >> 12) & 0x3F)));
                            out.push_back(static_cast<char>(0x80 | ((code >> 6) & 0x3F)));
                            out.push_back(static_cast<char>(0x80 | (code & 0x3F)));
                        }
                        break;
                    }
                    default: return false;
                }
            }
            else
            {
                out.push_back(c);
                const auto byte = static_cast<unsigned char>(c);
                if (byte < 0x80) continue;
                if (byte < 0xC2 || byte > 0xF4) return false;
                const int continuation = byte < 0xE0 ? 1 : (byte < 0xF0 ? 2 : 3);
                for (int i = 0; i < continuation; ++i)
                {
                    if (pos_ == len_) return false;
                    const auto next = static_cast<unsigned char>(s_[pos_++]);
                    if (next < 0x80 || next > 0xBF) return false;
                    if (i == 0 && ((byte == 0xE0 && next < 0xA0) || (byte == 0xED && next >= 0xA0) ||
                                   (byte == 0xF0 && next < 0x90) || (byte == 0xF4 && next >= 0x90))) return false;
                    out.push_back(static_cast<char>(next));
                }
            }
        }
        return false;
    }

    bool AtDigit() const { return pos_ < len_ && s_[pos_] >= '0' && s_[pos_] <= '9'; }

    bool ParseNumber(JsonVal& out)
    {
        size_t start = pos_;
        if (pos_ < len_ && s_[pos_] == '-') ++pos_;
        if (!AtDigit()) return false;
        if (s_[pos_] == '0') ++pos_;
        else while (AtDigit()) ++pos_;
        if (pos_ < len_ && s_[pos_] == '.')
        {
            ++pos_;
            if (!AtDigit()) return false;
            while (AtDigit()) ++pos_;
        }
        if (pos_ < len_ && (s_[pos_] == 'e' || s_[pos_] == 'E'))
        {
            ++pos_;
            if (pos_ < len_ && (s_[pos_] == '-' || s_[pos_] == '+')) ++pos_;
            if (!AtDigit()) return false;
            while (AtDigit()) ++pos_;
        }
        out.type = JsonVal::Number;
        const auto parsed = std::from_chars(s_ + start, s_ + pos_, out.num);
        return parsed.ec == std::errc{} && parsed.ptr == s_ + pos_;
    }

    bool ParseArray(JsonVal& out, unsigned depth)
    {
        if (s_[pos_] != '[') return false;
        ++pos_;
        out.type = JsonVal::Array;
        out.arr.clear();
        SkipWs();
        if (pos_ < len_ && s_[pos_] == ']') { ++pos_; return true; }
        while (pos_ < len_)
        {
            JsonVal elem;
            if (!ParseValue(elem, depth + 1)) return false;
            out.arr.push_back(std::move(elem));
            SkipWs();
            if (pos_ < len_ && s_[pos_] == ',') { ++pos_; continue; }
            if (pos_ < len_ && s_[pos_] == ']') { ++pos_; return true; }
            return false;
        }
        return false;
    }

    bool ParseObject(JsonVal& out, unsigned depth)
    {
        if (s_[pos_] != '{') return false;
        ++pos_;
        out.type = JsonVal::Object;
        out.obj.clear();
        SkipWs();
        if (pos_ < len_ && s_[pos_] == '}') { ++pos_; return true; }
        while (pos_ < len_)
        {
            SkipWs();
            std::string key;
            if (!ParseString(key)) return false;
            SkipWs();
            if (pos_ >= len_ || s_[pos_] != ':') return false;
            ++pos_;
            JsonVal val;
            if (!ParseValue(val, depth + 1)) return false;
            if (!out.obj.emplace(std::move(key), std::move(val)).second) return false;
            SkipWs();
            if (pos_ < len_ && s_[pos_] == ',') { ++pos_; continue; }
            if (pos_ < len_ && s_[pos_] == '}') { ++pos_; return true; }
            return false;
        }
        return false;
    }
};

// -----------------------------------------------------------------------------
// GLB binary container + typed accessor reader
// -----------------------------------------------------------------------------
struct GlbRaw
{
    JsonVal root;
    std::vector<uint8_t> bin;
    size_t fileSizeBytes = 0;

    bool Load(const std::filesystem::path& path)
    {
        std::ifstream ifs(path, std::ios::binary | std::ios::ate);
        if (!ifs) return false;
        std::streamsize sz = ifs.tellg();
        if (sz < 20) return false;
        fileSizeBytes = static_cast<size_t>(sz);
        ifs.seekg(0, std::ios::beg);
        std::vector<uint8_t> buf(fileSizeBytes);
        if (!ifs.read(reinterpret_cast<char*>(buf.data()), sz)) return false;

        uint32_t magic = 0, version = 0, totalLen = 0;
        std::memcpy(&magic, buf.data() + 0, 4);
        std::memcpy(&version, buf.data() + 4, 4);
        std::memcpy(&totalLen, buf.data() + 8, 4);
        if (magic != 0x46546C67u || version != 2u) return false;

        size_t off = 12;
        bool hasJson = false;
        while (off + 8 <= buf.size())
        {
            uint32_t cLen = 0, cType = 0;
            std::memcpy(&cLen, buf.data() + off, 4);
            std::memcpy(&cType, buf.data() + off + 4, 4);
            off += 8;
            if (off + cLen > buf.size()) break;
            if (cType == 0x4E4F534Au) // JSON
            {
                JsonParser jp(reinterpret_cast<const char*>(buf.data() + off), cLen);
                if (!jp.Parse(root)) return false;
                hasJson = true;
            }
            else if (cType == 0x004E4942u) // BIN
            {
                bin.assign(buf.begin() + off, buf.begin() + off + cLen);
            }
            off += cLen;
        }
        return hasJson;
    }

    static int TypeComponents(const std::string& t)
    {
        if (t == "SCALAR") return 1;
        if (t == "VEC2") return 2;
        if (t == "VEC3") return 3;
        if (t == "VEC4") return 4;
        if (t == "MAT4") return 16;
        return 1;
    }

    static int CompBytes(int ct)
    {
        switch (ct)
        {
            case 5120: case 5121: return 1;
            case 5122: case 5123: return 2;
            case 5125: case 5126: return 4;
            default: return 4;
        }
    }

    bool ReadAccessorFloats(int accIdx, std::vector<float>& out, int& outCount, int& outComps) const
    {
        const JsonVal* accs = root.Get("accessors");
        const JsonVal* bvs = root.Get("bufferViews");
        if (!accs || !bvs || accIdx < 0 || accIdx >= static_cast<int>(accs->arr.size())) return false;
        const JsonVal& acc = accs->arr[accIdx];
        int bvIdx = acc.GetInt("bufferView", -1);
        int count = acc.GetInt("count", 0);
        int compType = acc.GetInt("componentType", 5126);
        int comps = TypeComponents(acc.GetString("type", "SCALAR"));
        bool normalized = acc.GetBool("normalized", false);
        outCount = count;
        outComps = comps;
        if (bvIdx < 0 || bvIdx >= static_cast<int>(bvs->arr.size()) || count <= 0) return false;
        const JsonVal& bv = bvs->arr[bvIdx];
        size_t baseOff = static_cast<size_t>(bv.GetInt("byteOffset", 0)) + static_cast<size_t>(acc.GetInt("byteOffset", 0));
        size_t elemBytes = static_cast<size_t>(comps * CompBytes(compType));
        size_t stride = static_cast<size_t>(bv.GetInt("byteStride", 0));
        if (stride == 0) stride = elemBytes;
        if (baseOff + static_cast<size_t>(count - 1) * stride + elemBytes > bin.size()) return false;

        out.resize(static_cast<size_t>(count) * comps);
        for (int i = 0; i < count; ++i)
        {
            const uint8_t* p = bin.data() + baseOff + static_cast<size_t>(i) * stride;
            for (int c = 0; c < comps; ++c)
            {
                float v = 0.0f;
                if (compType == 5126)
                {
                    std::memcpy(&v, p + c * 4, 4);
                }
                else if (compType == 5121)
                {
                    v = static_cast<float>(p[c]) * (normalized ? (1.0f / 255.0f) : 1.0f);
                }
                else if (compType == 5123)
                {
                    uint16_t u = 0; std::memcpy(&u, p + c * 2, 2);
                    v = static_cast<float>(u) * (normalized ? (1.0f / 65535.0f) : 1.0f);
                }
                else if (compType == 5122)
                {
                    int16_t iv = 0; std::memcpy(&iv, p + c * 2, 2);
                    v = normalized ? std::max(-1.0f, static_cast<float>(iv) / 32767.0f) : static_cast<float>(iv);
                }
                else if (compType == 5120)
                {
                    int8_t iv = static_cast<int8_t>(p[c]);
                    v = normalized ? std::max(-1.0f, static_cast<float>(iv) / 127.0f) : static_cast<float>(iv);
                }
                else if (compType == 5125)
                {
                    uint32_t u = 0; std::memcpy(&u, p + c * 4, 4);
                    v = static_cast<float>(u);
                }
                out[static_cast<size_t>(i) * comps + c] = v;
            }
        }
        return true;
    }

    bool ReadAccessorIndices(int accIdx, std::vector<uint32_t>& out) const
    {
        const JsonVal* accs = root.Get("accessors");
        const JsonVal* bvs = root.Get("bufferViews");
        if (!accs || !bvs || accIdx < 0 || accIdx >= static_cast<int>(accs->arr.size())) return false;
        const JsonVal& acc = accs->arr[accIdx];
        int bvIdx = acc.GetInt("bufferView", -1);
        int count = acc.GetInt("count", 0);
        int compType = acc.GetInt("componentType", 5123);
        if (bvIdx < 0 || bvIdx >= static_cast<int>(bvs->arr.size()) || count <= 0) return false;
        const JsonVal& bv = bvs->arr[bvIdx];
        size_t baseOff = static_cast<size_t>(bv.GetInt("byteOffset", 0)) + static_cast<size_t>(acc.GetInt("byteOffset", 0));
        size_t cb = static_cast<size_t>(CompBytes(compType));
        size_t stride = static_cast<size_t>(bv.GetInt("byteStride", 0));
        if (stride == 0) stride = cb;
        if (baseOff + static_cast<size_t>(count - 1) * stride + cb > bin.size()) return false;

        out.resize(static_cast<size_t>(count));
        for (int i = 0; i < count; ++i)
        {
            const uint8_t* p = bin.data() + baseOff + static_cast<size_t>(i) * stride;
            if (compType == 5121) out[i] = p[0];
            else if (compType == 5123) { uint16_t u = 0; std::memcpy(&u, p, 2); out[i] = u; }
            else if (compType == 5125) { uint32_t u = 0; std::memcpy(&u, p, 4); out[i] = u; }
            else out[i] = 0;
        }
        return true;
    }

    Texture2D LoadGlbTexture(int texIdx) const
    {
        Texture2D tex{};
        const JsonVal* texs = root.Get("textures");
        const JsonVal* imgs = root.Get("images");
        const JsonVal* bvs = root.Get("bufferViews");
        if (!texs || !imgs || !bvs || texIdx < 0 || texIdx >= static_cast<int>(texs->arr.size())) return tex;
        int imgIdx = texs->arr[texIdx].GetInt("source", -1);
        if (imgIdx < 0 || imgIdx >= static_cast<int>(imgs->arr.size())) return tex;
        const JsonVal& img = imgs->arr[imgIdx];
        int bvIdx = img.GetInt("bufferView", -1);
        if (bvIdx < 0 || bvIdx >= static_cast<int>(bvs->arr.size())) return tex;
        const JsonVal& bv = bvs->arr[bvIdx];
        size_t off = static_cast<size_t>(bv.GetInt("byteOffset", 0));
        size_t len = static_cast<size_t>(bv.GetInt("byteLength", 0));
        if (off + len > bin.size() || len == 0) return tex;

        std::string mime = img.GetString("mimeType", "image/png");
        const char* ext = (mime.find("jpeg") != std::string::npos || mime.find("jpg") != std::string::npos) ? ".jpg" : ".png";
        Image rimg = LoadImageFromMemory(ext, bin.data() + off, static_cast<int>(len));
        if (rimg.data != nullptr)
        {
            tex = LoadTextureFromImage(rimg);
            UnloadImage(rimg);
            if (tex.id > 0)
            {
                SetTextureFilter(tex, TEXTURE_FILTER_POINT);
                SetTextureWrap(tex, TEXTURE_WRAP_CLAMP);
            }
        }
        return tex;
    }
};

// -----------------------------------------------------------------------------
// GLB Metadata (clips, loop flags, emissive textures for skinned models, stats)
// -----------------------------------------------------------------------------
struct ClipMeta
{
    std::string name;
    float duration = 0.0f;
    bool loop = true;
    int channels = 0;
};

struct MaterialEmissive
{
    Texture2D emissiveTex{};
    Vector3 emissiveFactor{ 0.0f, 0.0f, 0.0f };
    bool hasEmissiveTex = false;
    bool unlit = false;
};

struct GlbMeta
{
    bool valid = false;
    bool hasSkins = false;
    bool hasNodeTrsAnims = false;
    int jointCount = 0;
    int nodeCount = 0;
    int totalTriangles = 0;
    int totalVertices = 0;
    size_t fileSizeBytes = 0;
    float estimatedVoxPerMeter = 0.0f;
    std::vector<ClipMeta> clips;
    std::vector<MaterialEmissive> matEmissive;

    void Unload()
    {
        for (auto& m : matEmissive)
        {
            if (m.emissiveTex.id > 0) UnloadTexture(m.emissiveTex);
            m.emissiveTex = {};
        }
        matEmissive.clear();
        clips.clear();
        valid = false;
    }

    static bool GuessLoopFromName(const std::string& name)
    {
        std::string low = name;
        for (char& c : low) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
        if (low.find("idle") != std::string::npos ||
            low.find("walk") != std::string::npos ||
            low.find("run") != std::string::npos ||
            low.find("flight") != std::string::npos ||
            low.find("hover") != std::string::npos ||
            low.find("loop") != std::string::npos)
            return true;
        return false;
    }

    bool LoadFrom(const GlbRaw& raw)
    {
        Unload();
        fileSizeBytes = raw.fileSizeBytes;
        const JsonVal* skins = raw.root.Get("skins");
        if (skins && skins->IsArray() && !skins->arr.empty())
        {
            hasSkins = true;
            const JsonVal* jts = skins->arr[0].Get("joints");
            if (jts && jts->IsArray()) jointCount = static_cast<int>(jts->arr.size());
        }
        const JsonVal* nodes = raw.root.Get("nodes");
        if (nodes && nodes->IsArray()) nodeCount = static_cast<int>(nodes->arr.size());

        // Count triangles & vertices + estimate vox/m from shortest positive edge length
        const JsonVal* meshes = raw.root.Get("meshes");
        const JsonVal* accs = raw.root.Get("accessors");
        float minGridStep = 1e9f;
        if (meshes && meshes->IsArray() && accs && accs->IsArray())
        {
            for (const auto& m : meshes->arr)
            {
                const JsonVal* prims = m.Get("primitives");
                if (!prims || !prims->IsArray()) continue;
                for (const auto& p : prims->arr)
                {
                    const JsonVal* attrs = p.Get("attributes");
                    int posIdx = attrs ? attrs->GetInt("POSITION", -1) : -1;
                    if (posIdx >= 0 && posIdx < static_cast<int>(accs->arr.size()))
                    {
                        int vc = accs->arr[posIdx].GetInt("count", 0);
                        totalVertices += vc;
                        if (minGridStep > 1e8f && vc >= 4)
                        {
                            std::vector<float> pos; int cnt = 0, cmp = 0;
                            if (raw.ReadAccessorFloats(posIdx, pos, cnt, cmp) && cmp == 3)
                            {
                                int lim = std::min(cnt, 400);
                                for (int i = 0; i + 1 < lim; ++i)
                                {
                                    for (int k = 0; k < 3; ++k)
                                    {
                                        float d = std::fabs(pos[(i + 1) * 3 + k] - pos[i * 3 + k]);
                                        if (d > 0.004f && d < minGridStep) minGridStep = d;
                                    }
                                }
                            }
                        }
                    }
                    int idxAcc = p.GetInt("indices", -1);
                    if (idxAcc >= 0 && idxAcc < static_cast<int>(accs->arr.size()))
                    {
                        totalTriangles += accs->arr[idxAcc].GetInt("count", 0) / 3;
                    }
                    else if (posIdx >= 0 && posIdx < static_cast<int>(accs->arr.size()))
                    {
                        totalTriangles += accs->arr[posIdx].GetInt("count", 0) / 3;
                    }
                }
            }
        }
        if (minGridStep < 1.0f && minGridStep > 0.004f)
        {
            float rawVpm = 1.0f / minGridStep;
            const float known[] = { 16.0f, 24.0f, 32.0f, 48.0f, 60.0f, 70.0f, 96.0f };
            estimatedVoxPerMeter = rawVpm;
            for (float kv : known)
            {
                if (std::fabs(rawVpm - kv) / kv < 0.08f) { estimatedVoxPerMeter = kv; break; }
            }
        }

        // Parse animations metadata
        const JsonVal* anims = raw.root.Get("animations");
        if (anims && anims->IsArray())
        {
            for (size_t i = 0; i < anims->arr.size(); ++i)
            {
                const JsonVal& a = anims->arr[i];
                ClipMeta cm;
                cm.name = a.GetString("name", "Clip_" + std::to_string(i));
                const JsonVal* chs = a.Get("channels");
                const JsonVal* smps = a.Get("samplers");
                if (chs && chs->IsArray()) cm.channels = static_cast<int>(chs->arr.size());
                if (smps && smps->IsArray() && accs && accs->IsArray())
                {
                    for (const auto& s : smps->arr)
                    {
                        int inIdx = s.GetInt("input", -1);
                        if (inIdx >= 0 && inIdx < static_cast<int>(accs->arr.size()))
                        {
                            const JsonVal* mx = accs->arr[inIdx].Get("max");
                            if (mx && mx->IsArray() && !mx->arr.empty())
                                cm.duration = std::max(cm.duration, static_cast<float>(mx->arr[0].num));
                        }
                    }
                }
                const JsonVal* ex = a.Get("extras");
                if (ex && ex->IsObject() && ex->Get("loop") && ex->Get("loop")->IsBool())
                    cm.loop = ex->GetBool("loop", true);
                else
                    cm.loop = GuessLoopFromName(cm.name);
                clips.push_back(std::move(cm));
            }
            if (!hasSkins && !clips.empty()) hasNodeTrsAnims = true;
        }

        // Parse material emissive textures & factors
        const JsonVal* mats = raw.root.Get("materials");
        if (mats && mats->IsArray())
        {
            matEmissive.resize(mats->arr.size());
            for (size_t i = 0; i < mats->arr.size(); ++i)
            {
                const JsonVal& m = mats->arr[i];
                MaterialEmissive me;
                const JsonVal* ef = m.Get("emissiveFactor");
                if (ef && ef->IsArray() && ef->arr.size() >= 3)
                {
                    me.emissiveFactor = {
                        static_cast<float>(ef->arr[0].num),
                        static_cast<float>(ef->arr[1].num),
                        static_cast<float>(ef->arr[2].num)
                    };
                }
                const JsonVal* et = m.Get("emissiveTexture");
                if (et && et->IsObject())
                {
                    int tIdx = et->GetInt("index", -1);
                    me.emissiveTex = raw.LoadGlbTexture(tIdx);
                    me.hasEmissiveTex = (me.emissiveTex.id > 0);
                    if (me.hasEmissiveTex &&
                        me.emissiveFactor.x == 0.0f && me.emissiveFactor.y == 0.0f && me.emissiveFactor.z == 0.0f)
                    {
                        me.emissiveFactor = { 1.0f, 1.0f, 1.0f };
                    }
                }
                const JsonVal* ext = m.Get("extensions");
                if (ext && ext->Get("KHR_materials_unlit")) me.unlit = true;
                matEmissive[i] = me;
            }
        }
        valid = true;
        return true;
    }
};

// -----------------------------------------------------------------------------
// True glTF 2.0 Node-TRS Animated GLB Player (for vfx_*.glb and static/rigid GLBs)
// Never suffers from raylib's rest-scale=0.001 vertex baking!
// -----------------------------------------------------------------------------
class GlbNodeVfx
{
public:
    struct Prim
    {
        Mesh mesh{};
        int matIdx = -1;
        Vector3 localMin{ 0, 0, 0 };
        Vector3 localMax{ 0, 0, 0 };
    };

    struct MatData
    {
        Color baseColor = WHITE;
        Texture2D baseTex{};
        Texture2D emissiveTex{};
        Vector3 emissiveFactor{ 0.0f, 0.0f, 0.0f };
        bool hasBaseTex = false;
        bool hasEmissiveTex = false;
        bool unlit = false;
    };

    struct NodeData
    {
        std::string name;
        int parent = -1;
        int meshIdx = -1;
        Vector3 restT{ 0, 0, 0 };
        Quaternion restR{ 0, 0, 0, 1 };
        Vector3 restS{ 1, 1, 1 };
        Vector3 curT{ 0, 0, 0 };
        Quaternion curR{ 0, 0, 0, 1 };
        Vector3 curS{ 1, 1, 1 };
        Matrix world = MatrixIdentity();
    };

    struct Channel
    {
        int node = -1;
        int path = 0; // 0=T, 1=R, 2=S
        bool step = false;
        std::vector<float> times;
        std::vector<float> values; // 3 per key (T/S) or 4 per key (R)
    };

    struct Clip
    {
        std::string name;
        float duration = 0.0f;
        bool loop = true;
        std::vector<Channel> channels;
    };

    bool loaded = false;
    std::vector<MatData> materials;
    std::vector<std::vector<Prim>> meshes;
    std::vector<NodeData> nodes;
    std::vector<int> topoOrder;
    std::vector<Clip> clips;
    Texture2D whiteTex{};

    void Unload()
    {
        for (auto& mp : meshes)
        {
            for (auto& pr : mp) UnloadMesh(pr.mesh);
        }
        meshes.clear();
        for (auto& m : materials)
        {
            if (m.baseTex.id > 0) UnloadTexture(m.baseTex);
            if (m.emissiveTex.id > 0) UnloadTexture(m.emissiveTex);
        }
        materials.clear();
        nodes.clear();
        topoOrder.clear();
        clips.clear();
        if (whiteTex.id > 0) { UnloadTexture(whiteTex); whiteTex = {}; }
        loaded = false;
    }

    bool LoadFrom(const GlbRaw& raw)
    {
        Unload();
        Image wimg = GenImageColor(1, 1, WHITE);
        whiteTex = LoadTextureFromImage(wimg);
        UnloadImage(wimg);
        SetTextureFilter(whiteTex, TEXTURE_FILTER_POINT);

        // Materials
        const JsonVal* jMats = raw.root.Get("materials");
        if (jMats && jMats->IsArray())
        {
            materials.resize(jMats->arr.size());
            for (size_t i = 0; i < jMats->arr.size(); ++i)
            {
                const JsonVal& jm = jMats->arr[i];
                MatData md;
                const JsonVal* pbr = jm.Get("pbrMetallicRoughness");
                if (pbr && pbr->IsObject())
                {
                    const JsonVal* bcf = pbr->Get("baseColorFactor");
                    if (bcf && bcf->IsArray() && bcf->arr.size() >= 4)
                    {
                        md.baseColor = {
                            static_cast<unsigned char>(std::clamp(bcf->arr[0].num * 255.0, 0.0, 255.0)),
                            static_cast<unsigned char>(std::clamp(bcf->arr[1].num * 255.0, 0.0, 255.0)),
                            static_cast<unsigned char>(std::clamp(bcf->arr[2].num * 255.0, 0.0, 255.0)),
                            static_cast<unsigned char>(std::clamp(bcf->arr[3].num * 255.0, 0.0, 255.0))
                        };
                    }
                    const JsonVal* bct = pbr->Get("baseColorTexture");
                    if (bct && bct->IsObject())
                    {
                        md.baseTex = raw.LoadGlbTexture(bct->GetInt("index", -1));
                        md.hasBaseTex = (md.baseTex.id > 0);
                    }
                }
                const JsonVal* ef = jm.Get("emissiveFactor");
                if (ef && ef->IsArray() && ef->arr.size() >= 3)
                {
                    md.emissiveFactor = {
                        static_cast<float>(ef->arr[0].num),
                        static_cast<float>(ef->arr[1].num),
                        static_cast<float>(ef->arr[2].num)
                    };
                }
                const JsonVal* et = jm.Get("emissiveTexture");
                if (et && et->IsObject())
                {
                    md.emissiveTex = raw.LoadGlbTexture(et->GetInt("index", -1));
                    md.hasEmissiveTex = (md.emissiveTex.id > 0);
                    if (md.hasEmissiveTex &&
                        md.emissiveFactor.x == 0.0f && md.emissiveFactor.y == 0.0f && md.emissiveFactor.z == 0.0f)
                        md.emissiveFactor = { 1.0f, 1.0f, 1.0f };
                }
                const JsonVal* ext = jm.Get("extensions");
                if (ext && ext->Get("KHR_materials_unlit")) md.unlit = true;
                materials[i] = md;
            }
        }

        // Meshes
        const JsonVal* jMeshes = raw.root.Get("meshes");
        if (!jMeshes || !jMeshes->IsArray()) return false;
        meshes.resize(jMeshes->arr.size());
        for (size_t mi = 0; mi < jMeshes->arr.size(); ++mi)
        {
            const JsonVal* prims = jMeshes->arr[mi].Get("primitives");
            if (!prims || !prims->IsArray()) continue;
            for (const auto& jp : prims->arr)
            {
                const JsonVal* attrs = jp.Get("attributes");
                if (!attrs || !attrs->IsObject()) continue;
                int posAcc = attrs->GetInt("POSITION", -1);
                if (posAcc < 0) continue;

                std::vector<float> pos, nrm, uv, col;
                int vCount = 0, cmp = 0;
                if (!raw.ReadAccessorFloats(posAcc, pos, vCount, cmp) || cmp != 3 || vCount <= 0) continue;

                int nrmAcc = attrs->GetInt("NORMAL", -1);
                int nCnt = 0, nCmp = 0;
                bool hasNrm = (nrmAcc >= 0 && raw.ReadAccessorFloats(nrmAcc, nrm, nCnt, nCmp) && nCnt == vCount && nCmp == 3);

                int uvAcc = attrs->GetInt("TEXCOORD_0", -1);
                int uCnt = 0, uCmp = 0;
                bool hasUv = (uvAcc >= 0 && raw.ReadAccessorFloats(uvAcc, uv, uCnt, uCmp) && uCnt == vCount && uCmp == 2);

                int colAcc = attrs->GetInt("COLOR_0", -1);
                int cCnt = 0, cCmp = 0;
                bool hasCol = (colAcc >= 0 && raw.ReadAccessorFloats(colAcc, col, cCnt, cCmp) && cCnt == vCount && (cCmp == 3 || cCmp == 4));

                std::vector<uint32_t> indices;
                int idxAcc = jp.GetInt("indices", -1);
                bool hasIdx = (idxAcc >= 0 && raw.ReadAccessorIndices(idxAcc, indices) && !indices.empty());

                Prim pr;
                pr.matIdx = jp.GetInt("material", -1);
                pr.localMin = { 1e9f, 1e9f, 1e9f };
                pr.localMax = { -1e9f, -1e9f, -1e9f };
                for (int i = 0; i < vCount; ++i)
                {
                    pr.localMin.x = std::min(pr.localMin.x, pos[i * 3 + 0]);
                    pr.localMin.y = std::min(pr.localMin.y, pos[i * 3 + 1]);
                    pr.localMin.z = std::min(pr.localMin.z, pos[i * 3 + 2]);
                    pr.localMax.x = std::max(pr.localMax.x, pos[i * 3 + 0]);
                    pr.localMax.y = std::max(pr.localMax.y, pos[i * 3 + 1]);
                    pr.localMax.z = std::max(pr.localMax.z, pos[i * 3 + 2]);
                }

                bool canUseShortIdx = hasIdx && (vCount <= 65535);
                Mesh rm{};
                if (canUseShortIdx)
                {
                    rm.vertexCount = vCount;
                    rm.triangleCount = static_cast<int>(indices.size() / 3);
                    rm.vertices = static_cast<float*>(MemAlloc(sizeof(float) * vCount * 3));
                    std::memcpy(rm.vertices, pos.data(), sizeof(float) * vCount * 3);
                    rm.normals = static_cast<float*>(MemAlloc(sizeof(float) * vCount * 3));
                    if (hasNrm) std::memcpy(rm.normals, nrm.data(), sizeof(float) * vCount * 3);
                    else
                    {
                        for (int i = 0; i < vCount; ++i) { rm.normals[i * 3] = 0; rm.normals[i * 3 + 1] = 1; rm.normals[i * 3 + 2] = 0; }
                    }
                    rm.texcoords = static_cast<float*>(MemAlloc(sizeof(float) * vCount * 2));
                    if (hasUv) std::memcpy(rm.texcoords, uv.data(), sizeof(float) * vCount * 2);
                    else std::memset(rm.texcoords, 0, sizeof(float) * vCount * 2);
                    if (hasCol)
                    {
                        rm.colors = static_cast<unsigned char*>(MemAlloc(sizeof(unsigned char) * vCount * 4));
                        for (int i = 0; i < vCount; ++i)
                        {
                            rm.colors[i * 4 + 0] = static_cast<unsigned char>(std::clamp(col[i * cCmp + 0] * 255.0f, 0.0f, 255.0f));
                            rm.colors[i * 4 + 1] = static_cast<unsigned char>(std::clamp(col[i * cCmp + 1] * 255.0f, 0.0f, 255.0f));
                            rm.colors[i * 4 + 2] = static_cast<unsigned char>(std::clamp(col[i * cCmp + 2] * 255.0f, 0.0f, 255.0f));
                            rm.colors[i * 4 + 3] = (cCmp == 4) ? static_cast<unsigned char>(std::clamp(col[i * cCmp + 3] * 255.0f, 0.0f, 255.0f)) : 255;
                        }
                    }
                    constexpr auto maxAlloc = (std::numeric_limits<unsigned int>::max)();
                    if (indices.size() > maxAlloc / sizeof(unsigned short)) {
                        UnloadMesh(rm);
                        continue;
                    }
                    rm.indices = static_cast<unsigned short*>(MemAlloc(
                        static_cast<unsigned int>(sizeof(unsigned short) * indices.size())));
                    for (size_t k = 0; k < indices.size(); ++k) rm.indices[k] = static_cast<unsigned short>(indices[k]);
                }
                else
                {
                    size_t nVerts = hasIdx ? indices.size() : static_cast<size_t>(vCount);
                    constexpr auto maxAlloc = (std::numeric_limits<unsigned int>::max)();
                    if (nVerts > maxAlloc / (sizeof(float) * 3)) continue;
                    const auto vertices = static_cast<unsigned int>(nVerts);
                    rm.vertexCount = static_cast<int>(nVerts);
                    rm.triangleCount = static_cast<int>(nVerts / 3);
                    rm.vertices = static_cast<float*>(MemAlloc(vertices * 3 * static_cast<unsigned int>(sizeof(float))));
                    rm.normals = static_cast<float*>(MemAlloc(vertices * 3 * static_cast<unsigned int>(sizeof(float))));
                    rm.texcoords = static_cast<float*>(MemAlloc(vertices * 2 * static_cast<unsigned int>(sizeof(float))));
                    if (hasCol) rm.colors = static_cast<unsigned char*>(MemAlloc(vertices * 4));
                    for (size_t k = 0; k < nVerts; ++k)
                    {
                        uint32_t vi = hasIdx ? indices[k] : static_cast<uint32_t>(k);
                        for (int c = 0; c < 3; ++c) rm.vertices[k * 3 + c] = pos[vi * 3 + c];
                        if (hasNrm) for (int c = 0; c < 3; ++c) rm.normals[k * 3 + c] = nrm[vi * 3 + c];
                        else { rm.normals[k * 3] = 0; rm.normals[k * 3 + 1] = 1; rm.normals[k * 3 + 2] = 0; }
                        if (hasUv) { rm.texcoords[k * 2] = uv[vi * 2]; rm.texcoords[k * 2 + 1] = uv[vi * 2 + 1]; }
                        else { rm.texcoords[k * 2] = 0; rm.texcoords[k * 2 + 1] = 0; }
                        if (hasCol)
                        {
                            rm.colors[k * 4 + 0] = static_cast<unsigned char>(std::clamp(col[vi * cCmp + 0] * 255.0f, 0.0f, 255.0f));
                            rm.colors[k * 4 + 1] = static_cast<unsigned char>(std::clamp(col[vi * cCmp + 1] * 255.0f, 0.0f, 255.0f));
                            rm.colors[k * 4 + 2] = static_cast<unsigned char>(std::clamp(col[vi * cCmp + 2] * 255.0f, 0.0f, 255.0f));
                            rm.colors[k * 4 + 3] = (cCmp == 4) ? static_cast<unsigned char>(std::clamp(col[vi * cCmp + 3] * 255.0f, 0.0f, 255.0f)) : 255;
                        }
                    }
                }
                UploadMesh(&rm, false);
                pr.mesh = rm;
                meshes[mi].push_back(pr);
            }
        }

        // Nodes
        const JsonVal* jNodes = raw.root.Get("nodes");
        if (jNodes && jNodes->IsArray())
        {
            nodes.resize(jNodes->arr.size());
            for (size_t i = 0; i < jNodes->arr.size(); ++i)
            {
                const JsonVal& jn = jNodes->arr[i];
                NodeData& nd = nodes[i];
                nd.name = jn.GetString("name", "node_" + std::to_string(i));
                nd.meshIdx = jn.GetInt("mesh", -1);
                const JsonVal* jt = jn.Get("translation");
                if (jt && jt->IsArray() && jt->arr.size() >= 3)
                    nd.restT = { (float)jt->arr[0].num, (float)jt->arr[1].num, (float)jt->arr[2].num };
                const JsonVal* jr = jn.Get("rotation");
                if (jr && jr->IsArray() && jr->arr.size() >= 4)
                    nd.restR = QuaternionNormalize({ (float)jr->arr[0].num, (float)jr->arr[1].num, (float)jr->arr[2].num, (float)jr->arr[3].num });
                const JsonVal* js = jn.Get("scale");
                if (js && js->IsArray() && js->arr.size() >= 3)
                    nd.restS = { (float)js->arr[0].num, (float)js->arr[1].num, (float)js->arr[2].num };
                nd.curT = nd.restT; nd.curR = nd.restR; nd.curS = nd.restS;
            }
            for (size_t i = 0; i < jNodes->arr.size(); ++i)
            {
                const JsonVal* ch = jNodes->arr[i].Get("children");
                if (ch && ch->IsArray())
                {
                    for (const auto& c : ch->arr)
                    {
                        int ci = static_cast<int>(std::llround(c.num));
                        if (ci >= 0 && ci < static_cast<int>(nodes.size())) nodes[ci].parent = static_cast<int>(i);
                    }
                }
            }
            // Topological order (parents before children)
            std::vector<int> vis(nodes.size(), 0);
            auto dfs = [&](auto& self, int u) -> void {
                if (vis[u]) return;
                vis[u] = 1;
                if (nodes[u].parent >= 0) self(self, nodes[u].parent);
                topoOrder.push_back(u);
            };
            for (int i = 0; i < static_cast<int>(nodes.size()); ++i) dfs(dfs, i);
        }

        // Animations
        const JsonVal* jAnims = raw.root.Get("animations");
        if (jAnims && jAnims->IsArray())
        {
            for (size_t ai = 0; ai < jAnims->arr.size(); ++ai)
            {
                const JsonVal& ja = jAnims->arr[ai];
                Clip cl;
                cl.name = ja.GetString("name", "VfxClip_" + std::to_string(ai));
                const JsonVal* ex = ja.Get("extras");
                cl.loop = (ex && ex->IsObject() && ex->Get("loop") && ex->Get("loop")->IsBool())
                    ? ex->GetBool("loop", true) : true;
                const JsonVal* jSmps = ja.Get("samplers");
                const JsonVal* jChs = ja.Get("channels");
                if (jSmps && jSmps->IsArray() && jChs && jChs->IsArray())
                {
                    for (const auto& jc : jChs->arr)
                    {
                        int sIdx = jc.GetInt("sampler", -1);
                        const JsonVal* tgt = jc.Get("target");
                        if (!tgt || sIdx < 0 || sIdx >= static_cast<int>(jSmps->arr.size())) continue;
                        int nIdx = tgt->GetInt("node", -1);
                        if (nIdx < 0 || nIdx >= static_cast<int>(nodes.size())) continue;
                        std::string pStr = tgt->GetString("path", "");
                        int pathCode = (pStr == "translation") ? 0 : (pStr == "rotation") ? 1 : (pStr == "scale") ? 2 : -1;
                        if (pathCode < 0) continue;

                        const JsonVal& js = jSmps->arr[sIdx];
                        Channel ch;
                        ch.node = nIdx;
                        ch.path = pathCode;
                        ch.step = (js.GetString("interpolation", "LINEAR") == "STEP");
                        int tCnt = 0, tCmp = 0, vCnt = 0, vCmp = 0;
                        if (!raw.ReadAccessorFloats(js.GetInt("input", -1), ch.times, tCnt, tCmp)) continue;
                        if (!raw.ReadAccessorFloats(js.GetInt("output", -1), ch.values, vCnt, vCmp)) continue;
                        if (tCnt <= 0 || vCnt != tCnt) continue;
                        cl.duration = std::max(cl.duration, ch.times.back());
                        cl.channels.push_back(std::move(ch));
                    }
                }
                clips.push_back(std::move(cl));
            }
        }

        Evaluate(0, 0.0f);
        loaded = true;
        return true;
    }

    void Evaluate(int clipIdx, float timeSec)
    {
        for (auto& nd : nodes)
        {
            nd.curT = nd.restT;
            nd.curR = nd.restR;
            nd.curS = nd.restS;
        }
        if (clipIdx >= 0 && clipIdx < static_cast<int>(clips.size()))
        {
            const Clip& cl = clips[clipIdx];
            float t = timeSec;
            if (cl.duration > 1e-5f)
            {
                if (t > cl.duration) t = std::fmod(t, cl.duration);
                if (t < 0.0f) t = 0.0f;
            }
            for (const auto& ch : cl.channels)
            {
                const auto& ts = ch.times;
                if (ts.empty()) continue;
                size_t i0 = 0, i1 = 0;
                float u = 0.0f;
                if (t <= ts.front() || ts.size() == 1) { i0 = i1 = 0; u = 0.0f; }
                else if (t >= ts.back()) { i0 = i1 = ts.size() - 1; u = 0.0f; }
                else
                {
                    auto it = std::upper_bound(ts.begin(), ts.end(), t);
                    i1 = static_cast<size_t>(it - ts.begin());
                    i0 = i1 - 1;
                    float span = ts[i1] - ts[i0];
                    u = (span > 1e-7f) ? std::clamp((t - ts[i0]) / span, 0.0f, 1.0f) : 0.0f;
                    if (ch.step) u = 0.0f;
                }
                NodeData& nd = nodes[ch.node];
                if (ch.path == 0)
                {
                    Vector3 a{ ch.values[i0 * 3], ch.values[i0 * 3 + 1], ch.values[i0 * 3 + 2] };
                    Vector3 b{ ch.values[i1 * 3], ch.values[i1 * 3 + 1], ch.values[i1 * 3 + 2] };
                    nd.curT = Vector3Lerp(a, b, u);
                }
                else if (ch.path == 1)
                {
                    Quaternion a{ ch.values[i0 * 4], ch.values[i0 * 4 + 1], ch.values[i0 * 4 + 2], ch.values[i0 * 4 + 3] };
                    Quaternion b{ ch.values[i1 * 4], ch.values[i1 * 4 + 1], ch.values[i1 * 4 + 2], ch.values[i1 * 4 + 3] };
                    if (a.x * b.x + a.y * b.y + a.z * b.z + a.w * b.w < 0.0f) { b.x = -b.x; b.y = -b.y; b.z = -b.z; b.w = -b.w; }
                    nd.curR = QuaternionNormalize(QuaternionSlerp(a, b, u));
                }
                else if (ch.path == 2)
                {
                    Vector3 a{ ch.values[i0 * 3], ch.values[i0 * 3 + 1], ch.values[i0 * 3 + 2] };
                    Vector3 b{ ch.values[i1 * 3], ch.values[i1 * 3 + 1], ch.values[i1 * 3 + 2] };
                    nd.curS = Vector3Lerp(a, b, u);
                }
            }
        }
        for (int ni : topoOrder)
        {
            NodeData& nd = nodes[ni];
            Matrix ms = MatrixScale(nd.curS.x, nd.curS.y, nd.curS.z);
            Matrix mr = QuaternionToMatrix(nd.curR);
            Matrix mt = MatrixTranslate(nd.curT.x, nd.curT.y, nd.curT.z);
            Matrix local = MatrixMultiply(MatrixMultiply(ms, mr), mt);
            nd.world = (nd.parent >= 0) ? MatrixMultiply(local, nodes[nd.parent].world) : local;
        }
    }

    BoundingBox ComputeAnimatedBounds(int clipIdx)
    {
        Vector3 bmin{ 1e9f, 1e9f, 1e9f };
        Vector3 bmax{ -1e9f, -1e9f, -1e9f };
        bool any = false;
        float dur = (clipIdx >= 0 && clipIdx < static_cast<int>(clips.size())) ? clips[clipIdx].duration : 0.0f;
        int samples = (dur > 1e-4f) ? 9 : 1;
        for (int s = 0; s < samples; ++s)
        {
            float t = (samples > 1) ? (dur * (static_cast<float>(s) / (samples - 1))) : 0.0f;
            Evaluate(clipIdx, t);
            for (const auto& nd : nodes)
            {
                if (nd.meshIdx < 0 || nd.meshIdx >= static_cast<int>(meshes.size())) continue;
                float maxS = std::max({ std::fabs(nd.curS.x), std::fabs(nd.curS.y), std::fabs(nd.curS.z) });
                if (maxS < 0.02f) continue;
                for (const auto& pr : meshes[nd.meshIdx])
                {
                    Vector3 corners[8] = {
                        { pr.localMin.x, pr.localMin.y, pr.localMin.z }, { pr.localMax.x, pr.localMin.y, pr.localMin.z },
                        { pr.localMin.x, pr.localMax.y, pr.localMin.z }, { pr.localMax.x, pr.localMax.y, pr.localMin.z },
                        { pr.localMin.x, pr.localMin.y, pr.localMax.z }, { pr.localMax.x, pr.localMin.y, pr.localMax.z },
                        { pr.localMin.x, pr.localMax.y, pr.localMax.z }, { pr.localMax.x, pr.localMax.y, pr.localMax.z }
                    };
                    for (int k = 0; k < 8; ++k)
                    {
                        Vector3 wp = Vector3Transform(corners[k], nd.world);
                        bmin.x = std::min(bmin.x, wp.x); bmin.y = std::min(bmin.y, wp.y); bmin.z = std::min(bmin.z, wp.z);
                        bmax.x = std::max(bmax.x, wp.x); bmax.y = std::max(bmax.y, wp.y); bmax.z = std::max(bmax.z, wp.z);
                        any = true;
                    }
                }
            }
        }
        Evaluate(clipIdx, dur * 0.45f);
        if (!any) return { { -0.5f, 0.0f, -0.5f }, { 0.5f, 1.0f, 0.5f } };
        return { bmin, bmax };
    }

    void Draw(
        const Matrix& rootWorld,
        Shader& litShader,
        int useSkinLoc,
        int enableLitLoc,
        int hasEmissiveLoc,
        int emissiveFactorLoc,
        bool defaultLighting) const
    {
        if (!loaded) return;
        int zero = 0;
        if (useSkinLoc >= 0) SetShaderValue(litShader, useSkinLoc, &zero, SHADER_UNIFORM_INT);

        Material mat = LoadMaterialDefault();
        mat.shader = litShader;
        for (const auto& nd : nodes)
        {
            if (nd.meshIdx < 0 || nd.meshIdx >= static_cast<int>(meshes.size())) continue;
            float maxS = std::max({ std::fabs(nd.curS.x), std::fabs(nd.curS.y), std::fabs(nd.curS.z) });
            if (maxS < 0.005f) continue; // skip hidden scale=0.001 nodes
            Matrix mWorld = MatrixMultiply(nd.world, rootWorld);
            for (const auto& pr : meshes[nd.meshIdx])
            {
                Color tint = WHITE;
                Texture2D baseT = whiteTex;
                Texture2D emisT = whiteTex;
                int hasEmis = 0;
                Vector3 emisFac{ 0, 0, 0 };
                int lit = defaultLighting ? 1 : 0;
                if (pr.matIdx >= 0 && pr.matIdx < static_cast<int>(materials.size()))
                {
                    const auto& md = materials[pr.matIdx];
                    tint = md.baseColor;
                    if (md.hasBaseTex) baseT = md.baseTex;
                    if (md.hasEmissiveTex) { emisT = md.emissiveTex; hasEmis = 1; }
                    emisFac = md.emissiveFactor;
                    if (md.unlit) lit = 0;
                }
                mat.maps[MATERIAL_MAP_DIFFUSE].texture = baseT;
                mat.maps[MATERIAL_MAP_DIFFUSE].color = tint;
                mat.maps[MATERIAL_MAP_EMISSION].texture = emisT;
                if (enableLitLoc >= 0) SetShaderValue(litShader, enableLitLoc, &lit, SHADER_UNIFORM_INT);
                if (hasEmissiveLoc >= 0) SetShaderValue(litShader, hasEmissiveLoc, &hasEmis, SHADER_UNIFORM_INT);
                if (emissiveFactorLoc >= 0) SetShaderValue(litShader, emissiveFactorLoc, &emisFac, SHADER_UNIFORM_VEC3);
                DrawMesh(pr.mesh, mat, mWorld);
            }
        }
        // Reset emissive uniforms & don't unload textures owned by GlbNodeVfx
        int off = 0; Vector3 z3{ 0, 0, 0 };
        if (hasEmissiveLoc >= 0) SetShaderValue(litShader, hasEmissiveLoc, &off, SHADER_UNIFORM_INT);
        if (emissiveFactorLoc >= 0) SetShaderValue(litShader, emissiveFactorLoc, &z3, SHADER_UNIFORM_VEC3);
        int restoreLit = defaultLighting ? 1 : 0;
        if (enableLitLoc >= 0) SetShaderValue(litShader, enableLitLoc, &restoreLit, SHADER_UNIFORM_INT);
        mat.shader.id = rlGetShaderIdDefault();
        mat.maps[MATERIAL_MAP_DIFFUSE].texture = { rlGetTextureIdDefault(), 1, 1, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8 };
        mat.maps[MATERIAL_MAP_EMISSION].texture = { rlGetTextureIdDefault(), 1, 1, 1, PIXELFORMAT_UNCOMPRESSED_R8G8B8A8 };
        UnloadMaterial(mat);
    }
};

} // namespace glb_vfx
