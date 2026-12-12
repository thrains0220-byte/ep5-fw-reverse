# E-P5 1.8 照片选表与录像共用范围

在奥林巴斯 E-P5 原厂 1.8 镜像中，有两张亮度表与 E-M10 v94 作者公布的原厂表逐字节吻合。人像模式的对比度 −1 和 +1 各有一个可单独辨认的选表分支。浓郁色调 II 则涉及照片和录像共用的颜色处理。以下结果均可离线复查，尚待 E-P5 用修改后的参数拍出全尺寸 JPEG。

## 参照项目

- 松下初代 S5 / S5D 的 Luminol 面向官方固件 2.90。作者报告 17³/33³ LUT 可以影响取景和静态 JPEG，并给出 24 MP 单张约 450 ms 的本机测试值。配套 LumixTool 的 0.5.0 版本记录还记载了静态 JPEG 通道并发处理的修正。E-P5 的拍摄耗时、连拍和录像效果仍需分别测量。[Luminol](https://github.com/LumiMod/Luminol) · [LumixTool 0.5.0](https://github.com/LumiMod/Lumix_Tool/releases/tag/v0.5.0)
- 奥林巴斯 E-M10 Mark I 1.4 的 v94 把 LUT 拟合成矩阵、分通道曲线和亮度表。作者明确标出测试用机只有一台。公开样张用同一份 RAW 在机内重新显影，以相机嵌入的原始预览作对照，公开版已缩小并移除元数据。此处用其固定版相机模型的四个 SHA-256 指纹作为独立依据。[v94 发布说明](https://github.com/Meghnus/om10mi-mods/releases/tag/v94) · [固定版本的色彩模型](https://github.com/Meghnus/om10mi-mods/blob/84d4f36365270a9393d0b46b8beeae44a8e3491d/looktool/lookbuild/camera.py) · [样张来源](https://github.com/Meghnus/om10mi-mods/blob/v94/docs/samples/README.md)

## 人像模式与对比度

审计输入为官方 E-P5 1.8，容器 SHA-256 为 `cc59a4e13b3bf6c46405bd396975cb9c93a7634b7a4a36822259b1fc498b5cfd`。四个分区内每个能容纳 512 字节的起点均参与匹配，包括奇数偏移，共检查 44,824,324 个窗口。下表偏移均相对于解码后的第 0 分区起点。

| E-M10 的参照表 | E-P5 命中偏移 | 解释 |
| --- | --- | --- |
| T2 Muted | `0x347ea0`、`0x3492a0` | 同一内容有两个存储位置，单凭表内容无法区分机身菜单项。 |
| T2 Portrait | `0x349ca0` | 连续五张表中的中间一张。机身普通分支还读取模式和对比度。 |
| T1、T2 Natural/Vivid | 各 0 处 | 未命中这些特定的 E-M10 数据。E-M10 的 Natural 和 Vivid 本身共用参照指纹。 |

E-P5 原厂日志把图像参数结构 `+91` 标为 `ucColor`，把 `+85` 标为 `chContrast`。普通路径读取 `ucColor` 的 1 至 4，并以对比度的有符号值选表。模式 4 的偏移量是 0。其默认表与上游人像表相同，ExifTool 对 E-P5 所用 Olympus MakerNote 编号 4 的解释也是 Portrait。模式 4 的 −1 和 +1 两表在全部四分区分别只有一处 32 位地址字面引用。该统计无法排除间接访问或特殊模式回落到普通设置。[Olympus 标签定义](https://github.com/exiftool/exiftool/blob/master/lib/Image/ExifTool/Olympus.pm)

| 有效对比度 | 第 0 分区表偏移 | 表中横坐标 0 / 64 / 128 / 192 / 255 处的十位输出 |
| --- | --- | --- |
| −1 | `0x349aa0` | 0 / 324 / 561 / 781 / 1023 |
| 0 | `0x349ca0` | 0 / 305 / 566 / 802 / 1023 |
| +1 | `0x349ea0` | 0 / 277 / 569 / 827 / 1023 |

特殊选择值 9、13、55、129、133 直接返回同一张人像 0 表。这解释了为什么覆盖中间一张可能改变几个场景，而 −1 和 +1 更适合单项试验。原厂静态拍摄准备和回看准备中均能找到到选表函数的条件调用，其中一条明确要求另一参数等于 7。普通人像快门到最终 JPEG 编码的完整路径和机内实拍结果仍待验证。

E-M10 v94 为其自建风格槽生成 T3 数据，每通道有 8 个首尾相接的十位线段，三通道共 192 字节。检查 E-P5 四个分区，满足同一编码和连续性约束的完整单通道为 0 个。E-P5 仍可能在运行时生成曲线或使用其他编码。现有证据能定位上述亮度表，尚不能把 E-M10 的独立三通道曲线移植到 E-P5 普通照片模式。[v94 曲线存储格式](https://github.com/Meghnus/om10mi-mods/blob/v94/looktool/lookbuild/slots88.py)

## 浓郁色调 II 的菜单和模式号

原厂主分区有两份重复的菜单映射，运行地址分别为 `0x7edac9d4` 和 `0x7edadf20`。每项包含一个内部编号和一个语言资源编号。对照同一固件内的英文组 8 和简体中文组 2，可直接读到以下名称。

| 内部基础模式 | 语言项 | 英文 | 简体中文 |
| --- | --- | --- | --- |
| 70 | 67 | Pop Art | 浓郁色调效果 |
| 69 | 68 | Soft Focus | 柔焦效果 |
| 73 | 69 | Pin Hole | 针孔相机效果 |
| 91 | 63 | Gentle Sepia | 柔和怀旧 |

浓郁色调的带图标菜单项 597 还同时包含 `@A03F@Pop Art` 与 `@A03F@浓郁色调效果`。原厂 REC 照片路径将设置及变体送入选择器，设置 100 在变体 1 返回 70，变体 2 返回 102，并把结果写入本次拍摄参数。由实际菜单记录中 70 的名称可以确认两者属于 Pop Art。说明书第 31 页说明了机内选择艺术滤镜变体的方法。验收时可以再读原始 JPEG 的 MakerNote ArtFilter，ExifTool 将 2 和 16 分别解释为 Pop Art 和 Pop Art II。这里的 EXIF 值、REC 设置号和内部处理号各有自己的编号。[E-P5 手册，第 31 页](https://learnandsupport.getolympus.com/sites/default/files/media/files/2018/04/E-P5_INSTR_MANUAL_EN.PDF#page=31) · [ExifTool 的 ArtFilter 枚举](https://github.com/exiftool/exiftool/blob/master/lib/Image/ExifTool/Olympus.pm)

**录像可能同时使用 102 和 103。** MOV 分支在变体 2 时按基础号分派，70 返回 102，79 返回 103。返回值写进录像处理状态，调用端有原厂 `[MOV]` 和 `[MOV_ART]` 日志。这比仅观察两个编号共用矩阵更能说明录像可能受到影响。现有结果不能确定实时取景、已存 JPEG 的普通回放或 RAW Data Edit 是否直接使用 103。

## 实拍边界与复核

两次 SD 备份按整文件 SHA-256 去重，共有 74 个 ORF 和 81 个 JPEG。ORF 中没有人像样张。JPEG 中有一个原厂版本号 1.8 的全尺寸人像样张 `PA240006.JPG`，尺寸 4608 × 3456，标准渐变、自动白平衡，对比度、锐度和饱和度均为 0。它可用于查看原有色调。它不含新的 LUT，也不能提供同场景的 −1、+1 或浓郁色调 II 对照。

机内可对一份 ORF 使用回放菜单的 RAW Data Edit → Current，分别生成各设置下的 JPEG，消除两次曝光和主体移动造成的差异。直接按快门保存的 JPEG 应另做对照，并保留机身原始文件和各自的滤镜、对比度元数据。录像影响需使用实录文件核对。[E-P5 手册，第 71 页](https://learnandsupport.getolympus.com/sites/default/files/media/files/2018/04/E-P5_INSTR_MANUAL_EN.PDF#page=71)

在仓库根目录运行以下命令即可重建 UTF-8 审计报告。脚本复核原厂文件哈希并读取各分区，此步骤不需要连接相机。

```powershell
python tools/audit_picture_color.py data/ep5-stock/OLY_E_108_1800_0000_0000.BIN --out build/ep5-picture-looks-20261208/picture-color-evidence.json
python -m unittest discover -s tests -p test_audit_picture_color.py -v
```
