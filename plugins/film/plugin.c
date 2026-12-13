/* SPDX-License-Identifier: GPL-3.0-or-later
 * Independent E5P1 Film FX plugin. The numerical implementation is EP5's
 * firmware/film_fx.c; this module only adapts the frozen plugin/config ABI.
 */
#include "../../firmware/core/plugin_api.h"
#include "../../firmware/core/plugin_config.h"
#include "../../firmware/film_fx.h"

#define FILM_REQUIRED_CAPABILITIES \
    (EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 | EP5_CAP_PLATFORM_SCRATCH | \
     EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1)

struct film_state {
    struct ep5_plugin_env env;
    struct ep5_film_fx_settings settings;
    void *scratch;
    size_t scratch_bytes;
    uint32_t token;
    unsigned registered;
    unsigned enabled;
};
static struct film_state state;

static uint32_t token_seed(uint32_t token)
{
    /* SplitMix32 finalizer: deterministic, full-period inputs, no address,
     * clock or process-global PRNG state. Zero is also a valid output. */
    uint32_t value = token + UINT32_C(0x9e3779b9);
    value = (value ^ (value >> 16)) * UINT32_C(0x85ebca6b);
    value = (value ^ (value >> 13)) * UINT32_C(0xc2b2ae35);
    return value ^ (value >> 16);
}

static unsigned scaled_amount(unsigned percent, uint32_t amount_q8)
{
    return (percent * amount_q8 + 128u) / 256u;
}

static int begin(void *context, uint32_t token)
{
    if (context != &state || !state.registered || !token) return EP5_CORE_INVALID;
    if (state.token) return EP5_CORE_BUSY;
    if (!state.enabled) return 0;
    state.settings.seed = token_seed(token);
    state.token = token;
    return 1;
}

static int process(void *context, const struct ep5_photo_pass *pass)
{
    if (context != &state || !state.registered || !state.token || !pass ||
        pass->bytes != sizeof *pass || pass->token != state.token ||
        !ep5_image_valid(&pass->image) || !ep5_film_layout(pass->encoding) ||
        pass->image.width > EP5_CFG01_MAX_WIDTH)
        return EP5_CORE_INVALID;

    /* Recompute from the claimed frame width before the first pixel write.
     * The start-time check uses the maximum supported width; this check keeps
     * narrower or otherwise unexpected claims fail-closed as well. */
    size_t required = ep5_film_fx_scratch_bytes(pass->image.width, &state.settings);
    if (required > state.scratch_bytes || (required && !state.scratch))
        return EP5_CORE_INVALID;
    if (state.scratch_bytes) {
        size_t span = (size_t)(pass->image.height - 1u) * pass->image.stride +
                      (size_t)pass->image.width * 2u;
        if (ep5_region_overlap((uintptr_t)pass->image.data, span,
                               (uintptr_t)state.scratch, state.scratch_bytes))
            return EP5_CORE_INVALID;
    }

    int result = ep5_film_fx_apply(&pass->image, pass->encoding, &state.settings,
                                   state.scratch, state.scratch_bytes, 0, 0);
    if (result == EP5_FILM_INVALID) return EP5_CORE_INVALID;
    if (result == EP5_FILM_CANCELLED) return EP5_CORE_CANCELLED;
    if (result == EP5_FILM_DISCARD) return EP5_CORE_DISCARDED;
    return result ? EP5_CORE_FAILED : EP5_CORE_STYLED;
}

static void end(void *context, uint32_t token, int result)
{
    (void)result;
    if (context == &state && token == state.token) state.token = 0;
}

static int valid_environment(const struct ep5_plugin_env *env)
{
    return env && env->bytes == sizeof *env && env->owner && env->core && env->api &&
           env->api->bytes >= sizeof *env->api && env->api->abi == EP5_CORE_ABI &&
           env->api->profile == EP5_PROFILE_E108_18 &&
           env->api->photo_register && env->api->photo_unregister;
}

int ep5_plugin_start(const struct ep5_plugin_env *env, const void *configuration)
{
    const struct ep5_plugin_runtime_config *config = configuration;
    if (state.registered) return EP5_CORE_BUSY;
    if (!valid_environment(env)) return EP5_CORE_INVALID;
    if ((env->api->capabilities & FILM_REQUIRED_CAPABILITIES) != FILM_REQUIRED_CAPABILITIES)
        return EP5_CORE_UNSUPPORTED;
    if (!config ||
        config->header.bytes != sizeof *config ||
        config->header.kind != EP5_CONFIG_KIND_FILM_FX ||
        config->header.version != EP5_CFG01_VERSION || !config->payload)
        return EP5_CORE_INVALID;

    const uint8_t *payload = config->payload;
    uint32_t amount = ep5_le32(payload);
    unsigned grain = payload[4], halation = payload[5], bloom = payload[6];
    unsigned tint = payload[7], clarity = payload[8];
    if (amount > 256u || grain > 100u || halation > 100u || bloom > 100u ||
        tint > EP5_FILM_HALO_RED || clarity > 100u || ep5_le32(payload + 12) != 0u ||
        payload[9] || payload[10] || payload[11])
        return EP5_CORE_INVALID;
    for (unsigned i = 16; i < EP5_CFG01_FILM_PAYLOAD_BYTES; ++i)
        if (payload[i]) return EP5_CORE_INVALID;

#ifdef EP5_FILM_PLUGIN_GRAIN_ONLY
    /* The deployable variant is intentionally grain-only. Reject spatial
     * controls instead of silently accepting and ignoring them. */
    if (halation || bloom || clarity) return EP5_CORE_UNSUPPORTED;
    if (config->scratch_bytes) return EP5_CORE_INVALID;
#endif
    if (config->scratch_bytes > EP5_CFG01_MAX_SCRATCH_BYTES ||
        (config->scratch_bytes && (!config->scratch || ((uintptr_t)config->scratch & 7u))))
        return EP5_CORE_INVALID;

    struct ep5_film_fx_settings settings;
    settings.grain = scaled_amount(grain, amount);
    settings.halation = scaled_amount(halation, amount);
    settings.bloom = scaled_amount(bloom, amount);
    settings.clarity = scaled_amount(clarity, amount);
    settings.halo_tint = tint;
    settings.seed = 0; /* Replaced from each token in begin. */
    size_t maximum = ep5_film_fx_scratch_bytes(EP5_CFG01_MAX_WIDTH, &settings);
    if (maximum > config->scratch_bytes) return EP5_CORE_INVALID;
    state.settings = settings;
    state.scratch = config->scratch;
    state.scratch_bytes = config->scratch_bytes;
    state.enabled = state.settings.grain || state.settings.halation ||
                    state.settings.bloom || state.settings.clarity;
    state.env = *env;

    const struct ep5_photo_effect effect = {
        sizeof effect, EP5_PHOTO_PACKED422, 0, &state, begin, process, end
    };
    int result = env->api->photo_register(env, &effect);
    if (result != EP5_CORE_OK) {
        state = (struct film_state){0};
        return result;
    }
    state.registered = 1;
    return EP5_CORE_OK;
}

int ep5_plugin_stop(const struct ep5_plugin_env *env)
{
    if (!valid_environment(env) || !state.registered || env->owner != state.env.owner ||
        env->core != state.env.core || env->api != state.env.api)
        return EP5_CORE_INVALID;
    if (state.token) return EP5_CORE_BUSY;
    int result = env->api->photo_unregister(env);
    if (result != EP5_CORE_OK) return result;
    state = (struct film_state){0};
    return EP5_CORE_OK;
}
