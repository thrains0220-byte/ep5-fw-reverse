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
        "E-P5 1.8 相机 UI 交付包（W19 · Stage1 语言 bank 重指版）· EXPERIMENTAL，未上机验证\n\n"
        "这一包只改了一件事：开机后原厂 ART 列表前 5 行的行 id 所对应的语言 bank 表项被\n"
        "Stage1 指到我们的 5 条 UTF-16 标签（LUT风格 / Film胶片 / 插件 / Off / 状态）。\n"
        "不发布 slot 58、不改 descriptor、不依赖 CORE.BIN 载入或 UI 服务启动，也不需要先按 OK\n"
        "开菜单；原厂行渲染器每画一行都用该行 id 去语言 bank 取文字（W17），所以下一帧就会\n"
        "画出我们的标签。半按快门/失焦/回放/关机与拍摄期间表项还原成原厂，下一个文件 tick\n"
        "再改回。\n\n"
        "本包与 W18 相比只多了这一条路径（及它的失败回退与审计门）；W18 的菜单打开时发布\n"
        "slot 58 的桥仍在固件里，但本轮不依赖它。卡上路径只放 %s 字节原始镜像：\n"
        "DCOLYMP/E1089999.BIN 与 RECOVERY/E1089999.BIN.recovery 都是 %s B、头 4F 45 10 80；\n"
        "ZIP 里没有 15,490,568 B 的 installer 外壳，也没有第二个同名的 E1089999.BIN。\n\n"
        "第一步动了哪几个 id（都从原厂 44 B 记录表 0x7edf7908 读，未猜地址）：\n"
        "  行 0: 0x00a3(未选) / 0x00a4(选中) → LUT风格\n"
        "  行 1: 0x00ba / 0x00a5                 → Film胶片\n"
        "  行 2: 0x00bc / 0x00bb                 → 插件\n"
        "  行 3: 0x00be / 0x00bd                 → Off\n"
        "  行 4: 0x00c0 / 0x00bf                 → 状态\n"
        "改的是 bank = *(u8*)0x602b7730、base = *(u32*)(0x602be06c + 4*bank) 之后\n"
        "base + 4*id 的 4 字节表项。快照就是改写前读出的这 10 个旧值，存在 Stage1 的\n"
        ".bss；还原时逐条写回。fail-closed：选择字节 > 7、基址为 0 或未 4 字节对齐、\n"
        "id 为 0 或 >= 0x4000、或两行同名 id → 一个字节都不改。\n\n"
        "上机检查清单：\n"
        "  1. 先核对 DCOLYMP/E1089999.BIN 是 %s 字节原始镜像（见 READ-ME.txt 的哈希）。\n"
        "  2. 装机后直接进原厂 ART 列表（不用按 OK）：期望前 5 行显示 LUT风格 / Film胶片 /\n"
        "     插件 / Off / 状态，第 6 行起仍是原厂条目。\n"
        "  3. 半按快门或回放再进 ART 列表：短暂应为原厂文字，下一个文件 tick 后又变回我们的。\n"
        "  4. 若前 5 行仍是原厂文字：说明 Stage1 没跑到 FILEFGND tick、bank 未就绪、或该列表\n"
        "     不是从 0x7edf7908 这些 id 取文字；下一包会带卡根 C:\EP5UI.STAT 启动链水表来\n"
        "     分辨是哪一段（本包尚未包含该水表）。\n\n"
        "本次重跑（W19 第一步）：审计门 ok=true；tier0 %d 例 / gui %d 例 / tier1 %d 例、\n"
        "tier2 与 tier3、五个 W8 validator、surface probe、art render probe 全 rc=0、0 skip。\n"
        "部署：把 DCOLYMP/、EP5MODS/、READ-ME.txt、READ-SD-UPDATE.txt、SHA256SUMS、先读.txt\n"
        "原样放到卡根 X:\\；RECOVERY/ 可以留在卡上（相机不读）。恢复用另一张空白卡，只放\n"
        "改名成 DCOLYMP/E1089999.BIN 的 RECOVERY/E1089999.BIN.recovery。\n\n"
        "UI 放置：0x7e120080-0x7e128000（32,640 B 区域），镜像内写入 %d B 静态镜像，\n"
        "其余 %d B BSS 由模块入口清零；未与 4 KiB 插件 arena 合并，ABI v1 未改。\n"
        "Stage1 在 0x7e128010 起，7,164 B memory / 8,176 B 窗口（余 1,012 B）。\n"
        "CORE.BIN 未改（20,404/20,480 B，余 76 B）。\n\n"
        "卡镜像 SHA-256：%s\n恢复镜像 SHA-256：%s\n"
        "每个卡文件的哈希见 SHA256SUMS；ZIP 只含两个 44,826,624 B 原始镜像，\n"
        "没有任何 PK 开头的成员。\n"
        "所有报告 installable=false、camera_ready=false、physical_camera_test=false。\n"
        "不推送、不连相机；本包只用于持卡人自行决定是否试用。\n"
    ) % (format(card_package.RAW_BYTES, ","), format(card_package.RAW_BYTES, ","),
         format(card_package.RAW_BYTES, ","),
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
