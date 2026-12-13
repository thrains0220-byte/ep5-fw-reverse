# E-P5 基座与插件

2026-12-08。主线按机主要求改为 Luminol 的三层结构：机身上的最小引导、卡上的核心运行时、独立业务插件。当前已实现并验证核心的照片服务、重定位加载器、装卸管理器，以及独立 LUT/去色插件；**尚未接通 E-P5 的实际引导、SD 加载和 ISP 缓冲交接，不能作为可刷固件使用**。

## 对照 Luminol 的职责

Luminol 把启动层、`S5_DK.BIN` 与独立 `.s5p` 插件分开；插件按显式清单启动。照片插件只注册处理回调，公共照片服务管理固件挂接、帧规划和去重。[三层实现](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/docs/DEVKIT_ENGINEERING_GUIDE.md) · [插件 ABI](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/sdk/include/s5_plugin_abi.h) · [照片 ABI](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/sdk/include/s5_photo_abi.h)

| 层 | E-P5 的职责 | 当前状态 |
|---|---|---|
| 最小引导与机型适配 | 核对原厂版本与指令签名，读取运行时；核心缺失或无效时走原厂 | 已实现 Stage1、分段核心加载及八处原厂补丁，生产代码通过离线启动/失败验证；硬件驻留未验收 |
| 核心运行时 | 独占原厂挂接，管理加载、缓存同步、生命周期、拍摄标识、缓冲租约及处理顺序 | 原厂 FILEFGND、REC/ART/JPEG/释放已在生产适配层接入并进入 MN103 集成验证；实际 ISP/缓存仍未验收 |
| 业务插件 | 使用版本化服务，实现 LUT、去色及后续功能 | LUT 和去色分别编译为真实独立二进制，经同一基座加载执行 |

```mermaid
flowchart LR
  N[原厂 REC / ISP / JPEG] --> P[E-P5 原生适配：离线接入]
  P --> C[Core：标识、所有权、去重、顺序]
  L[校验与重定位加载器] --> M[装卸管理与执行同步]
  M --> C
  C --> A[LUT 插件]
  C --> B[去色插件]
  C --> F[后续照片插件]
  A --> C
  B --> C
  C --> P
```

插件代码没有原厂固件挂接地址。E-P5 的 ABI、内存驻留、缓存操作和外设时序必须由平台层独立核实，不能复制松下的地址、NV16/NV12 布局或 NEON 并行方式。现有固定矩阵/影调包保留为独立阶段产物，不是新基座。

## 已实现的基座

公共接口在 [plugin_api.h](../firmware/core/plugin_api.h)。ABI 主版本为 1，机型配置号为 E-P5 官方 1.8；v1 只公布照片服务，不伪造尚未实现的菜单、文件、堆或取景接口。

- [photo_core.c](../firmware/core/photo_core.c)：最多八个效果，按启动/注册顺序执行。快门准备时冻结列表并分配不复用的逐拍标识；准备、处理与结束期间均阻止同步重入和卸载。全关时直接旁路。
- [module_manager.c](../firmware/core/module_manager.c)：分配递增模块实例标识，加载并调用平台提供的执行同步。同步成功后才进入插件；启动失败撤销部分注册，拍摄中卸载返回忙，停止失败时保留驻留内存供重试。
- [plugin_loader.c](../firmware/core/plugin_loader.c)：校验 64 字节 E5P1 包头、ABI、机型、MN103 ISA、各区长度和 CRC。全部重定位通过预检后才修改目标内存；支持指令中不对齐的绝对 32 位地址修正，BSS 清零。
- [build_plugin.py](../tools/build_plugin.py)：分别交叉链接插件，收集真实 ELF 重定位；拒绝外部符号和不支持的绝对窄地址重定位。相对内部调用保留，插件不依赖基座的固定链接地址。

头部、初始化内容、重定位列表分别有 CRC；产物报告另有 SHA-256。这用于检测格式错误和意外损坏，不是签名机制或插件沙箱。这里只加载受信任的本机插件。

## 拍摄、失败与卸载

`begin → waiting → processing → finishing → idle` 由 Core 单一拍摄任务所有者串行推进。插件收到的是已取得独占 CPU 访问权的图像、编码方式与当前标识，不接触 REC 消息或 JPEG 描述符。

完成事件必须携带原生产者传回的标识。过期、重复和处理中重入的事件不再申请缓冲。每个插件只被调一次；后续插件失败或提交失败时，图像必须丢弃，不允许编码部分调色结果。提交返回失败的契约是“尚未交给编码器，所有权仍在基座”。

接收错误只进入 `draining`，保留插件和资源，禁止新的拍摄与卸载。只有匹配的终止通知或已证实请求未发出，才可结束占用。**新 Stage1/`native_runtime.c` 路径已将递增标记接入实际 REC 消息；旧 `ep5_art_entry.c` 实验入口保持独立。** 原厂 REC 的借用栈、实际回复长度、错误后跳过 MakeImage 和终止后释放均已接入，详见[原生集成](NATIVE_CORE_INTEGRATION.md)。仍必须在机身区分估码率、正式编码和跨通道读取。

Core 只在原厂生产者和队列均排空、插件均停止后重新初始化。初始化会重置标识计数；普通换卡、插件重载和单拍结束都不能重新初始化 Core。

## 两个独立插件

[LUT 插件](../plugins/lut/plugin.c) 私有链接 17³ 三线性和 33³ 四面体内核；[去色插件](../plugins/mono/plugin.c) 按强度把色度混向中性值，保留亮度。它们只通过相同的 `start/register/process/end/stop` 接口工作。

v1 的 LUT 数据由平台拥有，须在整个模块注册期间保持有效且不可变。替换或换卡时先等待当前拍摄结束，成功停止插件后才释放旧表；不能只替换裸指针。后续文件服务应提供带代次的资产句柄，再支持菜单选表及异步预载。

插件顺序具有可见意义：LUT 后去色与去色后 LUT 已生成不同且可核对的结果。新增效果应作为独立模块注册，不在 LUT 插件中继续堆功能分支。

## W5 基座硬化（2026-12-13）

| 项 | 内容 |
|---|---|
| 启动状态机 | `STOCK <-> UPDATE_CHECK -> VALIDATE -> LOAD_ADDON -> HEALTH_CHECK -> RUN`（`firmware/core/boot_policy.c`）；任何失败记录 `EP5_REASON_*` 并回 `STOCK`，`RUN` 不可跳步到达 |
| 更新入口旁路 | Stage1 的 `ep5_core_boot_probe()` 由 `_ep5_file_entry` 第一条指令调用，从 stock 上电因子（`0x60523a04`）与启动状态字（`0x8900`）导出入口/复位原因；非默认因子、看门狗复位、复位原因未知一律不读卡、不跑插件。**交付代码已接线，真机前提未证实**，见 `EP5_BOOT_POLICY.md` 第 3.1/6.1 节与第 8 节 |
| 健康检查 | `startup.c:healthy()` 在发布前校验 slot 状态、arena 归属、对齐与 owner 归属；失败不发布并回原厂 |
| 一次性测试载荷 | `TEST.E5P` 行每个挂载纪元执行一次，消耗后丢弃该行 → 下一轮跑正式载荷；文件不会被删除（无写/删原语） |
| 异常熔断 | 连续 3 次异常尝试后本会话内不再加载插件；成功 `RUN` 清零；计数不跨上电持久化 |
| DM/cache 合同 | `dma_guard.c` 的 `FREE -> DMA_WRITE -> READY -> CPU_READ -> FREE`；基座独占 clean/invalidate/barrier；整缓存行对齐否则 fail closed |
| 固件身份 | `tools/stock_identity.py` 在打补丁前核对完整镜像 SHA-256、机型/版本、8 个补丁点与候选区；`tools/verify_recovery_card.py` 校验恢复卡独立性 |

尺寸（W6 接线后实测）：Stage1 initialized/memory **4,380 / 4,564 B**（区间上限 8,176 B）；`CORE.BIN` **13,536 / 20,408 B**（上限 20,480，余 72 B），package 13,600 B。三个插件的 initialized/memory/package/arena 与 W1–W4 完全相同。

## 验证与继续施工

验证器 [verify_plugin_core.py](../tools/verify_plugin_core.py) 在固定版本的 MN103 CPU 中运行真正的基座机器码，加载两个独立插件，并调用其真实指令。测试地址全是模拟器映射，不是相机可执行内存的证明。打包测试还将 C 加载器在两个基址的结果与 GNU 链接器分别直接链接的输出逐字节比较。

最终通过 64 个拍摄/装卸案例（16 个场景 × 17³/33³ × 两个地址）与 25 个坏包/边界案例；另有七项主机故障回归。插件停止后，原地址可重新装入同一二进制，获得新的模块实例和拍摄标识；旧标识不能影响新实例。真实指令计数还确认同步失败没有进入插件、拍摄期间没有进入停止函数。结果及源码哈希在 `build/ep5-core-plugins-20261208/reload-final/verification.json`。

源码、两个独立 `.ep5p`、校验和及报告可由 `tools/package_core_sdk.py` 打包。SDK 供在本仓库及其现有工具链中开发和重现，不是相机升级包。

```powershell
wsl --exec python3 -m unittest tests.test_plugin_package tests.test_plugin_core tests.test_module_manager -v
wsl --exec python3 tools/verify_plugin_core.py --out build/core-plugin-new-check
python -X utf8 -m unittest tests.test_capture_surface tests.test_compare_capture_frame -v
```

接下来按此顺序接入：

1. 原厂 REC 消息标识、显影完成和终止后释放已绑定到新平台层；继续在机身核定 JPEG 多阶段读取、实际缓冲所有权和退出。
2. 完成已显影全幅缓冲的颜色条件与缓存交接。新的原厂彩色绘图/输入配置对照支持 Y0、Cb、Y1、Cr 候选顺序，但尚有静态/MOV 输入控制差异，不能直接宣布完整格式已确定。
3. 最小引导、核心加载和显式插件清单已实现；继续验证候选执行区、物理缓存和 FILEFGND 实际响应时间。当前支持关机换卡上文件，不支持热替换核心或热换卡。
4. 基座再提供有实际实现的菜单、配置存储、文件资产和取景服务；LUT、色轮、颗粒、回看及其它业务逐项扩展为插件，并各自保留硬件验收记录。

所有当前验证报告均为 `installable=false`、`physical_camera_test=false`。真实启动、SD 执行驻留、缓存同步、原厂编码完成、耗时与机身退出流程还需继续闭合。

## W1–W4 扩展（2026-12-13）

基座在不改变 ABI v1 布局的前提下增加了类型化配置、平台 scratch 与帧合同，并让 Film 成为第三个独立插件。公共头 `plugin_api.h` 只追加能力位与错误码。

| 合同 | 位置 | 语义 |
|---|---|---|
| 能力位 | `plugin_api.h` | `EP5_CAP_CONFIG_CFG01`(2)、`EP5_CAP_PLATFORM_SCRATCH`(4)、`EP5_CAP_TOKEN_SEED`(8)、`EP5_CAP_FRAME_CONTRACT_V1`(16)；未知高位必须忽略 |
| `EP5CFG01` | `plugin_config.h` | 36 B 头（含 header CRC）+ 32 B Film 载荷；`kind=1`、`version=1`、`scratch_bytes ≤ 42,528` |
| scratch | `native_runtime.c` 绑定阶段 | 单插件上限 42,528 B，8 B 对齐、清零、与 arena/资产/其它 slot 求交集；stop 成功后才释放 |
| 帧 | `photo_core.c` | `width>0` 偶数、`stride ≥ width*2`、`capacity` 覆盖有效矩形；四种 packed 4:2:2 显式传入；部分写入后失败必须 `discard` |

### 三个独立插件与 arena 算术

| 插件 | 用途 | initialized / memory | package | arena 预留 |
|---|---|---:|---:|---:|
| `LUT.E5P` | 17³ 三线性 / 33³ 四面体直出 | 2,940 / 2,980 B | 3,076 B | 3,072 B |
| `MONO.E5P` | 去色 | 656 / 684 B | 768 B | 1,024 B |
| `GRAIN.E5P`（`FILM_GRAIN.ep5p`） | grain-only 胶片颗粒 | 1,692 / 1,752 B | 1,836 B | 3,072 B |
| `FILM_FULL_FUTURE.ep5p` | halation/bloom/clarity 对照 | 3,984 / 4,044 B | 4,148 B | **non-deployable/future** |

分配按 32 B 对齐累加：LUT(3,072) + MONO(1,024) = 4,096 恰好填满；LUT + Film 需要 6,144 B，返回空间不足并不发布。默认 Film 卡包只允许 grain-only：halation/bloom/clarity 必须为 0，`scratch_bytes=0`。

### 卡包与 Studio

Studio 不再直接写裸协议目录，而是经 `ep5studio/native_card.py`：CRLF 清单、严格 5–12 字符名称、arena 校验、`EP5LUT01`/`EP5CFG01` 资产检查、单个目录 rename 原子发布、SHA-256 读回。`tools/build_native_card.py` 是同一逻辑的命令行入口，Film 路径强制调用 `plugins/film/build_variant.py --variant grain`。

`tools/verify_native_card.py` 现在有两种模式：`--card DIR --out FILE` 只做卡包静态校验（不需要工具链）；`--build DIR --card DIR --out DIR` 再在 MN103 REC/JPEG 模型里执行该卡。

### 回归与证据

```powershell
python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json
python -X utf8 tools/run_plugin_tests.py --tier gui --out build/evidence/gui.json
wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json
wsl --exec python3 plugins/film/verify_target.py --out build/deploy/film-target
wsl --exec python3 tools/verify_plugin_core.py --out build/deploy/plugin-core
```

Tier 0 是宿主卡包/CFG/预览/证据打包合同；Tier 1 是 `cc` 编译的 C 宿主合同（含 LUT 插件 8 个 C 契约用例与 plugin ABI `offsetof` 用例）；Tier 2/3 需要固定 MN103 工具链与 CPU 模型，缺失时记为 `blocked` 而不是通过；`gui` tier 跑真实 Tk 卡包对话框，无显示环境记 `blocked`，有显示时不允讫 skip。每个 step 的输出目录按证据文件名唯一，同一工作区可连续复跑。证据绑定提交、源码哈希、命令、退出码、skip 原因与脚本 JSON 计数，模板见 `docs/verification/`。本分支未推送，CI 未运行。
