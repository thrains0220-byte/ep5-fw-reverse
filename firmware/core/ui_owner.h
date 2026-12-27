/* SPDX-License-Identifier: GPL-3.0-or-later
 * W12: the camera-UI owner glue that lives in the Stage1 image.
 *
 * The core publish/start decision stays in CORE.BIN (firmware/core/camera_ui_service.c);
 * everything that touches the card or the stock key/render contract lives here,
 * next to the file task and the patch sites that will call it:
 *
 *   * card I/O for the look engine ("EP5LUT/INDEX.EP5", "EP5LUT/L0000001.LUT",
 *     "EP5LUT/BB/Wss.EP5") through the frozen boot API;
 *   * the atomic-looking config store at "EP5LUT/UI.EP5" (write, then read
 *     back; the record carries both CRCs, so a torn write is rejected on load);
 *   * the W8 hook surface: a controller event only queues, the render surface is
 *     borrowed, and both are applied from the FILEFGND tick.
 *
 * W13 binds both entries to the stock sites: `ep5_ui_owner_key` is called from
 * the patched GUI message-loop dispatch (0x7eab7b61) and decides per event
 * whether the UI owns it; `ep5_ui_owner_render` is called from the patched
 * `Disp_LayerCustom` entry (0x7e34e5ee) and decides whether a page is drawn.
 * Both answer 0 ("leave it to stock") unless an idle tick armed the owner, the
 * menu is in the foreground and a drawable surface is bound. A page the owner
 * cannot draw is a page it must not capture keys for.
 *
 * W8 hook3 proves the write veneer's message path is synchronous: a card write
 * blocks until the FILEFGND task has executed it. Therefore every card call
 * below is reachable only from `ep5_ui_owner_tick()` (the file task). The event
 * entry never performs file I/O, so a key callback cannot deadlock the GUI task.
 *
 * Evidence level: model-verified. No camera ran and no card was written.
 */
#ifndef EP5_CORE_UI_OWNER_H
#define EP5_CORE_UI_OWNER_H
#include "native_api.h"

struct ep5_camera_ui_ops;
struct ep5_wheel_surface;

/* Stage1 idle call point body: publish/start through the core, then drive the
 * module's own file work and the queued controller events. */
void ep5_ui_owner_tick(const struct ep5_native_ops *ops);
/* W8 hook1 (dispatcher 0x7eab775c event table) and hook2 (Disp_LayerCustom
 * surface). Both are safe to call with the UI closed; they never do file I/O.
 * `ep5_ui_owner_event` is the queue-only activation entry; W13's production
 * binding calls `ep5_ui_owner_key` (consume decision) and
 * `ep5_ui_owner_render` (draw decision) from the cave veneers. */
void ep5_ui_owner_event(uint32_t event, uint32_t param);
/* W13: 1 = the event belongs to the UI and must not reach stock, 0 = dispatch
 * it to stock unchanged. No file I/O; only reads owner state and queues. */
int ep5_ui_owner_key(uint32_t event, uint32_t param);
/* W13: 1 = the module drew the foreground page into the borrowed surface,
 * 0 = nothing was drawn and the stock draw path must run unchanged. */
int ep5_ui_owner_render(void);
/* REC send is a foreground loss, not evidence of a physical half-press.
 * The REC task only revokes input. FILEFGND releases the page when idle. */
void ep5_ui_owner_capture(void);
void ep5_ui_owner_release(uint32_t reason);
#if EP5_CAMERA_UI_ART_ENABLE
/* Serialized FILEFGND entry after verified ART focus, paired with release.
 * No production provider is known. Never call from boot or generic OK. */
int ep5_ui_owner_art_enter(void);
#endif
void ep5_ui_owner_surface(const struct ep5_wheel_surface *surface);
/* Diagnostics for the model probe and the host fixture. */
const struct ep5_camera_ui_ops *ep5_ui_owner_ops(void);
uint32_t ep5_ui_owner_mount(void);
uint32_t ep5_ui_owner_events(void);
uint32_t ep5_ui_owner_queued(void);
uint32_t ep5_ui_owner_armed(void);
#endif
