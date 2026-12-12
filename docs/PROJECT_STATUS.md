# 项目现状总表（E-P5 固件逆向）

> 更新：2026-10-24（第二十三轮：**官方通道 B/D 穷尽关闭** / **mask ROM 判定为出厂烧录** / **dump 流水线一条命令**）
> 第二十二轮：**mask ROM 依赖清单 R1–R12** / **E-P5 无镜头 ID 白名单（8 路径穷尽排查）** / AF 上限效果可复现脚本
> 第二十一轮：**社区补丁「模式 A」完整语义解码** / **E-P5 等价实现定位** / **可执行补丁配方** / MN10300 编码表
> 第十七轮：松下 AF 修复官方矩阵 / **地面真值差分对** / **镜头 ID 链证伪** / OMSRV 接口现状
> 第十六轮：容器两层结构 / 每块构建时间戳 / 六比特层不变性 / E-M10 II 新差分对
> 仓库：[thrains0220-byte/ep5-fw-reverse](https://github.com/thrains0220-byte/ep5-fw-reverse)（公开）
> 主报告：[`report/逆向分析报告_E-P5_Ver1.8.md`](../report/逆向分析报告_E-P5_Ver1.8.md)
> 方法论：[`RE_METHOD_PLAYBOOK.md`](RE_METHOD_PLAYBOOK.md)

---

## 1. 项目目标

| # | 目标 | 状态 | 备注 |
|---|---|---|---|
| A | 破解 E-P5 1.8 固件容器格式 | ✅ **完成** | 100% 破解，往返逐字节一致 |
| B | 定位 2018-12-18 松下镜头 AF 修复的补丁字节 | ⚠️ **落点再收窄（第十七轮）** | 修复**不在**镜头 ID 结构；**第十七轮新增地面真值**：E-PM2 v1.5→v1.6、E-M5 v2.2→v2.3 是**已确认含修复**的差分对 →（a）非代码分区**逐字节完全相同**；（b）**镜头 ID 比较链修复前后完全一致** ⇒ 上一轮"补丁=0xC0F1/0xC0E1"**被证伪**；（c）全固件唯一签名 = `fcs_lens_mfts_move_lens_ofset_target` 被移除 ⇒ 落点在 **`fcs_lens_mfts` 镜头 AF 驱动模块**内 |
| C | 定位艺术（创意）滤镜实现 | ✅ **实现位置与数据流已破解** | 完整地址地图见 `evidence/art_filter/art_filter_address_map.md`；ID 空间与菜单映射见 `art_filter_menu_and_ids.md` |
| D | 定位"解锁录像艺术滤镜"的落点 | ✅ **代码层 3 处 + 资源层 1 处已定位；第十九轮补：跨机型证明 **10 项录像菜单原厂做过**（E-M1 II/E-M1 III/E-M5 III/E-M10 III），故 E-P5 的 4 项是机型配置 | ✅ **代码层 3 处 + 资源层 1 处已定位** | 位掩码 `0x602AEB94` / 分支判定 / 各效果类型白名单；**资源层：录像菜单只有 4 项 vs 照片 10 项** |
| E | 做出"新增创意滤镜"的固件补丁 | ❌ **第十八轮判定：`.BIN` 层面不可行** | 第十八轮普查：算法/参数/**曲线**/菜单项**四样全在机身 mask ROM**，且 E-P5 四个块里无任何曲线表；可行极限 = 改「用哪一组 ROM 参数」的 1 个立即数。见 `evidence/art_filter/art_filter_data_whereabouts.md` |
| F | 实机刷写验证 | ⚠️ **部分完成（2026-12-13 核对更正）**：卡刷通路与 **AF 步数上限补丁已由机主实机刷入并通过**（相机启动、拍照正常，成品 SHA-256 `209379198f…daf2f`，见 `PROJECT_CLOSURE.md` §2）；**ART 艺术滤镜补丁（D1/D2/E1）仍未上机** | 原写“未做 / 无 E-P5 实机”，与第 24 轮实机记录冲突；现按证据区分：卡刷通路 + AF 补丁 = 已实机验证，ART 补丁 = 未实机验证 |
| **I** | **解码社区改机补丁的真实作用（第二十一轮）** | ✅ **两处改动全部逐指令解码** | 社区补丁「模式 A」= **解除 AF 驱动步数上限**（`0x6CC`/`0x1C20` → `0x70000010`）+ **解除镜头 ID 白名单校验**（`BEQ` → 2×`NOP`）。E-P5 等价实现已定位（`FUN_4058A207`），配方见 `evidence/unlock/` |
| G | 块 2 的 6-bit 编码 | ⛔ **本轮定性：不可用统计法解码** | 该层在**已检查的全部 30 个固件（0 未命中，跨 2012–2022、8 个机型族）**中**逐字节恒定**（SHA-256 `93c4e55881cd…`）⇒ **不可能承载任何版本差异**；且无残余类结构、无自相关，差分/频率/对齐三法全部失效。解码器疑在 mask ROM ⇒ 见 `evidence/fw_layout/round16_container_layout_and_blk106.md` |
| H | 机身侧镜头 ID ↔ 镜头型号对照表 | ❌ 公开世界不存在 | 已全量检索确认 |

> **2026-12-13 核对更正（仅修正表述，不改历史结论）**：
> 上表 F 行原写“实机刷写验证 ❌ 未做 / 无 E-P5 实机”，与 `docs/PROJECT_CLOSURE.md` §2、`docs/HARDWARE_RUNBOOK.md` 记录的第 24 轮实机结果（AF 步数上限补丁已刷入，相机与拍照正常）字面矛盾。
> 现拆分为两件事：① **卡刷通路 + AF 步数上限补丁 = 已实机验证**（静态推导 → 重打包 → 刷入 → 开机拍照全链）；② **ART 艺术滤镜补丁 D1/D2/E1 = 未实机验证**。
> AF 步长的实际增益仍未实测（`0x800000` 量程公式仍限制多数分支），详见 `patches/ep5_v1_8_af_unlock.json` 的 `verification` 字段。
> 同时校正 §8.1 的固件包计数（原写 66/59/121 文件与 Git LFS，实际为 33/75/139 个普通 git blob）。

---

## 2. 已确立的事实（观察级，均有可复现证据）

### 2.1 容器与校验

| 项 | 值 |
|---|---|
| 容器 | "OE"/"OM" 混淆块容器，4 块 ×（32B 头 + payload + 32B 尾） |
| 混淆 | 16 字节内 16 列字节置换 + 全字节 XOR 0xFF |
| 置换 | `DECODE_ORDER = (1,3,0,2,6,4,7,5,11,10,9,8,13,14,12,15)` |
| 校验 | **加法 sum32**（`-Σ(u32 LE)`），非 CRC |
| 往返 | `decode → encode` 与源文件 SHA-256 **完全相同** |
| 补丁 | `replace_payload()` 可改 payload 并**自动重算**尾校验和 |

> ⚠️ **地址约定更正（第十六轮，观察级）**
> 本项目历史坐标（块 0 基址 `0x402C0000`）比容器规范换算**低 0x20**。
> 规范换算为 `运行地址 = header_address + 0x20 + payload_offset`（= `container_payload_address + payload_offset`），
> 依据：① `tools/oly_container.py` 与 `decoded/manifest.json` 的 `container_payload_address` 字段；
> ② 块 2 的**自述地址** `payload[4:8] = 0x43DA0400` 恰好等于 `0x43DA0020 + 0x3E0`（数据区实际起点），
> 而旧换算会得到 `0x43DA03E0`（差 0x20）。
> 更正后 E-P5 1.8 关键坐标：镜头链函数 `0x403B79A9`、链内 ROM 指针 `0x403B7A2B`、
> 白名单字 `0x403B7A47`、LENS_INFO 主表 `0x405E8F00`。
> 详见 `evidence/fw_layout/round16_container_layout_and_blk106.md` §7。

### 2.2 指令集与工具链

| 项 | 值 |
|---|---|
| 指令集 | Panasonic MN1030 / MN103S，16 位小端 RISC |
| 反汇编 | 自建 binutils 2.45 `--target=mn10300-elf`；**Ghidra + 第三方 SLEIGH 模块**（本项目主力） |
| 一致性验证 | Ghidra vs objdump：窗口 77/77 指令逐条一致，0 差异 |
| 规模 | 块 0 15,728,576 B → 6,488,149 条指令 / **56,984 个函数** / 约 60 s |
| Ghidra 补丁 | `mn103-call.patch`（`call f,[regs],imm` 保存寄存器恢复）+ `mn103-olympus.cspec`（Olympus 调用约定） |

### 2.3 镜头子系统

| 项 | 地址/值 |
|---|---|
| LENS_INFO 镜头主表 | 块 0 `0x405E8EE0`，**106 条 8 字节记录 / 105 个唯一镜头 ID** |
| 记录格式 | `{uint16 category, uint16 slot, uint8 maker, uint8 model, uint16 extra}` |
| 厂商码 | `60 70 80 81 B0 B1 C0 C1 C2 C3 D0 D1 E0`（13 组） |
| 镜头 ID 前缀比较链 | E-P5 `0x403B7989` 7 对；E-P3 `0x403EFBC5` 4 对；E-M5 v2.2/v2.3 均 7 对 |
| 链函数中的 mask ROM 指针 | E-P5 1.8 `0x403B7A0B` = `mov 0x7E43018C,a0`；E-PM2 v1.5 `0x7E741BFC` → v1.6 `0x7E741EA8`；E-M5 v2.2 `0x7E8766A6` → v2.3 `0x7E876968` |
| mask ROM 映像位移（修复版） | E-PM2 **+0x2AC / +0x288**；E-M5 **+0x2C0 / +0x298** ⇒ ROM 映像被扩充 |
| 每镜头标定表 | 结构体 `+0x46C` / `+0x48C`，16 字节步长（`FUN_4048B6D2` = 镜头畸变校正） |
| LENS_INFO 结构字段表 | **固件自带调试转储**，完整列出 20 个子结构（`LENS_INFO_AF_CON` / `_IS` / `_LAF` / `_AF` / `_DIST` / `_DISTORTION` / `_SHADING` / `_MAKERNOTE` / `_FOURTHIRDS` / `_EZ` / `_PRIVATE` / `_LENS_OIS` / `_ENABLE` / `_CHARACTER(_ZM)` / `_STATE` / `_ALL_DATA` / `_CURRENT_CONSUMPTION` / `_RESERVED`），见 `evidence/af_fix_2018/lens_info_af_layout.md` |
| 每镜头 AF 参数挂载点 | `LENS_INFO_LAF.af_data_pos[%d]`（格式串 @ `0x405ED07B`）；**数据本体在 mask ROM** ⇒ 固件补丁不可改写 |

### 2.4 艺术（创意）滤镜子系统 ★

**固件实现了 15 个艺术效果，机身菜单只暴露了一部分** —— 这是"新增滤镜"最关键的发现。

| 实现 | pass | 编号 | 首现 |
|---|---|---|---|
| `art_star_light` | 15 | ID 10 | 0x454F0D |
| `art_artclearline` | 13 | NN 19 | 0x457FBF |
| `art_filter_dramatic_tone` | 12 | NN 14 | 0x457738 |
| `art_pastel_art` | 11 | NN 21 | 0x458AAD |
| `art_diorama` | 9 | NN 9 | 0x456EF6 |
| `art_filter_rough_monochrome` | 9 | NN 6 | 0x4567B3 |
| `art_stl2ycc` | 7 | — | 0x45A8A8 |
| `art_soft_focus` | 6 | ID 40 | 0x455F35 |
| `art_frame` | 5 | ID 30 | 0x45589C |
| `art_pinhole` | 5 | ID 20 | 0x4555C6 |
| `art_white_edge` | 5 | ID 50 | 0x456311 |
| `art_composite` | 4 | — | 0x458794 |
| `art_filter_gentle_sepia` | 3 | — | 0x4573BB |
| `art_stl2ycc2` | 3 | — | 0x45A948 |
| `art_mirror` | 2 | — | 0x458611 |

**已实现但未在照片模式菜单出现的**：`art_artclearline`（净化直线）、
`art_star_light`（星光）、`art_pastel_art`（粉彩）—— 三个都是 10+ pass 的完整管线。

> ⚠️ **第十四轮修正**：上表的"15 个效果"是按**函数名簇**统计的；
> 按**编译单元**统计，E-P5 的艺术滤镜实现为 **13 个模块**（见 §2.6）。
> 且"菜单里没有名字"不等于"实现里没接线"——§2.6 证明录像菜单**只有 4 项**，
> 差 6 项的字符串在块 1 里**已经存在**，只是没被录像菜单引用。

| 语义 | 地址 |
|---|---|
| 效果 ID 全局 | `0x605FCD3C`（9 处引用全在 `0x4078844C–0x40789522`） |
| 效果类型全局（拍照/录像） | `0x605FCD40`（值 2 = 拍照） |
| 支持的类型位掩码 | `0x602AEB94` |
| 效果回调指针 | `0x602AEB54` |
| 效果参数区（当前生效） | `0x605FCD44`（312 B） |
| 效果 50 参数模板 | `0x605FCE7C`（312 B，恰好相隔 0x138） |
| 拍照参数区 / 录像参数区 | `0x605FCA00` / `0x605FCCC4` |
| 效果 ID 设置器 / 复位器 | `FUN_407887E0` / `FUN_40789519` |
| 子系统总初始化 | `FUN_407883DD` |
| 按类型初始化 | `FUN_40788616` / `FUN_4078866A` |
| 效果回调派发 | `FUN_40788CAC` |
| 模式分派器 | `FUN_40788978`（模式 `1` / `0x80000000` / 默认拍照） |
| 录像/照片判定 | `FUN_40788A6C`（标志 `0x20000000`） |

**两个新增滤镜模板**：
- **A（参数覆盖式）**：312 B 参数块 + 复用既有效果管线（效果 50 = 效果 10 + 参数覆盖）
- **B（独立式）**：新 ID(60) + 独立参数块 + 独立 pass + 初始化登记

**三个解锁落点**：`0x602AEB94` 位掩码 / `FUN_40788616` 的 `param_1 == 2` 判定 /
各效果初始化函数的类型白名单。

### 2.5 固件子系统全景

`docs/subsystem_map.md`（92 KB）给出块 0 的**完整子系统清单**：

| 类别 | 数量 | 样例 |
|---|---|---|
| 日志标签（子系统锚点） | **752** | `[GUI App]`710 / `[chls]`393 / `[exp]`307 / `[AVCHD]`169 / `[WIFI@]`101 / `[firmup]`84 / `[MOV_ART]`50 / `[exp_debug]`91 / `[disp_sync]`99 |
| `g_*` 全局状态变量 | 16 | `g_lens_speed` / `g_fcs_step` / `g_drive_mode` / `g_contrast_dma_addr` |
| 函数名簇（≥2 段） | **638** | `api_*`1110 / `art_*`752 / `chls_*`290 / `aud_*`110 / `se1_3d_*` / `dbg_cgi_*` |

⇒ 已识别的子系统：GUI/触摸、色彩（chls）、曝光（exp）、录像（AVCHD/MOV/QT/MOOV）、
WLAN+httpd+olnet、音频（aud/wm8946）、固件升级（firmup）、显示（disp/OUT/IN）、
文件分析（analyze/CLIP/chunk）、3D 立体（se1_3d/se2）、GPS、CGI 调试（dbg_cgi_*）、
图像处理 API 与校准（api/api_adj）、IOE、TPC、GPU、AF/镜头、菜单与 OSD。

### 2.5 UI 资源（块 1）

- 块 1 = **UTF-16LE 多语言字符串池**（每条以 UTF-16 NUL 结束），22,937,536 B
- E-P5 照片模式菜单定义（带连续资源 ID）：
  `A03F` Pop Art / `A040` Dramatic Tone / `A041` Soft Focus / `A042` Pale&Light Color /
  `A043` Light Tone / `A044` Grainy Film / `A045` Pin Hole / `A046` Diorama /
  `A047` Cross Process / `A048` Gentle Sepia
- 块 0 内另有 UI 资源 ID 索引表（连续 u16 数组）

> ⚠️ **第十四轮修正**：上表是**精确整串匹配**的结果；
> 第十三轮的 `block1_filter_names.json` 用偏移邻接取值，产生了
> 「A042 同时是 Grainy Film 与 Pale&Light Color」这类**假冲突**。
> 正确做法见 `tools/block1_art_id_map.py`。

### 2.6 艺术滤镜：ID 命名空间 / 菜单映射 / 资源描述符表 ★（第十四轮）

完整证据：[`evidence/art_filter/art_filter_menu_and_ids.md`](../evidence/art_filter/art_filter_menu_and_ids.md)

**（a）两套 ID 命名空间，13 个实现模块**

| 命名空间 | ID | 名字 |
|---|---|---|
| `art_effect_<NN>` | 10 / 20 / 30 / 40 / 50 | star_light / pinhole / frame / soft_focus / white_edge |
| `art_filter_<HH>` | 06 / 09 / 0E / 14 / 19 / 1C / 1D / 21 | rough_monochrome / diorama / gentle_sepia / dramatic_tone / artclearline / mirror / composite / pastel_art |

每个模块都有一个 **`.c` 源文件名字符串**（如 `art_effect_40_soft_focus.c` @ `0x407160EC`），
给出字符串块的精确边界。E-P5 v1.8 与 E-PM2 v1.6 的 ID 完全一致，仅地址平移。

**（b）三张互不相同的滤镜名字集合**

| 集合 | 项数 | 内容 | 位置 |
|---|---|---|---|
| 实现模块名 | 13 | §2.6(a) | 块 0 `0x40714000`–`0x4071B000` |
| `MODE_EXPOSE_*` | 22（+9 场景） | POPART…PASTEL，每项带 `_MOVIE` 孪生 | `mov_art.c` @ `0x406B2000` |
| `COLORTONE_*` | 12（+7 色彩模式） | POPART…PASTEL，**3 份不同顺序**（其中一份是录像侧重排） | 块 0 `0x40AB1143` |

**（c）两张 UI 菜单 —— 锁定点的资源层形态**

| 菜单 | 资源 ID | 项数 | 名字 |
|---|---|---|---|
| 照片艺术菜单 | `A03F`–`A048`（连续） | **10** | Pop Art / Dramatic Tone / Soft Focus / Pale&Light Color / Light Tone / Grainy Film / Pin Hole / Diorama / Cross Process / Gentle Sepia |
| **录像艺术菜单** | `A042`–`A045` | **4** | Grainy Film / Pin Hole / Diorama / Dramatic Tone |

⇒ **录像艺术菜单比照片少 6 项**（Pop Art / Soft Focus / Pale&Light Color / Light Tone /
Cross Process / Gentle Sepia），这 6 项的**多语言字符串在块 1 里已经存在**，只是没被引用。

**（d）块 0 的 UI 字符串资源描述符表（总闸门）**

`rt 0x402D8BEC`（file `0x18BEC`），**28 字节/条，99 条**，
ID `0x36`–`0x92`（连续）+ `0x9D`–`0xA2`，字段
`{u32 id, 0, 0, u32 mask_rom_ptr, u32 type, u32 flags, 0}`。
艺术滤镜段 ID `0x3F`–`0x48` 的描述符在 mask ROM `0x7E2Axxxx`–`0x7E5Cxxxx`。
**`0x93`–`0x9C`（10 个 ID）在表里没有记录。**

> **推断**：菜单项的**组成**很可能在 mask ROM 描述符里 ⇒
> "加菜单项"这条路被 mask ROM 卡住，必须靠实机 dump 确认。

---

### 2.7 容器两层结构 · 每块构建时间戳 · 资源容器（第十六轮新增）

| 项 | 值 |
|---|---|
| 外层「更新容器」 | 32B 头 + payload（**混淆**：16B 组内字节平面转置 + XOR 0xFF）+ 32B 尾；**加法 sum32 校验**在尾 `[28:32]` |
| 内层「运行映像」 | 某些分区 payload 内**又嵌一层容器**：32B 头 + payload（**明文、不混淆、无校验**）+ 32B 尾；`kind=0x0006` |
| **构建时间戳** | 内层块头 `[24:28]` = **Unix 时间戳（UTC）**。E-M10 II v1.3 = 2018-04-11 00:49:04–08；v1.4 = 2018-12-13 02:59:41–53；E-P7 v1.2 = 2018-12-13 09:16:39–54（同日构建批次） |
| 独立佐证 | 代码块内编译器日期串同步变化：`Apr 11 2018` → `Dec 13 2018` |
| `kind 0x106` 分区 | = **资源容器**：内层映像首块带 **40 条 16B 目录** `{u32 运行地址, u32 大小, 0, 0}`；条目 0 就是六比特 blob（0x240000） |
| 资源内容 | E-PM1(1130) 的同一分区含 **14 个完整 JPEG**（4608×3456 / 3456×3456 / 640×480 / 1280×720）⇒ 该分区带原始示例照片 |
| 格式代差 | E-P5 v1.8（2012 代）的 `kind 0x106` **只有 blob**（无目录、无 JPEG）⇒ 该分区在 2012→2015 之间被重构 |

### 2.8 六比特层（kind 0x106 资源 #0）：不变性 + 统计法失效（第十六轮新增）

| 项 | 值 |
|---|---|
| 长度 / SHA-256 | 2,359,296 B / `93c4e55881cde2ae…`（已检查 **30 个固件全部一致，0 未命中**） |
| 覆盖机型 | E-P5 1.8、E-P7 家族(085/086/087)、E-M10 1.6、E-M10 III 1.4/1.5/1.6、E-P3 1.4、E-PM1 1.4、**E-M1 4.6**、**E-M10 II 1.3/1.4**、**E-P7 1.2** |
| 符号集 | 63 个（0x00–0x3B, 0x3D–0x3F），**`0x3C` 结构性缺席** |
| 熵 | 5.8326 bit/byte；符号频率全部量化到 **1/256 的整数倍** |
| 残余类 | k = 2…64 每个残余类都出现全部 63 个符号、分布几乎相同 ⇒ **无比特平面转置 / 无定长记录步长 / 无 4:3 重打包对齐** |
| 自相关 | shift1 = 0.0199（= Σp² 基线），各 shift 均 0.015–0.026 ⇒ **无任何周期** |
| 逐 bit 概率 | bit0 53.2% → bit5 38.3%，且在 k=4/k=8 残余类内完全一致 ⇒ 与位置无关 |
| 消费者 | 块 0 全量反汇编中**无任何指令以立即数引用** `0x43DA0400/0x43DA0020/0x43DA0000/0x427C0800` ⇒ 只能经运行时表间接取得，解码器疑在 **mask ROM** |
| **结论** | **平台级静态资源**；**不可能**承载任何版本差异（含 2018-12-18 松下镜头 AF 修复） |

### 2.9 新差分对：E-M10 II v1.3 → v1.4（第十六轮新增，构建时间正跨 AF 修复发布窗口）

| 项 | v1.3 | v1.4 |
|---|---|---|
| 构建时间（内层块时间戳） | 2018-04-11 00:49:04–08 UTC | 2018-12-13 02:59:41–53 UTC |
| 编译器日期串 | `Apr 11 2018` | `Dec 13 2018` |
| 块 1（数据 kind 0x101） | 27,262,912 B | **逐字节完全相同**（0 差异） |
| 块 2（资源 kind 0x106） | 20,971,456 B | **仅 48 B 差异**（12 × 4B，全部是构建时间戳字段） |
| 块 0（代码） | 21,364,672 B | 2,290,985 B 差异（10.723%，231,959 区间），表现为 **mask ROM 重链接位移 +0x1F** |

**同址锚点**（可作指令级差分的稳定窗口）：`0x26412B..0x2643A9`、`0x13D4A6..0x13D5CA`、
`0x166F78..0x1671C5`、`0xEA466B..0xEA47D7`、`0x13DEA4..0x13DF78`；
**位移锚点**：`disp=0x1C` 簇 `0x530B2E → 0x530B4D`（+0x1F）。

**镜头 ID 处理路径（已定位）**：E-P5 指纹序列 `90 0e f1 78 f0 40` 在 E-M10 II 两版块 0 中
各只命中 1 处（v1.3 @ `0x4083C6F2`，v1.4 @ `0x4083C711`，相差 +0x1F）。
该函数及其查表段**逐条指令完全相同**，差异仅 **代码 +0x1F / RAM +0x10**；
镜头主表（`0x4047A400`，90 条）**720 B 逐字节相同**；镜头字符串区（922 条）内差异仅 160 B。

> **⇒ E-M10 II v1.3 → v1.4 在镜头子系统的代码与数据上都没有语义变化。**
> ⚠️ **第十七轮更正**：本对的**修复版本是 v1.3（2018-05-10，第二波松下修复）**，
> v1.4（2019-03-07）的内容是"SD 卡 UHS-II 稳定性"与"LIVE TIME 稳定性"。
> ⇒ **v1.3→v1.4 本来就与 AF 修复无关**，本节的"无语义变化"结论虽成立但**不能用于推断 AF 修复去向**。
> 详见 `evidence/af_fix_2018/round17_panasonic_fix_matrix_and_localization.md` §1.3。

**差异的空间分布**：块 0 未变化 19,073,687 B（**89.3%**），差异集中在 `0x40500000–0x409FFFFF`（约 5 MB）；
含全部镜头字符串的低地址区几乎不动。


### 2.10 ★ 松下 AF 修复：官方矩阵 + 地面真值差分对 + 镜头 ID 链证伪（第十七轮新增）

**证据文件**：`evidence/af_fix_2018/round17_panasonic_fix_matrix_and_localization.md`
（机读摘要 `round17_summary.json`；官方发布说明存档 `firmware/notes/release_notes/`，16 页）

#### (a) 官方发布说明矩阵（观察）

松下 H-ES200 / H-ES50200 的 AF 修复共**三波**：

| 发布日 | 机型（版本） |
|---|---|
| 2018-02-28 | E-M5 II v4.0、E-M1 II v2.0（仅 H-ES200） |
| 2018-05-10 | E-P7 v1.4、E-M10 II v1.3、E-M10 III v1.1（H-ES200 + H-ES50200） |
| **2018-12-18** | **E-P3 v1.6、E-PL3 v1.6、E-PM1 v1.6、E-M5 v2.3、E-PL5 v1.6、E-PM2 v1.6、E-P5 v1.8、E-PL6 v1.4、E-M10 v1.4**（9 机联合发布） |

⇒ **目标本体 E-P5 v1.8 确属 2018-12-18 修复波**，项目日期前提成立。
⇒ 上一轮选的差分对（E-M10 II v1.3→v1.4）**选错了版本边界**，本轮已纠正。

#### (b) 地面真值差分对：修复前 / 修复后**本地已有**（观察）

`firmware/pre_fix/` 里已有 **两个相互独立机型族**的「修复前 → 修复后」样本：

| 差分对 | 块 0 差异 | 非代码分区（0x101 / 0x104 / 0x106 / 0x107） |
|---|---|---|
| E-PM2 v1.5.0.1 → v1.6.0.0 | 2,969,352 / 14,155,712 B（20.98%） | **全部逐字节完全相同** |
| E-M5 v2.2.0.2 → v2.3.0.0 | 3,319,143 / 14,155,712 B（23.45%） | **全部逐字节完全相同** |

⇒ **AF 修复不在数据分区、不在资源容器**，落点必在**代码块 0** 内。

#### (c) ★ 镜头 ID 比较链：修复前后**完全一致** ⇒ 证伪上一轮推断（观察）

`tools/lens_chain_scan.py` 全 disp 扫描结果：

| 固件 | 窗口 | 高字节 | 次字节 |
|---|---|---|---|
| E-PM2 **v1.5（修复前）** | `0x403D3D3E..0x403D3E3E` | `C1 C0 81` | `80 00 F1 E1 80 F1 E3 F1 28` |
| E-PM2 **v1.6（修复后）** | `0x403D3D3E..0x403D3E3E` | `C1 C0 81` | `80 00 F1 E1 80 F1 E3 F1 28` |
| E-P5 **v1.8（目标）** | `0x403B7975..0x403B7A75` | `C1 C0 81` | `39 80 00 F1 E1 80 F1 E3 F1 28 39` |

⇒ 修复**未新增/删除/修改任何镜头 ID 白名单项**。
⇒ **上一轮"候选补丁字节 = `0xC0F1` / `0xC0E1`"被证伪**（这两项修复前就存在）。
⇒ 修复不是"把松下镜头加进 ID 白名单"，而是**改变对既有镜头 ID 的处理行为**。

#### (d) ★ 唯一可复现签名：`fcs_lens_mfts_move_lens_ofset_target`（观察）

全固件标识符集合差分（E-PM2 6,806 / 6,805；E-M5 6,547 / 6,546）：

| 固件 | `fcs_lens_mfts_move_lens_ofset_target` 命中 |
|---|---|
| E-PM2 v1.5（修复前） | **1** |
| E-PM2 v1.6（修复后） | 0 |
| E-M5 v2.2（修复前） | **1** |
| E-M5 v2.3（修复后） | 0 |
| **E-PL6 v1.4（修复后，新取）** | **0** |
| **E-M10 v1.4（修复后，新取；不同平台代）** | **0** |
| **E-P5 v1.8（目标本体）** | **0** |

**四个独立机型族**（E-PM2 / E-M5 / E-PL6 / E-M10）给出同一条唯一签名 ⇒ 非噪声；
其中 E-M10 v1.4 属**完全不同的平台代**（3 块 / 块 0 基址 `0x40300020` / 18,874,304 B）
⇒ 该签名**跨平台代成立**，是平台级组件行为。
⇒ **AF 修复落点收窄到 `fcs_lens_mfts`（镜头 AF 驱动）模块**，形态是
`move_lens_ofset_target()`（「带 AF 目标偏移的镜头移动」）被**移除或合并**。

#### (e) 代码块差异的性质（观察）

E-PM2 v1.5→v1.6 块 0 差异 2,969,985 B 按指令字段分类：2 字节指令字段 48%、
`mov` 立即数 11%、`call` 相对偏移 10%、6 字节 `fc` 32 位立即数 8%、**真数据区仅 1%**。
区域级判定（8,769 个变化区）：205 区（413,391 B）可精确匹配到 B 的别处 ⇒ **整体搬移**，
主位移 `+16 / +684 / +648`。唯一"无对应内容"的大区 `0x4E3B12..0x4F1BB2`（57,504 B）
经反汇编查明是 `movbu d0,(0x605CD2xx)` 的 **RAM 地址 +0x10 位移**，写入值序列完全相同 ⇒ 布局位移。

#### (f) 标定对：一次真实功能新增长什么样（观察）

E-M5 III v1.4→v1.5（新增 8-25mm F4.0 PRO 焦点堆叠）：块 1 / 块 3 / 块 4 逐字节相同，
块 2 仅 96 B 差异（**全是构建时间戳**），块 0 差异 17.27%。
语义改动指纹 = **新增标识符串**（如 `seek_last_wait`）+ **新增数据表** + 代码块差异。
⇒ 松下修复**只表现为标识符串被移除，不引入任何新参数表**。

#### (g) OMSRV 官方接口现状（观察）

`POST https://fw01.om-digitalsolutions.net/ww_inform/fcache.do` **仍在线**，
返回带签名的固件直链（`?Expires=&Signature=&Key-Pair-Id=`，有效期约 3 分钟）——
**这解释了历史上"官方直链 403"的真正原因**：未签名路径被 CloudFront 拦（`MissingKey`）。
请求体关键点：**`<hard_code>` 必须是 16 字符** `OLYE` + 机型码**前 3 位** + 9 个 `0`
（写成 4 位机型码会得到退化响应）；`<time>`/`<mac_address>` 需沿用官方样本值。
但参数全扫描（`firmup_mode` / `type` / `hard_code` / `version` / 4 个端点）表明
**该接口只提供最新版**；签名与路径绑定（换文件名即 403）。
旧 `indexNN a.html` 页全部存在但**只有发布说明、无固件链接**；
Wayback 每机型**只存最新版**；xdel.ru 被 DNS sinkhole。
⇒ **历史版本固件公网已不可得**，必须靠 `pre_fix/` 已有样本做差分。

**OMSrv 的 `up_date` 字段构成第二个独立官方源**：9 个 2018-12-18 机型逐一查询，
`up_date` **全部 = `2018/12/18`**，与发布说明页完全一致（双源互证）。

**三重校验**：用 OMSRV 签名直链取回仓库里两个缺失的 2018-12-18 修复版本
（E-PL6 v1.4、E-M10 v1.4），其 SHA-256 与 MANIFEST、仓库 git blob **三者完全一致**
⇒ 官方服务器 / 仓库清单 / 仓库实体互证；且说明 `firmware/pre_fix/` 里那两个 0 字节文件
**只是本地工作区残留，仓库本体从未损坏**（sparse-checkout 下 `git checkout` 被拦，
需用 `git show HEAD:<path>` 取出）。


---

## 2.11 ★ 第十八轮：艺术滤镜数据归属判定 + 块地址全量普查（新增）

> 完整文档：
> [`evidence/art_filter/art_filter_data_whereabouts.md`](../evidence/art_filter/art_filter_data_whereabouts.md)、
> [`evidence/fw_layout/all_block_addrs_census.md`](../evidence/fw_layout/all_block_addrs_census.md)、
> [`docs/ROADMAP_NEXT.md`](ROADMAP_NEXT.md)（后续方向路线图）

### 2.11.1 艺术滤镜的每一份数据在哪、能不能用 `.BIN` 改

| 数据 | 位置 | `.BIN` 可改？ |
|---|---|---|
| 像素算法 | mask ROM | ❌ |
| 调校参数（312 B 源） | mask ROM `0x7E5C9809` / `0x7E8973D0` | ❌（但**可改「用哪一组」的指针**） |
| 滤镜分派表（16 槽） | mask ROM `0x7E897CF4` | ❌ |
| 菜单描述符（10 项 / 4 项两份） | mask ROM `0x7E452BDC` / `0x7E452BE4` | ❌ |
| 色调 / 对比度曲线 | **E-P5 四个块里都没有** | ❌ |
| 菜单项**显示文字** | 块 1 | ✅（等长替换） |

⇒ **「新增创意滤镜」在 E-P5 的 `.BIN` 层面没有可行解**；
可行极限 = 「用 ROM 里已有的另一组参数做变体」（1 个 4 字节立即数）。

### 2.11.2 本轮三项普查的结论

| 普查 | 结果 |
|---|---|
| 块 1 的 70 项资源内容分类 | #0–#34 = UTF-16 语言分区；#35–#68 = 字体/图形；#69 = 5.1 MB 混合数据；**art/filter/tone/lut/curve/gamma 关键词 0 命中** |
| 新机型 `kind 0x106` 资源容器 | E-M10 II v1.4：**40 条资源目录**（file `0x400`，覆盖 7.4 MB）；**#30–#39 = 10 个等长 41,472 B 的 u16 色调曲线**（32 B 零头 + 钟形/单调曲线，#30 与 #32 内容相同）；曲线**在块 0 与 0x106 内均无代码引用** ⇒ 经 mask ROM 间接寻址 |
| 全部固件的块装载地址 | **50 个映像 / 245 块 / 59 个不同地址，0 个落在 `0x7Exxxxxx`** ⇒ **mask ROM 映像不由任何一家的 `.BIN` 承载**（第十七轮双机型结论升级为普适结论） |

### 2.11.3 附带发现

- **三种此前未记录的块 kind**：`0x10E`（×18）、`0x10F`（×3）、`0x111`（×3）—— 语义待查。
- **E-M1 III v1.2 完全没有 `COLORTONE_*` 字符串**（其它 2014+ 机型有 23–25 项）—— 值得单独查。

### 2.12 ★ 社区补丁「模式 A」完整语义解码 + E-P5 等价实现定位（第二十一轮新增）

> 完整文档：[`evidence/unlock/community_patch_A_semantics.md`](../evidence/unlock/community_patch_A_semantics.md)、
> [`evidence/unlock/ep5_v1_8_patch_recipe.md`](../evidence/unlock/ep5_v1_8_patch_recipe.md)

**这是「解锁被锁住的功能」这个目标在 `.BIN` 层面第一次拿到确切的、可执行的答案。**

#### 2.12.1 补丁规模

【观察】社区改机归档的块 0 与原版**只差 2 处**（12 B + 2 B），已在
E-M1 III v1.2 / E-M1 II v3.4 / E-M1 v4.6 / E-M1 II v3.6 上逐字节核验（`tools/patch_diff.py`）。

#### 2.12.2 改动 1 —— AF 驱动步数上限

| 项 | 内容 |
|---|---|
| 原函数 | `FUN_40b232ec(uint *out, short step)`（E-M1 III @ `0x40B232EC`） |
| 原语义 | `step ∈ {6,3,8,9}` → `*out = 0x6CC`(1740)；`step == 4` → `*out = 0x1C20`(7200)；否则报 `0x39040009` |
| 调用者 | 2 个（`FUN_40b22373`、`FUN_40b23da4`），钳位用法 `min(cap, 计数)` 已逐指令确认 |
| 补丁后 | `*out = 0x70000010`（32 位存储），错误分支一并删除 |
| **作用** | **解除 AF 镜头驱动步数上限**（1740 / 7200 步 → 等效无上限） |

#### 2.12.3 改动 2 —— 镜头 ID 白名单校验

| 项 | 内容 |
|---|---|
| 原函数 | `FUN_40e773c9`（E-M1 III @ `0x40E773C9`）：把镜头 24 bit ID 与白名单表逐项比对，**表尾哨兵 `0xFFFFFFFF` ⇒ 判「未识别」** |
| 补丁 | 块内文件偏移 `0x677430`（运行地址 `0x40E77430`）：`c8 07`（BEQ）→ `cb cb`（**2×NOP**，`0xCB` = NOP 已在 E-P5 工程 97 132 条指令上统计确认） |
| **作用** | **解除镜头 ID 白名单校验** —— 镜头 ID 不在表里也一律判「已识别/支持」 |

#### 2.12.4 E-P5 v1.8 的对应实现（定位过程可复现）

【观察】24 字节比较链指纹在 6 个社区机型里各唯一命中、**在 E-P5 命中 0 处**
（E-P5 把这段逻辑内联进了更大的函数，字节比对失效）。

【观察】改用**标量常量 + 调用图**定位：新脚本 `tools/ghidra/Mn103FindScalarConst.java`
在 E-M1 III 上唯一命中 `FUN_40b232ec`（方法学自检通过），
在 E-P5 上唯一命中 **`FUN_4058A207`**（`0x4058A207`，块内文件偏移 `0x2CA207`）。

【观察】E-P5 的 `FUN_4058A207` 与社区机型 helper **同源**：
同样的 step 编号 `{6,3,4}`、同样的上限常量 `{0x6CC, 0x1C20}`、
同样的 `min(cap, 计数)` 钳位结构（社区机型把它拆成了 helper，E-P5 是内联版）。
E-P5 版还引用 mask ROM `0x7E503C78 / 0x7E503C87 / 0x7E503CA5 / 0x7E503CC6 / 0x7E503CE3 / 0x7E503CF2`。

#### 2.12.5 E-P5 补丁配方（已校验，未实机验证）

| 名称 | 运行地址 | 块内文件偏移 | 原字节 | 改为 |
|---|---|---|---|---|
| `cap-0x6cc` | `0x4058A31F` | `0x2CA31F` | `27 cc 06` | `27 ff ff` |
| `cap-0x1c20` | `0x4058A2DF` | `0x2CA2DF` | `27 20 1c` | `27 ff ff` |

机器可读配方 `patches/ep5_v1_8_af_unlock.json` + 工具 `tools/apply_block_patch.py`
（逐处校验原字节、不符即拒、输出前后 SHA-256）。

【推断】**诚实边界**：E-P5 另有量程公式 `steps2 = (0x800000 − thr)/(cnt + base)`，
在多数分支上它才是真瓶颈 ⇒ 这 6 字节**只对 `step == 3` 分支有实际增益**
（1740 → 2363 / 2977，+36% / +71%）；要复刻社区补丁「彻底无上限」的效果，
还需抬高 `0x800000`（`0x4058A256` / `0x4058A28C`），但输出按 `steps × 0x1e` 存 u32，
会引入溢出风险，必须实机验证。

#### 2.12.6 本轮附带产出

- **MN10300 编码速查表**（`MOV #imm16/D0` = `2c`，`MOV #imm16/A3` = `27`，`MOV #imm32` = `fc cX`，
  `BEQ` = `c8`，`NOP` = `cb`）—— 由 97 132 条指令 + 原始字节对齐统计得出，**可复用**。
- **坐标系更正**：Ghidra/运行地址 = 块内文件偏移 + **块基址**（E-P5 `0x402C0000`），
  比容器规范地址低 `0x20`；各机型块基址表见 `community_patch_A_semantics.md` §1。
- **E-P5 的「镜头 ID 白名单校验」对应函数尚未定位**（结构与社区机型不同，字节指纹 0 命中）。

### 2.13 ★ mask ROM 依赖清单 + 镜头白名单穷尽性排查（第二十二轮新增）

> 完整文档：[`evidence/unlock/round22_maskrom_requirements_and_lensid.md`](../evidence/unlock/round22_maskrom_requirements_and_lensid.md)

#### 2.13.1 E-P5 v1.8 **没有**「镜头 ID 白名单」校验（8 条路径全部落空）

【观察】社区补丁第二处（`0x40E77430` 的 `BEQ` → 2×`NOP`）所在函数
`FUN_40e773c9` 的结构是：拷 48 字节白名单表 → 用 32 位镜头 ID 线性搜索 → 命中哨兵 `0xFFFFFFFF` 则判「未识别」。
在 E-P5 v1.8 上用 **8 条路径**搜索（16 字节上下文 / 完整指令序列 / 4 条松模式 /
哨兵比较紧邻分支 / 0x30 字节 ROM 拷贝循环模板 / 24 位 ID 拼装序列），
**全部落空**；同一套脚本在 E-M1 III 上精确命中（方法学自检通过）。

【观察】E-M1 III 的白名单表在 **mask ROM `0x6079E3A9`**，不在任何 `.BIN` 块内。

【推断】⇒ **社区补丁的「改动 2」在 E-P5 上没有对应物**；
E-P5 需要的是改动 1（AF 步数上限）。对目标②而言这是**好消息**。

#### 2.13.2 ★ E-P5 v1.8 的 **mask ROM 依赖清单**（拿到 ROM dump 后的验收清单）

共 **12 组**（R1–R12），其中最关键的两个仍是：

| 规范码 | 地址 | 内容 | 读了能定论 |
|---|---|---|---|
| R1 | `0x7E452BDC` | 照片侧菜单描述符 | **「照片 10 项 / 录像 4 项」是不是就在这 8 个字节里** |
| R2 | `0x7E452BE4` | 录像侧菜单描述符 | 同上 |

其余：R3 描述符族（52 项）、R4/R5 拍照/录像效果参数源、R6 类型 1/2 装载源、
R7 9–10 个效果参数块、R8 16 槽滤镜分派表、R9 录像参数源、R10 AF 参数表与错误串、
**R11/R12 本轮新发现的 6 项 `{u32 ID, u32 ptr}` 参数表（`0x7E429774` / `0x7E429540`）**。

#### 2.13.3 20 槽参数块表复核 + 录像侧槽位改指（**块 0 内可做**）

【观察】20 槽表 `0x40A56338`（**在块 0**）字节与第十二轮记录完全一致。
录像侧 10 个槽中只有 5 个指向非默认块、照片侧只有 4 个 —— 与「照片 10 / 录像 4」同源。
【推断】把录像侧若干槽改指向照片侧的非默认块，是「让录像形态用上照片形态参数」的
**块 0 内可做**改动（20 × 4 B 逐槽等长覆盖）；**但没有 ROM 内容无法验证效果**。

#### 2.13.4 AF 步数上限效果表改为**可复现脚本**

【观察】`tools/af_cap_effect.py` 复算 9 个分支的「原生效上限 vs 抬 cap 后」：
抬 `cap` **只对 `step == 3` 有实际增益**（最多 +71%），其余分支被量程公式
`(0x800000 - thr)/(cnt + base)` 卡住。溢出参考：`steps * 0x1E` 存 u32 ⇒ `steps <= 143 165 576`；
返回值 `steps * 600`（int）⇒ `steps <= 3 579 139`。

#### 2.13.5 一条通用发现

【观察】24 位 ID 拼装（`f8 c2 08 f2 1e f8 c1 18 f2 16 f8 c0 10 f2 12`）是
**跨机型、跨子系统共用**的助手（E-M1 III 用于镜头 ID，E-P5 用于参数表 ID）。

### 2.14 ★ 官方通道穷尽关闭 + mask ROM dump 流水线（第二十三轮新增）

> 完整文档：[`evidence/unlock/round23_official_channels_closed_and_rom_pipeline.md`](../evidence/unlock/round23_official_channels_closed_and_rom_pipeline.md)

#### 2.14.1 通道 B（OMSRV / `fcache.do`）**穷尽关闭**

【观察】2025-12 起 OM 改了固件下载方式：直链 `.BIN` 需先向
`fw01.om-digitalsolutions.net/ww_inform/fcache.do` 提交 XML 换签名 URL
⇒ **所有官方固件分发都经过这一个接口**。
【观察】第二十轮只变了 `firmup_mode` 与端点，**固定了 `application=FWUT` /
`type=0000` / `version=00005000` / `os=WIN` / `country_code=0001`**，
而更新器本体很可能由同一服务按这些字段区分下发。
【观察】本轮新工具 `tools/omsrv_toolprobe.py` 系统性变化 **8 个非机型字段、41 组**，
**40 组返回且仅返回 1 个文件** `OLY_E_108_1800_0000_0000.BIN`（44,826,624 B）；
`application=` 空 → 服务端报 `error_code=20`（说明字段**确实被校验**，
但**不因它们改变而多返回文件**）；`firmware_version=00001800/00002000` → `file_name` 为空（只发最新版）。
【附带发现】`language=CHS` 时签名 URL 主机变成 `cameras.om-digitalsolutions.cn`（中国镜像）。

#### 2.14.2 通道 D（官方更新器资源）**关闭**

【观察】`Olympus_E-P5_Firmware_1.8_Updater_Win64.exe` 直链与 7 组候选路径**全部 404**；
Wayback CDX 全量存档 21,038 条 URL 中**无任何 E-P5 更新器**。
【观察】即使拿到（第十七轮拿到并解包过）：`.rsrc` 唯一巨型资源是 15,996,237 B 的 MSCF，
解出 2016 年通用安装包（`setup_FWT.exe` / `FwUpTool.msi` / dll / 驱动 / vcredist），
**无 ROM、无第二份固件**；`CameraUpdate.exe` 仅 546,792 B，22 个 PE 资源全是图标与对话框。

#### 2.14.3 ★ 一个决定性推论

【推断，高置信】**若机身 mask ROM 可升级，它必然出现在 `.BIN` 里。**
官方唯一交付物是 `.BIN`（§2.14.1–2 已穷尽）；50 个映像 / 245 块 / 59 个装载地址
**0 个落在 `0x7Exxxxxx`**；块 0 内最长有意义匹配段仅 255,778 B ≪ ROM 密集区 ≈ 13.4 MB。
⇒ **ROM 是出厂烧录的，任何软件渠道都拿不到** ⇒ 只剩实机 dump。

#### 2.14.4 ★ 把卡点变成一条命令

新工具 **`tools/rom_fill_report.py`**：读入 mask ROM dump（默认基址 `0x7E000000`、16 MB），
按第 22 轮清单 **R1–R12** 逐条读出并解释（含 R11/R12 **跟随指针**读参数数组），
并输出 dump 的 SHA-256 与覆盖范围。已用 16 MB **合成 ROM 自测通过**。
【附带发现】**R1 / R2 就是那 52 项描述符族的第 43 / 45 项**（`(addr − 0x7E452B30)/4`）。

#### 2.14.5 收官判据表

| 问题 | 状态 |
|---|---|
| 容器格式 / 艺术子系统结构 / 菜单↔实现↔20 槽 / 社区补丁语义 / E-P5 AF 上限落点 / 镜头白名单有无 | ✅ **完全破解或已判定** |
| 「照片 10 / 录像 4」的**内容**、新增滤镜**算法** | ⛔ **只在 mask ROM，且不可升级** |
| 官方下发通道 B/D | ⛔ **已穷尽关闭** |
| AF 上限彻底放开（量程公式 `0x800000`） | 🔜 **需实机** |

### 2.15 ★ ROM 侧艺术效果全清单 + 魔改实现路线图（第二十五轮新增）

> 完整文档：[`docs/MOD_ROADMAP.md`](../docs/MOD_ROADMAP.md)、
> [`evidence/art_filter/rom_art_api.json`](../evidence/art_filter/rom_art_api.json)

#### 2.15.1 ROM 里实现了哪些艺术效果

【观察】块 0 字符串池里有 **752 个 `art_*` 名字**（带 `in`/`out` 与 `.c` 源文件名），
这是**随主控固件下发的 ROM 侧图像引擎函数名表**。
【观察】ROM 里实现 **15 个具 ID 的效果 + 2 个 stl2ycc**，而 E-P5 菜单只暴露 10 个：

| ROM ID | 名字 | 菜单 |
|---|---|---|
| `0x10` / `0x30` / `0x50` / `0x19` / `0x21` | star_light / frame / white_edge / artclearline / **pastel_art** | ❌ **未暴露** |
| `0x20` / `0x40` / `0x06` / `0x09` / `0x0E` / `0x14` / `0x1C` / `0x1D` / stl2ycc(2) | 其余 10 个 | ✅ 已暴露 |

【观察】ROM 侧还有调度与判定接口：`art_get_filterlist_tbl` `art_set_func_effect`
`art_init_filter_proc` `art_chk_type` `art_chk_type_rec` `art_chk_type_mov` `art_mov_check`
`art_get_dramatic_tone_addr` `art_get_ldata_size`
⇒ **「滤镜链表」与「录像形态细筛」都在 ROM**，主控侧那个 `0x602AEB94` 位掩码只是粗筛。

#### 2.15.2 ★ 必须纠正的第 20 轮结论

【方法错误】第 20 轮「艺术滤镜字符串在块 0 内 0 引用 ⇒ 实现在 ROM」**不成立**：
块 0 的字符串**不以绝对地址立即数出现**，而是「基址 + 索引」经查表助手取用 +
**字符串驻留表按 hash 查**（用 `art_white_edge_pass_err` 的唯一一处引用验证过字节形态）。
⇒ 第 20 轮那条否定性结论作废，本节的 ROM API 清单是替代证据。

#### 2.15.3 其它本轮事实

| 项 | 内容 |
|---|---|
| 块 0 立即数分布 | 6.49 M 条指令里，落在块 0 自身地址范围内的标量只有 **144 个不同值**（全是页对齐 RAM 区基址） |
| 内存分区 | 块 0 模块装载器 `FUN_4050919b` 列出 7 个模块基址；**`0x7E000000` 不在其中** |
| 限制常量清单 | `Mn103FindLimitCmp.java` 扫出 **89,295 个 `CMP #立即数`** 点 / 22,471 个函数（R-5 的原料） |

#### 2.15.4 六条改造路线

R-1 隐藏滤镜解锁 / R-2 录像形态解锁 / R-3 AF 步数上限（✅ 配方已验证）/
**R-4 ROM 可写 → 自制 LUT 直出** / R-5 计算摄影限制常量分诊 / R-6 取 mask ROM。

---

## 3. 已排除的假设（全部有可复现证据）

| # | 假设 | 排除依据 | 工具 |
|---|---|---|---|
| 1 | AF 修复在「镜头 ID 前缀比较链」 | E-M5 v2.2/v2.3 **与** E-PM2 v1.5/v1.6 双机型：链 7 项完全相同 | `lens_compare.py` |
| 2 | AF 修复在「LENS_INFO 镜头主表」 | 同上：106 条完全相同 | `lens_compare.py` |
| 3 | AF 修复在块 1 / 2 / 3 | 全块差分：这三块**逐字节相同** | `blockdiff.py` |
| 4 | AF 修复是"新增镜头型号名" | 版本间有意义标识符增减 = **0** | `str_delta.py` |
| 5 | AF 修复在第二张镜头 ID 表 | 全块扫描只有 LENS_INFO 一张 | `find_lens_tables.py` |
| 6 | AF 修复是"新增比较常量" | 0xC0/0xC1 频次未变；0x80 +1 属重构噪声量级 | `cmp_hist.py` |
| 7 | `art_*` 名字可用来定位滤镜代码 | Ghidra 全量验证：**0 引用**（6,488,149 条指令） | `Mn103FindArtRefs` |
| 19 | 「AF 修复是 `.BIN` 里的某段字节」 | **第十五轮**：镜头/AF 代码区修复前后逐条指令相同；mask ROM 映像既不在 `.BIN` 也不在更新包 ⇒ **`.BIN` 里不存在该修复的补丁字节** |
| 8 | 块 0 存在「ID 索引指针表」 | 唯一命中是 `0x90909090` 填充假阳性 | `find_ptr_tables.py` |
| 9 | 块内字符串可用立即数寻址 | 62,167 条里**只有 1 条**被 `fc <imm32>` 引用 | `Mn103FindArtRefs` |
| 10 | `0x406F030C` 等 4 处是「mode 哈希表」（值 102–130） | 实为 **mask ROM 指针表**（`0x7E84xxxx`，步长 0x0C/0x08），不含小整数 ID | `dump_region.py` |
| 11 | `art_*` 函数名目录旁边有**同序的函数地址表** | 用 21 项互异、跨度 ≤0x40000 的函数指针数组全块搜索：**0 组** | `find_fn_ptr_arrays.py` |
| 12 | 第十三轮结论「A04F 是唯一空缺资源 ID」「4 个已实现滤镜名字已在块 1」 | `A04F` = "MF" 辅助文字；空闲 ID 是 `A049/A04B/A04C/A04E`；`Clear Line` 在 v1.8 块 1 **0 次** | `block1_art_id_map.py` |
| 13 | E-M10 的 Picture Mode 地址模板可直接套到 E-P5 | E-P5 是**资源 ID 段**（`A03F`–`A048`）+ 录像 4 项，组织方式不同 | `block1_art_id_dump.py` |
| 14 | AF 修复在「镜头 ID 前缀比较链」 | **指令级差分**：E-PM2 1.5 MB 窗口 645,858 条指令**零插入零删除**；链在两版**地址完全不动** | `instr_diff.py` |
| 15 | AF 修复在「镜头 ID 组装 / 选 ROM 参数」指令 | 该函数 4 KB 窗口修复前后**仅 2 字节**不同，且为 ROM 地址位移 | `instr_diff.py` |
| 16 | AF 修复在镜头子系统 6 张 mask ROM 指针表 | 按表位移归一化后**逐项相同**（E-PM2 + E-M5 双机型） | `lens_rom_tables.py` |
| 17 | AF 修复在镜头/AF 代码区 | 指令级差分：零插入零删除，差异全为 ROM 位移 + 链接噪声 | `instr_diff.py` |
| 18 | AF 修复在块 1/2/3/4 | 逐字节相同（E-PM2 三版、E-M5 两版交叉验证） | `decode_any.py` |
| **20** | **「某家 `.BIN` 里存在装载在 `0x7Exxxxxx` 的块」（= mask ROM 映像随固件下发）** | **第十八轮全量普查**：50 个固件映像 / 245 块 / 59 个不同装载地址，**0 个落在 `0x7Exxxxxx`** | `scan_all_block_addrs.py` |
| **21** | **「艺术滤镜的 LUT / 曲线在 `.BIN` 的某处」** | **第十八轮**：块 1 的 70 项资源**关键词 0 命中**；E-M10 II 的曲线特征字节在 E-P5 四块里**0 命中**；E-P5 全块无同形态曲线表 | `block1_resource_classify.py` / `find_tone_curves.py` |
| **22** | **「`art_filter_<HH>` 命名是产品线通用，可跨代搬实现」** | **第十八轮跨 33 个块 0**：该命名**只存在于 2012–2013 代**（E-M5 v2.2/v2.3、E-P5 v1.8、E-PM2 v1.5/v1.6）；2014+ 机型（E-M1 II/III、E-M5 II/III、E-M10 II/III、E-M1 v4.6、E-PL9、PEN-F）**完全没有** | `cross_model_art_map.py` |

---

## 4. 差分管线的三重校准（方法论可靠性证据）

| 校准 | 内容 |
|---|---|
| 社区补丁 | E-M5 II v4.1 补丁偏移与 fishcu 独立记录 `0x3f2ad5/0x534866/0x53486c` **完全吻合** |
| 容器往返 | `decode → encode` 与源文件 SHA-256 **完全相同** |
| 版本常量 | 语义差分**自动找出** `0x2202→0x2300`（E-M5）与 `0x1501→0x1600`（E-PM2），相似度 0.993–0.998，各改 1 token |

---

## 5. 固件来源（重要）

| 来源 | 内容 | 备注 |
|---|---|---|
| **xdel.ru** `original/` + `pre_fix/` | 57 个原版固件，**含同机型历史版本** | **修复前基线的唯一来源** |
| xdel.ru `patched/` | 13 个社区改机归档 | 解锁功能的字节级先例 |
| Wayback `dl01.om-digitalsolutions.net/OMDS/FIRMWARES/0001/<model>/` | 52 个 `.BIN` | **只存最新一版**（5 域名 / 21,038 URL 全量普查确认） |
| 官方直链 | — | 403（CloudFront 签名失效） |

**对照固件清单**（本地，不入仓）：
E-M5 v2.0/v2.1/v2.2（修复前）+ v2.3；E-PM2 v1.1–v1.5（修复前）+ v1.6；
E-P3 v1.6、E-PL3 v1.6、E-PM1 v1.6、E-PL5 v1.6、E-PM2 v1.6、E-PL6 v1.4、E-M10 v1.4；
E-M10 II v1.3/v1.4、E-M1 II v3.0/3.4/3.5/3.6/3.7、E-M1 III v1.2/1.3/1.5/1.6、
E-M5 III v1.4/1.5/1.7、E-M1X v1.3/2.1/2.4、E-M1 v4.6、E-M5 II v4.1、PEN-F v3.1/3.1.1、
E-M10 III v1.2、E-M10 IV v1.1、E-PL7 v1.4、E-PL8 v1.1、E-PL9 v1.1、E-PL1 v1.3、E-PL1s v1.2

---

## 6. 证据目录导航

```
evidence/
  af_fix_2018/
    af_fix_v22_v23_negative_result.md   v2.2→v2.3 证伪「修复在镜头 ID 结构」
    af_fix_block_scope.md                双机型复现 + 全块差分（修复只在块 0）
    af_fix_localization.md               排除清单 + 下一步的确切做法
    af_fix_cross_model.json              6 机型镜头结构对照
    model_release_history.json           28 型号官方版本沿革
    lens_prefix_chain_E-P5_1.8.txt / _E-P3_1.6.txt   比较链反汇编快照
  fw_layout/                              ★ 第十六轮新增：容器/分区格式
    round16_container_layout_and_blk106.md  容器两层结构 / 每块构建时间戳 / 资源容器 / 六比特层不变性 / E-M10 II 新差分对 / 地址约定更正
    round16_summary.json                    机器可读摘要（含更正后坐标）
  fw_layout/
    round16_container_layout_and_blk106.md   容器两层结构 / 构建时间戳 / 六比特层
    all_block_addrs_census.md               ★ 全量普查：50 映像 245 块，0 个落在 0x7Exxxxxx
    all_firmware_block_addrs.json           机器可读：每固件每块的装载地址/kind
  art_filter/
    art_filter_analysis.md               子系统分析（效果 ID 空间 / pass / 门控 / 否定结论）
    art_filter_address_map.md            ★ 完整地址地图 + 新增滤镜/解锁模板
    art_filter_menu_and_ids.md           ★ ID 命名空间 / 菜单资源映射 / 录像只 4 项（第十四轮）
    art_effect_ids.json                  效果 ID 与函数名清单
    art_inventory_v18.json               13 模块 + 两套命名空间 + MODE_EXPOSE + COLORTONE
    res_desc_table_v18.json              块 0 UI 字符串资源描述符表（99 条）
    block1_art_id_map.json               块 1 资源 ID ↔ 艺术滤镜名（精确整串匹配）
    block1_filter_names.json             块 1 UI 名字与资源 ID（第十三轮；已知有偏移错位，勿单独引用）
    block1_res_id_map.json               块 1 全部字符串资源 ID
    lens_info_table.json                 LENS_INFO 镜头主表
  patched_community/
    community_patch_table.md             ★ 社区改机补丁字节表（3 个通用模式）
    patched_community.json               机器可读补丁表
```

文档：

```
docs/
  PROJECT_STATUS.md                      ★ 现状总表（本文件）
  ROADMAP_NEXT.md                        ★ 后续逆向方向路线图（第十八轮）
  RE_METHOD_PLAYBOOK.md                 方法论手册
  subsystem_map.md                      固件子系统全景测绘
  external_research.md                  ★ GitHub 奥林巴斯逆向项目调研笔记（外部资料转述）
```

---

## 7. 下一步队列（第十八轮版）

> 形势判断：**三个目标（AF 修复 / 录像菜单多 6 项 / 新增滤镜）被同一个东西卡住 ——
> 机身 mask ROM 映像。第十八轮已证明它不在任何 `.BIN` 里（50 映像 245 块全量普查）。**
> 完整路线图见 [`docs/ROADMAP_NEXT.md`](ROADMAP_NEXT.md)。

| 优先级 | 任务 | 状态 |
|---|---|---|
| **P0** | **找机身 mask ROM 映像的下发渠道**（官方另发通道 B–E，或实机 dump F） | 🔑 **唯一能同时解锁 B/D/E 的方向**。第十八轮已排除「在 `.BIN` 里」这条路 |
| ~~P0~~ 跨机型查块 1 资源 ID 段，验证「4 vs 10」是结构性还是 E-P5 特有 | ✅ **第十九轮已完成**：跨 11 份块 1 ⇒ 照片菜单**固定 10 项**（名字/顺序全机型一致，仅 ID 段平移，E-P5 为 `A03F`–`A048`）；**录像菜单项数逐机型不同** —— E-M1 II / E-M1 III / E-M5 III / E-M10 III 有 **10** 项，E-M5 II / E-M10 II 有 5，E-P5 / E-M1 v4.6 有 **4** ⇒ **「录像 10 项」原厂做过**，E-P5 的 4 项属机型配置。**剩余待定**：mask ROM 的 `0x7E452BDC` / `0x7E452BE4` 两张描述符里 ID 列表是否独立 |
| P0 | 13 个滤镜模块的**块 0 可见**初始化清单（哪些调 `FUN_40788616(2)` / `(1)`） | 🔜 完备性上限 = 块 0 内可见部分（分派表在 ROM） |
| P0 | 解「哑引用」机制：`fcs_lens_mfts_move_lens_ofset_target` 如何绑定到函数入口与调用点 | 🔜 第十七轮的关键阻塞点 |
| P0 | 在 E-PM2 v1.5 vs v1.6 上比对 `move_lens_ofset_target` 函数体（需**指令级形态**对齐，不能用地址） | 🔜 价值取决于 mask ROM 渠道是否走通 |
| P1 | 三种新块 kind（`0x10E` ×18 / `0x10F` ×3 / `0x111` ×3）的语义 | 🔜 本轮附带发现 |
| P1 | E-M1 III v1.2 无 `COLORTONE_*` 字符串的原因 | 🔜 本轮附带发现 |
| P1 | 块 1 主文本池零填充段清单 → 确认是否有"不需等长替换"的新增名字途径 | 🔜 |
| P1 | 地址约定 `+0x20` 批量更正（第十六轮结论已成立，未批量改写历史文件） | 🔜 |
| P2 | 块 2 的 6-bit 编码 | ⛔ 第十六轮定性（跨 30 个固件恒定，统计法已排除）；若 mask ROM 渠道走通则重估 |
| P2 | 6 个 RAR 社区归档 | ✅ **已解出**（完整版 7-Zip，12/12 补丁表） |
| P3 | 实机刷写验证 / 实机 mask ROM dump | 需硬件 |

## 8. 版权与再分发边界

### 8.1 固件本体（自本轮起纳入仓库）

- **`firmware/` 目录收录了全部原始固件与社区改机归档**
  （33 个原版 + 17 个修复前基线 + 12 个社区归档 + 75 份采集资料，
  共 139 个文件 / 1,250 MB，以**普通 git blob** 存放、未使用 Git LFS，理由见仓库根 `.gitattributes`；
  其中 121 份已记入 `firmware/MANIFEST.sha256` 的 ARCHIVE 段，ORIG 段另有 50 个原始 `.BIN` 的哈希）。
- 固件著作权**属于 Olympus（横滨奥林巴斯 / Taiyo Yuden）**，本项目不主张任何权利；
  这些文件取自 **xdel.ru**（泰语镜像站）与 Wayback。
- 文件仅供本项目的**逆向研究、备份与互操作分析**使用；
  **不得**用于商业目的、**不得**再分发、**不得**用于生成可分发的改机固件。
- 压缩件 `*.BIN.lzma` 为 **LZMA 无损**压缩：
  `firmware/MANIFEST.sha256` 的 ORIG 段记录了每个原始 `.BIN` 的 SHA-256，
  `tools/verify_firmware_bundle.py --deep` 会逐个解压还原并比对（当前 **50/50 全部一致**）。
- 详见 [`firmware/README.md`](../firmware/README.md)。

### 8.2 其余内容

- 分析产物（`evidence/`、`docs/`、`tools/`、`decoded/`、`disasm/`）为本项目原创，
  只含**坐标 / 长度 / SHA-256 / 指令文本 / 伪代码**，不含原厂二进制。
- `scripts/OlympusFw*.hxx`、`scripts/EstimateLoadAddress.hxx` 来自 `cmdada/em10-fw` 内的 vendor
  Olympus 官方工具 `oly_fw_tools`（仅用于说明格式定义）。
- `tools/oly_container.py` 来自 `fishcu/oly_fw_analysis`（其实现注明源自 Altsoph / mx3，
  CHDK thread 2471）。
- 本项目原创：其余 `tools/*.py`、`tools/ghidra/*.java`、`docs/`、`evidence/` 全部产物。
- 第三方引用见 [`PROVENANCE.md`](../PROVENANCE.md)。
