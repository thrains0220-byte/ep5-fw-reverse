"""The one card-root document set: READ-ME.txt and READ-SD-UPDATE.txt.

Both the delivery packer (`tools/package_ui_candidate.py`) and the interim
container builder (`tools/build_native_core_trial.py`) render these functions,
so a package cannot ship two stories.  W19: the W16-era READ-ME ("no surface,
the menu is invisible") and the 2026-12-08 READ-SD-UPDATE are gone; the text
below is the only one.

The documents say what is proven and what is not: model-verified only,
installable/camera_ready/physical_camera_test false, and no claim of everyday
use.
"""
from .card_package import CARD_IMAGE, RAW_BYTES, RECOVERY_IMAGE

RAW_SIZE = format(RAW_BYTES, ",")


def read_me(installer_sha256, recovery_sha256):
    return (
        "E-P5 1.8 机内 UI 实验包 · 卡根说明（W19 修正版，2026-12-14）\n"
        "========================================================\n"
        "证据等级：model-verified。installable=false、camera_ready=false、\n"
        "physical_camera_test=false。本包没有在机身上安装、启动、拍摄或恢复过；下面写的\n"
        "是“按仓库里的模型证据该怎么做”，不是“已经验证可用”。未完成 READ-SD-UPDATE.txt\n"
        "里的实拍验收前，不要把它当日常使用的固件，也不要对别人说它可日常使用。\n"
        "\n"
        "一、包里有什么，哪些要放到卡根\n"
        "--------------------------------------------------------\n"
        "解压后，把下面这些原样放到卡根 X:\\（目录层级不要改）：\n"
        "  X:\\DCOLYMP\\E1089999.BIN            {raw} 字节，原始镜像，头 4F 45 10 80\n"
        "  X:\\EP5MODS\\CORE.BIN                每次开机读取的卡上核心\n"
        "  X:\\EP5MODS\\LUT.E5P                 LUT 插件\n"
        "  X:\\EP5MODS\\L0000001.LUT            17³ 色表（29,502 字节）\n"
        "  X:\\EP5MODS\\LIST.TXT                名单，决定加载哪个插件\n"
        "  X:\\READ-ME.txt                     本文件\n"
        "  X:\\READ-SD-UPDATE.txt              更新步骤\n"
        "  X:\\SHA256SUMS                      每个卡文件的 SHA-256\n"
        "  X:\\先读.txt                        包级说明与未证清单\n"
        "RECOVERY\\ 也可以整个拷到卡根，相机不会读它：\n"
        "  X:\\RECOVERY\\E1089999.BIN.recovery   {raw} 字节，官方 1.8 原样镜像\n"
        "RECOVERY 里的那份是“另一张卡”用的恢复镜像，不参与这次安装：拿一张空白卡，\n"
        "只放 X:\\DCOLYMP\\E1089999.BIN（把 .recovery 改名为 E1089999.BIN），\n"
        "不要和 EP5MODS 放在同一张卡上。\n"
        "\n"
        "二、先核对，再上机\n"
        "--------------------------------------------------------\n"
        "1. DCOLYMP\\E1089999.BIN 必须是 {raw} 字节，SHA-256\n"
        "   {installer}\n"
        "   如果它是 15,490,568 字节、或者文件头是 PK（50 4B 03 04），那是压缩外壳，\n"
        "   不能复制到卡上。本包不再包含这种外壳；出现就说明你拿的不是本包的卡镜像。\n"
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
        "6. 装上之后，原厂 ART 列表前 5 行的文字会被换成我们的标签；按键、成片与其它\n"
        "   界面不做改动（见第四节）。\n"
        "\n"
        "四、W19 ART 列表与卡上诊断（不用开菜单）\n"
        "--------------------------------------------------------\n"
        "1. 装机后直接进原厂 ART 设置页即可，不用先按 OK 开菜单。两条已证路径同时生效：\n"
        "   (a) Stage1 在开机第一个 FILEFGND tick 把原厂 ART 列表前 5 行的行 id 对应的\n"
        "       语言 bank 表项改成我们的 5 条 UTF-16 标签；\n"
        "   (b) UI 服务一启动就用原厂发布服务把我们的 5 行页面写进 slot 58 一次，并把\n"
        "       页面可见行 id 的 bank 表项指到同一组标签。\n"
        "2. 期望：ART 列表前 5 行显示 LUT风格 / Film胶片 / 插件 / Off / 状态；第 6 行起\n"
        "   仍是原厂条目。行 id 来自原厂记录表 0x7edf7908：a3/a4、ba/a5、bc/bb、\n"
        "   be/bd、c0/bf（每行未选/选中）。\n"
        "3. 半按快门/失焦/回放/关机与拍摄期间，bank 表项会被还原成原厂文字；下一个文件\n"
        "   tick 再改回。刚触发过释放就进列表，可能短暂看到原厂文字。\n"
        "4. 卡根会多一个诊断文件 X:\\EP5UI.STAT（Stage1 只在 FILEFGND 文件任务里用已证\n"
        "   write 入口写；按键/绘制回调不做文件 IO）。它每次只在状态变化时写，固定三行\n"
        "   C/U/Q（Q 行是 SD EP5QLUT 热换状态码）\n"
        "   （<序号> <字母> 十六进制字段）：\n"
        "     C <phase> <file_bytes> <crc_ok> <entry> <init> <mem>  ← CORE 载入结果\n"
        "     U <flags> <mount> <plugins> <ticks>                   ← UI 服务激活\n"
        "     K <bank> <base_ok> <ids> <patched> <restored>         ← bank 表项重指\n"
        "   文件不存在＝Stage1 没跑到 FILEFGND tick；只有 C 没有 U＝CORE 起来了但 UI 服务\n"
        "   没注册；K 行 n 不是 000a 或 p=0000＝bank 没就绪/重指失败；K 行 p=0001 而 ART 仍\n"
        "   是原厂内容＝列表不是用该 id 取文字或界面没重画。\n"
        "5. 本包不包含页面发布/隐藏的逐次记录；只有上面三行固定状态（C/U/Q）。\n"
        "\n"
        "五、出问题怎么办\n"
        "--------------------------------------------------------\n"
        "1. 花屏、半画、按键无响应：断电重启，换恢复卡走官方 SD 更新入口恢复到 1.8。\n"
        "2. 恢复入口也进不去时，恢复镜像和 USB 线都不保证能救；不要继续通电折腾。\n"
        "3. 想停用卡上核心：关机后移走 EP5MODS，最小 Stage1 仍在固件里。\n"
        "4. LUT 颜色、Film 效果、JPEG/RAW 成片、缓存、退出与耗时都没有真机证据；\n"
        "   未完成实拍验收前，本包不是可日常使用版本。\n"
        "5. 不推送、不连相机；是否试用由持卡人自己决定。\n"
    ).format(raw=RAW_SIZE, installer=installer_sha256, recovery=recovery_sha256).encode("utf-8")


def read_sd_update():
    return (
        "E-P5 SD 更新步骤（W19 修正版，与本包 SHA256SUMS 配套）\n"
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
        "6. 看 ART 列表：开机后直接进原厂 ART 设置页，不用按 OK 开菜单；期望前 5 行是\n"
        "   LUT风格 / Film胶片 / 插件 / Off / 状态。同卡根会生成 EP5UI.STAT 诊断行。\n"
        "7. 试拍：ART 针孔 I、对比度 0、sRGB、4:3、最大尺寸 JPEG 或 RAW+JPEG、ISO200 基线、\n"
        "   处理阶段 0；检查完整 4608×3456 主 JPEG、同号 ORF、边缘及彩色色块，并与\n"
        "   同源中性显影对照。预览和机内回看不等于主 JPEG 通过。\n"
        "8. 恢复：机身仍能进入 SD 更新入口时，用另一张只放 DCOLYMP\\E1089999.BIN 的卡\n"
        "   （来自 RECOVERY\\E1089999.BIN.recovery，改名即可）走同一原厂流程恢复 1.8。\n"
        "   确认原厂菜单、Natural/针孔 I 成片和退出行为。恢复入口也进不去时不保证救砖。\n"
        "\n"
        "本包只交付实验候选；机身启动、缓存、ISP 颜色、保存、退出、耗时与恢复都要有\n"
        "实拍证据后，才能标记为可日常使用版本。\n"
    ).format(raw=RAW_SIZE).encode("utf-8")


def container_read_me(image_sha256, recovery=False):
    """README for the intermediate trial/recovery ZIPs (never a card file)."""
    if not recovery:
        body = (
            "E-P5 Core + Plugins 实验容器（W19 重新生成的说明）\n"
            "================================================\n"
            "本 ZIP 只是分发容器；相机不认 ZIP。解出 DCOLYMP/E1089999.BIN 后，把那个\n"
            "44,826,624 字节、头 4F 45 10 80 的原始镜像原样复制到卡根。\n"
            "如果卡上出现 15,490,568 字节或 PK 开头的 E1089999.BIN，那是把容器本身复制\n"
            "过去了，更新灯会常亮不闪；删掉重来。\n\n"
            "安装：关机插卡，按住 OK 开电源进入原厂 SD 更新；灯常亮期间不可断电。\n"
            "看效果：开机后直接进原厂 ART 设置页，前 5 行应为 LUT风格 / Film胶片 / 插件 / Off / 状态。\n"
            "诊断：卡根 C:\\EP5UI.STAT 有三行固定十六进制状态（C/U/Q），读法见 READ-ME.txt 第四节。\n"
            "完整步骤见解压后的 READ-SD-UPDATE.txt 与 READ-ME.txt。\n"
        )
    else:
        body = (
            "E-P5 官方 1.8 原样恢复容器（W19 重新生成的说明）\n"
            "================================================\n"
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
        "E-P5 官方 1.8 恢复步骤（W19）\n"
        "1. 单独拿一张空白卡，只放 DCOLYMP/E1089999.BIN（44,826,624 字节原始镜像）。\n"
        "2. 关机插卡，按住 OK 开电源进入原厂 SD 更新；灯常亮期间不可断电。\n"
        "3. 常亮后转为约每秒两次均匀闪烁时，把电源开关拨到 OFF，等至少 5 秒，\n"
        "   松开 OK，再正常开机。\n"
        "4. 确认原厂菜单、Natural/针孔 I 成片和退出行为。\n"
        "5. 更新入口也进不去时，恢复镜像和 USB 线都不保证能救。\n"
    ).encode("utf-8")
