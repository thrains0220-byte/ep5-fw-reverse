/* SPDX-License-Identifier: GPL-3.0-or-later */
#include "ep5_rec.h"
static uint32_t word(const uint8_t *p)
{return (uint32_t)p[0]|(uint32_t)p[1]<<8|(uint32_t)p[2]<<16|(uint32_t)p[3]<<24;}
static void put(uint8_t *p,uint32_t n)
{for(unsigned i=0;i<4;++i)p[i]=(uint8_t)(n>>(8*i));}
static int owner(const struct ep5_rec_bridge *bridge,uintptr_t context)
{return bridge&&bridge->phase!=EP5_REC_IDLE&&context&&bridge->context==context&&bridge->core;}

int ep5_rec_begin(struct ep5_rec_bridge *bridge,struct ep5_photo_core *core,uintptr_t context,
                   uint8_t *request,size_t bytes,uint32_t width,uint32_t height)
{
    if(!bridge||bridge->phase!=EP5_REC_IDLE||bridge->generation>=0x7fffffffu||
       !core||!context||!request||bytes!=16||word(request)!=EP5_REC_QUEUE||
       word(request+4)!=1||word(request+8)!=1||word(request+12)!=EP5_REC_PACKET)
        return EP5_CORE_INVALID;
    uint32_t token=ep5_core_photo_begin(core,width,height);
    if(!token)return EP5_CORE_IGNORED;
    bridge->token=token;bridge->wire_tag=(++bridge->generation)|0x80000000u;
    bridge->context=context;bridge->core=core;bridge->status=0;bridge->phase=EP5_REC_RESERVED;
    put(request+4,bridge->wire_tag);
    return EP5_CORE_OK;
}

int ep5_rec_sent(struct ep5_rec_bridge *bridge,uint32_t status)
{
    if(!bridge||bridge->phase!=EP5_REC_RESERVED)return EP5_CORE_IGNORED;
    if(!status){bridge->phase=EP5_REC_WAITING;return EP5_CORE_OK;}
    bridge->status=status;
    if(status==EP5_REC_SEND_ERROR) {
        ep5_core_photo_terminated(bridge->core,bridge->token);
        bridge->phase=EP5_REC_FAILED;
        return EP5_CORE_FAILED;
    }
    ep5_core_photo_wait_failed(bridge->core,bridge->token);
    bridge->phase=EP5_REC_DRAINING;
    return EP5_CORE_BUSY;
}

int ep5_rec_reply(struct ep5_rec_bridge *bridge,uintptr_t context,const uint8_t *reply,int32_t received)
{
    if(!owner(bridge,context)||(bridge->phase!=EP5_REC_WAITING&&bridge->phase!=EP5_REC_DRAINING))
        return EP5_CORE_IGNORED;
    if(received<0) {
        ep5_core_photo_wait_failed(bridge->core,bridge->token);
        bridge->phase=EP5_REC_DRAINING;
        bridge->status=EP5_REC_IO_ERROR;
        return EP5_CORE_BUSY;
    }
    if(!reply||received!=12||word(reply+4)!=bridge->wire_tag||word(reply+8)!=EP5_REC_PACKET)
        return EP5_CORE_IGNORED;
    uint32_t status=(uint32_t)reply[0]|(uint32_t)reply[1]<<8;
    if(status||bridge->phase==EP5_REC_DRAINING) {
        bridge->status=status?status:EP5_REC_IO_ERROR;
        ep5_core_photo_terminated(bridge->core,bridge->token);
        bridge->phase=EP5_REC_FAILED;
        return EP5_CORE_FAILED;
    }
    bridge->status=0;bridge->phase=EP5_REC_READY;
    return EP5_CORE_OK;
}

int ep5_rec_render(struct ep5_rec_bridge *bridge,uintptr_t context,const struct ep5_frame_backend *backend)
{
    if(!owner(bridge,context)||bridge->phase!=EP5_REC_READY)return EP5_CORE_IGNORED;
    /* Consume readiness before any callback; core owns claim/submit/discard. */
    bridge->phase=EP5_REC_ENCODING;
    int result=ep5_core_photo_ready(bridge->core,bridge->token,backend);
    if(result!=EP5_CORE_OK&&result!=EP5_CORE_STYLED) {
        /* An invalid backend does not consume the core's waiting token. */
        if(bridge->core->phase==EP5_PHOTO_WAITING)
            ep5_core_photo_terminated(bridge->core,bridge->token);
        bridge->status=EP5_REC_IO_ERROR;bridge->phase=EP5_REC_FAILED;
    }
    return result;
}

int ep5_rec_terminal(const struct ep5_rec_bridge *bridge,uintptr_t context)
{
    return owner(bridge,context)&&(bridge->phase==EP5_REC_READY||bridge->phase==EP5_REC_ENCODING||
                                  bridge->phase==EP5_REC_FAILED);
}
int ep5_rec_release(struct ep5_rec_bridge *bridge,uintptr_t context)
{
    if(!ep5_rec_terminal(bridge,context))return EP5_CORE_BUSY;
    if(bridge->core->phase==EP5_PHOTO_WAITING||bridge->core->phase==EP5_PHOTO_DRAINING)
        ep5_core_photo_terminated(bridge->core,bridge->token);
    if(bridge->core->phase!=EP5_PHOTO_IDLE)return EP5_CORE_BUSY;
    bridge->wire_tag=bridge->token=bridge->status=0;bridge->context=0;bridge->core=0;
    bridge->phase=EP5_REC_IDLE;
    return EP5_CORE_OK;
}
