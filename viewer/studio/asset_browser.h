#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace studio {

enum class AssetCategory {
    All = 0,
    Char = 1,
    PropMap = 2
};

struct AssetEntry {
    std::string name;
    std::string relPath;
    std::string fullPathUtf8;
    std::string raylibPath;
    AssetCategory category = AssetCategory::PropMap;
    bool isChar = false;
    bool classificationConfirmed = false;
    std::string guessedStyle;
    std::string vfxSpecPathUtf8;
    std::vector<std::string> sweepPathsUtf8;
    std::string envfxPathUtf8;
    uint64_t fileSizeKb = 0;
};

struct AssetCatalog {
    std::string rootDirUtf8;
    std::vector<AssetEntry> entries;
    std::vector<std::string> discoveredSpecsUtf8;
    std::vector<std::string> discoveredSweepsUtf8;
    std::vector<std::string> discoveredEnvfxUtf8;

    void Clear();
    bool ScanDirectory(const std::string& rootDirUtf8, int maxDepth = 4);
    bool AddSingleFile(const std::string& fileUtf8);
    void ConfirmAssetModelInfo(size_t entryIndex, bool hasBonesAndAnims);

    std::vector<size_t> FilterIndices(AssetCategory cat, const std::string& searchText) const;
    std::string FindSweepForClip(size_t entryIndex, const std::string& clipName) const;
};

std::string GuessCombatStyleFromText(const std::string& text);

} // namespace studio
