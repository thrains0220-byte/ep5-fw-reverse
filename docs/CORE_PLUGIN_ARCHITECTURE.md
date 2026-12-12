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
