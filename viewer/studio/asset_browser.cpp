#include "asset_browser.h"
#include "win_platform.h"

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <unordered_set>

namespace fs = std::filesystem;

namespace studio {

namespace {

std::string ToLowerAscii(std::string s)
{
    for (char& c : s)
    {
        c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    }
    return s;
}

bool EndsWithLower(const std::string& strLower, const std::string& suffix)
{
    return strLower.size() >= suffix.size() &&
           strLower.compare(strLower.size() - suffix.size(), suffix.size(), suffix) == 0;
}

std::string NormalizeStemForMatch(const std::string& filenameUtf8)
{
    std::string s = ToLowerAscii(filenameUtf8);
    for (const char* ext : { ".vfx.json", ".sweep.json", ".envfx.json", ".glb" })
    {
        if (EndsWithLower(s, ext))
        {
            s.resize(s.size() - std::char_traits<char>::length(ext));
            break;
        }
    }
    if (s.rfind("voxel_base3h_", 0) == 0)
    {
        s = s.substr(13);
    }
    else if (s.rfind("base3h_", 0) == 0)
    {
        s = s.substr(7);
    }
    return s;
}

std::string StripVersionSuffix(std::string s)
{
    if (s.size() >= 3 && s[s.size() - 3] == '_' && s[s.size() - 2] == 'v' &&
        std::isdigit(static_cast<unsigned char>(s.back())))
    {
        s.resize(s.size() - 3);
    }
    return s;
}

bool HeuristicLooksLikeCharacter(const std::string& relLower, bool hasCombatSidecar)
{
    if (hasCombatSidecar) return true;
    const char* propTokens[] = {
        "weapon_", "shield_", "prop_", "tile_", "env_", "terrain", "chest", "lantern", "barrel", "well", "tree", "rock", "wall", "house"
    };
    for (const char* tok : propTokens)
    {
        if (relLower.find(tok) != std::string::npos) return false;
    }
    const char* charTokens[] = {
        "base3h", "swordsman", "spearman", "axe_1h", "mage", "martial", "archer",
        "hero", "knight", "paladin", "soldier", "enemy", "goblin", "npc", "char", "rig"
    };
    for (const char* tok : charTokens)
    {
        if (relLower.find(tok) != std::string::npos) return true;
    }
    return false;
}

void CollectSidecarsInDir(
    const fs::path& dir,
    int maxDepth,
    std::vector<std::string>& specs,
    std::vector<std::string>& sweeps,
    std::vector<std::string>& envfx,
    std::unordered_set<std::string>& seen)
{
    std::error_code ec;
    if (!fs::is_directory(dir, ec)) return;

    struct DirItem { fs::path path; int depth; };
    std::vector<DirItem> stack;
    stack.push_back({ dir, 0 });

    while (!stack.empty())
    {
        DirItem cur = std::move(stack.back());
        stack.pop_back();
        for (fs::directory_iterator it(cur.path, fs::directory_options::skip_permission_denied, ec), end;
             it != end && !ec; it.increment(ec))
        {
            const fs::directory_entry& de = *it;
            if (de.is_directory(ec))
            {
                if (cur.depth < maxDepth)
                {
                    std::string fn = ToLowerAscii(WideToUtf8(de.path().filename().wstring()));
                    if (fn != ".git" && fn != "__pycache__" && fn != "node_modules")
                    {
                        stack.push_back({ de.path(), cur.depth + 1 });
                    }
                }
            }
            else if (de.is_regular_file(ec))
            {
                std::string fullUtf8 = WideToUtf8(de.path().wstring());
                if (!seen.insert(fullUtf8).second) continue;
                std::string fnLower = ToLowerAscii(WideToUtf8(de.path().filename().wstring()));
                if (EndsWithLower(fnLower, ".vfx.json")) specs.push_back(fullUtf8);
                else if (EndsWithLower(fnLower, ".sweep.json")) sweeps.push_back(fullUtf8);
                else if (EndsWithLower(fnLower, ".envfx.json")) envfx.push_back(fullUtf8);
            }
        }
    }
}

void MatchSidecarsForEntry(
    AssetEntry& e,
    const std::vector<std::string>& specs,
    const std::vector<std::string>& sweeps,
    const std::vector<std::string>& envfx)
{
    std::string stemNorm = NormalizeStemForMatch(fs::path(Utf8ToWide(e.fullPathUtf8)).filename().string());
    std::string stemBase = StripVersionSuffix(stemNorm);
    std::string rawStem = ToLowerAscii(WideToUtf8(fs::path(Utf8ToWide(e.fullPathUtf8)).stem().wstring()));

    e.guessedStyle = GuessCombatStyleFromText(e.relPath + " " + e.name);

    // Match .vfx.json
    int bestSpecScore = 0;
    for (const std::string& sp : specs)
    {
        std::string spFile = WideToUtf8(fs::path(Utf8ToWide(sp)).filename().wstring());
        std::string spNorm = NormalizeStemForMatch(spFile);
        std::string spBase = StripVersionSuffix(spNorm);
        int score = 0;
        if (spNorm == stemNorm) score = 100;
        else if (!stemBase.empty() && spBase == stemBase) score = 80;
        else if (!e.guessedStyle.empty() && ToLowerAscii(spFile).find(e.guessedStyle) != std::string::npos) score = 50;
        if (score > bestSpecScore)
        {
            bestSpecScore = score;
            e.vfxSpecPathUtf8 = sp;
        }
    }

    // Match .sweep.json
    e.sweepPathsUtf8.clear();
    for (const std::string& sw : sweeps)
    {
        std::string swFile = ToLowerAscii(WideToUtf8(fs::path(Utf8ToWide(sw)).filename().wstring()));
        std::string swNorm = NormalizeStemForMatch(swFile);
        bool match = false;
        if (!stemBase.empty() && swFile.find(stemBase) != std::string::npos) match = true;
        else if (!e.guessedStyle.empty() && swFile.find(e.guessedStyle) != std::string::npos) match = true;
        else if (swNorm == stemNorm) match = true;
        if (match) e.sweepPathsUtf8.push_back(sw);
    }
    std::sort(e.sweepPathsUtf8.begin(), e.sweepPathsUtf8.end());

    // Match .envfx.json
    int bestEnvScore = 0;
    for (const std::string& ef : envfx)
    {
        std::string efFile = ToLowerAscii(WideToUtf8(fs::path(Utf8ToWide(ef)).filename().wstring()));
        std::string efNorm = NormalizeStemForMatch(efFile);
        int score = 0;
        if (efNorm == rawStem || efNorm == stemNorm) score = 100;
        else if (efFile.rfind(rawStem, 0) == 0) score = 80;
        else if (fs::path(Utf8ToWide(ef)).parent_path() == fs::path(Utf8ToWide(e.fullPathUtf8)).parent_path()) score = 30;
        if (score > bestEnvScore)
        {
            bestEnvScore = score;
            e.envfxPathUtf8 = ef;
        }
    }
}

} // namespace

std::string GuessCombatStyleFromText(const std::string& text)
{
    std::string s = ToLowerAscii(text);
    if (s.find("axe") != std::string::npos) return "axe";
    if (s.find("mage") != std::string::npos || s.find("staff") != std::string::npos || s.find("spell") != std::string::npos) return "mage";
    if (s.find("spear") != std::string::npos || s.find("lance") != std::string::npos) return "spear";
    if (s.find("martial") != std::string::npos || s.find("punch") != std::string::npos || s.find("kick") != std::string::npos) return "martial";
    if (s.find("archer") != std::string::npos || s.find("bow") != std::string::npos || s.find("arrow") != std::string::npos) return "archer";
    if (s.find("sword") != std::string::npos || s.find("slash") != std::string::npos) return "sword";
    return "";
}

void AssetCatalog::Clear()
{
    rootDirUtf8.clear();
    entries.clear();
    discoveredSpecsUtf8.clear();
    discoveredSweepsUtf8.clear();
    discoveredEnvfxUtf8.clear();
}

bool AssetCatalog::ScanDirectory(const std::string& rootDir, int maxDepth)
{
    Clear();
    if (rootDir.empty() || !IsDirectoryUtf8(rootDir)) return false;

    rootDirUtf8 = rootDir;
    fs::path rootPath(Utf8ToWide(rootDir));
    std::error_code ec;

    std::unordered_set<std::string> seenSidecars;
    std::vector<fs::path> glbFiles;

    struct DirItem { fs::path path; int depth; };
    std::vector<DirItem> stack;
    stack.push_back({ rootPath, 0 });

    while (!stack.empty())
    {
        DirItem cur = std::move(stack.back());
        stack.pop_back();
        for (fs::directory_iterator it(cur.path, fs::directory_options::skip_permission_denied, ec), end;
             it != end && !ec; it.increment(ec))
        {
            const fs::directory_entry& de = *it;
            if (de.is_directory(ec))
            {
                if (cur.depth < maxDepth)
                {
                    std::string fn = ToLowerAscii(WideToUtf8(de.path().filename().wstring()));
                    if (fn != ".git" && fn != "__pycache__" && fn != "node_modules")
                    {
                        stack.push_back({ de.path(), cur.depth + 1 });
                    }
                }
            }
            else if (de.is_regular_file(ec))
            {
                std::string fnLower = ToLowerAscii(WideToUtf8(de.path().filename().wstring()));
                std::string fullUtf8 = WideToUtf8(de.path().wstring());
                if (EndsWithLower(fnLower, ".glb"))
                {
                    glbFiles.push_back(de.path());
                }
                else if (EndsWithLower(fnLower, ".vfx.json"))
                {
                    if (seenSidecars.insert(fullUtf8).second) discoveredSpecsUtf8.push_back(fullUtf8);
                }
                else if (EndsWithLower(fnLower, ".sweep.json"))
                {
                    if (seenSidecars.insert(fullUtf8).second) discoveredSweepsUtf8.push_back(fullUtf8);
                }
                else if (EndsWithLower(fnLower, ".envfx.json"))
                {
                    if (seenSidecars.insert(fullUtf8).second) discoveredEnvfxUtf8.push_back(fullUtf8);
                }
            }
        }
    }

    // Probe nearby sibling/parent sidecar folders (specs/, sweeps/, vfx/, envfx/)
    const fs::path parent1 = rootPath.parent_path();
    const char* sidecarSubdirs[] = { "specs", "sweeps", "vfx", "envfx" };
    for (const char* sub : sidecarSubdirs)
    {
        CollectSidecarsInDir(rootPath / sub, 2, discoveredSpecsUtf8, discoveredSweepsUtf8, discoveredEnvfxUtf8, seenSidecars);
        if (!parent1.empty() && parent1 != rootPath)
        {
            CollectSidecarsInDir(parent1 / sub, 2, discoveredSpecsUtf8, discoveredSweepsUtf8, discoveredEnvfxUtf8, seenSidecars);
        }
    }

    std::sort(glbFiles.begin(), glbFiles.end(), [](const fs::path& a, const fs::path& b) {
        return a.wstring() < b.wstring();
    });

    entries.reserve(glbFiles.size());
    for (const fs::path& p : glbFiles)
    {
        AssetEntry e{};
        e.fullPathUtf8 = WideToUtf8(p.wstring());
        e.raylibPath = WidePathToRaylibPath(p.wstring());
        e.name = WideToUtf8(p.stem().wstring());
        fs::path rel = fs::relative(p, rootPath, ec);
        e.relPath = ec ? WideToUtf8(p.filename().wstring()) : WideToUtf8(rel.generic_wstring());
        uintmax_t sz = fs::file_size(p, ec);
        e.fileSizeKb = ec ? 0ULL : static_cast<uint64_t>((sz + 1023ULL) / 1024ULL);

        MatchSidecarsForEntry(e, discoveredSpecsUtf8, discoveredSweepsUtf8, discoveredEnvfxUtf8);
        bool hasCombat = !e.vfxSpecPathUtf8.empty() || !e.sweepPathsUtf8.empty();
        e.isChar = HeuristicLooksLikeCharacter(ToLowerAscii(e.relPath), hasCombat);
        e.category = e.isChar ? AssetCategory::Char : AssetCategory::PropMap;
        entries.push_back(std::move(e));
    }
    return true;
}

bool AssetCatalog::AddSingleFile(const std::string& fileUtf8)
{
    if (fileUtf8.empty() || !FileExistsUtf8(fileUtf8)) return false;
    fs::path p(Utf8ToWide(fileUtf8));
    fs::path parent = p.parent_path();

    for (size_t i = 0; i < entries.size(); ++i)
    {
        if (entries[i].fullPathUtf8 == fileUtf8) return true;
    }

    if (rootDirUtf8.empty() && !parent.empty())
    {
        rootDirUtf8 = WideToUtf8(parent.wstring());
    }

    std::unordered_set<std::string> seen(discoveredSpecsUtf8.begin(), discoveredSpecsUtf8.end());
    seen.insert(discoveredSweepsUtf8.begin(), discoveredSweepsUtf8.end());
    seen.insert(discoveredEnvfxUtf8.begin(), discoveredEnvfxUtf8.end());

    if (!parent.empty())
    {
        CollectSidecarsInDir(parent, 1, discoveredSpecsUtf8, discoveredSweepsUtf8, discoveredEnvfxUtf8, seen);
        for (const char* sub : { "specs", "sweeps", "vfx", "envfx" })
        {
            CollectSidecarsInDir(parent / sub, 2, discoveredSpecsUtf8, discoveredSweepsUtf8, discoveredEnvfxUtf8, seen);
            if (!parent.parent_path().empty())
            {
                CollectSidecarsInDir(parent.parent_path() / sub, 2, discoveredSpecsUtf8, discoveredSweepsUtf8, discoveredEnvfxUtf8, seen);
            }
        }
    }

    AssetEntry e{};
    e.fullPathUtf8 = fileUtf8;
    e.raylibPath = WidePathToRaylibPath(p.wstring());
    e.name = WideToUtf8(p.stem().wstring());
    e.relPath = WideToUtf8(p.filename().wstring());
    std::error_code ec;
    uintmax_t sz = fs::file_size(p, ec);
    e.fileSizeKb = ec ? 0ULL : static_cast<uint64_t>((sz + 1023ULL) / 1024ULL);

    MatchSidecarsForEntry(e, discoveredSpecsUtf8, discoveredSweepsUtf8, discoveredEnvfxUtf8);
    bool hasCombat = !e.vfxSpecPathUtf8.empty() || !e.sweepPathsUtf8.empty();
    e.isChar = HeuristicLooksLikeCharacter(ToLowerAscii(e.relPath), hasCombat);
    e.category = e.isChar ? AssetCategory::Char : AssetCategory::PropMap;
    entries.push_back(std::move(e));
    return true;
}

void AssetCatalog::ConfirmAssetModelInfo(size_t entryIndex, bool hasBonesAndAnims)
{
    if (entryIndex >= entries.size()) return;
    AssetEntry& e = entries[entryIndex];
    e.classificationConfirmed = true;
    e.isChar = hasBonesAndAnims;
    e.category = hasBonesAndAnims ? AssetCategory::Char : AssetCategory::PropMap;
}

std::vector<size_t> AssetCatalog::FilterIndices(AssetCategory cat, const std::string& searchText) const
{
    std::string q = ToLowerAscii(searchText);
    std::vector<size_t> out;
    out.reserve(entries.size());
    for (size_t i = 0; i < entries.size(); ++i)
    {
        const AssetEntry& e = entries[i];
        if (cat != AssetCategory::All && e.category != cat) continue;
        if (!q.empty())
        {
            std::string hay = ToLowerAscii(e.name + " " + e.relPath);
            if (hay.find(q) == std::string::npos) continue;
        }
        out.push_back(i);
    }
    return out;
}

std::string AssetCatalog::FindSweepForClip(size_t entryIndex, const std::string& clipName) const
{
    if (entryIndex >= entries.size() || clipName.empty()) return {};
    const AssetEntry& e = entries[entryIndex];
    std::string clipLow = ToLowerAscii(clipName);
    for (const std::string& sw : e.sweepPathsUtf8)
    {
        std::string fnLow = ToLowerAscii(WideToUtf8(fs::path(Utf8ToWide(sw)).filename().wstring()));
        if (fnLow.find(clipLow) != std::string::npos) return sw;
    }
    for (const std::string& sw : discoveredSweepsUtf8)
    {
        std::string fnLow = ToLowerAscii(WideToUtf8(fs::path(Utf8ToWide(sw)).filename().wstring()));
        if (fnLow.find(clipLow) != std::string::npos) return sw;
    }
    return {};
}

} // namespace studio
