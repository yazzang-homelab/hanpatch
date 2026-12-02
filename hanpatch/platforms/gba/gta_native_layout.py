"""Host layout validation for the PAGED native consumers: portrait
dialogue, briefing and the HUD text page (hud21 / hud28).

The single-line `direct` consumers are admitted by `gta_native` with a width
comparison. Portrait and briefing text is paged / wrapped by the real C
planners (`gta_dialogue_paginate`, `gta_briefing_select`), and this module
runs THOSE planners on the host instead of re-deriving their break policy in
Python: `runtime/host/gta_layout_check.c` links the real codec, renderer,
dialogue, briefing and HUD page objects, receives the actual pack plus the
width and toupper tables read off the AUTHENTICATED source ROM, and answers
one `(kind, text_offset)` query per invocation. The executable is built once
per `NativeLayoutSession` in a private temporary directory that is removed
deterministically on exit.

What a result means
    `valid`      the real planner laid the exact packed bytes out without a
                 fault; `page_count` / `line_count` / `cache_count` are its
                 counts. This is a LAYOUT fact for one consumer kind, not
                 admission: the caller must separately prove, with measured
                 evidence, that the slot is actually drawn by that consumer.
                 No full-title flag exists.
    `fault`      the planner faulted (`fault` = code + name).
    `unresolved` the text contains a runtime '%' substitution whose values
                 only the game has; nothing is invented. `domain` says why.

HUD kinds
    `hud21` (21 cells per row, margin 8) and `hud28` (28 cells per row, margin
    1) are the two HUD text widths the disassembly proves: mission-text HUD
    width is 21 when a0 != 0 and 28 otherwise (0x0802E63A..0x0802E64C,
    0x0802DBAA, 0x0802DC1C, 0x0802E0C4..0x0802E0FE). The host drives
    `gta_hud_plan_page` exactly as `gta_hook_hud_text` does (KOREAN_PAIR, the
    leading 0x09/0x0A/0x0D/0x20 bytes skipped, start_off 0, style 0, ctrl_style
    all 0) and reports the page count and the largest cache the pages needed.
    The margin is recorded per kind but not consumed: it only shifts the
    renderer's clear rectangle, never a break.
    One deliberate fidelity limit: the host does not expand '%' values (that
    is the `unresolved` domain).
    The mapper callback is a CONSERVATIVE ASCII stand-in, NOT the original
    table at 0x0802DD2C: printable ASCII 0x21..0x7E becomes the distinct
    glyph id equal to the byte, everything else is an unmapped blank spacing
    cell. It proves the planner's key and 47-slot cache accounting for
    distinct keys; it is not pixel or glyph-id proof for any specific byte.
    One consequence to keep in mind when reading a hud result: the page
    planner never reads the pack, so a valid hud layout does NOT prove the
    pack holds a glyph for every codepoint (portrait and briefing do, because
    their planners resolve glyphs and raise GLYPH_MISSING).
Kinds other than those four (direct, substitution, 'hud', ...) are refused
with `LayoutError`; there is no approximation path.
"""
from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess
import tempfile

from . import gta_metrics as metrics, gta_runtime as runtime, gta_text as text

RUNTIME = Path(__file__).resolve().parent / 'runtime'
HOST_SOURCE = RUNTIME / 'host' / 'gta_layout_check.c'
PLANNER_SOURCES = ('gta_codec.c', 'gta_renderer.c', 'gta_dialogue.c', 'gta_briefing.c',
                   'gta_hud_page.c')
CFLAGS = ('-std=c99', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
          '-fsanitize=undefined', '-fno-sanitize-recover=all')
KIND_PORTRAIT = 'portrait'
KIND_BRIEFING = 'briefing'
KIND_HUD21 = 'hud21'
KIND_HUD25 = 'hud25'
KIND_HUD28 = 'hud28'
KINDS = (KIND_PORTRAIT, KIND_BRIEFING, KIND_HUD21, KIND_HUD25, KIND_HUD28)
#: HUD kinds carry their row width in the kind string; the host re-checks it.
#: 25 is the renderer's alt != 0 width, used by the second HUD text path
#: (0x0802F4D2 and 0x08030E6E call 0x0802E04C with aux=39, alt=1).
HUD_WIDTHS = {KIND_HUD21: 21, KIND_HUD25: 25, KIND_HUD28: 28}
HUD_CACHE_SLOTS = 47
STATUS_VALID = 'valid'
STATUS_FAULT = 'fault'
STATUS_UNRESOLVED = 'unresolved'
DOMAIN_SUBSTITUTION = 'substitution'
#: ROM tables the host binary consumes: bytes 0x20..0x7F of both width tables
#: (indexed by byte - 32) and the whole 256-entry toupper flag table.
WIDTH_TABLE_BYTES = 96
TOUPPER_TABLE_BYTES = 256
TABLES_BYTES = 2 * WIDTH_TABLE_BYTES + TOUPPER_TABLE_BYTES
SCOPE = ('layout only: the real C planner accepted these exact packed bytes for this '
         'consumer kind; consumer routing, admission and runtime QA are separate')
SCOPE_HUD = (SCOPE + '; the HUD mapper used here is a conservative ASCII stand-in (distinct '
             'glyph id per printable byte), not the original table at 0x0802DD2C')

FAULT_NAMES = {
    1: 'PACK_HEADER', 2: 'PACK_SPAN', 3: 'GLYPH_MISSING', 4: 'DECODE', 5: 'ARG',
    6: 'MODE', 7: 'GLYPH_CELL', 8: 'PACK_INDEX',
    16: 'DLG_UNBREAKABLE', 17: 'DLG_OVERFLOW', 18: 'DLG_MALFORMED', 19: 'DLG_LINEBREAK',
    23: 'BRF_CR', 24: 'BRF_MALFORMED',
}
#: The HUD planner returns NEGATIVE codes (gta_hud_page.h). Their magnitudes
#: collide with the positive GTA_FAULT_* namespace above (GTA_HUD_ERR_WIDTH is
#: -20 and GTA_FAULT_HUD_PLAN is 20), so hud faults are named in their own
#: signed namespace and never looked up in FAULT_NAMES.
HUD_FAULT_NAMES = {
    -1: 'CODEC_TRUNCATED', -2: 'CODEC_BAD_LEAD', -3: 'CODEC_BAD_TRAIL',
    -4: 'CODEC_RANGE', -5: 'CODEC_MODE', -6: 'CODEC_OVERFLOW', -7: 'CODEC_UNBREAKABLE',
    -8: 'CODEC_WIDTH', -9: 'CODEC_ARG',
    -20: 'HUD_WIDTH', -21: 'HUD_STYLE', -22: 'HUD_START', -23: 'HUD_UNBREAKABLE',
    -24: 'HUD_WORD_CACHE', -25: 'HUD_MAPPER', -26: 'HUD_BOUNDS',
}


class LayoutError(ValueError):
    pass


@dataclass(frozen=True)
class LayoutResult:
    kind: str
    text_offset: int
    status: str
    scope: str = SCOPE
    byte_length: int = None
    page_count: int = None
    line_count: int = None
    cache_count: int = None
    fault: str = None
    domain: str = None

    @property
    def valid(self):
        return self.status == STATUS_VALID

    def as_dict(self):
        return {'kind': self.kind, 'text_offset': self.text_offset, 'status': self.status,
                'valid': self.valid, 'scope': self.scope, 'byte_length': self.byte_length,
                'page_count': self.page_count, 'line_count': self.line_count,
                'cache_count': self.cache_count, 'fault': self.fault, 'domain': self.domain}


def source_tables(source):
    """The 448 legacy bytes the host binary needs, from an authenticated source."""
    try:
        text.check_source(source)
    except text.GtaTextError as e:
        raise LayoutError('source not authenticated: %s' % e)
    small = source[metrics.SMALL_WIDTHS_OFFSET:metrics.SMALL_WIDTHS_OFFSET + WIDTH_TABLE_BYTES]
    large = source[metrics.LARGE_WIDTHS_OFFSET:metrics.LARGE_WIDTHS_OFFSET + WIDTH_TABLE_BYTES]
    upper = source[metrics.TOUPPER_OFFSET:metrics.TOUPPER_OFFSET + TOUPPER_TABLE_BYTES]
    tables = bytes(small) + bytes(large) + bytes(upper)
    if len(tables) != TABLES_BYTES:
        raise LayoutError('source tables are truncated')
    return tables


def _parse_line(line):
    fields = {}
    for item in line.split():
        key, sep, value = item.partition('=')
        if not sep or key in fields:
            raise LayoutError('malformed host result: %r' % line)
        fields[key] = value
    return fields


def _int_field(fields, key, signed=False):
    value = fields.get(key)
    if value is None:
        raise LayoutError('host result lacks %s: %r' % (key, fields))
    digits = value[1:] if signed and value[:1] == '-' else value
    if not digits.isdigit():
        raise LayoutError('host result lacks %s: %r' % (key, fields))
    return int(value)


class NativeLayoutSession:
    """Context manager: one host build, many `validate(kind, text_offset)` queries."""

    def __init__(self, source_bytes, pack_bytes, compiler=None):
        source, pack = bytes(source_bytes), bytes(pack_bytes)
        self._tables = source_tables(source)
        try:
            view = runtime.read_pack(pack)
        except runtime.RuntimeError as e:
            raise LayoutError('invalid pack: %s' % e)
        self._text_start = view['text_offset']
        self._text_end = view['text_offset'] + view['text_length']
        self._pack = pack
        self._compiler = compiler or shutil.which('cc')
        if not self._compiler:
            raise LayoutError('host C compiler unavailable')
        self._dir = None
        self._binary = None
        self._pack_path = None
        self._tables_path = None

    # ---- lifecycle ------------------------------------------------------
    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    @property
    def build_dir(self):
        return self._dir

    def open(self):
        if self._dir is not None:
            return
        self._dir = Path(tempfile.mkdtemp(prefix='gta-native-layout-'))
        try:
            self._pack_path = self._dir / 'pack.bin'
            self._tables_path = self._dir / 'tables.bin'
            self._pack_path.write_bytes(self._pack)
            self._tables_path.write_bytes(self._tables)
            self._binary = self._dir / 'gta_layout_check'
            command = [self._compiler, *CFLAGS, '-I', str(RUNTIME),
                       *(str(RUNTIME / name) for name in PLANNER_SOURCES),
                       str(HOST_SOURCE), '-o', str(self._binary)]
            built = subprocess.run(command, capture_output=True, text=True)
            if built.returncode:
                raise LayoutError('host layout check failed to build:\n%s%s'
                                  % (built.stdout, built.stderr))
        except BaseException:
            self.close()
            raise

    def close(self):
        if self._dir is not None:
            shutil.rmtree(self._dir, ignore_errors=True)
        self._dir = self._binary = self._pack_path = self._tables_path = None

    # ---- queries --------------------------------------------------------
    def validate(self, kind, text_offset):
        if kind not in KINDS:
            raise LayoutError('kind %r has no host layout planner; only %s are validated here'
                              % (kind, '/'.join(KINDS)))
        if isinstance(text_offset, bool) or not isinstance(text_offset, int):
            raise LayoutError('text_offset must be an int')
        if not self._text_start <= text_offset < self._text_end:
            raise LayoutError('text_offset 0x%X outside the pack text interval [0x%X, 0x%X)'
                              % (text_offset, self._text_start, self._text_end))
        if self._binary is None:
            raise LayoutError('session is closed')
        command = [str(self._binary), str(self._pack_path), str(self._tables_path),
                   kind, str(text_offset)]
        if kind in HUD_WIDTHS:
            command.append(str(HUD_WIDTHS[kind]))
        ran = subprocess.run(command, capture_output=True, text=True)
        if ran.returncode != 0:
            raise LayoutError('host layout check exited %d: %s%s'
                              % (ran.returncode, ran.stdout, ran.stderr))
        lines = ran.stdout.strip().splitlines()
        if len(lines) != 1:
            raise LayoutError('host layout check produced %d lines: %r' % (len(lines), ran.stdout))
        fields = _parse_line(lines[0])
        if fields.get('kind') != kind:
            raise LayoutError('host result kind differs: %r' % lines[0])
        status = fields.get('status')
        if status == STATUS_VALID:
            byte_length = _int_field(fields, 'bytes')
            if kind in HUD_WIDTHS:
                pages = _int_field(fields, 'pages')
                cache = _int_field(fields, 'cache')
                # a text that is empty after the lead skip plans no page at all,
                # exactly as an empty portrait string reports zero pages
                if (pages == 0) != (byte_length == 0) or not cache <= HUD_CACHE_SLOTS:
                    raise LayoutError('host page counts are inconsistent: %r' % lines[0])
                return LayoutResult(kind, text_offset, STATUS_VALID, scope=SCOPE_HUD,
                                    byte_length=byte_length, page_count=pages, cache_count=cache)
            lines_n = _int_field(fields, 'lines')
            pages = _int_field(fields, 'pages') if kind == KIND_PORTRAIT else None
            if pages is not None and not pages <= lines_n <= 3 * pages:
                raise LayoutError('host page counts are inconsistent: %r' % lines[0])
            return LayoutResult(kind, text_offset, STATUS_VALID, byte_length=byte_length,
                                page_count=pages, line_count=lines_n)
        if status == STATUS_FAULT:
            if kind in HUD_WIDTHS:
                code = _int_field(fields, 'code', signed=True)
                # negative: the HUD planner's own namespace; positive: a fault the
                # shared '%' scan raised through gta_bind_fault
                name = HUD_FAULT_NAMES.get(code) if code < 0 else FAULT_NAMES.get(code)
                if name is None:
                    raise LayoutError('unknown fault code %d' % code)
                return LayoutResult(kind, text_offset, STATUS_FAULT, scope=SCOPE_HUD,
                                    fault='%d:%s' % (code, name))
            code = _int_field(fields, 'code')
            name = FAULT_NAMES.get(code)
            if name is None:
                raise LayoutError('unknown fault code %d' % code)
            return LayoutResult(kind, text_offset, STATUS_FAULT, fault='%d:%s' % (code, name))
        if status == STATUS_UNRESOLVED:
            domain = fields.get('domain')
            if domain != DOMAIN_SUBSTITUTION:
                raise LayoutError('unknown unresolved domain: %r' % lines[0])
            scope = SCOPE_HUD if kind in HUD_WIDTHS else SCOPE
            return LayoutResult(kind, text_offset, STATUS_UNRESOLVED, scope=scope, domain=domain)
        raise LayoutError('malformed host result: %r' % lines[0])
