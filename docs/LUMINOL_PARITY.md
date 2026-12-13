# E-P5 与 Luminol 的机内 LUT 对标

机主已明确要求“基座＋插件”。主线因此按最小引导、核心运行时、独立业务插件分层；核心照片服务、重定位加载器、装卸管理器及独立 LUT/去色插件已实现并进入真实 MN103 指令验证。原厂挂接与硬件交接仍由平台层闭合，不让业务插件自行复制这套逻辑。详见[基座与插件架构](CORE_PLUGIN_ARCHITECTURE.md)。

**本轮原生接入更新：** 新 Stage1 已从 FILEFGND 空闲点启动卡上 `CORE.BIN`，核心按 `LIST.TXT` 装载独立插件；原厂 Send/Wait、ART 列表、JPEG 和释放均由平台层转接。六组启动/拍摄错误场景使用真实构建的 MN103 代码通过，逐拍标记也已替换新路径的固定 tag。详见[原生接入及限制](NATIVE_CORE_INTEGRATION.md)。下文提到的旧入口固定 tag 属于此前单体实验，不再是新基座实现。

持续保留三个与 Luminol 的实质差距：E-P5 全幅 ISP 色彩/独占条件与缓存尚无机身证据；当前仅关机换表，没有实际换卡/休眠撤销通知；菜单与取景服务尚未开放给插件。原厂输入追踪已将静态/MOV 的 `+140` 差异定位到 `bank+0x168c=1`、`bank+0x2a8c=0` 两个输入块的外设写入；其硬件含义仍未知，不能从 MOV 填色直接推出静态全幅格式。

2026-12-08 核对。参照项目是松下初代 DC-S5 / S5D 官方固件 2.90 上的 Luminol。固定基准为 `25cbc6bff03b65b2700bffbaf344a11a05db210e`，提交时间为 2026-12-06 08:57:50 UTC，本次查询的 `main` 与基准相同。下表松下栏采用作者的源码、技术文档及实测报告。[固定版本](https://github.com/LumiMod/Luminol/tree/25cbc6bff03b65b2700bffbaf344a11a05db210e) · [查询当前 main](https://api.github.com/repos/LumiMod/Luminol/commits/main)

**E-P5 已增加含升级BIN的基座实验封装，完整三维LUT仍未完成机身验收。** 新路径包含Stage1、卡上Core、独立LUT/去色插件；原厂请求构造、缩放前调色、重复请求及错误释放已有离线证据，不能据此宣称真机可用。此前原厂1.8三表包改的是两张亮度表和一张矩阵，属于另一阶段。已有真机记录仅覆盖更早的「针孔/柔彩 I」RC2；它不证明新基座或三表包的启动、成片与恢复。[本轮实验范围](NATIVE_CORE_INTEGRATION.md) · [三表包](NATIVE_CUBE_DELIVERY.md) · [RC2实拍记录](SOFT_CHROME.md)

| 能力 | Luminol 固定版本 | E-P5 当前证据及验收缺口 |
|---|---|---|
| LUT 格点与插值 | 可读 `.S5L`、`.VLT` 和 9/17/33/65³ 的 `.CUB` / `.CUBE`。切换时生成照片用 17³ 或 33³ 表，逐像素四面体插值。[文件与格点](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/docs/PHOTO_PIPELINE_GUIDE.md#L183-L191) · [像素内核](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/plugins/lut17.c#L2145-L2330) | **模型**：17³ 三线性、33³ 四面体。真实目标入口已传递两种容量并验证缓冲大小，MN103 模型与主机 C 对齐；主机还逐像素验证完整 15.9MP/33³ 帧。现有可刷三表包仍只执行原厂曲线与矩阵。机身需要用非线性跨通道表拍出可核对的色块。[采样代码](../firmware/lut.c) · [入口](../firmware/ep5_art_entry.c) |
| 编码前像素及颜色条件 | 照片表按 BT.601 全范围换算生成，直接在 YCbCr 上取样。NV16 为 4:2:2，NV12 为 4:2:0，色度平面和跨行共享规则分别处理。[换算](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/plugins/lut17.c#L1725-L1772) · [NV16/NV12](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/plugins/lut17.c#L2194-L2330) | **原厂静态证据＋模型**：个别图形写入器支持打包 4:2:2，照片请求有全幅几何。模型覆盖四种打包顺序。仍缺同一曝光的已显影全帧与主 JPEG 对照，以判定实际布局、行距、范围、颜色矩阵及色度位置。[全帧比较器与局限](EP5_CAPTURE_FRAME_COMPARE.md) |
| 单拍 JPEG、RAW+JPEG 与去重 | 纯 JPEG 的码率估算可能先隔行读取，再正式编码。NV16 已处理行在正式编码时跳过，NV12 推迟到正式编码。服务按通道、缓冲内容与配置代次识别重复工作；RAW+JPEG 另行验证。[原厂调用及去重](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/docs/PHOTO_PIPELINE_GUIDE.md#L23-L69) | **原厂静态证据＋模型**：已有部分 ART 请求至主 JPEG 的交接证据，另有与 ORF 共用源句柄的路径。通用 LUT 尚须在机身分别验证两种保存格式、每行只调色一次、边缘完整、连续两拍独立，RAW 传感器数据保留。[JPEG/ORF 路径](T2_NATIVE_PATHS.md) · [交接与去重缺口](LUT_RUNTIME_AUDIT.md) |
| 取景与回看 | 取景使用单独的 9³ 硬件表。回看已调色 JPEG 时需避免叠加第二次。两者与照片的 17³/33³ 表分别处理。[取景与回看](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/docs/PHOTO_PIPELINE_GUIDE.md#L79-L89) | **待实机**：分别比对取景画面、快门 JPEG、拍后回看。E-P5 的浓郁色调 II 另与录像选路有关，改矩阵对录像的影响待拍摄核对。[E-P5 照片与录像分派](PICTURE_COLOR_EVIDENCE.md) |
| SD 换表、菜单与照片风格 | 发现卡内文件，切表时生成并缓存结果；可根据 `#LUMIXPHOTOSTYLE` 过滤或停用不匹配的 LUT。标签描述创作者预期的输入照片风格，包括 V-Log，并不承担色域转换。[卡与风格规则](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/docs/PHOTO_PIPELINE_GUIDE.md#L183-L191) | **电脑端**可生成卡包，原厂已知有文件读取能力。卡上换表、坏表回退和菜单绑定还缺机身验证。每张表应有明确输入输出颜色条件，用固定照片模式、白平衡和曝光复测。[SD 状态](LUT_RUNTIME_AUDIT.md) · [颜色条件](LUT_FORMAT_DESIGN.md) |
| 时延与并行 | 作者在三核 Cortex-A7 上使用 NEON，报告 24 MP 照片约 450 ms/张。该数值是作者的处理时间记录。[项目实测](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/README.md#L9-L12) · [工作线程](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/docs/PHOTO_PIPELINE_GUIDE.md#L11-L20) | **待实机计时**：E-P5 使用 MN10300 平台。须在 4608 × 3456 下测关闭、17³、33³ 的处理耗时、可再次拍摄的间隔和连续拍摄时的变化；松下的并行方案和耗时不能直接外推。[已知几何与执行边界](LUT_RUNTIME_AUDIT.md) |

## 本轮已执行的完整 LUT 组件验证

2026-12-08 再次查询 `git ls-remote`，上游 `main` 仍是以上固定提交。Luminol 的照片服务把任务依赖、重复读取和帧交接放在公共处理层，像素插件只处理已规划的切片。E-P5 本轮因此先修复拍摄入口与原厂任务控制流。

- **两种表容量与整帧资格**：目标入口不再把 SD 选择结果硬编码为 17³。33³ 使用 215,622 字节表，较小缓存直接绕过，不先修改 ART 请求。完成回执锁定生产者的宽高；缩略请求、相同面积但宽高不同的请求、坏标志不消耗全幅资格。重复回执不能在同一释放周期内再次授权。主机执行同一入口 C 代码，检查 4608×3456 全部 15,925,248 像素与保护区；MN103 模型另覆盖同步加载和预加载的 17³/33³ 路径。
- **真实列表自动收尾**：在原厂 `0x7e40b4e1` 建表调用边界加入保寄存器转接，只有已固定 LUT、指定 REC 队列的中性 RAW→YC 列表可挂接新回调。原厂 RAW→YC 回调返回 3 只移除自身，不触发成功回复；新增回调等待 `stage=0xffff`，检查 ISP 状态及图像地址一致后返回 2，由原厂 worker 组装回复。代码已链接到目标模块，不再仅存在于测试夹具。[注册代码](../firmware/ep5_art_entry.c) · [目标回调](../firmware/ep5_art_finish.S)
- **九个收尾案例**：关闭功能、原厂针孔、无表、零强度均不注册；成功仅请求一次 JPEG；ISP 失败保留 `0x9a08`；空缓冲和记录地址不匹配返回 `0x9a06`；同一图像地址连续两拍可各自结束并释放。探针执行原厂建表、初始化、ISP 回复登记、RAW pass 7、worker、REC 接收和 JPEG 描述符构建。ISP 像素、内存池、队列服务和编码器仍有显式模型；逐拍消息标记由测试桥写入，尚未接入旧机身入口。[可复现验证器](../tools/verify_art_finish.py)
- **像素格式证据分层**：原厂缩略图黑边 CPU 写入为地址顺序 `[0,128,0,128]`，四种画幅逐字节检查全部 38,400 字节并保留内区；相同的两个中性色度不能区分 Cb/Cr。缩略图与 ART 全幅 JPEG 使用 job 19。启动指令进一步确认 `0x4074e000 → 0xa02a9b40`、115,684 字节的初始化复制请求；用对应 MAIN 原始字节恢复指针表后，全幅原厂描述符已通过完整 preset 与输入构建器，得到配置 4、行距 9216。探针仍使用复位的驱动寄存器镜像和显式 DMA 字节复制模型，没有执行实际外设。这些证据尚未证明完整显影帧的色度次序、量化范围或 CPU/DMA 所有权。[原厂探针](../tests/native_capture_surface_probe.c) · [审计工具](../tools/audit_capture_surface.py)
- **撤除错误的旧替代值**：启动初始化的默认色度指针来自 MAIN `0x7e59025c`，与旧模型替代使用的针孔记录不同。探针已改用原始六指针，重跑 256 个模式的原厂色度写入与补丁隔离；原厂默认分支的启动值不再标为未知。[修正说明](NON_PINHOLE_CARRIERS.md)
- **新增彩色输入对照**：原厂 MOV CPU 写入红色 `4c 54 4c ff`、蓝色 `1d ff 1d 6b`，并逐字检查黑/白/绿及保护区。将真实 MOV 描述符与完整 ART 静态 JPEG 描述符分别经过完整原厂输入构建后，两者配置均为 4；144 字节输入区仅行距及由描述符 bit 28 控制的 `+140` 不同。报告保存整个驱动、参数和描述符差异，支持 Y0/Cb/Y1/Cr 候选；`+140` 的硬件意义、静态显影范围和后续换序仍未证实。详见 `build/ep5-rec-token-20261208/capture-surface.json`。

34 项相关回归通过，最终收尾报告包含九个案例。报告及当前模块源码哈希在 `build/ep5-luminol-runtime-20261208/`，不含升级 BIN。重现命令（本机从项目根目录执行）：

```powershell
wsl --exec python3 tools/verify_art_finish.py --out build/art-finish-new.json
python -X utf8 tools/audit_capture_surface.py --out build/capture-surface-new.json
wsl --exec python3 -m unittest tests.test_art_finish tests.test_art_frame_host tests.test_cave_entry tests.test_native_contracts tests.test_diag_log -v
python -X utf8 -m unittest tests.test_compare_capture_frame tests.test_capture_surface -v
wsl --exec python3 -m unittest tests.test_native_film_writer -v
```

**尚未闭合的边界**：旧入口仍使用固定 tag 1，不能凭同一地址或回调次数排除释放后的迟到回复。已有 32 位标识与有限排空组件，必须连同实际 REC 终止/释放路径接入。完整显影帧格式、缓存交接、实际 SD 任务调度和照片耗时也尚无机身证据；以上模块与报告均标记 `installable=false`。

## 下一阶段如何验收

1. **先确定整帧从哪来、交给谁。** 保存同一曝光、同一显影状态的编码前全幅像素与原厂主 JPEG。核对边缘和中心的像素排列、色调及色度位置，明确生产任务何时写完、编码任务何时接管、取消及连续拍摄时何时释放。现有 ART 线索只覆盖部分分支，普通拍摄另行验证。
2. **再用固定表证明真机逐像素直出。** 分别用恒等表和非线性跨通道表，在纯 JPEG、RAW+JPEG 下保存全尺寸文件。用同源中性结果、套表一次及套表两次的离线结果检验去重，保留原始 JPEG、ORF 和处理耗时。
3. **随后接入换表及取景。** 用两张可区分的卡上 LUT 验证菜单选择、照片风格匹配、换卡、损坏文件和关闭效果。取景与拍后回看另存证据。每次更新检查 Luminol 的 `main` 相对固定版本的改动，并为本表对应行补上 E-P5 的原文件、版本与测量结果。

## W1–W4 插件对标落地（2026-12-13）

W1–W4 已把“基座＋插件”从单体实验推进到可独立审查的插件生态雏形。核心、LUT/MONO/Film 插件、Studio 桥接、卡包与证据工具都在同一分支上跑通模型验证；**真机矩阵仍未执行**，因此本文所有数字都是模型证据。

| 工作包 | 交付 | 关键证据 |
|---|---|---|
| W1 基座 | `EP5CFG01` 类型化配置、平台 scratch、能力位/错误码、packed 4:2:2 帧合同、LUT+Film 互斥 | `tests/test_plugin_contract.py`、`test_plugin_config.py`、`test_photo_core_contract.py`、`test_core_startup.py` |
| W2 LUT | 独立重烘焙/插值工具、17³ 三线性 + 33³ 四面体、能力协商 | `tests/test_lut_rebake.py`、`tools/rebake_lut.py`、`tools/verify_plugin_core.py` 64+25 案例 |
| W3 Film | grain-only 独立 E5P1（1,836 B）+ 空间 FX future 对照（4,148 B，non-deployable） | 6 个 MN103 双基址加载/处理/停止/重载案例；`plugins/film/verify_target.py` |
| W4 Studio/卡包 | `EP5MODS` 桥接（`ep5studio/native_card.py`、`tools/build_native_card.py`）、33³ 预览、CRLF 清单、原子发布、`verify_native_card.py` 独立校验 | `tests/test_native_card_bridge.py`、`docs/EP5_DEPLOYMENT.md` |

要点：

- arena 仍是 4,096 B（资产插件 3,072 B、无资产插件 1,024 B、32 B 对齐）。默认部署的 Film 只用 grain-only 变体，**不打包 full 空间 FX**。
- 冻结启动语法限制模块名 5–12 字符，所以 Film 的卡上文件名是 `GRAIN.E5P`（构建产物仍叫 `FILM_GRAIN.ep5p`）。
- 卡包结构、切换与恢复见[部署文档](EP5_DEPLOYMENT.md)；证据写法见[验证模板](verification/README.md)。
- 统一回归入口：`python -X utf8 tools/run_plugin_tests.py --tier 0 --out build/evidence/tier0.json`（宿主）、`python -X utf8 tools/run_plugin_tests.py --tier gui --out build/evidence/gui.json`（Tk 卡包对话框，无显示记 `blocked`）与 `wsl --exec python3 tools/run_plugin_tests.py --tier 1-3 --out build/evidence/tier123.json`（C/MN103 模型）。缺工具链时记录 `blocked`，不伪装成 skip；LUT 插件 C 契约与 plugin ABI 用例属于 tier 1。

仍未闭合、不得跨越的差距：真实 ISP 打包/范围/色度位置、缓存与 DMA 可见性、全幅墙钟与连拍间隔、栈高水位、正常退出与官方恢复。全部报告保持 `installable=false`、`camera_ready=false`、`physical_camera_test=false`。
