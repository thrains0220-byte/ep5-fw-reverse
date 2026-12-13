# EP5 Plugin Contract v1

- 适用基线：`work/ep5-film @ 70021316a860df608ce4e19b1805e9c4a13690ee`
- 合同版本：`EP5_PLUGIN_CONTRACT_V1 / 2026-12-13`
- 配套计划：[EP5 Luminol Plugin Parity](../plans/ep5-luminol-plugin-parity.md)
- 本文件是 W1–W4 的只读接口合同。实现不得擅自改变结构体布局、枚举值或二进制格式；需要变更时由集成 owner 升版本并出具迁移说明。

## 1. 范围与术语

本文约束：

- E5P1 插件容器与现有 Photo ABI v1 的兼容扩展；
- 新增 `EP5CFG01` 类型化配置；
- 平台 scratch 的所有权和生命周期；
- packed 4:2:2 帧合同；
- LUT、Film FX、MONO 的加载/互斥/顺序规则；
- 能力查询、错误码、禁止事项和四个实现工作包的文件所有权。

**P2 光谱胶片明确后置**：本契约不引入 81 波长、CAT16、H&D/DIR、相纸曲线或 spktr/SpektraFilm 代码与资产；Luminol 根 MIT 不覆盖其 GPLv3 上游或自定义资产许可。发布状态严格分为 `model-verified`、`hardware-functional-candidate`、`camera-verified`，不得跨级声称。

“MUST / MUST NOT”为强制条款；“SHOULD”为强烈建议。“模型验证”只证明声明合同下的软件行为，不证明 E-P5 真机缓存、ISP、DMA 或墙钟性能。

## 2. ABI v1 兼容策略

### 2.1 保持不变的布局

以下现有定义保持名字、数值、大小、偏移和调用约定不变：

- `EP5_CORE_ABI = 1`；
- `EP5_PROFILE_E108_18 = 0x45108180`；
- `EP5_CORE_PHOTO = 1`；
- `EP5_PHOTO_PACKED422 = 1`；
- `EP5_EFFECT_READ_ONLY = 1`；
- `struct ep5_photo_pass`；
- `struct ep5_photo_effect`；
- `struct ep5_core_api`；
- `struct ep5_plugin_env`；
- `ep5_plugin_start_fn` / `ep5_plugin_stop_fn`；
- E5P1 64 字节头、ISA 89、三 CRC 和重定位规则。

### 2.2 允许的追加扩展

- 在 `enum ep5_core_result` 末尾追加错误码，不改已有数值。
- 在 `ep5_core_api.capabilities` 的低位追加能力位；旧插件只检查 `EP5_CORE_PHOTO`，继续工作。
- 新增独立配置结构和 `EP5CFG01` 资产，不改变 `ep5_photo_pass`。
- 新增 `ep5_plugin_runtime_config` 只用于新配置 kind；旧 LUT 配置指针形状不变。

### 2.3 能力位

| 常量 | 值 | 含义 |
|---|---:|---|
| `EP5_CORE_PHOTO` | `0x00000001` | 现有照片注册服务 |
| `EP5_CAP_CONFIG_CFG01` | `0x00000002` | 平台能验证并提供 `EP5CFG01` 运行时配置 |
| `EP5_CAP_PLATFORM_SCRATCH` | `0x00000004` | 平台能提供模块生命周期 scratch |
| `EP5_CAP_TOKEN_SEED` | `0x00000008` | `pass->token` 可作为每拍确定性种子 |
| `EP5_CAP_FRAME_CONTRACT_V1` | `0x00000010` | 平台按第 8 节执行帧验证/独占/提交合同 |

规则：

1. 插件 MUST 在 `start` 检查所需能力是 `api->capabilities` 的超集；缺失时返回 `EP5_CORE_UNSUPPORTED`。
2. 插件 MUST NOT 因平台提供未知高位能力而失败；前向兼容要求忽略未使用的 offered bits。
3. 平台 MUST 拒绝未知的 `formats`、`flags`、配置 `kind/version/reserved`，不得静默猜测。
4. 插件 MUST NOT 把“能力位存在”解释为真机已验收；它只表示平台实现了相应软件合同。

## 3. 错误码

| 值 | 名称 | 使用层 | 含义 |
|---:|---|---|---|
| 0 | `EP5_CORE_OK` | 全部 | 成功/未修改 |
| 1 | `EP5_CORE_STYLED` | 照片 | 已修改，允许提交 |
| 2 | `EP5_CORE_IGNORED` | 照片/REC | 过期、重复或不匹配事件 |
| -1 | `EP5_CORE_INVALID` | 全部 | 参数、格式、长度、版本或状态非法 |
| -2 | `EP5_CORE_BUSY` | 全部 | 拍摄、停止或管理操作正在占用 |
| -3 | `EP5_CORE_FAILED` | 全部 | 不可恢复的本次操作失败 |
| -4 | `EP5_CORE_DISCARDED` | 照片 | 帧已被部分写入或不可提交，必须丢弃 |
| -5 | `EP5_CORE_UNSUPPORTED` | 配置/能力 | 未知或不支持的 kind/version/capability |
| -6 | `EP5_CORE_NO_MEMORY` | 平台/配置 | arena、资产或 scratch 预留失败 |
| -7 | `EP5_CORE_CANCELLED` | 照片 | 写入前取消；若已写入必须映射为 `DISCARDED` |

映射规则：

- 坏 magic/length/reserved/CRC → `INVALID`；未知 kind/version/capability → `UNSUPPORTED`。
- scratch/arena 分配失败 → `NO_MEMORY`。
- `begin/process` 返回负数或 0/1 以外值 → 本次拍摄失败并调用已 armed 效果的 `end`。
- `process` 部分写入后失败 → `DISCARDED`，平台调用 `discard`，不得提交编码。
- `submit != 1` → 平台认为尚未交给编码器，所有权仍在基座，必须 `discard`。
- `stop` 失败 → 模块保持驻留，资源不得释放。

## 4. `EP5CFG01` 二进制配置

### 4.1 通用规则

- 字节序：little-endian。
- 校验：IEEE CRC-32，与 Python `zlib.crc32` 一致。
- 文件 MUST 精确等于 `header_bytes + payload_bytes`；禁止尾随字节。
- 所有 reserved 字段 MUST 为零；未知值拒绝。
- 文件内禁止指针、地址、可执行代码和主机路径。
- v1 最大文件大小：256 B。
- 扩展名 `.CFG` 只用于平台选择容量类；真正类型由 `kind` 决定。

### 4.2 头布局（36 B）

| 偏移 | 大小 | 字段 | 规则 |
|---:|---:|---|---|
| 0 | 8 | `magic` | ASCII `EP5CFG01` |
| 8 | 2 | `version` | 必须为 1 |
| 10 | 2 | `kind` | 1=`FILM_FX`；其它拒绝 |
| 12 | 4 | `header_bytes` | 必须为 36 |
| 16 | 4 | `payload_bytes` | kind 1 v1 必须为 32 |
| 20 | 4 | `scratch_bytes` | 平台请求 scratch；0..42,528 |
| 24 | 4 | `reserved` | 必须为 0 |
| 28 | 4 | `payload_crc32` | 覆盖 payload 全部字节 |
| 32 | 4 | `header_crc32` | 覆盖偏移 0..31 |

对应结构：

```c
struct ep5_cfg01_header {
    uint8_t magic[8];
    uint16_t version;
    uint16_t kind;
    uint32_t header_bytes;
    uint32_t payload_bytes;
    uint32_t scratch_bytes;
    uint32_t reserved;
    uint32_t payload_crc32;
    uint32_t header_crc32;
};
```

### 4.3 Film FX payload v1（32 B）

| 偏移 | 大小 | 字段 | 规则 |
|---:|---:|---|---|
| 0 | 4 | `amount_q8` | 0..256 |
| 4 | 1 | `grain` | 0..100 |
| 5 | 1 | `halation` | 0..100 |
| 6 | 1 | `bloom` | 0..100 |
| 7 | 1 | `halo_tint` | 0=warm，1=amber，2=red |
| 8 | 1 | `clarity` | 0..100 |
| 9 | 3 | `reserved0` | 全零 |
| 12 | 4 | `seed_policy` | v1 只接受 0=token-derived |
| 16 | 16 | `reserved1` | 全零 |

规则：

- `amount_q8=0` 或全部效果为 0 时，插件 MUST 在 `begin` 返回 bypass。
- `seed_policy=0` 表示每拍使用 `pass->token` 派生种子；禁止使用时间、地址、未初始化内存或全局 PRNG。
- `scratch_bytes` 必须足够容纳启用效果：grain-only 为 0；halation/bloom 至少 `9 * width`；clarity 另加 `ep5_film_fx_scratch_bytes()` 的计算量。
- 全幅 4608 宽的全部空间 FX 最大请求为 42,528 B。
- 插件 MUST 在 `start`、注册前按最大支持宽度 4608 检查请求 scratch 足够；不足时返回 `INVALID`，不发布插件。
- 插件 MUST 在第一次写像素前用实际 `pass->image.width` 重新计算所需 scratch；不足时返回失败且不写帧。

### 4.4 运行时配置

平台验证文件后，MUST 将 payload 和 scratch 复制/放入平台拥有的稳定存储，并向插件传递：

```c
struct ep5_plugin_config_header {
    uint32_t bytes;   /* sizeof(struct ep5_plugin_runtime_config) */
    uint32_t kind;    /* EP5_CONFIG_KIND_FILM_FX */
    uint32_t version; /* 1 */
};

struct ep5_plugin_runtime_config {
    struct ep5_plugin_config_header header;
    const uint8_t *payload;       /* 平台拥有的已验证 payload */
    void *scratch;                /* 平台拥有，可能为 NULL */
    size_t scratch_bytes;         /* 实际可用字节数 */
};
```

- `payload`、`scratch` 和配置对象从模块 `start` 到成功 `stop` 期间地址固定。
- 插件不得释放或改写配置头；只能按只读 payload 使用。
- 旧 `ep5_lut_plugin_config` 保持原样，不强制迁移到该包装。

### 4.5 平台资产与绑定接口

W1 MUST 将 LUT 专用资产视图扩展为类型化资产，同时保留 LUT 兼容字段：

```c
#define EP5_ASSET_LUT    1u
#define EP5_ASSET_CONFIG 2u

struct ep5_startup_asset {
    const uint8_t *data;       /* 已验证的完整文件 */
    uint32_t bytes, kind, crc;
    const uint16_t *table;     /* LUT 兼容视图 */
    uint32_t values, number;
};

struct ep5_startup_space {
    uint8_t *arena, *asset;
    size_t arena_bytes, asset_bytes;
    void *scratch;             /* 平台拥有 */
    size_t scratch_bytes;
    uint32_t execution_base;
};
```

平台绑定回调签名扩展为：

```c
int (*bind)(void *ctx, unsigned slot,
            const struct ep5_startup_entry *entry,
            const struct ep5_startup_asset *asset,
            struct ep5_startup_space *space,
            const void **config);
```

`bind` 验证 `EP5CFG01` 后分配并清零 `space->scratch`，构造 `ep5_plugin_runtime_config`。`valid_space` 和绑定后的复查 MUST 覆盖 scratch 与 arena、asset、配置、其他 slot、startup 状态和读取 scratch 的交集。

## 5. 平台 scratch 生命周期

### 5.1 分配

- scratch MUST 在 FILEFGND 的配置绑定阶段分配，禁止在 `begin/process/end` 中分配。
- 对齐至少 8 B；分配后平台 MUST 清零。
- v1 单插件 scratch 上限 42,528 B；超过返回 `NO_MEMORY/INVALID`。
- 平台 MUST 检查 scratch 与插件 arena、资产、配置、其他 slot、startup 状态和文件读取 scratch 不重叠。
- 平台 MUST 保证 scratch 不来自生产者帧池；硬件候选还须证明它与任何可 claim 帧不重叠。

### 5.2 所有权

| 阶段 | 所有者 | 插件权限 |
|---|---|---|
| bind 分配后到 start | 平台 | 只读配置，不写 scratch |
| start 成功到 stop 开始 | 平台 | 仅 process 期间写 |
| process 开始到 end 返回 | 插件临时独占 | 可写，不得保留指针 |
| stop 开始到 release | 平台/模块管理器 | 插件不得再访问 |
| release 后 | 平台 | 无 |

### 5.3 释放与失败

- 只有模块 `stop` 成功、照片注册撤销、core idle/quiescent 后才释放。
- `stop` 失败或 core busy：保留 scratch，允许重试。
- 后续 slot 启动失败：按逆序释放本批资源。
- 分配后但插件 start 前失败：释放 scratch，不发布核心。
- v1 没有行间取消回调；若未来增加取消，任何已写像素的帧 MUST 先 `discard`，之后才可复用 scratch。
- 插件不得依赖上一帧 scratch 内容；每帧使用前由算法完整初始化所需区域。

## 6. 清单、互斥与顺序

### 6.1 允许的 v1 清单 profile

```text
# LUT
LUT.E5P L0000001.LUT

# Film FX
FILM.E5P FILM0001.CFG

# 兼容去色
MONO.E5P

# 一个资产插件 + MONO，顺序有语义
MONO.E5P
LUT.E5P L0000001.LUT

MONO.E5P
FILM.E5P FILM0001.CFG

# 全关
```

### 6.2 arena 预留

| 模块/资产 | arena 预留 |
|---|---:|
| `.LUT` 或 `.CFG` 资产模块 | 3,072 B |
| 无资产模块（如 MONO） | 1,024 B |

- LUT + Film 同时出现会申请 6,144 B，超过 4,096 B，MUST 返回 `EP5_BOOT_SPACE` 并不发布。
- v1 不提供共存 flag；`EP5CFG01.reserved` 必须为 0。
- 是否允许未来共存由清单/配置新版本和实测插件大小决定；未测量前默认互斥。
- 当前仅支持关机换文件；不承诺热切换。

### 6.3 顺序

- `LIST.TXT` 行序就是初始化、注册和照片处理顺序。
- LUT→Film 表示先颜色后纹理；Film→LUT 表示相反，必须产生不同且可预测的黄金结果。
- MONO 与单一资产插件的两种顺序也必须测试。
- 处理期间注册表冻结；禁止插件自行调整顺序或卸载其他插件。

## 7. 插件生命周期与互斥

```text
load -> exec_sync -> start(env, config) -> photo_register
     -> begin(token) -> process(pass) -> end(token,result)
     -> stop(env) -> photo_unregister -> clear/release
```

- `start` 只能在 core idle 时注册；失败时平台撤销部分注册。
- `begin` 每个 token 最多一次；返回 1=armed，0=bypass，负数=abort。
- `process` 只接受当前 token 和有效 pass；返回 0/1，其它值失败。
- `end` 必须清除每拍状态；不得访问已释放资源。
- `stop` 在拍摄/处理/结束阶段返回 `EP5_CORE_BUSY`。
- 回调内禁止重入 `start/stop/register/unregister`、文件 I/O、动态分配、阻塞等待。
- 插件不得保留 `pass->image.data`、payload 或 scratch 指针到 `end` 之后。
- owner ID 和 token 不复用；旧回调不得影响新实例。

## 8. 帧合同

### 8.1 图像视图

现有 `struct ep5_image` 的含义冻结为：

- `data`：有效矩形左上角像素的地址，4 B 对齐；
- `width/height`：有效矩形尺寸，`width` 必须为偶数且大于 0，`height>0`；
- `stride`：一行起始到下一行起始的字节数，必须 `>= width*2`；
- `capacity`：从 `data` 起可访问的字节数；
- v1 有效矩形隐式 `x=0,y=0`；裁切/偏移需要 ABI v2，不得靠修改指针猜测。

必须满足：

```text
width > 0, width % 2 == 0, height > 0
stride >= width * 2
capacity >= (height - 1) * stride + width * 2
```

所有乘法/加法必须有溢出检查。

### 8.2 编码与范围

v1 只接受显式传入的 full-range BT.601 packed 4:2:2：

- `EP5_BT601_FULL_YUYV = 1`
- `EP5_BT601_FULL_UYVY = 16`
- `EP5_BT601_FULL_YVYU = 17`
- `EP5_BT601_FULL_VYUY = 18`

该定义是**候选合同**，不是 E-P5 实机格式证明。未知编码由平台走原厂提交，不调用插件。

### 8.3 写入与保护

- 从 `claim` 成功到 `submit/discard`，插件对有效矩形有独占写权限。
- 只能写有效矩形字节；行尾 padding、保护字节、配置、LUT、scratch 必须保持。
- 平台必须在 claim 前完成生产者完成/缓存可见性，在 submit 前完成写回/可见性。
- 插件不得假设其他 CPU、DMA 或编码器正在读取同一帧。

### 8.4 提交失败所有权

- `submit == 1`：编码器已接管，平台不再写帧。
- `submit != 1`：尚未提交，所有权仍在基座；平台 MUST `discard`。
- `discard` 不表示释放生产者帧；原厂 REC/分配器仍持有释放责任。
- 任何插件失败或后续插件失败都丢弃整帧，禁止编码部分调色结果。

### 8.5 基座独占的 cache/DMA 与缓冲状态机（W5 追加，不改 ABI）

本节只把已实现的平台义务写进合同，**不改变任何结构体布局、枚举值或二进制格式**；插件 ABI 仍然只有 `photo_register`/`photo_unregister`，没有任何 cache、MMIO 或寄存器入口。

- 缓冲状态：`FREE -> DMA_WRITE -> READY -> CPU_READ -> FREE`，由基座独占推进；非法迁移在写入任何像素之前失败。
- cache 维护顺序：`claim` 时 `barrier -> invalidate(整块) -> barrier`；`submit` 时若 CPU 写过则 `clean -> barrier`。
- 对齐：帧起点、行距与整个分配必须是整缓存行（模型 32 B）；不满足即 fail closed，插件链不会运行。
- 有效矩形：插件只允许访问有效矩形内、2 B 对齐的字节；行尾 padding 与矩形之外保持不动。
- 帧/scratch 交集：基座在 claim 前检查，命中即拒绝该帧。

展开与负控制见 [`EP5_DMA_CACHE_CONTRACT.md`](EP5_DMA_CACHE_CONTRACT.md)。

## 9. 能力查询与拒绝规则

- 插件通过 `env->api->capabilities` 查询。
- LUT 插件最低要求：`EP5_CORE_PHOTO | EP5_CAP_FRAME_CONTRACT_V1`；使用新配置时再要求 `EP5_CAP_CONFIG_CFG01`。
- Film 插件最低要求：`EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 | EP5_CAP_PLATFORM_SCRATCH | EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1`。
- 平台拒绝未知 `formats`、未知 `flags`、未知配置 kind/version/reserved。
- 旧插件忽略未知 offered capability；新插件不得猜测缺失能力的行为。

## 10. 禁止事项

1. 禁止硬编码松下/Luminol 地址、NV16/NV12 布局、NEON/SMP 假设。
2. 禁止默认开启未验证的 halation/bloom/clarity；空间 FX 必须有显式配置和性能门槛。
3. 禁止把宿主或 MN103 CPU 模型结果写成真机已验证。
4. 禁止在拍摄回调中读卡、写文件、动态分配、阻塞或执行未审计原厂调用。
5. 禁止保留帧/配置/scratch 指针超过合同生命周期。
6. 禁止清零原厂效果指针；`docs/FULL_7_FILM.md` 已记录其导致 ART 黑屏、无法拍照/关机。
7. 禁止复制 spktr/SpektraFilm 代码、光谱模型、LUT 资产或自定义许可素材。
8. 禁止把 CRC/SHA 当签名或沙箱；当前仅支持受信任本机插件。
9. 禁止用旧报告证明新二进制；每份证据必须绑定提交、源码哈希和实际命令。

## 11. 四个实现工作包的精确文件所有权

### W1：基座 ABI/配置/scratch/帧合同

**允许修改：**

- `firmware/core/plugin_api.h`
- 新增 `firmware/core/plugin_config.h`
- `firmware/core/startup.h`
- `firmware/core/startup.c`
- `firmware/core/native_runtime.c`
- `firmware/core/photo_core.h`
- `firmware/core/photo_core.c`
- `firmware/film.h`
- `tools/build_native_core.py`
- `tests/fixtures/core_startup_host.c`
- `tests/test_core_startup.py`
- `tests/test_module_manager.py`
- 新增 `tests/test_plugin_contract.py`
- 新增 `tests/test_plugin_config.py`
- 新增 `tests/test_photo_core_contract.py`
- 新增 `tests/fixtures/plugin_abi_target.c`

**只读契约：** 本文件、配套计划、`firmware/core/plugin_loader.*`、`tools/build_plugin.py`。

**交付：** 能力位/错误码/静态断言、`EP5CFG01` 解析、平台 scratch、帧验证、LUT/Film 互斥、故障回滚测试。

**测试：** `tests.test_plugin_contract`、`tests.test_plugin_config`、`tests.test_photo_core_contract`、`tests.test_core_startup`、`tests.test_module_manager`、`tests.test_plugin_core`、`tests.test_plugin_package`。

### W2：LUT 直出插件与重烘焙/插值工具

**允许修改：**

- `plugins/lut/**`
- `firmware/lut.c`
- `firmware/lut.h`
- `firmware/film.c`
- 新增 `tools/rebake_lut.py`
- `tools/compile_lut.py`
- `tests/test_lut.py`
- `tests/test_mn103_lut.py`
- 新增 `tests/test_lut_rebake.py`
- 新增 `tests/test_lut_plugin_contract.py`

**只读契约：** `firmware/core/**`、`firmware/film.h`、`ep5studio/cube.py`、本文件、配套计划。

**交付：** 独立重烘焙工具、17³/33³ oracle、颜色合同/误差报告、LUT 插件能力协商、旧配置兼容。

**测试：** `tests.test_lut`、`tests.test_lut_rebake`、`tests.test_lut_plugin_contract`、`tools/check_mn103_lut.py`、`tools/verify_plugin_core.py`。

### W3：Film FX 独立插件

**允许修改：**

- 新增 `plugins/film/**`
- `firmware/film_fx.c`
- `firmware/film_fx.h`
- `tests/test_film_fx.py`
- 新增 `tests/test_film_plugin.py`

**只读契约：** `firmware/core/**`、`firmware/film.h`、本文件、配套计划；禁止引入 spktr 代码/资产。

**交付：** grain-only 最小插件、token seed、空间 FX、scratch 写入前检查、失败丢弃、独立加载/停止/重载。

**测试：** `tests.test_film_fx`、`tests.test_film_plugin`、`tools/verify_plugin_core.py`。

### W4：Studio、卡包、证据与文档

**允许修改：**

- 新增 `ep5studio/native_card.py`
- `ep5studio/cube.py`
- `ep5studio/preview.py`
- `ep5studio/project.py`
- `ep5studio/library.py`
- `ep5studio/app_v2.py`
- 新增 `tools/build_native_card.py`
- `tools/prepare_native_core_card.py`
- `tools/verify_native_card.py`
- `tools/package_native_core.py`
- 新增 `tools/run_plugin_tests.py`
- 新增 `.github/workflows/ep5-plugin-parity.yml`
- `tests/test_native_core_card.py`
- 新增 `tests/test_native_card_bridge.py`
- 相关 `tests/test_studio_*.py`
- `docs/LUMINOL_PARITY.md`
- `docs/CORE_PLUGIN_ARCHITECTURE.md`
- `docs/NATIVE_CORE_INTEGRATION.md`
- `docs/SD_LOOK_FORMAT.md`
- `docs/EP5_FILM_FX.md`
- `docs/STUDIO_V2_GUIDE.md`
- 新增 `docs/verification/` 证据模板
- 新增 `.gitattributes`（集成 owner 合并）

**只读契约：** 本文件、配套计划、`firmware/core/**`、`plugins/**`。

**交付：** Studio → `EP5MODS` 桥接、33³ 预览、互斥校验、原子卡包、统一测试 runner/CI、证据清单、文档纠偏。

**测试：** `tests.test_native_card_bridge`、`tests.test_native_core_card`、`tests.test_studio_cube`、`tests.test_studio_preview`、`tools/verify_native_card.py`、`tools/package_native_core.py`、`tools/run_plugin_tests.py`。

## 12. 集成 owner 单点修改与冲突顺序

集成 owner 独占：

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
- `.gitattributes`

冲突顺序：

1. 契约/计划与 W1.1 公共头先合并。
2. W1.2/W1.3 核心实现先合并。
3. W2/W3 rebase 后独立合并。
4. W4 最后合并。
5. 任何公共头布局争议由集成 owner 裁决；插件 owner 不得修改核心头做本地适配。

## 13. 最低符合性测试

1. ABI/profile/ISA/结构体大小/偏移/能力位/错误码静态断言。
2. `EP5CFG01`：正确文件通过；坏 magic、version、kind、header/payload length、reserved、CRC、尾随字节、scratch 超限拒绝。
3. scratch：精确大小、少一字节、重叠、分配失败、stop 失败不释放、回滚恰好释放一次。
4. 帧：四种排列、奇 stride、行填充、精确/不足容量、错误几何、错误 token、重复 claim、submit 失败所有权。
5. 生命周期：旧 LUT/MONO 兼容；Film 独立加载/停止/重载；拍摄中卸载 busy；迟到回调不影响新实例。
6. 互斥：LUT+Film 拒绝；MONO+单一资产插件两种顺序有黄金结果。
7. 数值：恒等/关闭逐字节不变；独立 LUT oracle；Film 固定 seed 复现；空间 FX 保护字节。
8. 证据：所有报告绑定提交和哈希；skip 不计通过；模型/候选/实机三级状态不混用。
