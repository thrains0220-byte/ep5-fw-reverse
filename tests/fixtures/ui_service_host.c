/* SPDX-License-Identifier: GPL-3.0-or-later
 * W12 camera-UI activation host cases.
 *
 * Compiles the real core service (firmware/core/camera_ui_service.c), the real
 * Stage1 owner glue (firmware/core/ui_owner.c), the real static entry
 * (firmware/core/ui_static.c) and the real UI module (plugins/ui/plugin.c plus
 * the W7 closure) into one host binary. Only the boot platform is a fixture: the
 * card becomes a directory of files, so a config write really is a write and a
 * second process really reads it back.
 *
 * No camera ran, no card was touched; this is the model of the delivery, not the
 * delivery. `installable`, `camera_ready` and `physical_camera_test` stay false.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "core/native_api.h"
#include "core/camera_ui_service.h"
#include "core/photo_core.h"
#include "core/ui_owner.h"
#include "core/ui_static.h"
#include "camera_ui.h"
#include "../../plugins/ui/ui_plugin.h"

/* EP5_UI_HOST_TEST (ui_static.c) owns the module BSS span; the real module entry
 * stays `ep5_plugin_start` inside plugins/ui/plugin.c. */
uint8_t ep5_ui_host_bss[EP5_UI_HOST_BSS_BYTES];

#ifdef EP5_UI_HOST_SMOKE
struct ep5_camera_ui *ep5_ui_smoke_state(void);
#endif

static const char *root;
static unsigned opens, reads, writes, closes;
static int module_ready;

/* ---- card: <root>/EP5LUT/UI.EP5, path arrives as C:\EP5LUT\UI.EP5 ---- */
static int card_path(char *out, size_t size, const char *path)
{
    size_t i = 0;
    if (!root || !path || path[0] != 'C' || path[1] != ':' || path[2] != '\\') return 0;
    for (; root[i] && i + 1 < size; ++i) out[i] = root[i];
    if (i && out[i - 1] != '/') {
        if (i + 1 >= size) return 0;
        out[i++] = '/';
    }
    for (path += 3; *path; ++path) {
        if (i + 1 >= size) return 0;
        out[i++] = *path == '\\' ? '/' : *path;
    }
    out[i] = 0;
    return 1;
}

static void *host_open(const char *path, const char *mode)
{
    char full[512];
    if (!card_path(full, sizeof full, path) || !mode) return 0;
    void *handle = fopen(full, mode);
    if (handle) ++opens;
    return handle;
}

static int32_t host_read(void *dst, uint32_t size, uint32_t count, void *file)
{
    ++reads;
    return (int32_t)fread(dst, size, count, (FILE *)file);
}

static int32_t host_write(const void *source, uint32_t size, uint32_t count, void *file)
{
    ++writes;
    return (int32_t)fwrite(source, size, count, (FILE *)file);
}

static int32_t host_close(void *file)
{
    ++closes;
    return fclose((FILE *)file);
}

static int32_t host_tell(void *file) { return (int32_t)ftell((FILE *)file); }
static int32_t host_seek(void *file, int32_t offset, uint32_t origin)
{
    return fseek((FILE *)file, offset, (int)origin);
}
static int host_alloc(uint32_t bytes, void **out)
{
    if (!out || !bytes) return -1;
    *out = malloc(bytes);
    return *out ? 0 : -1;
}
static void host_free(void *pointer) { free(pointer); }
static uint32_t host_lock(void) { return 0; }
static void host_unlock(uint32_t psw) { (void)psw; }
static int host_exec_sync(void *ctx, uint8_t *dest, size_t bytes, uint32_t base)
{
    (void)ctx; (void)dest; (void)bytes; (void)base;
    return 1;
}
static void host_data_sync(void) {}
static int32_t host_receive(uint8_t buffer[16]) { (void)buffer; return -1; }
static int32_t host_yield(void) { return 0; }
static void host_finish(void) {}

/* W19: ui_owner.c restores the stock ART bank entries from the release hook and
 * while a capture owns the frame. On the host the bank is not mapped (the
 * target reads 0x7edf7908/0x602b7730), so the fixture stubs the restore. */
void ep5_core_art_bank_restore(void) {}
/* W19: the boot-chain meter is a Stage1 file-task module; the host stub drops
 * the activation observation (the real meter writes C:\EP5UI.STAT). */
void ep5_ui_stat_activation(unsigned flags, unsigned mount, unsigned plugins)
{
    (void)flags; (void)mount; (void)plugins;
}

/* ui_owner.c owns this name on target; the fixture supplies the platform. */
const struct ep5_boot_api ep5_boot_platform = {
    sizeof ep5_boot_platform, EP5_BOOT_ABI, EP5_PROFILE_E108_18,
    host_open, host_read, host_write, host_close, host_tell, host_seek,
    host_alloc, host_free, host_lock, host_unlock, host_exec_sync, host_data_sync,
    host_receive, host_yield, host_finish
};

/* ---- render surface: records what the module drew ---- */
static unsigned fills, texts;
static void surface_fill(void *ctx, unsigned x, unsigned y, unsigned w, unsigned h, uint32_t rgb)
{
    (void)ctx; (void)x; (void)y; (void)w; (void)h; (void)rgb;
    ++fills;
}
static void surface_text(void *ctx, unsigned x, unsigned y, const uint16_t *text, uint32_t rgb)
{
    (void)ctx; (void)x; (void)y; (void)text; (void)rgb;
    ++texts;
}
static const struct ep5_wheel_surface surface = {0, 40, 12, surface_fill, surface_text};

/* ---- fixture state ---- */
#define MOUNT 7u
#define PLUGINS 2u
static struct ep5_photo_core core;
static struct ep5_plugin_env env;
static struct ep5_native_ops ops;
int ep5_plugin_start(const struct ep5_plugin_env *, const void *);

/* Stands in for native_runtime.c's ui_tick: the core knows its startup phase,
 * its medium and its registered effect count, the owner does not. */
static uint32_t fixture_ui_tick(struct ep5_ui_activation *activation)
{
    return ep5_camera_ui_service_tick(&core, MOUNT, PLUGINS, activation);
}

static void boot_platform(void)
{
    ep5_photo_core_init(&core);
    module_ready = ep5_camera_ui_service_publish(&ep5_boot_platform, ep5_ui_smoke_state(),
                                                 ep5_ui_static_entry);
    ops.bytes = sizeof ops;
    ops.abi = EP5_BOOT_ABI;
    ops.ui_tick = fixture_ui_tick;
}

/* One file-task tick: Stage1 calls the owner glue with the core's ops table. */
static uint32_t tick(void)
{
    ep5_ui_owner_tick(&ops);
    return ep5_ui_service_state.phase;
}

static int check(int condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "FAIL %s\n", message);
        return 1;
    }
    return 0;
}

/* The v1 case only needs a contract-shaped backend: the module must reject the
 * core before it ever touches the card. */
static void *dummy_open(void *ctx, const char *path) { (void)ctx; (void)path; return 0; }
static int32_t dummy_read(void *ctx, void *file, uint8_t *dst, uint32_t count)
{
    (void)ctx; (void)file; (void)dst; (void)count;
    return -1;
}
static int dummy_close(void *ctx, void *file) { (void)ctx; (void)file; return -1; }

/* A start that the module rejects: the entry answers like a v1-only core. */
static int reject_entry(const struct ep5_plugin_env *e, const void *config)
{
    (void)e; (void)config;
    return EP5_CORE_UNSUPPORTED;
}

static const struct ep5_camera_ui_ops *service(void)
{
    return ep5_camera_ui_service_ops();
}

static int page_snapshot(struct ep5_camera_ui_page *page)
{
    const struct ep5_camera_ui_ops *ui = service();
    return ui && page && ui->page(ep5_ui_smoke_state(), ep5_ui_owner_mount(), page);
}

int main(int argc, char **argv)
{
    if (argc != 3) {
        fprintf(stderr, "usage: %s <case> <card-dir>\n", argv[0]);
        return 2;
    }
    const char *test = argv[1];
    root = argv[2];
    int failures = 0;
    boot_platform();
    ep5_ui_owner_surface(&surface);

    failures += check(module_ready == 1, "the additive v2 service publishes");
    failures += check(ep5_ui_service_state.published == 1, "the published word is set");

    if (!strcmp(test, "service_published_v2")) {
        failures += check(ep5_core_api_v2.v1.bytes == sizeof(struct ep5_core_api),
                          "the v1 header keeps its exact bytes");
        failures += check(ep5_core_api_v2.v1.abi == EP5_CORE_ABI && EP5_CORE_ABI == 1,
                          "ABI v1 stays 1");
        failures += check(ep5_core_api_v2.v2_bytes == sizeof(struct ep5_core_api_v2),
                          "the extension declares its own size");
        failures += check((ep5_core_api_v2.v1.capabilities & EP5_CAP_CAMERA_UI_V2) != 0,
                          "EP5_CAP_CAMERA_UI_V2 is advertised");
        failures += check((ep5_core_api_v2.v1.capabilities & 0x1fu) == 0x1fu,
                          "the five v1 capability bits are unchanged");
        failures += check(ep5_core_api_v2.service_query != 0 &&
                          ep5_core_api_v2.camera_ui_register != 0 &&
                          ep5_core_api_v2.camera_ui_unregister != 0,
                          "all three service entries exist");
        failures += check(ep5_core_api_v2.service_query(&env, EP5_CORE_CAMERA_UI) == 0,
                          "nothing is published before the module starts");
        failures += check(ep5_core_api_v2.service_query(&env, 1) == 0,
                          "service_query refuses an unknown service id");
    } else if (!strcmp(test, "start_requires_idle_core")) {
        core.phase = EP5_PHOTO_WAITING;
        tick();
        failures += check(ep5_ui_service_state.phase == EP5_UI_SERVICE_IDLE && !service(),
                          "a capture in flight blocks activation");
        failures += check(ep5_ui_service_state.retries == 0, "no attempt was spent");
        core.phase = EP5_PHOTO_IDLE;
        tick();
        failures += check(ep5_ui_service_state.phase == EP5_UI_SERVICE_RUNNING,
                          "an idle core activates the module");
        failures += check(service() != 0, "the module registered its ops");
        failures += check(ep5_ui_service_state.mount == 7,
                          "the mount lease came from the core");
        failures += check(ep5_ui_service_state.retries == 1, "one attempt was enough");
        tick();
        failures += check(ep5_ui_service_state.retries == 1, "the module starts once");
    } else if (!strcmp(test, "failure_falls_back_to_stock")) {
        /* A module (or core) that rejects start must leave nothing behind. */
        module_ready = ep5_camera_ui_service_publish(&ep5_boot_platform,
                                                     ep5_ui_smoke_state(), reject_entry);
        failures += check(module_ready == 1, "publication itself still succeeds");
        tick();
        failures += check(ep5_ui_service_state.phase == EP5_UI_SERVICE_FAILED,
                          "the rejected start latches FAILED");
        failures += check(!service(), "no vtable is published");
        failures += check(ep5_ui_service_state.retries == 1, "the attempt is counted once");
        for (unsigned i = 0; i < 3; ++i) tick();
        failures += check(ep5_ui_service_state.retries == 1,
                          "a failed activation never retries in the same boot");
        failures += check(ep5_ui_owner_ops() == 0, "the owner never sees a vtable");
        for (unsigned i = 0; i < EP5_PHOTO_MAX_EFFECTS; ++i)
            failures += check(core.owners[i] == 0, "the UI env was revoked");
    } else if (!strcmp(test, "keys_navigate_and_confirm")) {
        tick();
        struct ep5_camera_ui_page page;
        failures += check(ep5_ui_owner_mount() == 7, "the owner holds the mount lease");
        /* Nothing is drawn and no key is consumed while the menu is closed. */
        ep5_ui_owner_event(0x9004, 0);
        tick();
        failures += check(!page_snapshot(&page), "the menu is closed before any OK");
        /* OK opens ROOT, DOWN moves to FILM, OK enters it, OK toggles film on. */
        ep5_ui_owner_event(0x900c, 0);
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "OK opens ROOT");
        failures += check(fills > 0 && texts > 0, "the render surface was drawn");
        ep5_ui_owner_event(0x9006, 0);
        tick();
        failures += check(page_snapshot(&page) && page.cursor == EP5_UI_ROW_FILM,
                          "DOWN moves the cursor to FILM");
        ep5_ui_owner_event(0x900c, 0);
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_FILM, "OK enters FILM");
        failures += check(!page.film_on, "film starts off");
        ep5_ui_owner_event(0x900c, 0);
        tick();
        failures += check(page_snapshot(&page) && page.film_on, "OK confirms film on");
        ep5_ui_owner_event(0x9008, 0);
        tick();
        failures += check(page_snapshot(&page) && page.rows[1].percent == 94,
                          "LEFT trims the strength to 94%");
        failures += check(ep5_ui_owner_events() == 5,
                          "five controller events so far (open + four keys)");
        /* BACK returns to ROOT and a stale LUT token would be rejected: the
         * foreground the owner passes always comes from the module itself. */
        ep5_ui_owner_event(0x9014, 0);
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "BACK returns");
        failures += check(ep5_ui_owner_events() == 6, "the closing key was applied too");
    } else if (!strcmp(test, "render_draws_the_page")) {
        tick();
        ep5_ui_owner_event(0x900c, 0);
        tick();
        unsigned before_fills = fills, before_texts = texts;
        failures += check(before_fills > 0 && before_texts > 0, "opening drew the page");
        /* A dial event is a page change as far as rendering is concerned. */
        ep5_ui_owner_event(0x9006, 0);
        tick();
        failures += check(fills > before_fills && texts > before_texts,
                          "a key redraws through the file task");
        failures += check(opens == closes || opens == closes + 1,
                          "card handles stay balanced");
    } else if (!strcmp(test, "config_persist_write")) {
        tick();
        ep5_ui_owner_event(0x900c, 0); /* open ROOT */
        tick();
        ep5_ui_owner_event(0x9006, 0); /* FILM row */
        tick();
        ep5_ui_owner_event(0x900c, 0); /* enter FILM */
        tick();
        ep5_ui_owner_event(0x900c, 0); /* film on -> queue save */
        for (unsigned i = 0; i < 6; ++i) tick();
        struct ep5_camera_ui_page page;
        failures += check(page_snapshot(&page), "the menu is open");
        failures += check(page.cfg_state == EP5_UI_CFG_SAVED, "the record reports SAVED");
        failures += check(writes > 0, "the record was written through the veneer");
        failures += check(page.film_on, "the in-memory state matches");
    } else if (!strcmp(test, "config_persist_read")) {
        tick();
        ep5_ui_owner_event(0x900c, 0); /* open ROOT */
        for (unsigned i = 0; i < 6; ++i) tick();
        struct ep5_camera_ui_page page;
        failures += check(page_snapshot(&page), "the menu is open");
        failures += check(page.cfg_state == EP5_UI_CFG_SAVED, "the stored record decoded");
        failures += check(page.film_on, "a fresh boot restored film on");
        failures += check(writes == 0, "reading never rewrites the record");
    } else if (!strcmp(test, "key_binding_consumes_and_passes_through")) {
        /* W13: the production decision, not the W12 queue entry. Unknown and
         * closed non-OK keys stay stock; OK opens; open navigation is ours. */
        tick();
        struct ep5_camera_ui_page page;
        unsigned o = opens, r = reads, w = writes, c = closes;
        failures += check(ep5_ui_owner_armed() == 1, "an idle tick arms the hook");
        failures += check(ep5_ui_owner_key(0x9000, 0) == 0, "an unknown key stays stock");
        failures += check(ep5_ui_owner_key(0x9018, 0) == 0, "a non-controller event stays stock");
        failures += check(ep5_ui_owner_key(0x9004, 0) == 0, "UP stays stock while closed");
        failures += check(ep5_ui_owner_queued() == 0, "nothing from stock was queued");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK is the UI's while closed");
        failures += check(ep5_ui_owner_queued() == 1, "OK was queued, not applied inline");
        failures += check(opens == o && reads == r && writes == w && closes == c,
                          "the key path never touches the card");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "OK opened ROOT");
        failures += check(ep5_ui_owner_queued() == 0, "the file tick drained the queue");
        failures += check(ep5_ui_owner_key(0x9006, 0) == 1, "DOWN is consumed while open");
        failures += check(ep5_ui_owner_key(0x9000, 0) == 0, "an unknown key stays stock even open");
        tick();
        failures += check(page_snapshot(&page) && page.cursor == EP5_UI_ROW_FILM,
                          "DOWN reached the page through the queue");
        failures += check(ep5_ui_owner_events() == 2, "open + DOWN were applied");
    } else if (!strcmp(test, "key_binding_navigates_and_confirms")) {
        tick();
        struct ep5_camera_ui_page page;
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        failures += check(ep5_ui_owner_key(0x9006, 0) == 1, "DOWN to FILM");
        tick();
        failures += check(page_snapshot(&page) && page.cursor == EP5_UI_ROW_FILM, "row is FILM");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK enters FILM");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_FILM, "FILM page");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK toggles film");
        tick();
        failures += check(page_snapshot(&page) && page.film_on, "film is on");
        failures += check(ep5_ui_owner_key(0x9008, 0) == 1, "LEFT trims the strength");
        tick();
        failures += check(page_snapshot(&page) && page.rows[1].percent == 94, "94%");
        failures += check(ep5_ui_owner_key(0x9014, 0) == 1, "BACK leaves FILM");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "back on ROOT");
        /* Plugin page: DOWN to PLUGINS, OK enters, OK toggles slot 0. */
        failures += check(ep5_ui_owner_key(0x9006, 0) == 1, "DOWN to PLUGINS");
        tick();
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK enters PLUGINS");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_PLUGINS, "PLUGINS page");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK toggles plugin 0");
        tick();
        failures += check(page_snapshot(&page) && page.plugin_count == 2, "two slots");
    } else if (!strcmp(test, "key_binding_opens_the_lut_enumeration")) {
        tick();
        struct ep5_camera_ui_page page;
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens ROOT");
        tick();
        failures += check(page_snapshot(&page) && page.cursor == EP5_UI_ROW_LUT, "LUT row first");
        int entered = ep5_ui_owner_key(0x900c, 0);
        tick();
        failures += check(entered == 1, "OK is consumed by the LUT row");
        failures += check(page_snapshot(&page) && page.page == EP5_UI_LUT,
                          "the LUT enumeration page owns input");
        /* A LUT-engine key (BACK) returns to ROOT and the next BACK closes. */
        failures += check(ep5_ui_owner_key(0x9014, 0) == 1, "BACK is consumed by the LUT page");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "LUT page exits to ROOT");
    } else if (!strcmp(test, "key_binding_closes_to_stock")) {
        tick();
        struct ep5_camera_ui_page page;
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        failures += check(ep5_ui_owner_key(0x9008, 0) == 1, "a nav key is consumed");
        tick();
        failures += check(ep5_ui_owner_key(0x9014, 0) == 1, "BACK on ROOT is consumed");
        tick();
        failures += check(!page_snapshot(&page), "BACK on ROOT closes the menu");
        failures += check(ep5_ui_owner_key(0x9004, 0) == 0, "closed: UP is stock again");
        failures += check(ep5_ui_owner_key(0x9014, 0) == 0, "closed: BACK is stock again");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "closed: OK reopens");
    } else if (!strcmp(test, "key_binding_requires_a_surface")) {
        tick();
        struct ep5_camera_ui_page page;
        ep5_ui_owner_surface(0);
        failures += check(ep5_ui_owner_key(0x900c, 0) == 0,
                          "a page that cannot be drawn keeps OK stock");
        failures += check(ep5_ui_owner_render() == 0, "no surface: nothing draws");
        tick();
        failures += check(!page_snapshot(&page), "no invisible menu was opened");
        ep5_ui_owner_surface(&surface);
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "with a surface OK is the UI's");
    } else if (!strcmp(test, "key_binding_rejects_during_capture")) {
        tick();
        struct ep5_camera_ui_page page;
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        failures += check(page_snapshot(&page), "the menu is open");
        core.phase = EP5_PHOTO_WAITING;
        tick();
        failures += check(ep5_ui_owner_armed() == 0, "a capture disarms both hooks");
        failures += check(ep5_ui_owner_key(0x9006, 0) == 0, "DOWN during capture stays stock");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 0, "even OK during capture stays stock");
        failures += check(ep5_ui_owner_render() == 0, "nothing draws during capture");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT && page.cursor == 0,
                          "the rejected keys never reached the page");
        core.phase = EP5_PHOTO_IDLE;
        tick();
        failures += check(ep5_ui_owner_armed() == 1, "an idle tick re-arms the hooks");
        failures += check(ep5_ui_owner_key(0x9006, 0) == 1, "keys are the UI's again");
    } else if (!strcmp(test, "render_binding_draws_the_page")) {
        tick();
        unsigned f = fills, t = texts;
        failures += check(ep5_ui_owner_render() == 0, "closed: nothing is drawn");
        failures += check(fills == f && texts == t, "closed: the surface was untouched");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        f = fills; t = texts;
        failures += check(ep5_ui_owner_render() == 1, "open: the display site draws the page");
        failures += check(fills > f && texts > t, "the module wrote into the borrowed surface");
        f = fills; t = texts;
        failures += check(ep5_ui_owner_render() == 1 && fills > f && texts > t,
                          "a redraw needs no key: the render site is the trigger");
        failures += check(opens == closes || opens == closes + 1, "card handles stay balanced");
    } else if (!strcmp(test, "render_binding_falls_back_to_stock")) {
        tick();
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        /* Fewer than 24x9 cells: the module refuses, which must read as "stock
         * still owns the screen" and leave the surface untouched. */
        static const struct ep5_wheel_surface narrow = {0, 8, 3, surface_fill, surface_text};
        unsigned f = fills, t = texts;
        ep5_ui_owner_surface(&narrow);
        failures += check(ep5_ui_owner_render() == 0, "a refused draw reports stock");
        failures += check(fills == f && texts == t, "a refused draw writes nothing");
        ep5_ui_owner_surface(&surface);
        failures += check(ep5_ui_owner_render() == 1, "a drawable surface draws again");
    } else if (!strcmp(test, "v1_plugin_compatibility")) {
        /* A v1 plugin sees the same object it always saw. */
        int result = ep5_core_plugin_env(&env, &core, 1);
        failures += check(result == EP5_CORE_OK, "a v1 env can still be issued");
        failures += check(env.api == &ep5_core_api_v2.v1, "env->api is the v1 header");
        failures += check(env.api->bytes == sizeof(struct ep5_core_api) && env.api->abi == 1,
                          "a v1 plugin's size and ABI checks still pass");
        failures += check(env.api->photo_register != 0 && env.api->photo_unregister != 0,
                          "the v1 photo entries are still there");
        failures += check((env.api->capabilities & EP5_CORE_PHOTO) != 0,
                          "the photo capability is still offered");
        /* A stock v1 core (no v2 extension) must answer UNSUPPORTED, not fail. */
        struct ep5_core_api_v2 stock = {{sizeof(struct ep5_core_api), EP5_CORE_ABI,
            EP5_PROFILE_E108_18, EP5_CORE_PHOTO, env.api->photo_register,
            env.api->photo_unregister}, 0, 0, 0, 0};
        struct ep5_plugin_env v1env = {sizeof v1env, 2, &stock.v1, &core};
        struct ep5_look_io io = {0, dummy_open, dummy_read, dummy_close};
        struct ep5_ui_plugin_config config;
        config.bytes = sizeof config; config.io = &io; config.mount = 7;
        config.plugin_count = 2; config.store = 0; config.reserved = 0;
        failures += check(ep5_plugin_start(&v1env, &config) == EP5_CORE_UNSUPPORTED,
                          "a v1-only core answers UNSUPPORTED, never an error");
        failures += check(ep5_core_api_v2.service_query(&v1env, EP5_CORE_CAMERA_UI) == 0,
                          "a foreign env cannot query the service");
    } else {
        fprintf(stderr, "unknown case %s\n", test);
        return 2;
    }
    if (failures) return 1;
    printf("%s\n", test);
    return 0;
}
