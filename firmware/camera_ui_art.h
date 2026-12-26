/* SPDX-License-Identifier: GPL-3.0-or-later
 * W18 ART-row bridge: show the camera UI as the stock ART settings page.
 *
 * What it uses, and why each piece is already proven:
 *
 *   slot 58 payload (188 B)   the stock ART view reads it into its own object
 *                             0x7eaa0c58 (W17); our 188-byte payload writer is
 *                             model-identical to the stock page assembly (W14).
 *   update service 0x7ea13b5f the only stock publisher of slot 58; the model
 *                             runs lock/copy/dirty/unlock/notify for it (W14).
 *   update service 0x7ea13b47 the matching reader, used here to snapshot the
 *                             stock payload so closing restores it verbatim.
 *   RAM bank select 0x602b7730 + table 0x602be06c
 *                             the id -> UTF-16 pointer stage the row renderer
 *                             resolves on BOTH of its text branches (W18); the
 *                             model draws our label through it (W16/W17).
 *   row record table 0x7edf7908
 *                             the stock 44-byte records the page assembly reads;
 *                             copied verbatim, never authored by us (W14).
 *
 * The bridge is fail-closed in this order: it does nothing unless every
 * precondition holds, snapshots the stock payload before touching slot 58, and
 * undoes everything (banks, payload) on any failed step, so the caller can keep
 * the stock ART page and stock key semantics.
 */
#ifndef EP5_CAMERA_UI_ART_H
#define EP5_CAMERA_UI_ART_H

#include <stdint.h>
#include "camera_ui.h"
#include "ui_page.h"

/* Build-time switch. 1 = the wired bridge, 0 = the module is linked but the ART
 * page is never touched (a pure-stock build for A/B camera trials).
 *
 * W20 sync (2026-12-27): the bridge is off by default. The 12-27 main path owns
 * the menu and reads the card configuration in the background through its own
 * independent service, so the default build must not publish slot 58 or rewrite
 * the stock language bank. Set to 1 only for an explicit ART-row experiment. */
#ifndef EP5_CAMERA_UI_ART_ENABLE
#define EP5_CAMERA_UI_ART_ENABLE 0
#endif

#define EP5_ART_BRIDGE_ROWS EP5_UI_PAGE_VISIBLE_ROWS
#define EP5_ART_BRIDGE_ID_LIMIT 0x4000u /* a 16K-entry bank table is already 64 KiB */

struct ep5_art_bridge {
    struct ep5_ui_page_table table;                      /* descriptor + 188 B payload */
    uint8_t stock_payload[EP5_UI_PAGE_PAYLOAD_BYTES];    /* snapshot for the restore */
    uint32_t saved_entry[EP5_ART_BRIDGE_ROWS];           /* bank entries we rewrite */
    uint16_t label[EP5_ART_BRIDGE_ROWS][EP5_UI_LABEL_UNITS];
    uint16_t id[EP5_ART_BRIDGE_ROWS];
    uint32_t base;                 /* bank base the entries were taken from */
    uint8_t rows, active, bank;
};

/* Enabled at build time and not yet active. */
int ep5_art_bridge_enabled(void);

/* Publish one page snapshot to slot 58 and repoint the row ids' bank entries at
 * our labels. Returns 1 only when the page is on screen (published and patched);
 * every rejected or failed step leaves slot 58 and the bank table as found. */
int ep5_art_bridge_show(struct ep5_art_bridge *bridge, const struct ep5_camera_ui_page *page);

/* Put the stock payload and the rewritten bank entries back. Safe to repeat. */
void ep5_art_bridge_hide(struct ep5_art_bridge *bridge);

int ep5_art_bridge_active(const struct ep5_art_bridge *bridge);

/* The stock record table the page assembly reads (44-byte rows, ROM). */
const uint8_t *ep5_art_bridge_stock_records(void);

#endif
