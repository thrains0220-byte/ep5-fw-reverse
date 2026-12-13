# E-P5 1.8 生产 UI Hook 取证 V1（W8）

状态图例：**proven-static** = 固定镜像反汇编证明；**proven-model** = 固定镜像在
E-M10 MN103 CPU 模型上执行证明（非真机）；**blocked** = 现有证据不足，fail-closed。

- MAIN 镜像：`data/ep5-decoded/00_0100_402c0020.decoded.bin`
  SHA-256 `dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df`
  （E-P5 1.8，基址 `0x7e101020`，15,728,576 字节）。
- CPU 模型：`external/em10-fw` 固定 `6adb3bef36239859ae3fcd94b0dbb7db6de6ffa1`，
  `emu/cpu.c emu/emu.h emu/gen.py emu/isa` 无本地改动。
- 反汇编复现（WSL，指令边界起点）：
  `toolchains/mn103/bin/mn10300-elf-objdump -b binary -m mn10300 -D -z
  --adjust-vma=0x7e101020 --start-address=<起> --stop-address=<止>
  data/ep5-decoded/00_0100_402c0020.decoded.bin`
- 全部结论为静态/模型证据。`physical_camera_test=false`、`installable=false`、
  `hardware_verified=false` 不变。不连接相机、不执行固件、不写真实存储卡。

优先级：按键事件入口 → 绘制/OSD 表面 → SD 写入 → 标准 JPEG pre-encode。

---

## Hook 1：按键事件入口

### 1.1 GUI 状态机分发器 `0x7eab775c`（proven-static）

完整入口 `0x7eab775c`；GUI 消息循环实际调用的是跳过序言的 `0x7eab7761`
（调用方的 `call ...,[d2,d3,a2,a3],48` 自带寄存器保存与 48 字节帧）。
签名：`A0=对象, D0=事件, D1=参数1, A1=参数2`；`ret [d2,d3,a2,a3],48`
（movm 16 字节 + 32 字节局部）。

```
7eab775c: cf f0        movm [d2,d3,a2,a3],(sp)
7eab775e: f8 fe e0     add  -32,sp
7eab7761: 46 14        mov  d1,(20,sp)      ; 参数1
7eab7763: 47 18        mov  a1,(24,sp)      ; 参数2
7eab7765: 42 10        mov  d0,(16,sp)      ; 事件
7eab7767: 43 08        mov  a0,(8,sp)       ; 对象
7eab7769: b0 00        cmp  0,a0
7eab776b: c9 07        bne  0x7eab7772
7eab776d: 80 01        mov  1,d0            ; 返回码1：空对象
7eab776f: df f0 30     ret  [d2,d3,a2,a3],48
7eab7772: cd 64 01 00  call 0x7eab78d6,[],0 ; 描述符选择
...
7eab7786: a1           cmp  d0,d1           ; 对象[1]（当前状态）<= 描述符[0]（状态数）?
7eab7787: c3 07        ble  0x7eab778e
7eab7789: 80 02        mov  2,d0            ; 返回码2：状态越界
...
7eab7792: cd 0d 01 f0  call 0x7eab789f,[d2,d3,a2,a3],20 ; 事件查表
7eab779a: f8 64 02     movhu (2,a0),d1      ; 描述符[2]=事件行数
7eab779d: a6           cmp  d1,d2
7eab779e: c4 07        bcs  0x7eab77a5
7eab77a0: 80 03        mov  3,d0            ; 返回码3：未知事件
...
7eab77a5: f0 40        movbu (a0),d0        ; a0=描述符：d0=状态数
7eab77a9: f6 18        mulu d2,d0           ; d0 = 行号*状态数（objdump 显示 udf01）
7eab77ab: f0 44        movbu (a0),d1        ; a0=&对象[1]：d1=当前状态
7eab77af: 29 ff        add  -1,d1
7eab77b1: e4           add  d1,d0           ; 索引 = 行*状态数 + 状态-1
7eab77b2: f8 44 1c     movbu (28,a0),d1     ; 描述符[28]=矩阵元素宽度标志
7eab77b5: a5 00        cmp  0,d1
7eab77b7: c9 09        bne  0x7eab77c0      ; 非0 → u16 矩阵
7eab77b9: f8 20 08     mov  (8,a0),a0       ; 描述符[8]=矩阵基址
7eab77bc: f4 00        movbu (d0,a0),d0     ; 字节矩阵
7eab77be: ca 08        bra  0x7eab77c6
7eab77c0: f8 20 08     mov  (8,a0),a0
7eab77c3: e0           add  d0,d0
7eab77c4: f4 80        movhu (d0,a0),d0     ; u16 矩阵
7eab77c6: 5f 08        mov  (8,sp),a3
7eab77c8: 23 08        add  8,a3
7eab77ca: f0 73        movhu d0,(a3)        ; 对象[8]=回调索引（u16）
7eab77d0: f8 20 0c     mov  (12,a0),a0      ; 描述符[12]=回调函数表
7eab77d4: 54           asl2 d0
7eab77d5: f3 a0        mov  (d0,a0),a2      ; a2=回调
7eab77d7: ba 00        cmp  0,a2
7eab77d9: c9 07        bne  0x7eab77e0
7eab77db: 80 04        mov  4,d0            ; 返回码4：空回调
...
7eab77e0: 5c 08        mov  (8,sp),a0       ; 原参数转发
7eab77e2: 58 10        mov  (16,sp),d0
7eab77e4: 5d 18        mov  (24,sp),a1
7eab77e6: 59 14        mov  (20,sp),d1
7eab77e8: f0 f2        calls (a2)           ; 回调(对象,事件,参数1,参数2)
7eab77ea: 83           mov  d0,d3
7eab77ed: f8 ca 08     asr  8,d2            ; d2=返回值高字节
7eab77f0: f8 e2 ff     and  255,d2
7eab77f3: 85 ff        mov  -1,d1
7eab77f5: f0 77        movhu d1,(a3)        ; 对象[8]=0xffff（回调返回后立即复位）
7eab77fd: f8 e3 ff     and  255,d3          ; d3=返回值低字节
7eab7802: bf 00        cmp  0,a3            ; a3=高字节
7eab780a: c8 04        beq  0x7eab780e
7eab780c: 8a 01        mov  1,d2            ; 高或低字节非0 → 发生迁移
7eab780e: aa 01        cmp  1,d2
7eab7810: c9 25        bne  0x7eab7835
```

迁移语义（`0x7eab7812..0x7eab7877`，proven-static）：

1. 迁移时先取**旧**描述符（`(4,sp)` 仍为最初选择结果）的 `+24` exit 数组，
   以**旧**状态 `对象[1]-1` 索引，非空则 `calls exit(对象,事件,参数1,参数2)`。
2. 返回值高字节非 0 → `对象[0]=高字节`（新描述符索引）；低字节非 0 →
   `对象[1]=低字节`（新状态）。0 表示保持。
3. 再按更新后的 `对象[0]` 选新描述符，取 `+20` enter 数组，以新状态
   `对象[1]-1` 索引，非空则 `calls enter(对象,事件,参数1,参数2)`。
4. 正常处理完返回 0。

返回码汇总：`1=空对象, 2=状态越界, 3=未知事件, 4=空回调, 0=已处理`。

### 1.2 描述符选择 `0x7eab78d6` 与事件查表 `0x7eab789f`（proven-static）

```
7eab78d6: b0 00        cmp 0,a0             ; 空对象 → 返回原 a0（0）
7eab78da: f0 40        movbu (a0),d0        ; d0=对象[0]=描述符索引（1基）
7eab78dc: f8 24 04     mov (4,a0),a1        ; a1=对象[4]=描述符表
7eab78df: 54           asl2 d0
7eab78e0: f1 61        add d0,a1
7eab78e2: f8 21 fc     mov (-4,a1),a0       ; 描述符 = 表[索引-1]
7eab78e5: de 00 00     retf [],0
```

```
7eab789f: f1 e3        mov d0,a3            ; a3=事件
7eab78a1: 26 ff ff     mov 65535,a2         ; 默认行号 0xffff
7eab78a8: cd 2e 00 00  call 0x7eab78d6,[],0
7eab78ad: f8 6c 06     movhu (6,a0),d3      ; 描述符[6]=事件表条目数
7eab78b5: 20 10        add 16,a0            ; 描述符[16]=事件表
7eab78b7: f0 04        mov (a0),a1
7eab78bb: f8 c2 03     asl 3,d2             ; 条目 8 字节
7eab78be: f3 19        mov (d2,a1),d1       ; 条目+0=事件 u32
7eab78c0: f1 a7        cmp d1,a3
7eab78c2: c9 0b        bne 0x7eab78cd
7eab78c8: f8 28 04     mov (4,a0),a2        ; 条目+4=行号 u32
7eab78d1: f1 d8        mov a2,d0
7eab78d3: df f0 14     ret [d2,d3,a2,a3],20
```

描述符布局（u16 除注明外）：`+0` 状态数、`+2` 事件行数、`+6` 事件表条目数、
`+8` 状态×事件矩阵基址、`+12` 回调函数表、`+16` 事件表（8 字节/条：事件 u32+行 u32）、
`+20` enter 回调数组、`+24` exit 回调数组、`+28`（字节）矩阵元素宽度标志（0=字节，非0=u16）。
ART 描述符为表中第 3 项 `0x7edc0284`（11 状态 × 64 事件行）。

### 1.3 控制器对象与初始化（proven-static）

对象 32 字节：`+0` 当前描述符索引（1基）、`+1` 当前状态（1基）、`+2` 描述符个数、
`+4` 描述符表指针、`+8` 最近回调索引（u16，空闲 0xffff）、`+16` 分发函数
`0x7eab775c`、`+20` 读状态函数 `0x7eab787a`（返回 `对象[0]<<8|对象[1]`）、
`+24` 读回调索引函数 `0x7eab7890`（返回 `对象[8]`）。

初始化 `0x7eab76e5`（`A0=对象, A1=表, D0=个数, D1=初始描述符索引, 栈参(24,sp)=初始状态`，
`ret [d2,d3,a2,a3],20`）：清零 32 字节；写 `+16/+20/+24` 三个函数指针；
`+4=表, +2=个数, +0=D1, +1=栈参, +8=0xffff`；随后选描述符并以
`enter[状态-1](对象,0,0)` 进入初始状态。包装 `0x7eab76b1` 固定
`个数=18, 表=0x7ed882b4, D1=1, 栈参=2`。

GUI 启动 `0x7eab79e7..0x7eab79fe`：对象取 `0x6079f888`，调 `0x7eab76b1`，
指针写入全局 `0x602bedd0`，并经 `0x7eab76c7` 存入 `0x602be30c`。

### 1.4 真实按键消息 → 分发调用链（proven-static）

`WinMain messageloop start` 日志锚点 `0x7ed8fc0c`，循环自 `0x7eab7af7`：

```
7eab7af7: 9c           mov a3,a0            ; a3=sp+396 消息缓冲
7eab7af8: 80 ff        mov -1,d0            ; 无限等待
7eab7afa: dd 70 3e f5  call 0x7ea0b96a,[d2,d3,a2,a3],20 ; 接收消息
7eab7b01: 18           exth d0
7eab7b02: a0 00        cmp 0,d0
7eab7b04: c8 f3        beq 0x7eab7af7       ; 无消息继续等
7eab7b06: fa b4 8c 01  mov (396,sp),d0      ; d0=消息[0]=消息号
7eab7b0a: ac           cmp d3,d0            ; d3=0x8000
7eab7b0b: c6 0f        bcc 0x7eab7b1a       ; >=0x8000 → GUI 事件路径
...                                        ; <0x8000 → 0x7eab7b9e 系统消息路径
7eab7b23: 81           mov d0,d1
7eab7b24: fa b0 98 01  mov (408,sp),a0      ; 消息+12
7eab7b28: 80 01        mov 1,d0
7eab7b2a: dd 79 fc 05  call 0x7eb177a3,[d2,d3],32
7eab7b31: ...          call 0x7eb1833b,[d2,d3,a2],16
7eab7b42: 9c           mov a3,a0
7eab7b43: dd d2 11 06  call 0x7eb18d15,[d2,a2],16 ; 前置过滤
7eab7b4a: 1c           exthu d0
7eab7b4b: a0 01        cmp 1,d0
7eab7b4d: c8 aa        beq 0x7eab7af7       ; 返回1=已被其它处理器消费
7eab7b4f: fa b4 8c 01  mov (396,sp),d0      ; D0=消息号（事件）
7eab7b53: fa b1 98 01  mov (408,sp),a1      ; A1=&消息[12]（参数2）
7eab7b57: fa b5 9c 01  mov (412,sp),d1      ; D1=消息[16]（参数1）
7eab7b5b: fc a0 d0 ed  mov (0x602bedd0),a0  ; A0=GUI 控制器对象
7eab7b61: cd 00 fc f0  call 0x7eab7761,[d2,d3,a2,a3],48 ; 分发
7eab7b66: ...          call 0x7eab787a,[],0 ; 读新状态
7eab7b72: fc 81 e8 ed  mov d0,(0x602bede8)  ; 保存新状态
7eab7b88: dd 9b 03 06  call 0x7eb17f23,[d2,d3,a2,a3],64 ; 以新旧状态触发刷新
```

结论：真实按键以消息号 ≥ `0x8000` 进入 GUI 消息循环；`0x7eb18d15` 返回 1
时事件被前置处理器消费、不再进入状态机；否则以
`(对象=0x602bedd0 所指, 事件=消息[0], 参数1=消息[16], 参数2=&消息[12])`
分发。`0x9004/0x9006/0x9008/0x900a/0x900c/0x9014/0x9031/0x9032` 等键码均 ≥0x8000。
**候选挂接点**：`0x7eab7b4f` 分发前（可先消费自定义事件再转发原厂），或
`0x7eb18d15` 前置过滤（返回 1 即拦截）。消息号产生方（按键任务）尚未定位，
参数枚举语义未证明；`0x7eb177a3/0x7eb1833b/0x7eb18d15/0x7eb17f23` 内部未展开。

### 1.5 ART 拨盘回调本体（proven-static，执行待证）

 jog `0x7eaf1fa3` = `StArtMenu_EvtStChgJogDial`（日志串 `0x7edc065b`），
控制环 `0x7eaf2fb3` = `StArtMenu_EvtStChgCtrlRing`（日志串 `0x7edc0713`）。
两者 `movm [d2,d3,a2,a3] + add -276,sp`（276+16=292 字节帧）。

jog 入口语义：
```
7eaf1fb0: 8a 01        mov 1,d2
7eaf1fb2: f1 d4        mov a1,d0            ; A1=方向参数
7eaf1fb4: 18           exth d0              ; 符号扩展半字
7eaf1fb5: a0 00        cmp 0,d0
7eaf1fb7: c2 04        bge 0x7eaf1fbb
7eaf1fb9: 8a ff        mov -1,d2            ; 负→-1，否则+1
7eaf1fbb: fc 8b 94 06  movhu d2,(0x602c0694); 方向写入全局
7eaf1fc1: dd 39 9d 02  call 0x7eb1bcfa,[],4 ; 门检查1
7eaf1fc8: a0 00        cmp 0,d0
7eaf1fca: c9 14        bne 0x7eaf1fde       ; 非0→记日志并返回0
7eaf1fcc: dd ba 42 f3  call 0x7ea26286,[],4
7eaf1fd3: dd a1 44 f3  call 0x7ea26474,[],0 ; 门检查2
7eaf1fda: a0 00        cmp 0,d0
7eaf1fdc: c8 15        beq 0x7eaf1ff1       ; 0→继续
7eaf1fde: ...          ; "WaitStartThrough" 日志（0x7eb178ea），返回0
7eaf1ff1: dd b4 9b b7  call 0x7e66bba5,[],4 ; 取菜单对象
7eaf1ff8: f0 04        mov (a0),a1          ; vtable
7eaf1ffa: 80 0c        mov 12,d0
7eaf1ffc: f8 25 40     mov (64,a1),a1       ; vtable+64
7eaf1fff: f0 f1        calls (a1)           ; (对象,12)
7eaf2001: a0 01        cmp 1,d0
7eaf2003: c8 05        beq 0x7eaf2008       ; 返回1→ART 菜单活跃
7eaf2005: cc 2f 01     jmp 0x7eaf2134       ; 否则走其它分支
7eaf2008: fc a0 1c 0d  mov (0x602c0d1c),a0  ; ART 子对象
7eaf200e: 80 0b        mov 11,d0            ; 参数 11
7eaf2010: 1a           exth d2
7eaf2011: 89           mov d2,d1            ; D1=方向(-1/+1)
7eaf2012: f0 04        mov (a0),a1
7eaf2014: f8 25 10     mov (16,a1),a1       ; vtable+16
7eaf2017: f0 f1        calls (a1)           ; (子对象,11,方向)
```

控制环入口同构：`A1` 原值（半字）写全局 `0x602c0696`，门检查相同，
活跃时以 `D0=12, D1=exth(A1)` 调 `0x602c0d1c` 子对象（vtable 槽待完整核对）。
两回调的返回值（迁移高/低字节）与全部分支尚未执行证明。

### 1.6 动态证据 A：事件查表与回调选择（proven-model，先前提交）

`tools/ep5_ui_event_probe.c` + `tools/validate_ui_event_probe.py`：
64 个事件查表全对、未知事件返回 0xffff、`0x9031→0x7eaf1fa3`、
`0x9032→0x7eaf2fb3` 回调选择正确、栈与 callee-saved 寄存器保持。
范围不含回调执行。复现：`python tools/validate_ui_event_probe.py`。

### 1.7 动态证据 B：最小可用 Hook 证明（proven-model，本次新增）

`tools/ep5_key_hook_probe.c` + `tools/validate_key_hook_probe.py`：在 MN103 模型上
执行**真实分发器**，对象/描述符/回调表全部为合成数据，回调指向一个自定义 hook。
调用采用真实 GUI 调用方的方式——`call 0x7eab7761,[d2,d3,a2,a3],48`（跳过序言入口，
调用指令自带寄存器保存与 48 字节帧）。已证明：

1. 自定义事件 `0x9031` 到达 hook，`(对象,事件,参数1,参数2)` 原样转发
   （`A0=对象, D0=事件, D1=参数1, A1=参数2`）。
2. hook 返回 `0x0002`（高字节 0、低字节 2）→ 先调 **exit[旧状态-1]**，再把
   `对象[1]` 置 2，再调 **enter[新状态-1]**；`对象[8]` 回调返回后复位 0xffff；
   分发器返回 0，栈指针回到调用前。
3. hook 返回 `0x0203` → `对象[0]=2`（新描述符）、`对象[1]=3`（新状态）；
   exit 用旧状态、enter 用新状态（新状态 enter 为 NULL 时被跳过）。
4. 返回 0 的 passthrough 回调：不触发 exit/enter、状态不变。
5. 负向控制：空对象=1、状态越界=2、未知事件=3、空回调=4。

复现：`python tools/validate_key_hook_probe.py`。这证明**挂接点机制本身可用**：
在描述符回调表替换/包裹单个回调，或在分发前拦截自定义事件，均可行且迁移语义受控。
范围不含真实拨盘回调本体执行、按键产生、绘制、SD。

### 1.8 Hook 1 小结

- proven-static：分发器签名/返回码/迁移语义、描述符与对象布局、初始化、
  真实消息循环调用链、两个拨盘回调的入口结构与活跃门。
- proven-model：事件查表与回调选择（A）；**真实分发器 + 自定义 hook 的完整
  迁移/透传/负向控制（B）——最小可用 Hook 证明**。
- 未证明：按键消息产生任务与消息号枚举全表；`0x7eb18d15` 等过滤器内部；
  真实拨盘回调本体执行与返回值；exit `0x7eaf46e8` 清理序列。
- 最小接线建议：在 `0x7eab7b4f` 分发前插入自定义事件判定（先于原厂状态机，
  未识别事件原样转发），或在描述符回调表内替换/包裹单个回调。两者都要求
  回调内不做 SD I/O（见 Hook 3）。W7 UI 可据此接真实按键：自定义页面对应一个
  描述符状态，hook 回调返回迁移值即可进出页面，原厂事件透传不受影响。

---

## Hook 2：绘制/OSD 表面

基线见 `docs/EP5_DISPLAY_API.md`、`docs/EP5_ART_DRAW_CHAIN.md`。本节给出
`Disp_LayerCustom` 的完整命名参数结构、真实调用方、以及**异步绘制**的关键结论。

### 2.1 `Disp_LayerCustom 0x7e34e5ee` 参数结构（proven-static）

入口 `mov a0,(32,sp)` 保存参数指针；随后逐字段调用日志助手
`call 0x7e34dd16,[d2],8`，其 `A0` 指向**字段名字符串**，据此无猜测地还原布局。
顶层参数（`A0` 所指）：

| 偏移 | 字段 | 类型 | 证据 |
|---|---|---|---|
| +0 | `bg` 指针 → {r+0,g+1,b+2} | ptr→3×byte | `0x7e34e60f` `mov (a0),a1` + `movbu (a1)/(1,a1)/(2,a1)` |
| +4 | `img1_info` 指针 | ptr | `0x7e34e64a` `add 4,d0` → (24,sp) |
| +8 | `img2_info` 指针 | ptr | `0x7e34e7a8` `add 8,d0` |
| +12 | `img3_info` 指针 | ptr | `0x7e34e906` `add 12,d0` |
| +16 | `osd1_info` 指针 | ptr | `0x7e34ea64` `add 16,d3` |
| +20 | `osd2_info` 指针 | ptr | `0x7e34ebc0` `add 20,a3` |
| +24 | `osd3_info` 指针 | ptr | `0x7e34ecf6` `add 24,a2` |
| +28 | `osd_mixorder` | u32 | `0x7e34ee41` `add 28` + `mov (a0),d1`；串 `0x7e4b79c1` |
| +32 | `osd_blink_cycle` | byte | `0x7e34ee2e` `add 32` + `movbu`；串 `0x7e4b79e7` |
| +33 | `color_range` | byte | `0x7e34ee57` `add 33` + `movbu`；串 `0x7e4b7a10` |

每个 `layer_info`（img/osd 通用，32 字节；NULL 指针被跳过）：

| 偏移 | 字段 | 指向结构 |
|---|---|---|
| +0 | `from_area` | {HW+0 u16, VW+2 u16} |
| +4 | `from_target` | {HW, VW} |
| +8 | `from_coordinate` | {x+0 u16, y+2 u16} |
| +12 | `to_target` | {HW, VW} |
| +16 | `to_coordinate` | {x, y} |
| +20 | `address_trans[0]` | u32 |
| +24 | `address_trans[1]` | u32 |
| +28 | `layer_type` | byte |

证据（img1 组）：`mov (8,a0),a0`/`mov (12,a0),a0`/`mov (16,a0),a0`
（`0x7e34e6c6/6fe/736`），`mov (20,a0),d1`/`mov (24,a0),d1`/`movbu (28,a0),d1`
（`0x7e34e770/784/798`）；六组完全同构。字段名串例：
`0x7e4b69fb = "Disp_LayerCustom param->img1_info->from_area->HW"`。

### 2.2 真实调用方与帧契约（proven-static）

全 MAIN 扫描 `call`（cd/dd，目标=PC+位移）得 `Disp_LayerCustom` 的 **7 个直接调用方**，
全部 `call 0x7e34e5ee,[d2,d3,a2,a3],80`：`0x7e650246 / 0x7e662e3b / 0x7e704170 /
0x7e7bf63a / 0x7e7c7319 / 0x7e7d687f / 0x7e875824`。函数尾 `0x7e34efa6`
`ret [d2,d3,a2,a3],80`，帧 80 与调用方一致。调用方在栈上构造参数后
`mov (32,sp),a0` 传入（例 `0x7e650244`）。`Disp_UpdateScreen 0x7e34deac`
无直接 `call`（经指针/表分发），其参数为 img_handle[0..2] u32 +0/+4/+8、
osd_handle[0..2] u32 +12/+16/+20、img_trans[0..2] u16 +40/+42/+44、through_permit、bg->r/g/b。

### 2.3 绘制是异步消息投递（proven-static，关键）

`Disp_LayerCustom` 先把参数**整理进自身栈帧**（缓冲地址助手 `0x7e34e1a1` 发布两个
缓冲指针到 sp+36/sp+40；尾部把 layer_type/osd_mixorder/color_range 写入该缓冲），
再按显示状态全局 `0x602ac804` 分支：
- `==1`：走 `0x7e388266`/`0x7e35477f`/`0x7e34e1dd`/`0x7e354852`；
- `!=1`：`call 0x7e354e62,[d2,d3,a2,a3],28`，`A0=整理后结构`、`D1=6`、`A1=api 串 0x7e4b662a`。

绘制服务 `0x7e354e62` 把请求写入 **128 槽环形缓冲**（计数全局 `0x605da85c`，
`0x7e354e7e` 与 127 比较回绕），随后 `call 0x7e13452b,[d2,d3],12` —— 与文件服务
**同一个 RTOS 消息发送**。结论：**Disp_* 不在调用方任务里画屏，而是投递消息给显示
任务异步执行**；参数指针所指数据必须在消息被消费前保持有效。调用方无需是显示任务，
但须保证参数生命周期。这解释了为何不能在按键/绘制回调里做阻塞卡 I/O。

### 2.4 动态证据：最小可用 render hook 证明（proven-model，本次新增）

`tools/ep5_render_hook_probe.c` + `tools/validate_render_hook_probe.py`：在 MN103 模型上
执行**真实 `Disp_LayerCustom`**，参数为合成结构（bg + 6 层共享一个只读 layer_info）。
高频日志/字段报告助手与另一分支显示服务用**匹配的 `ret` 指令**替换；缓冲地址助手
`0x7e34e1a1` 换成发布两个 scratch 指针的桩；绘制服务 `0x7e354e62` 被拦截以记录
被投递的整理后参数。已证明：

1. 命名参数结构被无fault读取并整理进函数自身帧；
2. 到达绘制服务 `0x7e354e62`，`D1=6`、`A1=0x7e4b662a`、`A0` 指向栈内整理后结构
   （即异步消息投递路径被真实走到）；
3. `ret [d2,d3,a2,a3],80` 返回，SP 恢复到调用前；
4. 负向控制：非 NULL 但未映射的 `img1_info` 指针在字段报告解引用处 abort
   （`0x7e34e65a` unmapped read），证明参数被真实读取而非空操作。

关键 ISA 事实（探针据此实现）：MN103 `call` 仅按 imm8 移动 SP，返回地址存于
`[SP+imm8]`（寄存器保存写入预留区但不额外动 SP）；`ret ...,imm8` 先 `SP+=imm8`
再 `PC=[SP]`。复现：`python tools/validate_render_hook_probe.py`。

### 2.5 Hook 2 小结

- proven-static：`Disp_LayerCustom` 完整命名参数结构（顶层 + layer_info）、7 个真实
  调用方与帧 80、`Disp_UpdateScreen` 参数、**异步消息投递绘制**（环形缓冲 + `0x7e13452b`）、
  显示状态门 `0x602ac804`。
- proven-model：**真实 `Disp_LayerCustom` + 合成参数的最小可用 render hook 证明**
  （参数读取/整理、异步投递、帧返回、坏指针负向控制）。
- 未证明：显示任务对消息的消费与真实画屏；层缓冲生命周期/拷贝语义与 cache 同步；
  自定义 `layer_type` 取值是否被接受；字体/OSD 坐标与语言资源绑定；
  `Disp_UpdateScreen` 的真实调用表。
- 最小接线建议：W7 自绘页面有两条路——(a) 直接调 `Disp_LayerCustom`（3 img + 3 osd 层），
  但须保证参数及其子结构在显示任务消费前存活，且不在回调内做卡 I/O；
  (b) **优先复用 W7 已执行的 GUI update-table/notify/refresh 串行机制**（更安全、
  生命周期由原厂管理）。无论哪条，绘制都发生在显示任务，按键回调只负责置状态/发通知。

---

## Hook 3：SD 写入/改名

基线见 `docs/FILE_SERVICE_MAP.md`。本节在其上补齐 write veneer 的完整
参数/消息契约、FILEFGND 分发表全量命名，并给出最小可用 write-hook 证明。

### 3.1 write veneer `0x7e29159b` 契约（proven-static）

入口保存四参：`a3=a1(file)`、`d3=d1(count)`、`d2=d0(size)`、`a2=a0(buf)`。
随后 `call 0x7e2914f1,[],8`（后端选择器），`exthu d0; cmp 0,d0`：

- **非 0 → 直接后端**：恢复四参，`call 0x7e296798,[d2,d3,a2,a3],20`。
- **0 → 消息后端**（`0x7e2915b4`）：在栈上组参数块
  `(8,sp)=buf、(12,sp)=size、(16,sp)=count、(20,sp)=file`；
  `movhu (0x7e11f938),d0` 取通道句柄，`exth d0`（低半字符号扩展，通道在 D0 低位），
  `a0=sp+4`（参数块首址=结果槽），`d1=0x10003`，`call 0x7e13452b,[d2,d3],12`。
  返回后 `exthu d0; cmp 0`：成功则 `d0=(4,sp)`（后端写回的结果），
  失败则 `mov 0x9417,d0; call 0x7e29738d,[],0; clr d0`。
- 收尾 `0x7e2915e7: ret [d2,d3,a2,a3],40`。

参数块布局（A0=sp+4）：`+0` 结果槽、`+4` buf、`+8` size、`+12` count、`+16` file。
write 与 read（`0x7e2915ea`/0x10005）完全镜像（4 参、ret40）。直接写后端
`0x7e296798` 经 `0x7e295898` 校验/加锁后 `btst 16,(312,a2)` 查写允许位。

### 3.2 FILEFGND 分发表全量命名（proven-static）

分发器 `0x7e2912f3`：`a1=msg`，范围 `0x10001..0x10013`，
`index=(msg-0x10001)*4`，表基址 `0x7e485a54`，`jmp (table[index])`。
各 sub 经薄包装 `0x7e2910d1..0x7e2911ae` 调实际后端：

| sub | 后端 | 语义（据结构/参数） |
|---|---|---|
| 0x10001 | 0x7e2960db | open（path=A0,mode=A1） |
| 0x10002 | 0x7e29640e | close |
| 0x10003 | 0x7e296798 | **write** |
| 0x10004 | 0x7e296cd0 | 句柄操作（读偏移 +480，4 参 ret72） |
| 0x10005 | 0x7e296da5 | read |
| 0x10007 | 0x7e297053 | **tell**（读 `(308,a2)` 当前位置，1 参） |
| 0x10008 | 0x7e297076 | **seek**（d3=whence 0/1/2，d2=offset，写 `(308,a2)`） |
| 0x10009 | 0x7e2970fc | 目录/路径操作（调目录服务 `0x7e1c8dac`，4 参 ret84） |
| 0x1000a | 0x7e297281 | 句柄/杂项（ret4） |
| 0x1000c | 0x7e29728e | 4 参 ret48 |
| 0x10006/0e/0f/10 | 0x7e2913b4 | 默认/错误分支 |

**rename/delete/mkdir 不在本 write-veneer 家族**：0x10007/0x10008 是
tell/seek（操作句柄偏移 +308），0x10004 是句柄操作（+480）。目录类操作
（rename/delete/mkdir）走独立目录服务 `0x7e1c8dac` 家族（0x10009 已见调用），
镜像中另有 `remove_file %s is_dir(%d)`@`0x7e4889e9`、`mkdir ret(%d)`@`0x7e485f55`
等字符串可作后续定位线索。**本轮未证明 rename/delete 的具体 veneer，标 blocked。**

### 3.3 消息路径是同步的（proven-static，关键约束）

write/read 的消息路径 `call 0x7e13452b` 为**投递+等待结果**（返回后立刻读
`(4,sp)` 结果槽），即调用方任务阻塞到 FILEFGND（任务 `0x12`，入口 `0x7e28dd2f`）
完成。与 Hook 2 绘制的纯异步投递不同。**因此 SD 写/改名绝不可在按键/绘制
回调内直接调用**——会阻塞 GUI/显示任务。UI 配置落盘必须延迟到 FILEFGND/file
任务或专用后台任务执行；按键/绘制回调只置标志/投异步消息。

### 3.4 动态证据：最小可用 write-hook 证明（proven-model，本次新增）

`tools/ep5_sd_write_hook_probe.c` + `tools/validate_sd_write_hook_probe.py`
（pinned CPU `6adb3bef`，MAIN SHA `dfe255e4…`）。真实执行 write veneer
`0x7e29159b`，合成 buf/size/count/file：拦截后端选择器 `0x7e2914f1` 强制消息
路径（返回 0），拦截 RTOS 消息后端 `0x7e13452b` 记录组包并写回结果。结果全真：

```json
{"write_veneer":"0x7e29159b","message_path":true,"msg_0x10003":true,
 "channel_0x22":true,"param_marshaled":true,"result_returned":true,
 "frame40_restored":true,"direct_branch_control":true,"physical_camera_test":false}
```

- 消息号 `0x10003`、通道 `0x22`（取自全局 `0x7e11f938`）正确；
- 参数块 buf/size/count/file 与入参一致（组包忠实）；
- 后端结果经 `(4,sp)` 返回，`ret […],40` 后 SP 复原到合成帧；
- **分支选择对照**：强制选择器返回 1 → 命中直接后端 `0x7e296798`（四参一致），
  证明 message/direct 两条分支都可被正确选择。

复现：`python tools/validate_sd_write_hook_probe.py`（exit 0）。

### 3.5 Hook 3 小结

- **proven-static**：write veneer 四参/参数块/消息号/通道/ret40 契约；FILEFGND
  分发表全量 sub→后端映射；tell/seek 命名；消息路径同步语义。
- **proven-model**：真实 write veneer 执行 + 消息组包 + 结果返回 + 帧复原 +
  message/direct 分支选择对照。
- **blocked / 未证明**：rename/delete/mkdir 的具体 veneer（属目录服务
  `0x7e1c8dac` 家族，本轮未定位）；FILEFGND 对消息的实际消费与物理 SD
  写入/时延；多文件原子提交（临时名+rename+读回）尚未在模型验证。
- **接线建议**：复用 write veneer `0x7e29159b`（与既有 read 同构，可加
  `_ep5_file_write`/`_ep5_native_file_write`，无需改 ABI v1）。UI 配置写必须
  在 FILEFGND/file 任务上下文执行，按键/绘制回调内只置标志。原子落盘沿用
  `tools/prepare_native_core_card.py` 的临时名+目录 rename+读回 SHA-256 方案。

## Hook 4：标准 JPEG pre-encode

现有 `before_jpeg`（`firmware/core/native_runtime.c:338`）被
`state.rec.context==context && word(request)==state.frame && geometry 匹配`
门控，只对 ART 针孔 I 注册过的捕获生效；标准拍摄走另一条路径，绕过它。
本节定位标准路径并证明其 pre-encode 插入点。

### 4.1 标准 vs ART 路径分支（proven-static）

REC 调用方（含 `0x7e3f2a13`）：

- `0x7e3f2983`：`movhu (a2),d0`，`a2=d3+88` → 读 **ctx+88**（尺寸/模式码）。
- `0x7e3f2992`：`a0=d3(ctx), d0=3`，`call 0x7e3ed3ca,[d2,a2,a3],60`；
  `exthu d0; cmp 1`；≠1 → `jmp 0x7e3f2a49`（跳过）。即门控 `0x7e3ed3ca(ctx,3)==1`。
- `0x7e3f29a3`：再读 ctx+88，`cmp 4111(0x100F)`；**≠0x100F → `0x7e3f2a1a`**
  （`call 0x7e3ed85c,[d2,a2,a3],56`，ART/ alternate 路径，现有针孔 I hook 所在）。
- **==0x100F → 落入 `0x7e3f29ab`** 组参数块，最终 `0x7e3f2a13`：
  `call 0x7e3f4884,[d2,d3,a2,a3],16`（**标准 REC MISC YC2JPG**），`a0=d3(ctx)`、
  `a1=d2(sp+12 参数块)`。

调用方参数块（a1=sp+12）：`+0=(12,sp)`（`0x7e23d708` 结果）、`+4/+6/+8/+10`
为 getter `0x7e3f8c43/0x7e3f8c2f` 结果、`+28=(40,sp)=0`、`+36=(48,sp)` 标志
（依 ctx+17454 模式 ∈{1,2,4,5,6,7} 时 `or 2`）。

### 4.2 YC2JPG 入口 `0x7e3f4884` 契约（proven-static）

- 入口 `add -376,sp`；`a3=a1(param)`、`(8,sp)=a0(ctx)`；`d3=(84,a0)`（ctx+84 句柄）。
- `a0=17454+d3`、`movhu (a0),d0`（d3+17454 模式）；`d1=(17456,d3)`；
  `call 0x7e3f8c8b,[],0`。从 `0x7e55295c` 拷 10 字到 sp+28（量化/ Huffman 表选择）。
- 内部子调用（编码相关）：`0x7e3f55c4`×3、`0x7e3f5ed5`、`0x7e3f5f3a`、
  `0x7e3f5a55`×2、`0x7e3f6558`×2、getter `0x7e3f8c2f/43`、表 setup `0x7e3f0464`。
- 两个收尾：`0x7e3f4b93` 与 `0x7e3f4d78` 均 `ret [d2,d3,a2,a3],16`。

**插入点**：入口 `0x7e3f4884`（或调用点 `0x7e3f2a13` 的 5 字节 cd call）。
在入口拦截可在编码前拿到 ctx+param，是 LUT/Film 处理的天然挂点；实际像素
处理需 YC 缓冲区布局（经 ctx 偏移引用，本轮未完全展开）。

### 4.3 动态证据：最小可用插入点证明（proven-model，本次新增）

`tools/ep5_jpeg_hook_probe.c` + `tools/validate_jpeg_hook_probe.py`
（pinned CPU `6adb3bef`，MAIN SHA `dfe255e4…`）。合成 ctx/param，以
`call 0x7e3f4884,[d2,d3,a2,a3],16` 进入；拦截入口读 A0/A1 及参数块字，
经帧 16 返回（返回址 `[SP+16]`，SP+=16）。结果全真：

```json
{"jpeg_entry":"0x7e3f4884","standard_path_entry_hook":true,"ctx_param_read":true,
 "param_block_readable":true,"frame16_restored":true,"bad_ctx_aborts":true,
 "mode_select":"ctx+88==0x100F && gate 0x7e3ed3ca(ctx,3)==1","physical_camera_test":false}
```

- 入口被命中，ctx/param 与入参一致，参数块 +0/+4/+28/+36 可读；
- 哨兵结果经 D0 返回，`ret` 后 SP 复原到合成帧（帧 16 契约）；
- **负向对照**：关闭拦截 + 坏 ctx（`0xdead0000`）→ 真实入口在 `0x7e3f488b`
  解引用 `(84,ctx)` → `unmapped read dead0054` 中止，证明 hook 必须提供合法 ctx。

复现：`python tools/validate_jpeg_hook_probe.py`（exit 0）。

### 4.4 模式矩阵（部分）与小结

**已证选择条件**：标准 YC2JPG 路径 ⇔ `ctx+88==0x100F(4111)` 且
`0x7e3ed3ca(ctx,3)==1`；否则走 ART/alternate `0x7e3ed85c`。另见 ctx+88==0x100D
（4109）触发 `0x7e3efdf9`。**0x100F 是否对应全幅 4:3、以及其余尺寸/纵横比
（缩略图、alternate-aspect）的完整矩阵本轮未证明**，标 partial。

- **proven-static**：标准/ART 分支条件；YC2JPG 入口四参/帧 16/参数块/ctx 偏移/
  编码子调用/双 ret 点；现有 before_jpeg 为 ART-only。
- **proven-model**：标准 YC2JPG 入口可拦截（插入点契约）+ ctx/param 读取 +
  帧 16 复原 + 坏 ctx 中止负向对照。
- **blocked / 未证明**：真实 REC 路径动态执行到入口（需完整 REC 上下文）；
  YC 缓冲区布局与 LUT/Film 像素处理；实际 JPEG 编码输出；全幅 4:3 确认与
  完整模式矩阵；缩略图/alternate-aspect 路径。
- **接线建议**：在入口 `0x7e3f4884`（或调用点 `0x7e3f2a13`）挂 pre-encode
  wrapper，先对 YC 缓冲做 LUT/Film 再转原函数；要“摆脱针孔 I 依赖”，需让
  标准捕获也注册 `state.rec`（或为标准路径另设独立 hook），不能复用现有
  ART-only 门控。新 UI/处理代码放独立 E5P1/region，勿增 CORE.BIN（余量 72 B）。