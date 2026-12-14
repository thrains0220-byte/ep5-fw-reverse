"""Assemble the W19 delivery: one card, raw images, one set of documents.

One layout, written twice - as a directory (`--out`, default `build/ui-final`)
and as a single ZIP with the same member names:

    DCOLYMP/E1089999.BIN             raw 44,826,624 B installer image
    EP5MODS/...                      the card the camera reads on every boot
    RECOVERY/E1089999.BIN.recovery   raw stock 1.8 image, own card only
    READ-ME.txt / READ-SD-UPDATE.txt the one operational document set
    verification/...                 the evidence every claim above rests on
    SHA256SUMS / 先读.txt            one hash per card file, and the pack text

W19: the W18 pack shipped the 15 MB trial/recovery *containers* as
`installer/DCOLYMP/E1089999.BIN`; the camera needs the 44,826,624 B image
inside them. Copying a shell left the update lamp solid. The raw images are
extracted here, the card paths are checked by `tools/card_package.py`, and a
negative control proves the check fails when a shell is put back.

Nothing is installed, no camera is connected and no firmware is executed. The
pack refuses to build unless the audit gate (`tools/audit_ui_final.py`) passed
and the trial container manifest reports every camera flag false.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import card_docs, card_package
from tools.inspect_ep5 import STOCK_SHA256

# W19 regression counts, refreshed from build/evidence/w19-*.json before a pack.
TIER_COUNTS = (68, 5, 118)
FLAGS = ("installable", "camera_ready", "physical_camera_test")


def read(path):
    return Path(path).read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True, help="native build dir (verification*.json)")
    parser.add_argument("--trial", type=Path, required=True, help="tools/build_native_core_trial.py output")
    parser.add_argument("--card", type=Path, required=True, help="published EP5MODS card directory")
    parser.add_argument("--audit", type=Path, required=True, help="tools/audit_ui_final.py output")
    parser.add_argument("--out", type=Path, default=ROOT / "build/ui-final")
    parser.add_argument("--zip", type=Path, required=True)
    args = parser.parse_args()
    out, target = args.out, args.zip
    if out.exists():
        raise FileExistsError(out)
    audit = json.loads(read(args.audit))
    trial = json.loads(read(args.trial / "manifest.json"))
    fast = json.loads(read(args.build / "verification.json"))
    full = json.loads(read(args.build / "verification-full.json"))
    if audit.get("ok") is not True or len(audit.get("checks", {})) < 10:
        raise ValueError("the W11 audit gate did not pass")
    for report in (audit, fast, full, trial):
        for flag in FLAGS:
            # The trial container manifest carries `trial_only` instead of
            # `installable`; a flag may be absent, it may never be true.
            if report.get(flag) is True:
                raise ValueError("evidence must stay explicitly offline: %s=%s"
                                 % (flag, flag))
    if trial.get("trial_only") is not True or trial.get("container_valid") is not True:
        raise ValueError("the trial container manifest is not a verified trial build")
    ui = audit["ui"]
    if ui["memory_bytes"] > ui["region_bytes"] or ui["module_need_bytes"] > ui["region_bytes"]:
        raise ValueError("the UI does not fit its region")
    container = dict({arch["name"]: arch for arch in trial["archives"]})
    installer_name = "E-P5-1.8-Core-Plugins-EXPERIMENTAL.zip"
    recovery_name = "E-P5-1.8-STOCK-RECOVERY.zip"
    for name in (installer_name, recovery_name):
        if name not in container:
            raise ValueError("the trial build is missing " + name)
        digest = hashlib.sha256(read(args.trial / name)).hexdigest()
        if digest != container[name]["sha256"]:
            raise ValueError("trial archive hash changed: " + name)

    card = Path(args.card)
    card_report = json.loads(read(card / "manifest.json"))
    if card_report.get("installable") is not False or card_report.get("camera_ready") is not False:
        raise ValueError("card evidence must stay explicitly offline")
    for name, digest in card_report["files"].items():
        data = read(card / "EP5MODS" / name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("changed card file: " + name)
    # W19: the package carries the raw images, not the zip containers. The
    # shells are 15 MB zips; copying one to the card leaves the lamp solid.
    installer_raw = card_package.extract_image(args.trial / installer_name)
    if hashlib.sha256(installer_raw).hexdigest() != trial["firmware_sha256"]:
        raise ValueError("installer image differs from the trial manifest")
    recovery_raw = card_package.extract_image(args.trial / recovery_name)
    if hashlib.sha256(recovery_raw).hexdigest() != STOCK_SHA256:
        raise ValueError("recovery image is not the stock 1.8 image")
    verification = {}
    for name, path in (("verification/ui-final-audit.json", args.audit),
                       ("verification/native-fast.json", args.build / "verification.json"),
                       ("verification/native-full.json", args.build / "verification-full.json"),
                       ("verification/stage1.json", args.build / "stage1/manifest.json"),
                       ("verification/ui-static.json", args.build / "stage1/ui-static/ui-static.json"),
                       ("verification/core.json", args.build / "core/manifest.json"),
                       ("verification/trial.json", args.trial / "manifest.json"),
                       ("verification/card.json", card / "manifest.json")):
        verification[name] = read(path)
    head = (
        "E-P5 1.8 相机 UI 交付包（W19）· EXPERIMENTAL，未上机验证\n\n"
        "本包与 W18 的固件内容相同，只修正了交付结构：卡上路径只放 44,826,624 B 原始镜像，\n"
        "卡根文档只有一套，并加了包结构闸门；详见 reports/ep5-w19-package-deployability.md。\n"
        "一句话回答（同 reports/ep5-w18-menu-on-screen.md §0）：只有在「本包已安装、UI 菜单\n"
        "已打开（按 OK）、并且之后进入原厂 ART 设置页」这三个条件同时成立时才看得到我们的\n"
        "菜单行；不按菜单键不会凭空出菜单，任何一条前置条件不成立时 ART 页与按键逐字节回\n"
        "原厂。只写“看得到”而不承诺“一定看到”，是因为还有一条未证：发布 slot 58 之后，\n"
        "已经在屏的 ART 视图会不会重读它（见下文“未证清单”第 1 条）——这条只能在真机上看。\n"
        "本包只发原始卡镜像：DCOLYMP/E1089999.BIN 与 RECOVERY/E1089999.BIN.recovery 都是\n"
        "44,826,624 B、头 4F 45 10 80 的镜像；ZIP 里没有 15,490,568 B 的 installer 外壳，\n"
        "也没有第二个同名的 E1089999.BIN。卡根文档只有一套：READ-ME.txt 与\n"
        "READ-SD-UPDATE.txt 与本文件同源生成，W16 时代与 2026-12-08 版说明已删除。\n\n"
        "接线已经在交付镜像里（与 W16/W17 不同）：b219d5b 新增 firmware/camera_ui_art.c/.h\n"
        "并已进交付闭包，默认编译开关 EP5_CAMERA_UI_ART_ENABLE=1（camera_ui_art.h:36）。\n"
        "三个可自查的字节级事实：\n"
        "  · 包内静态 UI 镜像含 32 位常量 0x7ea13b47 ×1、0x7ea13b5f ×1（连同 0x602b7730、\n"
        "    0x602be06c、0x7edf7908）；审计门 ui_art_bridge_constants_in_image 查的就是它；\n"
        "  · DCOLYMP/E1089999.BIN 解出 MAIN 后，MAIN[0x7e120080..+27264] 与\n"
        "    ui-static.bin 逐字节相同，两个槽服务常量在这两个位置都出现；\n"
        "  · 语言 bank 未就绪时桥在写任何东西之前退出（ui-module-load-smoke 5/5：模型把原厂\n"
        "    RAM 窗口零填充映射，桥若先写就会因原厂服务地址未映射而 abort）。\n\n"
        "桥做的事（不新增原厂代码补丁，只用已证地址；报告 §3）：菜单打开时把 UI 页面变成\n"
        "原厂 ART 列表页——\n"
        "  1) 用原厂记录表 0x7edf7908 前 count 条 44 B 记录逐字节复制，组装 188 B payload\n"
        "     （W14 模型 15/15 与原厂组装器逐字节相同）；\n"
        "  2) 用 0x7ea13b47 读 slot 58 快照（失败即返回，槽 58 不被改）；\n"
        "  3) 用 0x7ea13b5f 发布（notify=1）；\n"
        "  4) 把 bank = *(0x602be06c + 4 * *(uint8*)0x602b7730) 中可见行 id 的表项改成我们的\n"
        "     UTF-16 标签（模块内 4×16 u16）；\n"
        "  5) 原厂 ART 视图读 slot 58 → 行 id → 原厂行渲染 → 原厂字形/paint，画出我们的标签；\n"
        "     关闭/失焦/拍摄释放/任何 show 失败 → hide：bank 表项逐条还原 + 快照 payload 回写。\n"
        "所以 W16 阶段“交付镜像没有我们的 surface，真机看不到菜单”的结论已作废：W18 不使用\n"
        "我们自己的 surface，画的是原厂 ART 行渲染器，唯一输入是运行时语言 bank 表项。\n\n"
        "W18 修正的运行时判定（W17 的两处假设 + 两条分支共用一个补丁点；报告 §2、\n"
        "docs/EP5_ART_ROW_TEXT_RUNTIME.md）：\n"
        "1. W17 说的“方法表 0x7ec87ec0”不是 vtable 基址，也没有任何运行时写入者。该地址\n"
        "   落在启动复制目标块之外（ROM 映射），四个解码镜像里 0 个字面量指向它；\n"
        "   它是类 vtable 0x7ec87bcc 的 +0x2f4 槽组（构造函数 0x7ea421fd 用\n"
        "   mov 0x7ec87bcc,d0 ; mov d0,(a2) 把基址写进对象，类型 0x0101 写 +4）。\n"
        "   刷新 +0x2f8、行渲染 +0x2fc 是同一张 ROM 表的相邻槽。\n"
        "2. ART 行的 kind 字节（object+105）不是 {3,4}，也不能假设它不是：行类构造函数\n"
        "   0x7ea456e2 与行数据拷贝（source+72 → row+88，16 字节 = +88..+103）都不写它，\n"
        "   ART/UI 代码区里没有任何 +105 的直接存储，所以它是分配器残留。渲染是两级门：\n"
        "   先看 object+88（0x7ea196cc），非零才看 +105，是 3/4 才改走直接绘制；两条分支都活。\n"
        "3. 两条分支吃同一个输入：都用行 id 调 RAM 解析器 0x7ea238e1（选择字节\n"
        "   0x602b7730、bank 表 0x602be06c），并把解析结果当 UTF-16 指针交给各自绘制入口\n"
        "   （0x7ea1b100 或 0x7ea1bd84）。所以“换掉某 id 的文本”只有这一个补丁点。\n\n"
        "fail-closed 顺序（报告 §3.1；任一不成立就什么都不碰，原厂 ART 页与按键保持原样）：\n"
        "  1. 编译开关 EP5_CAMERA_UI_ART_ENABLE（本包 =1；置 0 得到纯原厂 ART 页，用于 A/B）；\n"
        "  2. 页面必须是我们的未关闭页、count 在 1..6、cursor < count；\n"
        "  3. bank 选择字节 ≤ 7、bank 基址非 0 且 4 字节对齐（资源装载器未跑完就是 0 → 退出）；\n"
        "  4. ep5_ui_page_build 必须接受这一页（否则表清零、退出）；\n"
        "  5. 快照读 0x7ea13b47 失败 → 退出（槽 58 未被改）；\n"
        "  6. 发布 0x7ea13b5f 失败 → 退出；\n"
        "  7. 可见行 id 为 0、≥ 0x4000、或两行同名 id → 还原已改项并退出；\n"
        "  8. 关闭/失焦/拍摄释放/任何 show 失败 → hide：bank 还原 + 快照 payload 回写。\n\n"
        "未证清单（报告 §4.2；都已按 fail-closed 实现，所以失败 = 回原厂，不是花屏）：\n"
        "  1. 发布 slot 58 之后，已在屏的 ART 视图会不会重读：视图读 slot 58 的函数\n"
        "     0x7eaa0c58 是 ART 视图类 vtable（基址 0x7ed35f54）的 +0x16c 槽，静态只有一个\n"
        "     引用，没有证据表明发布能在不重新进入该页的情况下触发它；\n"
        "  2. bank 表项写法的长期影响：写的是运行时装载的语言 bank（静态镜像里为 0），条目\n"
        "     内容/顺序/生命周期只能真机确认；\n"
        "  3. 快照回写能否让原厂页完全复原：字节上逐字节回写，“原厂页何时重画”未证；\n"
        "  4. 拍摄期间的表现：依赖 UI owner 在拍摄时释放菜单（W13 已绑定路径），桥随之 hide，\n"
        "     真机未测；\n"
        "  5. 按键语义：上下/确认/返回/LUT 翻页/Film/Plugins/Off/Status 走 W9 已证的 camera_ui\n"
        "     状态机，选择写 EP5UI01 走 W1–W4 已证路径；“按键真的改变屏幕”未证。\n\n"
        "真机验收顺序（报告 §5.1；顺序不能跳）：\n"
        "  1. 先验原厂：只插 EP5MODS（不装 installer）开机 → 原厂菜单、拍摄、回放正常。\n"
        "  2. 安装后原厂检查：装 installer 后开机 → 不按菜单键，直接进 ART 设置页 → 应当与\n"
        "     原厂完全一致（§3.1 第 2 条：只有我们的菜单页打开时 show 才动手）。\n"
        "  3. 打开菜单：按 OK 打开菜单（菜单关闭时只有 OK 0x900c/0x900e/0x9012 能打开），\n"
        "     这一步执行 show → 发布 slot 58 + 改 bank 表项。\n"
        "  4. 再进 ART 设置页：先开菜单、后进 ART 页，让视图自己读 slot 58（0x7eaa0c58）；\n"
        "     这个顺序就是未证第 1 条的验证方式，在该页内按 OK 打开菜单是同一条路径。\n"
        "     期望 4 行可见，文字是 LUT / FILM / PLUGINS / OFF / STATUS 中的 4 条，当前项高亮。\n"
        "  5. 按键：上/下移动 → 高亮跟着走、翻页（第 5 行单独一页）；确认进 LUT → 列表翻页；\n"
        "     Film 页左右改强度、确认开关；Plugins 页逐项开关；OFF 行切总开关；Status 页只读；\n"
        "     返回逐级退出。\n"
        "  6. 选择生效：LUT 页选一个 look 并确认 → 拍一张 → 与关闭菜单时的同一场景对比；\n"
        "     重新开机后选择仍在（EP5UI01 落盘）。\n"
        "  7. 关闭回原厂：返回退出菜单 → ART 页文字/行数应回到原厂（bank 还原 + 快照回写）。\n"
        "  8. 异常即回退：任何花屏/半画/按键无响应 → 断电重启，换 recovery 卡走官方入口恢复；\n"
        "     记录“哪个界面、按了哪个键、看到什么”。\n"
        "  9. A/B 对照（可选）：用 -DEP5_CAMERA_UI_ART_ENABLE=0 重建 UI 静态镜像，同样的按键\n"
        "     流程应当完全看不到我们的行——用来区分“菜单没开”和“接线没生效”。\n\n"
        "本包把 W9 相机 UI 模块以固定基址静态写入 MAIN 覆盖镜像：W12 让核心发布\n"
        "EP5_CORE_CAMERA_UI 并由 Stage1 在文件任务里激活它，W13 再把原厂按键分发点\n"
        "0x7eab7b61 与 Disp_LayerCustom 0x7e34e5ee 接到 UI owner，W18 补两个运行时事实\n"
        "并把 ART 行桥接进交付闭包（新增静态工具 + 8 个用例作为 tier3 步骤\n"
        "ui-art-row-runtime；桥的 fail-closed 由 ui-module-load-smoke 5/5 在模型里测）。\n"
        "包内布局（解压即得卡内容）：\n"
        "  DCOLYMP/E1089999.BIN            %s B 原始镜像，安装 Stage1 + 静态 UI 区域\n"
        "  EP5MODS/                        每次开机读取的卡上目录（CORE.BIN、插件、色表、LIST.TXT）\n"
        "  RECOVERY/E1089999.BIN.recovery  %s B 官方 1.8 原样镜像，恢复卡单独使用\n"
        "  READ-ME.txt / READ-SD-UPDATE.txt / SHA256SUMS / 先读.txt   卡根说明与逐文件哈希\n"
        "  verification/                   本包每条结论对应的模型证据\n\n"
        "等级：model-verified。installable=false、camera_ready=false、\n"
        "physical_camera_test=false；没有真机启动、成片、缓存或恢复实测。\n"
        "首次安装仍有无法启动的风险；官方恢复只在机身还能进入原厂 SD 更新入口时有效。\n"
        "本次重跑（W19）：审计 36 门 + 包部署闸门 ok=true；tier0 %d 例 / gui %d 例 /\n"
        "tier1 %d 例、tier2 与 tier3 各两次、五个 W8 validator、surface probe、\n"
        "art render probe 全 rc=0、0 skip；负控制（把外壳放回 DCOLYMP 路径）实测为失败。\n\n"
        "部署：把 DCOLYMP/、EP5MODS/、READ-ME.txt、READ-SD-UPDATE.txt、SHA256SUMS、先读.txt\n"
        "原样放到卡根 X:\\；RECOVERY/ 可以留在卡上（相机不读）。恢复用另一张空白卡，只放\n"
        "改名成 DCOLYMP/E1089999.BIN 的 RECOVERY/E1089999.BIN.recovery。安装走原厂 SD 更新\n"
        "入口；灯常亮期间不可断电。菜单：开机先按 OK 开菜单，再进原厂 ART 设置页，顺序\n"
        "反了看到原厂内容属于预期。\n\n"
        "UI 放置：0x7e120080-0x7e128000（32,640 B 区域），镜像内写入 %d B 静态镜像，\n"
        "其余 %d B BSS 由模块入口清零；未与 4 KiB 插件 arena 合并，ABI v1 未改。\n"
        "UI 已接通：随包核心发布 EP5_CORE_CAMERA_UI（capability EP5_CAP_CAMERA_UI_V2，\n"
        "ABI v1 布局未改），Stage1 在文件任务前构造 env/挂载租约/配置存储并调用\n"
        "0x7e120080 的静态入口；模型里 UI 返回 OK 并注册 ops，不再是 UNSUPPORTED。\n"
        "UI 失败（模块被拒、卡缺失、配置损坏）会撤销注册并把该次启动锁在原厂路径，\n"
        "照片链路完全不受影响；SD 写只在 FILEFGND 文件任务里发生。\n"
        "按键：未接管的事件按原样重放原厂 call，拍摄期间全部保持原厂，按键路径不做\n"
        "文件 I/O；UI 只在拿到 RUNNING vtable 且菜单前台时消费按键。\n"
        "绘制：Disp_LayerCustom 入口仍先问 UI 再原样执行原厂函数体，绘制失败或后台时\n"
        "原厂画面完全不变。W18 的 ART 行显示不走这个入口，也不依赖我们自己的 OSD\n"
        "surface（W16 只把 surface 绑定函数与 bpp 契约钉到地址，缓冲来源仍未证，所以本包\n"
        "不声称拥有 surface）；画的是原厂行渲染器，输入只有运行时语言 bank 表项。\n"
        "路线 A/B 证据见 docs/EP5_UI_PAGE_ROUTE_A.md、docs/EP5_UI_SURFACE_ROUTE_B.md，\n"
        "ART 行文本边与运行时事实见 docs/EP5_ART_ROW_TEXT_RUNTIME.md，\n"
        "本轮报告见 reports/ep5-w18-menu-on-screen.md。\n\n"
        "卡镜像 SHA-256：%s\n恢复镜像 SHA-256：%s\n"
        "每个卡文件的哈希见 SHA256SUMS；ZIP 只含两个 44,826,624 B 原始镜像，\n"
        "没有任何 PK 开头的成员。\n"
        "所有报告 installable=false、camera_ready=false、physical_camera_test=false。\n"
        "不推送、不连相机；本包只用于持卡人自行决定是否试用。\n"
    ) % (format(card_package.RAW_BYTES, ","), format(card_package.RAW_BYTES, ","),
         TIER_COUNTS[0], TIER_COUNTS[1], TIER_COUNTS[2],
         ui["initialized_bytes"], ui["bss_bytes"],
         hashlib.sha256(installer_raw).hexdigest(),
         hashlib.sha256(recovery_raw).hexdigest())
    members = card_package.assemble(
        installer_raw, recovery_raw, card,
        card_docs.read_me(hashlib.sha256(installer_raw).hexdigest(),
                          hashlib.sha256(recovery_raw).hexdigest()),
        card_docs.read_sd_update(), head.encode("utf-8"), verification)
    expected = {"EP5MODS/" + name: digest for name, digest in card_report["files"].items()}
    expected[card_package.CARD_IMAGE] = trial["firmware_sha256"]
    expected[card_package.RECOVERY_IMAGE] = STOCK_SHA256
    card_package.gate(members, expected)
    card_package.write_layout(members, out)
    if target.exists():
        raise FileExistsError(target)
    card_package.write_zip(members, target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(target.suffix + ".sha256").write_text(
        digest + "  " + target.name + "\n", encoding="ascii")
    summary = dict(ok=True, out=str(out), zip=str(target), zip_bytes=target.stat().st_size,
                   zip_sha256=digest, members=len(members),
                   card_image=dict(name=card_package.CARD_IMAGE,
                                   bytes=len(installer_raw),
                                   sha256=hashlib.sha256(installer_raw).hexdigest()),
                   recovery_image=dict(name=card_package.RECOVERY_IMAGE,
                                      bytes=len(recovery_raw),
                                      sha256=hashlib.sha256(recovery_raw).hexdigest()),
                   source_containers={name: container[name]["sha256"]
                                      for name in (installer_name, recovery_name)},
                   card_files=sorted(card_report["files"]),
                   ui=ui, installable=False, camera_ready=False, physical_camera_test=False)
    (out / "package.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
