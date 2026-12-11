# P3 Release (-O3) Benchmark Summary

## 1. LOD0 / LOD1 / LOD2 Study (6 Presets Average)
| LOD | Strategy | Avg Verts | Avg Tris | Tri Ratio vs LOD0 | Avg Mesh ms | Avg GPU KB | Min Y (m) |
|---:|---|---:|---:|---:|---:|---:|---|
| LOD0 | `LOD0_Ref` | 20203.3 | 10101.7 | 1.000 | 22.928 | 1085.14 | 0.0000..0.0000 |
| LOD1 | `SimpleCoarsen` | 8684.0 | 4342.0 | 0.430 | 7.013 | 466.43 | 0.0000..0.0000 |
| LOD1 | `MajorityMaterial` | 8788.7 | 4394.3 | 0.435 | 11.177 | 472.05 | 0.0000..0.0000 |
| LOD1 | `SilhouettePriority` | 8581.3 | 4290.7 | 0.425 | 11.088 | 460.91 | 0.0000..0.0000 |
| LOD1 | `BoneBoundaryPreserving` | 8581.3 | 4290.7 | 0.425 | 10.478 | 460.91 | 0.0000..0.0000 |
| LOD1 | `FeaturePreserving` | 8649.3 | 4324.7 | 0.428 | 10.212 | 464.56 | 0.0000..0.0000 |
| LOD2 | `SimpleCoarsen` | 3267.3 | 1633.7 | 0.162 | 2.558 | 175.49 | 0.0000..0.0000 |
| LOD2 | `MajorityMaterial` | 3344.0 | 1672.0 | 0.166 | 3.357 | 179.61 | 0.0000..0.0000 |
| LOD2 | `SilhouettePriority` | 3436.0 | 1718.0 | 0.170 | 3.296 | 184.55 | 0.0000..0.0000 |
| LOD2 | `BoneBoundaryPreserving` | 3436.0 | 1718.0 | 0.170 | 3.069 | 184.55 | 0.0000..0.0000 |
| LOD2 | `FeaturePreserving` | 3566.7 | 1783.3 | 0.176 | 3.754 | 191.57 | 0.0000..0.0000 |

## 2. Crowd Scaling Highlights (100 / 500 / 1000 NPCs)
| N | Case | Layout | RenderPath | Unique Meshes | Cache Hit | Build ms | Mesh GPU KB | Pal GPU KB | Draw Calls | Drawn Tris | CPU Mean ms | CPU P95 ms | CPU P99 ms |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | CaseA_Identical | Dense | R0_Baseline | 100 | 99.0% | 115.5 | 114168.0 | 500.0 | 1500 | 1062800 | 0.1312 | 0.0911 | 2.0743 |
| 100 | CaseA_Identical | Dense | R1_Shared | 1 | 99.0% | 75.3 | 1141.7 | 500.0 | 1500 | 1062800 | 0.1133 | 0.0879 | 1.0809 |
| 100 | CaseA_Identical | Dense | R2_Batched | 1 | 99.0% | 67.9 | 1141.7 | 104.0 | 100 | 1062800 | 0.1327 | 0.0882 | 2.0661 |
| 100 | CaseA_Identical | Dense | R3_Instanced | 1 | 99.0% | 64.7 | 1141.7 | 104.0 | 1 | 1062800 | 0.1304 | 0.0882 | 2.0698 |
| 100 | CaseA_Identical | Dispersed | R4_HybridLOD | 3 | 99.0% | 167.6 | 1784.9 | 104.0 | 2 | 232160 | 0.0033 | 0.0050 | 0.0052 |
| 500 | CaseA_Identical | Dense | R0_Baseline | 500 | 99.8% | 850.2 | 570839.8 | 2500.0 | 7500 | 5314000 | 0.6845 | 2.4395 | 2.5790 |
| 500 | CaseA_Identical | Dense | R1_Shared | 1 | 99.8% | 56.7 | 1141.7 | 2500.0 | 7500 | 5314000 | 0.6205 | 2.3353 | 2.4007 |
| 500 | CaseA_Identical | Dense | R2_Batched | 1 | 99.8% | 66.3 | 1141.7 | 504.0 | 500 | 5314000 | 0.3145 | 0.3764 | 0.3859 |
| 500 | CaseA_Identical | Dense | R3_Instanced | 1 | 99.8% | 32.6 | 1141.7 | 504.0 | 1 | 5314000 | 0.3138 | 0.3706 | 0.3891 |
| 500 | CaseA_Identical | Dispersed | R4_HybridLOD | 3 | 99.8% | 80.2 | 1784.9 | 504.0 | 2 | 690492 | 0.0519 | 0.0285 | 0.0321 |
| 1000 | CaseA_Identical | Dense | R0_Baseline | 1000 | 99.9% | 2597.0 | 1141679.7 | 5000.0 | 15000 | 10628000 | 1.1973 | 2.6808 | 2.7466 |
| 1000 | CaseA_Identical | Dense | R1_Shared | 1 | 99.9% | 70.4 | 1141.7 | 5000.0 | 15000 | 10628000 | 1.1415 | 2.6059 | 2.6169 |
| 1000 | CaseA_Identical | Dense | R2_Batched | 1 | 99.9% | 90.5 | 1141.7 | 1004.0 | 1000 | 10628000 | 1.1870 | 2.6215 | 2.6574 |
| 1000 | CaseA_Identical | Dense | R3_Instanced | 1 | 99.9% | 51.4 | 1141.7 | 1004.0 | 1 | 10628000 | 0.5574 | 0.6096 | 0.6220 |
| 1000 | CaseA_Identical | Dispersed | R4_HybridLOD | 3 | 99.9% | 122.8 | 1784.9 | 1004.0 | 2 | 851936 | 0.0690 | 0.0455 | 0.0927 |
| 100 | CaseB_SameShapeDiffColor | Dense | R0_Baseline | 100 | 99.0% | 131.3 | 114168.0 | 500.0 | 1500 | 1062800 | 0.0549 | 0.0630 | 0.0647 |
| 100 | CaseB_SameShapeDiffColor | Dense | R1_Shared | 1 | 99.0% | 36.5 | 1141.7 | 500.0 | 1500 | 1062800 | 0.0548 | 0.0602 | 0.0633 |
| 100 | CaseB_SameShapeDiffColor | Dense | R2_Batched | 1 | 99.0% | 30.9 | 1141.7 | 104.0 | 100 | 1062800 | 0.0549 | 0.0630 | 0.0705 |
| 100 | CaseB_SameShapeDiffColor | Dense | R3_Instanced | 1 | 99.0% | 56.5 | 1141.7 | 104.0 | 1 | 1062800 | 0.1231 | 0.0653 | 2.0692 |
| 100 | CaseB_SameShapeDiffColor | Dispersed | R4_HybridLOD | 3 | 99.0% | 117.5 | 1784.9 | 104.0 | 2 | 232160 | 0.0033 | 0.0050 | 0.0051 |
| 500 | CaseB_SameShapeDiffColor | Dense | R0_Baseline | 500 | 99.8% | 429.2 | 570839.8 | 2500.0 | 7500 | 5314000 | 0.6454 | 2.3148 | 3.4727 |
| 500 | CaseB_SameShapeDiffColor | Dense | R1_Shared | 1 | 99.8% | 51.1 | 1141.7 | 2500.0 | 7500 | 5314000 | 0.2791 | 0.3083 | 0.3306 |
| 500 | CaseB_SameShapeDiffColor | Dense | R2_Batched | 1 | 99.8% | 46.5 | 1141.7 | 504.0 | 500 | 5314000 | 0.3737 | 0.5232 | 2.3352 |
| 500 | CaseB_SameShapeDiffColor | Dense | R3_Instanced | 1 | 99.8% | 37.4 | 1141.7 | 504.0 | 1 | 5314000 | 0.3945 | 0.7342 | 1.4853 |
| 500 | CaseB_SameShapeDiffColor | Dispersed | R4_HybridLOD | 3 | 99.8% | 112.3 | 1784.9 | 504.0 | 2 | 690492 | 0.0164 | 0.0218 | 0.0248 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R0_Baseline | 1000 | 99.9% | 1612.8 | 1141679.7 | 5000.0 | 15000 | 10628000 | 0.7721 | 2.3460 | 2.3778 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R1_Shared | 1 | 99.9% | 40.8 | 1141.7 | 5000.0 | 15000 | 10628000 | 0.5881 | 0.6690 | 0.8699 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R2_Batched | 1 | 99.9% | 43.0 | 1141.7 | 1004.0 | 1000 | 10628000 | 0.5819 | 0.6304 | 0.8637 |
| 1000 | CaseB_SameShapeDiffColor | Dense | R3_Instanced | 1 | 99.9% | 40.3 | 1141.7 | 1004.0 | 1 | 10628000 | 1.2666 | 2.7030 | 3.5147 |
| 1000 | CaseB_SameShapeDiffColor | Dispersed | R4_HybridLOD | 3 | 99.9% | 144.1 | 1784.9 | 1004.0 | 2 | 851936 | 0.0509 | 0.0522 | 0.1127 |
| 100 | CaseC_DiverseTown | Dense | R0_Baseline | 100 | 1.0% | 5218.0 | 108364.4 | 500.0 | 1500 | 1008774 | 0.0563 | 0.0633 | 0.0666 |
| 100 | CaseC_DiverseTown | Dense | R1_Shared | 99 | 1.0% | 4185.0 | 107331.0 | 500.0 | 1500 | 1008774 | 0.0546 | 0.0625 | 0.0643 |
| 100 | CaseC_DiverseTown | Dense | R2_Batched | 99 | 1.0% | 4210.5 | 107331.0 | 104.0 | 100 | 1008774 | 0.1230 | 0.0655 | 2.0611 |
| 100 | CaseC_DiverseTown | Dense | R3_Instanced | 99 | 1.0% | 4013.4 | 107331.0 | 104.0 | 99 | 1008774 | 0.1292 | 0.0726 | 2.0751 |
| 100 | CaseC_DiverseTown | Dispersed | R4_HybridLOD | 297 | 1.0% | 9790.7 | 171492.1 | 104.0 | 95 | 234426 | 0.0049 | 0.0068 | 0.0078 |
| 500 | CaseC_DiverseTown | Dense | R0_Baseline | 500 | 17.2% | 21701.2 | 544639.2 | 2500.0 | 7500 | 5070096 | 0.5593 | 2.3283 | 2.3747 |
| 500 | CaseC_DiverseTown | Dense | R1_Shared | 414 | 17.2% | 17219.3 | 451943.2 | 2500.0 | 7500 | 5070096 | 0.6196 | 2.3256 | 2.4166 |
| 500 | CaseC_DiverseTown | Dense | R2_Batched | 414 | 17.2% | 15886.3 | 451943.2 | 504.0 | 500 | 5070096 | 0.2714 | 0.3015 | 0.3077 |
| 500 | CaseC_DiverseTown | Dense | R3_Instanced | 414 | 17.2% | 16717.3 | 451943.2 | 504.0 | 414 | 5070096 | 0.3061 | 0.3385 | 0.3399 |
| 500 | CaseC_DiverseTown | Dispersed | R4_HybridLOD | 1242 | 17.2% | 36740.4 | 721675.2 | 504.0 | 267 | 700468 | 0.0966 | 0.0640 | 0.0924 |
| 1000 | CaseC_DiverseTown | Dense | R0_Baseline | 1000 | 28.2% | 34295.7 | 1089769.4 | 5000.0 | 15000 | 10144762 | 0.5745 | 0.6287 | 0.6388 |
| 1000 | CaseC_DiverseTown | Dense | R1_Shared | 718 | 28.2% | 29824.2 | 785712.4 | 5000.0 | 15000 | 10144762 | 0.5589 | 0.6155 | 0.7867 |
| 1000 | CaseC_DiverseTown | Dense | R2_Batched | 718 | 28.2% | 28459.9 | 785712.4 | 1004.0 | 1000 | 10144762 | 0.5783 | 0.6541 | 0.9147 |
| 1000 | CaseC_DiverseTown | Dense | R3_Instanced | 718 | 28.2% | 27694.0 | 785712.4 | 1004.0 | 718 | 10144762 | 0.6095 | 0.6595 | 0.6642 |
| 1000 | CaseC_DiverseTown | Dispersed | R4_HybridLOD | 2048 | 28.2% | 61954.0 | 1192636.3 | 1004.0 | 336 | 865916 | 0.0478 | 0.0577 | 0.0613 |

## 3. Animation Optimization A/B Study (CaseC Dispersed)
| N | AnimMode | Visible | AnimEval | Anim Mean ms | Total CPU Mean ms | CPU P95 ms | CPU P99 ms |
|---:|---|---:|---:|---:|---:|---:|---:|
| 100 | EveryFrame_FK | 100 | 100 | 0.1117 | 0.1141 | 0.0777 | 0.1721 |
| 100 | DistanceThrottled_FK | 100 | 0 | 0.0466 | 0.0490 | 0.0605 | 0.0655 |
| 100 | ScreenSizeThrottled_FK | 100 | 11 | 0.0198 | 0.0220 | 0.0483 | 0.0521 |
| 100 | PoseCached_O1 | 100 | 100 | 0.0071 | 0.0093 | 0.0067 | 0.0079 |
| 100 | Hybrid_CullThrottlePose | 97 | 9 | 0.0024 | 0.0048 | 0.0062 | 0.0072 |
| 500 | EveryFrame_FK | 500 | 500 | 0.6021 | 0.6667 | 2.3387 | 2.3464 |
| 500 | DistanceThrottled_FK | 500 | 2 | 0.1271 | 0.1405 | 0.3041 | 1.9921 |
| 500 | ScreenSizeThrottled_FK | 500 | 39 | 0.1870 | 0.2003 | 0.2903 | 2.1123 |
| 500 | PoseCached_O1 | 500 | 500 | 0.0859 | 0.0991 | 0.0624 | 1.5036 |
| 500 | Hybrid_CullThrottlePose | 288 | 25 | 0.0115 | 0.0580 | 0.0354 | 0.0405 |
| 1000 | EveryFrame_FK | 1000 | 1000 | 0.7132 | 0.7504 | 1.3740 | 2.7499 |
| 1000 | DistanceThrottled_FK | 1000 | 2 | 0.1153 | 0.1545 | 0.5964 | 0.6199 |
| 1000 | ScreenSizeThrottled_FK | 1000 | 36 | 0.1502 | 0.1831 | 0.5900 | 0.5994 |
| 1000 | PoseCached_O1 | 1000 | 1000 | 0.2999 | 0.3605 | 1.8005 | 4.7841 |
| 1000 | Hybrid_CullThrottlePose | 377 | 27 | 0.0709 | 0.1352 | 0.0615 | 2.1629 |

## 4. CPU Software Rasterizer Verification (NOT Hardware GPU FPS)
| N | Resolution | SW Raster ms | SW FPS Equiv | Note |
|---:|---|---:|---:|---|
| 10 | 640x360 | 35.63 | 28.06 | CPU_software_rasterizer_NOT_GPU |
| 50 | 640x360 | 120.50 | 8.30 | CPU_software_rasterizer_NOT_GPU |
| 100 | 640x360 | 236.32 | 4.23 | CPU_software_rasterizer_NOT_GPU |
