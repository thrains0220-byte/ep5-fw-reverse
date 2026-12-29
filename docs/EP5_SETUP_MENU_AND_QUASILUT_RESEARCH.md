# E-P5 1.8 Setup 固定计数菜单表与 Quasi-LUT 热换接口调研

2026-12-29。Track 2 只读逆向与调研报告。基线 `76689b1`。第二轮只更新本文件：**没有**修改 `firmware/`、`plugins/`、`tools/`、`tests/`，没有执行固件、没有连接相机、没有生成刷机包。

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
3. **挂接成本与挂接链（第二轮关闭，见 §2.4/§2.5）**：
   - 菜单项链已证：变体 0 项 ID → 36 B 页面条目 `0x7ed98c90` 的 24 B 项记录组（+ `0x13` 的 f12 特殊表）→ `(kind,arg)` → 屏幕记录表 `0x7ed94be0` 分组 → `0x7eabc8e2` 构造 148 B 组件对象。可见性不是静态字段，而是在建列表时由 `0x7e66e78d -> 0x7e66e7f4(item_id)` 返回 1 才置为可选（`0x7eac1ef1..0x7eac1f34`）。
   - 14 个变体条目**只有 variant 0 可达**：顶层表只在 `0x7eac1e6d` 被引用，14 个变体数组只被变体表引用，消费者只接受首字段为 0 的项（`0x7eac1e8a`）；variant 1..13 没有任何静态引用。`proven-static`。
   - 方案①（末尾追加 1 项，走 f12 非零回调）：只需改 variant0 的 count/ptr（`0x7ed9a82a` 2 B + `0x7ed9a82c` 4 B）和 `0x7ed98c90` 条目的 f12 ptr/count（`0x7ed98c9c` 4 B + `0x7ed98ca0` 2 B）= **12 B 镜像写入**；cave 放 8 项 ID 数组 16 B + 新 2×12 B f12 表 24 B = **40 B cave**，再加回调/页面处理代码（静态 UI 余 636 B，剩 596 B）。标签/帮助可先借用现有 ID，新语言 ID 见 §2.3。
   - 方案②（复用冷门项，最小原型）：只改 variant0 数组 1 个 `u16`（如 `0x7ed9a532` 起第 2 项 `0x1f` 在 `0x7ed9a536`）为 2 B，或直接改该现有项 24 B 屏幕记录 `+20` 回调指针 4 B（例如 Monitor 记录 `0x7ed933f8+20`）；复用原标签/帮助/可见性；无需搬表。
   - 当前静态 UI 安全区只余 **636 B**；Stage1 余 299 B、LUT arena 余 44 B 不够；CORE 余 1,748 B。
4. **Quasi-LUT 现状（第二轮关闭所有权/目的缓冲）**：
   - Portrait `−1/+1/0` 亮度表在 MAIN 偏移 `0x349aa0/0x349ea0/0x349ca0`（CPU `0x7e44aac0/0x7e44aec0/0x7e44acc0`），每张 512 B = 256×LE `u16`（0..1023，单调），由选择器 `0x7e23267b` 选中，由 `0x7e2341c7` 复制到 `a1` 结构内 `*(a1+4)`（128×u32）。
   - **亮度表调用链闭合**：`0x7e2341c7` 只被 `0x7e22fa5f/0x7e22fa6a` 调用，包装只被 `0x7e224740/0x7e224761` 在 `0x7e22474d/0x7e22476e` 调用；这两个入口只有 3 个上游调用点：MOVC 的 `calcSub`/`calcMain`（`0x7e3adb43/0x7e3adb67`）与静止 REC 路径（`0x7e3f21cf`，同一调用簇的函数含 `REC IMAGE recv REC_CMD_STILL` 日志）。目的对象由 `0x7e21afa8` 分配：`A[0]=A+52=S`、`S[4]=A+724`，512 B 实际写入 **A+724**。静止路径 A 为每 job 对象（成功后交给下游 `0x7e219971`，失败由 `0x7e21b009` 释放）；MOVC 路径 A 存于全局 `0x602adfa8` 并复用同一缓冲。Live View/RAW 编辑在 MAIN 直接调用图中没有进入该复制器。`proven-static`（调用点/字段/生命周期）；“日志所在函数即 REC 命令入口”为 `inferred`。
   - Pop Art II 矩阵正式槽 CPU `0x7e456eec`（MAIN `0x355ecc`，18 B，9×signed i16 Q8，行和 256），镜像槽 `0x7e456eda`；`0x7e230447` 直接按模式从这两个 ROM 槽选矩阵（70/79→FIRST，102/103→SECOND），与工作记录 `a3+24` 基准复合后打包 20 B 到调用者 `a1` 缓冲。3 个调用点的输出目的已定位：`0x7e22f3d8→arg0+160`（调用点 `0x7e226029`）、`0x7e22f3ff→arg0+88`（`0x7e2261e0`）、`0x7e22f427→arg0+6908`（`0x7e225410/0x7e22543e`），均为调用者对象内的每 job 字段。
   - `0x7e220ae9` 的 7×18 B 共享副本写入对象 `X+808`（`X=外层对象+11412`；外层对象由 `0x7e3e7eab` 接收，调用点 `0x7e3e6deb`）；构造链 `0x7e21c235→0x7e21c429→0x7e220237`。已验证的直接矩阵消费者不读该副本；其它读者与运行期对象绝对地址仍未定位（`blocked`）。
   - **没有单一固定 RAM 指针可优雅切换**：V1 热换必须截获已验证的 ROM 读取点（选择器返回指针 / 矩阵选择分支）或对应目的缓冲；不能假设全局指针存在。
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
- 消费者 `0x7eac1e76..0x7eac1ec1`：对每个变体记录先判断首 `u16` 是否等于 `0`（`0x7eac1e88..0x7eac1e8c`），为 `0` 才取 `count` 与 `items_ptr`，并调用 `0x7e10646f` 拷贝 `count×2` 字节到对象缓冲。`proven-static`。
- **variant 选择规则已闭环（第二轮）**：`proven-static`
  - 顶层表 `0x7ed9a898` 在 MAIN 中的 4 字节字面量引用只有 `0x7eac1e6d`（指令内嵌 `add 0x7ed9a898,a2`）这一处。
  - 6 个变体表基址（含 Setup `0x7ed9a828`）与 84 个 7 项数组指针（含 Setup 数组 `0x7ed9a532..0x7ed9a5f6`）的字面量引用只出现在各自上一层表中；没有其他代码/表引用这些数组，也没有指向 `0x7ed9a898..0x7ed9a5f6` 的写入字面量。
  - 唯一消费者在 `0x7eac1e82..0x7eac1e8c` 只接受首字段为 `0` 的变体项，命中后复制并继续扫描，其余 13 项被跳过。因此 Setup 的 14 份数组虽相同，**实际运行只会读取 variant 0 的指针**；补丁只改 variant0 项即可覆盖所有静态可达的 Setup 构建路径。
  - 表区地址 `0x7ed9a898..` 不在启动复制 RAM 块 `[0x7e110000,0x7e1c1800)` 内，属镜像内 ROM/非复制数据；没有静态运行时写者。14 项的历史/多机型模板含义未在 E-P5 1.8 代码中体现（`inferred`），不影响本结论。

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
- **语言块 01 行结构、边界与可注入性（第二轮闭环）**：`proven-static`（对 `01_0101_427c0020.decoded.bin` 的字节解析；运行时装载校验未执行的部分标 `blocked`）
  - 文件起始为 126×16 B 行描述符表（`0x0..0x7df`），每项 `{u32 start; u32 length; u32 0; u32 0}`，`start = 0x427c0020 + 文件偏移`；只有 70 项非零（行 0..69），行 70..125 为零。行 1..34 共 **34 个语言行**具有相同字符串数量 2317；行 0/35..69 为其他资源。行 8 为英文，描述符在文件 `0x80`：`start=0x42b0ea00`、`length=0x1cc00`（117,760 B，文件偏移 `0x34e9e0`）。
  - 行 8 头部 `{u32 table=0xbff44784; u32 end=0xbff46bb8}`（地址基 `0xbff2a200`，即相对行偏移 `0x1a584`/`0x1c9b8`）；`(end-table)/4 = 2317`，为**固定条目数，ID 范围 0..2316**。
  - 字符串指针表位于行偏移 `0x1a584..0x1c9b8`，每项 u32 为 `0xbff2a200 + 行内偏移`；字符串本体为 NUL 终止 UTF-16LE，位于行偏移 `0x8..0x1a584`（最后一个字符串 ID 2316 恰好顶到表头，前面没有空隙）。行尾 `0x1c9b8..0x1cc00` 共 584 B：偏移 74..116 为标识串 `OlympusLanguage_enutft`（UTF-16LE），偏移 140..142 为 `20 01 01`，其后 **441 B 连续零填充（行偏移 `0x1ca47..0x1cc00`，推荐对齐使用 `0x1ca48` 起 440 B）**。
  - 运行时解析器 `0x7ea238e1` 只做 `bank = *(0x602be06c + 4*selector); string = bank[ id ]`，**无 ID 上界检查**；全局 bank 由 `0x7eb2d4f2` 从装载服务对象赋值，`0x7eb2d55d` 设置 locale 表。静态中未发现运行时对 `table/end` 的重新计数校验；但 `tools/inspect_art_slots.py` 明确断言 `(end-table)/4 == 2317`，且块哈希被固定，修改块 01 必然要求更新审计哈希。
  - **可借用的空槽**：行 8 有 40 个空串 ID：`0`、`8..13`、`15..41`、`898`、`1160`、`1455`、`1458`、`1459`、`1517`。跨全部 34 个语言行共同为空的只有 ID 0。借用行 8 的空槽改指针（4 B）并在 440 B 尾部零填充写入自定义 NUL 终止 UTF-16 文本（如 “Quasi-LUT” 需 20 B）**不改变表项数量、行头或描述符**，结构上安全；若需所有语言一致，要么逐语言改 34 行的同一槽/尾部空间（仅 ID 0 在所有行均为空），要么复用已有冷门标签/帮助 ID（如被替换项的 `lang_id`，34 行已有翻译，唯一最稳）。
  - **新增 ID 2317（append）**：技术上可在行 8 尾部零填充写指针槽 2317（行偏移 `0x1c9b8`，4 B）+ 更新行头 `end` `0xbff46bb8→0xbff46bbc`，文本放在后续零填充；但把声明表长从 2317 改为 2318，会破坏 `(end-table)/4==2317` 审计断言，且运行时装载器/语言包校验是否接受改长度未证，34 个语言行都需同步改动；因此 `blocked`，不作为安全方案。
  - **`@A0xx@` 边界**：行 8 共 2317 条字符串中出现 251 种、888 次内联令牌，全部严格匹配 `@A0HH@`（6 个 UTF-16 单元，`HH` 为 2 位大写十六进制），没有任何游离 `@`；`\r\n` 用于帮助文本换行。自定义纯文本标签应使用合法 UTF-16LE 且不含 `@`（避免被文本渲染器当作内联图标/令牌）；若使用 `@A0HH@` 必须引用已存在的 251 个令牌之一，新令牌码的效果未证（`blocked`）。

### 2.4 菜单项 → 子页面/处理器与可见性（第二轮闭环）

Setup 页面条目、项记录、屏幕记录和可见性判定链均已按固定 MAIN 反汇编证通：`proven-static`（除标注为 `inferred` 的字段命名）。

#### 2.4.1 36 B 页面条目（页面 0x36 / 组 0x37，覆盖组 0x31..0x36 同型）

条表基址 `0x7ed984f8`，步长 36 B；Setup 条目地址 **`0x7ed98c90`**：

```text
+0  u32 id            = 0x37
+4  u32 type          = 4
+8  u16 page_id       = 0x36   (+2 pad)
+12 u32 special_table = 0x7ed98204
+16 u16 special_count = 1      (+2 pad)
+20 u32 groupA        = 0x7ed968f0
+24 u16 groupA_count  = 6      (+2 pad)
+28 u32 groupB        = 0x7ed96980
+32 u16 groupB_count  = 6      (+2 pad)
```

#### 2.4.2 24 B 项记录（两个 6 项组）

`0x7ed968f0` 与 `0x7ed96980` 各 6×24 B，逐字节相同；记录布局为 `{u32 level_flag=1; u32 item_id; u32 pad=0; u32 target_kind; u32 target_arg; u32 callback=0}`：

| item_id | 记录地址（组 A / 组 B） | target_kind | target_arg |
|---:|---:|---:|---:|
| `0x0014` Date/Time | `0x7ed968f0` / `0x7ed96980` | 7 | `0x5f` |
| `0x03f1` Language | `0x7ed96908` / `0x7ed96998` | 7 | `0x60` |
| `0x001f` Monitor | `0x7ed96920` / `0x7ed969b0` | 7 | `0x61` |
| `0x0937` Wi‑Fi Settings | `0x7ed96938` / `0x7ed969c8` | 0xd | `0x34` |
| `0x08f2` Menu Display | `0x7ed96950` / `0x7ed969e0` | 0xd | `0x2f` |
| `0x0824` Firmware | `0x7ed96968` / `0x7ed969f8` | 7 | `0x65` |
| `0x0013` Rec View | 不在 24 B 组，见 f12 特殊表 | — | — |

- `level_flag` 值 1（其它页也为 1/2）；Card Setup 项 `0x17` 的 24 B 项记录 `+20` 字段是代码地址 `0x7eabf970`（字段内为代码地址这一点是 `proven-static`；该 24 B 项记录 `+20` 是否在消费者中作为回调被调用尚未逐条证通，`inferred`）；Setup 各项该字段均为 0。f12 特殊表记录 `+8` 的回调调用点另由 §2.4.3 给出。
- 缺失的 `0x13` 正好由页条目的特殊表 `0x7ed98204`（count=1，12 B 记录 `{u32 type=0; u16 item_id=0x13; u16 pad=0; u32 callback=0}`）提供；至此 7 项全部有落点。

#### 2.4.3 `(kind,arg)` → 屏幕记录 → 148 B 组件对象

- 项记录的 `(target_kind,target_arg)` 由 **`0x7eabcb54`** 解析：它扫描 `0x7ed94be0` 的 9 个 12 B 分组项 `{u32 kind; u32 records; u16 count; u16 pad}`，在命中分组内按 24 B 步进找到首字段 `== target_arg` 的记录。分组包括：kind 7 → 146 项 @ `0x7ed92af8`；kind 0xd → 55 项 @ `0x7ed938a8`；kind 0xe/3/0xf/0x10/0x11/0x13/0x14 各有 3/17/2/13/113/1/1 项。`proven-static`。
- 命中 24 B 屏幕记录后，`0x7eabc8e2` 用 `0x7e8901f3(148)` 分配 148 B 组件对象，复制记录 6 个 dword 并设置字段（对象 +8=30、+12=76、+16=0x35 等；记录 `+20` 若非 0 作为回调指针在 `0x7eabc946..0x7eabc96a` 被 `calls` 调用）。记录布局为 6 个 dword，首 dword 为 arg；其余 5 个字段的具体命名（图标/组件类型/参数/布局）未全部证通，标 `inferred`。`proven-static`（表地址、匹配与构造流程）。
- Setup 各项屏幕记录地址与 6 dword 值：

| 项 | `(kind,arg)` | 屏幕记录地址 | 记录值（6×u32） |
|---:|---:|---:|---|
| Date/Time | (7,0x5f) | `0x7ed92ff0` | `5f, e, 14, 23, 0, 0` |
| Language | (7,0x60) | `0x7ed930b0` | `60, 10, 3f1, 27, 0, 0` |
| Monitor | (7,0x61) | `0x7ed933f8` | `61, d, 16, 37, 0, 0` |
| Firmware | (7,0x65) | `0x7ed930f8` | `65, 4, 26, 29, 0, 0` |
| Wi‑Fi Settings | (d,0x34) | `0x7ed93da0` | `34, 15, 48, 2e, 27, 0` |
| Menu Display | (d,0x2f) | `0x7ed93aa0` | `2f, 15, 31, 2e, 22, 0` |

- Rec View 走 `0x7eabf000` 的特殊表分支（对象 f12_count 来自 `0x7ed98c90+16`=1）：在 12 B 记录中按 `item_id`（记录+4）匹配；若记录 `+8` 回调非 0，则存到对象 `+116` 并以 `a0=对象` 调用该回调（`0x7eabf062..0x7eabf071`）——**这是可直接挂自定义处理器的已验证接缝**；若回调为 0（现有 Rec View），则调用 `0x7eabfa3c` 查 8 项映射表 `0x7ed98f60`（0x13 未列出，原值返回），再以记录 `+0` 的工厂类型 0 调用 `0x7eabe21a`，类型 0 工厂 `0x7eac2326` 分配 116 B 值列表控件 `0x7eac2346`。`proven-static`。
- OK/按键到列表选择的具体 GUI 事件 handler 尚未在 CPU 模型跑通；上链证明了“项 ID → 页面条目/屏幕记录/组件构造/回调”的静态路径，实际按键/绘制闭环保留为 `blocked`（需有界 CPU 模型或真机验证）。

#### 2.4.4 可见性 / 可选性

- **没有静态 per-item 可见性字段**。页面构建器 `0x7eac1e39` 在拷贝 7 个 ID 后（对象 `+68` = ID 拷贝），为 `+64` 分配 `count×2` 字节标志数组，并逐项调用：
  1. `0x7eac1ef1: call 0x7e66e78d` 返回全局 `0x602b2768` 的 4 B 单例（对象首字指向表 `0x7e8e3f30`，slot0 = `0x7e66e7f4`）；
  2. `0x7eac1ef8..0x7eac1f07` 取 `obj+68` 中第 d2 个 item_id，沿两次间接调用 `0x7e66e7f4(item_id)`；
  3. `0x7eac1f09: cmp 1,d0`：返回 **1 → 标志 `0`（可选/启用）**，并更新 `+72/+74` 的首个可选索引；否则标志 `1`（禁用）。
  `proven-static`。`0x7e66e7f4` 内部条件（调用系统属性/登录服务 `0x7e7c...` 等封装）未逐条证通，`inferred`：与项目/模式/语言等运行态有关。
- **新项影响**：新 item_id 会经过同一 `0x7e66e7f4` 判定；未证该服务会对新 ID 返回 1。最小安全原型必须复用已知启用的现有 item_id（如 Monitor `0x1f`），或用 4 B 补丁把表 `0x7e8e3f30` slot0 指向 cave 包装器（对自定义 ID 返回 1、其余转发原 `0x7e66e7f4`）。`inferred` + `blocked`（未在 CPU 模型验证服务返回值的具体条件）。

### 2.5 两种挂接方案的最小补丁与字节开销

假设补丁器允许在 MAIN 内写数据区，且 cave 数据可通过固定 MAIN 布局保留；当前未生成任何补丁。

#### 方案①：Setup 末页追加 1 项（推荐方向；第二轮已关闭静态接线）

只改唯一可达的 variant 0 项，并用已验证的 f12 非零回调接缝：

| 修改 | 地址 | 字节 |
|---|---|---:|
| variant0 item_count 7→8 | `0x7ed9a82a` | 2 |
| variant0 item_ids 指针 → cave 8 项数组 | `0x7ed9a82c` | 4 |
| 页条目特殊表指针 → cave 新 2 项 12 B 表 | `0x7ed98c9c` | 4 |
| 页条目特殊表 count 1→2 | `0x7ed98ca0` | 2 |
| cave：8 项 u16 数组（7 原有 + 新 item_id） | cave | 16 |
| cave：2×12 B f12 表（保留原 Rec View 记录 + 新记录 `{type=0, new_id, 0, callback=cave_fn}`） | cave | 24 |
| cave：新回调/页面处理代码 | cave | 另计（余量 636−40=596 B） |
| **静态表/数据合计** | | **12 B 镜像写入 + 40 B cave** |

- 新回调签名已由 `0x7eabf06e..0x7eabf071` 给出 `a0 = 菜单对象`，回调非 0 时直接 `calls`，不经过类型 0 映射；需在 CPU 模型验证该回调执行后列表/绘制/退出的行为。`proven-static`（调用点）；行为 `blocked`（未执行）。
- 新项标签/帮助：最小原型可复用现有记录的 `lang_id`（例如替换冷门项的标签/帮助，或借用 §2.3 的行 8 空槽并写入 440 B 尾部零填区）；若新增独立 label/help 记录，需定位其表指针/计数，还未证，预算至少 2×24 B+表项指针对齐（在 596 B 内但不在本轮静态闭合范围）。
- 若不用 f12 回调而选“追加 24 B 项记录到 group A/B”：需把 6 项组搬到 cave 成 7×24=168 B + 新记录 24 B，并改 36 B 页条目中对应组指针/计数（`0x7ed98ca4/…`）；仍在 636 B 内，但比 f12 接缝大且两组指针语义（何时读 A/B）未完全区分，`inferred`。

#### 方案②：替换/复用冷门 Setup 项作最小原型

- variant 0 数组只有一个可达源；改一个 `u16` 只需 **2 B**（例如把 index2 `0x1f` @ `0x7ed9a536` 换成别的现有 ID）；不需要再改其它 13 份相同数组。`proven-static`。
- 若不换 item_id、直接复用冷门项全部元数据/标签/帮助/可见性，只需把该项对应的 24 B 屏幕记录 `+20` 回调指针改成 cave 处理函数（例如 Monitor 记录 `0x7ed933f8 + 20 = 0x7ed9340c`，4 B 写）；总补丁 **4 B + cave 代码**，无需 cave 数据表。该回调在 `0x7eabc8e2` 中以 `calls (a2)` 方式被调，但入参 ABI/绘制影响未在模型验证，`proven-static`（调用点）+ `blocked`（行为）。
- 若保留原屏幕记录并把该项加入 f12 特殊表（count=1→2、指针→cave 24 B、记录 callback=cave_fn），需 6 B 页条目写入 + 24 B cave；但这会让同一 item_id 同时存在于 group 和 f12 表，执行顺序/是否会双触发未证，不推荐作为首选。`blocked`。
- 直接用现有子页面/标签可绕过语言块改动；“页面 handler 具体做什么”需下一轮模型/真机测试，`blocked`。

#### Cave 与当前容量（`76689b1`）

| 区域 | 范围/容量 | 现状 | 余量 | 证据 |
|---|---|---:|---:|---|
| 静态 UI 安全区 | `0x7e120080–0x7e128000`，32,640 B（启动复制块内连续 FF，32,649 B 擦除串从 `0x7e120077`） | 初始化 27,720 B + BSS 4,284 B = 32,004 B | **636 B** | `docs/EP5_UI_MEMORY_PLACEMENT.md`、`docs/EP5_FILM_ART_PAIR.md`（`proven-static` + 既有模型审计） |
| Stage1 窗口 | `0x7e128010–0x7e12a000`，8,176 B | 内存 7,877 B | 299 B | `docs/EP5_FILM_ART_PAIR.md` |
| CORE 槽 | `0x7e12a000–0x7e12f000`，20,480 B | 内存 18,732 B | 1,748 B | 同上 |
| LUT 插件 arena | 4,096 B | 插件包 3,120 B | 44 B | 同上 |
| 零岛/其它小孔 | `0x7e128000–0x7e128010` 16 B；`0x7e13006a–0x7e131000` 3,990 B | 0 | 3,990 B（未在本轮重新审计） | `docs/EP5_UI_MEMORY_PLACEMENT.md` |

- 本轮没有新增 cave 扫描器；不重复声称“运行期安全”，该结论沿用 W10 的“整生命周期动态写入未证”边界。`inferred/blocked`。
- 菜单方案①的新静态数据为 40 B cave + 12 B 镜像写入（另加回调代码）；若同一 636 B 区域再放 576 B LUT 缓冲，余量不足以做双缓冲/状态（636−40−576=20 B，不含处理代码）。可把 LUT 缓冲/状态放 CORE 余 1,748 B（两份 576 B + 状态共 1,152 B，余 596 B）或拆开放置，需后续容量分配评审。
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
- **指针持有者（第二轮追到上游）**：`proven-static` 调用链/字段，`inferred` 仅用于模块命名。
  - `0x7e2341c7` 只有两个直接调用点 `0x7e22fa62`/`0x7e22fa6e`（薄包装 `0x7e22fa5f` 传 `d0=0`、`0x7e22fa6a` 传 `d0=1`）；两个包装只有调用点 `0x7e22474d`/`0x7e22476e`，即函数 `0x7e224740`/`0x7e224761` 内。这两个函数只有 3 个上游调用点：`0x7e3adb43`（MOVC 的 `calcSub`，走 `0x7e224761`）、`0x7e3adb67`（MOVC 的 `calcMain`，走 `0x7e224740`）与 `0x7e3f21cf`（静止 REC 路径函数 `0x7e3f1fef`，走 `0x7e224740`）。
  - 目的结构由工厂 `0x7e21afa8` 分配（仍在 `0x7e3f1ff8` 与 `0x7e3ad777` 被调用）：它分配对象 `A`，令 `A[0]=A+52=S`（`0x7e21afb8`），并由 `0x7e21af8d` 初始化 `S[0]=S+160`、`S[4]=S+672`、`S[8]=S+1184`、`S[12]=S+4212`。`0x7e2341c7` 内 `a2=a1=S`（`0x7e2341df`），先写标量 `(S)`（`0x7e2342b9`），再将 512 B 从 ROM 表复制到 `*(S+4)=S+672=A+724`（`0x7e234303..0x7e23430f`）。即**真实目的地址是对象 A 的 `+724` 字段缓冲（512 B）**。
  - 静止 REC 路径（`0x7e3f1fef`）：`A` 在 `0x7e3f1ff8` 分配，构建后经 `0x7e224740` 写 `A+724`，成功时由 `0x7e224756` 的 `0x7e219971` 接收（`a0=A, a1=B`），失败时函数在 `0x7e3f21ea` 调 `0x7e21b009` 释放 `A`；`B` 由外层调用函数在 `0x7e3f1f1c`/`0x7e3f1f38` 用 `0x7e21afc8` 分配并存到全局 `0x602ae44c` 或 `0x602ae450`，由 `0x7e3f1fa7`/`0x7e3f1fd5` 释放。`A` 成功后的所有权转移为 `inferred`（仅见失败路径释放与下游提交点），`A` 的分配地址/生命周期为 `proven-static`。
  - MOVC 路径：`0x7e3ad6f0` 初始化时在 `0x7e3ad777..0x7e3ad7a5` 分配四个对象（`0x7e21afa8`、`0x7e21afc8`、两次 `0x7e21afe9`），分别存于全局 `0x602adfa8`、`0x602adfac`、`0x602adfb0`、`0x602adfb4`；拆卸时在 `0x7e3ad8c8..0x7e3ad926` 用 `0x7e21b009` 释放。`calcSub`/`calcMain` 以同一 `0x602adfa8` 对象的 `A+724` 为 512 B 目的，**单缓冲、每次计算覆写**。模块日志串 `[MOVC] calcSub/calcMain/alloc err!` 在 `0x7e3adb2b`/`0x7e3adb4f`/`0x7e3ad7d3`；录像是否恒走 MOVC 标 `inferred`。
- Live View / RAW Data Edit 是否走同一复制路径：`proven-static` 的直接 MAIN 调用图与 4 字节字面量引用中，`0x7e2341c7`/`0x7e22fa5f`/`0x7e22fa6a`/`0x7e224740`/`0x7e224761` 均只有上述调用点，**没有 Live View/RAW 直接调用**；但这些路径若间接进入选择器 `0x7e23267b`，还存在另一个调用点 `0x7e232c17`（位于函数 `0x7e2329fd`，其调用点 `0x7e22f7a8`/`0x7e22f7e1`），该分支是否服务 Live View/RAW 未追通，标 `blocked`。
- 并发/冻结约束：静止路径的 512 B 复制发生在 job 构造/提交 `0x7e219971` 之前，`A+724` 属于该 job 对象，提交后不得再改；MOVC 的 `A+724` 是全局单缓冲、无 ping-pong，必须在 MOVC 计算/写入窗口外冻结更新；热换应截获选择器返回值或复制入口，使新表指针只在 job 起始/模块空闲后生效。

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
- **初始化到 RAM 共享副本（第二轮补全构造链）**：`0x7e220ae9` 依次从 `0x7e456e80` 起复制 7×9 个 `u16`（偏移 0..125）到 `a0` 对应位置，并在 `a0+126` 写 `u16 0`；调用点 `0x7e22025b` 传 `a0 = 对象 + 768`；构造器 `0x7e220237` 分步初始化该对象（`0x7e220237..0x7e22027e`）。`proven-static`（指令/字面量）；复制结果与 ROM 126 B 一致、第 7 项（entry 6 offset 108..125）就是 SECOND Pop Art II 槽，已由 `tests/native_picture_matrix_probe.c` + `tools/verify_picture_matrix.py` 验证。`proven-model`（既有仓库证据，本轮未复跑）。
  - 构造链：外层初始化函数 `0x7e3e7eab`（唯一调用点 `0x7e3e6deb`）接收外层对象 `a3`，在 `0x7e3e8188..0x7e3e818d` 用 `a0=外层+11412` 调 `0x7e21c235`；`0x7e21c235` 在 `0x7e21c236` 调 `0x7e21c429`；`0x7e21c429` 在 `0x7e21c43e` 用 `a0=X+40` 调 `0x7e220237`；故 7 张矩阵副本位于**外层对象 + 11412 + 40 + 768 = 外层对象 + 12220（0x2fbc）**。外层对象由调用者 `0x7e3e6deb` 传入，静态中未固定其运行期绝对地址。`proven-static`（指令链/偏移）。
  - 意义：原厂初始化会把 7 张矩阵复制进该 RAM 参数记录；**以后只改 ROM 源 `0x7e456e80..` 不会回写已存在副本**；已验证的直接矩阵消费者 `0x7e230447` 不读它，而是直接读 ROM `0x7e456eda`/`0x7e456eec`。该副本是否被其它消费者读取仍未定位；`blocked`（最小补证：在模型/真机上于 `0x7e220ae9` 后向副本写入哨兵并记录外层对象地址，跑 still/LV/RAW/MOVC 观察输出或读取次数；V1 热换若只截获 ROM 读取点，必须保留“若存在读者则同步/禁用该路径”的 fail-safe）。
- **直接照片/处理路径矩阵消费者** `0x7e230447`：`proven-static` + `proven-model`（既有探针）。
  - 从 job 对象 `a0+96` 取工作记录 `a3`；`a3+87` 为处理模式字节；`a3+20` 为 flags（位 16/17 覆盖模式为 3）；`a3+24..` 为 18 B 基准矩阵；`a0+194` 为另一特征字节。
  - 模式选择（`0x7e2304e9..0x7e23050f`）：70/79 → ROM FIRST `0x7e456eda`；102/103 → ROM SECOND `0x7e456eec`；其它模式 → 直接进入规范化。若 flags 置位 65536/131072，则 `d0=3` 跳过模式选择。
  - 复合：`0x7e2300a7` 将基准矩阵与选中的 ROM 矩阵按 Q8 乘 256 复合；随后 `0x7e230306` 归一化 Q7（每行和 128，奇偶约束见 `tools/verify_picture_matrix.py:normalize`）并打包 20 B（9×i16 + 尾部 `u16 0`）到调用者 `a1` 缓冲（写入点 `0x7e2305b9..0x7e2305ff` 逐字写入 `(16,sp)=a1`）。
  - **全部静态调用者与输出目的（第二轮闭合）**：`0x7e230447` 只被 3 个包装调用 `0x7e22f3d8`/`0x7e22f3ff`/`0x7e22f427`；包装调用点与目的字段为：
    - `0x7e22f3d8`（调用点 `0x7e226029`，位于 `0x7e225f23`）→ 目的 = 该函数第 1 个参数 a0 `+160`；
    - `0x7e22f3ff`（`0x7e2261e0`，位于 `0x7e2260e6`）→ 目的 = 第 1 参数 a0 `+88`；
    - `0x7e22f427`（`0x7e225410`/`0x7e22543e`，位于 `0x7e2253b4`/`0x7e225424`）→ 目的 = 第 1 参数 a0 `+6908`（= a0+6624+284）。
  - `0x7e2253b4`/`0x7e225424`/`0x7e225451` 是分派表 `0x7e4775e8` 的 index 11/12/15；`0x7e225f23`/`0x7e2260e6` 的调用者为该表 index 0..33 的多个图像处理模式函数（`0x7e2246cf` 以 `*(a1+194)` 字节索引此表，共 59 项 0..58）。输出均写进**调用者自己的每 job/模式对象字段**，不是全局缓冲。`proven-static`（表/调用点/偏移）；表索引对应的具体拍摄模式/分辨率未逐一命名。
  - 热换截获点：运行时不可改 flash ROM；需在 `0x7e2304fc..0x7e23050f` 的矩阵选择分支改为读取已验证 RAM 指针，或在 `0x7e230447` 入口/包装处替换矩阵指针。写入的 20 B 输出在本 job 内被下游读取，冻结窗口为本 job 处理期间；不要改调用者对象字段。
  - 原厂模式 102/103 还会被录像选择器选中（`PICTURE_COLOR_EVIDENCE.md`）；因此若热换 SECOND 或消费者所见矩阵，ART 录像/实时路径可能同受影响；隔离尚未证。`inferred` + `blocked`（LV/RAW 的具体派发路径未追）。
- 消费者是否会读 `a3+24` 之外的共享副本 `+0x300`：已验证直接消费者读 ROM 字面量；共享副本 `外层对象+12220` 的读者仍未定位；`blocked`（最小模型/真机方法见上）。

### 3.3 RAM 副本/共享与缓存小结

| 对象 | 是否复制到 RAM | 持有者/指针 | 共享性 | 证据 |
|---|---|---|---|---|
| Portrait −1/+1/0 亮度表 | 是，`0x7e2341c7` 每调用复制 512 B 到 `*(S+4)=A+724` | `A` 由 `0x7e21afa8` 分配（`A[0]=A+52=S`，`S[4]=S+672`）；静止路径每 job 分配后提交/失败释放；MOVC 路径全局 `0x602adfa8` 单缓冲 | ROM 三表共享；RAM 副本每 job/全局单份 | `proven-static`（调用链/字段/释放）；内容一致 `proven-model`（既有）；提交后所有权转移 `inferred` |
| Pop Art II 矩阵（直接消费者） | 每个 job 复合 18 B×2 → Q7 20 B 写入调用者字段 | 3 个包装调用点写 `arg0+160`/`+88`/`+6908`；基准矩阵在 `a3+24`；ROM 槽每次读 | ROM 槽共享；无长期全局 RAM 指针 | `proven-static` + `proven-model`（既有） |
| 共享 CMIO 参数记录 | 是，init 时复制 7×18 B + 尾部 0 到 `外层对象+12220` | 构造链 `0x7e3e7eab→0x7e21c235→0x7e21c429→0x7e220237→0x7e22025b`；外层对象由 `0x7e3e6deb` 传入，绝对地址未静态固定 | 启动初始化的共享副本；已验证直接消费者不读 | `proven-static`（链/偏移）+ `proven-model`（内容既有）；读者 `blocked` |
| Live View / RAW Data Edit 的其它路径 | 直接复制器未见调用点；另存在选择器分支 `0x7e2329fd`（调用点 `0x7e22f7a8`/`0x7e22f7e1`）未归因 | — | 未证 | `proven-static`（无直接调用/无字面量引用）+ `blocked`（分支归属） |

缓存/并发提醒：本轮已定位所有静态 RAM 副本的持有者与冻结窗口：静止 REC 的 `A+724` 在提交 `0x7e219971` 前写入，提交后不得改；MOVC 的全局 `0x602adfa8` 单缓冲在每次 `calcSub/calcMain` 覆写，需在模块计算间隙外冻结；矩阵包装写入调用者对象字段（`+160/+88/+6908`），在 job 处理期间不得并行改写。所有缓存维护遵守 `docs/EP5_DMA_CACHE_CONTRACT.md` 的 cached/uncached 别名合同；本轮未做真机缓存测试。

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
| `matrix[9]`（18 B） | **可热换** | 已验证静态消费者只读 ROM 槽 `0x7e456eda`/`0x7e456eec`；热换须在 `0x7e230447` 的矩阵选择分支/包装入口截获并返回已验证 RAM 矩阵；共享副本 `外层对象+12220` 若存在读者需同步（当前 `blocked`） |
| `tone[256]`（512 B） | **可热换** | 目的地址已定位：静止路径 `A+724`（每 job），MOVC 路径 `*(0x602adfa8)` 对象 `+724`（全局单缓冲）；两种路径都需要在 `0x2341c7` 读取 ROM 表前截获表指针（选择器返回/入口），并遵守 job/模块冻结窗口 |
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
5. 已验证可选的截获缝：
   - 亮度表：选择器 `0x7e23267b` 返回的 512 B 表指针（作用于 `0x7e2341c7` 及另一调用分支 `0x7e232c17`）；对静止/MOVC 路径可直接替换为已验证 RAM 512 B 表指针。
   - 矩阵：消费者 `0x7e230447` 里的 ROM 选择分支 `0x7e2304fc`/`0x7e230507`（70/79 与 102/103）改为读取 RAM 18 B 矩阵指针；或包装入口替换；冻结窗口按 §3.1/§3.2。
   - 在 CPU 模型探针通过前不得声称已实现热换。

---

## 5. 第二轮关闭状态与残余阻塞

### 5.1 四项静态阻塞的关闭结果

| 项 | 状态 | 关键证据 |
|---|---|---|
| 1. Setup item → handler/sub-page + 可见性 | **静态链已闭环**（`proven-static`）；仅按键/绘制运行行为 `blocked` | 36 B 页条目 `0x7ed98c90`；6×24 B 组 A/B `0x7ed968f0/0x7ed96980`；f12 特殊表 `0x7ed98204` 及非零回调调用点 `0x7eabf06e..0x7eabf071`；`0x7eabcb54` 分组解析 → `0x7eabc8e2` 148 B 组件（各 Setup 屏幕记录地址见 §2.4.3）；可见性动态判定 `0x7eac1ef1..0x7eac1f34`（`0x7e66e78d→0x7e66e7f4(id)`==1 → 可选）。最小补丁点与字节见 §2.5。 |
| 2. 14 个 Setup 变体选择 | **已闭环**（`proven-static`） | 顶层 `0x7ed9a898` 只被 `0x7eac1e6d` 引用；14 个变体数组只被变体表引用；唯一消费者只在 `0x7eac1e8a` 接受首字段 0 的变体；无其他读者/写者、地址不在启动复制 RAM 块。仅 variant 0 可达。 |
| 3. 语言 bank 长度与 `@A0xx@` 边界 | **格式/边界已闭环**；append 新 ID 的运行时校验 `blocked` | 126×16 B 行描述符；行 1..34 为 2317 条语言行；行 8 英文头部 `{table=0xbff44784,end=0xbff46bb8}`、`(end-table)/4=2317`（ID 0..2316）；字符串指针表 `0x1a584..0x1c9b8`、文本区顶满；尾部 441 B 零填充；40 个空 ID（跨全部语言行共同空 ID 仅 0）；行 8 全 888 个 `@` 均为严格 `@A0HH@` 令牌。解析器 `0x7ea238e1` 无上界检查。 |
| 4. Quasi-LUT RAM 目的缓冲所有权/生命周期/并发 | **目的/持有者已闭环**（`proven-static`）；共享副本读者/LV/RAW 另一分支 `blocked` | 亮度表：`0x7e2341c7→*(S+4)=A+724`；`A` 由 `0x7e21afa8` 分配（`A[0]=A+52=S`）；静止路径每 job 分配（成功交 `0x7e219971`/失败 `0x7e21b009` 释放）；MOVC 全局 `0x602adfa8` 单缓冲（init `0x7e3ad777..` / teardown `0x7e3ad8c8..`）；Live View/RAW 无直接调用。矩阵：3 包装输出分别到调用者字段 `+160`（`0x7e226029`）/`+88`（`0x7e2261e0`）/`+6908`（`0x7e225410/43e`）；分派表 `0x7e4775e8` 由 `*(a1+194)` 索引；直接消费者只读 ROM。共享副本位于 `外层对象+12220`。 |

### 5.2 仍为 blocked（不得猜测）

1. **语言新 ID 2317 的装载校验**：append 需同步改 34 个语言行头/指针表/尾部文本并破坏 `inspect_art_slots.py` 的 2317 断言；运行时装载器是否校验长度/哈希/描述符未执行。最小真机/模型证据：在固定 MAIN+语言块模型中断言 `0x7eb2d4f2` 装载后的 bank 表、向 `0x7ea238e1` 传入 2317/越界 ID 观察读取；真机用只改行 8 的功能测试包拍照读菜单，确认标签可显示且不改写其他资源。
2. **Setup 回调/屏幕链的运行行为**：回调入参 ABI（f12 回调 `a0=obj`；屏幕记录 `+20` 回调）与按 OK 后绘制/退出/返回行为未在 MN103 模型执行。最小证据：对 `0x7eabc8e2`/`0x7eabf000` 及 `0x7eac1e39` 列表构建做有界 CPU 模型用例，验证 f12 新回调被调用一次、对象字段合法且不破坏列表。
3. **共享 CMIO 副本 `外层对象+12220` 的运行期读者与绝对地址**：直接消费者不读它；扫描固定反汇编不能排除间接访问。最小证据：模型/真机在 `0x7e220ae9` 后写哨兵并记录 `0x7e3e7eab` 传入对象地址，跑 still/LV/RAW/MOVC 对比输出或内存读；V1 若只截获 ROM 读取点需 fail-safe 禁止依赖该副本。
4. **Live View/RAW Data Edit 选择器分支归因**：`0x7e23267b` 的第二调用点 `0x7e232c17`（函数 `0x7e2329fd`，调用点 `0x7e22f7a8/0x7e22f7e1`）未归因到 LV/RAW；仅证明亮度复制器 `0x7e2341c7` 直接调用链中无它们。最小证据：在模型里追踪 `0x7e2329fd` 调用者对象/日志，或在真机切换 LV/RAW 时记录该调用是否命中。
5. **标签/帮助新记录的表指针/计数**：现有 7 条标签/帮助连续区已定位，但新增第 8 条需要定位其外层计数字段/查找路径；最小原型先复用现有 `lang_id`/替换冷门项避开此问题。
6. **按键/绘制全链与缓存真机**：本轮未执行固件/未连相机；cached/uncached 别名和帧/DMA 并发只给合同与冻结窗口，未实测。

### 5.3 下一步（只读，按序）

1. 建立 `0x7eac1e39` + `0x7eabf000` + `0x7eabc8e2` 的有界 MN103 模型用例，验证追加第 8 项（f12 回调）与替换冷门项（屏幕记录回调）均被调用且列表可见性正确。
2. 在模型里验证亮度表截获点（`0x7e23267b` 返回值替换为 RAM 512 B 表）与静止/MOVC 目的 `A+724` 的写入；验证矩阵选择分支替换为 RAM 18 B 矩阵后 Q7 20 B 输出正确。
3. 用模型/真机哨兵实验补证 `外层对象+12220` 读者与 `0x7e2329fd` 的 LV/RAW 归因；若读者存在，加初始化后同步更新钩子或禁用路径。
4. append 语言 ID 仍不进入可刷补丁；需要新标签时先只借用现有冷门 ID / 空槽并逐语言验证。
5. 上述模型用例通过前，保留本报告与静态定位，不改固件。

---

## 6. 复现入口（本轮只读）

- 镜像哈希与 MAIN 解码哈希：见 §1（`sha256sum` 结果）。
- 固定反汇编：`../ep5-w13-ui-hooks/build/full.dis`（CPU 基址 `0x7e101020`）。
- 既有模型验证入口（未在本轮重跑）：
  - `python tools/verify_picture_tone_selectors.py <candidate>` / `tests/native_picture_tone_probe.c`（亮度表选择/512 B 拷贝）
  - `python tools/verify_picture_matrix.py <candidate>` / `tests/native_picture_matrix_probe.c`（矩阵 Q8→Q7 复合、共享 CMIO 7 矩阵初始化）
  - `tools/inspect_art_slots.py`（块 01 语言行/语言表读取）

### 5.4 Ticket 06 修订补注（原生多选子页，2026-01）

审查发现的 `menu_object+88` 与绘制面阻塞已按原厂复用方案修正：

- **子页对象**：`_ep5_setup_enter`（f12 回调，`a0=menu_object`）经 `0x7eabe21a(type=4, {page=0x36,variant=0})` 创建真实原厂 `0x7ed9b000` 页面对象，再改造成 4 个选项项 `0x0fa2..0x0fa5`，写入 `menu_object+88`；外层 f12 处理器 `0x7eabeffe` 将 `menu_object+76` 深度 `1→2`。对象字段 +60 数量 4、+62 光标、+64 可见标志、+68 项 ID、+72/+74 首尾项保持原厂页面对象布局。
- **标签**：Setup 组 5 标签描述符 `0x7edb6a44` 计数 `7→12`、数组移到 cave；原 7 条保持，追加 `0x0fa1` 父项和 4 条选项标签。`LANGUAGE01` 行 8 借用空 ID 1459（`Quasi-LUT`）与 8/9/10/11（`Stock/Warm/Silver/Off`），只改指针和尾部文本，行长度/指针数不变。
- **按键生命周期**：cave 中保存 `0x7ed9b000` 虚表副本，仅替换析构槽 `+0x28` 与事件槽 `+0x44`。UP/DOWN 走原厂 `0x7eac218d/0x7eac21c6`；提交走 `0x900c`（及既有 `0x9012` 别名）：读取页面光标并提交 `ep5_setup_state.{cursor,choice,state}`，返回原厂页面对象 OK 码 2；`0x900e` 不再当作提交，保持原厂事件返回码 `3` 且不改写提交状态；BACK（`0x9014/0x9016`）直接调用原厂弹出处理器 `0x7eabef79`，经原厂析构 `0x7eac1a6a` 释放数组并深度 `2→1`。进入子页时 `open` 恒为 `1`（包括初始状态非 0 的情形）、子页 `first`（`+72`）强制为 `0`。`LEFT 0x9008` 仍走原厂菜单弹出路径。
- **无自绘面**：删除 `firmware/setup_page.c` 与其 385 B cave 代码；`owner.surface` 保持 NULL 也可完整进入、导航、提交与退出。半按/回放/关机/捕捉只清共享状态，原厂键链继续拥有页面。
- **容量（本地构建）**：Stage1 `8153/8176 B`（余 23 B）；静态 UI 区 `32532/32640 B`（余 108 B，原 11 B）；cave `528 B`（原 625 B 含代码）。OE 容器校验有效、44,826,624 B，仅改 `MAIN+LANGUAGE01`。


### 5.5 Ticket 07b 热换实现补注（2026-01）

- **CORE 所有权**：576 B `EP5QLUT1` 解析/双 CRC/UTF-8/矩阵/曲线校验、SD 空闲读取、`sequence != 0` 槽位代次栅栏、拍摄期冻结与活动表（`qlut_raw` 576 B）全部位于 `CORE.BIN`；Stage1 只保留两条薄 veneer（tone 调用点 `0x7e2342e7`、matrix 入口 `0x7e230447`）和 matrix cache 的 stock 回退拷贝。
- **挂接与冻结**：tone 选择器调用点跳入 Stage1 veneer，读 CORE 固定块 `0x7e12a00c` 发布的活动 512 B 曲线指针，0/擦除时逐字节回放原厂 `0x7e23267b` 选择器；matrix 入口跳入 Stage1 veneer 调 CORE ABI seam，原厂两个矩阵 ROM 字面量 `0x7e2304fe/0x7e230509` 被重定向到 CORE 固定块 `0x7e12a010` 的 18 B 消费者 cache；CORE 在成功加载/回退时刷新 cache，失败时恢复原厂矩阵。真实拍摄/忙时 `ep5_qlut_capture` 与 FILEFGND tick 的 busy 参数双重阻止文件 I/O 和活动表切换。
- **共享 `+0x300`（`0x7e220ae9`）哨兵**：有界模型测试执行原厂 `0x7e220ae9` 写入 `a0+0x300` 的 7×18 B+`u16 0` 共享副本，再以 `0xA5` 哨兵覆盖该副本，随后运行原厂 `0x7e230447`（QLUT 活动）验证输出只来自 CORE 矩阵 cache、哨兵未被读/写。**硬件读取边界仍为 `blocked`**：`外层对象+12220` 的运行期绝对地址与其它潜在读者没有真机/完整启动证据，本哨兵只证明已验证直接消费者不依赖该副本；V1 只截获 ROM 读取点，若未来发现其它硬件读者需在初始化后加同步/禁用钩子。
