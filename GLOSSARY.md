# E-P5 项目术语表（GLOSSARY）

> 2026-12-29 基线冻结共识（基于 `76689b1`）。本表统一后续决策、文档与代码评审用词；决策依据见 [docs/adr/](docs/adr/)，踩坑记录见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)。
>
> 当前证据级别固定为 **`model-verified`**：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。术语描述目标架构时不代表已在机身实现。

## 核心术语

### Quasi-LUT
V1 主线的色彩方案（[ADR-0003](docs/adr/0003-quasi-lut-v1-before-3d-lut.md)，借鉴 `om-c-firmware` 思路与 E-P5 已有矩阵/曲线消费者证据）：桌面端把 `.cube` 编译为轻量的**混色矩阵 + 色调/亮度曲线参数包**，放到 SD 卡 `EP5LUT/`；机内通过 Setup 独立菜单页选择后写入原厂 RAM 副本或切换指针，**不重刷固件**即可换风格。目标是低额外延迟并兼顾实时取景，同时绕开全帧软件 3D 查表的算力与缓冲压力。
- 表达能力边界：矩阵（3×3 混色）加一维曲线不能精确表达任意非线性跨通道颜色映射，复杂跨通道色表与胶片颗粒组合留给 V2 的 3D LUT。
- 现状：属于已拍板的目标路线；原厂矩阵与两条 256 点亮度曲线消费者目前只有离线/模型证据（见 `docs/NATIVE_CUBE_DELIVERY.md`），Quasi-LUT 参数包格式与机内热换链路尚未冻结、未真机验证。

### 3D LUT
三维颜色查找表（本仓库常见 17³ RGB16 或 33³）：对每个像素按三维网格插值（模型中已验证 17³ 三线性、33³ 四面体）实现跨通道颜色变换。
- 尺寸参考：17³ RGB16 色表本体 29,478 B（加 24 B `EP5LUT01` 头为 29,502 B）；33³ 本体 215,622 B（资产 215,646 B），见 `docs/EP5_DEPLOYMENT.md`。
- 在本仓库的现状：机内软件 3D LUT 已有模型层实现与验证，但全幅 ISP 像素格式/颜色顺序、缓存所有权、处理耗时和机身成片均未闭合（见 `docs/LUMINOL_PARITY.md`）。按 Q3=B，3D LUT 放到 **V2** 叠加，不在 V1 首发路线上。

### Setup 独立菜单页
Q2=A 选定的产品主线 UI 形态（[ADR-0002](docs/adr/0002-setup-menu-table-hook.md)）：借鉴 `cmdada/em10-fw` 与 `LumiMod/Luminol` 的做法，改写/扩展**原厂固定计数菜单表**，在机身 **Setup（设置）菜单下挂载独立页面**，复用原厂 UI 渲染与按键生命周期。
- 明确区别于两种旧尝试：(1) 自绘覆盖层（缺已证明的原厂 OSD surface 提供者，见 `docs/EP5_UI_ACTIVATION.md`）；(2) 借用 ART 列表 / slot 58 或改名针孔 ART 行（`76689b1` 针孔双片版本身不显示自定义菜单，也不改菜单名，见 `docs/EP5_FILM_ART_PAIR.md`）。
- 跨机型约束：E-M10 的菜单结构可参考，但菜单地址、条目数和字段不可直接照搬到 E-P5（见 `docs/EP5_ART_UI_DISCOVERY.md`）。

### Needle-Probe / 针孔探针
指冻结在提交 `76689b1`（本地轻量 tag `archive/pinhole-probe-76689b1`）的**针孔双 LUT 卡包**（`EP5_PHOTO_PINHOLE_PAIR=1`，见 `docs/EP5_FILM_ART_PAIR.md` 与 [ADR-0001](docs/adr/0001-pinhole-probe-only.md)）：
- 配置：针孔 I 选 Warm 暖负片、针孔 II 选 Silver 高反差黑白、针孔 III 保留原厂针孔；`Off` 只关闭附加效果，**不等于无针孔暗角/滤镜的照片**。
- 唯一用途：作为一次性真机管道探针，验证冷启动、FILEFGND 空闲任务、`EP5UI.STAT` 状态记录、REC 拍摄请求与实际成片链路（限 CPU0 普通 `REC_IMAGE`、阶段 0、全尺寸 4:3 JPEG 候选路径；取景与按键显示保持原厂）。
- 纪律：针孔范围严格冻结，不再往上叠加产品功能；后续主线剥离互斥针孔分支与自绘覆盖层以释放容量。

### Stage1
最小引导层（`firmware/core/stage1.c`、`bootstrap.c`、`native_veneers.S`，在 MAIN 覆盖镜像中占用 `0x7e128010` 起始的窗口，窗口上限 **8,176 B**）。负责在原厂启动/FILEFGND 文件任务空闲点工作：按启动策略裁决后分段读取 `C:\EP5MODS\CORE.BIN`，核对版本、机型、长度与 CRC，清零 BSS、做缓存维护后调用核心；核心未发布时拍摄/文件路径直接走原厂。详见 `docs/NATIVE_CORE_INTEGRATION.md`。

### CORE.BIN
放在 SD 卡 `EP5MODS/CORE.BIN` 的**卡上核心运行时**，由 Stage1 加载，**本身不是升级固件容器**。提供插件装载（`.E5P`）、`LIST.TXT` 解析、模块管理、公共照片服务与 UI 服务注册等。`76689b1` 双片构建中 `CORE.BIN` 文件 15,968 B，CORE 内存占用 18,732 B（20,480 B 槽预算余 1,748 B），见 `docs/EP5_FILM_ART_PAIR.md`。

### EP5MODS
SD 卡根目录下承载核心与插件的目录（相机侧路径 `C:\EP5MODS\`，大写 8.3 名称），典型内容：`CORE.BIN`、严格 CRLF 的 `LIST.TXT`、`.E5P` 插件及 `EP5LUT01`/`EP5CFG01` 资产（如 `L0000001.LUT`、`FILM0001.CFG`）。模块/资产名受启动器 **5–12 字符**白名单约束，详见 `docs/EP5_DEPLOYMENT.md`。

### EP5LUT
SD 卡根目录下的 LUT 数据目录（区别于放插件和 `LIST.TXT` 的 `EP5MODS/`）：
- 在 `76689b1` 及既有预载链路中，存放 `INDEX.EP5`、`UI.EP5`、`L0000001.LUT`、`L0000002.LUT` 等；针孔双片配置若缺少这些文件会导致后台预载失败，针孔 I/II 回退原厂请求（见 `docs/EP5_FILM_ART_PAIR.md`）。
- 在 Q7=A 的 V1 规划中，`EP5LUT/` 同时是桌面 `.cube` 编译出的 **Quasi-LUT 矩阵+曲线参数包**的卡上存放目录。参数包格式与现行 17³ `EP5LUT01` 资产不同，落地时需明确版本与校验，不可混读。

### ART 槽
原厂艺术滤镜（ART）菜单条目及其子变体在色彩/处理表中的选择位置。关键事实（见 `docs/ART_SLOT_AUDIT.md` 与 `docs/NATIVE_FILM_PACK.md`）：
- E-P5 原厂菜单里“针孔相机”只有**一个**条目，I/II/III 是按右方向键切换的子变体（拍照模式号分别为 73、106、108，另有共享模式如 82）；**不能通过改字符串给 I/II/III 起三个独立名字**。
- 针孔原厂效果包含空间暗角；其原生色度只是 Cb/Cr 两条一维曲线，不等于任意 RGB 3D LUT。
- 历史 RC2（只改针孔 I 色度曲线、保留原厂效果指针）有单机真机 RAW+JPEG 与官方恢复记录；而 2026-11-13 清零全部 13 个效果指针的 FULL-7 导致 ART 黑屏（见 `docs/NEUTRALIZATION_FAILURE.md`）。RC2 的真机证据**不能外推**到 Stage1/CORE/插件链路。

### `model-verified` vs `camera-verified`
本仓库证据分级的两端（分级契约见 `docs/EP5_PLUGIN_CONTRACT_V1.md`：另设中间级 `hardware-functional-candidate`）：
- **`model-verified`**：在宿主 C 模型或固定 E-P5 1.8 MAIN 字节 + MN103 指令模型（`tools/native_probe.py` 配合固定提交 `6adb3be…` 的 `em10-fw` CPU 引擎，见 `NOTICE.md`、`docs/FINDINGS.md`）中执行生产代码得到的可复现结果。它证明指令/状态机/内存边界在模型内符合预期，**不证明**真实 ISP 像素与色彩条件、DMA/缓存一致性、SD 驻留执行、任务时序、机身冷启或刷机恢复。当前所有新基座与针孔探针均停在此级，且 `installable=false`、`camera_ready=false`、`physical_camera_test=false`。
- **`camera-verified`**：在实体 E-P5 机身上、针对**明确列出的模式/路径/设置**实测通过并有原始证据（直出 JPEG/ORF、日志或恢复哈希）支撑。仓库内已有的机身证据仅覆盖特定历史包，例如针孔 I 柔彩 RC2 与官方 1.8 恢复（`docs/FLASHABLE_PRODUCT.md`、`docs/rc2-first-trial.json`）；任何新路线（Setup 菜单、Quasi-LUT 热换、针孔探针）在完成各自机身验收矩阵前都不得声称 `camera-verified`。
