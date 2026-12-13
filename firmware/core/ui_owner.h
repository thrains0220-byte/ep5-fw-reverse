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
 * surface). Both are safe to call with the UI closed; they never do file I/O. */
void ep5_ui_owner_event(uint32_t event, uint32_t param);
void ep5_ui_owner_release(uint32_t reason);
void ep5_ui_owner_surface(const struct ep5_wheel_surface *surface);
/* Diagnostics for the model probe and the host fixture. */
const struct ep5_camera_ui_ops *ep5_ui_owner_ops(void);
uint32_t ep5_ui_owner_mount(void);
uint32_t ep5_ui_owner_events(void);
#endif
