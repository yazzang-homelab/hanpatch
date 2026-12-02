"""Host test for the Korean legacy-tilemap writer hook (gta_tilemap.c): the
real C with a synthetic VRAM / cache / mapper binding set and a pack built by
gta_runtime.make_pack. Run: python3 tests/test_gta_tilemap.py
"""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hanpatch.platforms.gba import gta_runtime as r

RUNTIME = Path(__file__).resolve().parents[1] / "hanpatch/platforms/gba/runtime"
MESSAGES = {
    "short": "가나",
    "mix": "A가 B",
    "repeat": "가가가",
    "ctrl": "가@9나",
    "wide": "가" * 11,
    "many": "".join(chr(0xAC00 + i) for i in range(20)),
    "empty": "",
    "max": "최대",
}


def glyph(cp, size, advance):
    mask = bytes([0x80]) + bytes(7) if size == 64 else bytes([0, 0, 0, 0x40]) + bytes(28)
    cell = r.expand_small_mask(mask) if size == 64 else r.expand_large_mask(mask)
    return NS(codepoint=cp, cell=cell, advance=advance)


def make_fixture():
    cps = sorted({ord(ch) for text in MESSAGES.values() for ch in text if 0xAC00 <= ord(ch) <= 0xD7A3})
    return r.make_pack([glyph(cp, 64, 8) for cp in cps], [glyph(cp, 256, 12) for cp in cps], MESSAGES)


HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "gta_tilemap.h"
#include "fixture.h"

static uint8_t pack[65536]; static uint32_t pack_len, fault_code;
static int checks, failures;
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #x); } } while (0)

const uint8_t *gta_bind_pack(uint32_t *n) { *n=pack_len; return pack; }
void gta_bind_font_globals(struct gta_font_globals *out) { memset(out,0,sizeof *out); CHECK(0); }
uint32_t gta_bind_toupper(uint32_t b) { return b; }
void gta_bind_blit_cell8(uint32_t d,int32_t x,const uint8_t *c,int32_t t) { (void)d;(void)x;(void)c;(void)t; CHECK(0); }
void gta_bind_legacy_draw_glyph(uint32_t b,int32_t x,int32_t y) { (void)b;(void)x;(void)y; CHECK(0); }
int32_t gta_bind_legacy_draw_left(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)y; CHECK(0); return x; }
void gta_bind_legacy_draw_center(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
void gta_bind_legacy_draw_right(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
int32_t gta_bind_fault(uint32_t code) { if (!fault_code) fault_code=code; return -(int32_t)code; }

#define VRAM_BASE 0x06000000u
static uint8_t vram[0x10000]; static uint32_t writes16, writes32;
static uint8_t glyph_rom[64*32]; static int32_t cache_count; static uint32_t cache_keys[64];
static int legacy_calls; static uint32_t lg_col, lg_row; static int32_t lg_width; static const uint8_t *lg_str;
int32_t gta_bind_tm_map_byte(uint32_t b){ if (b>='A'&&b<='Z') return (int32_t)(b-'A'+1); return -1; }
const uint8_t *gta_bind_tm_glyph_cell(uint32_t id){ CHECK(id<64); return glyph_rom+32*id; }
int32_t gta_bind_tm_cache_count(void){ return cache_count; }
void gta_bind_tm_cache_count_set(int32_t c){ cache_count=c; }
uint32_t gta_bind_tm_cache_key(int32_t s){ CHECK(s>=0&&s<64); return cache_keys[s]; }
void gta_bind_tm_cache_key_set(int32_t s,uint32_t k){ CHECK(s>=0&&s<=36); cache_keys[s]=k; }
void gta_bind_tm_tile32(uint32_t a,uint32_t v){ CHECK(a>=VRAM_BASE+0x85E0 && a<VRAM_BASE+0x85E0+37*32 && !(a&3)); writes32++; memcpy(vram+(a-VRAM_BASE),&v,4); }
void gta_bind_tm_map16(uint32_t a,uint32_t v){ CHECK(a>=VRAM_BASE+0xE800 && a<VRAM_BASE+0xF000 && !(a&1)); writes16++; vram[a-VRAM_BASE]=(uint8_t)v; vram[a-VRAM_BASE+1]=(uint8_t)(v>>8); }
uint32_t gta_bind_tm_tile_read32(uint32_t a){ uint32_t v; CHECK(a>=VRAM_BASE+0x85E0 && a<VRAM_BASE+0x85E0+37*32 && !(a&3)); memcpy(&v,vram+(a-VRAM_BASE),4); return v; }
uint32_t gta_bind_tm_map_read16(uint32_t a){ CHECK(a>=VRAM_BASE+0xE800 && a<VRAM_BASE+0xF000 && !(a&1)); return vram[a-VRAM_BASE]|(uint32_t)vram[a-VRAM_BASE+1]<<8; }
void gta_bind_tm_legacy(uint32_t c,uint32_t r,int32_t w,const uint8_t *s){ legacy_calls++; lg_col=c; lg_row=r; lg_width=w; lg_str=s; }
static const uint8_t *menu569; static int menu_calls;
const uint8_t *gta_bind_tm_menu_text(uint32_t id){ menu_calls++; CHECK(id==569); return menu569; }
static int force_site;
int32_t gta_bind_tm_max_site(uint32_t ra){ (void)ra; return force_site; }

static uint32_t map_at(uint32_t col,uint32_t row){ uint32_t o=0xE800+row*64+col*2; return vram[o]|(uint32_t)vram[o+1]<<8; }
static void map_set(uint32_t col,uint32_t row,uint32_t v){ uint32_t o=0xE800+row*64+col*2; vram[o]=(uint8_t)v; vram[o+1]=(uint8_t)(v>>8); }
static void reset(int32_t count){ uint32_t i; fault_code=0; writes16=writes32=0; legacy_calls=0; cache_count=count;
    memset(vram,0x5A,sizeof vram); for(i=0;i<64;i++) cache_keys[i]=0xDEAD0000u|i; for(i=0;i<sizeof glyph_rom;i++) glyph_rom[i]=(uint8_t)i; }
#define S(n) (pack+OFF_##n)

static void test_right_aligned_korean(void){
    uint32_t c;
    reset(0); gta_hook_tilemap_write(2,3,5,S(short));
    CHECK(fault_code==0 && legacy_calls==0);
    for(c=2;c<5;c++) CHECK(map_at(c,3)==0xF000u);
    CHECK(map_at(5,3)==(0xF000u|47u) && map_at(6,3)==(0xF000u|48u));
    /* 가 = U+AC00 index 0, 나 = U+B098 index 0x498 */
    CHECK(cache_count==2 && cache_keys[0]==(0x10000u|0u) && cache_keys[1]==(0x10000u|0x498u));
    CHECK(writes16==5 && writes32==16);
}
static void test_ascii_mix_and_blank(void){
    reset(0); gta_hook_tilemap_write(0,0,4,S(mix));
    CHECK(fault_code==0 && cache_count==3);
    CHECK(map_at(0,0)==(0xF000u|47u) && cache_keys[0]==1u);           /* 'A' shares the mapper id key */
    CHECK(map_at(1,0)==(0xF000u|48u));
    CHECK(map_at(2,0)==0xF000u);                                       /* space */
    CHECK(map_at(3,0)==(0xF000u|49u) && cache_keys[2]==2u);
    { uint32_t w; memcpy(&w,vram+0x85E0,4); CHECK(w==(0u|1u<<8|2u<<16|3u<<24)+0x20202020u); }
}
static void test_reuse_and_controls(void){
    reset(0); gta_hook_tilemap_write(0,1,3,S(repeat));
    CHECK(fault_code==0 && cache_count==1 && writes32==8);
    CHECK(map_at(0,1)==(0xF000u|47u) && map_at(2,1)==(0xF000u|47u));
    reset(0); gta_hook_tilemap_write(0,1,2,S(ctrl));
    CHECK(fault_code==0 && cache_count==2);                            /* @9 occupies no cell */
    reset(0); cache_keys[0]=0x10000u; cache_count=1;
    gta_hook_tilemap_write(0,2,2,S(short));
    CHECK(fault_code==0 && cache_count==2 && writes32==8 && map_at(0,2)==(0xF000u|47u));
}
static void test_hangul_nibbles(void){
    uint32_t w;
    reset(0); gta_hook_tilemap_write(0,0,2,S(short));
    memcpy(&w,vram+0x85E0,4); CHECK((w&0xFu)==3u);                    /* ink 2 -> nibble 3 */
    memcpy(&w,vram+0x85E0+4,4); CHECK(((w>>4)&0xFu)==1u);             /* shadow 1 -> nibble 1 */
}
static void test_faults_write_nothing(void){
    reset(0); gta_hook_tilemap_write(0,0,10,S(wide));
    CHECK(fault_code==GTA_FAULT_TM_WIDTH && writes16==0 && writes32==0 && cache_count==0);
    /* full cache whose every slot is still on screen: a single screen
     * cannot take more glyphs, so this still faults and writes nothing */
    { uint32_t s; reset(20); for(s=0;s<20;s++) map_set(s,10,0xF000u|(47u+s));
      gta_hook_tilemap_write(0,0,20,S(many));
      CHECK(fault_code==GTA_FAULT_TM_CACHE && writes16==0 && writes32==0 && cache_count==20); }
    reset(17); gta_hook_tilemap_write(0,0,20,S(many));
    CHECK(fault_code==0 && cache_count==37);                           /* exactly fills slots 17..36 */
    reset(0); gta_hook_tilemap_write(0,0,0,S(short));
    CHECK(fault_code==GTA_FAULT_TM_WIDTH && writes16==0);
}
/* Browsing a shop: earlier item names leave the screen but stay cached.
 * Overflow must compact, not halt (feedback #26/#28: freeze at 방탄 조끼). */
static void test_cache_compaction(void){
    uint32_t s, w, k;
    /* 37 slots full, nothing referenced anywhere: everything is dropped */
    reset(37); gta_hook_tilemap_write(0,0,5,S(short));
    CHECK(fault_code==0 && cache_count==2);
    CHECK(cache_keys[0]==(0x10000u|0u) && cache_keys[1]==(0x10000u|0x498u));
    CHECK(map_at(3,0)==(0xF000u|47u) && map_at(4,0)==(0xF000u|48u));
    /* live slots 5 and 30 (other rows, palette bits kept) move to 0 and 1 */
    reset(37);
    for(s=0;s<37;s++){ for(w=0;w<8;w++){ uint32_t v=0xA0000000u|s<<8|w; memcpy(vram+0x85E0+32*s+4*w,&v,4);} }
    map_set(7,12,0xF000u|(47u+5u)); map_set(8,12,0xF000u|(47u+30u)); map_set(9,12,0xF000u|(47u+30u));
    map_set(0,20,0x1000u|(47u+30u)); map_set(1,20,0xF000u|12u);        /* tile 12 is not a cache slot */
    gta_hook_tilemap_write(0,0,5,S(short));
    CHECK(fault_code==0 && cache_count==4);
    CHECK(cache_keys[0]==(0xDEAD0000u|5u) && cache_keys[1]==(0xDEAD0000u|30u));
    CHECK(map_at(7,12)==(0xF000u|47u) && map_at(8,12)==(0xF000u|48u) && map_at(9,12)==(0xF000u|48u));
    CHECK(map_at(0,20)==(0x1000u|48u) && map_at(1,20)==(0xF000u|12u));
    for(w=0;w<8;w++){ uint32_t v0,v1; memcpy(&v0,vram+0x85E0+4*w,4); memcpy(&v1,vram+0x85E0+32+4*w,4);
        CHECK(v0==(0xA0000000u|5u<<8|w) && v1==(0xA0000000u|30u<<8|w)); }
    CHECK(map_at(3,0)==(0xF000u|49u) && map_at(4,0)==(0xF000u|50u));
    /* the cells being overwritten do not keep their old slots alive */
    reset(37); for(k=0;k<5;k++) map_set(k,3,0xF000u|(47u+k));
    gta_hook_tilemap_write(0,3,5,S(short));
    CHECK(fault_code==0 && cache_count==2 && map_at(3,3)==(0xF000u|47u) && map_at(0,3)==0xF000u);
    /* a needed key that is still live is reused, not duplicated */
    reset(37); cache_keys[36]=0x10000u; map_set(0,9,0xF000u|(47u+36u));
    gta_hook_tilemap_write(0,0,5,S(short));
    CHECK(fault_code==0 && cache_count==2 && cache_keys[0]==0x10000u && map_at(0,9)==(0xF000u|47u));
    CHECK(map_at(3,0)==(0xF000u|47u) && map_at(4,0)==(0xF000u|48u));
    /* no compaction while the new keys still fit */
    reset(35); gta_hook_tilemap_write(0,0,5,S(short));
    CHECK(fault_code==0 && cache_count==37 && cache_keys[0]==(0xDEAD0000u|0u));
}
static void test_legacy_delegation(void){
    static const uint8_t en[]="HI";
    reset(0); gta_hook_tilemap_write(19,4,10,en);
    CHECK(legacy_calls==1 && lg_col==19 && lg_row==4 && lg_width==10 && lg_str==en && writes16==0 && fault_code==0);
    reset(0); gta_hook_tilemap_write(1,2,3,0);
    CHECK(legacy_calls==1 && lg_str==0);
    reset(0); gta_hook_tilemap_write(0,0,4,S(empty));
    CHECK(fault_code==0 && writes16==4 && map_at(0,0)==0xF000u && map_at(3,0)==0xF000u);
}

static void test_max_count_composite(void){
    uint8_t buf[48]; uint32_t n,k;
    const uint8_t *p=S(max);
    for(n=0;p[n];n++) buf[n]=p[n];
    buf[n]=' '; buf[n+1]='7'; buf[n+2]='2'; buf[n+3]=0;
    menu569=p;
    reset(0); menu_calls=0; gta_hook_tilemap_max_count(0,5,10,buf);
    CHECK(fault_code==0 && legacy_calls==0 && menu_calls==1);
    /* 5 cells: 최 대 ' ' 7 2 right-aligned in width 10 -> cols 5..9 */
    for(k=0;k<5;k++) CHECK(map_at(k,5)==0xF000u);
    CHECK(map_at(5,5)==(0xF000u|47u) && map_at(6,5)==(0xF000u|48u) && map_at(7,5)==0xF000u);
    CHECK(map_at(8,5)==0xF000u && map_at(9,5)==0xF000u);  /* '7','2' unmapped by this fake mapper -> blank */
    CHECK(cache_count==2);
    /* not our shape -> original untouched */
    { static uint8_t other[]="MAX 72"; reset(0); gta_hook_tilemap_max_count(0,5,10,other);
      CHECK(legacy_calls==1 && lg_str==other && writes16==0); }
    buf[n+1]='x'; reset(0); gta_hook_tilemap_max_count(0,5,10,buf); CHECK(legacy_calls==1 && writes16==0);
    buf[n+1]='7'; buf[n]='_'; reset(0); gta_hook_tilemap_max_count(0,5,10,buf); CHECK(legacy_calls==1);
    buf[n]=' '; buf[n+1]=0; reset(0); gta_hook_tilemap_max_count(0,5,10,buf); CHECK(legacy_calls==1);
    /* prefix not pack-owned (English build): delegate */
    { static const uint8_t en[]="MAX"; static uint8_t eb[]="MAX 5"; menu569=en;
      reset(0); gta_hook_tilemap_max_count(0,5,10,eb); CHECK(legacy_calls==1 && lg_str==eb); }
    /* composed width overflow faults without writes */
    menu569=p; buf[n]=' '; for(k=0;k<9;k++) buf[n+1+k]='9'; buf[n+10]=0;
    reset(0); gta_hook_tilemap_max_count(0,5,10,buf); CHECK(fault_code==GTA_FAULT_TM_WIDTH && writes16==0);
    /* the plain hook routes to the composite path only for a measured site */
    buf[n]=' '; buf[n+1]='7'; buf[n+2]=0; menu569=p;
    reset(0); force_site=1; gta_hook_tilemap_write(0,5,10,buf);
    CHECK(fault_code==0 && legacy_calls==0 && cache_count==2);
    reset(0); force_site=0; gta_hook_tilemap_write(0,5,10,buf);
    CHECK(legacy_calls==1 && lg_str==buf);
    /* pure core */
    { uint8_t out[48]; static const uint8_t pre[]="AB", in[]="AB 123"; CHECK(gta_tm_compose_max_count(pre,2,in,out)==6 && out[6]==0);
      static const uint8_t bad[]="AB 12a"; CHECK(gta_tm_compose_max_count(pre,2,bad,out)==-1);
      static const uint8_t longd[]="AB 12345678901"; CHECK(gta_tm_compose_max_count(pre,2,longd,out)==-1); }
}

int main(int argc,char **argv){
    FILE *f; if(argc<2) return 2; f=fopen(argv[1],"rb"); if(!f) return 2;
    pack_len=(uint32_t)fread(pack,1,sizeof pack,f); fclose(f);
    test_right_aligned_korean(); test_ascii_mix_and_blank(); test_reuse_and_controls();
    test_hangul_nibbles(); test_faults_write_nothing(); test_cache_compaction(); test_legacy_delegation();
    test_max_count_composite();
    printf("%d tilemap checks, %d failures\n",checks,failures);
    return failures?1:0;
}
'''


class NativeTilemapTests(unittest.TestCase):
    def test_native_tilemap_contract(self):
        cc = shutil.which("cc")
        if not cc:
            self.skipTest("host C compiler unavailable")
        data, offsets = make_fixture()
        with tempfile.TemporaryDirectory(prefix="gta-tm-") as tmp:
            root = Path(tmp)
            (root / "pack.bin").write_bytes(data)
            (root / "fixture.h").write_text("".join("#define OFF_%s %du\n" % kv for kv in sorted(offsets.items())))
            source = root / "harness.c"
            source.write_text(HARNESS)
            binary = root / "tm-test"
            command = [cc, "-std=c99", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                       "-fsanitize=undefined", "-fno-sanitize-recover=all",
                       "-I", str(RUNTIME), "-I", str(root),
                       str(RUNTIME / "gta_codec.c"), str(RUNTIME / "gta_renderer.c"),
                       str(RUNTIME / "gta_tilemap.c"), str(source), "-o", str(binary)]
            built = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(binary), str(root / "pack.bin")], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            print(ran.stdout.strip())

    def test_bindings_and_trampoline_match_source(self):
        text = (RUNTIME / "gta_tilemap_bindings.c").read_text()
        for addr in ("0x0802DD2C", "0x08346F78", "0x0200142C", "0x02010CA0", "0x08004A5C", "0x0805E330"):
            self.assertIn(addr, text)
        self.assertIn("0xE0, 0xB4, 0x91, 0x46, 0x1F, 0x1C, 0x40, 0x00", text)
        source = Path("/mnt/ssd256/projects/gta-advance-kr/source/pristine.gba")
        if source.exists():
            self.assertEqual(source.read_bytes()[0x4A5C:0x4A6C].hex(), "f0b557464e464546e0b491461f1c4000")
        asm = (RUNTIME / "gta_tilemap_legacy.S").read_text()
        self.assertIn("=0x08004A6D", asm)
        self.assertIn("pop     {r3}", asm)


if __name__ == "__main__":
    unittest.main()
