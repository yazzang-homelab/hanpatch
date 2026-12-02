"""Tests for the GTA Advance BIOS run-length (`0x30`) stream owner.

Synthetic streams are built byte by byte so the strict decoder's refusals
(short/bad/zero header, output limit, truncation at every read point,
overrun on both command kinds), command bounds, byte identity of
serialize(decode(x)) and determinism of the encoder are proved without the
cartridge. The corpus cases run when the pristine image is on this host and
assert the two records the parent measured; they write nothing.

Run: python3 tests/test_gta_compression.py
"""
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch.platforms.gba import gta_compression as gc  # noqa: E402

PASS, FAIL, SKIP = [], [], []

CORPUS = '/mnt/ssd256/projects/gta-advance-kr/source/pristine.gba'


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


def skip(name, why):
    SKIP.append(name)
    print('  skip ' + name + ' (' + why + ')')


def reason_of(fn, *args, **kwargs):
    """The GtaCompressionError.reason `fn` raises, or None when it does not."""
    try:
        fn(*args, **kwargs)
    except gc.GtaCompressionError as e:
        return e.reason
    except Exception:
        return 'wrong-exception'
    return None


def raises(exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc:
        return True
    except Exception:
        return False
    return False


def header(n):
    return struct.pack('<I', 0x30 | (n << 8))


def run(count, byte):
    return bytes((0x80 | (count - 3), byte))


def lit(data):
    return bytes((len(data) - 1,)) + data


def test_header():
    case('header: too short', reason_of(gc.decode, b'\x30\x01\x00') == gc.R_SHORT_HEADER)
    case('header: bound cuts header', reason_of(gc.decode, header(1) + b'\x00\x00', 0, 3)
         == gc.R_SHORT_HEADER)
    case('header: LZ77 magic refused, not guessed',
         reason_of(gc.decode, b'\x10\x08\x00\x00' + b'\0' * 16) == gc.R_BAD_MAGIC)
    case('header: reserved nibble must be zero (0x31)',
         reason_of(gc.decode, b'\x31\x01\x00\x00\x00\xAA') == gc.R_BAD_MAGIC)
    case('header: zero declared length', reason_of(gc.decode, header(0) + b'\x00\xAA')
         == gc.R_ZERO_LENGTH)
    case('header: 24-bit length parsed', gc.parse_header(header(0x123456)) == 0x123456)
    case('header: output limit', reason_of(gc.decode, header(0x1000) + run(0x82, 0), 0, None, 0xFFF)
         == gc.R_OUTPUT_LIMIT)
    case('header: at limit passes',
         len(gc.decode(header(6) + run(6, 7), max_output=6)) == 6)


def test_commands():
    case('run: minimum 3', gc.decode(header(3) + run(3, 0xAB)) == b'\xAB' * 3)
    case('run: maximum 130', gc.decode(header(130) + run(130, 1)) == b'\x01' * 130)
    case('literal: minimum 1', gc.decode(header(1) + lit(b'Z')) == b'Z')
    case('literal: maximum 128', gc.decode(header(128) + lit(bytes(range(128)))) == bytes(range(128)))
    mixed = header(9) + lit(b'abc') + run(4, 0) + lit(b'xy')
    s = gc.decode_stream(mixed)
    case('mixed: decodes in order', s.decode() == b'abc\0\0\0\0xy')
    case('mixed: commands retained as encoded',
         [c.is_run for c in s.commands] == [False, True, False] and s.encoded_len == len(mixed))
    case('mixed: serialize byte identical', s.serialize() == mixed)
    case('mixed: trailing bytes after the stream are not consumed',
         gc.decode_stream(mixed + b'\xFF' * 8).encoded_len == len(mixed))
    case('offset: stream read from an inner offset',
         gc.decode(b'\xEE' * 5 + mixed, 5) == b'abc\0\0\0\0xy')


def test_truncation_and_overrun():
    case('truncated: no flag byte', reason_of(gc.decode, header(3)) == gc.R_TRUNCATED)
    case('truncated: run flag without byte', reason_of(gc.decode, header(3) + b'\x80')
         == gc.R_TRUNCATED)
    case('truncated: literal shorter than flag', reason_of(gc.decode, header(4) + b'\x03ab')
         == gc.R_TRUNCATED)
    case('truncated: bound stops a literal that the buffer holds',
         reason_of(gc.decode, header(4) + lit(b'abcd'), 0, 8) == gc.R_TRUNCATED)
    case('truncated: second command missing',
         reason_of(gc.decode, header(6) + run(3, 1)) == gc.R_TRUNCATED)
    case('overrun: run passes declared length',
         reason_of(gc.decode, header(2) + run(3, 0)) == gc.R_OVERRUN)
    case('overrun: literal passes declared length',
         reason_of(gc.decode, header(2) + lit(b'abc')) == gc.R_OVERRUN)
    case('overrun: exact fill of second command accepted',
         gc.decode(header(5) + run(3, 9) + lit(b'ab')) == b'\x09\x09\x09ab')
    case('missing payload: header alone at end of buffer', reason_of(gc.decode, header(1))
         == gc.R_TRUNCATED)


def test_command_bounds():
    case('RleCommand: run below 3 refused', raises(ValueError, gc.RleCommand, run_count=2, run_byte=0))
    case('RleCommand: run above 130 refused',
         raises(ValueError, gc.RleCommand, run_count=131, run_byte=0))
    case('RleCommand: empty literal refused', raises(ValueError, gc.RleCommand, literal=b''))
    case('RleCommand: 129-byte literal refused', raises(ValueError, gc.RleCommand, literal=b'a' * 129))
    case('RleCommand: run byte range', raises(ValueError, gc.RleCommand, run_count=3, run_byte=256))
    case('RleStream: command total must equal declared length',
         raises(ValueError, gc.RleStream, 4, [gc.RleCommand(literal=b'abc')]))
    case('RleStream: zero declared refused', raises(ValueError, gc.RleStream, 0, []))
    case('RleStream: 24-bit ceiling', raises(ValueError, gc.RleStream, 0x1000000, []))


def test_encoder():
    samples = [b'\0', b'a' * 3, b'a' * 130, b'a' * 131, b'a' * 132, b'a' * 133, b'a' * 261,
               bytes(range(256)), bytes(range(256)) * 2, b'ab' * 100, b'x' * 2 + b'y' * 3 + b'z',
               b'\0' * 1000 + b'\x11\x22' + b'\0' * 5, os.urandom(777)]
    ok = all(gc.decode(gc.encode(s), max_output=len(s)) == s for s in samples)
    case('encode: decode(encode(x)) == x across run/literal edges', ok)
    case('encode: deterministic', all(gc.encode(s) == gc.encode(s) for s in samples))
    case('encode: empty refused', raises(ValueError, gc.encode, b''))
    case('encode: short repeats stay literal',
         [c.is_run for c in gc.encode_stream(b'aabbcc').commands] == [False])
    case('encode: three equal bytes become a run',
         [c.is_run for c in gc.encode_stream(b'aaab').commands] == [True, False])
    s131 = gc.encode_stream(b'a' * 131)
    case('encode: 131-run split leaves a legal tail',
         [c.run_count for c in s131.commands] == [128, 3])
    s261 = gc.encode_stream(b'a' * 261)
    case('encode: 261-run split 130+128+3',
         [c.run_count for c in s261.commands] == [130, 128, 3])
    s300 = gc.encode_stream(bytes(range(200)) + bytes(range(100)))
    case('encode: long literal split at 128',
         [len(c.literal) for c in s300.commands] == [128, 128, 44])
    case('encode: header carries the payload length',
         gc.encode(b'q' * 5)[:4] == header(5))
    case('encode: strict decoder accepts its own output (no overrun)',
         gc.decode_stream(gc.encode(b'a' * 131)).encoded_len == 4 + 2 + 2)


def test_records_and_run():
    rom = bytearray(0x400)
    stream = header(6) + run(3, 0xAA) + lit(b'xyz')
    rom[0x100:0x100 + len(stream)] = stream
    rom[0x200:0x20C] = struct.pack('<3I', 0x4040, 0x08000100, 6)
    rom[0x20C:0x218] = struct.pack('<3I', 0, 0x08000100, 999)          # alias, word8 disagrees
    rom[0x218:0x224] = struct.pack('<3I', 0, 0x08000300, 0)            # no magic (0x00)
    rom[0x224:0x230] = struct.pack('<3I', 0, 0x02000000, 0)            # not ROM
    rom[0x230:0x23C] = struct.pack('<3I', 0, 0x08000500, 0)            # ROM window, past image
    rom[0x240:0x244] = struct.pack('<I', 0x03000000)                   # run terminator (IWRAM)
    ptrs = [0x08000200, 0x0800020C, 0x08000218, 0x08000224, 0x08000230]
    rom[0x380:0x380 + 20] = struct.pack('<5I', *ptrs)
    rom[0x394:0x398] = struct.pack('<I', 0x00000000)
    rom = bytes(rom)

    end, targets = gc.walk_pointer_run(rom, 0x380)
    case('run: stops at the first non-ROM word, bounds from bytes',
         end == 0x394 and targets == [0x200, 0x20C, 0x218, 0x224, 0x230])
    case('run: refuses unaligned start', raises(ValueError, gc.walk_pointer_run, rom, 0x381))
    case('run: limit respected', gc.walk_pointer_run(rom, 0x380, limit=0x388)[1] == [0x200, 0x20C])

    c = gc.check_record(rom, 0x200)
    case('record: strict stream accepted, opaque words carried',
         c.accepted and c.record.word0 == 0x4040 and c.record.word8 == 6
         and c.stream.encoded_len == len(stream))
    d = c.as_dict()
    case('record: word8 equality reported as observation only',
         d['word8_equals_declared_len'] is True and d['status'] == 'rle_strict'
         and 'width' not in d and 'height' not in d)
    c2 = gc.check_record(rom, 0x20C)
    case('record: word8 mismatch does not reject', c2.accepted
         and c2.as_dict()['word8_equals_declared_len'] is False)
    case('record: no magic -> no_rle_magic (not a text/non-text claim)',
         gc.check_record(rom, 0x218).reason == gc.R_NO_RLE_MAGIC)
    case('record: non-ROM source', gc.check_record(rom, 0x224).reason == gc.R_SOURCE_NOT_ROM)
    case('record: ROM window past image', gc.check_record(rom, 0x230).reason == gc.R_SOURCE_NOT_ROM)
    case('record: out of range offset',
         gc.check_record(rom, 0x3F8).reason == gc.R_RECORD_OUT_OF_RANGE)
    case('record: unaligned offset',
         gc.check_record(rom, 0x201).reason == gc.R_RECORD_OUT_OF_RANGE)
    # a separate image that ends right after a valid header: no command byte exists
    rom2 = bytearray(0x304)
    rom2[0x218:0x224] = struct.pack('<3I', 0, 0x08000300, 0)
    rom2[0x300:0x304] = header(2)
    case('record: header at the end of the image, no payload -> truncated',
         gc.check_record(bytes(rom2), 0x218).reason == gc.R_TRUNCATED)

    # overlaps: a second valid stream starting inside the first's encoded extent.
    # First stream literal bytes double as the second stream's header.
    rom3 = bytearray(rom)
    rom3[0x100:0x10B] = header(4) + lit(b'\x30\x01\x00\x00') + lit(b'q')
    rom3[0x20C:0x218] = struct.pack('<3I', 0, 0x08000105, 0)
    checks = [gc.check_record(bytes(rom3), o) for o in (0x200, 0x20C)]
    case('overlap: both streams strict-valid',
         checks[0].accepted and checks[1].accepted
         and checks[0].stream.decode() == b'\x30\x01\x00\x00' and checks[1].stream.decode() == b'q')
    ov = gc.source_overlaps(checks)
    case('overlap: distinct starts inside an extent reported',
         len(ov) == 1 and ov[0]['record_a'] == '0x000200' and ov[0]['record_b'] == '0x00020C')
    case('overlap: aliases (same start) are not overlaps', gc.source_overlaps([c, c2]) == [])


def test_bl_scan():
    code = bytearray(0x100)
    # bl from 0x08000010 to 0x08000040: off = 0x40 - 0x14 = 0x2C
    off = 0x2C
    h1 = 0xF000 | ((off >> 12) & 0x7FF)
    h2 = 0xF800 | ((off >> 1) & 0x7FF)
    code[0x10:0x14] = struct.pack('<HH', h1, h2)
    # backward bl from 0x08000080 to 0x08000040: off = 0x40 - 0x84 = -0x44
    noff = (-0x44) & 0x7FFFFF
    code[0x80:0x84] = struct.pack('<HH', 0xF000 | ((noff >> 12) & 0x7FF), 0xF800 | ((noff >> 1) & 0x7FF))
    case('bl scan: forward and backward callers found',
         gc.find_thumb_bl_callers(bytes(code), 0x08000040) == [0x08000010, 0x08000080])
    case('bl scan: window excludes', gc.find_thumb_bl_callers(bytes(code), 0x08000040, 0, 0x20)
         == [0x08000010])


def test_corpus():
    if not os.path.exists(CORPUS):
        skip('corpus', 'pristine image not on this host')
        return
    with open(CORPUS, 'rb') as fh:
        rom = fh.read()
    if hashlib.sha256(rom).hexdigest() != gc.SOURCE_SHA256:
        skip('corpus', 'image is not the measured revision')
        return
    case('corpus: 0x0806B4B0 is swi 0x15 / bx lr, 0x0806B4AC is swi 0x11 / bx lr',
         rom[0x6B4B0:0x6B4B4] == b'\x15\xDF\x70\x47' and rom[0x6B4AC:0x6B4B0] == b'\x11\xDF\x70\x47')
    c = gc.check_record(rom, 0xA8A1A4)
    case('corpus: record 0xA8A1A4 words [0x4040, 0x08A89EE0, 0x800]',
         (c.record.word0, c.record.source_bus, c.record.word8) == (0x4040, 0x08A89EE0, 0x800))
    case('corpus: 0xA89EE0 stream header 30 00 08 00, strict decode 0x800 bytes',
         rom[0xA89EE0:0xA89EE4] == b'\x30\x00\x08\x00' and c.accepted
         and c.stream.declared_len == 0x800)
    case('corpus: 0xA89EE0 serialize is byte identical',
         c.accepted and rom[0xA89EE0:0xA89EE0 + c.stream.encoded_len] == c.stream.serialize())
    c2 = gc.check_record(rom, 0xAEF118)
    # word+8 is 0x400 but the header at 0xAEEE58 declares 0x800: the opaque
    # word is not the length authority, the header is.
    case('corpus: record 0xAEF118 words [0x4020, 0x08AEEE58, 0x400], header declares 0x800',
         (c2.record.word0, c2.record.source_bus, c2.record.word8) == (0x4020, 0x08AEEE58, 0x400)
         and c2.accepted and c2.stream.declared_len == 0x800
         and c2.as_dict()['word8_equals_declared_len'] is False
         and rom[0xAEEE58:0xAEEE58 + c2.stream.encoded_len] == c2.stream.serialize())
    case('corpus: 0xF723E4 points at record 0xA8A1A4',
         struct.unpack_from('<I', rom, 0xF723E4)[0] == 0x08A8A1A4)
    end, targets = gc.walk_pointer_run(rom)
    case('corpus: pointer run from 0xF72298 ends at a non-ROM word (observed 0xF834BC)',
         end == 0xF834BC and len(targets) == (0xF834BC - 0xF72298) // 4 and 0xA8A1A4 in targets)
    case('corpus: re-encoding the 0xA89EE0 payload decodes back',
         gc.decode(gc.encode(c.stream.decode())) == c.stream.decode())
    case('corpus: parse did not mutate the source',
         hashlib.sha256(rom).hexdigest() == gc.SOURCE_SHA256)


def main():
    for fn in (test_header, test_commands, test_truncation_and_overrun, test_command_bounds,
               test_encoder, test_records_and_run, test_bl_scan, test_corpus):
        print(fn.__name__)
        fn()
    print('\n%d passed, %d failed, %d skipped' % (len(PASS), len(FAIL), len(SKIP)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
