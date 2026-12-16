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
        "E-P5 1.8 ART 改名 + LUT 选择实验包（W20）· EXPERIMENTAL，未上机验证\n\n"
        "一句话回答：刷完开机，进原厂 ART 列表，应当直接看到 Pin Hole / Soft Focus /\n"
        "Dramatic Tone 三个条目显示为 LUT1 / LUT2 / LUT3；不需要按 OK 开菜单，不需要发布\n"
        "页面，也不需要进入 ART 设置页之外的设置项。名字来自语言字符串表的等长 UTF-16 替换\n"
        "（条目数仍 2317、指针与图标前缀不变），原厂列表自己会画出新名字。选中这三个条目时\n"
        "CORE 按当前 ART 模式选择对应 LUT 槽，LUT 插件复用卡上 L0000001.LUT 容器内的三张现有\n"
        "17³ 表：LUT1=Reala（原 Pin Hole）、LUT2=Astia（原 Soft Focus）、LUT3=Gold（原\n"
        "Dramatic Tone）；其它 ART 条目保持原厂行为。旧的 W18“先按 OK 开菜单、发布 slot 58”\n"
        "路径不再是本包的显示主张。\n\n"
        "本包只发原始卡镜像：DCOLYMP/E1089999.BIN 与 RECOVERY/E1089999.BIN.recovery 都是\n"
        "44,826,624 B、头 4F 45 10 80 的镜像；ZIP 里没有 15,490,568 B 的 installer 外壳，\n"
        "也没有第二个同名的 E1089999.BIN。卡根文档只有一套：READ-ME.txt、\n"
        "READ-SD-UPDATE.txt 与本文件同源生成。\n\n"
        "改名明细（简体/繁体中文语言表都做，带图标项保留原厂 @Axxx@ 前缀）：\n"
        "  条目 id 69 / 602（Pin Hole，普通/带图标）      -> LUT1\n"
        "  条目 id 68 / 598（Soft Focus，普通/带图标）    -> LUT2\n"
        "  条目 id 62 / 583（Dramatic Tone，普通/带图标） -> LUT3\n"
        "对应现有 LUT 表：LUT1=Reala（L0000006.LUT）、LUT2=Astia（L0000002.LUT）、\n"
        "LUT3=Gold（L0000012.LUT）；三张表原样放入 33³ 规格的 L0000001.LUT 容器。\n"
        "断言：两行仍各 2317 项、目标指针不变、其余条目字节不变、目标区间外逐字节相同。\n\n"
        "包内布局（解压即得卡内容）：\n"
        "  DCOLYMP/E1089999.BIN            %s B 原始镜像（安装 Stage1 + 静态 UI 区域 + 语言表改名）\n"
        "  EP5MODS/                        每次开机读取的卡上目录（CORE.BIN、插件、色表、LIST.TXT）\n"
        "  RECOVERY/E1089999.BIN.recovery  %s B 官方 1.8 原样镜像，恢复卡单独使用\n"
        "  READ-ME.txt / READ-SD-UPDATE.txt / SHA256SUMS / 先读.txt   卡根说明与逐文件哈希\n"
        "  verification/                   本包每条结论对应的模型与字节证据\n\n"
        "等级：model-verified。installable=false、camera_ready=false、\n"
        "physical_camera_test=false；没有真机启动、成片、缓存或恢复实测。\n"
        "首次安装仍有无法启动的风险；官方恢复只在机身还能进入原厂 SD 更新入口时有效。\n"
        "部署：把 DCOLYMP/、EP5MODS/、READ-ME.txt、READ-SD-UPDATE.txt、SHA256SUMS、先读.txt\n"
        "原样放到卡根 X:\\；RECOVERY/ 可以留在卡上（相机不读）。恢复用另一张空白卡，只放\n"
        "改名成 DCOLYMP/E1089999.BIN 的 RECOVERY/E1089999.BIN.recovery。安装走原厂 SD 更新\n"
        "入口（按住 OK 打开电源）；灯常亮期间不可断电。看名字直接进原厂 ART 设置页即可，\n"
        "不要按旧说明先按 OK 开菜单。回退：用官方 1.8 恢复卡恢复；只移走 EP5MODS 只停业务\n"
        "插件，镜像里的改名会保留。\n\n"
        "UI 放置：0x7e120080-0x7e128000（32,640 B 区域），镜像内写入 %d B 静态镜像，\n"
        "其余 %d B BSS 由模块入口清零；未与 4 KiB 插件 arena 合并，ABI v1 未改。\n"
        "卡镜像 SHA-256：%s\n恢复镜像 SHA-256：%s\n"
        "每个卡文件的哈希见 SHA256SUMS；ZIP 只含两个 44,826,624 B 原始镜像，\n"
        "没有任何 PK 开头的成员。\n"
        "所有报告 installable=false、camera_ready=false、physical_camera_test=false。\n"
        "不推送、不连相机；本包只用于持卡人自行决定是否试用。\n"
    ) % (format(card_package.RAW_BYTES, ","), format(card_package.RAW_BYTES, ","),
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
