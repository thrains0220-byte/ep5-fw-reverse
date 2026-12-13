/* SPDX-License-Identifier: GPL-3.0-or-later
 * W9 MN103 UI-module smoke fixture. The real plugin loader loads and relocates
 * the independently built camera-UI E5P1 package; this fixture is the owning
 * core: it publishes the additive ABI v2 camera-UI service, models the SD card
 * IO + atomic config store, and drives the published ops vtable through the
 * same flow as the host smoke (tests/test_ui_plugin.c). All addresses are
 * emulator mappings, never proposed E-P5 RAM reservations.
 *
 * The service ctx is the module's private `state.ui`. The owner learns its
 * arena offset from the package symbol table (model-only binding knowledge,
 * supplied in CONFIG[3]); production ctx delivery is W8 wiring work. */
#include "../../firmware/core/plugin_loader.h"
#include "../../firmware/core/camera_ui_api.h"
#include "../../firmware/camera_ui.h"
#include "../../firmware/camera_ui_gui.h"
#include "../../plugins/ui/ui_plugin.h"

#define UIFILE ((const uint8_t *)0x21000000u)
#define CARD   ((uint8_t *)0x23000000u)
#define CONFIG ((volatile const uint32_t *)0x2f000000u)
#define RESULT ((volatile uint32_t *)0x2f000100u)
#define SCRATCH ((volatile uint32_t *)0x2f000200u)
#define MOUNT cfg_mount

struct card_ent { char path[24]; uint32_t off, size, cap; };

extern void ep5_probe_done(void);

/* Freestanding struct-copy helpers (gcc lowers large assignments to these). */
void *memcpy(void *d, const void *s, size_t n)
{ uint8_t *a = d; const uint8_t *b = s; for (size_t i = 0; i < n; ++i) a[i] = b[i]; return d; }
void *memset(void *d, int c, size_t n)
{ uint8_t *a = d; for (size_t i = 0; i < n; ++i) a[i] = (uint8_t)c; return d; }

typedef int (*start_fn)(const struct ep5_plugin_env *, const void *);
typedef int (*stop_fn)(const struct ep5_plugin_env *);

static uint32_t cfg_mount;
static unsigned opened, closed, load_calls, replace_calls;

static int streq(const char *a, const char *b)
{ while (*a && *a == *b) { ++a; ++b; } return *a == *b; }
static void copy(uint8_t *d, const uint8_t *s, uint32_t n)
{ for (uint32_t i = 0; i < n; ++i) d[i] = s[i]; }

static const struct card_ent *card_find(const char *path)
{
    uint32_t count = *(const volatile uint32_t *)CARD;
    const struct card_ent *e = (const struct card_ent *)(CARD + 4);
    for (uint32_t i = 0; i < count; ++i, ++e)
        if (streq(e->path, path)) return e;
    return 0;
}

/* ---- card IO contract (INDEX.EP5 / look-table reads) ---- */
static void *io_open(void *ctx, const char *path)
{
    (void)ctx;
    const struct card_ent *e = card_find(path);
    if (!e || !e->size) return 0;
    for (unsigned s = 0; s < 4; ++s)
        if (!SCRATCH[s * 2]) {
            SCRATCH[s * 2] = (uint32_t)(uintptr_t)e;
            SCRATCH[s * 2 + 1] = 0;
            ++opened;
            return (void *)(uintptr_t)(s + 1);
        }
    return 0;
}
static int32_t io_read(void *ctx, void *fp, uint8_t *out, uint32_t size)
{
    (void)ctx;
    unsigned s = (unsigned)(uintptr_t)fp - 1;
    if (s >= 4 || !SCRATCH[s * 2]) return -1;
    const struct card_ent *e = (const struct card_ent *)(uintptr_t)SCRATCH[s * 2];
    uint32_t pos = SCRATCH[s * 2 + 1];
    uint32_t avail = e->size > pos ? e->size - pos : 0;
    uint32_t n = size < avail ? size : avail;
    copy(out, CARD + e->off + pos, n);
    SCRATCH[s * 2 + 1] = pos + n;
    return (int32_t)n;
}
static int io_close(void *ctx, void *fp)
{
    (void)ctx;
    unsigned s = (unsigned)(uintptr_t)fp - 1;
    if (s >= 4 || !SCRATCH[s * 2]) return -1;
    SCRATCH[s * 2] = 0; SCRATCH[s * 2 + 1] = 0;
    ++closed;
    return 0;
}

/* ---- atomic config store (EP5LUT/UI.EP5) ---- */
static int store_load(void *ctx, uint32_t mount, const char *path,
                      uint8_t record[EP5_UI_CONFIG_BYTES])
{
    (void)ctx; ++load_calls;
    if (mount != MOUNT) return -1;
    const struct card_ent *e = card_find(path);
    if (!e || !e->size) return 0;
    if (e->size != EP5_UI_CONFIG_BYTES) return -1;
    copy(record, CARD + e->off, EP5_UI_CONFIG_BYTES);
    return 1;
}
static int store_replace(void *ctx, uint32_t mount, const char *path,
                         const uint8_t record[EP5_UI_CONFIG_BYTES])
{
    (void)ctx; ++replace_calls;
    if (mount != MOUNT) return 0;
    const struct card_ent *e = card_find(path);
    if (!e || e->cap < EP5_UI_CONFIG_BYTES) return 0;
    /* Single-owner model: stage then publish by committing the size word. */
    copy(CARD + e->off, record, EP5_UI_CONFIG_BYTES);
    ((struct card_ent *)e)->size = EP5_UI_CONFIG_BYTES;
    return 1;
}

/* ---- model cores: additive v2 and stock v1 ---- */
static const struct ep5_camera_ui_ops *registered;
static int v1_reg(const struct ep5_plugin_env *e, const struct ep5_photo_effect *f)
{ (void)e; (void)f; return EP5_CORE_OK; }
static int v1_unreg(const struct ep5_plugin_env *e) { (void)e; return EP5_CORE_OK; }
static int v2_reg(const struct ep5_plugin_env *e, const struct ep5_camera_ui_ops *o)
{
    (void)e;
    if (!o || o->bytes != sizeof *o || o->abi != EP5_UI_ABI || o->service != EP5_CORE_CAMERA_UI)
        return EP5_CORE_INVALID;
    if (registered) return EP5_CORE_BUSY;
    registered = o;
    return EP5_CORE_OK;
}
static int v2_unreg(const struct ep5_plugin_env *e)
{ (void)e; if (!registered) return EP5_CORE_INVALID; registered = 0; return EP5_CORE_OK; }
static const struct ep5_camera_ui_ops *v2_query(const struct ep5_plugin_env *e, uint32_t service)
{ (void)e; return service == EP5_CORE_CAMERA_UI ? registered : 0; }
static struct ep5_core_api_v2 core2 = {
    {sizeof(struct ep5_core_api), EP5_CORE_ABI, EP5_PROFILE_E108_18,
     EP5_CAP_CONFIG_CFG01 | EP5_CAP_FRAME_CONTRACT_V1 | EP5_CAP_CAMERA_UI_V2, v1_reg, v1_unreg},
    sizeof(struct ep5_core_api_v2), v2_reg, v2_unreg, v2_query
};
static struct ep5_core_api core1 = {
    sizeof(struct ep5_core_api), EP5_CORE_ABI, EP5_PROFILE_E108_18,
    EP5_CAP_CONFIG_CFG01 | EP5_CAP_FRAME_CONTRACT_V1, v1_reg, v1_unreg
};

static const struct ep5_camera_ui_ops *ops;
static struct ep5_camera_ui *ui;
static uint32_t fg(void) { return ops->foreground(ui, MOUNT); }
static int press(uint16_t key) { return ops->key(ui, MOUNT, fg(), key); }
static int finish(void)
{
    for (unsigned i = 0; i < 400; ++i) {
        int s = ops->step(ui, MOUNT);
        if (s != EP5_LUT_JOB_BUSY) return s;
    }
    return -99;
}

#define REQUIRE(test) do { if (!(test)) { RESULT[0] = __LINE__; goto done; } } while (0)

__attribute__((section(".text.probe")))
void ep5_probe(void)
{
    volatile const uint32_t *config = CONFIG;
    uint32_t arena_base = config[1];
    unsigned scenario = config[2];
    uint32_t state_off = config[3];
    cfg_mount = config[5];
    unsigned plugin_count = config[6];
    unsigned flags = config[7];
    uint8_t *arena = (uint8_t *)(uintptr_t)arena_base;
    struct ep5_loaded_plugin loaded;
    struct ep5_look_io io = {0, io_open, io_read, io_close};
    struct ep5_camera_ui_store store = {0, store_load, store_replace};
    struct ep5_ui_plugin_config cfg = {sizeof cfg, &io, MOUNT, plugin_count,
                                     (flags & 1u) ? &store : 0, 0};
    struct ep5_plugin_env env = {sizeof env, 1, &core2.v1, 0};
    struct ep5_plugin_env env1 = {sizeof env, 1, &core1, 0};
    ui = (struct ep5_camera_ui *)(arena + state_off);

    if (scenario == 3) { /* malformed package: loader rejects, arena untouched */
        int r = ep5_plugin_load(UIFILE, config[0], arena, 0x40000, arena_base, &loaded);
        REQUIRE(r == EP5_CORE_INVALID);
        for (unsigned i = 0; i < 0x1000; ++i) REQUIRE(arena[i] == 0xa5);
        RESULT[10] = opened; RESULT[11] = closed; RESULT[1] = 1;
        goto done;
    }
    if (scenario == 2) { /* stock v1 core: unsupported, no arena growth */
        int r = ep5_plugin_load(UIFILE, config[0], arena, 0x40000, arena_base, &loaded);
        REQUIRE(r == EP5_CORE_OK);
        start_fn s2 = (start_fn)(uintptr_t)(arena + loaded.start_offset);
        REQUIRE(s2(&env1, &cfg) == EP5_CORE_UNSUPPORTED);
        REQUIRE(!registered);
        for (unsigned i = loaded.memory_bytes; i < loaded.memory_bytes + 256; ++i)
            REQUIRE(arena[i] == 0xa5);
        RESULT[10] = opened; RESULT[11] = closed; RESULT[1] = 1;
        goto done;
    }

    REQUIRE(ep5_plugin_load(UIFILE, config[0], arena, 0x40000, arena_base, &loaded) == EP5_CORE_OK);
    REQUIRE(loaded.start_offset && loaded.stop_offset);
    /* Call the separately built module machine code through its loaded entries. */
    start_fn mstart = (start_fn)(uintptr_t)(arena + loaded.start_offset);
    stop_fn mstop = (stop_fn)(uintptr_t)(arena + loaded.stop_offset);
    REQUIRE(mstart(&env, &cfg) == EP5_CORE_OK);
    RESULT[1] = 1; /* start */
    ops = core2.service_query(&env, EP5_CORE_CAMERA_UI);
    REQUIRE(ops && ops->service == EP5_CORE_CAMERA_UI && ops->abi == EP5_UI_ABI);
    REQUIRE(mstart(&env, &cfg) == EP5_CORE_INVALID); /* double start */
    RESULT[1] = 2; /* service */

    if (scenario == 4) { /* RAM-only: no store, config never claims persistence */
        REQUIRE(ops->open(ui, MOUNT) == EP5_UI_ROOT);
        REQUIRE(finish() != EP5_LUT_JOB_BUSY);
        struct ep5_camera_ui_page p;
        REQUIRE(ops->page(ui, MOUNT, &p) && p.cfg_state == EP5_UI_CFG_IDLE);
        REQUIRE(load_calls == 0 && replace_calls == 0);
        ops->close(ui, MOUNT);
        REQUIRE(mstop(&env) == EP5_CORE_OK);
        RESULT[10] = opened; RESULT[11] = closed;
        RESULT[12] = load_calls; RESULT[13] = replace_calls; RESULT[1] = 14;
        goto done;
    }

    REQUIRE(ops->open(ui, MOUNT) == EP5_UI_ROOT);
    REQUIRE(finish() != EP5_LUT_JOB_BUSY);
    /* menu navigation + real LUT enumeration, bank 1 slot 1 */
    REQUIRE(press(0x900c) == EP5_CAMERA_SHOW_GROUPS);
    REQUIRE(press(0x900c) == EP5_CAMERA_LOAD_GROUP);
    REQUIRE(finish() == EP5_LUT_JOB_INDEX_READY);
    REQUIRE(press(0x900c) == 2);
    struct ep5_camera_choice c;
    REQUIRE(ops->capture(ui, MOUNT, &c) && c.bank == 1 && c.look.number == 1);
    RESULT[2] = c.look.number; RESULT[3] = (uint32_t)c.look.look_crc;
    REQUIRE(press(0x9014) == EP5_CAMERA_SHOW_GROUPS);
    REQUIRE(press(0x9014) == 3);
    RESULT[1] = 3; /* lut */
    /* Film toggle + strength (film state observed through the page snapshot) */
    REQUIRE(press(0x9006) == EP5_CAMERA_KEY_CONSUMED); /* row FILM */
    REQUIRE(press(0x900c) == EP5_CAMERA_KEY_CONSUMED);
    struct ep5_camera_ui_page p;
    REQUIRE(ops->page(ui, MOUNT, &p) && p.page == EP5_UI_FILM && !p.film_on);
    REQUIRE(press(0x900c) == EP5_CAMERA_KEY_CONSUMED);
    REQUIRE(ops->page(ui, MOUNT, &p) && p.film_on);
    REQUIRE(press(0x9008) == EP5_CAMERA_KEY_CONSUMED); /* 256 -> 240 */
    REQUIRE(ops->page(ui, MOUNT, &p) && p.rows[1].percent == 94);
    RESULT[4] = p.rows[1].percent;
    REQUIRE(press(0x9014) == EP5_CAMERA_KEY_CONSUMED);
    RESULT[1] = 4; /* film */
    /* Plugins toggle (W7 BACK restores the leaving row, camera_ui.c:406) */
    REQUIRE(press(0x9006) == EP5_CAMERA_KEY_CONSUMED); /* row PLUGINS */
    REQUIRE(press(0x900c) == EP5_CAMERA_KEY_CONSUMED);
    REQUIRE(ops->effect_allowed(ui, 0) == 1);
    REQUIRE(press(0x900c) == EP5_CAMERA_KEY_CONSUMED); /* disable plugin 0 */
    REQUIRE(ops->effect_allowed(ui, 0) == 0 && ops->effect_allowed(ui, 1) == 1);
    RESULT[5] = 1u | 2u | 4u;
    REQUIRE(press(0x9014) == EP5_CAMERA_KEY_CONSUMED);
    RESULT[1] = 5; /* plugins */
    /* master Off gates everything, then re-enable */
    REQUIRE(press(0x9006) == EP5_CAMERA_KEY_CONSUMED); /* row OFF */
    REQUIRE(press(0x900c) == EP5_CAMERA_KEY_CONSUMED);
    REQUIRE(ops->effect_allowed(ui, 0) == 0 && ops->effect_allowed(ui, 2) == 0);
    /* page.film_on is the raw config toggle; master_off gates it (camera_ui.c:505
     * film_active = film_on && !master_off). Proving master_off engaged plus the
     * plugin gate above is the same evidence as the host film_active()==0. */
    REQUIRE(ops->page(ui, MOUNT, &p) && p.master_off);
    RESULT[5] |= 8u | 16u;
    REQUIRE(press(0x900c) == EP5_CAMERA_KEY_CONSUMED);
    REQUIRE(finish() != EP5_LUT_JOB_BUSY);
    RESULT[1] = 6; /* off */
    /* config committed through the store */
    const struct card_ent *u = card_find(EP5_UI_CONFIG_PATH);
    REQUIRE(u && u->size == EP5_UI_CONFIG_BYTES);
    REQUIRE(streq((const char *)(CARD + u->off), "EP5UI01"));
    RESULT[6] = 1;
    RESULT[1] = 7; /* persist */
    /* stop refuses while the menu is open */
    REQUIRE(mstop(&env) == EP5_CORE_BUSY);
    RESULT[1] = 8; /* busy */
    ops->close(ui, MOUNT);
    REQUIRE(mstop(&env) == EP5_CORE_OK);
    REQUIRE(core2.service_query(&env, EP5_CORE_CAMERA_UI) == 0);
    RESULT[1] = 9; /* stop */
    /* reload: fresh module state, card bytes restore the committed config */
    REQUIRE(mstart(&env, &cfg) == EP5_CORE_OK);
    ops = core2.service_query(&env, EP5_CORE_CAMERA_UI);
    REQUIRE(ops->open(ui, MOUNT) == EP5_UI_ROOT);
    REQUIRE(finish() != EP5_LUT_JOB_BUSY);
    REQUIRE(ops->capture(ui, MOUNT, &c) && c.look.number == 1 && c.bank == 1);
    REQUIRE(ops->page(ui, MOUNT, &p) && p.page == EP5_UI_ROOT);
    REQUIRE(p.film_on); /* film on, master off cleared */
    RESULT[7] = p.film_on; RESULT[8] = c.look.number; RESULT[14] = p.cfg_state;
    RESULT[1] = 10; /* reload */
    /* host-model dispatcher: exit->enter, passthrough, negative codes. The
     * module-internal GUI adapter is reached through its symbol offsets; the
     * dispatch call goes through the object's own +16 function pointer. */
    int (*gui_bind)(struct ep5_camera_ui *, uint32_t) =
        (int (*)(struct ep5_camera_ui *, uint32_t))(uintptr_t)(arena + config[8]);
    struct ep5_ui_gui_object *(*gui_object)(void) =
        (struct ep5_ui_gui_object *(*)(void))(uintptr_t)(arena + config[9]);
    REQUIRE(gui_bind(ui, MOUNT));
    struct ep5_ui_gui_object *o = gui_object();
    REQUIRE(o->state == EP5_UI_ST_ROOT_LUT && o->dispatch);
    REQUIRE(o->dispatch(0, 0x9006, 0, 0) == EP5_UI_GUI_NULL_OBJECT);
    REQUIRE(o->dispatch(o, 0x9999, 0, 0) == EP5_UI_GUI_UNKNOWN_EVENT);
    uint8_t saved = o->state; o->state = EP5_UI_GUI_STATES + 1;
    REQUIRE(o->dispatch(o, 0x9006, 0, 0) == EP5_UI_GUI_STATE_RANGE);
    o->state = saved;
    REQUIRE(o->dispatch(o, 0x9006, 0, 0) == EP5_UI_GUI_OK && o->state == EP5_UI_ST_ROOT_FILM);
    REQUIRE(o->dispatch(o, 0x900c, 0, 0) == EP5_UI_GUI_OK && o->state == EP5_UI_ST_FILM_TOGGLE);
    REQUIRE(o->dispatch(o, 0x9014, 0, 0) == EP5_UI_GUI_OK && o->state == EP5_UI_ST_ROOT_FILM);
    RESULT[9] = 1;
    RESULT[1] = 11; /* gui */
    /* drain the config job the toggle queued, then close + stop */
    REQUIRE(finish() != EP5_LUT_JOB_BUSY);
    ops->close(ui, MOUNT);
    REQUIRE(mstop(&env) == EP5_CORE_OK);
    /* a stock v1 core never grows the UI: unsupported, not an error */
    REQUIRE(mstart(&env1, &cfg) == EP5_CORE_UNSUPPORTED);
    RESULT[1] = 12; /* v1 */
    /* malformed configuration is rejected before any registration */
    struct ep5_ui_plugin_config bad = cfg;
    bad.bytes = sizeof bad + 1;
    REQUIRE(mstart(&env, &bad) == EP5_CORE_INVALID);
    bad = cfg; bad.io = 0;
    REQUIRE(mstart(&env, &bad) == EP5_CORE_INVALID);
    bad = cfg; bad.mount = 0;
    REQUIRE(mstart(&env, &bad) == EP5_CORE_INVALID);
    REQUIRE(mstart(&env, 0) == EP5_CORE_INVALID);
    REQUIRE(core2.service_query(&env, EP5_CORE_CAMERA_UI) == 0);
    RESULT[1] = 13; /* neg */
    REQUIRE(opened == closed);
    RESULT[10] = opened; RESULT[11] = closed;
    RESULT[12] = load_calls; RESULT[13] = replace_calls;
    RESULT[1] = 14; /* done */
done:
    ep5_probe_done();
}