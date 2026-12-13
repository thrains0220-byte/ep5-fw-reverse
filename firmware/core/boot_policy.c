/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "boot_policy.h"
#include "startup.h" /* enum ep5_startup_error order; types only, no code */

static uint32_t following(uint32_t state)
{
    switch (state) {
    case EP5_UPDATE_CHECK: return EP5_VALIDATE;
    case EP5_VALIDATE: return EP5_LOAD_ADDON;
    case EP5_LOAD_ADDON: return EP5_HEALTH_CHECK;
    case EP5_HEALTH_CHECK: return EP5_RUN;
    default: return EP5_STOCK;
    }
}

static void stock(struct ep5_boot_policy *policy, uint32_t reason)
{
    policy->state = EP5_STOCK;
    policy->addons = 0;
    policy->reason = reason;
}

/* Indexed by enum ep5_startup_error, in declaration order. */
static const uint8_t failure_reason[EP5_BOOT_UNHEALTHY + 1u] = {
    EP5_REASON_NONE, EP5_REASON_MANIFEST, EP5_REASON_IO, EP5_REASON_ASSET,
    EP5_REASON_SPACE, EP5_REASON_CONFIG, EP5_REASON_MODULE, EP5_REASON_UNSUPPORTED,
    EP5_REASON_HEALTH
};
typedef char ep5_failure_reason_table[
    sizeof failure_reason == (size_t)EP5_BOOT_UNHEALTHY + 1u ? 1 : -1];

uint32_t ep5_boot_reason_for(uint32_t startup_error)
{
    return startup_error < sizeof failure_reason ? failure_reason[startup_error]
                                                 : EP5_REASON_CORE;
}

int ep5_boot_policy_begin(struct ep5_boot_policy *policy, uint32_t entry, uint32_t reset,
                          uint32_t limit)
{
    if (!policy) return 0;
    *policy = (struct ep5_boot_policy){0};
    policy->entry = entry;
    policy->reset = reset;
    policy->limit = limit ? limit : EP5_BOOT_ABORT_LIMIT_DEFAULT;
    policy->state = EP5_UPDATE_CHECK;
    policy->addons = 1;
    policy->steps = 1;
    /* The official SD and USB update entries never run add-on code and never
     * read the candidate card. Every other entry but a normal one holds STOCK
     * for the same reason: a power-on source we cannot name is not evidence of
     * a normal boot. */
    if (entry != EP5_ENTRY_NORMAL) {
        stock(policy, entry == EP5_ENTRY_UNPROVEN ? EP5_REASON_ENTRY_UNPROVEN
                                                  : EP5_REASON_UPDATE_ENTRY);
        return 0;
    }
    /* A watchdog reset is unproven: hold stock instead of re-running add-ons. */
    if (reset == EP5_RESET_WATCHDOG) {
        stock(policy, EP5_REASON_WATCHDOG_HOLD);
        return 0;
    }
    /* An unreported reset cause is also unproven, so it fails closed as well. */
    if (reset != EP5_RESET_COLD) {
        stock(policy, EP5_REASON_RESET_UNKNOWN);
        return 0;
    }
    return 1;
}

int ep5_boot_policy_open(struct ep5_boot_policy *policy, uint32_t epoch, uint32_t limit)
{
    if (!policy) return 0;
    *policy = (struct ep5_boot_policy){0};
    policy->entry = EP5_ENTRY_NORMAL;
    policy->reset = EP5_RESET_COLD;
    policy->limit = limit ? limit : EP5_BOOT_ABORT_LIMIT_DEFAULT;
    policy->state = EP5_UPDATE_CHECK;
    policy->addons = 1;
    policy->steps = 1;
    policy->epoch = epoch;
    return 1;
}

int ep5_boot_policy_step(struct ep5_boot_policy *policy, uint32_t state)
{
    if (!policy || !policy->addons || policy->state == EP5_STOCK) return 0;
    if (state != following(policy->state)) {
        ep5_boot_policy_fail(policy, EP5_REASON_ILLEGAL_STEP);
        return 0;
    }
    policy->state = state;
    if (!policy->steps) return 0;
    ++policy->steps;
    if (state == EP5_RUN) ep5_boot_policy_healthy(policy);
    return 1;
}

void ep5_boot_policy_fail(struct ep5_boot_policy *policy, uint32_t reason)
{
    if (!policy) return;
    if (policy->abnormal != UINT32_MAX) ++policy->abnormal;
    stock(policy, reason);
}

int ep5_boot_policy_recheck(struct ep5_boot_policy *policy, uint32_t entry, uint32_t reset)
{
    /* Only tighten. A record that already holds STOCK keeps its first reason, a
     * caller that has lost its normal entry cannot re-arm inside this boot, and a
     * later reset cause can only ever add a hold - it can never replace a recorded
     * abnormal cause with a cold start. */
    if (!policy || !policy->addons) return 0;
    if (entry != EP5_ENTRY_NORMAL) {
        policy->entry = entry;
        stock(policy, EP5_REASON_ENTRY_UNPROVEN);
        return 0;
    }
    if (policy->reset != EP5_RESET_COLD) {
        /* A recorded abnormal cause is never relaxed, not even by a caller that now
         * reports a cold start: the hold it already implies is kept. */
        stock(policy, policy->reset == EP5_RESET_WATCHDOG ? EP5_REASON_WATCHDOG_HOLD
                                                         : EP5_REASON_RESET_UNKNOWN);
        return 0;
    }
    if (reset != EP5_RESET_COLD) {
        policy->reset = reset;
        stock(policy, reset == EP5_RESET_WATCHDOG ? EP5_REASON_WATCHDOG_HOLD
                                                  : EP5_REASON_RESET_UNKNOWN);
        return 0;
    }
    return 1;
}

int ep5_boot_policy_advance(struct ep5_boot_policy *policy, uint32_t state)
{
    if (!policy || !policy->addons || policy->state == EP5_STOCK) return 0;
    /* The enumerators are in machine order, so walking one enumerator at a time
     * cannot skip VALIDATE, LOAD_ADDON or HEALTH_CHECK. */
    if (state <= policy->state || state > EP5_RUN) return state == policy->state;
    while (policy->state != state)
        if (!ep5_boot_policy_step(policy, policy->state + 1u)) return 0;
    return 1;
}

void ep5_boot_policy_healthy(struct ep5_boot_policy *policy)
{
    if (policy) policy->abnormal = 0;
}

int ep5_boot_policy_addons(const struct ep5_boot_policy *policy)
{
    return policy && policy->addons;
}

int ep5_boot_policy_rearm(struct ep5_boot_policy *policy)
{
    if (!policy || policy->state != EP5_STOCK) return 0;
    /* The entry and reset cause are properties of this boot, so a hold caused by
     * either one can never be re-armed inside the same boot. */
    if (policy->entry != EP5_ENTRY_NORMAL) {
        policy->reason = policy->entry == EP5_ENTRY_UNPROVEN ? EP5_REASON_ENTRY_UNPROVEN
                                                            : EP5_REASON_UPDATE_ENTRY;
        return 0;
    }
    if (policy->reset != EP5_RESET_COLD) {
        policy->reason = policy->reset == EP5_RESET_WATCHDOG ? EP5_REASON_WATCHDOG_HOLD
                                                             : EP5_REASON_RESET_UNKNOWN;
        return 0;
    }
    /* The streak is kept across attempts: the limit is a session property. */
    if (policy->abnormal >= policy->limit) {
        policy->reason = EP5_REASON_ABORT_LIMIT;
        return 0;
    }
    policy->state = EP5_UPDATE_CHECK;
    policy->addons = 1;
    policy->reason = EP5_REASON_NONE;
    ++policy->steps;
    return 1;
}

int ep5_boot_policy_test_once(struct ep5_boot_policy *policy)
{
    /* No mount epoch means no operator decision to run a test payload. */
    if (!policy || !policy->addons || !policy->epoch || policy->test_consumed) return 0;
    /* Claimed before the payload runs, so a crash mid-run cannot re-run it. */
    policy->test_consumed = 1;
    return 1;
}

void ep5_boot_policy_media(struct ep5_boot_policy *policy, uint32_t epoch)
{
    if (!policy || !epoch || policy->epoch == epoch) return;
    policy->epoch = epoch;
    policy->test_consumed = 0;
}
