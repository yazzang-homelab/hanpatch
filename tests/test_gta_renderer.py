"""Host verification of the real renderer with test-only game bindings."""
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

RUNTIME = Path(__file__).resolve().parents[1] / "hanpatch/platforms/gba/runtime"
HARNESS = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gta_renderer.h"

#define LEN 768u
#define TEXT 48u
#define INDEX 64u
#define SMALL 80u
#define LARGE 208u
#define SADV 720u
#define LADV 722u
static uint8_t pack[LEN], widths[224];
static uint32_t available, fault_code;
static int checks, failures, blits, legacy_glyphs, lefts, centers, rights;
static const uint8_t *last_legacy;
static struct gta_font_globals globals;
/* cell CONTENTS are captured: the renderer hands the blitter a stack buffer */
struct blit { uint32_t dst; int32_t xin, col; uint8_t cell[64]; };
static struct blit calls[64];
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #x); } } while (0)
static void put32(uint32_t off, uint32_t value) {
    unsigned i; for (i=0; i<4; i++) pack[off+i]=(uint8_t)(value>>(8*i));
}
static void put16(uint32_t off, uint32_t value) {
    pack[off]=(uint8_t)value; pack[off+1]=(uint8_t)(value>>8);
}
static void reset_calls(void) {
    fault_code=0; blits=legacy_glyphs=lefts=centers=rights=0; last_legacy=0;
    memset(calls, 0, sizeof calls);
}
static void fixture(void) {
    unsigned i, j;
    memset(pack, 0, sizeof pack); memset(widths, 4, sizeof widths);
    widths['A'-32]=5; widths[39-32]=1; widths[0xD6-32]=7;
    available=LEN;
    put32(GTA_PACK_OFF_MAGIC,GTA_PACK_MAGIC);
    put32(GTA_PACK_OFF_VERSION,GTA_PACK_VERSION);
    put32(GTA_PACK_OFF_TOTAL,LEN);
    put32(GTA_PACK_OFF_TEXT_OFF,TEXT); put32(GTA_PACK_OFF_TEXT_LEN,16);
    put32(GTA_PACK_OFF_COUNT,2); put32(GTA_PACK_OFF_INDEX,INDEX);
    put32(GTA_PACK_OFF_SMALL,SMALL); put32(GTA_PACK_OFF_LARGE,LARGE);
    put32(GTA_PACK_OFF_SMALL_ADV,SADV); put32(GTA_PACK_OFF_LARGE_ADV,LADV);
    put16(INDEX,0); put16(INDEX+2,11171);
    pack[TEXT]=0x80; pack[TEXT+1]=0x80;
    pack[TEXT+2]=0xD7; pack[TEXT+3]=0xA3;
    for (i=0; i<2; i++) {
        /* small: ink at (0,0) only -> row 0 = 0x80 */
        pack[SMALL+i*GTA_SMALL_MASK_BYTES]=0x80;
        /* large outlined body at (1,1) TL and (9,9) BR: row 1 = 0x4000 LE,
         * row 9 = 0x0040 LE; painted to column 11 -> advance 12 */
        pack[LARGE+i*GTA_LARGE_MASK_BYTES+1*2+1]=0x40;
        pack[LARGE+i*GTA_LARGE_MASK_BYTES+9*2]=0x40;
        (void)j;
        pack[SADV+i]=8; pack[LADV+i]=12;
    }
    globals.cell_base=0x08000000; globals.tiles_per_row=30;
    globals.dest_base=0x06002000; globals.width_table=widths;
    globals.colour_offset=128; globals.small_font=1;
    reset_calls();
}
const uint8_t *gta_bind_pack(uint32_t *n) { *n=available; return pack; }
void gta_bind_font_globals(struct gta_font_globals *out) { *out=globals; }
uint32_t gta_bind_toupper(uint32_t b) {
    if (b>='a' && b<='z') return b-32;
    return b==0xF6 ? 0xD6 : b;
}
void gta_bind_blit_cell8(uint32_t dst,int32_t xin,const uint8_t *cell,int32_t col) {
    CHECK(blits<64);
    if (blits<64) { calls[blits].dst=dst; calls[blits].xin=xin; memcpy(calls[blits].cell,cell,64); calls[blits].col=col; }
    blits++;
}
void gta_bind_legacy_draw_glyph(uint32_t b,int32_t x,int32_t y) {
    (void)b; (void)x; (void)y; legacy_glyphs++;
}
int32_t gta_bind_legacy_draw_left(const uint8_t *s,int32_t x,int32_t y) {
    (void)y; lefts++; last_legacy=s; return x+77;
}
void gta_bind_legacy_draw_center(const uint8_t *s,int32_t x,int32_t y) {
    (void)x; (void)y; centers++; last_legacy=s;
}
void gta_bind_legacy_draw_right(const uint8_t *s,int32_t x,int32_t y) {
    (void)x; (void)y; rights++; last_legacy=s;
}
int32_t gta_bind_fault(uint32_t code) { fault_code=code; return -(int32_t)code; }

static void test_pack(void) {
    struct gta_pack_view v; uint8_t outside[2]={0x80,0x80};
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    CHECK(gta_pack_owns(&v,pack+TEXT)==1);
    CHECK(gta_pack_owns(&v,pack+TEXT+15)==1);
    CHECK(gta_pack_owns(&v,pack+TEXT+16)==0);
    CHECK(gta_pack_owns(&v,outside)==0);
    CHECK(gta_pack_remaining(&v,pack+TEXT+12)==4);
    CHECK(gta_pack_remaining(&v,outside)==0);
    CHECK(gta_pack_slot(&v,0)==0); CHECK(gta_pack_slot(&v,11171)==1);
    CHECK(gta_pack_slot(&v,1)==-1); CHECK(gta_pack_slot(&v,11172)==-1);
    CHECK(gta_pack_open(0,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    CHECK(gta_pack_open(pack,43,&v)==-GTA_FAULT_PACK_HEADER);
    CHECK(gta_pack_open(pack,LEN,0)==-GTA_FAULT_ARG);
    put32(GTA_PACK_OFF_MAGIC,0); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    fixture(); put32(GTA_PACK_OFF_VERSION,1); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    fixture(); put32(GTA_PACK_OFF_VERSION,2); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    fixture(); put32(GTA_PACK_OFF_VERSION,4); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    fixture(); put32(GTA_PACK_OFF_TOTAL,LEN+1); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    fixture(); put32(GTA_PACK_OFF_COUNT,0); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    fixture(); put32(GTA_PACK_OFF_COUNT,11173); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_HEADER);
    fixture(); put32(GTA_PACK_OFF_TEXT_LEN,0); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_TEXT_OFF,43); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_TEXT_LEN,0xFFFFFFFFu); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_INDEX,0xFFFFFFFEu); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_LARGE,LEN-63); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_SMALL,LEN-15); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_SMALL,INDEX+2); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_LARGE,SMALL+8); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put32(GTA_PACK_OFF_SMALL_ADV,INDEX); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_SPAN);
    fixture(); put16(INDEX+2,0); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_INDEX);
    fixture(); put16(INDEX,11171); put16(INDEX+2,0); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_INDEX);
    fixture(); put16(INDEX+2,11172); CHECK(gta_pack_open(pack,LEN,&v)==-GTA_FAULT_PACK_INDEX);
}
static void test_cells(void) {
    struct gta_pack_view v;
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    CHECK(gta_pack_glyph_check(&v,0,1)==8); CHECK(gta_pack_glyph_check(&v,0,0)==12);
    CHECK(gta_pack_glyph_check(&v,-1,1)==-GTA_FAULT_GLYPH_CELL);
    CHECK(gta_pack_glyph_check(&v,2,1)==-GTA_FAULT_GLYPH_CELL);
    pack[SADV]=0; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    pack[SADV]=3; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    pack[SADV]=10; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    /* ink in the last column: shadow would leave the cell -> refused, not cropped */
    pack[SADV]=8; pack[SMALL]=0x81; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    pack[SMALL]=0x01; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    memset(pack+SMALL,0,GTA_SMALL_MASK_BYTES); CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    /* ink in the last row: shadow would leave the cell */
    pack[SMALL+7]=0x80; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    /* ink at column 2 draws shadow at column 3: needs advance >= 4 */
    pack[SMALL]=0x20; pack[SADV]=2; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    pack[SADV]=4; CHECK(gta_pack_glyph_check(&v,0,1)==4);
    /* ink at column 6 (shadow at 7) is the widest a small glyph can be */
    pack[SMALL]=0x02; pack[SADV]=8; CHECK(gta_pack_glyph_check(&v,0,1)==8);
    pack[SADV]=6; CHECK(gta_pack_glyph_check(&v,0,1)==-GTA_FAULT_GLYPH_CELL);
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    /* large outlined: body must stay inside columns/rows 1..13 (ring + shadow reserve) */
    pack[LARGE]=0x80; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL);   /* (8,0): row 0 */
    pack[LARGE]=0x00; pack[LARGE+1*2+1]=0x80; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL); /* (0,1) */
    pack[LARGE+1*2+1]=0x40; pack[LARGE+1*2]=0x02; pack[LADV]=16; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL); /* (14,1) */
    pack[LARGE+1*2]=0x01; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL); /* (15,1) */
    pack[LARGE+1*2]=0x00; pack[LARGE+14*2+1]=0x40; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL); /* (1,14) */
    pack[LARGE+14*2+1]=0x00; pack[LARGE+15*2+1]=0x40; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL); /* (1,15) */
    pack[LARGE+15*2+1]=0x00; pack[LARGE+13*2]=0x04; CHECK(gta_pack_glyph_check(&v,0,0)==16); /* (13,13) legal, needs adv 16 */
    pack[LADV]=14; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL);
    memset(pack+LARGE,0,GTA_LARGE_MASK_BYTES); CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL);
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    /* fixture body reaches column 9: body+ring+shadow paint to 11 -> advance >= 12 */
    pack[LADV]=8; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL);
    pack[LADV]=10; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL);
    pack[LADV]=12; CHECK(gta_pack_glyph_check(&v,0,0)==12);
    pack[LADV]=14; CHECK(gta_pack_glyph_check(&v,0,0)==14);
    pack[LADV]=16; CHECK(gta_pack_glyph_check(&v,0,0)==16);
    pack[LADV]=18; CHECK(gta_pack_glyph_check(&v,0,0)==-GTA_FAULT_GLYPH_CELL);
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    CHECK(gta_legacy_glyph_width('a')==8);
    CHECK(gta_legacy_glyph_width(0x92)==4);
    CHECK(gta_legacy_glyph_width(0xF6)==10);
    CHECK(gta_legacy_glyph_width(31)==0);
    CHECK(gta_legacy_string_width((const uint8_t *)"@9a\nA")==16);
    CHECK(gta_glyph_width(&v,0x100)==8);
    CHECK(gta_glyph_width(&v,0x100+11171)==8);
    CHECK(gta_glyph_width(&v,0x101)==-GTA_FAULT_GLYPH_MISSING);
    CHECK(fault_code==GTA_FAULT_GLYPH_MISSING);
}
static const uint8_t small_expected[64] = {
    2,1,0,0,0,0,0,0,
    1,1,0,0,0,0,0,0 };
/* body (1,1) in TL and (9,9) in BR: each quadrant holds the same local
 * pattern -- ring 8 on (0..2,0..2) minus the body 1 at (1,1), shadow 9 at
 * (3,1),(3,2),(3,3),(1,3),(2,3). TR and BL stay empty. */
static void large_expected(uint8_t *out) {
    static const unsigned quads[2]={0x00,0xC0}; unsigned q, x, y; memset(out,0,256);
    for (q=0; q<2; q++) {
        uint8_t *o=out+quads[q];
        for (y=0; y<3; y++) for (x=0; x<3; x++) o[y*8+x]=8;
        o[1*8+1]=1;
        o[1*8+3]=9; o[2*8+3]=9; o[3*8+3]=9; o[3*8+1]=9; o[3*8+2]=9;
    }
}
static void test_masks(void) {
    struct gta_pack_view v; uint8_t cell[256], want[256]; unsigned i;
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    CHECK(gta_pack_expand_glyph(&v,0,1,cell,sizeof cell)==64);
    CHECK(memcmp(cell,small_expected,64)==0);
    CHECK(gta_pack_expand_glyph(&v,1,0,cell,sizeof cell)==256);
    large_expected(want); CHECK(memcmp(cell,want,256)==0);
    CHECK(gta_pack_expand_glyph(&v,0,1,cell,63)==-GTA_FAULT_ARG);
    CHECK(gta_pack_expand_glyph(&v,0,1,cell,64)==64);
    CHECK(gta_pack_expand_glyph(&v,0,0,cell,255)==-GTA_FAULT_ARG);
    CHECK(gta_pack_expand_glyph(&v,0,1,0,64)==-GTA_FAULT_ARG);
    CHECK(gta_pack_expand_glyph(&v,2,1,cell,sizeof cell)==-GTA_FAULT_GLYPH_CELL);
    CHECK(gta_pack_expand_glyph(&v,-1,0,cell,sizeof cell)==-GTA_FAULT_GLYPH_CELL);
    CHECK(gta_pack_expand_glyph(0,0,1,cell,sizeof cell)==-GTA_FAULT_GLYPH_CELL);
    CHECK(fault_code==0);
    /* small 2x2 block at (2..3, 2..3): shadow only where there is no ink */
    pack[SMALL+2]=0x30; pack[SMALL+3]=0x30; pack[SMALL]=0;
    CHECK(gta_pack_expand_glyph(&v,0,1,cell,sizeof cell)==64);
    memset(want,0,64);
    want[2*8+2]=2; want[2*8+3]=2; want[3*8+2]=2; want[3*8+3]=2;
    want[2*8+4]=1; want[3*8+4]=1; want[4*8+2]=1; want[4*8+3]=1; want[4*8+4]=1;
    CHECK(memcmp(cell,want,64)==0);
    /* large 2x2 body at (2..3, 2..3): ring on (1..4,1..4) minus body, shadow
     * at (+1,+1) of body|ring where neither is: (5,2..5) and (2..4,5) */
    memset(pack+LARGE,0,GTA_LARGE_MASK_BYTES); pack[LARGE+2*2+1]=0x30; pack[LARGE+3*2+1]=0x30;
    CHECK(gta_pack_expand_glyph(&v,0,0,cell,sizeof cell)==256);
    memset(want,0,256);
    { unsigned x,y; for (y=1; y<5; y++) for (x=1; x<5; x++) want[y*8+x]=8; }
    want[2*8+2]=1; want[2*8+3]=1; want[3*8+2]=1; want[3*8+3]=1;
    want[2*8+5]=9; want[3*8+5]=9; want[4*8+5]=9; want[5*8+5]=9; want[5*8+2]=9; want[5*8+3]=9; want[5*8+4]=9;
    CHECK(memcmp(cell,want,256)==0);
    /* body (7,7) TL: ring spreads into all four quadrants, shadow (9,9) in BR */
    memset(pack+LARGE,0,GTA_LARGE_MASK_BYTES); pack[LARGE+7*2+1]=0x01; pack[LADV]=16;
    CHECK(gta_pack_expand_glyph(&v,0,0,cell,sizeof cell)==256);
    memset(want,0,256);
    want[0x00+6*8+6]=8; want[0x00+6*8+7]=8; want[0x00+7*8+6]=8; want[0x00+7*8+7]=1;
    want[0x40+6*8+0]=8; want[0x40+7*8+0]=8;           /* (8,6),(8,7) */
    want[0x80+0*8+6]=8; want[0x80+0*8+7]=8;           /* (6,8),(7,8) */
    want[0xC0+0]=8;                                   /* (8,8) */
    want[0x40+7*8+1]=9;                               /* (9,7) */
    want[0xC0+0*8+1]=9; want[0xC0+1*8+1]=9; want[0xC0+1*8+0]=9; /* (9,8),(9,9),(8,9) */
    want[0x80+1*8+7]=9;                               /* (7,9) */
    CHECK(memcmp(cell,want,256)==0);
    for (i=0; i<256; i++) CHECK(cell[i]==0 || cell[i]==1 || cell[i]==8 || cell[i]==9);
    /* body (13,13): ring to (14,14), shadow to (15,15) = last byte of BR */
    memset(pack+LARGE,0,GTA_LARGE_MASK_BYTES); pack[LARGE+13*2]=0x04;
    CHECK(gta_pack_expand_glyph(&v,0,0,cell,sizeof cell)==256);
    CHECK(cell[0xC0+5*8+5]==1 && cell[0xC0+6*8+6]==8 && cell[0xC0+4*8+4]==8 && cell[0xC0+63]==9 && cell[0xC0+7*8+5]==9 && cell[0xC0+5*8+7]==9);
    /* full 13x13 body (rows/cols 1..13) is the largest legal outlined glyph */
    for (i=1; i<14; i++) { pack[LARGE+i*2]=0xFC; pack[LARGE+i*2+1]=0x7F; }
    CHECK(gta_pack_expand_glyph(&v,0,0,cell,sizeof cell)==256);
    /* ring fills the border 0/14, shadow fills column 15 rows 1..15 and row 15 cols 1..15 */
    CHECK(cell[0x00]==8 && cell[0x40+6]==8 && cell[0x80+6*8]==8 && cell[0xC0+6*8+6]==8);
    CHECK(cell[0x00+1*8+1]==1 && cell[0xC0+5*8+5]==1);
    CHECK(cell[0x40+7]==0 && cell[0x80+7*8]==0);   /* (15,0), (0,15): nothing up-left */
    CHECK(cell[0x40+8+7]==9 && cell[0xC0+63]==9 && cell[0x80+7*8+1]==9);
    pack[LARGE+14*2]=0xFC; pack[LARGE+14*2+1]=0x7F; CHECK(gta_pack_expand_glyph(&v,0,0,cell,sizeof cell)==-GTA_FAULT_GLYPH_CELL);
    pack[LARGE+14*2]=0; pack[LARGE+14*2+1]=0; pack[LARGE+1*2+1]=0xFF; CHECK(gta_pack_expand_glyph(&v,0,0,cell,sizeof cell)==-GTA_FAULT_GLYPH_CELL);
}
static void test_geometry(void) {
    struct gta_pack_view v; int x; uint8_t want[256];
    fixture(); CHECK(gta_pack_open(pack,LEN,&v)==0);
    for (x=0; x<8; x+=2) {
        reset_calls(); CHECK(gta_glyph_draw(&v,0x100,x,0)==0);
        CHECK(blits==1 && calls[0].dst==globals.dest_base && calls[0].xin==x && calls[0].col==0);
        CHECK(memcmp(calls[0].cell,small_expected,64)==0);
    }
    reset_calls(); CHECK(gta_glyph_draw(&v,0x100,1,0)==0); CHECK(calls[0].xin==2);
    reset_calls(); CHECK(gta_glyph_draw(&v,0x100,-1,0)==0); CHECK(calls[0].xin==0 && calls[0].col==0);
    reset_calls(); CHECK(gta_glyph_draw(&v,0x100,-7,0)==0);
    CHECK(blits==1 && calls[0].xin==2 && calls[0].col==-1 && calls[0].dst==globals.dest_base-64);
    reset_calls(); CHECK(gta_glyph_draw(&v,0x100,-8,0)==0); CHECK(blits==0);
    CHECK(gta_glyph_draw(&v,0x100,-16,0)==0); CHECK(blits==0);
    CHECK(gta_glyph_draw(&v,0x100,240,0)==0); CHECK(blits==0);
    CHECK(gta_glyph_draw(&v,0x100,0,-1)==0); CHECK(blits==0);
    CHECK(gta_glyph_draw(&v,0x100,0,160)==0); CHECK(blits==0);
    reset_calls(); CHECK(gta_glyph_draw(&v,0x100,2,8)==0);
    CHECK(calls[0].dst==globals.dest_base+30*64);
    globals.small_font=0; reset_calls(); CHECK(gta_glyph_draw(&v,0x100,2,8)==0);
    CHECK(blits==4);
    large_expected(want);
    CHECK(memcmp(calls[0].cell,want+0x00,64)==0 && memcmp(calls[1].cell,want+0x80,64)==0);
    CHECK(memcmp(calls[2].cell,want+0x40,64)==0 && memcmp(calls[3].cell,want+0xC0,64)==0);
    CHECK(calls[0].cell[0]==8 && calls[0].cell[9]==1 && calls[0].cell[3*8+3]==9 && calls[3].cell[9]==1 && calls[3].cell[3*8+3]==9);
    CHECK(calls[0].dst==globals.dest_base+30*64 && calls[1].dst==globals.dest_base+60*64);
    CHECK(calls[2].dst==calls[0].dst+64 && calls[3].dst==calls[1].dst+64);
    CHECK(calls[2].xin==2 && calls[2].col==1);
    /* dim (unselected) sheet active: body 1 -> 5, ring 8 -> 12, shadow/hole unchanged */
    globals.cell_base=GTA_LARGE_DIM_CELL_BASE; reset_calls(); CHECK(gta_glyph_draw(&v,0x100,2,8)==0);
    CHECK(blits==4 && calls[0].cell[0]==12 && calls[0].cell[9]==5 && calls[0].cell[3*8+3]==9);
    CHECK(calls[3].cell[9]==5 && calls[3].cell[3*8+3]==9);
    { int k,n1=0,n8=0; for (k=0;k<4;k++){ int q; for(q=0;q<64;q++){ n1+=calls[k].cell[q]==1; n8+=calls[k].cell[q]==8; } } CHECK(n1==0 && n8==0); }
    globals.cell_base=0x08000000;
    reset_calls(); CHECK(gta_glyph_draw(&v,0x100,-10,0)==0);
    CHECK(blits==4 && calls[0].col==-2 && calls[2].col==-1);
    reset_calls(); CHECK(gta_glyph_draw(&v,'A',0,0)==0); CHECK(legacy_glyphs==1 && blits==0);
    /* large advance 8: right column not drawn; TL/BL still carry the outlined pixels */
    pack[LADV]=8; memset(pack+LARGE,0,GTA_LARGE_MASK_BYTES); pack[LARGE+1*2+1]=0x40; pack[LARGE+9*2+1]=0x40;
    reset_calls(); CHECK(gta_glyph_draw(&v,0x100,0,0)==0);
    CHECK(blits==2 && calls[0].cell[9]==1 && calls[0].cell[0]==8 && calls[0].cell[3*8+3]==9);
    CHECK(calls[1].cell[9]==1 && calls[1].cell[0]==8 && calls[1].cell[3*8+3]==9);
    /* a mask corrupted after open faults on draw and draws nothing */
    pack[LARGE]=0x01; reset_calls(); CHECK(gta_glyph_draw(&v,0x100,0,0)==-GTA_FAULT_GLYPH_CELL);
    CHECK(blits==0 && fault_code==GTA_FAULT_GLYPH_CELL);
    globals.small_font=1; pack[SMALL]=0x01; reset_calls();
    CHECK(gta_glyph_draw(&v,0x100,0,0)==-GTA_FAULT_GLYPH_CELL); CHECK(blits==0);
    CHECK(gta_glyph_width(&v,0x100)==-GTA_FAULT_GLYPH_CELL);
}
static void test_spans_and_hooks(void) {
    const uint8_t ascii[]={'A',0}, ko[]={0x80,0x80}, bad[]={0x80,'A'};
    const uint8_t controls[]={'@','9',0x80,0x80,0};
    const uint8_t lines[]={0x80,0x80,10,0xD7,0xA3};
    const uint8_t missing[]={0x80,0x80,0x80,0x81};
    fixture(); CHECK(gta_span_width(ko,2,GTA_MODE_KOREAN_PAIR)==8);
    CHECK(gta_span_width(ko,2,GTA_MODE_LEGACY_BYTE)==12);
    CHECK(gta_span_width(controls,sizeof controls,GTA_MODE_KOREAN_PAIR)==8);
    CHECK(gta_span_width(lines,sizeof lines,GTA_MODE_KOREAN_PAIR)==16);
    reset_calls(); CHECK(gta_span_draw(lines,sizeof lines,GTA_MODE_KOREAN_PAIR,20,0,GTA_ALIGN_LEFT)==28);
    CHECK(blits==2 && calls[1].dst==calls[0].dst+30*64);
    reset_calls(); CHECK(gta_hook_draw_left(pack+TEXT,10,0)==26); CHECK(blits==2 && lefts==0);
    reset_calls(); gta_hook_draw_center(pack+TEXT,120,0);
    CHECK(blits==2 && centers==0 && calls[0].col==14 && calls[0].xin==0);
    reset_calls(); gta_hook_draw_right(pack+TEXT,120,0);
    CHECK(blits==2 && rights==0 && calls[0].col==13 && calls[0].xin==0);
    reset_calls(); CHECK(gta_hook_draw_left(ascii,10,0)==87);
    CHECK(lefts==1 && last_legacy==ascii && blits==0);
    gta_hook_draw_center(ascii,20,0); gta_hook_draw_right(ascii,20,0);
    CHECK(centers==1 && rights==1 && last_legacy==ascii);
    CHECK(gta_hook_string_width(ascii)==8);
    reset_calls(); CHECK(gta_hook_draw_left(0,0,0)==-GTA_FAULT_ARG);
    CHECK(lefts==0 && fault_code==GTA_FAULT_ARG);
    reset_calls(); CHECK(gta_hook_string_width(0)==-GTA_FAULT_ARG);
    CHECK(fault_code==GTA_FAULT_ARG);
    reset_calls(); gta_hook_draw_center(0,0,0);
    CHECK(centers==0 && fault_code==GTA_FAULT_ARG);
    reset_calls(); gta_hook_draw_right(0,0,0);
    CHECK(rights==0 && fault_code==GTA_FAULT_ARG);
    reset_calls(); CHECK(gta_hook_draw_left(ko,10,0)==87); CHECK(lefts==1 && blits==0);
    reset_calls(); CHECK(gta_span_draw(ko,2,GTA_MODE_KOREAN_PAIR,10,0,GTA_ALIGN_LEFT)==18);
    CHECK(blits==1 && lefts==0);
    reset_calls(); CHECK(gta_span_draw(ko,2,GTA_MODE_KOREAN_PAIR,-15,0,GTA_ALIGN_LEFT)==-7);
    CHECK(fault_code==0 && blits==0);
    reset_calls(); CHECK(gta_span_draw(missing,4,GTA_MODE_KOREAN_PAIR,0,0,GTA_ALIGN_LEFT)==-GTA_FAULT_GLYPH_MISSING);
    CHECK(fault_code==GTA_FAULT_GLYPH_MISSING && blits==0);
    reset_calls(); CHECK(gta_span_width(bad,2,GTA_MODE_KOREAN_PAIR)==-GTA_FAULT_DECODE); CHECK(fault_code==GTA_FAULT_DECODE);
    reset_calls(); CHECK(gta_span_width(ko,1,GTA_MODE_KOREAN_PAIR)==-GTA_FAULT_DECODE);
    reset_calls(); CHECK(gta_span_width(ko,2,255)==-GTA_FAULT_MODE);
    reset_calls(); CHECK(gta_span_width(ko,0,255)==-GTA_FAULT_MODE);
    reset_calls(); CHECK(gta_span_draw(ko,0,255,0,0,GTA_ALIGN_LEFT)==-GTA_FAULT_MODE);
    reset_calls(); CHECK(gta_span_draw(ko,2,GTA_MODE_KOREAN_PAIR,0,0,3)==-GTA_FAULT_ARG);
    CHECK(gta_span_width(0,1,GTA_MODE_KOREAN_PAIR)==-GTA_FAULT_ARG);
    fixture(); put32(GTA_PACK_OFF_MAGIC,0);
    CHECK(gta_hook_draw_left(ascii,0,0)==-GTA_FAULT_PACK_HEADER);
    CHECK(lefts==0 && fault_code==GTA_FAULT_PACK_HEADER);
    CHECK(gta_hook_string_width(ascii)==-GTA_FAULT_PACK_HEADER);
    CHECK(gta_span_draw(ko,2,GTA_MODE_LEGACY_BYTE,0,0,GTA_ALIGN_LEFT)==-GTA_FAULT_PACK_HEADER);
}
static int hexval(char c) {
    if (c>='0' && c<='9') return c-'0';
    if (c>='a' && c<='f') return c-'a'+10;
    if (c>='A' && c<='F') return c-'A'+10;
    return -1;
}
static int unhex(const char *s, uint8_t *out, size_t want) {
    size_t i; if (strlen(s)!=want*2) return 0;
    for (i=0; i<want; i++) { int a=hexval(s[2*i]), b=hexval(s[2*i+1]); if (a<0||b<0) return 0; out[i]=(uint8_t)(a*16+b); }
    return 1;
}
/* `expand <small_mask_hex(8B)> <small_adv> <large_mask_hex(32B)> <large_adv>`:
 * install the masks into slot 0 and print the C expansion (or FAULT n) so
 * the Python owner can compare its independent expansion byte for byte. */
static int expand_mode(char **argv) {
    struct gta_pack_view v; uint8_t cell[256]; int rc, i;
    fixture();
    if (!unhex(argv[2],pack+SMALL,8) || !unhex(argv[4],pack+LARGE,32)) return 2;
    pack[SADV]=(uint8_t)atoi(argv[3]); pack[LADV]=(uint8_t)atoi(argv[5]);
    if (gta_pack_open(pack,LEN,&v)!=0) return 2;
    rc=gta_pack_expand_glyph(&v,0,1,cell,sizeof cell);
    if (rc<0) printf("SMALL FAULT %d\n",-rc); else { printf("SMALL "); for (i=0;i<rc;i++) printf("%02x",cell[i]); printf("\n"); }
    rc=gta_pack_expand_glyph(&v,0,0,cell,sizeof cell);
    if (rc<0) printf("LARGE FAULT %d\n",-rc); else { printf("LARGE "); for (i=0;i<rc;i++) printf("%02x",cell[i]); printf("\n"); }
    return 0;
}
int main(int argc, char **argv) {
    if (argc==6 && strcmp(argv[1],"expand")==0) return expand_mode(argv);
    if (argc!=1) return 2;
    test_pack(); test_cells(); test_masks(); test_geometry(); test_spans_and_hooks();
    printf("%d renderer checks, %d failures\n",checks,failures);
    return failures ? 1 : 0;
}
'''


class NativeRendererTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = shutil.which("cc")
        if not cc:
            raise unittest.SkipTest("host C compiler unavailable")
        cls.tmp = tempfile.TemporaryDirectory(prefix="gta-renderer-")
        root = Path(cls.tmp.name)
        source = root / "harness.c"
        source.write_text(HARNESS)
        cls.binary = root / "renderer-test"
        command = [cc, "-std=c99", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                   "-ffreestanding", "-fno-builtin", "-fsanitize=undefined",
                   "-fno-sanitize-recover=all", "-I", str(RUNTIME),
                   str(RUNTIME / "gta_codec.c"), str(RUNTIME / "gta_renderer.c"),
                   str(source), "-o", str(cls.binary)]
        built = subprocess.run(command, capture_output=True, text=True)
        if built.returncode:
            cls.tmp.cleanup()
            raise AssertionError(built.stdout + built.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_native_renderer_contract(self):
        ran = subprocess.run([str(self.binary)], capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        print(ran.stdout.strip())

    def expand(self, small_mask, small_adv, large_mask, large_adv):
        ran = subprocess.run([str(self.binary), "expand", small_mask.hex(), str(small_adv),
                              large_mask.hex(), str(large_adv)], capture_output=True, text=True)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        out = {}
        for line in ran.stdout.splitlines():
            kind, _, rest = line.partition(" ")
            out[kind] = rest if rest.startswith("FAULT") else bytes.fromhex(rest)
        return out["SMALL"], out["LARGE"]

    def test_python_and_c_expansion_agree(self):
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from hanpatch.platforms.gba import gta_runtime as r, gta_font as font
        # synthetic canonical glyphs: small hollow box; large outlined body in the
        # Galmuri11 Bold box x 1..11, y 3..13 (painted to 13/15, advance 14)
        small_rows = [0x7C, 0x44, 0x44, 0x44, 0x7C, 0x00, 0x00, 0x00]
        large_rows = [0x0000, 0x0000, 0x0000,
                      0x7FF0, 0x4010, 0x4010, 0x4FD0, 0x4850, 0x4850, 0x4FD0, 0x4010,
                      0x4010, 0x7FF0, 0x0100,
                      0x0000, 0x0000]
        small_mask = bytes(small_rows)
        large_mask = struct.pack("<16H", *large_rows)
        c_small, c_large = self.expand(small_mask, 8, large_mask, 14)
        py_small = r.expand_small_mask(small_mask)
        py_large = r.expand_large_mask(large_mask)
        self.assertEqual(c_small, py_small)
        self.assertEqual(c_large, py_large)
        # the expanded cells are exactly what the font builders' style rules produce
        self.assertTrue(font.cell_is_shadowed(py_small))
        self.assertTrue(font.large_cell_is_outlined(py_large))
        # The generic shadow predicate treats every face index 1..8 as foreground.
        self.assertTrue(font.large_cell_is_shadowed(py_large))
        self.assertIn(8, py_large)
        self.assertEqual(r.small_mask_from_cell(c_small), small_mask)
        self.assertEqual(r.large_mask_from_cell(c_large), large_mask)
        # both sides refuse body/ink whose ring or shadow would leave the cell, and blanks
        for rows in ([0]*15 + [0x0040], [0x0040] + [0]*15, [0]*3 + [0x8000] + [0]*12,
                     [0]*3 + [0x0002] + [0]*12, [0]*14 + [0x0040, 0]):
            _, c_large = self.expand(small_mask, 8, struct.pack("<16H", *rows), 16)
            self.assertEqual(c_large, "FAULT 7", rows)
            with self.assertRaises(r.RuntimeError):
                r.expand_large_mask(struct.pack("<16H", *rows))
        c_small, _ = self.expand(bytes([0x01] + [0]*7), 8, large_mask, 14)
        self.assertEqual(c_small, "FAULT 7")
        with self.assertRaises(r.RuntimeError):
            r.expand_small_mask(bytes([0x01] + [0]*7))
        c_small, c_large = self.expand(bytes(8), 8, bytes(32), 16)
        self.assertEqual((c_small, c_large), ("FAULT 7", "FAULT 7"))
        # advance must cover the shadow column on both sides (large: body 11 -> paint 13 -> 14)
        c_small, c_large = self.expand(small_mask, 6, large_mask, 12)
        self.assertEqual((c_small, c_large), ("FAULT 7", "FAULT 7"))
        # an old solid v2-style cell (no ring) is not reproducible
        solid = bytearray(256)
        for y, row in enumerate(large_rows):
            for x in range(16):
                if row >> (15-x) & 1:
                    solid[(y >> 3)*128 + (x >> 3)*64 + (y & 7)*8 + (x & 7)] = 1
        with self.assertRaisesRegex(r.RuntimeError, "not reproducible"):
            r.large_mask_from_cell(bytes(solid))


if __name__ == "__main__":
    unittest.main()
