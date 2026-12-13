# 验证证据模板与三级状态

本目录固定 EP5 基座/插件证据的写法。规则来自 [插件契约 v1](../EP5_PLUGIN_CONTRACT_V1.md) 第 9–10 节与[落地蓝图](../../plans/ep5-luminol-plugin-parity.md) 第 7 节。

## 三级状态（不得跨级声称）

| 状态 | 必须满足 | 允许的结论 |
|---|---|---|
| `model-verified` | Tier 0–3 的宿主 / C / MN103 目标模型 / 集成模型全部通过，`gui` tier 在有显示环境时通过（无显示记 `blocked`）；无未解释 skip；证据绑定提交与源码哈希 | 在声明的软件合同下行为正确 |
| `hardware-functional-candidate` | 固定 MAIN、补丁白名单、其它块隔离、容器回读、独立恢复包，模型门槛通过；`physical_camera_test=false` | 可提交受控真机试验的功能候选 |
| `camera-verified` | 真机矩阵（≥3 次冷启动、开/关各 10 张、JPEG 与 RAW+JPEG、连拍、缺卡/坏插件、正常关机、官方恢复）全部通过并有独立见证 | 仅限指定基线、画幅与模式 |

未完成真机矩阵前，所有报告必须同时保持：

```json
{"installable": false, "camera_ready": false, "physical_camera_test": false}
```

CRC-32 与 SHA-256 只用于发现损坏和混装，**不是签名、不是沙箱**；当前仅支持受信任的本机插件。

## 产生证据

```powershell
python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json
python -X utf8 tools/run_plugin_tests.py --tier gui --out build/evidence/gui.json
wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json
wsl --exec python3 tools/verify_native_card.py --card build/deploy/lut-33 --out build/evidence/card-lut-33.json
wsl --exec python3 tools/verify_native_card.py --card build/deploy/film-grain --out build/evidence/card-film.json
```

| Tier | 内容 | 需要 | 归档证据环境 |
|---|---|---|---|
| 0 | 宿主卡包/`EP5CFG01`/Studio 预览/清单语法/证据打包/固件身份与恢复卡校验 | CPython + NumPy/Pillow | Windows 宿主 |
| 1 | `cc` 编译的 C 宿主合同：`EP5CFG01`、帧、Film FX、启动状态机与一次性载荷、缓冲守卫负控制、LUT 插件契约（8 个 C 契约用例）、plugin ABI 指针宽度/`offsetof` | Linux/WSL `cc`；MN103 布局用例还需 `toolchains/mn103` | WSL |
| 2 | MN103 目标模型：插件核心 64+25、Film grain 6 案例、Film 插件宿主、W5 启动闸门/缓冲守卫 + W6 生产探针 18 场景 | MN103 GCC + 固定 CPU 模型 | WSL |
| 3 | 生产 Stage1/CORE 构建与 REC/JPEG 模型 6 场景（含完整固件身份核对与每次拍摄的 cache 维护下限断言） | 同上 | WSL |
| gui | 真实 Tk 用例（含 `NativeCardDialog` 卡包发布） | Tk + 显示环境；无显示记 `blocked` | Windows 宿主 |

- 每个 step 的输出写进 `<证据文件名>.steps/<tier>/<step>`，**运行级唯一**：同一工作区连续复跑不会撞上旧目录。`--force` 才覆盖同名证据文件；不带它时证据文件已存在即拒绝运行。
- 脚本型 step（`verify_plugin_core.py`、`verify_target.py`、`verify_native_core.py`）的用例数从它们打印的 JSON 解析并写入 `cases`/`details`，成功步骤不会显示成 `cases=null`。
- GUI tier 在无显示环境下记 `blocked`（不是 skip）；显示探测成功时，该 tier 内出现任何 skip 直接判失败。
- W5 新增：`tests.test_stock_identity`（tier0）、`tests.test_boot_policy` 与 `tests.test_dma_guard`（tier1）、`tools/verify_w5_guard.py` 的 8 个 MN103 场景（tier2）。
- W6 新增：`tests.test_boot_status`（tier1，上电因子/启动状态字映射与迟到证据复检）、`tools/verify_w5_guard.py` 扩到 18 个场景：8–15 走生产探针（不再由 fixture 声明入口与复位原因），16/17 是 only-tighten 的负控制（探针后报异常复位必须保持 STOCK，且不得被改回冷启动）。`tools/build_native_core.py` 另加反汇编断言：探针是全镜像唯一调用、是 `_ep5_file_entry` 的第一条调用，且 `save_all`/`restore_all` 包住它并保存/恢复 `mdr`。这些证据只覆盖模型层；`docs/EP5_BOOT_POLICY.md` 第 8 节与 `docs/EP5_DMA_CACHE_CONTRACT.md` 第 8 节列出仍然 blocked 的项（真机更新入口/复位原因、跨启动计数、真实缓存行与帧对齐）。
- **CI 未运行**：本分支未推送、未建 PR，`.github/workflows/ep5-plugin-parity.yml` 从未真正执行，CI 绿灯不能作为证据。归档的 tier 0 来自 Windows 宿主；LUT 插件 C 契约（8 个用例）与 plugin ABI 用例由 tier 1 在 WSL 下覆盖。

`build/` 已被 Git 忽略：证据文件随卡包保留在本地，提交进仓库的是报告正文、命令、退出码和哈希，而不是被忽略的二进制。

## 模板

- [`model-evidence.template.json`](model-evidence.template.json)：模型级证据清单（提交、源码哈希、命令、退出码、skip 原因、目标尺寸、arena、栈证据）。
- [`hardware-acceptance.template.md`](hardware-acceptance.template.md)：真机验收矩阵与停止条件记录。

模板中的每个 `<...>` 都必须替换为实测值。无法量化的项目写明 `blocked` 与原因，不许留空或估算成结论。
