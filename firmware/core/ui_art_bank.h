/* SPDX-License-Identifier: GPL-3.0-or-later
 * W19: make the stock ART list show our five labels without publishing a page.
 *
 * W17 proved the row renderer resolves each visible row id through the runtime
 * language bank on every draw (row draw 0x7ea45a5c -> text entry 0x7ea1b100 or
 * 0x7ea1bd84, both after the resolver 0x7ea238e1 which reads the select byte
 * 0x602b7730 and the bank table 0x602be06c). The ART view therefore does not
 * have to re-read slot 58, and no descriptor or 188-byte page has to be built:
 * repointing the bank entries of the ids the stock list already uses is enough
 * for the next frame to draw our text.
 *
 * The ids are read from the stock 44-byte page records at 0x7edf7908 (W14), the
 * same table the stock page assembly copies: for each of the first five rows the
 * unselected id is +6 and the selected id is +8, so both states are covered.
 *
 * This runs in Stage1: it is written into MAIN and always executes, so it does
 * not depend on CORE.BIN loading or on the camera-UI service starting.
 *
 * Fail-closed: a select byte above 7, a zero or unaligned bank base, an id of 0
 * or >= 0x4000, or two rows naming one id leaves slot 58, the bank table and
 * every resource untouched.
 */
#ifndef EP5_CORE_UI_ART_BANK_H
#define EP5_CORE_UI_ART_BANK_H
#include <stdint.h>

/* Build-time switch. 0 (default, W20 sync) keeps the stock language bank
 * untouched: the 12-27 main path owns the menu and the row labels stay stock.
 * 1 enables the five-row bank repoint for an explicit ART-row experiment. */
#ifndef EP5_UI_ART_BANK_ENABLE
#define EP5_UI_ART_BANK_ENABLE 0
#endif

#define EP5_ART_BANK_ROWS 5u                    /* the visible stock rows we rename */
#define EP5_ART_BANK_ENTRIES (EP5_ART_BANK_ROWS * 2u) /* unselected + selected id */

struct ep5_art_bank {
    uint32_t saved[EP5_ART_BANK_ENTRIES]; /* bank entries as found */
    uint16_t id[EP5_ART_BANK_ENTRIES];    /* ids we repointed */
    uint32_t base;                        /* bank base the entries came from */
    uint8_t used, active, bank, state;    /* state: 0 = retry, 1 = applied, 2 = stopped */
};

/* Point the first five stock ART row ids at our labels. Returns 1 when the
 * entries are ours, 0 when anything did not hold (nothing was left changed).
 * Safe to call every file tick until it succeeds. */
int ep5_art_bank_apply(struct ep5_art_bank *bank);

/* Put every saved entry back. Safe to repeat; a restore re-arms `apply`. */
void ep5_art_bank_restore(struct ep5_art_bank *bank);

int ep5_art_bank_active(const struct ep5_art_bank *bank);

/* Observation of the last apply/restore, for the on-card record:
 * flags bit0 = base accepted, bit1 = applied, bit2 = restored. */
struct ep5_art_bank_note {
    uint8_t bank, used, flags;
};
void ep5_art_bank_note(struct ep5_art_bank_note *out);
#endif
