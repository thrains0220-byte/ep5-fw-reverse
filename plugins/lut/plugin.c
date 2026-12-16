/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "lut_plugin.h"
#include "../../firmware/core/photo_core.h"
#include "../../firmware/core/art_lut_map.h"
#define EP5_LUT_REQUIRED_CAPS (EP5_CORE_PHOTO | EP5_CAP_FRAME_CONTRACT_V1)
static struct {
    struct ep5_lut_plugin_config config;
    struct ep5_plugin_env env;
    uint32_t token,registered;
} state;

static int begin(void *context,uint32_t token)
{
    (void)context;
    if(state.token) return EP5_CORE_BUSY;
    if(!token) return EP5_CORE_INVALID;
    if(!state.config.amount) return 0;
    state.token=token;
    return 1;
}
static int process(void *context,const struct ep5_photo_pass *pass)
{
    (void)context;
    if(!pass||pass->bytes!=sizeof *pass||!state.token||pass->token!=state.token) return EP5_CORE_INVALID;
    const uint16_t *table=state.config.table;
    uint32_t values=state.config.values;
    /* W20: a 33-grid EP5LUT01 asset may carry up to three 17-grid tables
     * verbatim after the "E5M1" marker; the current ART entry's product slot
     * picks one of them.  Ordinary 17/33-grid assets are untouched. */
    if(values==EP5_LUT33_VALUES&&table&&table[0]==0x3545u&&table[1]==0x314du) {
        const struct ep5_photo_core *core=state.env.core;
        uint32_t slot=core ? core->art_lut_slot : 0u;
        if(slot<1u||slot>EP5_ART_LUT_SLOTS) return EP5_CORE_INVALID;
        table+=2u+(slot-1u)*EP5_LUT_VALUES;
        values=EP5_LUT_VALUES;
    }
    int result=ep5_film_apply(&pass->image,table,values,
                             pass->encoding,state.config.amount,0,0);
    if(result==EP5_FILM_CANCELLED) return EP5_CORE_CANCELLED;
    if(result==EP5_FILM_DISCARD) return EP5_CORE_DISCARDED;
    return result==0 ? EP5_CORE_STYLED : EP5_CORE_INVALID;
}
static void end(void *context,uint32_t token,int result)
{ (void)context; (void)result; if(token==state.token) state.token=0; }

int ep5_plugin_start(const struct ep5_plugin_env *env,const void *configuration)
{
    const struct ep5_lut_plugin_config *config=configuration;
    if(!env||env->bytes!=sizeof *env||!env->api||env->api->bytes<sizeof *env->api||
       !env->api->photo_register||!env->api->photo_unregister||!config||
       config->bytes!=sizeof *config||state.registered)
        return EP5_CORE_INVALID;
    if(env->api->abi!=EP5_CORE_ABI||env->api->profile!=EP5_PROFILE_E108_18||
       (env->api->capabilities&EP5_LUT_REQUIRED_CAPS)!=EP5_LUT_REQUIRED_CAPS)
        return EP5_CORE_UNSUPPORTED;
    /* EP5LUT01 is the only LUT configuration in contract v1.  CFG01 is a
     * Film-only asset: never reinterpret its runtime wrapper as a LUT, and do
     * not require CFG01/scratch capabilities for the legacy configuration.
     * Unknown offered capability bits are deliberately ignored. */
    if(!config->table||((uintptr_t)config->table&1u)||config->amount>256||
       (config->values!=EP5_LUT_VALUES&&config->values!=EP5_LUT33_VALUES))
        return EP5_CORE_INVALID;
    state.config=*config; state.env=*env;
    const struct ep5_photo_effect effect={sizeof effect,EP5_PHOTO_PACKED422,0,0,begin,process,end};
    int result=env->api->photo_register(env,&effect);
    if(result==EP5_CORE_OK) state.registered=1;
    return result;
}
int ep5_plugin_stop(const struct ep5_plugin_env *env)
{
    if(!env||env->bytes!=sizeof *env||!state.registered||env->owner!=state.env.owner||env->core!=state.env.core||
       env->api!=state.env.api) return EP5_CORE_INVALID;
    if(state.token) return EP5_CORE_BUSY;
    int result=env->api->photo_unregister(env);
    if(result==EP5_CORE_OK) {
        state.registered=0;
        state.config=(struct ep5_lut_plugin_config){0};
    }
    return result;
}
