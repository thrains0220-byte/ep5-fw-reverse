/* SPDX-License-Identifier: GPL-3.0-or-later
 * W19: on-card boot-chain meter (C:\EP5UI.STAT).
 *
 * Stage1's FILEFGND tick writes it with the proven write veneer (0x7e29159b),
 * so no key or draw callback ever performs file I/O. Three fixed lines are
 * rewritten from this boot whenever a value changes, so the file cannot grow
 * without bound and only a fresh record establishes progress in this boot.
 * It is a card-root file because creating C:\EP5LUT is not a proven file
 * service operation.
 *
 * The card is not touched before the core is entered (phase RUNNING) or has
 * stopped for good (phase BAD), so the loader's own file order is unchanged
 * and a failed open or write may leave an old or incomplete record.
 *
 * Format: "<seq> <code> <field> <field> ...", every field lowercase hex.
 *   C <phase> <file_bytes> <crc_ok> <entry> <initialized> <memory>
 *       phase   enum ep5_boot_phase (12 = RUNNING, 13 = BAD_CLOSE, 14 = BAD)
 *       crc_ok  1 = RUNNING with verified payload CRC
 *   U <flags> <mount> <plugins> <pair>
 *       pair    previous completed pair sync (activation bits 8..15), else zero
 *       flags   ep5_ui_activation.flags (1 = published, 2 = running, 4 = failed)
 *   Q <status> <choice> <active> <slot> <seq_hi> <seq_lo>
 *       Ticket 07b CORE EP5QLUT hot-swap status: 0000 stock, 0002 active,
 *       0003 off, 0010 open, 0011 I/O, 0012 length, 0013 magic, 0014 version,
 *       0015 header, 0016 header CRC, 0017 fields, 0018 payload CRC,
 *       0019 matrix, 001a name, 001b tone, 001c sequence/stale; before CORE
 *       is entered the raw erased block reads ffff in every field. The retired
 *       K line (ART-row bank repoint) is no longer emitted.
 */
#ifndef EP5_CORE_UI_STAT_H
#define EP5_CORE_UI_STAT_H
#include <stdint.h>
#include "bootstrap.h"

#define EP5_UI_STAT_LINE 48u
#define EP5_UI_STAT_LINES 3u
#define EP5_UI_STAT_PATH "C:\\EP5UI.STAT"

/* Once per FILEFGND tick from stage1.c, after the boot policy gate. */
void ep5_ui_stat_tick(const struct ep5_bootstrap *boot, uint32_t probed);

/* The activation flags the core reported for this tick (owner glue). */
void ep5_ui_stat_activation(unsigned flags, unsigned mount, unsigned plugins);
#endif
