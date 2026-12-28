# E-P5 1.8 离线仿真器 POC（`tools/ep5-emu/`）

Track 3 独立工具目录：在不刷机、不连接相机的前提下加载 E-P5 1.8（E108 / model `1080` /
build `1800`）的 OE 容器与 Block 0 MAIN，验证内存映射与 reset vector，执行真实启动代码，
记录外设读写/未实现 MMIO/对齐 trap，并输出可复现的 JSON/文本 trace。本文件同时记录
Ticket 03 盲审修复（SETLB/MULU/LSR/ASLR/.gitignore/MIT 归属/INTC 标签等）与 Ticket 05a 的
冷启推进结果；所有结论按“合成自测 / 静态反汇编 / 真实冷启实测（纯单核 / 显式 boot-sync HLE）”
分别标注，不把模型结果当成真机验证。

## 许可证与归属边界

- 架构/模块边界参考 **`flatpanda/om-emu`（MIT，commit `4b24000b0a17fde4a810952c3de4fd1ec046a77d`）**。
  **`ep5emu/cpu.py` 是上游 `emu/src/core/cpu.mjs` 的 Python 移植/改写**（`insn_length`、`saved_regs`、
  `condition`、`_bit_op`、`step` 解码结构及指令语义均沿用其结构）；版权与 MIT 许可全文见
  [`LICENSE-OM-EMU`](LICENSE-OM-EMU)（项目 2026-12-29 决策 Q6=A 已记录该仓库为 MIT；本地 checkout 的
  git tree 内没有单独 LICENSE 文件）。
- OE 容器格式事实与仓库既有 Apache-2.0 `oly_container` 交叉核对；`ep5emu/loader.py` 为独立 Python 实现。
- **`cmdada/em10-fw`（GPL-3.0）仅作技术文档参考，未复制、未链接、未导入任何源码/生成表/二进制。**
  仓库既有 `tools/native_probe.py` 会链接 GPL-3.0 CPU，因此本 POC 不调用它，也不复用
  `external/em10-fw/emu/cpu.c`；也不包含任何 GPL-3.0 派生物。
- 原厂镜像/解包 `.BIN`/trace dump 不入库：`tools/ep5-emu/.gitignore` 用字符类
  `*.[Bb][Ii][Nn]`、`*.[Rr][Oo][Mm]`、`*.[Tt][Rr][Aa][Cc][Ee].[Jj][Ss][Oo][Nn]`、`trace.json`、
  `trace.txt`、`unpacked/`、`out/`、`traces/` 等覆盖大小写/混合大小写；`tests/test_cli.py` 通过实际
  `git check-ignore --no-index` 验证（包括 `trace.json`、`dump.bin`、`.BIN/.bIn/.ROM/.Rom`）。
- 本工具不修改 `firmware/`、`plugins/`、现有构建脚本；不访问相机、不生成可刷写镜像、不推送远端。

## 架构分层（与 om-emu 模块边界对齐）

```text
loader (ep5emu/loader.py)              <- om-emu src/fw/olyfw.mjs + fw/expand.mjs
  OE 容器 walk/校验/解扰 -> 4 个 block；E-P5 flash 窗口 0x40000000..0x44400000，
  各 block payload 位于 load_address+0x20（Block0 MAIN @0x402c0020），未覆盖区按 0xff
  擦除静态区记录；runtime copy @0x7e101020；reset-head 两个 preload；on-chip RAM
  0x47000000+0x2000；aux read windows 0x28a00000/0x28a80000；reset PC 0x402c0020、
  entry 0x7e101115、SP 0xa33ff000、vector page 0x7e110000
        |
        v
memory_bus (ep5emu/memory_bus.py)      <- om-emu src/core/mem.mjs + machine.mjs 地址图
  稀疏 RAM（cached DRAM 0x60000000 + uncached alias 0xa0000000 共享存储、low RAM、
  SRAM 0x8ff00000、onchip 0x47000000）；RO 窗口（flash blocks/擦除背景、aux read）；
  16/32 位对齐 trap（fault 3）；宽度跨区检查；RAM/ROM/MMIO access log；
  未实现 MMIO 清单与热点聚合；每步推进 timer 设备
        |
        v
cpu (ep5emu/cpu.py)                    <- MIT om-emu src/core/cpu.mjs 的 Python 移植/改写
  MN103 整数子集：SETLB(1 字节, LIR=code32(PC+1), LAR=PC+5, PC+=1)、
  MUL/MULU 分离、LSR/ASR C=原值 bit0、CMP imm32 只改 flags、F6 MULHI 等；
  异常/严格 MMIO 停机步保留真实 mnemonic；未支持扩展显式 `unsupported_instruction`
        |
        v
devices (ep5emu/devices.py)
  Regs98e（0x98e00000, 0x60 R/W, 0xa4 自清除命令字）
  Regs988（0x988000d0/d4/d8/e0/f0 已证实寄存器）
  Regs989（0x98900000 timer，0x74 自由计数器 = 0x3fffffff - elapsed，每指令 +1）
  Regs9aa（0x9aa00000: FIFO 0x28 / trigger 0x24 -> status bit0 / 0x04 W1C）
  IscDevice（0x8fe00000.. 锁字节持久化，不再恒读 0）
  IntcBank（0x992/0x993 仅寄存器存储，明确 `interrupt_delivery=false`）
  VSCStub/OSDStub 占位（只记录访问；VSC=0x9c000000，OSD=0x9c100000 占位）
        |
        v
trace / emulator (ep5emu/trace.py, emulator.py, run.py)
  PC、SP、每步 bytes/mnemonic、栈顶、寄存器、MMIO 日志、未实现清单/hotspot、
  alignment/bus fault、OSD/VSC stub 统计、milestones、boot_sync_hle 事件、确定性 JSON/文本
```

### Ticket 03 盲审修复与新增设备一览

| 修复/实现 | 内容与证据 | 回归测试 |
|---|---|---|
| SETLB `0xDB` | 改为 1 字节，`LIR=code32(PC+1)`、`LAR=PC+5`、`PC+=1`；不再吞后 4 字节循环体 | `test_setlb_is_one_byte_and_loop_backs` |
| MUL/MULU | F2 kind4 有符号、kind5 无符号分别实现；`F2 51`（d0=0x80000000,d1=2）得 `D1=0, MDR=1, mnemonic=mulu` | `test_mulu_unsigned_high_word_and_mnemonic` |
| LSR/ASR C 标志 | C 取原值 bit0（`0x11 lsr 4` → `d0=1,C=1`；`0x80000011 asr 4` → `0xf8000001,C=1`） | `test_shift_right_sets_carry_from_original_bit0` |
| CMP imm32 `0xC8`/`0xD8` | 只更新 flags、不写目标寄存器（与真实启动 canary/自检代码相符） | 真实 HLE 冷启可继续越过启动阶段；合成/真实 trace 无非法写目标 |
| F5/F6 扩展指令 | 实现 F5 nn=1 `udf_check`（保存 UC/UD/UV）；F6 nn=0/1 `mul_hi`/`mul_hi_lo`；F6 nn=12/13/15 `mov_uc_d`/`mov_ud_d`/`mov_hi_d`（均来自反汇编观察路径） | 真实 HLE 冷启越过 `0x7e113b86` 的扩展指令路径 |
| mnemonic 保留 | 访存前先设置 mnemonic；严格/异常停机步输出真实指令名（如 `mov_st_abs`） | `test_unimplemented_mmio_strict_and_permissive` + 真实 strict |
| `.gitignore` | 裸 `trace.json`/`trace.txt` 及大小写无关 `.BIN/.ROM/.trace.json/.trace.txt`；实跑 `git check-ignore` | `test_gitignore_protects_firmware_and_traces` |
| MIT 归属 | `cpu.py`/PROVENANCE/README 如实标为 MIT `cpu.mjs` 移植/改写，附 `LICENSE-OM-EMU` | — |
| INTC/地址标签 | 对齐 census：`0x99990000/0x99900000/0x99b00000`（docs census）+ `0x99200000/0x99300000`（MAIN 指令实测 `0x992001f0/0x99200314/0x993001f0`）；删除无 census/指令出处的旧 9b8 页 hint | `devices.py` 注释 + `test_intc_banks_store_observed_registers_without_irq_delivery` |
| memory_bus | 删除死代码 `add_plan`；增加访问宽度跨 RAM/ROM 边界检查 | `test_access_crossing_region_boundary_faults` |
| tests/common | `nop_padded` 填充改为 `0xCB` NOP（不再是 `0x00 clr d0`） | 全部合成测试 |
| 设备模型 | 98e/988/989/9aa/Isc/IntcBank 语义与 handshake 单元测试；9aa bit0 仅由 trigger 置位、W1C 清除，非恒返常量 | `tests/test_devices.py`（6 项） |

## 本机资产与工具链

- Python 3.11.9（Windows 主机，测试/CLI 直接运行）；Node v24.14.0（仅对照本机 MIT om-emu）；
  WSL `python3`/`cc` 可用，本地 `mn10300-elf-objdump` 仅用于静态反汇编核对。
- E-P5 1.8 官方镜像本机可用：`../ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN`
  （容器 SHA-256 `cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd`；MAIN
  SHA-256 `dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df`，长度 `0xefffc0`）。
  仓库不提交镜像；测试可用 `EP5_IMAGE` 指定或自动探测本地路径，镜像缺失时 4 项真实镜像测试 skip。

## 运行命令与实测结果

### 1) 全量自测（合成 + 真实镜像）

```bash
EP5_IMAGE=../ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN \
  python -m unittest discover -s tools/ep5-emu/tests -v
```

实测：

```text
Ran 43 tests in 2.609s
OK
```

- 合成/设备/CPU/CLI 测试 39 项：容器/段/擦除区、对齐 trap、跨区 fault、9aa 握手、98e/988/989/Isc/Intc、
  SETLB/MULU/LSR/ASR/F6、安全步数、VSC/OSD stub、CLI JSON/文本/loader-only/坏镜像、git check-ignore。
- 真实镜像测试 4 项：哈希/块/映射/onchip/aux read；strict 实测；纯单核 permissive 实测；
  显式 boot-sync HLE permissive 实测（120,000 步）。

### 2) 真实冷启 trace（三种模式，输出到被忽略的 `tools/ep5-emu/out/`）

```bash
IMG=../ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN
python tools/ep5-emu/run.py --image "$IMG" --max-steps 5000 --mmio strict \
  --json-out tools/ep5-emu/out/real-strict.json --text-out tools/ep5-emu/out/real-strict.txt
python tools/ep5-emu/run.py --image "$IMG" --max-steps 20500 --mmio permissive \
  --json-out tools/ep5-emu/out/real-pure.json --text-out tools/ep5-emu/out/real-pure.txt
python tools/ep5-emu/run.py --image "$IMG" --max-steps 120000 --mmio permissive --boot-sync-hle \
  --json-out tools/ep5-emu/out/real-hle.json --text-out tools/ep5-emu/out/real-hle.txt
```

| 模式 | 实测结果 |
|---|---|
| 内存计划 | flash blocks `0x402c0020`/`0x427c0020`/`0x43da0020`/`0x44000020`；未覆盖 flash 区间 `0x40000000..0x44400000` 记 `flash-erased-gap-*`（0xff，共 5 段，如 `0x40000000+0x2c0020`、`0x411bffe0+0x1600040`、`0x4437ffe0+0x80020`）；runtime `0x7e101020..0x7f000fe0`；preload `0x60000fe0+0x6f4`、`0x602a9b40+0x1c3e4`；onchip `0x47000000+0x2000`；aux read `0x28a00000/0x28a80000` 各 `0x800`；reset `pc=0x402c0020, sp=0xa33ff000, entry=0x7e101115, vector_page=0x7e110000` |
| **strict 实测** | 运行到 step **3649**（PC `0x7e101b86`，`mov_st_abs`）写 `0x98d00068` 时阻塞：`reason=mmio_unimplemented`；`reset-head-runtime-entry` milestone step 882；9aa handshake status=0、triggers=6、sets=6、clear_writes=6、fifo=36；0x98e00060/0x988000d4/0x9aa00004/0x98900074 均已由设备处理而非阻塞；alignment/bus faults=0；VSC/OSD 访问=0 |
| **permissive 纯单核（无 HLE）** | 运行到 20500 步 `step_limit`，末 PC `0x7e113ad4` 循环；milestones：`reset-head-runtime-entry` 882、`flash-copy-reader` 3874、`cache-refresh` 13639、`kernel-start-0x7e11008c` 19873、`kernel-boot-init-0x7e112d70` 19878、`bootsync-gxicr-wait-0x7e113ad0` **20172**；此后停在 GxICR `0x8958` bit4 轮询（缺第二核 kick）；`boot_sync_hle.enabled=false`；VSC/OSD 访问=0 |
| **permissive + 显式 `--boot-sync-hle`** | 120000 步 `step_limit`（PC `0x7e134ad2`, SP `0x604d1278`）；milestones 继续推进：`kernel-init-chain-0x7e112e20` 20553、`kernel-message-flush-0x7e113111` 34205、`bootsync-ready-wait-0x7e1138be` 114806、`kernel-idle-queue-0x7e111d84` **114891**；HLE 事件仅 2 条（step 20172 `cpu1_boot_kick_gxicr_bit4`、step 114806 `cpu1_boot_ready_sram_bit1`，均写入 trace）；ISC accesses=14（扩展 400000 步时 18668，停在 `0x7e112c32/3f` 锁与 `0x7e111d84/0x7e117820` 内核队列/守卫循环）；989 timer reads=25（400k 时 35）；9aa handshake 同上；IntcBank 写 58 次但 `interrupt_delivery=false`；alignment/bus faults=0；**VSC/OSD 访问仍为 0**，未到达 displayTaskInit/guiTask/guiTake |

注意：`--boot-sync-hle` 是**显式单核占位**（模拟缺失的第二 CPU 完成两个启动握手），不是硬件事实；
disabled 时纯 trace 在 step 20172 的 GxICR 等待点如实停住。当前最高真实里程碑是内核初始化链与
内核 idle/queue-drain 循环（step 114891），**尚未到达首个任务调度/显示任务/GUI，也未触及 VSC/OSD**。

### 3) 合成镜像自测

```bash
python -m unittest discover -s tools/ep5-emu/tests -v
```

无真实镜像时 39 项合成测试照常运行（4 项真实镜像测试明确 skip）。CLI 合成示例：

```bash
python tools/ep5-emu/run.py --image /tmp/SYNTHETIC.BIN --profile generic --no-hash-check \
  --max-steps 4 --mmio strict --json-out /tmp/synthetic-trace.json
```

## Track 1 线索核对与显示路径静态发现

| 线索/问题 | 本轮核对与证据级别 |
|---|---|
| E108 `board.family` 仍是 E118 占位 | **确认仍未验证，本 POC 不复用 E118 寄存器布局。** 本轮按 E-P5 自己的反汇编实现了有出处的寄存器：`0x98e00060`（reset head 读取→`0x605112c0`，0x7e14ac37.. 写入，0x7e14abe0 轮询 0xa4）、`0x988000d4`（pin word，0x7e15c051..231/0x402c04a4..ac）、`0x9aa00000..2c`（0x402c04ad..5bc 与 0x7e9b5c62.. 的 FIFO/trigger/status/W1C 序列）、`0x98900074`（0x7e106356/0x7e15cec8 的 us 时钟）、`0x8fe00000`（bset/bclr 锁）。**实测**：strict 已跨过这些设备继续到 `0x98d00068`；permissive HLE 到内核循环。E118 旧布局仍未验证。 |
| 缺 `0x9c100000` OSD 引擎 | **静态审计确认（docs/OM_EMU_EP5_PORT.md census；本轮未做全量 census 重跑）：** E108 无 E118 族 `0x9c100000` 独立 OSD 引擎。**实测边界**：真实 trace 到 400000 步对 VSC(0x9c000000)/OSD(0x9c100000) 访问均为 0，动态上不能证明“永远不存在”，只能证明当前未进入显示路径。 |
| 真实显示/OSD 写入点（替代 0x9c100000 假设） | **静态反汇编确认：** CPU0 的显示控制器基址是 `0x9c000000`，其他核用 `0x9e000000`（`0x7e21113c`：`mov 0x9e000000,a2; if core==0 mov 0x9c000000,a2`）。实际写入点包括：`0x7e211162..182` 写 `base+4=0x04000100`、`base+0=-1`；`0x7e208f3b..45` 写 `0x9c000040=0x04000000`；`0x7e213d4f..0x7e213f35` 把 256 dword/96 dword/256 halfword 表复制到 VSC 窗口 `base+0x5400,0x5c00,0x6400..0x7600,0x8400,0x8c00`；`0x7e213f38..5c` 写 `base+4=0x80000000`、`base+0x14=0x80000000`。显示/OSD API 入口另有静态记录：`Disp_UpdateScreen` `0x7e34deac`、`Disp_LayerCustom` `0x7e34e5ee`、`Disp_OsdUpdateColorPallet` `0x7e34efa9`、`Disp_ImgUpdateScreen` `0x7e34f0d0`（docs/EP5_DISPLAY_API.md，静态反汇编）。**未动态证实**像素帧缓冲具体内存/OSD 合成通路；动态 trace 尚未到达显示任务。 |
| 旧菜单框架 facts 未匹配（`resLoader`/`shootingService`/`dcfCounts`/`guiCanvas` 等） | **确认仍是未解决缺口；证据级别：上游移植评估文档/静态 rules，本轮未重跑。** 本 POC 不依赖这些 GUI facts，因此不受其容错分支影响，但 Setup 菜单资源/字体/旧菜单框架映射仍需单独恢复。 |
| E108 section loader / 内存布局 | **部分推进，仍非完整验证：** reset head 的 flash reader/copy（`0x7e10187b`）和 cache_refresh（`0x7e14b661`）已真实执行，onchip RAM `0x47000000+0x2000` 与 flash block 映射已按静态证据建模；但 loader 仍将整块 payload 映射到 flash/runtime，真实 section loader 覆盖范围（`sections=null`）未证实。 |

## 距离“渲染 Setup 菜单首帧”的精确缺口清单

1. **用真实 INTC + CPU 中断接受/定时器替代 boot-sync HLE**
   - 当前 CPU 无中断接受/RTI/向量分发（`vector_page=0x7e110000` 已加载但未用），`IntcBank` 只存寄存器
     （`interrupt_delivery=false`），`Regs989` 仅自由计数器，不产生定时器 IRQ；内核在 `0x7e111d84..e0a`
     (ready-queue drain) / `0x7e111e0d..e71` / `0x7e112c32/3f` 锁 / `0x7e117820..86f` 守卫循环中反复空转，
     纯单核停在 `0x7e113ad0` GxICR 等待。下一步：实现 `0x989` timer tick IRQ（E118-family channel 9/IRQ 映射
     需先静态核实）→ INTC bank 呈现/level handler → CPU 中断接受/RTI；同时明确第二核是否建模或继续保留显式 HLE 标记。
2. **补齐剩余阻塞外设（strict 与真实路径）**
   - 当前未实现寄存器清单（HLE 120k trace）：`0x98b00798/79c/7a0/78c`、`0x9a100108/110`、`0x9a100824/820`、
     `0x98700000/14/28`、`0x9920005c..148`（INTC bank 其他偏移）等；需逐个从反汇编确认语义后再加设备，
     禁止照搬 E118 占位布局。strict 当前首个阻塞为 `0x98d00068` write（step 3649）。
3. **确认资源/section loader 与旧菜单框架**
   - 找到真实 section loader 数据搬运范围；恢复旧菜单框架字体/字符串槽（`resLoader` 对 E108 不匹配）
     与 GUI canvas/OSD 资源布局，否则 Setup 菜单文本与图标无法定位。
4. **显示路径（VSC/OSD/帧缓冲）**
   - 以已定位的 VSC 基址 `0x9c000000`（CPU0；其他核 `0x9e000000`）及其 `0x5400/0x5c00/0x6400..0x7600/
     0x8400/0x8c00` 写入点为基础，实现 VSC 寄存器/合成/帧抓取；继续寻找像素帧缓冲/OSD 合成写入点
     （动态进入 `Disp_UpdateScreen` `0x7e34deac` 等 API 后证实）。替换 `VSCStub`；`OSDStub` 保持
     `placeholder=true`，除非找到 E108 真实 OSD 引擎（不假设 0x9c100000）。
5. **到达显示/GUI 任务并注入输入**
   - 待到达/验证：`displayTaskInit` `0x7e387f1a`、显示队列字 `0x7e11fa30`（id 0x9e）、
     `guiTask` `0x7eab78e8`、`guiTake` `0x7eab7b0a`；实现按键/触屏 GPIO 事件注入与定时器节拍，
     驱动 Setup 菜单状态机并捕获 640×480 首帧做可复现回归。

## 已知限制

- 本 POC 不是完整相机模拟：CPU 仅整数子集；无中断接受/RTI；无真实 INTC 呈现；timer 只做确定性的
  每指令 +1 计数；INTC 仅存储观察到的寄存器；VSC/OSD 仍是占位；显示/帧缓冲尚未实现。
- `--boot-sync-hle` 是明确的单核第二 CPU 占位，其两条事件写入 trace；默认关闭，纯 trace 如实停在
  首个跨核等待点。
- 所有结果均为离线 model-verified；没有真机测试、没有刷机、没有网络推送；原厂镜像与 trace 均不入库。
