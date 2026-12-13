#ifndef EP5_CAMERA_UI_GUI_H
#define EP5_CAMERA_UI_GUI_H

/* Stock-shaped GUI input contract for the camera UI service.
 *
 * W8 proved (docs/EP5_UI_HOOKS_V1.md, proven-static) that production keys reach
 * a GUI state-machine dispatcher at 0x7eab775c with the signature
 *   A0=object, D0=event, D1=param1, A1=param2 ; ret [d2,d3,a2,a3],48
 * and a fixed 32-byte controller object + descriptor layout. This header models
 * that exact shape so the UI input layer integrates without a rewrite: the UI
 * is a state-machine object, keys are events resolved through an 8-byte event
 * table into a state x event matrix of callback indices, and a callback returns
 * a transition word (high byte = new descriptor index, low byte = new state,
 * 0 = keep). The production dispatcher address is NOT redefined here; the host
 * model below replicates its proven return codes and transition semantics so
 * the contract is testable off-camera. Binding the object into the live GUI
 * controller table and executing real callbacks is W8 hook work.
 */

#include <stdint.h>
#include <stddef.h>
#include "camera_ui.h"

#ifdef __cplusplus
extern "C" {
#endif

struct ep5_ui_descriptor;

/* Callback: (object, event, param1, param2) -> transition word. */
typedef uint32_t (*ep5_ui_callback)(void *object, uint32_t event,
                                    uint32_t param1, const void *param2);
typedef uint32_t (*ep5_ui_dispatch_fn)(void *object, uint32_t event,
                                       uint32_t param1, const void *param2);
typedef uint32_t (*ep5_ui_read_state_fn)(const void *object);
typedef uint32_t (*ep5_ui_read_cb_fn)(const void *object);

/* 8-byte event-table entry: event u32 + matrix row u32 (descriptor +16). */
struct ep5_ui_event {
    uint32_t event;
    uint32_t row;
};

/* Descriptor layout proven at 0x7eab78d6 / 0x7eab789f (u16 unless noted):
 * +0 states(byte) +2 rows +6 event entries +8 matrix base +12 callback table
 * +16 event table +20 enter array +24 exit array +28 width flag(byte). */
struct ep5_ui_descriptor {
    uint8_t states;                 /* +0 */
    uint8_t reserved0;              /* +1 */
    uint16_t rows;                  /* +2 */
    uint16_t reserved2;             /* +4 */
    uint16_t events;                /* +6 */
    const void *matrix;             /* +8 state x event -> callback index */
    const ep5_ui_callback *callbacks; /* +12 */
    const struct ep5_ui_event *event_table; /* +16 */
    const ep5_ui_callback *enter;   /* +20 (NULL = none) */
    const ep5_ui_callback *exit;    /* +24 (NULL = none) */
    uint8_t wide;                   /* +28 0=byte matrix, non0=u16 */
    uint8_t reserved29[3];          /* +29..31 */
};

/* 32-byte controller object proven at 0x7eab76e5 / 0x7eab787a / 0x7eab7890. */
struct ep5_ui_gui_object {
    uint8_t descriptor;             /* +0 current descriptor index (1-based) */
    uint8_t state;                  /* +1 current state (1-based) */
    uint8_t count;                  /* +2 descriptor count */
    uint8_t reserved3;              /* +3 */
    const struct ep5_ui_descriptor *const *table; /* +4 */
    uint16_t callback;              /* +8 last callback index, idle 0xffff */
    uint8_t reserved10[6];          /* +10..15 */
    ep5_ui_dispatch_fn dispatch;    /* +16 (production: 0x7eab775c) */
    ep5_ui_read_state_fn read_state;/* +20 (production: 0x7eab787a) */
    ep5_ui_read_cb_fn read_callback;/* +24 (production: 0x7eab7890) */
    uint8_t reserved28[4];          /* +28..31 */
};

/* Flat 1-based GUI states for the UI descriptor (state count = 10). */
enum ep5_ui_gui_state {
    EP5_UI_ST_ROOT_LUT=1,
    EP5_UI_ST_ROOT_FILM=2,
    EP5_UI_ST_ROOT_PLUGINS=3,
    EP5_UI_ST_ROOT_OFF=4,
    EP5_UI_ST_ROOT_STATUS=5,
    EP5_UI_ST_FILM_TOGGLE=6,
    EP5_UI_ST_FILM_AMOUNT=7,
    EP5_UI_ST_PLUGINS=8,
    EP5_UI_ST_STATUS=9,
    EP5_UI_ST_LUT=10,
    EP5_UI_GUI_STATES=10
};

/* Dispatcher return codes proven at 0x7eab775c. */
#define EP5_UI_GUI_OK 0u
#define EP5_UI_GUI_NULL_OBJECT 1u
#define EP5_UI_GUI_STATE_RANGE 2u
#define EP5_UI_GUI_UNKNOWN_EVENT 3u
#define EP5_UI_GUI_NULL_CALLBACK 4u
#define EP5_UI_GUI_IDLE_CALLBACK 0xffffu

/* Bind the singleton UI as a GUI object (descriptor 1, initial focus state).
 * Returns 0 unless the UI is open. The object's +16/+20/+24 are filled with the
 * host model functions; production replaces +16 with the proven dispatcher. */
int ep5_ui_gui_bind(struct ep5_camera_ui *ui, uint32_t mount);
struct ep5_ui_gui_object *ep5_ui_gui_object(void);
const struct ep5_ui_descriptor *ep5_ui_gui_descriptor(void);

/* Host model of the proven dispatcher semantics (return codes 1/2/3/4/0,
 * event-table lookup, matrix callback selection, object[8] set/reset, and
 * high/low-byte descriptor/state transition). Not the production address. */
uint32_t ep5_ui_gui_dispatch(void *object, uint32_t event,
                             uint32_t param1, const void *param2);
uint32_t ep5_ui_gui_read_state(const void *object);
uint32_t ep5_ui_gui_read_callback(const void *object);

/* Map the UI page/cursor to a flat GUI state (0 when closed). */
uint8_t ep5_ui_gui_state_of(const struct ep5_camera_ui *ui);

/* Layout guards. Offsets up to the first pointer are pointer-size independent;
 * the full 32-byte stock layout (32-bit pointers) is enforced on the MN103
 * target. On a 64-bit host only the stable prefix and the 8-byte event entry
 * are asserted, since host pointers widen the pointer fields. */
typedef char ep5_ui_assert_obj_state[(offsetof(struct ep5_ui_gui_object,state)==1u)?1:-1];
typedef char ep5_ui_assert_obj_count[(offsetof(struct ep5_ui_gui_object,count)==2u)?1:-1];
typedef char ep5_ui_assert_desc_rows[(offsetof(struct ep5_ui_descriptor,rows)==2u)?1:-1];
typedef char ep5_ui_assert_desc_events[(offsetof(struct ep5_ui_descriptor,events)==6u)?1:-1];
typedef char ep5_ui_assert_desc_matrix[(offsetof(struct ep5_ui_descriptor,matrix)==8u)?1:-1];
typedef char ep5_ui_assert_event_size[(sizeof(struct ep5_ui_event)==8u)?1:-1];
#if UINTPTR_MAX==0xffffffffu
typedef char ep5_ui_assert_obj_size[(sizeof(struct ep5_ui_gui_object)==32u)?1:-1];
typedef char ep5_ui_assert_obj_table[(offsetof(struct ep5_ui_gui_object,table)==4u)?1:-1];
typedef char ep5_ui_assert_obj_cb[(offsetof(struct ep5_ui_gui_object,callback)==8u)?1:-1];
typedef char ep5_ui_assert_obj_dispatch[(offsetof(struct ep5_ui_gui_object,dispatch)==16u)?1:-1];
typedef char ep5_ui_assert_desc_size[(sizeof(struct ep5_ui_descriptor)==32u)?1:-1];
typedef char ep5_ui_assert_desc_callbacks[(offsetof(struct ep5_ui_descriptor,callbacks)==12u)?1:-1];
typedef char ep5_ui_assert_desc_event_table[(offsetof(struct ep5_ui_descriptor,event_table)==16u)?1:-1];
typedef char ep5_ui_assert_desc_wide[(offsetof(struct ep5_ui_descriptor,wide)==28u)?1:-1];
#endif

#ifdef __cplusplus
}
#endif

#endif