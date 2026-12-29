/* SPDX-License-Identifier: GPL-3.0-or-later
 * W12 camera-UI owner glue (Stage1 image). See firmware/core/ui_owner.h.
 *
 * Evidence level: model-verified. No camera ran and no card was written.
 */
#include "ui_owner.h"
#include "stage1.h"
#include "ui_stat.h"
#include "../camera_ui.h"
#include "setup_state.h"
#include "../../plugins/ui/ui_plugin.h"

/* The core hands the owner one activation block per idle tick. Two open card
 * handles cover the look engine (index then table) and the config job; a third
 * request fails closed instead of aliasing a live handle. */
#define UI_FILES 2u
#define UI_PATH_BYTES 32u
/* One press plus one coalesced dial tick; a third event is dropped, not queued. */
#define UI_QUEUE 2u
/* The only card root the shipped images prove is the card drive of
 * C:\EP5MODS\ ; module paths are card-relative and use '/'. */
#define UI_CARD_ROOT "C:\\"

/* Filled by stage1.c (the same platform table the core is entered with). */
extern const struct ep5_boot_api ep5_boot_platform;

/* W8 hook1 event table (docs/EP5_UI_HOOKS_V1.md 1.1). */
#define UI_EVENT_OK 0x900cu
#define UI_EVENT_JOG 0x9031u
#define UI_EVENT_RING 0x9032u

static struct {
    const struct ep5_camera_ui_ops *ops;
    const struct ep5_wheel_surface *surface;
    void *ctx;
    struct { void *handle; } file[UI_FILES];
    uint32_t mount, events;
    uint32_t queue[UI_QUEUE][2];
    uint8_t queued, dirty;
    /* W13: only an idle tick that received the published vtable arms the two
     * stock hook sites. A capture, its drain, a failed start or a boot without
     * a core leaves them disarmed, so every event and every draw stays stock. */
    volatile uint8_t armed;
    uint8_t drawing, pending_close;
    volatile uint32_t epoch;
} owner;

static int ui_key_event(uint32_t event)
{
    return event == 0x9004u || event == 0x9006u || event == 0x9008u || event == 0x900au ||
           event == 0x900cu || event == 0x900eu || event == 0x9012u || event == 0x9014u ||
           event == 0x9016u;
}

/* Card-relative -> native path. Refuses names that do not fit. */
static int ui_path(char out[UI_PATH_BYTES], const char *path)
{
    unsigned i = 0, j = 0;
    if (!path || !path[0]) return 0;
    for (; UI_CARD_ROOT[i]; ++i) out[i] = UI_CARD_ROOT[i];
    for (; path[j]; ++j) {
        if (i + j + 1u >= UI_PATH_BYTES) return 0;
        out[i + j] = path[j] == '/' ? '\\' : path[j];
    }
    out[i + j] = 0;
    return 1;
}

static int ui_slot(void *file, unsigned *slot)
{
    uintptr_t value = (uintptr_t)file;
    if (!value || value > UI_FILES) return 0;
    *slot = (unsigned)(value - 1u);
    return owner.file[*slot].handle != 0;
}

static void *ui_io_open(void *ctx, const char *path)
{
    char full[UI_PATH_BYTES];
    (void)ctx;
    if (!ui_path(full, path)) return 0;
    for (unsigned i = 0; i < UI_FILES; ++i)
        if (!owner.file[i].handle) {
            void *handle = ep5_boot_platform.open(full, "rb");
            if (!handle) return 0;
            owner.file[i].handle = handle;
            return (void *)(uintptr_t)(i + 1u);
        }
    return 0;
}

static int32_t ui_io_read(void *ctx, void *file, uint8_t *dst, uint32_t count)
{
    unsigned slot;
    (void)ctx;
    if (!ui_slot(file, &slot) || !dst || !count) return -1;
    int32_t n = ep5_boot_platform.read(dst, 1, count, owner.file[slot].handle);
    return n < 0 || (uint32_t)n > count ? -1 : n;
}

static int ui_io_close(void *ctx, void *file)
{
    unsigned slot;
    (void)ctx;
    if (!ui_slot(file, &slot)) return -1;
    void *handle = owner.file[slot].handle;
    owner.file[slot].handle = 0;
    return ep5_boot_platform.close(handle);
}

/* 1 = exact record, 0 = missing, negative = error (short, oversize or I/O). */
static int ui_store_load(void *ctx, uint32_t mount, const char *path,
                         uint8_t record[EP5_UI_CONFIG_BYTES])
{
    char full[UI_PATH_BYTES];
    uint8_t buffer[EP5_UI_CONFIG_BYTES + 1u];
    uint32_t got = 0;
    (void)ctx;
    if (mount != owner.mount || !ui_path(full, path)) return -1;
    void *file = ep5_boot_platform.open(full, "rb");
    if (!file) return 0;
    while (got < sizeof buffer) {
        int32_t n = ep5_boot_platform.read(buffer + got, 1, (uint32_t)sizeof buffer - got, file);
        if (n < 0) {
            (void)ep5_boot_platform.close(file);
            return -1;
        }
        if (!n) break;
        got += (uint32_t)n;
    }
    if (ep5_boot_platform.close(file) || got != EP5_UI_CONFIG_BYTES) return -1;
    for (unsigned i = 0; i < EP5_UI_CONFIG_BYTES; ++i) record[i] = buffer[i];
    return 1;
}

/* 1 only after the bytes read back from the card match. Rename is still blocked
 * (W8 hook3 locate family), so publication is verified rather than atomic: a
 * torn record fails its own header/payload CRC on the next load, is reported
 * idle and is never rewritten from a read. */
static int ui_store_replace(void *ctx, uint32_t mount, const char *path,
                            const uint8_t record[EP5_UI_CONFIG_BYTES])
{
    char full[UI_PATH_BYTES];
    uint8_t check[EP5_UI_CONFIG_BYTES];
    uint32_t sent = 0;
    if (mount != owner.mount || !ui_path(full, path)) return 0;
    void *file = ep5_boot_platform.open(full, "wb");
    if (!file) return 0;
    while (sent < EP5_UI_CONFIG_BYTES) {
        int32_t n = ep5_boot_platform.write(record + sent, 1, EP5_UI_CONFIG_BYTES - sent, file);
        if (n <= 0) break;
        sent += (uint32_t)n;
    }
    if (ep5_boot_platform.close(file) || sent != EP5_UI_CONFIG_BYTES) return 0;
    if (ui_store_load(ctx, mount, path, check) != 1) return 0;
    for (unsigned i = 0; i < EP5_UI_CONFIG_BYTES; ++i)
        if (check[i] != record[i]) return 0;
    return 1;
}

static const struct ep5_look_io ui_io = {0, ui_io_open, ui_io_read, ui_io_close};
static const struct ep5_camera_ui_store ui_store = {0, ui_store_load, ui_store_replace};

static uint32_t ui_foreground(void)
{
    return owner.ops && owner.ctx ? owner.ops->foreground(owner.ctx, owner.mount) : 0u;
}

/* W13: draw the current page into the borrowed surface.
 *
 * The surface is owned by whoever bound it (`ep5_ui_owner_surface`); the owner
 * only borrows it for the duration of this call and never keeps a pointer into
 * it. A module that refuses to draw (closed page, surface too small, no font)
 * returns 0 and the caller leaves the stock draw path untouched. */
static int ui_draw_page(void)
{
    struct ep5_camera_choice choice;
    struct ep5_camera_look_status status;
    if (!owner.armed || !owner.ops || !owner.surface || !owner.ops->draw || owner.drawing) return 0;
    status.choice = 0;
    const struct ep5_camera_ui *ui = owner.ctx;
    status.preload = ui && ui->cache.active ? ui->preload.status : EP5_LUT_JOB_IDLE;
    if (owner.ops->capture && owner.ops->capture(owner.ctx, owner.mount, &choice))
        status.choice = &choice;
    if (!owner.armed) return 0;
    owner.drawing = 1;
    int drawn = owner.ops->draw(owner.ctx, owner.mount, owner.surface, &status) > 0;
    owner.drawing = 0;
    if (drawn) owner.dirty = 0;
    return drawn;
}

/* Apply queued controller events, then redraw. File task context only. */
static void ui_apply(void)
{
    for (unsigned i = 0; i < owner.queued; ++i) {
        uint32_t event = owner.queue[i][0], param = owner.queue[i][1];
        uint32_t foreground = ui_foreground();
        if (!owner.armed) break;
        if (!foreground) {
            /* Closed: OK opens the in-camera menu, every other control stays
             * stock. The open only schedules the config load; the step below
             * executes it on this same file task. */
            if (event != UI_EVENT_OK || !owner.ops->open) continue;
            (void)owner.ops->open(owner.ctx, owner.mount);
            foreground = ui_foreground();
            if (!foreground) continue;
            /* The opening key belongs to the open; it is not replayed into the
             * freshly opened ROOT page. */
            ++owner.events;
            owner.dirty = 1;
            continue;
        }
        if (event == UI_EVENT_JOG || event == UI_EVENT_RING) {
            if (owner.ops->dial)
                (void)owner.ops->dial(owner.ctx, owner.mount, foreground,
                                      event == UI_EVENT_JOG ? EP5_CAMERA_MAIN_DIAL
                                                            : EP5_CAMERA_SUB_DIAL,
                                      (int16_t)param);
        } else {
            (void)owner.ops->key(owner.ctx, owner.mount, foreground, (uint16_t)event);
        }
        ++owner.events;
        owner.dirty = 1;
    }
    owner.queued = 0;
    if (!owner.dirty) return;
    if (!ui_foreground()) return; /* stock still owns the screen */
    (void)ui_draw_page();
}

/* Do not call UI code or wait for files in REC. Invalidate even a queued
 * opening OK (no foreground yet), including a key decision in progress. */
static void ui_revoke(unsigned defer_close)
{
    uint32_t psw = ep5_boot_platform.lock();
    owner.armed = 0;
    owner.queued = 0;
    /* Ticket 06: half-press/playback/power/capture clear the native Setup
     * page state before stock receives the same event; the stock menu still
     * receives the key and owns page teardown. */
    EP5_SETUP_STATE->open = 0;
    ++owner.epoch;
    if (defer_close) owner.pending_close = 1;
    ep5_boot_platform.unlock(psw);
    owner.dirty = 1;
}

void ep5_ui_owner_capture(void)
{
    ui_revoke(1);
}

void ep5_ui_owner_tick(const struct ep5_native_ops *ops)
{
    uint32_t epoch = owner.epoch;
    struct ep5_ui_activation activation;
    activation.io = &ui_io;
    activation.store = &ui_store;
    activation.mount = 0;
    activation.plugins = 0;
    activation.ops = 0;
    activation.ctx = 0;
    activation.flags = 0;
    if (!ops || !ops->ui_tick || !ops->ui_tick(&activation)) {
        owner.armed = 0;
        owner.queued = 0;
        return;
    }
    ep5_ui_stat_activation(activation.flags, activation.mount, activation.plugins);
    if (!(activation.flags & EP5_UI_STATUS_RUNNING) || !activation.ops || !activation.ctx) {
        /* A capture in flight, its drain, a terminal callback or a rejected
         * start: the module keeps its vtable but may not consume a key or draw
         * until an idle tick hands it back. Queued events would be stale, so
         * they are dropped rather than replayed after the capture ends. */
        owner.armed = 0;
        owner.queued = 0;
        return;
    }
    /* A notification during ui_tick invalidates even a successful idle
     * result. Never let that older result re-arm the GUI. */
    uint32_t psw = ep5_boot_platform.lock();
    if (epoch != owner.epoch) {
        ep5_boot_platform.unlock(psw);
        return;
    }
    owner.ops = activation.ops;
    owner.ctx = activation.ctx;
    owner.mount = activation.mount;
    unsigned close = owner.pending_close;
    owner.pending_close = 0;
    owner.armed = !close;
    ep5_boot_platform.unlock(psw);
    if (close) {
        ep5_ui_owner_release(EP5_CAMERA_FOCUS_LOST);
        return;
    }
    ui_apply();
    if (!owner.armed) return;
    if (owner.ops->step) {
        struct ep5_camera_ui *ui = owner.ctx;
        unsigned before = ui->preload.status, list = ui->lut.looks.state;
        (void)owner.ops->step(owner.ctx, owner.mount);
        if (before != ui->preload.status || list != ui->lut.looks.state) owner.dirty = 1;
    }
}

/* W13: the key hook calls the owner decision from its cave veneer
 * (native_veneers.S), so `.ui_hooks` + KEEP in stage1.ld keeps it in the
 * delivered image. Ticket 06 uses the stock 0x7ed9b000 page object and the
 * stock menu key lifecycle; there is no self-drawn Setup page. */
#define UI_HOOK __attribute__((section(".ui_hooks"),used))

#define UI_VISIBLE() (owner.surface!=0)

static int ui_enqueue(uint32_t event, uint32_t param, uint32_t epoch, int foreground)
{
    uint32_t psw = ep5_boot_platform.lock();
    int consumed = 0;
    if (owner.armed && UI_VISIBLE() && owner.epoch == epoch) {
        if (owner.queued < UI_QUEUE) {
            owner.queue[owner.queued][0] = event;
            owner.queue[owner.queued][1] = param;
            ++owner.queued;
            consumed = 1;
        } else consumed = foreground; /* only sink bursts on an open page */
    }
    ep5_boot_platform.unlock(psw);
    return consumed;
}

/* W8 hook1 entry retained for the activation fixture and diagnostics: it queues
 * a known controller event without taking the production decision. Never does
 * file I/O; the file task applies the queue. */
UI_HOOK void ep5_ui_owner_event(uint32_t event, uint32_t param)
{
    uint32_t epoch = owner.epoch;
    if (!owner.armed || !UI_VISIBLE() || !owner.ops || owner.queued >= UI_QUEUE) return;
    if (!ui_key_event(event) && event != UI_EVENT_JOG && event != UI_EVENT_RING) return;
    (void)ui_enqueue(event, param, epoch, 0);
}

/* W13 hook1 decision, called from the patched GUI message-loop dispatch site
 * (stock 0x7eab7b61 `call 0x7eab7761,[d2,d3,a2,a3],48`).
 *
 * Returns 1 when the event belongs to the UI and must not reach the stock state
 * machine, 0 when it must be dispatched to stock exactly as before. The caller
 * keeps a0/d0/d1/a1 untouched on the 0 path, so an unknown event, a closed menu
 * with a non-OK key, a capture, a rejected activation and a missing surface all
 * behave exactly like the stock firmware.
 *
 * No file I/O: the decision reads owner state and appends to the queue only. The
 * queue is drained by `ep5_ui_owner_tick()` on the FILEFGND task. */
#ifndef EP5_UI_HOST_TEST
/* Native stock bindings (assembly veneers bridge GCC and stock ABIs). */
extern void *ep5_setup_factory(const void *, uint32_t);
extern int ep5_setup_pop(void *);
extern void ep5_setup_enter_impl(const void *);


struct setup_page_object {
    volatile uint32_t vtable;      /* +0x00 */
    uint8_t pad0[48];
    volatile uint32_t page;        /* +0x34 */
    uint8_t pad1[4];
    volatile uint16_t count;       /* +0x3c */
    volatile uint16_t cursor;      /* +0x3e */
    volatile uint32_t flags;       /* +0x40 */
    volatile uint32_t items;       /* +0x44 */
    volatile uint16_t first;       /* +0x48 */
    volatile uint16_t last;        /* +0x4a */
};

void ep5_setup_enter_impl(const void *menu_object)
{
    volatile struct ep5_setup_state *st = EP5_SETUP_STATE;
    uint8_t state = 0;
    struct { uint32_t page, variant; } desc = {EP5_SETUP_PAGE_ID, 0};
    if (owner.ops && owner.ctx) {
        const struct ep5_camera_ui *ui = owner.ctx;
        state = ui->cfg.master_off ? 3u : ui->cfg.film_on ? 2u :
                (ui->cfg.lut_slot ? 1u : 0u);
    }
    struct setup_page_object *o = ep5_setup_factory(&desc, 4u);
    if (!o || !menu_object) return;
    volatile uint16_t *flags = (volatile uint16_t *)(uintptr_t)o->flags;
    volatile uint16_t *items = (volatile uint16_t *)(uintptr_t)o->items;
    items[0] = 0x0fa2u;
    items[1] = 0x0fa3u;
    items[2] = 0x0fa4u;
    items[3] = 0x0fa5u;
    flags[0] = 0;
    flags[1] = 0;
    flags[2] = 0;
    flags[3] = 0;
    *(volatile uint32_t *)((volatile uint8_t *)o + EP5_SETUP_OBJ_COUNT) =
        4u | ((uint32_t)state << 16);
    o->first = 0u;
    o->last = 3u;
    o->vtable = EP5_SETUP_VTABLE_ADDR;
    *(volatile void **)(uintptr_t)EP5_SETUP_MENU_OBJECT_ADDR = (void *)menu_object;
    *(volatile uint32_t *)((volatile uint8_t *)menu_object + EP5_SETUP_MENU_SUBPAGE) =
        (uint32_t)(uintptr_t)o;
    /* The open byte is always 1, including when the initial committed state is
     * non-zero; cursor/choice start on that selection. */
    st->open = 1u;
    st->cursor = state;
    st->choice = state;
    st->state = state;
}

#endif

#ifdef EP5_UI_HOST_TEST
UI_HOOK int ep5_setup_visible(uint32_t item_id)
{
    return (item_id & 0xffffu) == EP5_SETUP_ITEM_ID;
}
#else
UI_HOOK int ep5_setup_visible(uint32_t item_id)
{
    uint32_t id = item_id & 0xffffu;
    if (id == EP5_SETUP_ITEM_ID) return 1;
    int (*original)(uint32_t) = (int (*)(uint32_t))(uintptr_t)EP5_NATIVE_SETUP_VISIBLE_ADDR;
    return original(id);
}
#endif

int ep5_ui_owner_key(uint32_t event, uint32_t param)
{
    uint32_t epoch = owner.epoch;
    /* The Setup page is a real stock page object; stock key dispatch handles
     * UP/DOWN/OK/BACK itself and calls our vtable hook for commit/pop. */
    /* Require a borrowed surface or an explicitly granted, published ART page. */
    if (!owner.armed || !owner.ops || !owner.ctx || !UI_VISIBLE()) return 0;
    if (!ui_key_event(event) && event != UI_EVENT_JOG && event != UI_EVENT_RING) return 0;
    uint32_t foreground = ui_foreground();
    /* Only the surface profile can open from a closed page with OK. */
    if (!foreground && event != UI_EVENT_OK) return 0;
    return ui_enqueue(event, param, epoch, foreground != 0);
}

/* W8 half-shutter / playback / power / focus-lost notification. The caller
 * always forwards the same event to stock afterwards. */
UI_HOOK void ep5_ui_owner_release(uint32_t reason)
{
    if (reason < (uint32_t)EP5_CAMERA_FOCUS_LOST || reason > (uint32_t)EP5_CAMERA_POWER_OFF) return;
    /* An OK from the old foreground must not reopen the menu. Only the
     * next confirmed idle tick may transfer input ownership back. */
    ui_revoke(0);
    if (!owner.ops || !owner.ctx) return;
    if (owner.ops->release)
        owner.ops->release(owner.ctx, owner.mount, ui_foreground(), (enum ep5_camera_release)reason);
    else if (owner.ops->close)
        owner.ops->close(owner.ctx, owner.mount);
    owner.dirty = 1;
}

/* W8 hook2: borrow the stock layer surface; drawing happens on the file task. */
UI_HOOK void ep5_ui_owner_surface(const struct ep5_wheel_surface *surface)
{
    /* Discard pending input when even the root page cannot be drawn. */
    if (!surface || !surface->fill || !surface->text ||
        surface->columns < 24 || surface->rows < 9) {
        owner.queued = 0;
        surface = 0;
    }
    owner.surface = surface;
    owner.dirty = 1;
}

UI_HOOK const struct ep5_camera_ui_ops *ep5_ui_owner_ops(void) { return owner.ops; }
UI_HOOK uint32_t ep5_ui_owner_mount(void) { return owner.mount; }
UI_HOOK uint32_t ep5_ui_owner_events(void) { return owner.events; }
UI_HOOK uint32_t ep5_ui_owner_queued(void) { return owner.queued; }
UI_HOOK uint32_t ep5_ui_owner_armed(void) { return owner.armed; }
