# E-P5 1.8 离线仿真器 POC（`tools/ep5-emu/`）

Track 3 独立工具目录，目标是在**不刷机、不连接相机**的前提下，先打通 E-P5 1.8（E108 / model
`1080` / build `1800`）的 OE 容器与 MAIN 加载、内存映射/reset vector 验证、最初启动指令执行、
外设读写与未实现 MMIO 清单，以及可复现的 JSON/文本 trace。V0 不追求完整相机模拟，也不包含任何
GPL-3.0 代码导入（边界见 [PROVENANCE.md](PROVENANCE.md) 与 `ep5emu/cpu.py` 文件头）。

## 许可证与资产边界

- 架构与模块边界参考 **`flatpanda/om-emu`（MIT，commit `4b24000b0a17fde4a810952c3de4fd1ec046a77d`）**。
- OE 容器格式事实与仓库既有 Apache-2.0 `oly_container` 交叉核对；`loader.py` 为独立 Python 实现。
- **`cmdada/em10-fw`（GPL-3.0）仅作为技术文档参考，未复制、未链接、未导入任何源码/生成表/二进制。**
  仓库既有 `tools/native_probe.py` 会链接 GPL-3.0 CPU，因此本 POC **不调用**它，也不复用其
  `external/em10-fw/emu/cpu.c`；`cpu.py` 是针对 V0 所需 MN103 整数编码的原创最小解释器。
- 原厂镜像/解包 `.BIN`/trace dump 不入库：`tools/ep5-emu/.gitignore` 保护 `*.BIN`、`*.bin`、
  `*.ROM`、`unpacked/`、`out/`、`traces/`、`*.trace.json`、`*.trace.txt`。本机镜像仅通过
  `--image` / `EP5_IMAGE` 读取，不复制进仓库。
- 本工具不修改 `firmware/`、`plugins/`、现有构建脚本；不访问相机、不生成可刷写镜像、不推送远端。

## 架构分层（与 om-emu 模块边界对齐）

```text
loader (ep5emu/loader.py)            <- om-emu src/fw/olyfw.mjs + src/fw/expand.mjs
  OE 容器 walk/校验/解扰 -> Block 0 MAIN
  memory plan: flash view @0x50000000、DRAM runtime copy @0x7e101020、
  reset-head preload 两段、flash 已擦除静态尾区 0xFF、reset/entry/vector_page
        |
        v
memory_bus (ep5emu/memory_bus.py)    <- om-emu src/core/mem.mjs + machine.mjs 地址图
  稀疏 RAM：cached DRAM 0x60000000 + uncached alias 0xA0000000（共享存储）、
  low RAM 0x00000000、SRAM 0x8ff00000；只读 flash view 0x50000000；
  16/32 位对齐 trap（fault code 3）；MMIO 访问日志、未实现寄存器聚合、热点统计
        |
        v
cpu (ep5emu/cpu.py)                  <- om-emu src/core/cpu.mjs 语义交叉核对（原创 Python 子集）
  MN103 最小解释器：整数算术/逻辑/移位、load/store、分支/call/ret/movm、
  多尺寸立即数与 `psw` mask；不支持的扩展/AM33 指令显式停机 `unsupported_instruction`
        |
        v
devices + trace (ep5emu/devices.py, ep5emu/trace.py, ep5emu/emulator.py)
  OSD/VSC stub 占位（只记录访问，不假装寄存器语义）；PC/栈/每步 bytes、
  MMIO 日志、未实现寄存器清单、热点、alignment trap/bus fault、确定性 JSON/文本 trace
```

入口：`tools/ep5-emu/run.py`（CLI）与 `tools/ep5-emu/tests/`（unittest）。

## 本机资产/工具链核对

- Python 3.11.9：可直接运行（本 POC 无第三方依赖，Node 不是运行时依赖）。
- Node v24.14.0（Windows）：仅用于核对本机已有的 MIT `om-emu` 研究克隆。
- WSL：`python3` / `cc` 可用；`mn10300-elf-objdump` 位于本机既有 toolchain（仅用于反汇编核对，
  POC 运行不需要它）。
- 本机真实 E-P5 1.8 镜像可用：`../ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN`
  （也存在于 `../ep5-w21-neutralize/data/official-crosscheck/`），两个副本 SHA-256 均为
  `cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd`；解码 Block 0 MAIN 长度
  `0xefffc0`（15,728,576），SHA-256
  `dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df`。仓库内未提交该镜像。
- 本工作树中 `external/`、`data/`、`toolchains/` 不存在；既有 `oly_container`/`om-emu` 参考位于同机
  其他本地目录（`external`/研究克隆），仅作只读交叉核对。

## 运行命令与实测结果

### 1) 离线自测（含合成镜像回归 + 本机真实镜像测试）

```bash
python -m unittest discover -s tools/ep5-emu/tests -v
```

实测（本机存在真实镜像时；测试会检查 `EP5_IMAGE`、仓库 `data/ep5-stock/` 或本地 sibling 路径，
镜像不存在时真实镜像相关测试会明确 skip）：

```text
Ran 32 tests in 1.313s
OK
```

覆盖内容：
- **合成镜像自测（28 项）**：OE 块解码/加扰往返/尾字节、双块容器、未加扰块、损坏 checksum/
  header-trailer/截断/坏签名拒绝、段/preload/flash 已擦除尾区映射、hash 校验拒绝、reset entry 检测；
  RAM + uncached alias、ROM 只读与 erased fill、unmapped fetch/access、16/32 位未对齐 trap（含 32 位
  read/write 的 CPU 执行路径）、MMIO strict 阻塞与 permissive 继续、VSC/OSD stub 占位统计、安全步数
  上限、合成容器从 flash 执行并跳到 runtime copy 的 RAM 读写、CLI JSON/文本/loader-only/损坏镜像
  退出码、`.gitignore` 规则断言。
- **真实镜像测试（4 项）**：容器块/哈希/长度校验、正式 preload 与 erased tail 安装校验、真实冷启
  strict 阻塞到首个 MMIO、真实冷启 permissive 到达 `0x9aa00004` 状态轮询。

### 2) 真实 E-P5 1.8 冷启 trace（本机真实镜像实测）

```bash
IMG=../ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN
python tools/ep5-emu/run.py --image "$IMG" --max-steps 2000 --mmio strict \
  --json-out tools/ep5-emu/out/real-strict.json --text-out tools/ep5-emu/out/real-strict.txt
python tools/ep5-emu/run.py --image "$IMG" --max-steps 2000 --mmio permissive \
  --json-out tools/ep5-emu/out/real-permissive.json --text-out tools/ep5-emu/out/real-permissive.txt
```

`tools/ep5-emu/out/` 已由本地 `.gitignore` 忽略，不入库。实测摘要：

| 项目 | 实测值 |
|---|---|
| 容器 4 块 | `#0 off=0x0 flags=0x0100 len=0xefffc0`（MAIN）；`#1 off=0xf00000 flags=0x0101 len=0x15dffc0`；`#2 off=0x24e0000 flags=0x0106 len=0x25ffc0`；`#3 off=0x2740000 flags=0x0104 len=0x37ffc0`；4 块 checksum 均通过 |
| 内存计划 | flash view `0x50000000..0x50efffc0`（只读）；runtime copy `0x7e101020..0x7f000fe0`；preload `file[0xe000]+0x6f4 -> 0x60000fe0`、`file[0x48dfe0]+0x1c3e4 -> 0x602a9b40`；erased static tail `0x50efffc0 size=0x1100040 fill=0xff` |
| reset | PC `0x50000000`（flash view）、SP `0xa33ff000`、reset head entry `0x7e101115`、vector page `0x7e110000` |
| **strict 实测** | 第 1..7 步从 flash reset head 执行；第 7 步 PC `0x500000eb`（`mov (a0),d0`, bytes `70`）读 `0x98e00060` width=4 时阻塞：`stop reason=mmio_unimplemented`；此时 SP `0xa33feffc`，栈顶 `0x5000000f`；alignment traps=0、bus/CPU faults=0；OSD/VSC stub 访问=0 |
| 前 7 步 | `0x50000000 fa fc ff f0 psw_imm` → `0x50000004/05 cb nop` → `0x50000006 add -4,sp` → `0x50000009 calls 0x500000e5` → `0x500000e5 mov 0x98e00060,a0` → `0x500000eb mov (a0),d0`（MMIO 阻塞） |
| **permissive 实测** | 执行满 2000 步（安全上限停机 `step_limit`，PC `0x50000590`；runtime 对应 `0x7e1015b0` 循环尾部）；无 unsupported instruction、无 alignment trap、无 bus fault；OSD/VSC 仍为 0 访问 |
| permissive 关键 MMIO | `0x9aa00004` read count=461（首次 step=158，PC `0x5000058a`，value=0）；`0x9aa00028` write count=12（首次 step=74, first value=0x510）；`0x9aa00000` write count=3（首次 step=37, value=2/1/0 序列）；`0x9aa00024` write count=2；`0x9aa0002c` write count=2；`0x988000d4` read/write 各 1（step 32/34, 写入 0x10）；`0x98e00060` read 1（step 7）；`0x9aa00004` write 1（step 91, value=1） |
| 当前实际卡住点 | 根因之一是 `0x98e00060`（clock/serial 候选）读取未实现；放行后固件初始化 `0x9aa00000/24/28/2c` 等寄存器，并在 PC `0x5000058a..0x50000590`（runtime `0x7e1015aa..0x7e1015b0`）循环轮询 `0x9aa00004` bit0，等待状态变为 1；我们的 permissive 模式返回 0，因此一直轮询到步数上限 |

合成镜像的 CLI 示例（不依赖真实镜像）：

```bash
# tests 内部会构造合成容器；也可用 run.py --profile generic --no-hash-check 运行自建容器
python tools/ep5-emu/run.py --image /tmp/SYNTHETIC.BIN --profile generic --no-hash-check \
  --max-steps 4 --mmio strict --json-out /tmp/synthetic-trace.json
```

## 与 Track 1 已知线索的实测/证据级核对

| Track 1 线索 | 本次核对结论与证据级别 |
|---|---|
| E108 的 `board.family` 仍是未验证的 E118 占位 | **确认仍是占位，未作为本 POC 依据。** 本工具不复用 E118 的 ISC/INTC/timer/VSC 布局，只按 E-P5 census 给地址标签并把未实现寄存器记录为 MMIO。**实测支持**：真实 strict trace 第 7 步在 `0x98e00060` 阻塞；permissive 后续卡在 `0x9aa00004` 轮询及 `0x9aa00000/24/28/2c` 写入，这些地址不在 E118 stub_pages 列表中。E118 寄存器布局对 E108 仍**未验证**。 |
| 缺 `0x9c100000` OSD 引擎 | **静态审计确认（沿用上游 census/文档，本轮未重新做全量反汇编统计）**：E108/E-P5 没有 E118 族的 `0x9c100000` OSD 引擎；本 POC 的 `OSDStub` 仅作占位并在 trace 标明 `placeholder=true`，不声称硬件存在。**实测边界**：前 2000 步真实运行中 OSD/VSC 访问均为 0，因此本轮动态 trace **不能证明**“永远不存在”，只能证明当前尚未到达显示路径。 |
| 旧菜单框架 facts 未匹配（`resLoader`/`shootingService`/`dcfCounts`/`guiCanvas` 等，上游曾靠容错分支跳过） | **确认是本 POC 之外的未解决缺口；证据级别：上游移植评估文档/静态 fact 规则，本轮未重跑这些规则。** 本 POC 只依赖容器/Block0/reset head 事实，刻意不依赖这些 GUI facts，因此不受其影响，但也意味着距离 Setup 菜单渲染仍未解决资源/字体槽与菜单框架映射。 |
| E108 缺 section loader / 内存布局细节 | **未验证**：本 POC 的 loader 将整块 MAIN 同时映射到 flash view 与 runtime copy（与 om-emu lab 做法一致），只应用了 reset head 的两个 preload 与 vector page；`sections` 事实在上游 trial 中为 null，真实固件 section loader 覆盖范围待确认。 |

## 距离“渲染 Setup 菜单首帧”的精确缺口清单

按依赖顺序，最小下一步：

1. **实现首批阻塞 MMIO，放出启动链**
   - `0x98e00060`（read, 4）与 `0x988000d4`（read 0 → write `0x10`）的最小寄存器语义；
   - 建模 `0x9aa00000..0x9aa0002c`，让 `0x9aa00004` 的 bit0 状态在预期条件后置 1（当前固件在
     runtime `0x7e1015aa` 附近循环等待）；每加一个寄存器都必须写明证据来源，禁止猜测成 E118 布局。
2. **补齐 CPU/内核执行与中断**
   - 当前最小解释器覆盖 2000 步且无 unsupported；继续向前会进入任务/中断初始化，需要补全剩余
     MN103/AM33 指令或沿用 MIT om-emu 的执行器边界（仍不得引入 GPL 代码）；
   - 增加中断接收/向量页 `0x7e110000`、INTC 候选块 `0x99200000/0x99300000/0x99b00000`、延迟调用
     触发 `0x9a1000f4`（IRQ 0x17..0x1a）与定时器/时钟模型，让双核/任务调度与消息队列运行。
3. **确认内存加载与资源加载**
   - 验证 E108 的 section loader 实际覆盖范围，而不是整块 MAIN 全映射；
   - 解决旧菜单框架的 `resLoader` 资源索引/字体与字符串槽（当前事实规则不匹配，需 E-P5 专用规则），
     否则 Setup 菜单文本/图标数据无法定位。
4. **显示路径（核心缺口）**
   - E108 没有已验证的 `0x9c100000` OSD 引擎；需从 MAIN 反汇编确认真正的显示合成/输出寄存器
     （census 候选：`0x9c000000` 仅 18 处引用的 VSC 候选；也可能存在其他显示输出块）；
   - 实现 VSC 合成/帧缓冲抓取，替换当前 `VSCStub`/`OSDStub` 占位；在 trace 中加入帧输出接口。
5. **到达 GUI/菜单任务并注入输入**
   - 跟踪 `displayTaskInit` `0x7e387f1a`、显示队列字 `0x7e11fa30`（id `0x9e`）、
     `guiTask` `0x7eab78e8`、`guiTake` `0x7eab7b0a` 的实际到达；
   - 建立按键/触屏 GPIO 注入（`touchIntWait`/`touchOpen` 等 clues 需先核实地址）与定时器节拍，
     驱动菜单状态机进入 Setup 页；
   - 捕获 640×480（上游面板记录）首帧并与已知菜单布局/文本做可复现回归。

## 已知限制

- V0 仅证明容器/MAIN 加载、内存映射与 reset head 前 2000 步执行；不是完整相机模拟。
- CPU 是整数指令子集；遇到未实现 opcode 会以 `unsupported_instruction` 安全停机。
- OSD/VSC stub 无寄存器语义；未实现 MMIO 在 strict 模式即停、permissive 模式按 0 继续并记录。
- 所有 trace 结果均为离线 model-verified；没有真机测试、没有刷机、没有网络推送。
