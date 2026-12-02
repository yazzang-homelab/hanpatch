"""Bounded Ghidra static evidence, not runtime or localisation approval.

The caller/adapter extracts the input member. Binding its hash to a source ROM
records the caller's association, NOT proof of extraction. Digests detect stale
or damaged artifacts, not an editor who rewrites artifacts and all digests.

Headless options: Ghidra/Features/Base/src/main/help/help/topics/
HeadlessAnalyzer/HeadlessAnalyzer.htm in NationalSecurityAgency/ghidra.
BinaryLoader.java defines -loader-baseAddr; HeadlessScript.java defines
analysisTimeoutOccurred(). No Ghidra installation or language inference occurs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile

from hanpatch.runtime_evidence import EvidenceError
from hanpatch.ghidra_adapters import get_adapter

SCRIPT = Path(__file__).with_name('ghidra_scripts') / 'ExportStaticEvidence.java'
IMPORTER_SCRIPT = SCRIPT.with_name('ImportCodeLocations.java')
MAX_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 10000
SHA256 = re.compile(r'[0-9a-f]{64}')
HEX = re.compile(r'0x[0-9a-f]+')


def _require(condition, message):
    if not condition:
        raise EvidenceError(message)


def _keys(value, keys, label):
    _require(isinstance(value, dict) and set(value) == set(keys.split()),
             '%s has missing or unknown fields' % label)


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 4096


def _integer(value, low, high):
    return type(value) is int and low <= value <= high


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, 'duplicate JSON key: %s' % key)
        result[key] = value
    return result


def _constant(value):
    raise EvidenceError('non-finite JSON number: %s' % value)


def _json_shape(value, depth=0):
    _require(depth <= 12, 'JSON nesting exceeds 12 levels')
    if isinstance(value, dict):
        for key, item in value.items():
            _json_shape(key, depth + 1)
            _json_shape(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _json_shape(item, depth + 1)
    elif isinstance(value, str):
        _require(not any(0xD800 <= ord(c) <= 0xDFFF for c in value),
                 'JSON contains an unpaired surrogate')
    else:
        _require(value is None or type(value) in (int, bool),
                 'only integral JSON numbers are supported')


def _load(path):
    # Like config.load_object, reject non-object roots, but also duplicate keys,
    # non-standard constants and excessive depth/size at this external boundary.
    with open(path, 'rb') as stream:
        raw = stream.read(MAX_BYTES + 1)
    _require(len(raw) <= MAX_BYTES, 'JSON exceeds byte limit: %s' % path)
    try:
        document = json.loads(raw.decode('utf-8'), object_pairs_hook=_pairs,
                              parse_constant=_constant)
        _json_shape(document)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise EvidenceError('invalid JSON in %s: %s' % (path, exc)) from exc
    _require(isinstance(document, dict), 'JSON must be an object: %s' % path)
    return document, raw


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _file(path):
    path = Path(path)
    _require(path.is_file(), 'not a regular file: %s' % path)
    digest = hashlib.sha256()
    size = 0
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
            size += len(chunk)
    return {'sha256': digest.hexdigest(), 'size': size}


def _receipt(value):
    _keys(value, 'sha256 size', 'file receipt')
    _require(isinstance(value['sha256'], str) and
             SHA256.fullmatch(value['sha256']) is not None and
             _integer(value['size'], 0, 2**63 - 1), 'invalid file receipt')


def _encode(document):
    return (json.dumps(document, ensure_ascii=False, sort_keys=True,
                       separators=(',', ':'), allow_nan=False) + '\n').encode('utf-8')


def _address(value):
    _keys(value, 'space offset', 'address')
    _require(_text(value['space']) and isinstance(value['offset'], str) and
             HEX.fullmatch(value['offset']) is not None, 'invalid address')


def _request(value):
    _keys(value, 'member processor compiler loader base_address timeout '
          'analysis_timeout max_functions max_references', 'request')
    _require(_text(value['member']), 'member must be an explicit nonempty label')
    for name in ('processor', 'compiler', 'loader'):
        _require(_text(value[name]) and
                 re.fullmatch(r'[A-Za-z0-9_:.+-]+', value[name]) is not None and
                 not value[name].startswith('-'), 'invalid %s ID' % name)
    base = value['base_address']
    if value['loader'] == 'BinaryLoader':
        _require(isinstance(base, str) and HEX.fullmatch(base) is not None,
                 'BinaryLoader requires --base-address 0xHEX')
    else:
        _require(base is None, '--base-address is only supported with BinaryLoader')
    for name in ('timeout', 'analysis_timeout'):
        _require(_integer(value[name], 1, 86400), '%s must be 1..86400' % name)
    for name in ('max_functions', 'max_references'):
        _require(_integer(value[name], 1, MAX_ITEMS), '%s must be 1..10000' % name)


def _export(document, request, input_receipt):
    _keys(document, 'schema_version kind ghidra_version language_id compiler_id '
          'executable_format executable_sha256 image_base analysis_timed_out '
          'memory_blocks functions references functions_truncated '
          'references_truncated max_functions max_references', 'static export')
    _require(type(document['schema_version']) is int and
             document['schema_version'] == 1 and document['kind'] == 'static_analysis',
             'unsupported static export schema/kind')
    _require(document['analysis_timed_out'] is False, 'Ghidra analysis timed out')
    for key in ('ghidra_version', 'language_id', 'compiler_id', 'executable_format'):
        _require(_text(document[key]), 'missing actual Ghidra %s' % key)
    _require(document['language_id'] == request['processor'] and
             document['compiler_id'] == request['compiler'],
             'actual Ghidra language/compiler differs from request')
    _require(document['executable_sha256'] == input_receipt['sha256'],
             'Ghidra imported a different input')
    _address(document['image_base'])
    if request['loader'] == 'BinaryLoader':
        _require(document['executable_format'] == 'Raw Binary', 'raw binary format mismatch')
    blocks = document['memory_blocks']
    _require(isinstance(blocks, list) and 0 < len(blocks) <= MAX_ITEMS,
             'memory_blocks must be a nonempty bounded list')
    for block in blocks:
        _keys(block, 'name start end size read write execute initialized', 'memory block')
        _require(_text(block['name']) and _integer(block['size'], 1, 2**63 - 1),
                 'invalid memory block')
        _address(block['start'])
        _address(block['end'])
        _require(block['start']['space'] == block['end']['space'] and
                 int(block['start']['offset'], 16) <= int(block['end']['offset'], 16),
                 'invalid memory block range')
        for key in ('read', 'write', 'execute', 'initialized'):
            _require(type(block[key]) is bool, 'invalid memory permission/state')
    if request['loader'] == 'BinaryLoader':
        # BinaryLoader creates Program at zero; -loader-baseAddr controls the
        # imported block, NOT necessarily Program.getImageBase(). Require the
        # full input block rather than accepting silently clipped binary data.
        _require(any(block['initialized'] and block['size'] == input_receipt['size']
                     and int(block['start']['offset'], 16) ==
                     int(request['base_address'], 16) for block in blocks),
                 'raw binary load address/size mismatch')
    for kind in ('functions', 'references'):
        limit = request['max_' + kind]
        _require(type(document['max_' + kind]) is int and
                 document['max_' + kind] == limit, 'export limit mismatch')
        rows = document[kind]
        _require(isinstance(rows, list) and len(rows) <= limit, 'export exceeds limit')
        truncated = document[kind + '_truncated']
        _require(type(truncated) is bool and (not truncated or len(rows) == limit),
                 'invalid truncation flag')
    for function in document['functions']:
        _keys(function, 'name entry body_address_count', 'function')
        _require(_text(function['name']) and
                 _integer(function['body_address_count'], 0, 2**63 - 1),
                 'invalid function')
        _address(function['entry'])
    for reference in document['references']:
        _keys(reference, 'from to type operand_index', 'reference')
        _address(reference['from'])
        _address(reference['to'])
        _require(_text(reference['type']) and
                 _integer(reference['operand_index'], -1, 2**31 - 1),
                 'invalid reference')


def _adapter_config(name, processor, compiler, loader):
    adapter = get_adapter(name)
    values = []
    for key, supplied in zip(('PROCESSOR', 'COMPILER', 'LOADER'),
                             (processor, compiler, loader)):
        fixed = getattr(adapter, key)
        _require(supplied is None or supplied == fixed,
                 'adapter %s conflicts with explicit %s' % (name, key.lower()))
        values.append(fixed)
    return adapter, values


def _prepare(adapter, name, rom, document):
    plan = adapter.prepare(rom, document)
    _keys(plan, 'schema_version kind adapter adapter_version source_sha256 provenance '
          'mappings locations', 'code location plan')
    _require(type(plan['schema_version']) is int and plan['schema_version'] == 1 and
             plan['kind'] == 'code_location_plan' and plan['adapter'] == name and
             type(plan['adapter_version']) is int and
             plan['adapter_version'] == adapter.ADAPTER_VERSION and
             plan['source_sha256'] == _digest(rom), 'adapter plan identity mismatch')
    return plan


def _import_result(document, plan, plan_receipt):
    _keys(document, 'schema_version kind source_sha256 plan_sha256 locations',
          'code locations import')
    _require(type(document['schema_version']) is int and document['schema_version'] == 1
             and document['kind'] == 'code_locations_import' and
             document['source_sha256'] == plan['source_sha256'] and
             document['plan_sha256'] == plan_receipt['sha256'],
             'import receipt identity mismatch')
    rows = document['locations']
    expected = {row['id']: row for row in plan['locations']}
    _require(isinstance(rows, list) and len(rows) == len(expected),
             'import receipt location count mismatch')
    seen = set()
    for row in rows:
        _keys(row, 'id space offset bytes mnemonic', 'import location')
        identifier = row['id']
        _require(isinstance(identifier, str) and identifier in expected and
                 identifier not in seen, 'import receipt unknown/duplicate location')
        seen.add(identifier)
        _require(all(row[key] == expected[identifier][key]
                     for key in ('space', 'offset', 'bytes')) and _text(row['mnemonic']),
                 'import receipt location mismatch')


def _log_tail(path):
    with path.open('rb') as stream:
        stream.seek(0, os.SEEK_END)
        stream.seek(max(0, stream.tell() - 4096))
        return '\nheadless log tail:\n' + stream.read().decode('utf-8', errors='replace')


def analyze(*, ghidra_home, source_rom, input, member, out, processor=None, compiler=None,
            loader=None, base_address=None, timeout=900, analysis_timeout=600,
            max_functions=256, max_references=1024, adapter=None, locations=None):
    """Run installed POSIX analyzeHeadless and publish into a new directory.

    No container extraction, GUI, decompilation, runtime gate or voice contract
    is involved. Failure publishes no acceptable sidecar. Existing out is refused.
    """
    _require((adapter is None) == (locations is None),
             '--adapter and --locations must be supplied together')
    implementation = None
    if adapter is not None:
        implementation, (processor, compiler, loader) = _adapter_config(
            adapter, processor, compiler, loader)
    request = dict(member=member, processor=processor, compiler=compiler,
                   loader=loader, base_address=base_address, timeout=timeout,
                   analysis_timeout=analysis_timeout, max_functions=max_functions,
                   max_references=max_references)
    _request(request)
    destination = Path(out).absolute()
    _require(not os.path.lexists(destination), 'output already exists: %s' % destination)
    launcher = Path(ghidra_home).resolve() / 'support' / 'analyzeHeadless'
    _require(launcher.is_file() and os.access(launcher, os.X_OK),
             'explicit Ghidra home must contain executable support/analyzeHeadless '
             '(POSIX launcher required)')
    source = Path(source_rom).resolve(strict=True)
    member_path = Path(input).resolve(strict=True)
    source_receipt, input_receipt, script_receipt = _file(source), _file(member_path), _file(SCRIPT)
    _require(input_receipt['size'] > 0, 'input member is empty')
    guidance = None
    if implementation is not None:
        _require(source_receipt == input_receipt, 'guided analysis requires full source == input')
        adapter_receipt = _file(implementation.__file__)
        locations_path = Path(locations).resolve(strict=True)
        locations_document, locations_raw = _load(locations_path)
        plan = _prepare(implementation, adapter, source.read_bytes(), locations_document)
        plan_raw = _encode(plan)
        guidance = dict(adapter=adapter, adapter_version=implementation.ADAPTER_VERSION,
                        adapter_script=adapter_receipt,
                        locations={'sha256': _digest(locations_raw), 'size': len(locations_raw)},
                        plan={'sha256': _digest(plan_raw), 'size': len(plan_raw)},
                        importer_script=_file(IMPORTER_SCRIPT), import_result=None)
    with tempfile.TemporaryDirectory(prefix='hanpatch-ghidra-') as temporary:
        work = Path(temporary)
        staged = work / 'input.bin'
        shutil.copyfile(member_path, staged)
        scripts = work / 'scripts'
        scripts.mkdir()
        staged_script = scripts / SCRIPT.name
        shutil.copyfile(SCRIPT, staged_script)
        _require(_file(staged) == input_receipt and _file(staged_script) == script_receipt,
                 'input/script changed while staging')
        result = work / 'evidence.json'
        log = work / 'headless.log'
        argv = [str(launcher), str(work), 'analysis', '-import', str(staged),
                '-processor', processor, '-cspec', compiler, '-loader', loader,
                '-analysisTimeoutPerFile', str(analysis_timeout),
                '-scriptPath', str(scripts), '-postScript', SCRIPT.name,
                str(result), str(max_functions), str(max_references), '-deleteProject']
        if base_address is not None:
            argv.extend(['-loader-baseAddr', base_address])
        if guidance is not None:
            staged_plan = work / 'plan.json'
            staged_plan.write_bytes(plan_raw)
            staged_importer = scripts / IMPORTER_SCRIPT.name
            shutil.copyfile(IMPORTER_SCRIPT, staged_importer)
            import_result = work / 'import-result.json'
            _require(_file(staged_importer) == guidance['importer_script'] and
                     _file(implementation.__file__) == guidance['adapter_script'] and
                     _file(locations_path) == guidance['locations'] and
                     _file(source) == source_receipt, 'guidance changed while staging')
            index = argv.index('-postScript')
            argv[index:index] = ['-preScript', IMPORTER_SCRIPT.name, str(staged_plan),
                                 str(staged), str(import_result)]
        try:
            with log.open('wb') as stream:
                process = subprocess.Popen(argv, shell=False, start_new_session=True,
                                           stdin=subprocess.DEVNULL, stdout=stream,
                                           stderr=stream, cwd=work)
                try:
                    returncode = process.wait(timeout=timeout)
                finally:
                    # The official launcher shells do not exec the JVM. Kill
                    # our entire private group, even after launcher completion,
                    # before closing logs or removing its temporary project.
                    try:
                        while True:
                            try:
                                os.killpg(process.pid, signal.SIGKILL)
                                break
                            except ProcessLookupError:
                                break
                            except KeyboardInterrupt:
                                continue
                    finally:
                        # Reap the direct child on success and every exception;
                        # a second Ctrl-C must not interrupt mandatory cleanup.
                        while True:
                            try:
                                process.wait()
                                break
                            except KeyboardInterrupt:
                                continue
        except subprocess.TimeoutExpired as exc:
            raise EvidenceError('Ghidra process timeout after %s seconds%s' %
                                (timeout, _log_tail(log))) from exc
        _require(returncode == 0,
                 'analyzeHeadless failed with exit %s%s' % (returncode, _log_tail(log)))
        _require(_file(source) == source_receipt and _file(member_path) == input_receipt
                 and _file(staged) == input_receipt and _file(SCRIPT) == script_receipt
                 and _file(staged_script) == script_receipt,
                 'source/input/script changed during analysis')
        if guidance is not None:
            _require(_file(locations_path) == guidance['locations'] and
                     _file(implementation.__file__) == guidance['adapter_script'] and
                     _file(staged_plan) == guidance['plan'] and
                     _file(IMPORTER_SCRIPT) == guidance['importer_script'] and
                     _file(staged_importer) == guidance['importer_script'],
                     'guidance/input script changed during analysis')
            _require(import_result.is_file(),
                     'Ghidra did not produce import receipt' + _log_tail(log))
            imported, imported_raw = _load(import_result)
            _import_result(imported, plan, guidance['plan'])
            guidance['import_result'] = {'sha256': _digest(imported_raw), 'size': len(imported_raw)}
        _require(result.is_file(), 'Ghidra did not produce evidence.json' + _log_tail(log))
        document, raw = _load(result)
        _export(document, request, input_receipt)
        sidecar = dict(schema_version=2, kind='static_analysis_binding', request=request,
                       source=source_receipt, input=input_receipt, script=script_receipt,
                       result={'sha256': _digest(raw), 'size': len(raw)}, guidance=guidance)
        sidecar['binding_sha256'] = _digest(_encode(sidecar))
        # mkdir and exclusive writes, not exists()+replace(): concurrent writers
        # cannot overwrite previous evidence. Partial publication fails verify.
        destination.mkdir()
        with (destination / 'evidence.json').open('xb') as stream:
            stream.write(raw)
        if guidance is not None:
            for filename, content in (('locations.json', locations_raw), ('plan.json', plan_raw),
                                      ('import-result.json', imported_raw)):
                with (destination / filename).open('xb') as stream:
                    stream.write(content)
        with (destination / 'headless.log').open('xb') as stream:
            with log.open('rb') as source_log:
                shutil.copyfileobj(source_log, stream)
        with (destination / 'sidecar.json').open('xb') as stream:
            stream.write(_encode(sidecar))
    return sidecar


def verify(*, out, source_rom, input, locations=None):
    """Re-derive file and binding digests; never rerun Ghidra or award a PASS."""
    directory = Path(out)
    sidecar, _ = _load(directory / 'sidecar.json')
    _keys(sidecar, 'schema_version kind request source input script result guidance binding_sha256',
          'static binding')
    _require(type(sidecar['schema_version']) is int and sidecar['schema_version'] == 2
             and sidecar['kind'] == 'static_analysis_binding', 'unsupported binding schema/kind')
    _request(sidecar['request'])
    for key in ('source', 'input', 'script', 'result'):
        _receipt(sidecar[key])
    binding = {key: value for key, value in sidecar.items() if key != 'binding_sha256'}
    _require(sidecar['binding_sha256'] == _digest(_encode(binding)), 'binding digest mismatch')
    for key, path in (('source', source_rom), ('input', input), ('script', SCRIPT)):
        _require(_file(path) == sidecar[key], '%s hash/size mismatch' % key)
    guidance = sidecar['guidance']
    _require((guidance is None) == (locations is None),
             '--locations is required exactly when verifying guided analysis')
    if guidance is not None:
        _keys(guidance, 'adapter adapter_version adapter_script locations plan importer_script import_result',
              'guidance')
        implementation, _ = _adapter_config(guidance['adapter'],
            sidecar['request']['processor'], sidecar['request']['compiler'],
            sidecar['request']['loader'])
        _require(type(guidance['adapter_version']) is int and
                 guidance['adapter_version'] == implementation.ADAPTER_VERSION,
                 'adapter version mismatch')
        _require(sidecar['source'] == sidecar['input'],
                 'guided analysis requires full source == input')
        for key, path in (('locations', locations), ('locations', directory / 'locations.json'),
                          ('adapter_script', implementation.__file__),
                          ('plan', directory / 'plan.json'), ('importer_script', IMPORTER_SCRIPT),
                          ('import_result', directory / 'import-result.json')):
            _receipt(guidance[key])
            _require(_file(path) == guidance[key], '%s hash/size mismatch' % key)
        external, external_raw = _load(locations)
        rom = Path(source_rom).read_bytes()
        plan = _prepare(implementation, guidance['adapter'], rom, external)
        persisted, persisted_raw = _load(directory / 'plan.json')
        _require(plan == persisted and _encode(plan) == persisted_raw,
                 're-derived plan mismatch')
        _require(_digest(external_raw) == guidance['locations']['sha256'] and
                 _digest(rom) == sidecar['source']['sha256'] and
                 _digest(persisted_raw) == guidance['plan']['sha256'],
                 'guidance changed during verification')
        imported, imported_raw = _load(directory / 'import-result.json')
        _require(_digest(imported_raw) == guidance['import_result']['sha256'],
                 'import receipt changed during verification')
        _import_result(imported, plan, guidance['plan'])
        _require(_file(implementation.__file__) == guidance['adapter_script'] and
                 _file(IMPORTER_SCRIPT) == guidance['importer_script'],
                 'guidance script changed during verification')
    document, raw = _load(directory / 'evidence.json')
    _require({'sha256': _digest(raw), 'size': len(raw)} == sidecar['result'],
             'result digest mismatch')
    _export(document, sidecar['request'], sidecar['input'])
    return sidecar


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='python -m hanpatch.ghidra',
        description='Collect/verify static_analysis only; no runtime PASS, glyph or '
                    'translation completion. Requires an existing POSIX Ghidra installation.',
        epilog='The adapter owns member extraction. Source/member hashes record association, '
               'not proof of extraction. Checksums are not signatures.')
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('analyze', help='Run installed analyzeHeadless in a temporary project')
    run.add_argument('--ghidra-home', required=True, help='Explicit installed Ghidra root; no download')
    for name, help_text in (
            ('source-rom', 'Source ROM file (hashed, never extracted or modified)'),
            ('input', 'Already extracted single member file to import; may equal source ROM'),
            ('member', 'Explicit container member label; no format or language inference'),
            ('processor', 'Exact Ghidra language ID, e.g. ARM:LE:32:v7'),
            ('compiler', 'Exact Ghidra compiler spec ID, e.g. default'),
            ('loader', 'Exact loader class, e.g. BinaryLoader or ElfLoader'),
            ('out', 'New output directory; existing path is refused')):
        run.add_argument('--' + name, required=name not in ('processor', 'compiler', 'loader'),
                         help=help_text)
    run.add_argument('--adapter', help='Registered platform adapter with fixed Ghidra configuration')
    run.add_argument('--locations', help='Declared/observed code_locations JSON; not runtime proof')
    run.add_argument('--base-address', help='0xHEX raw load address; required only for BinaryLoader')
    run.add_argument('--timeout', type=int, default=900, help='Process wall timeout seconds (default 900)')
    run.add_argument('--analysis-timeout', type=int, default=600,
                     help='Ghidra analysis timeout seconds (default 600); timed-out evidence is rejected')
    run.add_argument('--max-functions', type=int, default=256,
                     help='Export at most N functions, 1..10000 (default 256)')
    run.add_argument('--max-references', type=int, default=1024,
                     help='Export at most N references, 1..10000 (default 1024)')
    check = commands.add_parser('verify', help='Rehash source/input/bundled script/result and validate JSON')
    check.add_argument('--out', required=True, help='Directory containing evidence.json and sidecar.json')
    check.add_argument('--source-rom', required=True, help='Current source ROM to rehash')
    check.add_argument('--input', required=True, help='Current extracted input member to rehash')
    check.add_argument('--locations', help='Required external code_locations JSON for guided evidence')
    args = vars(parser.parse_args(argv))
    command = args.pop('command')
    try:
        result = analyze(**args) if command == 'analyze' else verify(**args)
    except (EvidenceError, OSError) as exc:
        print('ghidra: %s' % exc, file=sys.stderr)
        return 1
    print(json.dumps({'kind': 'static_analysis', 'binding_sha256': result['binding_sha256']},
                     sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
