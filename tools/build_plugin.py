"""Build an E5P1 photo plugin for the offline E-P5 ABI model (local MN103 GCC)."""
import argparse
from collections import namedtuple
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = ROOT / 'toolchains/mn103/bin'
HEADER = struct.Struct('<16I')
ELF_HEADER = struct.Struct('<16sHHIIIIIHHHHHH')
SECTION = struct.Struct('<10I')
SYMBOL = struct.Struct('<IIIBBH')
RELA = struct.Struct('<IIi')
Section = namedtuple('Section', 'name kind flags addr offset size link info align entsize')
MAX_MEMORY = 0x40000
MAGIC, ABI, PROFILE, ISA = 0x31503545, 1, 0x45108180, 89
LINK_SCRIPT = '''ENTRY(_ep5_plugin_start)
SECTIONS {
  . = 0;
  .text : { *(.text .text.*) . = ALIGN(4); }
  .rodata : { *(.rodata .rodata.*) . = ALIGN(4); }
  .data : { *(.data .data.*) . = ALIGN(4); }
  .bss (NOLOAD) : { *(.bss .bss.*) *(COMMON) . = ALIGN(4); }
  /DISCARD/ : { *(.comment .note.GNU-stack) }
}
'''


def tool(name, *args):
    result = subprocess.run([TOOLCHAIN / f'mn10300-elf-{name}', *args],
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise ValueError(f'MN103 {name} failed: {result.stderr.strip()}')
    return result.stdout


def span(data, offset, size):
    if offset < 0 or size < 0 or offset + size > len(data):
        raise ValueError('ELF data outside file bounds')
    return data[offset:offset + size]


def string_at(strings, offset):
    end = strings.find(b'\0', offset)
    if end < 0:
        raise ValueError('invalid ELF string index')
    return strings[offset:end].decode('ascii')


def package_elf(data):
    """Validate a zero-linked ELF32 and return the package plus layout metadata."""
    header = ELF_HEADER.unpack(span(data, 0, ELF_HEADER.size))
    ident, kind, machine, version, entry, _, shoff, flags, ehsize, _, _, entsize, count, names = header
    if (ident[:7] != b'\x7fELF\x01\x01\x01' or kind != 2 or machine != ISA or version != 1
            or flags != 0x810000 or ehsize != ELF_HEADER.size or entsize != SECTION.size
            or not 0 < names < count):
        raise ValueError('unsupported ELF class, machine or section header')
    sections = [Section(*s) for s in SECTION.iter_unpack(span(data, shoff, count * entsize))]

    def content(section):
        return span(data, section.offset, section.size)

    if sections[names].kind != 3:
        raise ValueError('missing ELF section names')
    names_data = content(sections[names])
    sections = [s._replace(name=string_at(names_data, s.name)) for s in sections]
    alloc = {i: s for i, s in enumerate(sections) if s.flags & 2}
    by_name = {s.name: s for s in alloc.values()}
    order = ('.text', '.rodata', '.data', '.bss')
    if (len(alloc) != len(by_name) or set(by_name) - set(order)
            or '.text' not in by_name or not by_name['.text'].size):
        raise ValueError('unexpected or missing ELF allocated section')
    payload = bytearray()
    bss = 0
    for name in order:
        if name not in by_name:
            continue
        s = by_name[name]
        if (s.addr != len(payload) or s.size + s.addr > MAX_MEMORY or s.align not in (1, 2, 4)
                or s.addr % s.align or s.kind != (8 if name == '.bss' else 1)
                or bool(s.flags & 4) != (name == '.text') or s.flags & 0x400):
            raise ValueError(f'unsupported ELF layout or alignment in {name}')
        if name == '.bss':
            bss = s.size
        else:
            payload.extend(content(s))
    total = len(payload) + bss
    tables = [(i, s) for i, s in enumerate(sections) if s.kind == 2]
    if len(tables) != 1:
        raise ValueError('expected one ELF symbol table')
    symindex, symtab = tables[0]
    if (symtab.entsize != SYMBOL.size or symtab.size % SYMBOL.size
            or symtab.link >= count or sections[symtab.link].kind != 3):
        raise ValueError('invalid ELF symbol table')
    symbols = list(SYMBOL.iter_unpack(content(symtab)))
    if not symbols or any(symbols[0]):
        raise ValueError('invalid ELF null symbol')
    strings = content(sections[symtab.link])
    entries = {}
    for symbol in symbols[1:]:
        index, value, size, info, _, section = symbol
        name = string_at(strings, index)
        if section == 0:
            raise ValueError(f'undefined plugin symbol: {name}')
        if name in ('_ep5_plugin_start', '_ep5_plugin_stop'):
            if (name in entries or section not in alloc or alloc[section].name != '.text'
                    or info != 0x12 or not size or value + size > by_name['.text'].size):
                raise ValueError(f'invalid plugin function {name}')
            entries[name] = value
    if set(entries) != {'_ep5_plugin_start', '_ep5_plugin_stop'} or entry != entries['_ep5_plugin_start']:
        raise ValueError('missing plugin entry functions or mismatched ELF entry')

    fixups, occupied = [], []
    widths = {1: 4, 4: 4, 5: 2, 6: 1}  # ABS32, PCREL32/16/8
    for s in sections:
        if s.kind not in (4, 9):
            continue
        if (s.kind != 4 or s.entsize != RELA.size or s.size % RELA.size or s.link != symindex
                or s.info not in alloc or alloc[s.info].kind != 1):
            raise ValueError('unsupported ELF relocation section')
        target = alloc[s.info]
        for offset, info, addend in RELA.iter_unpack(content(s)):
            rtype, sym = info & 255, info >> 8
            if rtype == 34:
                # R_MN10300_ALIGN: gas alignment metadata (null symbol). It
                # records a padding gap the linker would recompute under
                # relaxation; packages are linked --no-relax, so the gap is
                # already final. Validate it against the linked layout and
                # reserve it against fixups; it never patches the payload.
                if addend > 4 or not target.addr <= offset < target.addr + target.size:
                    raise ValueError('alignment relocation outside its initialized section')
                gap = -(target.addr + offset) % (1 << addend)
                if offset + gap > target.addr + target.size:
                    raise ValueError('alignment gap exceeds its initialized section')
                if gap:
                    occupied.append((offset, offset + gap))
                continue
            if rtype not in widths:
                raise ValueError(f'unsupported MN103 relocation type {rtype}')
            width = widths[rtype]
            if not target.addr <= offset <= target.addr + target.size - width:
                raise ValueError('relocation outside its initialized section')
            if not 0 < sym < len(symbols) or symbols[sym][5] not in alloc:
                raise ValueError('relocation references an external or absolute symbol')
            symbol_value = symbols[sym][1]
            symbol_section = alloc[symbols[sym][5]]
            if not symbol_section.addr <= symbol_value <= symbol_section.addr + symbol_section.size:
                raise ValueError('symbol value outside its allocated section')
            value = symbol_value + addend
            encoded = int.from_bytes(payload[offset:offset + width], 'little')
            if rtype == 1:
                if not 0 <= value < total or encoded != value:
                    raise ValueError('ABS32 relocation does not point into plugin memory')
                fixups.append(offset)
            else:
                # GNU MN103 instructions encode S+A-P at the relocation field.
                # Addends can include instruction-specific PC biases.
                expected = value - offset
                bits = 8 * width
                if not 0 <= value <= total:
                    raise ValueError('PC-relative relocation references outside plugin memory')
                if not -(1 << (bits - 1)) <= expected < 1 << (bits - 1) or (
                        encoded != expected % (1 << bits)):
                    raise ValueError('PC-relative relocation disagrees with linked payload')
            occupied.append((offset, offset + width))
    occupied.sort()
    if any(a[1] > b[0] for a, b in zip(occupied, occupied[1:])):
        raise ValueError('overlapping ELF relocations')
    fixups.sort()
    relocations = b''.join(struct.pack('<I', offset) for offset in fixups)
    start, stop = entries['_ep5_plugin_start'], entries['_ep5_plugin_stop']
    head = HEADER.pack(MAGIC, HEADER.size, ABI, PROFILE, ISA, len(payload), bss,
                       by_name['.text'].size, start, stop, len(fixups), zlib.crc32(payload),
                       zlib.crc32(relocations), 0, 0, 0)
    header_crc = zlib.crc32(head[:60])
    package = head[:60] + struct.pack('<I', header_crc) + payload + relocations
    report = dict(abi=ABI, profile=PROFILE, isa=ISA, initialized_bytes=len(payload),
                  bss_bytes=bss, executable_bytes=by_name['.text'].size, start_offset=start,
                  stop_offset=stop, reloc_count=len(fixups), payload_crc32=zlib.crc32(payload),
                  reloc_crc32=zlib.crc32(relocations), header_crc32=header_crc,
                  sha256=hashlib.sha256(package).hexdigest(),
                  physical_camera_test=False)
    return package, report


def build_plugin(source, out, extra_sources=(), extra_cflags=()):
    # The cross-toolchain runs on Linux, including WSL on a Windows host.
    import fcntl

    source = Path(source).resolve()
    path = Path(out)
    if path.suffix != '.ep5p':
        path = path / (source.stem + '.ep5p')
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sources = [source, *(Path(s).resolve() for s in extra_sources), ROOT / 'firmware/core/runtime.c']
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stem = Path(tmp) / path.stem
        script, elf, flat = (stem.with_suffix(ext) for ext in ('.ld', '.elf', '.bin'))
        script.write_text(LINK_SCRIPT)
        tool('gcc', '-std=c99', '-Os', '-mno-am33', '-ffreestanding', '-fno-builtin',
             '-fno-pic', '-fno-common', '-fno-unwind-tables', '-fno-asynchronous-unwind-tables',
             '-fno-tree-loop-distribute-patterns', '-Wall', '-Wextra', '-Werror', '-nostdlib',
             *extra_cflags,
             '-I', ROOT / 'firmware', '-I', ROOT / 'firmware/core', *sources, '-T', script,
             '-Wl,--emit-relocs,--no-relax,--no-undefined', '-lgcc', '-o', elf)
        if tool('objdump', '-d', '-m', 'mn10300', elf) != tool('objdump', '-d', '-m', 'am33-2', elf):
            raise ValueError('plugin disassembles differently with AM33 enabled')
        package, report = package_elf(elf.read_bytes())
        tool('objcopy', '-O', 'binary', elf, flat)
        if flat.read_bytes() != package[64:64 + report['initialized_bytes']]:
            raise ValueError('objcopy and ELF section layout disagree')
        packed = Path(tmp) / 'complete.ep5p'
        packed.write_bytes(package)
        # Serialize publication, not compilation. A complete package only
        # becomes visible once its matching inspection artifacts are in place.
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            fcntl.flock(directory, fcntl.LOCK_EX)
            if path.exists():
                raise FileExistsError(path)
            for artifact in (script, elf, flat):
                os.replace(artifact, path.with_suffix(artifact.suffix))
            os.link(packed, path)
        finally:
            os.close(directory)
    report.update(package=str(path), package_bytes=len(package), plain_mn103_instruction_set=True)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--extra-source', type=Path, action='append', default=[])
    args = parser.parse_args()
    print(json.dumps(build_plugin(args.source, args.out, args.extra_source), indent=2))
