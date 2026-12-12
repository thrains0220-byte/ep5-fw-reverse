/* Offline host fixture. A private anonymous page stands in for the two
 * producer words read by the ordinary entry. No camera or ROM is used. */
#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <sys/mman.h>
#include "film.h"

volatile uint32_t fixture_control[7], ep5_ready[2], ep5_look_state[4];
extern const volatile uint32_t ep5_control[7] __attribute__((alias("fixture_control")));
extern void ep5_art_after_wait(const void *, int32_t, const uint8_t *);
extern void ep5_art_before_jpeg(const uint8_t *, const void *);
extern void ep5_art_before_release(void);
void ep5_model_release(void) {}

enum { WIDTH = 4608, HEIGHT = 3456, GUARD = 16, BYTES = WIDTH * HEIGHT * 2 };
static uint8_t frame[BYTES + 2 * GUARD], request[40], context;
static uint16_t table[EP5_LUT33_VALUES];
static uint32_t reply[] = {0, 1, 0x605f4510u};
static volatile uint32_t *producer;

static uint32_t address(const void *pointer)
{
    assert((uintptr_t)pointer <= UINT32_MAX);
    return (uint32_t)(uintptr_t)pointer;
}

static void set_request(unsigned w, unsigned h)
{
    uint32_t words[] = {address(frame + GUARD), w | h << 16, w | h << 16};
    memcpy(request, words, sizeof words);
}

static void complete(void)
{
    ep5_art_after_wait(&context, 0, (const uint8_t *)reply);
}

static void begin(unsigned side, unsigned w, unsigned h)
{
    unsigned bytes = 2u * w * h;
    fixture_control[0] = 0x43355045u;
    fixture_control[1] = side == 17 ? 1 : 3;
    fixture_control[2] = address(frame);
    fixture_control[3] = bytes + 2u * GUARD;
    fixture_control[4] = EP5_BT601_FULL_YUYV;
    fixture_control[5] = 256;
    fixture_control[6] = address(table);
    if (side == 33) {
        /* SD loader publication and grid propagation are exercised by the
         * separate MN103 runtime tests. Here model an already pinned table. */
        ep5_look_state[0] = address(table);
        ep5_look_state[1] = address(&context);
        ep5_look_state[2] = 256u | (1u << 16);
    }
    producer[0] = address(frame + GUARD);
    producer[1] = w | h << 16;
    set_request(w, h);
}

static void release(void)
{
    ep5_art_before_release();
    assert(!ep5_ready[0] && !ep5_ready[1]);
}

static void make_inversion(unsigned side)
{
    size_t i = 0;
    for (unsigned b = 0; b < side; ++b)
        for (unsigned g = 0; g < side; ++g)
            for (unsigned r = 0; r < side; ++r) {
                unsigned rgb[] = {r, g, b};
                for (unsigned c = 0; c < 3; ++c)
                    table[i++] = 65535u - (rgb[c] * 65535u + (side - 1u) / 2u) / (side - 1u);
            }
}

static void test_qualification(unsigned side)
{
    uint8_t *p = frame + GUARD;
    make_inversion(side);
    for (unsigned shot = 0; shot < 2; ++shot) {
        for (unsigned i = 0; i < 16; i += 2) { p[i] = 180; p[i + 1] = 128; }
        begin(side, 4, 2);
        producer[1] = 0;
        complete();
        assert(!ep5_ready[1]);
        producer[1] = 4u | (2u << 16);
        complete();
        ep5_art_after_wait(&context, -1, NULL);
        unsigned saved = fixture_control[4];
        fixture_control[4] = 0;
        ep5_art_before_jpeg(request, &context);
        fixture_control[4] = saved;
        request[36] = 2;
        ep5_art_before_jpeg(request, &context);
        request[36] = 0;
        volatile uint32_t *table_ptr = side == 17 ? &fixture_control[6] : &ep5_look_state[0];
        uint32_t saved_table = *table_ptr;
        *table_ptr = address(p);
        ep5_art_before_jpeg(request, &context);
        *table_ptr = UINT32_MAX - 1u;
        ep5_art_before_jpeg(request, &context);
        *table_ptr = saved_table + 1u;
        ep5_art_before_jpeg(request, &context);
        *table_ptr = saved_table;
        set_request(2, 1);
        ep5_art_before_jpeg(request, &context);
        set_request(2, 4);
        producer[1] = 2u | (4u << 16); /* The live producer changes after wait. */
        ep5_art_before_jpeg(request, &context);
        assert(ep5_ready[0] == address(&context) && p[0] == 180 && p[14] == 180);
        set_request(4, 2);
        ep5_art_before_jpeg(request, &context);
        complete();
        ep5_art_before_jpeg(request, &context);
        assert(!ep5_ready[0] && ep5_ready[1] == address(p));
        for (unsigned i = 0; i < 16; i += 2) assert(p[i] == 75 && p[i + 1] == 128);
        release();
    }
}

static void test_full_frame(void)
{
    uint8_t *p = frame + GUARD;
    make_inversion(33);
    memset(frame, 0xa5, sizeof frame);
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x) {
            size_t i = 2u * (y * WIDTH + x);
            p[i] = (uint8_t)(7u * x + 3u * y);
            p[i + 1] = 128;
        }
    begin(33, WIDTH, HEIGHT);
    complete();
    ep5_art_before_jpeg(request, &context);
    for (unsigned y = 0; y < HEIGHT; ++y)
        for (unsigned x = 0; x < WIDTH; ++x) {
            size_t i = 2u * (y * WIDTH + x);
            unsigned expected = 255u - ((7u * x + 3u * y) & 255u);
            assert(p[i] == expected && p[i + 1] == 128);
        }
    for (unsigned i = 0; i < GUARD; ++i)
        assert(frame[i] == 0xa5 && frame[GUARD + BYTES + i] == 0xa5);
    release();
}

int main(void)
{
    void *page = mmap((void *)(uintptr_t)0x605f4000, 4096, PROT_READ | PROT_WRITE,
                      MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    /* An occupied address is an error; the hint never replaces another mapping. */
    assert(page == (void *)(uintptr_t)0x605f4000);
    producer = (volatile uint32_t *)((uint8_t *)page + 0x55c);
    test_qualification(17);
    test_qualification(33);
    test_full_frame();
    assert(munmap(page, 4096) == 0);
    return 0;
}
