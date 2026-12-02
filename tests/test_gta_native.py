"""Canonical native preparation: what is frozen, what is refused, what is read back.

`gta_native` is the layer between the research builder (`gta_runtime.build_probe`,
which owns a real toolchain and writes a ROM) and a caller that hands it
already-measured entries. Three things are mocked here and nothing else:

* source authentication and the slot model. `text.parse_gta_advance` cannot
  succeed on a synthetic image - the commercial corpus is not in this repo - so
  the parser returns a fixed model of four English menu slots, one credits slot
  and their original strings, and `text.check_source` is the header-only variant
  `test_gta_native_layout` uses. Every digest, offset and pack check the module
  performs still runs against real bytes.
* `metrics.SourceFacts.from_rom`, because the synthetic image cannot carry the
  measured source sha256 the constructor pins. The stand-in facts use the same
  95-byte legacy tables the synthetic image holds, so the width arithmetic
  (`legacy_advance`, `remap`, `consumer_width`) is the real one.
* `layout.NativeLayoutSession` (host C compiler) and `runtime.compile_payload`
  (private ARM toolchain). The compile stand-in returns a deterministic payload
  that carries the REAL pack at the symbols the recipe reads, so the
  pack/symbol/hook/frame/pointer checks all run for real - including
  `runtime.validate_briefing_metadata`, whose two metadata records are laid out
  in the stand-in payload exactly as the compiled owner would.

`runtime.make_pack`, `expected_write`, the `NativePreparation` hash guards, the
`native_admission_findings` routing and the apply/verify byte checks are the real
implementations throughout. Nothing here weakens a production semantic: the
refusals asserted below are the messages the shipped code produces.
"""
from pathlib import Path
import dataclasses
import json
import re
import struct
import sys
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hanpatch.platforms.gba import gta_metrics as metrics
from hanpatch.platforms.gba import gta_native as native
from hanpatch.platforms.gba import gta_native_layout as layout
from hanpatch.platforms.gba import gta_runtime as runtime
from hanpatch.platforms.gba import gta_text as text

W = '가' * 10             # 80 px small, 140 px large
W28 = '가' * 28           # exactly 224 px small
W29 = '가' * 29           # 232 px small: one syllable past the measured region
LF = '가\n나'             # a control byte the direct consumer refuses
CONTROL = '가@9나'        # the codec's zero-width control token
SUBSTITUTION = '가 %0 나'  # a runtime substitution the game owns
SMALL_ADVANCE = 8
LARGE_ADVANCE = 14
ASCII_ADVANCE = 6         # width table 4 -> (4 + 2) rounded up to even
EVIDENCE = ['work/native-consumer-binding.json']
OUT_DIR = '/nonexistent/native-payload-out'

#: (slot_id, container, lang, index, pointer-word file offset, string file offset,
#: original bytes). Fixed synthetic model: the parsers are mocked, the bytes are not.
SLOT_DEFS = (
    ('menu:0:10', 'menu', 0, 10, 0x1000, 0x2000, b'ORIGINAL ONE'),
    ('menu:0:11', 'menu', 0, 11, 0x1004, 0x2010, b'ORIGINAL TWO'),
    ('menu:0:12', 'menu', 0, 12, 0x1008, 0x2020, b'ORIGINAL THREE'),
    ('menu:0:13', 'menu', 0, 13, 0x100C, 0x2030, b'ORIGINAL FOUR'),
    ('credits:0:0', 'credits', 0, 0, 0x1100, 0x2040, b'ROLL ONE'),
)
ASSIGNED_IDS = ('menu:0:10', 'menu:0:11')


def build_model(defs=SLOT_DEFS):
    slots = [NS(slot_id=sid, container=container, lang=lang, index=index, word_off=word,
                ptr=text.BUS_BASE + string_off, string_off=string_off)
             for sid, container, lang, index, word, string_off, _raw in defs]
    strings = {slot.ptr: row[6] for slot, row in zip(slots, defs)}
    return NS(slots=slots, strings=strings, null_words=[])


MODEL = build_model()
SLOTS = {slot.slot_id: slot for slot in MODEL.slots}


class _Model:
    """What the patched parsers return; the source test may rebind one to model a refusal."""

    source = MODEL
    output = MODEL


#: The hook sites the recipe preconditions on and rewrites, in write order.
HOOK_SITES = (runtime.HOOKS + (runtime.DIALOGUE_HOOK, runtime.HUD_HOOK, runtime.TILEMAP_HOOK,
                               runtime.PAGER_HOOK, runtime.PACKAGE_HOOK) + runtime.BRIEFING_HOOKS)
HOOK_SYMBOLS = tuple(name for _off, name, _original in HOOK_SITES)


def make_source(model=MODEL):
    """The synthetic 16 MiB image: header, legacy tables, hook/frame prologues, slots.

    Width tables are 4 -> legacy advance 6 px. Every hook and frame halfword the
    recipe preconditions on holds its original bytes.
    """
    rom = bytearray(text.SOURCE_SIZE)
    rom[0xA0:0xAC] = text.SOURCE_TITLE
    rom[0xAC:0xB0] = text.SOURCE_CODE
    rom[0xB0:0xB2] = text.SOURCE_MAKER
    rom[metrics.SMALL_WIDTHS_OFFSET:metrics.SMALL_WIDTHS_OFFSET + 96] = bytes([4]) * 96
    rom[metrics.LARGE_WIDTHS_OFFSET:metrics.LARGE_WIDTHS_OFFSET + 96] = bytes([4]) * 96
    for ch in range(ord('a'), ord('z') + 1):
        rom[metrics.TOUPPER_OFFSET + ch] = 0x02
    for off, _name, original in HOOK_SITES:
        rom[off:off + len(original)] = original
    for off, original, _patched, _name in runtime.BRIEFING_FRAME_PATCHES:
        rom[off:off + len(original)] = original
    for slot, row in zip(model.slots, SLOT_DEFS):
        struct.pack_into('<I', rom, slot.word_off, slot.ptr)
        rom[slot.string_off:slot.string_off + len(row[6]) + 1] = row[6] + b'\x00'
    return bytes(rom)


SOURCE = make_source()


# --------------------------------------------------------------------------
# the mocks

REAL_CHECK_SOURCE = text.check_source


def accept_synthetic(rom, require_hash=True):
    """Header-only authentication for the synthetic image (test-only mock)."""
    REAL_CHECK_SOURCE(rom, require_hash=False)


def parse_source_model(rom, require_hash=True):
    accept_synthetic(rom, require_hash)
    return _Model.source


def parse_output_model(image, expected_size):
    """Read back the pointer words the recipe wrote, from the real output bytes."""
    text.check_output(image, expected_size)
    slots = []
    for source_slot in _Model.output.slots:
        ptr = struct.unpack_from('<I', image, source_slot.word_off)[0]
        slots.append(NS(slot_id=source_slot.slot_id, container=source_slot.container,
                        lang=source_slot.lang, index=source_slot.index,
                        word_off=source_slot.word_off, ptr=ptr,
                        string_off=ptr - text.BUS_BASE))
    # `strings` holds the raw bytes up to the terminator, exactly like the real
    # parser: `verify_native` compares them against the source model's bytes.
    strings = {}
    for slot in slots:
        off = slot.ptr - text.BUS_BASE
        strings[slot.ptr] = image[off:image.index(b'\x00', off)]
    return NS(slots=slots, strings=strings, null_words=[])


def synthetic_facts(rom):
    """The real constructor over the same legacy bytes the synthetic image holds."""
    return metrics.SourceFacts(bytes([4]) * metrics.ASCII_COUNT,
                               bytes([4]) * metrics.ASCII_COUNT,
                               bytes(metrics.ASCII_COUNT), text.SOURCE_SHA256)


def build_payload(pack):
    """Deterministic stand-in for the linked payload, carrying the real pack."""
    base = text.BUS_BASE + runtime.LEASE_START
    body = bytearray(b'\x00' * 16)
    symbols = {}

    def place(name, data):
        offset = len(body)
        body.extend(data)
        symbols[name] = base + offset

    for name in HOOK_SYMBOLS:
        place(name, b'\x70\x47')                       # `bx lr` stand-in for the prologue
    place('gta_font_pack', pack)
    symbols['gta_font_pack_end'] = base + len(body)
    place(runtime.BRIEFING_FRAME_LAYOUT_SYMBOL, struct.pack('<4I', *runtime.BRIEFING_FRAME_LAYOUT))
    place(runtime.BRIEFING_PROLOGUE_SYMBOL,
          b''.join(struct.pack('<II12s', text.BUS_BASE + off, len(original),
                               original.ljust(12, b'\x00'))
                   for off, _name, original in runtime.BRIEFING_HOOKS))
    return bytes(body), symbols


COMPILE_CALLS = []


def fake_compile(pack, out_dir, start, end, dialogue=False, hud=False, briefing=False,
                 toolchain=None, tilemap=False):
    COMPILE_CALLS.append({'pack': pack, 'out_dir': out_dir, 'start': start, 'end': end,
                          'dialogue': dialogue, 'hud': hud, 'briefing': briefing,
                          'tilemap': tilemap, 'toolchain': toolchain})
    payload, symbols = build_payload(pack)
    return {'payload': payload, 'symbols': symbols}


VALID = NS(valid=True, status='valid', fault=None, domain=None)
FAULT = NS(valid=False, status='fault', fault='19:DLG_LINEBREAK', domain=None)
UNRESOLVED = NS(valid=False, status='unresolved', fault=None, domain='substitution')


class _DefaultSession:
    """Host planner stand-in: no C compiler, the same accept/refuse contract."""

    def __init__(self, source, pack):
        self.source, self.pack = bytes(source), bytes(pack)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def validate(self, kind, offset):
        # `_paged_finding` only ever asks about `native.PAGED_KINDS`; accept them all.
        return VALID


PATCHERS = (
    mock.patch.object(text, 'check_source', accept_synthetic),
    mock.patch.object(text, 'parse_gta_advance', parse_source_model),
    mock.patch.object(text, 'parse_gta_advance_output', parse_output_model),
    mock.patch.object(metrics.SourceFacts, 'from_rom', synthetic_facts),
    mock.patch.object(native.layout, 'NativeLayoutSession', _DefaultSession),
    mock.patch.object(runtime, 'compile_payload', fake_compile),
)


def session(result=None, error=None):
    """(patch, calls): a `NativeLayoutSession` stand-in that records every query."""
    calls = []

    class Fake:
        def __init__(self, source, pack):
            calls.append(('open', source, pack))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def validate(self, kind, offset):
            calls.append(('validate', kind, offset))
            if error is not None:
                raise error
            return result

    return mock.patch.object(native.layout, 'NativeLayoutSession', Fake), calls


def validate_calls(calls):
    """Only the `validate` queries: opening a session is not a validation."""
    return [call for call in calls if call[0] == 'validate']


# --------------------------------------------------------------------------
# fixture builders

def glyph(cp, size, advance):
    mask = bytes([0x80]) + bytes(7) if size == 64 else bytes([0, 0, 0, 0x40]) + bytes(28)
    cell = runtime.expand_small_mask(mask) if size == 64 else runtime.expand_large_mask(mask)
    return NS(codepoint=cp, cell=cell, advance=advance)


def pack_for(targets):
    """A real v3 pack over `targets`, with the synthetic 8 / 14 px Hangul advances."""
    cps = sorted({ord(ch) for value in targets.values() for ch in value
                  if 0xAC00 <= ord(ch) <= 0xD7A3})
    return runtime.make_pack([glyph(cp, 64, SMALL_ADVANCE) for cp in cps],
                             [glyph(cp, 256, LARGE_ADVANCE) for cp in cps], targets)


def build_entries(values=(W, W)):
    return {'menu/%s' % sid: value for sid, value in zip(ASSIGNED_IDS, values)}


def build_bindings(entries):
    out = {}
    for key in entries:
        slot = SLOTS[key.split('/', 1)[1]]
        out[key] = {'slot_id': slot.slot_id, 'word_offset': slot.word_off,
                    'source_text_sha256': native._digest(MODEL.strings[slot.ptr])}
    return out


def direct_contract(slot_id, **over):
    route = {'kind': 'direct', 'source_sha256': text.SOURCE_SHA256, 'slot_id': slot_id,
             'evidence': list(EVIDENCE), 'font': 'small', 'x': 0, 'y': 0,
             'alignment': 'left', 'width_px': 224}
    route.update(over)
    return route


def default_contracts(entries):
    """A valid direct contract for every entry key (the full-map requirement)."""
    return {key: [direct_contract(key.split('/', 1)[1])] for key in entries}


def prepare(source, entries, pack, bindings, offsets, contracts, out_dir=OUT_DIR):
    return native.prepare_native(source, entries, slot_bindings=bindings, pack=pack,
                                 text_offsets=offsets, consumer_contracts=contracts,
                                 out_dir=out_dir)


def make_case(values=(W, W), entries=None, source=None, bindings=None, offsets=None,
              contracts=None):
    """A prepared case with real bytes: real pack, real plan, real hash guards."""
    if entries is None:
        entries = build_entries(values)
    pack, pack_offsets = pack_for(entries)
    source = SOURCE if source is None else source
    if bindings is None:
        bindings = build_bindings(entries)
    if offsets is None:
        offsets = {key: pack_offsets[key] for key in entries}
    if contracts is None:
        contracts = default_contracts(entries)
    prep = prepare(source, entries, pack, bindings, offsets, contracts)
    return NS(source=source, entries=entries, pack=pack, pack_offsets=pack_offsets,
              bindings=bindings, offsets=offsets, contracts=contracts, prep=prep)


def with_contracts(prep, contracts):
    """Swap only the frozen contract blob, so one prepared case covers many routes."""
    blob = native._json(contracts)
    return dataclasses.replace(prep, contracts_json=blob,
                               contracts_sha256=native._digest(blob))


class NativePreparationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for patcher in PATCHERS:
            patcher.start()
            # registered per patcher: a failure below must not leak a started patch
            cls.addClassCleanup(patcher.stop)
        cls.case = make_case()
        cls.output = native.apply_native(cls.case.source, cls.case.prep)

    def setUp(self):
        COMPILE_CALLS.clear()

    def admission(self, case, contracts, result=None, error=None):
        """(findings, session calls) for one contract set over a prepared case."""
        patch, calls = session(result, error)
        with patch:
            findings = native.native_admission_findings(with_contracts(case.prep, contracts))
        return findings, calls

    # ---- freezing, canonical blobs, the compile request ---------------------

    def test_prepare_freezes_canonical_blobs_and_asks_for_every_consumer(self):
        # the paged field set is a contract, not a derivation: pin it literally
        self.assertEqual(native.PAGED_FIELDS,
                         {'source_sha256', 'slot_id', 'evidence', 'kind'})
        self.assertTrue({'portrait', 'briefing'} <= native.PAGED_KINDS)
        self.assertNotIn('direct', native.PAGED_KINDS)
        # every admitted paged kind routes to the host session, not to the direct branch
        for kind in sorted(native.PAGED_KINDS):
            route = {'kind': kind, 'source_sha256': text.SOURCE_SHA256,
                     'slot_id': 'menu:0:10', 'evidence': list(EVIDENCE)}
            routed = make_case(values=(W,))
            findings, calls = self.admission(routed, {'menu/menu:0:10': [route]}, result=VALID)
            self.assertEqual(findings, ())
            self.assertEqual(validate_calls(calls),
                             [('validate', kind, routed.offsets['menu/menu:0:10'])])
        COMPILE_CALLS.clear()
        case = make_case()
        prep = case.prep
        self.assertEqual(len(COMPILE_CALLS), 1)
        call = COMPILE_CALLS[0]
        self.assertEqual((call['start'], call['end']), (runtime.LEASE_START, runtime.LEASE_END))
        self.assertEqual((call['dialogue'], call['hud'], call['briefing'], call['tilemap']),
                         (True, True, True, True))
        self.assertEqual(call['pack'], case.pack)
        self.assertEqual(call['out_dir'], OUT_DIR)
        for name, data in (('source', prep.source), ('pack', prep.pack),
                           ('payload', prep.payload)):
            self.assertEqual(native._digest(data), getattr(prep, name + '_sha256'))
        for name in ('entries', 'bindings', 'offsets', 'contracts', 'symbols'):
            blob = getattr(prep, name + '_json')
            self.assertEqual(native._digest(blob), getattr(prep, name + '_sha256'))
            self.assertEqual(native._json(json.loads(blob)), blob)
        self.assertEqual(json.loads(prep.entries_json), case.entries)
        symbols = json.loads(prep.symbols_json)
        base = text.BUS_BASE + runtime.LEASE_START
        self.assertEqual(symbols['gta_font_pack_end'] - symbols['gta_font_pack'], len(prep.pack))
        self.assertEqual(prep.payload[symbols['gta_font_pack'] - base:
                                      symbols['gta_font_pack_end'] - base], prep.pack)
        for name in HOOK_SYMBOLS:
            self.assertTrue(base <= symbols[name] < base + len(prep.payload))
        # the freeze is real: later edits to the caller's own mappings never reach the blob
        case.entries['menu/menu:0:10'] = 'LATER'
        case.bindings['menu/menu:0:10']['word_offset'] = 0
        case.contracts['menu/menu:0:10'][0]['width_px'] = 1
        self.assertEqual(json.loads(prep.entries_json)['menu/menu:0:10'], W)
        self.assertEqual(json.loads(prep.bindings_json)['menu/menu:0:10']['word_offset'], 0x1000)
        self.assertEqual(json.loads(prep.contracts_json)['menu/menu:0:10'][0]['width_px'], 224)

    def test_prepared_fields_are_hash_guarded(self):
        case = make_case()
        for field in ('source', 'entries_json', 'bindings_json', 'offsets_json',
                      'contracts_json', 'pack', 'payload', 'symbols_json'):
            tampered = dataclasses.replace(case.prep, **{field: b'{}'})
            with self.assertRaisesRegex(native.NativeError,
                                        'prepared %s changed' % field.replace('_json', '')):
                native.native_admission_findings(tampered)

    def test_entry_mapping_shape_is_enforced(self):
        for entries in ({}, [], None):
            with self.assertRaisesRegex(native.NativeError,
                                        'entries must be a nonempty canonical mapping'):
                prepare(SOURCE, entries, b'', {}, {}, {})
        case = make_case()
        extra = dict(case.bindings)
        extra['menu/menu:0:99'] = extra['menu/menu:0:10']
        short = {key: case.bindings[key] for key in list(case.bindings)[:1]}
        for name, value in (('bindings', extra), ('offsets', extra), ('contracts', short)):
            kwargs = {'bindings': case.bindings, 'offsets': case.offsets,
                      'contracts': case.contracts}
            kwargs[name] = value
            with self.assertRaisesRegex(native.NativeError,
                                        name + ' must have exactly the selected entry keys'):
                prepare(case.source, case.entries, case.pack, **kwargs)

    # ---- binding refusals ---------------------------------------------------

    def test_binding_refusals(self):
        key = 'menu/menu:0:10'
        entries = {key: W}
        pack, pack_offsets = pack_for(entries)
        slot = SLOTS['menu:0:10']
        good = build_bindings(entries)
        offsets = {key: pack_offsets[key]}
        contracts = {key: [direct_contract('menu:0:10')]}

        def refuses(bindings, message, entries=entries, pack=pack, offsets=offsets):
            with self.assertRaisesRegex(native.NativeError, re.escape(message)):
                prepare(SOURCE, entries, pack, bindings, offsets, contracts)

        refuses({key: {'slot_id': 'menu:0:10', 'word_offset': slot.word_off}},
                f'{key}: malformed source binding')
        refuses({key: dict(good[key], extra=1)}, f'{key}: malformed source binding')
        refuses({key: dict(good[key], word_offset=slot.word_off + 4)},
                f'{key}: pointer-word binding differs')
        refuses({key: dict(good[key], word_offset=True)}, f'{key}: pointer-word binding differs')
        refuses({key: dict(good[key], source_text_sha256='0' * 64)},
                f'{key}: source text digest differs')
        refuses({key: dict(good[key], slot_id='menu:0:77')},
                f'{key}: not a canonical English slot')
        # the slot id is derived from the key, so an aliased key can never claim a slot twice
        refuses({key: dict(good[key], slot_id='menu:0:11')},
                f'{key}: not a canonical English slot')
        # (`duplicate slot binding` is unreachable here: the key check above fires first for
        # any key that would name an already-claimed slot, so no test fabricates that path)
        refuses({key: 5}, f'{key}: malformed source binding')
        # a non-string entry value is refused before the binding is even read, with no prefix
        refuses(good, 'entry keys and values must be strings', entries={key: 5})
        # a non-English slot is refused even though the key matches its container and id
        other_lang = tuple((row[0], row[1], 1 if row[0] == 'menu:0:10' else row[2]) + row[3:]
                           for row in SLOT_DEFS)
        with mock.patch.object(_Model, 'source', build_model(other_lang)):
            refuses(good, f'{key}: not a canonical English slot')

    def test_offsets_must_land_on_the_exact_packed_entry(self):
        key = 'menu/menu:0:10'
        other = 'menu/menu:0:11'
        # the two values must encode to different bytes, or the wrong offset is accepted
        case = make_case(values=(W, '나' * 10))
        view = runtime.read_pack(case.pack)
        for value, message in (
                (case.pack_offsets[other], f'{key}: packed value differs from exact entry'),
                (0, f'{key}: packed offset outside text interval'),
                (len(case.pack), f'{key}: packed offset outside text interval'),
                (True, f'{key}: packed offset outside text interval'),
                (view['text_offset'] + view['text_length'],
                 f'{key}: packed offset outside text interval')):
            offsets = dict(case.offsets, **{key: value})
            with self.assertRaisesRegex(native.NativeError, re.escape(message)):
                prepare(case.source, case.entries, case.pack, case.bindings, offsets,
                        case.contracts)

    # ---- contract routing ---------------------------------------------------

    def test_contract_fields_are_exact_and_evidence_is_required(self):
        case = make_case()
        key = 'menu/menu:0:10'
        base = direct_contract('menu:0:10')

        def refuses(route, message):
            contracts = default_contracts(case.entries)
            contracts[key] = route
            findings, _calls = self.admission(case, contracts)
            self.assertEqual(findings, (f'{key}: {message}',))

        refuses([dict(base, font_id='small')], 'missing or unknown consumer fields')
        refuses([dict(base, y=0, y2=0)], 'missing or unknown consumer fields')
        refuses([direct_contract('menu:0:11')], 'consumer source binding differs')
        refuses([dict(base, source_sha256='0' * 64)], 'consumer source binding differs')
        refuses([dict(base, evidence=[])], 'missing consumer evidence references')
        refuses([dict(base, evidence=[''])], 'missing consumer evidence references')
        refuses([dict(base, evidence='work/x.json')], 'missing consumer evidence references')
        refuses(['direct'], 'consumer contract is not an object')
        refuses([], 'no consumer contract')
        refuses('direct', 'no consumer contract')
        refuses([dict(base, kind='substitution')], "native planner not bound for 'substitution'")
        # an unknown kind is not silently treated as paged: the field set must be one of the two
        refuses([{'kind': 'hud', 'source_sha256': text.SOURCE_SHA256, 'slot_id': 'menu:0:10',
                  'evidence': list(EVIDENCE)}], 'missing or unknown consumer fields')
        # a kind that IS paged still needs the paged field set, not the direct one
        for kind in sorted(native.PAGED_KINDS):
            refuses([dict(base, kind=kind)], 'missing or unknown paged consumer fields')

    def test_direct_width_pass_fail_and_controls(self):
        key = 'menu/menu:0:10'
        case = make_case()
        font = metrics.GtaMetrics(metrics.SourceFacts.from_rom(case.source), case.pack)
        self.assertEqual(font.consumer_width('A', 'small'), ASCII_ADVANCE)
        self.assertEqual(font.consumer_width(W, 'small'), 80)
        self.assertEqual(font.consumer_width(W, 'large'), 140)

        wide = make_case(values=(W29,))
        contracts = {key: [direct_contract('menu:0:10', width_px=224)]}
        findings, calls = self.admission(wide, contracts)
        self.assertEqual(findings, (f'{key}: direct width 232 exceeds measured 224',))
        self.assertEqual(validate_calls(calls), [])
        findings, _calls = self.admission(
            wide, {key: [direct_contract('menu:0:10', width_px=232)]})
        self.assertEqual(findings, ())
        exact = make_case(values=(W28,))
        self.assertEqual(self.admission(
            exact, {key: [direct_contract('menu:0:10', width_px=224)]})[0], ())
        for value in (LF, CONTROL, SUBSTITUTION):
            control = make_case(values=(value,))
            findings, _calls = self.admission(
                control, {key: [direct_contract('menu:0:10')]})
            self.assertEqual(findings, (
                f'{key}: direct single-line contract does not admit controls/substitutions',))
        single = make_case(entries={key: W})
        for over, message in (
                ({'width_px': 0}, 'invalid measured geometry'),
                ({'width_px': 241}, 'invalid measured geometry'),
                ({'x': True}, 'invalid measured geometry'),
                ({'font': 'huge'}, 'unsupported direct font/alignment'),
                ({'alignment': 'middle'}, 'unsupported direct font/alignment'),
                ({'x': 100}, 'measured region leaves the screen'),
                ({'y': 160}, 'measured region leaves the screen')):
            findings, _calls = self.admission(
                single, {key: [direct_contract('menu:0:10', **over)]})
            self.assertEqual(findings, (f'{key}: {message}',))

    def test_cell_contracts_count_tokens_like_the_hooks(self):
        key = 'menu/menu:0:10'
        route = lambda **o: {'source_sha256': text.SOURCE_SHA256, 'slot_id': 'menu:0:10',
                             'evidence': ['x'], 'kind': o.get('kind', 'tilemap'),
                             'cells': o.get('cells', 10)}
        self.assertEqual(native._cell_count('가 A@9나'), 4)
        fits = make_case(entries={key: '가' * 10})
        self.assertEqual(self.admission(fits, {key: [route(cells=10)]})[0], ())
        findings, calls = self.admission(fits, {key: [route(cells=9)]})
        self.assertEqual(findings, (f'{key}: tilemap needs 10 cells, measured 9',))
        self.assertEqual(validate_calls(calls), [])
        self.assertEqual(self.admission(fits, {key: [route(kind='pager', cells=17)]})[0],
                         (f'{key}: invalid measured cell count',))
        for value, message in ((LF, 'tilemap does not admit line breaks or controls'),
                               (SUBSTITUTION, 'tilemap does not admit runtime substitutions')):
            case = make_case(entries={key: value})
            self.assertEqual(self.admission(case, {key: [route()]})[0], (f'{key}: {message}',))
        bad = dict(route())
        bad['extra'] = 1
        self.assertEqual(self.admission(fits, {key: [bad]})[0],
                         (f'{key}: missing or unknown cell consumer fields',))

    def test_credits_contract_is_pinned_to_x8_232(self):
        key = 'credits/credits:0:0'
        case = make_case(entries={key: W})
        good = direct_contract('credits:0:0', font='large', x=8, width_px=232)
        self.assertEqual(self.admission(case, {key: [good]})[0], ())
        # `y` is not part of the measured credits tuple; each case below fails the tuple
        for over in ({'x': 4}, {'width_px': 224}, {'font': 'small'}, {'y': 8, 'x': 4}):
            route = dict(good)
            route.update(over)
            findings, _calls = self.admission(case, {key: [route]})
            self.assertEqual(
                findings, (f'{key}: credits contract differs from measured x8/232px',))

    def test_paged_contract_runs_the_host_session(self):
        key = 'menu/menu:0:10'
        case = make_case(values=(W,))
        route = {'kind': 'portrait', 'source_sha256': text.SOURCE_SHA256,
                 'slot_id': 'menu:0:10', 'evidence': list(EVIDENCE)}
        findings, calls = self.admission(case, {key: [route]}, result=VALID)
        self.assertEqual(findings, ())
        self.assertEqual(calls, [('open', case.source, case.pack),
                                 ('validate', 'portrait', case.offsets[key])])
        findings, _calls = self.admission(case, {key: [route]}, result=FAULT)
        self.assertEqual(findings, (f'{key}: portrait layout fault: 19:DLG_LINEBREAK',))
        findings, _calls = self.admission(case, {key: [route]}, result=UNRESOLVED)
        self.assertEqual(findings, (f'{key}: portrait layout unresolved: substitution',))
        findings, _calls = self.admission(case, {key: [dict(route, kind='briefing')]},
                                          error=layout.LayoutError('no host planner'))
        self.assertEqual(findings, (f'{key}: no host planner',))
        for broken, message in (
                (dict(route, extra=1), 'missing or unknown paged consumer fields'),
                ({k: v for k, v in route.items() if k != 'evidence'},
                 'missing or unknown paged consumer fields'),
                (dict(route, slot_id='menu:0:11'), 'consumer source binding differs'),
                (dict(route, source_sha256='0' * 64), 'consumer source binding differs'),
                (dict(route, evidence=[]), 'missing consumer evidence references')):
            findings, _calls = self.admission(case, {key: [broken]}, result=VALID)
            self.assertEqual(findings, (f'{key}: {message}',))
        # a route with no `kind` at all is not paged: the field set decides the branch
        kindless = {k: v for k, v in route.items() if k != 'kind'}
        self.assertEqual(self.admission(case, {key: [kindless]}, result=VALID)[0],
                         (f'{key}: missing or unknown consumer fields',))
        # the packed offset is mandatory: without it the session is opened but never asked
        patch, calls = session(VALID)
        with patch:
            findings = native._admission(case.source, case.entries, {key: [route]}, case.pack)
        self.assertEqual(findings, (f'{key}: paged validation needs the packed text offset',))
        self.assertEqual(validate_calls(calls), [])

    def test_no_contract_blocks_the_plan_and_apply(self):
        case = make_case()
        key = 'menu/menu:0:10'
        contracts = default_contracts(case.entries)
        contracts[key] = []
        blocked = with_contracts(case.prep, contracts)
        patch, _calls = session()
        with patch:
            self.assertEqual(native.native_admission_findings(blocked),
                             (f'{key}: no consumer contract',))
            for call in (native.require_native_admission, native.native_write_plan):
                with self.assertRaisesRegex(native.NativeError, 'native admission unresolved'):
                    call(blocked)
            with self.assertRaisesRegex(native.NativeError,
                                        'native admission unresolved: ' + re.escape(
                                            f'{key}: no consumer contract')):
                native.apply_native(case.source, blocked)

    # ---- apply / verify byte checks ----------------------------------------

    def test_apply_requires_the_prepared_source(self):
        case = self.case
        mutated = bytearray(case.source)
        mutated[0x3000] ^= 0xFF
        for wrong in (bytes(mutated), case.source[:-1], bytes(text.SOURCE_SIZE)):
            with self.assertRaisesRegex(native.NativeError,
                                        'source differs from prepared pristine input'):
                native.apply_native(wrong, case.prep)

    def test_apply_writes_exactly_the_declared_bytes(self):
        case = self.case
        output = self.output
        symbols = json.loads(case.prep.symbols_json)
        self.assertEqual(len(output), text.SOURCE_SIZE)
        self.assertEqual(output[:0xC0], case.source[:0xC0])
        for off, name, original in HOOK_SITES:
            self.assertEqual(runtime.hook_literal(output[off:off + len(original)]),
                             symbols[name] | 1)
        for off, _original, patched, _name in runtime.BRIEFING_FRAME_PATCHES:
            self.assertEqual(output[off:off + len(patched)], patched)
        for key in case.entries:
            slot = SLOTS[key.split('/', 1)[1]]
            self.assertEqual(struct.unpack_from('<I', output, slot.word_off)[0],
                             symbols['gta_font_pack'] + case.offsets[key])
        for slot in MODEL.slots:
            if slot.slot_id not in ASSIGNED_IDS:
                self.assertEqual(struct.unpack_from('<I', output, slot.word_off)[0], slot.ptr)
                self.assertEqual(output[slot.string_off:slot.string_off + 4],
                                 case.source[slot.string_off:slot.string_off + 4])
        leased = output[runtime.LEASE_START:runtime.LEASE_START + len(case.prep.payload)]
        self.assertEqual(leased, case.prep.payload)
        # the rest of the lease stays zero and is not declared by any write
        self.assertEqual(output[runtime.LEASE_START + len(case.prep.payload):runtime.LEASE_END],
                         bytes(runtime.LEASE_END - runtime.LEASE_START - len(case.prep.payload)))
        self.assertEqual(native.verify_native(output, case.entries, case.prep), [])

    def test_verify_detects_every_mutation(self):
        case = self.case
        entries = case.entries
        # the readback is bound to the frozen entries, not to whatever is passed in
        with self.assertRaisesRegex(native.NativeError,
                                    'verification entries differ from prepared entries'):
            native.verify_native(self.output, dict(entries, **{'menu/menu:0:99': W}), case.prep)

        off, name, _original = HOOK_SITES[0]
        mutated = bytearray(self.output)
        mutated[off] ^= 0xFF
        self.assertEqual(native.verify_native(bytes(mutated), entries, case.prep),
                         [f'prepared write differs: {name}'])

        off, _original, _patched, name = runtime.BRIEFING_FRAME_PATCHES[0]
        mutated = bytearray(self.output)
        mutated[off] ^= 0xFF
        self.assertEqual(native.verify_native(bytes(mutated), entries, case.prep),
                         [f'prepared write differs: {name}'])

        # a byte nobody declared is reported by the plan itself, not by the readback
        unassigned = SLOTS['menu:0:13']
        mutated = bytearray(self.output)
        struct.pack_into('<I', mutated, unassigned.word_off, 0x09010203)
        findings = native.verify_native(bytes(mutated), entries, case.prep)
        self.assertEqual(len(findings), 1)
        self.assertIn('0x100c, 0x1010', findings[0])
        self.assertIn('no write declares them', findings[0])

        # the leased payload is a declared write; a changed payload byte is caught
        mutated = bytearray(self.output)
        mutated[runtime.LEASE_START] ^= 0x01
        self.assertIn('prepared write differs: gta-native-localization',
                      native.verify_native(bytes(mutated), entries, case.prep))
        # an undeclared byte in the unused lease tail is caught by the plan
        mutated = bytearray(self.output)
        mutated[runtime.LEASE_END - 1] = 0x01
        findings = native.verify_native(bytes(mutated), entries, case.prep)
        self.assertEqual(len(findings), 1)
        self.assertIn('no write declares them', findings[0])

    def test_plan_covers_the_hooks_frames_and_pointer_words(self):
        plan = native.native_write_plan(self.case.prep)
        owners = {w.owner for w in plan.writes}
        self.assertEqual(owners, set(HOOK_SYMBOLS)
                         | {name for _o, _orig, _p, name in runtime.BRIEFING_FRAME_PATCHES}
                         | set(self.case.entries) | {'gta-native-localization'})
        self.assertEqual(plan.source_length, len(self.case.source))
        self.assertIsNone(plan.append)
        self.assertEqual(plan.verify_source(self.case.source), [])
        self.assertEqual(plan.verify(self.case.source, self.output), [])


if __name__ == '__main__':
    unittest.main()
