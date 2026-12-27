"""Link the W9 camera-UI closure at the W10 safe region as a static image.

Link the current UI plugin and the static entry stub at EP5_UI_BASE.
The linker supplies the exact initialized span and the trailing BSS is
cleared by ep5_ui_static_clear() before the plugin is started.

Build assertions (fail closed, all raise):
  * entry trampoline sits exactly at EP5_UI_BASE;
  * the whole memory footprint fits EP5_UI_LIMIT, and the module alone also fits;
  * `.rodata`/`.data`/`.bss` are the audited module sizes (only the 4 B guard and
    the entry stub may be new);
  * no relocation is left unresolved (`--no-relax`, fully static link);
  * the disassembly is plain MN103 (`-m mn10300` == `-m am33-2`);
  * no absolute operand names the Stage1 window, the region above it or the
    4 KiB plugin arena.

Evidence level: model-verified. `installable`, `camera_ready` and
`physical_camera_test` stay false; no camera ran.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_plugin import tool  # noqa: E402

# Same closure as tools/build_camera_ui.py (the W7 host vertical slice).
# W20 sync: the local W18/W19 ART closure (camera_ui_art slot-58 bridge plus the
# ui_page adapter it uses) is opt-in. The default build is the 12-27 main path
# with EP5_CAMERA_UI_ART_ENABLE=0: no slot-58 publish, no bank rewrite.
ART_ENABLED = os.environ.get("EP5_CAMERA_UI_ART_ENABLE", "0") == "1"
MODULES = ("camera_ui", "camera_ui_gui", "lut_camera_menu", "lut_bank", "lut_job",
           "lut_menu", "lut_menu_index", "look_store", "lut_menu_adapter",
           "lut_wheel", "lut_wheel_view", "lut_wheel_draw")
if ART_ENABLED:
    MODULES = ("camera_ui", "camera_ui_gui", "camera_ui_art", "ui_page", *MODULES[2:])
UI_BASE = 0x7E120080
UI_LIMIT = 0x7E128000
if ART_ENABLED:
    # ART uses section GC, retaining the plugin stop entry and static guard.
    MODULE_INITIALIZED = 21784
    MODULE_TEXT, MODULE_RODATA, MODULE_DATA, MODULE_BSS = 19808, 1976, 0, 4980
else:
    # Dynamic preload UI module, GCC 14.3.0 MN103 link (without static entry).
    MODULE_INITIALIZED = 27604
    MODULE_TEXT, MODULE_RODATA, MODULE_DATA, MODULE_BSS = 24676, 2924, 4, 4284
MODULE_MEMORY = MODULE_INITIALIZED + MODULE_BSS
# The static build adds the entry stub and its 4-byte `.data` guard word.
STUB_ALLOWANCE = 256

LINK_SCRIPT = """ENTRY(_ep5_ui_static_entry)
SECTIONS {
  . = %(base)#x;
  .text : { KEEP(*(.text.entry)) *(.text .text.*) . = ALIGN(4); }
  .rodata : { *(.rodata .rodata.*) . = ALIGN(4); }
  .data : { *(.data .data.* .sdata .sdata.*) *(.ui_boot_guard) . = ALIGN(4); }
  ___ep5_ui_image_end = .;
  .bss (NOLOAD) : { *(.bss .bss.* .sbss .sbss.* COMMON) . = ALIGN(4); }
  ___ep5_ui_bss_start = ADDR(.bss);
  ___ep5_ui_memory_end = .;
  /DISCARD/ : { *(.comment) *(.note*) *(.eh_frame*) }
  ASSERT(___ep5_ui_image_end <= %(limit)#x, "UI initialized image overflows the safe region")
  ASSERT(___ep5_ui_memory_end <= %(limit)#x, "UI memory footprint overflows the safe region")
}
""" % {"base": UI_BASE, "limit": UI_LIMIT}


def symbols_of(elf):
    return {line.split()[-1]: int(line.split()[0], 16)
            for line in tool("nm", "-n", elf).splitlines() if len(line.split()) == 3}


def sections_of(elf):
    """Return {name: (address, size)} for the allocated sections."""
    found = {}
    for line in tool("readelf", "-S", "-W", elf).splitlines():
        match = re.match(r"\s*\[\s*\d+\]\s+(\S+)\s+(\S+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)", line)
        if match and match.group(2) in ("PROGBITS", "NOBITS"):
            # readelf -S columns: name, type, address, offset, size
            found[match.group(1)] = (int(match.group(3), 16), int(match.group(5), 16))
    return found


def forbidden_operands(disassembly):
    """Any absolute operand inside [EP5_UI_LIMIT, 0x7e130000) overlaps Stage1,
    the core slot or the plugin arena, so even a dead reference would mean the
    linked image believes it owns stock memory."""
    pattern = re.compile(r"0x(7e12[89a-f][0-9a-f]{3}|7e130[0-9a-f]{3})")
    hits = []
    for line in disassembly.splitlines():
        for value in pattern.findall(line):
            if UI_LIMIT <= int(value, 16) < 0x7E130000:
                hits.append(line.strip())
    return hits


def build_ui_static(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    entry = ROOT / "plugins/ui/plugin.c"
    stub = ROOT / "firmware/core/ui_static.c"
    extra = [stub, *(ROOT / "firmware" / f"{name}.c" for name in MODULES)]
    sources = [entry, *extra, ROOT / "firmware/core/runtime.c"]
    script = out / "ui-static.ld"
    elf, flat = out / "ui-static.elf", out / "ui-static.bin"
    for path in (script, elf, flat, out / "ui-static.s", out / "ui-static.json"):
        if path.exists():
            path.unlink()
    script.write_text(LINK_SCRIPT, encoding="ascii")
    tool("gcc", "-std=c99", "-Os", "-mno-am33", "-ffreestanding", "-fno-builtin",
         "-fno-pic", "-fno-common", "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
         "-fno-tree-loop-distribute-patterns", "-Wall", "-Wextra", "-Werror", "-nostdlib",
         "-fno-jump-tables", "-Wl,--strip-debug",
         *(("-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections,-u,_ep5_plugin_stop")
           if ART_ENABLED else ()),
         "-DEP5_CAMERA_UI_ART_ENABLE=%d" % (1 if ART_ENABLED else 0),
         "-I", ROOT / "firmware", "-I", ROOT / "firmware/core", *sources, "-T", script,
         "-Wl,--no-relax,--no-undefined", "-lgcc", "-o", elf)
    plain = tool("objdump", "-d", "-m", "mn10300", elf).splitlines()[3:]
    am33 = tool("objdump", "-d", "-m", "am33-2", elf).splitlines()[3:]
    if plain != am33:
        raise ValueError("UI static image disassembles differently with AM33 enabled")
    (out / "ui-static.s").write_text("\n".join(plain) + "\n", encoding="ascii")
    relocations = tool("objdump", "-r", elf).strip()
    if any(".rela" in line for line in relocations.splitlines()):
        raise ValueError("the static link left unresolved relocations:\n" + relocations)
    symbols = symbols_of(elf)
    if symbols.get("_ep5_ui_static_entry") != UI_BASE:
        raise ValueError("UI static entry is not at EP5_UI_BASE: %#x"
                         % symbols.get("_ep5_ui_static_entry", 0))
    sections = sections_of(elf)
    text = sections[".text"][1]
    rodata = sections.get(".rodata", (0, 0))[1]
    data = sections.get(".data", (0, 0))[1]
    bss = sections.get(".bss", (0, 0))[1]
    initialized = symbols["___ep5_ui_image_end"] - UI_BASE
    memory = symbols["___ep5_ui_memory_end"] - UI_BASE
    if initialized != text + rodata + data:
        raise ValueError("image span disagrees with the section layout")
    if memory != initialized + bss:
        raise ValueError("memory span disagrees with .bss")
    tool("objcopy", "-O", "binary", elf, flat)
    raw = flat.read_bytes()
    if len(raw) != initialized:
        raise ValueError("objcopy span %d != linked initialized span %d" % (len(raw), initialized))
    # Shape assertions: this must be the dynamic UI module plus a tiny stub.
    if rodata != MODULE_RODATA or bss != MODULE_BSS:
        raise ValueError("UI static layout is not the audited module: rodata %d/%d, bss %d/%d"
                         % (rodata, MODULE_RODATA, bss, MODULE_BSS))
    if data != MODULE_DATA + 4:
        raise ValueError("unexpected .data: %d B (expected the module data + 4 B guard)" % data)
    if not MODULE_TEXT <= text <= MODULE_TEXT + STUB_ALLOWANCE:
        raise ValueError("unexpected .text: %d B (audited %d B + <=%d B entry stub)"
                         % (text, MODULE_TEXT, STUB_ALLOWANCE))
    if memory > UI_LIMIT - UI_BASE or MODULE_MEMORY > UI_LIMIT - UI_BASE:
        raise ValueError("UI does not fit the safe region: memory %d, audited need %d, region %d"
                         % (memory, MODULE_MEMORY, UI_LIMIT - UI_BASE))
    if memory > UI_BASE and initialized > memory:
        raise ValueError("invalid UI span")
    overlaps = forbidden_operands("\n".join(plain))
    if overlaps:
        raise ValueError("UI image references stock memory above the safe region:\n" +
                         "\n".join(overlaps[:5]))
    for site in ("___ep5_ui_bss_start", "___ep5_ui_memory_end", "___ep5_ui_image_end"):
        if not UI_BASE < symbols[site] <= UI_LIMIT:
            raise ValueError("%s is outside the UI region: %#x" % (site, symbols[site]))
    # W12 activation contract: the core hands the module its service context as
    # EP5_UI_BASE + EP5_UI_CTX_OFFSET, and the module's private `state` (which
    # starts with `struct ep5_camera_ui`) must be that first .bss object. If the
    # image moves, the core constant below no longer matches and this raises.
    if "_state" not in symbols:
        raise ValueError("the UI image no longer exports the module state object")
    if symbols["_state"] != symbols["___ep5_ui_bss_start"] or \
            symbols["_state"] != UI_BASE + initialized:
        raise ValueError("module state is not the first .bss object at %#x" % symbols["_state"])
    header = (ROOT / "firmware/core/native_api.h").read_text(encoding="utf-8")
    pin = "EP5_UI_ART_CTX_OFFSET" if ART_ENABLED else "EP5_UI_CTX_OFFSET"
    pinned = re.search(rf"#define\s+{pin}\s+(0x[0-9a-fA-F]+|\d+)", header)
    if not pinned or int(pinned.group(1), 0) != initialized:
        raise ValueError("EP5_UI_CTX_OFFSET does not match the image span %d B" % initialized)
    report = dict(
        module="camera_ui", art_enabled=ART_ENABLED,
        placement="static in the delivered MAIN overlay at a fixed base (no loader, no relocation)",
        base=UI_BASE, limit=UI_LIMIT, region_bytes=UI_LIMIT - UI_BASE,
        entry=UI_BASE,
        initialized_bytes=initialized, bss_bytes=bss, memory_bytes=memory,
        text_bytes=text, rodata_bytes=rodata, data_bytes=data,
        module_initialized_bytes=MODULE_INITIALIZED, module_bss_bytes=MODULE_BSS,
        module_memory_bytes=MODULE_MEMORY,
        stub_bytes=initialized - MODULE_INITIALIZED,
        headroom_after_exact_load=(UI_LIMIT - UI_BASE) - MODULE_MEMORY,
        headroom_after_static_load=(UI_LIMIT - UI_BASE) - memory,
        bss_cleared_by="firmware/core/ui_static.c ep5_ui_static_clear() (guard in .data)",
        boot_guard=symbols["_ep5_ui_boot_guard"],
        symbols={label: symbols[key] for label, key in (
            ("entry", "_ep5_ui_static_entry"), ("clear", "_ep5_ui_static_clear"),
            ("start", "_ep5_ui_static_start"), ("plugin_start", "_ep5_plugin_start"),
            ("plugin_stop", "_ep5_plugin_stop"), ("boot_guard", "_ep5_ui_boot_guard"),
            ("bss_start", "___ep5_ui_bss_start"), ("image_end", "___ep5_ui_image_end"),
            ("memory_end", "___ep5_ui_memory_end"), ("state", "_state"))},
        service_context=dict(address=symbols["_state"],
                             offset=symbols["_state"] - UI_BASE,
                             contract="firmware/core/native_api.h EP5_UI_CTX_OFFSET"),
        bin_sha256=hashlib.sha256(raw).hexdigest(),
        elf_sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
        plain_mn103_instruction_set=True,
        unresolved_relocations=0,
        arena_bytes=0x7E130000 - 0x7E12F000,
        core_bin_affected=False,
        abi_v1_layout_changed=False,
        source_sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in [*sources, Path(__file__)]},
        installable=False, camera_ready=False, physical_camera_test=False,
    )
    (out / "ui-static.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/ui-static")
    args = parser.parse_args()
    print(json.dumps(build_ui_static(args.out), indent=2))
