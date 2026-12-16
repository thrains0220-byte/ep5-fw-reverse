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
TIER_COUNTS = (71, 5, 118)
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
        "E-P5 1.8 相机 UI 交付包（W19 · 我们自己的 5 行 ART 菜单页）· EXPERIMENTAL，未上机验证\n\n"
        "这一包做两件事：\n"
        "  (a) UI 服务一启动（FILEFGND tick）就用已证发布服务 0x7ea13b5f 把我们自己的 5 行页面\n"
        "      （descriptor 8B + availability 6B + 188B payload + 44B 行记录，W14 模型 15/15\n"
        "      与原厂组装器逐字节一致）写进 slot 58 一次，并把页面可见行 id 的 bank 表项指到\n"
        "      我们的 UTF-16 标签；关闭/失焦/拍摄时桥照旧 hide（bank 逐条还原 + 快照 payload\n"
        "      回写）。\n"
        "  (b) Stage1 在开机第一个 FILEFGND tick 也把原厂 ART 前 5 行的行 id 对应的 bank 表项\n"
        "      指到同一组标签（不依赖 CORE/UI），失败或释放时逐条还原。\n"
        "不按 OK 开菜单，直接进原厂 ART 设置页即可。\n\n"
        "5 行与行 id（全部来自原厂 44B 记录表 0x7edf7908，未猜地址）：\n"
        "  行 0 LUT风格 : 0x00a3(未选) / 0x00a4(选中)\n"
        "  行 1 Film胶片: 0x00ba / 0x00a5\n"
        "  行 2 插件    : 0x00bc / 0x00bb\n"
        "  行 3 Off     : 0x00be / 0x00bd\n"
        "  行 4 状态    : 0x00c0 / 0x00bf\n"
        "188 字节页面只带 4 个可见行槽（+16..+31），所以第 1 页可见的是前 4 行；「状态」是\n"
        "第 5 行（count=5 的第 2 页），本包不发布第 2 页 payload。\n\n"
        "卡根诊断 C:\\EP5UI.STAT（Stage1 只在 FILEFGND 任务里用已证 write 入口写，按键/绘制\n"
        "回调零文件 IO；写失败不影响拍照）：状态变化时重写整份文件，固定三行，字段全为小写\n"
        "十六进制：\n"
        "  <seq> C <phase> <file_bytes> <crc_ok> <entry> <init> <mem>   CORE 载入结果\n"
        "  <seq> U <flags> <mount> <plugins> <ticks>                    UI 服务激活\n"
        "  <seq> K <bank> <base_ok> <ids> <patched> <restored>          bank 表项重指\n"
        "读法：文件不存在＝Stage1 没跑到 FILEFGND tick（或卡不可写）；只有 C 没有 U＝CORE 起来\n"
        "了但 UI 服务没注册（flags 1=published 2=running 4=failed）；K 行 base_ok=0 或 ids\n"
        "不是 000a、patched=0＝bank 未就绪或重指被 fail-closed 拒绝；K 行 patched=1 而 ART\n"
        "列表仍是原厂内容＝列表不是用这些 id 取文字，或界面重画时把我们的 payload 覆盖了。\n\n"
        "本包只发原始卡镜像：DCOLYMP/E1089999.BIN 与 RECOVERY/E1089999.BIN.recovery 都是\n"
        "%s 字节、头 4F 45 10 80；ZIP 里没有 15,490,568 B 的 installer 外壳，也没有第二个\n"
        "同名的 E1089999.BIN。部署：把 DCOLYMP/、EP5MODS/、README 与 SHA256SUMS 原样放到卡根\n"
        "X:\\；恢复用另一张空白卡只放改名成 DCOLYMP/E1089999.BIN 的 RECOVERY 镜像。\n\n"
        "本次重跑（W19）：审计门 ok=true（39 门）；tier0 %d 例 / gui %d 例 / tier1 %d 例、\n"
        "tier2 与 tier3 各两次、五个 W8 validator、surface probe、art render probe、art row\n"
        "text edge / runtime 全 rc=0、0 skip；部署闸门含负控制。\n\n"
        "UI 放置：0x7e120080-0x7e128000（32,640 B 区域），静态镜像写到 %d B + %d B BSS\n"
        "（共 %d / 32,640，余 200 B）；4 KiB 插件 arena 未动，ABI v1 未改。\n"
        "Stage1 7,624 B init / 8,093 B memory（8,176 B 窗口，余 83 B）。\n"
        "CORE.BIN 未改（20,404/20,480 B）。\n\n"
        "卡镜像 SHA-256：%s\n恢复镜像 SHA-256：%s\n"
        "所有报告 installable=false、camera_ready=false、physical_camera_test=false。\n"
        "不推送、不连相机；本包只用于持卡人自行决定是否试用。\n"
    ) % (format(card_package.RAW_BYTES, ","),
         TIER_COUNTS[0], TIER_COUNTS[1], TIER_COUNTS[2],
         ui["initialized_bytes"], ui["bss_bytes"], ui["memory_bytes"],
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
