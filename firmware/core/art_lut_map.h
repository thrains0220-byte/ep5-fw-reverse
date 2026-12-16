/* SPDX-License-Identifier: GPL-3.0-or-later
 * W20: compile-time ART-entry -> LUT slot map.
 *
 * The delivered image renames three ART language-table entries in place:
 *   id 69/602  (Pin Hole, plain/icon)      -> LUT1
 *   id 68/598  (Soft Focus, plain/icon)    -> LUT2
 *   id 62/583  (Dramatic Tone, plain/icon) -> LUT3
 *
 * Each renamed entry selects one product LUT slot (1..3).  The table below is
 * the one source of truth mirrored by tools/rename_art_entries.py and by the
 * test suite.  It also records the existing EP5LUT/INDEX.EP5 factory look slot
 * (1-based) whose asset is reused unchanged:
 *   LUT1 -> pin-hole-i (mode 105, variant 1) -> slot 6 (L0000006.LUT / Reala)
 *   LUT2 -> soft-focus-i (mode 101, variant 1) -> slot 2 (L0000002.LUT / Astia)
 *   LUT3 -> dramatic-tone-i (mode 109, variant 1) -> slot 12 (L0000012.LUT / Gold)
 * No new effect kernel is introduced.
 */
#ifndef EP5_CORE_ART_LUT_MAP_H
#define EP5_CORE_ART_LUT_MAP_H
#include <stdint.h>

#define EP5_ART_LUT_SLOTS 3u
#define EP5_ART_LUT_NONE 0u

struct ep5_art_lut_route {
    const char *label;       /* display label written into the language table */
    uint16_t plain_id;       /* language-table id, plain list */
    uint16_t icon_id;        /* language-table id, icon list (@Axxx@ prefix kept) */
    uint16_t packet_mode;    /* ART packet+6 mode, primary */
    uint16_t packet_mode_alt;/* second mode for the same entry, 0 when absent */
    uint16_t picture_mode;   /* settings+17471 value */
    uint8_t variant;         /* settings+18147 variant for picture_mode */
    uint8_t slot;            /* product LUT slot 1..EP5_ART_LUT_SLOTS */
    uint8_t look_slot;       /* existing 1-based EP5LUT/INDEX.EP5 look slot */
    uint8_t reserved;
};

/* Returns the compile-time route for slot 1..3, or NULL. */
const struct ep5_art_lut_route *ep5_art_lut_route(uint8_t slot);

/* Language entry id (plain or icon) -> product LUT slot 1..3, 0 if unmapped. */
uint8_t ep5_art_lut_slot_for_entry(uint16_t entry_id);

/* ART packet+6 mode -> product LUT slot 1..3, 0 if not a renamed carrier. */
uint8_t ep5_art_lut_slot_for_mode(uint16_t art_filter);

/* settings[17471] picture_mode + settings[18147] variant -> slot 1..3, 0 else. */
uint8_t ep5_art_lut_slot_for_picture(uint16_t picture_mode, uint8_t variant);

#endif
