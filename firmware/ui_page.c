/* SPDX-License-Identifier: GPL-3.0-or-later
 * Route A page adapter. See ui_page.h for the proven fields and their bounds.
 */
#include "ui_page.h"
#include "object_bytes.h"

#include <stddef.h>

/* Compile-time shape checks against the stock layout. */
typedef char ep5_ui_page_record_is_44[sizeof(struct ep5_ui_page_record) ==
                                      EP5_UI_PAGE_RECORD_BYTES ? 1 : -1];
typedef char ep5_ui_page_table_has_stock_descriptor[
    offsetof(struct ep5_ui_page_table, records) == 0 &&
    offsetof(struct ep5_ui_page_table, setting_id) == 4 &&
    offsetof(struct ep5_ui_page_table, count) == 6 ? 1 : -1];
/* The page assembly issues one 32-bit read at the record base. */
typedef char ep5_ui_page_records_are_word_aligned[
    offsetof(struct ep5_ui_page_table, records_data) % 4 == 0 ? 1 : -1];

static void put16(uint8_t *base, unsigned offset, uint16_t value)
{
    base[offset] = (uint8_t)(value & 0xffu);
    base[offset + 1u] = (uint8_t)(value >> 8);
}

int ep5_ui_page_build(const struct ep5_camera_ui_page *page,
                      const uint8_t *stock_records,
                      struct ep5_ui_page_table *out, uint32_t records_address)
{
    if (!page || !stock_records || !out ||
        page->count > EP5_UI_PAGE_ROWS || !records_address)
        goto reject;
    if (page->page != EP5_UI_ROOT && page->page != EP5_UI_LUT &&
        page->page != EP5_UI_FILM && page->page != EP5_UI_PLUGINS &&
        page->page != EP5_UI_STATUS)
        goto reject;
    if (page->cursor >= page->count && page->count)
        goto reject;

    ep5_zero_bytes(out, sizeof *out);
    out->records = records_address;
    out->setting_id = EP5_UI_PAGE_SETTING_ID;
    out->count = page->count;
    if (!page->count)
        return 1; /* an empty page draws the empty stock page, not a guess */

    /* Every row the snapshot publishes is selectable; the stock navigation and
     * the page assembly only agree on the exact values 0 and 1. */
    const unsigned cursor = page->cursor;
    for (unsigned row = 0; row <= page->count && row < EP5_UI_PAGE_ROWS; row++)
        out->available[row] = row < page->count ? 1u : 0u;

    /* Stock records verbatim: no field of the 44-byte record is invented,
     * reordered or overridden. See ui_page.h for the disproved alternatives. */
    ep5_copy_bytes(out->records_data, stock_records,
                   (size_t)page->count * EP5_UI_PAGE_RECORD_BYTES);
    for (unsigned row = page->count; row < EP5_UI_PAGE_ROWS; row++)
        ep5_zero_bytes(&out->records_data[row], EP5_UI_PAGE_RECORD_BYTES);

    const unsigned rank = cursor; /* all published rows are available */
    const unsigned first = (rank / EP5_UI_PAGE_VISIBLE_ROWS) * EP5_UI_PAGE_VISIBLE_ROWS;
    put16(out->payload, 0, (uint16_t)(cursor + 1u));
    put16(out->payload, 2, out->records_data[cursor].carry);
    /* +12 is the one page byte the stock assembly writes without a proven
     * meaning; every stock page built in the model carries the constant 1, so
     * the adapter reproduces the observed value instead of inventing one. */
    put16(out->payload, 12, 1);
    put16(out->payload, 14, (uint16_t)(rank / EP5_UI_PAGE_VISIBLE_ROWS));
    for (unsigned pos = 0; pos < EP5_UI_PAGE_VISIBLE_ROWS; pos++) {
        const unsigned row = first + pos;
        if (row >= page->count)
            break;
        const unsigned at = 16u + 4u * pos;
        put16(out->payload, at, row == cursor ? out->records_data[row].selected_id
                                              : out->records_data[row].normal_id);
        out->payload[at + 2u] = row == cursor ? 2u : 1u;
    }
    return 1;

reject:
    if (out)
        ep5_zero_bytes(out, sizeof *out);
    return 0;
}

uint32_t ep5_ui_page_descriptor_address(const struct ep5_ui_page_table *table)
{
    return (uint32_t)(uintptr_t)table;
}

uint32_t ep5_ui_page_available_address(const struct ep5_ui_page_table *table)
{
    return (uint32_t)(uintptr_t)table->available;
}

const uint16_t *ep5_ui_page_label(const struct ep5_camera_ui_page *page,
                                  unsigned row)
{
    if (!page || row >= page->count || row >= EP5_UI_PAGE_ROWS)
        return 0;
    return page->rows[row].label;
}

uint16_t ep5_ui_page_selection(const struct ep5_ui_page_table *table)
{
    if (!table || !table->count)
        return 0;
    return (uint16_t)(table->payload[0] | ((uint16_t)table->payload[1] << 8));
}
