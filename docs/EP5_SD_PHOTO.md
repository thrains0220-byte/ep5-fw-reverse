# 从 SD 选片到全尺寸照片

## 2026-12-02 · 33³ 色表的读卡和拍摄验证

卡包编辑器新增 `--grid-size 33`。33³ 原表保留 35,937 个 RGB 节点，使用 215,622 字节的 RGB16 数据，文件头另外占 24 字节。读卡器依据文件头检查网格、缓冲容量、完整长度和 CRC，成功读完后才发布；拍摄时锁定的色表同时携带网格尺寸。17³ 和 33³ 可共用一个风格组。现有 17³ 缓冲区遇到大表会在读取像素数据前返回错误。两个 33³ 预载缓冲合计需要 431,244 字节，有色轮调整时还要一张工作表。这些容量需要在相机上实测。

以下命令使用原有的 Caduceus 参考素材，在新目录生成开发卡包。解压到普通目录即可通过 `tools/render_sd_photo.py` 对照实拍 JPEG。首次命令依赖本机的固定版本参考库，缺少时可加 `--fetch-reference`。

```powershell
python tools/export_recipe_color.py --cube-size 33 --look Portra400 --out build/photo33
python tools/custom_sd_card.py build/photo33/EP5-Portra33-data.zip --card looks/EP5-Personal-32-FX2.zip --grid-size 33 --replace-srgb-cube 1 12 P400HQ=build/photo33/Portra400-Tone.cube
```

用官方 1.8 的历史原片 `PB130088.JPG`、第一组的 `P400HQ` 和解压后的真实卡目录运行主机驱动，得到 4608×3456 图像，编码前模型帧 SHA-256 为 `bdac2f36fd9dce119009811ec697f1ec44643a5d8cf10c17538def6db53f8563`。机身尚未运行本次构建。普通拍摄入口、原生帧的交接、实际菜单与可恢复安装仍待真机验证。

2026-11-21。32 款数据包在电脑上从同一张 E-P5 Natural JPEG 生成了 32 个不同的全尺寸结果。菜单、读卡、拍摄、色轮与颜色预览组件已经用 E-P5 的 MN103 工具链编译。已有真机记录覆盖固定柔彩 RC2 和机主验收过的固定七槽版本。通用 SD 版的相机菜单和实际拍摄仍待接入与验证。

## 这次拍摄测试实际经过哪里

1. 将原厂 Natural JPEG 解码一次，转换为 4608×3456 的全范围 Y0/Cb/Y1/Cr 测试帧。所有风格共享这同一输入。
2. 用 C 菜单控制器处理分组、列表、强度、确认、两次返回。用文件工作线程读所选组的索引、17³ RGB16 色表和纹理配方。预载与拍摄分别持有各自需要的状态。
3. 快门时核对卡、组、所选风格及其版本，锁定对应色表。拍摄核心可合成十二色区调整，再进行基础色调和纹理处理。零强度原样通过。错误色表回退，处理中途取消只释放资源，不输出半张图像。
4. 每款都处理完整 15,925,248 像素。保存 Gold、Portra、Velvia、CineStill、Atrophy 和森山风样片，并读回尺寸与 EXIF 配方。其余结果保存全帧哈希和缩略图。全尺寸同源对照与个人原片只保存在本机。

本次输入已经是 JPEG，只能评估这张照片的色彩、纹理与细节，原始高光余量、传感器色域和机身编码损失仍需用真实拍摄判断。三款黑白分别使用高、中、低的颗粒设定。FX2 为 Atrophy 增加局部清晰度，32 个输出与上一版逐一对比，只有 Atrophy 的全帧哈希改变。预览显示颜色和色轮变化，纹理在照片阶段处理。[本次逐款结果](ep5-personal32-fx2-receipt.json)

从已解压的卡目录显影时，菜单会自动读取当前组和菜单槽保存的十二色区设置。重新启动显影程序仍能取得相同像素。损坏或与色表身份不符的调整会被忽略。已取得有效原帧、尚未写入任何像素时，若色轮或纹理缺少工作内存，拍摄核心会交回完整原帧。中途取消则丢弃已改过的帧。

## 使用和复现

仓库 [looks 目录](../looks/) 提供 29 款和 32 款数据包，并保留此前的 FX 格式。下面的 Windows 命令使用 Python、NumPy、Pillow，以及带 C 编译器的 WSL。将 `natural.jpg` 换成自己的 sRGB 照片。重新跑对照时会在指定输出目录写入样片，宜使用独立目录。

```powershell
python tools/audit_sd_photo.py natural.jpg looks/EP5-Personal-32-FX2.zip build/my-comparison
Expand-Archive -LiteralPath looks/EP5-Personal-32-FX2.zip -DestinationPath build/example-card
python tools/render_sd_photo.py natural.jpg build/example-card Gold build/example-Gold.jpg
python tools/render_sd_photo.py natural.jpg build/example-card 森山黑白 build/example-BW.jpg --bank 3
```

Windows 使用者可以在 Studio v2 点「编辑 SD 卡包…」完成添加或替换。命令行同样可直接编辑仓库附带的 ZIP。输入应明确为显示 sRGB 到显示 sRGB 的归一化 3D LUT。电影 Log 转换表需要先匹配输入。以下依次列出全部槽位、给第三组空位加风格、仅替换第一组的第 12 项。每次另存到新 ZIP。[Windows 使用说明](STUDIO_V2_GUIDE.md)

```powershell
python tools/custom_sd_card.py --card looks/EP5-Personal-32-FX2.zip --list-slots
python tools/custom_sd_card.py build/My-looks.zip --card looks/EP5-Personal-32-FX2.zip --add-srgb-cube "旅拍=D:\LUT\Travel.cube"
python tools/custom_sd_card.py build/My-gold.zip --card looks/EP5-Personal-32-FX2.zip --replace-srgb-cube 1 12 "暖金=D:\LUT\WarmGold.cube"
```

目标构建在 WSL 运行 `python3 tools/check_photo_core.py`。加入菜单色表状态后，18 个模块链接的 `text` 段为 27,240 字节，无未解析符号。输出为可重定位的目标文件。

## 从按下快门到交给 JPEG 编码器

上一版在显影时才索取色表。如果按下快门后立即切换风格，文件任务可以在显影开始前撤下之前的色表，那张照片便会意外回到原色。现在快门任务在 `ep5_capture_begin` 取得当时已就绪的色表，复制强度、色轮和纹理设置。即使随后切组或换卡，拍摄仍持有原来的表。按下时尚未读好色表则保留这张的原色。显影期间不从卡上读文件。

拍摄任务需要随本张照片传回同一个标识。`ep5_capture_ready` 只处理第一次匹配的完成通知。原厂任务继续占有画面时，它保留处理权。交出画面后，模块检查尺寸和有效范围，再决定提交给编码器或丢弃。拍摄任务在发送前取消时可以归还色表。发送后的等待失败进入 `ep5_capture_art_wait` 的待收尾状态，释放色表，禁止复用拍摄序列。机身桥须在收到本次终止回复并完成原厂清理后再复用共享 packet。

主机的 5 项 SD 成片回归与 1 项取景对照均通过。用快门锁定后的版本重新显影同一张 Natural 原片，32 款分别与原有 FX2 基线逐像素一致，各款的全帧哈希彼此不同。零强度的缓冲与输入逐字节相同，所有风格都释放了色表。[逐款基线](ep5-personal32-fx2-receipt.json)

另在 MN103 指令模型中直接执行快门代码，分别验证换卡后保留原风格、帧到达前取消、原厂保留画面，以及编码器拒收已显影画面。四项均检查了返回值、提交与丢弃次数、实际像素和行间填充。测试中的帧和编码器由夹具提供。机身取景、原生帧格式和真正的 JPEG 编码仍需另行验证。

```powershell
python -m unittest discover -s tests -p test_sd_photo.py -v
wsl -e python3 -m unittest discover -s tests -p test_mn103_shot.py -v
wsl -e python3 -m unittest discover -s tests -p test_film_preview.py -v
```

## 距离机内直出

当前有两个具体的硬件缺口。真实 ART 界面还需要在菜单中将选组、重绘、半按快门及退出交给对应的原厂任务，排除之前的黑屏和无法关机。拍摄时还需要确认 ISP 完成写入、CPU 可以独占目标缓冲以及原厂 JPEG 编码开始读取的时刻。现有模型已找到全幅缓冲，原厂 CPU 绘图路径也有 YUYV 证据，但会话内没有这台相机的 ISP 原生像素转储或缓存交接记录。

拿到有明确来源的像素文件和同帧 JPEG 后，可用[同帧像素比对](EP5_CAPTURE_FRAME_COMPARE.md)核实字节排列、范围及颜色矩阵。这个检查不能判断 CPU 与 JPEG 编码器的缓存交接时刻。

这两处接通后，在第二组选择一个该组独有的名字，确认能退出、半按和关机。再用同一份 ORF 比较关闭、恒等、零强度和 Gold，实拍全尺寸 JPEG＋同号 ORF，核对四角、灰阶、强饱和色、写卡时间以及正常关机。目录里没有新可刷固件。操作与其余功能见[机身控件核查](EP5_CAMERA_CONTROLS.md)、[取景](EP5_COLOR_PREVIEW.md)、[色轮](EP5_WHEEL_EDITOR.md)和[纹理](EP5_FILM_FX.md)。
