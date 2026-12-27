/* SPDX-License-Identifier: GPL-3.0-or-later
 * Minimal native-hook owner and card-core bootstrap. Without a valid core,
 * every imaging hook preserves the original firmware path. */
#include "bootstrap.h"
#include "stage1.h"
#include "boot_status.h"
#include "ui_owner.h"
#include "ui_art_bank.h"
#include "ui_stat.h"
extern void *ep5_file_open(const char *,const char *);
extern int32_t ep5_file_read(void *,uint32_t,uint32_t,void *);
/* W12: the W8-proven write veneer 0x7e29159b, same frame/argument shape as the
 * read veneer. Its message path is synchronous, so only the file task calls it. */
extern int32_t ep5_file_write(const void *,uint32_t,uint32_t,void *);
extern int32_t ep5_file_close(void *);
extern int32_t ep5_file_tell(void *);
extern int32_t ep5_file_seek(void *,int32_t,uint32_t);
extern int ep5_pool_alloc(uint32_t,void **);
extern void ep5_pool_free(void *);
extern uint32_t ep5_irq_lock(void);
extern void ep5_irq_unlock(uint32_t);
extern void ep5_instruction_sync(void),ep5_data_sync(void),ep5_art_neutral_finish(void);
extern int32_t ep5_rec_receive(uint8_t [16]);
extern int32_t ep5_rec_yield(void);
static struct ep5_bootstrap bootstrap;
#if EP5_UI_ART_BANK_ENABLE
static struct ep5_art_bank art_bank;
#endif
static uint32_t initialized,retry_ticks,noticed,probed;
/* Zero until the boot probe reports the entry and reset cause: an unreported boot
 * holds STOCK and never reads the card. */
struct ep5_boot_policy ep5_core_boot_record;

static int exec_sync(void *ctx,uint8_t *destination,size_t bytes,uint32_t base)
{
    (void)ctx;
    if(*(volatile const uint32_t *)(uintptr_t)0x8050u || !bytes ||
       base<EP5_RUNTIME_BASE||base>=EP5_ARENA_LIMIT||bytes>EP5_ARENA_LIMIT-base||
       (uintptr_t)destination!=(uintptr_t)(base+0x40000000u))return 0;
    /* Execute the original locally masked maintenance sequence. The model
     * verifies these requests and readback, not physical cache behavior. */
    ep5_instruction_sync();
    volatile const uint8_t *execution=(const uint8_t *)(uintptr_t)base;
    volatile const uint8_t *written=destination;
    for(size_t i=0;i<bytes;++i)if(execution[i]!=written[i])return 0;
    return 1;
}
const struct ep5_boot_api ep5_boot_platform={sizeof ep5_boot_platform,EP5_BOOT_ABI,EP5_PROFILE_E108_18,
    ep5_file_open,ep5_file_read,ep5_file_write,ep5_file_close,ep5_file_tell,ep5_file_seek,
    ep5_pool_alloc,ep5_pool_free,ep5_irq_lock,ep5_irq_unlock,exec_sync,
    ep5_data_sync,ep5_rec_receive,ep5_rec_yield,ep5_art_neutral_finish};
static const struct ep5_native_ops *enter(void *ctx,uint32_t entry,const struct ep5_boot_api *platform)
{(void)ctx;return ((ep5_core_start_fn)(uintptr_t)entry)(platform);}
void ep5_core_boot_notice(uint32_t entry,uint32_t reset,uint32_t limit)
{
    noticed=1;
    (void)ep5_boot_policy_begin(&ep5_core_boot_record,entry,reset,limit);
}
/* Production entry, called from the head of the FILEFGND veneer before the tick
 * that can open a file. The two arguments come from the stock image, so a boot
 * that nobody described still cannot run add-on code by accident. First call
 * wins: a later call cannot re-arm or re-describe this boot. */
void ep5_core_boot_probe(void)
{
    if(noticed)return;
    probed=1;
    ep5_core_boot_notice(ep5_boot_status_entry(),ep5_boot_status_reset(),
        EP5_BOOT_ABORT_LIMIT_DEFAULT);
}
#if EP5_UI_ART_BANK_ENABLE
void ep5_core_art_bank_restore(void)
{
    ep5_art_bank_restore(&art_bank);
}
#endif
/* Map the observed loader progress onto the policy state machine. Forward steps
 * only; a rejected step records EP5_REASON_ILLEGAL_STEP and returns to STOCK. */
static void advance(uint32_t target)
{
    if(noticed)(void)ep5_boot_policy_advance(&ep5_core_boot_record,target);
}
static void record(uint32_t reason)
{
    if(noticed)ep5_boot_policy_fail(&ep5_core_boot_record,reason);
}
void ep5_core_file_tick(void)
{
    if(*(volatile const uint32_t *)(uintptr_t)0x8050u)return;
    /* W19: repoint the stock ART list's own row-label bank entries at our five
     * labels. This is the whole display path: the stock row renderer resolves
     * the id it already has through the runtime bank on every draw, so nothing
     * is published to slot 58 and no descriptor is touched. It runs here, on the
     * file task, before the boot policy and before any core work, so a boot that
     * never loads CORE.BIN still gets the labels. Until the resource loader has
     * filled the bank the apply is a few reads and declines; a succeeded patch
     * stays applied and `ep5_core_art_bank_restore()` re-arms it.
     */
#if EP5_UI_ART_BANK_ENABLE
    if(!art_bank.state)(void)ep5_art_bank_apply(&art_bank);
#endif
    /* Official SD/USB update entries, a watchdog reset, an unknown reset cause or
     * an open abort breaker never reach this point: the card stays untouched and
     * every hook keeps the original firmware path. */
    if(noticed) {
        /* The stock boot path publishes the power-on factor once the power source
         * is known, which can happen after this session's first idle tick. While
         * no core has been entered, re-read it: a late non-normal source still
         * keeps the card untouched. A record that already holds STOCK is never
         * rewritten, so its first reason survives. */
        if(probed&&!bootstrap.ops&&ep5_boot_policy_addons(&ep5_core_boot_record))
            (void)ep5_boot_policy_recheck(&ep5_core_boot_record,ep5_boot_status_entry(),
                ep5_core_boot_record.reset);
        if(!ep5_boot_policy_addons(&ep5_core_boot_record))return;
    }
    /* W19: boot-chain meter, card I/O on this file task only and only after the
     * policy gate; it writes nothing until the core is in or stopped. */
#if EP5_PHOTO_PINHOLE_PAIR
    if(!bootstrap.ops)
#endif
        ep5_ui_stat_tick(&bootstrap,probed);
    if(!initialized) {
        const struct ep5_bootstrap_platform p={&ep5_boot_platform,
            (uint8_t *)(uintptr_t)(EP5_RUNTIME_BASE+0x40000000u),EP5_RUNTIME_LIMIT-EP5_RUNTIME_BASE,
            EP5_RUNTIME_BASE,0,enter};
        if(ep5_bootstrap_init(&bootstrap,&p)){record(EP5_REASON_CORE);return;}
        initialized=1;
        advance(EP5_UPDATE_CHECK);
    }
    const struct ep5_native_ops *ops=bootstrap.ops;
    if(ops){
        advance(EP5_RUN);
        /* W12 call point. The core published the v2 camera-UI service when it
         * was entered, so it is live before this tick touches the card; the UI
         * itself starts and does its own file work here, on the FILEFGND task
         * and never inside a key or draw callback. A failed activation stays
         * latched in the core: the stock path below is unaffected. */
        ep5_ui_owner_tick(ops);
#if EP5_PHOTO_PINHOLE_PAIR
        /* Flush activation changes before file_tick releases the UI lease.
         * A busy reader skips activation, so it queues no deferred write. */
        ep5_ui_stat_tick(&bootstrap,probed);
#endif
        ops->file_tick();
        return;
    }
    if(bootstrap.phase==EP5_CORE_BAD && ++retry_ticks==256) {
        retry_ticks=0;
        /* One rejected attempt per retry interval, so the breaker is deterministic. */
        record(EP5_REASON_CORE);
        if(ep5_boot_policy_rearm(&ep5_core_boot_record))(void)ep5_bootstrap_retry(&bootstrap);
        return;
    }
    (void)ep5_bootstrap_tick(&bootstrap);
    if(bootstrap.phase>=EP5_CORE_BODY && bootstrap.phase<EP5_CORE_BAD_CLOSE)advance(EP5_VALIDATE);
    if(bootstrap.phase==EP5_CORE_START)advance(EP5_LOAD_ADDON);
}
void ep5_core_before_send(uint8_t *packet,const uint8_t *context,uint8_t *request,const uint8_t *frame)
{
    const struct ep5_native_ops *o=bootstrap.ops;
    if(!o)return;
    /* The stock REC send site also runs when the effect is bypassed. */
    ep5_ui_owner_capture();
    o->before_send(packet,context,request,frame);
}
uint32_t ep5_core_sent(uint32_t status)
{const struct ep5_native_ops *o=bootstrap.ops;return o?o->sent(status):status;}
int32_t ep5_core_wait(const uint8_t *context,uint8_t *reply)
{const struct ep5_native_ops *o=bootstrap.ops;return o?o->wait(context,reply):EP5_NATIVE_WAIT_PASSTHROUGH;}
uint32_t ep5_core_before_jpeg(const uint8_t *request,const uint8_t *context)
{const struct ep5_native_ops *o=bootstrap.ops;return o?o->before_jpeg(request,context):0;}
uint32_t ep5_core_before_release(void)
{const struct ep5_native_ops *o=bootstrap.ops;return o?o->before_release():0;}
void ep5_core_released(void)
{const struct ep5_native_ops *o=bootstrap.ops;if(o)o->released();}
void ep5_core_list(uint8_t *body)
{const struct ep5_native_ops *o=bootstrap.ops;if(o)o->list(body);}
uint32_t ep5_core_caller_status(uint8_t *context,uint32_t status)
{const struct ep5_native_ops *o=bootstrap.ops;return o?o->caller_status(context,status):0;}
