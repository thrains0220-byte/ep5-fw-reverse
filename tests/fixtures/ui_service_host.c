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
#include "core/setup_state.h"
#include "camera_ui.h"
#include "../../plugins/ui/ui_plugin.h"

/* Host backing for the fixed-address Setup page state (firmware/core/setup_state.h).
 * Target builds share the writable UI-tail cave at 0x7e127e6c instead. */
struct ep5_setup_state ep5_setup_host_state;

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

/* Host cells are 10x24 pixels. Keep a padded RGB plane plus a text layer
 * for the host font renderer. No assumptions about the camera framebuffer. */
enum { COLS = 40, ROWS = 12, CW = 10, CH = 24, WIDTH = COLS*CW, HEIGHT = ROWS*CH,
       PITCH = WIDTH*3 + 17, GUARD = 31 };
static unsigned fills, texts, invalid;
static unsigned char pixels[GUARD + HEIGHT*PITCH + GUARD];
static FILE *trace;
static void surface_fill(void *ctx, unsigned x, unsigned y, unsigned w, unsigned h, uint32_t rgb)
{
    (void)ctx;
    ++fills;
    if (x > COLS || y > ROWS || w > COLS-x || h > ROWS-y) { ++invalid; return; }
    for (unsigned row = y*CH; row < (y+h)*CH; ++row) {
        unsigned char *dst = pixels + GUARD + row*PITCH + x*CW*3;
        for (unsigned col = 0; col < w*CW; ++col) {
            *dst++ = (unsigned char)(rgb >> 16);
            *dst++ = (unsigned char)(rgb >> 8);
            *dst++ = (unsigned char)rgb;
        }
    }
}
static void surface_text(void *ctx, unsigned x, unsigned y, const uint16_t *text, uint32_t rgb)
{
    (void)ctx;
    ++texts;
    if (trace) fprintf(trace, "%u %u %06x", x, y, (unsigned)rgb);
    for (; *text; ++text) {
        unsigned width = *text < 128 ? 1 : 2;
        if (y >= ROWS || x > COLS-width) { ++invalid; return; }
        if (trace) fprintf(trace, " %04x", (unsigned)*text);
        x += width;
    }
    if (trace) fputc('\n', trace);
}
static const struct ep5_wheel_surface surface = {0, COLS, ROWS, surface_fill, surface_text};
static const struct ep5_wheel_surface *bound_surface = &surface;
static void set_surface(const struct ep5_wheel_surface *s)
{
    bound_surface = s;
    ep5_ui_owner_surface(s);
}
static const struct ep5_camera_ui_ops *service(void);
static int host_render(void)
{
    const struct ep5_camera_ui_ops *ui = service();
    if (!ep5_ui_owner_armed() || !bound_surface || !ui || !ui->draw) return 0;
    uint32_t mount = ep5_ui_owner_mount();
    if (!ui->foreground || !ui->foreground(ep5_ui_smoke_state(), mount)) return 0;
    struct ep5_camera_look_status status;
    memset(&status, 0, sizeof status);
    struct ep5_camera_choice choice;
    if (ui->capture && ui->capture(ep5_ui_smoke_state(), mount, &choice))
        status.choice = &choice;
    struct ep5_camera_ui *state = ep5_ui_smoke_state();
    status.preload = state->cache.active ? state->preload.status : EP5_LUT_JOB_IDLE;
    return ui->draw(ep5_ui_smoke_state(), mount, bound_surface, &status) > 0;
}

/* A counted surface with its own bounds, used where the 40x12 RGB plane above
 * does not apply. It records the extents the module asked for and nothing else. */
static unsigned counted_fills, counted_texts, counted_invalid, counted_cols, counted_rows;
static void counted_fill(void *ctx, unsigned x, unsigned y, unsigned w, unsigned h, uint32_t rgb)
{
    (void)ctx; (void)rgb;
    ++counted_fills;
    if (x > counted_cols || y > counted_rows || w > counted_cols-x || h > counted_rows-y)
        ++counted_invalid;
}
static void counted_text(void *ctx, unsigned x, unsigned y, const uint16_t *text, uint32_t rgb)
{
    (void)ctx; (void)rgb;
    ++counted_texts;
    for (; *text; ++text) {
        unsigned width = *text < 128 ? 1 : 2;
        if (y >= counted_rows || x > counted_cols-width) { ++counted_invalid; return; }
        x += width;
    }
}

/* A new stock frame is supplied by the host before each display call.
 * A closed UI must not erase the previous frame itself. */
static int snapshot(FILE *frames, int visible)
{
    unsigned f = fills, t = texts;
    memset(pixels, 0x27, sizeof pixels);
    int drawn = host_render();
    if (invalid || drawn != visible || (!visible && (fills != f || texts != t))) return 0;
    return fwrite(pixels, 1, sizeof pixels, frames) == sizeof pixels;
}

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
    if (argc != 3 && !(argc == 5 && !strcmp(argv[1], "root_pixels"))) {
        fprintf(stderr, "usage: %s <case> <card-dir>\n", argv[0]);
        return 2;
    }
    const char *test = argv[1];
    root = argv[2];
    int failures = 0;
    boot_platform();
    set_surface(&surface);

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
        unsigned f = fills, t = texts, w = writes;
        set_surface(0);
        failures += check(ep5_ui_owner_key(0x900c, 0) == 0,
                          "a page that cannot be drawn keeps OK stock");
        failures += check(host_render() == 0, "no surface: nothing draws");
        tick();
        failures += check(!page_snapshot(&page), "no invisible menu was opened");
        failures += check(fills == f && texts == t && writes == w, "no surface or card writes");
        set_surface(&surface);
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "with a surface OK is the UI's");
    } else if (!strcmp(test, "key_binding_rejects_during_capture")) {
        tick();
        struct ep5_camera_ui_page page;
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        failures += check(page_snapshot(&page), "the menu is open");
        unsigned f = fills, t = texts, w = writes;
        core.phase = EP5_PHOTO_WAITING;
        tick();
        failures += check(ep5_ui_owner_armed() == 0, "a capture disarms both hooks");
        failures += check(ep5_ui_owner_key(0x9006, 0) == 0, "DOWN during capture stays stock");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 0, "even OK during capture stays stock");
        failures += check(host_render() == 0, "nothing draws during capture");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT && page.cursor == 0,
                          "the rejected keys never reached the page");
        failures += check(fills == f && texts == t && writes == w, "no surface or card writes");
        core.phase = EP5_PHOTO_IDLE;
        tick();
        failures += check(ep5_ui_owner_armed() == 1, "an idle tick re-arms the hooks");
        failures += check(ep5_ui_owner_key(0x9006, 0) == 1, "keys are the UI's again");
    } else if (!strcmp(test, "priority_between_ticks")) {
        struct ep5_camera_ui_page page;
        tick();
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "queue opening OK");
        tick();
        failures += check(page_snapshot(&page), "menu visible");
        unsigned f = fills, t = texts, w = writes, n = ep5_ui_owner_events();
        /* This is a notification, not a key code. The caller still forwards it. */
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "queue an OK before half press");
        ep5_ui_owner_release(EP5_CAMERA_HALF_SHUTTER);
        ep5_ui_owner_event(0x900c, 0); /* even the diagnostic input cannot queue a stale OK */
        failures += check(!ep5_ui_owner_armed() && !ep5_ui_owner_queued(), "half press cancels queued OK");
        failures += check(!ep5_ui_owner_key(0x900c, 0), "OK stays stock before next tick");
        failures += check(!host_render() && !page_snapshot(&page), "half press closes now");
        tick();
        failures += check(!page_snapshot(&page) && ep5_ui_owner_events() == n, "no stale reopen after idle");
        failures += check(fills == f && texts == t && writes == w, "no stale drawing or card writes");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "fresh OK after idle");
        tick();
        failures += check(page_snapshot(&page) && host_render(), "interaction resumes");
        ep5_ui_owner_release(EP5_CAMERA_HALF_SHUTTER);
        core.phase = EP5_PHOTO_WAITING;
        f = fills; t = texts;
        failures += check(!ep5_ui_owner_key(0x900c, 0) && !host_render(), "notified before capture");
        tick();
        core.phase = EP5_PHOTO_DRAINING;
        tick();
        failures += check(!ep5_ui_owner_key(0x900c, 0) && !host_render(), "still draining");
        core.phase = EP5_PHOTO_IDLE;
        failures += check(!ep5_ui_owner_key(0x900c, 0), "idle not observed yet");
        tick();
        failures += check(fills == f && texts == t && writes == w, "quiet through drain");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "idle observed again");
    } else if (!strcmp(test, "surface_between_ticks")) {
        struct ep5_camera_ui_page page;
        tick();
        ep5_ui_owner_key(0x900c, 0);
        tick();
        failures += check(page_snapshot(&page) && page.cursor == 0, "root");
        ep5_ui_owner_key(0x9006, 0);
        unsigned f = fills, t = texts, w = writes;
        set_surface(NULL);
        ep5_ui_owner_event(0x9006, 0);
        failures += check(!ep5_ui_owner_queued(), "surface loss discards pending navigation");
        failures += check(!ep5_ui_owner_key(0x900c, 0) && !host_render(), "missing surface");
        tick();
        failures += check(page_snapshot(&page) && page.cursor == 0, "no invisible navigation");
        failures += check(fills == f && texts == t && writes == w, "no writes after invalidation");
        set_surface(&surface);
        failures += check(host_render() && ep5_ui_owner_key(0x9006, 0), "surface restored");
        tick();
        failures += check(page_snapshot(&page) && page.cursor == 1, "fresh navigation works");
    } else if (!strcmp(test, "phase_visibility_boundary")) {
        tick();
        ep5_ui_owner_key(0x900c, 0);
        tick();
        /* The service exposes phase only through tick. No invented shutter codes. */
        core.phase = EP5_PHOTO_WAITING;
        unsigned n = ep5_ui_owner_events();
        failures += check(ep5_ui_owner_key(0x9006, 0) && host_render(),
                          "without notification the old idle snapshot is still visible");
        unsigned f = fills, t = texts, w = writes;
        tick();
        failures += check(!ep5_ui_owner_queued() && !ep5_ui_owner_armed(), "busy tick cancels");
        failures += check(!ep5_ui_owner_key(0x900c, 0) && !host_render(), "busy passthrough");
        tick();
        failures += check(fills == f && texts == t && writes == w, "no further writes");
        core.phase = EP5_PHOTO_IDLE;
        tick();
        failures += check(ep5_ui_owner_events() == n && host_render(), "resumed without stale input");
    } else if (!strcmp(test, "surface_page_requirements")) {
        struct ep5_camera_ui_page page;
        /* ROOT needs 24x9, the LUT page needs 42x13. Both edges are exercised. */
        static const struct ep5_wheel_surface small = {0, 24, 9, counted_fill, counted_text};
        static const struct ep5_wheel_surface middle = {0, 41, 12, counted_fill, counted_text};
        static const struct ep5_wheel_surface large = {0, 42, 13, counted_fill, counted_text};
        tick();
        counted_cols = 24; counted_rows = 9;
        set_surface(&small);
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens on a 24x9 surface");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "ROOT on 24x9");
        failures += check(counted_fills > 0 && counted_texts > 0 && !counted_invalid,
                          "ROOT draws inside 24x9");
        unsigned f = counted_fills, t = counted_texts;
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "the LUT row accepts OK");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_LUT, "the LUT page owns input");
        failures += check(host_render() == 0, "the LUT page refuses a 24x9 surface");
        failures += check(counted_fills == f && counted_texts == t && !counted_invalid,
                          "no LUT pixels on 24x9");
        counted_cols = 41; counted_rows = 12;
        set_surface(&middle);
        failures += check(host_render() == 0, "the LUT page refuses a 41x12 surface");
        failures += check(counted_fills == f && counted_texts == t && !counted_invalid,
                          "no LUT pixels on 41x12");
        counted_cols = 42; counted_rows = 13;
        set_surface(&large);
        failures += check(host_render() == 1 && counted_fills > f && !counted_invalid,
                          "the LUT page draws on 42x13");
        failures += check(ep5_ui_owner_key(0x9014, 0) == 1, "BACK leaves the LUT page");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "back on ROOT");
        counted_cols = 41; counted_rows = 12;
        set_surface(&middle);
        f = counted_fills; t = counted_texts;
        failures += check(host_render() == 1 && counted_fills > f && counted_texts > t &&
                          !counted_invalid, "ROOT draws inside 41x12");
    } else if (!strcmp(test, "key_aliases_and_dials")) {
        struct ep5_camera_ui_page page;
        tick();
        /* Closed: RIGHT, the OK/BACK aliases and both dials stay stock. */
        failures += check(ep5_ui_owner_key(0x900a, 0) == 0 && !ep5_ui_owner_queued(),
                          "closed RIGHT stays stock");
        failures += check(ep5_ui_owner_key(0x900e, 0) == 0, "closed 0x900e stays stock");
        failures += check(ep5_ui_owner_key(0x9012, 0) == 0, "closed 0x9012 stays stock");
        failures += check(ep5_ui_owner_key(0x9016, 0) == 0, "closed 0x9016 stays stock");
        failures += check(ep5_ui_owner_key(0x9031, 1) == 0, "closed JOG passes through");
        failures += check(ep5_ui_owner_key(0x9032, -1) == 0, "closed RING passes through");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        failures += check(page_snapshot(&page) && page.cursor == 0, "ROOT cursor on the LUT row");
        unsigned n = ep5_ui_owner_events();
        failures += check(ep5_ui_owner_key(0x9031, 1) == 1 && ep5_ui_owner_queued() == 1,
                          "open JOG is the UI's");
        tick();
        failures += check(page_snapshot(&page) && page.cursor == EP5_UI_ROW_FILM &&
                          ep5_ui_owner_events() == n+1, "JOG moves the ROOT cursor");
        failures += check(ep5_ui_owner_key(0x900e, 0) == 1, "0x900e is the UI's OK");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_FILM, "0x900e enters FILM");
        failures += check(ep5_ui_owner_key(0x9032, -1) == 1, "open RING is the UI's");
        tick();
        failures += check(page_snapshot(&page) && page.rows[1].percent == 94,
                          "RING lowers the strength to 94%");
        failures += check(ep5_ui_owner_key(0x900a, 0) == 1, "0x900a is the UI's RIGHT");
        tick();
        failures += check(page_snapshot(&page) && page.rows[1].percent == 100,
                          "RIGHT raises the strength to 100%");
        failures += check(ep5_ui_owner_key(0x9012, 0) == 1, "0x9012 is the UI's OK");
        tick();
        failures += check(page_snapshot(&page) && page.film_on, "0x9012 toggles film");
        failures += check(ep5_ui_owner_key(0x9016, 0) == 1, "0x9016 is the UI's BACK");
        tick();
        failures += check(page_snapshot(&page) && page.page == EP5_UI_ROOT, "0x9016 returns to ROOT");
        failures += check(ep5_ui_owner_key(0x9016, 0) == 1, "0x9016 leaves ROOT");
        tick();
        failures += check(!page_snapshot(&page), "menu closed");
        failures += check(ep5_ui_owner_key(0x9031, 1) == 0 && ep5_ui_owner_key(0x9032, -1) == 0 &&
                          ep5_ui_owner_key(0x900a, 0) == 0,
                          "closed: dials and RIGHT pass through again");
    } else if (!strcmp(test, "root_pixels") && argc == 5) {
        FILE *frames = fopen(argv[3], "wb");
        FILE *labels = fopen(argv[4], "wb");
        if (!frames || !labels) {
            if (frames) fclose(frames);
            if (labels) fclose(labels);
            return 2;
        }
        tick();
        failures += check(snapshot(frames, 0), "closed frame");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens ROOT");
        tick();
        trace = labels;
        failures += check(snapshot(frames, 1), "ROOT frame");
        trace = NULL;
        failures += check(ep5_ui_owner_key(0x9006, 0) == 1, "DOWN moves the highlight");
        tick();
        trace = labels;
        failures += check(snapshot(frames, 1), "ROOT frame after DOWN");
        trace = NULL;
        failures += check(ep5_ui_owner_key(0x9014, 0) == 1, "BACK exits ROOT");
        tick();
        failures += check(snapshot(frames, 0), "returned to stock");
        failures += check(ep5_ui_owner_key(0x9014, 0) == 0, "BACK now passes through");
        failures += check(!fclose(labels), "close text trace");
        failures += check(!fclose(frames), "close RGB frames");
    } else if (!strcmp(test, "render_binding_draws_the_page")) {
        tick();
        unsigned f = fills, t = texts;
        failures += check(host_render() == 0, "closed: nothing is drawn");
        failures += check(fills == f && texts == t, "closed: the surface was untouched");
        failures += check(ep5_ui_owner_key(0x900c, 0) == 1, "OK opens");
        tick();
        f = fills; t = texts;
        failures += check(host_render() == 1, "open: the display site draws the page");
        failures += check(fills > f && texts > t, "the module wrote into the borrowed surface");
        f = fills; t = texts;
        failures += check(host_render() == 1 && fills > f && texts > t,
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
        set_surface(&narrow);
        failures += check(!ep5_ui_owner_key(0x9006, 0), "unusable surface passes navigation");
        failures += check(host_render() == 0, "a refused draw reports stock");
        failures += check(fills == f && texts == t, "a refused draw writes nothing");
        set_surface(&surface);
        failures += check(host_render() == 1, "a drawable surface draws again");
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
    if (failures || invalid) return 1;
    printf("%s\n", test);
    return 0;
}
