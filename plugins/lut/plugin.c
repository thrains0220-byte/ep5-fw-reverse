/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "lut_plugin.h"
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
    if(!pass||!state.token||pass->token!=state.token) return EP5_CORE_INVALID;
    unsigned amount=state.config.amount, values=state.config.values;
    const uint16_t *table=state.config.table;
    if(pass->bytes==sizeof(struct ep5_lut_pass) &&
       (state.env.api->capabilities&EP5_CAP_LUT_AMOUNT)) {
        const struct ep5_lut_pass *lut=(const struct ep5_lut_pass *)pass;
        amount=lut->amount_q8;
        if(lut->table17) { table=lut->table17; values=EP5_LUT_VALUES; }
        if(!amount||amount>256) return EP5_CORE_INVALID;
    } else if(pass->bytes!=sizeof *pass) return EP5_CORE_INVALID;
    int result=ep5_film_apply(&pass->image,table,values,
                             pass->encoding,amount,0,0);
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
    const struct ep5_photo_effect effect={sizeof effect,EP5_PHOTO_PACKED422,
        (env->api->capabilities&EP5_CAP_LUT_AMOUNT)?EP5_EFFECT_LUT_AMOUNT:0,0,begin,process,end};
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
