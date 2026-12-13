/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_STAGE1_H
#define EP5_CORE_STAGE1_H
#include "boot_policy.h"

/* Stage1 boot decision surface. The platform reports how this boot was entered
 * and why the CPU started; before that notice the loader holds STOCK and never
 * touches the card, so a missing notice cannot run add-on code by accident.
 *
 * The stock SD/USB update entries must call this with EP5_ENTRY_SD_UPDATE or
 * EP5_ENTRY_USB_UPDATE (or simply never call ep5_core_file_tick) so that the
 * candidate card is not read during an update. Reading the true entry and reset
 * cause from the camera is not proven yet; see docs/EP5_BOOT_POLICY.md. */
void ep5_core_boot_notice(uint32_t entry, uint32_t reset, uint32_t limit);
/* Structured, read-only fallback record: state, reason, entry, reset, streak. */
extern struct ep5_boot_policy ep5_core_boot_record;
#endif
