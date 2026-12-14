/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_STAGE1_H
#define EP5_CORE_STAGE1_H
#include "boot_policy.h"

/* Stage1 boot decision surface. The platform reports how this boot was entered
 * and why the CPU started; once the notice says STOCK the loader never touches
 * the card, so a held boot cannot run add-on code.
 *
 * WIRING STATUS: THIS API HAS A PRODUCTION CALLER. `ep5_core_boot_probe()` is
 * called from the first instruction of the shipped `_ep5_file_entry` veneer
 * (firmware/core/native_veneers.S), which is the only hook through which Stage1
 * can ever reach the card. The probe derives both arguments from the exact stock
 * image (firmware/core/boot_status.c) instead of taking them from a caller:
 *
 *   entry <- stock power-on factor at 0x60523a04 (only the stock default
 *            0x01000001 counts as a normal entry)
 *   reset <- stock boot status word at 0x8900 (watchdog bit, other abnormal
 *            bits, or an all-clear word)
 *
 * What is still unproven is the camera side: whether the stock boot path
 * publishes the factor before the first FILEFGND tick, and whether the status
 * word really latches a reset cause across a watchdog reset. See
 * docs/EP5_BOOT_POLICY.md section 3 and section 8. */
void ep5_core_boot_notice(uint32_t entry, uint32_t reset, uint32_t limit);
/* Production entry: idempotent, reads the stock status sources and gives the
 * notice once. Called before any EP5 file I/O, patch execution or plug-in load. */
void ep5_core_boot_probe(void);
/* Structured, read-only fallback record: state, reason, entry, reset, streak. */
extern struct ep5_boot_policy ep5_core_boot_record;
/* W19: put the five stock ART row-label bank entries back and re-arm the apply.
 * Called from the release hook (focus lost, half shutter, playback, power) and
 * while a capture owns the frame, so a shot never runs with our text in the
 * stock language bank. The next file tick re-applies it. No file I/O. */
void ep5_core_art_bank_restore(void);
#endif
