# EP5 W14 Route A：把机内 UI 当作原厂 ART 页面

本文件只记录 **证据与边界**。没有新的可刷镜像、没有真机执行；`installable`、
`camera_ready`、`physical_camera_test` 仍然全部为 false。

- 基线 / 最终 HEAD：见 `reports/ep5-w14-ui-visible.md`
- 上游证据：`docs/EP5_ART_DRAW_CHAIN.md`、`docs/ep5-art-gui-transfer-verification.json`、
  `docs/EP5_UI_HOOK_BINDING.md`
- 本轮模型探针：`tools/ep5_art_render_probe.c` → `tools/validate_art_render_probe.py`
- 本轮新增适配器：`firmware/ui_page.h`、`firmware/ui_page.c`

## 1. 路线 A 想做什么

复用原厂 GUI 页面/描述符机制，让相机用自己的字体和资源画我们的条目：

```text
我们的 UI 快照 (ep5_camera_ui_page)
      ↓  firmware/ui_page.c 组装（无 IO、无字体、无像素格式）
stock 形状的页面表：descriptor(8B) + availability(6B) + 188B page buffer + 44B×6 records
      ↓  OBJ+412 = descriptor, OBJ+420 = availability, OBJ+416 = cursor
stock 页面组装 0x7eb28d11
      ↓  188B page buffer + 三次 stock GUI 更新（58/0/15）
0x7ea13b5f 更新（拷贝 + 观察者脏位） → 0x7ea1431c 通知 → 0x7ea0b817 入队
      → 0x7ea15c5f 派发 → 0x7ea16b2a 基础刷新
```

## 2. 模型里已经证明的部分（proven-model）

`tools/validate_art_render_probe.py` 在固定 CPU 模型
`6adb3bef36239859ae3fcd94b0dbb7db6de6ffa1` 上执行真实原厂代码，新增 `ui_page` 段：

| 检查 | 结果 | 说明 |
|---|---|---|
| 页面表可扩展 | **是** | 把 `OBJ+412` 指向我们 UI 窗口里的 descriptor（`0x7e124000`，落在 `0x7e120080–0x7e128000`）、`OBJ+420` 指向我们的 availability，原厂组装器照常读它 |
| 组装结果可预测 | **是** | 15 个用例（1–5 行 × 每个光标位置）共 55 行，原厂写出的 188 字节 page buffer 与适配器预测**逐字节相同** |
| 页面被原厂消费 | **是** | 每组都走完 3 次 stock 更新：`LCULCBUN` ×3（锁、拷贝、脏位、解锁、通知），并把 page buffer 拷进原厂 188 字节槽 |
| 我们发布同一 payload | **是** | 15 次用已证 `0x7ea13b5f`（id=58, 188B, notify=1）发布，槽内字节等于 page buffer |
| 标签走原厂排版 | **是** | 15 次把行标签（UTF-16）交给已证直接文本入口 `0x7ea1b118`；原厂逐字取字形并交给（被建模的）paint sink |
| 形状非法即 fail-closed | **是** | 行数 > 6、光标越界、无 records 地址、页面关闭 → 返回 0 且表清零 |
| +12 字段 | observed-not-explained | 原厂对**每一个** stock 页面都写常量 1；适配器复现该观察值，不解释语义 |
| 原厂记录真正读取的字节 | measured | 本轮观测：`+4,+5,+12,+13,+20,+21,+28,+29`（在零记录配置下） |

`proven-model` = 真实原厂指令在模型里被消费；显示任务之后的实际像素仍未被证明。

## 3. 路线 A 在哪里被证否（exact blocker）

两个实验，同一个模型、同一张表，只改 44 字节记录的内容：

| 实验 | 结果 | 含义 |
|---|---|---|
| 行记录全 0（fabricated） | 页面组装**成功**，page buffer 与预测一致 | 描述符/availability/光标/page buffer 结构成立 |
| 同一记录，未解释字段填 `0xa5` | 控制流**改变**，模型 abort（`7eb28e99: misaligned a5a5a5a5`） | 这些字节不是可忽略的填充，它们进入控制流 |
| 原厂记录，只把两个资源 ID 换成 0 | 控制流**改变**，模型 abort（`7eb28f74: unmapped read 00b000a4/00b00000`） | 资源 ID 与记录里其他字段**耦合**；不能单独替换标签 |

所以 44 字节记录里"菜单行"只证明了 `+4/+6/+8` 三项的**用途**，其余字段的作用未知且会影响
控制流——按纪律必须 fail-closed，不能猜。它直接否掉了"给我们的条目造一条自定义记录"这条路。

第二条更硬的否证与记录无关：

- 行文本如果要走**资源 ID**，必须在原厂资源库里存在这个 ID。资源库基址是
  `0x602be06c` 的 8 项 bank 表，`TEXT_BANK_n + 4*id` 指向 **ROM 数据**。
  新增 ID 需要改资源镜像，超出 4 KiB arena、20,480 B CORE 与 UI 窗口预算，本轮不允许。

结论：**路线 A 能复用页面机制，但不能在里面显示我们自己的标签。**
所以菜单仍然不可见，`ep5_ui_owner_surface` 的门保持关闭，按键/绘制继续逐字节回原厂。

## 4. 适配器当前形态与纪律

`firmware/ui_page.c` 只做**结构**，不做像素、不造记录：

- 记录**逐字节复制**调用方提供的原厂 44 字节记录，不覆写任何字段（`memcpy`）；
- 只设置可扩展的部分：descriptor（records 指针、`setting_id=0x119`、count）、
  availability（0/1，原厂导航与组装器唯一一致的取值）、188 字节 page buffer；
- 记录数组必须 4 字节对齐（原厂在记录基址做一次 32 位读），编译期断言；
- 拒绝即清零（fail-closed）；
- 不进行任何文件 IO / 延时。

它**没有**被加入 `tools/build_camera_ui.py` 的模块闭包，因此不影响当前交付镜像尺寸，
本轮也无法重新编译 MN103（见报告：本机 WSL 不可用）。审计门
`ui_page_not_linked_yet` 就是钉住这一点。

## 5. 下一步所需的确切证据

要真正显示我们的菜单，需要下面任一条，且都必须是"已证"而不是推断：

1. **记录契约**：恢复 44 字节记录里除 `+4/+6/+8` 之外字段的语义（尤其 `+0..+3`、
   `+12..+13`、`+20..+21`、`+28..+29` 与 `+32..+43`），证明"一条自定义行 = 某组字段值"
   在模型里稳定组装且不改变控制流；或
2. **资源 ID**：证明可以在不改 ROM 资源库的前提下新增一个可渲染 ID（例如原厂已有
   空闲/可覆盖 ID），并把我们的标签映射进去；或
3. **surface**（路线 B）：证明一个可写 OSD 层 surface（`to_target`/`address_trans`、
   调色板、像素格式、cache/DMA 归属），把 `ep5_ui_owner_surface` 接上去，先写一行固定
   文本或色块。

三者都需要同一级别的模型证据 + 真机验收，缺一不可放宽 `false`。

## 6. 复现（本机 Windows + MinGW，无需 WSL）

```bash
CC=/c/mingw64/bin/gcc.exe python -X utf8 tools/validate_art_render_probe.py
CC=/c/mingw64/bin/gcc.exe python -X utf8 -m unittest tests.test_art_render_probe -v
```

`tools/native_probe.py` 现在接受 `CC` 覆盖（默认仍是 `cc`），因为 WSL 不可用时
`cc` 不存在；探针本身是同一份可移植 C，语义不变。
