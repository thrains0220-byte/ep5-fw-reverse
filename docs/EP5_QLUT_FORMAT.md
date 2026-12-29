# `EP5QLUT` V1 固定 576 字节格式契约

2026-12-29。宿主实现见 `ep5studio/qlut.py`，命令行与预设生成见 `tools/compile_qlut.py`，确定性测试见 `tests/test_qlut.py`。本文件把调研草案 `docs/EP5_SETUP_MENU_AND_QUASILUT_RESEARCH.md` §4 的 576 字节布局落成可实现、可检出的精确字节契约；不改动 `firmware/`、`plugins/` 或任何既有工具/测试。

## 1. 固定布局（总计 576 B = `0x240`）

全部多字节整数为小端。除 magic/name 外无字符串，所有字段定长，无动态长度、无尾随字节。

| 偏移 | 长度 | 字段 | 类型 | 约束 |
|---:|---:|---|---|---|
| `0x00` | 8 | `magic` | ASCII | 必须为 `EP5QLUT1`（无 NUL） |
| `0x08` | 2 | `version` | u16 | 必须为 `1` |
| `0x0A` | 2 | `header_bytes` | u16 | 必须为 `32` |
| `0x0C` | 4 | `total_bytes` | u32 | 必须为 `576` |
| `0x10` | 1 | `slot` | u8 | `0..13`（元数据，不隐含机内已存在槽位） |
| `0x11` | 1 | `flags` | u8 | V1 必须为 `0`；bit0 语义保留为 `REQUIRES_REBOOT`，任何非零值拒收 |
| `0x12` | 1 | `matrix_format` | u8 | 必须为 `1`（Q8 3×3 signed i16 行主序） |
| `0x13` | 1 | `tone_entries` | u8 | 必须为 `0`（固定 256 点） |
| `0x14` | 4 | `sequence` | u32 | 生成序号；调用方用于拒绝旧缓冲交换 |
| `0x18` | 4 | `payload_crc32` | u32 | 标准 CRC-32（IEEE / ISO-HDLC，`zlib.crc32`）覆盖 `0x20..0x23F` 共 544 B |
| `0x1C` | 4 | `header_crc32` | u32 | 标准 CRC-32 覆盖 `0x00..0x1B` 共 28 B，不含自身 |
| `0x20` | 18 | `matrix[9]` | 9×i16 | Q8 行主序；每行和被强制要求等于 `256`；系数必须在 signed 16-bit |
| `0x32` | 14 | `name` | UTF-8 | 1..14 UTF-8 字节风格短名，右侧 NUL 填充；不接受空名、内部 NUL、填充区后再出现数据或非法 UTF-8 |
| `0x40` | 512 | `tone[256]` | 256×u16 | 每项 `0..1023`，非降序，`tone[0] == 0`，`tone[255] == 1023` |
| `0x240` | — | 结束 | — | 文件长度必须恰好 576 B；多/少 1 B 拒收 |

> 与调研草案的唯一字段落点调整：草案 §4.1 在 `0x32..0x3F` 放了 14 B `matrix_pad`（要求全 0），而规格要求二进制包含“风格短名”。本实现把这 14 B 固定用作 `name`，其余偏移、双 CRC、总长 576 B 与草案完全一致；`matrix_pad` 不再存在，`payload_crc32` 覆盖矩阵+短名+亮度表 544 B。短名是固定宽度字段，不是动态长度字段。

## 2. 校验顺序与 fail-closed

`unpack_qlut()` / `validate_qlut()` 依次检查，任一失败抛 `ValueError`，调用方必须保留上一份已验证缓冲或回退原厂 ROM：

1. 输入为 bytes 且长度恰为 576；
2. `magic == b"EP5QLUT1"`；
3. `version == 1`；
4. `header_bytes == 32`、`total_bytes == 576`；
5. `header_crc32` 与 `0x00..0x1B` 的 CRC32 一致；
6. `flags == 0`、`matrix_format == 1`、`tone_entries == 0`、`slot <= 13`；
7. `payload_crc32` 与 `0x20..0x23F` 的 CRC32 一致；
8. 矩阵 9 个 i16 合法且每行和 `256`；
9. `name` 槽：找到首个 NUL 后其余必须全 0；非空正文必须可严格 UTF-8 解码；
10. 亮度表 256 项均在 `0..1023`、非降序、首 `0` 末 `1023`。

负面用例覆盖：非 576 B 长度、错误 magic、错误 version、header/payload CRC 不匹配、非法/超长/空短名、flags/matrix_format/tone_entries/slot 非法、矩阵行和错误、亮度表非单调/越界/端点错误、`.cube` 值 NaN/Inf/越界。

## 3. 定点矩阵与 Q7 归一化规则

- 二进制矩阵是 **Q8**：9 个 signed little-endian i16，行主序，每行和 `256`；单位矩阵为 `(256,0,0, 0,256,0, 0,0,256)`。
- E-P5 消费者 `0x7e230447` 将 Q8 表与原厂 Q7 基准（行和 `128`）按 `//256`（向负无穷取整）复合后，经 `0x7e230306` 归一化为 Q7。宿主契约函数：
  - `compose_q8_q7(base_q7, table_q8) -> (composed_q7, packed_q7)`：
    `composed[3r+c] = sum(table_q8[3r+k] * base_q7[3k+c] for k in 0..2) // 256`
  - `normalize_q7(a)`（与 `tools/verify_picture_matrix.py:normalize` 逐位一致）：
    `a[1] &= ~1; a[0] = 128 - a[1] - a[2];`
    `if (a[3]+a[5]) & 1: a[3] &= ~1; a[5] &= ~1;`
    `a[4] = 128 - a[3] - a[5];`
    `a[7] &= ~1; a[8] = 128 - a[6] - a[7];`
  - 归一化后不变量（`validate_q7_invariants` 强制）：三行和均为 `128`、`a[1]` 偶数、`a[7]` 偶数、`a[3]+a[5]` 偶数。
  - `pack_q7()` 输出硬件消费者使用的 20 B：`9×i16` + 尾部 `u16 0`。

## 4. 亮度表与宿主拟合/误差模型

- `tone` 是 256 个 10-bit 点的共享亮度曲线（不是逐通道曲线）。索引 `i` 对应归一化亮度 `i/255`，输出 `tone[i]/1023`，点间线性插值。
- 宿主前向模型（`preview_qlut`）：输入归一化 sRGB → Q8 矩阵（行和 1，保灰）→ clip `[0,1]` → 取 BT.601 亮度 `y = 0.299R + 0.587G + 0.114B` → 曲线映射 `y' = curve(y)` → RGB 各加 `(y' - y)` → clip `[0,1]`。
- 拟合算法（`fit_qlut`）：
  1. 在 256 个灰轴点采样 `.cube`，对亮度做等权保序回归（pool adjacent violators），量化到 `0..1023`，强制端点 `0` / `1023`，得到单调亮度曲线；
  2. 行和约束参数化 `out_c = B + a_c*(R-B) + b_c*(G-B)`，迭代 4 次：用当前 3×3 矩阵计算曲线亮度增量并从 `.cube` 目标扣除，再做最小二乘求新矩阵；最后按最大余数法一次性量化到 Q8 并强制每行和 `256`；
  3. 误差报告包含：`rgb_rmse`（归一化）、`rgb8_rmse`（0..255 单位）、`mean_rgb8_error`、`p95_rgb8_pixel_max_error`、`max_rgb8_error`、CIE76 ΔE（sRGB→XYZ D65→Lab，`delta_e_mean` / `delta_e_p95` / `delta_e_max`）、灰轴误差（`gray_axis_rgb_rmse`、`gray_axis_mean_rgb8_error`、`gray_axis_max_rgb8_error`、`gray_axis_check_ok` 即最大 RGB8 误差 ≤2）、源网格最大误差、矩阵 Q8/Q7 列表与双 CRC。验证采样为固定种子 `PCG64(20261208)` 的 65536 个均匀 sRGB 点；`hardware_verified` 恒为 `false`（ISP 顺序与真机直出未证）。

## 5. CLI 与入门预设

```sh
python -X utf8 tools/compile_qlut.py compile input.cube --out out.qlut \
    [--name WARM] [--slot N] [--sequence N] [--report report.json]
python -X utf8 tools/compile_qlut.py validate out.qlut
python -X utf8 tools/compile_qlut.py presets --output-dir <dir>
```

`compile` 与 `validate` 均向 stdout 输出 JSON 报告；`compile` 写入后回读解包校验。`presets` 在目标目录生成三组 576 B 文件及 `manifest.json`（含每组的短名、slot、sequence、双 CRC/文件 CRC/SHA-256、矩阵 Q8/Q7、拟合误差报告及两两差异摘要）+ 对应 `.cube` 源文本：

| id | role | 短名 | 说明 |
|---|---|---|---|
| `STOCK` | `OFF` | `STOCK` | 恒等基线（Q8 单位矩阵 + 恒等亮度曲线），用于热换回原厂观感对照 |
| `WARM` | `WARM` | `WARM` | 暖负片：保灰暖色混色矩阵 + 中调轻抬亮度曲线 |
| `SILVER` | `SILVER` | `SILVER` | 高反差黑白：橙滤镜权重去色 + 高反差 S 曲线 |

三组均通过 `unpack_qlut` 严格校验且二进制/矩阵/曲线两两可区分。产物为纯数据，不涉及相机操作、刷机或固件修改。
