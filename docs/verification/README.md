# 验证证据模板与三级状态

本目录固定 EP5 基座/插件证据的写法。规则来自 [插件契约 v1](../EP5_PLUGIN_CONTRACT_V1.md) 第 9–10 节与[落地蓝图](../../plans/ep5-luminol-plugin-parity.md) 第 7 节。

## 三级状态（不得跨级声称）

| 状态 | 必须满足 | 允许的结论 |
|---|---|---|
| `model-verified` | Tier 0–3 的宿主 / C / MN103 目标模型 / 集成模型全部通过；无未解释 skip；证据绑定提交与源码哈希 | 在声明的软件合同下行为正确 |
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
wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json
wsl --exec python3 tools/verify_native_card.py --card build/deploy/lut-33 --out build/evidence/card-lut-33.json
wsl --exec python3 tools/verify_native_card.py --card build/deploy/film-grain --out build/evidence/card-film.json
```

`build/` 已被 Git 忽略：证据文件随卡包保留在本地，提交进仓库的是报告正文、命令、退出码和哈希，而不是被忽略的二进制。

## 模板

- [`model-evidence.template.json`](model-evidence.template.json)：模型级证据清单（提交、源码哈希、命令、退出码、skip 原因、目标尺寸、arena、栈证据）。
- [`hardware-acceptance.template.md`](hardware-acceptance.template.md)：真机验收矩阵与停止条件记录。

模板中的每个 `<...>` 都必须替换为实测值。无法量化的项目写明 `blocked` 与原因，不许留空或估算成结论。
