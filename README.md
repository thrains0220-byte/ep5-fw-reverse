# E-P5 机内胶片模拟

> **2026-12-27 最新进度与开发接力**　见 [docs/EP5_CAMERA_DEVELOPMENT.zh-CN.md](docs/EP5_CAMERA_DEVELOPMENT.zh-CN.md)。当前离线开发，不可刷机。

> **2026-12-29 基线冻结与路线决策**：针孔双 LUT 卡包在 `76689b1` 冻结为一次性管道探针（本地 tag `archive/pinhole-probe-76689b1`，仅作冷启、FILEFGND、`EP5UI.STAT`、REC 与成片链路验证），产品主线切回 Setup 独立菜单页 + V1 Quasi-LUT（矩阵+曲线）SD 热换 + 离线 MN103/OSD 仿真先行，离线全通前不上真机。统一术语见 [GLOSSARY.md](GLOSSARY.md)，已拍板决策见 [docs/adr/](docs/adr/)，实证踩坑索引见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)。当前证据仍为 `model-verified`：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。

**2026-12-08 · 基座与插件主线。** 按 Luminol 的最小启动层、卡上核心与独立插件分层，已实现 Stage1、`CORE.BIN`、显式 `LIST.TXT` 和 LUT/去色插件，并将原厂 FILEFGND、REC、ART、JPEG 调用及释放接入生产代码。真实 MN103 指令集成验证已覆盖启动和错误路径；实际 ISP 像素、代码驻留、缓存与机身成片仍待验，尚未达到已验证可日用状态。[原生接入与重现](docs/NATIVE_CORE_INTEGRATION.md) · [插件架构](docs/CORE_PLUGIN_ARCHITECTURE.md)

已增加含升级 BIN、卡上核心/插件和独立原厂恢复的**实验封装工具**，不再仅有 SDK。容器会重新解码核对测试 MAIN 和其它三块隔离；本版本仍未经过机身启动、成片和恢复验证，`camera_ready=false`。[实验包范围与使用条件](docs/NATIVE_CORE_TRIAL.txt)

**2026-12-08 · 新的原厂矩阵与影调方案。** 参照 Luminol 的静态 JPEG 验收方式、E-M10 v94 的矩阵与色调表模型，已从 E-P5 官方 1.8 构建一个机内拍摄候选。ART 1「浓郁色调效果」II 使用新的三通道混色矩阵，普通人像模式的对比度 −1 和 +1 分别使用两张 256 点亮度 LUT。机身执行原厂成像程序。该版本已做离线验证，实机拍摄待验。[使用、恢复与项目对照](docs/NATIVE_CUBE_DELIVERY.md)

**2026-11-21 更新**　32 款单卡风格包含 Gold、Portra、Velvia 和森山风、Tri‑X、Acros 等配方。Windows Studio v2 可在随附卡包里添加个人 `.cube`，也可替换指定组的 ART 位置。菜单组件支持双拨盘、半按退出与十二色区设置保存。最新 FX2 版用同一张 E‑P5 Natural 照片验证了 32 个不同的 4608×3456 输出。机身版仍需接入原厂显示任务、确认拍摄缓冲并取得真机成片，目前没有可刷的通用 SD 固件。[32 款数据包](looks/EP5-Personal-32-FX2.zip) · [全尺寸验证](docs/EP5_SD_PHOTO.md) · [编辑卡包](docs/STUDIO_V2_GUIDE.md)

**2026-11-21**　Gold 200、Portra 400、Velvia 的十二色区与明暗曲线可从固定版本的 Caduceus 参考配方生成 SD 数据包。三张 17³ 色表已经校验。机内菜单模型可以按名称和强度浏览已配置风格，每页四行。还需在 E-P5 上验证真实菜单、正常退出和全尺寸 JPEG+ORF 才可发布通用固件。现有机身也可以用 Myset 手动保存四组原厂参数。[三款色调与重建命令](docs/EP5_RECIPE_COLOR.md) · [十二色区工具](docs/EP5_WHEEL_LUT.md) · [原厂免刷与 Myset 配方](docs/EP5_STOCK_SD_COLOR.md) · [真机验收计划](plans/EP5_LUT_DELIVERY_PLAN.md)

**2026-11-18**　E‑P5 1.8 的拍摄模型已串起从 SD 读取风格名单、选择风格、预载 3D LUT 到应用拍摄效果。模拟换卡时，即便风格位置和文件名相同，也会根据内容校验值识别新色表。重新确认后使用新风格。原厂 GUI 的刷新、观察者注销和旧通知清理已分别在模型中执行。插值优化使测试样本的 MN103 指令数减少约 14%，全尺寸合成缓冲的输出逐字节一致。[异步预载与拍摄](docs/LUT_ASYNC_LOAD.md) · [文件任务与卸载证据](docs/FILE_SERVICE_MAP.md) · [ART GUI 数据交接](docs/EP5_ART_DRAW_CHAIN.md) · [续做清单](tasks/todo.md)。

目标：保留 ORF，在奥林巴斯 E-P5 内生成全分辨率胶片风格 JPEG，允许拍后等待。

**最终交付物是可在 E-P5 安装并启用效果的固件升级文件。** 具体使用体验、开源参考取舍及完成验收见[固件交付目标](docs/FLASHABLE_PRODUCT.md)；工具和算法核心都是中间成果。

**固定柔彩 RC2 已有实机成片与官方 1.8 恢复记录。** 柔彩 RC2 已在机主的一台 E-P5 启动，保存全尺寸 RAW+JPEG，Natural 路径正常。官方恢复后的同源 RAW 重显影与刷前解码 RGB 逐字节一致。RC2 使用两条原生色度曲线。[首台实机证据](docs/rc2-first-trial.json) · [恢复证据](docs/rc2-recovery-verification.json)。

**新开发：Windows [LUT Studio](docs/LUT_STUDIO.md)。** 可导入归一化 `.cube`（2³–65³）、保留原件、编译 17³ RGB16、并排预览强度、管理拟用 ART 位置并保存项目。导出仅为经过校验的开发用风格包；官方 1.8 不会加载它，通用机内 SD 模块尚未发布，不能当作固件刷入。[外部风格协议](docs/SD_LOOK_FORMAT.md) · [运行时接入证据](docs/LUT_RUNTIME_AUDIT.md) · [佳能方案参考](docs/CANON_FILM_REFERENCE.md)。

以下是既有RC2的使用与重建记录；新SD LUT项目按上方交接计划推进。RC2使用者参考[柔彩安装与恢复说明](docs/SOFT_CHROME.md)：试刷包名含 **Soft-Chrome-RC2-TRIAL**，**STOCK-RECOVERY** 是单独的原版恢复包；两者不能混用。已拿到ZIP的人无需编译。开发者准备好下文的原版和容器依赖后，可一条命令重建两个历史包：

```sh
python tools/build_trial_kit.py data/ep5-stock/OLY_E_108_1800_0000_0000.BIN --out build/ep5-trial
```

仓库同时保留独立的软件 17³ LUT 移植实验。该引擎仍在验证像素格式、缓存与调度。

**2026-11-13 真机接入：** Windows MTP 只读采集已连通 E-P5；首次主 JPEG／ORF 两次独立下载逐字节一致，随后用于读取候选的快门直出与 RAW 重显影结果。[接入记录](docs/mtp-first-connection.json) · [Windows MTP 取样](docs/MTP_READONLY.md) · [USB 调试边界](docs/USB_STATIC.md)。SD 更新灯态说明已按本机原始成功等待路径和实际操作更正，见[更新灯态](docs/UPDATE_LED.md)。

这是一个新项目，不依赖此前的 ep5-fw-reverse 仓库、ART 解锁补丁或地址结论。

## 已有内容

| 内容 | 状态 |
| --- | --- |
| OM 官方 E-P5 1.8 基线、四块校验、原样重打包 | 已在本机验证 |
| 主程序映射 `0x7e101020` | 大量字符串引用及原生启动指令相互印证；区别于更新包 flash 地址 |
| 17³ RGB16 LUT 编译器和无动态分配 C 核心 | 主机及 MN103 指令模型测试通过；LUT 为 29,478 字节 |
| YUYV 候选适配、16 位采样、强度/进度/取消 | 已实现；显式 BT.601 全范围假设，尚未实测 E-P5 编码 |
| 原厂 32 字节描述符读取与裁切范围验证 | 原始读取指令及函数调用帧通过模型测试；不证明真实缓冲区归属 |
| 4608 × 3456 RGB8 图像处理 | 主机测试通过，恒等 LUT 逐字节一致；不是 ORF 显影测试 |
| GCC 14.3.0 / MN103 编译与执行 | RGB8 7 例、YUYV/描述符/取消 17 例与主机比对；当前测试代码分别为 853 / 2,567 字节 |
| 连接后只读资料采集、指定 ORF/JPEG 下载 | Windows MTP 已在 E-P5 上读取目录和原片、完成双次下载一致性及完整解码；Wi-Fi 采集仍待验证 |
| 原版 CSV → RAM 参数覆盖 → 原版 Wi-Fi 开关分支 | 受限 CPU 模型中验证；文件系统、并发启动及无线硬件未验证 |
| E-P5 原厂 ART→JPEG 输入构造 | 40 字节输入、原始指令及调用帧已离线核对；像素生产、普通拍摄路由与安全插入仍待解决 |
| ART 调用→候选空间内色彩模块→原厂 JPEG 调用 | 实际目标指令链已在模型中连通；含 LUT/资格状态与参数实验共 31,886 字节，默认关闭，尚非可安装固件 |
| 原厂启动读请求、全尺寸分配与中性 ART 列表 | 原始指令验证覆盖候选区域、申请 4608×3456×2、可省去附加滤镜；实际装载/ISP/调度仍待验证 |
| 完成回复资格、单次处理及释放清理 | 三处固件桥与29目标案例已实现；跨任务回复新鲜度、缓存及实机仍待验证 |
| 原厂色度 LUT 升级包 | RC2 安装、全尺寸直出、Natural 及官方恢复已在一台机身验证；长期稳定性与完整模式仍待验证 |
| Windows LUT Studio | 桌面导入/预览/项目/开发风格包已实现，机内通用 SD 加载与安全全幅接入未完成 |

## 使用与复现

Python 3.10+、C 编译器和 Git 即可运行色彩核心及其测试。原生 CPU 探针需要下面固定版本的外部源码；纯色彩处理不依赖它们。

```bash
python3 -m unittest discover -s tests -p test_lut.py -v
python3 tools/compile_lut.py --out build/warm-negative.rgb16le
python3 tools/compile_lut.py your-look.cube --out build/your-look.rgb16le
```

不带输入时生成原创实验风格 Warm Negative，**尚未按 E-P5 样片校色，也不声称复刻某种胶片**。导入仅接受 `LUT_3D_SIZE 17`、归一化 `[0,1]` 域和有限 `[0,1]` 输出，拒绝静默裁剪。红色轴变化最快。生成的数据目前不能直接放进相机使用。

```bash
git clone https://github.com/fishcu/oly_fw_analysis.git external/oly_fw_analysis
git -C external/oly_fw_analysis checkout a61498eecba1125010956864acbefaa1e4ff5f9e
git clone https://github.com/cmdada/em10-fw.git external/em10-fw
git -C external/em10-fw checkout 6adb3bef36239859ae3fcd94b0dbb7db6de6ffa1

python3 external/oly_fw_analysis/tools/om_firmware_catalog.py \
  --model-id 1080 --model-name E-P5 --out data/ep5-stock --download
python3 external/oly_fw_analysis/tools/oly_container.py \
  data/ep5-stock/OLY_E_108_1800_0000_0000.BIN --out data/ep5-decoded \
  --expect-sha256 cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd
python3 tools/inspect_ep5.py data/ep5-stock/OLY_E_108_1800_0000_0000.BIN \
  --out generated/ep5-inventory.json
python3 tools/native_probe.py data/ep5-decoded/00_0100_402c0020.decoded.bin \
  --out generated/ep5-native-current.json
python3 -m unittest discover -s tests -v
```

下载和报告输出目录/文件须尚不存在。已完成设置的当前工作区可直接运行最后一条测试命令。工具不访问相机、不刷机。完整官方镜像和解包数据仅保存在忽略的 `data/` 中。

本机已构建 MN103 GCC。编译色彩核心、执行真实目标指令并生成比对报告：

```bash
python3 tools/check_mn103_lut.py --out generated/ep5-lut-mn103.json
python3 tools/check_mn103_lut.py --film --out generated/ep5-film-mn103.json
```

工具链复现细节见 [MN103 构建记录](docs/MN103_TOOLCHAIN.md)。目标验证使用合成内存和 GCC 调用者；没有模拟像素算法服务，没有接入原版固件调用约定。生成的 `lut.bin` 是模型中的测试程序，不能作为相机更新文件使用。

处理接口、取消结果、连接后的第一条命令及接入条件见[实机接入准备](docs/CAMERA_INTEGRATION.md)。完整测试还覆盖 4608×3456 YUYV 图像的原地处理及行填充保护。

## 下一步实机入口

[SD 参数诊断实验](experiments/01-wifi-shell/README.md)提供一个候选入口：让相机原生导入 `F971=1`，观察是否启动 Wi-Fi 诊断服务。文件中没有程序或固件镜像。E-P5 的解析与开关已经离线验证，**整机启动和无线连接仍待实机验证**。

没有读卡器时，可先核对[原生 Wi-Fi 读取入口](docs/WIFI_READONLY.md)，获取机身信息并验证原图下载；这条路径尚不能把诊断文件写入 SD。

电脑已加入相机网络后，可直接运行 `python3 tools/camera_collect.py --out sessions/first-connection`；程序不自动连接无线网络，首次联网仍需用户手动完成。

数据线到手后，在相机 USB 菜单选择 Storage，按[第一轮接入步骤](docs/CONNECT_DAY.md)拍样并用 `tools/usb_collect.py` 只读导入指定 ORF/JPEG。Storage 期间相机不能拍摄，USB 文件传输不能替代运行中固件调试。

当前 Windows 会话已选择 MTP，可直接使用 `tools/mtp_collect.py`，无需改成 Storage 或更换驱动。拍摄前先断开 USB，拍完重新进入 MTP，再按[Windows 取样步骤](docs/MTP_READONLY.md)列目录和下载指定原片。

用户确认机身显示 1.8，现有镜像的具体来源尚未核实。本候选从已核对哈希的官方 1.8 完整包构建。如果机身装有旧改版，安装候选会替换原有改动。

## 软件 17³ LUT 路线还需完成

1. 实机确认诊断入口，取得当前运行状态和必要的缓冲区信息。
2. 确认编码前的全尺寸缓冲区格式、范围、色彩空间、生命周期及缓存同步。
3. 确认可执行代码驻留区、调用约定和禁用路径，再把色彩核心接入。
4. 用 E-P5 自己的 ORF/原生 JPEG 成对校色，检验细节、色阶、压缩与异常退出。

该软件 LUT 路线的模型模块不能作为升级文件使用。原厂色度 LUT 候选由 `tools/build_native_film.py` 从官方 1.8 原版构建。

详细证据见 [研究记录](docs/FINDINGS.md)，后续检查项见 [实施记录](docs/superpowers/plans/2026-11-10-ep5-film.md)。

新增参考检查：[OM-C dbv0.4.0](docs/OM_C_DBV040_REVIEW.md)。其 E-P5 1.8 光圈环候选的字节约束和整包输出已独立复现；提供了 32,752 字节代码/数据布局候选，尚不是胶片功能或运行期空闲证明。

基于该位置继续实现的 [E-P5 胶片模块候选](docs/CAVE_ENTRY.md)包含原厂 ABI 跳板、已有色彩核心、一个 LUT 和有界适配器。它只输出模型模块与验证记录，不输出相机升级文件。

后续[原厂装载与 ART 生产者检查](docs/NATIVE_CONTRACTS.md)已从预置几何的 JPEG 构造，推进到原厂尺寸表与分配结果的传递，并找到了保留 RAW→YC、去掉附加艺术滤镜的列表构造候选。
