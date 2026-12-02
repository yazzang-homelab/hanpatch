"""Host test for the GTA Advance Korean HUD text hook (gta_hud.c): the real C
compiled with a synthetic VRAM / ROM-table / mapper binding set. The pack
comes from the Python owner gta_runtime.make_pack (v3 outlined large cells,
body at 1,1). Run: python3 tests/test_gta_hud.py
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
    "plain": "가 나",
    "lead": "\n\r\t 가",
    "empty": "",
    "onlyws": " \n",
    "ascii": "AB",
    "unmapped": "A~B",
    "icon": "@1가",
    "style": "가@0나",
    "long": "가\n" * 9,
    "pct": "가 %0",
    "pctover": "%0" * 27,
    "pctpage": "%A " * 18,
    "badmap": "Z",
    "wide": "가" * 29,
}


def glyph(cp, size, advance):
    # small: ink at (0,0); large: body at (1,1) -- the outlined v3 ring needs a margin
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
#include "gta_hud.h"
#include "gta_dialogue.h"
#include "fixture.h"

static uint8_t pack[65536]; static uint32_t pack_len, fault_code;
static int checks, failures;
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #x); } } while (0)

/* ---- renderer bindings ------------------------------------------------- */
const uint8_t *gta_bind_pack(uint32_t *n) { *n=pack_len; return pack; }
void gta_bind_font_globals(struct gta_font_globals *out) { memset(out,0,sizeof *out); CHECK(0); }
uint32_t gta_bind_toupper(uint32_t b) { return b; }
void gta_bind_blit_cell8(uint32_t d,int32_t x,const uint8_t *c,int32_t t) { (void)d;(void)x;(void)c;(void)t; CHECK(0); }
void gta_bind_legacy_draw_glyph(uint32_t b,int32_t x,int32_t y) { (void)b;(void)x;(void)y; CHECK(0); }
int32_t gta_bind_legacy_draw_left(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)y; CHECK(0); return x; }
void gta_bind_legacy_draw_center(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
void gta_bind_legacy_draw_right(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
int32_t gta_bind_fault(uint32_t code) { if (!fault_code) fault_code=code; return -(int32_t)code; }

/* ---- dialogue bindings: only the substitution four are reachable ------- */
static uint32_t number_value=7; static const uint8_t legacy_word[]="ABCDEFGHIJ";
const uint8_t *gta_bind_dlg_directory(uint32_t *c){ *c=0; CHECK(0); return 0; }
const uint8_t *gta_bind_dlg_resolve(uint32_t w){ (void)w; CHECK(0); return 0; }
uint32_t gta_bind_dlg_language(void){ CHECK(0); return 0; }
uint32_t gta_bind_dlg_skip_get(void){ CHECK(0); return 0; }
void gta_bind_dlg_skip_set(void){ CHECK(0); }
uint32_t gta_bind_dlg_ready(void){ CHECK(0); return 0; }
void gta_bind_dlg_begin_bg(void){ CHECK(0); }
void gta_bind_dlg_begin_a(uint32_t f){ (void)f; CHECK(0); }
void gta_bind_dlg_begin_b(uint32_t f){ (void)f; CHECK(0); }
void gta_bind_dlg_clear_row(int32_t x,int32_t y,int32_t w){ (void)x;(void)y;(void)w; CHECK(0); }
void gta_bind_dlg_tick_a(void){ CHECK(0); }
void gta_bind_dlg_tick_b(void){ CHECK(0); }
void gta_bind_dlg_tick_c(void){ CHECK(0); }
uint32_t gta_bind_dlg_keys(void){ CHECK(0); return 0; }
void gta_bind_dlg_ack(uint32_t id){ (void)id; CHECK(0); }
void gta_bind_dlg_end_a(void){ CHECK(0); }
void gta_bind_dlg_end_b(void){ CHECK(0); }
int32_t gta_bind_dlg_legacy_message(uint32_t id, uint32_t flag){ (void)id;(void)flag; CHECK(0); return 0; }
uint32_t gta_bind_dlg_number(uint32_t index){ CHECK(index==0); return number_value; }
void gta_bind_dlg_format_uint(uint32_t v, uint8_t *tmp){ char b[12]; int n=snprintf(b,sizeof b,"%u",(unsigned)v); memcpy(tmp,b,(size_t)n+1); }
uint32_t gta_bind_dlg_symbol(uint32_t letter){ return letter=='A' ? 5 : 0; }
const uint8_t *gta_bind_dlg_menu_text(uint32_t id){ CHECK(id==5); return legacy_word; }

/* ---- HUD bindings: VRAM model, ROM tables, mapper, source, legacy ------ */
#define VRAM_BASE 0x06000000u
static uint8_t vram[0x10000]; static uint32_t writes16, writes32, lang;
static uint8_t glyph_rom[72*32], icon_rom[64*32];
static const uint8_t *source_set; static int source_sets;
static int legacy_calls; static uint32_t legacy_aux, legacy_alt; static const uint8_t *legacy_src; static uint8_t *legacy_style;
static uint8_t legacy_ret[4];
uint32_t gta_bind_hud_language(void){ return lang; }
int32_t gta_bind_hud_map_byte(uint32_t b){
    if (b=='Z') return 100;                    /* out-of-range index: must be refused */
    if (b>='0'&&b<='9') return (int32_t)(b-'0');
    if (b>='A'&&b<='Y') return (int32_t)(10+b-'A');
    return -1;                                 /* '~' etc: blank spacing cell */
}
const uint8_t *gta_bind_hud_glyph_cell(uint32_t i){ CHECK(i<72); return glyph_rom+32*i; }
const uint8_t *gta_bind_hud_icon_cell(uint32_t i){ CHECK(i<64); return icon_rom+32*i; }
void gta_bind_hud_map16(uint32_t a, uint32_t v){ CHECK(a>=VRAM_BASE+0x9B00 && a<VRAM_BASE+0x9D00 && !(a&1)); writes16++; vram[a-VRAM_BASE]=(uint8_t)v; vram[a-VRAM_BASE+1]=(uint8_t)(v>>8); }
void gta_bind_hud_tile32(uint32_t a, uint32_t v){ CHECK(a>=VRAM_BASE+0xA1C0 && a<VRAM_BASE+0xA1C0+47*32 && !(a&3)); writes32++; memcpy(vram+(a-VRAM_BASE),&v,4); }
void gta_bind_hud_source_set(const uint8_t *s){ source_set=s; source_sets++; }
static const uint8_t *ram_line; static uint32_t ram_line_len;
uint32_t gta_bind_hud_ram_bound(const uint8_t *s){ return (ram_line && s>=ram_line && s<ram_line+ram_line_len) ? (uint32_t)(ram_line+ram_line_len-s) : 0; }
const uint8_t *gta_bind_hud_legacy(uint32_t aux,const uint8_t *src,uint32_t alt,uint8_t *style){
    legacy_calls++; legacy_aux=aux; legacy_src=src; legacy_alt=alt; legacy_style=style; return legacy_ret; }

static uint32_t map_at(uint32_t off){ return vram[off] | (uint32_t)vram[off+1]<<8; }
static uint32_t tile_row(uint32_t slot, uint32_t y){ uint32_t v; memcpy(&v, vram+0xA1C0+32*slot+4*y, 4); return v; }
static void reset(void){
    uint32_t i; fault_code=0; writes16=writes32=0; lang=0; source_set=0; source_sets=0; legacy_calls=0; number_value=7;
    memset(vram,0x5A,sizeof vram);
    for (i=0;i<sizeof glyph_rom;i++) glyph_rom[i]=(uint8_t)(0x30 | (i/32));    /* nibbles: 0 and 3 in the low bits */
    for (i=0;i<sizeof icon_rom;i++) icon_rom[i]=(uint8_t)(0xA0 | (i/32));
}
/* count map entries not equal to F0E8 inside the 8x30 clear rectangle */
static uint32_t nonempty_in_rect(void){ uint32_t r,c,n=0; for(r=0;r<8;r++) for(c=0;c<30;c++) if (map_at(0x9B00+64*r+2*c)!=0xF0E8) n++; return n; }
/* the 192-entry fill from 0x9B40 is the only writer of columns 30/31 (rows 1..6) */
static int extra_cleared(void){ uint32_t r; for(r=1;r<=6;r++) if (map_at(0x9B00+64*r+60)!=0xF0E8 || map_at(0x9B00+64*r+62)!=0xF0E8) return 0; return 1; }
static int untouched(uint32_t off){ return map_at(off)==0x5A5A; }

static void test_layout(void){
    uint8_t style=0; const uint8_t *ret;
    /* plain "가 나": width 28, margin 1, 1 row centred at map row 3 */
    reset(); ret=gta_hook_hud_text(0,pack+OFF_plain,0,&style);
    CHECK(fault_code==0 && ret==pack+OFF_plain+5 && *ret==0 && source_set==pack+OFF_plain && source_sets==1 && legacy_calls==0);
    CHECK(writes16==8*30+192+3 && writes32==2*8);
    CHECK(map_at(0x9BDA)==0xF10E && map_at(0x9BDC)==0xF13D && map_at(0x9BDE)==0xF10F);
    CHECK(nonempty_in_rect()==3 && extra_cleared());
    CHECK(untouched(0x9B3C) && untouched(0x9B3E) && untouched(0x9B00+64*7+60) && untouched(0x9B00+64*7+62)); /* unused columns 30/31 */
    /* KO 4bpp: ink (0,0) -> 3, shadow (1,0),(0,1),(1,1) -> 1, low nibble first */
    CHECK(tile_row(0,0)==0x00000013u && tile_row(0,1)==0x00000011u && tile_row(0,2)==0 && tile_row(0,7)==0);
    CHECK(tile_row(1,0)==0x00000013u);
    CHECK(vram[0xA1C0+2*32]==0x5A);       /* slot 2 untouched */
    /* aux -> width 21 / margin 8 ; alt -> width 25 / margin 4 */
    reset(); style=0; ret=gta_hook_hud_text(1,pack+OFF_plain,0,&style);
    CHECK(fault_code==0 && map_at(0x9B00+16+192+2*9)==0xF10E && map_at(0x9B00+16+192+2*11)==0xF10F && nonempty_in_rect()==3);
    reset(); style=0; ret=gta_hook_hud_text(1,pack+OFF_plain,1,&style);
    CHECK(fault_code==0 && map_at(0x9B00+8+192+2*11)==0xF10E && map_at(0x9B00+8+192+2*13)==0xF10F && nonempty_in_rect()==3);
    /* leading LF/CR/TAB/space skipped; return pointer is the NUL */
    reset(); style=0; ret=gta_hook_hud_text(0,pack+OFF_lead,0,&style);
    CHECK(fault_code==0 && ret==pack+OFF_lead+6 && *ret==0 && map_at(0x9BDC)==0xF10E && nonempty_in_rect()==1);
    /* empty / whitespace-only: dismissal, no writes at all */
    reset(); style=0; ret=gta_hook_hud_text(0,pack+OFF_empty,0,&style);
    CHECK(ret==0 && fault_code==0 && writes16==0 && writes32==0 && source_set==pack+OFF_empty);
    reset(); style=0; ret=gta_hook_hud_text(0,pack+OFF_onlyws,0,&style);
    CHECK(ret==0 && fault_code==0 && writes16==0 && writes32==0);
}

static void test_glyph_kinds(void){
    uint8_t style; const uint8_t *ret;
    /* original ROM glyphs via mapper: A -> 10, B -> 11 */
    reset(); style=0; ret=gta_hook_hud_text(0,pack+OFF_ascii,0,&style);
    CHECK(fault_code==0 && ret==pack+OFF_ascii+2 && writes32==16);
    CHECK(tile_row(0,0)==0x3A3A3A3Au && tile_row(1,3)==0x3B3B3B3Bu && map_at(0x9BDC)==0xF10E && map_at(0x9BDE)==0xF10F);
    /* unmapped byte -> blank F13D spacing cell, not cached */
    reset(); style=0; ret=gta_hook_hud_text(0,pack+OFF_unmapped,0,&style);
    CHECK(fault_code==0 && writes32==16 && map_at(0x9BDA)==0xF10E && map_at(0x9BDC)==0xF13D && map_at(0x9BDE)==0xF10F);
    /* icon '@1' under language 2 -> index 4*2+0 = 8 */
    reset(); style=0; lang=2; ret=gta_hook_hud_text(0,pack+OFF_icon,0,&style);
    CHECK(fault_code==0 && writes32==16 && tile_row(0,0)==0xA8A8A8A8u && tile_row(1,0)==0x00000013u);
    CHECK(map_at(0x9BDC)==0xF10E && map_at(0x9BDE)==0xF10F);
    /* style 1 in force: ink nibble 3 -> 6; '@0' resets to 0 and is committed */
    reset(); style=1; ret=gta_hook_hud_text(0,pack+OFF_style,0,&style);
    CHECK(fault_code==0 && style==0 && writes32==16 && tile_row(0,0)==0x00000016u && tile_row(0,1)==0x00000011u && tile_row(1,0)==0x00000013u);
    reset(); style=1; ret=gta_hook_hud_text(0,pack+OFF_ascii,0,&style);
    CHECK(fault_code==0 && tile_row(0,0)==0x6A6A6A6Au);
    reset(); style=5; ret=gta_hook_hud_text(0,pack+OFF_ascii,0,&style);
    CHECK(fault_code==0 && style==5 && tile_row(0,0)==0x2A2A2A2Au);
}

static void test_resolve_key(void){
    struct gta_pack_view v; uint32_t t[8];
    reset(); CHECK(gta_pack_open(pack,pack_len,&v)==0);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(1,0,72),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(1,0,71),t)==0 && t[0]==0x77777777u);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(2,0,0x100+11171),t)==-GTA_FAULT_GLYPH_MISSING);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(2,0,0x100+11172),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(2,0,5),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(3,0,0x0200),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(3,0,0x0205),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(3,1,0x0201),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(3,0,0x0404),t)==0 && t[0]==0xB3B3B3B3u);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(3,0,0x0501),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(3,0,0x0F04),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(0,0,1),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,gta_hud_make_key(4,0,1),t)==-GTA_FAULT_HUD_KEY);
    CHECK(gta_hud_resolve_key(&v,0x10000000u|0x00100000u,t)==-GTA_FAULT_HUD_KEY);   /* reserved bits */
    CHECK(gta_hud_resolve_key(0,gta_hud_make_key(1,0,1),t)==-GTA_FAULT_ARG);
    CHECK(fault_code==0);
}

static void test_paging(void){
    uint8_t style=0; const uint8_t *ret, *ret2;
    /* 9 rows of one syllable: page 1 = 8 rows from map row 0, page 2 = 1 row */
    reset(); ret=gta_hook_hud_text(0,pack+OFF_long,0,&style);
    CHECK(fault_code==0 && ret==pack+OFF_long+8*3 && ret!=0 && *ret!=0 && nonempty_in_rect()==8);
    CHECK(map_at(0x9B00+2+2*13)==0xF10E && map_at(0x9B00+64*7+2+2*13)==0xF10E && writes32==8);
    reset(); style=0; ret2=gta_hook_hud_text(0,ret,0,&style);
    CHECK(fault_code==0 && ret2==pack+OFF_long+9*3 && *ret2==0 && source_set==ret && nonempty_in_rect()==1 && map_at(0x9BDC)==0xF10E);
    /* page end pointer past the last non-empty page is the NUL: calling again dismisses */
    reset(); style=0; CHECK(gta_hook_hud_text(0,ret2,0,&style)==0 && writes16==0 && fault_code==0);
    /* one word wider than the row never renders */
    reset(); style=0; CHECK(gta_hook_hud_text(0,pack+OFF_wide,0,&style)==0 && fault_code==GTA_FAULT_HUD_PLAN && writes16==0 && writes32==0);
}

static void test_percent(void){
    uint8_t style=0; const uint8_t *ret;
    /* "가 %0" -> "가 7": returns the ORIGINAL source + strlen, digits via mapper (7 -> index 7) */
    reset(); ret=gta_hook_hud_text(0,pack+OFF_pct,0,&style);
    CHECK(fault_code==0 && ret==pack+OFF_pct+5 && *ret==0 && writes32==16);
    CHECK(map_at(0x9BDA)==0xF10E && map_at(0x9BDC)==0xF13D && map_at(0x9BDE)==0xF10F && tile_row(1,0)==0x37373737u);
    reset(); style=0; number_value=4294967295u; ret=gta_hook_hud_text(0,pack+OFF_pct,0,&style);
    CHECK(fault_code==0 && ret==pack+OFF_pct+5 && nonempty_in_rect()==12 && writes32==8*(1+6));   /* digits 4,2,9,6,7,5 unique */
    /* 270 digits + NUL overflow the substitution buffer: fault before any write */
    reset(); style=0; number_value=4294967295u; CHECK(gta_hook_hud_text(0,pack+OFF_pctover,0,&style)==0 && fault_code==GTA_FAULT_DLG_OVERFLOW && writes16==0 && writes32==0);
    /* 18 x 10-char words fit 270 bytes but need 9 rows: fault before any write */
    reset(); style=0; CHECK(gta_hook_hud_text(0,pack+OFF_pctpage,0,&style)==0 && fault_code==GTA_FAULT_HUD_PAGE && writes16==0 && writes32==0);
}

static void test_faults_before_writes(void){
    uint8_t style=0, save[2];
    reset(); lang=256;
    CHECK(gta_hook_hud_text(0,pack+OFF_icon,0,&style)==0 && fault_code==GTA_FAULT_HUD_KEY && writes16==0 && writes32==0);
    /* mapper index out of range -> planner refusal, nothing written */
    reset(); CHECK(gta_hook_hud_text(0,pack+OFF_badmap,0,&style)==0 && fault_code==GTA_FAULT_HUD_PLAN && writes16==0 && writes32==0 && source_sets==1);
    /* missing pack glyph: rewrite "나" in the pool to U+D7A3 (absent) */
    reset(); style=0; memcpy(save,pack+OFF_plain+3,2); pack[OFF_plain+3]=0xD7; pack[OFF_plain+4]=0xA3;
    CHECK(gta_hook_hud_text(0,pack+OFF_plain,0,&style)==0 && fault_code==GTA_FAULT_GLYPH_MISSING && writes16==0 && writes32==0);
    memcpy(pack+OFF_plain+3,save,2);
    /* invalid pack faults even for a legacy pointer, before routing */
    reset(); style=0; pack[0]=0;
    CHECK(gta_hook_hud_text(0,legacy_ret,0,&style)==0 && fault_code==GTA_FAULT_PACK_HEADER && legacy_calls==0 && writes16==0);
    pack[0]='G';
    /* NULL style pointer for a KO string is an argument fault */
    reset(); CHECK(gta_hook_hud_text(0,pack+OFF_plain,0,0)==0 && fault_code==GTA_FAULT_ARG && writes16==0);
}

static void test_sealed_ram(void){
    /* a copy of a pack string in RAM: legacy unless the package seal vouches for it */
    static uint8_t ram[64]; uint8_t style=0; const uint8_t *ret, *k=pack+OFF_plain; uint32_t n=0, m1, m2;
    while (k[n]) n++;
    memcpy(ram,k,n+1);
    reset(); ret=gta_hook_hud_text(0,ram,0,&style);
    CHECK(ret==legacy_ret && legacy_calls==1 && legacy_src==ram && writes16==0 && writes32==0);
    reset(); style=0; ret=gta_hook_hud_text(0,k,0,&style); m1=writes16; m2=writes32;
    reset(); style=0; ram_line=ram; ram_line_len=n+1;
    ret=gta_hook_hud_text(0,ram,0,&style);
    CHECK(fault_code==0 && legacy_calls==0 && source_set==ram && writes16==m1 && writes32==m2 && ret==ram+n && *ret==0);
    ram_line=0; ram_line_len=0;
}

static void test_legacy(void){
    uint8_t style=9; static const uint8_t en[]="HELLO"; const uint8_t *ret;
    reset(); ret=gta_hook_hud_text(3,en,4,&style);
    CHECK(ret==legacy_ret && legacy_calls==1 && legacy_aux==3 && legacy_src==en && legacy_alt==4 && legacy_style==&style);
    CHECK(fault_code==0 && writes16==0 && writes32==0 && source_sets==0 && style==9);
    reset(); ret=gta_hook_hud_text(0,0,0,&style); CHECK(ret==legacy_ret && legacy_calls==1 && legacy_src==0);
}

int main(int argc, char **argv){
    FILE *f; if (argc<2) return 2; f=fopen(argv[1],"rb"); if(!f) return 2;
    pack_len=(uint32_t)fread(pack,1,sizeof pack,f); fclose(f);
    test_layout(); test_glyph_kinds(); test_resolve_key(); test_paging(); test_percent();
    test_faults_before_writes(); test_legacy(); test_sealed_ram();
    printf("%d hud checks, %d failures\n",checks,failures);
    return failures ? 1 : 0;
}
'''


class NativeHudTests(unittest.TestCase):
    def test_native_hud_contract(self):
        cc = shutil.which("cc")
        if not cc:
            self.skipTest("host C compiler unavailable")
        data, offsets = make_fixture()
        with tempfile.TemporaryDirectory(prefix="gta-hud-") as tmp:
            root = Path(tmp)
            (root / "pack.bin").write_bytes(data)
            (root / "fixture.h").write_text("".join("#define OFF_%s %du\n" % kv for kv in sorted(offsets.items())))
            source = root / "harness.c"
            source.write_text(HARNESS)
            binary = root / "hud-test"
            command = [cc, "-std=c99", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                       "-fsanitize=undefined", "-fno-sanitize-recover=all",
                       "-I", str(RUNTIME), "-I", str(root),
                       str(RUNTIME / "gta_codec.c"), str(RUNTIME / "gta_renderer.c"),
                       str(RUNTIME / "gta_dialogue.c"), str(RUNTIME / "gta_hud_page.c"),
                       str(RUNTIME / "gta_hud.c"), str(source), "-o", str(binary)]
            built = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(binary), str(root / "pack.bin")], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            print(ran.stdout.strip())

    def test_hud_bindings_reference_only_fixed_addresses(self):
        text = (RUNTIME / "gta_hud_bindings.c").read_text()
        for addr in ("0x0805E324", "0x0802DD2C", "0x083478D8", "0x08346D78", "0x02026B88", "0x0802E04C"):
            self.assertIn(addr, text)
        self.assertIn("0xF0, 0xB5, 0x57, 0x46, 0x4E, 0x46, 0x45, 0x46,", text)
        self.assertIn("0xE0, 0xB4, 0xFC, 0xB0, 0x07, 0x1C, 0x61, 0xAC", text)
        asm = (RUNTIME / "gta_hud_legacy.S").read_text()
        self.assertIn("=0x0802E05D", asm)
        self.assertIn("push    {r3}", asm)
        self.assertIn("pop     {r3}", asm)
        self.assertIn("bx      ip", asm)


if __name__ == "__main__":
    unittest.main()
