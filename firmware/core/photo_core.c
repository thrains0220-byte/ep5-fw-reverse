/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "photo_core.h"
#include "camera_ui_service.h"

int ep5_core_env_valid(const struct ep5_plugin_env *env)
{
    if(!env || env->bytes != sizeof *env || !env->owner || !env->core || env->api != EP5_CORE_API_V1)
        return 0;
    const struct ep5_photo_core *core=env->core;
    for(unsigned i=0;i<EP5_PHOTO_MAX_EFFECTS;++i)if(core->owners[i]==env->owner)return 1;
    return 0;
}

static int environment(const struct ep5_plugin_env *env)
{return ep5_core_env_valid(env);}

static int register_effect(const struct ep5_plugin_env *env, const struct ep5_photo_effect *effect)
{
    if (!environment(env) || !effect || effect->bytes != sizeof *effect ||
        effect->formats != EP5_PHOTO_PACKED422 ||
        (effect->flags && effect->flags!=EP5_EFFECT_READ_ONLY && effect->flags!=EP5_EFFECT_LUT_AMOUNT) ||
        !effect->process) return EP5_CORE_INVALID;
    struct ep5_photo_core *core = env->core;
    if (core->phase != EP5_PHOTO_IDLE) return EP5_CORE_BUSY;
    if (core->count >= EP5_PHOTO_MAX_EFFECTS) return EP5_CORE_INVALID;
    /* Dense append order is the explicit plugin startup/manifest order. */
    struct ep5_photo_slot *slot = &core->slots[core->count++];
    slot->owner = env->owner;
    slot->effect = *effect;
    return EP5_CORE_OK;
}

static int unregister_owner(const struct ep5_plugin_env *env)
{
    if (!environment(env)) return EP5_CORE_INVALID;
    struct ep5_photo_core *core = env->core;
    if (core->phase != EP5_PHOTO_IDLE) return EP5_CORE_BUSY;
    uint32_t next = 0;
    for (uint32_t i=0; i<core->count; ++i)
        if (core->slots[i].owner != env->owner) core->slots[next++] = core->slots[i];
    core->count = next;
    for(unsigned i=0;i<EP5_PHOTO_MAX_EFFECTS;++i)
        if(core->owners[i]==env->owner)core->owners[i]=0;
    return EP5_CORE_OK;
}

const struct ep5_core_api_v2 ep5_core_api_v2 = {
    {sizeof(struct ep5_core_api), EP5_CORE_ABI, EP5_PROFILE_E108_18,
     EP5_CORE_PHOTO | EP5_CAP_CONFIG_CFG01 | EP5_CAP_PLATFORM_SCRATCH |
     EP5_CAP_TOKEN_SEED | EP5_CAP_FRAME_CONTRACT_V1 | EP5_CAP_CAMERA_UI_V2 | EP5_CAP_LUT_AMOUNT,
     register_effect, unregister_owner},
    sizeof(struct ep5_core_api_v2),
    ep5_core_camera_ui_register, ep5_core_camera_ui_unregister, ep5_core_camera_ui_query
};

void ep5_photo_core_init(struct ep5_photo_core *core)
{
    if (core) {
        uint8_t *bytes = (uint8_t *)core;
        for (size_t i=0; i<sizeof *core; ++i) bytes[i]=0;
    }
}

int ep5_image_contract_valid(const struct ep5_image *image)
{
    if (!ep5_image_valid(image) || ((uintptr_t)image->data & 3u)) return 0;
    size_t row=(size_t)image->width*2u;
    size_t span=(size_t)(image->height-1u)*image->stride+row;
    return span-1u<=UINTPTR_MAX-(uintptr_t)image->data;
}

int ep5_photo_frame_valid(const struct ep5_image *image, unsigned encoding,
                          uint32_t width, uint32_t height)
{
    return ep5_image_contract_valid(image) && ep5_film_layout(encoding) &&
           image->width==width && image->height==height;
}

int ep5_core_plugin_env(struct ep5_plugin_env *env, struct ep5_photo_core *core, uint32_t owner)
{
    if (!env || !core || !owner || owner<=core->issued_owner) return EP5_CORE_INVALID;
    if(core->phase!=EP5_PHOTO_IDLE)return EP5_CORE_BUSY;
    unsigned slot=0;
    while(slot<EP5_PHOTO_MAX_EFFECTS&&core->owners[slot])++slot;
    if(slot==EP5_PHOTO_MAX_EFFECTS)return EP5_CORE_INVALID;
    core->owners[slot]=owner;core->issued_owner=owner;
    env->bytes=sizeof *env; env->owner=owner; env->api=EP5_CORE_API_V1; env->core=core;
    return EP5_CORE_OK;
}

/* W12: undo an env whose owner never completed registration (a rejected camera
 * UI start). The owner id stays burned: issued_owner only moves forward. */
int ep5_core_env_revoke(struct ep5_plugin_env *env)
{
    if (!ep5_core_env_valid(env)) return EP5_CORE_INVALID;
    if (unregister_owner(env) != EP5_CORE_OK) return EP5_CORE_BUSY;
    for (unsigned i=0;i<sizeof *env;++i) ((uint8_t *)env)[i]=0;
    return EP5_CORE_OK;
}

static void finish(struct ep5_photo_core *core, int result)
{
    core->phase=EP5_PHOTO_FINISHING;
    /* Keep the capture busy throughout end callbacks: no callback can unload
     * another live module or mutate the frozen order while we iterate it. */
    for (uint32_t i=0; i<core->count; ++i)
        if ((core->armed & (1u<<i)) && core->slots[i].effect.end)
            core->slots[i].effect.end(core->slots[i].effect.context, core->token, result);
    core->armed=0; core->token=0; core->phase=EP5_PHOTO_IDLE;
}

uint32_t ep5_core_photo_begin(struct ep5_photo_core *core, uint32_t width, uint32_t height)
{
    if (!core || core->phase != EP5_PHOTO_IDLE || !core->count ||
        core->generation >= 0x7fffffffu || !width || (width&1u) || !height) return 0;
    core->token=++core->generation; core->width=width; core->height=height;
    core->armed=0; core->phase=EP5_PHOTO_BEGINNING;
    for (uint32_t i=0; i<core->count; ++i) {
        const struct ep5_photo_effect *effect=&core->slots[i].effect;
        if (core->bypass_mask & (1u<<i)) continue;
        int result=effect->begin ? effect->begin(effect->context,core->token) : 1;
        if (result < 0 || result > 1) { finish(core,EP5_CORE_FAILED); return 0; }
        if (result) core->armed |= 1u<<i;
    }
    if(!core->armed) { finish(core,EP5_CORE_OK); return 0; }
    core->phase=EP5_PHOTO_WAITING;
    return core->token;
}

static int match(const struct ep5_photo_core *core, uint32_t token)
{ return core && token && core->token==token; }

int ep5_core_photo_wait_failed(struct ep5_photo_core *core, uint32_t token)
{
    if (!match(core,token) || core->phase!=EP5_PHOTO_WAITING) return EP5_CORE_IGNORED;
    core->phase=EP5_PHOTO_DRAINING;
    return EP5_CORE_OK;
}

int ep5_core_photo_terminated(struct ep5_photo_core *core, uint32_t token)
{
    if (!match(core,token) || (core->phase!=EP5_PHOTO_WAITING && core->phase!=EP5_PHOTO_DRAINING))
        return EP5_CORE_IGNORED;
    core->phase=EP5_PHOTO_PROCESSING;
    finish(core,EP5_CORE_FAILED);
    return EP5_CORE_OK;
}

int ep5_core_photo_ready(struct ep5_photo_core *core, uint32_t token, const struct ep5_frame_backend *backend)
{
    if (!match(core,token) || core->phase!=EP5_PHOTO_WAITING) return EP5_CORE_IGNORED;
    if (!backend || !backend->claim || !backend->submit || !backend->discard) return EP5_CORE_INVALID;
    core->phase=EP5_PHOTO_PROCESSING; /* consume before any platform/plugin call */
    struct ep5_photo_pass pass;
    pass.bytes=sizeof pass; pass.token=token;
    pass.image.data=0; pass.image.capacity=0; pass.image.width=pass.image.height=0;
    pass.image.stride=0;
    unsigned encoding=0;
    if (backend->claim(backend->context,token,&pass.image,&encoding)!=1) {
        finish(core,EP5_CORE_FAILED); return EP5_CORE_FAILED;
    }
    pass.encoding=encoding;
    int result=EP5_CORE_OK;
    if (!ep5_image_contract_valid(&pass.image) ||
        pass.image.width!=core->width || pass.image.height!=core->height)
        result=EP5_CORE_DISCARDED;
    if (result==EP5_CORE_OK) {
        size_t span=(size_t)(pass.image.height-1u)*pass.image.stride+(size_t)pass.image.width*2u;
        uintptr_t first=(uintptr_t)pass.image.data, state=(uintptr_t)core;
        if (span-1u>UINTPTR_MAX-first || state>UINTPTR_MAX-(sizeof *core-1u) ||
            (first<=state+sizeof *core-1u && state<=first+span-1u)) result=EP5_CORE_DISCARDED;
    }
    /* Plan the whole chain before writes. Unrecognized packing is a stock
     * submission, never an invitation to guess a conversion from dimensions. */
    if (result==EP5_CORE_OK && ep5_film_layout(encoding)) {
        for (uint32_t i=0; i<core->count; ++i) if (core->armed & (1u<<i)) {
            const struct ep5_photo_effect *effect=&core->slots[i].effect;
            struct ep5_lut_pass isolated;
            isolated.base=pass;
            if ((core->lut_mask & (1u<<i)) && (effect->flags & EP5_EFFECT_LUT_AMOUNT)) {
                isolated.base.bytes=sizeof isolated;
                isolated.amount_q8=core->lut_amount_q8;
                isolated.table17=core->lut_table17;
            }
            int changed=effect->process(effect->context,&isolated.base);
            if (changed!=EP5_CORE_OK && changed!=EP5_CORE_STYLED) { result=EP5_CORE_DISCARDED; break; }
            if (changed==EP5_CORE_STYLED && (effect->flags & EP5_EFFECT_READ_ONLY)) {
                result=EP5_CORE_DISCARDED; break;
            }
            if (changed==EP5_CORE_STYLED) result=EP5_CORE_STYLED;
        }
    }
    if (result>=0 && backend->submit(backend->context,token,result==EP5_CORE_STYLED)!=1)
        result=EP5_CORE_DISCARDED;
    if (result<0) backend->discard(backend->context,token);
    finish(core,result);
    return result;
}
