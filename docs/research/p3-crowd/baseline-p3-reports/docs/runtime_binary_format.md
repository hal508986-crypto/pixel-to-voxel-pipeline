# 独自ランタイムバイナリ形式（`vxbin_v1.0`）仕様

## 1. 設計意図
ゲーム実行時に Python 依存の `.npz` や大規模 JSON を直接パースする負荷と不整合を排除するため、リトルエンディアン・固定ヘッダ・CRC32 検証付きの独自コンテナ `vxbin_v1.0` を策定した。

## 2. 共通 16 バイトコンテナヘッダ
| オフセット | 型 | 内容 |
|---:|---|---|
| `0..3` | `char[4]` | Magic (`VXBS`: Base, `VXPT`: Part, `VXSK`: Skeleton, `VXAN`: Animation) |
| `4..5` | `uint16` | Format Version (`1`) |
| `6..7` | `uint16` | Flags (`0`) |
| `8..11` | `uint32` | Payload byte length |
| `12..15` | `uint32` | IEEE 802.3 CRC32 (payload 全体) |

## 3. 各ファイルの実測サイズ（`outputs/bin/`）
- `voxel_base3h_ref.vxbase`: `630,968` bytes（`63,088` ボクセル）
- `voxel_base3h_ref.vxskel`: `2,284` bytes（16 ボーン、親関係・ピボット・Rest 変換）
- `voxel_base3h_ref.vxanim`: `38,884` bytes（4 クリップ：`Idle`, `Walk`, `Dash`, `Jump`）
- `parts/*.vxpart`（24 パーツ合計）: `4,528.5 KB`（全 9 フィールド欠損なし）

## 4. 破損耐性テスト（`test_p3_runtime.cpp`）
`parse_vx_container()` において、(1) Magic 改竄、(2) 未対応 Version (`99`)、(3) ペイロード末尾 1 バイト反転による CRC32 不一致の 3 ケースすべてが例外送出で確実に拒否されることを自動テストで検証済み。
