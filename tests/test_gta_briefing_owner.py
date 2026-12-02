"""Real C owner/scanner/substitution tests with explicit host-only bindings.
ARM entry ABI still requires assembled-code and emulator verification.
"""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.test_gta_briefing import glyph
from hanpatch.platforms.gba import gta_runtime

RUNTIME = Path(__file__).resolve().parents[1] / 'hanpatch/platforms/gba/runtime'
TEXTS = {'plain': '가 나', 'lines': '가\n나', 'number': '가%0 나',
         'expanded': '가42 나', 'empty': '%A', 'overflow': '가 ' * 140 + '%0'}

HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gta_briefing_owner.h"
#include "fixture.h"
static uint8_t pack[65536], widths[224];
static uint32_t pack_len, fault_code, clears, maps, blits, delegates;
static struct gta_font_globals globals;
static union { uint64_t align; uint8_t bytes[384]; } storage;
static uint8_t *frame;
static uint32_t addresses[128], values[128];
static const uint8_t legacy[] = {'a', 0xf6, 0};
static int checks, failures;
#define CHECK(x) do { ++checks; if (!(x)) { ++failures; printf("FAIL %d: %s\n", __LINE__, #x); } } while(0)
#define S(name) (pack + OFF_##name)
const uint8_t *gta_bind_pack(uint32_t *n) { *n=pack_len; return pack; }
void gta_bind_font_globals(struct gta_font_globals *g) { *g=globals; }
uint32_t gta_bind_toupper(uint32_t b) { return b>='a'&&b<='z' ? b-32 : b; }
int32_t gta_bind_fault(uint32_t c) { fault_code=c; return -(int32_t)c; }
void gta_bind_blit_cell8(uint32_t d,int32_t x,const uint8_t *c,int32_t colour) {
 (void)d;(void)x;(void)c;(void)colour; ++blits;
}
void gta_bind_legacy_draw_glyph(uint32_t b,int32_t x,int32_t y) { (void)b;(void)x;(void)y; ++blits; }
int32_t gta_bind_legacy_draw_left(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; abort(); }
void gta_bind_legacy_draw_center(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; abort(); }
void gta_bind_legacy_draw_right(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; abort(); }
uint32_t gta_bind_dlg_number(uint32_t i) { CHECK(i==0); return 42; }
void gta_bind_dlg_format_uint(uint32_t n,uint8_t *dst) { snprintf((char*)dst,11,"%u",n); }
uint32_t gta_bind_dlg_symbol(uint32_t s) { CHECK(s=='A'); return 0; }
const uint8_t *gta_bind_dlg_menu_text(uint32_t id) { (void)id; abort(); }
int32_t gta_bind_brf_frame_in_ram(uintptr_t p) { return p==(uintptr_t)frame; }
const uint8_t *gta_bind_brf_menu_text(uint32_t id) { CHECK(id==537); return S(lines); }
void gta_bind_brf_clear_row(int32_t x,int32_t y,int32_t w) { CHECK(x==0&&y>=0&&y<=112&&w==30); ++clears; }
void gta_bind_brf_map16(uint32_t a,uint32_t v) { CHECK(maps<128); if(maps<128){addresses[maps]=a;values[maps]=v;} ++maps; }
int32_t gta_bind_brf_legacy_substitute(const uint8_t *s,uint8_t *d) {
 CHECK(s==legacy); ++delegates; memcpy(d,legacy,sizeof legacy); return 1;
}
int32_t gta_bind_brf_legacy_count(int32_t n,uint8_t *d,const uint8_t *s) {
 (void)n;(void)d; CHECK(s==legacy || s==frame); ++delegates; return 77;
}
int32_t gta_bind_brf_legacy_draw(int32_t n,int32_t row,const uint8_t *s,uint32_t map) {
 CHECK(n==-1&&row==3&&s==legacy&&map==31); ++delegates; return 55;
}
static void put(uint32_t off,uint32_t value){memcpy(frame+off,&value,4);}
static uint32_t get(uint32_t off){uint32_t v;memcpy(&v,frame+off,4);return v;}
static void reset(unsigned shift){
 memset(&storage,0xa5,sizeof storage);frame=storage.bytes+16+shift;
 memset(widths,4,sizeof widths);memset(&globals,0,sizeof globals);
 globals.width_table=widths;globals.tiles_per_row=30;globals.small_font=0;
 fault_code=clears=maps=blits=delegates=0;
 put(280,(uint32_t)(uintptr_t)frame);
}
static void canaries(void){unsigned i;for(i=270;i<280;i++)CHECK(frame[i]==0xa5);
 for(i=284;i<288;i++)CHECK(frame[i]==0xa5);
 for(i=296;i<320;i++)CHECK(frame[i]==0xa5);
}
static void published(void){
 CHECK(gta_hook_briefing_substitute(S(number),frame,(uintptr_t)frame,GTA_BRF_LR_PRODUCER)==1);
 CHECK(fault_code==0&&get(288)==OFF_number&&get(292)==1);
 CHECK(strcmp((char*)frame,(char*)S(expanded))==0);canaries();
}
static void tests(void){
 unsigned shift,i;int32_t rc;uint8_t before[296];
 for(shift=0;shift<=4;shift+=4){
  reset(shift);published();
  CHECK(gta_hook_briefing_count(-1,0,frame,(uintptr_t)frame,GTA_BRF_LR_COUNT)==1);
  CHECK(gta_hook_briefing_draw(0,0,frame,31,(uintptr_t)frame,GTA_BRF_LR_DRAW_0)==1);
  CHECK(fault_code==0&&clears==1&&maps==90&&blits>0&&delegates==0);
  for(i=0;i<30;i++){
   CHECK(addresses[i]==0x0600f000+31*64+i*2&&values[i]==6+i);
   CHECK(addresses[30+i]==0x0600f000+i*2&&values[30+i]==36+i);
   CHECK(addresses[60+i]==0x0600f000+64+i*2&&values[60+i]==0x1e6);
  }
  canaries();
 }
 reset(0);CHECK(gta_hook_briefing_substitute(S(plain),frame,(uintptr_t)frame,GTA_BRF_LR_PRODUCER)==0);
 CHECK(get(288)==0&&get(292)==0&&frame[0]==0xa5&&fault_code==0);
 reset(0);CHECK(gta_hook_briefing_substitute(S(empty),frame,(uintptr_t)frame,GTA_BRF_LR_PRODUCER)==1);
 CHECK(frame[0]==0&&get(292)==1&&fault_code==0);
 CHECK(gta_hook_briefing_count(0,0,frame,(uintptr_t)frame,GTA_BRF_LR_COUNT)==0);
 reset(0);CHECK(gta_hook_briefing_substitute(S(overflow),frame,(uintptr_t)frame,GTA_BRF_LR_PRODUCER)==0);
 CHECK(fault_code!=0&&get(292)==0);canaries();
 reset(0);CHECK(gta_hook_briefing_substitute(S(number),frame,(uintptr_t)frame,0)==0);
 CHECK(fault_code==GTA_FAULT_BRF_CONTEXT&&delegates==0);
 reset(0);CHECK(gta_hook_briefing_substitute(S(number),frame+1,(uintptr_t)(frame+1),GTA_BRF_LR_PRODUCER)==0);
 CHECK(fault_code==GTA_FAULT_BRF_FRAME);
 reset(0);CHECK(gta_hook_briefing_substitute(legacy,frame,(uintptr_t)frame,GTA_BRF_LR_PRODUCER)==1);
 CHECK(get(288)==0&&get(292)==0&&memcmp(frame,legacy,sizeof legacy)==0);
 CHECK(gta_hook_briefing_count(0,0,frame,(uintptr_t)frame,GTA_BRF_LR_COUNT)==77);
 CHECK(gta_hook_briefing_draw(-1,3,legacy,31,0,0)==55&&delegates==3);
 reset(0);CHECK(gta_hook_briefing_count(-1,0,S(lines),0,0)==2);
 CHECK(gta_hook_briefing_count(-1,0,0,0,0)==2);
 CHECK(gta_hook_briefing_count(0,frame,S(lines),0,0)==-GTA_FAULT_ARG);
 reset(0);CHECK(gta_hook_briefing_draw(-1,0,S(lines),0,0,0)==1);
 CHECK(maps==90&&clears==1&&blits==0);
 reset(0);CHECK(gta_hook_briefing_draw(11,0,S(lines),0,0,0)==0&&maps==90&&blits==0);
 reset(0);CHECK(gta_hook_briefing_draw(0,8,S(lines),0,0,0)==-GTA_FAULT_BRF_ROW&&maps==0);
 for(i=0;i<4;i++){
  reset(0);published();fault_code=0;
  if(i==0)put(292,2);
  if(i==1)put(288,0);
  if(i==2)put(280,0);
  if(i==3)memset(frame,'A',270);
  memcpy(before,frame,sizeof before);
  rc=gta_hook_briefing_count(0,0,frame,(uintptr_t)frame,GTA_BRF_LR_COUNT);
  CHECK(rc<0&&fault_code!=0&&maps==0&&memcmp(before,frame,sizeof before)==0);
 }
 reset(0);pack_len=0;CHECK(gta_hook_briefing_substitute(S(number),frame,(uintptr_t)frame,GTA_BRF_LR_PRODUCER)==0);
 CHECK(fault_code!=0);
}
int main(int argc,char **argv){FILE *f;CHECK(argc==2);if(argc!=2)return 2;
 f=fopen(argv[1],"rb");if(!f)return 2;pack_len=(uint32_t)fread(pack,1,sizeof pack,f);fclose(f);
 tests();printf("%d briefing owner checks, %d failures\n",checks,failures);return failures?1:0;}
'''


class BriefingOwner(unittest.TestCase):
    def test_real_owner_with_bounded_host_bindings(self):
        cps = [ord('가'), ord('나')]
        pack, offsets = gta_runtime.make_pack([glyph(cp, 64, 8) for cp in cps],
                                              [glyph(cp, 256, 14) for cp in cps], TEXTS)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'pack.bin').write_bytes(pack)
            (root / 'fixture.h').write_text(''.join(f'#define OFF_{key} {off}u\n' for key, off in offsets.items()))
            (root / 'harness.c').write_text(HARNESS)
            sources = ['gta_codec.c', 'gta_renderer.c', 'gta_dialogue.c',
                       'gta_briefing.c', 'gta_briefing_owner.c']
            subprocess.run(['cc', '-std=c99', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=undefined', '-ffunction-sections', '-fdata-sections',
                            '-I', str(RUNTIME), '-I', str(root), str(root / 'harness.c'),
                            *(str(RUNTIME / name) for name in sources), '-Wl,--gc-sections',
                            '-o', str(root / 'check')], check=True)
            subprocess.run([str(root / 'check'), str(root / 'pack.bin')], check=True)


if __name__ == '__main__':
    unittest.main()
