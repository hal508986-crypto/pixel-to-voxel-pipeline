#pragma once

#include "raylib.h"
#include "raymath.h"
#include "rlgl.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <random>
#include <string>
#include <vector>

namespace char_creator
{

struct NamedPart
{
    std::string id;
    std::string label;
    std::string relPath; // empty for "none"
    int preferAnimClip = -1;
};

struct ColorRamp4
{
    const char* name;
    Color c[4];
};

struct ColorRamp3
{
    const char* name;
    Color c[3];
};

struct EyePalette
{
    const char* name;
    Color dark;
    Color iris;
    Color bright;
    Color white;
};

struct CreatorBuild
{
    int body = 0;
    int hair = 0;
    int headAcc = 0;
    int back = 0;
    int weaponR = 1;
    int offhandL = 0;

    int hairCol = 0;
    int eyeCol = 0;
    int skinCol = 1;
    int priCol = 0;
    int secCol = 0;
    int accCol = 0;
    int metCol = 0;
    int wpnCol = 1;
};

struct JobPreset
{
    const char* name;
    const char* badge;
    CreatorBuild build;
    int vfxKind;
};

// Palette tables matching scripts/modular_char_builder.py fixed index layout (1..28)
static inline const std::vector<ColorRamp4>& HairColors()
{
    static const std::vector<ColorRamp4> k = {
        { "Chestnut",  { {62,46,42,255},   {96,70,62,255},   {138,102,88,255}, {178,138,118,255} } },
        { "Jet Black", { {18,18,24,255},   {32,34,44,255},   {52,56,70,255},   {80,86,104,255} } },
        { "Platinum",  { {118,128,144,255},{160,170,186,255},{206,214,226,255},{240,244,252,255} } },
        { "Hero Gold", { {134,94,32,255},  {184,136,48,255}, {232,184,74,255}, {252,224,132,255} } },
        { "Crimson",   { {92,20,34,255},   {144,32,50,255},  {198,52,72,255},  {240,104,118,255} } },
        { "Azure",     { {26,58,106,255},  {44,96,158,255},  {72,144,216,255}, {132,196,246,255} } },
        { "Emerald",   { {22,74,56,255},   {38,118,86,255},  {64,168,122,255}, {122,216,170,255} } },
        { "Sakura",    { {136,68,94,255},  {186,104,134,255},{234,152,182,255},{252,204,222,255} } },
        { "Amethyst",  { {62,38,94,255},   {98,64,142,255},  {144,100,196,255},{194,152,238,255} } },
        { "Ash Brown", { {62,56,66,255},   {92,84,98,255},   {128,120,136,255},{166,158,176,255} } },
    };
    return k;
}

static inline const std::vector<EyePalette>& EyeColors()
{
    static const std::vector<EyePalette> k = {
        { "Azure",   {28,44,68,255},   {58,156,216,255},  {162,234,255,255}, {250,250,252,255} },
        { "Crimson", {54,16,28,255},   {212,42,68,255},   {255,152,168,255}, {250,248,250,255} },
        { "Golden",  {66,44,16,255},   {226,166,42,255},  {255,232,138,255}, {252,250,246,255} },
        { "Emerald", {18,54,40,255},   {46,184,116,255},  {148,248,196,255}, {248,252,250,255} },
        { "Violet",  {44,24,72,255},   {148,82,224,255},  {218,172,255,255}, {250,248,254,255} },
        { "Rose",    {72,28,48,255},   {228,102,154,255}, {255,190,218,255}, {252,248,250,255} },
        { "Amber",   {62,32,16,255},   {218,118,38,255},  {255,198,122,255}, {252,250,246,255} },
        { "Obsidian",{20,22,30,255},   {56,64,84,255},    {124,136,166,255}, {246,248,252,255} },
    };
    return k;
}

static inline const std::vector<ColorRamp3>& SkinColors()
{
    static const std::vector<ColorRamp3> k = {
        { "Fair",      { {226,186,170,255}, {252,224,208,255}, {255,240,228,255} } },
        { "Peach",     { {220,174,148,255}, {248,214,188,255}, {255,232,212,255} } },
        { "Warm Tan",  { {186,134,102,255}, {222,170,136,255}, {240,196,164,255} } },
        { "Bronze",    { {134,88,64,255},   {172,118,88,255},  {202,148,116,255} } },
        { "Dark Elf",  { {94,82,110,255},   {126,112,146,255}, {158,144,178,255} } },
    };
    return k;
}

static inline const std::vector<ColorRamp4>& PrimaryColors()
{
    static const std::vector<ColorRamp4> k = {
        { "Royal Blue", { {30,52,98,255},   {48,82,144,255},  {72,118,196,255}, {116,162,232,255} } },
        { "Crimson",    { {86,18,30,255},   {138,28,46,255},  {194,44,64,255},  {234,92,108,255} } },
        { "Forest",     { {26,64,44,255},   {42,102,68,255},  {64,142,96,255},  {104,184,134,255} } },
        { "Midnight",   { {24,26,38,255},   {38,42,58,255},   {58,64,86,255},   {88,96,124,255} } },
        { "Ivory",      { {162,158,150,255},{198,194,186,255},{228,224,218,255},{248,246,242,255} } },
        { "Arcane",     { {48,28,82,255},   {78,46,128,255},  {116,74,178,255}, {162,122,222,255} } },
        { "Hero Teal",  { {24,72,76,255},   {38,108,112,255}, {58,150,152,255}, {96,192,190,255} } },
        { "Sunset",     { {126,54,26,255},  {178,84,38,255},  {224,122,58,255}, {248,168,102,255} } },
        { "Rose",       { {112,38,68,255},  {162,60,102,255}, {210,94,142,255}, {242,148,186,255} } },
        { "Taupe",      { {104,96,84,255},  {142,134,118,255},{184,176,158,255},{220,214,198,255} } },
    };
    return k;
}

static inline const std::vector<ColorRamp3>& SecondaryColors()
{
    static const std::vector<ColorRamp3> k = {
        { "Slate",      { {44,48,58,255},   {68,74,88,255},   {98,106,124,255} } },
        { "Obsidian",   { {24,24,30,255},   {40,42,50,255},   {64,68,80,255} } },
        { "Dark Brown", { {54,38,30,255},   {86,62,46,255},   {122,90,68,255} } },
        { "Navy",       { {26,38,64,255},   {44,62,98,255},   {70,94,138,255} } },
        { "Cream",      { {172,164,150,255},{208,200,186,255},{236,230,218,255} } },
        { "Wine",       { {66,24,36,255},   {102,38,56,255},  {144,58,80,255} } },
    };
    return k;
}

static inline const std::vector<ColorRamp3>& AccentColors()
{
    static const std::vector<ColorRamp3> k = {
        { "Hero Gold",  { {154,112,36,255}, {214,166,56,255}, {248,214,112,255} } },
        { "Crimson",    { {148,24,44,255},  {214,44,68,255},  {252,108,126,255} } },
        { "Azure",      { {34,112,168,255}, {62,172,226,255}, {142,226,252,255} } },
        { "Silver",     { {136,144,158,255},{186,196,210,255},{234,240,250,255} } },
        { "Emerald",    { {32,126,84,255},  {56,184,124,255}, {128,236,178,255} } },
        { "Amethyst",   { {102,48,162,255}, {154,84,224,255}, {210,156,252,255} } },
        { "Rose",       { {176,66,112,255}, {232,110,160,255},{252,176,208,255} } },
        { "Obsidian",   { {34,26,38,255},   {58,44,64,255},   {94,74,104,255} } },
    };
    return k;
}

static inline const std::vector<ColorRamp3>& MetalColors()
{
    static const std::vector<ColorRamp3> k = {
        { "Steel",      { {78,84,96,255},   {126,134,148,255},{184,192,206,255} } },
        { "Bright",     { {134,144,160,255},{188,198,214,255},{238,244,252,255} } },
        { "Gold Plate", { {144,106,38,255}, {204,158,58,255}, {244,210,114,255} } },
        { "Dark Iron",  { {36,38,48,255},   {60,64,78,255},   {96,102,120,255} } },
        { "Leather",    { {68,46,34,255},   {106,74,54,255},  {148,108,80,255} } },
        { "Bronze",     { {112,72,44,255},  {162,108,66,255}, {208,154,106,255} } },
    };
    return k;
}

static inline const std::vector<ColorRamp4>& WeaponRareColors()
{
    static const std::vector<ColorRamp4> k = {
        { "Steel",      { {92,102,116,255}, {146,158,174,255},{204,214,226,255},{160,224,255,255} } },
        { "Mithril",    { {126,154,186,255},{184,214,242,255},{234,246,255,255},{112,232,255,255} } },
        { "Holy Gold",  { {168,122,36,255}, {228,178,60,255}, {254,230,136,255},{255,248,192,255} } },
        { "Oni Crimson",{ {118,16,36,255},  {196,28,56,255},  {252,88,112,255}, {255,186,200,255} } },
        { "Frost Ice",  { {38,118,186,255}, {78,184,244,255}, {176,238,255,255},{238,254,255,255} } },
        { "Void Arcane",{ {74,28,136,255},  {136,64,218,255}, {204,136,255,255},{240,206,255,255} } },
        { "Venom",      { {32,106,56,255},  {64,182,84,255},  {152,240,118,255},{222,255,170,255} } },
    };
    return k;
}

static inline void FillDynamicPalette(const CreatorBuild& b, Color out256[256])
{
    for (int i = 0; i < 256; ++i) out256[i] = { 0, 0, 0, 0 };

    const auto& hc = HairColors()[((b.hairCol % HairColors().size()) + HairColors().size()) % HairColors().size()];
    for (int i = 0; i < 4; ++i) out256[1 + i] = hc.c[i];

    const auto& sc = SkinColors()[((b.skinCol % SkinColors().size()) + SkinColors().size()) % SkinColors().size()];
    for (int i = 0; i < 3; ++i) out256[5 + i] = sc.c[i];

    const auto& pc = PrimaryColors()[((b.priCol % PrimaryColors().size()) + PrimaryColors().size()) % PrimaryColors().size()];
    for (int i = 0; i < 4; ++i) out256[8 + i] = pc.c[i];

    const auto& sec = SecondaryColors()[((b.secCol % SecondaryColors().size()) + SecondaryColors().size()) % SecondaryColors().size()];
    for (int i = 0; i < 3; ++i) out256[12 + i] = sec.c[i];

    const auto& ac = AccentColors()[((b.accCol % AccentColors().size()) + AccentColors().size()) % AccentColors().size()];
    for (int i = 0; i < 3; ++i) out256[15 + i] = ac.c[i];

    const auto& mc = MetalColors()[((b.metCol % MetalColors().size()) + MetalColors().size()) % MetalColors().size()];
    for (int i = 0; i < 3; ++i) out256[18 + i] = mc.c[i];

    const auto& ec = EyeColors()[((b.eyeCol % EyeColors().size()) + EyeColors().size()) % EyeColors().size()];
    out256[21] = ec.dark;
    out256[22] = ec.iris;
    out256[23] = ec.bright;
    out256[24] = ec.white;

    const auto& wc = WeaponRareColors()[((b.wpnCol % WeaponRareColors().size()) + WeaponRareColors().size()) % WeaponRareColors().size()];
    for (int i = 0; i < 4; ++i) out256[25 + i] = wc.c[i];
}

static inline const std::vector<NamedPart>& BodyCatalog()
{
    static const std::vector<NamedPart> k = {
        { "adventurer_f", "Adventurer (F)", "outputs/char_creator/glb/body_adventurer_f.glb", -1 },
        { "adventurer_m", "Adventurer (M)", "outputs/char_creator/glb/body_adventurer_m.glb", -1 },
        { "knight_plate", "Heavy Knight",   "outputs/char_creator/glb/body_knight_plate.glb", -1 },
        { "mage_robe",    "Archmage Robe",  "outputs/char_creator/glb/body_mage_robe.glb",    -1 },
        { "ranger_coat",  "Forest Ranger",  "outputs/char_creator/glb/body_ranger_coat.glb",  -1 },
        { "rogue_vest",   "Shadow Rogue",   "outputs/char_creator/glb/body_rogue_vest.glb",   -1 },
    };
    return k;
}

static inline const std::vector<NamedPart>& HairCatalog()
{
    static const std::vector<NamedPart> k = {
        { "hair_bob",       "Bob Cut",       "outputs/char_creator/glb/hair_bob.glb",       -1 },
        { "hair_short",     "Short Crop",    "outputs/char_creator/glb/hair_short.glb",     -1 },
        { "hair_long",      "Long Straight", "outputs/char_creator/glb/hair_long.glb",      -1 },
        { "hair_ponytail",  "High Ponytail", "outputs/char_creator/glb/hair_ponytail.glb",  -1 },
        { "hair_twintails", "Twintails",     "outputs/char_creator/glb/hair_twintails.glb", -1 },
        { "hair_spiky",     "Hero Spiky",    "outputs/char_creator/glb/hair_spiky.glb",     -1 },
        { "hair_hime",      "Hime Cut",      "outputs/char_creator/glb/hair_hime.glb",      -1 },
    };
    return k;
}

static inline const std::vector<NamedPart>& HeadAccCatalog()
{
    static const std::vector<NamedPart> k = {
        { "none",            "None",          "",                                              -1 },
        { "acc_oni_horns",   "Oni Horns",     "outputs/char_creator/glb/acc_oni_horns.glb",    -1 },
        { "acc_witch_hat",   "Witch Hat",     "outputs/char_creator/glb/acc_witch_hat.glb",    -1 },
        { "acc_knight_helm", "Knight Helm",   "outputs/char_creator/glb/acc_knight_helm.glb",  -1 },
        { "acc_circlet",     "Royal Circlet", "outputs/char_creator/glb/acc_circlet.glb",      -1 },
        { "acc_cat_ears",    "Cat Ears",      "outputs/char_creator/glb/acc_cat_ears.glb",     -1 },
        { "acc_halo_crown",  "Crown & Halo",  "outputs/char_creator/glb/acc_halo_crown.glb",   -1 },
    };
    return k;
}

static inline const std::vector<NamedPart>& BackCatalog()
{
    static const std::vector<NamedPart> k = {
        { "none",                "None",           "",                                                  -1 },
        { "back_hero_cape",      "Hero Long Cape", "outputs/char_creator/glb/back_hero_cape.glb",       -1 },
        { "back_shoulder_cloak", "Traveler Cloak", "outputs/char_creator/glb/back_shoulder_cloak.glb",  -1 },
        { "back_angel_wings",    "Angel Wings",    "outputs/char_creator/glb/back_angel_wings.glb",     -1 },
        { "back_demon_wings",    "Demon Wings",    "outputs/char_creator/glb/back_demon_wings.glb",     -1 },
        { "back_quiver",         "Hunter Quiver",  "outputs/char_creator/glb/back_quiver.glb",          -1 },
    };
    return k;
}

static inline const std::vector<NamedPart>& WeaponRCatalog()
{
    static const std::vector<NamedPart> k = {
        { "none",            "Unarmed",        "",                                              2 },
        { "wpn_broadsword",  "Broadsword",     "outputs/char_creator/glb/wpn_broadsword.glb",   2 },
        { "wpn_greatsword",  "Greatsword",     "outputs/char_creator/glb/wpn_greatsword.glb",   2 },
        { "wpn_katana",      "Crimson Katana", "outputs/char_creator/glb/wpn_katana.glb",       2 },
        { "wpn_spear",       "War Halberd",    "outputs/char_creator/glb/wpn_spear.glb",        2 },
        { "wpn_battleaxe",   "Battle Axe",     "outputs/char_creator/glb/wpn_battleaxe.glb",    2 },
        { "wpn_magic_staff", "Arcane Staff",   "outputs/char_creator/glb/wpn_magic_staff.glb",  3 },
        { "wpn_dagger",      "Rogue Dagger",   "outputs/char_creator/glb/wpn_dagger.glb",       2 },
    };
    return k;
}

static inline const std::vector<NamedPart>& OffhandLCatalog()
{
    static const std::vector<NamedPart> k = {
        { "none",             "None",           "",                                               -1 },
        { "off_kite_shield",  "Kite Shield",    "outputs/char_creator/glb/off_kite_shield.glb",   -1 },
        { "off_round_shield", "Round Shield",   "outputs/char_creator/glb/off_round_shield.glb",  -1 },
        { "off_grimoire",     "Grimoire",       "outputs/char_creator/glb/off_grimoire.glb",       3 },
        { "off_longbow",      "Hunter Longbow", "outputs/char_creator/glb/off_longbow.glb",        4 },
        { "off_parry_dagger", "Parry Dagger",   "outputs/char_creator/glb/off_parry_dagger.glb",  -1 },
    };
    return k;
}

static inline const std::vector<JobPreset>& JobPresets()
{
    // body, hair, headAcc, back, weaponR, offhandL, hairCol, eyeCol, skinCol, priCol, secCol, accCol, metCol, wpnCol
    static const std::vector<JobPreset> k = {
        { "Holy Paladin",   "PAL", { 2, 1, 3, 1, 1, 1,  3, 0, 1, 0, 0, 0, 1, 2 }, 5 }, // Blade Cleave
        { "Crimson Oni",    "ONI", { 0, 6, 1, 4, 3, 0,  1, 1, 0, 1, 1, 0, 3, 3 }, 2 }, // Oni Spear 3x3
        { "Archmage",       "MAG", { 3, 2, 2, 0, 6, 3,  2, 4, 0, 5, 1, 0, 2, 5 }, 10 }, // Dark Breath
        { "Forest Ranger",  "RNG", { 4, 3, 5, 5, 7, 4,  0, 3, 1, 2, 2, 0, 4, 1 }, 6 }, // Azure Cross
        { "Shadow Rogue",   "ROG", { 5, 1, 0, 2, 7, 5,  1, 2, 2, 3, 1, 1, 3, 5 }, 0 }, // Benitsuki
        { "Seraph Valkyrie","VLK", { 2, 4, 6, 3, 4, 0,  7, 0, 0, 4, 4, 0, 2, 4 }, 6 }, // Azure Cross
    };
    return k;
}

static inline int FindBoneIndex(const Model& m, const char* boneName)
{
    for (int i = 0; i < m.boneCount; ++i)
    {
        if (std::string(m.bones[i].name) == boneName) return i;
    }
    return -1;
}

static inline Matrix BonePoseMatrix(const Transform& t)
{
    Matrix sc = MatrixScale(t.scale.x, t.scale.y, t.scale.z);
    Matrix rot = QuaternionToMatrix(t.rotation);
    Matrix tr = MatrixTranslate(t.translation.x, t.translation.y, t.translation.z);
    return MatrixMultiply(MatrixMultiply(sc, rot), tr);
}

static inline int ResolveCombatClip(const CreatorBuild& b)
{
    int offClip = OffhandLCatalog()[b.offhandL].preferAnimClip;
    if (offClip >= 0) return offClip;
    int wpnClip = WeaponRCatalog()[b.weaponR].preferAnimClip;
    return (wpnClip >= 0) ? wpnClip : 2;
}

static inline bool SaveBuildFile(const std::filesystem::path& path, const CreatorBuild& b)
{
    std::filesystem::create_directories(path.parent_path());
    std::ofstream f(path, std::ios::binary);
    if (!f) return false;
    f << b.body << " " << b.hair << " " << b.headAcc << " " << b.back << " "
      << b.weaponR << " " << b.offhandL << " "
      << b.hairCol << " " << b.eyeCol << " " << b.skinCol << " "
      << b.priCol << " " << b.secCol << " " << b.accCol << " "
      << b.metCol << " " << b.wpnCol << "\n";
    return true;
}

static inline bool LoadBuildFile(const std::filesystem::path& path, CreatorBuild& b)
{
    std::ifstream f(path);
    if (!f) return false;
    CreatorBuild tmp{};
    if (!(f >> tmp.body >> tmp.hair >> tmp.headAcc >> tmp.back
            >> tmp.weaponR >> tmp.offhandL
            >> tmp.hairCol >> tmp.eyeCol >> tmp.skinCol
            >> tmp.priCol >> tmp.secCol >> tmp.accCol
            >> tmp.metCol >> tmp.wpnCol))
    {
        return false;
    }
    tmp.body     = std::clamp(tmp.body, 0, static_cast<int>(BodyCatalog().size()) - 1);
    tmp.hair     = std::clamp(tmp.hair, 0, static_cast<int>(HairCatalog().size()) - 1);
    tmp.headAcc  = std::clamp(tmp.headAcc, 0, static_cast<int>(HeadAccCatalog().size()) - 1);
    tmp.back     = std::clamp(tmp.back, 0, static_cast<int>(BackCatalog().size()) - 1);
    tmp.weaponR  = std::clamp(tmp.weaponR, 0, static_cast<int>(WeaponRCatalog().size()) - 1);
    tmp.offhandL = std::clamp(tmp.offhandL, 0, static_cast<int>(OffhandLCatalog().size()) - 1);
    tmp.hairCol  = std::clamp(tmp.hairCol, 0, static_cast<int>(HairColors().size()) - 1);
    tmp.eyeCol   = std::clamp(tmp.eyeCol, 0, static_cast<int>(EyeColors().size()) - 1);
    tmp.skinCol  = std::clamp(tmp.skinCol, 0, static_cast<int>(SkinColors().size()) - 1);
    tmp.priCol   = std::clamp(tmp.priCol, 0, static_cast<int>(PrimaryColors().size()) - 1);
    tmp.secCol   = std::clamp(tmp.secCol, 0, static_cast<int>(SecondaryColors().size()) - 1);
    tmp.accCol   = std::clamp(tmp.accCol, 0, static_cast<int>(AccentColors().size()) - 1);
    tmp.metCol   = std::clamp(tmp.metCol, 0, static_cast<int>(MetalColors().size()) - 1);
    tmp.wpnCol   = std::clamp(tmp.wpnCol, 0, static_cast<int>(WeaponRareColors().size()) - 1);
    b = tmp;
    return true;
}

} // namespace char_creator
