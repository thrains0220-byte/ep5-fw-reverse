# EP5 W15 路线 B：原厂 OSD 显示层取证

本文件只记录**证据与边界**。没有新的可刷镜像、没有真机执行；`installable`、
`camera_ready`、`physical_camera_test` 仍然全部为 false。未连接相机、未执行固件、
未写真实 SD 卡。

- 基线 / 最终 HEAD：见 `reports/ep5-w15-ui-onscreen.md`
- 复现工具：`tools/inspect_surface_route_b.py`（静态）、`tools/ep5_surface_probe.c` +
  `tools/validate_surface_probe.py`（MN103 模型）、`tests/test_surface_route_b.py`、
  `tests/test_surface_probe.py`
- 上游证据：`docs/EP5_UI_HOOKS_V1.md` §2（参数结构、7 个调用方、异步投递）、
  `docs/EP5_DISPLAY_API.md`

## 1. 本轮要判定的问题

路线 B 的前提是：**存在一块原厂 OSD 层缓冲，我们能写、且它属于那次显示更新的
生命周期**。判定顺序固定：层号 → 缓冲地址/宽高/格式/stride → 可写性与 cache/DMA
归属 → 模型里可见 → 真实菜单文本 + 光标 → 接 `ep5_ui_owner_surface`。

本轮只做到第 2 步就停住，停住的原因是**测量结果**，不是设计选择（见 §3）。

## 2. 静态事实（proven-static，逐字节绑定 pinned MAIN）

`tools/inspect_surface_route_b.py` 把每条断言绑到 `dfe255e4…` 镜像上的具体字节，
事实漂移即报错。

### 2.1 层号与几何（选定的已证调用方 `0x7e7d687f`）

7 个直接调用方全部是 `call 0x7e34e5ee,[d2,d3,a2,a3],80`（帧 80、保存
`d2/d3/a2/a3`），函数尾 `0x7e34efa6 ret [d2,d3,a2,a3],80`。选定调用方在
`0x7e7d6800` 窗口内构造参数：

| 项 | 值 | 证据 |
|---|---|---|
| 参数基址 | 帧内 `sp+216` | `0x7e7d687d mov (20,sp),a0` |
| 层槽 | `param+4 = img1_info` | `0x7e7d686b mov a3,(220,sp)`（`a3 = sp+252`） |
| layer_info 基址 | 帧内 `sp+252`，先 `memset(…,0,32)` | `0x7e7d680d` 区段 |
| 宽高 | `from_target = to_target`，由原厂 GUI 对象 vtable 槽 `+400` 写入 `sp+284` 的 `{u16,u16}` | `0x7e7d6814–0x7e7d682d` |
| from_area | `0x7e366eeb` 按 `to_target` 计算到 `sp+288` | `0x7e7d6842` |
| 坐标 | `from_coordinate = to_coordinate = sp+292 = {0,0}` | memset |
| `address_trans[0..1]` | **0 / 0** | 32 字节 memset + 窗口内对 `+20/+24` 的写指令数 **0** |
| `layer_type` | **0** | 同上 |
| `osd_mixorder` / `blink` / `color_range` | `0xffffffff` / 255 / 255 | `0x7e7d6875` 等 |

7 个调用方都是这个形状：**没有一个调用方提供像素缓冲**，`address_trans` 全 0，
`layer_type` 全 0。也就是说「缓冲地址」在原厂调用约定里并不是由调用方给出。

### 2.2 请求是环形 scratch 记录，不是调用方缓冲（proven-static + proven-model）

`0x7e34e5ee` 入口第一件事是调用助手 `0x7e34e1a1`（真实执行，本轮未打桩）：

```
a1 = 0x605d6d8c + idx*316      ; idx 来自 0x602ac82c，写完自增，>=4 回 0
a0 = 0x605d727c + idx*40
```

- 316 字节块在 state==1 分支被填成：`+0..+19` 五组 `{HW,VW}` 矩形，
  `+120` 层记录副本（5 个矩形指针 + `address_trans` + `layer_type`），
  `+312` 背景色三字节；
- 40 字节块是整理后的参数：`+0 bg`、`+4..+24` 六个层指针、`+28` 一个字节、
  `+32 osd_mixorder`、`+36 color_range`；
- 这两个块的基址在整个 MAIN 里**各只有 1 处 32 位引用**，都在 `0x7e34e1a1` 内部；
  索引全局 `0x602ac82c` 的 5 处引用也全在助手内（`0x7e34e1a3…0x7e34e1d6`）。

### 2.3 投递去哪里（proven-static）

| 分支（显示状态全局 `0x602ac804`） | 出口 | 形状 |
|---|---|---|
| `!= 1` | `0x7e354e62` | 24 字节 × 128 环 `0x605d9c74`，索引 `0x605da85c`，携带 `api_disp.c` 字符串与 `d1=6` → **追踪/日志队列** |
| `== 1` 且 `0x7e388266()==0` | `0x7e354852`，op **35** | 48 字节 × 128 环 `0x605d84a4`，索引 `0x605da8c8`，忙位 `+36` |
| `== 1` 且 `0x7e388266()!=0` | `0x7e354e62` | 同追踪队列（代码 1212） |

op 环由 MAIN 内的派发器 `0x7e354911` 消费：`id = entry[+4]`，
`handler = *(0x7e4bcbd0 + id*4)`，共 **36** 个槽、**9** 个不同处理函数
（`0x7e35b733/0x7e35b754/0x7e35b775/0x7e35d071/0x7e361151/0x7e361500/
0x7e361c2f/0x7e361c62/0x7e36519d`），其余指向默认 `0x7e3658f5`。
`id=35`（`Disp_LayerCustom` 实际投递的 op）正好就是默认处理函数：

```
7e3658f5  mov 1,d0
7e3658f7  movhu d0,(0x605de218)
7e3658fd  retf [],0
```

而 `0x605de218` 在 MAIN 内**没有任何读引用**（唯一引用就是这条写）。op 环里其余
处理函数是显示控制类（上电/亮度/同步），本轮逐个看过入口，没有像素拷贝循环。

## 3. 决定性测量：调用方缓冲会不会被读？

判定式（写死、可反驳）：

- **投什么**：`layer_info.address_trans[0] = CANARY`（模型映射的 16 字节页，内容
  `DE AD BE EF` 重复），`address_trans[1]=0`、`layer_type=0`、几何 320×240、
  `mixorder=0xffffffff`、`blink=255`、`color_range=255`；
- **怎么执行**：真实 `Disp_LayerCustom 0x7e34e5ee`，按原厂调用约定
  `call [d2,d3,a2,a3],80`，真实助手 `0x7e34e1a1`；两个分支各跑一次
  （`0x602ac804 = 0` 与 `= 1`）；
- **读什么**：模型读钩子统计 `CANARY..CANARY+16` 内的每一次读（含 PC）、帧内/帧外
  精确写集合、SP 与被调用方保存寄存器；
- **通过标准（路线 B 存活）**：`reads_of_CANARY >= 1` 且无 abort，且这些字节被某条
  原厂指令转写出去。

测量结果（`tools/validate_surface_probe.py`，CPU 版本 `6adb3bef…`）：

| 分支 | 投递 | 帧内写 | 环外写 | `reads_of_CANARY` |
|---|---|---:|---:|---:|
| `0x602ac804 = 0` | `0x7e354e62`，代码 158，`d1=6`，`a1=0x7e4b662a` | 72 | **0** | **0** |
| `0x602ac804 = 1` | op 35，`d1=16`，payload `{槽指针,6,0x605d727c}` | 115 | **0** | **0** |

而且模型把 316 字节块里的层记录副本读回来：`+20 = 0x10002000`，即
**我们给的缓冲地址被当作数据复制进了请求记录，但没有任何执行到的原厂指令读它**。
负向对照：把 `param->img1_info` 换成未映射指针，模型在 `0x7e34e65a` abort，
说明参数确实被解引用，不是空操作。

结论（限定在执行到的代码内）：**`Disp_LayerCustom` 及其真实助手不读写调用方缓冲**；
它只把层描述复制进 `0x605d6d8c+idx*316` / `0x605d727c+idx*40` 两个 scratch 环并投递。

## 4. exact blocker（停在哪一步）

停在「缓冲地址 / 宽高格式 / stride / cache 归属」：

1. **调用方不提供缓冲**：7/7 调用方 `address_trans=0`、`layer_type=0`，像素来源不在
   调用约定里；
2. **消费端不在 MAIN**：op 环确实由 `0x7e354911` 派发，但 `Disp_LayerCustom` 投递的
   op 35 落到默认处理函数，它只把 `0x605de218` 置 1；该全局在 MAIN 内无读者，
   op 环其余处理函数是显示控制而非像素拷贝；
3. 因此 **OSD 层缓冲地址、像素/调色板格式、stride、cache/DMA 维护者、被原厂覆盖的
   时机，全部没有可引用的证据**。按纪律不能填值，`layer_type` 的 0..5 语义也不猜。

这不是"路线 B 在设计上被否"，而是"用 MAIN 的静态与已执行代码测到此处为止"。
下一步要拿到唯一缺的那一段：

- 找到 `0x605de218` 的轮询方（若在 01/02/03 镜像或别的 CPU，需要先证明其装载基址），
  或在模型里把 op 环派发跑到"下一次读 op 环"为止；
- 或证明 GUI 文本/CANVAS 路径的真实绘制目标：`0x7ea1b118` 的上下文 `+72` 是 surface、
  `+76` 是字体，surface `+108` 是 paint 回调；原厂谁设置这两个字段尚未恢复。
  资源文本表 `0x602be06c`（8 项 bank 指针）在 RAM，`0x7ea238e1` 做 `id → 文本指针`
  解析；这两点是与路线 A 记录诊断不同的线索，但都还没有证据。

## 5. 复现

```bash
# 静态（Windows 或 WSL 均可，不需要 objdump）
python -X utf8 tools/inspect_surface_route_b.py --out build/w15/route-b.json
python -X utf8 -m unittest tests.test_surface_route_b -v

# 模型（需要 CC；WSL 里是 cc）
CC=/c/mingw64/bin/gcc.exe python -X utf8 tools/validate_surface_probe.py
python -X utf8 -m unittest tests.test_surface_probe -v
```

探针里被替换掉的入口只有：两个日志助手（`0x7e34dcf1`、`0x7e34dd16`）与三个显示服务
（`0x7e354e62`、`0x7e35477f`、`0x7e354852`）；参数整理、矩形解析、scratch 助手
`0x7e34e1a1`、`0x7e34e1dd` 都是真实原厂代码。
