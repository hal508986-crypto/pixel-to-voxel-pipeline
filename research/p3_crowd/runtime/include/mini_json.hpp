#pragma once
// Lightweight self-contained JSON parser (MIT-style, zero external dependencies)
// Used by P3 C++ runtime to load configs/npc_profiles.json, color_harmonies.json,
// palette.json, runtime_manifest.json, and golden test vectors without external libs.

#include <cctype>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace vx {

struct JsonValue {
    enum class Type { Null, Bool, Number, String, Array, Object };
    Type type = Type::Null;
    bool bval = false;
    double nval = 0.0;
    int64_t ival = 0;
    bool is_int = false;
    std::string sval;
    std::vector<JsonValue> arr;
    std::map<std::string, JsonValue> obj; // std::map keeps ASCII lexicographical order!

    bool is_null() const { return type == Type::Null; }
    bool is_bool() const { return type == Type::Bool; }
    bool is_number() const { return type == Type::Number; }
    bool is_string() const { return type == Type::String; }
    bool is_array() const { return type == Type::Array; }
    bool is_object() const { return type == Type::Object; }

    int64_t as_i64() const { return is_int ? ival : static_cast<int64_t>(nval); }
    double as_double() const { return is_int ? static_cast<double>(ival) : nval; }
    const std::string& as_str() const { return sval; }
    bool has(const std::string& k) const { return type == Type::Object && obj.find(k) != obj.end(); }
    const JsonValue& at(const std::string& k) const { return obj.at(k); }
};

class JsonParser {
public:
    explicit JsonParser(const std::string& src) : s_(src), pos_(0) {}

    JsonValue parse() {
        skip_ws();
        JsonValue v = parse_value();
        skip_ws();
        return v;
    }

private:
    const std::string& s_;
    size_t pos_;

    void skip_ws() {
        while (pos_ < s_.size() && std::isspace(static_cast<unsigned char>(s_[pos_]))) ++pos_;
    }

    char peek() const { return pos_ < s_.size() ? s_[pos_] : '\0'; }
    char get() { return pos_ < s_.size() ? s_[pos_++] : '\0'; }

    JsonValue parse_value() {
        skip_ws();
        char c = peek();
        if (c == '{') return parse_object();
        if (c == '[') return parse_array();
        if (c == '"') return parse_string();
        if (c == 't' || c == 'f') return parse_bool();
        if (c == 'n') return parse_null();
        if (c == '-' || std::isdigit(static_cast<unsigned char>(c))) return parse_number();
        throw std::runtime_error("JSON parse error at pos " + std::to_string(pos_));
    }

    JsonValue parse_null() {
        if (s_.compare(pos_, 4, "null") != 0) throw std::runtime_error("Expected null");
        pos_ += 4;
        return JsonValue{};
    }

    JsonValue parse_bool() {
        JsonValue v;
        v.type = JsonValue::Type::Bool;
        if (s_.compare(pos_, 4, "true") == 0) { v.bval = true; pos_ += 4; }
        else if (s_.compare(pos_, 5, "false") == 0) { v.bval = false; pos_ += 5; }
        else throw std::runtime_error("Expected bool");
        return v;
    }

    JsonValue parse_number() {
        size_t start = pos_;
        if (peek() == '-') ++pos_;
        while (std::isdigit(static_cast<unsigned char>(peek()))) ++pos_;
        bool flt = false;
        if (peek() == '.') { flt = true; ++pos_; while (std::isdigit(static_cast<unsigned char>(peek()))) ++pos_; }
        if (peek() == 'e' || peek() == 'E') {
            flt = true; ++pos_;
            if (peek() == '+' || peek() == '-') ++pos_;
            while (std::isdigit(static_cast<unsigned char>(peek()))) ++pos_;
        }
        std::string tok = s_.substr(start, pos_ - start);
        JsonValue v;
        v.type = JsonValue::Type::Number;
        if (!flt) {
            v.is_int = true;
            v.ival = std::stoll(tok);
            v.nval = static_cast<double>(v.ival);
        } else {
            v.is_int = false;
            v.nval = std::stod(tok);
            v.ival = static_cast<int64_t>(v.nval);
        }
        return v;
    }

    std::string parse_raw_string() {
        if (get() != '"') throw std::runtime_error("Expected '\"'");
        std::string out;
        while (pos_ < s_.size()) {
            char c = get();
            if (c == '"') return out;
            if (c == '\\') {
                char e = get();
                switch (e) {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': {
                        if (pos_ + 4 > s_.size()) throw std::runtime_error("Bad unicode escape");
                        unsigned int cp = std::stoul(s_.substr(pos_, 4), nullptr, 16);
                        pos_ += 4;
                        if (cp < 0x80) out.push_back(static_cast<char>(cp));
                        else if (cp < 0x800) {
                            out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
                            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
                        } else {
                            out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
                            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
                            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
                        }
                        break;
                    }
                    default: out.push_back(e); break;
                }
            } else {
                out.push_back(c);
            }
        }
        throw std::runtime_error("Unterminated string");
    }

    JsonValue parse_string() {
        JsonValue v;
        v.type = JsonValue::Type::String;
        v.sval = parse_raw_string();
        return v;
    }

    JsonValue parse_array() {
        get(); // '['
        JsonValue v;
        v.type = JsonValue::Type::Array;
        skip_ws();
        if (peek() == ']') { get(); return v; }
        while (true) {
            v.arr.push_back(parse_value());
            skip_ws();
            char c = get();
            if (c == ']') break;
            if (c != ',') throw std::runtime_error("Expected ',' or ']' in array");
        }
        return v;
    }

    JsonValue parse_object() {
        get(); // '{'
        JsonValue v;
        v.type = JsonValue::Type::Object;
        skip_ws();
        if (peek() == '}') { get(); return v; }
        while (true) {
            skip_ws();
            std::string key = parse_raw_string();
            skip_ws();
            if (get() != ':') throw std::runtime_error("Expected ':' in object");
            v.obj[key] = parse_value();
            skip_ws();
            char c = get();
            if (c == '}') break;
            if (c != ',') throw std::runtime_error("Expected ',' or '}' in object");
        }
        return v;
    }
};

inline JsonValue load_json_file(const std::string& path) {
    std::ifstream ifs(path, std::ios::binary);
    if (!ifs) throw std::runtime_error("Failed to open JSON file: " + path);
    std::ostringstream ss;
    ss << ifs.rdbuf();
    std::string content = ss.str();
    JsonParser p(content);
    return p.parse();
}

} // namespace vx
