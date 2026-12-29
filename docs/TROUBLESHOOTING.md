# E-P5 实证踩坑与排障索引（TROUBLESHOOTING）

> 本页只汇总本仓库**已有代码、文档或提交记录实证过**、且容易重复踩的坑，不预测未验证的硬件故障。当前所有新链路仍为 `model-verified`：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。

## 1. 卡包内人类说明与真实镜像不一致（W18 教训）

- **已发生的事实**：提交 `5abce9b` 只改了试验清单 `manifest` 的 W18 接线描述，而打包器生成的 `先读.txt` 标题虽写 W18，正文却仍保留 W16/W17 的结论（“包内固件字节与 W16/W17 相同、看不到菜单、按键回原厂”），但 `b219d5b` 早已把 ART 行桥接代码编进交付镜像；同时冻结的 `installer/` 里还夹着一份更早的 W16 `READ-ME.txt`。该矛盾由 `ebfcdb2`（`docs(package): align the trial manifest with the delivered wiring`）修正。后续又经历 `9d62fdf`（改为只发原始卡镜像、只保留一套卡根文档并加部署门禁 `tools/card_package.py`）、`a2bca6f`（W19 改名说明）和 `a149126`（W20 改名说明）多轮文档追镜像。
- **相关路径/提交**：`tools/package_ui_candidate.py`、`tools/card_package.py`、[EP5_DEPLOYMENT.md](EP5_DEPLOYMENT.md)（W19 包结构与门禁段）、[EP5_ART_ROW_TEXT_RUNTIME.md](EP5_ART_ROW_TEXT_RUNTIME.md)。
- **防踩规则**：验证卡包不能只看 `READ-ME.txt`/`先读.txt` 的标题或自述，要同时核对解码 MAIN 的字节/常量、manifest、卡根文件集合与打包门禁脚本。历史镜像内嵌说明若无法重打包，必须明确声明“以哪一份外部文档为准”。
- **同类现存措辞矛盾（截至 `76689b1` 保留原样）**：提交 `76689b1` 标题含 `package installable pinhole-pair SD card`，[EP5_FILM_ART_PAIR.md](EP5_FILM_ART_PAIR.md) 也写“已可制作可刷写测试卡包”，但同页与构建清单明确 `installable=false`、`camera_ready=false`、`physical_camera_test=false` 且未上机。这里“可刷写/installable”只描述**容器格式可封装**，权威状态以三个 `false` 标志为准。

## 2. 2026-11-13 ART 全量中性化黑屏事故

- **已发生的事实**：刷入 `film-full-7`（SHA `836ff145…`，把 13 个效果函数指针 MOV 立即数清零）后，ART 菜单图标/名称正常，但**取景全黑、无法快门、无法正常关机（只能拔电池）**；P/A/S/M 档完全正常。根因教训是离线探针只验证了“任务列表只剩 RAW→YC”的列表构造，没有验证 ART 实时取景预览、ISP/任务调度器是否接受“无效果”配置。后续探针还在中性显影末尾复现了快门任务缺少成功回复。
- **修复与证据**：回退到保留全部 13 个非零效果指针、只改色度曲线的 RC2/SAFE-7 机制（`docs/NEUTRALIZATION_FAILURE.md`）。原厂效果含空间副作用（针孔暗角、立体移轴模糊等），不能用清零指针粗暴消除。
- **必读文档**：[NEUTRALIZATION_FAILURE.md](NEUTRALIZATION_FAILURE.md)、[NATIVE_CONTRACTS.md](NATIVE_CONTRACTS.md)、[NATIVE_FILM_PACK.md](NATIVE_FILM_PACK.md)。
- **附带坑：把解码 MAIN 哈希当成升级容器哈希**：[EP5_DEPLOYMENT.md](EP5_DEPLOYMENT.md) 第 8 节记录了 W4 文档写反、W5 更正的案例——官方升级容器/恢复文件 SHA-256 为 `cc59a4e1…`（44,826,624 B），解码后的 MAIN 哈希 `dfe255e4…` 只用于核对补丁点，不能当恢复文件指纹。

## 3. MN103 32 位/16 位未对齐访存与 DMA 对齐红线

- **指令级陷阱**：MN103 的 32 位（及 16 位半字）访存要求相应地址对齐；在 C 代码里把字节缓冲强转成 `uint32_t*`/结构体指针、或使用 packed 结构体跨未对齐地址读写，会触发对齐异常/陷阱。本仓库的 `tools/native_probe.py` 对**非对齐访问直接停止执行**，并用独立汇编用例验证了这一行为（[FINDINGS.md](FINDINGS.md)“原版指令测试的范围”节）。在真实固件里，未对齐异常若发生在拍摄钩子或 ISR 内，表现可能是任务卡死而非干净回退。
- **DMA/帧缓冲更严格的对齐约束**：[EP5_DMA_CACHE_CONTRACT.md](EP5_DMA_CACHE_CONTRACT.md) 要求像素对地址与字节数为 2 B 对齐，帧起点、行距、容量与缓存行（默认 32 B、2 的幂）满足对齐与 no-partial-line-sharing。
- **极易误判的一点**：DMA 守卫拒绝不是“退回原厂不加滤镜”，而是 fail-closed 把本次拍摄置为 `EP5_REC_IO_ERROR (0x9a06)`。如果机身真实帧起点或行距不整行对齐，现象会是**每次拍照都报 ART I/O 错误**（`0x9a06`），详见该契约第 2、7 节。

## 4. Stage1 / CORE / 静态 UI / arena 容量红线（`76689b1` 实测）

`76689b1` 针孔双片配置的 MN103 GCC 14.3 链接实测（原始出处：[EP5_FILM_ART_PAIR.md](EP5_FILM_ART_PAIR.md)）：

| 区域 | 预算 / 窗口 | `76689b1` 实际占用 | 实测余量 | 备注 |
| --- | --- | --- | --- | --- |
| Stage1 | 8,176 B 窗口 | 内存 7,877 B（初始化 7,468 B） | **299 B** | 窗口位于 MAIN `0x7e128010` 一带，与静态 UI 相邻 |
| CORE | 20,480 B 槽预算 | 内存 18,732 B；`CORE.BIN` 文件 15,968 B | **1,748 B** | 余量按 CORE 内存占用计，文件尺寸另算 |
| 静态 UI | 32,640 B 窗口 | 内存 32,004 B（初始化 27,720 + BSS 4,284） | **636 B** | 区间 `0x7e120080–0x7e128000`；`_state` / `EP5_UI_CTX_OFFSET` 必须与链接结果同步 |
| LUT 执行槽 | 3,072 B arena | 3,028 B（初始化 2,988 + BSS 40；包文件 3,120 B） | **44 B** | arena 按 32 B 对齐累加 |

补充红线与坑：
- 整个插件 arena 只有 **4,096 B**：有资产插件预留 3,072 B、无资产插件 1,024 B；`LUT + MONO`（3,072 + 1,024）恰好占满 4,096 B，而两个有资产插件要 6,144 B，会被直接拒绝且不发布（[CORE_PLUGIN_ARCHITECTURE.md](CORE_PLUGIN_ARCHITECTURE.md)、[EP5_DEPLOYMENT.md](EP5_DEPLOYMENT.md)）。
- 默认与 ART 配置的 UI 链接存在 **RWX 段警告**（`EP5_FILM_ART_PAIR.md`），单次 ELF 链接成功不等于所有模块闭包都通过。
- 历史文档尺寸口径常不同（如早期 30,044 B UI 模块、26,080 B initialized 快照 vs 后续 32,004 B 双片快照），**引用余量必须写明对应提交与链接配置**，不要拿 W6/W11 的旧余量推断当前分支。
- 按 ADR-0001 主线将剥离针孔互斥分支和自绘覆盖层以释放容量，但回收多少字节必须以剥离后重链接报告为准。

## 5. `LIST.TXT` 的 CRLF 与 5–12 字符限制

- 冻结解析器在 [firmware/core/startup.c](../firmware/core/startup.c)，规范见 [EP5_DEPLOYMENT.md](EP5_DEPLOYMENT.md) §1 与 [EP5_CAMERA_DEVELOPMENT.zh-CN.md](EP5_CAMERA_DEVELOPMENT.zh-CN.md)：
  - **严格 CRLF**（`\r\n`）换行、无空行；行序就是初始化/注册/处理顺序（如 `LUT.E5P` 与 `MONO.E5P` 顺序不同语义不同）。
  - 文件 ≤256 B、最多 8 项、拒绝重复模块；模块/资产名只接受 **5–12 个字符**的 `[A-Z0-9_-]`（大写 8.3 形式），每行是 `.E5P` 加可选 `.LUT` 或 `.CFG`。
  - **常见踩点**：构建输出名 `FILM_GRAIN.ep5p`（14 字符）直接拷上卡会被启动器拒绝，卡上必须命名为 `GRAIN.E5P`；色表名固定 `L0000001.LUT` 这类合规 8.3 名，资产魔数是 `EP5LUT01`（24 B 头）或 `EP5CFG01`。在 Linux/Git Bash 用默认 LF 生成清单也会踩解析坑，须由卡包构建器输出 CRLF 并用 `tools/verify_native_card.py` 核对。
  - 缺 `LIST.TXT` 时核心**不发布**并记 `EP5_BOOT_MISSING`（非致命失败，原厂路径继续可用），见 [EP5_BOOT_POLICY.md](EP5_BOOT_POLICY.md)。

## 6. 按键钩子 `save_all` 后必须重装 `d0/d1`（及其他调用约定坑）

- **实证问题**：在 `_ep5_key_entry` veneer（`firmware/core/native_veneers.S`）中，`save_all` 把寄存器存进 64 B 帧的**最后一拍会把 `mdr` 写回 `d0`**。如果紧接着调 C 处理函数前不从帧里重装 `(24,sp)→d0`（事件）与 `(28,sp)→d1`（参数1），owner 永远看到事件 `0`，表现为“钩子明明命中，但任何按键都没反应”（W13 实测发现）。
- **出处与配套纪律**：[EP5_UI_HOOK_BINDING.md](EP5_UI_HOOK_BINDING.md)。同一文档还规定：未绑定可绘制 surface 或画不出页面时必须返回 0 交还原厂（不能 OK 打开隐形菜单）；`owner_key` 只做内存状态与队列写入，**不在 GUI 按键回调里做文件 I/O**。
- 上游经验同样记录过 **GUI 回调读卡导致真机冻结、而模拟器未重现**（E-M10 的 `notes/plugins.md` / `loader.c`，引述于 [FILE_SERVICE_MAP.md](FILE_SERVICE_MAP.md)）。在 E-P5 上读卡、预载 LUT 或参数包应放在 FILEFGND 空闲路径，不在 GUI 按键回调或快门回调里同步读卡。

## 7. 针孔探针的 `EP5LUT/` 预载与 `EP5UI.STAT` 判读陷阱

仅用于已冻结的针孔探针（`76689b1`）复盘或一次性管道测试，细节见 [EP5_FILM_ART_PAIR.md](EP5_FILM_ART_PAIR.md)：
- 卡根必须带齐 `EP5LUT/` 下的 `INDEX.EP5`、`UI.EP5`、`L0000001.LUT`、`L0000002.LUT`；缺目录或缺文件会导致后台预载失败，针孔 I/II 静默回退原厂请求——**拍出来像原厂不一定代表链路正常，也可能是预载没就绪**。
- `EP5UI.STAT` 可能残留旧文件，没生成新文件也可能是写入失败；必须核对本次冷启新产生的记录。`U` 行末字段 `0007` 只表示双表就绪，不证明 JPEG 像素已按预期处理；两表未匹配时也不会报错黑屏，而是直接保留原厂请求。


## 8. Ticket 07b `EP5LUT/` 热换与 `EP5UI.STAT` Q 行

- `EP5LUT/Q0000001.QLT`（Warm）与 `Q0000002.QLT`（Silver）由 `tools/compile_qlut.py presets --sd-83` 生成；文件名必须是**大写 8.3**。缺文件、长度错、magic/CRC/矩阵/短名/曲线错误或旧 `sequence` 均 fail-closed 回到原厂表，不阻塞拍摄；状态码见 `docs/EP5_QLUT_FORMAT.md` §6。
- `EP5UI.STAT` 现为三行固定 `C/U/Q`（退役的 `K` 行不再输出）；Q 行 `status` 为 `0002` 才表示当前 QLUT 活动，`0000`/`0003` 表示原厂值。`sequence == 0` 是无效哨兵；代次按槽位（slot-scoped）比较且支持 u32 回绕。
- 拍摄/忙期间热换请求被冻结（零文件 I/O、不切表），回到 FILEFGND 空闲后才生效；未在真机验证共享 `+0x300` 副本的硬件读者边界（见调研报告 §5.5）。
