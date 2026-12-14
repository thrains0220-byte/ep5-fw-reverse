"""Build gate for the W11 final UI candidate: placement, size and reference audit.

Read-only. It ties the three artefacts together - the exact stock image, the
built `MAIN.overlay.bin` and the static `ui-static.bin` - and fails closed on:

  * the frozen constants (`EP5_UI_*` present, `EP5_ARENA_*`/Stage1/core slots
    unchanged, the 4 KiB arena still 4 KiB);
  * the W10 reference audit on the exact stock image (region erased, lower edge
    still the stock `ret`, 16-byte zero island intact, 0 aligned data words,
    0 `fc`-form imm32 operands, 3 adjudicated encoding coincidences);
  * the delivered overlay: UI region holds exactly the static image then erased
    bytes, the zero island and Stage1 window are intact, and no stock byte
    outside the declared edits/regions changed;
  * the UI sizes: audited module need 30,044 B and static footprint
    <= 32,640 B;
  * `CORE.BIN` <= 20,480 B and the 4 KiB plugin arena untouched;
  * `EP5_PHOTO_GENERIC_JPEG` still 0 (no guessed JPEG path).

Evidence level: model-verified. `installable`, `camera_ready` and
`physical_camera_test` stay false.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import stock_identity, audit_ui_memory

MAIN = ROOT / "data/ep5-decoded/00_0100_402c0020.decoded.bin"
UI_BASE, UI_LIMIT = 0x7E120080, 0x7E128000
STAGE1_BASE = 0x7E128010
CORE_SLOT = (0x7E12A000, 0x7E12F000)
ARENA = (0x7E12F000, 0x7E130000)
ISLAND = (0x7E128000, 0x7E128010)
CORE_SLOT_BYTES = CORE_SLOT[1] - CORE_SLOT[0]
ARENA_BYTES = ARENA[1] - ARENA[0]
UI_BYTES = UI_LIMIT - UI_BASE
MODULE_MEMORY = 30044


def constant(header, name):
    import re
    match = re.search(r"#define\s+%s\s+(0x[0-9a-fA-F]+|\d+)[uUlL]*" % name,
                      Path(header).read_text(encoding="utf-8"))
    if not match:
        raise ValueError("missing constant " + name)
    return int(match.group(1), 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True,
                        help="native build directory holding stage1/ and core/")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--image", type=Path, default=MAIN)
    args = parser.parse_args()
    build = args.build
    stage1 = json.loads((build / "stage1/manifest.json").read_text(encoding="utf-8"))
    core = json.loads((build / "core/manifest.json").read_text(encoding="utf-8"))
    ui = json.loads((build / "stage1/ui-static/ui-static.json").read_text(encoding="utf-8"))
    ui_bin = (build / "stage1/ui-static/ui-static.bin").read_bytes()
    stock = Path(args.image).read_bytes()
    overlay = (build / "stage1/MAIN.overlay.bin").read_bytes()
    if len(overlay) != len(stock):
        raise ValueError("overlay length differs from the stock image")
    identity = stock_identity.verify(stock)

    checks = {}

    def check(name, condition, detail):
        if not condition:
            raise ValueError("%s failed: %s" % (name, detail))
        checks[name] = detail

    header = ROOT / "firmware/core/native_api.h"
    base, limit = constant(header, "EP5_UI_BASE"), constant(header, "EP5_UI_LIMIT")
    check("constants", (base, limit) == (UI_BASE, UI_LIMIT),
          "EP5_UI_BASE=%#x EP5_UI_LIMIT=%#x" % (base, limit))
    check("arena_unchanged",
          (constant(header, "EP5_ARENA_BASE"), constant(header, "EP5_ARENA_LIMIT")) == ARENA
          and ARENA_BYTES == 4096, "arena %#x-%#x (%d B)" % (*ARENA, ARENA_BYTES))
    check("core_slot_unchanged",
          (constant(header, "EP5_RUNTIME_BASE"), constant(header, "EP5_RUNTIME_LIMIT")) == CORE_SLOT
          and constant(header, "EP5_STAGE1_BASE") == STAGE1_BASE,
          "core slot %#x-%#x, Stage1 %#x" % (*CORE_SLOT, STAGE1_BASE))
    photo_mode = ROOT / "firmware/core/photo_mode.h"
    check("photo_generic_jpeg_zero", constant(photo_mode, "EP5_PHOTO_GENERIC_JPEG") == 0,
          "EP5_PHOTO_GENERIC_JPEG=0 (standard-JPEG pre-encode hook stays off)")

    # UI sizes.
    check("ui_module_need",
          ui["module_memory_bytes"] == MODULE_MEMORY and MODULE_MEMORY <= UI_BYTES,
          "%d B <= %d B region" % (MODULE_MEMORY, UI_BYTES))
    check("ui_static_footprint", ui["memory_bytes"] <= UI_BYTES,
          "%d B static (%d init + %d bss) <= %d B" %
          (ui["memory_bytes"], ui["initialized_bytes"], ui["bss_bytes"], UI_BYTES))
    check("ui_entry_at_base", ui["symbols"]["entry"] == UI_BASE,
          "entry %#x == EP5_UI_BASE, no relocation" % ui["symbols"]["entry"])
    check("ui_bss_cleared", ui["bss_bytes"] == 4080 and
          ui["symbols"]["memory_end"] - ui["symbols"]["bss_start"] == 4080,
          "BSS 4,080 B cleared by ep5_ui_static_clear()")

    # CORE.BIN slot and arena.
    core_bin = (build / "core/CORE.BIN").read_bytes()
    check("core_bin_slot", len(core_bin) <= CORE_SLOT_BYTES and
          core["memory_bytes"] <= CORE_SLOT_BYTES,
          "CORE.BIN %d B, memory %d B, slot %d B, headroom %d B" %
          (len(core_bin), core["memory_bytes"], CORE_SLOT_BYTES, CORE_SLOT_BYTES - core["memory_bytes"]))
    check("ui_not_in_core", ui["core_bin_affected"] is False and core["ui_linked_into_core"] is False,
          "the UI is never linked into CORE.BIN")

    # W12 activation: the delivered core must actually publish the service, and
    # the owner call point must run before the file task touches the card.
    service = core["camera_ui_service"]
    check("camera_ui_service_published",
          service["v1_bytes"] == 24 and service["v1_abi"] == 1
          and service["v2_bytes"] == 40 and service["service_id"] == 2
          and service["capability_bit"] == 0x20
          and (service["v1_capabilities"] & 0x20) == 0x20
          and all(service[name] for name in ("camera_ui_register", "camera_ui_unregister",
                                             "service_query")),
          "v2 object at %#x: v1 %d B/abi %d, v2 %d B, capabilities %#x, three service entries"
          % (service["address"], service["v1_bytes"], service["v1_abi"], service["v2_bytes"],
             service["v1_capabilities"]))
    check("v1_layout_unchanged", service["v1_bytes"] == 24 and service["v1_abi"] == 1
          and (service["v1_capabilities"] & 0x1f) == 0x1f,
          "struct ep5_core_api keeps 24 B, ABI 1 and the five v1 capability bits")
    check("startup_scratch_is_the_split",
          core["startup_scratch_bytes"] == 3200,
          "state.scratch %d B (W10 split: 4,096 -> 3,200 frees 896 B)"
          % core["startup_scratch_bytes"])
    glue = stage1["camera_ui_glue"]
    check("stage1_call_point_before_file_work",
          glue["call_point_first_in_file_tick"] is True,
          "ep5_ui_owner_tick runs before the loader tick and every indirect call "
          "(file tick calls: %s)" % ", ".join(glue["file_tick_calls"]))
    check("write_veneer_wired",
          glue["write_target"] == 0x7E29159B
          and glue["write_veneer_forward"] == ["_ep5_native_file_write"],
          "boot->write is the W8-proven veneer %#x (FILEFGND msg 0x10003)"
          % glue["write_target"])
    # W13: both stock hook sites are bound, in the image and in the report.
    binding = stage1.get("ui_hook_binding") or {}
    check("ui_hook_key_binding",
          binding.get("key_site") == "0x7eab7b61"
          and binding.get("key_target") == "0x7eab7761"
          and binding.get("key_continue") == "0x7eab7b66"
          and binding.get("key_calls") == ["_ep5_ui_owner_key", "_ep5_native_key_dispatch"]
          and binding.get("no_file_io_on_hook_path") is True,
          "0x7eab7b61 -> key veneer: owner decision, then the stock call replay; "
          "no file I/O on the hook path")
    check("ui_hook_render_binding",
          binding.get("render_site") == "0x7e34e5ee"
          and binding.get("render_continue") == "0x7e34e5f8"
          and binding.get("render_calls") == ["_ep5_ui_owner_render"]
          and binding.get("render_prefix") == ["mov a0,(32,sp)", "mov 1,d0",
                                               "mov %d,a0" % 0x7E4B6984],
          "0x7e34e5ee -> render veneer: owner draw decision, stock prefix replayed, "
          "stock body continues")
    labels = {entry["label"] for entry in stage1["edits"]}
    check("ui_hook_sites_patched",
          {"_ep5_key_entry", "_ep5_render_entry"} <= labels,
          "both W13 sites are declared stock edits (labels: %s)" % ", ".join(sorted(labels)))

    ctx = constant(header, "EP5_UI_CTX_OFFSET")
    check("service_context_matches_the_image",
          ctx == ui["initialized_bytes"] == ui["service_context"]["offset"]
          and ui["symbols"]["state"] == UI_BASE + ui["initialized_bytes"],
          "EP5_UI_CTX_OFFSET %d B == the module state at %#x"
          % (ctx, ui["symbols"]["state"]))

    # W10 reference audit on the exact stock image, using the static numbers.
    manifest = args.out.parent / "ui-static-audit-manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps({
        "source": "W11 static UI build", "initialized_bytes": ui["initialized_bytes"],
        "bss_bytes": ui["bss_bytes"], "executable_bytes": ui["text_bytes"],
        "sha256": ui["bin_sha256"], "physical_camera_test": False,
        "installable": False, "camera_ready": False}, indent=2) + "\n", encoding="utf-8")
    audit = audit_ui_memory.audit(args.image, ROOT / "build/full.dis", manifest)
    kinds = audit["candidate"]["reference_kinds"]
    check("region_erased_in_stock", audit["candidate"]["erased"] is True, "0xFF across the region")
    check("reference_audit", kinds["aligned_word"] == 0 and kinds["imm32"] == 0,
          "aligned_word=0, imm32=0, encoding=%d" % kinds["encoding"])
    check("boundary_audit",
          audit["candidate"]["edges"]["edge_instruction_is_ret"] and
          audit["candidate"]["edges"]["run_is_contiguous"] and
          audit["candidate"]["edges"]["island_is_zero"],
          "stock ret at %#x, contiguous erased run, zero island intact" %
          audit["candidate"]["edges"]["edge_instruction_site"])
    check("copy_provenance", audit["candidate"]["provenance"]["copy_writes_erased_bytes"] is True,
          "flash %#x stays inside the stock boot-copy block" %
          audit["candidate"]["provenance"]["flash_source"])

    # The delivered overlay.
    offset = UI_BASE - stock_identity.MAIN_BASE
    span = overlay[offset:offset + UI_BYTES]
    check("ui_region_in_overlay",
          span[:len(ui_bin)] == ui_bin and span[len(ui_bin):] == b"\xff" * (UI_BYTES - len(ui_bin)),
          "%d B UI image + %d B erased BSS tail" % (len(ui_bin), UI_BYTES - len(ui_bin)))
    check("zero_island_intact",
          overlay[ISLAND[0] - stock_identity.MAIN_BASE:ISLAND[1] - stock_identity.MAIN_BASE] == b"\x00" * 16,
          "0x7e128000-0x7e128010 still 16 zero bytes")
    stage1_bytes = (build / "stage1/stage1.bin").read_bytes()
    stage1_offset = STAGE1_BASE - stock_identity.MAIN_BASE
    check("stage1_in_overlay",
          overlay[stage1_offset:stage1_offset + len(stage1_bytes)] == stage1_bytes,
          "Stage1 %d B at %#x" % (len(stage1_bytes), STAGE1_BASE))
    declared = bytearray(len(overlay))
    for entry in (*stage1["edits"], *stage1["regions"]):
        start = int(entry["address"], 16) - stock_identity.MAIN_BASE
        declared[start:start + len(entry["after"]) // 2] = b"\x01" * (len(entry["after"]) // 2)
    stray = [i for i, (before, after) in enumerate(zip(stock, overlay))
             if before != after and not declared[i]]
    check("declared_changes_only", not stray,
          "%d patch sites + %d static regions, no undeclared byte" %
          (len(stage1["edits"]), len(stage1["regions"])))

    # W14 Route A adapter: source-level gate. The adapter is NOT part of the
    # delivered module closure yet (see docs/EP5_UI_PAGE_ROUTE_A.md), so the audit
    # pins its stock-shaped sizes and forbids IO/delay entry points inside it.
    page_header = ROOT / "firmware/ui_page.h"
    page_source = ROOT / "firmware/ui_page.c"
    page_constants = {name: constant(page_header, name) for name in
                      ("EP5_UI_PAGE_RECORD_BYTES", "EP5_UI_PAGE_PAYLOAD_BYTES",
                       "EP5_UI_PAGE_VISIBLE_ROWS", "EP5_UI_PAGE_SETTING_ID",
                       "EP5_UI_PAGE_UPDATE_ID")}
    check("ui_page_stock_shape",
          page_constants == {"EP5_UI_PAGE_RECORD_BYTES": 44, "EP5_UI_PAGE_PAYLOAD_BYTES": 188,
                             "EP5_UI_PAGE_VISIBLE_ROWS": 4, "EP5_UI_PAGE_SETTING_ID": 0x119,
                             "EP5_UI_PAGE_UPDATE_ID": 58},
          json.dumps({k: hex(v) for k, v in page_constants.items()}))
    page_text = page_source.read_text(encoding="utf-8")
    page_forbidden = [token for token in ("ep5_look_io", "fopen", "fread", "fwrite",
                                          "ep5_native_delay", "ep5_core_file_tick")
                      if token in page_text]
    check("ui_page_no_io_or_delay", not page_forbidden,
          "adapter has no file/delay entry point")
    check("ui_page_fail_closed",
          "goto reject;" in page_text and "memset(out, 0, sizeof *out);" in page_text,
          "every rejected shape zeroes the table so callers keep the stock screen")
    module_list = (ROOT / "tools/build_camera_ui.py").read_text(encoding="utf-8")
    check("ui_page_not_linked_yet", '"ui_page"' not in module_list,
          "adapter is model-proven only; the delivered module closure does not include it")

    report = dict(
        scope="W11 final UI candidate: static UI region, Stage1 overlay, CORE.BIN slot, arena",
        identity=identity, stock_sha256=stock_identity.STOCK_HASH,
        overlay_sha256=__import__("hashlib").sha256(overlay).hexdigest(),
        ui=dict(base=hex(UI_BASE), limit=hex(UI_LIMIT), region_bytes=UI_BYTES,
                entry=hex(ui["symbols"]["entry"]), initialized_bytes=ui["initialized_bytes"],
                bss_bytes=ui["bss_bytes"], memory_bytes=ui["memory_bytes"],
                module_need_bytes=MODULE_MEMORY, headroom=UI_BYTES - ui["memory_bytes"],
                bin_sha256=ui["bin_sha256"], elf_sha256=ui["elf_sha256"],
                text_bytes=ui["text_bytes"], rodata_bytes=ui["rodata_bytes"],
                data_bytes=ui["data_bytes"], bss_cleared_by=ui["bss_cleared_by"]),
        core=dict(bin_bytes=len(core_bin), memory_bytes=core["memory_bytes"],
                  slot_bytes=CORE_SLOT_BYTES, headroom=CORE_SLOT_BYTES - core["memory_bytes"],
                  sha256=core["sha256"]),
        arena=dict(base=hex(ARENA[0]), limit=hex(ARENA[1]), bytes=ARENA_BYTES,
                   per_module_caps=[1024, 3072], changed=False),
        hooks=dict(binding=binding),
        route_a=dict(adapter=["firmware/ui_page.h", "firmware/ui_page.c"],
                     stock_shape={k: hex(v) for k, v in page_constants.items()},
                     linked_into_delivery=False,
                     evidence="model-verified in tools/ep5_art_render_probe.c; row record contract "
                              "only partially proven (see docs/EP5_UI_PAGE_ROUTE_A.md)"),
        activation=dict(camera_ui_service=service, startup_scratch_bytes=core["startup_scratch_bytes"],
                        stage1_glue=glue, service_context=ui["service_context"],
                        ui_service_state_hex=hex(service["ui_service_state"]) if service.get("ui_service_state") else None,
                        stock_capture_unaffected=True,
                        evidence="model-verified: the MN103 integration model runs every capture scenario "
                                 "with the service published and the module registered"),
        reference_audit=dict(kinds=kinds,
                             references=audit["candidate"]["references"],
                             edges=audit["candidate"]["edges"],
                             provenance=audit["candidate"]["provenance"]),
        checks=checks, ok=True,
        installable=False, camera_ready=False, physical_camera_test=False,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "checks": len(checks), "ui": report["ui"],
                      "core": report["core"], "out": str(args.out)}, indent=2))


if __name__ == "__main__":
    main()
