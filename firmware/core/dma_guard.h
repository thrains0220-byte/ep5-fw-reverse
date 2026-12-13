/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef EP5_CORE_DMA_GUARD_H
#define EP5_CORE_DMA_GUARD_H
#include <stddef.h>
#include <stdint.h>

/* Frame buffer state machine owned by the base, never by a plugin:
 *
 *   FREE -> DMA_WRITE -> READY -> CPU_READ -> FREE
 *
 * Cache clean, invalidate and every barrier are base-only operations. The frozen
 * Photo ABI hands a plugin a struct ep5_image and nothing else, so add-on code
 * has no cache or MMIO entry point at all.
 *
 * Fail closed means: an illegal transition or an unsafe geometry is refused
 * before a single pixel is written, the plugin chain never runs, and that shot
 * ends with EP5_REC_IO_ERROR (0x9a06) through ep5_rec.c. It is NOT a silent
 * fallback to a stock submission. A real camera frame that does not meet the
 * alignment rule would therefore fail every shot, which is why the physical
 * frame geometry is a deployment blocker. */
#define EP5_CACHE_LINE_DEFAULT 32u
enum ep5_buf_state { EP5_BUF_FREE, EP5_BUF_DMA_WRITE, EP5_BUF_READY, EP5_BUF_CPU_READ };

struct ep5_cache_ops {
    void (*invalidate)(void *context, uintptr_t address, size_t bytes);
    void (*clean)(void *context, uintptr_t address, size_t bytes);
    void (*barrier)(void *context);
};

struct ep5_buf_guard {
    uintptr_t data;
    size_t capacity, stride, span;
    uint32_t width, height, state, maintained;
    void *context;
    const struct ep5_cache_ops *ops;
};

/* FREE -> DMA_WRITE. Refuses unaligned or inconsistent geometry, capacity and
 * stride, and any cache line that would be shared with a foreign object. */
int ep5_buf_dma_begin(struct ep5_buf_guard *, const struct ep5_cache_ops *, void *,
                      uintptr_t data, size_t capacity, size_t stride, uint32_t width,
                      uint32_t height, uint32_t line);
/* DMA_WRITE -> READY after the producer completion barrier and the invalidate
 * that makes DMA writes visible to the CPU. */
int ep5_buf_dma_done(struct ep5_buf_guard *);
/* READY -> CPU_READ. A read before completion or before the invalidate fails. */
int ep5_buf_cpu_begin(struct ep5_buf_guard *);
/* CPU_READ -> FREE, cleaning first when the CPU changed the pixels. */
int ep5_buf_cpu_done(struct ep5_buf_guard *, int dirty);
/* 1 only for an even-aligned range inside the valid rectangle of a CPU-owned
 * frame; row padding and the area past the rectangle are refused. */
int ep5_buf_cpu_range(const struct ep5_buf_guard *, uintptr_t address, size_t bytes);
/* 1 when the range intersects the guarded buffer (frame / scratch exclusion). */
int ep5_buf_overlaps(const struct ep5_buf_guard *, uintptr_t address, size_t bytes);
#endif
