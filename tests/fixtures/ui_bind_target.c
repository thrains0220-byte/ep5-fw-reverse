/* SPDX-License-Identifier: GPL-3.0-or-later
 * W13 MN103 binding fixture.
 *
 * This file is compiled by the pinned mn10300-elf toolchain and executed inside
 * the E-M10 CPU model next to the REAL delivered Stage1 image
 * (`build/.../stage1.bin` inside `MAIN.overlay.bin`). It owns only the things
 * the delivery does not: a synthetic camera-UI service vtable (foreground/draw
 * decisions under fixture control), a synthetic native ops table that hands the
 * owner a RUNNING activation, and a surface whose fill/text counters the host
 * probe reads.
 *
 * Two entry points, both `noreturn` so the host can start them with a plain PC +
 * stack and stop them at a sentinel:
 *
 *   ep5_probe()            the W13 key/render decision checks on the target ABI;
 *   ep5_fixture_state(m)   arm/disarm the real owner before each stock-site case
 *                          in the host probe (m = W13_STATE_*).
 *
 * No camera, no SD card, no firmware execution beyond the model. */
#include "../../firmware/core/native_api.h"
#include "../../firmware/core/ui_owner.h"
#include "../../firmware/camera_ui.h"
#include "../../firmware/lut_wheel_draw.h"

/* Host probe <-> fixture channel; fixed emulator mappings only. */
#define CONFIG ((volatile uint32_t *)0x2f000000u)
#define RESULT ((volatile uint32_t *)0x2f000100u)

/* Function pointers the host probe fills in from the built Stage1 symbols. */
#define CALL_TICK    ((ep5_tick_fn)CONFIG[0])
#define CALL_SURFACE ((ep5_surface_fn)CONFIG[1])
#define CALL_KEY     ((ep5_key_fn)CONFIG[2])
#define CALL_RENDER  ((ep5_render_fn)CONFIG[3])
#define CALL_ARMED   ((ep5_u32_fn)CONFIG[4])
#define CALL_QUEUED  ((ep5_u32_fn)CONFIG[5])

/* Offsets the fixture publishes back so the host can drive the state between
 * stock-site cases without duplicating a single struct layout. */
#define OUT_FG       6u
#define OUT_FILLS    7u
#define OUT_TEXTS    8u
#define OUT_DRAW     9u
#define OUT_CAPTURE  10u
#define OUT_ARMED    11u
#define OUT_QUEUED   12u

typedef uint32_t (*ep5_tick_fn)(const struct ep5_native_ops *);
typedef void (*ep5_surface_fn)(const struct ep5_wheel_surface *);
typedef int (*ep5_key_fn)(uint32_t, uint32_t);
typedef int (*ep5_render_fn)(void);
typedef uint32_t (*ep5_u32_fn)(void);

enum {
    W13_STATE_CLOSED = 0,   /* armed, menu closed, drawable */
    W13_STATE_OPEN = 1,     /* armed, menu in the foreground */
    W13_STATE_CAPTURE = 2,  /* core withholds the vtable: disarmed */
    W13_STATE_DRAW_FAIL = 3,/* armed + open, the module refuses to draw */
    W13_STATE_NO_SURFACE = 4/* armed + open, nothing bound to draw into */
};

static struct {
    uint32_t fg, capture, draw_result;
    unsigned fills, texts;
    uint32_t armed_seen, queued_seen;
} fixture;

static void fixture_done(uint32_t marker)
{
    ((void (*)(void))marker)();
}

/* ---- surface the module is asked to draw into ---- */
static void surface_fill(void *ctx, unsigned x, unsigned y, unsigned w, unsigned h, uint32_t rgb)
{
    (void)ctx; (void)x; (void)y; (void)w; (void)h; (void)rgb;
    ++fixture.fills;
}
static void surface_text(void *ctx, unsigned x, unsigned y, const uint16_t *text, uint32_t rgb)
{
    (void)ctx; (void)x; (void)y; (void)text; (void)rgb;
    ++fixture.texts;
}
static const struct ep5_wheel_surface surface = {0, 40, 12, surface_fill, surface_text};

/* ---- synthetic camera-UI service (the delivery's real one is the module) ---- */
static int c_open(void *ctx, uint32_t mount) { (void)ctx; (void)mount; return 1; }
static void c_close(void *ctx, uint32_t mount) { (void)ctx; (void)mount; }
static uint32_t c_foreground(void *ctx, uint32_t mount) { (void)ctx; (void)mount; return fixture.fg; }
static int c_key(void *ctx, uint32_t mount, uint32_t fg, uint16_t key)
{ (void)ctx; (void)mount; (void)fg; (void)key; return 1; }
static int c_dial(void *ctx, uint32_t mount, uint32_t fg, enum ep5_camera_dial dial, int16_t detents)
{ (void)ctx; (void)mount; (void)fg; (void)dial; (void)detents; return 1; }
static void c_release(void *ctx, uint32_t mount, uint32_t fg, enum ep5_camera_release reason)
{ (void)ctx; (void)mount; (void)fg; (void)reason; }
static int c_step(void *ctx, uint32_t mount) { (void)ctx; (void)mount; return 0; }
static int c_page(void *ctx, uint32_t mount, struct ep5_camera_ui_page *out)
{ (void)ctx; (void)mount; (void)out; return 1; }
static int c_draw(void *ctx, uint32_t mount, const struct ep5_wheel_surface *s,
                  const struct ep5_camera_look_status *status)
{
    (void)ctx; (void)mount; (void)status;
    if (!fixture.draw_result || !s || !s->fill || !s->text) return 0;
    s->fill(s->ctx, 0, 0, s->columns, s->rows, 0x101418u);
    s->text(s->ctx, 0, 0, 0, 0xffffffu);
    return 1;
}
static int c_capture(void *ctx, uint32_t mount, struct ep5_camera_choice *out)
{ (void)ctx; (void)mount; (void)out; return 0; }
static int c_allowed(void *ctx, unsigned slot) { (void)ctx; (void)slot; return 1; }

static const struct ep5_camera_ui_ops fixture_ops = {
    sizeof fixture_ops, EP5_UI_ABI, EP5_CORE_CAMERA_UI,
    c_open, c_close, c_foreground, c_key, c_dial, c_release,
    c_step, c_page, c_draw, c_capture, c_allowed
};

/* The core's answer: RUNNING + vtable on an idle tick, PUBLISHED only while a
 * capture is in flight. This is the exact decision camera_ui_service.c makes. */
static struct ep5_native_ops nops;

static uint32_t fixture_ui_tick(struct ep5_ui_activation *activation)
{
    activation->mount = 7;
    activation->plugins = 2;
    if (fixture.capture) {
        activation->ops = 0;
        activation->ctx = 0;
        activation->flags = EP5_UI_STATUS_PUBLISHED;
        return activation->flags;
    }
    activation->ops = &fixture_ops;
    activation->ctx = (void *)&fixture;
    activation->flags = EP5_UI_STATUS_PUBLISHED | EP5_UI_STATUS_RUNNING;
    return activation->flags;
}

static void publish(void)
{
    CONFIG[OUT_FG] = (uint32_t)(uintptr_t)&fixture.fg;
    CONFIG[OUT_FILLS] = (uint32_t)(uintptr_t)&fixture.fills;
    CONFIG[OUT_TEXTS] = (uint32_t)(uintptr_t)&fixture.texts;
    CONFIG[OUT_DRAW] = (uint32_t)(uintptr_t)&fixture.draw_result;
    CONFIG[OUT_CAPTURE] = (uint32_t)(uintptr_t)&fixture.capture;
    CONFIG[OUT_ARMED] = (uint32_t)(uintptr_t)&fixture.armed_seen;
    CONFIG[OUT_QUEUED] = (uint32_t)(uintptr_t)&fixture.queued_seen;
}

/* The host re-enters here before every stock-site case. */
__attribute__((section(".text.probe"), noreturn))
void ep5_fixture_state(uint32_t mode)
{
    fixture.fg = mode == W13_STATE_OPEN || mode == W13_STATE_DRAW_FAIL ||
                 mode == W13_STATE_NO_SURFACE;
    fixture.capture = mode == W13_STATE_CAPTURE;
    fixture.draw_result = mode != W13_STATE_DRAW_FAIL;
    CALL_TICK(&nops);
    if (mode == W13_STATE_NO_SURFACE) CALL_SURFACE(0);
    else CALL_SURFACE(&surface);
    if (mode == W13_STATE_OPEN) CALL_TICK(&nops); /* drain, keep armed */
    fixture.armed_seen = CALL_ARMED();
    fixture.queued_seen = CALL_QUEUED();
    fixture_done(0x2800fff4u);
    for (;;) {}
}

__attribute__((section(".text.probe"), noreturn))
void ep5_probe(void)
{
    unsigned fills, texts;
    nops.bytes = sizeof nops;
    nops.abi = EP5_BOOT_ABI;
    nops.ui_tick = fixture_ui_tick;
    publish();

    /* 1. Arm through the production path, bind a surface, prove the closed menu
     * owns only OK and that unknown keys and closed navigation stay stock. */
    fixture.fg = 0;
    fixture.capture = 0;
    fixture.draw_result = 1;
    CALL_TICK(&nops);
    CALL_SURFACE(&surface);
    RESULT[1] = CALL_ARMED();
    RESULT[2] = (uint32_t)CALL_KEY(0x9000u, 0);
    RESULT[3] = (uint32_t)CALL_KEY(0x9004u, 0);
    RESULT[4] = (uint32_t)CALL_KEY(0x900cu, 0);
    RESULT[5] = CALL_QUEUED();

    /* 2. Background: the display site must not draw. */
    RESULT[6] = (uint32_t)CALL_RENDER();
    CALL_TICK(&nops); /* drains OK; the fixture open keeps fg at 0 */
    RESULT[20] = CALL_QUEUED();

    /* 3. Foreground: the display site draws exactly once into the surface. */
    fixture.fg = 1;
    CALL_TICK(&nops);
    fills = fixture.fills;
    texts = fixture.texts;
    RESULT[7] = (uint32_t)CALL_RENDER();
    RESULT[8] = fixture.fills - fills;
    RESULT[9] = fixture.texts - texts;

    /* 4. A capture disarms: keys and draws return to stock. */
    fixture.capture = 1;
    CALL_TICK(&nops);
    RESULT[10] = CALL_ARMED();
    RESULT[11] = (uint32_t)CALL_KEY(0x9006u, 0);
    RESULT[12] = (uint32_t)CALL_RENDER();
    RESULT[13] = CALL_QUEUED();

    /* 5. An idle tick re-arms and the key belongs to the UI again. */
    fixture.capture = 0;
    CALL_TICK(&nops);
    RESULT[14] = (uint32_t)CALL_KEY(0x9006u, 0);
    CALL_TICK(&nops);
    RESULT[15] = (uint32_t)CALL_RENDER();

    /* 6. A module that refuses to draw reports stock and writes nothing. */
    fixture.draw_result = 0;
    fills = fixture.fills;
    texts = fixture.texts;
    RESULT[16] = (uint32_t)CALL_RENDER();
    RESULT[17] = fixture.fills - fills;
    RESULT[18] = fixture.texts - texts;
    fixture.draw_result = 1;

    /* 7. BACK is the UI's while open. */
    RESULT[19] = (uint32_t)CALL_KEY(0x9014u, 0);
    RESULT[0] = 1;
    fixture_done(0x2800fff0u);
    for (;;) {}
}
