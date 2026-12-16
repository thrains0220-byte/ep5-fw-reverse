"""The one card-root document set: READ-ME.txt and READ-SD-UPDATE.txt.

Both the delivery packer (`tools/package_ui_candidate.py`) and the interim
container builder (`tools/build_native_core_trial.py`) render these functions,
so a package cannot ship two stories.  W20: the delivered image renames three
stock ART entries in place (language-block UTF-16 equal-length replacement).
The old W18 "press OK first, open the menu, publish slot 58" explanation is
obsolete for this image and is not repeated here.
"""
from .card_package import CARD_IMAGE, RAW_BYTES, RECOVERY_IMAGE

RAW_SIZE = format(RAW_BYTES, ",")


def read_me(installer_sha256, recovery_sha256):
    return (
        "E-P5 1.8 ART 改名 + LUT 选择实验包 · 卡根说明（W20，2026-12-14）\n"
        "========================================================\n"
        "证据等级：model-verified。installable=false、camera_ready=false、\n"
        "physical_camera_test=false。本包没有在机身上安装、启动、拍摄或恢复过；下面写的\n"
        "是“按仓库里的模型与字节证据该怎么做”，不是“已经验证可用”。未完成\n"
        "READ-SD-UPDATE.txt 里的实拍验收前，不要把它当日常使用的固件。\n"
        "\n"
        "一句话回答\n"
        "--------------------------------------------------------\n"
        "刷完开机，进原厂 ART 列表，应当直接看到三个条目显示为 LUT1 / LUT2 / LUT3\n"
        "（原 Pin Hole / Soft Focus / Dramatic Tone）；不需要按 OK 开菜单，不需要发布页面，\n"
        "也不需要进设置页。名称来自语言字符串表等长替换（条目数仍 2317、指针与图标前缀\n"
        "不变），所以原厂列表自己会画出新名字。选中这三个条目时，交付镜像里的 CORE 按当前\n"
        "ART 模式选择对应 LUT 槽，LUT 插件复用卡上同一个 33³ 规格资产里的三张现有 17³ 表：\n"
        "LUT1=Reala（原 Pin Hole）、LUT2=Astia（原 Soft Focus）、LUT3=Gold（原 Dramatic Tone）；\n"
        "其它 ART 条目与普通拍摄保持原厂路径。\n"
        "\n"
        "一、包里有什么，哪些要放到卡根\n"
        "--------------------------------------------------------\n"
        "解压后，把下面这些原样放到卡根 X:\\（目录层级不要改）：\n"
        "  X:\\DCOLYMP\\E1089999.BIN            {raw} 字节，原始镜像，头 4F 45 10 80\n"
        "  X:\\EP5MODS\\CORE.BIN                每次开机读取的卡上核心\n"
        "  X:\\EP5MODS\\LUT.E5P                 LUT 插件（按当前 ART 槽选表）\n"
        "  X:\\EP5MODS\\L0000001.LUT            33³ EP5LUT01 容器（内含三张现有 17³ 表，215,646 B）\n"
        "  X:\\EP5MODS\\LIST.TXT                名单，决定加载哪个插件\n"
        "  X:\\READ-ME.txt                     本文件\n"
        "  X:\\READ-SD-UPDATE.txt              更新与验收步骤\n"
        "  X:\\SHA256SUMS                      每个卡文件的 SHA-256\n"
        "  X:\\先读.txt                        包级说明与验收清单\n"
        "RECOVERY\\ 也可以整个拷到卡根，相机不会读它：\n"
        "  X:\\RECOVERY\\E1089999.BIN.recovery   {raw} 字节，官方 1.8 原样镜像\n"
        "恢复用的是另一张卡：只放 X:\\DCOLYMP\\E1089999.BIN（把 .recovery 改名为\n"
        "E1089999.BIN），不要和 EP5MODS 放在同一张卡上。\n"
        "\n"
        "二、先核对，再上机\n"
        "--------------------------------------------------------\n"
        "1. DCOLYMP\\E1089999.BIN 必须是 {raw} 字节，SHA-256\n"
        "   {installer}\n"
        "   如果它是 15,490,568 字节、或者文件头是 PK（50 4B 03 04），那是压缩外壳，\n"
        "   不能复制到卡上。出现就说明你拿的不是本包的卡镜像。\n"
        "2. RECOVERY\\E1089999.BIN.recovery 同样是 {raw} 字节，SHA-256\n"
        "   {recovery}\n"
        "3. 其余文件逐个对照 SHA256SUMS（Windows：Get-FileHash <文件> -Algorithm SHA256）。\n"
        "4. 电池充满，用备份卡，先备份照片和设置。\n"
        "\n"
        "三、安装（原厂 SD 更新入口）\n"
        "--------------------------------------------------------\n"
        "1. 关机、插卡。\n"
        "2. 按住 OK 再打开电源，进入原厂 SD 更新。\n"
        "3. 更新中 AF 辅助灯常亮。常亮期间不可关机、断电、拔卡或取电池——\n"
        "   中途断电就是砖，只能靠恢复卡，而且不保证救得回来。\n"
        "4. 原厂成功路径是常亮之后转为约每秒两次的均匀闪烁，表示在等电源开关；\n"
        "   这时把开关拨到 OFF，等至少 5 秒，再松开 OK，然后正常开机。\n"
        "5. 如果一开始就快闪、成组闪、或长时间常亮不动，不要按“成功”处理：\n"
        "   保持供电，记录灯态，按 READ-SD-UPDATE.txt 的故障段处理。\n"
        "\n"
        "四、看名字与选择 LUT（不需要菜单键）\n"
        "--------------------------------------------------------\n"
        "1. 安装完成后正常开机，直接进入原厂 ART 设置页；不需要先按 OK 开菜单，\n"
        "   也不需要打开任何设置页或菜单桥。\n"
        "2. 列表中原本的 Pin Hole、Soft Focus、Dramatic Tone 三个条目应显示为 LUT1、\n"
        "   LUT2、LUT3（简体/繁体中文列表都改了；带图标的列表项保留原厂图标前缀）。\n"
        "3. 用原厂按键选中 LUT1 / LUT2 / LUT3 时，CORE 按当前 ART 模式选择对应 LUT 槽，\n"
        "   插件从卡上 L0000001.LUT 容器选择对应现有 17³ 表：LUT1=Reala、LUT2=Astia、\n"
        "   LUT3=Gold（LUT1 的 Pin Hole I/II/III 变体都使用同一槽）；其它 ART 条目保持\n"
        "   原厂行为。表来自现有 Caduceus29 资产，没有新造颜色效果。\n"
        "4. 若名字仍是原厂名称，先确认安装的是本包镜像（核对上面的 SHA-256），并记录\n"
        "   当前系统语言；不要反复刷写。\n"
        "\n"
        "五、出问题与回退\n"
        "--------------------------------------------------------\n"
        "1. 花屏、半画、按键无响应：断电重启，换官方 1.8 恢复卡走原厂 SD 更新入口恢复。\n"
        "2. 只想停用业务插件：关机后移走 EP5MODS 即可（只停卡上插件）；镜像里的语言表\n"
        "   改名仍会保留，要完全回到原厂名称必须用官方 1.8 恢复卡恢复。\n"
        "3. 恢复入口也进不去时，恢复镜像和 USB 线都不保证能救；不要继续通电折腾。\n"
        "4. LUT 颜色、Film 效果、JPEG/RAW 成片、缓存、退出与耗时都没有真机证据；\n"
        "   未完成实拍验收前，本包不是可日常使用版本。\n"
        "5. 不推送、不连相机；是否试用由持卡人自己决定。\n"
    ).format(raw=RAW_SIZE, installer=installer_sha256, recovery=recovery_sha256).encode("utf-8")


def read_sd_update():
    return (
        "E-P5 SD 更新与验收步骤（W20，与本包 SHA256SUMS 配套）\n"
        "=====================================================\n"
        "硬要求：DCOLYMP/E1089999.BIN 必须是 {raw} 字节的原始镜像，头 4F 45 10 80，\n"
        "        不是 15,490,568 字节的压缩外壳。复制后回读字节数再上机。\n"
        "\n"
        "1. 备份：机身是 Olympus PEN E-P5、基线 1.8；备份照片和设置，电池充满。\n"
        "2. 放文件：把 EP5MODS\\、DCOLYMP\\ 放卡根；READ-ME.txt、READ-SD-UPDATE.txt、\n"
        "   SHA256SUMS、先读.txt 也放卡根。RECOVERY\\ 可以留着，相机不读它。\n"
        "3. 核对：X:\\DCOLYMP\\E1089999.BIN 回读必须是 {raw} 字节，SHA-256 与 READ-ME.txt\n"
        "   一致；用 Get-FileHash X:\\DCOLYMP\\E1089999.BIN -Algorithm SHA256。然后安全弹出。\n"
        "4. 更新：关机插卡，按住 OK 打开电源。灯常亮期间不可关机、断电或取卡。\n"
        "   成功路径是常亮后转为约每秒两次的均匀闪烁，这时把电源开关拨到 OFF，\n"
        "   等至少 5 秒，松开 OK，再正常开机。\n"
        "5. 灯态异常：开始就快闪、成组闪或长时间常亮不动，不按成功处理；保持供电，\n"
        "   记录灯态。仓库依据 docs/UPDATE_LED.md；这些灯态来自原厂更新程序与历史记录，\n"
        "   不是本版本启动通过的证明。\n"
        "6. 看名字与选 LUT：开机后直接进入原厂 ART 设置页，不需要先按 OK 开菜单；应看到原\n"
        "   Pin Hole / Soft Focus / Dramatic Tone 三个条目显示为 LUT1 / LUT2 / LUT3。\n"
        "   选中 LUT1/LUT2/LUT3 分别选择 Reala/Astia/Gold 三张现有 17³ 表；其它 ART 条目\n"
        "   保持原厂行为。\n"
        "7. 试拍：ART 针孔 I、对比度 0、sRGB、4:3、最大尺寸 JPEG 或 RAW+JPEG、ISO200 基线、\n"
        "   处理阶段 0；检查完整 4608×3456 主 JPEG、同号 ORF、边缘及彩色色块，并与\n"
        "   同源中性显影对照。预览和机内回看不等于主 JPEG 通过。\n"
        "8. 恢复：机身仍能进入 SD 更新入口时，用另一张只放 DCOLYMP\\E1089999.BIN 的卡\n"
        "   （来自 RECOVERY\\E1089999.BIN.recovery，改名即可）走同一原厂流程恢复 1.8；\n"
        "   镜像里的改名随官方恢复消失。移走 EP5MODS 只停业务插件，不删除镜像内改名。\n"
        "   确认原厂菜单、Natural/针孔 I 成片和退出行为；恢复入口也进不去时不保证救砖。\n"
        "\n"
        "本包只交付实验候选；机身启动、缓存、ISP 颜色、保存、退出、耗时与恢复都要有\n"
        "实拍证据后，才能标记为可日常使用版本。\n"
    ).format(raw=RAW_SIZE).encode("utf-8")


def container_read_me(image_sha256, recovery=False):
    """README for the intermediate trial/recovery ZIPs (never a card file)."""
    if not recovery:
        body = (
            "E-P5 Core + Plugins 实验容器（W20）\n"
            "==================================\n"
            "本 ZIP 只是分发容器；相机不认 ZIP。解出 DCOLYMP/E1089999.BIN 后，把那个\n"
            "44,826,624 字节、头 4F 45 10 80 的原始镜像原样复制到卡根。\n"
            "如果卡上出现 15,490,568 字节或 PK 开头的 E1089999.BIN，那是把容器本身复制\n"
            "过去了，更新灯会常亮不闪；删掉重来。\n\n"
            "安装：关机插卡，按住 OK 开电源进入原厂 SD 更新；灯常亮期间不可断电。\n"
            "看名字：开机直接进原厂 ART 设置页，应看到 LUT1/LUT2/LUT3，不需要按 OK 开菜单。\n"
            "完整步骤见解压后的 READ-SD-UPDATE.txt 与 READ-ME.txt。\n"
        )
    else:
        body = (
            "E-P5 官方 1.8 原样恢复容器（W20）\n"
            "==================================\n"
            "本 ZIP 只是分发容器；相机不认 ZIP。恢复时把解出的 DCOLYMP/E1089999.BIN\n"
            "（44,826,624 字节，头 4F 45 10 80）单独放到一张空白卡的卡根，\n"
            "不要和 EP5MODS 放在同一张卡上。\n"
            "流程：关机插卡，按住 OK 开电源进入原厂 SD 更新；灯常亮期间不可断电；\n"
            "成功路径转为约每秒两次均匀闪烁后把开关拨到 OFF，等 5 秒再松开 OK。\n"
            "恢复入口也进不去时不保证救砖。\n"
        )
    return (body + "\n镜像 SHA-256：%s\n" % image_sha256).encode("utf-8")


def recovery_steps():
    return (
        "E-P5 官方 1.8 恢复步骤（W20）\n"
        "1. 单独拿一张空白卡，只放 DCOLYMP/E1089999.BIN（44,826,624 字节原始镜像）。\n"
        "2. 关机插卡，按住 OK 开电源进入原厂 SD 更新；灯常亮期间不可断电。\n"
        "3. 常亮后转为约每秒两次均匀闪烁时，把电源开关拨到 OFF，等至少 5 秒，\n"
        "   松开 OK，再正常开机。\n"
        "4. 确认原厂菜单、Natural/针孔 I 成片和退出行为。\n"
        "5. 更新入口也进不去时，恢复镜像和 USB 线都不保证能救。\n"
    ).encode("utf-8")
