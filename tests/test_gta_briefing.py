"""Host verification of the briefing line-selection primitive
(gta_briefing.c) with test-only renderer bindings. The pack comes from the
Python owner gta_runtime.make_pack, never from a hand-built raw layout.

Font fixture: every Hangul glyph advances 8 px in the small font and 14 px in
the large font (the shipped Galmuri11 Bold advance); every ASCII byte has
width-table entry 4, i.e. a legacy advance of 6 px. The briefing screen
selects the large font before it asks the producer, so the harness measures
with small_font = 0 unless a check says otherwise."""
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
W7 = "가" * 7                       # 98 px large (14 bytes); two of them + space = 202 px
MESSAGES = {
    "blank": "",
    "spaces": "   ",
    "lfs": "\n\n",
    "mixed_blank": " \n \n ",
    "one": "가",                                    # 14 px large / 8 px small
    "trail": "가 ",                                 # trailing space stays in the last span
    "hard": "가\n나\n\n다",                          # 3 lines, the empty span counts for nothing
    "lead": "\n  \n가",                             # leading skip, then 1 line
    "soft": " ".join([W7] * 4),                     # 2 soft-wrapped lines of 202 px
    "mixed": " " + " ".join([W7] * 3) + "\n " + W7 + "\n\n" + "나 다  ",
    "fit16": "가" * 16,                             # exactly 224 px in the large font
    "long17": "가" * 17,                            # 238 px indivisible word
    "long_late": "가 " + "가" * 17,                 # line 0 is fine, the fault is later
    "ascii": "AB 가",                               # 6 + 6 + 6 + 14 = 32 px
    "ctrl": "가@9나",                               # control is zero width, never split
    "cr": "가\r나",
    "spacefill": "가" * 15 + " " + "가" * 15,        # 210 + 6 + 14 > 224: break at the space
}


def glyph(cp, size, advance):
    mask = bytes([0x80]) + bytes(7) if size == 64 else bytes([0, 0, 0, 0x40]) + bytes(28)
    cell = r.expand_small_mask(mask) if size == 64 else r.expand_large_mask(mask)
    return NS(codepoint=cp, cell=cell, advance=advance)


def make_fixture():
    cps = sorted({ord(ch) for text in MESSAGES.values() for ch in text if 0xAC00 <= ord(ch) <= 0xD7A3})
    small = [glyph(cp, 64, 8) for cp in cps]
    large = [glyph(cp, 256, 14) for cp in cps]
    return r.make_pack(small, large, MESSAGES)


HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "gta_briefing.h"
#include "fixture.h"

static uint8_t pack[65536], widths[224];
static uint32_t pack_len, fault_code, fault_calls;
static int checks, failures;
static struct gta_font_globals globals;
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #x); } } while (0)

/* ---- renderer bindings (same shape as test_gta_dialogue.py) ----------- */
const uint8_t *gta_bind_pack(uint32_t *n) { *n=pack_len; return pack; }
void gta_bind_font_globals(struct gta_font_globals *out) { *out=globals; }
uint32_t gta_bind_toupper(uint32_t b) { return (b>='a'&&b<='z') ? b-32 : b; }
void gta_bind_blit_cell8(uint32_t dst,int32_t xin,const uint8_t *cell,int32_t col) { (void)dst;(void)xin;(void)cell;(void)col; CHECK(0); }
void gta_bind_legacy_draw_glyph(uint32_t b,int32_t x,int32_t y) { (void)b;(void)x;(void)y; CHECK(0); }
int32_t gta_bind_legacy_draw_left(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)y; CHECK(0); return x; }
void gta_bind_legacy_draw_center(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
void gta_bind_legacy_draw_right(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
int32_t gta_bind_fault(uint32_t code) { fault_calls++; if (!fault_code) fault_code=code; return -(int32_t)code; }

static void reset(void){
    fault_code=0; fault_calls=0;
    memset(widths,4,sizeof widths);
    globals.cell_base=0; globals.tiles_per_row=30; globals.dest_base=0; globals.width_table=widths;
    globals.colour_offset=0; globals.small_font=0;          /* briefing: large font */
}

/* byte length of a NUL-terminated pack string */
static uint32_t slen(uint32_t off){ uint32_t n=0; while (pack[off+n]) n++; return n; }

/* Select every line of src[0..len) and assert: the count agrees with the
 * per-index selections, the selected spans are in increasing byte order,
 * disjoint, each <= 224 px, whole tokens, and every byte the spans skip is
 * a space or LF. Also asserts the out-of-range and negative requests give
 * the same count with nothing selected, and that src is never written. */
static int32_t walk(const struct gta_pack_view *v, const uint8_t *src, uint32_t len){
    struct gta_briefing_line ln; uint8_t before[512]; int32_t total, i, rc; uint32_t prev_end=0, k;
    memcpy(before,src,len);
    total=gta_briefing_select(v,src,len,-1,&ln);
    CHECK(total>=0 && ln.selected==0 && ln.offset==0 && ln.length==0 && ln.width==0);
    for (i=0;i<total;i++){
        rc=gta_briefing_select(v,src,len,i,&ln);
        CHECK(rc==total && ln.selected==1 && ln.length>0 && ln.width<=224);
        CHECK(ln.offset>=prev_end && ln.offset+ln.length<=len);
        for (k=prev_end;k<ln.offset;k++) CHECK(src[k]==0x20 || src[k]==0x0A);
        CHECK(gta_span_width(src+ln.offset,ln.length,GTA_MODE_KOREAN_PAIR)==(int32_t)ln.width);
        prev_end=ln.offset+ln.length;
    }
    for (k=prev_end;k<len;k++) CHECK(src[k]==0x20 || src[k]==0x0A);
    rc=gta_briefing_select(v,src,len,total,&ln); CHECK(rc==total && ln.selected==0 && ln.length==0);
    rc=gta_briefing_select(v,src,len,total+7,&ln); CHECK(rc==total && ln.selected==0);
    rc=gta_briefing_select(v,src,len,-2,&ln); CHECK(rc==total && ln.selected==0);
    rc=gta_briefing_select(v,src,len,INT32_MIN,&ln); CHECK(rc==total && ln.selected==0);
    rc=gta_briefing_select(v,src,len,INT32_MAX,&ln); CHECK(rc==total && ln.selected==0);
    CHECK(memcmp(before,src,len)==0);
    CHECK(fault_code==0);
    return total;
}

static void expect_line(const struct gta_pack_view *v, const uint8_t *src, uint32_t len, int32_t idx,
                        uint32_t off, uint32_t n, uint32_t width){
    struct gta_briefing_line ln; int32_t rc=gta_briefing_select(v,src,len,idx,&ln);
    CHECK(rc>idx && ln.selected==1);
    CHECK(ln.offset==off && ln.length==n && ln.width==width);
}

static void test_blank(const struct gta_pack_view *v){
    reset();
    CHECK(walk(v,pack+OFF_blank,0)==0);
    CHECK(walk(v,pack+OFF_spaces,slen(OFF_spaces))==0);
    CHECK(walk(v,pack+OFF_lfs,slen(OFF_lfs))==0);
    CHECK(walk(v,pack+OFF_mixed_blank,slen(OFF_mixed_blank))==0);
}

static void test_lines(const struct gta_pack_view *v){
    const uint8_t *s; uint32_t n;
    reset();
    /* single syllable, large font 14 px */
    s=pack+OFF_one; n=slen(OFF_one); CHECK(n==2 && walk(v,s,n)==1); expect_line(v,s,n,0,0,2,14);
    /* trailing space: part of the last span and its width (native semantics) */
    s=pack+OFF_trail; n=slen(OFF_trail); CHECK(n==3 && walk(v,s,n)==1); expect_line(v,s,n,0,0,3,20);
    /* hard breaks: "가\n나\n\n다" -> 3 lines, the double LF adds nothing */
    s=pack+OFF_hard; n=slen(OFF_hard); CHECK(n==9 && walk(v,s,n)==3);
    expect_line(v,s,n,0,0,2,14); expect_line(v,s,n,1,3,2,14); expect_line(v,s,n,2,7,2,14);
    /* leading LF / spaces skipped while the line is empty */
    s=pack+OFF_lead; n=slen(OFF_lead); CHECK(n==6 && walk(v,s,n)==1); expect_line(v,s,n,0,4,2,14);
    /* soft wrap: W7 W7 | W7 W7, break space dropped */
    s=pack+OFF_soft; n=slen(OFF_soft); CHECK(n==59 && walk(v,s,n)==2);
    expect_line(v,s,n,0,0,29,202); expect_line(v,s,n,1,30,29,202);
    CHECK(memcmp(s,s+30,29)==0);                         /* byte offset reconstruction */
    /* soft + hard mixed: " W7 W7 W7\n W7\n\n나 다  " -> W7 W7 | W7 | W7 | "나 다  " */
    s=pack+OFF_mixed; n=slen(OFF_mixed); CHECK(walk(v,s,n)==4);
    expect_line(v,s,n,0,1,29,202);
    expect_line(v,s,n,1,31,14,98);
    expect_line(v,s,n,2,47,14,98);
    expect_line(v,s,n,3,63,7,14+6+14+6+6);
    CHECK(s[62]==0x0A && s[61]==0x0A && s[70]==0);
    /* exactly 224 px fits on one line */
    s=pack+OFF_fit16; n=slen(OFF_fit16); CHECK(n==32 && walk(v,s,n)==1); expect_line(v,s,n,0,0,32,224);
    /* 210 + 6 + 14 > 224: break at the single space */
    s=pack+OFF_spacefill; n=slen(OFF_spacefill); CHECK(walk(v,s,n)==2);
    expect_line(v,s,n,0,0,30,210); expect_line(v,s,n,1,31,30,210);
    /* ASCII widths from the legacy table (4 + 2 = 6 px) beside Hangul 14 px */
    s=pack+OFF_ascii; n=slen(OFF_ascii); CHECK(n==5 && walk(v,s,n)==1); expect_line(v,s,n,0,0,5,32);
    /* control token: zero width, kept inside the line */
    s=pack+OFF_ctrl; n=slen(OFF_ctrl); CHECK(n==6 && walk(v,s,n)==1); expect_line(v,s,n,0,0,6,28);
    /* explicit len shorter than the string: the bound wins, no NUL needed */
    s=pack+OFF_hard; CHECK(walk(v,s,2)==1); expect_line(v,s,2,0,0,2,14);
    CHECK(walk(v,s,3)==1);                               /* "가\n" */
    CHECK(fault_code==0);
}

static void test_font_size(const struct gta_pack_view *v){
    const uint8_t *s; uint32_t n; struct gta_briefing_line ln;
    /* the same bytes measure differently per current font: 17 syllables are
     * an oversize word in the large font (238 px) but fit small (136 px) */
    reset(); s=pack+OFF_long17; n=slen(OFF_long17); CHECK(n==34);
    CHECK(gta_briefing_select(v,s,n,0,&ln)==-GTA_FAULT_DLG_UNBREAKABLE && fault_code==GTA_FAULT_DLG_UNBREAKABLE);
    CHECK(ln.selected==0 && ln.length==0);
    reset(); globals.small_font=1; CHECK(walk(v,s,n)==1); expect_line(v,s,n,0,0,34,136);
    s=pack+OFF_one; expect_line(v,s,2,0,0,2,8);
    s=pack+OFF_ascii; expect_line(v,s,5,0,0,5,6+6+6+8);
    /* 4 W7 words fit one small line: 4*56 + 3*6 = 242 > 224 -> still 2 lines, but 3 W7 = 180 fit */
    s=pack+OFF_soft; n=slen(OFF_soft); CHECK(walk(v,s,n)==2); expect_line(v,s,n,0,0,44,180); expect_line(v,s,n,1,45,14,56);
    reset();
}

static void test_faults(const struct gta_pack_view *v){
    struct gta_briefing_line ln; uint8_t buf[128]; const uint8_t *s; uint32_t n; int32_t rc;
    /* arguments */
    reset(); CHECK(gta_briefing_select(0,pack+OFF_one,2,0,&ln)==-GTA_FAULT_ARG && fault_code==GTA_FAULT_ARG);
    reset(); CHECK(gta_briefing_select(v,0,2,0,&ln)==-GTA_FAULT_ARG && fault_code==GTA_FAULT_ARG);
    reset(); CHECK(gta_briefing_select(v,pack+OFF_one,2,0,0)==-GTA_FAULT_ARG && fault_code==GTA_FAULT_ARG);
    /* CR is refused, never treated as a line break */
    reset(); s=pack+OFF_cr; n=slen(OFF_cr); CHECK(n==5);
    CHECK(gta_briefing_select(v,s,n,-1,&ln)==-GTA_FAULT_BRF_CR && fault_code==GTA_FAULT_BRF_CR && fault_calls==1);
    reset(); CHECK(gta_briefing_select(v,s,n,0,&ln)==-GTA_FAULT_BRF_CR && ln.selected==0);
    /* oversize indivisible word, first and late */
    reset(); s=pack+OFF_long17; n=slen(OFF_long17);
    CHECK(gta_briefing_select(v,s,n,-1,&ln)==-GTA_FAULT_DLG_UNBREAKABLE && fault_code==GTA_FAULT_DLG_UNBREAKABLE);
    reset(); s=pack+OFF_long_late; n=slen(OFF_long_late); CHECK(n==3+34);
    CHECK(gta_briefing_select(v,s,n,0,&ln)==-GTA_FAULT_DLG_UNBREAKABLE && fault_code==GTA_FAULT_DLG_UNBREAKABLE);
    CHECK(ln.selected==1 && ln.offset==0 && ln.length==2 && ln.width==14); /* line 0 was found before the late fault */
    /* NUL inside the explicit len (line 1 of "hard") faults even for line 0 */
    reset(); s=pack+OFF_hard; n=slen(OFF_hard);
    CHECK(gta_briefing_select(v,s,n+1,0,&ln)==-GTA_FAULT_BRF_MALFORMED && fault_code==GTA_FAULT_BRF_MALFORMED && ln.selected==0);
    /* malformed pair late in the text: bad trail, bad lead, truncated pair */
    memcpy(buf,pack+OFF_hard,n);
    reset(); buf[8]=0x41; CHECK(gta_briefing_select(v,buf,n,0,&ln)==-GTA_FAULT_DECODE && fault_code==GTA_FAULT_DECODE && ln.selected==0);
    memcpy(buf,pack+OFF_hard,n);
    reset(); buf[7]=0xF0; CHECK(gta_briefing_select(v,buf,n,0,&ln)==-GTA_FAULT_DECODE && fault_code==GTA_FAULT_DECODE);
    reset(); CHECK(gta_briefing_select(v,pack+OFF_hard,n-1,0,&ln)==-GTA_FAULT_DECODE && fault_code==GTA_FAULT_DECODE); /* bound splits the last pair */
    /* glyph the pack lacks, late in the text, requested early line */
    memcpy(buf,pack+OFF_hard,n);
    reset(); CHECK(gta_encode_hangul(0xD7A3u,buf+7)==2);
    CHECK(gta_briefing_select(v,buf,n,0,&ln)==-GTA_FAULT_GLYPH_MISSING && fault_code==GTA_FAULT_GLYPH_MISSING);
    CHECK(ln.selected==1 && ln.offset==0 && ln.length==2);
    /* structural defects are reported before width defects */
    memcpy(buf,pack+OFF_long_late,3+34);
    reset(); buf[37]=0x0D; CHECK(gta_briefing_select(v,buf,38,-1,&ln)==-GTA_FAULT_BRF_CR && fault_code==GTA_FAULT_BRF_CR && fault_calls==1);
    reset(); rc=gta_briefing_select(v,pack+OFF_one,2,0,&ln); CHECK(rc==1 && fault_calls==0);
}

int main(int argc, char **argv){
    FILE *f; struct gta_pack_view v;
    if (argc<2) return 2;
    f=fopen(argv[1],"rb"); if(!f) return 2;
    pack_len=(uint32_t)fread(pack,1,sizeof pack,f); fclose(f);
    reset(); CHECK(gta_pack_open(pack,pack_len,&v)==0);
    test_blank(&v); test_lines(&v); test_font_size(&v); test_faults(&v);
    printf("%d briefing checks, %d failures\n",checks,failures);
    return failures ? 1 : 0;
}
'''


class NativeBriefingTests(unittest.TestCase):
    def test_native_briefing_contract(self):
        cc = shutil.which("cc")
        if not cc:
            self.skipTest("host C compiler unavailable")
        data, offsets = make_fixture()
        with tempfile.TemporaryDirectory(prefix="gta-briefing-") as tmp:
            root = Path(tmp)
            (root / "pack.bin").write_bytes(data)
            (root / "fixture.h").write_text("".join("#define OFF_%s %du\n" % kv for kv in sorted(offsets.items())))
            source = root / "harness.c"
            source.write_text(HARNESS)
            binary = root / "briefing-test"
            command = [cc, "-std=c99", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                       "-fsanitize=undefined", "-fno-sanitize-recover=all",
                       "-I", str(RUNTIME), "-I", str(root),
                       str(RUNTIME / "gta_codec.c"), str(RUNTIME / "gta_renderer.c"),
                       str(RUNTIME / "gta_briefing.c"), str(source), "-o", str(binary)]
            built = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(binary), str(root / "pack.bin")], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            print(ran.stdout.strip())

    def test_briefing_object_has_no_data_or_bss(self):
        cc, nm = shutil.which("cc"), shutil.which("nm")
        if not cc or not nm:
            self.skipTest("host C toolchain unavailable")
        with tempfile.TemporaryDirectory(prefix="gta-briefing-nm-") as tmp:
            obj = Path(tmp) / "gta_briefing.o"
            built = subprocess.run([cc, "-std=c99", "-O2", "-ffreestanding", "-fno-builtin", "-Wall", "-Wextra",
                                    "-Werror", "-I", str(RUNTIME), "-c", str(RUNTIME / "gta_briefing.c"),
                                    "-o", str(obj)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            syms = subprocess.run([nm, str(obj)], capture_output=True, text=True, check=True).stdout
            defined = [line.split() for line in syms.splitlines() if len(line.split()) == 3]
            kinds = {name: kind for _, kind, name in defined}
            self.assertEqual({k for k, t in kinds.items() if t == "T"}, {"gta_briefing_select"}, syms)
            # only text symbols: no .data / .bss / common storage of any kind
            self.assertEqual(set(kinds.values()), {"T", "t"}, syms)


if __name__ == "__main__":
    unittest.main()
