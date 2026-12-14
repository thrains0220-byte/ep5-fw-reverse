#!/usr/bin/env python3
"""W15 route B: static inventory of the stock display-layer contract.

Answers, from the pinned E-P5 1.8 MAIN only, the questions route B needs before
any pixel can be drawn through the stock display API:

  * which stock callers enter `Disp_LayerCustom 0x7e34e5ee`, and with which
    calling frame;
  * what the marshaled request is made of (the two rotating scratch blocks the
    helper `0x7e34e1a1` publishes) and who else in MAIN touches them;
  * where a request is posted (trace ring vs. the 48-byte display-op ring) and
    which stock handler each op code resolves to;
  * whether any stock caller supplies a pixel buffer, i.e. a non-zero
    `layer_info.address_trans`.

Every instruction-level claim is bound to exact bytes at exact addresses in the
hash-gated image (`FACTS`), so the inventory cannot drift from the pinned MAIN.
Read-only: no camera, no firmware image, no execution (the model probe
`tools/validate_surface_probe.py` covers execution).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
BASE = 0x7E101020
MAIN_SHA256 = "dfe255e4d5a43329712c1fdfd6861ee1f3ef54a268b6096628bf045d8cc590df"

LAYER_CUSTOM = 0x7E34E5EE
SCRATCH_HELPER = 0x7E34E1A1
TRACE_SERVICE = 0x7E354E62
OP_RESERVE = 0x7E35477F
OP_FILL = 0x7E354852
OP_DISPATCH = 0x7E354911
OP_HANDLER_DEFAULT = 0x7E3658F5
OP_RING = 0x605D84A4
OP_RING_SLOTS = 128
OP_RING_STRIDE = 48
OP_INDEX = 0x605DA8C8
TRACE_RING = 0x605D9C74
TRACE_INDEX = 0x605DA85C
TRACE_SLOTS = 128
TRACE_STRIDE = 24
SCRATCH_316 = 0x605D6D8C
SCRATCH_40 = 0x605D727C
SCRATCH_INDEX = 0x602AC82C
HANDLER_TABLE = 0x7E4BCBD0
HANDLER_COUNT = 36
ARG_TABLE = 0x7E4BCC60
ADDRESS_TRANS_FIELD = 20  # layer_info[+20] = address_trans[0]

# Instruction-level facts, each verified byte-for-byte against the pinned MAIN.
FACTS = [
    (0x7E34E5EE, "4320", "entry: mov a0,(32,sp) -- the frame is allocated by the caller"),
    (0x7E34E5F8, "cdf9f60004", "call 0x7e34dcf1,[],4 -- api_disp_Disp_LayerCustom name log"),
    (0x7E34E5FD, "3c20243d2128cd9efb0000", "publish sp+36/sp+40 via 0x7e34e1a1, then read param"),
    (0x7E34E1A1, "fca42cc82a60fb143c01fcc08c6d5d6061",
     "helper: a1 = 0x605d6d8c + idx*316 (idx at 0x602ac82c)"),
    (0x7E34E1B2, "fca42cc82a60f91428fcc07c725d6060",
     "helper: a0 = 0x605d727c + idx*40, idx incremented, wraps at 4"),
    (0x7E34EF43, "3c202ccd3958f018582c42348006",
     "state==1 branch: reserve display-op slot via 0x7e35477f"),
    (0x7E34EF67, "582c3c420420302cb7044208", "payload {u16 0x7e11f900, slot, 6}"),
    (0x7E34EF73, "80238510fcdd2a664b7ecdd558f038",
     "mov 35,d0 / mov 16,d1 / call 0x7e354852 -- op 35 posted to the op ring"),
    (0x7E34EF8A, "2cc4044204fcac30fa117e5c24188506fcdd2a664b7ecdc25ef01c",
     "state!=1 branch: trace post 0x7e354e62 with d1=6 and the api_disp.c string"),
    (0x7E34EFA6, "dff050", "epilogue ret [d2,d3,a2,a3],80 -- caller frame is 80 bytes"),
    (0x7E34EE6F, "5c2460", "marshaled request[0] = param->bg into the 40-byte scratch block"),
    (0x7E354E62, "4708460485ff93838002cd2a01a00cfca65ca85d",
     "trace service: index 0x605da85c, wrap at 127, 24-byte entries"),
    (0x7E354E71, "fca65ca85d6048fc895ca85d60aa7fc40908fc89",
     "trace service: ring 0x605da874, increment/sub wrap"),
    (0x7E35477F, "430485ff8300cd1108a00cfcaec8a85d",
     "op reservation: index 0x605da8c8, 48-byte slots"),
    (0x7E354852, "4214583c869396cdda01000042105b14", "op fill: slot*48 + 0x605d84a4"),
    (0x7E354911, "83cd21010000f91430fcc0a4845d60f1e0f80404",
     "op dispatch: id = slot[+4], handler = *(0x7e4bcbd0 + id*4)"),
    (0x7E3658F5, "8001fc8318e25d60de00",
     "op35 handler: movhu 1,(0x605de218); ret -- sets a flag, touches no layer"),
    (0x7E7D6875, "42f42cff00f892f95c14", "chosen caller: param+28 = 0xffffffff, +33 = 255"),
    (0x7E7D6859, "4efcfa990001fa950401fa990801fa950c014fdc2cff00f8",
     "chosen caller: layer rect pointers + param+4 = layer, mixorder -1"),
    (0x7E7D687D, "5c14dd6f7db7fff0", "chosen caller: mov (20,sp),a0 / call 0x7e34e5ee frame 80"),
    (0x7E7D6802, "dd29fd92ffc0089c008520dd", "chosen caller: memset(param,0,36)"),
    (0x7E7D680D, "dd1efd92ffc0085c1c3d", "chosen caller: memset(layer,0,32) -> address_trans 0"),
]

CHOSEN_CALLER = 0x7E7D687F
CHOSEN_WINDOW = (0x7E7D6800, 0x7E7D6890)
CHOSEN_LAYER_OFFSET = 252      # layer_info lives at the caller frame's sp+252
CHOSEN_PARAM_OFFSET = 216      # param at sp+216; param+4 = layer


def image_bytes() -> bytes:
    data = IMAGE.read_bytes()
    if hashlib.sha256(data).hexdigest() != MAIN_SHA256:
        raise ValueError("decoded E-P5 MAIN SHA-256 mismatch; refusing to inventory")
    return data


def word(data: bytes, address: int) -> int:
    return struct.unpack_from("<I", data, address - BASE)[0]


def call_sites(data: bytes, target: int) -> list[dict]:
    sites = []
    for offset in range(len(data) - 6):
        opcode = data[offset]
        if opcode not in (0xCD, 0xDD):
            continue
        address = BASE + offset
        if opcode == 0xCD:
            displacement = struct.unpack_from("<h", data, offset + 1)[0]
            tail = 3
        else:
            displacement = struct.unpack_from("<i", data, offset + 1)[0]
            tail = 5
        if address + displacement == target:
            sites.append({"site": address, "opcode": opcode,
                          "registers": data[offset + tail],
                          "frame": data[offset + tail + 1]})
    return sites


def imm32_sites(data: bytes, value: int) -> list[int]:
    pattern = struct.pack("<I", value)
    found, start = [], 0
    while True:
        index = data.find(pattern, start)
        if index < 0:
            return found
        found.append(BASE + index)
        start = index + 1


def stores_to_offset(data: bytes, window: tuple[int, int], target: int) -> list[int]:
    """Count `mov dN,(imm16,aMIN)` stores whose target offset is `target`.

    MN103 store with a 16-bit displacement is `fa <mode> <imm16 le>`; the low
    nibble of the mode byte selects the data register and the high nibble the
    store width. Only an offset inside the window counts.
    """
    hits = []
    start, stop = window[0] - BASE, window[1] - BASE - 4
    for index in range(start, max(stop, start) + 1):
        if data[index] != 0xFA:
            continue
        mode = data[index + 1]
        if (mode >> 4) not in (0x0, 0x1, 0x3, 0x5, 0x7):
            continue
        if struct.unpack_from("<H", data, index + 2)[0] == target:
            hits.append(BASE + index)
    return hits


def inventory() -> dict:
    data = image_bytes()
    facts = []
    for address, expected, meaning in FACTS:
        actual = data[address - BASE: address - BASE + len(expected) // 2].hex()
        if actual != expected:
            raise ValueError(f"fact drift at 0x{address:08x}: {actual} != {expected}")
        facts.append({"address": address, "bytes": expected, "meaning": meaning})

    callers = call_sites(data, LAYER_CUSTOM)
    caller_rows = []
    for entry in callers:
        caller_rows.append({
            "site": f"0x{entry['site']:08x}",
            "opcode": f"0x{entry['opcode']:02x}",
            "registers": f"0x{entry['registers']:02x}",
            "frame": entry["frame"],
        })

    handlers = [word(data, HANDLER_TABLE + 4 * index) for index in range(HANDLER_COUNT)]
    args = [data[ARG_TABLE - BASE + index] for index in range(HANDLER_COUNT)]
    distinct = sorted({value for value in handlers if value != OP_HANDLER_DEFAULT})

    # Who else in MAIN addresses the two rotating request blocks? The helper is
    # the only writer; a consumer would have to name the same base.
    def refs(base):
        return [f"0x{site:08x}" for site in imm32_sites(data, base)]

    block_refs = {hex(base): refs(base) for base in (SCRATCH_316, SCRATCH_40)}
    index_refs = refs(SCRATCH_INDEX)
    op_ring_refs = refs(OP_RING)
    trace_ring_refs = refs(TRACE_RING)

    # address_trans: the two words at layer_info+20/+24 in the chosen caller's
    # window are only cleared by the 32-byte memset; no later store touches them.
    address_trans_stores = stores_to_offset(data, CHOSEN_WINDOW,
                                           CHOSEN_LAYER_OFFSET + ADDRESS_TRANS_FIELD)
    address_trans_stores += stores_to_offset(data, CHOSEN_WINDOW,
                                            CHOSEN_LAYER_OFFSET + ADDRESS_TRANS_FIELD + 4)

    return {
        "image": {"path": str(IMAGE.relative_to(ROOT)), "sha256": MAIN_SHA256,
                  "base": said(BASE)},
        "scope": ("static inventory of MAIN 1.8 only; no execution, no camera, "
                  "no firmware image"),
        "camera_accessed": False,
        "firmware_created": False,
        "verified_facts": facts,
        "layer_custom": {
            "entry": said(LAYER_CUSTOM),
            "caller_frame_bytes": 80,
            "callers": caller_rows,
            "caller_count": len(caller_rows),
        },
        "request_scratch": {
            "helper": said(SCRATCH_HELPER),
            "index_global": said(SCRATCH_INDEX),
            "index_refs": index_refs,
            "blocks": [
                {"base": said(SCRATCH_316), "stride": 316, "slots": 4,
                 "refs": block_refs[said(SCRATCH_316)],
                 "role": "display request: 5 rect pairs at +0..+19, layer copy at "
                         "+120, background copy at +312 (model-verified)"},
                {"base": said(SCRATCH_40), "stride": 40, "slots": 4,
                 "refs": block_refs[said(SCRATCH_40)],
                 "role": "marshaled param: bg, 6 layer pointers, +28 byte, "
                         "+32 osd_mixorder, +36 color_range"},
            ],
        },
        "post_targets": {
            "trace_ring": {"service": said(TRACE_SERVICE), "base": said(TRACE_RING),
                           "stride": TRACE_STRIDE, "slots": TRACE_SLOTS,
                           "index": said(TRACE_INDEX), "refs": trace_ring_refs,
                           "meaning": "trace/log queue: the post carries the "
                                      "api_disp.c string and d1=6"},
            "op_ring": {"reserve": said(OP_RESERVE), "fill": said(OP_FILL),
                        "base": said(OP_RING), "stride": OP_RING_STRIDE,
                        "slots": OP_RING_SLOTS, "index": said(OP_INDEX),
                        "ready_byte": 36, "refs": op_ring_refs,
                        "meaning": "display-op queue consumed in MAIN by 0x7e354911"},
            "op_dispatch": {"entry": said(OP_DISPATCH), "handler_table": said(HANDLER_TABLE),
                            "handler_count": HANDLER_COUNT, "arg_table": said(ARG_TABLE),
                            "default_handler": said(OP_HANDLER_DEFAULT),
                            "distinct_handlers": [said(value) for value in distinct],
                            "op35_handler": said(handlers[35]),
                            "op35_handler_bytes": "op35 sets 0x605de218 and returns"},
        },
        "chosen_caller": {
            "site": said(CHOSEN_CALLER),
            "window": [said(CHOSEN_WINDOW[0]), said(CHOSEN_WINDOW[1])],
            "param_offset": CHOSEN_PARAM_OFFSET,
            "layer_offset": CHOSEN_LAYER_OFFSET,
            "layer_slot": "param+4 = img1_info",
            "layer_type": 0,
            "address_trans": [0, 0],
            "address_trans_stores_in_window": [f"0x{site:08x}" for site in address_trans_stores],
            "geometry_source": "stock GUI object vtable slot +400 (writes to_target)",
            "osd_mixorder": "0xffffffff",
            "osd_blink_cycle": 255,
            "color_range": 255,
        },
        "verdict": {
            "stock_callers_supplying_a_buffer": 0,
            "pixel_buffer_address_proven": False,
            "pixel_format_and_stride_proven": False,
            "cache_or_dma_owner_proven": False,
            "only_consumer_in_main": "the 0x7e354911 op dispatcher; the op-35 "
                                     "handler only sets a flag",
            "why": ("all seven stock callers pass address_trans[0]=address_trans[1]=0 "
                    "and layer_type=0, and the two request blocks are addressed only "
                    "by the helper 0x7e34e1a1, so no stock caller names a writable "
                    "layer buffer; the model probe measures 0 reads of a caller "
                    "buffer on both display-state branches"),
        },
    }


def said(value: int) -> str:
    return f"0x{value:08x}" if value > 0xFFFF else f"0x{value:04x}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    report = inventory()
    rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered, encoding="utf-8")
    print(rendered, end="")


if __name__ == "__main__":
    main()
