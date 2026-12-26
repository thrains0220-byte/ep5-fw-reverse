/* SPDX-License-Identifier: GPL-3.0-or-later
 * Luminol-style in-camera UI service: top-level menu + LUT/Film/Plugins/Off/
 * Status, with a CRC-protected, atomically published SD configuration.
 *
 * This is the host-verified vertical slice. It reuses the offline candidates
 * lut_camera_menu / lut_menu / lut_bank / look_store / lut_menu_adapter as the
 * LUT browsing engine; it is NOT a production hook. The real key/render/JPEG
 * hooks and the boot-API write path are unproven (W8). Single owner serializes
 * every event, step and draw; no event or draw callback performs file IO.
 */
#ifndef EP5_CAMERA_UI_H
#define EP5_CAMERA_UI_H
#include "lut_camera_menu.h"
#include "core/camera_ui_api.h"
#include "core/plugin_config.h" /* ep5_crc32 */

/* Fixed EP5UI01 configuration record: 20-byte header + 32-byte payload. */
#define EP5_UI_CONFIG_BYTES 52u
#define EP5_UI_CONFIG_HEADER_BYTES 20u
#define EP5_UI_CONFIG_PAYLOAD_BYTES 32u
#define EP5_UI_CONFIG_VERSION 1u
#define EP5_UI_CONFIG_KIND 1u
#define EP5_UI_CONFIG_PATH "EP5LUT/UI.EP5"

struct ep5_ui_config {
    uint8_t master_off, film_on;
    uint16_t film_amount_q8;
    uint8_t plugin_mask, lut_bank;
    uint16_t lut_slot, lut_number; /* lut_slot is 1-based; 0 = no look */
    uint32_t lut_crc;
    uint16_t lut_amount_q8, lut_picture_mode;
    uint8_t lut_variant;
};

enum ep5_ui_page { EP5_UI_CLOSED = 0, EP5_UI_ROOT, EP5_UI_LUT, EP5_UI_FILM,
                   EP5_UI_PLUGINS, EP5_UI_STATUS };
enum ep5_ui_root_row { EP5_UI_ROW_LUT = 0, EP5_UI_ROW_FILM, EP5_UI_ROW_PLUGINS,
                       EP5_UI_ROW_OFF, EP5_UI_ROW_STATUS, EP5_UI_ROOT_ROWS };
enum ep5_ui_cfg_state { EP5_UI_CFG_IDLE = 0, EP5_UI_CFG_LOADING, EP5_UI_CFG_QUEUED,
                        EP5_UI_CFG_FAILED, EP5_UI_CFG_SAVED };
enum ep5_ui_row_kind { EP5_UI_ROW_NAV = 0, EP5_UI_ROW_TOGGLE, EP5_UI_ROW_VALUE,
                       EP5_UI_ROW_INFO };

/* Pointer-free display snapshot, built and consumed on the serialized UI task. */
#define EP5_UI_PAGE_ROWS 6u
#define EP5_UI_LABEL_UNITS 16u
struct ep5_ui_row {
    uint16_t label[EP5_UI_LABEL_UNITS];
    uint8_t focused, confirmed, percent, kind;
};
struct ep5_camera_ui_page {
    uint8_t page, cursor, count, cfg_state, master_off, film_on;
    uint8_t plugin_mask, plugin_count;
    uint16_t film_amount_q8;
    struct ep5_ui_row rows[EP5_UI_PAGE_ROWS];
};

/* Atomic file backend, same contract as ep5_camera_wheel_store: load returns
 * 1 for an exact record, 0 for missing, negative for error; replace returns 1
 * only after atomic publication and otherwise leaves the old record intact. */
struct ep5_camera_ui_store {
    void *ctx;
    int (*load)(void *ctx, uint32_t mount, const char *path, uint8_t record[EP5_UI_CONFIG_BYTES]);
    int (*replace)(void *ctx, uint32_t mount, const char *path, const uint8_t record[EP5_UI_CONFIG_BYTES]);
};
struct ep5_camera_ui_job {
    struct ep5_camera_ui_store store;
    uint32_t mount, ticket;
    uint8_t write;
    char path[24];
    uint8_t record[EP5_UI_CONFIG_BYTES];
};

struct ep5_camera_ui {
    struct ep5_camera_menu lut;
    struct ep5_camera_ui_store store;
    struct ep5_ui_config cfg;
    struct ep5_camera_choice restored; /* authoritative selection from the card */
    struct ep5_camera_ui_job cfg_job;
    struct ep5_look_cache cache;
    struct ep5_lut_job preload;
    uint8_t preload_bank;
    uint32_t mount, foreground, cfg_seq;
    uint8_t open, page, cursor, plugin_count;
    uint8_t cfg_state, cfg_inflight, cfg_dispatched, dirty, restore_pending, restored_valid;
};

/* Service vtable published under EP5_CORE_CAMERA_UI. ctx is the owning
 * ep5_camera_ui instance; the core/dispatcher borrows it for the module life. */
struct ep5_camera_ui_ops {
    uint32_t bytes, abi, service;
    int (*open)(void *ctx, uint32_t mount);
    void (*close)(void *ctx, uint32_t mount);
    uint32_t (*foreground)(void *ctx, uint32_t mount);
    int (*key)(void *ctx, uint32_t mount, uint32_t foreground, uint16_t key);
    int (*dial)(void *ctx, uint32_t mount, uint32_t foreground, enum ep5_camera_dial dial, int16_t detents);
    void (*release)(void *ctx, uint32_t mount, uint32_t foreground, enum ep5_camera_release reason);
    int (*step)(void *ctx, uint32_t mount);
    int (*page)(void *ctx, uint32_t mount, struct ep5_camera_ui_page *out);
    int (*draw)(void *ctx, uint32_t mount, const struct ep5_wheel_surface *surface,
                const struct ep5_camera_look_status *status);
    int (*capture)(void *ctx, uint32_t mount, struct ep5_camera_choice *out);
    int (*effect_allowed)(void *ctx, unsigned slot);
};
const struct ep5_camera_ui_ops *ep5_camera_ui_ops(void);

int ep5_camera_ui_init(struct ep5_camera_ui *ui, const struct ep5_look_io *io,
                       uint32_t mount, unsigned plugin_count);
/* W19: offer the five-row ROOT page to the stock ART list once, when the service
 * starts and before any menu is opened. Uses the bridge's proven slot-58 publish
 * and bank-entry patch; returns 1 only when the page is published and patched. */
int ep5_camera_ui_boot(struct ep5_camera_ui *ui);
int ep5_camera_ui_attach_store(struct ep5_camera_ui *ui, const struct ep5_camera_ui_store *store);
int ep5_camera_ui_open(struct ep5_camera_ui *ui, uint32_t mount);
void ep5_camera_ui_close(struct ep5_camera_ui *ui, uint32_t mount);
uint32_t ep5_camera_ui_foreground(const struct ep5_camera_ui *ui, uint32_t mount);
int ep5_camera_ui_key(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground, uint16_t key);
int ep5_camera_ui_dial(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground,
                       enum ep5_camera_dial dial, int16_t detents);
void ep5_camera_ui_release(struct ep5_camera_ui *ui, uint32_t mount, uint32_t foreground,
                           enum ep5_camera_release reason);
/* File owner calls step while busy; it drives the LUT engine and the config
 * job. Pass zero on eject. Never call from an event or draw callback. */
int ep5_camera_ui_step(struct ep5_camera_ui *ui, uint32_t mount);
int ep5_camera_ui_page(const struct ep5_camera_ui *ui, uint32_t mount, struct ep5_camera_ui_page *out);
int ep5_camera_ui_draw(const struct ep5_camera_ui *ui, uint32_t mount,
                       const struct ep5_wheel_surface *surface,
                       const struct ep5_camera_look_status *status);
/* Authoritative photo selection: the live confirmed LUT choice when current,
 * otherwise the selection restored from the card. Zeroed when none. */
int ep5_camera_ui_capture(const struct ep5_camera_ui *ui, uint32_t mount, struct ep5_camera_choice *out);
/* Per-plugin gate consulted by the photo path: master Off and the plugin mask.
 * Slot indices follow startup (LIST.TXT) order; the binding is W8 wiring. */
int ep5_camera_ui_effect_allowed(const struct ep5_camera_ui *ui, unsigned slot);
int ep5_camera_ui_film_active(const struct ep5_camera_ui *ui);

/* Detached config worker, mirroring the wheel job take/execute/finish split. */
int ep5_camera_ui_config_take(struct ep5_camera_ui *ui, uint32_t mount, struct ep5_camera_ui_job *job);
int ep5_camera_ui_config_execute(struct ep5_camera_ui_job *job);
int ep5_camera_ui_config_finish(struct ep5_camera_ui *ui, uint32_t mount,
                                const struct ep5_camera_ui_job *job, int result);

/* Record codec; decode rejects bad magic/version/CRC/trailing reserved bytes. */
int ep5_ui_config_encode(const struct ep5_ui_config *cfg, uint8_t out[EP5_UI_CONFIG_BYTES]);
int ep5_ui_config_decode(const uint8_t in[EP5_UI_CONFIG_BYTES], struct ep5_ui_config *cfg);

#endif