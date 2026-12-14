#!/usr/bin/env python3
"""W17: byte-level evidence for the stock ART row label -> text entry edge.

Reads only the pinned, hash-guarded decoded E-P5 1.8 MAIN and asserts the
exact instruction bytes that connect an ART row's resource id to the stock
by-id text entry 0x7ea1b100 (and to the direct entry used by kinds 3/4).

Every assertion is bound to an address and the raw bytes at that address, so
the tool fails if the image or the recovered edge drifts.  It does not execute
firmware, touch a camera, or write SD media.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.native_probe import MAIN_SHA256

IMAGE = ROOT / 'data/ep5-decoded/00_0100_402c0020.decoded.bin'
BASE = 0x7E101020

# Stock addresses recovered in W16/W17 and asserted below.
SLOT_READ = 0x7EA13B47          # update service read(id, size, buffer)
SLOT_WRITE = 0x7EA13B5F         # update service publish(id, size, buffer)
SLOT58_ID = 58
SLOT58_SIZE = 188
ART_VIEW_READ = 0x7EAA0C9A      # mov 58,d0 ... call read -> object+920
ART_VIEW_ROW_LOOP = 0x7EAA0E53  # visible rows: id at payload+16+4*k
ROW_ID_SETTER = 0x7EB0C000      # (widget, index, id) -> resolve + store
ROW_ID_RESOLVER = 0x7EA238A4    # *(0x602be268) + 4*id (pointer-to-entry)
ROW_PAINT = 0x7EA45A5C          # row draw: kind gate then text
ROW_ID_FIELD = 0x7EA45942       # copies source+20 -> row object+134
RENDER_DISPATCH = 0x7EA3D436    # calls the five cell renderers
REFRESH = 0x7EA16B2A            # GUI refresh method (vtable +4)
BY_ID = 0x7EA1B100              # resolve id through RAM text table, then draw
RESOLVER = 0x7EA238E1           # bank selector 0x602b7730 -> bank table
DIRECT = 0x7EA1BD84             # direct UTF-16 pointer draw (kinds 3/4)
BANK_SELECT = 0x602B7730
BANK_TABLE = 0x602BE06C
LOCALE_TABLE_PTR = 0x602BE268
REFRESH_METHOD_TABLE = 0x7EC87EC0


def load():
    data = IMAGE.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != MAIN_SHA256:
        raise ValueError('decoded E-P5 MAIN SHA-256 mismatch')
    return data, digest


def bytes_at(data: bytes, address: int, length: int) -> bytes:
    return data[address - BASE:address - BASE + length]


def require(data: bytes, address: int, expected: bytes, note: str) -> dict:
    actual = bytes_at(data, address, len(expected))
    if actual != expected:
        raise ValueError(f'{note} at 0x{address:08x}: '
                         f'expected {expected.hex()}, found {actual.hex()}')
    return {'address': f'0x{address:08x}', 'bytes': expected.hex(), 'note': note}


def call_target(data: bytes, address: int) -> int:
    """Decode the stock MN103 call forms. Base is the call instruction itself."""
    opcode = bytes_at(data, address, 1)[0]
    if opcode == 0xCD:                       # call disp16, frame, regs (5 B)
        disp = struct.unpack('<h', bytes_at(data, address + 1, 2))[0]
        return address + disp
    if opcode == 0xDD:                       # calls disp32, frame, regs (7 B)
        disp = struct.unpack('<i', bytes_at(data, address + 1, 4))[0]
        return address + disp
    raise ValueError(f'0x{address:08x}: not a stock call opcode (0x{opcode:02x})')


def word(data: bytes, address: int) -> int:
    return struct.unpack('<I', bytes_at(data, address, 4))[0]


def enumerate_by_id_callers(data: bytes) -> list[int]:
    """Linear decode of every cd/dd call whose target is the by-id entry."""
    found = []
    for offset in range(len(data) - 7):
        address = BASE + offset
        opcode = data[offset]
        if opcode == 0xCD:
            disp = struct.unpack('<h', data[offset + 1:offset + 3])[0]
        elif opcode == 0xDD:
            disp = struct.unpack('<i', data[offset + 1:offset + 5])[0]
        else:
            continue
        if (address + disp) & 0xFFFFFFFF == BY_ID:
            found.append(address)
    return found


def inspect() -> dict:
    data, digest = load()
    proof = []

    # 1. The ART view reads update slot 58 into its own object (+920).
    proof.append(require(data, ART_VIEW_READ, bytes.fromhex('80 3a 24 98 03 f1 7c 2d bc 00'),
                         'slot 58 read with 188 bytes into a3+920'))
    if call_target(data, 0x7EAA0CA4) != SLOT_READ:
        raise ValueError('ART view read call target is not the update service')
    proof.append({'address': '0x7eaa0ca4', 'call': f'0x{SLOT_READ:08x}',
                  'note': 'slot 58 read call target'})

    # 2. Visible rows are 4-byte records; the id is the first u16 of each row.
    proof.append(require(data, 0x7EAA0EBF, bytes.fromhex('f1 6b f0 63'),
                         'row id = movhu(record) for visible row k'))
    proof.append(require(data, 0x7EAA0EEF, bytes.fromhex('dd 11 b1 06 00 a0 0c'),
                         'setter call with (widget, 0, row id)'))
    if call_target(data, 0x7EAA0EEF) != ROW_ID_SETTER:
        raise ValueError('row id setter call target mismatch')

    # 3. The id setter resolves through the locale pointer table, not by-id.
    proof.append(require(data, 0x7EB0C011, bytes.fromhex('dd 93 78 f1 ff 00 00'),
                         'setter calls 0x7ea238a4 with the row id'))
    if call_target(data, 0x7EB0C011) != ROW_ID_RESOLVER:
        raise ValueError('row id resolver call target mismatch')
    proof.append(require(data, ROW_ID_RESOLVER, bytes.fromhex('81 1d a5 00 c9 06 90 00 ca 0c'),
                         'resolver returns 0 for id 0, else the table entry address'))
    proof.append(require(data, ROW_ID_RESOLVER + 0xA, bytes.fromhex('fc a0 68 e2 2b 60 1c 54 f1 60'),
                         'resolver = *(0x602be268) + 4*id (entry address)'))
    inline = struct.unpack('<H', bytes_at(data, ROW_ID_RESOLVER + 0xA + 2, 2))[0]
    if inline != (LOCALE_TABLE_PTR & 0xFFFF):
        raise ValueError('locale table global address mismatch')
    proof.append({'address': '0x602be268', 'bytes': f'{LOCALE_TABLE_PTR:08x}',
                  'note': 'locale/language pointer table global'})

    # 4. The row renderer copies source+20 into row object+134 (the id field).
    proof.append(require(data, 0x7EA45954, bytes.fromhex('f8 62 14 90 88 fa 73 86 00'),
                         'source+20 -> row object+134'))

    # 5. Renderer dispatch: refresh method table lists refresh then row render.
    table = [word(data, REFRESH_METHOD_TABLE + 4 * i) for i in range(4)]
    expected = [0x7EA169D3, REFRESH, RENDER_DISPATCH, 0x7EA40592]
    if table != expected:
        raise ValueError(f'refresh method table mismatch: {[hex(v) for v in table]}')
    proof.append({'address': f'0x{REFRESH_METHOD_TABLE:08x}', 'words': [f'0x{v:08x}' for v in table],
                  'note': 'refresh(+4) and row render(+8) share one method table'})
    proof.append(require(data, 0x7EA3D69B, bytes.fromhex('dd a7 82 00 00'),
                         'dispatcher calls the row renderer'))
    if call_target(data, 0x7EA3D69B) != ROW_ID_FIELD:
        raise ValueError('row renderer dispatch call target mismatch')

    # 6. The row draw function: kind gate at object+105, then by-id or direct.
    proof.append(require(data, 0x7EA45D00, bytes.fromhex('9a 58 f1 7e 90 11 f1 78'),
                         'a0 = a3 + 88 + 17 = object + 105'))
    proof.append(require(data, 0x7EA45D08, bytes.fromhex('f0 40 a0 03 c8 06 a0 04'),
                         'kind byte compared with 3 and 4'))
    proof.append(require(data, 0x7EA45D34, bytes.fromhex('fa 63 86 00'),
                         'id = movhu(134, a3) on the by-id branch'))
    proof.append(require(data, 0x7EA45D3D, bytes.fromhex('dd c3 53 fd ff b0 10'),
                         'by-id branch calls 0x7ea1b100 with frame 0xb0'))
    if call_target(data, 0x7EA45D3D) != BY_ID:
        raise ValueError('by-id branch call target mismatch')
    proof.append(require(data, 0x7EA45D18, bytes.fromhex('dd c9 db fd ff 80 08'),
                         'kind 3/4 branch resolves through 0x7ea238e1'))
    if call_target(data, 0x7EA45D18) != RESOLVER:
        raise ValueError('kind 3/4 resolver call target mismatch')
    proof.append(require(data, 0x7EA45D2B, bytes.fromhex('dd 59 60 fd ff f0 fc'),
                         'kind 3/4 branch draws the pointer directly'))
    if call_target(data, 0x7EA45D2B) != DIRECT:
        raise ValueError('kind 3/4 direct draw target mismatch')

    # 7. The by-id entry resolves the id through the RAM bank table.
    proof.append(require(data, BY_ID + 4, bytes.fromhex('dd dd 87 00 00 80 08'),
                         'by-id entry calls 0x7ea238e1'))
    if call_target(data, BY_ID + 4) != RESOLVER:
        raise ValueError('by-id resolver call target mismatch')
    proof.append(require(data, RESOLVER, bytes.fromhex('82 cd 16 00 00 00 14 54'),
                         'resolver: bank selector, bank*4, table, +4*id'))
    proof.append(require(data, RESOLVER + 8, bytes.fromhex('fc dc 6c e0 2b 60'),
                         'bank table load from 0x602be06c'))
    inline = struct.unpack('<H', bytes_at(data, RESOLVER + 8 + 2, 2))[0]
    if inline != (BANK_TABLE & 0xFFFF):
        raise ValueError('bank table literal mismatch')
    proof.append({'address': f'0x{BANK_SELECT:08x}', 'bytes': '00 00 00 00',
                  'note': 'bank selector global (runtime byte, 8-bank table at 0x602be06c)'})

    callers = enumerate_by_id_callers(data)
    expected_callers = [0x7EA1A854, 0x7EA43CE5, 0x7EA43DB6, 0x7EA45C79, 0x7EA45D3D,
                        0x7EA4E008, 0x7EA4E0D9, 0x7EA50785, 0x7EA50858, 0x7EA517FE,
                        0x7EA518C4]
    if callers != expected_callers:
        raise ValueError('by-id call site set drifted: '
                         + ' '.join(f'0x{v:08x}' for v in callers))

    return {
        'main_sha256': digest,
        'physical_camera_test': False,
        'firmware_executed': False,
        'by_id_entry': f'0x{BY_ID:08x}',
        'by_id_call_sites': [f'0x{v:08x}' for v in callers],
        'art_row_edge': {
            'slot': SLOT58_ID,
            'slot_bytes': SLOT58_SIZE,
            'slot_read_by_view_at': f'0x{ART_VIEW_READ:08x}',
            'row_id_setter_at': f'0x{ROW_ID_SETTER:08x}',
            'row_id_resolver_at': f'0x{ROW_ID_RESOLVER:08x}',
            'row_renderer_at': f'0x{ROW_PAINT:08x}',
            'kind_byte_offset': 105,
            'by_id_branch': 'kind not in {3,4}',
            'direct_branch': 'kind in {3,4}',
            'by_id_id_field_offset': 134,
            'dispatcher_at': f'0x{RENDER_DISPATCH:08x}',
            'refresh_at': f'0x{REFRESH:08x}',
            'method_table': f'0x{REFRESH_METHOD_TABLE:08x}',
            'row_populate_resolves_eagerly': True,
        },
        'unproven': [
            'runtime vtable base writing 0x7ec87ec0 (refresh -> row render call site)',
            'source+105 kind byte value for stock ART rows',
            'source record +4/+6/+8/+10/+12 to object +130/+134/+138/+146 mapping '
            'is inferred from slot order and count, no copy loop captured',
        ],
        'proof': proof,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    result = inspect()
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + '\n', encoding='utf-8')
    print(text)


if __name__ == '__main__':
    main()
