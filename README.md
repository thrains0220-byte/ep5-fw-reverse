# ep5-fw-reverse — 奥林巴斯 PEN E-P5 固件 (Ver. 1.8) 逆向分析

> ## 📌 项目状态：已结项（2026-10-23）
>
> 分析到此收尾。最终状态、已验证成果、被推翻的结论、以及「如果接着做该从哪下手」，
> 全部汇总在 **[`docs/PROJECT_CLOSURE.md`](docs/PROJECT_CLOSURE.md)**。
> 一句话版本：容器格式 100% 破解；**已产出用户实机验证通过的固件补丁**（AF 步数上限解除）；
> 艺术滤镜的**实现与菜单名都在 `.BIN` 内可改**，但「菜单显示哪几项」的选择表在另一侧存储区，
> 单靠官方更新包拿不到（详见结项说明第 1 节）。

对官方 E-P5 机身固件 `OLY_E_108_1800_0000_0000.BIN` 的离线静态逆向成果。

**容器格式已 100% 破解并逐字节验证**；指令集确认为 **Panasonic MN1030/MN103S**；已建立可用的 MN103 反汇编管线，
并还原出机身内存映射、镜头信息结构体布局与固件升级状态机。

> **固件本体说明**：本仓库的 `firmware/` 目录**收录了分析所需的原始固件与社区改机归档**
> （33 个原版 + 17 个修复前基线 + 12 个社区归档 + 75 份采集资料，共 139 个文件 / 1,250 MB）。
> 固件著作权属 **Olympus / OM SYSTEM（横滨奥林巴斯 / Taiyo Yuden）**，本项目**不主张任何权利**；
> 收录目的为**离线逆向研究、备份与互操作分析**。
> 逐文件 SHA-256 与还原校验见 [`firmware/README.md`](firmware/README.md) 与 [`firmware/MANIFEST.sha256`](firmware/MANIFEST.sha256)。
> **本项目原创部分**（代码 / 文档 / 证据）适用 [`LICENSE`](LICENSE)。

---

## 快速结论

| 项 | 结论 |
|---|---|
| 目标 | `OLY_E_108_1800_0000_0000.BIN`，44,826,624 B，SHA-256 `cc59a4e1…b5cfd` |
| 容器 | Olympus「OE」混淆块容器，4 块 × (32B 头 + payload + 32B 尾) |
| 混淆 | 16 字节内 16 列字节置换 + 全字节 XOR 0xFF |
| 校验 | **加法 sum32**（`-Σ(u32 LE)`），非 CRC32 |
| 指令集 | MN1030/MN103S，16 位 RISC，小端 |
| 往返验证 | `decode → encode` 与源文件 SHA-256 完全相同；4/4 块校验和吻合 |

### 四个块

| # | flags | 官方含义 | payload | 装载地址 |
|---|---|---|---|---|
| 0 | `0x0100` | 主控 MCU 代码 | 15,728,576 | `0x402C0000` |
| 1 | `0x0101` | 多语言字符串 + 字体 | 22,937,536 | `0x427C0000` |
| 2 | `0x0106` | 内容域 [0x00;0x3F] | 2,490,304 | `0x43DA0000` |
| 3 | `0x0104` | 图片（照片文字叠加） | 3,669,952 | `0x44000000` |

### 最有价值的三个发现

1. **尾部"CRC32"其实不是 CRC**——是加法 sum32。这一点让常规 CRC 穷举全部落空。
2. **块 2 的 6-bit 区与 E-PL3(2011) 逐字节相同**（SHA-256 `93c4e558…`）→ 是跨代共享资产，
   **1.8 的 AF 修复不可能在其中**，据此排除了一整条错误方向。
3. **PC 端更新器完全不解析 OE 容器**（全部 updater 二进制搜魔数 `OE\x10\x80` 零命中）
   → 容器由机身 bootloader 解析，混淆还原也在机身侧完成。

---

## 目录导航

```
report/    完整逆向分析报告（v2，含全部字段表、结构体偏移、引用来源）
decoded/   混淆还原后的 4 个块 + 容器元数据 + 全部字符串索引
disasm/    MN103 反汇编样本（入口代码 / 内存映射表 / 镜头信息函数 / 镜头状态机）
firmware/  ★ 原始固件与社区改机归档（1,250 MB；含 SHA-256 清单与还原说明）
evidence/  REA 6.4.0 原始 Evidence JSON（Binwalk 扫描 / Unblob 提取 / PE 资源）
           + af_fix_2018/：AF 修复专题
               ├ af_fix_v22_v23_negative_result.md —— v2.2→v2.3 证伪「修复在镜头 ID 结构」
               ├ af_fix_block_scope.md              —— 双机型复现 + 全块差分（修复只在块 0）
               ├ af_fix_localization.md            —— 排除清单 + 下一步的确切做法
               └ lens_info_af_layout.md            —— LENS_INFO 结构自描述字段图 + mask ROM 边界
           + art_filter/：艺术（创意）滤镜子系统专题
               ├ art_filter_menu_and_ids.md        —— ★ 两套 ID 命名空间 / 13 个模块 / 菜单资源映射
               ├ menu_descriptor_typecode.md       —— ★ 类型码 → mask ROM 描述符机制 + 1 字节补丁配方
               ├ art_filter_address_map.md         —— 完整地址地图 + 新增滤镜/解锁模板
               ├ round28_art_subsystem.md          —— ★ 子系统解剖：类型闸门 / ROM 回调 / 13 个实现
               ├ round29_art_corrected.md          —— ★ 实机更正轮：撤回 C1/C2/C3/D2/D3
               └ round30_art_menu_rename.md        —— ★ ART 菜单项表结构 + 改名补丁
           + patched_community/：社区改机归档的字节级补丁表（解锁功能模板）
               ├ community_patch_table.md          —— ★ 12/12 归档全量补丁表
               └ unlock_semantics.md               —— ★ 社区解锁补丁的语义解码
           + unlock/：社区补丁完整语义 + E-P5 等价落点（第二十一轮）
               ├ community_patch_A_semantics.md    —— ★ 两处改动逐指令解码 + MN10300 编码表
               └ ep5_v1_8_patch_recipe.md          —— ★ E-P5 可执行补丁配方（含效果边界）
patches/    E-P5 v1.8 定点补丁配方（机器可读 JSON + 带校验的施加工具）
scripts/   可复现分析脚本 + Olympus 官方 oly_fw_tools 源码（格式权威定义）
tools/     第三方参考实现（fishcu/oly_fw_analysis 的容器解析器）+ 工具链构建脚本
           + ep5_lens.py / lens_compare.py / fw_diff.py（镜头结构提取与跨版本差分）
           + ghidra/（MN10300 Ghidra 模块部署 + 本项目 GhidraScript）
docs/      PROJECT_CLOSURE.md（★ 项目结项说明：最终状态 / 已验证成果 / 被推翻的结论 / 后续切入点）
           / PROJECT_STATUS.md（现状总表）/ RE_METHOD_PLAYBOOK.md（方法论）/ subsystem_map.md
           / MOD_ROADMAP.md（★ 固件魔改实现路线图：新增滤镜 / LUT 直出 / 计算摄影解锁）
           / HARDWARE_RUNBOOK.md（★ 实机操作手册：卡刷 / 补丁 / 取 mask ROM）
           / external_research.md（GitHub 奥林巴斯逆向项目调研）
reproduce.sh              一键复现：校验 → 解混淆 → 反汇编
PROVENANCE.md             逐项来源、许可与再分发边界
工作日志.md                逐日工作日志（结论、证据、阻塞与下一步）
固件本体说明.md            固件获取与校验说明
```

---

## 2026-10-22 新增：艺术滤镜子系统 / 解锁 / AF 修复定位

### A. 艺术（创意）滤镜：**确认在固件内实现**

块 0 内存在完整 `art_*` 子系统（`evidence/art_filter/art_filter_analysis.md`）：

| 效果 ID | 名称 | pass 管线 |
|---|---|---|
| 10 | `star_light`（星光） | pass1..pass15 + `get_inf` |
| 20 | `pinhole`（针孔） | pass1..pass5 + `set_gainmap` |
| 30 | `frame`（画框） | pass1..pass5 + JPEG 边框处理 |
| 40 | `soft_focus`（柔焦） | 多 pass |
| 50 | `white_edge`（白边） | 多 pass |

门控函数：`art_init` / `art_IsSupportType` / `art_GetFilterType` /
`art_chk_effect` / `art_chk_type_rec`（拍照） / `art_chk_type_mov`（**录像**）。

> `art_chk_type_rec` 与 `art_chk_type_mov` 成对存在 ⇒
> **「某滤镜是否允许用于录像」是一处独立开关**，即奥林巴斯后来用官方固件
> 解锁「电影艺术滤镜」那一类判定。

滤镜 UI 名字在块 1**（UTF-16LE 多语言字符串池），E-P5 照片模式菜单定义带连续资源 ID：
`A03F` Pop Art、`A040` Dramatic Tone、`A041` Soft Focus、`A042` Pale&Light Color、
`A043` Light Tone、`A044` Grainy Film、`A045` Pin Hole、`A046` Diorama、
`A047` Cross Process、`A048` Gentle Sepia。

#### A2. 艺术滤镜子系统完整地址地图（2026-10-22 第七轮，伪代码证据）

见 [`evidence/art_filter/art_filter_address_map.md`](evidence/art_filter/art_filter_address_map.md)。

| 语义 | 地址 |
|---|---|
| 效果 ID 全局 | `0x605FCD3C`（全部 9 处引用集中在 `0x4078844C–0x40789522`） |
| 效果类型全局（拍照/录像） | `0x605FCD40`（值 2 = 拍照） |
| **支持的类型位掩码** | `0x602AEB94` |
| 效果回调指针 | `0x602AEB54` |
| 效果参数区（当前生效） | `0x605FCD44`（312 字节） |
| 效果 50 参数模板 | `0x605FCE7C`（312 字节，恰好相隔 0x138） |
| 拍照参数区 / ROM 源 | `0x605FCA00` / `0x7E5C9809` |
| 录像参数区 / ROM 源 | `0x605FCCC4` / `0x7E5C9B1C` |
| 效果 ID 设置器 / 复位器 | `FUN_407887E0` / `FUN_40789519` |
| 子系统总初始化 | `FUN_407883DD` |
| 按类型初始化 | `FUN_40788616` / `FUN_4078866A` |

**⇒ 两个可直接落地的「新增滤镜」模板：**

- **模板 A（参数覆盖式，最低成本）**：新滤镜 = 312 字节参数块 + **复用既有效果的 pass 管线**。
  实证：`FUN_4078849B` / `FUN_40788562` 中把 `0x605FCE7C` 的 312 字节拷到 `0x605FCD44`，
  再 `FUN_407887E0(10)` 切回效果 10 的管线（效果 50 = 效果 10 + 参数覆盖）。
  **不需要写任何新的 DSP 代码。**
- **模板 B（独立效果）**：新 ID（下一个可用值 60）+ 独立参数块 + 独立 pass + 在初始化序列登记。

**⇒ 「解锁录像艺术滤镜」的三个具体落点：**

1. `0x602AEB94` 类型支持位掩码；
2. `FUN_40788616` 中 `param_1 == 2` 的拍照/录像分支判定；
3. 各效果初始化函数的类型白名单 —— `FUN_4078846D`（star_light）**同时**调用
   `FUN_4078866A(2)` 与 `FUN_4078866A(1)`，说明「只初始化拍照而不初始化录像」
   **正是艺术滤镜被锁的形态**。

> 录像滤镜的参数**本来就存在于机身 mask ROM**（`0x7E5C9B1C`），
> 固件侧只需搬运/使能 ⇒ 属于**可在固件内完成**的解锁。


### B. 工具链：Ghidra 现可原生反汇编 MN1030

`tools/ghidra/README.md` —— 第三方 SLEIGH 模块（`txt231/GhidraMn10300`）
+ Olympus 调用约定（`cmdada/em10-fw`），**与 objdump 基准逐指令一致（77/77，0 差异）**，
识别 **56,984** 个函数（艺术滤镜区 1,423 个）。

### C. 2018-12-18 松下 AF 修复：**已证伪"落在镜头 ID 结构"**

首次拿到**同机型"修复前/后"两版**（xdel.ru 的 E-M5 v2.2 / v2.3）：

| 结构 | v2.2（修复前） | v2.3（含修复） |
|---|---|---|
| 镜头 ID 前缀比较链 | 7 项 | **7 项，完全相同** |
| LENS_INFO 镜头主表 | 106 条 / 105 个唯一 ID | **完全相同** |

⇒ **修复不在镜头 ID 白名单、也不在镜头主表**，而在 AF 控制流程 /
每镜头 AF 参数组 / 镜头 I²C 应答处理。
详见 `evidence/af_fix_2018/af_fix_v22_v23_negative_result.md`。
**第十七轮已把这一结论升级为「地面真值」并进一步收窄落点**：
同一对比在 E-M5 **与 E-PM2 两个机型族**上独立复现，且新增唯一签名
`fcs_lens_mfts_move_lens_ofset_target` 被移除 ⇒ 落点在 `fcs_lens_mfts` 镜头 AF 驱动模块内。
见 `evidence/af_fix_2018/round17_panasonic_fix_matrix_and_localization.md`。

### D. 社区"改机"归档：解锁功能的字节级先例

`evidence/patched_community/patched_community.json` —— xdel.ru 上 13 个社区
patched 归档，与原版固件逐字节差分后得到的**精确补丁表**。
两个反复出现的通用模式：

```
模式 A（12 字节，"解除某项限制"）:
  stock   1c a0 06 c8 14 a0 03 c8 10 a0 08 c8
  patched fc cc 10 00 00 70 60 88 1c df 80 1c

模式 B（2 字节，跳过一处判定）:
  stock   c8 07   ->   cb cb

模式 C（2 字节 ×2，改写跳转）:
  stock   cc 06   ->   90 7e
  stock   20 1c   ->   90 7e
```

出现于 E-M1 II v3.4/v3.6、E-M1 III v1.2、E-M5 III v1.4、E-M5 II v4.1、PEN-F v3.1。
⇒ **这些就是奥林巴斯"解锁功能"在固件里的真实字节级形态**，
是新增滤镜 / 解锁功能最直接的可复用模板。

### E. 本轮新增的否定性结论（重要）

- **`art_*` 字符串无法用于定位代码**：Ghidra 全量扫描 6,488,149 条指令，
  对 art 字符串区（`0x40714000..0x40718000`）**命中 0 条**；
  查询引用管理器，引用数同样为 **0**；裸地址扫描 752 条中仅 2 条偶然命中。
  ⇒ 它们是**残留的符号名表**，记录了子系统词汇表，却不指向实现。
  推论：块 0 的 62,167 条字符串里**只有 1 条**被立即数寻址，
  奥林巴斯固件的块内字符串普遍不能用"搜 `fc <imm32>`"的方式定位。
- **AF 修复不在镜头 ID 结构**（见 C）。
- **Wayback 无"修复前"基线**：5 个域名 / 21,038 URL 全量普查确认，
  2012–2013 代机型每个只存档了最新一版；更新器目录 `/ww/ud2/` 只有说明页。
  ⇒ 修复前基线只能来自 xdel.ru 这类镜像（E-M5 v2.0/v2.1/v2.2 即由此获得）。
- **公开世界不存在"机身侧 4 字节镜头 ID ↔ 镜头型号"对照表**
  （GitHub 仓库/代码搜索、grep.app、Sourcegraph、DuckDuckGo、archive.org 全查）。

---

## 已知未解问题

| 项 | 状态 |
|---|---|
| **1.8 AF 修复的补丁字节** | **第十七轮已收窄到 `fcs_lens_mfts` 镜头 AF 驱动模块**。地面真值差分对（E-PM2 v1.5→v1.6、E-M5 v2.2→v2.3，均**已确认含修复**）显示：① 非代码分区**逐字节完全相同**；② **镜头 ID 前缀比较链修复前后完全一致** ⇒ 旧推断"补丁 = `0xC0F1`/`0xC0E1`"**被证伪**；③ 全固件唯一签名 = **`fcs_lens_mfts_move_lens_ofset_target` 被移除**（E-P5 v1.8 亦 0 命中）。**剩余阻塞**：断言串在固件内无 u32 指针引用，函数体定位机制未解 ⇒ 精确字节坐标仍未定。见 `evidence/af_fix_2018/round17_panasonic_fix_matrix_and_localization.md`。 |
| **艺术滤镜效果注册表**（效果 ID → 处理函数/参数块） | 未解。Ghidra 侧已锁定 3 个候选分派函数（`FUN_4047975c` / `FUN_4048b6d2` / `FUN_4049893c`），但尚未证明哪个是 art 效果表。`art_*` 名字表无引用，无法直接定位。 |
| **滤镜增益表 / 参数表位置** | 未解。块 0 / 块 2 六位加密区 / 机身 mask ROM 三选一未定。 |
| **录像艺术滤镜解锁的确切字节** | 未解。门控函数 `art_chk_type_mov` 的地址尚未确定。 |
| **块 1 多语言资源的菜单定义表** | 部分解。已定位 UTF-16LE 字符串池与 `@A0xx@` 资源 ID（照片模式 A03F–A048），但**"资源 ID → 效果 ID"的对应表未找到**。 |
| **H-ES200 / H-ES50200 的 4 字节镜头 ID** | 未解。固件内无镜头型号名字符串；ID 由镜头经 I²C 应答。公开世界亦无对照表。 |
| **块 2 的 6-bit 编码算法** | 未解。该 blob 与 E-PL3(2011) 逐字节相同，属跨代共享资产。 |
| ROM 描述符表 `0x7E5558E8` | 位于机身 mask ROM，不在固件镜像内。 |
| E-P5 SoC 全貌 | 本文件只含 1 个 MN103 核的代码；`IMG_CPU0_*` 暗示多核，其余核不在本镜像。 |

### `evidence/af_fix_2018/`（1.8 松下镜头 AF 修复专题）

| 文件 | 说明 |
|---|---|
| `model_release_history.json` | 从 Wayback 取回的**官方发布说明页**重建的 28 个型号完整版本沿革（含日期、是否含 H-ES200 条目） |
| `af_fix_cross_model.json` | 6 个固件（E-P5 1.8 / E-P3 1.6 / E-M10 1.4 / E-M10 III 1.2 / E-M5 III 1.1 / E-M1X 2.1）的镜头 ID 前缀比较链 + 厂商码比较表，含块 0 SHA-256 |
| `lens_prefix_chain_E-P5_1.8.txt` | E-P5 1.8 前缀链（`0x403B7965`）反汇编快照 |
| `lens_prefix_chain_E-P3_1.6.txt` | E-P3 v1.6 同一函数（`0x403EFBC5`）反汇编快照，用于逐指令对照 |

对照固件本体**不在本仓库**（版权），用 `scripts/get_one.sh` / `scripts/get_par.sh` 从
Wayback 重新取回后，用 `tools/decode_any.py` 解混淆即可复现上表。

### 根目录脚本

| 文件 | 用途 |
|---|---|
| `reproduce.sh` | 从官方镜像一键复现 `decoded/` 与 `disasm/`，输出与仓库内产物逐字节一致 |
| `tools/build_mn103_objdump.sh` | 自建 GNU objdump 2.45（`--target=mn10300-elf`），产物在 `toolchain/`（已 gitignore） |

### `decoded/`

| 文件 | 说明 |
|---|---|
| `00_0100_402c0020.decoded.bin` | 主体固件代码（MN103） |
| `01_0101_427c0020.decoded.bin` | 语言字符串与字体 |
| `02_0106_43da0020.decoded.bin` | 6-bit 编码区（编码算法仍未解，见下） |
| `03_0104_44000020.decoded.bin` | 8 张 1bpp 文字叠加位图 |
| `manifest.json` | 容器元数据 + 往返校验结果 |
| `strings.jsonl` | 全部可打印字符串（62,167 条，带偏移与运行地址） |
| `leads.jsonl` | 固件/版本/升级相关字符串子集 |

文件名规则：`<块号>_<flags>_<装载地址+0x20>.decoded.bin`。

### `scripts/`

| 文件 | 用途 |
|---|---|
| `oe_container.py` | 容器结构 / 字节普查 / 熵剖面 |
| `part_analysis.py` | 分区头尾分析、LZMA 探测 |
| `payload_profile.py` | payload 结构画像（字节区间分布、16 位值直方图） |
| `record_analysis.py` | 记录步长分析 |
| `record_tables.py` | 解析 16 字节 `(source, length, 0, 0)` 记录表 |
| `crc_and_fields.py` | 头部字段语义 + CRC 穷举（历史过程，已被 sum32 结论取代） |
| `crc_transforms.py` | 字节序/位序变换与 hash 变体（历史过程） |
| `semantic_search.py` | 版本/型号字符串检索 |
| `lens_af_locate.py` | 镜头/AF 相关字符串与结构定位 |
| `xrefs.py` | MN103 绝对寻址交叉引用工具 |
| `get_par.sh` | 从 Wayback 并行分块下载对照机型固件（整文件 GET 会被限流成 4730 B 错误页，须用 Range） |
| `get_one.sh` | 单目标、耐心重试的同类下载器（深度 URL 走 `http://`，`https://` 会间歇性 SSL 失败） |
| `OlympusFw*.hxx` | **Olympus 官方工具源码**——容器格式的权威定义 |
| `EstimateLoadAddress.hxx` | 官方加载地址/字符串扫描辅助 |

### `tools/`

| 文件 | 用途 |
|---|---|
| `oly_container.py` | 容器解析/解混淆（支持 `OE` 与 `OM` 两种块签名），往返校验 |
| `decode_any.py` | 用 `oly_container.py` 解混淆任意机型固件（机型无关） |
| `lens_prefix_chain.py` | 提取「镜头 ID 两字节前缀比较链」的常量集合（跨机型比对用） |
| `maker_code_table.py` | 提取「镜头厂商码比较表」的常量集合 |
| `build_mn103_objdump.sh` | 自建 GNU objdump 2.45（`--target=mn10300-elf`） |
| `patch_diff.py` | 任意两个块 0 的逐字节差异，连续段分组（第二十一轮） |
| `opcode_map.py` | Ghidra 反汇编 + 原始字节对齐，反推 opcode↔助记符表（第二十一轮） |
| `find_movl_imm.py` | 块 0 内精确扫描 `MOV #imm` 立即数（第二十一轮） |
| `find_whitelist_pattern.py` | 跨机型找「镜头 ID 白名单校验」函数的字节模式（第二十一轮） |
| `find_dispatch_by_fingerprint.py` | 按比较链指纹跨机型定位分派函数（第二十一轮） |
| `apply_block_patch.py` | 带原字节校验与前后 SHA-256 的定点补丁工具（第二十一轮） |
| `parse_symbol_dir.py` | 解析块 0 内的「函数目录」（`sx<编号>/` + `**函数名()*`）（第二十轮） |
| `find_lens_dumb_refs.py` | 找 `fcs_lens_mfts_*` 的「哑引用」（无指针引用的字符串）（第二十轮） |
| `find_af_fix_signature.py` | 跨版本比对 AF 函数目录，定位被改名的函数（第二十轮） |
| `omsrv_multifile.py` | MSRV/OMSRV 接口全量重查（10 机型 × 4 模式 × 2 端点）（第二十轮） |

---

## 2026-10-23 新增：解锁落点的确定化 + 社区补丁语义解码

### A. 社区「解锁」补丁的**语义**（首次读出，而非只是字节）

把**已打补丁的** E-M1 III v1.2 块 0 单独导入 Ghidra 并与原版逐指令对照：

```c
/* 原版   */ if (id==6||3||8||9) *p = 0x6cc;
             else if (id==4)     *p = 0x1c20;
             else { 报错 }

/* 补丁后 */ *p = 0x70000010;     /* 无条件 */
```

⇒ **社区改机的「解锁」= 把一个「按模式 ID 取值/分派」的 switch 整体替换成常量返回**
（12 字节**等长**覆盖，不需要移动任何代码）。
这是本项目可复用的**解锁手术模板**。

完整分析：[`evidence/patched_community/unlock_semantics.md`](evidence/patched_community/unlock_semantics.md)

### B. 12/12 个社区归档全部解出，补丁模式表补全

- 阻塞原因：`7zr.exe` **不含 RAR 解码器**；完整版 `7z_full/7z.exe` 才有。
- **模式 A（12 字节）覆盖 9 个机型**，并发现两个比较常量变体：

| 变体 | stock → patched | 机型 |
|---|---|---|
| A1 | `1c a0 06 c8 14 a0 03 c8 10 a0 08 c8` → `fc cc 10 00 00 70 60 88 1c df 80 1c` | E-M1 II v3.0/v3.4、E-M1 III v1.2、E-M5 III v1.4、E-M10 III v1.2、E-PL9 v1.1 |
| A2 | `1c a0 06 c8 0c a0 03 c8 08 a0 04 c8` → `fc cc 10 00 00 70 60 88 1c df 80 08` | E-M10 II v1.3/v1.4、E-M1 v4.6 |

- **模式 B**（`c8 07 → cb cb`）覆盖 8 个机型；**模式 C**（2×2 字节）覆盖 2 个机型。
- **新观察**：E-M10 II v1.3/v1.4 **只有模式 A、没有模式 B** ⇒ A/B/C 是三个独立开关。

完整表：[`evidence/patched_community/community_patch_table.md`](evidence/patched_community/community_patch_table.md)

### C. ★「录像艺术滤镜只 4 项」的落点：类型码 → mask ROM 描述符

| 事实 | 证据 |
|---|---|
| 照片艺术菜单 = 资源 ID `A03F`–`A048`（连续 **10** 项） | 块 1 UTF-16 整池解析 |
| **录像艺术菜单 = 资源 ID `A042`–`A045`（只有 4 项）** | 同上 |
| 菜单项清单在**机身 mask ROM** | 块 0 的「UI 资源描述符表」99 条全部指向 `0x7E…` |
| **但「用哪一份清单」由块 0 的 1 个字节决定** | `mode_state + 0x6B` → `FUN_403ED4B4` 解码成 0..6 规范码 → 6 个平行函数返回**不同**的 mask ROM 描述符 |
| 9 个写入点里**只有 1 个**选到另一张描述符 | `FUN_405731F7` 写 raw `4` → 规范码 2 → `0x7E452BE4`；其余 8 个写 0/2/3 → 规范码 0 → `0x7E452BDC` |

⇒ **★ 单字节补丁位置**：`FUN_405731F7`（`rt 0x405731F7`）末尾的

```c
*(undefined1 *)(param_1[0x18] + 0x6b) = 4;      /* ← 改成 0 即改用另一张描述符 */
```

⇒ **推断**（待实机证实）：把 `4` 改成 `0`，录像艺术滤镜菜单就应从 4 项变成 10 项。

完整分析：[`evidence/art_filter/menu_descriptor_typecode.md`](evidence/art_filter/menu_descriptor_typecode.md)

### D. 艺术滤镜的 ID 体系与菜单资源映射

- **13 个实现模块、两套 ID 命名空间**（任务名里直接带 ID，跨机型跨版本稳定）：
  `art_effect_10/20/30/40/50`（star_light/pinhole/frame/soft_focus/white_edge）
  与 `art_filter_06/09/0E/14/19/1C/1D/21`（rough_monochrome/diorama/gentle_sepia/
  dramatic_tone/artclearline/mirror/composite/pastel_art）。
- 另有 **3 张互不相同的名字集合**：`MODE_EXPOSE_*`（22 项创意模式 + 9 项场景模式）、
  `COLORTONE_*`（12 项艺术滤镜 + 7 项基础色彩模式，**3 份不同顺序**，其中一份是录像侧重排）。
- **滤镜「子 ID → 处理函数」的分派表在 mask ROM `0x7E897CF4`**（16 槽 × 8 字节，
  按 `id & 0xF` 索引）⇒ 块 0 里只有实现，"还有哪些 ID 可用"要靠实机 dump 全知。

完整分析：[`evidence/art_filter/art_filter_menu_and_ids.md`](evidence/art_filter/art_filter_menu_and_ids.md)
### H. ★ 跨机型菜单图谱：「录像 10 项」原厂确实做过

跨 11 份已解码块 1 统计艺术滤镜的**菜单资源 ID 段**：

- **照片艺术菜单 = 固定 10 项**，所有机型名字与顺序完全一致
  （Pop Art / Dramatic Tone / Soft Focus / Pale&Light Color / Light Tone /
  Grainy Film / Pin Hole / Diorama / Cross Process / Gentle Sepia），
  只是 ID 段随机型平移（多数机型 `A032`–`A03B`，**E-P5 是 `A03F`–`A048`**）。
- **录像艺术菜单项数逐机型不同**：

| 机型 | 录像段 | 项数 |
|---|---|---|
| E-M1 II v3.0 / E-M5 III v1.4 / E-M10 III v1.2 / E-M1 III v1.2 | `A073`/`A062`/`A05A`/`A073` 起 | **10** |
| E-M5 II v4.1 / E-M10 II v1.4 | `A041`–`A045` | 5 |
| **E-P5 v1.8** / E-M1 v4.6 | `A042`–`A045` | **4** |

⇒ **「录像 10 项艺术滤镜」是原厂做得到的功能**；
E-P5 的 4 项是**机型配置**，不是产品线上限。
⇒ 而且 E-P5 块 1 里**那 10 个名字的字符串本来就全在**（照片段 `A03F`–`A048`），
缺的只是录像菜单对它们的引用。
⇒ 目标②的成败**收窄到两个 4 字节地址**：mask ROM 的
`0x7E452BDC` / `0x7E452BE4` 两张描述符里，ID 列表是否独立。

完整分析：[`evidence/art_filter/cross_model_art_menu_map.md`](evidence/art_filter/cross_model_art_menu_map.md)
### I. ★ 艺术滤镜在 `.BIN` 内的可见性边界

| 检验 | 结果 |
|---|---|
| 艺术滤镜字符串在块 0 内的引用 | **0**（立即数 / 指针表 / 基址+位移 三法皆无） |
| 「子 ID → 处理函数」分派表 | **mask ROM `0x7E897CF4`**（16 槽 × 8 B，按 `id & 0x0F` 索引） |
| 拍照/录像参数装载函数的调用者 | **只有 2 个**（通用 + star_light 专用），各自又只有 2 个调用者 |

⇒ **块 0 内没有「逐滤镜初始化」这层代码**，
所以「逐滤镜判定录像形态是否被锁」在 `.BIN` 层面**做不出来**。
⇒ **`.BIN` 层面能给艺术滤镜做的，只剩「换一张 mask ROM 里已有的清单」**：
`FUN_407731F7` 的 `+0x6B` 类型码 **1 字节**。

**附带结构**：mask ROM 里的菜单描述符**每个只有 4 字节**
（`0x7E452B30`–`0x7E452BFC` 连续 52 项，4 字节步长，被 6 个平行选择函数各取一项），
⇒ **「照片 10 项 / 录像 4 项」就写在这 8 个字节里**
⇒ 拿到 mask ROM 的需求从「13 MB 映像」压缩到「**8 个字节**」。

完整分析：[`evidence/art_filter/art_filter_block0_visibility.md`](evidence/art_filter/art_filter_block0_visibility.md)



### E. AF 修复（2018-12-18 松下镜头）的落点收窄

- 固件自带调试转储把 **`LENS_INFO` 结构逐字段打印**出来 ⇒ 直接得到 20 个子结构
  （`LENS_INFO_AF_CON` / `_IS` / `_LAF` / `_AF` / `_DIST` / `_DISTORTION` / `_SHADING` /
  `_MAKERNOTE` / `_FOURTHIRDS` / `_EZ` / `_PRIVATE` / `_LENS_OIS` / `_ENABLE` /
  `_CHARACTER(_ZM)` / `_STATE` / `_ALL_DATA` / `_CURRENT_CONSUMPTION` / `_RESERVED` …）。
- 每镜头 AF 参数挂在 **`LENS_INFO_LAF.af_data_pos[%d]`**，而周边 6 张表**全部指向 mask ROM**
  ⇒ **参数本体改不了** ⇒ AF 修复只可能是"改代码行为 / 改选哪一组参数"。

完整分析：[`evidence/af_fix_2018/lens_info_af_layout.md`](evidence/af_fix_2018/lens_info_af_layout.md)

### F. ★ 艺术滤镜的每一份数据在哪 —— 「新增滤镜」在 `.BIN` 层面被判为不可行

| 数据 | 位置 | `.BIN` 能改？ |
|---|---|---|
| 像素算法 | 机身 mask ROM | ❌ |
| 调校参数（312 B 源） | mask ROM `0x7E5C9809` / `0x7E8973D0` | ❌（但可改「用哪一组」的指针） |
| 滤镜分派表（16 槽） | mask ROM `0x7E897CF4` | ❌ |
| 菜单描述符（照片 10 项 / 录像 4 项） | mask ROM `0x7E452BDC` / `0x7E452BE4` | ❌ |
| 色调 / 对比度曲线 | **E-P5 四个块里都没有** | ❌ |
| 菜单项**显示文字** | 块 1 | ✅（等长替换） |

**三项支撑普查**：

1. **块 1 的 70 项资源**：逐项做内容画像（熵 / 可打印比 / UTF-16 串数 / 数值表特征），
   `art` `filter` `tone` `lut` `curve` `gamma` `color` 等关键词 **0 命中**；
2. **E-M10 II v1.4 的 `kind 0x106` 资源容器**：定位到 40 条资源目录，
   其中 **#30–#39 是 10 个等长 41,472 B 的 u16 色调曲线表**（32 B 零头 + 钟形曲线）——
   说明**新机型确实把创作曲线放进了 `.BIN`**；但把它的特征字节拿到 **E-P5 四个块里搜，0 命中**；
3. **全部固件的块装载地址普查**：50 个映像 / 245 块 / 59 个不同地址，
   **没有一个落在 `0x7Exxxxxx`** ⇒ mask ROM 映像不由任何一家的 `.BIN` 承载。

⇒ **结论**：`.BIN` 层面能做的极限是「用 ROM 里已有的另一组参数做变体」（1 个 4 字节立即数）；
**新增算法 / 新参数 / 新曲线 / 新菜单项都需要 mask ROM**。
⇒ 项目的三个目标（AF 修复 / 录像菜单多 6 项 / 新增滤镜）因此**被同一个东西卡住** ——
**机身 mask ROM 映像**，路线图见 [`docs/ROADMAP_NEXT.md`](docs/ROADMAP_NEXT.md)。

### G. 跨代修正：`art_filter_<HH>` 命名不是产品线通用

扫 33 个已解码块 0：`art_effect_<NN>` / `art_filter_<HH>` 这套「ID 编进任务名」的编号体系
**只存在于 2012–2013 代**（E-M5 v2.2/v2.3、E-P5 v1.8、E-PM2 v1.5/v1.6）；
2014+ 机型（E-M1 II/III、E-M5 II/III、E-M10 II/III、E-M1 v4.6、E-PL9、PEN-F）
**完全没有**这套命名（只有 `COLORTONE_*` 名单，23–25 项）。
⇒ **「从别的机型搬一个滤镜实现过来」在 2014+ 机型上没有同名锚点可搬。**

---

## 2026-10-23 新增（第十七轮）：松下 AF 修复的官方矩阵 + **地面真值差分对** + **镜头 ID 链证伪**

> 证据：[`evidence/af_fix_2018/round17_panasonic_fix_matrix_and_localization.md`](evidence/af_fix_2018/round17_panasonic_fix_matrix_and_localization.md)
> （机读 `round17_summary.json`；官方发布说明存档 `firmware/notes/release_notes/`，16 页）

### A. 松下 AF 修复共**三波**，2018-12-18 是**九机联合发布日**

| 发布日 | 机型（版本） |
|---|---|
| 2018-02-28 | E-M5 II v4.0、E-M1 II v2.0（仅 H-ES200） |
| 2018-05-10 | E-P7 v1.4、E-M10 II v1.3、E-M10 III v1.1（H-ES200 + H-ES50200） |
| **2018-12-18** | **E-P3 v1.6、E-PL3 v1.6、E-PM1 v1.6、E-M5 v2.3、E-PL5 v1.6、E-PM2 v1.6、E-P5 v1.8、E-PL6 v1.4、E-M10 v1.4** |

⇒ **目标本体 E-P5 v1.8 确属该修复波**，项目日期前提成立。
⇒ ⚠️ 上一轮选的差分对 **E-M10 II v1.3→v1.4 选错了版本边界**：
v1.3 才是修复版，v1.4 是"SD 卡 / LIVE TIME 稳定性"⇒ 该对已作废。

### B. ★ 地面真值差分对：**修复前 / 修复后本地已有**

`firmware/pre_fix/` 里已有**两个独立机型族**的前后版本：

| 差分对 | 块 0 差异 | 非代码分区（0x101/0x104/0x106/0x107） |
|---|---|---|
| E-PM2 v1.5.0.1 → v1.6.0.0 | 20.98% | **全部逐字节完全相同** |
| E-M5 v2.2.0.2 → v2.3.0.0 | 23.45% | **全部逐字节完全相同** |

⇒ **AF 修复不在数据分区、不在资源容器**，落点必在**代码块 0** 内。

### C. ★ 镜头 ID 比较链修复前后**完全一致** ⇒ 证伪上一轮推断

| 固件 | 高字节 | 次字节 |
|---|---|---|
| E-PM2 v1.5（修复前） | `C1 C0 81` | `80 00 F1 E1 80 F1 E3 F1 28` |
| E-PM2 v1.6（修复后） | `C1 C0 81` | `80 00 F1 E1 80 F1 E3 F1 28` |
| E-P5 v1.8（目标） | `C1 C0 81` | `39 80 00 F1 E1 80 F1 E3 F1 28 39` |

⇒ **上一轮"候选补丁字节 = `0xC0F1` / `0xC0E1`"被证伪**（修复前就存在）。
⇒ 修复不是"把松下镜头加进 ID 白名单"，而是**改变对既有镜头 ID 的处理行为**。

### D. ★ 唯一可复现签名：`fcs_lens_mfts_move_lens_ofset_target`

| 固件 | 命中 |
|---|---|
| E-PM2 v1.5（修复前） / v1.6（修复后） | **1 / 0** |
| E-M5 v2.2（修复前） / v2.3（修复后） | **1 / 0** |
| **E-PL6 v1.4（修复后，新取）** | **0** |
| **E-M10 v1.4（修复后，新取；不同平台代）** | **0** |
| **E-P5 v1.8（目标本体）** | **0** |

全固件标识符集合差分中，这是**唯一**一条差异（E-PM2 6,806→6,805；E-M5 6,547→6,546）。
**四个独立机型族**给出同一签名，其中 E-M10 v1.4 属**不同平台代**（3 块 / 块 0 18.9 MB）
⇒ 该签名**跨平台代成立**，是平台级组件行为。
⇒ **AF 修复落点收窄到 `fcs_lens_mfts`（镜头 AF 驱动）模块**，
形态是 `move_lens_ofset_target()`（带 AF 目标偏移的镜头移动）被**移除或合并**。

### E. 官方服务器协议现状

`POST https://fw01.om-digitalsolutions.net/ww_inform/fcache.do` **仍在线**，
返回**带签名**的固件直链（`?Expires=&Signature=&Key-Pair-Id=`，有效期约 3 分钟）——
**这解释了历史上"官方直链 403"的真正原因**：未签名路径被 CloudFront 拦（`MissingKey`）。
请求体关键点：**`<hard_code>` 必须是 16 字符** `OLYE` + 机型码**前 3 位** + 9 个 `0`。
但全参数扫描表明该接口**只提供最新版**；签名与路径绑定（换文件名即 403）。
旧 `indexNN a.html` 页全在但**只有发布说明**；Wayback 每机型只存最新版；xdel.ru 被 DNS sinkhole。
⇒ **历史版本固件公网已不可得**，只能靠 `pre_fix/` 已有样本做差分。

**双源互证 + 三重校验**：OMSRV 返回的 `up_date` 字段是**第二个独立官方源**，
9 个 2018-12-18 机型逐一查询**全部 = `2018/12/18`**，与发布说明页完全一致；
用签名直链取回的 E-PL6 v1.4 / E-M10 v1.4，其 SHA-256 与 MANIFEST、仓库 git blob **三者一致**
⇒ 官方服务器 / 仓库清单 / 仓库实体互证。

> 用法：`tools/omsrv_sweep.py --models 1080,1120,1130 [--download DIR]`

### F. 代码块差异 ≈ 地址重定位，不是语义改动

E-PM2 v1.5→v1.6 块 0 差异按指令字段分类：2 字节指令字段 48%、`mov` 立即数 11%、
`call` 相对偏移 10%、6 字节 `fc` 32 位立即数 8%、**真数据区仅 1%**；
区域级判定显示主位移 `+16 / +684 / +648`，唯一"无对应内容"的 57,504 B 大区
经反汇编查明是 `movbu d0,(0x605CD2xx)` 的 **RAM 地址 +0x10 位移**（写入值序列相同）。

---

## 2026-10-24 新增（第二十一轮）：社区补丁两处改动的**完整语义解码** + E-P5 等价落点

> 这是「**解锁被锁住的功能**」这个目标第一次拿到**确切、可执行**的答案。
> 完整文档：[`evidence/unlock/community_patch_A_semantics.md`](evidence/unlock/community_patch_A_semantics.md)、
> [`evidence/unlock/ep5_v1_8_patch_recipe.md`](evidence/unlock/ep5_v1_8_patch_recipe.md)

### A. ★ 社区「模式 A」补丁 = **两处**改动，作用已逐指令确认

| 改动 | 位置 | 原语义 | 作用 |
|---|---|---|---|
| **① 12 B** | E-M1 III `0x40B232ED` | `FUN_40b232ec(uint *out, short step)`：`step ∈ {6,3,8,9}` → `*out = 0x6CC`(1740)；`step == 4` → `*out = 0x1C20`(7200) | **解除 AF 镜头驱动步数上限**（补丁写死 `0x70000010`） |
| **② 2 B** | E-M1 III `0x40E77430` | `FUN_40e773c9`：镜头 24 bit ID 与白名单表比对，**表尾哨兵 `0xFFFFFFFF` ⇒ 判「未识别」** | **解除镜头 ID 白名单校验**（`c8 07` = `BEQ` → `cb cb` = **2×NOP**） |

- 【观察】`0xCB` = `NOP`，在 E-P5 工程 97 132 条指令上统计确认。
- 【观察】补丁归档的块 0 与原版**只差这 2 处**，已在 E-M1 III v1.2 / E-M1 II v3.4 / v3.6 / E-M1 v4.6 上逐字节核验。
- 【推断】改动 ① 让 `min(cap, 计数)` 的钳位恒取计数 ⇒ **AF 行程不再被 1740/7200 步卡住**。

### B. ★ E-P5 v1.8 的等价实现已定位（`FUN_4058A207`）

24 字节比较链指纹在 6 个社区机型里各唯一命中，**在 E-P5 命中 0 处**（E-P5 把这段逻辑内联进了更大的函数）。
改用**标量常量 + 调用图**定位（新脚本 `tools/ghidra/Mn103FindScalarConst.java`，
在 E-M1 III 上唯一命中 `FUN_40b232ec` 作为方法学自检），在 E-P5 上唯一命中：

**`FUN_4058A207`** @ `0x4058A207`（块内文件偏移 `0x2CA207`）

| 证据 | 内容 |
|---|---|
| 同一 step 编号 | `{6, 3, 4}`（社区机型为 `{6,3,8,9}` / `{4}`） |
| 同一上限常量 | `0x6CC`(1740) / `0x1C20`(7200) |
| 同一钳位结构 | `cap = min(cap, (0x800000 − thr)/(cnt+base))`；`out = min(cap, (param2 − thr)/(cnt+base))` |
| 唯一调用者 | `FUN_40589970`（CALL @ `0x4058998B`，上下文同样有 `CMP 0x3,D0`） |
| 额外信息 | 引用 mask ROM `0x7E503C78 / 87 / A5 / C6 / E3 / F2` |

### C. ★ E-P5 补丁配方（已校验，待实机验证）

| 名称 | 运行地址 | 块内文件偏移 | 原字节 | 改为 |
|---|---|---|---|---|
| `cap-0x6cc` | `0x4058A31F` | `0x2CA31F` | `27 cc 06` | `27 ff ff` |
| `cap-0x1c20` | `0x4058A2DF` | `0x2CA2DF` | `27 20 1c` | `27 ff ff` |

机器可读配方 `patches/ep5_v1_8_af_unlock.json`，
工具 `tools/apply_block_patch.py`（逐处校验原字节、不符即拒、输出前后 SHA-256）：

```sh
python tools/apply_block_patch.py --blk0 decoded/00_0100_402c0020.decoded.bin \
    --recipe patches/ep5_v1_8_af_unlock.json
```

- before SHA-256 `dfe255e4d5a4332…` → after `1d6719bc93b8d6cb…`
- 【推断】**诚实边界**：E-P5 另有量程公式 `(0x800000 − thr)/(cnt+base)` 在多数分支上才是真瓶颈，
  这 6 字节**只对 `step == 3` 分支有实际增益**（1740 → 2363 / 2977）；
  要彻底复刻社区补丁的「无上限」还需改 `0x800000`，但 `steps × 0x1e` 存 u32 ⇒ 溢出风险，必须实机验证。
- 【未知】E-P5 里「镜头 ID 白名单校验」的对应函数**尚未定位**（结构与社区机型不同）。

### D. 附带产出：MN10300 编码速查表（可复用）

| 编码 | 助记符 |
|---|---|
| `2c XX XX` | `MOV #imm16, D0` |
| `27 XX XX` | `MOV #imm16, A3` |
| `fc cc/cc/ce/dc …` | `MOV #imm32, D0/D1/D2/A0` |
| `a0 XX` / `a1` | `CMP #XX, D0` / `CMP D0, D1` |
| `c8 XX` / `c9 XX` / `ca XX` | `BEQ` / `BNE` / `BRA`（位移相对本指令地址） |
| **`cb`** | **`NOP`** |
| `71` / `80 01` / `f8 92 04` | `MOV (A1),D0` / `MOV 0x1,D0` / `MOVBU D0,(0x4,SP)` |

> **坐标约定更正**：Ghidra / 运行地址 = 块内文件偏移 + **块基址**（E-P5 = `0x402C0000`），
> 比容器规范地址低 `0x20`；各机型块基址表见 `evidence/unlock/community_patch_A_semantics.md` §1。

---

## 2026-10-24 新增（第二十二轮）：**mask ROM 依赖清单 R1–R12** + 镜头白名单穷尽性排查

> 完整文档：[`evidence/unlock/round22_maskrom_requirements_and_lensid.md`](evidence/unlock/round22_maskrom_requirements_and_lensid.md)

### A. ★ E-P5 v1.8 **没有**「镜头 ID 白名单」这道校验

社区补丁的「改动 2」位于镜头 ID 白名单校验函数里（拷 48 字节 ROM 表 → 线性搜索 → 命中哨兵 `0xFFFFFFFF` 判「未识别」）。
在 E-P5 v1.8 上用 **8 条路径**搜索（16 字节上下文 / 完整指令序列 / 4 条松模式 / 哨兵比较紧邻分支 /
0x30 字节 ROM 拷贝循环模板 / 24 位 ID 拼装序列），**全部落空**；
同一套脚本在 E-M1 III 上精确命中（方法学自检通过）。

- 【观察】E-M1 III 的白名单表在 **mask ROM `0x6079E3A9`**，不在任何 `.BIN` 块内。
- 【推断】⇒ **社区补丁的「改动 2」在 E-P5 上没有对应物** ⇒ E-P5 不会「换了副厂镜头就不认」。
  对目标②而言这是好消息：E-P5 需要的只有改动 1（AF 步数上限）。

### B. ★ mask ROM 依赖清单（拿到 ROM dump 后的验收清单）

共 **12 组**（R1–R12），每条都注明「块 0 侧怎么用 / 改了会怎样 / 读了能定论什么」：

| 规范码 | 地址 | 内容 |
|---|---|---|
| **R1 / R2** | **`0x7E452BDC` / `0x7E452BE4`** | 照片 / 录像侧菜单描述符 —— **「10 项 vs 4 项」是不是就在这 8 个字节里** |
| R3 | `0x7E452B30–0x7E452BFC` | 52 项 × 4 B 描述符族 |
| R4 / R5 | `0x7E5C9809` / `0x7E5C9B1C` | 拍照 / 录像效果参数源 |
| R6 | `0x7E5C9D1E` / `0x7E5C9E0E` | 类型 1（拍照）/ 类型 2（录像）装载源 |
| R7 | `0x7E5C913E`…`0x7E5C9194` | 9–10 个效果参数块（默认块 = `0x7E5C9194`） |
| R8 | `0x7E897CF4` | 16 槽「子 ID → 处理函数」分派表 |
| R9 | `0x7E8973D0` | 录像参数源 |
| R10 | `0x7E503C78/87/A5/C6/E3/F2` | AF 参数表与错误串 |
| **R11 / R12** | **`0x7E429774` / `0x7E429540`** | **本轮新发现**：6 项 `{u32 ID, u32 ptr}` 参数表 |

### C. 第二套「块 0 侧 ID + mask ROM 侧参数」架构（本轮新发现）

`FUN_403A62B1`（`0x403A62B1`）：用 RAM 里的 32 位 ID（`0x6052695C`）去
mask ROM `0x7E429774` 的 6 项表里查，命中则把该项的参数数组拷到 RAM `0x60528912`。
**同一段查表循环在 E-P5 / E-M5 v2.2·v2.3 / E-M10 v2.3 / E-PM2 v1.5·v1.6 全部存在**（表地址随机型不同）
⇒ 这是奥记的**通用架构**，也与艺术滤镜的「20 槽表在块 0、参数块在 ROM」同源。

### D. AF 步数上限效果表改为**可复现脚本**

`tools/af_cap_effect.py` 复算 9 个分支：抬 `cap` **只对 `step == 3` 有实际增益**（最多 +71%），
其余分支被量程公式 `(0x800000 − thr)/(cnt + base)` 卡住；
溢出参考 `steps × 0x1E` 存 u32 ⇒ `steps ≤ 143 165 576`，返回值 `steps × 600`（int）⇒ `steps ≤ 3 579 139`。

---

## 2026-10-24 新增（第二十三轮）：**官方通道穷尽关闭** + **mask ROM dump 流水线**

> 完整文档：[`evidence/unlock/round23_official_channels_closed_and_rom_pipeline.md`](evidence/unlock/round23_official_channels_closed_and_rom_pipeline.md)

### A. 通道 B（OMSRV）**穷尽关闭**

2025-12 起 OM 改了下载方式：直链 `.BIN` 须先向 `fw01.om-digitalsolutions.net/ww_inform/fcache.do`
提交 XML 换签名 URL ⇒ **所有官方固件分发都走这一个接口**。
新工具 `tools/omsrv_toolprobe.py` 系统性变化 **8 个非机型字段、41 组**：

【观察】**40 组返回且仅返回 1 个文件** `OLY_E_108_1800_0000_0000.BIN`（44,826,624 B）；
`application=` 为空 → 服务端报 `error_code=20`（字段**确实被校验**，但**不因此多返回文件**）；
`firmware_version=00001800/00002000` → `file_name` 为空（只发最新版）。
附带发现：`language=CHS` 时签名 URL 主机变成 `cameras.om-digitalsolutions.cn`（中国镜像）。

### B. 通道 D（官方更新器资源）**关闭**

【观察】更新器直链与 7 组候选路径**全部 404**；Wayback CDX 全量 21,038 条 URL 中无 E-P5 更新器。
即使拿到（第十七轮拿到过）：`.rsrc` 唯一巨型资源 15,996,237 B MSCF → 2016 年通用安装包，**无 ROM**。

### C. ★ 一个决定性推论

> **若机身 mask ROM 可升级，它必然出现在 `.BIN` 里。**
> 官方唯一交付物是 `.BIN`（A/B 已穷尽）；50 映像 / 245 块 / 59 装载地址 **0 个落在 `0x7Exxxxxx`**；
> 块 0 内最长有意义匹配段 255,778 B ≪ ROM 密集区 ≈ 13.4 MB。
> ⇒ **ROM 是出厂烧录的，任何软件渠道都拿不到** ⇒ 只剩实机 dump。

### D. ★ 把卡点变成一条命令

`tools/rom_fill_report.py`：读入 mask ROM dump（默认基址 `0x7E000000`、16 MB），
按 R1–R12 清单**逐条读出并解释**（含 R11/R12 跟随指针读参数数组），输出 SHA-256 与覆盖范围。
已用 **16 MB 合成 ROM 自测通过**。附带发现：**R1 / R2 就是 52 项描述符族的第 43 / 45 项**。

```sh
python tools/rom_fill_report.py --rom maskrom.bin --rom-base 0x7E000000
```

---

## 2026-10-24 新增（第二十五轮）：★ ROM 侧艺术效果全清单 + 魔改实现路线图

> 完整文档：[`docs/MOD_ROADMAP.md`](docs/MOD_ROADMAP.md)

### A. ★ ROM 里到底实现了哪些艺术效果（菜单没露出来的就是可解锁的）

【观察】块 0 字符串池里有 **752 个 `art_*` 名字**（带 `in`/`out` 标记与 `.c` 源文件名），
这是**随主控固件下发的 ROM 侧图像引擎函数名表**。由此得到 ROM 里实现的滤镜效果：

| ROM ID | 名字 | E-P5 菜单 |
|---|---|---|
| `0x10` | `art_effect_10_star_light`（星芒，15 个 pass） | ❌ **隐藏** |
| `0x20` | `art_effect_20_pinhole` | ✅ Pin Hole |
| `0x30` | `art_effect_30_frame`（边框） | ❌ **隐藏** |
| `0x40` | `art_effect_40_soft_focus` | ✅ Soft Focus |
| `0x50` | `art_effect_50_white_edge`（白边） | ❌ **隐藏** |
| `0x06` | `art_filter_06_rough_monochrome` | ✅ Grainy Film |
| `0x09` | `art_filter_09_diorama` | ✅ Diorama |
| `0x0E` | `art_filter_0e_gentle_sepia` | ✅ Gentle Sepia |
| `0x14` | `art_filter_14_dramatic_tone` | ✅ Dramatic Tone |
| `0x19` | `art_filter_19_artclearline`（去线条） | ❌ **隐藏** |
| `0x1C` | `art_filter_1c_mirror` | ✅ Cross Process |
| `0x1D` | `art_filter_1d_composite` | ✅ Pop Art |
| `0x21` | `art_filter_21_pastel_art`（粉彩，**2016 后机型才上市**） | ❌ **隐藏** |
| — | `art_stl2ycc` / `art_stl2ycc2` | ✅ Pale&Light / Light Tone |

⇒ **ROM 里 15 个具 ID 效果，E-P5 菜单只暴露 10 个；5 个是白送的弹药。**

### B. ★ 一个必须纠正的旧结论

【方法错误】第 20 轮「艺术滤镜字符串在块 0 内 0 引用 ⇒ 实现在 ROM」——**这个搜索方法本身无效**：
块 0 的字符串**不以绝对地址立即数出现**，而是「基址 + 索引」经查表助手取用 + 字符串驻留表按 hash 查
（已用 `art_white_edge_pass_err` 的唯一一处引用验证字节形态）。
本轮的 ROM API 清单正是用正确方法得到的替代证据。

### C. 六条改造路线（详见 `docs/MOD_ROADMAP.md`）

| 路线 | 内容 | 状态 |
|---|---|---|
| **R-1** | 解锁 5 个隐藏滤镜（星芒/边框/白边/去线条/粉彩） | 需 ROM dump |
| **R-2** | 录像形态解锁（照片 10 项 → 录像 10 项） | 需 ROM dump（细筛在 ROM） |
| **R-3** | AF 驱动步数上限解除 | ✅ **配方已验证**（6 字节） |
| **R-4** | **ROM 可写 → 自制 LUT 直出** | 一次 `memload` 回读实验即可判定 |
| **R-5** | 计算摄影限制常量分诊 | 已扫出 89,295 个比较点，待按子系统收敛 |
| **R-6** | 取 mask ROM（`memdump` 通道） | 工具就绪，入口待定位 |

### D. 不变砖的保证

只做**等长覆盖**、**命中数必须唯一**、**块校验和自动重算**、**不碰块头/块尾元数据**、
**保留官方原版可回刷**、**改过的固件不入库（只留配方+工具）**。

---

## 复现

一键复现（校验源文件 → 解混淆 → 往返与校验和验证 → 反汇编）：

```sh
bash reproduce.sh /path/to/OLY_E_108_1800_0000_0000.BIN
# 期望输出：
#   source SHA-256 OK: cc59a4e1…b5cfd
#   roundtrip_identical: True
#   blocks verified: 4/4 (sum32)
```

`reproduce.sh` 生成的 `decoded/` 与 `disasm/` 与本仓库内已提交的产物**逐字节一致**。
固件本体见 [`firmware/`](firmware/)（已收录）或按 [`PROVENANCE.md`](PROVENANCE.md) §2 自行获取。

### 1. 解混淆

```sh
python3 tools/oly_container.py <OLY_E_108_1800_0000_0000.BIN> --out decoded/
# 校验：roundtrip_identical == true，四块 checksum_valid == true
```

### 2. 构建 MN103 反汇编器

系统 binutils 2.38 已移除 mn10300 后端，需自建：

```sh
bash tools/build_mn103_objdump.sh
./toolchain/binutils/objdump --version          # GNU objdump 2.45
./toolchain/binutils/objdump -i | grep mn103    # 需含 mn10300 + binary
```

### 3. 反汇编

```sh
toolchain/binutils/objdump -b binary -m mn10300 -D -z --insn-width=16 \
  --adjust-vma=0x402C0000 --start-address=0x402C0000 --stop-address=0x402C0400 \
  decoded/00_0100_402c0020.decoded.bin
```

`--insn-width=16` 是 MN103 必需项（默认 32 位会错位）。

---

## 已知未解问题（旧版，已被上方 2026-10-22 章节取代）

> ⚠️ 下列「1.8 AF 修复落点在比较链」的结论**已被 2026-10-22 的 v2.2→v2.3 差分证伪**，
> 请以本文档上方「已知未解问题」表格为准。保留原文以留痕。

| 项 | 状态 |
|---|---|
| **1.8 AF 修复的补丁字节** | **落点已收敛到 1 个比较链**：E-P5 1.8 块 0 的「镜头 ID 两字节前缀比较链」`0x403B7989`（7 对 `{C1:80, C1:00, C0:F1, C0:E1, 80:F1, 81:E3, 81:F1}`）。跨机型对照（E-P3 v1.6 同日同修复，链长 4 对）推出**候选补丁字节 = `0xC0F1` / `0xC0E1` 两项**（推断）。仍缺「修复前」基线：Wayback 未存档这 9 个机型的 2018-12-18 之前任何版本（E-P5 v1.7 官方沿革存在但本体未被抓取，官方直链 403），无法做同代码族前后差分。详见报告 §5.5。 |
| **H-ES200 / H-ES50200 的 4 字节镜头 ID** | 未解。固件内无镜头型号名字符串；ID 由镜头经 I²C 应答，型号↔ID 对应表在 mask ROM 或镜头内部。 |
| **块 2 的 6-bit 编码算法** | 未解。该 blob 与 E-PL3(2011) 逐字节相同，属跨代共享资产；E-PL3、E-M1 III、fishcu、oly_fw_tools 四个独立项目均未解开。 |
| ROM 描述符表 `0x7E5558E8` | 位于机身 mask ROM，不在固件镜像内。 |
| E-P5 SoC 全貌 | 本文件只含 1 个 MN103 核的代码；`IMG_CPU0_*` 暗示多核，其余核不在本镜像。 |

---

## 来源与许可

见 [`PROVENANCE.md`](PROVENANCE.md)。

### 本项目原创部分（代码 / 文档 / 证据）

适用 [`LICENSE`](LICENSE)（MIT）。包括：`tools/`、`scripts/`、`docs/`、`evidence/`、
`report/`、`decoded/`、`disasm/`、`patches/`、`reproduce.sh` 及全部中文文档。

> `patches/` 下的配方是**离线静态分析结论的机器可读描述**（字节偏移 + 原字节 + 替换字节），
> 属于本项目原创研究产出；它**不含**刷机教程，也**不构成**可直接分发的改机固件。
> 固件本体的著作权归 Olympus/Taiyo Yuden，`.BIN` 与任何由其派生的可分发改机映像
> **不在 MIT 授权范围内**（见 `PROVENANCE.md` 与 `LICENSE` 例外条款）。

### 第三方组件

- `scripts/OlympusFw*.hxx` 与 `scripts/EstimateLoadAddress.hxx` 来自 `cmdada/em10-fw` 内 vendor 的
  Olympus 官方工具 `oly_fw_tools`（用于说明格式定义）。
- `tools/oly_container.py` 来自 `fishcu/oly_fw_analysis`，其实现注明源自 Altsoph / mx3
  （CHDK thread 2471）。
- `tools/ghidra/` 中的 MN10300 SLEIGH 模块基于 `txt231/GhidraMn10300`，
  调用约定补丁与 cspec 参考 `cmdada/em10-fw`。

### ⚠️ 固件本体（`firmware/` 目录）

- `firmware/` 下的 `.BIN` / `.zip` / `.rar` 均为 **Olympus / OM SYSTEM（横滨奥林巴斯 /
  Taiyo Yuden）** 的专有固件与更新产物，**著作权属于原厂，本项目不主张任何权利**。
- 来源：**xdel.ru**（泰语镜像站，含历史版本与社区改机归档）与
  **Wayback Machine** 上的 `ol01.om-digitalsolutions.net` 官方镜像。
- 收录目的：**离线逆向研究、版本对照、备份与互操作分析**。
  **不得**用于商业目的；**不得**用于生成可分发的改机固件。
- 压缩件 `*.BIN.lzma` 为 **LZMA 无损**压缩，与原 `.BIN` 逐字节等价；
  `firmware/MANIFEST.sha256` 同时记录了每个压缩件与**每个原始 `.BIN`** 的 SHA-256。
  验证：`python tools/verify_firmware_bundle.py --deep`（当前 121/121 + 50/50 全部通过）。
- `firmware/community/` 是第三方社区的改机归档，著作权同样属于原厂与社区作者，
  本项目仅作**补丁字节分析**用途。
