# E-P5 EP5MODS 卡包部署与恢复

2026-12-14。适用分支 `thrains0220-byte/ep5-w6-boot-wiring`（基线 `52099d6`），插件契约 `EP5_PLUGIN_CONTRACT_V1`。本文描述**研究候选卡包**的目录、部署、切换、真机验收矩阵和恢复步骤。

> **W19 交付包结构**：`reports/ep5-ui-candidate.zip` 的卡上路径只放 44,826,624 B 原始镜像
> （`DCOLYMP/E1089999.BIN` 与 `RECOVERY/E1089999.BIN.recovery`，头 `4F 45 10 80`），
> 不再附带 `installer/`、`recovery/` 两个 15 MB zip 外壳；卡根文档只有一套。
> 结构闸门是 `tools/card_package.py`，`tools/audit_ui_final.py --package` 与 tier3
> `card-package-deployability` 都调用它；负控制会把外壳放回 `DCOLYMP` 路径并要求失败。
> 报告见 `reports/ep5-w19-package-deployability.md`。

**当前状态固定为：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。** 模型证据全部通过不等于真机可用；未完成第 6 节矩阵前不得声称 `camera-verified`。

## 1. 卡包目录结构

```
<卡包>/
├─ EP5MODS/                ← 相机读取的目录（大写 8.3 名称）
│  ├─ CORE.BIN             卡上核心（由 Stage1 加载，不是升级固件）
│  ├─ LIST.TXT             CRLF 换行；行序 = 初始化/注册/处理顺序
│  ├─ LUT.E5P    + L0000001.LUT      LUT 卡（EP5LUT01 资产文件：17³=29,502 B / 33³=215,646 B，其中 24 B 是头）
│  ├─ GRAIN.E5P  + FILM0001.CFG      Film 卡（grain-only + EP5CFG01）
│  └─ MONO.E5P（可选）     与单一资产插件组合，两种顺序语义不同
├─ SHA256SUMS              每个卡的 SHA-256（不是签名）
├─ manifest.json           模式、arena、插件/核心尺寸、来源哈希
└─ 先读.txt                人类可读的边界说明
```

冻结的启动语法（`firmware/core/startup.c`）只接受 5–12 个字符、`A-Z 0-9 _ -` 的模块/资产名。因此：

- 构建产物叫 `FILM_GRAIN.ep5p`，**卡上文件名必须是 `GRAIN.E5P`**（`FILM_GRAIN.E5P` 为 14 字符，会被启动器拒绝）；
- 色表资产固定为 `L0000001.LUT`，纹理配置为 `FILM0001.CFG`。

尺寸区分：EP5LUT01 资产文件 = 24 B 头 + 色表本体。17³ 色表本体 29,478 B（资产 29,502 B），33³ 色表本体 215,622 B（资产 215,646 B）；`ep5studio/preview.py` 与 `LUT.E5P` 插件接收的是**色表本体**。

`LIST.TXT` 允许的 profile（严格 CRLF、无空行、重复模块拒绝）：

```text
# LUT
LUT.E5P L0000001.LUT

# Film（grain-only）
GRAIN.E5P FILM0001.CFG

# LUT + 去色（顺序有语义）
LUT.E5P L0000001.LUT
MONO.E5P

# 全关
```

arena 只有 4,096 B：带资产插件预留 3,072 B，无资产插件 1,024 B，按 32 B 对齐累加。**LUT 与 Film 默认互斥**（3,072 + 3,072 > 4,096），同时出现会被拒绝。

### 1.1 生成命令

```powershell
# 1) 构建 Stage1 覆盖镜像 + 卡上核心 + LUT/MONO 插件，并跑 REC/JPEG 模型
wsl --exec python3 tools/verify_native_core.py --out build/deploy/native-core

# 2) LUT 卡（17³ / 33³，.cube 在宿主侧编译）
python -X utf8 tools/build_native_card.py --out build/deploy/lut-33 --mode lut `
  --core build/deploy/native-core/core/CORE.BIN --lut build/deploy/native-core/lut.ep5p `
  --cube build/deploy/WarmNegative.cube --side 33

# 3) Film 卡（必须在 WSL 中走 grain 构建入口）
wsl --exec python3 tools/build_native_card.py --out build/deploy/film-grain --mode film `
  --core build/deploy/native-core/core/CORE.BIN --grain 50

# 4) 卡包校验（不需要工具链）
python -X utf8 tools/verify_native_card.py --card build/deploy/film-grain `
  --out build/deploy/verification/film-grain.json
```

数值示例来自本轮实测（提交见集成报告，`build/deploy/` 已被 Git 忽略）：

| 卡包 | 内容 | 文件字节 | arena |
|---|---|---:|---:|
| `lut-17` | `CORE.BIN`+`LUT.E5P`+`L0000001.LUT`(17³) | 12,352 / 3,076 / 29,502 | 3,072 |
| `lut-33` | `CORE.BIN`+`LUT.E5P`+`L0000001.LUT`(33³) | 12,352 / 3,076 / 215,646 | 3,072 |
| `lut-mono-33` | 上述 + `MONO.E5P` | +768 | 4,096 |
| `film-grain` | `CORE.BIN`+`GRAIN.E5P`+`FILM0001.CFG` | 12,352 / 1,836 / 68 | 3,072 |

`GRAIN.E5P` 只有 1,836 B（initialized 1,692 + BSS 60），空间 FX 变体 `FILM_FULL_FUTURE.ep5p` 为 4,148 B，超过 3,072 B 预留，明确 `non-deployable/future`，卡包生成器会拒绝它。

### 1.2 Stage1 是否必须

**必须。** `EP5MODS/` 只是数据结构，卡上核心要被原厂旁路加载：实验 Stage1（`Stage1.research.bin`，4,644 B memory / 4,460 B initialized，W6 复审修复后数字）由实验升级容器写入，之后才在 FILEFGND 空闲点读取 `C:\EP5MODS\CORE.BIN`。Stage1 与容器见 `docs/NATIVE_CORE_TRIAL.txt` 与 `tools/build_native_core_trial.py`；`CORE.BIN` 与 `Stage1.research.bin` 都不是官方升级 BIN。

官方恢复包与 EP5 核心完全独立：恢复卡只放原厂 1.8 镜像与原厂 `DCOLYMP` 目录，不得包含 `CORE.BIN`、`LIST.TXT`、`Stage1.research.bin` 或任何插件/资产；恢复包按自身 SHA-256 指纹核对，详见第 8 节。

## 2. 部署前备份与官方恢复包

1. 拷出相机内全部照片/视频并核对数量与总字节。
2. 记录当前设置：ART 模式（本候选只覆盖**针孔 I**）、图像模式、画幅（全尺寸 4:3）、保存格式、存储设置。
3. 准备官方 1.8 恢复包：`data/ep5-stock/OLY_E_108_1800_0000_0000.BIN`，**44,826,624 B，SHA-256 `cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd`**（这是原厂升级容器；`dfe255e4…` 是它解码后的 MAIN 镜像哈希，用于核对补丁点，**不是**恢复文件的指纹——W4 文档此处写反，W5 更正）。按 `docs/UPDATE_LED.md` 的官方更新流程单独放一张卡，与候选卡物理分开；该包不包含任何 EP5 核心或插件文件。项目重建的恢复容器在 `DCOLYMP/E1089999.BIN`，同一个 `cc59a4e1…` 指纹。
4. 校对候选卡：`SHA256SUMS` 与 `verify_native_card.py` 输出一致；不得手工改名或混入其它卡包文件。
5. 电池充满（官方更新要求），相机已关机、未连 USB。

## 3. 关机换卡、启动顺序与预期现象

1. **关机**（不要热插拔）。
2. 插入含 `EP5MODS/` 的 SD 卡；若使用实验 Stage1，按 `docs/NATIVE_CORE_TRIAL.txt` 流程先完成 Stage1/容器写入。
3. 开机：预期正常进入拍摄界面；ART 菜单选择**针孔 I**，全尺寸 4:3。
4. `CORE.BIN` 校验失败、缺 `LIST.TXT`、坏插件、arena 不足、**健康检查失败**时，**应回退到原厂路径**（正常拍照，不出现本插件的调色/纹理）。状态机、原因码与逐项模型证据见 [`EP5_BOOT_POLICY.md`](EP5_BOOT_POLICY.md)。
5. 首次确认：半按对焦、拍 1 张、回放 1 张、正常关机。
6. 一次性测试载荷：`LIST.TXT` 里的 `TEST.E5P` 行每个挂载纪元只执行一次；消耗后该行被丢弃，同一张卡再读只跑正式载荷（或全关）。测试包损坏时那一轮回原厂，重试时回正式载荷。**文件不会被自动删除**（ABI v1 无删除原语），试完请手动移出卡包。

预期现象：LUT 卡首拍出现明确色彩改变；Film 卡（grain 50）只增加亮度颗粒，色度与行填充不变，无光晕/柔光/清晰度。**不得**出现 ART 预览黑屏、快门无反应、关机卡住——出现即执行第 7 节。

## 4. LUT / Film 切换方法

- 二者默认互斥：切换必须**关机换文件**，不支持机内选表或热切换。
- LUT→Film：关机 → 把 `LUT.E5P`/`L0000001.LUT` 移出 `EP5MODS`，放入 `GRAIN.E5P`/`FILM0001.CFG` → 开机。
- Film→LUT：反向操作。`MONO.E5P` 可与任一单一资产插件组合，行序决定先调色后去色或反之。
- 想全关：清空 `LIST.TXT`（文件必须存在）或移除 `EP5MODS` 目录。
- 每次切换后按第 6 节重新做冷启动与对照。

## 5. 证据与校验

每个卡包都要留下：

```powershell
python -X utf8 tools/verify_native_card.py --card build/deploy/<卡包> --out build/deploy/verification/<卡包>.json
wsl --exec python3 tools/verify_native_card.py --build build/deploy/native-core --card build/deploy/<卡包> --out build/deploy/verification/<卡包>-model
wsl --exec python3 plugins/film/verify_target.py --out build/deploy/film-target
wsl --exec python3 tools/verify_plugin_core.py --out build/deploy/plugin-core
wsl --exec python3 tools/verify_w5_guard.py --out build/deploy/w5-guard
python -X utf8 tools/verify_recovery_card.py --recovery <恢复卡> --candidate build/deploy/lut-33 --out build/deploy/verification/recovery.json
python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json
python -X utf8 tools/run_plugin_tests.py --tier gui --out build/evidence/gui.json
wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json
```

模型证据必须绑定提交、源码 SHA-256、命令、退出码和 skip 原因，写法见 `docs/verification/README.md`。CRC-32/SHA-256 只发现损坏与混装，**不是签名**。

证据边界（必须与证据一同引用）：本分支**未推送、未建 PR，CI 从未运行**，CI 绿灯不能当作证据；归档的 tier 0 来自 Windows 宿主，LUT 插件 C 契约（8 个用例）与 plugin ABI 用例由 tier 1 在 WSL 下覆盖；`gui` tier 在无显示环境下记 `blocked`，不是 skip。

## 6. 真机验收矩阵（未完成前不得 camera-verified）

| # | 项目 | 最低要求 | 状态 |
|---:|---|---|---|
| 1 | 冷启动 | ≥3 次开关机，均正常进入且菜单完整 | 未执行 |
| 2 | 开/关对照 | 插件开 10 张、关 10 张，交错单拍 | 未执行 |
| 3 | 纯 JPEG | 全尺寸 4:3，4608×3456，色彩改变只发生一次 | 未执行 |
| 4 | RAW+JPEG | ORF 保留原始传感器数据，不得二次调色 | 未执行 |
| 5 | 连拍 | 连续两拍，各自独立标记，无串帧 | 未执行 |
| 6 | 缺卡/缺 `LIST.TXT` | 回退原厂路径，正常拍照 | 未执行 |
| 7 | 坏插件/坏资产 | 校验失败即不加载，不黑屏 | 未执行 |
| 8 | 正常关机 | 菜单关机、断电、再开机均正常 | 未执行 |
| 9 | 官方恢复 | 恢复包可用，恢复后复测 3 张基准照片 | 未执行 |
| 10 | 性能 | 全幅 17³/33³/grain 的处理耗时与可再拍间隔 | 未执行 |
| 11 | 栈高水位 | MN103 全幅调用链实测 | **blocked**：现有 CPU 模型只在固定栈区执行，不统计高水位 |
| 12 | 更新入口旁路 | 候选卡在卡时按 OK+电源进入 SD 更新 / USB 更新，不得读取 `EP5MODS` | **模型已验证、真机 blocked**：tier2 场景 0/1（显式入口）与 9/10/15（生产探针从上电因子判非默认）证明加载器零次打开文件；机身把哪个上电因子用于更新未测 |
| 13 | 一次性载荷与熔断 | `TEST.E5P` 只跑一次、坏测试包回正式载荷、连续 3 次异常回 stock | **模型已验证**（tier1 + tier2 场景 2–5）；跨启动计数与看门狗复位的真机策略 blocked |
| 14 | 帧缓冲对齐 | 机身 claim 的帧起点/行距/分配为 32 B 整行 | **blocked**：模型帧满足，真机未测；不满足会 fail closed——**该次拍摄以 `EP5_REC_IO_ERROR (0x9a06)` 结束**（不是静默出原厂图，见 `docs/EP5_DMA_CACHE_CONTRACT.md` 第 2 节） |
| 15 | 启动策略接线 | 上电时由可靠接线点调用 `ep5_core_boot_notice()` 并提供复位原因 | **生产已接线、真机 blocked**：`_ep5_file_entry` 第一条指令调 `ep5_core_boot_probe()`，参数由 `0x60523a04` 上电因子与 `0x8900` 启动状态字导出（见 `docs/EP5_BOOT_POLICY.md` 第 3.1/6.1 节）。待验证：stock boot 是否在首次 FILEFGND tick 前写默认因子、状态字是否跨看门狗复位锁存 |

逐格记录模板见 `docs/verification/hardware-acceptance.template.md`。全部为实测通过之前保持：

```json
{"installable": false, "camera_ready": false, "physical_camera_test": false}
```

## 7. 失败停止条件与恢复步骤

立即停止试验的条件：

1. ART 预览黑屏、快门无反应、菜单卡住、关机卡住；
2. 成片出现条带、严重色偏、边缘残影，且与对照帧（同源 ORF 重显影）不一致；
3. 卡包校验失败仍被加载，或出现更新灯常亮/异常提示；
4. 连续两拍发生串帧或丢帧。

恢复步骤：

1. 强制断电，取出候选卡；不要再拍摄或反复开关机。
2. 插入仅含官方 1.8 恢复包的卡，按 `docs/UPDATE_LED.md` 与 `docs/NATIVE_CORE_TRIAL.txt` 的官方入口恢复固件。
3. 若官方更新入口无法进入，视为 brick 风险事件：停止一切试验、记录现象与时间、保留现场，不要尝试非官方手段。
4. 恢复后确认 ART 预览、快门、回放、关机正常，并复测 3 张基准照片。
5. 把现象写入 `docs/verification/` 记录；在原因定位前禁止把同类候选再上机。

## 8. 官方 OK/SD/USB 更新路径与插件边界

原厂更新入口必须**绕过**插件层。下面是能证明的边界、未证明的部分，以及由此产生的强制操作规则。

### 8.1 可以证明的边界

- 本项目只对八个原厂调用点打补丁：JPEG 入口、ART 发送、ART 等待、ART 释放、ART 列表、REC 调用者、FILEFGND 接收超时（外加中性收尾回接）。清单见 `tools/build_native_core.py` 的 `edits` 与 `build/deploy/native-core/stage1/manifest.json`。
- 原厂更新器入口（`0x7e206f22` 找到二进制、`0x7e2070cd` 传 `DCOLYMP    ` 目录名、`0x7e206f86` 模式 1 提交）与灯控/PWM 区间**不在补丁清单内**，因此候选固件没有改写更新器本身的代码（依据 `docs/UPDATE_LED.md` 的区间核对，另见 RC2 容器比对）。
- `CORE.BIN` 只在 Stage1 的 `ep5_core_file_tick`（文件服务空闲点）被分段读取并校验；插件只在核心发布后按 `LIST.TXT` 注册，不参与更新请求的构造。核心缺失/无效时直接走原厂路径。

### 8.2 未证明（`blocked`，不得当成“已绕过”）

- **Stage1 常驻时按下 OK+电源进入 SD 更新入口会发生什么，没有证据**：更新流程是否也经过被挂钩的 FILEFGND tick、更新期间卡上 `EP5MODS/CORE.BIN` 是否被读取、更新成功后 Stage1 是否仍在候选区，均未测。
- **USB 更新路径未纳入本项目证据**。`docs/UPDATE_LED.md` 明确不要把其它机型的 USB 更新行为套到 E-P5；本轮没有 USB 更新实测。
- 因此不能声称“更新路径已被插件边界完全隔离”，只能声称“更新器代码未被补丁修改，且核心/插件不会在更新请求构造路径上注册”。
- **W6 已接线（取代 W5 的“休眠 API”结论）**：`ep5_core_boot_probe()` 现在由交付镜像的 `_ep5_file_entry` 第一条指令调用（编译后 `0x7e1282ba: call _ep5_core_boot_probe`），参数从 stock 镜像的 `0x60523a04` 上电因子与 `0x8900` 启动状态字导出。因此“更新时不会碰卡”和“看门狗/异常复位不重跑插件”已在**模型层**成为交付代码的属性，而不是 fixture 注入；但两项真机前提（上电因子的写入时机、状态字的锁存语义）仍未证实，见 `docs/EP5_BOOT_POLICY.md` 第 8 节。
- **W6 把 W5 的模型证据接到生产路径上（仍不改变上面的 blocked）**：Stage1 的生产探针读 stock 上电因子与启动状态字；入环非默认因子、看门狗位、其它异常位均保持 `STOCK`。MN103 目标模型实测（`w5-boot-guard-target-18` 场景 8–15）300 次 tick 后 `opens==0`；场景 16/17 证明探针之后才出现的异常复位原因只会追加保持、不会被放宽。这证明的是“给定这两个字的值，交付代码不碰卡”，**不证明机身能正确产生这两个值**，也不证明更新流程不经过被挂钩的 FILEFGND tick。
- 复位原因同样只有模型输入：看门狗或未知复位一律 `STOCK`（`EP5_REASON_WATCHDOG_HOLD` / `EP5_REASON_RESET_UNKNOWN`），但“机身如何上报复位原因”未证实。

### 8.3 强制操作规则

1. **恢复/更新必须使用物理独立的卡**：候选卡（含 `EP5MODS/`）拔出，只插恢复卡。不得同一张卡同时放 `EP5MODS/` 与官方更新 BIN。
2. **官方恢复包独立于 EP5 核心**：恢复卡只含官方 1.8 升级容器（`OLY_E_108_1800_0000_0000.BIN` 或项目重建的 `DCOLYMP/E1089999.BIN`，**44,826,624 B，SHA-256 `cc59a4e1…`**）+ 原厂 `DCOLYMP` 目录结构，**不含** `CORE.BIN`、`LIST.TXT`、`Stage1.research.bin`、`manifest.json` 或任何 `.E5P`/`.ep5p`/`.CFG`/`.LUT`。恢复包由 `tools/build_native_core_trial.py` 从原厂镜像生成，不得从候选卡派生。`tools/verify_recovery_card.py` 会按上面的指纹与禁止清单核对，并对“同一路径/嵌套/同一卷”给出显式结论（同卷只证明路径独立，不假装证明物理介质独立）。
3. 每次刷写前用恢复包**自身的** SHA-256 指纹核对（不依赖候选卡的 `SHA256SUMS`）。
4. 更新过程中严格按官方灯态判断（`docs/UPDATE_LED.md`）：常亮=处理中；成功路径随后进入约每秒两次的均匀闪烁并等待电源开关；一旦出现快闪/成组闪无法辨认，保持供电并记录灯态，不要按“成功”处理。
5. 更新完成、正常开机后重新执行第 6 节冷启动与对照。

### 8.4 状态不变

以上规则不把候选升级为可安装固件：`installable=false`、`camera_ready=false`、`physical_camera_test=false`；证据级别仍是 `model-verified`，不是 `camera-verified`。

## 9. 已知边界

- 只覆盖 CPU0 普通 REC、针孔 I、全尺寸 4:3、处理阶段 0；3D、ISEQ、其它 ART、其它画幅、录像都走原厂路径。
- 真实 ISP 打包顺序、量化范围、色度位置、CPU/DMA 独占和缓存可见性仍无机身证据。
- 没有热换卡、机内选表、核心热替换、取景或回看插件服务。
- 永久 draining 没有已证明的强制取消方法；真机试验必须有外部停止条件和独立恢复包。
- 连续异常启动熔断只在一次上电会话内有效：ABI v1 没有写/删原语，跨启动计数与掉电原子性未实现（见 `docs/EP5_BOOT_POLICY.md` 第 8 节）。
- 帧缓冲按 32 B 整行做 clean/invalidate；机身缓冲不满足时拍摄会 fail closed（`docs/EP5_DMA_CACHE_CONTRACT.md` 第 4/8 节）。
- `CORE.BIN` 余量只剩 72 B（20,408 / 20,480，W6 接线后的实测值）；Stage1 占用 4,644 / 8,176 B，后续核心增长必须先重新评估分区。
