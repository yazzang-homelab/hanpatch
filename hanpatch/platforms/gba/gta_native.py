"""Canonical native byte preparation, distinct from research-slot admission.

This layer currently admits measured, single-line direct consumers only.
Paged or unresolved contracts are explicit blockers, never silently omitted.
Preparation compiles the complete selected corpus but never writes a ROM.
"""
from dataclasses import dataclass
import hashlib
import json
import re
import struct

from hanpatch import expected_write as ew
from . import gta_codec as codec, gta_metrics as metrics, gta_native_layout as layout
from . import gta_runtime as runtime
from . import gta_text as text


class NativeError(ValueError):
    pass


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


@dataclass(frozen=True)
class NativePreparation:
    source: bytes
    entries_json: bytes
    bindings_json: bytes
    offsets_json: bytes
    contracts_json: bytes
    pack: bytes
    payload: bytes
    symbols_json: bytes
    source_sha256: str
    entries_sha256: str
    bindings_sha256: str
    offsets_sha256: str
    contracts_sha256: str
    pack_sha256: str
    payload_sha256: str
    symbols_sha256: str


def _validate_inputs(source, entries, bindings, pack, offsets, contracts):
    text.check_source(source)
    if not isinstance(entries, dict) or not entries:
        raise NativeError('entries must be a nonempty canonical mapping')
    for name, value in [('bindings', bindings), ('offsets', offsets), ('contracts', contracts)]:
        if not isinstance(value, dict) or set(value) != set(entries):
            raise NativeError(f'{name} must have exactly the selected entry keys')
    model = text.parse_gta_advance(source)
    slots = {s.slot_id: s for s in model.slots}
    selected, used = {}, set()
    view = runtime.read_pack(pack)
    for key, value in entries.items():
        if not isinstance(key, str) or not isinstance(value, str):
            raise NativeError('entry keys and values must be strings')
        binding = bindings[key]
        if not isinstance(binding, dict) or set(binding) != {'slot_id', 'word_offset', 'source_text_sha256'}:
            raise NativeError(f'{key}: malformed source binding')
        slot = slots.get(binding['slot_id'])
        if slot is None or slot.lang != 0 or key != f'{slot.container}/{slot.slot_id}':
            raise NativeError(f'{key}: not a canonical English slot')
        if slot.slot_id in used:
            raise NativeError(f'{key}: duplicate slot binding')
        used.add(slot.slot_id)
        word = binding['word_offset']
        if isinstance(word, bool) or word != slot.word_off:
            raise NativeError(f'{key}: pointer-word binding differs')
        if binding['source_text_sha256'] != _digest(model.strings[slot.ptr]):
            raise NativeError(f'{key}: source text digest differs')
        off = offsets[key]
        if isinstance(off, bool) or not isinstance(off, int) or not view['text_offset'] <= off < view['text_offset'] + view['text_length']:
            raise NativeError(f'{key}: packed offset outside text interval')
        encoded = codec.encode_text(value, row_id=key)
        if pack[off:off + len(encoded)] != encoded:
            raise NativeError(f'{key}: packed value differs from exact entry')
        selected[key] = slot
    return model, selected


PAGED_KINDS = frozenset(layout.KINDS)
PAGED_FIELDS = {'source_sha256', 'slot_id', 'evidence', 'kind'}
#: One-cell-per-glyph consumers: the legacy tilemap writer 0x08004A5C and the
#: zone pager 0x0802AC6C. Their native hooks lay one 8x8 cell per ASCII or
#: Hangul token and fault (never truncate) past a measured cell count, so the
#: admission check is the same token count the hook performs.
CELL_KINDS = {'tilemap': 32, 'pager': 16}
CELL_FIELDS = {'source_sha256', 'slot_id', 'evidence', 'kind', 'cells'}


def _cell_count(value):
    """Cells the tilemap/pager hooks draw for `value`: one per non-control token."""
    raw = codec.encode_text(value)
    n, i = 0, 0
    while i < len(raw):
        b = raw[i]
        if b == 0:
            break
        if b == 0x40 and i + 1 < len(raw) and raw[i + 1] in (0x30, 0x38, 0x39):
            i += 2
            continue
        if b < 0x20:
            return None
        i += 2 if b >= 0x80 else 1
        n += 1
    return n


def _cell_finding(key, value, route):
    prefix = f'{key}: '
    if set(route) != CELL_FIELDS:
        return prefix + 'missing or unknown cell consumer fields'
    if route['source_sha256'] != text.SOURCE_SHA256 or route['slot_id'] != key.split('/', 1)[1]:
        return prefix + 'consumer source binding differs'
    evidence = route['evidence']
    if not isinstance(evidence, list) or not evidence or any(not isinstance(e, str) or not e.strip() for e in evidence):
        return prefix + 'missing consumer evidence references'
    cells = route['cells']
    if isinstance(cells, bool) or not isinstance(cells, int) or not 1 <= cells <= CELL_KINDS[route['kind']]:
        return prefix + 'invalid measured cell count'
    if '%' in value:
        return prefix + f"{route['kind']} does not admit runtime substitutions"
    need = _cell_count(value)
    if need is None:
        return prefix + f"{route['kind']} does not admit line breaks or controls"
    if need > cells:
        return prefix + f"{route['kind']} needs {need} cells, measured {cells}"
    return None


def _paged_finding(session, key, route, offsets):
    prefix = f'{key}: '
    if set(route) != PAGED_FIELDS:
        return prefix + 'missing or unknown paged consumer fields'
    if route['source_sha256'] != text.SOURCE_SHA256 or route['slot_id'] != key.split('/', 1)[1]:
        return prefix + 'consumer source binding differs'
    evidence = route['evidence']
    if not isinstance(evidence, list) or not evidence or any(not isinstance(e, str) or not e.strip() for e in evidence):
        return prefix + 'missing consumer evidence references'
    if offsets is None or key not in offsets:
        return prefix + 'paged validation needs the packed text offset'
    try:
        result = session.validate(route['kind'], offsets[key])
    except layout.LayoutError as exc:
        return prefix + str(exc)
    if not result.valid:
        return prefix + f"{route['kind']} layout {result.status}: {result.fault or result.domain}"
    return None


def _admission(source, entries, contracts, pack, offsets=None):
    font = metrics.GtaMetrics(metrics.SourceFacts.from_rom(source), pack)
    with layout.NativeLayoutSession(source, pack) as session:
        return tuple(_route_findings(font, session, entries, contracts, offsets))


def _route_findings(font, session, entries, contracts, offsets):
    unresolved = []
    for key, value in entries.items():
        routes = contracts[key]
        if not isinstance(routes, list) or not routes:
            unresolved.append(f'{key}: no consumer contract')
            continue
        for route in routes:
            prefix = f'{key}: '
            if not isinstance(route, dict):
                unresolved.append(prefix + 'consumer contract is not an object')
                continue
            if route.get('kind') in PAGED_KINDS:
                finding = _paged_finding(session, key, route, offsets)
                if finding:
                    unresolved.append(finding)
                continue
            if route.get('kind') in CELL_KINDS:
                finding = _cell_finding(key, value, route)
                if finding:
                    unresolved.append(finding)
                continue
            allowed = {'source_sha256', 'slot_id', 'evidence', 'kind', 'font', 'x', 'y', 'alignment', 'width_px'}
            if set(route) != allowed:
                unresolved.append(prefix + 'missing or unknown consumer fields')
                continue
            if route['source_sha256'] != text.SOURCE_SHA256 or route['slot_id'] != key.split('/', 1)[1]:
                unresolved.append(prefix + 'consumer source binding differs')
                continue
            evidence = route['evidence']
            if not isinstance(evidence, list) or not evidence or any(not isinstance(e, str) or not e.strip() for e in evidence):
                unresolved.append(prefix + 'missing consumer evidence references')
                continue
            if route['kind'] != 'direct':
                unresolved.append(prefix + f"native planner not bound for {route['kind']!r}")
                continue
            mode, align = route['font'], route['alignment']
            x, y, width = route['x'], route['y'], route['width_px']
            if mode not in ('small', 'large') or align not in ('left', 'center', 'right'):
                unresolved.append(prefix + 'unsupported direct font/alignment')
                continue
            if any(not isinstance(n, int) or isinstance(n, bool) for n in (x, y, width)) or not 1 <= width <= 240:
                unresolved.append(prefix + 'invalid measured geometry')
                continue
            left = x if align == 'left' else x - width if align == 'right' else x - width // 2
            if left < 0 or left + width > 240 or y < 0 or y + (8 if mode == 'small' else 16) > 160:
                unresolved.append(prefix + 'measured region leaves the screen')
                continue
            if key.startswith('credits/') and (mode, x, align, width) != ('large', 8, 'left', 232):
                unresolved.append(prefix + 'credits contract differs from measured x8/232px')
                continue
            if any(ord(ch) < 32 or ord(ch) == 127 for ch in value) or re.search(r'@[0-9]|%[0-9A-Z]', value):
                unresolved.append(prefix + 'direct single-line contract does not admit controls/substitutions')
                continue
            try:
                actual = font.consumer_width(value, mode)
            except ValueError as exc:
                unresolved.append(prefix + str(exc))
                continue
            if actual > width:
                unresolved.append(prefix + f'direct width {actual} exceeds measured {width}')
    return unresolved


def _decode_preparation(prep):
    for field in ('source', 'entries', 'bindings', 'offsets', 'contracts', 'pack', 'payload', 'symbols'):
        data = getattr(prep, field if field in ('source', 'pack', 'payload') else field + '_json')
        if _digest(data) != getattr(prep, field + '_sha256'):
            raise NativeError(f'prepared {field} changed')
    entries, bindings, offsets, contracts, symbols = (
        json.loads(getattr(prep, name + '_json'))
        for name in ('entries', 'bindings', 'offsets', 'contracts', 'symbols'))
    model, selected = _validate_inputs(prep.source, entries, bindings, prep.pack, offsets, contracts)
    return entries, bindings, offsets, contracts, symbols, model, selected


def _recipe(source, selected, offsets, pack, payload, symbols):
    # The payload lives in the zero lease inside the original 16 MiB image, so
    # the output keeps the cart size and the EEPROM save window (0x0D000000
    # answers EEPROM only while the ROM is <= 16 MiB on hardware/flash carts).
    base = text.BUS_BASE + runtime.LEASE_START
    if not payload or len(payload) > runtime.LEASE_END - runtime.LEASE_START:
        raise NativeError('invalid prepared payload size')
    if any(source[runtime.LEASE_START:runtime.LEASE_END]):
        raise NativeError('native lease no longer has its exact zero precondition')
    pack_start = symbols.get('gta_font_pack')
    pack_end = symbols.get('gta_font_pack_end')
    if not isinstance(pack_start, int) or pack_end != pack_start + len(pack) or not base <= pack_start <= pack_end <= base + len(payload):
        raise NativeError('linked pack symbols leave payload')
    if payload[pack_start-base:pack_end-base] != pack:
        raise NativeError('linked pack differs')
    runtime.validate_briefing_metadata(payload, base, symbols)
    hooks = runtime.HOOKS + (runtime.DIALOGUE_HOOK, runtime.HUD_HOOK, runtime.TILEMAP_HOOK,
                             runtime.PAGER_HOOK, runtime.PACKAGE_HOOK) + runtime.BRIEFING_HOOKS
    writes = []
    for off, symbol, original in hooks:
        if source[off:off+len(original)] != original:
            raise NativeError(f'hook precondition differs: {symbol}')
        target = symbols.get(symbol)
        if not isinstance(target, int) or not base <= target < base + len(payload):
            raise NativeError(f'hook target leaves payload: {symbol}')
        writes.append((off, runtime.hook_bytes(target, len(original)), symbol))
    runtime.check_frame_preconditions(source, runtime.BRIEFING_FRAME_PATCHES)
    for off, _original, patched, name in runtime.BRIEFING_FRAME_PATCHES:
        writes.append((off, patched, name))
    for key, slot in selected.items():
        writes.append((slot.word_off, struct.pack('<I', pack_start + offsets[key]), key))
    writes.append((runtime.LEASE_START, bytes(payload), 'gta-native-localization'))
    plan = ew.plan_from_writes(source, [(o, len(b), owner) for o, b, owner in writes],
                              [(0, 0xC0, 'GBA header'),
                               (runtime.ORIGINAL_TAIL_START, runtime.LEASE_START-runtime.ORIGINAL_TAIL_START,
                                'original tail before the lease (libc fields and guard)')])
    findings = plan.verify_source(source)
    if findings:
        raise NativeError(str([f.as_dict() for f in findings]))
    return tuple(writes), plan


def prepare_native(rom, entries, *, slot_bindings, pack, text_offsets,
                   consumer_contracts, out_dir, toolchain=runtime.DEFAULT_TOOLCHAIN):
    source, pack = bytes(rom), bytes(pack)
    # Freeze caller-owned mappings before any compiler invocation.
    blobs = [_json(x) for x in (entries, slot_bindings, text_offsets, consumer_contracts)]
    entries, bindings, offsets, contracts = map(json.loads, blobs)
    _model, selected = _validate_inputs(source, entries, bindings, pack, offsets, contracts)
    compiled = runtime.compile_payload(pack, out_dir, runtime.LEASE_START, runtime.LEASE_END,
                                       dialogue=True, hud=True, briefing=True, tilemap=True,
                                       toolchain=toolchain)
    payload, symbols = compiled['payload'], compiled['symbols']
    _recipe(source, selected, offsets, pack, payload, symbols)
    symbols_blob = _json(symbols)
    data = (source, *blobs, pack, payload, symbols_blob)
    return NativePreparation(*data, *(_digest(value) for value in data))


def native_admission_findings(prep):
    entries, _bindings, offsets, contracts, _symbols, _model, _selected = _decode_preparation(prep)
    return _admission(prep.source, entries, contracts, prep.pack, offsets)


def require_native_admission(prep):
    findings = native_admission_findings(prep)
    if findings:
        raise NativeError('native admission unresolved: ' + '; '.join(findings))


def native_write_plan(prep):
    require_native_admission(prep)
    _entries, _bindings, offsets, _contracts, symbols, _model, selected = _decode_preparation(prep)
    return _recipe(prep.source, selected, offsets, prep.pack, prep.payload, symbols)[1]


def apply_native(rom, prep):
    source = bytes(rom)
    if source != prep.source:
        raise NativeError('source differs from prepared pristine input')
    require_native_admission(prep)
    entries, _bindings, offsets, _contracts, symbols, _model, selected = _decode_preparation(prep)
    writes, plan = _recipe(source, selected, offsets, prep.pack, prep.payload, symbols)
    result = bytearray(source)
    for off, data, _owner in writes:
        result[off:off+len(data)] = data
    output = bytes(result)
    findings = plan.verify(source, output)
    if findings:
        raise NativeError(str([f.as_dict() for f in findings]))
    problems = verify_native(output, entries, prep)
    if problems:
        raise NativeError('; '.join(problems))
    return output


def verify_native(output, entries, prep):
    expected, _bindings, offsets, _contracts, symbols, original, selected = _decode_preparation(prep)
    if _json(entries) != prep.entries_json:
        raise NativeError('verification entries differ from prepared entries')
    writes, plan = _recipe(prep.source, selected, offsets, prep.pack, prep.payload, symbols)
    findings = [f.detail for f in plan.verify(prep.source, output)]
    for off, data, owner in writes:
        if output[off:off+len(data)] != data:
            findings.append(f'prepared write differs: {owner}')
    if findings:
        return findings
    parsed = text.parse_gta_advance_output(output, text.SOURCE_SIZE)
    before = {s.slot_id: original.strings[s.ptr] for s in original.slots}
    chosen = {s.slot_id: key for key, s in selected.items()}
    if {s.slot_id for s in parsed.slots} != set(before):
        findings.append('slot census differs')
    for slot in parsed.slots:
        if slot.slot_id in chosen:
            key = chosen[slot.slot_id]
            actual = runtime.read_slot_text(output, slot, symbols['gta_font_pack_end']-text.BUS_BASE)
            if actual != expected[key]:
                findings.append(f'readback differs: {key}')
        elif parsed.strings[slot.ptr] != before[slot.slot_id]:
            findings.append(f'unassigned slot differs: {slot.slot_id}')
    if [(s.slot_id, s.word_off) for s in parsed.null_words] != [(s.slot_id, s.word_off) for s in original.null_words]:
        findings.append('NULL word census differs')
    return findings
