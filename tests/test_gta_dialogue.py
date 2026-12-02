"""Host verification of the real dialogue bridge (gta_dialogue.c) with
test-only game bindings. The pack comes from the Python owner
gta_runtime.make_pack, never from a hand-built raw layout."""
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
W = "가" * 10                      # one 80 px word (8 px small advance)
MESSAGES = {
    "short": "가 나",                              # 1 row -> y0 = 8
    "long": " ".join([W] * 7),                     # WW / WW / WW / W -> balanced 2 + 2
    "late_unbreakable": " ".join([W] * 6 + ["가" * 29]),  # 3 rows, then a 232 px word
    "unbreakable": "가" * 29,                      # 232 px first word
    "fits": "가" * 28,                             # exactly 224 px
    "num": "가 %0 나",
    "sym": "%A 가",
    "symko": "%B 가",
    "badpct": "가 %z",
    "overflow": "%0" * 27,                         # 270 digits + NUL > 270
    "maxfit": "%0" * 26 + "%C",                    # 260 digits, %C -> id 0 -> empty
    "ctrl": "가@9나 다",
    "lf": "가\n나",
    "kovalue": "무기",
}
# n wrapped lines of exactly "WW" (168 px; a third W would overflow 224):
# line k spans bytes [42k, 42k + 41), every break is a single space.
for _n in (1, 2, 3, 4, 5, 6, 7, 10):
    MESSAGES["lines%d" % _n] = " ".join([W] * (2 * _n))


def glyph(cp, size, advance):
    mask = bytes([0x80]) + bytes(7) if size == 64 else bytes([0, 0, 0, 0x40]) + bytes(28)
    cell = r.expand_small_mask(mask) if size == 64 else r.expand_large_mask(mask)
    return NS(codepoint=cp, cell=cell, advance=advance)


def make_fixture():
    cps = sorted({ord(ch) for text in MESSAGES.values() for ch in text if 0xAC00 <= ord(ch) <= 0xD7A3})
    small = [glyph(cp, 64, 8) for cp in cps]
    large = [glyph(cp, 256, 12) for cp in cps]
    return r.make_pack(small, large, MESSAGES)


HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "gta_dialogue.h"
#include "fixture.h"

static uint8_t pack[65536], widths[224];
static uint32_t pack_len, fault_code;
static int checks, failures;
static struct gta_font_globals globals;
#define CHECK(x) do { checks++; if (!(x)) { failures++; printf("FAIL line %d: %s\n", __LINE__, #x); } } while (0)

/* ---- renderer bindings (same shape as test_gta_renderer.py) ----------- */
static int blits, legacy_glyphs; static uint32_t blit_rows[8]; static int blit_row_count;
const uint8_t *gta_bind_pack(uint32_t *n) { *n=pack_len; return pack; }
void gta_bind_font_globals(struct gta_font_globals *out) { *out=globals; }
uint32_t gta_bind_toupper(uint32_t b) { return (b>='a'&&b<='z') ? b-32 : b; }
void gta_bind_blit_cell8(uint32_t dst,int32_t xin,const uint8_t *cell,int32_t col) {
    uint32_t row=(dst/64)/30; (void)xin; (void)cell; (void)col; blits++;
    if (blit_row_count==0 || blit_rows[blit_row_count-1]!=row) { if (blit_row_count<8) blit_rows[blit_row_count]=row; blit_row_count++; }
}
void gta_bind_legacy_draw_glyph(uint32_t b,int32_t x,int32_t y) { (void)b;(void)x;(void)y; legacy_glyphs++; }
int32_t gta_bind_legacy_draw_left(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)y; CHECK(0); return x; }
void gta_bind_legacy_draw_center(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
void gta_bind_legacy_draw_right(const uint8_t *s,int32_t x,int32_t y) { (void)s;(void)x;(void)y; CHECK(0); }
int32_t gta_bind_fault(uint32_t code) { if (!fault_code) fault_code=code; return -(int32_t)code; }

/* ---- dialogue bindings: synthetic directory + scripted game ----------- */
/* rom words: < 0x10000 -> pack offset; 0x10000+n -> pairs[n]; 0x20000+n -> legacy[n] */
#define NMSG 16
static uint8_t dir[NMSG*12], pairs[NMSG*8];
static const uint8_t legacy_en[]="HELLO", legacy_uzi[]="UZI", legacy_high[]={'M','I','S','I',0xD3,'N',0};
static const uint8_t *const legacy[]={legacy_en,legacy_uzi,legacy_high};
static uint32_t lang=0, skip, ready, keys_value, polls, key_delay, key_plan[4], page_no;
static uint32_t number_value, sym_id_A, sym_id_B, menu_word_A, menu_word_B;
static int32_t legacy_calls; static uint32_t legacy_id, legacy_flag;
static char log_[512]; static void logev(const char *s){ if (strlen(log_)+strlen(s)+2<sizeof log_){ strcat(log_,s); strcat(log_,";"); } }
static void put32(uint8_t *p, uint32_t v){ p[0]=v; p[1]=v>>8; p[2]=v>>16; p[3]=v>>24; }
static void set_msg(uint32_t id, uint32_t lang_id, uint32_t word){
    put32(dir+id*12,0); put32(dir+id*12+4,1); put32(dir+id*12+8,0x10000+id);
    put32(pairs+id*8,lang_id); put32(pairs+id*8+4,word);
}
const uint8_t *gta_bind_dlg_directory(uint32_t *count){ *count=NMSG; return dir; }
const uint8_t *gta_bind_dlg_resolve(uint32_t w){
    if (w==0) return 0;
    if (w<0x10000) return pack+w;
    if (w<0x20000) return pairs+(w-0x10000)*8;
    return legacy[w-0x20000];
}
uint32_t gta_bind_dlg_language(void){ return lang; }
uint32_t gta_bind_dlg_skip_get(void){ logev("skip?"); return skip; }
void gta_bind_dlg_skip_set(void){ logev("skip=1"); skip=1; }
uint32_t gta_bind_dlg_ready(void){ logev("ready?"); return ready; }
void gta_bind_dlg_begin_bg(void){ logev("bg"); }
void gta_bind_dlg_begin_a(uint32_t f){ logev(f==7?"beginA7":"beginA?"); }
void gta_bind_dlg_begin_b(uint32_t f){ logev(f==7?"beginB7":"beginB?"); }
void gta_bind_dlg_clear_row(int32_t x,int32_t y,int32_t w){ char b[16]; snprintf(b,sizeof b,"clr%d,%d,%d",(int)x,(int)y,(int)w); logev(b); }
static uint32_t ticks; static int ticks_before_poll=-1;
void gta_bind_dlg_tick_a(void){ ticks++; }
void gta_bind_dlg_tick_b(void){ ticks++; }
void gta_bind_dlg_tick_c(void){ ticks++; }
static int acked;
uint32_t gta_bind_dlg_keys(void){
    if (ticks_before_poll<0) ticks_before_poll=(int)ticks;
    if (acked) { acked=0; page_no++; polls=0; return keys_value; } /* post-ack B re-read sees the same press */
    polls++;
    keys_value = (polls>key_delay) ? key_plan[page_no] : 0;
    return keys_value;
}
void gta_bind_dlg_ack(uint32_t id){ logev(id==0x105?"ack105":"ack?"); acked=1; }
void gta_bind_dlg_end_a(void){ logev("endA"); }
void gta_bind_dlg_end_b(void){ logev("endB"); }
uint32_t gta_bind_dlg_number(uint32_t index){ CHECK(index==0); return number_value; }
void gta_bind_dlg_format_uint(uint32_t v, uint8_t *tmp){ /* 0x08067100 semantics: unsigned decimal, NUL */
    char b[12]; int n=snprintf(b,sizeof b,"%u",(unsigned)v); memcpy(tmp,b,(size_t)n+1); }
uint32_t gta_bind_dlg_symbol(uint32_t letter){ return letter=='A'?sym_id_A : letter=='B'?sym_id_B : 0; }
const uint8_t *gta_bind_dlg_menu_text(uint32_t id){ return gta_bind_dlg_resolve(id==sym_id_A?menu_word_A:menu_word_B); }
int32_t gta_bind_dlg_legacy_message(uint32_t id, uint32_t flag){ legacy_calls++; legacy_id=id; legacy_flag=flag; return 1; }

static void reset(void){
    fault_code=0; blits=legacy_glyphs=0; blit_row_count=0; memset(blit_rows,0,sizeof blit_rows);
    skip=0; ready=1; polls=0; acked=0; key_delay=0; page_no=0; ticks=0; ticks_before_poll=-1; log_[0]=0;
    key_plan[0]=key_plan[1]=key_plan[2]=key_plan[3]=GTA_DLG_KEY_A;
    legacy_calls=0; number_value=0xFFFFFFFFu; sym_id_A=17; sym_id_B=18; menu_word_A=0x20001; menu_word_B=OFF_kovalue;
    memset(widths,4,sizeof widths);
    globals.cell_base=0; globals.tiles_per_row=30; globals.dest_base=0; globals.width_table=widths;
    globals.colour_offset=0; globals.small_font=1;
    memset(dir,0,sizeof dir); memset(pairs,0,sizeof pairs);
    set_msg(0,0,0x20000);            /* english only, outside the pack */
    set_msg(1,0,OFF_short); set_msg(2,0,OFF_long); set_msg(3,0,OFF_unbreakable); set_msg(4,0,OFF_fits);
    set_msg(5,0,OFF_num); set_msg(6,0,OFF_sym); set_msg(7,0,OFF_symko); set_msg(8,0,OFF_badpct);
    set_msg(9,0,OFF_overflow); set_msg(10,0,OFF_maxfit); set_msg(11,0,OFF_ctrl); set_msg(12,0,OFF_lf);
    set_msg(13,3,OFF_short);          /* KO only under language 3 */
}

/* Page a message of `lines` WW-lines and assert the page row counts equal
 * `plan` (plan_n pages), each row covers line k exactly ([42k, 42k+41)),
 * the pages together cover every line once, and the source bytes never
 * change. */
static void check_balanced(const struct gta_pack_view *v, uint32_t off_msg, uint32_t lines,
                           const uint32_t *plan, uint32_t plan_n){
    struct gta_dialogue_page p; uint8_t before[512]; uint32_t off=0, line=0, page, i; int32_t n, rc;
    n=gta_dialogue_check_text(pack+off_msg,512); CHECK(n==(int32_t)(lines*42-1));
    memcpy(before,pack+off_msg,(size_t)n);
    for (page=0; page<plan_n; page++){
        rc=gta_dialogue_paginate(v,pack+off_msg,(uint32_t)n,off,&p);
        CHECK(rc==(int32_t)plan[page] && p.rows==plan[page]);
        CHECK(p.y0==(plan[page]==1 ? 8 : 0));
        for (i=0;i<p.rows;i++){ CHECK(p.line_off[i]==42*line && p.line_len[i]==41); line++; }
        for (i=p.rows;i<GTA_DLG_ROWS;i++) CHECK(p.line_off[i]==0 && p.line_len[i]==0);
        CHECK(p.next_off > off);
        CHECK(p.next_off==(line==lines ? (uint32_t)n : 42*line));
        off=p.next_off;
    }
    CHECK(line==lines && off==(uint32_t)n);
    CHECK(gta_dialogue_paginate(v,pack+off_msg,(uint32_t)n,off,&p)==0 && p.rows==0 && p.next_off==off);
    CHECK(memcmp(before,pack+off_msg,(size_t)n)==0);
}

static void test_balanced_pages(const struct gta_pack_view *v){
    static const uint32_t p1[]={1}, p2[]={2}, p3[]={3}, p4[]={2,2}, p5[]={3,2}, p6[]={3,3}, p7[]={3,2,2}, p10[]={3,3,2,2};
    struct gta_dialogue_page p; uint8_t buf[512]; int32_t n;
    reset();
    check_balanced(v,OFF_lines1,1,p1,1);
    check_balanced(v,OFF_lines2,2,p2,1);
    check_balanced(v,OFF_lines3,3,p3,1);
    check_balanced(v,OFF_lines4,4,p4,2);
    check_balanced(v,OFF_lines5,5,p5,2);
    check_balanced(v,OFF_lines6,6,p6,2);
    check_balanced(v,OFF_lines7,7,p7,3);
    check_balanced(v,OFF_lines10,10,p10,4);
    CHECK(fault_code==0);
    /* lookahead faults propagate with the row fault mapping, never ignored */
    n=gta_dialogue_check_text(pack+OFF_lines4,512); CHECK(n==4*42-1);
    reset(); memcpy(buf,pack+OFF_lines4,(size_t)n); CHECK(gta_encode_hangul(0xD7A3u,buf+126)==2); /* line 4 starts with a glyph the pack lacks */
    CHECK(gta_dialogue_paginate(v,buf,(uint32_t)n,0,&p)==-GTA_FAULT_GLYPH_MISSING && fault_code==GTA_FAULT_GLYPH_MISSING);
    reset(); memcpy(buf,pack+OFF_lines4,(size_t)n); buf[126]=0;                       /* NUL inside the declared length, in the lookahead line */
    CHECK(gta_dialogue_paginate(v,buf,(uint32_t)n,0,&p)==-GTA_FAULT_DLG_MALFORMED && fault_code==GTA_FAULT_DLG_MALFORMED);
    reset(); n=gta_dialogue_check_text(pack+OFF_late_unbreakable,512); CHECK(n==3*42+58);
    CHECK(gta_dialogue_paginate(v,pack+OFF_late_unbreakable,(uint32_t)n,0,&p)==-GTA_FAULT_DLG_UNBREAKABLE && fault_code==GTA_FAULT_DLG_UNBREAKABLE);
    /* the lookahead is bounded by len: declare only the first 3 lines and the page fills 3 rows with no scan beyond */
    reset(); n=gta_dialogue_check_text(pack+OFF_lines4,512);
    CHECK(gta_dialogue_paginate(v,pack+OFF_lines4,3*42-1,0,&p)==3 && p.next_off==3*42-1 && fault_code==0);
    CHECK(gta_dialogue_paginate(v,pack+OFF_late_unbreakable,3*42-1,0,&p)==3 && p.next_off==3*42-1 && fault_code==0);
    reset(); n=gta_dialogue_check_text(pack+OFF_lines3,512); CHECK(gta_dialogue_paginate(v,pack+OFF_lines3,(uint32_t)n,(uint32_t)n+1,&p)==-GTA_FAULT_ARG);
}

static void test_algorithms(void){
    struct gta_pack_view v; struct gta_dialogue_page p; uint8_t buf[GTA_DLG_BUF_BYTES]; int32_t n;
    reset(); CHECK(gta_pack_open(pack,pack_len,&v)==0);
    n=gta_dialogue_check_text(pack+OFF_short,gta_pack_remaining(&v,pack+OFF_short)); CHECK(n==5);
    CHECK(gta_dialogue_has_percent(pack+OFF_short,64)==0);
    CHECK(gta_dialogue_has_percent(pack+OFF_num,64)==1);
    reset(); CHECK(gta_dialogue_check_text(pack+OFF_lf,64)==-GTA_FAULT_DLG_LINEBREAK && fault_code==GTA_FAULT_DLG_LINEBREAK);
    reset(); CHECK(gta_dialogue_check_text(pack+OFF_short,3)==-GTA_FAULT_DLG_MALFORMED);
    /* pagination: short -> 1 row at y 8; long (WW WW WW W) -> 2 + 2, never 3 + 1 */
    reset(); n=gta_dialogue_check_text(pack+OFF_short,64);
    CHECK(gta_dialogue_paginate(&v,pack+OFF_short,(uint32_t)n,0,&p)==1 && p.y0==8 && p.line_len[0]==5 && p.next_off==5);
    n=gta_dialogue_check_text(pack+OFF_long,512); CHECK(n==7*20+6);
    CHECK(gta_dialogue_paginate(&v,pack+OFF_long,(uint32_t)n,0,&p)==2 && p.y0==0);
    CHECK(p.line_len[0]==41 && p.line_off[1]==42 && p.line_len[1]==41 && p.line_off[2]==0 && p.line_len[2]==0 && p.next_off==84);
    CHECK(gta_dialogue_paginate(&v,pack+OFF_long,(uint32_t)n,p.next_off,&p)==2 && p.y0==0);
    CHECK(p.line_off[0]==84 && p.line_len[0]==41 && p.line_off[1]==126 && p.line_len[1]==20 && p.next_off==(uint32_t)n);
    CHECK(gta_dialogue_paginate(&v,pack+OFF_long,(uint32_t)n,(uint32_t)n,&p)==0 && p.rows==0);
    test_balanced_pages(&v);
    n=gta_dialogue_check_text(pack+OFF_fits,64); CHECK(gta_dialogue_paginate(&v,pack+OFF_fits,(uint32_t)n,0,&p)==1 && p.line_len[0]==56);
    reset(); n=gta_dialogue_check_text(pack+OFF_unbreakable,64);
    CHECK(gta_dialogue_paginate(&v,pack+OFF_unbreakable,(uint32_t)n,0,&p)==-GTA_FAULT_DLG_UNBREAKABLE && fault_code==GTA_FAULT_DLG_UNBREAKABLE);
    /* control token stays whole inside its line */
    reset(); n=gta_dialogue_check_text(pack+OFF_ctrl,64); CHECK(n==9);
    CHECK(gta_dialogue_paginate(&v,pack+OFF_ctrl,(uint32_t)n,0,&p)==1 && p.line_len[0]==9);
    CHECK(gta_span_width(pack+OFF_ctrl,9,GTA_MODE_KOREAN_PAIR)==8+8+6+8);
    /* substitution */
    reset(); n=gta_dialogue_substitute(&v,pack+OFF_num,64,buf,GTA_DLG_BUF_BYTES);
    CHECK(n==2+1+10+1+2 && memcmp(buf+3,"4294967295",10)==0 && buf[n]==0 && buf[0]==pack[OFF_num]);
    reset(); number_value=0; n=gta_dialogue_substitute(&v,pack+OFF_num,64,buf,GTA_DLG_BUF_BYTES); CHECK(n==2+1+1+1+2 && buf[3]=='0' && buf[n]==0);
    reset(); n=gta_dialogue_substitute(&v,pack+OFF_sym,64,buf,GTA_DLG_BUF_BYTES); CHECK(n==6 && memcmp(buf,"UZI ",4)==0);
    reset(); sym_id_A=0; n=gta_dialogue_substitute(&v,pack+OFF_sym,64,buf,GTA_DLG_BUF_BYTES); CHECK(n==3 && buf[0]==' ');
    reset(); n=gta_dialogue_substitute(&v,pack+OFF_symko,64,buf,GTA_DLG_BUF_BYTES); CHECK(n==7 && memcmp(buf,pack+OFF_kovalue,4)==0);
    reset(); menu_word_A=0x20002; CHECK(gta_dialogue_substitute(&v,pack+OFF_sym,64,buf,GTA_DLG_BUF_BYTES)==-GTA_FAULT_DLG_MALFORMED);
    reset(); CHECK(gta_dialogue_substitute(&v,pack+OFF_badpct,64,buf,GTA_DLG_BUF_BYTES)==-GTA_FAULT_DLG_MALFORMED);
    reset(); CHECK(gta_dialogue_substitute(&v,pack+OFF_overflow,64,buf,GTA_DLG_BUF_BYTES)==-GTA_FAULT_DLG_OVERFLOW);
    reset(); n=gta_dialogue_substitute(&v,pack+OFF_maxfit,64,buf,GTA_DLG_BUF_BYTES); CHECK(n==260 && buf[260]==0);
    reset(); CHECK(gta_dialogue_substitute(&v,pack+OFF_num,64,buf,GTA_DLG_BUF_BYTES+1)==-GTA_FAULT_ARG);
}

static void test_hook(void){
    reset(); CHECK(gta_hook_show_message(0,7)==1 && legacy_calls==1 && legacy_id==0 && legacy_flag==7 && log_[0]==0);
    reset(); CHECK(gta_hook_show_message(13,7)==1 && legacy_calls==1);          /* language 0: KO pair absent */
    reset(); lang=3; CHECK(gta_hook_show_message(13,7)==1 && legacy_calls==0 && blits>0); lang=0;
    reset(); CHECK(gta_hook_show_message(0x10000|1,7)==1 && legacy_calls==0);  /* u16 id like the original */
    reset(); skip=1; CHECK(gta_hook_show_message(1,7)==1 && strcmp(log_,"skip?;")==0);
    reset(); ready=0; CHECK(gta_hook_show_message(1,7)==0 && strcmp(log_,"skip?;ready?;")==0);
    /* one page, A */
    reset(); key_delay=3; CHECK(gta_hook_show_message(1,7)==1);
    CHECK(strcmp(log_,"skip?;ready?;bg;beginA7;beginB7;clr0,0,28;clr0,8,28;clr0,16,28;ack105;clr0,0,28;clr0,8,28;clr0,16,28;endA;endB;")==0);
    CHECK(ticks_before_poll==45 && ticks==45+3*3 && blit_row_count==1 && blit_rows[0]==1 && blits==2 && legacy_glyphs==1);
    /* two pages, A then A */
    reset(); CHECK(gta_hook_show_message(2,7)==1);
    CHECK(strstr(log_,"ack105;clr0,0,28;clr0,8,28;clr0,16,28;ack105;clr0,0,28;clr0,8,28;clr0,16,28;endA;endB;")!=0);
    CHECK(blit_row_count==4 && blit_rows[0]==0 && blit_rows[1]==1 && blit_rows[2]==0 && blit_rows[3]==1 && blits==70);
    /* B on first page cancels: skip set, no second page (first page is 2 rows = 40 glyphs) */
    reset(); key_plan[0]=GTA_DLG_KEY_B; CHECK(gta_hook_show_message(2,7)==1 && skip==1);
    CHECK(strstr(log_,"ack105;skip=1;endA;endB;")!=0 && blits==40);
    /* substitution inside the hook */
    reset(); CHECK(gta_hook_show_message(5,7)==1 && legacy_glyphs==12 && blits==2);
    /* faults abort before any page and after lifecycle begin */
    reset(); CHECK(gta_hook_show_message(3,7)==-GTA_FAULT_DLG_UNBREAKABLE && blits==0 && strstr(log_,"bg;")!=0);
    reset(); CHECK(gta_hook_show_message(12,7)==-GTA_FAULT_DLG_LINEBREAK && strstr(log_,"bg;")==0);
    reset(); CHECK(gta_hook_show_message(9,7)==-GTA_FAULT_DLG_OVERFLOW && blits==0);
    reset(); pack[0]=0; CHECK(gta_hook_show_message(0,7)==-GTA_FAULT_PACK_HEADER && legacy_calls==0); pack[0]='G';
}

int main(int argc, char **argv){
    FILE *f; if (argc<2) return 2; f=fopen(argv[1],"rb"); if(!f) return 2;
    pack_len=(uint32_t)fread(pack,1,sizeof pack,f); fclose(f);
    test_algorithms(); test_hook();
    printf("%d dialogue checks, %d failures\n",checks,failures);
    return failures ? 1 : 0;
}
'''


class NativeDialogueTests(unittest.TestCase):
    def test_native_dialogue_contract(self):
        cc = shutil.which("cc")
        if not cc:
            self.skipTest("host C compiler unavailable")
        data, offsets = make_fixture()
        with tempfile.TemporaryDirectory(prefix="gta-dialogue-") as tmp:
            root = Path(tmp)
            (root / "pack.bin").write_bytes(data)
            (root / "fixture.h").write_text("".join("#define OFF_%s %du\n" % kv for kv in sorted(offsets.items())))
            source = root / "harness.c"
            source.write_text(HARNESS)
            binary = root / "dialogue-test"
            command = [cc, "-std=c99", "-O1", "-g", "-Wall", "-Wextra", "-Werror",
                       "-fsanitize=undefined", "-fno-sanitize-recover=all",
                       "-I", str(RUNTIME), "-I", str(root),
                       str(RUNTIME / "gta_codec.c"), str(RUNTIME / "gta_renderer.c"),
                       str(RUNTIME / "gta_dialogue.c"), str(source), "-o", str(binary)]
            built = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            ran = subprocess.run([str(binary), str(root / "pack.bin")], capture_output=True, text=True)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            print(ran.stdout.strip())


if __name__ == "__main__":
    unittest.main()
