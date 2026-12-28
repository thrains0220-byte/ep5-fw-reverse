# Olympus E-P5 1.8 机内插件、菜单与成像开发手册

**2026-12-27（上海）｜仅供离线开发，当前不可刷。** 首要障碍是缺少可复核的 E-P5 1.8 屏幕借用、快门同步通知、取景帧和主 JPEG 编码前缓冲接口，以及异常启动时的恢复保障。菜单能在主机上画出来，尚无本版在机身显示、拍摄、恢复的证据。

**本地进展**　手册首版 3d85259（仅文档）；20d806a 已把本地增量的源码、工具和 looks/camera-pair 预设提交，默认分支 work/ep5-film 与 thrains0220-byte/ep5-w13-ui-hooks 现同为 20d806a。公开 W13 基线已有按键和绘制的模型证据。增量含菜单交还、开机读取、Warm/Silver 双预设、帧间换表和布局调整。主机冒烟已覆盖双预设切换、半强度、关闭和开机恢复。新快照的 MN103 CORE 已链接，含对齐及 BSS 占 **18,148 / 20,480 B**，启动另需申请 **4,096 B**。本轮 Stage1、CORE、静态菜单和 LUT 执行槽各余 **1608、2332、1716、44 B**，UI 和插件有 RWX 段警告。机身仍缺显示面提供者、退出通知调用方和帧交接依据。当前守卫拒绝缓冲可能令本次拍摄失败（`0x9a06`）。

## 十分钟接手

1. **0–2 分钟**　在项目根执行下方 Git 命令。记下提交、稀疏范围、未提交文件和正在改动的模块。并行开发期间只读共享树，在自己的副本工作。
2. **2–5 分钟**　读 [W13 绑定记录最后一节](EP5_UI_HOOK_BINDING.md) 和 [按键与绘制的实际决策](../firmware/core/ui_owner.c)。区分“收到显示调用”“拿到可画表面”“屏幕呈现”三个时刻。
3. **5–10 分钟**　已有 Python 和 C 编译器时，跑下方两条主机冒烟用例。缺编译器先跑第 5 节的纯 Python 配方往返。记录版本、通过与跳过，先别启动全套构建。
4. **首个可直接做的任务**　在 [主机夹具](../tests/fixtures/ui_service_host.c) 对照 `priority_between_ticks` 与 `phase_visibility_boundary`，列一张“事件到达 → 交还 → 下个文件 tick”的状态表。验收为有半按通知时排队 OK 立即失效、无通知时能指出旧状态仍可抢键的窗口。把缺的设备事件、来源任务、顺序和最大延迟列为实机取证项。只拿到干净版时，先跑第 2 节第一行，沿 `ep5_ui_owner_key → ep5_ui_owner_tick` 标出检查点，再取 W14 夹具复核。无通知证据就保留原厂输入。
5. **最终可用定义**　获准且可恢复的指定机身能独立冷启、打开和退出菜单、选卡上风格和强度、重启恢复。半按立即让行，全按照常出片。支持模式下取景与同次 JPEG 使用同一确认配方，关闭可回原厂，RAW+JPEG 的 ORF 可严格解码且未被插件写入。坏卡、掉卡、超时、回放、关机及恢复均有实机记录。交付含适配版本、可复现产物、哈希、支持矩阵、已验证的恢复说明和独立复核。Windows 只作开发、比较与诊断。

## 1. 先确定你拿到哪份代码

```sh
git status -sb
git rev-parse HEAD
git diff HEAD --stat
git ls-files --others --exclude-standard -- firmware plugins tools tests looks
git sparse-checkout list
```

[GitHub 固定基线](https://github.com/thrains0220-byte/ep5-fw-reverse/tree/8e9decc7ca15872e93f49f6344d26d4028716002) 为 `thrains0220-byte/ep5-w13-ui-hooks`，写作时的源码 HEAD 为 `8e9decc7ca15872e93f49f6344d26d4028716002`。发布前已核对同名远端分支指向该基线。完整检出时最后一条可能提示未启用稀疏检出，属正常。

|来源|应拿到什么|缺口与处理|
|---|---|---|
|固定基线的干净检出|`firmware/`（含 `core/`）、`plugins/{ui,lut,film,mono}/`、`tools/`、`tests/`（含夹具）、`ep5studio/`、`looks/EP5-Caduceus29-OneCard-FX.zip`、`docs/`|含链接脚本和汇编。没有本地报告、后续修订、外部工具链、模型仓库或原厂镜像。|
|本机 W13 稀疏树|主要有 C/H、插件、测试、Python 工具和部分文档。盘符与目录名不参与构建|`git ls-tree -r --name-only HEAD` 查跟踪清单。`firmware/core/{stage1.ld,native_runtime.ld,native_veneers.S,ep5_rec_io.S}`、`firmware/ep5_art_finish.S` 和部分 `tools/*.c` 可能仅在 Git 对象中。用 `git show HEAD:firmware/core/native_runtime.ld` 核对。部分克隆缺对象时需联网或取得完整离线副本。|
|W14 本地归档|`reports/2026-12-26/host-package-2026-12-26/` 下的 `source.patch` 含 owner、夹具、测试及 `tools/{replay_menu.py,plugin_preview.py,replay_lut.c}`|只在干净的独立基线副本检查 `git apply --check "$patch"`（`patch` 指向补丁文件）。归档补丁 SHA-256 前缀 `d892cfad`，不能覆盖正在开发的树。|
|12 月 27 日本地增量|重点核对 `firmware/camera_ui.{c,h}`、`firmware/core/` 下 `native_api.h`、`native_runtime.c`、`ui_static.{c,h}`、`photo_core.{c,h}`、`plugin_api.h`、`ui_owner.c`、`plugins/{ui,lut}/plugin.c`、`tools/{build_native_core.py,build_ui_static.py,audit_ui_final.py,compile_lut.py}`、`looks/camera-pair/` 和对应测试|并行改动包括后台恢复、预载与动态 LUT、内存布局。接手时索取同一时点的 `git diff --binary HEAD` 以及未跟踪源码、归档和哈希清单。仅有 W14 补丁无法重建该状态。|

`reports/` 路径均为未入库的本地记录，按仓库根定位。文内源码链接指向公开文件，带“本地”的新符号需另取增量。旧文档缺页可用 `git show HEAD:docs/文件名`。不要用旧报告替代当前源文件的哈希。

## 2. 最小复现与证据等级

**主机 C99，优先 Linux 或 WSL。** 以下从仓库根执行，参考 Python 3.11.9、系统 `cc`（支持 C99、`-Werror`）。[测试驱动](../tests/test_ui_service.py) 的 `SOURCES` 是最小链接清单，自动在临时目录编译并运行，无需镜像、卡包、QEMU 或 GUI。

```sh
python3 -B tests/test_ui_service.py -v UiServiceHostTests.test_a_page_that_cannot_be_drawn_keeps_its_keys_stock UiServiceHostTests.test_the_config_record_persists_across_a_boot
# 仅 W14 及含对应夹具的后续工作树
python3 -B tests/test_ui_service.py -v UiServiceHostTests.test_priority_between_ticks UiServiceHostTests.test_phase_visibility_boundary
```

首行在干净版也有入口。每行应跑 2 项、无跳过，第二进程能读回 52 B 配置。`skipped` 先查 `cc`。缺方法查补丁。编译失败按首条编译错误查 `SOURCES` 与头文件版本。Windows 可用 `python -B` 替换 `python3 -B`，并将 `EP5_HOST_ZIG` 指向已有 Zig 0.13.0 可执行文件（W14 驱动），或在 WSL 内直接运行。

**可选主机回放。** W14 三个工具齐备，另需 NumPy 2.4.6、Pillow 12.2.0、示例图路径所需的 Tk，`EP5_UI_FONT` 指向本机中文字体文件。在 PowerShell 用 `python -B -m tools.replay_menu (Join-Path $env:TEMP ([guid]::NewGuid().ToString()))` 生成新目录，检查 `replay.json`、`replay.png` 和关闭/全量/减弱副本。本地 `tools/replay_menu.py` 使用主机 YUYV 适配器。回放的 JPEG 由主机生成。

**目标编译，Linux，输出只进临时目录。** 依 [工具链记录](MN103_TOOLCHAIN.md) 准备 `toolchains/mn103/bin/mn10300-elf-*`（GCC 14.3.0、binutils 2.45、libgcc）。只编 owner 不依赖外部模型或固件。后两条独立检查 CORE 和静态 UI，需要相应完整源码，可能因超限、布局或 ABI 不匹配而拒绝，保留错误及 map。

```sh
d=$(mktemp -d) || exit 1
x=toolchains/mn103/bin/mn10300-elf
"$x-gcc" -std=c99 -Os -mno-am33 -ffreestanding -fno-builtin -fno-pic -fno-common -fno-tree-loop-distribute-patterns -ffunction-sections -fdata-sections -Wall -Wextra -Werror -nostdlib -c firmware/core/ui_owner.c -o "$d/owner.o" && "$x-size" "$d/owner.o"
python3 -B tools/build_native_core.py --out "$d/core"
python3 -B tools/build_ui_static.py --out "$d/ui"
```

[CORE 构建](../tools/build_native_core.py) 不传 `--stage1-stock` 时只走 `build_runtime`。[静态 UI 构建](../tools/build_ui_static.py) 检查 `_state` 与 `EP5_UI_CTX_OFFSET`。[模型驱动](../tools/native_probe.py) 另需 `external/em10-fw` 提交 `6adb3bef36239859ae3fcd94b0dbb7db6de6ffa1`。W13 绑定验证还需授权来源的固定 E-P5 1.8 MAIN、匹配 overlay 和夹具，单独 Stage1 无法启动该验证。W14/W15 封装脚本依赖未随 Git 提供的 `.git/ep5-linux/`（QEMU 11.2.0、Linux 内核、initrd、交叉工具链等），先比对归档依赖清单（`reports/2026-12-26/host-package-2026-12-26/versions.json`）。原日志中的盘符和 guest 路径只用于溯源。

|等级与日期|能确认的事实|不能据此推出|
|---|---|---|
|历史真机，2026-11-13|[单机 RC2](rc2-first-trial.json) 拍得 `PB130084.JPG/ORF`，切回 Natural 可拍。[恢复记录](rc2-recovery-verification.json) 确认正常回到官方 1.8|W13 后续代码可安装，或异常启动也能恢复|
|静态及 CPU 模型，W13，提交 12-14|[绑定报告](EP5_UI_HOOK_BINDING.md) 记录合成控制器、显示调用、原厂转发|屏幕出现菜单、物理拨盘语义、快门抢占已成立|
|主机模拟，12-26|W14（`reports/2026-12-26/bridge-2026-12-26/REPORT.zh-CN.md`） 96 项中 92 通过、4 跳过，另有 Linux 补验。45 个色彩样例中 RGB 采样一致，互补色相邻的 4:2:2 解码与原 RGB 对照最大差可达 255|色度损失可逆，或机内 JPEG 也有相同误差|
|仅编译及静态核算，12-26/27|W15（`reports/2026-12-26/target-build-2026-12-26/REPORT.zh-CN.md`） 交叉编译并链接 Stage1，W16（`reports/2026-12-27/REPORT.zh-CN.md`） 核对段和哈希|该 Stage1 跑过目标菜单或测出最坏时延|

下文“源码”指 12 月 27 日工作树观察，“拟议”是待实现或待验收约束，“未知”需补证。本文仅核对入口、报告和配方往返，未重跑整套测试。

## 3. 谁能改状态、谁能写像素

实线是已有源码路径（含本地增量），虚线是待证的机身连接。图中“发布”指向下游交付一份稳定选择。

```mermaid
flowchart TD
    A[Stage1 文件任务] --> B[CORE.BIN 和模块清单]
    B --> C[效果注册表与 UI 服务]
    K[机身按键和退出通知] -.-> U[owner 队列与独立菜单]
    C --> U
    U -.-> O[OSD 借用和重绘]
    U --> L[配置和 SD 索引分步读表]
    L --> S[空闲时发布已确认配方]
    S -.-> P[只读取景源和独立后台帧]
    P -.-> O
    S --> J[REC 锁定本次拍摄的效果和表]
    F[原厂主图生产者] -.-> J
    J --> T[claim / process / submit 或 discard]
    T -.-> E[原厂 JPEG 编码器]
    F --> R[原厂 RAW 路径，插件无写权]
```

### 启动、兼容与卸载

- [stage1.c](../firmware/core/stage1.c) 的 `ep5_core_file_tick` 在 FILEFGND 推进 [bootstrap](../firmware/core/bootstrap.c)。从卡根 `EP5MODS/CORE.BIN` 读头、长度和 CRC，清 BSS、同步后才进入 [native_runtime.c](../firmware/core/native_runtime.c) 的 `ep5_core_start`。核对 profile、平台函数、CPU 和 [启动策略](../firmware/core/boot_policy.c)。更新入口、异常复位和重试熔断应保持原厂。启动因子何时有效、看门狗和跨重启行为仍需真机证据。
- [startup.c](../firmware/core/startup.c) 解析 `EP5MODS/LIST.TXT`（≤256 B、最多 8 项、大写 8.3 名、模块不重复，每行 `.E5P` 加可选 `.LUT` 或 `.CFG`）。[加载器](../firmware/core/plugin_loader.c) 校验 E5P1、ISA 89、范围、重定位和 CRC。[模块管理器](../firmware/core/module_manager.c) 分配 owner、同步可执行区并调 `ep5_plugin_start`。按清单启动、健康检查后才公开注册表。失败撤销发布，等读者退出，逆序停用。`stop` 返回忙或失败时保留引用和内存，禁止强行释放。CRC 仅查损坏，只使用来源可审计的模块。
- [照片 ABI](../firmware/core/plugin_api.h) 固定 `EP5_CORE_ABI=1`、`EP5_PROFILE_E108_18`、目标 32 位指针。[UI v2](../firmware/core/camera_ui_api.h) 在 v1 前缀之后扩展，先查能力和长度，再访问服务。[UI 模块](../plugins/ui/plugin.c) 是独立静态镜像，由 [服务](../firmware/core/camera_ui_service.c) 在 idle 启动和查询 vtable。旧插件仍收基础 `ep5_photo_pass`。本地只有核心声明 `EP5_CAP_LUT_AMOUNT` 且效果选择 `EP5_EFFECT_LUT_AMOUNT` 才传扩展表和强度。结构变动要同步构建器、目标布局断言和旧插件用例。
- [photo_core.c](../firmware/core/photo_core.c) 按注册顺序 `begin(token)`，1 启用、0 跳过，异常中止。只对已启用效果 `process` 和 `end`。token、顺序、配置、查找表与工作区从 begin 固定到终态，处理和排空期禁止换表、注销、释放。超时进入 draining，确认生产者已停止再回收。

### 独立菜单、配置与表

1. [ui_owner.c](../firmware/core/ui_owner.c) 的 `ep5_ui_owner_key` 只入两项队列。无 surface、未激活、未知键均交原厂。关闭时仅 OK（`0x900c`）请求打开。前台队列满时吞掉突发输入。`ui_apply` 消费后由 [camera_ui.c](../firmware/camera_ui.c) 处理根页、LUT、Film、插件、总关闭与状态。方向键浏览、OK 确认、BACK 退出。物理拨盘方向与参数尚待核验。
2. `ep5_ui_owner_surface` 保存的是描述符指针，必须比绑定期长，不能指向临时栈。主机要求 `fill/text` 和根页至少 24×9 字符格，LUT 页至少 42×13。现有 `ui_apply` 仍可能在文件任务重绘（`ep5_ui_owner_render` 渲染 hook 已在 Ticket 04 移除）。**拟议** 文件任务只发布页面快照和重绘请求，显示任务借层、绘制、提交、等消费完成再归还。失效先解绑并停收键。半按、回放、失焦、关机同步调用 `ep5_ui_owner_release` 并原样转发，禁止等文件 tick 或在输入/绘制回调读卡。
3. `EP5LUT/UI.EP5` 是 52 B 的 EP5UI01，20 B 头和 32 B 负载含开关、插件掩码、分组、槽、编号、CRC、模式、变体、Q8 强度。`ep5_camera_ui_config_take/execute/finish` 以挂载代次和票号排除迟到结果。**干净版** 打开菜单时安排读取。**本地** `ep5_ui_owner_tick → op_step` 在空闲后台也推进，首次读回后才允许同步。缺文件用默认值，坏记录不自动重写。`ui_store_replace` 直接写后读回核对，掉电可能丢旧值，未证明原子替换。下次挂载须重新核验，不能复用旧卡指针。
4. 插件启动资产在 `EP5MODS/`，菜单数据在 `EP5LUT/`，两者不可混用。[分组](../firmware/lut_bank.c) 的第一组用根目录，后两组用 `B02/`、`B03/`。`INDEX.EP5` 映射槽与 `L0000001.LUT` 等文件。[lut_job.c](../firmware/lut_job.c) 每步至多一次 I/O、512 B 分块，检查表头、长度、编号、CRC 和 EOF，关闭成功并完成转换后才交换 staging/active。换卡或新选择取消旧任务，持续推进到关闭完成。分块不能保证驱动不阻塞。
5. **本地** 17³ 启动表占用的 33³ 分配内另放两份不重叠的 17³ 表。`sync_photo_menu` 按模块 owner 匹配效果，在同一挂载、idle 且无 reader 时发布掩码、表和 Q8。动态表须与已确认的组、模式、变体、编号及 CRC 匹配，未就绪跳过该效果。`ui_busy` 期间新拍摄可能走原厂，必须统计漏用风格。当前启动使用固定初始挂载号，真实换卡通知、旧指针撤销与并发安全仍需验证。

### 取景、成片和原片

|路径|已有入口与资源归属|风险和失败语义|
|---|---|---|
|取景|[film_preview.c](../firmware/film_preview.c) 的 `ep5_preview_render` 只读源，使用私有 LUT 与不重叠后台帧。`current` 查代次，`present` 再检查并交显示方|缺生产调用方。快门优先，过期丢帧，保持读租约至返回。禁止预览占有拍照缓存或提交半帧。|
|快门 JPEG|[模式门禁](../firmware/core/photo_mode.h) 限 CPU0 普通 REC、ART 针孔 I、4:3 全尺寸主图。`before_send` 固定 reader，`before_jpeg` → [`ep5_rec_render`](../firmware/core/ep5_rec.c) → `ep5_core_photo_ready` → [LUT 插件](../plugins/lut/plugin.c) → [`ep5_film_apply`](../firmware/film.c)。[DMA 守卫](../firmware/core/dma_guard.c) 管交接。|`claim` 假定 4608×3456、stride 9216、全范围 BT.601 YUYV，尚未在机身证实。未接管时原厂直通。接管后 claim 失败可报 `0x9a06`。写过像素后异常必须 discard，禁止提交半成品。`released` 后才撤销 reader。通用 JPEG、其他 ART、缩略图和其他画幅保持禁用或原厂。|
|ORF|原厂独占 RAW 缓冲及文件，插件只接触获准的派生帧。样片先备份、只读，记录来源及哈希。|同一 ORF 重显影前后哈希须一致，另验快门配对 ORF 严格解码、可见区和元数据。两次曝光文件哈希无须相等。重显影和快门直出分开验。|

## 4. 内存与时序账本

以 [native_api.h](../firmware/core/native_api.h)、对应链接脚本、同轮 ELF 符号为准。窗口互相独立，余量不能相加或转借。

|对象|证据和预算|再改时必须查|
|---|---|---|
|Stage1|12-27 双预设快照 6568 / 8176 B，余 **1608 B**。旧 W15 `ui_owner.c` 哈希前缀 `9b00b4cf` 的基线，6316 B 初始化含对齐，另 232 B BSS，8176 − 6548 = **1628 B**|新 owner 或平台源码须重新链接，检查 map、BSS 和峰值栈。W15 最大单函数静态帧 128 B，调用链和中断另计。|
|CORE|12-27 `native_runtime.c` 哈希前缀 `55af9976`，`-Os` 初始化跨度 15328 B，BSS 2820 B，合计 **18148 / 20480 B**，余 **2332 B**。更早快照超 808 B|移出固定区的启动暂存另向平台申请 4096 B，须验分配失败、对齐、不重叠、寿命和回收。|
|静态 UI|窗口 32640 B。公开基线固定上下文偏移 26080 B。12-27 本地链接快照偏移 26640 B，BSS 4284 B，占 30924 B，余 **1716 B**|重验 `_state`、清零范围、镜像与 CORE 配对、构建脚本断言。单次 ELF 链接不代表整套构建通过。|
|插件与数据|arena 4096 B，32 B 对齐。有资产槽 3072 B，无资产槽 1024 B。本轮 LUT 执行占 3028 / 3072 B，余 **44 B**。序列化 3120 B 由启动暂存承载。17³ RGB16 单表 29478 B，33³ 单表 215622 B，文件头另 24 B|两个有资产模块不能同时按现行分配进 arena。堆峰值、碎片、取景后台帧、显示层及缓存同步成本未知。|

12-27 本地证据在 `reports/2026-12-27/ep5-device/` 的 `REPORT.zh-CN.md`、`inputs.sha256`、`current.log` 第一组链接和旧 `mn103-map.log`，以及 `reports/2026-12-27/camera-integration/` 的 `link-summary.txt` 和 `mn103.log`。后者 UI 和 LUT 有 RWX 段警告，需复核。目标产物只做离线编译，未验证平台分配。核对时 `tests/test_ui_service.py` 仍有 26080 B 偏移与 3200 B 静态暂存的旧断言。若接手时仍在，须对照链接与分配证据更新相应契约测试，不能把局部冒烟当作整套通过。

**时序未知。** 用同机原厂基线记录输入→交还、请求→显示完成、读卡最长阻塞、预览帧间隔/丢帧、主帧可写→编码器接收、快门→落盘、看门狗期限和栈高水位。报告样本量、P95、最大值和失败次数。取得设备截止时间再设预算。超时优先丢预览，无法保证独占期内完成则禁止接管拍摄。

## 5. 纵向示例与设备证据

**以“细颗粒 24”为例。** 这条路线在干净版可验证格式和插件，不需要双预设增量。

1. 用 [FilmConfig](../ep5studio/native_card.py) 设 `grain=24`、`amount_q8=128`（一半），其余保持默认。项目根可直接执行下列纯内存校验，预期输出 `68 0`，即 36 B 头加 32 B 负载，无额外工作区。

```sh
python3 -B -c "from ep5studio.native_card import FilmConfig,pack_cfg01,unpack_cfg01; c=FilmConfig(grain=24,amount_q8=128); b=pack_cfg01(c); assert len(b)==68 and unpack_cfg01(b)==c; print(len(b),c.scratch_bytes)"
```

2. [配置解析器](../firmware/core/plugin_config.h) 校验 EP5CFG01。离线夹具采用 `GRAIN.E5P FILM0001.CFG` 这一行清单。模块 `bind` 固定负载，[grain 变体](../plugins/film/README.md) 经 [插件](../plugins/film/plugin.c) 根据 token 和强度处理，结束后解除占用。颗粒版拒绝光晕、泛光、清晰度和额外工作区。完整空间效果版超出现行部署约束。
3. Linux 执行 `python3 -B tests/test_film_plugin.py -v FilmPluginHostTests.test_grain_variant_rejects_spatial_and_keeps_lifecycle`。目标编译另需第 2 节的交叉工具链和临时目录 `d`，可用 `python3 -B plugins/film/build_variant.py --variant grain --out "$d/FILM_GRAIN.ep5p"`。比较关闭、半量、全量、非法配置及停止重载。**拟议** 若要从 Film 页调该预设，给已确认配置增加版本化映射，在帧边界同步。当前 `film_on/film_amount_q8` 与 CFG01 的完整联动未证实，不能只改标签就宣称成片生效。

**本地双预设对照。** 具备增量并已按第 2 节创建临时目录 `d` 时用 `python3 -B tools/compile_lut.py --camera-pair --out "$d/pair"` 在空目录生成数据。检查 `EP5LUT/` 的索引、两张 17³ 表、UI 记录，以及 `EP5MODS/` 的清单和启动表。这里不含 CORE 和插件可执行文件。`reports/2026-12-27/camera-integration/pair-smoke.log` 记录主机冒烟 PASS，Warm 暖负片和 Silver 高反差黑白满量样本值分别为 `afad5d57` 与 `80cc8052`，Silver 半量及恢复后均为 `9abd6d55`，加载中、坏表和关闭时回到 `b4ae5a57`。这些值仅用于同一夹具比对。

### 实机前必须取得

- **设备与退出**　记录机型、1.8 版本、拨盘分配、原厂菜单/快门/回放/关机基线。索取厂商或授权渠道的图层、字体、颜色、刷新完成、按键产生任务和半按/全按/抬起顺序记录。菜单录像能确认操作，不能证明接口或并发安全。参考 [显示静态记录](EP5_DISPLAY_API.md) 和 [控制说明](EP5_CAMERA_CONTROLS.md)。
- **帧与原片**　需带时间戳的生产完成、读写授权、缓存同步、提交和释放记录。经许可导出同次曝光的彩色及灰阶编码前帧、尺寸、裁切、行距和 JPEG，另存只读 ORF、摘要和设置。[比较工具](../tools/compare_capture_frame.py) 只能筛选布局候选。分别比较关闭、恒等、Warm、Silver，检查中性灰、色块、共享色度边缘、裁切、配方代次和快门延迟。独立保留原厂对照。
- **历史故障与恢复**　[2026-11-13 ART 故障](NEUTRALIZATION_FAILURE.md) 出现菜单仍可见、取景全黑、快门与正常关机失效，P/A/S/M 仍可用。任务列表正确无法证明 ISP 完整工作。RC2 仅证明一台可正常进入升级流程的机身恢复过官方 1.8，未覆盖 W13、断电或无法启动。
- **停止条件**　缺专门试机许可、版本和来源匹配的官方恢复材料、可靠供电、照片备份、可达的正常恢复入口或已确认能救援无法启动机身的厂商/授权维修渠道，任一项缺失都不写设备。未解决布局、权限、帧归属、快门交还、ORF 安全或异常回收问题时不发布可安装版本。出现黑屏、漏拍、无法退出、文件损坏或异常复位，立即停止本轮验证，留存证据并走已确认的恢复渠道。

## 6. 并行实施与工期（拟议）

以一台 E-P5 1.8、两名全职工程师（平台与实时系统、成像与插件各一名）、共享设备和独立复核支持估算。只覆盖独立菜单、两款 17³ 预设、已验证的单一拍摄载体、预览及 RAW+JPEG。暂不计通用 JPEG、视频、连续拍摄、多机型或 Windows 功能扩展。

|任务和工作量|前提与改动入口|预期及最小验收|失败处理|
|---|---|---|---|
|A 固定基线与恢复，1–2 人周|同轮源码和工具链。`tools/build_native_core.py`、`build_ui_static.py`、`boot_policy.c`|布局、旧 ABI、异常配置和分配失败可复现。设备身份和恢复证明齐全|冻结对应产物，缺救援则只做离线工作|
|B 屏幕和快门，2–3 人周|A、授权 GUI 与事件接口。`ui_owner.c`、`camera_ui.c`、Stage1 源清单|真实屏幕可见、可刷新。半按抢占、全按拍摄、回放和关机正常，失层后无隐形操作|解绑层、清队列，保留原厂输入|
|C 配置与 LUT，2–3 人周|可与 A 并行。`op_step`、`lut_job.c`、`sync_photo_menu`|冷启不打开菜单也能恢复。切表中拍摄无混表，坏 CRC、掉卡和迟到结果均无越界写|取消并排空任务，未验证效果旁路|
|D 取景，2–4 人周|B 的显示契约、C 的选择快照、取景读租约。`film_preview.c`|彩色/灰阶对照匹配所选风格，帧过期不提交，快门不等预览|撤销提交并回原厂取景|
|E JPEG 与 ORF，3–5 人周|A、C 和编码前独占契约。`ep5_rec.c`、`dma_guard.c`、`before_jpeg`|先只读确认格式与时序，再验恒等与两款实拍，主图只提交一次，配对 ORF 完整|接管前直通，接管后失败丢弃并排空，停用该模式|
|F 联调与适配，2–3 人周|B–E。`photo_core.c`、`plugins/lut/plugin.c`、`camera_ui_service.c`|同一确认配方贯穿菜单、取景、JPEG。压力下不锁快门，记录超时和丢帧|降预览频率或禁用未达标路径，重新评估目标|
|G 恢复验收与交付，2–4 人周|F、授权与独立复核。[验收模板](verification/hardware-acceptance.template.md) 与构建清单|复现构建，完成正常与异常回退证据、原片抽查、支持清单和第二人接手复跑|保留不可安装状态，列出阻断项|

**合计约 14–24 人周。** 设备、可靠接口、可用恢复通道和授权已齐后，双人并行约 **9–16 个日历周**。依据是 A/C 可并行、B 后可做 D、E 能与显示线交错，最后 F/G 共享机身串行。单人约 **14–24 周**。这是按改动和验收环节拆分的工程估算，未以测试运行秒数推算研发时间。

**等待单列，当前无法给出交付日。** 获取厂商接口、设备排期、维修和授权等待无可靠上限。无设备时先推进 A 的离线部分和 C。若需重做内存分配、变更像素格式、查明超时或增加拍摄模式，按受影响任务重估。若无合法可用的帧交接、无安全恢复路径，或最小效果仍超过可写窗口，当前方案无法交付，不能靠延长排期保证成功。

## 7. 每轮交接记录

每次合入、工具链变化或实机取证后，更新页首日期与范围、证据表和预算。按 `git status -sb`、`git diff HEAD --stat`、`git ls-files --others --exclude-standard` 重建清单。对齐源码、构建参数和日志哈希，同轮按链接末端减基址重算占用。旧数字保留基线名。仅重跑受影响的用例并记录跳过原因。私有证据仅写相对路径和摘要。

```text
日期 / 负责人 / 下一位接手人
分支 / 提交 / 未提交补丁与额外文件摘要
设备版本与授权范围 / 工具版本 / 命令 / 输入与产物 SHA-256
本轮改变 / 已验证行为 / 等级（真机、模型、主机、仅编译、静态、拟议、未知）
Stage1、CORE、UI、插件占用和余量 / 堆栈峰值 / 帧时序
样片编号 / ORF 保留结果 / 恢复证据 / 失败与跳过
仍不可做的操作 / 下一步入口、依赖与最小验收 / 估时变化
```
