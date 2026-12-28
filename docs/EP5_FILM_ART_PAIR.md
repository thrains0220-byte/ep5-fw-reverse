# E-P5 1.8 胶片选择进度（2026-12-27，2026-12-29 Prefactoring 更新）

**证据级别仍为 `model-verified`：`installable=false`、`camera_ready=false`、`physical_camera_test=false`。** 未执行机身固件、未连接相机、未验证启动、拍摄、关机或恢复。

## 主线 Prefactoring（Ticket 04）

`76689b1` 的针孔双片一次性探针已由本地轻量 tag `archive/pinhole-probe-76689b1` 冻结，历史源码、构建清单与卡包脚本均可在该提交查看。主线现在只保留**单一主结构建配置**：

- 已删除互斥的针孔双片编译路径（原 `EP5_PHOTO_PINHOLE_PAIR` 专用分支、专用卡包入口与 `tools/package_pinhole_pair_sd.py`）。
- 已删除原 ART 行桥接路径（原 `EP5_CAMERA_UI_ART_ENABLE`、slot 58/语言表改写代码）与废弃自绘页面的 `Disp_LayerCustom` 渲染 hook；语言表保持原厂内容。
- 保留通用插件加载、启动策略与 `boot_notice`、`CORE/EP5MODS/EP5LUT` 预载设施、`EP5UI.STAT` 状态记录和 ABI v2 核心服务契约，供后续 Setup 独立菜单页与 Quasi-LUT 工作继续使用。
- 原 `EP5_UI_ART_BANK_ENABLE` 语言表改名实验也随 ART 行路线一并移出主线。

归档探针的构建与核对步骤只在 tag `archive/pinhole-probe-76689b1`（提交 `76689b1`）下有效，主线不再提供 `--pair-targets`、`--mode pinhole-pair` 或 `--pair-build` 入口。下列针孔双片行为、CRC、启动记录与尺寸均是该归档基线的历史证据，不再代表当前主线构建。

## 参考：归档基线的三种互斥配置（仅 `76689b1`）

同一构建只选一行。未选的开关保持为 0，Stage1 与核心使用相同配置，语言表改写保持关闭。

| 配置 | 选择方式 | 限制 |
| --- | --- | --- |
| 默认，两个开关均为 0 | 独立菜单按 OK、下、OK 进入 Film，选择第一组前两项或 Off，支持强度、配置恢复和自定义 LUT 浏览 | 缺少真实绘制面的提供方，未绑定时按键交给原厂 |
| `EP5_CAMERA_UI_ART_ENABLE=1` | 借用原厂 ART 列表显示菜单。前台确认后才允许进入，退出时恢复原厂页面 | `ep5_ui_owner_art_enter` 无生产调用方；进入、失焦、半按、回放和关机通知未闭合。REC 送出晚于半按 |
| `EP5_PHOTO_PINHOLE_PAIR=1` | 使用默认 UI 模块，由原厂针孔选项决定拍摄时的附加效果。保留原厂菜单文字和按键 | 不接管取景。限普通 CPU0 REC_IMAGE、阶段 0、全尺寸 4:3 JPEG 候选路径 |

### 归档基线的 Film 页和历史入口

独立菜单进入 Film 后上下选片、左右调强度、OK 确认，返回两次退出。蓝条代表焦点，点号表示预载中，星号表示拍照核心已选用匹配的缓存表，叹号表示所选表暂不可用。选中 Off (stock) 时，星号表示关闭附加效果。该页依赖真正的绘制面或已获前台所有权的 ART 页。归档时生产代码中没有调用方提供这两项条件。W19 的前五行改名、W20 的针孔／柔焦／戏剧效果分别改名都不能为同一个针孔条目的 I、II、III 提供独立名称，双片版继续由原厂处理按键和显示。

## 归档基线：针孔双片配置

针孔 I 选 Warm 暖负片，针孔 II 选 Silver 高反差黑白，**针孔 III 保留原厂针孔效果**。Off 只关闭附加处理，不保证得到无滤镜照片。其他模式、设置与请求不符、表未就绪或配置关闭时保留原厂请求。

基线中 `python tools/compile_lut.py --pinhole-pair --out <新目录>` 只生成预设与配置数据。单 LUT 插件的清单为 `LUT.E5P L0000002.LUT`，Silver 用作不可变启动表，`UI.EP5` 指定 Warm 在空闲时预载。拍摄期间固定本次选择，不读卡。默认 `--camera-pair` 使用 1 号启动表，不能与此配置混用。常规 LUT 模式仍要求 1 号启动表。

### 归档基线的离线构建与核对

以下历史命令需在 tag `archive/pinhole-probe-76689b1` 的完整源码树中执行，主线不提供这些入口。

```sh
export EP5_PHOTO_PINHOLE_PAIR=1 EP5_CAMERA_UI_ART_ENABLE=0 EP5_UI_ART_BANK_ENABLE=0
python3 tools/build_native_core.py --pair-targets --out build/pair
python3 tools/build_native_card.py --mode pinhole-pair --core build/pair/core/CORE.BIN --lut build/pair/lut.ep5p --out build/pair/offline
python3 tools/verify_native_card.py --pair-build build/pair --card build/pair/offline --out build/pair/verified.json
python3 tools/package_pinhole_pair_sd.py --pair-build build/pair --card build/pair/offline \
  --out build/pair/card-root --zip <报告目录>/ep5-pinhole-pair-sd.zip --report build/pair/card-package.json
```

归档 `76689b1` 的 MN103 GCC 14.3 构建尺寸：Stage1 初始化 7,468 B、内存 7,877 B（8,176 B 窗口余 299 B）；CORE 初始化 15,904 B、内存 18,732 B、`CORE.BIN` 15,968 B（20,480 B 槽余 1,748 B）；LUT 插件初始化 2,988 B、BSS 40 B、包 3,120 B（3,072 B arena 余 44 B）；静态 UI 初始化 27,720 B、BSS 4,284 B、内存 32,004 B（32,640 B 区域余 636 B）。

`--pair-targets` 在归档版本中一次链接 Stage1、默认静态 UI、双片核心和 LUT 插件，生成 `pair-targets.json`，不读取原厂镜像。双片模式将按键和显示留给原厂，不进入独立 Film 或 ART 页面。

**后台 UI 仍是归档基线的启动依赖。** Stage1 在 FILEFGND 先驱动 UI，再调用核心文件任务。核心注册 UI 服务，后台加载 `UI.EP5`、`INDEX.EP5` 和 Warm。Silver 作为启动表驻留。两表未匹配时，针孔 I 和 II 都保留原厂请求。

归档构建核对核心配置与哈希，从 ELF 重新提取插件并比较，再将 EP5MODS、EP5LUT 和 SHA256SUMS 一起校验后写入候选目录。Warm 和 Silver 的数据 CRC32 分别为 `3a82b352`、`4073bceb`。`tools/package_pinhole_pair_sd.py` 在归档版本中用原厂 1.8 更新容器（SHA-256 `cc59a4e1…`）作基底，写十个声明的原厂补丁点和两个已擦除静态区域（`0x7e120080` 静态 UI、`0x7e128010` Stage1），生成 44,826,624 B、头 `4F 45 10 80` 的 `DCOLYMP/E1089999.BIN`。该脚本已随 Ticket 04 主线剥离移出默认构建面，归档 tag 保留原始版本。

归档最小取证是在原厂设置下固定同一场景、ISO 200、全尺寸 4:3，依次拍摄针孔 I、II、III，保留相机直出 JPEG、厂商标签和菜单记录。原厂信号依据见 [REC 模式写入记录](T2_NATIVE_PATHS.md) 和 [原厂路径探针](../tools/ep5_film_route_probe.c)。归档 `76689b1` 的 `reserve_pair` 核对针孔变体；主线已移除该专用分支。

### 归档基线的双片启动记录

仅在已获授权、部署条件另行验证的环境中，检查本次正常冷启动新产生的卡根目录 `EP5UI.STAT`，无需打开菜单。旧文件可能残留，缺文件也可能是写入失败。FILEFGND 先探测启动来源，接收返回 -2 才走空闲 tick，仍需 CPU0 和启动策略放行。历史 RC2 记录不能证明本版运行。

- `C 000c … 0001 …` 表示核心运行且第三字段的载荷 CRC 校验通过。旧版记录对 CRC 未取反，可能误报。
- `U 0001 …` 仅表示服务已发布。低位 2 表示已注册运行，低位 4 表示失败。归档双片通常应读到 `U 0003 0001 0001 0007`，挂载号可能不同。
- U 末字段在归档双片版来自上一次完成的空闲同步：0 未同步，1 等待读配置，2 配置缺失或打不开，3 读取、校验或配对不符，4 效果关闭、插件禁用或强度为零，5 预载中，6 表不可用，7 双表就绪。主线已移除针孔双片专用同步，U 末字段保持 0。

## 验证边界

归档主机模型中 Warm、Silver 首像素分别为 `afad5d57`、`80cc8052`，针孔 III 和错配请求保持 `b4ae5a57`。MN103 GCC 14.3 链接后，归档 `76689b1` 双片配置的 Stage1、静态 UI、核心和 LUT 插件分别剩余 299 B、636 B、1,748 B、44 B；Warm/Silver 色表数据 CRC32 为 `3a82b352`、`4073bceb`。归档默认与 ART 配置的 UI 链接有 RWX 警告。

主线 Prefactoring 后同一工具链实测：Stage1 余 383 B、静态 UI 余 636 B、CORE 余 2,076 B、LUT arena 余 44 B（LUT 插件未改）。真机仍需确认原厂菜单生命周期、拍摄请求与选项对应、JPEG 缓冲区格式和所有权、处理耗时与收尾回复，以及 RAW/ORF 隔离。原厂样张与厂商标签可核对选项，不能单独证明内存和编码链路安全。`installable=false`、`camera_ready=false`、`physical_camera_test=false` 继续成立。
