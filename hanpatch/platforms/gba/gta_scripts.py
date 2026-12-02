"""GTA Advance (GBA, `BGTE`) - bounded reader for the two script action-row populations.

This module reads exactly two things the interpreter at `0x08052C80`
(`work/script-operand-semantics.asm`) is proven to consume, and nothing else:

Root sibling 2 (`gta_text.GTA_ADVANCE_SIBLINGS`, 228 records x 28 bytes)::

    +0   u32 label_ptr          ; parsed by gta_text
    +4   u32 flags              ; byte 2 = count of callback rows
    +12  u32 rows_ptr           ; -> count x 20-byte rows, NULL when count == 0
    other words                 ; opaque (references, condition data)

Root sibling 4 (1130 records x 32 bytes)::

    +0   u32 label_ptr
    +4   u32 flags              ; ONLY byte 3 = count of action rows
    +20  u32 rows_ptr           ; -> count x 20-byte rows, NULL when count == 0
    +24  u32 condition_ptr      ; NOT parsed here
    other words                 ; opaque

Row, 20 bytes (`0x08052D88 ldrh r6,[r4,#4]`, args from `r4+6` step 2)::

    +0   u32 word0     ; 1..4 = condition-stack operator (opaque body here),
                       ; otherwise a Thumb callback pointer (odd, in the code window)
    +4   u16 argc      ; 0..7 - the row physically holds seven encoded halfwords
    +6   u16 slot[7]   ; slot < 0x8000 literal, else variable index slot - 0x8000

The original dispatcher has a `cmp argc,#8` branch whose eighth operand would
be read from offset 20, outside the row; that is not an admitted encoding, so
`argc > 7` is refused. Measured on the source, the maximum argc is 3 and no
row carries a nonzero halfword past `argc`; both are *observations*, not
constraints - unused halfwords are preserved verbatim, never forced to zero.

Callback contracts (`work/script-operand-semantics.json`) name which operand
of which callback is a dialogue-directory id: `0x08063A89`/`0x08063A99` (bubble
portrait, arg0, tail left/right), `0x0805B295` (non-bubble, arg0), `0x08058141`
(non-bubble, arg0), `0x08058001` (mission text, arg2). `attribute_dialogue`
binds literal ids to `gta_text` descriptors, keeps variable references
unresolved, and reports per-callback sets, overlaps, union and uncovered ids.
It makes no claim of exclusivity, reachability or speaker identity.

Nothing here is a VM, a translation path, or an ownership admission: parsing
produces spans that `roundtrip()` proves reproduce the source byte for byte,
so a later adapter can show the rows were left untouched.
"""

import hashlib
import json
import struct

from . import gta_text as gt

ROW_SIZE = 20
ROW_SLOTS = 7
MAX_ARGC = ROW_SLOTS
VARIABLE_BIT = 0x8000
#: word0 values 1..4 are condition-stack operators, not callbacks (0x08052CE2..0x08052D0A).
OPERATOR_MAX = 4
#: Thumb code observed in the measured image: entry 0x080000C0, last instruction
#: at 0x0806FFFE (`work/native-code-window.asm`). A callback is an odd (Thumb)
#: pointer inside this half-open window.
CODE_WINDOW = (0x080000C0, 0x08070000)

_U32 = gt._U32
_ROW = struct.Struct('<IH7H')
assert _ROW.size == ROW_SIZE


class GtaScriptError(gt.GtaTextError):
    """Rows or records that do not fit the proven layout, or a model that cannot repack."""


# --------------------------------------------------------------------------
# layouts

class ActionPopulation:
    """Which sibling array, which flag byte counts rows, which word points at them."""

    __slots__ = ('name', 'sibling', 'count_byte', 'pointer_at')

    def __init__(self, name, sibling, count_byte, pointer_at):
        if not 0 <= count_byte < 4 or pointer_at < 4 or pointer_at % 4:
            raise GtaScriptError('population %s has an impossible field layout' % name)
        self.name = name
        self.sibling = sibling
        self.count_byte = count_byte
        self.pointer_at = pointer_at

    def fields(self, record):
        """(count, rows_ptr) from a `gta_text.SiblingRecord` body (body starts at +4)."""
        body = record.body
        if len(body) < self.pointer_at:
            raise GtaScriptError('%s record %d body is too short' % (self.name, record.index))
        count = body[self.count_byte]  # flags word is body[0:4]
        ptr = _U32.unpack_from(body, self.pointer_at - 4)[0]
        return count, ptr


#: Measured on gta_text.SOURCE_SHA256; see module docstring.
COMMAND_ROWS = ActionPopulation('command', sibling=2, count_byte=2, pointer_at=12)
EVENT_ACTIONS = ActionPopulation('event', sibling=4, count_byte=3, pointer_at=20)
GTA_ADVANCE_POPULATIONS = (COMMAND_ROWS, EVENT_ACTIONS)


class CallbackContract:
    """One callback whose operand `id_operand` is a dialogue-directory id."""

    __slots__ = ('callback', 'id_operand', 'group', 'meaning', 'evidence')

    def __init__(self, callback, id_operand, group, meaning, evidence):
        if not 0 <= id_operand < ROW_SLOTS:
            raise GtaScriptError('contract 0x%08X names operand %d' % (callback, id_operand))
        self.callback = callback
        self.id_operand = id_operand
        self.group = group
        self.meaning = meaning
        self.evidence = evidence

    @property
    def key(self):
        return '0x%08X' % self.callback


#: Measured on SOURCE_SHA256 (`work/script-operand-semantics.json`, callback_contracts
#: and consumer_scope). Speaker identity per portrait flag is NOT part of the contract.
GTA_ADVANCE_DIALOGUE_CONTRACTS = (
    CallbackContract(0x08063A89, 0, 'portrait',
                     'bubble dialogue, layout 25 (tail left)',
                     '0x8063A8A lsls/lsrs 16; movs r1,#0; bl 0x80634F0'),
    CallbackContract(0x08063A99, 0, 'portrait',
                     'bubble dialogue, layout 26 (tail right)',
                     '0x8063A9A lsls/lsrs 16; movs r1,#1; bl 0x80634F0'),
    CallbackContract(0x0805B295, 0, 'non-bubble',
                     'non-bubble reader of the dialogue table',
                     '0x805B296 id*12 + [0x8D49850+0x18]; bl 0x8007CB4'),
    CallbackContract(0x08058141, 0, 'non-bubble',
                     'non-bubble reader of the dialogue table',
                     '0x8030A04 check -> 0x8030784'),
    CallbackContract(0x08058001, 2, 'mission-text',
                     'mission text, id in the third operand',
                     '0x8063ACC/0x8063AFC'),
)


# --------------------------------------------------------------------------
# model

class Operand:
    """One encoded halfword: literal value or variable slot index; `raw` kept."""

    __slots__ = ('raw',)

    def __init__(self, raw):
        self.raw = raw

    @property
    def is_variable(self):
        return self.raw >= VARIABLE_BIT

    @property
    def value(self):
        return self.raw - VARIABLE_BIT if self.is_variable else self.raw

    def as_dict(self):
        return {'kind': 'variable' if self.is_variable else 'literal', 'value': self.value}

    def __repr__(self):
        return ('var[%d]' % self.value) if self.is_variable else ('%d' % self.raw)


class OperatorRow:
    """A row whose word0 is 1..4: condition-stack operator, body opaque and verbatim."""

    __slots__ = ('row_off', 'index', 'op', 'raw')

    def __init__(self, row_off, index, op, raw):
        self.row_off = row_off
        self.index = index
        self.op = op
        self.raw = bytes(raw)

    is_operator = True

    def __repr__(self):
        return 'OperatorRow(%d op=%d)' % (self.index, self.op)


class ActionRow:
    """A callback row: callback, argc, seven encoded slots, verbatim bytes."""

    __slots__ = ('row_off', 'index', 'callback', 'argc', 'slots', 'raw')

    def __init__(self, row_off, index, callback, argc, slots, raw):
        self.row_off = row_off
        self.index = index
        self.callback = callback
        self.argc = argc
        self.slots = tuple(slots)
        self.raw = bytes(raw)

    is_operator = False

    @property
    def operands(self):
        """The `argc` operands the dispatcher passes; the rest stay in `slots`."""
        return self.slots[:self.argc]

    @property
    def unused(self):
        return tuple(s.raw for s in self.slots[self.argc:])

    def __repr__(self):
        return 'ActionRow(%d 0x%08X %r)' % (self.index, self.callback, list(self.operands))


class ActionArray:
    """`count` rows at `array_off`, owned by one or more records (aliases)."""

    __slots__ = ('array_off', 'count', 'rows', 'owners')

    def __init__(self, array_off, count, rows):
        self.array_off = array_off
        self.count = count
        self.rows = rows
        #: [(population name, sibling index, record index), ...] in parse order.
        self.owners = []

    @property
    def end(self):
        return self.array_off + self.count * ROW_SIZE

    @property
    def ptr(self):
        return self.array_off + gt.BUS_BASE


class ScriptModel:
    """Every admitted action array of the measured populations, plus record bindings."""

    def __init__(self, text_model):
        if not isinstance(text_model, gt.TextModel):
            raise GtaScriptError('script model needs the gta_text model it extends')
        self.text = text_model
        self.rom_len = text_model.rom_len
        #: array_off -> ActionArray
        self.arrays = {}
        #: (population name, record index) -> array_off, or None for count == 0
        self.bindings = {}
        self.populations = ()

    # -- queries ----------------------------------------------------------

    def rows(self):
        for off in sorted(self.arrays):
            for r in self.arrays[off].rows:
                yield self.arrays[off], r

    def action_rows(self):
        return [(a, r) for a, r in self.rows() if not r.is_operator]

    def by_callback(self, callback):
        return [(a, r) for a, r in self.action_rows() if r.callback == callback]

    def aliases(self):
        return {off: list(a.owners) for off, a in self.arrays.items() if len(a.owners) > 1}

    def counts(self):
        acts = self.action_rows()
        argc_hist = {}
        for _, r in acts:
            argc_hist[r.argc] = argc_hist.get(r.argc, 0) + 1
        return {
            'populations': {p.name: {
                'records': sum(1 for k in self.bindings if k[0] == p.name),
                'empty_records': sum(1 for k, v in self.bindings.items()
                                     if k[0] == p.name and v is None),
                'arrays': len(set(v for k, v in self.bindings.items()
                                  if k[0] == p.name and v is not None)),
            } for p in self.populations},
            'arrays': len(self.arrays),
            'aliased_arrays': len(self.aliases()),
            'rows': sum(a.count for a in self.arrays.values()),
            'action_rows': len(acts),
            'operator_rows': sum(a.count for a in self.arrays.values()) - len(acts),
            'argc_histogram': {str(k): v for k, v in sorted(argc_hist.items())},
            'max_argc': max([r.argc for _, r in acts] or [0]),
            'distinct_callbacks': len(set(r.callback for _, r in acts)),
            'variable_operand_rows': sum(1 for _, r in acts
                                         if any(o.is_variable for o in r.operands)),
            'rows_with_nonzero_unused': sum(1 for _, r in acts if any(r.unused)),
        }

    # -- repack -----------------------------------------------------------

    def spans(self):
        """One span per row, verbatim. Record words live in gta_text's sibling spans."""
        out = []
        for off in sorted(self.arrays):
            a = self.arrays[off]
            if a.count != len(a.rows) or a.count == 0:
                raise GtaScriptError('array 0x%X count %d has %d rows' % (off, a.count, len(a.rows)))
            if off % 4 or off < 0 or a.end > self.rom_len:
                raise GtaScriptError('array 0x%X..0x%X is unaligned or past the image'
                                     % (off, a.end))
            if not a.owners:
                raise GtaScriptError('array 0x%X has no owning record' % off)
            for k, r in enumerate(a.rows):
                if r.index != k or r.row_off != off + k * ROW_SIZE or len(r.raw) != ROW_SIZE:
                    raise GtaScriptError('array 0x%X row %d is out of place' % (off, k))
                if not r.is_operator:
                    packed = _ROW.pack(r.callback, r.argc, *[s.raw for s in r.slots])
                    if packed != r.raw:
                        raise GtaScriptError('array 0x%X row %d fields disagree with bytes'
                                             % (off, k))
                out.append(gt.Span(r.row_off, r.raw, 'act:0x%06X:%d' % (off, k)))
        for a, b in zip(out, out[1:]):
            if b.offset < a.end:
                raise GtaScriptError('rows %s and %s overlap' % (a.owner, b.owner))
        # Record words (count byte, rows pointer) must agree with the text model's bodies.
        for (pname, index), off in self.bindings.items():
            pop = _population(self.populations, pname)
            rec = self.text.siblings[pop.sibling].records[index]
            count, ptr = pop.fields(rec)
            want = (0, None) if off is None else (self.arrays[off].count, off)
            got = (count, None if count == 0 else gt.rom_off(ptr, self.rom_len))
            if got != want:
                raise GtaScriptError('%s record %d words disagree with the bound array'
                                     % (pname, index))
        return out


def _population(pops, name):
    for p in pops:
        if p.name == name:
            return p
    raise GtaScriptError('unknown population %r' % name)


# --------------------------------------------------------------------------
# parser

def is_code_pointer(ptr, window=CODE_WINDOW):
    """An odd (Thumb) bus pointer inside the observed code window."""
    return window[0] <= ptr < window[1] and ptr & 1 == 1


def parse_rows(rom, array_off, count, window=CODE_WINDOW):
    """`count` 20-byte rows at `array_off`; refuses what the layout cannot hold."""
    if count == 0:
        raise GtaScriptError('array at 0x%X declares zero rows' % array_off)
    if array_off < 0 or array_off % 4:
        raise GtaScriptError('array at 0x%X is not word aligned' % array_off)
    if array_off + count * ROW_SIZE > len(rom):
        raise GtaScriptError('%d rows at 0x%X run past the image' % (count, array_off))
    rows = []
    for k in range(count):
        off = array_off + k * ROW_SIZE
        raw = bytes(rom[off:off + ROW_SIZE])
        word0 = _U32.unpack_from(raw)[0]
        if 1 <= word0 <= OPERATOR_MAX:
            rows.append(OperatorRow(off, k, word0, raw))
            continue
        fields = _ROW.unpack(raw)
        callback, argc = fields[0], fields[1]
        if not is_code_pointer(callback, window):
            raise GtaScriptError('row %d at 0x%X: word0 0x%08X is neither an operator '
                                 'nor a Thumb code pointer' % (k, off, callback))
        if argc > MAX_ARGC:
            raise GtaScriptError('row %d at 0x%X: argc %d exceeds the %d encoded slots'
                                 % (k, off, argc, ROW_SLOTS))
        rows.append(ActionRow(off, k, callback, argc, [Operand(h) for h in fields[2:]], raw))
    return rows


def parse_script_actions(rom, text_model, populations=GTA_ADVANCE_POPULATIONS,
                         window=CODE_WINDOW):
    """Bind every record of each population to its action array (or to none).

    Uses the sibling records already parsed into `text_model` (count byte and
    pointer word are read from the record body) rather than repeating root
    constants. Refuses: a population whose sibling is not in the model, a
    count of zero with a non-NULL pointer, a nonzero count with a NULL,
    unaligned or out-of-image pointer, rows overlapping the root arrays or
    another array at a different offset, two records sharing an array with
    different counts, and any row `parse_rows` refuses. Two records naming
    the same pointer with the same count share one `ActionArray` (alias).
    """
    if len(rom) != text_model.rom_len:
        raise GtaScriptError('image is %d bytes, model was parsed from %d'
                             % (len(rom), text_model.rom_len))
    model = ScriptModel(text_model)
    model.populations = tuple(populations)
    claimed = []
    lay = text_model.dialogue_layout
    if lay is not None:
        claimed.append((lay.root_off, lay.root_off + lay.descriptors_at + 4 * gt.ROOT_ARRAYS,
                        'root'))
        if text_model.descriptors:
            first = text_model.descriptors[0].row_off
            claimed.append((first, first + len(text_model.descriptors) * lay.row_size,
                            'array 0'))
    for arr in text_model.siblings.values():
        claimed.append((arr.array_off, arr.end, 'array %d' % arr.layout.index))
    for pop in populations:
        sib = text_model.siblings.get(pop.sibling)
        if sib is None:
            raise GtaScriptError('population %s needs sibling %d in the text model'
                                 % (pop.name, pop.sibling))
        for rec in sib.records:
            count, ptr = pop.fields(rec)
            where = '%s record %d (%r)' % (pop.name, rec.index, rec.label)
            if count == 0:
                if ptr != 0:
                    raise GtaScriptError('%s: zero rows but pointer 0x%08X' % (where, ptr))
                model.bindings[(pop.name, rec.index)] = None
                continue
            if ptr == 0:
                raise GtaScriptError('%s: %d rows but NULL pointer' % (where, count))
            off = gt.rom_off(ptr, len(rom))
            if off is None:
                raise GtaScriptError('%s: pointer 0x%08X is outside the image' % (where, ptr))
            have = model.arrays.get(off)
            if have is not None:
                if have.count != count:
                    raise GtaScriptError('%s: shares array 0x%X but declares %d rows, not %d'
                                         % (where, off, count, have.count))
            else:
                try:
                    rows = parse_rows(rom, off, count, window)
                except GtaScriptError as e:
                    raise GtaScriptError('%s: %s' % (where, e))
                end = off + count * ROW_SIZE
                for a, b, who in claimed:
                    if off < b and end > a:
                        raise GtaScriptError('%s: rows 0x%X..0x%X overlap %s'
                                             % (where, off, end, who))
                for other in model.arrays.values():
                    if off < other.end and end > other.array_off:
                        raise GtaScriptError('%s: rows 0x%X..0x%X overlap array 0x%X'
                                             % (where, off, end, other.array_off))
                have = ActionArray(off, count, rows)
                model.arrays[off] = have
            have.owners.append((pop.name, pop.sibling, rec.index))
            model.bindings[(pop.name, rec.index)] = off
    return model


# --------------------------------------------------------------------------
# dialogue attribution

class Attribution:
    """Per-callback dialogue-id sets bound to directory records; bookkeeping only."""

    def __init__(self, table_size):
        self.table_size = table_size
        #: callback key -> {'rows', 'literal_ids' set, 'variable_rows', 'row_offs'}
        self.per_callback = {}
        self.source_sha256 = None

    def ids(self, key):
        return self.per_callback[key]['literal_ids']

    def group_ids(self, contracts, group):
        out = set()
        for c in contracts:
            if c.group == group:
                out |= self.ids(c.key)
        return out

    def union(self):
        out = set()
        for v in self.per_callback.values():
            out |= v['literal_ids']
        return out

    def uncovered(self):
        return set(range(self.table_size)) - self.union()

    def overlaps(self):
        keys = sorted(self.per_callback)
        out = {}
        for i, a in enumerate(keys):
            for b in keys[i + 1:]:
                both = self.ids(a) & self.ids(b)
                if both:
                    out['%s&%s' % (a, b)] = sorted(both)
        return out


def attribute_dialogue(script_model, contracts=GTA_ADVANCE_DIALOGUE_CONTRACTS):
    """Bind literal id operands of each contracted callback to dialogue descriptors.

    A literal id must be `< len(text.descriptors)`; a larger literal is a
    contract violation and raises. A variable operand is counted, never
    resolved. The callback's row must carry the contracted operand (`argc >
    id_operand`) or the row is refused - the dispatcher would not pass it.
    """
    text = script_model.text
    n = len(text.descriptors)
    if n == 0:
        raise GtaScriptError('attribution needs the parsed dialogue directory')
    out = Attribution(n)
    seen = set()
    for c in contracts:
        if c.key in seen:
            raise GtaScriptError('contract %s listed twice' % c.key)
        seen.add(c.key)
        entry = {'rows': 0, 'literal_ids': set(), 'variable_rows': 0, 'row_offs': [],
                 'slot_keys': set()}
        for arr, row in script_model.by_callback(c.callback):
            if row.argc <= c.id_operand:
                raise GtaScriptError('row 0x%X calls %s with argc %d, contract needs operand %d'
                                     % (row.row_off, c.key, row.argc, c.id_operand))
            entry['rows'] += 1
            entry['row_offs'].append(row.row_off)
            op = row.slots[c.id_operand]
            if op.is_variable:
                entry['variable_rows'] += 1
                continue
            if op.value >= n:
                raise GtaScriptError('row 0x%X: %s id %d is outside the %d-row directory'
                                     % (row.row_off, c.key, op.value, n))
            entry['literal_ids'].add(op.value)
            entry['slot_keys'].add('dlg:0x%06X' % text.descriptors[op.value].pairs_off)
        entry['row_offs'].sort()
        out.per_callback[c.key] = entry
    return out


def serialize_attribution(attr, script_model, contracts=GTA_ADVANCE_DIALOGUE_CONTRACTS,
                          source_sha256=None):
    """Deterministic, corpus-free JSON dict: ids, slot keys, offsets, provenance."""
    text = script_model.text
    per = {}
    for c in contracts:
        e = attr.per_callback[c.key]
        per[c.key] = {
            'group': c.group,
            'id_operand': c.id_operand,
            'meaning': c.meaning,
            'evidence': c.evidence,
            'rows': e['rows'],
            'variable_rows': e['variable_rows'],
            'literal_ids': sorted(e['literal_ids']),
            'unique_ids': len(e['literal_ids']),
            'slot_keys': sorted(e['slot_keys']),
            'row_offsets': ['0x%06X' % o for o in e['row_offs']],
        }
    groups = sorted(set(c.group for c in contracts))
    union = attr.union()
    return {
        'source_sha256': source_sha256,
        'table_size': attr.table_size,
        'populations': [{'name': p.name, 'sibling': p.sibling, 'count_byte': p.count_byte,
                         'pointer_at': p.pointer_at} for p in script_model.populations],
        'counts': script_model.counts(),
        'callbacks': per,
        'groups': {g: {'ids': sorted(attr.group_ids(contracts, g)),
                       'unique_ids': len(attr.group_ids(contracts, g)),
                       'rows': sum(attr.per_callback[c.key]['rows']
                                   for c in contracts if c.group == g)} for g in groups},
        'overlaps': attr.overlaps(),
        'union_unique_ids': len(union),
        'uncovered_ids': sorted(attr.uncovered()),
        'uncovered_slot_keys': sorted('dlg:0x%06X' % text.descriptors[i].pairs_off
                                      for i in attr.uncovered()),
        'aliased_arrays': {'0x%06X' % off: owners
                           for off, owners in sorted(script_model.aliases().items())},
        'scope': ('literal id operands of five contracted callbacks in the sibling-2 command '
                  'rows and sibling-4 action rows; variable operands unresolved; no '
                  'exclusivity, reachability or speaker claim; condition programs unparsed'),
    }


def dumps(report):
    return json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False) + '\n'


# --------------------------------------------------------------------------
# source binding and roundtrip

def parse_gta_advance_scripts(rom, require_hash=True):
    """Source path: strict `gta_text.check_source`, both models."""
    text = gt.parse_gta_advance(rom, require_hash=require_hash)
    return text, parse_script_actions(rom, text)


def roundtrip(rom, script_model):
    """Prove the row spans reproduce `rom` byte for byte; returns spans checked."""
    spans = script_model.spans()
    for sp in spans:
        if bytes(rom[sp.offset:sp.end]) != sp.data:
            raise GtaScriptError('span %s at 0x%X does not reproduce the source'
                                 % (sp.owner, sp.offset))
    if gt.apply_spans(rom, spans) != bytes(rom):
        raise GtaScriptError('rebuilt image differs from the source')
    return len(spans)


def rows_sha256(script_model):
    """Digest of every admitted row in offset order (a cheap identity for reports)."""
    h = hashlib.sha256()
    for _, r in script_model.rows():
        h.update(r.raw)
    return h.hexdigest()
