"""GTA Advance (GBA, `BGTE`) width source for the layout gates.

Presents the three lookups the layout core calls (`char_to_index`, `width_of`,
`def_cw`, see `hanpatch/wrap.py`) on top of two measured sources and nothing
else:

* the ACTUAL v3 font/text pack (`gta_runtime.read_pack`): the only Hangul
  glyphs that exist are the ones whose ink masks are in the pack and expand
  to valid outlined cells. Coverage is read back off the pack index map --
  never from a Unicode range, a BDF's presence or a wish list;
* pinned legacy ASCII facts from the pristine ROM: the small width table at
  ROM offset `0x851310`, the large width table at `0x83F4D0` and the toupper
  flag table at `0xBD3165` (bit `0x02` => byte - 32). The width tables are
  indexed by `byte - 32`, the toupper table by the byte itself; the artifact
  keeps the 95 printable entries of each. The game's advance is `width + 2` rounded up to even
  (`0x08064154`), applied AFTER the toupper remap (`0x0806DAD4`).

A measurement artifact (`build_artifact` / `load_artifact`) freezes both:
the pack bytes with their sha256, the source ROM sha256 and the 3 x 95 legacy
bytes, plus the derived advances so a reader can detect drift between what
was recorded and what the recorded inputs actually produce. Loading refuses
bad magic/version, a source hash that is not the measured revision, a pack
hash mismatch, a truncated or otherwise invalid pack (the pack reader refuses
duplicate/unsorted indices, bad advances and cells that are not reproducible
from a canonical mask) and any metric drift.

Conservative advance
--------------------
`width_of(index)[2]` is `max(small, outlined large, HUD 8)` for a glyph that
is actually supported by every consumer the research runtime renders into.
That is deliberately pessimistic: text that will only ever be drawn in the
small dialogue font is measured with the wider outlined menu advance and can
therefore be REJECTED although it fits. It is a safe upper bound for a
per-slot wrap check, NOT proof of how any native consumer lays text out; the
exact per-consumer advances are exposed separately (`consumer_advance`,
`CONSUMERS`) for GTA-side capacity checks that know their consumer.

Missing characters are refused, not defaulted: `char_to_index` returns None
for a character no consumer can render and `width_of` raises for an index
that is not a glyph. `def_cw` (what the wrap core substitutes for an unknown
character) is the widest supported advance so an unknown character can only
over-count. `'@0' '@8' '@9'` are zero-width control TOKENS of the codec, not
glyphs; this reader measures characters, and `'@'` is the literal ASCII
glyph 0x40.

Nothing here registers an adapter, builds a font or touches the ROM.
"""
import base64
import hashlib
import json

from . import gta_runtime as runtime, gta_text as text

ARTIFACT_MAGIC = 'hanpatch-gta-metrics'
ARTIFACT_VERSION = 1
SMALL_WIDTHS_OFFSET = 0x851310
LARGE_WIDTHS_OFFSET = 0x83F4D0
TOUPPER_OFFSET = 0xBD3165
TOUPPER_MASK = 0x02
ASCII_MIN = 32
ASCII_MAX = 126
ASCII_COUNT = ASCII_MAX - ASCII_MIN + 1
#: gameplay HUD: one 8x8 4bpp tile per glyph, fixed pitch (gta_hud.h)
HUD_ADVANCE = 8
CONSUMER_SMALL = 'small'
CONSUMER_LARGE = 'large'
CONSUMER_HUD = 'hud'
CONSUMERS = (CONSUMER_SMALL, CONSUMER_LARGE, CONSUMER_HUD)


class MetricsError(ValueError):
    pass


def sha(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def legacy_advance(width):
    """The game's `width + 2` rounded up to even (0x08064154)."""
    raw = width + 2
    return raw + (raw & 1)


class SourceFacts:
    """The 3 x 95 legacy bytes that decide every ASCII advance, bound to a ROM hash.

    `from_rom` reads them off the pristine image (header and sha256 checked by
    `gta_text.check_source`); the constructor exists so an artifact can be
    rebuilt from recorded bytes and so tests can pin synthetic bytes without a
    ROM fixture. Either way the hash must be the measured revision.
    """

    __slots__ = ('small_widths', 'large_widths', 'toupper', 'source_sha256')

    def __init__(self, small_widths, large_widths, toupper, source_sha256):
        small_widths, large_widths, toupper = (bytes(v) for v in (small_widths, large_widths, toupper))
        if any(len(v) != ASCII_COUNT for v in (small_widths, large_widths, toupper)):
            raise MetricsError('legacy tables must hold exactly %d bytes each' % ASCII_COUNT)
        if source_sha256 != text.SOURCE_SHA256:
            raise MetricsError('source sha256 %s is not the measured revision %s'
                               % (source_sha256, text.SOURCE_SHA256))
        for ch in range(ASCII_MIN, ASCII_MAX + 1):
            if toupper[ch - ASCII_MIN] & TOUPPER_MASK and not ASCII_MIN <= ch - 32 <= ASCII_MAX:
                raise MetricsError('toupper remap of byte 0x%02X leaves the printable range' % ch)
        self.small_widths = small_widths
        self.large_widths = large_widths
        self.toupper = toupper
        self.source_sha256 = source_sha256

    @classmethod
    def from_rom(cls, rom):
        try:
            text.check_source(rom)
        except text.GtaTextError as e:
            raise MetricsError(str(e))
        return cls(rom[SMALL_WIDTHS_OFFSET:SMALL_WIDTHS_OFFSET + ASCII_COUNT],
                   rom[LARGE_WIDTHS_OFFSET:LARGE_WIDTHS_OFFSET + ASCII_COUNT],
                   rom[TOUPPER_OFFSET + ASCII_MIN:TOUPPER_OFFSET + ASCII_MAX + 1], sha(rom))

    def remap(self, ch):
        """Byte the width lookup actually uses: toupper applied first."""
        if not ASCII_MIN <= ch <= ASCII_MAX:
            raise MetricsError('0x%02X is not a legacy printable byte' % ch)
        return ch - 32 if self.toupper[ch - ASCII_MIN] & TOUPPER_MASK else ch

    def ascii_advance(self, ch, consumer):
        table = {CONSUMER_SMALL: self.small_widths, CONSUMER_LARGE: self.large_widths}.get(consumer)
        if consumer == CONSUMER_HUD:
            self.remap(ch)
            return HUD_ADVANCE
        if table is None:
            raise MetricsError('unknown consumer %r' % (consumer,))
        return legacy_advance(table[self.remap(ch) - ASCII_MIN])

    def ascii_advances(self, consumer):
        return [self.ascii_advance(ch, consumer) for ch in range(ASCII_MIN, ASCII_MAX + 1)]

    def as_dict(self):
        return {'small_widths': list(self.small_widths), 'large_widths': list(self.large_widths),
                'toupper': list(self.toupper), 'source_sha256': self.source_sha256}


def hangul_advances(pack):
    """[(codepoint, small advance, large advance)] read off a validated v3 pack."""
    try:
        view = runtime.read_pack(pack)
    except runtime.RuntimeError as e:
        raise MetricsError('font pack rejected: %s' % e)
    indices = view['indices']
    if len(set(indices)) != len(indices):
        raise MetricsError('duplicate glyph indices in font pack')
    return [(0xAC00 + index, pack[view['small_advance_offset'] + i],
             pack[view['large_advance_offset'] + i]) for i, index in enumerate(indices)]


class GtaMetrics:
    """`char_to_index` / `width_of` / `def_cw` over supported ASCII + built Hangul.

    Glyph indices are dense: 0..94 are ASCII 32..126 in byte order, then the
    pack's Hangul in pack order. `width_of(i)` is `(0, advance, advance)` with
    the conservative advance at position 2 (what `wrap.char_width` reads).
    """

    def __init__(self, facts, pack):
        self.facts = facts
        self.pack = bytes(pack)
        self.pack_sha256 = sha(self.pack)
        self.source_sha256 = facts.source_sha256
        self._glyphs = []       # index -> (char, {consumer: advance})
        self._index = {}
        for ch in range(ASCII_MIN, ASCII_MAX + 1):
            self._add(chr(ch), {c: facts.ascii_advance(ch, c) for c in CONSUMERS})
        for cp, small, large in hangul_advances(self.pack):
            self._add(chr(cp), {CONSUMER_SMALL: small, CONSUMER_LARGE: large,
                                CONSUMER_HUD: HUD_ADVANCE})
        self.def_cw = max(self.conservative_advance(i) for i in range(len(self._glyphs)))

    def _add(self, ch, advances):
        if ch in self._index:
            raise MetricsError('duplicate glyph %r' % ch)
        self._index[ch] = len(self._glyphs)
        self._glyphs.append((ch, advances))

    def __len__(self):
        return len(self._glyphs)

    def char_to_index(self, ch):
        return self._index.get(ch)

    def conservative_advance(self, index):
        if not isinstance(index, int) or not 0 <= index < len(self._glyphs):
            raise MetricsError('glyph index %r is not a supported glyph' % (index,))
        return max(self._glyphs[index][1].values())

    def width_of(self, index):
        """(left, glyph width, advance): conservative max over every consumer."""
        advance = self.conservative_advance(index)
        return (0, advance, advance)

    def consumer_advance(self, ch, consumer):
        """Exact advance of `ch` for one consumer; refuses unknown glyph/consumer."""
        if consumer not in CONSUMERS:
            raise MetricsError('unknown consumer %r' % (consumer,))
        index = self._index.get(ch)
        if index is None:
            raise MetricsError('no glyph for %r' % (ch,))
        return self._glyphs[index][1][consumer]

    def consumer_width(self, value, consumer):
        """Sum of exact advances of a plain string for one consumer (no tokens)."""
        return sum(self.consumer_advance(ch, consumer) for ch in value)

    def coverage(self):
        """Characters that are actual glyphs: supported ASCII + built Hangul."""
        return frozenset(self._index)

    def hangul(self):
        return [(ch, dict(adv)) for ch, adv in self._glyphs[ASCII_COUNT:]]


def build_artifact(facts, pack):
    """Serialize facts + pack + derived advances; returns UTF-8 JSON bytes."""
    metrics = GtaMetrics(facts, pack)
    doc = {'magic': ARTIFACT_MAGIC, 'version': ARTIFACT_VERSION,
           'source_sha256': facts.source_sha256,
           'pack_version': runtime.PACK_VERSION, 'pack_sha256': metrics.pack_sha256,
           'pack_bytes': len(metrics.pack),
           'pack_base64': base64.b64encode(metrics.pack).decode('ascii'),
           'legacy': facts.as_dict(),
           'hud_advance': HUD_ADVANCE,
           'ascii_advances': {c: facts.ascii_advances(c) for c in (CONSUMER_SMALL, CONSUMER_LARGE)},
           'hangul': [{'codepoint': ord(ch), 'small': adv[CONSUMER_SMALL], 'large': adv[CONSUMER_LARGE]}
                      for ch, adv in metrics.hangul()],
           'conservative_note': 'width_of = max(small, outlined large, HUD 8); may falsely reject '
                                'small-only text; not native consumer layout proof'}
    return (json.dumps(doc, ensure_ascii=False, indent=1) + '\n').encode('utf-8')


def _field(doc, key, kind):
    if key not in doc or not isinstance(doc[key], kind):
        raise MetricsError('artifact field %r missing or malformed' % key)
    return doc[key]


def load_artifact(data):
    """Validate an artifact and return its GtaMetrics; refuses every drift."""
    try:
        doc = json.loads(bytes(data).decode('utf-8'))
    except (ValueError, UnicodeDecodeError) as e:
        raise MetricsError('artifact is not JSON: %s' % e)
    if not isinstance(doc, dict) or doc.get('magic') != ARTIFACT_MAGIC:
        raise MetricsError('bad artifact magic')
    if doc.get('version') != ARTIFACT_VERSION:
        raise MetricsError('unsupported artifact version %r' % (doc.get('version'),))
    if doc.get('pack_version') != runtime.PACK_VERSION:
        raise MetricsError('artifact pack version %r is not %d' % (doc.get('pack_version'), runtime.PACK_VERSION))
    legacy = _field(doc, 'legacy', dict)
    try:
        facts = SourceFacts(_field(legacy, 'small_widths', list), _field(legacy, 'large_widths', list),
                            _field(legacy, 'toupper', list), _field(legacy, 'source_sha256', str))
    except (TypeError, ValueError) as e:
        raise MetricsError('legacy facts rejected: %s' % e)
    if _field(doc, 'source_sha256', str) != facts.source_sha256:
        raise MetricsError('artifact source hash disagrees with its legacy facts')
    try:
        pack = base64.b64decode(_field(doc, 'pack_base64', str), validate=True)
    except (ValueError, TypeError) as e:
        raise MetricsError('pack payload is not base64: %s' % e)
    if len(pack) != _field(doc, 'pack_bytes', int):
        raise MetricsError('pack payload truncated: %d bytes, declared %d' % (len(pack), doc['pack_bytes']))
    if sha(pack) != _field(doc, 'pack_sha256', str):
        raise MetricsError('pack sha256 differs from the recorded hash')
    metrics = GtaMetrics(facts, pack)
    if _field(doc, 'hud_advance', int) != HUD_ADVANCE:
        raise MetricsError('HUD advance drift')
    recorded = _field(doc, 'ascii_advances', dict)
    for consumer in (CONSUMER_SMALL, CONSUMER_LARGE):
        if recorded.get(consumer) != facts.ascii_advances(consumer):
            raise MetricsError('ASCII %s advance drift' % consumer)
    hangul = [{'codepoint': ord(ch), 'small': adv[CONSUMER_SMALL], 'large': adv[CONSUMER_LARGE]}
              for ch, adv in metrics.hangul()]
    if _field(doc, 'hangul', list) != hangul:
        raise MetricsError('Hangul advance drift between recorded rows and pack')
    return metrics


def read_artifact(path):
    """Metrics from an artifact file (what an adapter's `font_metrics` can call)."""
    with open(path, 'rb') as fh:
        return load_artifact(fh.read())


def artifact_from_files(rom_path, pack_path):
    """Build artifact bytes from a pristine ROM and a built `font-pack.bin`."""
    with open(rom_path, 'rb') as fh:
        rom = fh.read()
    with open(pack_path, 'rb') as fh:
        pack = fh.read()
    return build_artifact(SourceFacts.from_rom(rom), pack)
