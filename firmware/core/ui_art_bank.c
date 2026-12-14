/* SPDX-License-Identifier: GPL-3.0-or-later
 * W19 bank-entry repoint. See ui_art_bank.h for the proven addresses.
 */
#include "ui_art_bank.h"

#define EP5_ART_RECORDS 0x7EDF7908u /* stock 13 x 44-byte row records (ROM) */
#define EP5_ART_BANK_SELECT 0x602B7730u
#define EP5_ART_BANK_TABLE 0x602BE06Cu
#define EP5_ART_ID_LIMIT 0x4000u

/* The five labels of the UI root page, as UTF-16. They live in Stage1's own
 * image, so the pointer the bank hands the stock renderer stays valid. */
static const uint16_t labels[EP5_ART_BANK_ROWS][8] = {
    {'L', 'U', 'T', 0x98ce, 0x683c, 0},
    {'F', 'i', 'l', 'm', 0x80f6, 0x7247, 0},
    {0x63d2, 0x4ef6, 0},
    {'O', 'f', 'f', 0},
    {0x72b6, 0x6001, 0},
};

static struct ep5_art_bank_note note;

void ep5_art_bank_note(struct ep5_art_bank_note *out)
{
    if (out)
        *out = note;
}

int ep5_art_bank_active(const struct ep5_art_bank *bank)
{
    return bank && bank->active ? 1 : 0;
}

int ep5_art_bank_apply(struct ep5_art_bank *bank)
{
    volatile const uint16_t *records = (volatile const uint16_t *)(uintptr_t)EP5_ART_RECORDS;
    volatile uint8_t *select = (volatile uint8_t *)(uintptr_t)EP5_ART_BANK_SELECT;
    volatile uint32_t *table = (volatile uint32_t *)(uintptr_t)EP5_ART_BANK_TABLE;
    uint8_t bank_byte;
    uint32_t base;
    unsigned used = 0, row;

    if (!bank || bank->active)
        return bank && bank->active;
    /* The record buffer is written by the resource loader; a zero bank select
     * byte or a zero/unaligned base means it has not run yet. */
    bank_byte = *select;
    base = bank_byte <= 7u ? table[bank_byte] : 0u;
    bank->bank = bank_byte;
    note.bank = bank_byte;
    note.flags = 0;
    if (!base || (base & 3u))
        return 0;
    note.flags = 1;
    for (row = 0; row < EP5_ART_BANK_ROWS; ++row) {
        const unsigned at = (44u * row) / 2u;
        for (unsigned k = 0; k < 2u; ++k) {
            uint16_t id = records[at + 3u + k]; /* +6 unselected, +8 selected */
            unsigned j;
            if (!id || id >= EP5_ART_ID_LIMIT)
                goto reject;
            for (j = 0; j < used; ++j)
                if (bank->id[j] == id)
                    goto reject;
            bank->id[used] = id;
            bank->saved[used] = ((volatile uint32_t *)(uintptr_t)base)[id];
            ++used;
        }
    }
    bank->base = base;
    bank->used = (uint8_t)used;
    bank->active = 1;
    bank->state = 1;
    for (unsigned j = 0; j < used; ++j) {
        const uint32_t label = (uint32_t)(uintptr_t)labels[j / 2u];
        ((volatile uint32_t *)(uintptr_t)base)[bank->id[j]] = label;
        note.id[j] = bank->id[j];
    }
    while (used < EP5_ART_BANK_ENTRIES)
        note.id[used++] = 0;
    note.used = bank->used;
    note.flags = 1u | 2u;
    return 1;

reject:
    /* Nothing has been written yet: the loop only reads until it is done. */
    bank->used = 0;
    while (used < EP5_ART_BANK_ENTRIES)
        note.id[used++] = 0;
    note.used = 0;
    return 0;
}

void ep5_art_bank_restore(struct ep5_art_bank *bank)
{
    if (!bank)
        return;
    if (bank->active) {
        volatile uint32_t *entries = (volatile uint32_t *)(uintptr_t)bank->base;
        for (unsigned j = 0; j < bank->used; ++j) {
            if (!bank->id[j])
                continue;
            entries[bank->id[j]] = bank->saved[j];
            bank->id[j] = 0;
        }
        bank->active = 0;
        bank->used = 0;
        note.used = 0;
        note.flags = 1u | 4u;
    }
    bank->state = 0; /* a restore re-arms the retry */
}
