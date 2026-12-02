"""Tests for the GTA Advance script action-row reader (`gta_scripts`).

Synthetic images build a root with sibling arrays 2 and 4 through the
`gta_text` parsers, then place 20-byte rows and prove: seven-slot arity and
argc 8 refusal, truncation, alignment, null/count pairing, bad callback
pointers, literal vs variable operands, preserved unused operands, shared
(aliased) arrays, operator rows, out-of-range dialogue ids, source mismatch,
deterministic serialization and union bookkeeping. The corpus case runs only
when the pristine image is on this host and asserts the measured counts as
assertions against evidence; it writes nothing.

Run: python3 tests/test_gta_scripts.py
"""
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch.platforms.gba import gta_scripts as gs  # noqa: E402
from hanpatch.platforms.gba import gta_text as gt  # noqa: E402

PASS, FAIL, SKIP = [], [], []
CORPUS = '/mnt/ssd256/projects/gta-advance-kr/source/pristine.gba'

CB_A = 0x08001001  # inside CODE_WINDOW, odd
CB_B = 0x08002001
CB_ID2 = 0x08003001
CB_PLAIN = 0x08004001  # not under any contract
CONTRACTS = (
    gs.CallbackContract(CB_A, 0, 'portrait', 'test a', 'synthetic'),
    gs.CallbackContract(CB_B, 0, 'non-bubble', 'test b', 'synthetic'),
    gs.CallbackContract(CB_ID2, 2, 'mission-text', 'test c', 'synthetic'),
)


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


def skip(name, why):
    SKIP.append(name)
    print('  skip ' + name + ' (' + why + ')')


def raises(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc:
        return True
    except Exception:
        return False
    return False


def u32(v):
    return struct.pack('<I', v)


def row(callback, argc, *slots):
    slots = list(slots) + [0] * (gs.ROW_SLOTS - len(slots))
    return struct.pack('<IH7H', callback, argc, *slots)


class Image:
    """Root at 0x800 with array 0 (2 dialogue rows), sibling 2 and sibling 4."""

    ROOT = 0x800
    DIR = 0x900
    PAIRS = 0xA00
    SIB2 = 0xC00  # 2 records x 28
    SIB4 = 0xD00  # 3 records x 32
    ROWS = 0x2000  # test places rows here

    def __init__(self, size=0x4000, pool=0x1000):
        self.rom = bytearray(size)
        self.cursor = pool
        self.ptrs = {}

    def string(self, raw):
        if raw in self.ptrs:
            return self.ptrs[raw]
        off = self.cursor
        self.rom[off:off + len(raw) + 1] = raw + b'\0'
        self.cursor = off + len(raw) + 1 + (-(off + len(raw) + 1)) % 4
        self.ptrs[raw] = gt.BUS_BASE + off
        return self.ptrs[raw]

    def words(self, off, values):
        for i, v in enumerate(values):
            self.rom[off + i * 4:off + i * 4 + 4] = u32(v)

    def build(self, sib2, sib4, dialogue_rows=3):
        """`sib2` = [(count, ptr)], `sib4` = [(count, ptr, cond_ptr)]; returns text model."""
        for i in range(dialogue_rows):
            pairs = self.PAIRS + i * 40
            s = self.string(b'LINE%d' % i)
            for lang in range(5):
                self.words(pairs + lang * 8, [lang, s])
            self.words(self.DIR + i * 12, [self.string(b'text_%d' % i), 5, gt.BUS_BASE + pairs])
        self.words(self.ROOT, [dialogue_rows, 0, len(sib2), 0, len(sib4 or [0]), 0])
        self.words(self.ROOT + 0x18, [gt.BUS_BASE + self.DIR, 0, gt.BUS_BASE + self.SIB2, 0,
                                      gt.BUS_BASE + self.SIB4, 0])
        for k, (count, ptr) in enumerate(sib2):
            off = self.SIB2 + k * 28
            self.words(off, [self.string(b'cmd%d' % k), count << 16, 0xAAAAAAAA, ptr,
                             0xBBBBBBBB, 0xCCCCCCCC, 0xDDDDDDDD])
        sib4 = sib4 or [(0, 0, 0)]  # gta_text refuses an empty sibling array
        for k, (count, ptr, cond) in enumerate(sib4):
            off = self.SIB4 + k * 32
            self.words(off, [self.string(b'e_%d' % k), count << 24 | 0x00010101, 0x11111111,
                             0x22222222, 0x33333333, ptr, cond, 0x44444444])
        lay = gt.DialogueLayout(root_off=self.ROOT)
        m = gt.parse_dialogue_directory(self.rom, lay)
        gt.parse_sibling_directories(self.rom, lay, (gt.SiblingLayout(2, 28),
                                                     gt.SiblingLayout(4, 32)), model=m)
        return m

    def put_rows(self, off, rows):
        data = b''.join(rows)
        self.rom[off:off + len(data)] = data
        return gt.BUS_BASE + off


def basic_image():
    img = Image()
    r = img.ROWS
    a = img.put_rows(r, [row(CB_A, 1, 0), row(CB_A, 1, 2), row(CB_PLAIN, 0, 0, 0x1234)])
    b = img.put_rows(r + 0x100, [row(CB_ID2, 3, 7, 0x8001, 1), row(CB_B, 1, 0x8005)])
    c = img.put_rows(r + 0x200, [row(CB_A, 1, 1)])
    m = img.build(sib2=[(3, a), (0, 0)], sib4=[(2, b, 0), (1, c, 0x08000010), (1, c, 0)])
    return img, m


def test_parse():
    img, t = basic_image()
    m = gs.parse_script_actions(img.rom, t)
    c = m.counts()
    case('parse: three arrays, six rows, one alias between sibling-4 records',
         c['arrays'] == 3 and c['rows'] == 6 and c['aliased_arrays'] == 1
         and m.aliases()[img.ROWS + 0x200] == [('event', 4, 1), ('event', 4, 2)])
    case('parse: zero-count records bind to None and are counted',
         m.bindings[('command', 1)] is None and c['populations']['command']['empty_records'] == 1
         and c['populations']['event']['arrays'] == 2)
    r0 = m.arrays[img.ROWS].rows[2]
    case('parse: unused operand halfwords preserved verbatim, not forced to zero',
         r0.argc == 0 and r0.operands == () and r0.unused[1] == 0x1234
         and r0.raw == row(CB_PLAIN, 0, 0, 0x1234) and c['rows_with_nonzero_unused'] == 1)
    r1 = m.arrays[img.ROWS + 0x100].rows[0]
    case('parse: literal vs variable operands decoded, raw kept',
         [o.as_dict() for o in r1.operands] == [{'kind': 'literal', 'value': 7},
                                               {'kind': 'variable', 'value': 1},
                                               {'kind': 'literal', 'value': 1}]
         and r1.slots[1].raw == 0x8001 and c['variable_operand_rows'] == 2)
    case('parse: seven encoded slots per row, argc histogram and max',
         all(len(r.slots) == 7 for _, r in m.action_rows())
         and c['argc_histogram'] == {'0': 1, '1': 4, '3': 1} and c['max_argc'] == 3)
    case('parse: by_callback returns rows in offset order',
         [r.row_off for _, r in m.by_callback(CB_A)]
         == [img.ROWS, img.ROWS + 20, img.ROWS + 0x200])
    case('parse: roundtrip identity through Span/apply_spans, one span per row',
         gs.roundtrip(img.rom, m) == 6 and gt.roundtrip(img.rom, t) > 0)
    owners = [sp.owner for sp in m.spans()]
    case('parse: span owners name array and row',
         owners[0] == 'act:0x%06X:0' % img.ROWS and 'act:0x%06X:0' % (img.ROWS + 0x200) in owners)
    case('parse: rows digest is stable',
         gs.rows_sha256(m) == hashlib.sha256(b''.join(r.raw for _, r in m.rows())).hexdigest())


def test_arity():
    img = Image()
    img.put_rows(img.ROWS, [row(CB_A, 7, 1, 2, 3, 4, 5, 6, 7)])
    t = img.build(sib2=[(1, gt.BUS_BASE + img.ROWS)], sib4=[])
    m = gs.parse_script_actions(img.rom, t)
    r = m.arrays[img.ROWS].rows[0]
    case('arity: argc 7 fills every encoded slot',
         r.argc == 7 and [o.value for o in r.operands] == [1, 2, 3, 4, 5, 6, 7] and r.unused == ())
    img.rom[img.ROWS + 4:img.ROWS + 6] = struct.pack('<H', 8)
    case('arity: argc 8 refused (dispatcher overread is not an encoding)',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    case('arity: contract operand index must be < 7',
         raises(gs.GtaScriptError, gs.CallbackContract, CB_A, 7, 'x', 'x', 'x'))


def test_refusals():
    def build(sib2, sib4, rows_at=None, rows=None):
        img = Image()
        if rows:
            img.put_rows(rows_at, rows)
        t = img.build(sib2=sib2, sib4=sib4)
        return img, t

    R = gt.BUS_BASE + Image.ROWS
    img, t = build([(1, 0)], [])
    case('refuse: nonzero count with NULL pointer',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(0, R)], [])
    case('refuse: zero count with non-NULL pointer',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R + 2)], [], Image.ROWS, [row(CB_A, 0)])
    case('refuse: unaligned array pointer',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, gt.BUS_BASE + 0x8000)], [])
    case('refuse: array pointer outside the image',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(2, gt.BUS_BASE + 0x4000 - 20)], [], 0x4000 - 20, [row(CB_A, 0)])
    case('refuse: rows truncated by the image end',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R)], [], Image.ROWS, [row(0x08001000, 0)])
    case('refuse: even (ARM) callback pointer',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R)], [], Image.ROWS, [row(0x08D00001, 0)])
    case('refuse: callback outside the code window',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R)], [], Image.ROWS, [row(0, 0)])
    case('refuse: zero word0',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R)], [], Image.ROWS, [row(5, 0)])
    case('refuse: word0 5 is neither operator nor code',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R), (2, R)], [], Image.ROWS, [row(CB_A, 0), row(CB_A, 0)])
    case('refuse: shared pointer with differing counts',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R), (1, R + 20)], [], Image.ROWS, [row(CB_A, 0), row(CB_A, 0)])
    m = gs.parse_script_actions(img.rom, t)
    case('accept: adjacent arrays do not overlap',
         len(m.arrays) == 2 and gs.roundtrip(img.rom, m) == 2)
    img, t = build([(2, R), (1, R + 20)], [], Image.ROWS, [row(CB_A, 0), row(CB_A, 0)])
    case('refuse: array overlapping another array at a different offset',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, gt.BUS_BASE + Image.SIB2)], [])
    case('refuse: rows overlapping a root array',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t))
    img, t = build([(1, R)], [], Image.ROWS, [row(CB_A, 0)])
    case('refuse: image length disagreeing with the text model',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom + b'\0', t))
    case('refuse: population needing an unparsed sibling',
         raises(gs.GtaScriptError, gs.parse_script_actions, img.rom, t,
                (gs.ActionPopulation('x', 3, 0, 4),)))
    case('refuse: script model over a non-TextModel',
         raises(gs.GtaScriptError, gs.ScriptModel, object()))


def test_operators():
    img = Image()
    body = row(0, 0, 0xFFFF, 0xEEEE)[4:]
    rows = [u32(1) + body, u32(4) + body, row(CB_A, 1, 2)]
    img.put_rows(img.ROWS, rows)
    t = img.build(sib2=[(3, gt.BUS_BASE + img.ROWS)], sib4=[])
    m = gs.parse_script_actions(img.rom, t)
    c = m.counts()
    ops = [r for _, r in m.rows() if r.is_operator]
    case('operator: word0 1..4 kept as opaque operator rows, not given argc',
         c['operator_rows'] == 2 and c['action_rows'] == 1 and [o.op for o in ops] == [1, 4]
         and ops[0].raw == rows[0] and not hasattr(ops[0], 'argc'))
    case('operator: rows roundtrip verbatim', gs.roundtrip(img.rom, m) == 3)
    case('operator: excluded from callback queries', len(m.by_callback(CB_A)) == 1)


def test_attribution():
    img, t = basic_image()
    m = gs.parse_script_actions(img.rom, t)
    a = gs.attribute_dialogue(m, CONTRACTS)
    ka, kb, kc = (c.key for c in CONTRACTS)
    case('attr: literal ids per callback, shared arrays counted once',
         a.ids(ka) == {0, 1, 2} and a.ids(kb) == set() and a.ids(kc) == {1}
         and a.per_callback[ka]['rows'] == 3)
    case('attr: variable operand counted, unresolved',
         a.per_callback[kb]['variable_rows'] == 1 and a.per_callback[kb]['rows'] == 1)
    case('attr: overlaps, union and uncovered bookkeeping',
         a.overlaps() == {'%s&%s' % (ka, kc): [1]} and a.union() == {0, 1, 2}
         and a.uncovered() == set() and a.group_ids(CONTRACTS, 'portrait') == {0, 1, 2})
    rep = gs.serialize_attribution(a, m, CONTRACTS, source_sha256='abc')
    case('attr: slot keys bound to descriptor pairs blocks',
         rep['callbacks'][ka]['slot_keys'] == ['dlg:0x%06X' % (img.PAIRS + i * 40)
                                               for i in range(3)]
         and rep['uncovered_slot_keys'] == [] and rep['source_sha256'] == 'abc')
    s1 = gs.dumps(rep)
    s2 = gs.dumps(gs.serialize_attribution(gs.attribute_dialogue(m, CONTRACTS), m, CONTRACTS,
                                           source_sha256='abc'))
    case('attr: serialization deterministic and corpus-free',
         s1 == s2 and b'LINE0' not in s1.encode() and 'row_offsets' in s1)
    img2 = Image()
    img2.put_rows(img2.ROWS, [row(CB_A, 1, 3)])
    t2 = img2.build(sib2=[(1, gt.BUS_BASE + img2.ROWS)], sib4=[])
    m2 = gs.parse_script_actions(img2.rom, t2)
    case('attr: literal id outside the directory refused',
         raises(gs.GtaScriptError, gs.attribute_dialogue, m2, CONTRACTS))
    img3 = Image()
    img3.put_rows(img3.ROWS, [row(CB_ID2, 2, 0, 0)])
    t3 = img3.build(sib2=[(1, gt.BUS_BASE + img3.ROWS)], sib4=[])
    m3 = gs.parse_script_actions(img3.rom, t3)
    case('attr: row lacking the contracted operand refused',
         raises(gs.GtaScriptError, gs.attribute_dialogue, m3, CONTRACTS))
    case('attr: duplicate contract refused',
         raises(gs.GtaScriptError, gs.attribute_dialogue, m, CONTRACTS + CONTRACTS[:1]))
    case('attr: uncovered ids reported',
         gs.attribute_dialogue(m, CONTRACTS[1:]).uncovered() == {0, 2})


def test_repack_refusals():
    img, t = basic_image()
    m = gs.parse_script_actions(img.rom, t)
    r = m.arrays[img.ROWS].rows[0]
    r.slots = (gs.Operand(9),) + r.slots[1:]
    case('repack: decoded fields disagreeing with raw bytes refused',
         raises(gs.GtaScriptError, m.spans))
    m = gs.parse_script_actions(img.rom, t)
    m.arrays[img.ROWS].owners = []
    case('repack: unowned array refused', raises(gs.GtaScriptError, m.spans))
    m = gs.parse_script_actions(img.rom, t)
    t.siblings[2].records[0].body = bytes(t.siblings[2].records[0].body[:8]) + u32(0) \
        + bytes(t.siblings[2].records[0].body[12:])
    case('repack: record words disagreeing with the bound array refused',
         raises(gs.GtaScriptError, m.spans))


def test_source_binding():
    img, t = basic_image()
    case('source: strict hash refuses a synthetic image',
         raises(gt.GtaTextError, gs.parse_gta_advance_scripts, bytes(img.rom)))
    fake = bytearray(gt.SOURCE_SIZE)
    fake[0xA0:0xB2] = gt.SOURCE_TITLE + gt.SOURCE_CODE + gt.SOURCE_MAKER
    case('source: right header, wrong bytes refused with hash on',
         raises(gt.GtaTextError, gs.parse_gta_advance_scripts, bytes(fake)))
    case('source: populations bound to gta_text siblings 2 and 4 at the measured fields',
         [(p.sibling, p.count_byte, p.pointer_at) for p in gs.GTA_ADVANCE_POPULATIONS]
         == [(2, 2, 12), (4, 3, 20)]
         and {p.sibling for p in gs.GTA_ADVANCE_POPULATIONS}
         <= {s.index for s in gt.GTA_ADVANCE_SIBLINGS})
    case('source: contracts name the five measured callbacks and operands',
         [(c.callback, c.id_operand) for c in gs.GTA_ADVANCE_DIALOGUE_CONTRACTS]
         == [(0x08063A89, 0), (0x08063A99, 0), (0x0805B295, 0), (0x08058141, 0),
             (0x08058001, 2)]
         and all(gs.is_code_pointer(c.callback) for c in gs.GTA_ADVANCE_DIALOGUE_CONTRACTS))


def test_corpus():
    if not os.path.exists(CORPUS):
        skip('corpus: measured source', 'no pristine image on this host')
        return
    with open(CORPUS, 'rb') as fh:
        rom = fh.read()
    if hashlib.sha256(rom).hexdigest() != gt.SOURCE_SHA256:
        skip('corpus: measured source', 'image is not the measured revision')
        return
    t, m = gs.parse_gta_advance_scripts(rom)
    c = m.counts()
    # work/script-row-capacity.json
    case('corpus: 9561 unique rows, argc histogram 2332/3720/2220/1289, max 3',
         c['rows'] == 9561 and c['argc_histogram'] == {'0': 2332, '1': 3720, '2': 2220,
                                                        '3': 1289} and c['max_argc'] == 3)
    case('corpus: no operator rows, no aliases, no nonzero unused halfwords observed',
         c['operator_rows'] == 0 and c['aliased_arrays'] == 0
         and c['rows_with_nonzero_unused'] == 0)
    case('corpus: 228 command records, 1130 event records',
         c['populations']['command']['records'] == 228
         and c['populations']['event']['records'] == 1130)
    case('corpus: identity roundtrip of every row and of the text model',
         gs.roundtrip(rom, m) == 9561 and gt.roundtrip(rom, t) > 0)
    a = gs.attribute_dialogue(m)
    rep = gs.serialize_attribution(a, m, source_sha256=gt.SOURCE_SHA256)
    # work/script-operand-semantics.json consumer_scope
    case('corpus: 335 portrait rows over 309 ids, all literal',
         rep['groups']['portrait']['rows'] == 335 and rep['groups']['portrait']['unique_ids'] == 309
         and rep['callbacks']['0x08063A89']['variable_rows'] == 0
         and rep['callbacks']['0x08063A99']['variable_rows'] == 0)
    case('corpus: 0x805B295 288/227, 0x8058141 89/86, 0x8058001 600/525',
         (rep['callbacks']['0x0805B295']['rows'], rep['callbacks']['0x0805B295']['unique_ids'])
         == (288, 227)
         and (rep['callbacks']['0x08058141']['rows'],
              rep['callbacks']['0x08058141']['unique_ids']) == (89, 86)
         and (rep['callbacks']['0x08058001']['rows'],
              rep['callbacks']['0x08058001']['unique_ids']) == (600, 525))
    case('corpus: union 1093 of 1156, 63 uncovered',
         rep['union_unique_ids'] == 1093 and len(rep['uncovered_ids']) == 63
         and rep['table_size'] == 1156)
    case('corpus: known ids 94/95 are portrait literals',
         {94, 95} <= a.group_ids(gs.GTA_ADVANCE_DIALOGUE_CONTRACTS, 'portrait'))
    case('corpus: report carries no string payload',
         all(t.text('dlg:0x%06X:0' % t.descriptors[i].pairs_off) not in gs.dumps(rep).encode()
             for i in (0, 94) if t.text('dlg:0x%06X:0' % t.descriptors[i].pairs_off)))


if __name__ == '__main__':
    for fn in [test_parse, test_arity, test_refusals, test_operators, test_attribution,
               test_repack_refusals, test_source_binding, test_corpus]:
        print(fn.__name__)
        fn()
    print('\n%d passed, %d failed, %d skipped' % (len(PASS), len(FAIL), len(SKIP)))
    sys.exit(1 if FAIL else 0)
