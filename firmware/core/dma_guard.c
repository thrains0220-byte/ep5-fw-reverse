/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "dma_guard.h"

static int power_of_two(uint32_t value)
{
    return value && !(value & (value - 1u));
}

static void clear(struct ep5_buf_guard *guard)
{
    guard->data = 0;
    guard->capacity = guard->stride = guard->span = 0;
    guard->width = guard->height = 0;
    guard->maintained = 0;
    guard->state = EP5_BUF_FREE;
}

int ep5_buf_dma_begin(struct ep5_buf_guard *guard, const struct ep5_cache_ops *ops,
                      void *context, uintptr_t data, size_t capacity, size_t stride,
                      uint32_t width, uint32_t height, uint32_t line)
{
    size_t row, span;
    if (!guard) return 0;
    /* Every rejection leaves the guard FREE, so nothing downstream can claim or
     * write the frame: the platform falls back to the stock submission path. */
    if (!ops || !ops->invalidate || !ops->clean || !ops->barrier || guard->state != EP5_BUF_FREE ||
        !data || !width || (width & 1u) || !height || !power_of_two(line) || line < 4u)
        goto refuse;
    /* No partial cache-line sharing: the base cleans and invalidates whole lines,
     * so the start, the row pitch and the allocation must all be whole lines. */
    if ((uint32_t)(data | capacity | stride) & (line - 1u)) goto refuse;
    row = (size_t)width * 2u;
    /* A zero pitch or capacity is caught here: no row of 4:2:2 fits either. */
    if (row > stride) goto refuse;
    if (height > 1u) {
        if ((size_t)(height - 1u) > (SIZE_MAX - row) / stride) goto refuse;
        span = (size_t)(height - 1u) * stride + row;
    } else span = row;
    if (span > capacity) goto refuse;
    guard->ops = ops;
    guard->context = context;
    guard->data = data;
    guard->capacity = capacity;
    guard->stride = stride;
    guard->span = span;
    guard->width = width;
    guard->height = height;
    guard->maintained = 0;
    guard->state = EP5_BUF_DMA_WRITE;
    return 1;
refuse:
    clear(guard);
    return 0;
}

int ep5_buf_dma_done(struct ep5_buf_guard *guard)
{
    if (!guard || guard->state != EP5_BUF_DMA_WRITE || !guard->ops) return 0;
    /* Producer completion fence, invalidate the DMA-written lines, fence again.
     * A CPU read is impossible before this sequence, so a stale line can never
     * be consumed as pixels. */
    guard->ops->barrier(guard->context);
    guard->ops->invalidate(guard->context, guard->data, guard->capacity);
    guard->ops->barrier(guard->context);
    guard->maintained = 1;
    guard->state = EP5_BUF_READY;
    return 1;
}

int ep5_buf_cpu_begin(struct ep5_buf_guard *guard)
{
    if (!guard || guard->state != EP5_BUF_READY || !guard->maintained) return 0;
    guard->state = EP5_BUF_CPU_READ;
    return 1;
}

int ep5_buf_cpu_done(struct ep5_buf_guard *guard, int dirty)
{
    if (!guard || guard->state != EP5_BUF_CPU_READ || !guard->ops) return 0;
    /* Clean before handing the frame back to the encoder whenever the CPU wrote. */
    if (dirty) guard->ops->clean(guard->context, guard->data, guard->capacity);
    guard->ops->barrier(guard->context);
    clear(guard);
    return 1;
}

int ep5_buf_cpu_range(const struct ep5_buf_guard *guard, uintptr_t address, size_t bytes)
{
    size_t offset, row;
    if (!guard || guard->state != EP5_BUF_CPU_READ || !bytes || (address & 1u) || (bytes & 1u))
        return 0;
    if (address < guard->data || !guard->stride) return 0;
    offset = (size_t)(address - guard->data);
    row = offset / guard->stride;
    if (row >= guard->height) return 0;
    offset -= row * guard->stride;
    /* Only whole packed-4:2:2 samples inside the valid rectangle: row padding and
     * everything past the rectangle stay untouched. */
    if (offset > (size_t)guard->width * 2u) return 0;
    return bytes <= (size_t)guard->width * 2u - offset;
}

int ep5_buf_overlaps(const struct ep5_buf_guard *guard, uintptr_t address, size_t bytes)
{
    uintptr_t other, end;
    if (!guard || !guard->data || !guard->span || !bytes) return 0;
    if (bytes - 1u > UINTPTR_MAX - address) return 1;
    other = address + bytes - 1u;
    end = guard->data + guard->span - 1u;
    return address <= end && guard->data <= other;
}
