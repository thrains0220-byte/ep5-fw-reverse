/* SPDX-License-Identifier: GPL-3.0-or-later
 * Route A page adapter: present the camera UI as a stock ART page.
 *
 * The stock ART menu object and its page assembly were recovered in W8 and are
 * executed in the MN103 model by tools/ep5_art_render_probe.c:
 *
 *   0x7eb28d11  page assembly: descriptor -> 188-byte page buffer + 3 stock
 *               GUI-service updates (ids 58/0/15), i.e. the camera's own text
 *               layout consumes the page, not our font
 *   0x7ea13b5f  stock GUI update service (copy + observer dirty bit)
 *   0x7ea1431c  notification, 0x7ea0b817 queue, 0x7ea15c5f dispatch,
 *               0x7ea16b2a base refresh
 *
 * Only the fields the model proved are produced here:
 *
 *   descriptor (8 bytes)   +0 u32 records, +4 u16 setting id, +6 u16 count
 *   record (44 bytes)      +4 u16 carried into the page header,
 *                          +6 u16 normal resource id, +8 u16 selected id
 *   availability (1 byte)  0 = hidden, 1 = selectable (the page assembly and
 *                          the stock navigation disagree on any other value)
 *   188-byte page buffer   +0 u16 selection+1, +2 u16 carried field of the
 *                          selected record, +12 u16 the constant 1 the stock
 *                          assembly writes on every stock page (meaning
 *                          unproven, value observed), +14 u16 page index,
 *                          +16 u32*4 rows: u16 resource id + u8 flag 1/2
 *
 * Everything else in the record is NOT invented. The model probe showed the
 * page assembly consumes more of the record than the three fields above and that
 * its control flow diverges when those other bytes are changed: a fabricated
 * record (all zero) assembles a page, the same record with 0xa5 in the
 * unexplained bytes aborts, and a stock record with only the two resource ids
 * replaced also aborts. The record contract is therefore only partially proven,
 * so this adapter copies stock records VERBATIM and overrides nothing. A caller
 * may choose which stock rows are visible and which one is the cursor; it may
 * not substitute its own row record. That keeps the row contract exactly as
 * narrow as the evidence, and it is the exact reason the UI still cannot show
 * its own labels (see docs/EP5_UI_PAGE_ROUTE_A.md).
 *
 * The page rows carry no stock resource id (a new resource id cannot be added to
 * the ROM resource banks inside the 4 KiB arena / 20,480-byte CORE budget), so a
 * row label travels through the other proven stock entry, the direct UTF-16 text
 * call 0x7ea1b118, borrowing the caller's label buffer for the duration of the
 * draw. Both paths are stock; neither adds a font, a surface or a format.
 */
#ifndef EP5_UI_PAGE_H
#define EP5_UI_PAGE_H
#include <stdint.h>
#include "camera_ui.h"

#ifdef __cplusplus
extern "C" {
#endif

#define EP5_UI_PAGE_RECORD_BYTES 44u
#define EP5_UI_PAGE_PAYLOAD_BYTES 188u
#define EP5_UI_PAGE_VISIBLE_ROWS 4u
#define EP5_UI_PAGE_SETTING_ID 0x119u /* stock ART list setting id, proven */
#define EP5_UI_PAGE_UPDATE_ID 58u     /* stock ART page payload slot, proven */
#define EP5_UI_PAGE_DESCRIPTOR_BYTES 8u

/* One stock 44-byte list record. Only +4/+6/+8 are consumed by the assembly. */
struct ep5_ui_page_record {
    uint16_t reserved0;   /* +0  not read by the page assembly */
    uint16_t reserved2;   /* +2  not read by the page assembly */
    uint16_t carry;       /* +4  copied to the page header */
    uint16_t normal_id;   /* +6  resource id of an unselected row */
    uint16_t selected_id; /* +8  resource id of the selected row */
    uint16_t reserved10;  /* +10 not read by the page assembly */
    uint8_t reserved12[32]; /* +12..43 not read by the page assembly */
};

struct ep5_ui_page_table {
    /* Stock descriptor: the page assembly dereferences +0 as the record base. */
    uint32_t records;    /* +0 */
    uint16_t setting_id; /* +4 */
    uint16_t count;      /* +6 */
    /* Record base: the proven page assembly reads +0 as one 32-bit load, so the
     * record array must start on a 4-byte boundary. It therefore follows the
     * 8-byte descriptor directly. */
    struct ep5_ui_page_record records_data[EP5_UI_PAGE_ROWS];
    /* Not part of the stock table: the availability array the controller reads
     * and the page payload the stock update service publishes. */
    uint8_t available[EP5_UI_PAGE_ROWS];
    uint8_t payload[EP5_UI_PAGE_PAYLOAD_BYTES];
};

/* Build the stock page table for one UI page snapshot.
 *
 * `stock_records` is a read-only array of EP5_UI_PAGE_ROWS stock 44-byte list
 * records (the camera's own ART list, proven at 0x7edf7908); the first
 * `out->count` of them are copied verbatim.
 * `records_address` is the runtime address of `out->records_data`, which the
 * caller knows because the table lives at a fixed address in the UI window; the
 * adapter never guesses it. Returns 1 on success. Anything outside the proven
 * shape (no page, more rows than the page holds, cursor out of range, missing
 * template) returns 0 with a zeroed table, so callers fail closed.
 */
int ep5_ui_page_build(const struct ep5_camera_ui_page *page,
                      const uint8_t *stock_records,
                      struct ep5_ui_page_table *out, uint32_t records_address);

/* Addresses the stock controller object expects in +412 (descriptor) and +420
 * (availability). They are runtime addresses of fields of `table`. */
uint32_t ep5_ui_page_descriptor_address(const struct ep5_ui_page_table *table);
uint32_t ep5_ui_page_available_address(const struct ep5_ui_page_table *table);

/* Row label for the proven direct UTF-16 text entry (0x7ea1b118). The pointer
 * stays valid only while the caller owns the snapshot; the model proved the
 * stock layout renders it synchronously and does not keep it. */
const uint16_t *ep5_ui_page_label(const struct ep5_camera_ui_page *page,
                                  unsigned row);

/* 1-based selection the page buffer carries, or 0 when the page is empty. */
uint16_t ep5_ui_page_selection(const struct ep5_ui_page_table *table);

#ifdef __cplusplus
}
#endif
#endif
