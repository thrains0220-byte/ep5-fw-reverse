"""Build and inspect EP5MODS card directories for the native core (offline only).

This module owns the card layout shared by Studio and the command line tools:
`CORE.BIN`, the modules named by `LIST.TXT`, the `EP5LUT01`/`EP5CFG01` assets,
the CRLF manifest and the SHA-256 readback. It performs no device I/O, never
writes outside the requested output directory and publishes the finished
directory with a single rename so a failed run leaves nothing behind.

The frozen startup grammar in `firmware/core/startup.c` accepts module and asset
names of 5..12 characters from `A-Z`, `0-9`, `_` and `-`. That limit is why the
deployable grain-only Film package is published as `GRAIN.E5P`; the build
artifact keeps the descriptive name `FILM_GRAIN.ep5p`.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
import zlib

from .wire import TABLE_BYTES_BY_SIDE, pack_lut, unpack_lut

PROFILE = 0x45108180
CORE_MAGIC = 0x31433545
PLUGIN_MAGIC = 0x31503545
PLUGIN_ISA = 89
CORE_BASE = 0x7e12a000
CORE_LIMIT = 0x7e12f000
ARENA_BYTES = 4096
ARENA_ALIGN = 32
ASSET_ARENA = 3072
PLAIN_ARENA = 1024
PACKAGE_LIMIT = 4096

CFG01_MAGIC = b"EP5CFG01"
CFG01_VERSION = 1
CFG01_KIND_FILM_FX = 1
CFG01_HEADER_BYTES = 36
CFG01_FILM_PAYLOAD_BYTES = 32
CFG01_MAX_BYTES = 256
CFG01_MAX_WIDTH = 4608
LIGHT_SCRATCH_BYTES = 9 * CFG01_MAX_WIDTH
CLARITY_SCRATCH_BYTES = 1056
MAX_SCRATCH_BYTES = LIGHT_SCRATCH_BYTES + CLARITY_SCRATCH_BYTES
TINTS = ("warm", "amber", "red")

MODULE_RULE = re.compile(r"[A-Z0-9_-]{1,8}\.E5P\Z")
ASSET_RULE = re.compile(r"[A-Z0-9_-]{1,8}\.(?:LUT|CFG)\Z")

CARD_FOLDER = "EP5MODS"
SIDE_FILES = ("manifest.json", "SHA256SUMS", "先读.txt")


@dataclass(frozen=True)
class Entry:
    """One LIST.TXT line: a module and its optional single asset."""
    module: str
    asset: str | None = None

    def __post_init__(self):
        if not isinstance(self.module, str) or not MODULE_RULE.match(self.module):
            raise ValueError(f"模块名必须为 5–12 位大写 A-Z/0-9/_/- 加 .E5P：{self.module!r}")
        if self.asset is not None and (not isinstance(self.asset, str) or not ASSET_RULE.match(self.asset)):
            raise ValueError(f"资产名必须为 5–12 位大写 A-Z/0-9/_/- 加 .LUT/.CFG：{self.asset!r}")

    @property
    def line(self):
        return self.module if self.asset is None else f"{self.module} {self.asset}"

    @property
    def kind(self):
        return None if self.asset is None else self.asset[-3:]

    @property
    def capacity(self):
        return PLAIN_ARENA if self.asset is None else ASSET_ARENA


MODES = {
    "lut": (Entry("LUT.E5P", "L0000001.LUT"),),
    "mono": (Entry("MONO.E5P"),),
    "lut-mono": (Entry("LUT.E5P", "L0000001.LUT"), Entry("MONO.E5P")),
    "mono-lut": (Entry("MONO.E5P"), Entry("LUT.E5P", "L0000001.LUT")),
    "film": (Entry("GRAIN.E5P", "FILM0001.CFG"),),
    "film-mono": (Entry("GRAIN.E5P", "FILM0001.CFG"), Entry("MONO.E5P")),
    "mono-film": (Entry("MONO.E5P"), Entry("GRAIN.E5P", "FILM0001.CFG")),
    "off": (),
}
FILM_MODES = ("film", "film-mono", "mono-film")
LUT_MODES = ("lut", "lut-mono", "mono-lut")


# ─── E5P1 / CORE.BIN validation (shared with tools/prepare_native_core_card.py)
def header(raw, magic):
    if len(raw) < 64:
        raise ValueError("truncated executable header")
    h = struct.unpack_from("<16I", raw)
    if h[:4] != (magic, 64, 1, PROFILE) or zlib.crc32(raw[:60]) != h[15]:
        raise ValueError("wrong executable profile/header CRC")
    return h


def validate_core(raw):
    h = header(raw, CORE_MAGIC)
    if (h[4] != CORE_BASE or not 0 <= h[7] < h[5] <= h[6] <= CORE_LIMIT - CORE_BASE
            or len(raw) != 64 + h[5] or any(h[9:15]) or zlib.crc32(raw[64:]) != h[8]):
        raise ValueError("invalid core layout or payload CRC")
    return {"initialized_bytes": h[5], "memory_bytes": h[6], "load_base": hex(h[4])}


def validate_plugin(raw, capacity):
    h = header(raw, PLUGIN_MAGIC)
    initialized, bss, executable, start, stop, count = h[5:11]
    if (h[4] != PLUGIN_ISA or not 0 < initialized <= 0x40000 or bss > 0x40000 - initialized
            or initialized + bss > capacity or not 0 < executable <= initialized
            or start >= executable or stop >= executable or count > initialized // 4
            or len(raw) != 64 + initialized + count * 4 or len(raw) > PACKAGE_LIMIT
            or any(h[13:15])):
        raise ValueError("invalid plugin layout or arena capacity")
    payload, relocations = raw[64:64 + initialized], raw[64 + initialized:]
    if zlib.crc32(payload) != h[11] or zlib.crc32(relocations) != h[12]:
        raise ValueError("invalid plugin payload/relocation CRC")
    previous = -4
    for offset, in struct.iter_unpack("<I", relocations):
        if (offset < previous + 4 or offset + 4 > initialized
                or struct.unpack_from("<I", payload, offset)[0] >= initialized + bss):
            raise ValueError("invalid plugin relocation")
        previous = offset
    return {"initialized_bytes": initialized, "memory_bytes": initialized + bss,
            "arena_bytes": capacity, "relocations": count}


def arena_bytes(entries, info=None):
    """Mirror the platform allocation order: 32-byte align, then reserve."""
    used = 0
    for entry in entries:
        used = (used + ARENA_ALIGN - 1) & ~(ARENA_ALIGN - 1)
        used += entry.capacity
    if info is not None:
        used = 0
        for entry in entries:
            used = (used + ARENA_ALIGN - 1) & ~(ARENA_ALIGN - 1)
            used += info[entry.module]["arena_bytes"]
    if used > ARENA_BYTES:
        raise ValueError(f"插件清单需要 {used} B，超过 {ARENA_BYTES} B 原生 arena"
                         "（LUT 与 Film 默认互斥）")
    return used


# ─── EP5CFG01 Film FX configuration
@dataclass(frozen=True)
class FilmConfig:
    """Grain-only defaults; spatial FX must be requested explicitly."""
    amount_q8: int = 256
    grain: int = 50
    halation: int = 0
    bloom: int = 0
    halo_tint: int = 0
    clarity: int = 0
    seed_policy: int = 0

    def __post_init__(self):
        for name, low, high in (("amount_q8", 0, 256), ("grain", 0, 100), ("halation", 0, 100),
                                ("bloom", 0, 100), ("clarity", 0, 100), ("halo_tint", 0, 2),
                                ("seed_policy", 0, 0)):
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"Film 配置 {name}={value!r} 超出 {low}..{high}")

    @property
    def spatial(self):
        return self.halation or self.bloom or self.clarity

    @property
    def scratch_bytes(self):
        light = LIGHT_SCRATCH_BYTES if (self.halation or self.bloom) else 0
        return light + (CLARITY_SCRATCH_BYTES if self.clarity else 0)

    def payload(self):
        out = bytearray(CFG01_FILM_PAYLOAD_BYTES)
        struct.pack_into("<I", out, 0, self.amount_q8)
        out[4:9] = bytes((self.grain, self.halation, self.bloom, self.halo_tint, self.clarity))
        struct.pack_into("<I", out, 12, self.seed_policy)
        return bytes(out)

    def to_dict(self):
        return dict(amount_q8=self.amount_q8, grain=self.grain, halation=self.halation,
                    bloom=self.bloom, halo_tint=self.halo_tint, halo_tint_name=TINTS[self.halo_tint],
                    clarity=self.clarity, seed_policy=self.seed_policy,
                    scratch_bytes=self.scratch_bytes)


def pack_cfg01(config):
    if not isinstance(config, FilmConfig):
        raise TypeError("expected FilmConfig")
    payload = config.payload()
    header = bytearray(CFG01_HEADER_BYTES)
    header[:8] = CFG01_MAGIC
    struct.pack_into("<HH", header, 8, CFG01_VERSION, CFG01_KIND_FILM_FX)
    struct.pack_into("<IIIII", header, 12, CFG01_HEADER_BYTES, CFG01_FILM_PAYLOAD_BYTES,
                     config.scratch_bytes, 0, zlib.crc32(payload))
    struct.pack_into("<I", header, 32, zlib.crc32(header[:32]))
    return bytes(header) + payload


def unpack_cfg01(raw):
    """Validate an EP5CFG01 file and return its Film configuration."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) < CFG01_HEADER_BYTES:
        raise ValueError("EP5CFG01 文件被截断")
    if len(raw) > CFG01_MAX_BYTES:
        raise ValueError("EP5CFG01 文件超过 256 B")
    magic, version, kind = raw[:8], struct.unpack_from("<H", raw, 8)[0], struct.unpack_from("<H", raw, 10)[0]
    header_bytes, payload_bytes, scratch, reserved = struct.unpack_from("<IIII", raw, 12)
    payload_crc, header_crc = struct.unpack_from("<II", raw, 28)
    if magic != CFG01_MAGIC:
        raise ValueError("EP5CFG01 魔数错误")
    if version != CFG01_VERSION or kind != CFG01_KIND_FILM_FX:
        raise ValueError("EP5CFG01 版本或类型不受支持")
    if header_bytes != CFG01_HEADER_BYTES or payload_bytes != CFG01_FILM_PAYLOAD_BYTES:
        raise ValueError("EP5CFG01 长度字段错误")
    if reserved != 0 or scratch > MAX_SCRATCH_BYTES:
        raise ValueError("EP5CFG01 保留字段非零或 scratch 超限")
    if len(raw) != header_bytes + payload_bytes:
        raise ValueError("EP5CFG01 存在尾随字节")
    if zlib.crc32(raw[:32]) != header_crc or zlib.crc32(raw[36:]) != payload_crc:
        raise ValueError("EP5CFG01 CRC 校验失败")
    payload = raw[36:]
    if any(payload[9:12]) or any(payload[16:32]):
        raise ValueError("EP5CFG01 载荷保留字段非零")
    config = FilmConfig(amount_q8=struct.unpack_from("<I", payload, 0)[0], grain=payload[4],
                        halation=payload[5], bloom=payload[6], halo_tint=payload[7],
                        clarity=payload[8], seed_policy=struct.unpack_from("<I", payload, 12)[0])
    if scratch < config.scratch_bytes:
        raise ValueError(f"EP5CFG01 scratch 不足以支持已启用效果：{scratch} < {config.scratch_bytes}")
    return config


# ─── LIST.TXT
def render_list(entries):
    if not isinstance(entries, (tuple, list)) or any(not isinstance(e, Entry) for e in entries):
        raise ValueError("清单条目无效")
    if len({e.module for e in entries}) != len(entries):
        raise ValueError("同一模块不能在清单中出现两次")
    if not entries:
        return b""
    return ("\r\n".join(e.line for e in entries) + "\r\n").encode("ascii")


def parse_list(raw):
    if not isinstance(raw, (bytes, bytearray)):
        raise ValueError("LIST.TXT 必须是字节")
    if raw and not raw.endswith(b"\r\n"):
        raise ValueError("LIST.TXT 每行必须以 CRLF 结束")
    text = raw.decode("ascii", "strict")
    if "\n" in text.replace("\r\n", ""):
        raise ValueError("LIST.TXT 必须使用 CRLF 行尾")
    entries = []
    for number, line in enumerate(text.split("\r\n")[:-1] if text else (), 1):
        if not line:
            raise ValueError(f"LIST.TXT 第 {number} 行为空行")
        parts = line.split(" ")
        if len(parts) > 2 or any(not part for part in parts):
            raise ValueError(f"LIST.TXT 第 {number} 行格式无效：{line!r}")
        entries.append(Entry(*parts))
    if len({e.module for e in entries}) != len(entries):
        raise ValueError("LIST.TXT 重复模块")
    return tuple(entries)


# ─── publishing
def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write(path, data):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


PAIR_ENTRIES = (Entry("LUT.E5P", "L0000002.LUT"),)


def _pair_data():
    from tools.compile_lut import camera_pair_files
    files = camera_pair_files()
    # Match the two fixed resident identities checked by native_runtime.c.
    for i, crc in enumerate((0x3a82b352, 0x4073bceb), 1):
        number, table = unpack_lut(files[f"L{i:07d}.LUT"])
        if number != i or len(table) != TABLE_BYTES_BY_SIDE[17] or zlib.crc32(table) != crc:
            raise ValueError("双片色表编号、尺寸或 CRC 与运行时不一致")
    return files


def _pair_profile(core, manifest):
    if (manifest.get("pinhole_pair") is not True or manifest.get("art_enabled") is not False
            or manifest.get("sha256") != _sha(core) or manifest.get("installable") is not False):
        raise ValueError("双片核心构建标记或 SHA-256 不匹配")
    return {k: manifest[k] for k in ("pinhole_pair", "art_enabled", "sha256", "installable")}


def publish_pinhole_pair(out, core, lut, manifest):
    profile = _pair_profile(core, manifest)
    looks = _pair_data()
    files = {"CORE.BIN": core, "LUT.E5P": lut, "LIST.TXT": render_list(PAIR_ENTRIES),
             "L0000002.LUT": looks["L0000002.LUT"]}
    return publish(out, PAIR_ENTRIES, files, looks=looks,
                   purpose="仅供离线核对，不可刷机。Silver 2 号表启动，Warm 1 号表空闲预载。"
                           "针孔 I 选择 Warm，II 选择 Silver，III 保留原厂效果。需配套双片 Stage1。",
                   extra=dict(mode="pinhole-pair", lut_side=17, build_profile=profile,
                              seed=2, preload=1, tier="offline-candidate"))


def _readme(purpose, pair=False):
    return (
        "E-P5 原生基座研究目录，尚未通过机身验收。\n"
        f"{purpose}\n"
        "这不是可直接安装的升级固件；原厂固件不会读取这些文件。\n"
        "CORE.BIN 由配套 Stage1 启动，业务功能来自 LIST.TXT 指定的独立插件。\n"
        + ("仅限全尺寸 4:3 JPEG 候选路径，不支持热换卡。\n" if pair else
           "当前版本更换名单/色表/纹理须关机，使用针孔 I、全尺寸 4:3 路径；不支持热换卡或机内选表。\n")
        + "内存驻留、缓存、ISP 像素格式和实际成片仍须机身确认，不能视为已完成直出固件。\n"
        "installable=false、camera_ready=false、physical_camera_test=false。\n"
    ).encode("utf-8")


def publish(out, entries, files, *, purpose, extra, looks=None):
    """Write EP5MODS plus manifest/SHA256SUMS/先读.txt and rename into place."""
    out = Path(out)
    if out.exists():
        raise FileExistsError(out)
    entries = tuple(entries)
    payload = {name: bytes(data) for name, data in files.items()}
    core_info = validate_core(payload["CORE.BIN"])
    info = {}
    for entry in entries:
        raw = payload.get(entry.module)
        if raw is None:
            raise ValueError(f"缺少模块文件：{entry.module}")
        info[entry.module] = validate_plugin(raw, entry.capacity)
        if entry.asset is not None and entry.asset not in payload:
            raise ValueError(f"缺少资产文件：{entry.asset}")
    used = arena_bytes(entries, info)
    expected = {"CORE.BIN", "LIST.TXT", *(e.module for e in entries),
                *(e.asset for e in entries if e.asset is not None)}
    if set(payload) != expected:
        raise ValueError(f"卡包文件集合与清单不符：{sorted(set(payload) ^ expected)}")
    report = dict(schema=2, mode=extra["mode"], tier="model-verified", installable=False,
                  camera_ready=False, physical_camera_test=False, plugin_arena_bytes=used,
                  arena_bytes=ARENA_BYTES, card=str(out), core=dict(core_info, sha256=_sha(payload["CORE.BIN"])),
                  plugins={name: dict(record, sha256=_sha(payload[name])) for name, record in info.items()},
                  entries=[dict(module=e.module, asset=e.asset, arena_bytes=info[e.module]["arena_bytes"])
                           for e in entries],
                  files={name: _sha(data) for name, data in payload.items()})
    report.update(extra)
    if looks is not None:
        if entries != PAIR_ENTRIES or looks != _pair_data():
            raise ValueError("双片预载目录不匹配")
        report["looks"] = {name: _sha(raw) for name, raw in looks.items()}

    out.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=out.parent, prefix=".ep5-card-"))
    try:
        card = stage / CARD_FOLDER
        card.mkdir()
        for name in sorted(payload):
            _write(card / name, payload[name])
        manifest = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        sums = "".join(f"{report['files'][name]}  {CARD_FOLDER}/{name}\n" for name in sorted(report["files"]))
        if looks is not None:
            (stage / "EP5LUT").mkdir()
            for name, raw in sorted(looks.items()):
                _write(stage / "EP5LUT" / name, raw)
                sums += f"{report['looks'][name]}  EP5LUT/{name}\n"
        _write(stage / "manifest.json", manifest.encode("utf-8"))
        _write(stage / "SHA256SUMS", sums.encode("ascii"))
        _write(stage / "先读.txt", _readme(purpose, looks is not None))
        for name, digest in report["files"].items():
            if _sha((card / name).read_bytes()) != digest:
                raise ValueError(f"输出读回校验失败：{name}")
        if json.loads((stage / "manifest.json").read_text(encoding="utf-8")) != report:
            raise ValueError("manifest 读回校验失败")
        if looks is not None:
            inspect_card(stage)
        stage.rename(out)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return report


def require_grain_package(raw, manifest=None, name="GRAIN.E5P"):
    """Accept only the deployable grain-only Film package, never FILM_FULL_FUTURE."""
    raw = bytes(raw)
    if len(raw) > ASSET_ARENA:
        # The full/spatial-FX variant is 4,148 B; name the reason before the
        # generic layout validation so the refusal explains itself.
        raise ValueError(
            f"Film 包 {len(raw)} B 超过 {ASSET_ARENA} B arena 预留：full/空间 FX 变体"
            f"（FILM_FULL_FUTURE.ep5p = 4,148 B > 3,072 B）保持 non-deployable/future，"
            "只能部署 grain-only 变体")
    info = validate_plugin(raw, ASSET_ARENA)
    if manifest is not None:
        manifest = dict(manifest)
        if manifest.get("variant") != "grain":
            raise ValueError(f"默认部署只接受 grain 变体（grain-only），拒绝 "
                             f"{manifest.get('variant')!r}：full 空间 FX 变体为 "
                             "non-deployable/future")
        if manifest.get("deployable") is not True:
            raise ValueError("默认部署只接受 deployable=true 的 grain 包，"
                             "full 空间 FX 包保持 non-deployable/future")
        if manifest.get("sha256") and manifest["sha256"] != _sha(raw):
            raise ValueError("Film 包与构建清单 SHA-256 不一致")
    return dict(info, package_bytes=len(raw), sha256=_sha(raw), module=name,
                variant="grain", deployable=True,
                variant_unverified=manifest is None)


def publish_lut_card(out, *, core, lut=None, mono=None, table=None, mode="lut", asset_number=1,
                     project=None, purpose="LUT 卡包：CORE.BIN + LUT 插件 + 17³/33³ 色表。"):
    """Publish a LUT/MONO/off card from already built bytes.

    `lut` and `table` are only required by the modes whose LIST.TXT references
    `LUT.E5P`; a mono-only or off card must not be forced to carry an unused
    LUT plugin or colour table.
    """
    if mode not in LUT_MODES + ("mono", "off"):
        raise ValueError(f"不是 LUT 模式：{mode!r}")
    entries = MODES[mode]
    needs_lut = any(entry.module == "LUT.E5P" for entry in entries)
    if needs_lut:
        if lut is None:
            raise ValueError(f"{mode} 模式需要 LUT.E5P")
    if table is not None and len(table) not in TABLE_BYTES_BY_SIDE.values():
        raise ValueError("色表长度必须为 17³ 或 33³ RGB16LE")
    if needs_lut and table is None:
        raise ValueError(f"{mode} 模式需要 17³ 或 33³ 色表")
    if mono is not None:
        validate_plugin(bytes(mono), PLAIN_ARENA)
    files = {"CORE.BIN": bytes(core)}
    if needs_lut:
        files["LUT.E5P"] = bytes(lut)
        files["L0000001.LUT"] = pack_lut(asset_number, table)
    elif lut is not None:
        # Unused by the manifest, but a caller that supplies it gets it checked.
        validate_plugin(bytes(lut), ASSET_ARENA)
    if any(entry.module == "MONO.E5P" for entry in entries):
        if mono is None:
            raise ValueError(f"{mode} 模式需要 MONO.E5P")
        files["MONO.E5P"] = bytes(mono)
    files["LIST.TXT"] = render_list(entries)
    side = (next(s for s, n in TABLE_BYTES_BY_SIDE.items() if n == len(table))
            if table is not None else None)
    extra = dict(mode=mode, lut_side=side, asset_number=asset_number, film=None)
    if project is not None:
        extra["project"] = project
    return publish(out, entries, files, purpose=purpose, extra=extra)


def publish_film_card(out, *, core, film_package, config, manifest=None, mono=None,
                      mode="film", purpose=None):
    """Publish a grain-only Film card with an EP5CFG01 asset (scratch forced to 0)."""
    if mode not in FILM_MODES:
        raise ValueError(f"不是 Film 模式：{mode!r}")
    if not isinstance(config, FilmConfig):
        raise TypeError("expected FilmConfig")
    if config.spatial:
        raise ValueError("默认 Film 卡包只允许 grain-only：halation/bloom/clarity 必须为 0")
    if config.scratch_bytes:
        raise ValueError(f"grain-only 卡包 scratch_bytes 必须为 0，当前 {config.scratch_bytes}")
    package = require_grain_package(film_package, manifest)
    if mono is not None:
        validate_plugin(bytes(mono), PLAIN_ARENA)
    entries = MODES[mode]
    files = {"CORE.BIN": bytes(core), "GRAIN.E5P": bytes(film_package),
             "FILM0001.CFG": pack_cfg01(config), "LIST.TXT": render_list(entries)}
    if any(entry.module == "MONO.E5P" for entry in entries):
        if mono is None:
            raise ValueError(f"{mode} 模式需要 MONO.E5P")
        files["MONO.E5P"] = bytes(mono)
    extra = dict(mode=mode, film=dict(package=package, config=config.to_dict(), asset="FILM0001.CFG",
                           asset_sha256=None, full_spatial_fx_deployed=False), lut_side=None)
    extra["film"]["asset_sha256"] = _sha(files["FILM0001.CFG"])
    return publish(out, entries, files, purpose=purpose or
                   "Film 卡包：grain-only FILM_GRAIN.E5P（卡上 GRAIN.E5P）+ EP5CFG01，空间 FX 全关、scratch=0。",
                   extra=extra)


# ─── inspection
def default_binaries(root):
    """Suggest already built binaries from the usual ignored build directories."""
    root = Path(root)
    found = {key: None for key in ("core", "lut", "mono", "film", "film_manifest")}
    for base in (root / "build/deploy/native-core", root / "build/native-core-new", root / "build/deploy"):
        for key, relative in (("core", "core/CORE.BIN"), ("lut", "lut.ep5p"), ("mono", "mono.ep5p")):
            path = base / relative
            if found[key] is None and path.is_file():
                found[key] = path
    for base in (root / "build/deploy/film", root / "build/deploy/native-core/film", root / "build/parity-w3/variants"):
        package, manifest = base / "FILM_GRAIN.ep5p", base / "FILM_GRAIN.json"
        if found["film"] is None and package.is_file():
            found["film"] = package
            found["film_manifest"] = manifest if manifest.is_file() else None
    return found


def inspect_card(root):
    """Validate a published card directory without touching the toolchain."""
    given = Path(root)
    if given.is_symlink():
        raise ValueError(f"卡包路径不能是重定向链接：{given}")
    root = given.resolve()
    folder = root / CARD_FOLDER
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"卡包路径无效：{given}")
    if not (root / "SHA256SUMS").is_file() or not (root / "manifest.json").is_file():
        raise ValueError(f"卡包缺少 SHA256SUMS 或 manifest.json：{given}")
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    pair = manifest.get("mode") == "pinhole-pair"
    sums, look_sums = {}, {}
    for line in (root / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, _, name = line.partition("  ")
        if pair and name.startswith("EP5LUT/"):
            member = name[len("EP5LUT/"):]
            if member in look_sums or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("EP5LUT 校验清单无效")
            look_sums[member] = digest
            continue
        if not re.fullmatch(r"[0-9a-f]{64}", digest) or not name.startswith(CARD_FOLDER + "/"):
            raise ValueError(f"SHA256SUMS 行无效：{line!r}")
        member = name[len(CARD_FOLDER) + 1:]
        if member in sums:
            raise ValueError(f"SHA256SUMS 重复记录：{member}")
        sums[member] = digest
    present = {p.name for p in folder.iterdir() if p.is_file()}
    if present != set(sums):
        raise ValueError(f"EP5MODS 文件集合与 SHA256SUMS 不符：{sorted(present ^ set(sums))}")
    data = {}
    for name, digest in sums.items():
        raw = (folder / name).read_bytes()
        if _sha(raw) != digest:
            raise ValueError(f"SHA-256 不匹配：{name}")
        data[name] = raw
    entries = parse_list(data["LIST.TXT"])
    core_info = validate_core(data["CORE.BIN"])
    if entries == PAIR_ENTRIES and not pair:
        raise ValueError("2 号启动表缺少双片配置")
    if pair:
        _pair_profile(data["CORE.BIN"], manifest.get("build_profile", {}))
        looks = _pair_data()
        expected = {"CORE.BIN", "LUT.E5P", "LIST.TXT", "L0000002.LUT"}
        if (entries != PAIR_ENTRIES or set(data) != expected or manifest.get("files") != sums
                or any(p.is_symlink() or not p.is_file() for p in folder.iterdir())
                or manifest.get("core", {}).get("sha256") != sums["CORE.BIN"]
                or manifest.get("plugins", {}).get("LUT.E5P", {}).get("sha256") != sums["LUT.E5P"]
                or data["L0000002.LUT"] != looks["L0000002.LUT"]
                or manifest.get("seed") != 2 or manifest.get("preload") != 1
                or any(manifest.get(k) is not False for k in ("installable", "camera_ready", "physical_camera_test"))):
            raise ValueError("双片启动清单或配置不匹配")
        directory = root / "EP5LUT"
        if (directory.is_symlink() or not directory.is_dir()
                or {p.name for p in directory.iterdir()} != set(looks)
                or look_sums != {n: _sha(b) for n,b in looks.items()} or manifest.get("looks") != look_sums):
            raise ValueError("双片预载文件或校验清单不匹配")
        for name, raw in looks.items():
            path = directory / name
            if path.is_symlink() or not path.is_file() or path.read_bytes() != raw:
                raise ValueError(f"双片预载文件错误：{name}")
    info = {}
    assets = {}
    for entry in entries:
        if entry.module not in data:
            raise ValueError(f"清单引用的模块不存在：{entry.module}")
        info[entry.module] = validate_plugin(data[entry.module], entry.capacity)
        if entry.asset is not None:
            if entry.asset not in data:
                raise ValueError(f"清单引用的资产不存在：{entry.asset}")
            raw = data[entry.asset]
            if entry.asset.endswith(".LUT"):
                number, table = unpack_lut(raw)
                if f"L{number:07d}.LUT" != entry.asset:
                    raise ValueError(f"资产编号与文件名不一致：{entry.asset}")
                assets[entry.asset] = dict(kind="lut", side=next(
                    s for s, n in TABLE_BYTES_BY_SIDE.items() if n == len(table)), number=number)
            else:
                config = unpack_cfg01(raw)
                if config.scratch_bytes != 0 or config.spatial:
                    raise ValueError("grain-only 卡包的 EP5CFG01 必须空间 FX 全关、scratch=0")
                assets[entry.asset] = dict(kind="cfg", config=config.to_dict())
    used = arena_bytes(entries, info)
    kinds = {e.kind for e in entries if e.kind}
    if {"LUT", "CFG"} <= kinds:
        raise ValueError("LUT 与 Film 默认互斥，不能同时出现在清单中")
    return dict(root=str(given), card_folder=CARD_FOLDER, tier="offline-candidate" if pair else "model-verified",
                **(dict(looks=look_sums, seed=2, preload=1) if pair else {}),
                installable=False, camera_ready=False, physical_camera_test=False,
                plugin_arena_bytes=used, arena_bytes=ARENA_BYTES, core=core_info,
                entries=[dict(module=e.module, asset=e.asset, arena_bytes=info[e.module]["arena_bytes"],
                              package_bytes=len(data[e.module])) for e in entries],
                assets=assets, files=dict(sorted(sums.items())),
                modes=["pinhole-pair"] if pair else sorted({name for name, mode in MODES.items() if mode == entries}),
                crc_is_not_a_signature=True)
