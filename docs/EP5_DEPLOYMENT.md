# E-P5 EP5MODS 卡包部署与恢复

2026-12-13。适用分支 `thrains0220-byte/ep5-architecture-research`，插件契约 `EP5_PLUGIN_CONTRACT_V1`。本文描述**研究候选卡包**的目录、部署、切换、真机验收矩阵和恢复步骤。

**当前状态固定为：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。** 模型证据全部通过不等于真机可用；未完成第 6 节矩阵前不得声称 `camera-verified`。

## 1. 卡包目录结构

```
<卡包>/
├─ EP5MODS/                ← 相机读取的目录（大写 8.3 名称）
│  ├─ CORE.BIN             卡上核心（由 Stage1 加载，不是升级固件）
│  ├─ LIST.TXT             CRLF 换行；行序 = 初始化/注册/处理顺序
│  ├─ LUT.E5P    + L0000001.LUT      LUT 卡（17³=29,502 B 或 33³=215,646 B）
│  ├─ GRAIN.E5P  + FILM0001.CFG      Film 卡（grain-only + EP5CFG01）
│  └─ MONO.E5P（可选）     与单一资产插件组合，两种顺序语义不同
├─ SHA256SUMS              每个卡的 SHA-256（不是签名）
├─ manifest.json           模式、arena、插件/核心尺寸、来源哈希
└─ 先读.txt                人类可读的边界说明
```

冻结的启动语法（`firmware/core/startup.c`）只接受 5–12 个字符、`A-Z 0-9 _ -` 的模块/资产名。因此：

- 构建产物叫 `FILM_GRAIN.ep5p`，**卡上文件名必须是 `GRAIN.E5P`**（`FILM_GRAIN.E5P` 为 14 字符，会被启动器拒绝）；
- 色表资产固定为 `L0000001.LUT`，纹理配置为 `FILM0001.CFG`。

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

**必须。** `EP5MODS/` 只是数据结构，卡上核心要被原厂旁路加载：实验 Stage1（`Stage1.research.bin`，3,604 B memory）由实验升级容器写入，之后才在 FILEFGND 空闲点读取 `C:\EP5MODS\CORE.BIN`。Stage1 与容器见 `docs/NATIVE_CORE_TRIAL.txt` 与 `tools/build_native_core_trial.py`；`CORE.BIN` 与 `Stage1.research.bin` 都不是官方升级 BIN。

## 2. 部署前备份与官方恢复包

1. 拷出相机内全部照片/视频并核对数量与总字节。
2. 记录当前设置：ART 模式（本候选只覆盖**针孔 I**）、图像模式、画幅（全尺寸 4:3）、保存格式、存储设置。
3. 准备官方 1.8 恢复包：`data/ep5-stock/OLY_E_108_1800_0000_0000.BIN`（SHA-256 `dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df`）按 `docs/UPDATE_LED.md` 的官方更新流程单独放一张卡，并与候选卡物理分开。
4. 校对候选卡：`SHA256SUMS` 与 `verify_native_card.py` 输出一致；不得手工改名或混入其它卡包文件。
5. 电池充满（官方更新要求），相机已关机、未连 USB。

## 3. 关机换卡、启动顺序与预期现象

1. **关机**（不要热插拔）。
2. 插入含 `EP5MODS/` 的 SD 卡；若使用实验 Stage1，按 `docs/NATIVE_CORE_TRIAL.txt` 流程先完成 Stage1/容器写入。
3. 开机：预期正常进入拍摄界面；ART 菜单选择**针孔 I**，全尺寸 4:3。
4. `CORE.BIN` 校验失败、缺 `LIST.TXT`、坏插件、arena 不足时，**应回退到原厂路径**（正常拍照，不出现本插件的调色/纹理）。
5. 首次确认：半按对焦、拍 1 张、回放 1 张、正常关机。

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
```

模型证据必须绑定提交、源码 SHA-256、命令、退出码和 skip 原因，写法见 `docs/verification/README.md`。CRC-32/SHA-256 只发现损坏与混装，**不是签名**。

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

## 8. 已知边界

- 只覆盖 CPU0 普通 REC、针孔 I、全尺寸 4:3、处理阶段 0；3D、ISEQ、其它 ART、其它画幅、录像都走原厂路径。
- 真实 ISP 打包顺序、量化范围、色度位置、CPU/DMA 独占和缓存可见性仍无机身证据。
- 没有热换卡、机内选表、核心热替换、取景或回看插件服务。
- 永久 draining 没有已证明的强制取消方法；真机试验必须有外部停止条件和独立恢复包。
