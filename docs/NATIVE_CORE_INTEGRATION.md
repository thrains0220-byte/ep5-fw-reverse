# E-P5 原厂路径与插件基座接入

2026-12-08。沿用 Luminol 的最小启动层、卡上核心、显式插件名单及公共照片服务分层。当前已将这一结构连接到 E-P5 1.8 的原厂 FILEFGND、REC、ART、JPEG 调用及释放入口，并执行生产构建的 MN103 机器码。**这是离线集成，尚不是已验收的可安装直出固件。**

参照固定版本 `25cbc6bff03b65b2700bffbaf344a11a05db210e` 的[工程指南](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/docs/DEVKIT_ENGINEERING_GUIDE.md)、[公共照片服务](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/sdk/src/s5_photo.c)与[显式插件加载](https://github.com/LumiMod/Luminol/blob/25cbc6bff03b65b2700bffbaf344a11a05db210e/core/core_main.c#L315-L329)。松下的地址、缓存映射和 NV16/NV12 像素布局没有移植到 E-P5。

## 已接入的生产代码

| 层 | 文件与作用 |
|---|---|
| Stage1 | `firmware/core/stage1.c`、`bootstrap.c`、`native_veneers.S`。保存原厂调用约定；FILEFGND 空闲时分段读取 `C:\EP5MODS\CORE.BIN`，核对版本、机型、长度和两处 CRC，清零 BSS、执行缓存维护后调用核心。核心未发布时，照片入口直接沿原厂路径运行。 |
| 卡上核心 | `native_runtime.c`。提供原厂文件、内存、同步及照片适配；启动器校验整张名单后才发布完整注册表，半加载的插件不能参与拍摄。 |
| 照片服务 | `ep5_rec.c`、`photo_core.c`。持有当前拍摄及插件，在原始 16 字节请求内替换逐拍标记，核对真实回复长度、标记、包地址和状态；同一地址的下一拍使用新标记。 |
| 独立插件 | `LUT.E5P` 私有链接 17³/33³ 内核；`MONO.E5P` 去色。插件只接收照片 API 和图像，均没有原厂挂接地址。名单顺序就是处理顺序。 |
| 目录准备 | `tools/prepare_native_core_card.py`（LUT/MONO 入口，逻辑在 `ep5studio/native_card.py`）、`tools/build_native_card.py`（LUT 17³/33³ 与 grain-only Film 卡包）与 `tools/verify_native_card.py --card`。验证核心、插件、重定位、色表、`EP5CFG01` 及容量，生成本地 `EP5MODS`、`SHA256SUMS` 和 `manifest.json`；清单固定 CRLF、名称限 5–12 字符、目录 rename 原子发布并读回 SHA-256。支持 `lut`/`mono`/两种组合顺序/`film`/`off`，以及个人 `.cube`（17³/33³）。 |

候选内存分区为 Stage1 `0x7e128010..0x7e12a000`、核心 `0x7e12a000..0x7e12f000`、插件 `0x7e12f000..0x7e130000`。链接器强制边界；构建器要求整个候选区在固定原厂 MAIN 中为空。Stage1 当前占 4,644 字节（初始 4,460；W6 的生产启动探针、上电/复位来源读取与探针调用的 save_all/restore_all 包裹增加约 520 字节）；核心初始化 13,536 字节、含 BSS 共 20,408 字节（上限 20,480，余 72 字节；W5 的启动策略、缓冲守卫与独立回退原因码增加了约 1.3 KiB）；LUT/去色插件分别 2,980/684 字节，预留 3,072/1,024 字节；grain-only Film 插件 1,752 字节，预留 3,072。它们位于原厂启动代码的复制请求范围内，但实际硬件驻留仍须单独验收。

八处补丁均先核对原厂字节：JPEG、ART 发送、等待、释放、ART 列表、REC 调用者、FILEFGND 接收以及接收超时。额外的调用者转接用于跳过原厂错误后仍会进入的 MakeImage 路径。此构建器只输出解码 MAIN 覆盖镜像和独立 Stage1，不生成升级容器。

W5 起，加载器在读取 `CORE.BIN` 前先由启动策略裁决入口与复位原因（`firmware/core/boot_policy.c`，见 [`EP5_BOOT_POLICY.md`](EP5_BOOT_POLICY.md)），核心在发布注册表前做健康检查，拍摄帧由 `firmware/core/dma_guard.c` 的状态机与整缓存行对齐约束（见 [`EP5_DMA_CACHE_CONTRACT.md`](EP5_DMA_CACHE_CONTRACT.md)）守卫。打补丁前的固件身份由 `tools/stock_identity.py` 核对完整镜像 SHA-256、机型/版本、8 个补丁点与候选区。

数据同步直接使用原厂 IRQ 保存/恢复及 `0x7e14b661` 刷新序列，避免在 FILEFGND 中带入 ART 包装器额外的调试消息调用；指令同步使用原厂 `0x7e14b601(0)`。处理器模型执行这些维护指令和地址读回，仍未模拟物理缓存。

## 拍摄和错误控制

当前功能入口限定为 CPU0 的普通 REC_IMAGE、针孔 I、全尺寸 4:3、JPEG 类型1及处理阶段0路径。3D、ISEQ、其它 ART 和其它画幅均不改请求；高处理阶段也旁路。ISO200 为已复现的阶段0基线。符合条件的 RAW 重显影可复用这一 REC 路径，不能称为只接受物理快门。文件读取和色表预载只发生在 FILEFGND 空闲阶段，拍摄回调不读卡。

原厂 REC 上下文就是父栈 `SP+16`，相当于 ART 子函数 `SP+60`；平台检查两者一致，集成探针也使用这个真实别名。原厂只在 `ctx+112==1` 时分派主 JPEG，早期探针的值0会进入 UNKNOWN file type，已修正。比例码1由原始尺寸表确定为4608×3456；它不是独立的JPEG完成开关。对比度字段由参数0x82a9经 `packet+157` 进入ART记录，原厂日志名为 `chContrast`，当前只接受零值。

原厂 Send 借用请求指针，而不是复制请求。因此 REC 的原始栈帧必须保持到生产者终止。ART 有可能在 Send 返回前已经取走请求，列表注册同时接受 RESERVED 和 WAITING 两个阶段。原厂 RAW→YC 本身不会发送成功结束，新挂接的中性回调核对最终阶段、状态及缓冲地址，再由原厂 worker 发回结束消息。

B3 单条消息最大 16 字节，正常结束消息为 12 字节。`ep5_rec_io.S` 保留原厂队列返回的实际长度，不借用会丢失长度的外层包装器；16 字节或旧标记消息不产生处理资格。已确认未发出的 `0x9a05` 可以立即结束占用。其它接收错误进入排空，在原厂 REC 自用的 delay(0) 服务后重试，直到收到匹配的终止消息；**永久丢失终止消息时会持续等待，尚无已证实的 ISP 强制取消方法。**

完成消息锁定图像地址与完整宽高。异源或几何不同的缩略图请求直接交给原厂，不能消耗主图资格；第一次合格主图处理全部插件，后续相同编码请求不再调色。原厂 `request[36]&2` 表示中间缩放，不再把它误当缩略图而跳过：LUT发生在原厂缩放前，最终JPEG尺寸仍跟随原厂设置；试拍全幅须选择最大尺寸。插件失败时跳过编码，原厂释放仍持有原 YC 分配。

## 离线证据与重现

`tests/native_core_integration_probe.c` 使用生产 Stage1、核心与独立插件，执行原厂文件包装器、IRQ/缓存维护指令、ART 返回和 REC 调用者；SD 存储、调度、ISP、B3 投递和编码器后端为显式模型。B3 路由、入队/出队、跨环复制及原厂定时等待另由 `verify_rec_io.py` 实际执行原厂内核验证。

快速集成包括核心缺失、CRC 损坏、两拍成功结束、确认未发送、生产者报错、接收失败后排空。错误值来自真实 Send/Wait 返回，沿原厂 ART 尾部进入调用者，检查 `context+90` 并执行原厂释放；不再向调用者填入预期错误码。每拍都有错误长度消息；第二拍额外接收第一拍标记，必须忽略。

全幅模式采用准备工具真正生成的 **LUT-only** 卡目录，在编码器入口逐字节检查 4608×3456 彩色测试帧与主机单次 LUT 结果相同，并区分缩略图、第一次主图和重复主图。主图请求由原厂 `0x7e3ed85c` 构造器实际执行产生，选择原厂尺寸索引8并确认缩放标志为2，验证处理发生在YC2YC之前。ISP输入仍为明确构造的YUYV，不证明实际机身会提供此布局。最新通过状态以报告为准。

最终报告保存在 `build/ep5-native-runtime-20261208/integration-v4/`。全幅检查覆盖15,925,248像素，三个编码入口分别核对缩略图原样、原厂主图请求的单次LUT和重复主图不再套表。另有33项回归、33³卡目录四组两拍收发/失败/释放验证。全部为离线证据，模型指令数不表示机身处理耗时。

```powershell
wsl --exec python3 tools/verify_native_core.py --out build/native-core-new
wsl --exec python3 tools/verify_native_core.py --out build/native-core-new --reuse-build --full-frame
wsl --exec python3 -m unittest tests.test_native_core tests.test_core_bootstrap tests.test_core_startup tests.test_rec_io tests.test_rec_queue tests.test_module_manager tests.test_native_core_card -v
```

重用构建时，工具同时检查源码和实际核心、Stage1、MAIN、ELF、插件二进制的 SHA-256。修改已构建文件会拒绝重用。卡目录中的 CRLF 名单与资产直接作为模型输入。

个人色表目录示例（从仓库根目录执行，输出目录必须不存在）：

```powershell
python -X utf8 tools/prepare_native_core_card.py --core build/native-core-new/core/CORE.BIN --lut build/native-core-new/lut.ep5p --mono build/native-core-new/mono.ep5p --cube your-look.cube --side 33 --mode lut --out build/my-native-card
```

这是本地研究目录。原厂固件不会读取这些文件，也不能把其中的 `CORE.BIN` 当作升级固件。部署、切换与恢复流程，以及“Stage1 必须先于卡包”的顺序，见[部署与恢复](EP5_DEPLOYMENT.md)。

W4 之后还有两个入口：`tools/build_native_card.py` 生成 33³ LUT 卡与 grain-only Film 卡（Film 强制走 `plugins/film/build_variant.py --variant grain`，卡上文件名 `GRAIN.E5P` + `FILM0001.CFG`），`tools/verify_native_card.py --card <卡包> --out <json>` 不需要工具链即可校验已发布的卡包（冻结清单语法、E5P1 布局/重定位/CRC、arena、`EP5LUT01`/`EP5CFG01`、SHA-256 读回）。

## 实验升级容器

`tools/build_native_core_trial.py` 可将上述已验证的八处补丁和Stage1封入独立实验升级容器，另附官方1.8原样恢复包。它要求当前源码/二进制和全幅报告匹配，并重新解析候选，核对MAIN与CPU测试覆盖镜像逐字节一致、其它三块完全不变。不会连接相机或写真实存储卡。

**格式有效的实验容器仍不是已确认可用的固件。** 本版本没有机身启动、成片、退出、缓存、恢复或耗时实测，存在无法启动且不能经普通更新恢复的风险。恢复包只在机身还能进入SD更新入口时有效。具体边界与既有原厂更新灯态见[实验说明](NATIVE_CORE_TRIAL.txt)。

## 与直接上机之间的剩余条件

1. 在 E-P5 上验证启动后的代码驻留、CPU 指令同步和编码器可见性。双地址读回只能发现字节不一致，不能代替实际缓存与 DMA 证据。
2. 对照同一曝光的全幅编码前像素及原厂主 JPEG，核定真实打包、量化范围、色度位置和生产者独占条件。当前适配仍显式使用 BT.601 全范围 YUYV 候选。
3. 验证硬件上的正常退出、恢复、JPEG/RAW+JPEG 成片和耗时。处理器指令数不等于相机秒数。

当前是关机换名单/色表的版本：没有真实换卡通知、核心热替换、机内选表菜单或取景插件服务。通用启动器已具备撤销与排空机制，真实机身事件尚未接入；不能把固定的初始介质代号 1 描述成热换卡支持。所有报告与目录均保留 `installable=false` 和 `physical_camera_test=false`。
