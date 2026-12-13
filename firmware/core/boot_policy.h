/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_BOOT_POLICY_H
#define EP5_CORE_BOOT_POLICY_H
#include <stdint.h>

/* Explicit boot state machine, one instance per binary that can decide to run
 * add-on code (Stage1 loader and card core):
 *
 *   STOCK <-> UPDATE_CHECK -> VALIDATE -> LOAD_ADDON -> HEALTH_CHECK -> RUN
 *
 * Only forward, one step at a time. Every failure records a reason and returns
 * to STOCK, where the original firmware capture path is the only path. STOCK is
 * reachable from every state; RUN is unreachable unless every earlier step
 * succeeded. Nothing here writes storage: ABI v1 has no write or delete
 * primitive, so the record and the streak are session-scoped (see
 * docs/EP5_BOOT_POLICY.md for what stays blocked). */
enum ep5_boot_state {
    EP5_STOCK, EP5_UPDATE_CHECK, EP5_VALIDATE, EP5_LOAD_ADDON,
    EP5_HEALTH_CHECK, EP5_RUN
};
/* How this boot was entered. The platform supplies it; nothing here guesses it
 * from a filename, a version string or a prefix signature. EP5_ENTRY_UNPROVEN is
 * a power-on source the platform can recognise but not name, and it holds STOCK
 * exactly like the two update entries. */
enum ep5_boot_entry {
    EP5_ENTRY_NORMAL, EP5_ENTRY_SD_UPDATE, EP5_ENTRY_USB_UPDATE, EP5_ENTRY_UNPROVEN
};
/* Why the CPU started. Anything but a proven cold start holds STOCK, because a
 * watchdog reset is not proven safe for add-on code. */
enum ep5_boot_reset { EP5_RESET_COLD, EP5_RESET_WATCHDOG, EP5_RESET_UNKNOWN };
enum ep5_boot_reason {
    EP5_REASON_NONE, EP5_REASON_UPDATE_ENTRY, EP5_REASON_WATCHDOG_HOLD,
    EP5_REASON_RESET_UNKNOWN, EP5_REASON_ABORT_LIMIT, EP5_REASON_CORE, EP5_REASON_IO,
    EP5_REASON_MANIFEST, EP5_REASON_ASSET, EP5_REASON_SPACE, EP5_REASON_CONFIG,
    EP5_REASON_MODULE, EP5_REASON_UNSUPPORTED, EP5_REASON_HEALTH, EP5_REASON_ILLEGAL_STEP,
    EP5_REASON_ENTRY_UNPROVEN
};
#define EP5_BOOT_ABORT_LIMIT_DEFAULT 3u
/* One-shot test payload: a LIST.TXT row with this module basename executes at
 * most once per mount epoch and is dropped afterwards, so the next attempt runs
 * the formal payload (or stock when no other row remains). */
#define EP5_BOOT_TEST_MODULE "TEST.E5P"

struct ep5_boot_policy {
    uint32_t state, reason, entry, reset;
    uint32_t abnormal, limit, addons, epoch, test_consumed, steps;
};

/* 1 = add-on code may run, 0 = stock only. Deterministic for the same inputs. */
int ep5_boot_policy_begin(struct ep5_boot_policy *, uint32_t entry, uint32_t reset,
                          uint32_t limit);
/* Card-core entry. The loader already enforced the update-entry and reset holds
 * before it loaded us, so this instance only decides load/health/streak and the
 * one-shot test payload for this mount epoch. */
int ep5_boot_policy_open(struct ep5_boot_policy *, uint32_t epoch, uint32_t limit);
/* Advance exactly one legal step; anything else is a recorded illegal step. */
int ep5_boot_policy_step(struct ep5_boot_policy *, uint32_t state);
/* Advance through every intermediate legal step up to `state`. The enumerators
 * above are in machine order, so this cannot skip a check. */
int ep5_boot_policy_advance(struct ep5_boot_policy *, uint32_t state);
/* Fallback: record the reason, increment the streak and land in STOCK. */
void ep5_boot_policy_fail(struct ep5_boot_policy *, uint32_t reason);
/* Late entry evidence: while the loader is still armed, hold STOCK when the
 * platform can no longer vouch for a normal entry. It never re-arms, never
 * touches the streak and never rewrites a record that is already held. */
int ep5_boot_policy_recheck(struct ep5_boot_policy *, uint32_t entry, uint32_t reset);
/* A completed RUN proves this session healthy and clears the streak. */
void ep5_boot_policy_healthy(struct ep5_boot_policy *);
int ep5_boot_policy_addons(const struct ep5_boot_policy *);
/* Re-arm one attempt after STOCK. Refused once the streak reaches the limit. */
int ep5_boot_policy_rearm(struct ep5_boot_policy *);
/* 1 only for the first admitted attempt in this mount epoch. */
int ep5_boot_policy_test_once(struct ep5_boot_policy *);
/* A new non-zero mount epoch re-arms the one-shot test payload. */
void ep5_boot_policy_media(struct ep5_boot_policy *, uint32_t epoch);
/* Map an enum ep5_startup_error value (declaration order) onto a reason. A card
 * read/close/tell failure therefore stays distinguishable from a bad core image
 * in the structured record. Out-of-range values fall back to EP5_REASON_CORE. */
uint32_t ep5_boot_reason_for(uint32_t startup_error);

#endif
