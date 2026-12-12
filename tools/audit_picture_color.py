"""Read-only comparison of E-M10 v94 stock tone-table fingerprints and E-P5 1.8."""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

if __package__:
    from .inspect_art_slots import language
    from .inspect_ep5 import CPU_BASE, STOCK_SHA256, check_stock
else:
    from inspect_art_slots import language
    from inspect_ep5 import CPU_BASE, STOCK_SHA256, check_stock


# Published digests, not camera data. In the E-M10 model Natural and Vivid share T2.
UPSTREAM = ("https://github.com/Meghnus/om10mi-mods/blob/"
            "84d4f36365270a9393d0b46b8beeae44a8e3491d/looktool/lookbuild/camera.py")
FINGERPRINTS = {
    "T1": "3ee0b65a32a24068bbb68882b5ebbef37785bceabd082c48810bfd4c401c2413",
    "T2 Natural/Vivid": "d149b749e4f584f31d5c3644dd3a4cb2ec97813533605401f88bbccba1df9194",
    "T2 Muted": "cbfb61b69ed5f06b5805d812457afdda46d81891814694cd0fefa10c1f6bb61d",
    "T2 Portrait": "a5a48a748cd50de2a161d66e4ae65a5e5c62347cdfe394af38631f733d0266f6",
}
TABLE_SIZE = 512


def fingerprint_hits(blocks, fingerprints):
    """Hash every 512-byte window, including odd offsets and the last possible one."""
    by_digest = {bytes.fromhex(value): name for name, value in fingerprints.items()}
    hits = {name: [] for name in fingerprints}
    for index, block in enumerate(blocks):
        view = memoryview(block)
        for pos in range(len(block) - TABLE_SIZE + 1):
            digest = hashlib.sha256(view[pos:pos + TABLE_SIZE]).digest()
            if digest in by_digest:
                hits[by_digest[digest]].append({"block": index, "offset": hex(pos)})
    return hits


def literal_positions(data, value):
    needle = struct.pack("<I", value)
    start = 0
    while (offset := data.find(needle, start)) != -1:
        yield offset
        start = offset + 1


def packed_t3_axes(block):
    """Find every complete, continuous 10-bit channel in v94 slots88.t3_words format."""
    # The low bytes of the eight 12-bit x coordinates alternate between 0 and 128.
    prefix = re.compile(b"(?=\x00.{7}\x80.{7}\x00.{7}\x80.{7}\x00.{7}\x80.{7}\x00.{7}\x80)", re.S)
    starts = []
    for match in prefix.finditer(block):
        pos = match.start()
        if pos + 64 > len(block):
            continue
        words = struct.unpack_from("<16I", block, pos)
        segments, ordinates = words[::2], words[1::2]
        for k, (word, y) in enumerate(zip(segments, ordinates)):
            end = y + (word >> 12)
            if (word & 0xfff) != 128 * k or end > 1023:
                break
            if k < 7 and end != ordinates[k + 1]:
                break
        else:
            starts.append(pos)
    return starts


def portrait_rows(blocks):
    main = blocks[0]
    # The code loads a table address, compares the signed effective contrast, and
    # exits the selector on equality. Read the actual operands from the stock image.
    load_offsets = [addr - CPU_BASE for addr in
                    (0x7E2328CE, 0x7E2328DB, 0x7E2328E8, 0x7E2328F5, 0x7E2328FF)]
    table_pointer = struct.unpack_from("<I", main, 0x7E2326CB - CPU_BASE)[0]
    jump_table = struct.unpack_from("<177I", main, table_pointer - CPU_BASE)
    bias_pointer, = struct.unpack_from("<I", main, 0x7E2328BD - CPU_BASE)
    bias = struct.unpack_from("<5b", main, bias_pointer - CPU_BASE)
    if bias[3] != 0 or main[0x7E2328C9 - CPU_BASE:0x7E2328CD - CPU_BASE] != bytes.fromhex("af 04 c9 50"):
        raise ValueError("expected a zero-bias branch for mode 4")
    rows = []
    for load_offset in load_offsets:
        if main[load_offset:load_offset + 2] != b"\xfc\xdc" or main[load_offset + 6] != 0xa0:
            raise ValueError("unexpected Portrait contrast selector")
        address, = struct.unpack_from("<I", main, load_offset + 2)
        contrast, = struct.unpack_from("b", main, load_offset + 7)
        offset = address - CPU_BASE
        raw = main[offset:offset + TABLE_SIZE]
        points = struct.unpack("<256H", raw)
        if points[0] != 0 or points[-1] != 1023 or any(a > b for a, b in zip(points, points[1:])):
            raise ValueError("unexpected curve range or order")
        refs = {str(i): [hex(p) for p in literal_positions(block, address)]
                for i, block in enumerate(blocks)}
        # A direct special-mode case consists of a load immediately followed
        # by an unconditional exit. Other paths can still fall through to the
        # ordinary-mode selector. Never infer exclusivity from pointer count.
        direct_targets = set()
        for target in jump_table:
            pos = target - CPU_BASE
            if main[pos:pos + 2] == b"\xfc\xdc" and main[pos + 6:pos + 7] == b"\xcc":
                if struct.unpack_from("<I", main, pos + 2)[0] == address:
                    direct_targets.add(target)
        rows.append({
            "effective_contrast": contrast, "main_offset": hex(offset),
            "sha256": hashlib.sha256(raw).hexdigest(), "literal_offsets_by_block": refs,
            "direct_special_selectors": [8 + i for i, target in enumerate(jump_table)
                                         if target in direct_targets],
            "knots_at_0_64_128_192_255": [points[i] for i in (0, 64, 128, 192, 255)],
        })
    if rows[2]["sha256"] != FINGERPRINTS["T2 Portrait"]:
        raise ValueError("central Portrait row differs from the E-M10 reference")
    return rows


def art_family(main, lang):
    """Bind translated labels to the REC and movie selectors in the same stock build."""
    languages = {name: language(lang, row) for name, row in (("en", 8), ("zh-Hans", 2))}
    first, second = (main[va - CPU_BASE:va - CPU_BASE + 96]
                     for va in (0x7EDAC9D4, 0x7EDADF20))
    if first != second:
        raise ValueError("two independent ART family label lists disagree")
    labels = []
    for mode, label_id in struct.iter_unpack("<II", first):
        if mode in (70, 69, 73, 91):
            labels.append({"base_mode": mode, "label_id": label_id,
                           **{name: entries[label_id]["text"] for name, entries in languages.items()}})
    # The two lookup keys are REC setting minus 99 and MOV base minus 68,
    # respectively. All three keys land directly at their initial hash slot.
    rec_table, = struct.unpack_from("<I", main, 0x7E3FCB45 - CPU_BASE)
    key, target = struct.unpack_from("<II", main, rec_table - CPU_BASE + 8 * (100 - 99))
    if key != 1:
        raise ValueError("expected ART setting 100 at REC key 1")
    pos = target - CPU_BASE
    if main[pos] != 0x17:
        raise ValueError("unexpected REC variation dispatch")
    rec = {}
    for local in (1, 10):
        op, mode, cmp_op, variation = struct.unpack_from("4B", main, pos + local)
        if (op, cmp_op) != (0x8a, 0xaf):
            raise ValueError("unexpected REC mode/variation pair")
        rec[str(variation)] = mode
    movie_table, = struct.unpack_from("<I", main, 0x7E3AA926 - CPU_BASE)
    movie = {}
    for base_mode in (70, 79):
        expected = base_mode - 68
        key, target = struct.unpack_from("<II", main, movie_table - CPU_BASE + 8 * expected)
        pos = target - CPU_BASE
        if key != expected or main[pos] != 0x8a:
            raise ValueError("unexpected movie variant-II selector")
        movie[str(base_mode)] = main[pos + 1]
    return {"paired_label_tables": ["0x7edac9d4", "0x7edadf20"], "families": labels,
            "list_label_id": 597,
            "list_labels": {name: entries[597]["text"] for name, entries in languages.items()},
            "rec_setting_100_by_variation": rec, "movie_variation_2_by_base_mode": movie,
            "movie_result_stored_at": "0x605e9524",
            "static_scope": ("No frame was recorded. The movie selector can produce both "
                             "102 and 103; playback or RAW Data Edit use of 103 is unverified.")}


def audit(image):
    check_stock(image)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "external/oly_fw_analysis/tools"))
    import oly_container
    blocks = [block.payload for block in oly_container.parse(image)]
    packed = []
    for block in blocks:
        axes = set(packed_t3_axes(block))
        packed.append({"complete_single_axes": len(axes),
                       "consecutive_triples": sum(p + 64 in axes and p + 128 in axes for p in axes)})
    return {
        "source_sha256": STOCK_SHA256, "reference": UPSTREAM,
        "window_bytes": TABLE_SIZE,
        "windows_examined": sum(max(0, len(b) - TABLE_SIZE + 1) for b in blocks),
        "upstream_fingerprints": FINGERPRINTS, "exact_matches": fingerprint_hits(blocks, FINGERPRINTS),
        "ep5_ordinary_mode4_rows": portrait_rows(blocks),
        "ep5_art_family": art_family(blocks[0], blocks[1]),
        "upstream_packed_T3_by_block": packed,
        "T3_layout_source": UPSTREAM.replace("camera.py", "slots88.py"),
        "selection": ("In the ordinary branch mode 4 selects five contrast tables. "
                      "The mode-4 signed contrast bias is zero. Special selectors can "
                      "take direct cases or return to ordinary selection."),
        "scope": ("Static stock data and direct address references. An original E-P5 "
                  "JPEG with the requested effect and its controls is needed to establish "
                  "photographic behavior. This report performs no capture."),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="official E-P5 1.8 container")
    parser.add_argument("--out", type=Path, help="save a UTF-8 JSON report")
    args = parser.parse_args()
    report = audit(args.image.read_bytes())
    if args.out is None:
        print(json.dumps(report, indent=2))
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
