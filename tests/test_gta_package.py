"""Host test for the hidden-package counter hook (gta_package.c): the real C
with synthetic bindings. Run: python3 tests/test_gta_package.py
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
    "found": "발견",
    "of": "/",
    "packages": "패키지",
    "reward": "@8은신처@0에서 권총이 지급되었습니다.",
    "long": "가" * 130,
    "longer": "가" * 140,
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
#include "gta_package.h"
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

static uint8_t buffer[GTA_PKG_BUFFER_BYTES]; static uint32_t tag[4];
static uint32_t block_a, block_b; static int32_t count_n, count_total; static uint32_t count_sel;
static int legacy_calls, push_calls, show_calls; static uint32_t legacy_sel, legacy_id, show_mode;
static const uint8_t *push_text, *show_text; static int english;
static const uint8_t en_found[]="FOUND", en_of[]="OF", en_pk[]="PACKAGES";
static const uint8_t *menu_of(uint32_t id){
    if (english) return id==157?en_found:id==158?en_of:en_pk;
    switch(id){ case 157: return pack+OFF_found; case 158: return pack+OFF_of; case 159: return pack+OFF_packages;
                case 522: return pack+OFF_reward; case 900: return pack+OFF_long; case 902: return pack+OFF_longer; case 901: return en_pk; }
    return 0;
}
uint32_t gta_bind_pkg_word(uint32_t a){ if (a==GTA_PKG_STATE_BASE+GTA_PKG_OFF_BLOCK_A) return block_a;
    if (a==GTA_PKG_STATE_BASE+GTA_PKG_OFF_BLOCK_B) return block_b;
    CHECK(0);
    return 0; }
int32_t gta_bind_pkg_count(uint32_t sel,int32_t *total){ count_sel=sel; *total=count_total; return count_n; }
const uint8_t *gta_bind_pkg_menu_text(uint32_t id){ return menu_of(id); }
static uint32_t reward_id=522;
uint32_t gta_bind_pkg_reward_id(uint32_t q){ CHECK(q>=1 && q<=10); return reward_id; }
void gta_bind_pkg_briefing_push(const uint8_t *t){ push_calls++; push_text=t; }
void gta_bind_pkg_hud_show(const uint8_t *t,uint32_t m){ show_calls++; show_text=t; show_mode=m; }
uint8_t *gta_bind_pkg_buffer(void){ return buffer; }
volatile uint32_t *gta_bind_pkg_tag(void){ return tag; }
int32_t gta_bind_pkg_legacy(uint32_t s,uint32_t i){ legacy_calls++; legacy_sel=s; legacy_id=i; return 77; }

static void reset(void){ fault_code=0; memset(buffer,0x5A,sizeof buffer); memset(tag,0,sizeof tag);
    block_a=block_b=0; count_n=5; count_total=100; count_sel=0; legacy_calls=push_calls=show_calls=0;
    push_text=show_text=0; english=0; reward_id=522; }
static uint32_t slen(const uint8_t *s){ uint32_t n=0; while(s[n]) n++; return n; }
static int starts(const uint8_t *buf,const uint8_t *a,uint32_t *pos){ uint32_t n=slen(a); if(memcmp(buf+*pos,a,n)) return 0; *pos+=n; return 1; }
static int lit(const uint8_t *buf,const char *a,uint32_t *pos){ uint32_t n=(uint32_t)strlen(a); if(memcmp(buf+*pos,a,n)) return 0; *pos+=n; return 1; }

static void test_korean_order(void){
    uint32_t p=0; int32_t rc;
    reset(); rc=gta_hook_package(79,159);
    CHECK(rc==1 && fault_code==0 && legacy_calls==0 && count_sel==79);
    CHECK(starts(buffer,pack+OFF_packages,&p) && lit(buffer," 5",&p) && starts(buffer,pack+OFF_of,&p)
          && lit(buffer,"100 ",&p) && starts(buffer,pack+OFF_found,&p) && buffer[p]==0);
    CHECK(show_calls==1 && show_text==buffer && show_mode==2 && push_calls==0);
    CHECK(tag[0]==GTA_PKG_MAGIC && tag[1]==p && tag[2]==gta_package_hash(buffer,p) && tag[3]==~tag[2]);
    CHECK(gta_package_ram_bound(buffer)==p+1 && gta_package_ram_bound(buffer+3)==p-2);
    CHECK(gta_package_ram_bound(buffer+p+1)==0 && gta_package_ram_bound(pack)==0);
}

static void test_seal_voided(void){
    uint32_t n;
    reset(); gta_hook_package(79,159); n=tag[1];
    buffer[0]='F';                                   /* any later writer changes the bytes */
    CHECK(gta_package_ram_bound(buffer)==0);
    reset(); gta_hook_package(79,159); tag[3]^=1; CHECK(gta_package_ram_bound(buffer)==0);
    reset(); gta_hook_package(79,159); buffer[n]='x'; CHECK(gta_package_ram_bound(buffer)==0);
    reset(); CHECK(gta_package_ram_bound(buffer)==0);   /* never sealed */
}

static void test_reward(void){
    uint32_t p=0;
    reset(); count_n=10; gta_hook_package(79,159);
    CHECK(fault_code==0 && push_calls==1 && push_text==pack+OFF_reward && show_calls==1);
    CHECK(starts(buffer,pack+OFF_packages,&p) && lit(buffer," 10",&p) && starts(buffer,pack+OFF_of,&p)
          && lit(buffer,"100 ",&p) && starts(buffer,pack+OFF_found,&p) && lit(buffer,". ",&p)
          && starts(buffer,pack+OFF_reward,&p) && buffer[p]==0);
    reset(); count_n=100; gta_hook_package(79,159); CHECK(push_calls==1 && fault_code==0);
    reset(); count_n=15;  gta_hook_package(79,159); CHECK(push_calls==0);
    reset(); count_n=0;   gta_hook_package(79,159); CHECK(push_calls==0 && buffer[slen(pack+OFF_packages)+1]=='0');
    reset(); count_n=110; count_total=200; gta_hook_package(79,159); CHECK(push_calls==0);
    /* reward on another id never applies */
    reset(); count_n=10; gta_hook_package(79,158); CHECK(push_calls==0 && show_calls==1);
    /* a reward string that is not pack-owned: fault before any write */
    reset(); count_n=10; reward_id=901; gta_hook_package(79,159);
    CHECK(fault_code==GTA_FAULT_PKG_REWARD && show_calls==0 && push_calls==0 && tag[0]==0 && buffer[0]==0x5A);
}

static void test_clamp_and_format(void){
    uint8_t d[4]; uint32_t p;
    reset(); count_n=150; count_total=100; gta_hook_package(79,159);
    p=slen(pack+OFF_packages); CHECK(!memcmp(buffer+p," 100",4));
    CHECK(gta_package_format(0,d)==1 && d[0]=='0');
    CHECK(gta_package_format(7,d)==1 && d[0]=='7');
    CHECK(gta_package_format(42,d)==2 && d[0]=='4' && d[1]=='2');
    CHECK(gta_package_format(999,d)==3 && d[0]=='9' && d[2]=='9');
    CHECK(gta_package_format(1000,d)==1 && d[0]=='0');
}

static void test_blocked_and_legacy(void){
    int32_t rc;
    reset(); block_a=1; rc=gta_hook_package(79,159);
    CHECK(rc==0 && show_calls==0 && legacy_calls==0 && tag[0]==0 && buffer[0]==0x5A);
    reset(); block_b=2; rc=gta_hook_package(79,159); CHECK(rc==0 && show_calls==0);
    reset(); english=1; rc=gta_hook_package(79,159);
    CHECK(rc==77 && legacy_calls==1 && legacy_sel==79 && legacy_id==159 && show_calls==0 && tag[0]==0);
    reset(); rc=gta_hook_package(79,901);                 /* noun not pack-owned */
    CHECK(rc==77 && legacy_calls==1 && legacy_id==901 && tag[0]==0);
}

static void test_overflow(void){
    reset(); count_n=10; gta_hook_package(79,900);
    CHECK(fault_code==0 && show_calls==1 && tag[1]==272); /* 260 B noun + 12 B fits 288 */
    reset(); count_n=10; gta_hook_package(79,902);
    CHECK(fault_code==GTA_FAULT_PKG_OVERFLOW && show_calls==0 && tag[0]==0);
    reset(); count_n=10; reward_id=902; gta_hook_package(79,159);
    CHECK(fault_code==GTA_FAULT_PKG_OVERFLOW && show_calls==0 && push_calls==0 && tag[0]==0 && buffer[0]==0x5A);
}

int main(int argc, char **argv){
    FILE *f; if (argc<2) return 2; f=fopen(argv[1],"rb"); if(!f) return 2;
    pack_len=(uint32_t)fread(pack,1,sizeof pack,f); fclose(f);
    test_korean_order(); test_seal_voided(); test_reward(); test_clamp_and_format();
    test_blocked_and_legacy(); test_overflow();
    printf("%d package checks, %d failures\n",checks,failures);
    return failures ? 1 : 0;
}
'''


class NativePackageTests(unittest.TestCase):
    def test_package_contract(self):
        cc = shutil.which("cc")
        if cc is None:
            self.skipTest("no host C compiler")
        pack, offsets = make_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pack.bin").write_bytes(pack)
            (root / "fixture.h").write_text("".join(
                "#define OFF_%s %du\n" % (k, offsets[k]) for k in MESSAGES))
            source = root / "harness.c"
            source.write_text(HARNESS)
            binary = root / "harness"
            command = [cc, "-std=c99", "-Wall", "-Wextra", "-Werror", "-I", str(RUNTIME), "-I", str(root),
                       str(RUNTIME / "gta_codec.c"), str(RUNTIME / "gta_renderer.c"),
                       str(RUNTIME / "gta_package.c"), str(source), "-o", str(binary)]
            built = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(binary), str(root / "pack.bin")], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            print(ran.stdout.strip())

    def test_package_bindings_reference_only_fixed_addresses(self):
        text = (RUNTIME / "gta_package_bindings.c").read_text()
        for addr in ("0x080300A8", "0x0802FFE0", "0x0805E330", "0x08CA6242", "0x08007CB4", "0x0802AB90"):
            self.assertIn(addr, text)
        self.assertIn("0xF0, 0xB5, 0x85, 0xB0, 0x02, 0x1C, 0x0F, 0x1C", text)
        self.assertIn("=0x080300B1", (RUNTIME / "gta_package_legacy.S").read_text())
        self.assertEqual(r.PACKAGE_HOOK, (0x300A8, 'gta_hook_package', bytes.fromhex('f0b585b0021c0f1c')))


if __name__ == "__main__":
    unittest.main()
