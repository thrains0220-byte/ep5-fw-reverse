# E-P5 启动状态机、原厂回退与一次性载荷（W5 H1/H2）

2026-12-13。适用分支 `thrains0220-byte/ep5-w5-hardening`，插件契约 `EP5_PLUGIN_CONTRACT_V1`。

**证据级别固定为 `model-verified`：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。** 本文件描述的是模型层可复现的行为，不是机身行为；真机启动、更新入口和看门狗仍需实测。

> **接线状态（重要，先读这一段）：交付镜像里 `ep5_core_boot_notice()` 没有任何生产调用者。**
> `grep -rn ep5_core_boot_notice` 只命中 `firmware/core/stage1.c` 的定义、`stage1.h` 的声明与
> `tests/fixtures/w5_guard_target.c` 的调用；补丁表里也没有会调用它的 site。因此本文第 3、6 节的
> “SD/USB 更新入口旁路”“看门狗/未知复位保持”**目前只在 fixture 与 MN103 模型里生效**，
> 交付镜像没人调用时 Stage1 的行为与 W4 完全相同（tier2 场景 5：恰好 1 次 `open`）。
> 这是**休眠 API**，不是已接线的保护：真机前必须闭合“可靠的上电接线点 + 复位原因来源”，
> 两项都属 blocked，不得用模型结论替代。

## 1. 状态机

两个二进制各持有一个策略实例：Stage1（加载器）与卡上核心。二者使用同一份代码 `firmware/core/boot_policy.c`，但决定的事情不同。

```text
STOCK <-> UPDATE_CHECK -> VALIDATE -> LOAD_ADDON -> HEALTH_CHECK -> RUN
```

| 状态 | 阶段事实 | 实现位置 |
|---|---|---|
| `STOCK` | 只走原厂路径；所有钩子旁路，`ep5_core_*` 保持 passthrough | 默认态；任何失败后的落点 |
| `UPDATE_CHECK` | 入口/复位/熔断判定 | `ep5_boot_policy_begin` / `ep5_boot_policy_open` |
| `VALIDATE` | 清单、资产、`EP5CFG01`、E5P1 头/CRC/重定位/arena 校验 | `startup.c` + `plugin_loader.c`（核心）；`bootstrap.c` 头/长度/CRC（Stage1） |
| `LOAD_ADDON` | 重定位、BSS 清零、cache 同步、`start` 注册 | `module_manager.c` / `bootstrap.c` |
| `HEALTH_CHECK` | 发布前的注册表体检 | `startup.c:healthy()`；Stage1 的 ops 表校验 `bootstrap.c:valid_ops` |
| `RUN` | 已发布，可参与拍摄 | `ep5_startup` `EP5_BOOT_ACTIVE` |

规则：

1. 只允许向前一步：`ep5_boot_policy_step` 拒绝跳步与回退，并记录 `EP5_REASON_ILLEGAL_STEP` 后回 `STOCK`。
2. `RUN` 只能经由前四个状态到达；任何一步失败都由 `ep5_boot_policy_fail()` 记录原因、累加异常计数并回 `STOCK`。
3. 进入 `RUN` 会清零异常计数（复位策略，见第 6 节）。
4. `ep5_boot_policy_advance()` 只按枚举顺序逐步前进，不能绕过 `VALIDATE`/`LOAD_ADDON`/`HEALTH_CHECK`。

## 2. 两个实例的分工

| 实例 | 入口 | 决定 | 不决定 |
|---|---|---|---|
| Stage1 | `ep5_core_boot_notice(entry, reset, limit)`（`firmware/core/stage1.h`） | 是否读取卡上 `CORE.BIN`、是否进入加载 | 插件清单与注册表 |
| 卡上核心 | `ep5_boot_policy_open(&state.policy, 1, 0)`（`native_runtime.c:ep5_core_start`） | 清单/资产/模块/健康检查、异常熔断、一次性载荷 | 更新入口与复位原因（Stage1 已判） |

Stage1 在 `ep5_core_file_tick()` 的第一行检查 `ep5_boot_policy_addons()`：为 0 时**不打开任何文件**，也不初始化 bootstrap。因此“旁路”不是靠事后丢弃结果，而是根本不产生文件 I/O。

`docs/` 之外没有隐藏开关：策略记录是普通结构体（`extern struct ep5_boot_policy ep5_core_boot_record;`），模型直接读取其字段形成证据。

## 3. 官方 OK/SD 与 USB 更新入口（H1）

- 平台调用 `ep5_core_boot_notice(EP5_ENTRY_SD_UPDATE, …)` 或 `EP5_ENTRY_USB_UPDATE` 时，策略立即进入 `STOCK`（`EP5_REASON_UPDATE_ENTRY`），`addons=0`。
- 该保持**不能**在本启动内被重新武装：`ep5_boot_policy_rearm()` 拒绝非 `EP5_ENTRY_NORMAL` 的入口。
- MN103 目标模型证据（tier2 `w5-boot-guard-target-8`，场景 0/1）：300 次空闲 tick 后 `opens == 0`，`state == STOCK`、`reason == UPDATE_ENTRY`、`addons == 0`，且 `ep5_core_before_jpeg()` 返回 0、`ep5_core_wait()` 返回 passthrough，即原厂拍照路径完整。
- 这证明的是**给定正确入口输入时加载器不碰卡**；它不证明机身能正确识别“OK+电源 SD 更新”或 USB 更新入口，也不证明更新流程不经过被挂钩的 FILEFGND tick。**真机入口仍为 blocked**（见第 8 节）。
- **再次强调**：上述三条都是模型证据。交付镜像中该 API 无调用者，所以机上行为仍等于 W4；在接线并实测前，不要把本节的结论当作“更新时不会碰卡”的机上保证。

## 4. 原厂回退条件（逐项可复现）

| 条件 | 落点 | 原因码 | 模型证据 |
|---|---|---|---|
| 缺 `CORE.BIN` / 打开失败 | Stage1 保持 `STOCK` | `EP5_REASON_CORE` | tier2 场景 4（3 次尝试后熔断）、tier3 场景 1 |
| `CORE.BIN` 头/长度/CRC 坏 | Stage1 回 `STOCK` | `EP5_REASON_CORE` | tier3 场景 2（CRC 损坏，`opens==closes==1`，核心未发布） |
| 缺 `LIST.TXT` | 核心不发布 | `EP5_BOOT_MISSING`（非失败） | tier1 `core_startup`：`missing` |
| 坏清单（名称/重复/行尾/多余列） | 回原厂 | `EP5_REASON_MANIFEST` | tier1 `manifest`（4 组坏清单） |
| 坏资产（`EP5LUT01`/`EP5CFG01` CRC、长度、编号） | 回原厂 | `EP5_REASON_ASSET` | tier1 `short`/`bad_crc`/`cfg_bad`/`cfg_version` |
| arena 不足（LUT+Film 等） | 回原厂 | `EP5_REASON_SPACE` | tier1 `lut_film`/`cfg_scratch`/`cfg_overlap` |
| 坏插件（E5P1 头/CRC/重定位/arena/执行基址） | 回原厂 | `EP5_REASON_MODULE` | tier1 `bad_module`/`short_module`/`rollback`、tier2 25 个坏包案例 |
| 同步失败（cache 同步未确认） | 回原厂 | `EP5_REASON_MODULE` | tier1 `sync` |
| 健康检查失败 | 回原厂 | `EP5_REASON_HEALTH` | tier1 `health_empty`/`health_orphan`（新增） |
| 关闭/读取/定位 I/O 错 | 回原厂 | `EP5_REASON_CORE` / `EP5_BOOT_IO` | tier1 `close`/`read_error` |

“回原厂”在本层的含义是可检验的：核心未 `publish()`（启动器不写入 `state.published`），所以 `ep5_core_before_send/before_jpeg` 全部走 passthrough，原厂 REC/JPEG 路径不受影响。

### 4.1 健康检查的内容

`startup.c:healthy()` 在 `PUBLISH` 之前检查：

1. `count != 0` 且 `reserved == count`（没有半加载的 slot）；
2. 每个 slot 的模块状态为 `EP5_MODULE_ACTIVE`，`module.memory == space.arena`，`load_info.memory_bytes <= arena_bytes`，执行基址 4 B 对齐，owner 非零；
3. 每个已注册 effect 的 owner 必须属于某个活 slot（跨链/孤儿注册即失败）。**不检查 slot 之间的 owner 唯一性**：owner 由 `module_manager` 每次 `start` 递增发放，`healthy()` 只做“属于活 slot”的归属校验，不做去重。

失败时不发布、逐 slot `stop` + `release`，然后进入 `EP5_BOOT_FAILED` / `EP5_BOOT_UNHEALTHY`。

## 5. 一次性测试载荷（H2）

- 约定：`LIST.TXT` 中模块名为 `TEST.E5P` 的行是测试载荷。语法仍是冻结的 8.3 语法（5–12 字符），**没有新增清单字段**。
- 解析该行时向策略申请一次执行权（`ep5_boot_policy_test_once`）。获得则正常参与加载；未获得则该行**被丢弃**，其余行照常加载——因此“测试 + 正式”两行的清单会在测试消耗后自动只跑正式载荷。
- 执行权在**解析时**就被记为已消耗（claim-before-run）：测试载荷中途崩溃不会导致下次重跑。
- 消耗范围是**一个挂载纪元**：新纪元（重新插卡）重新武装；同一纪元的重复 tick/重试不再获得执行权。
- 失败或损坏：那一轮启动失败并回原厂；重试时该行已被丢弃，于是加载正式载荷（tier1 `one_shot_bad` 证明：坏 `TEST.E5P` → 下一轮只加载 `MONO.E5P` 并成功发布）。
- 没挂策略时测试行**永不**执行（fail closed，tier1 `test_requires_policy`）。

**blocked**：无法做到“执行一次后删除文件”。`ep5_boot_api`（ABI v1）没有 write/delete/rename 原语，增加写能力属于新能力位与新 ABI，本轮不做；因此“跨启动持久消费”没有实现，重新插卡会重新武装。文件删除仍需人工（把 `TEST.E5P` 移出卡包）。

## 6. 连续异常启动熔断与看门狗策略（H2）

| 项 | 规定 | 证据 |
|---|---|---|
| 阈值 | 默认 3 次（`EP5_BOOT_ABORT_LIMIT_DEFAULT`），可由平台传入 | tier1 `abort_limit`、tier2 场景 4 |
| 计数单位 | “异常启动尝试”，不是 tick：同一次失败只在 256 tick 的重试点计一次 | tier2 场景 4：精确 3 次 `open`，`abnormal==3` |
| 达到阈值 | `rearm` 永久拒绝（本次会话），`addons=0`，原因 `EP5_REASON_ABORT_LIMIT` | tier1 `abort_limit` |
| 复位策略 | 一次成功进入 `RUN` 清零计数；挂载纪元变化清零测试载荷消耗 | tier1 `healthy_resets` |
| 看门狗复位 | 策略直接 `STOCK`（`EP5_REASON_WATCHDOG_HOLD`），且不可 rearm | tier1 `watchdog`、tier2 场景 2 |
| 复位原因未知 | 同样 `STOCK`（`EP5_REASON_RESET_UNKNOWN`），原因未证明即不许自动运行 | tier1 `unknown_reset`、tier2 场景 3 |
| 未上报 notice | 加载器保持 W4 行为（tier2 场景 5 证明仍会尝试一次），文档要求平台必须在上电时调用 notice | tier2 场景 5 |

三条边界必须一起读：

1. **计数不持久化**。ABI v1 没有写原语，且拍摄回调内禁止文件 I/O；掉电半状态无法证明安全。因此熔断只在一次上电会话内有效。
2. 因为 (1)，**跨复位循环的保护只能来自“复位原因”判定**：真机若把看门狗复位正确上报为 `EP5_RESET_WATCHDOG`/`EP5_RESET_UNKNOWN`，策略就不跑插件；上报错误或无法上报时本层不提供保护。
3. 读取真实复位原因与更新入口属于平台接线，**blocked**（第 8 节）。在此之前不得声称“看门狗后不会重跑插件”。

## 7. 结构化回退记录

`struct ep5_boot_policy` 字段（全部 32 位，模型直接读 RAM，不需要 SD 日志）：

| 字段 | 含义 |
|---|---|
| `state` | 当前状态（第 1 节枚举） |
| `reason` | 最近一次回退原因（`EP5_REASON_*`，0 表示无失败） |
| `entry` | 本次启动入口（普通 / SD 更新 / USB 更新） |
| `reset` | 本次复位原因（冷启动 / 看门狗 / 未知） |
| `abnormal` | 当前会话连续异常尝试数 |
| `limit` | 阈值 |
| `addons` | 1=允许附加代码，0=原厂路径 |
| `epoch` | 挂载纪元 |
| `test_consumed` | 测试载荷是否已在当前纪消耗 |
| `steps` | 状态机前进次数（诊断） |

## 8. 未证明 / blocked

0. **接线本身（生产未接线）**：`ep5_core_boot_notice()` 在交付镜像里没有调用者，因此第 3、6 节的入口/复位保护在机上不生效。需要（a）一个经字节校验的新 patch site 或等价的上电接线点，（b）可靠的复位原因来源；两者都未证实，属 blocked。
1. **真机 SD 更新入口与 USB 更新入口**：不知道机身如何暴露入口状态，也不知道更新流程是否经过被挂钩的 FILEFGND tick；模型只能证明“给定入口输入时加载器不碰卡”。
2. **真机复位原因来源**：没有已证实的寄存器/标志读取方式；`EP5_RESET_COLD` 目前由平台（模型/未来的接线）声明，不能自行推断。
3. **跨启动熔断计数持久化**：无写/删原语，且不得在拍摄回调写卡；需要 ABI 新能力 + 掉电原子写设计。
4. **一次性载荷的自动删除**：同上。
5. **栈高水位**：CPU 模型不统计，W5 未伪造数值（沿用 W4 结论）。

以上四项都写进 `docs/verification/README.md` 的证据边界，不得以模型结论替代机身结论。

## 9. 复现

```powershell
# 宿主状态机与一次性载荷（tier1）
wsl --exec python3 -m unittest tests.test_boot_policy -v
wsl --exec python3 -m unittest tests.test_core_startup -v
# MN103 目标模型：8 个加载器/缓冲负控制（tier2）
wsl --exec python3 tools/verify_w5_guard.py --out build/deploy/w5-guard
# 完整 tier 证据
python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json --force
wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json --force
```

`tools/verify_w5_guard.py` 的场景：0=SD 更新入口、1=USB 更新入口、2=看门狗复位、3=复位原因未知、4=无 `CORE.BIN` 熔断、5=未上报 notice 的 W4 行为、6=缓冲状态迁移/维护顺序、7=对齐与容量错误。
