# E-P5 1.8 胶片选择进度（2026-12-27）

**当前不可刷机。** 本分支基于 `5ca16f4`，只交付源码和离线验证结果。未接相机，未验证启动、拍摄、关机或恢复。

## 三种互斥配置

同一构建只选一行。未选的开关保持为 0，Stage1 与核心使用相同配置，语言表改写保持关闭。

| 配置 | 选择方式 | 目前限制 |
| --- | --- | --- |
| 默认，两个开关均为 0 | 独立菜单按 OK、下、OK 进入 Film，选择第一组前两项或 Off，支持强度、配置恢复和自定义 LUT 浏览 | 缺少真实绘制面的提供方，未绑定时按键交给原厂 |
| `EP5_CAMERA_UI_ART_ENABLE=1` | 借用原厂 ART 列表显示菜单。前台确认后才允许进入，退出时恢复原厂页面 | `ep5_ui_owner_art_enter` 尚无生产调用方。仍需确认进入、失焦、半按、回放和关机通知。REC 送出晚于半按 |
| `EP5_PHOTO_PINHOLE_PAIR=1` | 使用默认 UI 模块，由原厂针孔选项决定拍摄时的附加效果。保留原厂菜单文字和按键 | 不接管取景。限普通 CPU0 REC_IMAGE、阶段 0、全尺寸 4:3 JPEG 候选路径 |

### Film 页和实际入口

独立菜单进入 Film 后上下选片、左右调强度、OK 确认，返回两次退出。蓝条代表焦点，点号表示预载中，星号表示拍照核心已选用匹配的缓存表，叹号表示所选表暂不可用。选中 Off (stock) 时，星号表示关闭附加效果。该页依赖真正的绘制面或已获前台所有权的 ART 页。当前生产代码中没有调用方提供这两项条件。W19 的前五行改名、W20 的针孔／柔焦／戏剧效果分别改名都不能为同一个针孔条目的 I、II、III 提供独立名称，双片版继续由原厂处理按键和显示。

## 针孔双片配置

针孔 I 选 Warm 暖负片，针孔 II 选 Silver 高反差黑白，**针孔 III 保留原厂针孔效果**。Off 只关闭附加处理，不保证得到无滤镜照片。其他模式、设置与请求不符、表未就绪或配置关闭时保留原厂请求。

`python tools/compile_lut.py --pinhole-pair --out <新目录>` 只生成预设与配置数据。单 LUT 插件的清单为 `LUT.E5P L0000002.LUT`，Silver 用作不可变启动表，`UI.EP5` 指定 Warm 在空闲时预载。拍摄期间固定本次选择，不读卡。默认 `--camera-pair` 使用 1 号启动表，不能与此配置混用。双片目录使用专用的 `--mode pinhole-pair`。常规 LUT 模式仍要求 1 号启动表。

### 离线构建与核对

在具有项目 MN103 工具链的 Linux 环境中，从仓库根目录执行以下命令。使用全新的输出目录，保持 ART 菜单和语言表改写开关关闭。

```sh
export EP5_PHOTO_PINHOLE_PAIR=1 EP5_CAMERA_UI_ART_ENABLE=0 EP5_UI_ART_BANK_ENABLE=0
python3 tools/build_native_core.py --pair-targets --out build/pair
python3 tools/build_native_card.py --mode pinhole-pair --core build/pair/core/CORE.BIN --lut build/pair/lut.ep5p --out build/pair/offline
python3 tools/verify_native_card.py --pair-build build/pair --card build/pair/offline --out build/pair/verified.json
```

`--pair-targets` 在一次构建中链接 Stage1、默认静态 UI、双片核心和 LUT 插件，生成 `pair-targets.json`。它不读取原厂镜像。Stage1 与核心启用双片，UI 和插件使用原有通用实现。双片模式将按键和显示留给原厂，不进入独立 Film 或 ART 页面。

**后台 UI 仍是启动依赖。** Stage1 在 FILEFGND 先驱动 UI，再调用核心文件任务。核心注册 UI 服务，后台加载 `UI.EP5`、`INDEX.EP5` 和 Warm。Silver 已作为启动表驻留。两表未匹配时，针孔 I 和 II 都保留原厂请求。

保留整个构建目录，包括核心旁的 `manifest.json` 和插件旁的 `lut.elf`。构建器核对核心配置与哈希，从 ELF 重新提取插件并比较，再将 EP5MODS、EP5LUT 和 SHA256SUMS 一起校验后写入候选目录。Warm 和 Silver 的数据 CRC32 分别为 `3a82b352`、`4073bceb`。单独使用 `--card` 可检查目录，增加 `--pair-build` 必须提供整组构建清单，并检查四个目标的哈希、源码、配置、容量、静态 UI 入口及上下文。旧 `--build` 模型依赖系统镜像与 1 号表，不能用来验收双片。

**当前不可安装。** `offline/` 只含卡目录候选。相邻的 Stage1、UI 链接产物不会由原厂系统自动加载。未制作部署镜像，尚未证明正常启动会进入 FILEFGND、加载双片核心并完成预载。模型只验证了组件配合，未执行机身固件。

最小取证是在原厂设置下固定同一场景、ISO 200、全尺寸 4:3，依次拍摄针孔 I、II、III，保留相机直出 JPEG、厂商标签和菜单记录。这只能核对变体。只有获授权的设备运行记录才能确认启动入口、候选表是否实际就绪、REC 请求和回复、JPEG 像素与 RAW 隔离。

原厂信号依据见 [REC 模式写入记录](T2_NATIVE_PATHS.md) 和 [原厂路径探针](../tools/ep5_film_route_probe.c)。[拍摄入口](../firmware/core/native_runtime.c) 的 `before_send` 读取请求中的模式字段，`reserve_pair` 核对针孔变体。主机模型使用模拟请求，未证明实机触发。

### 双片启动记录

仅在已获授权、部署条件另行验证的环境中，检查本次正常冷启动新产生的卡根目录 `EP5UI.STAT`，无需打开菜单。旧文件可能残留，缺文件也可能是写入失败。FILEFGND 先探测启动来源，接收返回 -2 才走空闲 tick，仍需 CPU0 和启动策略放行。历史 RC2 记录不能证明本版运行。

- `C 000c … 0001 …` 表示核心运行且第三字段的载荷 CRC 校验通过。旧版记录对 CRC 未取反，可能误报。
- `U 0001 …` 仅表示服务已发布。低位 2 表示已注册运行，低位 4 表示失败。双片通常应读到 `U 0003 0001 0001 0007`，挂载号可能不同。
- U 末字段来自上一次完成的空闲同步。0 未同步，1 等待读配置，2 配置缺失或打不开，3 读取、校验或配对不符，4 效果关闭、插件禁用或强度为零，5 预载中，6 表不可用，7 双表就绪。旧版已选 Silver 的配置不自动改写，需核对同版清单和 Warm 启动选择。仅有 7 仍不能证明 JPEG 成片。

## 验证边界

主机模型中 Warm、Silver 首像素分别为 `afad5d57`、`80cc8052`，针孔 III 和错配请求保持 `b4ae5a57`。MN103 GCC 14.3 链接后，双片配置的 Stage1 和核心分别剩余 299 B、1,748 B。默认与 ART 配置的 UI 链接有 RWX 警告。

真机仍需确认原厂 ART 前台生命周期、拍摄请求与选项对应、JPEG 缓冲区格式和所有权、处理耗时与收尾回复，以及 RAW/ORF 隔离。原厂样张与厂商标签可核对选项，不能单独证明内存和编码链路安全。
