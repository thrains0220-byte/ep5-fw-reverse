/* SPDX-License-Identifier: GPL-3.0-or-later
 * W18 ART-row bridge implementation. See camera_ui_art.h for the proven pieces.
 *
 * Nothing here formats text, owns a font, or touches a pixel: the stock ART
 * renderer draws the rows and the stock text engine resolves the labels.
 */
#include "camera_ui_art.h"
#include "object_bytes.h"

#include <stddef.h>

/* Proven absolute addresses (MAIN, pinned 0x7e101020 image). */
#define EP5_ART_RECORDS      0x7EDF7908u /* stock 13 x 44-byte row records (ROM) */
#define EP5_ART_SLOT_READ    0x7EA13B47u /* update service: read(id, bytes, buffer) */
#define EP5_ART_SLOT_PUBLISH 0x7EA13B5Fu /* update service: publish(id, bytes, buffer, notify) */
#define EP5_ART_BANK_SELECT  0x602B7730u /* current language bank (byte) */
#define EP5_ART_BANK_TABLE   0x602BE06Cu /* 8 x u32 bank base pointers */

#define EP5_ART_SLOT_ID EP5_UI_PAGE_UPDATE_ID

typedef int (*ep5_art_read_fn)(uint32_t id, uint32_t bytes, void *buffer);
typedef int (*ep5_art_publish_fn)(uint32_t id, uint32_t bytes, const void *buffer,
                                  uint32_t notify);

const uint8_t *ep5_art_bridge_stock_records(void)
{
    return (const uint8_t *)(uintptr_t)EP5_ART_RECORDS;
}

int ep5_art_bridge_enabled(void)
{
    return EP5_CAMERA_UI_ART_ENABLE ? 1 : 0;
}

int ep5_art_bridge_active(const struct ep5_art_bridge *bridge)
{
    return bridge && bridge->active ? 1 : 0;
}

/* The language bank is filled by the boot resource loader, so it is zero until
 * the loader has run. A zero or unaligned base means "not ready yet": the
 * bridge must not patch a table it cannot describe. */
static uint32_t bank_base(uint8_t *slot)
{
    volatile uint8_t *select = (volatile uint8_t *)(uintptr_t)EP5_ART_BANK_SELECT;
    volatile uint32_t *table = (volatile uint32_t *)(uintptr_t)EP5_ART_BANK_TABLE;
    uint8_t bank = *select;
    if (bank > 7u)
        return 0;
    uint32_t base = table[bank & 7u];
    if (!base || (base & 3u))
        return 0;
    if (slot)
        *slot = bank;
    return base;
}

static int stock_read(uint8_t *out)
{
    ep5_art_read_fn read = (ep5_art_read_fn)(uintptr_t)EP5_ART_SLOT_READ;
    return read(EP5_ART_SLOT_ID, EP5_UI_PAGE_PAYLOAD_BYTES, out) != 0;
}

static int stock_publish(const uint8_t *payload)
{
    ep5_art_publish_fn publish = (ep5_art_publish_fn)(uintptr_t)EP5_ART_SLOT_PUBLISH;
    return publish(EP5_ART_SLOT_ID, EP5_UI_PAGE_PAYLOAD_BYTES, payload, 1) != 0;
}

static void copy_label(uint16_t *out, const uint16_t *in)
{
    unsigned i;
    for (i = 0; i + 1u < EP5_UI_LABEL_UNITS && in[i]; i++)
        out[i] = in[i];
    out[i] = 0;
}

static void restore(struct ep5_art_bridge *bridge)
{
    if (!bridge->active)
        return;
    if (bridge->base) {
        volatile uint32_t *entries = (volatile uint32_t *)(uintptr_t)bridge->base;
        unsigned i;
        for (i = 0; i < bridge->rows; i++) {
            if (!bridge->id[i])
                continue;
            entries[bridge->id[i]] = bridge->saved_entry[i];
            bridge->id[i] = 0;
        }
    }
    if (bridge->rows)
        (void)stock_publish(bridge->stock_payload);
    bridge->active = 0;
    bridge->rows = 0;
}

void ep5_art_bridge_hide(struct ep5_art_bridge *bridge)
{
    if (bridge)
        restore(bridge);
}

int ep5_art_bridge_show(struct ep5_art_bridge *bridge, const struct ep5_camera_ui_page *page)
{
    if (!bridge || !page || !ep5_art_bridge_enabled())
        return 0;
    /* A closed, empty or out-of-range page never reaches the screen. */
    if (page->page == EP5_UI_CLOSED || !page->count || page->cursor >= page->count)
        return 0;
    if (page->count > EP5_UI_PAGE_ROWS)
        return 0;

    uint8_t bank;
    uint32_t base = bank_base(&bank);
    if (!base)
        return 0;

    /* The stock records are copied verbatim; the adapter overrides nothing in
     * them and rejects a page it cannot build (it zeroes the table). */
    if (!ep5_ui_page_build(page, ep5_art_bridge_stock_records(), &bridge->table,
                           (uint32_t)(uintptr_t)bridge->table.records_data))
        return 0;

    /* A re-sync (cursor moved) first puts the stock payload back, so the
     * snapshot below is always the stock page and never our own copy. */
    if (bridge->active)
        restore(bridge);

    /* Snapshot the stock payload: it is the only way back to the stock page
     * without re-running the stock assembly. */
    uint8_t previous[EP5_UI_PAGE_PAYLOAD_BYTES];
    if (!stock_read(previous))
        return 0;
    ep5_copy_bytes(bridge->stock_payload, previous, sizeof previous);

    /* Publish our page, then point the visible row ids at our labels. */
    if (!stock_publish(bridge->table.payload))
        return 0;

    volatile uint32_t *entries = (volatile uint32_t *)(uintptr_t)base;
    const unsigned first = (page->cursor / EP5_UI_PAGE_VISIBLE_ROWS) * EP5_UI_PAGE_VISIBLE_ROWS;
    unsigned rows = 0;
    unsigned i;
    for (i = 0; i < EP5_ART_BRIDGE_ROWS; i++) {
        const unsigned at = 16u + 4u * i;
        uint16_t id = (uint16_t)(bridge->table.payload[at] |
                                 ((uint16_t)bridge->table.payload[at + 1u] << 8));
        if (!id)
            break;
        if (id >= EP5_ART_BRIDGE_ID_LIMIT) {
            restore(bridge);
            return 0;
        }
        /* Two rows naming one id would draw one label twice: refuse instead. */
        unsigned k;
        for (k = 0; k < rows; k++) {
            if (bridge->id[k] == id) {
                restore(bridge);
                return 0;
            }
        }
        copy_label(bridge->label[rows], page->rows[first + i].label);
        bridge->id[rows] = id;
        bridge->saved_entry[rows] = entries[id];
        entries[id] = (uint32_t)(uintptr_t)bridge->label[rows];
        rows++;
    }
    if (!rows) {
        restore(bridge);
        return 0;
    }
    bridge->rows = (uint8_t)rows;
    bridge->base = base;
    bridge->bank = bank;
    bridge->active = 1;
    return 1;
}
