/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host negative controls for the real buffer guard: state transitions, cache
 * maintenance order and geometry. Addresses are synthetic host buffers.
 */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "dma_guard.h"
#include "plugin_api.h"

#define DATA ((uintptr_t)0x12000000u)
#define LINE EP5_CACHE_LINE_DEFAULT
#define WIDTH 8u
#define HEIGHT 4u
#define STRIDE 32u
#define CAPACITY (STRIDE * HEIGHT)

static char order[16];
static unsigned used;
static struct ep5_buf_guard guard;

static void mark(char letter)
{
    assert(used < sizeof order);
    order[used++] = letter;
}

static void ops_invalidate(void *context, uintptr_t address, size_t bytes)
{
    assert(context == (void *)order);
    assert(used && order[used - 1] == 'b'); /* never invalidate without a fence */
    assert(address == DATA && bytes == CAPACITY);
    mark('i');
}

static void ops_clean(void *context, uintptr_t address, size_t bytes)
{
    assert(context == (void *)order);
    assert(address == DATA && bytes == CAPACITY);
    mark('c');
}

static void ops_barrier(void *context)
{
    assert(context == (void *)order);
    mark('b');
}

static const struct ep5_cache_ops ops = {ops_invalidate, ops_clean, ops_barrier};

static void reset(void)
{
    memset(&guard, 0, sizeof guard);
    memset(order, 0, sizeof order);
    used = 0;
}

static int begin(size_t capacity, size_t stride, uint32_t width, uint32_t height, uint32_t line)
{
    return ep5_buf_dma_begin(&guard, &ops, order, DATA, capacity, stride, width, height, line);
}

static int begin_ok(void)
{
    return begin(CAPACITY, STRIDE, WIDTH, HEIGHT, LINE);
}

int main(int argc, char **argv)
{
    const char *test;
    assert(argc == 2);
    test = argv[1];

    if (!strcmp(test, "legal_cycle")) {
        reset();
        assert(begin_ok() == 1 && guard.state == EP5_BUF_DMA_WRITE && guard.span == 112);
        assert(ep5_buf_cpu_begin(&guard) == 0 && guard.state == EP5_BUF_DMA_WRITE);
        assert(ep5_buf_dma_done(&guard) == 1 && guard.state == EP5_BUF_READY);
        assert(used == 3 && !strcmp(order, "bib"));
        assert(ep5_buf_cpu_begin(&guard) == 1 && guard.state == EP5_BUF_CPU_READ);
        assert(ep5_buf_cpu_range(&guard, DATA, 16) == 1);
        assert(ep5_buf_cpu_range(&guard, DATA + STRIDE, 16) == 1);
        assert(ep5_buf_cpu_range(&guard, DATA + 3u * STRIDE, 16) == 1);
        assert(ep5_buf_cpu_done(&guard, 1) == 1 && guard.state == EP5_BUF_FREE && !guard.data);
        assert(used == 5 && !strcmp(order, "bibcb"));
        assert(ep5_buf_cpu_done(&guard, 1) == 0);
        assert(ep5_buf_cpu_begin(&guard) == 0);
    } else if (!strcmp(test, "clean_only_when_dirty")) {
        reset();
        assert(begin_ok() == 1 && ep5_buf_dma_done(&guard) == 1 && ep5_buf_cpu_begin(&guard) == 1);
        assert(ep5_buf_cpu_done(&guard, 0) == 1);
        assert(!strcmp(order, "bibb"));
    } else if (!strcmp(test, "read_before_dma_complete")) {
        reset();
        assert(begin_ok() == 1);
        /* No pixels may be read while the producer still owns the buffer. */
        assert(ep5_buf_cpu_begin(&guard) == 0);
        assert(ep5_buf_cpu_range(&guard, DATA, 16) == 0);
        assert(used == 0 && guard.maintained == 0);
        assert(ep5_buf_dma_done(&guard) == 1);
        assert(ep5_buf_cpu_begin(&guard) == 1 && ep5_buf_cpu_range(&guard, DATA, 16) == 1);
    } else if (!strcmp(test, "double_dma_begin")) {
        reset();
        assert(begin_ok() == 1);
        /* A second producer claim drops the frame instead of sharing it. */
        assert(begin_ok() == 0 && guard.state == EP5_BUF_FREE && !guard.data);
        assert(ep5_buf_cpu_begin(&guard) == 0 && ep5_buf_dma_done(&guard) == 0);
        assert(ep5_buf_dma_begin(&guard, 0, order, DATA, CAPACITY, STRIDE, WIDTH, HEIGHT, LINE) == 0);
        assert(begin_ok() == 1);
    } else if (!strcmp(test, "unaligned_frame")) {
        reset();
        assert(begin(CAPACITY, STRIDE, WIDTH, HEIGHT, LINE) == 1);
        reset();
        /* A frame start that is not a whole cache line shares lines with others. */
        assert(ep5_buf_dma_begin(&guard, &ops, order, DATA + 2u, CAPACITY, STRIDE, WIDTH, HEIGHT,
                                 LINE) == 0);
        reset();
        /* Row pitch must be whole lines, or one line holds two rows. */
        assert(begin(CAPACITY, STRIDE + 8u, WIDTH, HEIGHT, LINE) == 0);
        reset();
        /* An allocation that ends inside a line cannot be cleaned safely. */
        assert(begin(CAPACITY + 8u, STRIDE, WIDTH, HEIGHT, LINE) == 0);
        reset();
        assert(begin(CAPACITY, STRIDE, WIDTH, HEIGHT, LINE + 1u) == 0);
        reset();
        assert(begin(CAPACITY, STRIDE, WIDTH, HEIGHT, 0) == 0);
    } else if (!strcmp(test, "unaligned_access")) {
        reset();
        assert(begin_ok() == 1 && ep5_buf_dma_done(&guard) == 1 && ep5_buf_cpu_begin(&guard) == 1);
        assert(ep5_buf_cpu_range(&guard, DATA + 1u, 16) == 0);
        assert(ep5_buf_cpu_range(&guard, DATA, 15) == 0);
        assert(ep5_buf_cpu_range(&guard, DATA, 0) == 0);
        /* Row padding and beyond-the-rectangle must stay untouched. */
        assert(ep5_buf_cpu_range(&guard, DATA + 16u, 2) == 0);
        assert(ep5_buf_cpu_range(&guard, DATA + 16u, 17) == 0);
        assert(ep5_buf_cpu_range(&guard, DATA + STRIDE, 16) == 1);
        assert(ep5_buf_cpu_range(&guard, DATA + STRIDE, 17) == 0);
        assert(ep5_buf_cpu_range(&guard, DATA + STRIDE + 14u, 2) == 1);
        assert(ep5_buf_cpu_range(&guard, DATA - 2u, 2) == 0);
        assert(ep5_buf_cpu_range(&guard, DATA + HEIGHT * STRIDE, 2) == 0);
    } else if (!strcmp(test, "bad_geometry")) {
        reset();
        assert(begin(CAPACITY, STRIDE, WIDTH + 1u, HEIGHT, LINE) == 0);
        reset();
        assert(begin(CAPACITY, STRIDE, 0, HEIGHT, LINE) == 0);
        reset();
        assert(begin(CAPACITY, STRIDE, WIDTH, 0, LINE) == 0);
        reset();
        assert(begin(64u, 16u, 16u, 4u, 4u) == 0); /* stride < width*2 */
        reset();
        assert(begin(STRIDE, STRIDE, WIDTH, HEIGHT, LINE) == 0); /* span > capacity */
        reset();
        assert(begin(CAPACITY, STRIDE, WIDTH, 0x20000000u, LINE) == 0); /* span overflow */
        reset();
        assert(ep5_buf_dma_begin(&guard, &ops, order, 0, CAPACITY, STRIDE, WIDTH, HEIGHT, LINE) == 0);
        reset();
        assert(ep5_buf_dma_begin(&guard, &ops, order, DATA, 0, STRIDE, WIDTH, HEIGHT, LINE) == 0);
        const struct ep5_cache_ops broken = {ops_invalidate, ops_clean, 0};
        assert(ep5_buf_dma_begin(&guard, &broken, order, DATA, CAPACITY, STRIDE, WIDTH, HEIGHT,
                                 LINE) == 0);
    } else if (!strcmp(test, "frame_scratch_overlap")) {
        reset();
        assert(begin_ok() == 1);
        assert(ep5_buf_overlaps(&guard, DATA, 2) == 1);
        assert(ep5_buf_overlaps(&guard, DATA + 64u, 64u) == 1);
        assert(ep5_buf_overlaps(&guard, DATA + 110u, 2) == 1); /* last valid byte */
        assert(ep5_buf_overlaps(&guard, DATA + 112u, 2) == 0);
        assert(ep5_buf_overlaps(&guard, DATA + 112u, 0) == 0);
        /* Past the valid rectangle: row pitch padding is still inside the frame. */
        assert(ep5_buf_overlaps(&guard, DATA + STRIDE - 2u, 2) == 1);
        assert(ep5_buf_overlaps(&guard, DATA - 2u, 2) == 0);
        reset();
        assert(ep5_buf_overlaps(&guard, DATA, 2) == 0);
    } else if (!strcmp(test, "maintenance_order")) {
        reset();
        assert(begin_ok() == 1);
        /* Nothing may be invalidated or cleaned before the producer completes. */
        assert(used == 0);
        assert(ep5_buf_dma_done(&guard) == 1);
        assert(!strcmp(order, "bib"));
        assert(guard.maintained == 1);
    } else if (!strcmp(test, "abi_has_no_cache_op")) {
        /* The frozen Photo ABI exposes exactly registration and capabilities;
         * a plugin can never reach cache maintenance or MMIO. */
        assert(EP5_CORE_ABI == 1);
        assert(sizeof(struct ep5_core_api) == 4u * sizeof(uint32_t) + 2u * sizeof(void *));
        assert(offsetof(struct ep5_core_api, capabilities) == 12u);
        assert(offsetof(struct ep5_core_api, photo_register) == 16u);
        assert(offsetof(struct ep5_core_api, photo_unregister) == 16u + sizeof(void *));
        assert(offsetof(struct ep5_photo_pass, token) == 4u);
        assert(offsetof(struct ep5_photo_pass, image) == 8u);
    } else return 2;

    puts(test);
    return 0;
}
