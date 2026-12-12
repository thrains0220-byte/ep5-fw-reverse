/* SPDX-License-Identifier: GPL-3.0-or-later
 * Independent second plugin: blend chroma toward neutral, preserve luma.
 */
#include "../../firmware/core/plugin_api.h"
struct mono_config { uint32_t bytes,amount; };
static struct { struct ep5_plugin_env env; uint32_t amount,token,registered; } state;
static int begin(void *context,uint32_t token)
{ (void)context; if(state.token) return EP5_CORE_BUSY; if(!state.amount) return 0; state.token=token; return 1; }
static int process(void *context,const struct ep5_photo_pass *pass)
{
    (void)context;
    if(!pass||pass->bytes!=sizeof *pass||pass->token!=state.token) return EP5_CORE_INVALID;
    unsigned cb,cr;
    switch(pass->encoding) {
    case EP5_BT601_FULL_YUYV: cb=1;cr=3;break;
    case EP5_BT601_FULL_YVYU: cb=3;cr=1;break;
    case EP5_BT601_FULL_UYVY: cb=0;cr=2;break;
    case EP5_BT601_FULL_VYUY: cb=2;cr=0;break;
    default:return EP5_CORE_INVALID;
    }
    for(uint32_t y=0;y<pass->image.height;++y) {
        uint8_t *row=pass->image.data+(size_t)y*pass->image.stride;
        for(uint32_t x=0;x<pass->image.width;x+=2) {
            uint8_t *p=row+2u*x;
            p[cb]=(uint8_t)((p[cb]*(256u-state.amount)+128u*state.amount+128u)>>8);
            p[cr]=(uint8_t)((p[cr]*(256u-state.amount)+128u*state.amount+128u)>>8);
        }
    }
    return EP5_CORE_STYLED;
}
static void end(void *context,uint32_t token,int result)
{(void)context;(void)result;if(state.token==token)state.token=0;}
int ep5_plugin_start(const struct ep5_plugin_env *env,const void *configuration)
{
    const struct mono_config *config=configuration;
    if(!env||env->bytes!=sizeof *env||!env->api||env->api->bytes<sizeof *env->api||
       env->api->abi!=EP5_CORE_ABI||env->api->profile!=EP5_PROFILE_E108_18||
       !(env->api->capabilities&EP5_CORE_PHOTO)||!env->api->photo_register||
       !env->api->photo_unregister||!config||config->bytes!=sizeof *config||
       config->amount>256||state.registered) return EP5_CORE_INVALID;
    state.env=*env;state.amount=config->amount;
    const struct ep5_photo_effect effect={sizeof effect,EP5_PHOTO_PACKED422,0,0,begin,process,end};
    int result=env->api->photo_register(env,&effect);
    if(result==EP5_CORE_OK)state.registered=1;
    return result;
}
int ep5_plugin_stop(const struct ep5_plugin_env *env)
{
    if(!env||!state.registered||env->owner!=state.env.owner||env->core!=state.env.core||
       env->api!=state.env.api) return EP5_CORE_INVALID;
    if(state.token)return EP5_CORE_BUSY;
    int result=env->api->photo_unregister(env);
    if(result==EP5_CORE_OK)state.registered=0;
    return result;
}
