# EP5 对标 Luminol 的基座＋插件落地蓝图

- 基线：`work/ep5-film @ 70021316a860df608ce4e19b1805e9c4a13690ee`
- 对标基准：Luminol 固定提交 `25cbc6bff03b65b2700bffbaf344a11a05db210e`；当前 `main` 仅用于观察架构演进，不作为代码来源。
- 配套契约：[EP5 Plugin Contract v1](../docs/EP5_PLUGIN_CONTRACT_V1.md)
- 本文只规划实现，不包含功能代码变更。所有未来提交必须保持 ABI v1 兼容，并在模型证据与真机证据之间明确分级。

## 1. 目标与非目标

### 1.1 目标

1. 在 E-P5 1.8 上建立可信的“Stage1 → CORE.BIN → 显式 LIST.TXT → 独立 E5P1 插件”交付链。
2. 让 LUT 直出插件在全幅 JPEG 首次编码前、缩放前处理已 claim 的 packed 4:2:2 帧，并保留 ORF。
3. 把现有 EP5 自有颗粒、halation、bloom、clarity 拆成独立 Film FX 插件，不依赖 Luminol/spktr 代码或资产。
4. 用类型化 `EP5CFG01` 配置和平台 scratch 补齐 Film 插件所需资源，同时不改变现有 E5P1 与 Photo ABI v1 结构布局。
5. 为 Studio 增加 `EP5MODS` 卡包桥接、重烘焙/插值工具、可复现证据和三级验收状态。
6. 将 4 KiB arena、全幅性能、真实帧格式、缓存和恢复风险作为发布门槛，而不是事后补测项。

### 1.2 非目标

- **P2 光谱胶片模型明确后置**：本轮不实现 81 波长、CAT16、H&D/DIR、相纸曲线 morph、CAM16 或光谱资产。
- **不复制 GPL/自定义资产**：Luminol 根许可证为 MIT，但 `spktr` 明确移植自 GPLv3 SpektraFilm，资产还有自定义许可；W3 只使用 EP5 仓库已有的轻量 `film_fx.c` 实现。
- 不复制松下地址、NV16/NV12 布局、NEON/SMP 调度或 450 ms 性能指标。
- 不在 v1 增加 FS/KV/UI/LiveView/EXIF/Heap 公共 API；这些是后续 ABI v2 服务域候选。
- 不承诺热换卡、热替换核心、实时取景、录像或任意画幅；当前仍是关机换文件、受严格条件限制的静态照片路径。
- 不把 CRC/SHA 当签名；在插件生态形成前只允许受信任本机插件。
- 不生成或发布未验收的功能固件；`CORE.BIN`、`Stage1.research.bin` 不是升级 BIN。

## 2. 现状证据与关键差距

### 2.1 已经存在的实现

| 能力 | 证据 | 结论 |
|---|---|---|
| 三层基座 | `firmware/core/stage1.c:ep5_core_file_tick`、`bootstrap.c:ep5_bootstrap_tick`、`native_runtime.c:ep5_core_start` | 生产代码已实现离线启动/加载 |
| 显式清单与独立插件 | `startup.c:parse`、`module_manager.c:ep5_module_start/stop`、`plugins/lut/plugin.c`、`plugins/mono/plugin.c` | E5P1 加载、重定位、注册、停止已有真实实现 |
| 照片生命周期 | `photo_core.c:ep5_core_photo_begin/ready`、`ep5_rec.c` | token、顺序、claim/process/submit/discard、draining 已有模型证据 |
| LUT 数值核心 | `firmware/lut.c`、`firmware/film.c` | 17³ 三线性、33³ 四面体、四种 packed 4:2:2、恒等保字节已有实现 |
| Film FX 数值核心 | `firmware/film_fx.c`、`tests/test_film_fx.py` | grain、halation、bloom、clarity、seed、取消语义已有宿主实现 |
| 构建/打包 | `tools/build_plugin.py`、`build_native_core.py`、`prepare_native_core_card.py`、`package_native_core.py` | 已有离线 SDK、卡目录和实验容器链 |
| 测试基础 | `tests/test_plugin_core.py`、`tests/test_plugin_package.py`、`tests/test_core_startup.py`、`tests/test_module_manager.py` | 64 个拍摄/装卸案例、25 个坏包案例、GNU ld 双基址 oracle 已有 |

### 2.2 与 Luminol 的关键差距

1. **真实帧合同未闭合**：E-P5 全幅 ISP 的打包顺序、量化范围、色彩矩阵、色度位置、生产者完成点、DMA/CPU 独占和缓存可见性仍无机身证据。
2. **性能未闭合**：EP5 是 MN103，不能借用 Luminol 三核 Cortex-A7 + NEON 的 24 MP 约 450 ms 记录。
3. **配置与 scratch 未插件化**：`startup.c` 只接受 `.LUT`，`native_runtime.c:bind` 只提供 LUT/simple 两种配置；Film FX 不能安全获得 42,528 B 全幅 scratch。
4. **arena 已满**：LUT 3,072 B + MONO 1,024 B = 4,096 B；LUT 与 Film 默认必须互斥。
5. **Studio 协议分裂**：Studio 主导出 `EP5LUT/INDEX.EP5 + FX.EP5`，新基座使用 `EP5MODS/LIST.TXT + EP5LUT01`，尚无桥接。
6. **证据链分散**：最新核心报告在被忽略的 `build/`，干净 clone 无法复现；测试策略报告指出缺少统一 runner、依赖锁和 CRLF 规范化。
7. **文档漂移**：`docs/STUDIO_V2_GUIDE.md` 仍写“效果指针清零、与 RC2 同风险”，与 `docs/FULL_7_FILM.md` 的黑屏事故冲突。

### 2.3 对三份报告的综合判断

- Luminol 报告建议的 ABI v2 服务域是**后续方向**，不是 W1–W4 的前置条件。当前 Photo ABI v1 的布局足够；先扩展 capability 位、配置资产和平台资源合同，避免无必要破坏兼容性。
- 架构报告的 6 个 WP 在本蓝图中合并为 4 个：验证工作分摊到 W1–W3，文档/保守路线/证据合并到 W4。
- 测试策略报告的 52 个宿主测试通过是另一 worktree 的历史证据，不替代本分支未来提交的复跑结果。

## 3. 目标架构

```mermaid
flowchart TB
  F[原厂 E-P5 1.8] --> S[Stage1 / veneers]
  S --> C[CORE.BIN]
  C --> N[native_runtime 平台适配]
  N --> T[startup 事务]
  T --> L[E5P1 loader / module_manager]
  T --> A[EP5LUT01 / EP5CFG01 资产]
  L --> P1[LUT 插件]
  L --> P2[Film FX 插件]
  L --> P3[MONO 兼容插件]
  A --> P1
  A --> P2
  N --> Q[photo_core]
  Q -->|manifest 顺序| P1
  Q -->|manifest 顺序| P2
  Q -->|manifest 顺序| P3
  Q -->|submit / discard| F
  D[Studio / rebake 工具] -->|生成 EP5MODS| T
  V[Tier 0-4 验证] --> C
  V --> P1
  V --> P2
```

### 3.1 模块职责

| 模块 | 职责 | 禁止 |
|---|---|---|
| Stage1 | 原厂旁路、核心加载、缓存/IRQ/文件 veneer | 业务算法、配置解释 |
| Core/platform | 文件、arena、资产、scratch、发布/撤销、原厂帧 claim | 松下地址、插件私有算法 |
| Startup | 清单、类型化配置、资源预留、全有或全无发布、逆序回滚 | 拍摄期间读卡、热替换 |
| Photo core | token、顺序、帧验证、独占、提交/丢弃、结束回调 | 文件 I/O、动态分配 |
| LUT 插件 | 解析平台配置、调用 LUT 内核、注册照片效果 | 接触 REC/JPEG/ROM |
| Film 插件 | 解析 `EP5CFG01`、使用平台 scratch、调用 EP5 自有 FX | spktr 代码/资产、默认开启未验证空间 FX |
| Studio/tools | `.cube` 重烘焙、预览、卡包、校验、证据 | 声称模型结果等于真机 |

## 4. 冻结决策与数字核对

### 4.1 采用保守值

| 项目 | 采用值 | 来源/说明 |
|---|---:|---|
| Stage1 | 3,604 B | `docs/NATIVE_CORE_INTEGRATION.md` |
| Core initialized / memory | 9,824 / 15,940 B | 同文档；上限 20,480 B |
| 插件 arena | 4,096 B | `native_api.h:EP5_ARENA_BASE/LIMIT` |
| LUT / MONO 预留 | 3,072 / 1,024 B | `native_runtime.c:reserve` |
| 17³ LUT 文件 | 29,502 B | 24 B 头 + 29,478 B 表 |
| 33³ LUT 文件 | 215,646 B | 24 B 头 + 215,622 B 表 |
| 全幅 packed 4:2:2 帧 | 31,850,496 B | 4608×3456×2 |
| Grain scratch | 0 B | `film_fx.c:ep5_film_fx_scratch_bytes` |
| Clarity scratch | 1,056 B | 全宽约 96 列 |
| Halation/Bloom scratch | 41,472 B | 9×4608 |
| 全部空间 FX scratch | 42,528 B | 41,472 + 1,056 |
| 17³ 性能外推 | 738.65 指令/像素；约 117.6 亿/帧 | 59,092 指令 / 80 像素夹具线性外推，仅示风险 |
| 现有插件模型案例 | 64 + 25 | `tests/test_plugin_core.py` |
| 测试报告宿主回归 | 52 通过 | `ep5-test-strategy.md`，仅历史报告 |

### 4.2 矛盾与裁决

| 矛盾 | 裁决 |
|---|---|
| Luminol 报告建议 ABI v2；架构报告认为 v1 足够 | W1–W4 保持 ABI v1 布局兼容，只新增 capability 位、错误码和新配置类型；服务域留到 v2 |
| 架构报告列 6 个 WP；本任务要求 4 个 | 验证并入 W1–W3；文档、证据、保守原厂路线并入 W4 |
| Luminol 17³/33³ Direct-YCbCr 容器为 22,660/146,756 B；EP5 RGB16 表为 29,478/215,622 B | 数字对应不同编码，不矛盾；EP5 保守预算采用 RGB16 文件 29,502/215,646 B（含 24 B 头） |
| 架构报告建议 20 B `EP5CFG01` 头；本契约需要 reserved 和双层校验 | 采用 36 B 头（32 B 头字段 + 4 B header CRC），另加 32 B Film payload；以本契约为准 |
| Luminol 17³ 为四面体；EP5 17³ 为三线性 | W2 先冻结独立 oracle 和重烘焙工具；是否切换 17³ 内核必须由版本化资产和黄金测试决定，未验证前不默认切换 |
| `docs/SD_LOOK_FORMAT.md` 只写 17³；代码支持 33³ | 以代码和保守内存表为准：33³ 已支持，但默认互斥/性能门槛更严格 |
| Studio 指南写“清零效果指针”；事故文档证明会黑屏 | W4 必须修正文档；任何实现不得清零原厂效果指针 |
| 测试报告 52 项通过；本 child worktree 缺工具链/固件 | 只作为历史证据引用；每个 WP 必须重新记录实际命令、退出码和 skip 原因 |

## 5. 分阶段实施工作包

每个子步骤都是一个可独立提交、独立审查的提交。W1 是唯一能修改公共 ABI/核心合同的 owner；W2/W3 只能消费冻结后的头文件。

### W1：基座 ABI、配置、scratch 与帧合同

**目标**：让平台能安全绑定 `EP5CFG01`、提供模块生命周期 scratch，并把帧契约变成可测试断言；保持 ABI v1 兼容。

#### W1.1 能力位、错误码与 ABI 静态断言

- 允许修改：`firmware/core/plugin_api.h`、新增 `tests/test_plugin_contract.py`、新增 `tests/fixtures/plugin_abi_target.c`。
- 只读：`docs/EP5_PLUGIN_CONTRACT_V1.md`、`firmware/core/plugin_loader.*`、`tools/build_plugin.py`。
- 交付：新增 capability 位和错误枚举；公开结构 `sizeof/offsetof`、指针宽度、枚举值静态断言；未知请求 flag/format/配置 kind 拒绝测试。
- 验证：
  ```sh
  python -m unittest tests.test_plugin_contract -v
  wsl --exec python3 -m unittest tests.test_plugin_package tests.test_plugin_core -v
  ```
- 退出：旧 LUT/MONO 插件仍可按 ABI 1 加载；新能力位不改变旧结构大小/偏移；未知请求 flag/format/配置 kind fail closed。
- 回滚：revert 本提交；新增枚举是追加值，旧插件不受影响。

#### W1.2 `EP5CFG01` 与平台 scratch

- 允许修改：新增 `firmware/core/plugin_config.h`；`firmware/core/startup.h`、`startup.c`、`native_runtime.c`；`tools/build_native_core.py`；`tests/fixtures/core_startup_host.c`、`tests/test_core_startup.py`、新增 `tests/test_plugin_config.py`。
- 只读：`firmware/core/plugin_api.h`、`docs/EP5_PLUGIN_CONTRACT_V1.md`。
- 交付：36 B `EP5CFG01` 头、32 B Film payload、scratch 预留/清零/交集检查/逆序释放；`.CFG` 容量类；LUT+Film 默认互斥。
- 验证：
  ```sh
  python -m unittest tests.test_plugin_config tests.test_native_core_card -v
  wsl --exec python3 -m unittest tests.test_core_startup tests.test_module_manager -v
  ```
- 退出：合法 CFG 绑定；坏 magic/version/length/reserved/CRC/kind 拒绝；scratch 分配失败回滚；停止失败不释放；LUT+Film 返回空间不足；MONO+单一资产插件可加载。
- 回滚：revert 后 `.CFG` 被拒绝，旧 `.LUT`/MONO 路径保持原行为。

#### W1.3 帧合同与资源所有权断言

- 允许修改：`firmware/film.h`、`firmware/core/photo_core.h`、`photo_core.c`；新增 `tests/test_photo_core_contract.py`。
- 只读：`firmware/core/plugin_api.h`、`firmware/core/plugin_config.h`。
- 交付：格式、范围、stride、capacity、有效矩形、独占写入、scratch/帧交集、submit 失败所有权、discard 后不得编码的测试与实现。
- 验证：
  ```sh
  python -m unittest tests.test_photo_core_contract tests.test_film -v
  wsl --exec python3 -m unittest tests.test_plugin_core -v
  ```
- 退出：错误几何/stride/capacity/编码/交集全部 fail closed；submit 失败时 discard 计数正确；旧 64+25 案例不回归。
- 回滚：revert 验证改动；不得通过放宽断言恢复旧行为。

### W2：LUT 直出插件与重烘焙/插值工具

**目标**：把桌面 `.cube` 到运行时 17³/33³ 的路径变成可复现、可审计的独立工具，并让 LUT 插件显式查询 v1 能力。

#### W2.1 重烘焙与独立数值 oracle

- 允许修改：新增 `tools/rebake_lut.py`、`tools/compile_lut.py`；`firmware/lut.c`、`lut.h`、`firmware/film.c`；新增 `tests/test_lut_rebake.py`；可扩展 `tests/test_lut.py`、`tests/test_mn103_lut.py`。
- 只读：`ep5studio/cube.py` 的解析合同、`docs/EP5_PLUGIN_CONTRACT_V1.md`、`firmware/film.h`。
- 交付：2–65³ 输入、17³/33³ 输出、颜色合同记录、源/目标哈希、重采样误差报告、独立整数/浮点参考；17³ 是否切换四面体由黄金测试决定。
- 验证：
  ```sh
  python -m unittest tests.test_lut_rebake tests.test_lut -v
  python tools/check_mn103_lut.py --out build/parity-w2/lut-mn103.json
  python tools/check_mn103_lut.py --film --out build/parity-w2/film-mn103.json
  ```
- 退出：恒等/关闭逐字节不变；换轴、跨通道、端点、量化、四种排列、奇 stride、全幅保护区通过；MN103 与独立参考误差在冻结阈值内。
- 回滚：保留旧 `compile_lut.py` 和旧插件；新工具输出不进入默认卡包。

#### W2.2 LUT 插件能力协商与兼容回归

- 允许修改：`plugins/lut/**`、新增 `tests/test_lut_plugin_contract.py`。
- 只读：`firmware/core/**`、`tools/build_plugin.py`、`docs/EP5_PLUGIN_CONTRACT_V1.md`。
- 交付：显式检查 `EP5_CORE_PHOTO | EP5_CAP_FRAME_CONTRACT_V1`；只有迁移到新配置时才要求 `EP5_CAP_CONFIG_CFG01`；拒绝未知 profile/ISA/config；保持旧 `EP5LUT01` 配置可用。
- 验证：
  ```sh
  python tools/verify_plugin_core.py --out build/parity-w2/plugin-core
  wsl --exec python3 -m unittest tests.test_plugin_package tests.test_lut_plugin_contract -v
  ```
- 退出：64+25 案例通过；两个基址重载正常；LUT/MONO 顺序差异可预测；无新外部符号。
- 回滚：revert 插件提交，继续使用基线 LUT 插件。

### W3：Film FX 独立插件

**目标**：使用 EP5 自有 `film_fx.c`，通过 `EP5CFG01` 和平台 scratch 独立加载；不包含 spktr 代码、资产或光谱模型。

#### W3.1 Grain-only 最小插件

- 允许修改：新增 `plugins/film/**`；`firmware/film_fx.c`、`film_fx.h`；新增 `tests/test_film_plugin.py`。
- 只读：`firmware/core/**`、`docs/EP5_PLUGIN_CONTRACT_V1.md`。
- 交付：独立 E5P1、`begin/process/end/start/stop`、token 派生 seed、grain-only scratch=0、全关闭旁路、固定 seed 复现。
- 验证：
  ```sh
  PYTHONPATH=tests python -m unittest tests.test_film_fx tests.test_film_plugin -v
  python tools/verify_plugin_core.py --out build/parity-w3/grain-plugin-core
  ```
- 退出：同 seed 逐字节一致；不同 seed 只改变亮度；色度/行填充不变；独立加载、停止、重载通过。
- 回滚：从 LIST 移除 Film，保留 LUT/MONO/原厂路径。

#### W3.2 空间 FX 与 scratch 失败路径

- 允许修改：`plugins/film/**`、`firmware/film_fx.c`、`film_fx.h`、`tests/test_film_plugin.py`、`tests/test_film_fx.py`。
- 只读：`firmware/core/**`、`docs/EP5_PLUGIN_CONTRACT_V1.md`。
- 交付：halation/bloom/clarity、42,528 B 全幅 scratch 合同、写入前容量检查、部分写入失败丢弃、默认关闭空间 FX。
- 验证：
  ```sh
  PYTHONPATH=tests python -m unittest tests.test_film_fx tests.test_film_plugin -v
  python tools/verify_plugin_core.py --out build/parity-w3/spatial-plugin-core
  ```
- 退出：scratch 少一字节/重叠/分配失败均在写入前失败；取消后不编码；全幅主机参考通过；MN103 指令数和栈高水位有记录。
- 回滚：默认 CFG 保持空间 FX=0；必要时 revert W3.2，仅保留 grain-only。

### W4：Studio、卡包、证据与文档

**目标**：把 W2/W3 产物接入 `EP5MODS`，修正协议分裂和危险文档，形成可审计证据包。

#### W4.1 Studio → EP5MODS 桥接

- 允许修改：新增 `ep5studio/native_card.py`、`tools/build_native_card.py`；`ep5studio/cube.py`、`preview.py`、`project.py`、`library.py`、`app_v2.py`；`tools/prepare_native_core_card.py`；新增 `tests/test_native_card_bridge.py`，扩展 `tests/test_native_core_card.py`、Studio 测试。
- 只读：`firmware/core/**`、`plugins/**`、`docs/EP5_PLUGIN_CONTRACT_V1.md`、本计划。
- 交付：从 `.cube`/项目生成 `CORE.BIN/LIST.TXT/EP5LUT01/EP5CFG01`；33³ 预览；LUT/Film 默认互斥；CRLF 清单；原子目录发布；SHA-256 读回。
- 验证：
  ```sh
  python -m unittest tests.test_native_card_bridge tests.test_native_core_card tests.test_studio_cube tests.test_studio_preview -v
  python tools/build_native_card.py --help
  ```
- 退出：合法卡包可被 `verify_native_card.py` 接受；LUT+Film 被拒绝；坏文件不发布；中文路径和 CRLF 稳定。
- 回滚：不发布新目录，保留旧卡包；桥接工具可独立移除。

#### W4.2 证据、文档与打包收口

- 允许修改：`tools/package_native_core.py`、`tools/verify_native_card.py`；新增 `tools/run_plugin_tests.py`、`.github/workflows/ep5-plugin-parity.yml`；新增 `docs/verification/` 证据模板；更新 `docs/LUMINOL_PARITY.md`、`CORE_PLUGIN_ARCHITECTURE.md`、`NATIVE_CORE_INTEGRATION.md`、`SD_LOOK_FORMAT.md`、`EP5_FILM_FX.md`、`STUDIO_V2_GUIDE.md`；新增 `.gitattributes`（仅集成 owner 合并）。
- 只读：`docs/EP5_PLUGIN_CONTRACT_V1.md`、本计划、`firmware/core/**`、`plugins/**`。
- 交付：模型证据清单、来源哈希、skip 原因、性能/内存表、文档纠偏、统一测试 runner/CI、实验包与恢复包边界。
- 验证：
  ```sh
  python tools/verify_native_card.py --help
  wsl --exec python3 -m unittest tests.test_native_core tests.test_native_core_card tests.test_plugin_core tests.test_film_plugin -v
  python tools/package_native_core.py --help
  python tools/run_plugin_tests.py --tier 0-1
  ```
- 退出：所有报告可追溯到提交/源码哈希；`model-verified` 不冒充 `camera-verified`；危险旧描述已修正；无未解释 skip。
- 回滚：revert 文档/打包提交；不删除模型证据和实机记录。

## 6. 依赖 DAG、并行与文件所有权

```mermaid
flowchart LR
  W1[W1 基座合同] --> W2[W2 LUT 插件/工具]
  W1 --> W3[W3 Film 插件]
  W2 --> W4[W4 Studio/卡包/证据]
  W3 --> W4
```

- W1.1 必须先合并并冻结公共头。
- W1.2 与 W1.3 可在不同提交串行完成；W2/W3 可基于 W1.1 的头并行开发，但合并前必须等待 W1.2/W1.3。
- W2 与 W3 默认互斥，可并行实现和测试。
- W4 的桥接可基于 W2/W3 的稳定插件文件名/配置并行开发，最终集成等待两者完成。
- 单文件单 owner：公共核心文件只由 W1/集成 owner 修改；`ep5studio/` 只由 W4 修改；`plugins/lut/` 只由 W2；`plugins/film/` 只由 W3。

### 6.1 集成 owner 单点文件

以下文件不允许 W2/W3/W4 并行修改：

- `firmware/core/plugin_api.h`
- `firmware/core/plugin_config.h`
- `firmware/core/startup.h`
- `firmware/core/startup.c`
- `firmware/core/native_runtime.c`
- `firmware/core/photo_core.h`
- `firmware/core/photo_core.c`
- `firmware/film.h`
- `tools/build_native_core.py`
- `docs/EP5_PLUGIN_CONTRACT_V1.md`
- `plans/ep5-luminol-plugin-parity.md`
- `.gitattributes`（W4 提出，集成 owner 合并）

### 6.2 冲突解决顺序

1. 先合并契约/计划和 W1.1 公共头；任何结构体布局争议由集成 owner 裁决。
2. 再合并 W1.2/W1.3；W2/W3  rebase 到新核心，不允许各自修改核心头“临时适配”。
3. W2/W3 独立合并；若同时需要改 `firmware/film.c` 或 `film_fx.c`，按所有者边界拆分提交，不交叉修改。
4. W4 最后合并；卡包/Studio 不得绕过契约直接写死插件私有结构。
5. 文档冲突以契约和代码证据为准；安全事故文档优先于旧使用指南。

## 7. 三级验收边界

| 状态 | 必须满足 | 可以声称 | 禁止声称 |
|---|---|---|---|
| `model-verified` | Tier 0–3 宿主/MN103/原厂片段模型通过；来源哈希完整；无未解释 skip | 算法、状态机、ABI、重定位、声明合同下正确 | 真机可执行、缓存正确、实际颜色正确、耗时达标 |
| `hardware-functional-candidate` | 固定 MAIN、8 补丁白名单、其它块隔离、容器回读、独立恢复包、模型门槛通过；仍 `physical_camera_test=false` | 可提交受控真机试验的功能候选 | 已验收、可日用、零风险 |
| `camera-verified` | E-P5 冷启动、缓存/ISP、JPEG/ORF、性能、连拍、退出、恢复、独立见证全部通过 | 指定基线/模式/版本已验证 | 其它画幅、热换卡、LiveView、录像自动继承 |

实机最低矩阵：至少 3 次冷启动；开/关各 10 张交错单拍；纯 JPEG 与 RAW+JPEG；同源 ORF 重显影；缺卡/坏核心/坏插件；连续两拍；正常关机；官方恢复。未完成前保持 `installable=false`、`camera_ready=false`。

## 8. 全局回滚与安全策略

- 每个 W 子步骤独立提交；失败时优先 revert 该提交，不用 `reset --hard` 或覆盖式 checkout。
- W1 失败：拒绝 `.CFG`，保留旧 `.LUT`/MONO/原厂路径。
- W2 失败：不把新 LUT 产物放入默认卡包；保留旧编译器和旧插件。
- W3 失败：从 LIST 移除 Film；空间 FX 默认关闭；必要时只保留 grain-only。
- W4 失败：不发布新 `EP5MODS` 目录；保留旧卡包和旧文档快照。
- 任何候选不得清零原厂效果指针；`docs/FULL_7_FILM.md` 已记录该类改动导致 ART 黑屏、无法拍照/关机。
- 永久 draining 没有已证明的强制取消方法；真机测试必须设置外部停止条件和独立恢复包。

## 9. 发布前未决问题

1. E-P5 全幅帧的真实 packed 顺序、范围、矩阵、色度位置和 stride。
2. 候选区 `0x7e128010..0x7e130000` 的真实可执行驻留、I/D-cache 和 DMA 可见性。
3. 17³/33³ 在 MN103 上的全幅墙钟、连拍间隔、看门狗和栈高水位。
4. 真实 FILEFGND 响应、SD 拔出/休眠/关机通知和旧句柄失效。
5. 是否保持“仅可信本地插件”，还是引入签名清单；在生态形成前默认前者。
6. 后续 ABI v2 是否引入 FS/KV/UI/LiveView/EXIF/Seed 服务域；本轮不实现。

## 10. 输入报告

- `C:\Users\21745\.orca\bots\bot\reports\ep5-luminol-analysis.md`
- `C:\Users\21745\.orca\bots\bot\reports\ep5-architecture-analysis.md`
- `C:\Users\21745\.orca\bots\bot\reports\ep5-test-strategy.md`
