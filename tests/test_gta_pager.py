"""Host test for the Korean pager hook (gta_pager.c): the real C with a
synthetic RAM/VRAM/mapper binding set. Run: python3 tests/test_gta_pager.py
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
    "zone": "포틀랜드",
    "mix": "A 가A",
    "sixteen": "가" * 16,
    "seventeen": "가" * 17,
    "many": " ".join(chr(0xAC00 + i) for i in range(8)) + "".join(chr(0xAC00 + i) for i in range(8, 16)),
    "wide": "".join(chr(0xAC00 + i) for i in range(16)),
    "ctrl": "가@9나",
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
#include "gta_pager.h"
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

static uint8_t vram[0x10000]; static uint32_t w16, w32, ram_writes;
static uint32_t ram_str, ram_last, ram_len, ram_busy, ram_done, ram_active, ram_block;
static uint8_t cells_rom[64*32]; static int legacy_calls; static const uint8_t *legacy_str;
static uint32_t *slot_of(uint32_t a){
    switch (a) {
    case GTA_PG_STATE_BASE+GTA_PG_OFF_STR: return &ram_str;
    case GTA_PG_STATE_BASE+GTA_PG_OFF_LAST: return &ram_last;
    case GTA_PG_STATE_BASE+GTA_PG_OFF_LEN: return &ram_len;
    case GTA_PG_STATE_BASE+GTA_PG_OFF_BUSY: return &ram_busy;
    case GTA_PG_STATE_BASE+GTA_PG_OFF_DONE: return &ram_done;
    case GTA_PG_STATE_BASE+GTA_PG_OFF_ACTIVE: return &ram_active;
    case GTA_PG_GLOBAL_BLOCK: return &ram_block;
    default: CHECK(0); return &ram_block;
    }
}
uint32_t gta_bind_pg_word(uint32_t a){ return *slot_of(a); }
void gta_bind_pg_word_set(uint32_t a,uint32_t v){ CHECK(a!=GTA_PG_GLOBAL_BLOCK && a!=GTA_PG_STATE_BASE+GTA_PG_OFF_BUSY); ram_writes++; *slot_of(a)=v; }
int32_t gta_bind_pg_map_byte(uint32_t b){ if (b>='A'&&b<='Z') return (int32_t)(b-'A'+1); return -1; }
const uint8_t *gta_bind_pg_glyph_cell(uint32_t id){ CHECK(id<64); return cells_rom+32*id; }
void gta_bind_pg_tile32(uint32_t a,uint32_t v){ CHECK(a>=0x0600A1C0u && a<0x0600A1C0u+26*32 && !(a&3)); w32++; memcpy(vram+(a-0x06000000u),&v,4); }
void gta_bind_pg_map16(uint32_t a,uint32_t v){ CHECK(a>=0x06009C80u && a<0x06009CC0u && !(a&1)); w16++; vram[a-0x06000000u]=(uint8_t)v; vram[a-0x06000000u+1]=(uint8_t)(v>>8); }
void gta_bind_pg_legacy(const uint8_t *s){ legacy_calls++; legacy_str=s; }

static uint32_t cell_at(uint32_t col){ uint32_t o=0x9C80+col*2; return vram[o]|(uint32_t)vram[o+1]<<8; }
static void reset(void){ uint32_t i; fault_code=0; w16=w32=ram_writes=0; legacy_calls=0;
    ram_str=ram_last=ram_len=ram_busy=ram_done=ram_active=ram_block=0;
    memset(vram,0x5A,sizeof vram); for(i=0;i<sizeof cells_rom;i++) cells_rom[i]=(uint8_t)i; }
#define S(n) (pack+OFF_##n)

static void test_zone_right_aligned(void){
    uint32_t c;
    reset(); gta_hook_pager(S(zone));
    CHECK(fault_code==0 && legacy_calls==0 && ram_len==4 && ram_active==1 && ram_done==1);
    CHECK(ram_str==(uint32_t)(uintptr_t)S(zone) && ram_last==ram_str);
    for(c=13;c<25;c++) CHECK(cell_at(c)==0xF0E8u);        /* clear run 0x9C9A.. */
    CHECK(cell_at(25)==0xF10Eu && cell_at(26)==0xF10Fu && cell_at(27)==0xF110u && cell_at(28)==0xF111u);
    CHECK(w32==32 && w16==16+4);
}
static void test_mix_reuse_and_nibbles(void){
    uint32_t w;
    reset(); gta_hook_pager(S(mix));
    CHECK(fault_code==0 && ram_len==4);
    CHECK(cell_at(25)==0xF10Eu && cell_at(26)==0xF0E8u && cell_at(27)==0xF10Fu && cell_at(28)==0xF10Eu);
    CHECK(w32==16);
    memcpy(&w,vram+0xA1C0+32,4); CHECK((w&0xFu)==0xDu);
    memcpy(&w,vram+0xA1C0+32+4,4); CHECK(((w>>4)&0xFu)==1u);
    reset(); gta_hook_pager(S(ctrl)); CHECK(fault_code==0 && ram_len==2);
}
static void test_early_exits_keep_original_state(void){
    reset(); ram_last=(uint32_t)(uintptr_t)S(zone); gta_hook_pager(S(zone));
    CHECK(fault_code==0 && w16==0 && w32==0 && ram_len==0 && ram_active==1 && ram_done==0);
    reset(); ram_busy=1; gta_hook_pager(S(zone)); CHECK(w16==0 && ram_done==0);
    reset(); ram_block=1; gta_hook_pager(S(zone)); CHECK(w16==0 && ram_done==0);
}
static void test_faults_write_nothing(void){
    reset(); gta_hook_pager(S(sixteen)); CHECK(fault_code==0 && ram_len==16 && cell_at(13)==0xF10Eu);
    reset(); gta_hook_pager(S(seventeen)); CHECK(fault_code==GTA_FAULT_PG_WIDTH && w16==0 && w32==0 && ram_writes==0);
    reset(); gta_hook_pager(S(wide)); CHECK(fault_code==0 && ram_len==16 && w32==16*8);
}
static void test_legacy(void){
    static const uint8_t en[]="PORTLAND";
    reset(); gta_hook_pager(en); CHECK(legacy_calls==1 && legacy_str==en && ram_writes==0 && w16==0);
    reset(); gta_hook_pager(0); CHECK(legacy_calls==1 && legacy_str==0);
}

int main(int argc,char **argv){
    FILE *f; if(argc<2) return 2; f=fopen(argv[1],"rb"); if(!f) return 2;
    pack_len=(uint32_t)fread(pack,1,sizeof pack,f); fclose(f);
    test_zone_right_aligned(); test_mix_reuse_and_nibbles(); test_early_exits_keep_original_state();
    test_faults_write_nothing(); test_legacy();
    printf("%d pager checks, %d failures\n",checks,failures);
    return failures?1:0;
}
'''


class NativePagerTests(unittest.TestCase):
    def test_native_pager_contract(self):
        cc = shutil.which("cc")
        if not cc:
            self.skipTest("host C compiler unavailable")
        data, offsets = make_fixture()
        with tempfile.TemporaryDirectory(prefix="gta-pg-") as tmp:
            root = Path(tmp)
            (root / "pack.bin").write_bytes(data)
            (root / "fixture.h").write_text("".join("#define OFF_%s %du\n" % kv for kv in sorted(offsets.items())))
            (root / "harness.c").write_text(HARNESS)
            binary = root / "pg-test"
            command = [cc, "-std=c99", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                       "-fsanitize=undefined", "-fno-sanitize-recover=all",
                       "-I", str(RUNTIME), "-I", str(root),
                       str(RUNTIME / "gta_codec.c"), str(RUNTIME / "gta_renderer.c"),
                       str(RUNTIME / "gta_pager.c"), str(root / "harness.c"), "-o", str(binary)]
            built = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(binary), str(root / "pack.bin")], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            print(ran.stdout.strip())

    def test_bindings_and_trampoline_match_source(self):
        text = (RUNTIME / "gta_pager_bindings.c").read_text()
        for addr in ("0x0802DD2C", "0x08346478", "0x0802AC6C"):
            self.assertIn(addr, text)
        source = Path("/mnt/ssd256/projects/gta-advance-kr/source/pristine.gba")
        if source.exists():
            self.assertEqual(source.read_bytes()[0x2AC6C:0x2AC74].hex(), "f0b557464e464546")
        self.assertIn("=0x0802AC75", (RUNTIME / "gta_pager_legacy.S").read_text())


if __name__ == "__main__":
    unittest.main()
