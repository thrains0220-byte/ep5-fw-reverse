#include "film.h"
#include "look_store.h"
#include "look_path.h"
#include "lut_menu.h"
#ifdef EP5_DIAG
#include "diag.h"
#endif

extern const volatile uint32_t ep5_control[7];
extern volatile uint32_t ep5_ready[2];
extern volatile uint32_t ep5_look_state[4];
extern volatile struct ep5_lut_menu ep5_lut_menu_storage;

/* The existing state has four words: pinned table, owner context (reused for
 * producer geometry once ready), amount/grid, and owned pool allocation. */
#define LOOK_GRID33_FLAG (1u << 16)

extern void *ep5_file_open(const char *path, const char *mode);
extern int32_t ep5_file_read(void *buffer, uint32_t size, uint32_t count, void *file);
extern int32_t ep5_file_close(void *file);
extern int ep5_pool_alloc(uint32_t bytes, void **out);
extern void ep5_pool_free(void *pointer);
#ifdef EP5_MODEL_PRELOAD
/* Provided only by the offline MN103 fixture. */
extern int ep5_model_acquire(const struct ep5_lut_menu_capture *choice,
                             struct ep5_look_selection *selection);
extern void ep5_model_release(void);
#endif

static uint16_t read16(const uint8_t *p)
{
    return (uint16_t)((unsigned)p[0] | (unsigned)p[1] << 8);
}

static uint32_t read32(const uint8_t *p)
{
    return (uint32_t)read16(p) | (uint32_t)read16(p + 2) << 16;
}

#ifndef EP5_DIAG
static const char ep5_mode_rb[] = "rb";

#ifdef EP5_MODEL_PRELOAD
#define LOOK_IO_LOCAL
#else
#define LOOK_IO_LOCAL static
#endif

LOOK_IO_LOCAL void *look_open(void *context, const char *path)
{
    char native_path[sizeof "C:\\EP5LUT\\B03\\L0000016.LUT"];
    const char *leaf = ep5_look_after_root(path);
    (void)context;
    if (!leaf) return NULL;
    if (leaf[0] == 'B' && leaf[1] == '0' && (leaf[2] == '2' || leaf[2] == '3') &&
        leaf[3] == '/')
        leaf += 4;
    if (!ep5_look_valid_leaf(leaf)) return NULL;
    native_path[0] = 'C';
    native_path[1] = ':';
    native_path[2] = '\\';
    for (unsigned i = 3; i < sizeof native_path; ++i, ++path) {
        native_path[i] = *path == '/' ? '\\' : *path;
        if (!*path)
            return ep5_file_open(native_path, ep5_mode_rb);
    }
    return NULL;
}

LOOK_IO_LOCAL int32_t look_read(void *context, void *file, uint8_t *destination, uint32_t count)
{
    (void)context;
    return ep5_file_read(destination, 1, count, file);
}

LOOK_IO_LOCAL int look_close(void *context, void *file)
{
    (void)context;
    return ep5_file_close(file);
}
#undef LOOK_IO_LOCAL
#endif

static void look_release(void)
{
    ep5_ready[0] = ep5_ready[1] = 0;
#ifdef EP5_MODEL_PRELOAD
    if (ep5_look_state[0])
        ep5_model_release();
#else
    if (ep5_look_state[3]) {
        ep5_pool_free((void *)(uintptr_t)ep5_look_state[3]);
        ep5_look_state[3] = 0;
    }
#endif
    ep5_look_state[0] = 0;
    ep5_look_state[1] = 0;
    ep5_look_state[2] = 0;
}

/* The legacy mode 3 experiment loads a look synchronously before stock send.
 * Load failure leaves this packet unchanged, but file I/O has no established
 * deadline and later failures after packet neutralization cannot be called a
 * stock fallback. This path is not approved for camera deployment. */
static void look_prepare(uint8_t *packet, const uint8_t *context)
{
#ifdef EP5_DIAG
    /* Diagnostic build: never load a look, never neutralize the packet.
     * Excluded at compile time, not merely unreachable at run time. */
    (void)packet; (void)context;
    return;
#else
    const uint8_t *settings;
    struct ep5_look_selection selection;
    /* A second send cannot free or replace a table while a shot owns it. */
    if (ep5_look_state[0])
        return;
    if (!context)
        return;
    settings = (const uint8_t *)(uintptr_t)read32(context + 84);
    if (!settings || read16(packet) != 1 || read16(packet + 2) != 3 ||
        read16(packet + 4) != 0 ||
        packet[96] != 1 || packet[157] != 0 || read16(settings + 17442) != 0)
        return;
#ifdef EP5_MODEL_PRELOAD
    struct ep5_lut_menu_capture capture;
    if (!ep5_lut_menu_capture(&ep5_lut_menu_storage, &capture) ||
        !ep5_model_acquire(&capture, &selection))
        return;
#else
    const struct ep5_look_io io = {NULL, look_open, look_read, look_close};
    struct ep5_look_cache cache;
    void *block = NULL;
    uint8_t *bytes;
    /* Mode 3 word 6 is the modeled maximum cache side. Zero retains the
     * original 17-grid budget. A larger declared budget still accepts 17. */
    unsigned side = ep5_control[6];
    unsigned table_bytes = ep5_table_bytes(side ? side : 17);
    if (!table_bytes || ep5_pool_alloc(2u * table_bytes, &block) || !block)
        return;
    bytes = (uint8_t *)block;
    if ((uintptr_t)block > UINTPTR_MAX - (2u * table_bytes - 1u) ||
        ep5_look_cache_init(&cache, bytes, table_bytes, bytes + table_bytes,
                            table_bytes) != EP5_LOOK_STOCK)
        goto discard;
    uint16_t picture_mode = settings[17471];
    uint8_t variant = settings[18147];
    struct ep5_lut_menu_capture capture;
    int menu_selected = ep5_lut_menu_capture(&ep5_lut_menu_storage, &capture);
    if (menu_selected) {
        /* Bypass before packet modification if the user selected zero. */
        if (!capture.amount_q8)
            goto discard;
        picture_mode = capture.picture_mode;
        variant = capture.variant;
    }
    if (ep5_look_load(&io, &cache, picture_mode, variant, &selection) != EP5_LOOK_APPLY)
        goto discard;
    if (menu_selected && !ep5_lut_menu_amount(&capture, selection.number, selection.look_crc,
                                               &selection.amount_q8))
        goto discard;
#endif
    if (!selection.table || !selection.amount_q8 || selection.amount_q8 > 256 ||
        (selection.values != EP5_LUT_VALUES && selection.values != EP5_LUT33_VALUES))
        goto discard;
#ifndef EP5_MODEL_PRELOAD
    if (selection.table != cache.active || selection.values > cache.capacity_bytes / 2u)
        goto discard;
    ep5_look_state[3] = (uintptr_t)block;
#endif
    /* Neutral ART list: keep RAW->YC, drop the extra filter and its colours. */
    packet[6] = packet[7] = 0;
    for (unsigned offset = 80; offset <= 90; ++offset)
        packet[offset] = 0;
    ep5_ready[0] = ep5_ready[1] = 0;
    ep5_look_state[1] = (uintptr_t)context;
    ep5_look_state[2] = selection.amount_q8 |
        (selection.values == EP5_LUT33_VALUES ? LOOK_GRID33_FLAG : 0);
    ep5_look_state[0] = (uintptr_t)selection.table;
    return;
discard:
#ifdef EP5_MODEL_PRELOAD
    ep5_model_release();
#else
    ep5_pool_free(block);
#endif
#endif
}

/* Stock clears packet geometry before send; mode 3 resolves to full size later. */
void ep5_param_before_send(uint8_t *packet, const uint8_t *context)
{
    const uint8_t *settings;
    if (ep5_control[0] != 0x43355045u ||
        packet != (uint8_t *)(uintptr_t)0x605f4510u || !context)
        return;
#ifdef EP5_DIAG
    if (ep5_control[1] == 4) {
        ep5_diag_init();
        return;
    }
#endif
    if (ep5_control[1] == 3) {
        look_prepare(packet, context);
        return;
    }
    if (ep5_control[1] != 2)
        return;
    settings = (const uint8_t *)(uintptr_t)read32(context + 84);
    if (!settings || settings[17471] != 105 || settings[18147] != 1 ||
        read16(packet) != 1 || read16(packet + 2) != 3 ||
        read16(packet + 6) != 73 || packet[96] != 1 ||
        read16(packet + 80) != 0 || read16(packet + 82) != 0 ||
        read16(packet + 84) != 0 || read16(packet + 86) != 0 ||
        read16(packet + 88) != 0 || read16(packet + 90) != 0 ||
        read16(settings + 17442) != 0 || packet[157] != 0)
        return;
    packet[157] = 1;
}

/* Called at the stock list builder's first-effect setup boundary, before the
 * worker can consume the record. Do not attach to another task or to a native
 * filter list. No new state or allocation is needed. */
extern void ep5_art_neutral_finish(void);
void ep5_art_register_finish(uint8_t *body)
{
#ifdef EP5_DIAG
    (void)body;
#else
    uintptr_t address = (uintptr_t)body;
    const uint8_t *packet = (const uint8_t *)(uintptr_t)0x605f4510u;
    if (ep5_control[0] != 0x43355045u || ep5_control[1] != 3 ||
        !ep5_look_state[0] || !(ep5_look_state[2] & 0xffffu) ||
        address < 0x605f57ecu || address > 0x605f57ecu + 7u * 84u ||
        (address - 0x605f57ecu) % 84u ||
        read32(body) != 0xb3u || read32(body + 8) != (uintptr_t)packet ||
        read16(packet) != 1 || read16(packet + 2) != 3 ||
        read16(packet + 4) || read16(packet + 6) ||
        read32(body + 52) != 0x7e40cbb1u ||
        read32(body + 60) || read32(body + 68) || read32(body + 76))
        return;
    for (unsigned i = 80; i <= 90; ++i)
        if (packet[i]) return;
    uintptr_t callback = (uintptr_t)ep5_art_neutral_finish;
    for (unsigned i = 0; i < 4; ++i)
        body[60 + i] = (uint8_t)(callback >> (8u * i));
    body[56] = 1;
#endif
}

void ep5_art_before_release(void)
{
    if (ep5_control[0] == 0x43355045u && ep5_control[1] == 1) {
        ep5_ready[0] = ep5_ready[1] = 0;
        ep5_look_state[1] = 0;
    }
    if (ep5_control[0] == 0x43355045u && ep5_control[1] == 3)
        look_release();
#ifdef EP5_DIAG
    /* Diagnostic mode: the release hook attempts to flush observations.
     * Its file-service task context and timing are not hardware verified. */
    if (ep5_control[0] == 0x43355045u && ep5_control[1] == 4) {
        ep5_ready[0] = ep5_ready[1] = 0;
        (void)ep5_diag_flush();
    }
#endif
}

void ep5_art_after_wait(const void *context, int32_t status, const uint8_t *reply)
{
    uint32_t buffer;
    if (ep5_control[0] != 0x43355045u ||
        (ep5_control[1] != 1 && ep5_control[1] != 3 && ep5_control[1] != 4))
        return;
    /* Nonzero buffer means READY or already CONSUMED for this lifecycle.
     * The observed reply tag is fixed; it cannot identify an older reply
     * arriving after release and reuse. This adapter assumes serial calls. */
    if (ep5_ready[1] || !context || status != 0 || !reply || read16(reply) != 0 ||
        read32(reply + 4) != 1 || read32(reply + 8) != 0x605f4510u)
        return;
    /* Mode 3 only arms the JPEG apply once the SD look actually loaded:
     * an active table and a nonzero amount must survive from look_prepare.
     * This binds the qualification to this shot's loaded look, so a failed
     * or stock fallback never changes pixels. */
    if (ep5_control[1] == 3 && (!ep5_look_state[0] || !ep5_look_state[2] ||
                                 ep5_look_state[1] != (uintptr_t)context))
        return;
    buffer = *(const volatile uint32_t *)(uintptr_t)0x605f455cu;
    if (buffer) {
#ifndef EP5_DIAG
        if (ep5_control[1] == 4)
            return;
        /* The next two little-endian u16s are the producer's storage width
         * and height. Latch them before the JPEG request is constructed. */
        uint32_t geometry = *(const volatile uint32_t *)(uintptr_t)0x605f4560u;
        if (!(geometry & 0xffffu) || (geometry & 1u) || !(geometry >> 16))
            return;
        ep5_look_state[1] = geometry;
#endif
        ep5_ready[1] = buffer;
        ep5_ready[0] = (uintptr_t)context;
    }
}

#ifndef EP5_DIAG
static int range_ok(uint32_t start, uint32_t size, uintptr_t request)
{
    uint32_t last;
    if (!start || !size || size - 1u > UINT32_MAX - start)
        return 0;
    last = start + size - 1u;
    if (request > UINT32_MAX - 39u)
        return 0;
    if (request >> 29 == 3 || request >> 29 == 5) {
        uint32_t alternate = (uint32_t)request ^ 0xc0000000u;
        if ((request + 39u) >> 29 != request >> 29 ||
            (start <= alternate + 39u && alternate <= last))
            return 0;
    }
    if ((start < 0x7e130000u && last >= 0x7e128010u) ||
        (start < 0xbe130000u && last >= 0xbe128010u) ||
        (start <= request + 39u && request <= last))
        return 0;
    return 1;
}
#endif

/* Candidate ABI adapter. Control stays disabled until the actual producer,
 * encoding, mapping ownership, cache and scheduling contracts are established. */
void ep5_art_before_jpeg(const uint8_t *request, const void *context)
{
#ifndef EP5_DIAG
    struct ep5_image image;
    uint32_t start, size, address;
    const uint16_t *table;
    unsigned amount, values = EP5_LUT_VALUES, encoding;
#else
    uint32_t address;
#endif
    uintptr_t req = (uintptr_t)request;
    if (ep5_control[0] != 0x43355045u || !request || req > UINT32_MAX - 39u ||
        (ep5_control[1] != 1 && ep5_control[1] != 3 && ep5_control[1] != 4))
        return;
    address = read32(request);
#ifdef EP5_DIAG
    /* Observe one matching request per release interval. The fixed reply
     * tag cannot distinguish late replies from earlier release intervals. */
    if (ep5_control[1] == 4) {
        if (ep5_ready[0] == (uintptr_t)context && ep5_ready[1] == address &&
            context && address) {
            ep5_ready[0] = 0;
            (void)ep5_diag_observe(request, context, address);
        }
        return;
    }
#endif
    if (ep5_ready[0] != (uintptr_t)context || ep5_ready[1] != address || !context || !address)
        return;
#ifndef EP5_DIAG
    if (ep5_control[1] == 3) {
        if (!ep5_look_state[2] || !ep5_look_state[0])
            return;
        table = (const uint16_t *)(uintptr_t)ep5_look_state[0];
        amount = ep5_look_state[2] & ~LOOK_GRID33_FLAG;
        if (ep5_look_state[2] & LOOK_GRID33_FLAG)
            values = EP5_LUT33_VALUES;
    } else if (ep5_control[1] == 1) {
        table = (const uint16_t *)(uintptr_t)ep5_control[6];
        amount = ep5_control[5];
        if (!table)
            return;
    } else {
        return;
    }
    start = ep5_control[2];
    size = ep5_control[3];
    if (!range_ok(start, size, req))
        return;
    if (address < start || address - start >= size ||
        read32(request + 4) != ep5_look_state[1] ||
        read32(request + 4) != read32(request + 8) || (request[36] & 2u))
        return;
    image.data = (uint8_t *)(uintptr_t)address;
    image.capacity = size - (address - start);
    image.width = read16(request + 4);
    image.height = read16(request + 6);
    image.stride = (size_t)image.width * 2u;
    encoding = ep5_control[4];
    if (!ep5_image_valid(&image) ||
        !ep5_film_layout(encoding) || !amount || amount > 256)
        return;
    uintptr_t lut_start = (uintptr_t)table;
    unsigned lut_bytes = values * sizeof(*table);
    if ((lut_start & 1u) || lut_start > UINT32_MAX - (lut_bytes - 1u))
        return;
    uint32_t lut_last = (uint32_t)lut_start + lut_bytes - 1u;
    uint32_t frame_last = address + (uint32_t)(image.stride * image.height - 1u);
    if (lut_start <= frame_last && address <= lut_last)
        return;
    if (lut_start >> 29 == 3 || lut_start >> 29 == 5) {
        if (lut_last >> 29 != lut_start >> 29 ||
            ((lut_start ^ 0xc0000000u) <= frame_last && address <= (lut_last ^ 0xc0000000u)))
            return;
    }
    /* Leave the buffer latched until release, including while applying. */
    ep5_ready[0] = 0;
    /* No callback: invalid inputs are rejected before mutation and cancellation
     * cannot leave a partially changed buffer on this synchronous test path. */
    (void)ep5_film_apply(&image, table, values, encoding, amount, NULL, NULL);
#else
    (void)req;
#endif /* !EP5_DIAG */
}
