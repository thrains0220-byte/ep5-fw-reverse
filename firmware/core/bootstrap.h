/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_BOOTSTRAP_H
#define EP5_CORE_BOOTSTRAP_H
#include "native_api.h"
enum ep5_boot_phase { EP5_CORE_COLD,EP5_CORE_OPEN,EP5_CORE_SEEK_END,EP5_CORE_SIZE,
    EP5_CORE_REWIND,EP5_CORE_HEADER,EP5_CORE_BODY,EP5_CORE_POSITION,EP5_CORE_CLOSE,
    EP5_CORE_ZERO,EP5_CORE_SYNC,EP5_CORE_START,EP5_CORE_RUNNING,EP5_CORE_BAD_CLOSE,EP5_CORE_BAD };
struct ep5_bootstrap_platform {
    const struct ep5_boot_api *api;
    uint8_t *destination;
    size_t capacity;
    uint32_t execution_base;
    void *context;
    const struct ep5_native_ops *(*enter)(void *,uint32_t,const struct ep5_boot_api *);
};
struct ep5_bootstrap {
    struct ep5_bootstrap_platform platform;
    const struct ep5_native_ops *volatile ops;
    void *file;
    uint8_t header[64];
    uint32_t phase,file_bytes,used,initialized,memory,entry,crc,expected_crc;
};
/* Cold startup only. In-progress/active core memory is never hot-overwritten.
 * Each idle tick performs at most one native file operation or one <=4KiB
 * copy/CRC/zero stage. A successful sync must precede actual entry execution. */
int ep5_bootstrap_init(struct ep5_bootstrap *,const struct ep5_bootstrap_platform *);
enum ep5_boot_phase ep5_bootstrap_tick(struct ep5_bootstrap *);
int ep5_bootstrap_retry(struct ep5_bootstrap *);
#endif
