/* SPDX-License-Identifier: GPL-3.0-or-later
 * W19 boot-chain meter observation for the retired ART-row language-bank
 * repoint. The mainline no longer rewrites stock ART labels; the note stays
 * zero-initialized so C:\EP5UI.STAT is no longer emitted: Ticket 07b uses the retired K slot for the QLUT Q line.
 */
#ifndef EP5_CORE_UI_ART_BANK_H
#define EP5_CORE_UI_ART_BANK_H
#include <stdint.h>

/* Observation of the last apply/restore, for the on-card record:
 * flags bit0 = base accepted, bit1 = applied, bit2 = restored. */
struct ep5_art_bank_note {
    uint8_t bank, used, flags;
};
void ep5_art_bank_note(struct ep5_art_bank_note *out);
#endif
