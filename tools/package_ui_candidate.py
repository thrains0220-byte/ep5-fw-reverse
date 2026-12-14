"""Assemble the W11 final UI candidate: card, Stage1 container, recovery, hashes.

One layout, written twice - as a directory (`--out`, default `build/ui-final`)
and as a single ZIP with the same member names:

    EP5MODS/...                 the card the camera reads on every boot
    installer/DCOLYMP/...       the experimental Stage1 + static-UI updater
    recovery/DCOLYMP/...        the untouched official 1.8 image, own card only
    verification/...            the evidence every claim above rests on
    先读.txt / SHA256SUMS       what this is, and one hash per member

Nothing is installed, no camera is connected and no firmware is executed. The
pack refuses to build unless the audit gate (`tools/audit_ui_final.py`) passed
and the trial container manifest reports every camera flag false.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile, ZipFile as _Zip, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CARD_FILE = "DCOLYMP/E1089999.BIN"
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
    files = {}
    for name, digest in card_report["files"].items():
        data = read(card / "EP5MODS" / name)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("changed card file: " + name)
        files["EP5MODS/" + name] = data
    files["installer/" + CARD_FILE] = read(args.trial / installer_name)
    files["recovery/" + CARD_FILE] = read(args.trial / recovery_name)
    for name, path in (("verification/ui-final-audit.json", args.audit),
                       ("verification/native-fast.json", args.build / "verification.json"),
                       ("verification/native-full.json", args.build / "verification-full.json"),
                       ("verification/stage1.json", args.build / "stage1/manifest.json"),
                       ("verification/ui-static.json", args.build / "stage1/ui-static/ui-static.json"),
                       ("verification/core.json", args.build / "core/manifest.json"),
                       ("verification/trial.json", args.trial / "manifest.json"),
                       ("verification/card.json", card / "manifest.json")):
        files[name] = read(path)
    head = (
        "E-P5 1.8 相机 UI 最终候选（W16）· EXPERIMENTAL，未上机验证\n\n"
        "直接回答：这个包装上后，按键**仍然看不到我们的菜单**。包内固件字节与 W15\n"
        "逐字节相同（本轮没有改任何固件源码），按键与绘制继续按设计回原厂。\n\n"
        "W16 判定（证据见 reports/ep5-w16-ui-text-path.md）：\n"
        "1. 0x605de218（Disp_LayerCustom 投递的 op 35 默认处理函数设置的标志）在 MAIN\n"
        "   与 01/02/03 四个解码镜像里共 0 个读引用，只在该处被写；它不可能由 MAIN\n"
        "   的轮询/回调消费，消费域不在这四个镜像里。这一条现在是审计门\n"
        "   ui_surface_op35_flag_write_only / _absent_from_other_images。\n"
        "2. 文本通路的 surface 提供者定位到绑定函数 0x7ea23255（要求 surface->+0 为\n"
        "   0xFFFF、surface->+6 的 bpp 属于 {8,16,24,32}，然后写 TEXT_CONTEXT+68 与\n"
        "   +72）和 paint 绑定 0x7ea23234（写 +76）；它们的 7 个调用点都在 0x7ea19exx\n"
        "   与 0x7ea4bexx。真正的缓冲来源、格式、生命周期仍未证，因此 surface 门保持\n"
        "   关闭，交付镜像里没有 surface。\n"
        "3. ART 列表行文字在屏幕上取自资源 ID，ID→UTF-16 指针的解析要过 RAM 里的\n"
        "   bank 选择字节 0x602b7730 与 8 项 bank 表 0x602be06c；这是可替换的 RAM 阶段\n"
        "   的唯一候选，但两个表都是运行时填充（静态镜像里为 0），本轮未证原厂在\n"
        "   绘制时逐帧解析，因此没有接线。\n"
        "4. 上述三条都没有成立到“能安全借用一块在屏 surface”，所以没有接菜单行、\n"
        "   光标、翻页或开关；无 surface 时仍 fail-closed 回原厂。\n\n"
        "本包把 W9 相机 UI 模块以固定基址静态写入 MAIN 覆盖镜像：W12 让核心发布\n"
        "EP5_CORE_CAMERA_UI 并由 Stage1 在文件任务里激活它，W13 再把原厂按键分发点\n"
        "0x7eab7b61 与 Disp_LayerCustom 0x7e34e5ee 接到 UI owner。W16 补齐了 W15 的\n"
        "收尾：W15 新增的 11 个路线 B 用例（6 个静态 + 5 个模型）已进入 tier3，交付\n"
        "说明也按本轮事实改写。包内四部分：\n"
        "  EP5MODS/        每次开机读取的卡上目录（CORE.BIN、插件、色表、LIST.TXT）\n"
        "  installer/      实验升级容器，安装 Stage1 + 静态 UI 区域\n"
        "  recovery/       官方 1.8 原样镜像，必须放在另一张卡单独使用\n"
        "  verification/   本包每条结论对应的模型证据\n\n"
        "等级：model-verified。installable=false、camera_ready=false、\n"
        "physical_camera_test=false；没有真机启动、成片、缓存或恢复实测。\n"
        "首次安装仍有无法启动的风险；官方恢复只在机身还能进入原厂 SD 更新入口时有效。\n\n"
        "UI 放置：0x7e120080-0x7e128000（32,640 B 区域），镜像内写入 %d B 静态镜像，\n"
        "其余 %d B BSS 由模块入口清零；未与 4 KiB 插件 arena 合并，ABI v1 未改。\n"
        "UI 已接通：随包核心发布 EP5_CORE_CAMERA_UI（capability EP5_CAP_CAMERA_UI_V2，\n"
        "ABI v1 布局未改），Stage1 在文件任务前构造 env/挂载租约/配置存储并调用\n"
        "0x7e120080 的静态入口；模型里 UI 返回 OK 并注册 ops，不再是 UNSUPPORTED。\n"
        "UI 失败（模块被拒、卡缺失、配置损坏）会撤销注册并把该次启动锁在原厂路径，\n"
        "照片链路完全不受影响；SD 写只在 FILEFGND 文件任务里发生。\n"
        "按键：未接管的事件按原样重放原厂 call，拍摄期间全部保持原厂，按键路径不做\n"
        "文件 I/O；UI 只在拿到 RUNNING vtable 且菜单前台时消费按键。\n"
        "绘制：Disp_LayerCustom 入口改为先问 UI 再原样执行原厂函数体，绘制失败或后\n"
        "台时原厂画面完全不变。仍缺原厂 OSD surface 提供者（W16 只把 surface 绑定\n"
        "函数与 bpp 契约钉到地址，缓冲来源未证），交付镜像没有 surface，因此真机当前\n"
        "还看不到菜单、按键也按设计保持原厂语义。\n"
        "路线 A/B 证据见 docs/EP5_UI_PAGE_ROUTE_A.md、docs/EP5_UI_SURFACE_ROUTE_B.md，\n"
        "本轮报告见 reports/ep5-w16-ui-text-path.md。\n\n"
        "安装器 SHA-256：%s\n恢复包 SHA-256：%s\n"
        "每个成员的哈希见 SHA256SUMS；容器尺寸 %s 字节。\n"
        "所有报告 installable=false、camera_ready=false、physical_camera_test=false。\n"
        "不推送、不连相机；本包只用于持卡人自行决定是否试用。\n"
    ) % (ui["initialized_bytes"], ui["bss_bytes"],
         container[installer_name]["sha256"], container[recovery_name]["sha256"],
         format(container[installer_name]["bytes"], ","))
    out.mkdir(parents=True, exist_ok=False)
    files["先读.txt"] = head.encode("utf-8")
    sums = "".join("%s  %s\n" % (hashlib.sha256(data).hexdigest(), name)
                   for name, data in sorted(files.items()))
    files["SHA256SUMS"] = sums.encode("utf-8")
    for name, data in files.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "x", ZIP_DEFLATED) as bundle:
        for name, data in sorted(files.items()):
            info = ZipInfo(name, (2026, 12, 14, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            if not name.isascii():
                info.flag_bits |= 0x800
            bundle.writestr(info, data)
    with ZipFile(target) as bundle:
        if bundle.testzip():
            raise ValueError("corrupt ZIP")
        for name, data in files.items():
            if bundle.read(name) != data:
                raise ValueError("ZIP readback mismatch: " + name)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(target.suffix + ".sha256").write_text(
        digest + "  " + target.name + "\n", encoding="ascii")
    summary = dict(ok=True, out=str(out), zip=str(target), zip_bytes=target.stat().st_size,
                   zip_sha256=digest, members=len(files),
                   installer_sha256=container[installer_name]["sha256"],
                   installer_bytes=container[installer_name]["bytes"],
                   recovery_sha256=container[recovery_name]["sha256"],
                   card_files=sorted(card_report["files"]),
                   ui=ui, installable=False, camera_ready=False, physical_camera_test=False)
    (out / "package.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
