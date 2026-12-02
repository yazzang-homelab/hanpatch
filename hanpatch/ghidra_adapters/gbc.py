"""Map explicit physical ROM banks, never mapper writes or execution edges.

`observed` is the submitter's assertion, not runtime verification. Each location
is independently bound to source bytes. Only standard ROM-only (00/08/09),
MBC1 (01/02/03), MBC2 (05/06), MBC3 (0f/10/11/12/13), and MBC5
(19/1a/1b/1c/1d/1e) cartridges are supported; multicarts are not inferred.
Header platform/cartridge facts are re-derived from the hash-bound ROM, not
added to the exact version-1 plan schema.
"""
import hashlib
import re

from hanpatch.runtime_evidence import EvidenceError

ADAPTER_VERSION = 1
PROCESSOR = 'SM83:LE:16:default'
COMPILER = 'default'
LOADER = 'GameBoyLoader'
BANK_SIZE = 16384
CARTRIDGE_TYPES = {
    0x00: 'ROM-only', 0x08: 'ROM-only', 0x09: 'ROM-only',
    0x01: 'MBC1', 0x02: 'MBC1', 0x03: 'MBC1',
    0x05: 'MBC2', 0x06: 'MBC2',
    0x0f: 'MBC3', 0x10: 'MBC3', 0x11: 'MBC3', 0x12: 'MBC3', 0x13: 'MBC3',
    0x19: 'MBC5', 0x1a: 'MBC5', 0x1b: 'MBC5',
    0x1c: 'MBC5', 0x1d: 'MBC5', 0x1e: 'MBC5',
}
_BANK_LIMITS = {'ROM-only': 2, 'MBC1': 128, 'MBC2': 16,
                'MBC3': 128, 'MBC5': 512}


def _require(condition, message):
    if not condition:
        raise EvidenceError(message)


def _keys(value, keys, label):
    _require(isinstance(value, dict) and set(value) == set(keys.split()),
             '%s has missing or unknown fields' % label)


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _header(rom):
    _require(isinstance(rom, bytes), 'ROM must be bytes')
    _require(len(rom) >= 32768 and len(rom) % BANK_SIZE == 0,
             'ROM size must be at least 32 KiB and a multiple of 16 KiB')
    _require(rom[0x143] in (0x80, 0xc0), 'ROM header does not declare GBC')
    size_code = rom[0x148]
    _require(size_code <= 8 and len(rom) == 32768 << size_code,
             'ROM size does not match supported header size code')
    checksum = 0
    for value in rom[0x134:0x14d]:
        checksum = (checksum - value - 1) & 0xff
    _require(checksum == rom[0x14d], 'ROM header checksum mismatch')
    cartridge_type = rom[0x147]
    _require(cartridge_type in CARTRIDGE_TYPES, 'unsupported cartridge type')
    mapper = CARTRIDGE_TYPES[cartridge_type]
    banks = len(rom) // BANK_SIZE
    _require(banks <= _BANK_LIMITS[mapper], 'ROM size exceeds mapper bank range')
    return mapper, banks


def _window(mapper, bank, pc):
    if pc < BANK_SIZE:
        if bank == 0:
            return 'ram', 0, False
        _require(mapper == 'MBC1' and bank % 32 == 0,
                 'physical bank cannot occupy the low ROM window')
        return 'rom%d_lo' % bank, 0, True
    if bank == 0:
        _require(mapper == 'MBC5', 'mapper cannot select bank zero in high window')
        return 'rom0_hi', BANK_SIZE, True
    _require(mapper != 'MBC1' or bank % 32 != 0,
             'MBC1 cannot select a multiple-of-32 bank in high window')
    return 'rom%d' % bank, BANK_SIZE, False


def prepare(rom: bytes, document: dict) -> dict:
    """Validate a bounded code-location declaration and return a fresh plan.

    No disassembly, runtime PASS, continuity, or call-edge inference is made.
    Mirror mappings request creation; normal GameBoyLoader windows must exist.
    """
    mapper, banks = _header(rom)
    _keys(document, 'schema_version kind platform source_sha256 provenance locations',
          'code locations')
    _require(type(document['schema_version']) is int and document['schema_version'] == 1,
             'unsupported code locations schema_version')
    _require(document['kind'] == 'code_locations' and document['platform'] == 'gbc',
             'expected gbc code_locations')
    source_hash = document['source_sha256']
    _require(isinstance(source_hash, str) and
             re.fullmatch(r'[0-9a-f]{64}', source_hash) is not None,
             'source_sha256 must be 64 lowercase hex characters')
    digest = _digest(rom)
    _require(source_hash == digest, 'source ROM SHA-256 mismatch')
    provenance = document['provenance']
    _require(provenance in ('declared', 'observed'), 'invalid provenance')
    rows = document['locations']
    _require(isinstance(rows, list) and 1 <= len(rows) <= 10000,
             'locations must contain 1..10000 rows')
    ids = set()
    mappings = {}
    locations = []
    for row in rows:
        _keys(row, 'id bank pc bytes', 'location')
        identifier = row['id']
        _require(isinstance(identifier, str) and
                 re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', identifier) is not None,
                 'location id must match [A-Za-z_][A-Za-z0-9_]{0,63}')
        _require(identifier not in ids, 'duplicate location id: %s' % identifier)
        ids.add(identifier)
        bank, pc = row['bank'], row['pc']
        _require(type(bank) is int and 0 <= bank < banks, 'invalid physical ROM bank')
        _require(type(pc) is int and 0 <= pc <= 0x7fff, 'pc must be in ROM windows')
        encoded = row['bytes']
        _require(isinstance(encoded, str) and
                 re.fullmatch(r'(?:[0-9a-f]{2}){1,3}', encoded) is not None,
                 'instruction bytes must be 1..3 bytes of lowercase hex')
        raw = bytes.fromhex(encoded)
        space, start, create = _window(mapper, bank, pc)
        within_bank = pc - start
        _require(within_bank + len(raw) <= BANK_SIZE,
                 'instruction bytes cross an explicit bank boundary')
        bank_offset = bank * BANK_SIZE
        file_offset = bank_offset + within_bank
        _require(rom[file_offset:file_offset + len(raw)] == raw,
                 'instruction bytes do not match source ROM')
        mapping_size = BANK_SIZE
        if banks == 2 and not create:
            # GameBoyLoader loads every 32 KiB cartridge as one ram block.
            # Physical-window checks and instruction boundaries still apply.
            space, start, bank_offset, mapping_size = 'ram', 0, 0, 32768
        key = (space, start)
        if key not in mappings:
            mappings[key] = {
                'space': space, 'start': hex(start), 'file_offset': bank_offset,
                'size': mapping_size,
                'sha256': _digest(rom[bank_offset:bank_offset + mapping_size]),
                'create': create,
            }
        locations.append({'id': identifier, 'space': space, 'offset': hex(pc),
                          'file_offset': file_offset, 'bytes': encoded})
    return {'schema_version': 1, 'kind': 'code_location_plan', 'adapter': 'gbc',
            'adapter_version': ADAPTER_VERSION, 'source_sha256': digest,
            'provenance': provenance,
            'mappings': [mappings[key] for key in sorted(mappings)],
            'locations': locations}
