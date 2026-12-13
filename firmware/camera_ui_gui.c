#include "camera_ui_gui.h"
#include "core/plugin_api.h"
#include "object_bytes.h"

/* Singleton binding, mirroring the single-instance core service. Production
 * binds the object into the GUI controller table (0x602bedd0) at W8; the host
 * model keeps one bound UI so the proven dispatch semantics are testable. */
static struct ep5_camera_ui *bound_ui;
static uint32_t bound_mount;
static struct ep5_ui_gui_object gui_object;
static uint8_t gui_matrix[8u*EP5_UI_GUI_STATES];

/* Event table: stock key codes (>=0x8000) plus the two ART dial events. Rows
 * index the state x event matrix. Dial parameter encoding is a host convention
 * (param1 = signed detents); the production message parameter semantics are
 * W8-unproven and are not guessed here. */
static const struct ep5_ui_event gui_events[8]={
    {0x9004u,0u}, /* UP */
    {0x9006u,1u}, /* DOWN */
    {0x9008u,2u}, /* LEFT */
    {0x900au,3u}, /* RIGHT */
    {0x900cu,4u}, /* OK */
    {0x9014u,5u}, /* BACK */
    {0x9031u,6u}, /* jog dial */
    {0x9032u,7u}  /* control ring */
};

uint8_t ep5_ui_gui_state_of(const struct ep5_camera_ui *ui)
{
    if (!ui)
        return 0;
    switch (ui->page) {
    case EP5_UI_ROOT:
        return ui->cursor<EP5_UI_ROOT_ROWS?(uint8_t)(1u+ui->cursor):0u;
    case EP5_UI_FILM:
        return ui->cursor==0u?EP5_UI_ST_FILM_TOGGLE:EP5_UI_ST_FILM_AMOUNT;
    case EP5_UI_PLUGINS:
        return EP5_UI_ST_PLUGINS;
    case EP5_UI_STATUS:
        return EP5_UI_ST_STATUS;
    case EP5_UI_LUT:
        return EP5_UI_ST_LUT;
    default:
        return 0;
    }
}

/* Key callback: forward the stock event to the UI engine, then report the new
 * flat state as a transition word (low byte = new state, high 0 = keep the
 * descriptor). Returning 0 keeps the current state. */
static uint32_t key_transition(void *object, uint32_t event)
{
    struct ep5_ui_gui_object *o=(struct ep5_ui_gui_object *)object;
    uint8_t old=o->state;
    if (!bound_ui)
        return 0;
    ep5_camera_ui_key(bound_ui, bound_mount, bound_ui->foreground, event);
    uint8_t next=ep5_ui_gui_state_of(bound_ui);
    if (next && next!=old)
        return (uint32_t)next;
    return 0;
}

static uint32_t cb_root(void *o, uint32_t e, uint32_t p1, const void *p2)
{ (void)p1;(void)p2; return key_transition(o,e); }
static uint32_t cb_film(void *o, uint32_t e, uint32_t p1, const void *p2)
{ (void)p1;(void)p2; return key_transition(o,e); }
static uint32_t cb_plugins(void *o, uint32_t e, uint32_t p1, const void *p2)
{ (void)p1;(void)p2; return key_transition(o,e); }
static uint32_t cb_status(void *o, uint32_t e, uint32_t p1, const void *p2)
{ (void)p1;(void)p2; return key_transition(o,e); }
static uint32_t cb_lut(void *o, uint32_t e, uint32_t p1, const void *p2)
{ (void)p1;(void)p2; return key_transition(o,e); }

/* Dial callback: host convention param1 = signed detents. Production dial
 * parameter semantics are W8-unproven; this routes to the existing dial API. */
static uint32_t cb_dial(void *o, uint32_t e, uint32_t p1, const void *p2)
{
    (void)o;(void)p2;
    if (!bound_ui)
        return 0;
    int detents=(int)(int32_t)p1;
    if (e==0x9031u)
        ep5_camera_ui_dial(bound_ui, bound_mount, bound_ui->foreground, EP5_CAMERA_MAIN_DIAL, (int16_t)detents);
    else if (e==0x9032u)
        ep5_camera_ui_dial(bound_ui, bound_mount, bound_ui->foreground, EP5_CAMERA_SUB_DIAL, (int16_t)detents);
    return 0; /* dials adjust values, not focus state */
}

static const ep5_ui_callback gui_callbacks[6]={
    cb_root, cb_film, cb_plugins, cb_status, cb_lut, cb_dial
};

static const struct ep5_ui_descriptor gui_descriptor={
    EP5_UI_GUI_STATES, 0u,
    8u, 0u, 8u,
    gui_matrix, gui_callbacks, gui_events,
    0, 0, /* enter/exit arrays: none (production enter/exit wiring is W8) */
    0u, {0u,0u,0u} /* byte-wide matrix */
};
static const struct ep5_ui_descriptor *gui_table[1]={&gui_descriptor};

static void build_matrix(void)
{
    for (unsigned row=0;row<8u;++row) {
        for (unsigned st=1;st<=EP5_UI_GUI_STATES;++st) {
            uint8_t cb;
            if (row>=6u)
                cb=5u; /* dial */
            else if (st<=EP5_UI_ST_ROOT_STATUS)
                cb=0u; /* root */
            else if (st<=EP5_UI_ST_FILM_AMOUNT)
                cb=1u; /* film */
            else if (st==EP5_UI_ST_PLUGINS)
                cb=2u;
            else if (st==EP5_UI_ST_STATUS)
                cb=3u;
            else
                cb=4u; /* lut */
            gui_matrix[row*EP5_UI_GUI_STATES+(st-1u)]=cb;
        }
    }
}

uint32_t ep5_ui_gui_read_state(const void *object)
{
    const struct ep5_ui_gui_object *o=(const struct ep5_ui_gui_object *)object;
    return o?((uint32_t)o->descriptor<<8)|o->state:0u;
}

uint32_t ep5_ui_gui_read_callback(const void *object)
{
    const struct ep5_ui_gui_object *o=(const struct ep5_ui_gui_object *)object;
    return o?o->callback:EP5_UI_GUI_IDLE_CALLBACK;
}

uint32_t ep5_ui_gui_dispatch(void *object, uint32_t event,
                             uint32_t param1, const void *param2)
{
    struct ep5_ui_gui_object *o=(struct ep5_ui_gui_object *)object;
    if (!o)
        return EP5_UI_GUI_NULL_OBJECT;
    if (o->descriptor<1u || o->descriptor>o->count || !o->table)
        return EP5_UI_GUI_STATE_RANGE;
    const struct ep5_ui_descriptor *d=o->table[o->descriptor-1u];
    if (!d || o->state<1u || o->state>d->states)
        return EP5_UI_GUI_STATE_RANGE;
    /* event lookup (0x7eab789f): miss -> unknown event */
    uint32_t row=EP5_UI_GUI_IDLE_CALLBACK;
    for (unsigned i=0;i<d->events;++i) {
        if (d->event_table[i].event==event) {
            row=d->event_table[i].row;
            break;
        }
    }
    if (row==EP5_UI_GUI_IDLE_CALLBACK || row>=d->rows)
        return EP5_UI_GUI_UNKNOWN_EVENT;
    uint32_t index=row*d->states+(o->state-1u);
    uint32_t cbidx=d->wide?((const uint16_t *)d->matrix)[index]
                          :((const uint8_t *)d->matrix)[index];
    o->callback=(uint16_t)cbidx;
    ep5_ui_callback cb=d->callbacks?d->callbacks[cbidx]:0;
    if (!cb) {
        o->callback=EP5_UI_GUI_IDLE_CALLBACK;
        return EP5_UI_GUI_NULL_CALLBACK;
    }
    uint32_t ret=cb(o,event,param1,param2);
    o->callback=EP5_UI_GUI_IDLE_CALLBACK; /* reset immediately after return */
    uint32_t high=(ret>>8)&0xffu, low=ret&0xffu;
    if (high || low) {
        /* Proven migration (W8 hook1 B): exit[old state-1] first, then update
         * descriptor/state, then enter[new state-1]. A 0 return is passthrough
         * and triggers neither exit nor enter. */
        uint8_t old_state=o->state;
        if (d->exit && old_state>=1u && old_state<=d->states && d->exit[old_state-1u])
            d->exit[old_state-1u](o,event,param1,param2);
        if (high)
            o->descriptor=(uint8_t)high;
        if (low)
            o->state=(uint8_t)low;
        const struct ep5_ui_descriptor *nd=
            (o->descriptor>=1u && o->descriptor<=o->count && o->table)?
            o->table[o->descriptor-1u]:0;
        if (nd && nd->enter && o->state>=1u && o->state<=nd->states && nd->enter[o->state-1u])
            nd->enter[o->state-1u](o,event,param1,param2);
    }
    return EP5_UI_GUI_OK;
}

int ep5_ui_gui_bind(struct ep5_camera_ui *ui, uint32_t mount)
{
    if (!ui || !mount || mount!=ui->mount || !ui->open)
        return 0;
    bound_ui=ui;
    bound_mount=mount;
    build_matrix();
    ep5_zero_bytes(&gui_object, sizeof gui_object);
    gui_object.descriptor=1u;
    gui_object.state=ep5_ui_gui_state_of(ui);
    gui_object.count=1u;
    gui_object.table=gui_table;
    gui_object.callback=EP5_UI_GUI_IDLE_CALLBACK;
    gui_object.dispatch=ep5_ui_gui_dispatch;
    gui_object.read_state=ep5_ui_gui_read_state;
    gui_object.read_callback=ep5_ui_gui_read_callback;
    return gui_object.state!=0u;
}

struct ep5_ui_gui_object *ep5_ui_gui_object(void)
{
    return &gui_object;
}

const struct ep5_ui_descriptor *ep5_ui_gui_descriptor(void)
{
    return &gui_descriptor;
}