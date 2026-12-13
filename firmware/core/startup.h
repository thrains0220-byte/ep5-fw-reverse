/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_STARTUP_H
#define EP5_CORE_STARTUP_H

#include "module_manager.h"
#include "plugin_config.h"
#include "boot_policy.h"

#define EP5_STARTUP_LIMIT EP5_PHOTO_MAX_EFFECTS
#define EP5_STARTUP_CHUNK 4096u
#define EP5_STARTUP_LIST_BYTES 256u

/* LIST.TXT, in order: MODULE.E5P or MODULE.E5P ASSET.LUT/CFG, one row
 * per module. Uppercase ASCII 8.3 basenames. Blank lines, LF/CRLF and a final
 * line without LF are accepted. The platform supplies the card directory. */
struct ep5_startup_entry { char module[13], asset[13]; };
struct ep5_startup_space {
    uint8_t *arena, *asset;  /* arena is executable/writable; asset is immutable */
    size_t arena_bytes, asset_bytes;
    void *scratch;          /* platform-owned, zeroed, module-lifetime storage */
    size_t scratch_bytes;
    uint32_t execution_base;
};
struct ep5_startup_asset {
    const uint8_t *data;    /* complete verified asset file */
    uint32_t bytes, kind, crc;
    const uint16_t *table;  /* verified LUT compatibility view; null for config */
    uint32_t values, number;
};

struct ep5_startup_platform {
    void *ctx;
    /* open: 1=open, 0=missing, negative=error. ERROR/MISSING retain no
     * handle. read: bytes, 0=clean EOF, negative=error. close consumes the
     * handle even on reported failure. Bind each handle to its mount epoch. */
    int (*open)(void *, uint32_t medium, const char *name, void **file);
    int32_t (*read)(void *, void *file, uint8_t *out, uint32_t max_bytes);
    int (*close)(void *, void *file); /* zero on success */
    /* reserve: 1 transfers one slot's resources, other results retain none.
     * release frees that slot and its bound configuration. Separate slots,
     * scratch, startup and platform state require independent storage. */
    int (*reserve)(void *, unsigned slot, const struct ep5_startup_entry *, struct ep5_startup_space *);
    void (*release)(void *, unsigned slot, const struct ep5_startup_space *);
    int (*bind)(void *, unsigned slot, const struct ep5_startup_entry *,
                const struct ep5_startup_asset *, struct ep5_startup_space *,
                const void **config);
    ep5_module_exec_sync exec_sync;
    /* publish is the capture-side synchronization point. (NULL,0) revokes
     * future begins. Serialize capture acquisition AND begin with it. The
     * producer keeps the old core through the last terminal callback.
     * quiescent returns 1 only after every such reader has left the core. */
    void (*publish)(void *, struct ep5_photo_core *, uint32_t medium);
    int (*quiescent)(void *, const struct ep5_photo_core *);
};

enum ep5_startup_phase {
    EP5_BOOT_OFF, EP5_BOOT_OPEN_LIST, EP5_BOOT_READ_LIST, EP5_BOOT_CLOSE_LIST,
    EP5_BOOT_PARSE, EP5_BOOT_RESERVE, EP5_BOOT_OPEN_ASSET, EP5_BOOT_READ_ASSET,
    EP5_BOOT_CLOSE_ASSET, EP5_BOOT_OPEN_MODULE, EP5_BOOT_READ_MODULE,
    EP5_BOOT_CLOSE_MODULE, EP5_BOOT_BIND, EP5_BOOT_START, EP5_BOOT_HEALTH,
    EP5_BOOT_PUBLISH, EP5_BOOT_ACTIVE, EP5_BOOT_RETIRE, EP5_BOOT_MISSING,
    EP5_BOOT_FAILED
};
enum ep5_startup_error {
    EP5_BOOT_NO_ERROR, EP5_BOOT_MANIFEST, EP5_BOOT_IO, EP5_BOOT_ASSET,
    EP5_BOOT_SPACE, EP5_BOOT_CONFIG, EP5_BOOT_MODULE, EP5_BOOT_UNSUPPORTED,
    EP5_BOOT_UNHEALTHY
};
struct ep5_startup_slot {
    struct ep5_startup_space space;
    struct ep5_startup_asset asset;
    struct ep5_module module;
    const void *config;
};
struct ep5_startup {
    struct ep5_photo_core core;
    struct ep5_startup_platform platform;
    struct ep5_startup_slot slots[EP5_STARTUP_LIMIT];
    struct ep5_startup_entry entries[EP5_STARTUP_LIMIT];
    uint8_t list[EP5_STARTUP_LIST_BYTES], *scratch;
    size_t scratch_bytes, used;
    void *file;
    /* Optional boot policy: gates the one-shot test payload row and records why
     * a boot fell back to the original path. NULL keeps the plain behaviour. */
    struct ep5_boot_policy *policy;
    uint32_t desired_medium, working_medium, crc;
    unsigned count, reserved, drain;
    enum ep5_startup_phase phase;
    enum ep5_startup_error error;
    int retire_result; /* most recent barrier/stop status; retained images are retried on later idle ticks */
};

/* Initialize once with no live core/readers. Keep startup and scratch
 * stationary. The FILEFGND owner serializes media/retry/tick. Never hold
 * the capture/UI lock while performing file I/O or synchronizing code. */
int ep5_startup_init(struct ep5_startup *, const struct ep5_startup_platform *,
                     uint8_t *module_scratch, size_t scratch_bytes);
/* Attach the boot policy after init, before the first medium notification. */
void ep5_startup_policy(struct ep5_startup *, struct ep5_boot_policy *);
/* A new mount receives a fresh nonzero epoch, removal is zero. Repeated
 * notifications for the same epoch leave progress untouched. */
void ep5_startup_media(struct ep5_startup *, uint32_t medium);
void ep5_startup_retry(struct ep5_startup *);
/* Call only after a confirmed idle poll. Each tick does at most one file
 * operation, reads at most 4096 bytes, or advances one lifecycle stage.
 * Native operation wall time, including cache maintenance, is platform-owned. */
enum ep5_startup_phase ep5_startup_tick(struct ep5_startup *);

#endif
