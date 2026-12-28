/* SPDX-License-Identifier: GPL-3.0-or-later
 * W19 boot-chain meter observation. The stock language bank is never patched
 * on the mainline after the ART-row experiment was retired, so the note stays
 * at its zero state.
 */
#include "ui_art_bank.h"

static struct ep5_art_bank_note note;

void ep5_art_bank_note(struct ep5_art_bank_note *out)
{
    if (out)
        *out = note;
}
