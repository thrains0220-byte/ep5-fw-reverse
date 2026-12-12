# E-P5 1.8 机内拍摄风格

2026 年 12 月 8 日。当前主候选在原厂静态照片处理链上改三张数据表。两种人像影调使用亮度 LUT，第三种风格通过矩阵让红色偏暖、蓝色偏青。相机继续使用原厂菜单、快门和 JPEG 编码。该组合固件已在电脑回读并检查原厂选表和矩阵运算。此版本尚无 E-P5 实拍。

## 选包与拍摄

电脑上解开[交付总包](../build/E-P5-1.8-Picture-Looks-20261208.zip)。首次尝试新版，取其中的 `E-P5-1.8-Picture-Looks-TRIAL.zip`。单独保留 `E-P5-1.8-STOCK-RECOVERY.zip`。每个内包都有对应的 BIN 指纹和完整备卡说明。安装新固件会替换机身之前的改版。使用充足电量和已备份的卡，按[本机型更新灯态和回读步骤](SD_TRIAL.txt)操作。

| 想拍的效果 | 机身操作 | 便于判断的画面 |
|---|---|---|
| 柔和影调 | P/A/S/M → 拍摄菜单 1 → 影像模式 → 人像 → 对比度 −1 | 拍黑布、灰物体与白瓷，观察暗部抬升和亮部压低。 |
| 较硬的印相影调 | 同一菜单，将人像对比度设为 +1 | 中间灰附近的层次反差增强。人像对比度 0 可作原厂对照。 |
| 暖红·青蓝 | 模式拨盘 ART → 第 1 项「浓郁色调效果」→ 向右选择 **II**。英文为 Pop Art II。 | 同画面放入红、绿、蓝物体和灰卡。红与蓝引入绿色分量。选 I 可拍原厂另一变体作参考，比较改版自身效果最好用刷前和刷后的 **同一变体 II**。 |

建议选择 4:3、最大尺寸、RAW+JPEG。核对卡里的主 JPEG 和同编号 ORF。若手头有刷前拍的 ORF，进入回放的「RAW 编辑 → 当前设置」，分别用刷前、刷后的相同模式、对比度、曝光和白平衡另存 JPEG。同源比较能排除重拍时光线变化。直接快门与回放显影需要分别看结果。回到普通 Natural 可以继续拍摄；恢复官方 1.8 使用独立恢复包。[E-P5 原厂使用手册，第 31、54、64、71 页](https://download.omsystem.com/pages/inst/ep5/manual_ep5_CHS.pdf)

## 成熟项目与 E-P5 上的取舍

| 一手资料 | 作者已做成的部分 | 在 E-P5 上怎样验证和取舍 |
|---|---|---|
| Luminol，松下初代 DC-S5/S5D 2.90 | `lut17` 在完整像素上执行 17³/33³ LUT；作者报告静态 JPEG 和取景均可用，24MP 约 450 ms/张。相关 LumixTool 0.5.0 发布记录还列出静态 JPEG 通道修复。 | 保留独立检查 JPEG、取景和重复套色的验收方法。E-P5 成片文件的 4:2:2 采样无法证明相机编码前的可写内存采用松下同一布局。松下时延也不能用于预测 E-P5。[Luminol](https://github.com/LumiMod/Luminol/tree/25cbc6bff03b65b2700bffbaf344a11a05db210e) · [LumixTool v0.5.0](https://github.com/LumiMod/Lumix_Tool/releases/tag/v0.5.0) |
| Meghnus，E-M10 Mark I 1.4，v94 | 作者将个人 `.cube` 拟合为相机可执行的矩阵和曲线，并在机身上检查拍摄与 RAW Data Edit。其模型明确区分基准显影、逐通道曲线、亮度表和矩阵。 | 由上游公开指纹出发，在 E-P5 的四个原厂分区逐窗口检索。Muted 基准表命中两次，Portrait 命中一次。T1 和共享 Natural/Vivid 基准表未命中。随后才核对 E-P5 的选表程序、共享关系和实际定点格式。[v94 实机记录](https://github.com/Meghnus/om10mi-mods/releases/tag/v94) · [上游色彩模型](https://github.com/Meghnus/om10mi-mods/blob/84d4f36365270a9393d0b46b8beeae44a8e3491d/looktool/lookbuild/camera.py) |
| db firmware 0.4.8 | 项目对 E-P5 1.8 列出红蓝互换。该版本公开机型记录将它标为 CPU 模型通过、硬件待验。作者对实时 Q-LUT 单独列出了支持机型。 | 用红蓝互换项目指出的 E-P5 矩阵消费者去查原厂选择关系，找到两张内容相同、由不同滤镜变体选用的矩阵。新版使用机身已有的表选择和乘法；原版红蓝互换功能与本次混色设计各自独立。[机型表](https://github.com/azqeurio/om-c-firmware#supported-cameras-26-profiles) · [0.4.8 发布记录](https://github.com/azqeurio/om-c-firmware/releases/tag/dbv0.4.8) |
| cmdada，E-M10 Mark I | 作者记录全尺寸照片插件的实机结果，三核黑白处理约 3.2 秒，计算较多的效果可达 16 秒。其 filmsim 将二维色度映射、亮度曲线和分离调色组合使用。 | 支持把成像算法拆成可验证的阶段。E-P5 的编码前可写全幅帧仍需自己的证据。允许拍后等待能放宽性能目标，但文件完成、退出和多次快门的时序仍需逐机型验证。[实机结果与源码](https://github.com/cmdada/em10-fw/tree/6adb3bef36239859ae3fcd94b0dbb7db6de6ffa1) |

E-P5 自身也否决了几个看似合理的方案。原厂人像对比度 0 表由其他场景共享，本版选其相邻的 −1 和 +1。硬件矩阵附近的四个选择值来自 `ucMonoFilter`，对应黑白滤镜。另一组 11 张矩阵可以追到回放 JPEG 彩度编辑，现有证据不能将它们当成普通快门的彩度设置。主候选选择独立找到的拍摄矩阵，保留了原厂两个变体各自的其它处理。

## 个人 LUT 与验证范围

自选文件接收 2³ 至 65³ 的归一化显示 sRGB `.cube`。提供色彩文件时，构建器拟合保灰 3×3 混色矩阵，与该变体的原厂矩阵合成并量化。提供影调文件时，构建器从中性灰轴提取单调亮度响应，合成到对应的 256 点工厂曲线。彩色槽与人像槽在机内分别选择。复杂的局部色相变化、按明暗分离调色、V-Log 到显示 RGB 等目标需要更完整的色彩变换。误差可在生成的 `verification.json` 中逐项查看。换入新文件要重建固件。

原厂录像分派也能选出内部模式 102/103，使用同一张彩色矩阵。选择这个滤镜拍视频时也可能出现新颜色。实际视频和取景一致性尚待验证。

当前报告使用固定随机种子的 65,536 个 RGB 样本，并单独检查中性灰及原始色表格点。默认三种风格的拟合数值仅反映显示 RGB 模型。实际 ISP 还有定点乘法、归一化、色彩空间和剪裁次序，需由机身原片校准。[E-P5 选表与共享范围取证](PICTURE_COLOR_EVIDENCE.md)

原厂初始化还会把彩色矩阵复制到共享参数记录。离线模型检查了该副本及本次合成输入的模式选择范围，其他任务实际如何使用它仍需机身验证。

在仓库根目录、备好固定版本的容器工具和官方镜像后，可重建示例。

```powershell
python tools/build_picture_tone_kit.py data/ep5-stock/OLY_E_108_1800_0000_0000.BIN --color-example --out build/my-picture-looks
```

换成自己已有的显示 sRGB 文件，可选填任一影调文件。省略的影调沿用示例。

```powershell
python tools/build_picture_tone_kit.py data/ep5-stock/OLY_E_108_1800_0000_0000.BIN --color-cube my-color.cube --minus-one-cube my-soft.cube --plus-one-cube my-print.cube --out build/my-custom-looks
```

E-P5 的带卡通用三维 LUT 仍需证明编码前的可写像素格式、帧的所有权、菜单选择以及同一次快门只处理一次，再用机身生成实际照片。现阶段，主候选执行的是内置矩阵及亮度 LUT。机身取景、录像、连拍、最终 JPEG、ORF 及该候选自身恢复均待真机验证。

## 有历史实拍依据的另一选择

若今天就要拍多种固定颜色，[SAFE-7 七风格包](../build/ep5-safe7-20261208/E-P5-1.8-Film-SAFE-7.zip)与历史机主验收的镜像哈希一致。它保留原厂艺术滤镜，例如针孔暗角和立体效果的局部模糊。另有单槽柔彩 RC2 留下最完整的逐片证据，包括 4608×3456 快门 JPEG、同号 ORF、同源显影与官方恢复。这两个版本的数据仅作既有机身验证参考。历史 FULL-7 曾导致 ART 取景黑屏。[七槽记录](CADUCEUS_COLOR_THICKENING_2026-11-14.md) · [RC2 原片取证](rc2-first-trial.json) · [恢复记录](rc2-recovery-verification.json) · [FULL-7 故障记录](NEUTRALIZATION_FAILURE.md)
