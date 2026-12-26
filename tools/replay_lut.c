/* SPDX-License-Identifier: GPL-3.0-or-later
 * Host adapter for the actual LUT photo plugin. Little-endian stdin:
 * width, height, Q8 (three u32), RGB16LE 17^3, RGB8, full-range YUYV.
 * stdout: same-size packed result and an independent RGB sampler control.
 * No device APIs and no dynamic loading. */
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif
#include "../plugins/lut/lut_plugin.h"

int ep5_plugin_start(const struct ep5_plugin_env *, const void *);
int ep5_plugin_stop(const struct ep5_plugin_env *);
static struct ep5_photo_effect effect;
static int registered;

static int attach(const struct ep5_plugin_env *env, const struct ep5_photo_effect *value)
{
    if (!env || registered || !value || value->bytes != sizeof effect ||
        value->formats != EP5_PHOTO_PACKED422 || !value->begin || !value->process || !value->end)
        return EP5_CORE_INVALID;
    effect = *value;
    registered = 1;
    return EP5_CORE_OK;
}

static int detach(const struct ep5_plugin_env *env)
{
    if (!env || !registered) return EP5_CORE_INVALID;
    registered = 0;
    return EP5_CORE_OK;
}

static void rgb_control(uint8_t *pixels, size_t count, uint16_t *table, unsigned amount)
{
    for (size_t i = 0; i < count; ++i, pixels += 3) {
        uint16_t in[3], out[3];
        for (int c = 0; c < 3; ++c) in[c] = pixels[c] * 257u;
        ep5_lut_sample16(table, in, out);
        for (int c = 0; c < 3; ++c) {
            int delta = ((int)out[c] - in[c]) * (int)amount;
            int scaled = delta < 0 ? -((-delta + 128) / 256) : (delta + 128) / 256;
            pixels[c] = (uint8_t)((in[c] + scaled + 128) / 257);
        }
    }
}

int main(void)
{
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) < 0 || _setmode(_fileno(stdout), _O_BINARY) < 0)
        return 2;
#endif
    uint32_t header[3];
    static uint16_t table[EP5_LUT_VALUES];
    if (fread(header, sizeof header, 1, stdin) != 1 ||
        fread(table, sizeof table, 1, stdin) != 1) return 2;
    unsigned w = header[0], h = header[1], q = header[2];
    if (!w || !h || (w & 1) || w > 4096 || h > 4096 || q > 256) return 2;
    size_t n = (size_t)w * h;
    uint8_t *rgb = malloc(n * 5);
    if (!rgb) return 2;
    int rc = 2;
    if (fread(rgb, 5, n, stdin) != n || fgetc(stdin) != EOF) goto done;
    uint8_t *frame = rgb + n*3;
    const struct ep5_core_api api = {sizeof api, EP5_CORE_ABI, EP5_PROFILE_E108_18,
        EP5_CORE_PHOTO | EP5_CAP_FRAME_CONTRACT_V1, attach, detach};
    struct ep5_plugin_env env = {sizeof env, 1, &api, &effect};
    const struct ep5_lut_plugin_config config = {sizeof config, table, EP5_LUT_VALUES, q};
    const struct ep5_photo_pass pass = {sizeof pass, 1, {frame, n*2, w, h, w*2}, EP5_BT601_FULL_YUYV};
    if (ep5_plugin_start(&env, &config) != EP5_CORE_OK || !registered) goto done;
    int armed = effect.begin(effect.context, pass.token);
    int result = EP5_CORE_IGNORED;
    if (armed == 1) {
        result = effect.process(effect.context, &pass);
        effect.end(effect.context, pass.token, result);
    }
    if (ep5_plugin_stop(&env) != EP5_CORE_OK || registered ||
        (q ? (armed != 1 || result != EP5_CORE_STYLED) : armed != 0)) goto done;
    rgb_control(rgb, n, table, q);
    if (fwrite(frame, 2, n, stdout) == n && fwrite(rgb, 3, n, stdout) == n && !fflush(stdout))
        rc = 0;
done:
    free(rgb);
    return rc;
}
