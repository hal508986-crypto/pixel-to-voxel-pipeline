# P3 Release (-O3) Benchmark Summary

## 1. LOD0 / LOD1 / LOD2 Study (6 Presets Average)
| LOD | Strategy | Avg Verts | Avg Tris | Tri Ratio vs LOD0 | Avg Mesh ms | Avg GPU KB | Min Y (m) |
|---:|---|---:|---:|---:|---:|---:|---|
| LOD0 | `LOD0_Ref` | 20203.3 | 10101.7 | 1.000 | 11.289 | 828.65 | 0.0000..0.0000 |
| LOD1 | `SimpleCoarsen` | 8684.0 | 4342.0 | 0.430 | 4.639 | 356.18 | 0.0000..0.0000 |
| LOD1 | `MajorityMaterial` | 8788.7 | 4394.3 | 0.435 | 6.988 | 360.47 | 0.0000..0.0000 |
| LOD1 | `SilhouettePriority` | 8581.3 | 4290.7 | 0.425 | 6.957 | 351.97 | 0.0000..0.0000 |
| LOD1 | `BoneBoundaryPreserving` | 8581.3 | 4290.7 | 0.425 | 7.096 | 351.97 | 0.0000..0.0000 |
| LOD1 | `FeaturePreserving` | 8649.3 | 4324.7 | 0.428 | 6.875 | 354.76 | 0.0000..0.0000 |
| LOD2 | `SimpleCoarsen` | 3267.3 | 1633.7 | 0.162 | 2.085 | 134.01 | 0.0000..0.0000 |
| LOD2 | `MajorityMaterial` | 3344.0 | 1672.0 | 0.166 | 2.330 | 137.16 | 0.0000..0.0000 |
| LOD2 | `SilhouettePriority` | 3436.0 | 1718.0 | 0.170 | 2.388 | 140.93 | 0.0000..0.0000 |
| LOD2 | `BoneBoundaryPreserving` | 3436.0 | 1718.0 | 0.170 | 2.369 | 140.93 | 0.0000..0.0000 |
| LOD2 | `FeaturePreserving` | 3566.7 | 1783.3 | 0.176 | 2.548 | 146.29 | 0.0000..0.0000 |

## 2. Crowd Scaling Highlights (100 / 500 / 1000 NPCs)
| N | Case | Layout | RenderPath | Unique Meshes | Cache Hit | Build ms | Mesh GPU KB | Pal GPU KB | Draw Calls | Drawn Tris | CPU Mean ms | CPU P95 ms | CPU P99 ms |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | CaseA_Identical | Dense | R0_Baseline | 100 | 99.0% | 43.1 | 87182.8 | 500.0 | 1500 | 1062800 | 0.1241 | 0.1282 | 0.1401 |
| 100 | CaseA_Identical | Dense | R1_Shared | 1 | 99.0% | 27.2 | 871.8 | 500.0 | 1500 | 1062800 | 0.1216 | 0.1252 | 0.1258 |
| 100 | CaseA_Identical | Dense | R2_Batched | 1 | 99.0% | 27.3 | 871.8 | 104.0 | 100 | 1062800 | 0.1240 | 0.1398 | 0.1875 |
| 100 | CaseA_Identical | Dense | R3_Instanced | 1 | 99.0% | 27.1 | 871.8 | 104.0 | 1 | 1062800 | 0.1240 | 0.1284 | 0.1289 |
| 100 | CaseA_Identical | Dispersed | R4_HybridLOD | 3 | 99.0% | 68.5 | 1363.0 | 104.0 | 2 | 232160 | 0.0062 | 0.0089 | 0.0090 |
| 500 | CaseA_Identical | Dense | R0_Baseline | 500 | 99.8% | 105.1 | 435914.1 | 2500.0 | 7500 | 5314000 | 0.6222 | 0.6429 | 0.6443 |
| 500 | CaseA_Identical | Dense | R1_Shared | 1 | 99.8% | 29.0 | 871.8 | 2500.0 | 7500 | 5314000 | 0.6182 | 0.6608 | 0.7028 |
| 500 | CaseA_Identical | Dense | R2_Batched | 1 | 99.8% | 29.1 | 871.8 | 504.0 | 500 | 5314000 | 0.6214 | 0.6427 | 0.6437 |
| 500 | CaseA_Identical | Dense | R3_Instanced | 1 | 99.8% | 28.9 | 871.8 | 504.0 | 1 | 5314000 | 0.6240 | 0.6453 | 0.6637 |
| 500 | CaseA_Identical | Dispersed | R4_HybridLOD | 3 | 99.8% | 73.0 | 1363.0 | 504.0 | 2 | 690492 | 0.0329 | 0.0517 | 0.0685 |
| 1000 | CaseA_Identical | Dense | R0_Baseline | 1000 | 99.9% | 182.3 | 871828.1 | 5000.0 | 15000 | 10628000 | 1.2490 | 1.3911 | 1.5348 |
| 1000 | CaseA_Identical | Dense | R1_Shared | 1 | 99.9% | 31.4 | 871.8 | 5000.0 | 15000 | 10628000 | 1.2399 | 1.2924 | 1.3424 |
| 1000 | CaseA_Identical | Dense | R2_Batched | 1 | 99.9% | 30.9 | 871.8 | 1004.0 | 1000 | 10628000 | 1.2369 | 1.2835 | 1.2841 |
| 1000 | CaseA_Identical | Dense | R3_Instanced | 1 | 99.9% | 30.9 | 871.8 | 1004.0 | 1 | 10628000 | 1.2383 | 1.3154 | 1.3406 |
| 1000 | CaseA_Identical | Dispersed | R4_HybridLOD | 3 | 99.9% | 79.5 | 1363.0 | 1004.0 | 2 | 851936 | 0.0597 | 0.0711 | 0.0717 |
| 100 | CaseB_SameShapeDiffColor | Dense | R0_Baseline | 100 | 99.0% | 42.3 | 87182.8 | 500.0 | 1500 | 1062800 | 0.1290 | 0.1784 | 0.1942 |
| 100 | CaseB_SameShapeDiffColor | Dense | R1_Shared | 1 | 99.0% | 27.6 | 871.8 | 500.0 | 1500 | 1062800 | 0.1209 | 0.1253 | 0.1254 |
| 100 | CaseB_SameShapeDiffColor | Dense | R2_Batched | 1 | 99.0% | 27.7 | 871.8 | 104.0 | 100 | 1062800 | 0.1243 | 0.1269 | 0.1646 |
| 100 | CaseB_SameShapeDiffColor | Dense | R3_Instanced | 1 | 99.0% | 27.5 | 871.8 | 104.0 | 1 | 1062800 | 0.1224 | 0.1262 | 0.1326 |
| 100 | CaseB_SameShapeDiffColor | Dispersed | R4_HybridLOD | 3 | 99.0% | 69.5 | 1363.0 | 104.0 | 2 | 232160 | 0.0060 | 0.0086 | 0.0088 |
| 500 | CaseB_SameShapeDiffColor | Dense | R0_Baseline | 500 | 99.8% | 103.4 | 435914.1 | 2500.0 | 7500 | 5314000 | 0.6148 | 0.6548 | 0.6659 |
| 500 | CaseB_SameShapeDiffColor | Dense | R1_Shared | 1 | 99.8% | 30.0 | 871.8 | 2500.0 | 7500 | 5314000 | 0.6455 | 0.8300 | 0.9304 |
| 500 | CaseB_SameShapeDiffColor | Dense | R2_Batched | 1 | 99.8% | 29.3 | 871.8 | 504.0 | 500 | 5314000 | 0.6272 | 0.6698 | 0.6840 |
| 500 | CaseB_SameShapeDiffColor | Dense | R3_Instanced | 1 | 99.8% | 29.3 | 871.8 | 504.0 | 1 | 5314000 | 0.6336 | 0.6521 | 0.8167 |
| 500 | CaseB_SameShapeDiffColor | Dispersed | R4_HybridLOD | 3 | 99.8% | 74.7 | 1363.0 | 504.0 | 2 | 690492 | 0.0314 | 0.0464 | 0.0596 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R0_Baseline | 1000 | 99.9% | 183.6 | 871828.1 | 5000.0 | 15000 | 10628000 | 1.2750 | 1.3155 | 1.5893 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R1_Shared | 1 | 99.9% | 31.1 | 871.8 | 5000.0 | 15000 | 10628000 | 1.2504 | 1.2976 | 1.3054 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R2_Batched | 1 | 99.9% | 31.2 | 871.8 | 1004.0 | 1000 | 10628000 | 1.2437 | 1.2947 | 1.3155 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R3_Instanced | 1 | 99.9% | 31.9 | 871.8 | 1004.0 | 1 | 10628000 | 1.2587 | 1.4260 | 1.5024 |
| 1000 | CaseB_SameShapeDiffColor | Dispersed | R4_HybridLOD | 3 | 99.9% | 77.5 | 1363.0 | 1004.0 | 2 | 851936 | 0.0605 | 0.0716 | 0.0749 |
| 100 | CaseC_DiverseTown | Dense | R0_Baseline | 100 | 1.0% | 2651.9 | 82751.0 | 500.0 | 1500 | 1008774 | 0.1263 | 0.1641 | 0.1645 |
| 100 | CaseC_DiverseTown | Dense | R1_Shared | 99 | 1.0% | 2658.8 | 81961.9 | 500.0 | 1500 | 1008774 | 0.1354 | 0.2121 | 0.2200 |
| 100 | CaseC_DiverseTown | Dense | R2_Batched | 99 | 1.0% | 2629.6 | 81961.9 | 104.0 | 100 | 1008774 | 0.1233 | 0.1365 | 0.1514 |
| 100 | CaseC_DiverseTown | Dense | R3_Instanced | 99 | 1.0% | 2635.4 | 81961.9 | 104.0 | 99 | 1008774 | 0.1301 | 0.1339 | 0.1714 |
| 100 | CaseC_DiverseTown | Dispersed | R4_HybridLOD | 297 | 1.0% | 6722.4 | 130957.6 | 104.0 | 95 | 234426 | 0.0103 | 0.0137 | 0.0139 |
| 500 | CaseC_DiverseTown | Dense | R0_Baseline | 500 | 17.2% | 11465.5 | 415906.3 | 2500.0 | 7500 | 5070096 | 0.6351 | 0.6657 | 0.7216 |
| 500 | CaseC_DiverseTown | Dense | R1_Shared | 414 | 17.2% | 11165.5 | 345120.2 | 2500.0 | 7500 | 5070096 | 0.6215 | 0.6521 | 0.7319 |
| 500 | CaseC_DiverseTown | Dense | R2_Batched | 414 | 17.2% | 11170.5 | 345120.2 | 504.0 | 500 | 5070096 | 0.6202 | 0.6818 | 0.7195 |
| 500 | CaseC_DiverseTown | Dense | R3_Instanced | 414 | 17.2% | 11166.8 | 345120.2 | 504.0 | 414 | 5070096 | 0.6609 | 0.6920 | 0.6993 |
| 500 | CaseC_DiverseTown | Dispersed | R4_HybridLOD | 1242 | 17.2% | 28320.0 | 551097.4 | 504.0 | 267 | 700468 | 0.0458 | 0.0546 | 0.0929 |
| 1000 | CaseC_DiverseTown | Dense | R0_Baseline | 1000 | 28.2% | 19788.0 | 832187.5 | 5000.0 | 15000 | 10144762 | 1.2795 | 1.4629 | 1.9346 |
| 1000 | CaseC_DiverseTown | Dense | R1_Shared | 718 | 28.2% | 19646.9 | 599998.5 | 5000.0 | 15000 | 10144762 | 1.2640 | 1.4151 | 1.5463 |
| 1000 | CaseC_DiverseTown | Dense | R2_Batched | 718 | 28.2% | 19729.5 | 599998.5 | 1004.0 | 1000 | 10144762 | 1.2589 | 1.3696 | 1.6382 |
| 1000 | CaseC_DiverseTown | Dense | R3_Instanced | 718 | 28.2% | 19594.6 | 599998.5 | 1004.0 | 718 | 10144762 | 1.2994 | 1.3826 | 1.4155 |
| 1000 | CaseC_DiverseTown | Dispersed | R4_HybridLOD | 2048 | 28.1% | 49837.3 | 910495.7 | 1004.0 | 336 | 865916 | 0.0769 | 0.0893 | 0.0896 |

## 3. Animation Optimization A/B Study (CaseC Dispersed)
| N | AnimMode | Visible | AnimEval | Anim Mean ms | Total CPU Mean ms | CPU P95 ms | CPU P99 ms |
|---:|---|---:|---:|---:|---:|---:|---:|
| 100 | EveryFrame_FK | 100 | 100 | 0.1248 | 0.1295 | 0.1347 | 0.1410 |
| 100 | DistanceThrottled_FK | 100 | 0 | 0.0287 | 0.0330 | 0.1238 | 0.1277 |
| 100 | ScreenSizeThrottled_FK | 100 | 11 | 0.0426 | 0.0471 | 0.1011 | 0.1014 |
| 100 | PoseCached_O1 | 100 | 100 | 0.0106 | 0.0150 | 0.0150 | 0.0373 |
| 100 | Hybrid_CullThrottlePose | 97 | 9 | 0.0063 | 0.0106 | 0.0126 | 0.0128 |
| 500 | EveryFrame_FK | 500 | 500 | 0.6687 | 0.6953 | 0.9657 | 0.9973 |
| 500 | DistanceThrottled_FK | 500 | 2 | 0.1237 | 0.1492 | 0.6279 | 0.6412 |
| 500 | ScreenSizeThrottled_FK | 500 | 39 | 0.1772 | 0.2029 | 0.5725 | 0.5748 |
| 500 | PoseCached_O1 | 500 | 500 | 0.0476 | 0.0726 | 0.0736 | 0.0832 |
| 500 | Hybrid_CullThrottlePose | 288 | 25 | 0.0198 | 0.0446 | 0.0503 | 0.0508 |
| 1000 | EveryFrame_FK | 1000 | 1000 | 1.2835 | 1.3352 | 1.5364 | 2.0387 |
| 1000 | DistanceThrottled_FK | 1000 | 2 | 0.2186 | 0.2707 | 1.2392 | 1.3208 |
| 1000 | ScreenSizeThrottled_FK | 1000 | 36 | 0.2896 | 0.3413 | 1.1902 | 1.2298 |
| 1000 | PoseCached_O1 | 1000 | 1000 | 0.0982 | 0.1506 | 0.1851 | 0.2249 |
| 1000 | Hybrid_CullThrottlePose | 377 | 27 | 0.0270 | 0.0772 | 0.0847 | 0.0852 |

## 4. CPU Software Rasterizer Verification (NOT Hardware GPU FPS)
| N | Resolution | SW Raster ms | SW FPS Equiv | Note |
|---:|---|---:|---:|---|
| 10 | 640x360 | 13.43 | 74.45 | CPU_software_rasterizer_NOT_GPU |
| 50 | 640x360 | 52.38 | 19.09 | CPU_software_rasterizer_NOT_GPU |
| 100 | 640x360 | 98.15 | 10.19 | CPU_software_rasterizer_NOT_GPU |
