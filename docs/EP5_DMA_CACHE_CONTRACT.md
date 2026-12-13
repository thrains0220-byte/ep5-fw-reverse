# E-P5 DMA/cache 合同与缓冲状态机（W5 H4）

2026-12-13。适用分支 `thrains0220-byte/ep5-w5-hardening`，插件契约 `EP5_PLUGIN_CONTRACT_V1`（本文件是其第 8.5 节的展开，**不改任何冻结布局或枚举值**）。

**证据级别固定为 `model-verified`。** 缓存维护在模型里是宿主回调，只能证明“请求的顺序与粒度”，不证明机身缓存行为。

## 1. 归属

| 角色 | 可以做 | 不可以做 |
|---|---|---|
| 基座（`native_runtime.c` + `dma_guard.c`） | claim/submit 之间的 clean、invalidate、barrier；判断对齐与交集 | —— |
| 插件 | 只读写 `struct ep5_image` 的有效矩形 | 任何 cache 指令、MMIO、寄存器、帧所有权处置 |

插件 ABI 没有任何 cache/MMIO 入口：`struct ep5_core_api` 只有 `bytes/abi/profile/capabilities` + `photo_register/photo_unregister`。`tests/fixtures/dma_guard_host.c` 用编译期断言固定这一点（`EP5_CORE_ABI==1`、`offsetof(ep5_core_api, photo_register)==16`），所以“插件不能直接操作 cache”不是靠约定，而是接口上不存在该能力。

## 2. 缓冲状态机

```text
FREE -> DMA_WRITE -> READY -> CPU_READ -> FREE
```

| 迁移 | 入口 | 前置条件（不满足即拒绝，缓冲保持/回到 FREE） |
|---|---|---|
| `FREE -> DMA_WRITE` | `ep5_buf_dma_begin()` | 缓冲当前 `FREE`；几何/容量/对齐/缓存行全部合法 |
| `DMA_WRITE -> READY` | `ep5_buf_dma_done()` | 生产者完成；执行 `barrier -> invalidate -> barrier` |
| `READY -> CPU_READ` | `ep5_buf_cpu_begin()` | 必须已完成 invalidate（`maintained==1`） |
| `CPU_READ -> FREE` | `ep5_buf_cpu_done(dirty)` | CPU 写过则先 `clean`，然后 `barrier`，再清空守卫 |

- 任何非法迁移返回 0，且不会产生像素写入：`photo_core` 在 `claim` 失败时直接 `finish(FAILED)`，插件链不会运行。
- **拒绝后的落点是“该次拍摄失败”，不是静默回原厂提交**：`ep5_core_photo_ready()` 非 OK/STYLED 时，`ep5_rec.c` 置 `bridge->status = EP5_REC_IO_ERROR (0x9a06)`、`phase = EP5_REC_FAILED`，`native_runtime.before_jpeg()` 把 `0x9a06` 返回给原厂 ART 调用者。因此真机帧若长期不满足第 4 节的对齐条件，表现为**每次拍摄都报 ART I/O 错误**，而不是“少一层调色”。（架构上这是可接受选择：回复已被消费后再想回 passthrough 会挂住原厂等待；但后果必须在部署前确认。）
- 第二次 `dma_begin`（同一缓冲已被生产者占用）会被拒绝并清空守卫，帧被丢弃而不是共享。

## 3. 缓存维护顺序

```text
claim:   [barrier] -> invalidate(frame) -> [barrier] -> CPU 读
submit:  if CPU wrote: [clean(frame)] -> [barrier] -> 交还编码器
```

- **先 fence 再 invalidate**：避免把仍在 DMA 中的行读成“已完成”。
- **invalidate 覆盖整块分配**（`capacity`），不按有效矩形裁剪：只无效有效矩形会留下同行脏尾。
- `dma_guard.c` 不直接调用平台：顺序由 `struct ep5_cache_ops{invalidate, clean, barrier}` 表达，模型里的实现把三者都映射到原厂 `0x7e14b661` 刷新序列（`cache_refresh`/`cache_barrier`）。
- 模型在每个 step 的回调里断言“invalidate 之前必须已有 barrier”，因此顺序错误会让测试失败而不是静默通过。

## 4. 对齐与 no-partial-line-sharing

`ep5_buf_dma_begin()` 的全部条件（任一不满足即 fail closed）：

```text
line 为 2 的幂且 >= 4（默认 EP5_CACHE_LINE_DEFAULT = 32）
(data | capacity | stride) & (line-1) == 0     ← 起点、行距、整个分配都是整缓存行
stride >= width*2, width>0 且为偶数, height>0
span = (height-1)*stride + width*2 无溢出且 <= capacity
ops->invalidate / clean / barrier 全部非空
```

理由：基座按**整行** clean/invalidate。若起点、行距或分配末尾落在行中间，该行会同时包含本帧与外来对象（另一个缓冲、配置、栈），清理或无效化就会破坏别人。因此：

- 起点不对齐 → 拒绝（不猜“从下一个行边界开始处理”）；
- 行距不是整行 → 拒绝（一行跨两行像素）；
- `capacity` 不是整行倍数 → 拒绝（末尾行被共享）；
- `span > capacity`、`stride < width*2`、奇数宽度、乘法溢出 → 拒绝。

真实候选帧（模型）：`data=0x12000000`、`stride=9216`、`capacity=4608*3456*2=31,858,688`，三者都是 32 的整数倍，因此通过；若机身给出的帧起点不是整行对齐，拍照会 fail closed（见第 7 节）。

## 5. 有效矩形访问

`ep5_buf_cpu_range(guard, address, bytes)` 只允许：

1. 状态为 `CPU_READ`（读 DMA 未完成的帧直接失败）；
2. `address` 与 `bytes` 都是 2 B 对齐（packed 4:2:2 采样对）；
3. 区间完全落在同一行的有效矩形内（行尾 padding 与有效矩形之外一律拒绝）。

`ep5_buf_overlaps(guard, address, bytes)` 用 `span`（有效矩形跨度）判断 scratch 与帧的交集，取代原先只比对 `span` 的内联循环。

## 6. 负控制（可复现）

宿主（tier1 `tests.test_dma_guard`，10 项）：

| 用例 | 断言 |
|---|---|
| `legal_cycle` | 迁移顺序 + 维护序列 `b i b` 与 `c b` |
| `clean_only_when_dirty` | `dirty=0` 时不做 clean（`b i b b`） |
| `read_before_dma_complete` | DMA 未完成时 `cpu_begin`/`cpu_range` 均为 0，且未发生任何维护 |
| `double_dma_begin` | 第二次 claim 被拒并丢弃帧 |
| `unaligned_frame` | 起点 +2、行距 +8、容量 +8、非 2 的幂行宽全部拒绝 |
| `unaligned_access` | 偏移 1、长度 15、跨行、越界读全部拒绝 |
| `bad_geometry` | 奇数宽度、`stride < width*2`、`span > capacity`、溢出、空 ops 全部拒绝 |
| `frame_scratch_overlap` | 帧内区间命中、帧外区间不命中 |
| `maintenance_order` | 完成前没有任何 invalidate/clean |
| `abi_has_no_cache_op` | 冻结 ABI 尺寸/偏移断言（插件拿不到 cache/MMIO） |

MN103 目标模型（tier2 `w5-boot-guard-target-18` 场景 6/7，真实 MN103 机器码）：状态迁移 10 个返回值、维护序列 `bibcb`、行尾 padding 拒绝、越界拒绝、四组几何拒绝。

## 7. 尺寸、内存与性能影响

| 项 | W5 前 | W5 后 |
|---|---:|---:|
| `CORE.BIN` initialized | 12,288 B | **13,532 B** |
| `CORE.BIN` memory（上限 20,480） | 19,076 B（余 1,404） | **20,404 B（余 76）** |
| `CORE.BIN` package | 12,352 B | **13,596 B** |
| `Stage1.research.bin` initialized / memory | 3,468 / 3,604 B | **3,944 / 4,124 B** |
| 插件 arena | 3,072 / 1,024 / 4,096 B | **不变** |

- 每次拍摄的 `data_sync`（原厂刷新）从 2 次增加到 6 次（claim 3 + submit 2 + 发送前 1），模型场景 3–6 实测 `data_sync_calls=7`（含一次注册期调用）。这是“先正确后优化”，H7 才做预算。
- 失败代价（必须与上面的 `data_sync` 成本一起读）：守卫拒绝 **不等于** 回原厂提交，而是该次拍摄以 `0x9a06` 结束。真机若帧不整行对齐，就是“每次拍摄都失败”，比性能开销严重得多。
- `CORE.BIN` 余量从 1,404 B 降到 **76 B**，W6 接线后为 **72 B**（13,536 / 20,408 B）：任何后续核心增长都必须先重新评估分区，不能直接塞进去。
- W6 只改 Stage1（生产启动探针与上电/复位来源读取），`CORE.BIN` 因此只增加 4 字节（`ep5_boot_policy_begin` 的入口判定）；arena 4096/3072/1024 与 ABI v1 未变。
- 插件、色表、`LIST.TXT` 的字节与哈希与 W4 逐字节相同（见 W5 报告第 5 节）。

## 8. 未证明 / blocked

1. **真实缓存行大小与物理行为**：模型用 32 B；E-P5 的实际行大小、写回策略、多总线一致性未证实。
2. **原厂刷新序列是否等价于独立 invalidate**：`ep5_boot_api` 只有一个 `data_sync`，因此 clean 与 invalidate 都映射到同一原厂序列；是否需要更细的原语未证明。
3. **真实帧指针/行距/分配大小是否整行对齐**：若机身给出的缓冲不满足第 4 节条件，拍照路径会 fail closed（这是设计要求，但会表现为拍摄失败），必须先真机确认再部署。
4. **DMA 完成与 CPU 可见性的实际时序**：模型只执行原厂调用序列和地址读回。
5. **栈/回写成本**：指令数不等于墙钟耗时。
