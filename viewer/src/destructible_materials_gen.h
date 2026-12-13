// 自動生成: scripts/gen_r13_materials_header.py （編集禁止。正本は configs/destructible_materials_v1.json）
#pragma once
#include <cstdint>
namespace r13 {
struct MaterialRow { int id; int durability; int density; bool destructible; int maxCantilever; };
static const MaterialRow kMaterialRows[] = {
    {1, 25, 1400, true, 2},  // soil
    {2, 80, 2400, true, 4},  // masonry_stone
    {3, 65535, 2750, false, 255},  // bedrock
    {4, 30, 600, true, 8},  // wood_plank
    {5, 55, 700, true, 12},  // timber_frame
    {6, 20, 1600, true, 2},  // plaster
    {7, 15, 1900, true, 3},  // roof_tile
    {8, 5, 2500, true, 1},  // glass
    {9, 200, 7800, true, 24},  // iron
    {10, 6, 300, true, 6},  // cloth
};
static const int kMaterialRowCount = 10;
}  // namespace r13
