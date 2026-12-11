#pragma once
// vxbin_v1.0 binary container reader & CRC32 validator (endian-safe, ABI-independent)

#include <cstdint>
#include <cstring>
#include <fstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace vx {

constexpr uint16_t VXBIN_VER_MAJOR = 1;
constexpr uint16_t VXBIN_VER_MINOR = 0;
constexpr size_t VXBIN_HEADER_SIZE = 32;

inline uint32_t crc32_ieee(const uint8_t* data, size_t len) {
    static uint32_t table[256];
    static bool init = false;
    if (!init) {
        for (uint32_t i = 0; i < 256; ++i) {
            uint32_t c = i;
            for (int k = 0; k < 8; ++k) c = (c & 1) ? (0xEDB88320u ^ (c >> 1)) : (c >> 1);
            table[i] = c;
        }
        init = true;
    }
    uint32_t c = 0xFFFFFFFFu;
    for (size_t i = 0; i < len; ++i) {
        c = table[(c ^ data[i]) & 0xFFu] ^ (c >> 8);
    }
    return c ^ 0xFFFFFFFFu;
}

class ByteReader {
public:
    ByteReader(const uint8_t* data, size_t size) : data_(data), size_(size), pos_(0) {}

    size_t pos() const { return pos_; }
    size_t remaining() const { return size_ - pos_; }

    void align4() {
        size_t rem = pos_ % 4;
        if (rem != 0) {
            size_t pad = 4 - rem;
            if (pos_ + pad > size_) throw std::runtime_error("Binary EOF during align4");
            pos_ += pad;
        }
    }

    uint8_t u8() {
        ensure(1);
        return data_[pos_++];
    }

    int16_t i16() {
        ensure(2);
        uint16_t v = static_cast<uint16_t>(data_[pos_]) | (static_cast<uint16_t>(data_[pos_ + 1]) << 8);
        pos_ += 2;
        return static_cast<int16_t>(v);
    }

    uint16_t u16() {
        ensure(2);
        uint16_t v = static_cast<uint16_t>(data_[pos_]) | (static_cast<uint16_t>(data_[pos_ + 1]) << 8);
        pos_ += 2;
        return v;
    }

    uint32_t u32() {
        ensure(4);
        uint32_t v = static_cast<uint32_t>(data_[pos_])
                   | (static_cast<uint32_t>(data_[pos_ + 1]) << 8)
                   | (static_cast<uint32_t>(data_[pos_ + 2]) << 16)
                   | (static_cast<uint32_t>(data_[pos_ + 3]) << 24);
        pos_ += 4;
        return v;
    }

    int32_t i32() { return static_cast<int32_t>(u32()); }

    float f32() {
        uint32_t u = u32();
        float f;
        std::memcpy(&f, &u, sizeof(float));
        return f;
    }

    std::string fixed_str(size_t n) {
        ensure(n);
        const char* p = reinterpret_cast<const char*>(data_ + pos_);
        size_t len = 0;
        while (len < n && p[len] != '\0') ++len;
        pos_ += n;
        return std::string(p, len);
    }

    void read_bytes(void* dst, size_t n) {
        ensure(n);
        if (n > 0) std::memcpy(dst, data_ + pos_, n);
        pos_ += n;
    }

private:
    const uint8_t* data_;
    size_t size_;
    size_t pos_;

    void ensure(size_t n) const {
        if (pos_ + n > size_) throw std::runtime_error("Binary buffer underflow");
    }
};

struct VxContainer {
    std::string magic;
    uint16_t ver_major = 0;
    uint16_t ver_minor = 0;
    uint32_t payload_crc32 = 0;
    std::string revision;
    std::vector<uint8_t> payload;
};

inline VxContainer parse_vx_container(const std::vector<uint8_t>& raw, const char expected_magic[4]) {
    if (raw.size() < VXBIN_HEADER_SIZE) {
        throw std::runtime_error("vxbin file too small (< 32 bytes)");
    }
    ByteReader r(raw.data(), raw.size());
    VxContainer c;
    c.magic = r.fixed_str(4);
    if (c.magic.size() != 4 || std::memcmp(c.magic.data(), expected_magic, 4) != 0) {
        throw std::runtime_error("vxbin magic mismatch: got '" + c.magic + "'");
    }
    c.ver_major = r.u16();
    c.ver_minor = r.u16();
    if (c.ver_major != VXBIN_VER_MAJOR) {
        throw std::runtime_error("vxbin unsupported major version: " + std::to_string(c.ver_major));
    }
    uint32_t payload_size = r.u32();
    c.payload_crc32 = r.u32();
    c.revision = r.fixed_str(16);
    if (VXBIN_HEADER_SIZE + payload_size != raw.size()) {
        throw std::runtime_error("vxbin payload size mismatch");
    }
    c.payload.resize(payload_size);
    if (payload_size > 0) {
        std::memcpy(c.payload.data(), raw.data() + VXBIN_HEADER_SIZE, payload_size);
    }
    uint32_t actual_crc = crc32_ieee(c.payload.data(), c.payload.size());
    if (actual_crc != c.payload_crc32) {
        throw std::runtime_error("vxbin CRC32 mismatch");
    }
    return c;
}

inline VxContainer load_vx_container(const std::string& path, const char expected_magic[4]) {
    std::ifstream ifs(path, std::ios::binary | std::ios::ate);
    if (!ifs) throw std::runtime_error("Failed to open binary file: " + path);
    std::streamsize sz = ifs.tellg();
    if (sz < 0) throw std::runtime_error("Failed to determine file size: " + path);
    ifs.seekg(0, std::ios::beg);
    std::vector<uint8_t> raw(static_cast<size_t>(sz));
    if (sz > 0 && !ifs.read(reinterpret_cast<char*>(raw.data()), sz)) {
        throw std::runtime_error("Failed to read binary file: " + path);
    }
    return parse_vx_container(raw, expected_magic);
}

} // namespace vx
