"""Build and verify a complete SD-card package for EP5_PHOTO_PINHOLE_PAIR=1.

The offline pair build (``tools/build_native_core.py --pair-targets``) links
Stage1, the default static UI, the pair core and the LUT plugin without reading a
stock image.  This tool closes the deployment gap without weakening any gate:

  * re-use the existing ``build_stage1``/``compose`` overlay path on the exact
    stock 1.8 container, and bind the overlay to the pair link outputs byte for
    byte (Stage1 flat+padded BSS and the UI static image);
  * write only the ten declared stock patch sites plus the two erased static
    regions through ``film_update.build_update``;
  * decode the finished 44,826,624-byte OE container again with the independent
    container parser and require the Stage1/UI regions to equal the pair build;
  * assemble the complete card root (DCOLYMP, EP5MODS, EP5LUT, RECOVERY, docs,
    SHA256SUMS) and optionally the distribution ZIP.

The result is a card ready for an authorized on-camera trial, not evidence that
the camera booted it.  No firmware is executed, no camera is opened and no real
SD card is written; all output lives under the requested build/report paths.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.inspect_ep5 import CPU_BASE, STOCK_SHA256, check_stock  # noqa: E402
from tools import stock_identity  # noqa: E402

CARD_IMAGE = "DCOLYMP/E1089999.BIN"
RECOVERY_IMAGE = "RECOVERY/E1089999.BIN.recovery"
STOCK_PATH = ROOT / "data/ep5-stock/OLY_E_108_1800_0000_0000.BIN"
RAW_BYTES = 44_826_624
RAW_MAGIC = b"\x4f\x45\x10\x80"
CARD_DOCS = ("READ-ME.txt", "先读.txt")
EP5MODS_FILES = {"CORE.BIN", "LUT.E5P", "LIST.TXT", "L0000002.LUT"}
EP5LUT_FILES = {"INDEX.EP5", "L0000001.LUT", "L0000002.LUT", "UI.EP5"}
LIST_BYTES = b"LUT.E5P L0000002.LUT\r\n"
WARM_CRC32 = 0x3A82B352
SILVER_CRC32 = 0x4073BCEB
STALE_MARKERS = ("LUT风格", "Film胶片", "ART 设置页", "前 5 行", "2026-12-08",
                 "真机目前看不到这个菜单", "没有 surface")
READ_ME_REQUIRED = (
    "不改名", "不显示自定义菜单", "针孔 I", "针孔 II", "针孔 III", "取景仍",
    "CPU0", "REC_IMAGE", "4:3", "全尺寸", "EP5LUT", "常亮", "慢闪", "快闪", "先别动",
    "EP5UI.STAT", "C 000c", "0001", "U 0003", "0007", "插回电脑",
    "44,826,624", "4F 45 10 80", "SHA-256", "恢复",
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def _check_env():
    expected = {
        "EP5_PHOTO_PINHOLE_PAIR": "1",
        "EP5_CAMERA_UI_ART_ENABLE": "0",
        "EP5_UI_ART_BANK_ENABLE": "0",
    }
    for name, value in expected.items():
        if os.environ.get(name, "0") != value:
            raise ValueError(f"set {name}={value} before running this tool")


def _check_image(name, data):
    if len(data) != RAW_BYTES:
        raise ValueError(f"{name} is {len(data)} B, expected {RAW_BYTES} B")
    if data[:4] != RAW_MAGIC:
        raise ValueError(f"{name} starts with {data[:4].hex()}, expected 4f451080")


def make_installer(pair_build, stock_path=STOCK_PATH):
    """Build the raw OE installer from the exact pair link outputs."""
    _check_env()
    from tools import build_native_core as core_builder
    from tools import verify_native_card
    from tools.build_native_core_trial import compose
    from tools.film_update import build_update, _check_helper
    from external.oly_fw_analysis.tools import oly_container

    if not core_builder.PINHOLE_PAIR or core_builder.ART_ENABLED:
        raise ValueError("this installer requires the pinhole-pair default-UI profile")
    pair_build = Path(pair_build)
    stock_path = Path(stock_path)
    targets = json.loads((pair_build / "pair-targets.json").read_text(encoding="utf-8"))
    core_manifest = json.loads((pair_build / "core/manifest.json").read_text(encoding="utf-8"))
    linked = verify_native_card.check_pair_targets(pair_build, core_manifest)
    if (core_manifest.get("pinhole_pair") is not True
            or core_manifest.get("art_enabled") is not False):
        raise ValueError("pair core manifest is not the exclusive pinhole-pair profile")
    pair_flat = (pair_build / "stage1/stage1.flat").read_bytes()
    pair_ui = (pair_build / "ui/ui-static.bin").read_bytes()
    stage = targets["stage1"]
    if len(pair_flat) != stage["initialized"] or len(pair_flat) > stage["memory"]:
        raise ValueError("pair Stage1 flat span does not match its link manifest")
    if sha256(pair_flat) != targets["files"]["stage1/stage1.flat"]:
        raise ValueError("pair Stage1 flat hash differs from the target manifest")
    pair_stage1 = pair_flat + b"\x00" * (stage["memory"] - len(pair_flat))
    if sha256(pair_ui) != targets["files"]["ui/ui-static.bin"]:
        raise ValueError("pair UI image hash differs from the target manifest")

    stock = stock_path.read_bytes()
    check_stock(stock)
    blocks = oly_container.parse(stock)
    main = bytes(blocks[0].payload)
    stock_identity.verify(main)
    _check_helper()

    with tempfile.TemporaryDirectory(prefix="ep5-pair-overlay-") as tmp:
        stage_dir = Path(tmp) / "stage1"
        # build_stage1 expects the decoded MAIN image, never the OE container.
        main_path = Path(tmp) / "stock-MAIN.bin"
        main_path.write_bytes(main)
        profile = core_builder.build_stage1(stage_dir, main_path)
        if (profile.get("pinhole_pair") is not True or profile.get("art_enabled") is not False
                or profile.get("installable") is not False):
            raise ValueError("re-linked Stage1 profile differs from pinhole-pair")
        stage1_bytes = (stage_dir / "stage1.bin").read_bytes()
        ui_bytes = (stage_dir / "ui-static/ui-static.bin").read_bytes()
        overlay = (stage_dir / "MAIN.overlay.bin").read_bytes()
        if (stage1_bytes != pair_stage1
                or sha256(stage1_bytes) != profile["stage1_sha256"]
                or (stage_dir / "stage1.flat").read_bytes() != pair_flat):
            raise ValueError("re-linked Stage1 differs from the pair target build")
        if (ui_bytes != pair_ui or sha256(ui_bytes) != profile["ui"]["bin_sha256"]
                or profile["ui"]["bin_sha256"] != targets["files"]["ui/ui-static.bin"]):
            raise ValueError("re-linked static UI differs from the pair target build")
        if sha256(main) != profile["main_sha256"]:
            raise ValueError("decoded stock MAIN hash differs from the Stage1 profile")
        labels = [edit["label"] for edit in profile["edits"]]
        if labels != [label for _, _, label in stock_identity.PATCH_SITES]:
            raise ValueError("unexpected patch-site labels in the pinhole-pair overlay")
        edits = compose(main, overlay, stage1_bytes, ui_bytes, profile)
        candidate = build_update(stock, edits)

    _check_image("candidate installer", candidate)
    parsed = oly_container.parse(candidate)
    if ([block.kind for block in parsed] != [0x100, 0x101, 0x106, 0x104]
            or parsed[1:] != blocks[1:]):
        raise ValueError("candidate changed a non-MAIN container block")
    if oly_container.reconstruct(parsed) != candidate or len(candidate) != len(stock):
        raise ValueError("candidate container failed its independent round trip")
    decoded = bytes(parsed[0].payload)
    if decoded != overlay:
        raise ValueError("decoded MAIN differs from the composed overlay")
    ui_off = core_builder.UI_BASE - CPU_BASE
    if decoded[ui_off:ui_off + len(ui_bytes)] != pair_ui:
        raise ValueError("decoded UI region differs from the pair static UI")
    stage_off = core_builder.STAGE1_BASE - CPU_BASE
    if decoded[stage_off:stage_off + len(pair_stage1)] != pair_stage1:
        raise ValueError("decoded Stage1 region differs from the pair Stage1")
    declared = bytearray(len(main))
    for offset, before, after in edits:
        declared[offset:offset + len(after)] = b"\x01" * len(after)
    stray = [i for i, (old, new) in enumerate(zip(main, decoded)) if old != new and not declared[i]]
    if stray:
        raise ValueError("decoded MAIN changed undeclared stock bytes at "
                         f"{CPU_BASE + stray[0]:#x}")

    report = dict(
        mode="pinhole-pair",
        physical_camera_test=False,
        executed_on_camera=False,
        stock_sha256=sha256(stock),
        main_sha256=sha256(main),
        overlay_sha256=sha256(overlay),
        stage1_sha256=sha256(pair_stage1),
        ui_sha256=sha256(pair_ui),
        installer=dict(path=CARD_IMAGE, bytes=len(candidate), sha256=sha256(candidate),
                       head=candidate[:4].hex(" ").upper()),
        stage1=dict(base=hex(core_builder.STAGE1_BASE), initialized=len(pair_flat),
                    memory=len(pair_stage1),
                    headroom=core_builder.STAGE1_LIMIT - core_builder.STAGE1_BASE - len(pair_stage1)),
        ui=dict(base=hex(core_builder.UI_BASE), limit=hex(core_builder.UI_LIMIT),
                initialized_bytes=profile["ui"]["initialized_bytes"],
                bss_bytes=profile["ui"]["bss_bytes"],
                memory_bytes=profile["ui"]["memory_bytes"],
                headroom=core_builder.UI_LIMIT - (core_builder.UI_BASE + profile["ui"]["memory_bytes"]),
                bin_sha256=sha256(pair_ui)),
        edits=[dict(address=edit["address"], label=edit["label"],
                    before_sha256=sha256(bytes.fromhex(edit["before"])),
                    after_sha256=sha256(bytes.fromhex(edit["after"])),
                    length=len(edit["before"]) // 2) for edit in profile["edits"]],
        regions=[dict(address=region["address"], label=region["label"],
                      length=len(region["after"]) // 2) for region in profile["regions"]],
        decoded_main_matches_overlay=True,
        stage1_region_equals_pair_build=True,
        ui_region_equals_pair_build=True,
        undeclared_main_bytes=0,
        blocks=[block.metadata() for block in parsed],
        linked=linked,
    )
    return candidate, report


def read_me(installer_sha, recovery_sha):
    return (
        "E-P5 1.8 针孔双 LUT 卡包（EP5_PHOTO_PINHOLE_PAIR=1）说明\n"
        "==========================================================\n"
        "证据等级：离线构建与主机模型验证。未执行固件、未连接相机、未写真实 SD 卡；\n"
        "installable=false、camera_ready=false、physical_camera_test=false。本包用于授权上机测试，\n"
        "尚未验证机身启动、拍摄、关机或恢复；不能当作已完成机身验收或可日常使用。\n"
        "\n"
        "一、这版做什么，不做什么\n"
        "----------------------------------------------------------\n"
        "1. 本版不改名、不显示自定义菜单，也不改原厂菜单文字；按键与显示仍交给原厂，使用\n"
        "   原厂「针孔」菜单文字和按键。独立 Film 页与 ART 接管均未启用。\n"
        "2. 原厂针孔 I = Warm 暖负片；针孔 II = Silver 高反差黑白；针孔 III 保留原厂针孔效果。\n"
        "   Off 只关闭附加处理，不保证得到无滤镜照片。\n"
        "3. 取景仍是原厂取景，不接管取景画面。\n"
        "4. 仅限普通 CPU0 REC_IMAGE、处理阶段 0、全尺寸 4:3 JPEG 候选路径；不支持热换卡；\n"
        "   其它模式、设置与 RAW/ORF 成片未验证。两表未匹配、配置关闭或请求不符时保留原厂请求。\n"
        "5. 固定表数据：Warm CRC32=3a82b352，Silver CRC32=4073bceb；主机模型首像素参考值\n"
        "   Warm=afad5d57、Silver=80cc8052，针孔 III/错配请求=b4ae5a57（仅作同一夹具比对）。\n"
        "\n"
        "二、卡根文件（解压后原样放卡根，目录层级不要改）\n"
        "----------------------------------------------------------\n"
        "  X:\\DCOLYMP\\E1089999.BIN            44,826,624 字节，原始 OE 容器，头 4F 45 10 80\n"
        "     SHA-256: {installer}\n"
        "  X:\\EP5MODS\\CORE.BIN                针孔双 LUT 核心\n"
        "  X:\\EP5MODS\\LUT.E5P                 LUT 插件\n"
        "  X:\\EP5MODS\\L0000002.LUT            Silver 17³ 启动表（L0000002.LUT 启动 Silver）\n"
        "  X:\\EP5MODS\\LIST.TXT                清单：LUT.E5P L0000002.LUT\n"
        "  X:\\EP5LUT\\UI.EP5                   Warm 空闲预载记录\n"
        "  X:\\EP5LUT\\INDEX.EP5                双表索引\n"
        "  X:\\EP5LUT\\L0000001.LUT             Warm 17³ 表\n"
        "  X:\\EP5LUT\\L0000002.LUT             Silver 17³ 表\n"
        "  X:\\RECOVERY\\E1089999.BIN.recovery  官方 1.8 原样恢复镜像（44,826,624 字节）\n"
        "     SHA-256: {recovery}\n"
        "  X:\\READ-ME.txt                     本文件\n"
        "  X:\\先读.txt                        上机前先读\n"
        "  X:\\SHA256SUMS                      所有卡文件的 SHA-256\n"
        "  卡根必须同时有 EP5LUT\\ 的全部四个文件；缺了它后台预载会失败，针孔 I/II 会退回原厂请求。\n"
        "  如果 DCOLYMP\\E1089999.BIN 不是 44,826,624 字节或头不是 4F 45 10 80（例如 PK 开头或\n"
        "  15MB 左右），那是压缩外壳或错误文件，不能刷，删掉重来。\n"
        "\n"
        "三、刷机与灯态（原厂 SD 更新入口）\n"
        "----------------------------------------------------------\n"
        "1. 先备份照片和设置，电池充满，使用备份卡。\n"
        "2. 关机插卡；按住 OK 再打开电源，进入原厂 SD 更新。\n"
        "3. 常亮 = 正在写：此时绝不能关机、断电、拔卡或取电池；中途断电可能变砖。\n"
        "4. 慢闪（约每秒两次均匀闪烁）= 成功：把电源开关拨到 OFF，等至少 5 秒，再松开 OK，\n"
        "   然后正常开机。\n"
        "5. 快闪/成组快闪 = 失败：先别动，保持供电，记录灯态，不要按成功处理；\n"
        "   长时间常亮不动也不要断电，先记录灯态再按第五节处理。\n"
        "6. 恢复：另拿空白卡，只放 DCOLYMP\\E1089999.BIN（把 RECOVERY\\E1089999.BIN.recovery\n"
        "   复制改名为 E1089999.BIN），不要和 EP5MODS 同卡，走同一原厂更新流程回 1.8。\n"
        "   恢复入口也进不去时不保证救砖。\n"
        "\n"
        "四、上机后拍照与读 C:\\EP5UI.STAT\n"
        "----------------------------------------------------------\n"
        "1. 原厂正常开机后无需打开任何自定义菜单，取景仍是原厂；在机内选原厂针孔 I/II/III 拍摄。\n"
        "2. 固定同一场景、ISO 200、全尺寸 4:3，依次拍针孔 I、II、III；保留相机直出 JPEG、\n"
        "   厂商标签和原厂菜单记录。\n"
        "3. 诊断文件路径为卡根 EP5UI.STAT（相机内部写 C:\\EP5UI.STAT；插回电脑就是卡根 EP5UI.STAT）。\n"
        "   旧文件可能残留，缺文件也可能是写入失败；请只检查本次正常冷启动新产生的卡根文件。\n"
        "4. 拍完后关机，把卡从相机拔出并插回电脑；保留卡根 EP5UI.STAT 原样发回（不要覆盖或删除），\n"
        "   让我读取后一起判读。\n"
        "5. C 行格式：<序号> C <phase> <file_bytes> <crc_ok> <entry> <init> <mem>。\n"
        "   C 000c … 0001 … 表示核心运行（phase=000c）且第三个字段 crc_ok=0001，载荷 CRC 校验\n"
        "   通过；旧版记录对 CRC 未取反，可能误报。\n"
        "6. U 行格式：<序号> U <flags> <mount> <plugins> <last>。\n"
        "   U 0001 … 仅表示服务已发布；flags 低位 2（0002）表示已注册运行，低位 4（0004）表示失败。\n"
        "   双片通常应读到 U 0003 0001 0001 0007（挂载号可能不同）。\n"
        "   U 末字段为上一次完成的空闲同步：0 未同步；1 等待读配置；2 配置缺失或打不开；\n"
        "   3 读取、校验或配对不符；4 效果关闭、插件禁用或强度为零；5 预载中；6 表不可用；\n"
        "   7 双表就绪。仅有 7 仍不能证明 JPEG 成片；旧版已选 Silver 的配置不自动改写，\n"
        "   需核对同版清单与 Warm 启动选择。\n"
        "7. 若缺 U 行或末字段不是 0007，按上表排查卡根 EP5LUT、EP5MODS 清单与启动表，\n"
        "   并把整个卡根 EP5UI.STAT 发回。\n"
        "\n"
        "五、出问题怎么办\n"
        "----------------------------------------------------------\n"
        "1. 花屏、半画、按键无响应或更新失败：断电重启，换恢复卡走官方 SD 更新入口恢复到 1.8。\n"
        "2. 恢复入口也进不去时，恢复镜像和 USB 线都不保证能救；不要继续通电折腾。\n"
        "3. 想停用卡上核心：关机后移走卡根 EP5MODS（以及 EP5LUT），最小 Stage1 仍在固件里。\n"
        "4. 本包未在机身上验证，JPEG 颜色、成片、RAW/ORF 隔离、退出与耗时均须实拍确认。\n"
    ).format(installer=installer_sha, recovery=recovery_sha).encode("utf-8")


def first_read(installer_sha, recovery_sha):
    return (
        "E-P5 针孔双 LUT 卡包 · 上机前先读\n"
        "=================================\n"
        "本包仅用于授权上机测试，未连接相机、未执行固件；不是已验收的日常固件。\n"
        "这版不改名、不显示自定义菜单，走原厂针孔 I/II/III：I=Warm 暖负片，\n"
        "II=Silver 高反差黑白，III=原厂针孔效果；取景仍原厂；仅限普通 CPU0 REC_IMAGE、\n"
        "阶段 0、全尺寸 4:3 JPEG 候选路径，不支持热换卡。\n"
        "\n"
        "1. 卡根必须同时有：\n"
        "   DCOLYMP/E1089999.BIN（44,826,624 字节，头 4F 45 10 80，SHA-256 {installer}）\n"
        "   EP5MODS/（CORE.BIN、LUT.E5P、L0000002.LUT、LIST.TXT）\n"
        "   EP5LUT/（UI.EP5、INDEX.EP5、L0000001.LUT、L0000002.LUT；缺它后台预载会失败）\n"
        "   RECOVERY/E1089999.BIN.recovery（官方 1.8，SHA-256 {recovery}）\n"
        "   READ-ME.txt、先读.txt、SHA256SUMS\n"
        "\n"
        "2. 核对 SHA256SUMS 与 DCOLYMP/E1089999.BIN 大小/头；电池充满，备份照片和设置。\n"
        "3. 关机插卡，按住 OK 再开电源进入原厂 SD 更新。\n"
        "   常亮 = 正在写，绝不能断电/关机/拔卡/取电池。\n"
        "   慢闪（约每秒两次均匀闪烁）= 成功，把开关拨到 OFF，等至少 5 秒再松开 OK，然后开机。\n"
        "   快闪/成组快闪 = 失败，先别动，保持供电并记录灯态；不要按成功处理。\n"
        "4. 开机后取景仍是原厂；用原厂针孔 I/II/III 实拍（固定场景、ISO 200、全尺寸 4:3 JPEG）。\n"
        "5. 关机拔卡，把卡插回电脑；把卡根新生成的 EP5UI.STAT 原样发回让我读。\n"
        "   通常看 C 行 000c … 0001（核心运行且 CRC 通过）与 U 行 U 0003 … 0007（双表就绪）。\n"
        "   详细规则、灯态和恢复步骤见 READ-ME.txt。\n"
        "6. 恢复：另拿空白卡，只放 RECOVERY/E1089999.BIN.recovery 改名的 DCOLYMP/E1089999.BIN，\n"
        "   不要和 EP5MODS 放在同一张卡上。\n"
    ).format(installer=installer_sha, recovery=recovery_sha).encode("utf-8")


def _card_files(root):
    root = Path(root)
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("card package may not contain symlinks: " + str(path))
        if path.is_file():
            files.append(path.relative_to(root).as_posix())
    return files


def _sums_bytes(root):
    root = Path(root)
    lines = []
    for name in sorted(_card_files(root)):
        if name == "SHA256SUMS":
            continue
        lines.append(f"{sha256((root / name).read_bytes())}  {name}\n")
    return "".join(lines).encode("utf-8")


def _write_zip(members, target):
    target = Path(target)
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "x", ZIP_DEFLATED) as bundle:
        for name in sorted(members):
            info = ZipInfo(name, (2026, 12, 27, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            if not name.isascii():
                info.flag_bits |= 0x800
            bundle.writestr(info, members[name])
    with ZipFile(target) as bundle:
        if bundle.testzip():
            raise ValueError("corrupt ZIP: " + str(target))
        if sorted(bundle.namelist()) != sorted(members):
            raise ValueError("ZIP member list differs from the card layout")
        for name, data in members.items():
            if bundle.read(name) != data:
                raise ValueError("ZIP readback mismatch: " + name)


def verify_card_root(card_root, zip_path=None, pair_build=None, card_offline=None,
                     installer_report=None):
    """Fail-closed check of the assembled card root (and optional ZIP)."""
    from external.oly_fw_analysis.tools import oly_container
    from ep5studio.native_card import inspect_card
    from ep5studio.wire import unpack_lut
    from tools.compile_lut import camera_pair_files

    card_root = Path(card_root)
    expected_files = sorted({
        CARD_IMAGE, RECOVERY_IMAGE, *CARD_DOCS, "SHA256SUMS",
        *(f"EP5MODS/{name}" for name in EP5MODS_FILES),
        *(f"EP5LUT/{name}" for name in EP5LUT_FILES),
    })
    present = _card_files(card_root)
    if present != expected_files:
        raise ValueError("card root file set differs: "
                         f"missing={sorted(set(expected_files) - set(present))} "
                         f"extra={sorted(set(present) - set(expected_files))}")
    installer = (card_root / CARD_IMAGE).read_bytes()
    recovery = (card_root / RECOVERY_IMAGE).read_bytes()
    if installer_report is not None and installer_report["installer"]["sha256"] != sha256(installer):
        raise ValueError("card installer differs from the composed installer report")
    _check_image(CARD_IMAGE, installer)
    _check_image(RECOVERY_IMAGE, recovery)
    if sha256(recovery) != STOCK_SHA256:
        raise ValueError("recovery image is not the official 1.8 container")
    stock = STOCK_PATH.read_bytes()
    check_stock(stock)
    if recovery != stock:
        raise ValueError("recovery bytes differ from the official stock container")

    # Parse the raw OE container independently: signatures, header/trailer
    # agreement, checksums and exact round trip are all checked by parse().
    parsed = oly_container.parse(installer)
    blocks = oly_container.parse(stock)
    if ([block.kind for block in parsed] != [0x100, 0x101, 0x106, 0x104]
            or parsed[1:] != blocks[1:] or oly_container.reconstruct(parsed) != installer):
        raise ValueError("installer container framing does not match stock")
    decoded = bytes(parsed[0].payload)
    stock_main = bytes(blocks[0].payload)
    stock_identity.verify(stock_main)

    ep5mods_dir, ep5lut_dir = card_root / "EP5MODS", card_root / "EP5LUT"
    if {p.name for p in ep5mods_dir.iterdir()} != EP5MODS_FILES:
        raise ValueError("EP5MODS file set is not the pinhole-pair card set")
    if {p.name for p in ep5lut_dir.iterdir()} != EP5LUT_FILES:
        raise ValueError("EP5LUT file set is not the pinhole pair data set")
    if (card_root / "EP5MODS/LIST.TXT").read_bytes() != LIST_BYTES:
        raise ValueError("LIST.TXT does not start Silver as L0000002.LUT")
    looks = camera_pair_files()
    for name in EP5LUT_FILES:
        if (ep5lut_dir / name).read_bytes() != looks[name]:
            raise ValueError("EP5LUT file differs from canonical pair data: " + name)
    if (ep5mods_dir / "L0000002.LUT").read_bytes() != looks["L0000002.LUT"]:
        raise ValueError("EP5MODS seed LUT differs from canonical Silver")
    for number, crc in ((1, WARM_CRC32), (2, SILVER_CRC32)):
        raw = (ep5lut_dir / f"L{number:07d}.LUT").read_bytes()
        num, table = unpack_lut(raw)
        if num != number or len(table) != 29478 or zlib.crc32(table) != crc:
            raise ValueError(f"pair LUT {number} number/size/CRC mismatch")
    if card_offline is not None:
        offline = Path(card_offline)
        report = inspect_card(offline)
        if report["modes"] != ["pinhole-pair"]:
            raise ValueError("offline card is not pinhole-pair")
        for name in EP5MODS_FILES:
            if (ep5mods_dir / name).read_bytes() != (offline / "EP5MODS" / name).read_bytes():
                raise ValueError("card EP5MODS differs from offline build: " + name)
        for name in EP5LUT_FILES:
            if (ep5lut_dir / name).read_bytes() != (offline / "EP5LUT" / name).read_bytes():
                raise ValueError("card EP5LUT differs from offline build: " + name)

    if pair_build is not None:
        from tools import build_native_core as core_builder
        pair_build = Path(pair_build)
        targets = json.loads((pair_build / "pair-targets.json").read_text(encoding="utf-8"))
        stage = targets["stage1"]
        pair_flat = (pair_build / "stage1/stage1.flat").read_bytes()
        if (len(pair_flat) != stage["initialized"]
                or sha256(pair_flat) != targets["files"]["stage1/stage1.flat"]):
            raise ValueError("pair Stage1 flat span/hash differs from target manifest")
        pair_stage1 = pair_flat + b"\x00" * (stage["memory"] - len(pair_flat))
        pair_ui = (pair_build / "ui/ui-static.bin").read_bytes()
        if sha256(pair_ui) != targets["files"]["ui/ui-static.bin"]:
            raise ValueError("pair UI hash differs from target manifest")
        stage_off = core_builder.STAGE1_BASE - CPU_BASE
        ui_off = core_builder.UI_BASE - CPU_BASE
        if decoded[stage_off:stage_off + len(pair_stage1)] != pair_stage1:
            raise ValueError("decoded MAIN Stage1 region differs from the pair build")
        if decoded[ui_off:ui_off + len(pair_ui)] != pair_ui:
            raise ValueError("decoded MAIN UI region differs from the pair build")
        # Every byte outside the ten declared patch sites and two static regions
        # must be untouched stock MAIN.
        allowed = bytearray(len(stock_main))
        for address, expected, _ in stock_identity.PATCH_SITES:
            offset = address - CPU_BASE
            allowed[offset:offset + len(bytes.fromhex(expected))] = b"\x01" * (len(expected) // 2)
        allowed[stage_off:stage_off + len(pair_stage1)] = b"\x01" * len(pair_stage1)
        allowed[ui_off:ui_off + len(pair_ui)] = b"\x01" * len(pair_ui)
        stray = [i for i, (old, new) in enumerate(zip(stock_main, decoded))
                 if old != new and not allowed[i]]
        if stray:
            raise ValueError("decoded MAIN contains undeclared changes at "
                             f"{CPU_BASE + stray[0]:#x}")

    readme = (card_root / "READ-ME.txt").read_text(encoding="utf-8")
    first = (card_root / "先读.txt").read_text(encoding="utf-8")
    installer_sha, recovery_sha = sha256(installer), sha256(recovery)
    for token in READ_ME_REQUIRED:
        if token not in readme:
            raise ValueError("READ-ME.txt missing required fact token: " + token)
    if installer_sha not in readme or recovery_sha not in readme:
        raise ValueError("READ-ME.txt does not print both image hashes")
    if installer_sha not in first or recovery_sha not in first:
        raise ValueError("先读.txt does not print both image hashes")
    for token in ("不改名", "不显示自定义菜单", "EP5LUT", "EP5UI.STAT", "插回电脑", "常亮", "快闪", "慢闪"):
        if token not in first:
            raise ValueError("先读.txt missing required fact token: " + token)
    stale = [marker for marker in STALE_MARKERS if marker in readme + first]
    if stale:
        raise ValueError("card documents carry stale/wrong claims: " + ", ".join(stale))

    sums_raw = (card_root / "SHA256SUMS").read_bytes()
    if b"\r" in sums_raw:
        raise ValueError("SHA256SUMS must use LF line endings for sha256sum -c")
    sums = {}
    for number, line in enumerate(sums_raw.decode("utf-8").splitlines(), 1):
        digest, sep, name = line.partition("  ")
        if not sep or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"SHA256SUMS line {number} is malformed")
        if name in sums or name == "SHA256SUMS":
            raise ValueError("SHA256SUMS duplicates or lists itself")
        sums[name] = digest
    expected_sums = {name: sha256((card_root / name).read_bytes())
                     for name in expected_files if name != "SHA256SUMS"}
    if sums != expected_sums:
        raise ValueError("SHA256SUMS entries or digests do not match the card files")
    if zip_path is not None:
        members = {path.relative_to(card_root).as_posix(): path.read_bytes()
                   for path in sorted(card_root.rglob("*")) if path.is_file()}
        with ZipFile(zip_path) as bundle:
            if bundle.testzip() or sorted(bundle.namelist()) != sorted(members):
                raise ValueError("ZIP members differ from the card root")
            for name, data in members.items():
                if bundle.read(name) != data:
                    raise ValueError("ZIP readback differs: " + name)

    files_report = {}
    for name in expected_files:
        data = (card_root / name).read_bytes()
        files_report[name] = dict(bytes=len(data), sha256=sha256(data))
    return dict(
        ok=True,
        card_root=str(card_root),
        zip=None if zip_path is None else dict(
            path=str(zip_path), bytes=Path(zip_path).stat().st_size,
            sha256=sha256(Path(zip_path).read_bytes())),
        files=files_report,
        installer=dict(path=CARD_IMAGE, bytes=len(installer), sha256=installer_sha,
                       head=installer[:4].hex(" ").upper()),
        recovery=dict(path=RECOVERY_IMAGE, bytes=len(recovery), sha256=recovery_sha),
        decoded_main_sha256=sha256(decoded),
        stage1_region_equals_pair_build=pair_build is not None,
        ui_region_equals_pair_build=pair_build is not None,
        blocks=[block.metadata() for block in parsed],
        looks=dict(Warm=dict(crc32=f"{WARM_CRC32:08x}", model_first_pixel="afad5d57"),
                   Silver=dict(crc32=f"{SILVER_CRC32:08x}", model_first_pixel="80cc8052"),
                   pinhole_iii_and_mismatch_model_first_pixel="b4ae5a57"),
        sha256sums_entries=len(sums),
        sha256sums_line_endings="LF",
        physical_camera_test=False,
        executed_on_camera=False,
    )


def build_card(pair_build, card_offline, out, zip_path=None, stock_path=STOCK_PATH):
    """Create one complete card root and (optionally) its ZIP, then gate it."""
    from ep5studio.native_card import inspect_card
    from tools import verify_native_card

    out = Path(out)
    if out.exists():
        raise FileExistsError(out)
    card_offline = Path(card_offline)
    offline_report = inspect_card(card_offline)
    if offline_report["modes"] != ["pinhole-pair"]:
        raise ValueError("offline card is not pinhole-pair")
    targets = json.loads(Path(pair_build, "pair-targets.json").read_text(encoding="utf-8"))
    if (sha256((card_offline / "EP5MODS/CORE.BIN").read_bytes()) != targets["files"]["core/CORE.BIN"]
            or sha256((card_offline / "EP5MODS/LUT.E5P").read_bytes()) != targets["files"]["lut.ep5p"]):
        raise ValueError("offline card core/plugin differs from the pair target build")
    # Match the exact card profile against the linked set before packaging.
    verify_report = inspect_card(card_offline)
    verify_native_card.check_pair_build(pair_build, verify_report)
    verify_report["scope"] = (
        "Exact card directory: frozen LIST.TXT grammar, E5P1 layout/relocation/CRC, "
        "arena fit, EP5LUT01/EP5CFG01 assets and SHA-256 readback; no ISP, cache or JPEG evidence")
    installer, installer_report = make_installer(pair_build, stock_path)
    recovery = Path(stock_path).read_bytes()
    if sha256(recovery) != STOCK_SHA256:
        raise ValueError("stock recovery hash mismatch")
    docs = {
        "READ-ME.txt": read_me(sha256(installer), sha256(recovery)),
        "先读.txt": first_read(sha256(installer), sha256(recovery)),
    }
    members = {
        CARD_IMAGE: installer,
        RECOVERY_IMAGE: recovery,
        **{f"EP5MODS/{name}": (card_offline / "EP5MODS" / name).read_bytes()
           for name in sorted(EP5MODS_FILES)},
        **{f"EP5LUT/{name}": (card_offline / "EP5LUT" / name).read_bytes()
           for name in sorted(EP5LUT_FILES)},
        **docs,
    }
    out.mkdir(parents=True, exist_ok=False)
    for name, data in members.items():
        path = out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    (out / "SHA256SUMS").write_bytes(_sums_bytes(out))
    if zip_path is not None:
        all_members = {name: (out / name).read_bytes() for name in _card_files(out)}
        _write_zip(all_members, zip_path)
    report = verify_card_root(out, zip_path, pair_build, card_offline, installer_report)
    report["offline_card"] = offline_report
    report["verify_report"] = verify_report
    report["installer_build"] = installer_report
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pair-build", type=Path, required=True,
                        help="output of tools/build_native_core.py --pair-targets")
    parser.add_argument("--card", type=Path, required=True,
                        help="offline card directory from build_native_card.py --mode pinhole-pair")
    parser.add_argument("--stock", type=Path, default=STOCK_PATH)
    parser.add_argument("--out", type=Path, required=True,
                        help="new complete card root directory")
    parser.add_argument("--zip", type=Path, default=None,
                        help="optional distribution ZIP path (each member at card-root relative path)")
    parser.add_argument("--report", type=Path, default=None,
                        help="optional JSON verification report")
    args = parser.parse_args()
    result = build_card(args.pair_build, args.card, args.out, args.zip, args.stock)
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                               encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
