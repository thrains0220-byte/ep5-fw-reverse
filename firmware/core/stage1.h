/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_STAGE1_H
#define EP5_CORE_STAGE1_H
#include "boot_policy.h"

/* Stage1 boot decision surface. The platform reports how this boot was entered
 * and why the CPU started; once the notice says STOCK the loader never touches
 * the card, so a held boot cannot run add-on code.
 *
 * STATUS: DORMANT IN THE SHIPPED IMAGE. No production caller exists yet, and the
 * patch table has no site that would supply one. Until a byte-verified entry
 * point and a reset-cause source exist (both blocked), the loader behaves
 * exactly like W4 when nobody calls this; the update-entry bypass, the watchdog
 * hold and the unknown-reset hold are proven in fixtures/model only. See
 * docs/EP5_BOOT_POLICY.md section 3.
 *
 * The stock SD/USB update entries must call this with EP5_ENTRY_SD_UPDATE or
 * EP5_ENTRY_USB_UPDATE (or simply never call ep5_core_file_tick) so that the
 * candidate card is not read during an update. Reading the true entry and reset
 * cause from the camera is not proven yet; see docs/EP5_BOOT_POLICY.md. */
void ep5_core_boot_notice(uint32_t entry, uint32_t reset, uint32_t limit);
/* Structured, read-only fallback record: state, reason, entry, reset, streak. */
extern struct ep5_boot_policy ep5_core_boot_record;
#endif
