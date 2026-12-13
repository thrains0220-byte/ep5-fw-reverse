# E-P5 启动状态机、原厂回退与一次性载荷（W5 H1/H2，W6 接线）

2026-12-14。适用分支 `thrains0220-byte/ep5-w6-boot-wiring`（基线 `52099d6`），插件契约 `EP5_PLUGIN_CONTRACT_V1`。

**证据级别固定为 `model-verified`：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。** 本文件描述的是模型层可复现的行为，不是机身行为；真机启动、更新入口和看门狗仍需实测。

> **接线状态（重要，先读这一段）：`ep5_core_boot_notice()` 现在有生产调用者。**
> W5 交付的休眠 API 在 W6 接线：交付镜像的 `_ep5_file_entry` 富层（`firmware/core/native_veneers.S`）
> 的**第一条指令**调用 `ep5_core_boot_probe()`，它是 Stage1 唯一能碰到卡的入口。探针自己从**精确
> stock 镜像**读两个事实，不再由调用方声明：
>
> | 参数 | 来源（E-P5 1.8 指令/数据） | 证据 |
> |---|---|---|
> | `entry` | 上电因子全局 `0x60523a04`；stock boot 路径在 `0x7e1cf0e2`–`0x7e1cf0f4` 先写默认值 `0x01000001`，再按 `0x7e4233d0` 的 10 项表替换 | 仅 stock 默认值算“正常入口”，其余一律 `EP5_ENTRY_UNPROVEN` → STOCK |
> | `reset` | 16 位启动状态字 `0x8900`；stock 启动报告器 `0x7e152784` 用 `btst 1/2/4` 打印 `[SYS WANA]EXT_NMI_INT!` / `WATCHDOG_TIMEROVER` / `FATAL_SYSTEM_ERROR`；`0x7e100000`–`0x7e300000` 的启动/服务代码区无任何写入（见 §6.1） | bit2 → 看门狗保持；bit1/bit4/未命名位 → 未知复位保持；全 0 → 冷启动 |
>
> 编译出的 `_ep5_file_entry`（`0x7e1282ba`）先 `add -64,sp`（`save_all`），第一条 `call` 就是 `0x7e1282d1: call _ep5_core_boot_probe`（目标 `0x7e1285b1`），返回后 `restore_all` 恢复包括 `mdr` 的寄存器，
> 之后才是 stock `_ep5_native_file_receive`（`0x7e1282ef`）与 `call _ep5_core_file_tick`（`0x7e128315`）；
> 所以 notice 严格早于任何 EP5 文件 I/O、补丁执行和插件加载（见第 3.1 节）。
>
> **仍未证明（blocked，不得当成机上保护）**：stock boot 路径是否在第一次 FILEFGND tick 之前
> 就把上电因子写成 `0x01000001`；`0x8900` 是否真的跨看门狗复位锁存并在断电后清零。两项都只能
> 由真机确认；模型只能证明“给定这两个字的值，交付代码的判定如第 3/6 节所述”。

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
| Stage1 | `ep5_core_boot_probe()` → `ep5_core_boot_notice(entry, reset, limit)`（`firmware/core/stage1.h`） | 是否读取卡上 `CORE.BIN`、是否进入加载 | 插件清单与注册表 |
| 卡上核心 | `ep5_boot_policy_open(&state.policy, 1, 0)`（`native_runtime.c:ep5_core_start`） | 清单/资产/模块/健康检查、异常熔断、一次性载荷 | 更新入口与复位原因（Stage1 已判） |

Stage1 在 `ep5_core_file_tick()` 的第一行检查 `ep5_boot_policy_addons()`：为 0 时**不打开任何文件**，也不初始化 bootstrap。因此“旁路”不是靠事后丢弃结果，而是根本不产生文件 I/O。

`docs/` 之外没有隐藏开关：策略记录是普通结构体（`extern struct ep5_boot_policy ep5_core_boot_record;`），模型直接读取其字段形成证据。

## 3. 官方 OK/SD 与 USB 更新入口（H1）

- Stock 只用**一个** 32 位上电因子描述“这次怎么开机”：`0x60523a04`。boot 路径在
  `0x7e1cf0e2` 先 `call 0x7e14ae9b` 读硬件输入，`0x7e1cf0f0` 写默认 `0x01000001`，输入 <10 时
  再用 `0x7e4233d0` 的 10 项表覆写（`0x7e1cf0fb`–`0x7e1cf107`）。表中可能出现的值：
  `0x01000001`、`0x01000002`、`0x01000003`、`0x0c`、`0x100`、`0x400`、`0x121c`、`0x1506`。
- 探针只把 `0x01000001`（stock 自己无条件写入的默认值）当成正常入口；其余值（包括表里的低值）
  报 `EP5_ENTRY_UNPROVEN`，`ep5_boot_policy_begin()` 直接 `STOCK`（`EP5_REASON_ENTRY_UNPROVEN`），
  `addons=0`。**不去猜哪个值等于 SD 更新、哪个等于 USB 更新**，两者结果相同（不碰卡）且不污染
  结构化记录。
- 该保持**不能**在本启动内被重新武装：`ep5_boot_policy_rearm()` 拒绝任何非 `EP5_ENTRY_NORMAL`。
- 迟到证据：stock boot 路径可能在本次会话第一次空闲 tick 之后才写因子。因此在尚未进入卡上核心
  （`bootstrap.ops == NULL`）之前，`ep5_core_file_tick()` 每个 tick 用
  `ep5_boot_policy_recheck()` 重读因子；只要还没读卡，迟到的非正常值仍然保持 `STOCK`。
  `recheck` 真正只收紧：已经处于 `STOCK` 的记录保留第一个原因与异常计数；非 `EP5_ENTRY_NORMAL`
  的入口、以及任何非 `COLD` 的复位原因（看门狗位 → `WATCHDOG_HOLD`、其它 → `RESET_UNKNOWN`）
  都会落 `STOCK`，并且永远不会把已记录的异常原因改写成冷启动（tier2 场景 16/17 是这一条的负控制）。
- 模型证据：tier2 `w5-boot-guard-target-18` 场景 0/1（300 次 idle tick 后 `opens == 0`）、
  场景 9/10（因子为 `0x01000002` / `0x1506` 时 `opens == 0`、`reason == ENTRY_UNPROVEN`）、
  场景 15（探针后才写非正常因子，`opens == 0`）。
- **真机入口仍为 blocked**：不知道机身如何把“OK+电源”或 USB 更新映射到上电因子，也不知道
  更新流程是否会经过被挂钩的 FILEFGND tick。模型只能证明“给定这两个字的值，加载器不碰卡”。

### 3.1 生产调用点与执行顺序

| 事实 | 证据 |
|---|---|
| 生产调用点是 `_ep5_file_entry` 的第一条有效操作 | `native_veneers.S`；编译后 `0x7e1282ba: add -64,sp`（`save_all`），`0x7e1282d1: call _ep5_core_boot_probe`（目标 `0x7e1285b1`），是该富层的**第一条 `call`** |
| 调用的寄存器被完整保存/恢复（含 `mdr`） | `save_all` 写 `(24..52,sp)` 与 `mov mdr,d0`→`(56,sp)`，`restore_all` 在返回后按原序恢复；见第 3.2 节 |
| 早于 stock 文件接收 | 富层里的第二条 `call` 是 `0x7e1282ef: call _ep5_native_file_receive`（stock `0x7e28de40`） |
| 早于 EP5 文件 I/O、补丁执行、插件加载 | `0x7e128315: call _ep5_core_file_tick` 在探针之后；`CORE.BIN` 的所有 open/read 都在该 tick 内 |
| 幂等 | `ep5_core_boot_probe()` 首行 `if(noticed)return;`，一次启动只有第一次生效 |
| 无人调用时的行为仍为 W4 | 只有直接调 `ep5_core_boot_notice()` 的 fixture 不设 `probed`，`recheck` 不参与（tier2 场景 5：恰好 1 次 `open`） |

`tests/test_boot_status.py` 对上面做静态断言：`save_all < 探针 < restore_all < file_receive < file_tick`
的源级顺序、`ep5_core_boot_probe` 在生产源码里只有 `native_veneers.S` 一处调用（逐文件精确计数，
注释先被剔除）、`ep5_core_boot_notice` 只出现于 `stage1.c`（定义 + 探针内的唯一调用）与 `stage1.h`（声明）。
`tools/build_native_core.py` 对**编译产物**再做一次同样的断言（唯一调用、第一条调用、`mdr` 配对括住探针），
所以构建失败而不是测试失败；tier2 场景 8 对同一链路做行为断言（冷启动恰好 1 次 `open`，加载器未被旁路）。

### 3.2 为什么这次调用要保存 mdr

`native_veneers.S` 里每个钩子都用 `save_all`/`restore_all` 保存 `d0/d1/a0/a1/d2/d3/a2/a3/mdr`，
因为 stock 调用点可能依赖 `mdr` 存活，而 MN103 GCC 对 `mul`/`div` **不会**自动保存 `mdr`。W6 初审
指出探针调用是文件里唯一没被包裹的钩子调用（当时探针链里没有乘除法，所以安全），现在已按同一约定
包裹：将来有人在 `boot_status.c`/探针链里加入乘法或除法，也不会静默破坏 stock 文件路径。
代价是每条 FILEFGND 消息多 64 B 栈帧；探针本身在本次启动已 notice 后两条指令即返回。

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
| 看门狗复位 | 策略直接 `STOCK`（`EP5_REASON_WATCHDOG_HOLD`），且不可 rearm | 探针读 `0x8900` bit2；tier2 场景 11、tier1 `watchdog` |
| 复位原因未知 | 同样 `STOCK`（`EP5_REASON_RESET_UNKNOWN`），原因未证明即不许自动运行 | 探针读 `0x8900` 的 bit1/bit4/未命名位；tier2 场景 12–14、tier1 `unknown_reset` |
| 复位原因为全 0 | 记为冷启动（`EP5_RESET_COLD`），允许继续 | tier2 场景 8 |
| 未上报 notice | 加载器保持 W4 行为（tier2 场景 5 证明仍会尝试一次）；生产镜像不再走这条路（探针总是先执行） | tier2 场景 5 |

### 6.1 复位原因来源（W6）

- 来源是 stock 自己的 16 位启动状态字 `0x8900`。stock 启动报告器 `0x7e152784` 在
  `0x7e15284a` / `0x7e15285f` / `0x7e152874` 三次 `mov (0x8900),d0` + `btst 1/2/4`，分别打印
  `0x7e1be05f [SYS WANA]EXT_NMI_INT!`、`0x7e1be077 [SYS WANA]WATCHDOG_TIMEROVER`、
  `0x7e1be095 [SYS WANA]FATAL_SYSTEM_ERROR`。在 `0x7e100000`–`0x7e300000` 的启动/服务代码区按指令边界
  解码，只有这三条读指令、没有任何写指令（线性扫描出现的 `mov dN,(0x8900)` 命中都落在数据区，例如
  `0x7e5335xx` 是 3 字节步进的数据表，窗口解码得到 `udf`/`break`）。因此记录位只能由硬件/复位事件置位。
- 映射：`bit2(0x0004)` → `EP5_RESET_WATCHDOG`；`bit1(0x0002)`、`bit4(0x0010)` 或任何未命名位
  → `EP5_RESET_UNKNOWN`；全 0 → `EP5_RESET_COLD`。只有全 0 才产生冷启动，**没有用常量冒充冷启动**。
- 安全边界（必须一起读）：状态字全 0 只意味着“没有记录到异常原因”，不等于“已证明干净上电”。
  如果 SoC 在任何复位后都先清掉该字，看门狗复位就会看起来像冷启动；那意味着看门狗保护在机上
  不生效，而我们**不冒充**它生效。真实锁存/清除语义仍需真机确认（第 8 节）。
- 误挡风险：若目标机型在正常上电时也置了 bit1/bit4（例如开机自检报错），则每次启动都会
  `STOCK`，插件完全不跑（安全但无用）。该情形需在真机首测时核对 `0x8900` 的冷启动值。

三条边界必须一起读：

1. **计数不持久化**。ABI v1 没有写原语，且拍摄回调内禁止文件 I/O；掉电半状态无法证明安全。因此熔断只在一次上电会话内有效。
2. 因为 (1)，**跨复位循环的保护只能来自“复位原因”判定**：真机若把看门狗复位正确上报为
   `EP5_RESET_WATCHDOG`/`EP5_RESET_UNKNOWN`，策略就不跑插件；上报错误或无法上报时本层不提供保护。
3. 生产读数是 `0x8900`（第 6.1 节），所以保护强度完全取决于该字的真机锁存语义；该语义未证明，
   属 blocked（第 8 节）。在此之前不得声称“看门狗后不会重跑插件”。

## 7. 结构化回退记录

`struct ep5_boot_policy` 字段（全部 32 位，模型直接读 RAM，不需要 SD 日志）：

| 字段 | 含义 |
|---|---|
| `state` | 当前状态（第 1 节枚举） |
| `reason` | 最近一次回退原因（`EP5_REASON_*`，0 表示无失败） |
| `entry` | 本次启动入口（普通 0 / SD 更新 1 / USB 更新 2 / 未能命名 3） |
| `reset` | 本次复位原因（冷启动 0 / 看门狗 1 / 未知 2） |
| `abnormal` | 当前会话连续异常尝试数 |
| `limit` | 阈值 |
| `addons` | 1=允许附加代码，0=原厂路径 |
| `epoch` | 挂载纪元 |
| `test_consumed` | 测试载荷是否已在当前纪消耗 |
| `steps` | 状态机前进次数（诊断） |

## 8. 未证明 / blocked

0. **接线已实装，机上语义未证实**：`ep5_core_boot_probe()` 在交付镜像里由 `_ep5_file_entry` 第一
   条指令调用（第 3.1 节）。剩下两件事属 blocked：（a）stock boot 路径是否在第一次 FILEFGND tick
   之前把上电因子（`0x60523a04`）写成 `0x01000001`；（b）`0x8900` 启动状态字是否真的跨看门狗复位
   锁存、断电后清零。两项都只能由真机确认。
1. **真机 SD 更新入口与 USB 更新入口**：不知道机身把“OK+电源”/USB 更新映射到哪个上电因子值，
   也不知道更新流程是否经过被挂钩的 FILEFGND tick；模型只能证明“给定上电因子与状态字时加载器
   不碰卡”。因此本层不把任何一个值命名为 SD/USB 更新，只保留“非默认即保持”。
2. **真机复位原因锁存语义**：`0x8900` 的读者、字符串与“无写入”已按字节核对，但“全 0 等于干净
   上电”仍是一个未验证的推断；若 SoC 在任何复位后先清字，看门狗就会看起来像冷启动。
3. **跨启动熔断计数持久化**：无写/删原语，且不得在拍摄回调写卡；需要 ABI 新能力 + 掉电原子写设计。
4. **一次性载荷的自动删除**：同上。
5. **栈高水位**：CPU 模型不统计，W5/W6 未伪造数值（沿用 W4 结论）。

以上都写进 `docs/verification/README.md` 的证据边界，不得以模型结论替代机身结论。

## 9. 复现

```powershell
# 宿主状态机与一次性载荷（tier1）
wsl --exec python3 -m unittest tests.test_boot_policy -v
wsl --exec python3 -m unittest tests.test_boot_status -v
wsl --exec python3 -m unittest tests.test_core_startup -v
# MN103 目标模型：18 个加载器/缓冲/生产探针负控制（tier2）
wsl --exec python3 tools/verify_w5_guard.py --out build/deploy/w5-guard
# 完整 tier 证据
python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json --force
wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json --force
```

`tools/verify_w5_guard.py` 的场景：0=SD 更新入口、1=USB 更新入口、2=看门狗复位、3=复位原因未知、
4=无 `CORE.BIN` 熔断、5=未上报 notice 的 W4 行为、6=缓冲状态迁移/维护顺序、7=对齐与容量错误、
8–15=生产探针路径（冷启动、两个非默认上电因子、看门狗位、NMI/fatal/未命名位、迟到因子）、
16–17=only-tighten 负控制（探针后才报看门狗/未知复位，必须保持 STOCK 且不被改回冷启动）。
