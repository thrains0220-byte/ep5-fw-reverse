# E-P5 1.8 Setup 固定计数菜单表与 Quasi-LUT 热换接口调研

2026-12-29。Track 2 只读逆向与调研报告。基线 `76689b1`。本轮**没有**修改 `firmware/`、`plugins/`、`tools/`、`tests/`，没有执行固件、没有连接相机、没有生成刷机包。

证据级别：

- **proven-static**：精确 E-P5 1.8 镜像的字节、表内容或固定反汇编指令直接可见。
- **proven-model**：已有仓库工具在固定 MAIN 镜像上用 MN103 CPU 模型执行原厂指令得到（注明是否本轮复跑）。
- **inferred**：由相邻结构、计数或已有结论推断，字段语义尚未由消费者指令证通。
- **blocked**：当前没有足够证据，不猜地址、不把候选当结论。

---

## 0. 结论摘要

1. **镜像可用（跨 worktree）**：本 worktree 没有 `data/`；`../ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN` 存在，44,826,624 B，SHA-256 `cc59a4e1…b5cfd` 与项目记录一致；对应解码 MAIN SHA-256 `dfe255e4…90df` 一致。因此菜单与色表分析均为实证静态分析，而不是猜测。
2. **Setup 固定计数菜单表已定位**：
   - 顶层 6 组表 `0x7ed9a898`（6×8 B），第 5 项（组 ID `0x36`）指向 Setup 变体表 `0x7ed9a828`。
   - `0x7ed9a828` 是 14×8 B 的 `{u16 variant; u16 count; u32 items}` 表；14 项 `count=7`，分别指向 `0x7ed9a532..0x7ed9a5f6` 的 14 份逐字节相同的 7 个 `u16` 菜单项 ID 数组。
   - Setup 7 项顺序为 `0x0014`(Date/Time)、`0x03f1`(Language)、`0x001f`(Monitor)、`0x0013`(Rec View)、`0x0937`(Wi‑Fi Settings)、`0x08f2`(Menu Display)、`0x0824`(Firmware)。
   - 标签/帮助文本通过 24 B 记录 `{u32 item_id; u32 lang_id; 14×0; u16 kind}` 映射到语言块 01 的行 8（英文）；Setup 标签记录在 `0x7edb5b68..0x7edb5c10`，帮助记录在 `0x7edb5ee0..0x7edb5f88`。
3. **挂接成本（只算静态字节）**：
   - 方案①（Setup 末尾追加 1 项）：把 14 项变体表搬到 cave（112 B）+ 新 8 项 ID 数组（16 B）合计 **128 B**，只改顶层表 1 个 4 字节指针 `0x7ed9a8c4`。若还要新增标签/帮助/属性记录，再加 3×24 B = **72 B**，合计约 **200 B**。
   - 方案②（替换一个冷门 Setup 项）：只改现有 14 份数组之一项需 2 B（仅在确认只用 variant 0 时），全改 14 份需 28 B；或同样把 8/7 项数组放 cave 后改指针，只需 4 B 补丁 + 16 B cave。可复用现有标签/帮助/处理器元数据。
   - 当前静态 UI 安全区只余 **636 B**；128 B 或 200 B 可容纳，但 576 B 的单份 LUT 缓冲之外没有双缓冲空间。Stage1 余 299 B、LUT arena 余 44 B 不够；CORE 余 1,748 B。
   - **真正阻塞点**不是字节，而是：菜单项到子页面/处理器的分发表与可见性字段尚未完全证通；不能在没有该证据时让新项响应 OK 键。
4. **Quasi-LUT 现状**：
   - Portrait `−1/+1/0` 亮度表在 MAIN 偏移 `0x349aa0/0x349ea0/0x349ca0`（CPU `0x7e44aac0/0x7e44aec0/0x7e44acc0`），每张 512 B = 256×LE `u16`（0..1023，单调），已由原厂选择器 `0x7e23267b` 选中，并由 `0x7e2341c7` 复制到调用者提供的目的缓冲（128×u32）。
   - Pop Art II 3×3 矩阵在 MAIN 偏移 `0x355ecc`（CPU `0x7e456eec`），18 B = 9×signed `i16` **Q8**（行和 256，系数见 §4）；`0x7e456eda` 是初始相同的镜像槽。照片 job‑0 消费者 `0x7e230447` 直接读 ROM 槽，先与工作记录里的基准矩阵复合（`0x7e2300a7`），再归一化/打包成 Q7 的 20 B 输出（`0x7e230306`）。
   - 原厂初始化 `0x7e220ae9` 会把连续 7 张 18 B 矩阵（含 Pop Art II 槽）复制到对象 `+0x300` 的共享参数记录；该副本由构造器 `0x7e220237` 在 `0x7e22025b` 调用。直接 job‑0 消费者不读该副本；其它消费者对共享副本的后续使用未证（blocked）。
   - **没有找到“单一固定 RAM 指针”可优雅切换**：亮度表目的地由调用者每次传入，矩阵每条路径直接读 ROM 或走每 job 的复合输出。因此 V1 热换必须选一个已验证的截获缝（selector 返回值、拷贝/消费入口或 RAM 副本持有者），不能假设某个固定全局指针存在。
5. **V1 `EP5QLUT` 草案**：固定 **576 B**（32 B 头 + 32 B 矩阵槽（18 B 有效）+ 512 B 亮度表），magic/version/双 CRC32/序列号，无动态分配；只热换 3×3 Q8 矩阵与 256 点 10‑bit 亮度表；3D LUT、每通道独立曲线、菜单/代码变更均属 V2 或重刷范围。

---

## 1. 输入与本地镜像核查

| 项目 | 结果 | 证据 |
|---|---|---|
| 当前 worktree `data/ep5-stock/…` | **不存在**（本 worktree 无 `data/`） | `proven-static`（目录检查） |
| sibling `../ep5-w21-neutralize/data/ep5-stock/OLY_E_108_1800_0000_0000.BIN` | 存在；44,826,624 B；SHA-256 `cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd` | `proven-static`（本机 `sha256sum`） |
| `../ep5-w21-neutralize/data/official-crosscheck/OLY_E_108_1800_0000_0000.BIN` | 存在，同名同源交叉核对 | `proven-static`（存在性） |
| 解码 MAIN `../ep5-w21-neutralize/data/ep5-decoded/00_0100_402c0020.decoded.bin` | 15,728,576 B；SHA-256 `dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df` | `proven-static` |
| `../ep5-pinhole-pair-sd/build/pair-stock-MAIN.bin` | 同一解码 MAIN 哈希 `dfe255e4…90df` | `proven-static` |
| 解码语言块 `01_0101_427c0020.decoded.bin` | 22,937,536 B；SHA-256 `3841b463195455554ebf0ec80ee7e15c53394e43a54fdc646457b2b7d5b718d8` | `proven-static`（`tools/inspect_art_slots.py` 的固定哈希，本轮未改） |
| 固定反汇编 `../ep5-w13-ui-hooks/build/full.dis` | 293 MB；地址基 `0x7e101020`，与上述 MAIN 字节一致（抽查指令/字节与 MAIN 对应） | `proven-static` |

> 说明：本报告使用 CPU 地址 `0x7e101020 + MAIN 偏移`。table 地址均给出 CPU 地址，关键表同时给出 MAIN 偏移。

---

## 2. E-P5 1.8 Setup 菜单表逆向

### 2.1 顶层 6 组表与页面构建消费者

**表 `0x7ed9a898`（MAIN offset `0xc99878`），6×8 B**：`proven-static`

| # | `u16 page_id` | `u16 variant_count` | `u32 variant_table` |
|---:|---:|---:|---:|
| 0 | `0x31` | 14 | `0x7ed9a5f8` |
| 1 | `0x32` | 14 | `0x7ed9a668` |
| 2 | `0x33` | 14 | `0x7ed9a6d8` |
| 3 | `0x34` | 14 | `0x7ed9a748` |
| 4 | `0x35` | 14 | `0x7ed9a7b8` |
| 5 | **`0x36`** | **14** | **`0x7ed9a828`** |

- 0..5 组依次对应 6 个菜单标签：Shooting Menu 1 / Shooting Menu 2 / Playback / Custom / Accessory Port / Setup。`proven-static`（由 §2.3 的标签表文本与组内菜单项归属交叉确认）。
- 消费者：反汇编 `0x7eac1e39`（`proven-static`）在 `0x7eac1e60..0x7eac1ec9` 以 `cmp 6` 遍历该表；`0x7eac1e71..0x7eac1e74` 比较 `entry.page_id` 与对象字段 `+52`；命中后读 `entry.variant_count`（`+2`），循环读取每个变体项的 `u16 index / u16 count / u32 items`。
- 页面构建分派表 **`0x7ed9aef8`（MAIN `0xc99ed8`）33×8 B** `{u32 page_id; u32 builder_fn}`：`0x07`、`0x18`、`0x31..0x36`、`0x08..0x13`、`0x37..0x43`。其中 `0x31..0x36` 全部指向 `0x7eac1e39`，`0x37..0x43`（10 个 Custom + 3 个 Accessory 子页）指向 `0x7eac1f4e`，`0x08..0x13` 指向 `0x7eac2057`。`proven-static`（构造器 `0x7eac1af5/0x7eac1b5c` 在 `0x7eac1b6d..0x7eac1b83` 以 `cmp 33` 线性查表并保存 `builder_fn` 到对象 `+76`）。
- 菜单数据对象虚表 `0x7ed9b000`；构造器 `0x7eac1e05` 初始化 `+52`（page_id）、`+56`、`+60`（count）、`+64/+68`（拷贝缓冲指针）、`+72/+74`（`0xffff`）。`proven-static`。

### 2.2 Setup 变体表与固定计数项数组

**表 `0x7ed9a828`（MAIN offset `0xc99808`），14×8 B**：`proven-static`

每个变体记录布局：

```c
struct ep5_menu_variant {
    uint16_t variant_key;   // 0..13
    uint16_t item_count;    // Setup 全部为 7
    uint32_t item_ids;      // u16[item_count] 的 ROM 地址
};
```

| variant | count | item_ids |
|---:|---:|---:|
| 0..13（逐项递增） | 7 | `0x7ed9a532`, `0x7ed9a540`, … `0x7ed9a5e8`（间隔 0x0e = 7×2 B） |

- 14 份数组内容逐字节相同，均为 7 个 `u16`：`0x0014, 0x03f1, 0x001f, 0x0013, 0x0937, 0x08f2, 0x0824`。`proven-static`。
- 数组区间 `0x7ed9a532..0x7ed9a5f6`（14×14 = 196 B）；`0x7ed9a5f8` 开始为下一组变体表，紧邻。
- 消费者 `0x7eac1e76..0x7eac1ec1`：对每个变体记录先判断首 `u16` 是否等于 `0`，为 `0` 才取 `count` 与 `items_ptr`，并调用 `0x7e10646f` 拷贝 `count×2` 字节到对象缓冲。`proven-static`。
  - **注意**：按该消费者，当前只有首字段为 0 的 variant 0 会被取用；1..13 的变体选择语义尚未在其他消费者中证通（`blocked`）。由于 Setup 的 14 份内容完全相同，这不影响当前项内容；但补丁若依赖“只有 variant 0 生效”则必须先证通所有调用者，不能只改一份数组当作安全结论。
- 变体数量 14 的具体含义（菜单模式/显示模式/机型状态）`inferred`，未由本表消费者之外的代码证明。

### 2.3 标签、帮助与语言资源引用

语言块 01 的行 8 为英文（2317 条字符串，表头位于行内；`tools/inspect_art_slots.py` 已有读取公式）。标签/帮助表记录布局（24 B）：

```c
struct ep5_menu_text_record {
    uint32_t key;          // 菜单项 ID
    uint32_t lang_id;      // 语言块行 8 的字符串编号
    uint8_t  reserved[14]; // 全 0
    uint16_t kind;         // 4 = 标签/标题，3 = 帮助/选项类
};
```

**标签表** `0x7edb6a60`（MAIN `0xcb5a40`），6×24 B：`proven-static`

| key | lang_id | 文本（英文） |
|---:|---:|---|
| 0 | 737 | Shooting Menu 1 |
| 1 | 494 | Shooting Menu 2 |
| 2 | 738 | Playback Menu |
| 3 | 527 | Custom Menu |
| 4 | 1019 | Accessory Port Menu |
| 5 | **1020** | **Setup Menu** |

- 标签帮助表 `0x7edb6af0`（MAIN `0xcb5ad0`），6×24 B，key 0..5 → lang_id `397, 405, 411, 480, 488, 493`（第 6 项 493 为 Setup 页帮助 “To set up the basic camera functions.”）。`proven-static`。
- 页面描述结构 `0x7edb6c70` 的 entry0（key 0）以 `count=6` 指向该 6 项标题/帮助表；`0x7ead6d20..0x7ead6d50` 以 `entry+0` 匹配对象字段并读 `entry+4`，`0x7ead6d29` 读 count。`proven-static`。
- **Setup 菜单项标签表**（7 条 24 B，连续）：`0x7edb5b68..0x7edb5c10`（MAIN `0xcb4b48..0xcb4bf0`）：`proven-static`

| item_id | 标签记录地址 | lang_id | 英文文本 |
|---:|---:|---:|---|
| `0x0014` | `0x7edb5b68` | 253 | `@A049@`（内联图标/令牌） |
| `0x03f1` | `0x7edb5b80` | 1688 | `@A090@`（内联图标/令牌） |
| `0x001f` | `0x7edb5b98` | 175 | `@A031@`（内联图标/令牌） |
| `0x0013` | `0x7edb5bb0` | 218 | Rec View |
| `0x0937` | `0x7edb5bc8` | 2007 | Wi‑Fi Settings |
| `0x08f2` | `0x7edb5be0` | 168 | `@A00E@/@A000@ Menu Display` |
| `0x0824` | `0x7edb5bf8` | 134 | Firmware |

- **Setup 菜单项帮助表**（7 条 24 B）：`0x7edb5ee0..0x7edb5f88`（MAIN `0xcb4ec0..0xcb4f68`）：`proven-static`
  - item `0x14` → 1024 “Set the camera date and time.”
  - `0x3f1` → 1117 “Change the language.”
  - `0x1f` → 489 “Adjust the brightness and color temperature of the LCD monitor.”
  - `0x13` → 490 “Choose how long pictures are displayed after shooting.”
  - `0x937` → 2008 “Menu about built-in Wi‑Fi.”
  - `0x8f2` → 491 “Choose whether to display … menu.”
  - `0x824` → 492 “View product's firmware version.”
- 语言资源运行时由解析器 `0x7ea238e1`（W18 证据，`docs/EP5_ART_ROW_TEXT_RUNTIME.md`）按 `bank = *(0x602be06c + 4*selector); entry = bank + 4*id` 取字符串；两张 bank 表启动前为 0、加载后填充，表长/越界行为未测。`blocked`（用于新增语言 ID 时必须先证）。
- 三个 Setup 标签本身只有 `@A0xx@` 内联令牌（Date/Time、Language、Monitor），推断为图标/局部替代绘制路径，不能当作纯文本新标签注入的现成模板。`inferred`。

### 2.4 菜单项其余字段（icon / handler / visibility）

已找到的候选静态结构（**字段语义为 inferred，直接证据不足**）：

1. **24 B 项描述记录**，例如 Setup 组两份相同副本：
   - `0x7ed968f0` 起 6×24 B（MAIN `0xc958d0`）：`(1,0x14,0,7,0x5f,0)`、`(1,0x3f1,0,7,0x60,0)`、`(1,0x1f,0,7,0x61,0)`、`(1,0x937,0,0xd,0x34,0)`、`(1,0x8f2,0,0xd,0x2f,0)`、`(1,0x824,0,7,0x65,0)`；相同副本在 `0x7ed96980`。
   - 这些记录按 24 B 步进，首字段为 `1`（也有 `2`），item 字段在 `+4`，`+12` 为 7 / 0xd / 0xe，`+16` 为连续或小索引（0x5f/0x60/0x61/0x34/0x2f/0x65），`+20` 多数为 0。
   - `0x7ed96380` 的 item `0x17`（Card Setup）记录 `+20` 为函数指针 `0x7eabf970`，说明 `+20` 很可能是**回调/处理器指针**，`+16` 可能是图标或索引，`+0` 可能是可见性/层级位，`+12` 可能是类别/分组；`+20` 为代码地址这一点是 `proven-static`，其余字段含义仍 `inferred`。
   - 该 6 项记录缺少 Setup 第 4 项 `0x13`(Rec View)，多份副本与缺失原因未证（`blocked`）。
   - 记录组指针表围绕 `0x7ed985xx`（如 `0x7ed98ca4→0x7ed968f0`、`0x7ed98cac→0x7ed96980`）；消费者未在本轮完全追通。`blocked`。
2. **12 B 记录表** `0x7e91466c..0x7e915374`（453 项，稀疏）：`{u32 item_id; u32 payload_ptr; u32 len}`，payload 指向 `0x7e9138xx..0x7e913e..` 的短字节串。Setup 相关项：
   - `0x14 → 01 2a`（2 B），`0x3f1 → 2a`（1 B），`0x1f → 13 14 2a 57 58 59`（6 B），`0x13 → 02 1e 58`（3 B），`0x937 → 79`（1 B），`0x8f2 → 02`（1 B）；未找到 `0x824` 项。
   - 这些字节串的具体解释（条件/页面/动作脚本）未由消费者证通；无法作为新项可见性/处理器格式。`blocked`。
3. **子页/页面结构区** `0x7edb69a0..0x7edb6a5c` 及 `0x7edb69a8` 等包含项目 ID、计数、指针（如 `0x7edb5850` 是 `{u16 id; u16 flag; u32 ptr}` 列表）。与 §2.4.1 的对应关系及运行期消费者未完全证通。`blocked`。

**结论（严格）**：目前可安全依赖的只有：固定计数项数组、顶层/变体计数表、标签/帮助语言映射、以及页面构建分派表的地址。**新项的 handler/sub-page 与软件可见性位尚未完成字段级证据闭环**；在未补 CPU 模型探针前，新增菜单项“能显示但不能被 OK 激活”或误触发不可用原逻辑，不得进入固件补丁。

### 2.5 两种挂接方案的最小补丁与字节开销

假设补丁器允许在 MAIN 内写数据区，且 cave 数据可通过固定 MAIN 布局保留；当前未生成任何补丁。

#### 方案①：Setup 末页追加 1 项（推荐方向，待 handler 证据）

| 修改 | 地址 | 字节 |
|---|---|---:|
| 顶层组表第 5 项指针改指 cave 变体表 | `0x7ed9a8c4`（4 B） | 4 |
| cave 内新 14 项变体表（每项 count=8、ptr=同一 8 项数组） | cave | 112 |
| cave 内新 `u16[8]` 项 ID 数组（原 7 项 + 新项） | cave | 16 |
| 可选：新项标签/帮助记录（24+24 B） | cave/搬移表 | 48 |
| 可选：新项描述/回调记录（24 B） | cave/搬移表 | 24 |
| **合计** | | **132 B（仅数据）～204 B（含新文本/属性）** |

- 需注意：现有 14 个变体表项各自指向单独的 14 B 数组；把所有 14 项 ptr 统一指向同一 cave 8 项数组，消费者按 `count×2` 拷贝，不要求每项独立。`proven-static`（拷贝循环 `0x7eac1e97..0x7eac1eb7` 从当前项 ptr 复制 count 项）。
- 新项 ID 不能与现有 7 项冲突；其标签 ID 需在语言块中有合法资源；若新增语言 ID 需证 bank 表长度和语言块修改/校验。`blocked`。
- 新项必须绑定已验证的 handler/sub-page；`blocked`。

#### 方案②：替换/复用冷门 Setup 项作最小原型

- 若仅把 14 份数组中的某项 ID 换成另一现有项：对 14 份数组每份改 2 B → **28 B**；或采用 cave 8/7 项数组 + 4 B 顶层指针 → **4 B 补丁 + 16 B cave = 20 B**。
- 复用被替换项的标签/帮助/图标/处理器记录，无需新增语言资源；若需改名，改标签记录 `lang_id` 需 4 B，但新文本仍要求语言资源条目（`blocked`）。
- 若复用现有子页面（例如用现有 Setup 外部页面槽）可绕过“新页面 handler 未证”的一部分；但“哪个 item_id 指向哪个 page_id”的映射仍未定位，因此最小原型的按 OK 进入目标仍为 `blocked`。

#### Cave 与当前容量（`76689b1`）

| 区域 | 范围/容量 | 现状 | 余量 | 证据 |
|---|---|---:|---:|---|
| 静态 UI 安全区 | `0x7e120080–0x7e128000`，32,640 B（启动复制块内连续 FF，32,649 B 擦除串从 `0x7e120077`） | 初始化 27,720 B + BSS 4,284 B = 32,004 B | **636 B** | `docs/EP5_UI_MEMORY_PLACEMENT.md`、`docs/EP5_FILM_ART_PAIR.md`（`proven-static` + 既有模型审计） |
| Stage1 窗口 | `0x7e128010–0x7e12a000`，8,176 B | 内存 7,877 B | 299 B | `docs/EP5_FILM_ART_PAIR.md` |
| CORE 槽 | `0x7e12a000–0x7e12f000`，20,480 B | 内存 18,732 B | 1,748 B | 同上 |
| LUT 插件 arena | 4,096 B | 插件包 3,120 B | 44 B | 同上 |
| 零岛/其它小孔 | `0x7e128000–0x7e128010` 16 B；`0x7e13006a–0x7e131000` 3,990 B | 0 | 3,990 B（未在本轮重新审计） | `docs/EP5_UI_MEMORY_PLACEMENT.md` |

- 本轮没有新增 cave 扫描器；不重复声称“运行期安全”，该结论沿用 W10 的“整生命周期动态写入未证”边界。`inferred/blocked`。
- 菜单方案①的 128–204 B 在 636 B 余量内，但若同一区域要放 576 B LUT 缓冲，**剩余 60 B 不足双缓冲与状态**；可考虑 CORE 余 1,748 B（可容两份 576 B + 状态，共 1,152 B，余 596 B）或拆开放置，需后续容量分配评审。
- 菜单表原地址位于 `0x7ed9…/0x7edb…`（不在启动复制 RAM 块 `[0x7e110000,0x7e1c1800)`），属于镜像内 ROM/非复制数据；改它们要改 MAIN 镜像，不能假设运行时 RAM 表被填充。`proven-static`。

---

## 3. Quasi-LUT：地址、格式与 RAM 复制/指针追踪

### 3.1 三张亮度 LUT

| 表 | MAIN 偏移 | CPU 地址 | SHA-256 | 样点 (0/64/128/192/255) |
|---|---:|---:|---|---|
| Portrait −1 | `0x349aa0` | `0x7e44aac0` | `029ffc8a51d9a671…a2e38` | 0 / 324 / 561 / 781 / 1023 |
| Portrait 0 | `0x349ca0` | `0x7e44acc0` | `a5a48a748cd50de2…266f6`（与 E-M10 参照表一致） | 0 / 305 / 566 / 802 / 1023 |
| Portrait +1 | `0x349ea0` | `0x7e44aec0` | `fc1a7abb01a3c4a3…75016` | 0 / 277 / 569 / 827 / 1023 |

- 格式：512 B = 256 个 little‑endian `u16`，值域 0..1023，单调非降，首 0 末 1023。`proven-static`。
- 直接地址字面量引用：`−1` 在指令 `0x7e2328db`（立即数地址 `0x7e2328dd`）；`+1` 在 `0x7e2328f5`（立即数 `0x7e2328f7`）；`0` 在 `0x7e23272d`（立即数 `0x7e23272f`）与 `0x7e2328e8`（立即数 `0x7e2328ea`）。`proven-static`。
- 选择器入口 `0x7e23267b`：根据 `ucColor`、`chContrast`、`ucExpose` 等输入做出分支；mode 4 的普通分支在 `0x7e2328db`/`0x7e2328e8`/`0x7e2328f5` 比较有效对比度后选 −1/0/+1。特殊 `ucExpose` 列表（9,13,55,129,133 → 0 表；31,32,56,57,148,149 → Muted 表）由 `tools/verify_picture_tone_selectors.py` 对全 256 值扫描固定。`proven-model`（仓库既有 MN103 探针 `tests/native_picture_tone_probe.c`、`tools/verify_picture_tone_selectors.py`；本轮未重新执行）。
- **RAM 复制**：`0x7e2341c7`（tone builder）在 `0x7e2342e7` 调用选择器取得 ROM 表指针（`a3`），随后在 `0x7e2342fd..0x7e23430f` 执行 128 次 `u32` 拷贝（512 B）到调用者提供的目的指针 `*(a2+4)`；若 `0x7e2325e3` 返回非 0，则走 `0x7e23297a` 扩展/解压路径写同一目的。`proven-static`；目的缓冲区内容与 ROM 表逐字节一致为 `proven-model`（`tests/native_picture_tone_probe.c` 在 `TONE_BUILDER` 到 `0x7e23431b` 停，校验 512 B 匹配和前后 canary）。
- **指针持有者**：调用者通过 `a1` 传入含 `+4` 目的指针的输出结构；`0x7e2341c7` 本身不缓存全局表指针，也不长期持有。调用入口薄包装 `0x7e22fa5f` / `0x7e22fa6a`（分别传 `d0=0/1` 与 `d1=输入 ID`，`0x7e22fa62/0x7e22fa6e` 调用 `0x7e2341c7`）显示 builder 是对象/任务方法，但**具体调用实例的目的地址（是否固定全局/每 job 栈/对象字段）本轮尚未沿调用链追到**。`blocked`（热换必须解决的关键点）。
- Live View / RAW 编辑是否走同一选择器/复制路径：本轮未取证；不能假设与直接照片相同。`blocked`。

### 3.2 Pop Art II 3×3 矩阵

| 项 | 地址 | 说明 |
|---|---|---|
| 镜像槽 FIRST | CPU `0x7e456eda`（MAIN `0x355eba`） | 18 B，初始与 SECOND 逐字节相同 |
| 正式槽 SECOND | CPU `0x7e456eec`（MAIN `0x355ecc`） | 18 B；SHA-256 `95019c4223df3cc57a55c06860abfd577cf4c07bea2ce88fea9e4507ac039b18` |
| 共享副本源区 | CPU `0x7e456e80..0x7e456efd`（7×18=126 B） | 7 张连续矩阵，之后 `u16 0` |
| 共享参数记录目标 | 被构造对象的 `+0x300`（768）字段 | 由 `0x7e220ae9` 写入 126 B + `u16 0` |

- 矩阵格式：`9×signed little-endian i16`，行主序，**Q8**（每行和 256）。库存系数：
  - Row0 `(273, -14, -3)`
  - Row1 `(-7, 266, -3)`
  - Row2 `(-7, -14, 277)`
  `proven-static`（字节解码；`ep5studio/picture_matrix.py` 也支持 Q8）。
- 直接字面量引用 SECOND：`0x7e220b76`（CMIO init 拷贝指令）与 `0x7e23050b`（照片矩阵消费者）；`0x7e220b74` 指令为 `mov 0x7e456eec,a2`，`0x7e230509` 指令为 `mov 0x7e456eec,a1`。`proven-static`。
- **初始化到 RAM 共享副本**：`0x7e220ae9` 依次从 `0x7e456e80` 起复制 7×9 个 `u16`（偏移 0..125）到 `a0` 对应位置，并在 `a0+126` 写 `u16 0`；调用点 `0x7e22025b` 传 `a0 = 对象 + 768`；构造器 `0x7e220237` 分步初始化该对象（`0x7e220237..0x7e22027e`）。`proven-static`（指令/字面量）；复制结果与 ROM 126 B 一致、第 7 项（entry 6 offset 108..125）就是 SECOND Pop Art II 槽，已由 `tests/native_picture_matrix_probe.c` + `tools/verify_picture_matrix.py` 验证。`proven-model`（既有仓库证据，本轮未复跑）。
  - 意义：原厂启动初始化会把该矩阵（含 Pop Art II）复制进共享参数记录；**以后只改 ROM SECOND 不会回写这个已存在的 RAM 副本**；若某路径读该副本，需在初始化后同步更新或挂钩初始化。该共享副本的后续消费者未被 `verify_picture_matrix.py` 覆盖。`blocked`。
- **直接照片 job‑0 矩阵消费者** `0x7e230447`：`proven-static` + `proven-model`（既有探针）。
  - 从 job 对象 `a0+96` 取工作记录 `a3`；`a3+87` 为处理模式字节；`a3+20` 为 flags（位 16/17 覆盖模式为 3）；`a3+24..` 为 18 B 基准矩阵；`a0+194` 为另一特征字节。
  - 模式选择（`0x7e2304e9..0x7e23050f`）：70/79 → ROM FIRST `0x7e456eda`；102/103 → ROM SECOND `0x7e456eec`；其它模式 → 直接进入规范化。若 flags 置位 65536/131072，则 `d0=3` 跳过模式选择。
  - 复合：`0x7e2300a7` 将基准矩阵与选中的 ROM 矩阵按 Q8 乘 256 复合；随后 `0x7e230306` 归一化 Q7（每行和 128，奇偶约束见 `tools/verify_picture_matrix.py:normalize`）并打包 20 B（9×i16 + 尾部 `u16 0`）到调用者 `a1` 缓冲。
  - 调用点 `0x7e22f3e7/0x7e22f40f/0x7e22f431`；`0x7e22f3d8` 等把 `destination(a1)`、`offset` 传给消费者。RAM 持有的是每 job 的工作记录与调用者输出缓冲，不是长期 ROM 指针。
  - 原厂模式 102/103 还会被录像选择器选中（`PICTURE_COLOR_EVIDENCE.md`）；因此若热换 SECOND 或消费者所见矩阵，ART 录像/实时路径可能同受影响；隔离尚未证。`inferred` + `blocked`（LV/RAW 路径未追）。
- 消费者是否会读 `a3+24` 之外的共享副本 `+0x300`：`verify_picture_matrix.py` 明确说该共享记录的后续消费者未实测；直接 job‑0 消费者读 ROM 字面量。`blocked`。

### 3.3 RAM 副本/共享与缓存小结

| 对象 | 是否复制到 RAM | 持有者/指针 | 共享性 | 证据 |
|---|---|---|---|---|
| Portrait −1/+1/0 亮度表 | 是，`0x7e2341c7` 每调用复制 512 B 到调用者 `*(a1+4)` | 调用者提供的输出结构；具体全局/任务地址未追到 | 原厂 ROM 表共享；RAM 副本每调用/每输出对象 | `proven-static`（代码）/`proven-model`（内容一致性）/目的地址 `blocked` |
| Pop Art II 矩阵（直接 job‑0） | 复合结果写入栈/工作记录并打包到输出缓冲；每个 job 复合 | 工作记录 `+24` 是基准矩阵；输出缓冲为调用者 `a1`；ROM 槽每次读取 | ROM 槽共享；无长期 RAM 指针 | `proven-static` + `proven-model` |
| 共享 CMIO 参数记录 | 是，init 时复制 7×18 B + 尾部 0 到对象 `+0x300` | 构造对象（`0x7e220237/0x7e22025b`）；运行期对象绝对地址未在静态中固定 | 启动初始化的共享副本；后续消费者未证 | `proven-static`（指令与偏移）+ `proven-model`（复制内容） |
| 静止/启动/LV/RAW DATA EDIT 的其它路径 | 未完整追踪 | — | — | `blocked` |

缓存/并发提醒：所有 RAM 副本若由 SD 文件任务写入后供显示/拍摄/ISP 任务消费，必须遵守 cached/uncached 别名换算和脏行维护（`docs/EP5_DMA_CACHE_CONTRACT.md`），且不得在按键/绘制回调中读卡（既有 W7/W13 约束）。本报告未执行真机缓存测试。

---

## 4. V1 `EP5QLUT` 二进制格式草案

设计目标：定长、无动态分配、带 magic/version/CRC32、可被文件任务预校验后整块替换；固定支持 3×3 Q8 矩阵 + 256 点 10‑bit 亮度表。**本轮只定义格式，不实现加载器/不改代码。**

### 4.1 固定布局（总计 576 B = `0x240`）

| 偏移 | 长度 | 字段 | 约束/说明 |
|---:|---:|---|---|
| `0x00` | 8 | `magic` | ASCII `EP5QLUT1`（无终止符） |
| `0x08` | 2 | `version` | `1` |
| `0x0A` | 2 | `header_bytes` | `32` |
| `0x0C` | 4 | `total_bytes` | `576` |
| `0x10` | 1 | `slot` | 目标槽 `0..13`（仅元数据，不隐含已存在槽位） |
| `0x11` | 1 | `flags` | bit0=`REQUIRES_REBOOT`（V1 必须为 0 才允许热换）；其它位必须 0 |
| `0x12` | 1 | `matrix_format` | `1`=Q8 3×3 signed i16 行主序 |
| `0x13` | 1 | `tone_entries` | `0` 表示固定 256 点（V1 只接受 0） |
| `0x14` | 4 | `sequence` | 每次生成递增的 u32；用于拒绝旧缓冲交换 |
| `0x18` | 4 | `payload_crc32` | 标准 CRC‑32（IEEE）覆盖偏移 `0x20..0x23F`（544 B：矩阵槽+亮度表） |
| `0x1C` | 4 | `header_crc32` | 标准 CRC‑32 覆盖偏移 `0x00..0x1B`（28 B，不包含自身） |
| `0x20` | 18 | `matrix[9]` | signed LE i16，Q8；每行和必须等于 256；无 NaN/溢出 |
| `0x32` | 14 | `matrix_pad` | 必须全 0 |
| `0x40` | 512 | `tone[256]` | 256×LE u16，值 0..1023，单调非降，`tone[0]=0`，`tone[255]=1023` |
| `0x240` | — | 结束 | 文件长度必须恰好 576 B，禁止尾随字节 |

- 校验顺序：`magic` → `header_bytes/total_bytes` → `header_crc32` → `flags`/保留位 → `payload_crc32` → 矩阵行和/范围 → 亮度表范围/单调/端点 → `slot` 合法性与当前模式约束；任一失败 fail‑closed，保留上一份已验证缓冲与原厂 ROM 表。
- 与现有 `EP5LUT`（`EP5UI01` 配置、17³ RGB16 表、LUT 插件）不冲突：V1 本格式只描述 Quasi‑LUT 两条固定数据（3×3 + 1D luma），总长 576 B；矩阵 Q8 与 ROM 槽一致，亮度表与 ROM 512 B 表一致。

### 4.2 可热换字段 vs 需重刷 / V2

| 内容 | 处理 | 说明 |
|---|---|---|
| `matrix[9]`（18 B） | **可热换** | 需在已验证消费者/截获点替换；若某共享消费者读 `+0x300`，必须同步更新该副本或走加载钩子（当前 `blocked`） |
| `tone[256]`（512 B） | **可热换** | 目的 RAM 缓冲地址/归属待证；应保证 512 B 整块复制和缓存维护 |
| `slot` / `sequence` / CRC | 可随文件替换 | 只做校验与版本栅栏；不自动增加菜单项 |
| 新菜单项、Setup 表重定位、页面 handler、图标/可见性表 | **需要重刷/固件补丁** | 属于本报告 §2 的范围，不是 `EP5QLUT` 运行时热换内容 |
| 3×3 以外矩阵、17³/33³ 三维 LUT、逐通道独立曲线 | **V2 或独立引擎** | 需要新的处理代码、像素格式/帧所有权证通；V1 不做 |
| 修改语言资源、字体、OSD 绘制面 | **需重刷/独立 UI 证据** | V1 不修改语言块或绘制逻辑 |
| 改变共享 CMIO 初始化语义、启动流程 | **需重刷** | `0x7e220ae9` 只在初始化拷贝；启动后热换需显式 RAM 更新钩子 |

### 4.3 最小加载/切换合同（待证，不实现）

1. 只在 FILEFGND/文件任务读取、校验 EP5QLUT，按键/绘制回调不得读卡。
2. 维护两块（或一份已验证 + 一份原厂回退）固定缓冲；写入新数据时保留旧缓冲，校验全部通过后原子切换活动索引；`sequence` 递增并核对每个消费点捕获时的 generation。
3. 仅在 idle/菜单前台允许切换；拍摄/取景/RAW 编辑期间收到快门请求立即拒绝新切换，当前快门固定使用开始时读取的 generation；失败回退原厂 ROM 地址。
4. 对每个 RAM 副本做 cached/uncached 别名检查与 cache 同步；禁止在 DMA/ISP 读取期间改写。
5. 必须先定位并验证 live 路径的实际消费者接缝：候选接缝包括 `0x7e23267b` 返回值、`0x7e2341c7` 的目的指针、`0x7e230447` 的矩阵选择分支；在 CPU 模型探针通过前不得声称可热换。

---

## 5. 阻塞项与下一步取证清单

**证据已闭环（本轮新增或复核）**

- Setup 顶层组表、变体表、7 项 ID 数组、标签/帮助语言映射的确切地址与字节布局（`proven-static`）。
- 页面构建分派表 33 项与 `0x31..0x36`/`0x37..0x43` builder 对应（`proven-static`）。
- 当前 `76689b1` 容量余量引用（`docs/EP5_FILM_ART_PAIR.md`/W10）与 cave 边界。
- Portrait 三表、矩阵双槽与 Q8 系数、矩阵直接消费者与 init 共享副本的 ROM/代码路径（`proven-static`；行为一致性引用既有 `proven-model`）。

**仍为 blocked（不得猜测）**

1. Setup 菜单项 → 子页面/处理器/屏幕页码的映射（含 `0x824` Firmware 无 12 B 记录、候选 24 B 描述表缺 `0x13`），以及可见性位的字段语义。
2. 14 个变体项的选择规则（消费者只取首字段 0 的 variant；其它 13 个是否被其他路径使用）。
3. 语言资源 bank 表（`0x602be06c` / `0x602be268`）的运行时长度/越界契约；新标签注入安全边界。
4. Live View / RAW Data Edit / 录像路径是否使用同一亮度表复制器或矩阵消费者；共享 CMIO 副本 `+0x300` 的运行期读取者与对象绝对地址。
5. `0x7e2341c7` 在真实拍摄中的目的缓冲地址、归属与生命周期；`0x7e230447` 输出缓冲与 ISP/编码之间的交接。
6. 在 MN103 模型中执行菜单消费者 `0x7eac1e39/0x7eac1f4e` 与按键/绘制链路，验证追加第 8 项后选择、绘制与退出行为；本轮未运行。

**建议的下一轮只读探针顺序**

1. 用固定 MAIN 反汇编追踪 `0x7e2341c7` 的调用者（`0x7e22fa5f/0x7e22fa6a` 的 vtable 槽与 job 结构），记录目的缓冲地址/大小/生命周期；
2. 对 `0x7eac1e39` 与 `0x7ed9aef8` 的 page builder 建立有界 CPU 模型用例，确认 Setup 7 项 + 追加第 8 项后的列表拷贝与切片；
3. 定位 item→screen 派发表（从 `SsMenuMain`/旧框架状态入口或 `0x7eabf970` 回调追起），证通一个 Setup 项 OK 键跳转；
4. 追踪共享 CMIO 记录 `+0x300` 的读者，确定热换是否需要同步复制；
5. 在证据闭环前，只保留本报告与静态定位，不改固件。

---

## 6. 复现入口（本轮只读）

- 镜像哈希与 MAIN 解码哈希：见 §1（`sha256sum` 结果）。
- 固定反汇编：`../ep5-w13-ui-hooks/build/full.dis`（CPU 基址 `0x7e101020`）。
- 既有模型验证入口（未在本轮重跑）：
  - `python tools/verify_picture_tone_selectors.py <candidate>` / `tests/native_picture_tone_probe.c`（亮度表选择/512 B 拷贝）
  - `python tools/verify_picture_matrix.py <candidate>` / `tests/native_picture_matrix_probe.c`（矩阵 Q8→Q7 复合、共享 CMIO 7 矩阵初始化）
  - `tools/inspect_art_slots.py`（块 01 语言行/语言表读取）
