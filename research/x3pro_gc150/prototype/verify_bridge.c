/* Native test with local stand-ins for BG22 API types; radio and reset calls are recorded. */
#include <assert.h>
#include <string.h>
#include "group_a.c"
#include <stdio.h>
#include "bg22_ota.h"
static uint8_t calls, stop, deleted, last_error, closed, reset, fail, active;
static uint8_t data[16][20];
static const uint8_t target[4]={0x12,0x23,0x34,3};
static const uint8_t dim65[]={0xf0,0xba,12,255,64,10,1,5,65,0,0,0,0,0,0,0xce};
static const uint8_t dim46[]={0xf0,0xba,12,255,64,10,1,5,46,0,0,0,0,0,0,0xa4};
static const uint8_t off[]={0xf0,0xba,12,255,64,10,0,0,0,0,0,0,0,0,0,0xc6};
sl_status_t sl_bt_advertiser_create_set(uint8_t *h) { *h=7; return 0; }
sl_status_t sl_bt_advertiser_set_timing(uint8_t h,uint32_t lo,uint32_t hi,uint16_t d,uint8_t n){
    assert(h==7 && lo==160 && hi==168 && d==0 && n==3); return 0;
}
sl_status_t sl_bt_advertiser_set_data(uint8_t h,uint8_t t,size_t n,const uint8_t *buf){
    assert(!active && h==7 && !t && n==20 && calls<16 && buf[0]==19 && buf[1]==255);
    assert(!memcmp(buf+10,target,4)); memcpy(data[calls],buf,20); return 0;
}
sl_status_t sl_bt_advertiser_start(uint8_t h,uint8_t d,uint8_t c){
    assert(h==7 && d==4 && c==0 && !active); ++calls; active=1; return 0;
}
sl_status_t sl_bt_advertiser_stop(uint8_t h){
    assert(h==7); ++stop; if(fail==1)return 1; active=0; return 0;
}
sl_status_t sl_bt_advertiser_delete_set(uint8_t h){
    assert(!active && h==7); ++deleted; return fail==2;
}
sl_status_t sl_bt_gatt_server_send_user_write_response(uint8_t h,uint16_t id,uint8_t err){
    assert((h==8 || h==9) && id==37); last_error=err; return fail==3;
}
sl_status_t sl_bt_connection_close(uint8_t h){
    assert(h==8 && !active && deleted); ++closed; return fail==4;
}
void sl_bt_system_reset(uint8_t mode){
    assert(mode==2 && !active && deleted && closed); ++reset;
}

static light_bridge b;
static light_ota ota;
static sl_bt_msg_t e;
static bool handled;
static sl_status_t event(void) {
    sl_status_t rc=light_ota_event(&ota,&b,37,&e,&handled);
    if (rc || handled) return rc;
    return light_on_event(&b,&e);
}
static void tick(uint8_t handle){
    e.header=sl_bt_evt_advertiser_timeout_id;
    e.data.evt_advertiser_timeout.handle=handle;
    if(handle==7)active=0;
    assert(!event());
}
static sl_status_t write_ctl(uint8_t conn, uint16_t id, uint8_t value) {
    e.header=sl_bt_evt_gatt_server_user_write_request_id;
    sl_bt_evt_gatt_server_user_write_request_t *w=&e.data.evt_gatt_server_user_write_request;
    w->connection=conn; w->characteristic=id; w->offset=0; w->att_opcode=sl_bt_gatt_write_request;
    w->value.len=1; w->value.data[0]=value;
    return event();
}
static void disconnect(uint8_t c){
    e.header=sl_bt_evt_connection_closed_id;
    e.data.evt_connection_closed.connection=c; assert(!event());
}
static void boot(void){ e.header=sl_bt_evt_system_boot_id; assert(!event()); }
static void check_group(void) {
    mirror state = {0};
    uint8_t group[10] = {0, 20, 0, 128, 0, 0, 0, 0, 46, 56}, step[16];
    assert(!follow_a(&state, group, 1, step));
    group[4] = 128 + 5;
    for (int i = 0; i < 19; ++i) assert(!follow_a(&state, group, 1, step));
    assert(follow_a(&state, group, 1, step) && !memcmp(step, dim46+4, 5));
    group[8] = 65;
    for (int i = 0; i < 19; ++i) assert(!follow_a(&state, group, 1, step));
    assert(follow_a(&state, group, 1, step) && !memcmp(step, dim65+4, 5));
    group[4] = 0;
    assert(!follow_a(&state, group, 1, step));
    assert(follow_a(&state, group, 1, step) && !memcmp(step, off+4, 5));
    assert(!follow_a(&state, group, 0, step) && !state.have);
}

int main(void){
    check_group();
    assert(light_enable(&b,target,254)==SL_STATUS_INVALID_STATE);
    boot();
    assert(light_enable(&b,(uint8_t[]){0x12,0x34,0x56,1},0)==SL_STATUS_INVALID_PARAMETER);
    assert(light_enable(&b,(uint8_t[]){1,2,3,254},0)==SL_STATUS_INVALID_PARAMETER);
    assert(light_receive(&b,dim65,16)==SL_STATUS_INVALID_STATE);
    assert(!light_enable(&b,target,254) && !calls);
    assert(!light_receive(&b,dim65,4) && !calls);
    assert(!light_receive(&b,dim65+4,12) && calls==1);
    tick(2); assert(calls==1); tick(7); tick(7); tick(7);
    assert(calls==3 && data[0][14]==0x41 && data[1][14]==0x46 && data[1][17]==100);
    assert(data[0][8]==254 && data[1][8]==255 && data[2][8]==0);
    assert(data[2][14]==0x43 && data[2][18]==5);
    assert(!light_receive(&b,dim46,16)); tick(7); tick(7); tick(7);
    assert(calls==6 && data[4][17]==50 && data[5][18]==5);
    assert(!light_receive(&b,off,16)); tick(7); assert(data[6][14]==0x42);
    assert(!write_ctl(8,38,0) && !handled);
    assert(!write_ctl(8,37,0) && handled && last_error==8);
    assert(!light_ota_allow(&ota,8)); assert(!write_ctl(9,37,0) && last_error==8);
    assert(!write_ctl(8,37,1) && last_error==13 && !closed);
    disconnect(8); assert(!reset && !ota.allowed);
    for (fail=1;fail<=4;++fail){
        if(!b.enabled){assert(!light_disable(&b));assert(!light_enable(&b,target,0));}
        assert(!light_receive(&b,dim65,16)); assert(!light_receive(&b,dim46,16));
        assert(!light_ota_allow(&ota,8));
        sl_status_t rc=write_ctl(8,37,0);
        assert((fail<3 && !rc && last_error==14) || (fail>=3 && rc));
        disconnect(8); assert(!reset && !b.enabled);
        uint8_t saved=fail; fail=0; assert(!light_disable(&b)); fail=saved;
    }
    fail=0;
    assert(!light_enable(&b,target,200)); assert(!light_receive(&b,dim46,16));
    assert(!light_ota_allow(&ota,8)); assert(!write_ctl(8,37,0) && !last_error);
    assert(!b.enabled && !b.allocated && !active && stop && deleted && ota.closing);
    assert(light_enable(&b,target,0)==SL_STATUS_INVALID_STATE);
    disconnect(9); assert(!reset);
    disconnect(8); disconnect(8); assert(reset==1);
    boot(); assert(!b.enabled && !ota.allowed && !ota.closing);
    puts("桌面模拟事件测试通过，含 5%、6500/4600 K、关灯、授权、断连及 4 个失败分支。无真实射频或复位。");
}
