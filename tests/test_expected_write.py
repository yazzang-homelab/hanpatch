"""Expected Write: four refusals, and the differential proof that motivates them.

The centrepiece is `EntryVerifyVersusByteOwnership`. Adding a byte-ownership
checker is only justified if it catches something the existing entry-centric
`Adapter.verify` cannot. That class builds exactly that case and asserts both
halves: the entry verifier returns clean, and Expected Write refuses.

Independence is enforced by construction. The final bytes are read back from
disk after the writer has finished; nothing here asks the writer what it wrote.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hanpatch import expected_write as ew  # noqa: E402


# --------------------------------------------------------------------------
# A deliberately small fixed-record container, defined here and nowhere else.
# Production code never learns these constants; the generic checker only ever
# sees offsets, lengths and bytes.
# --------------------------------------------------------------------------

HEADER = 16          # magic(4) version(2) count(2) reserved(8)
SLOT = 24            # 24-byte NUL-padded UTF-8 text slot
RECORDS = 3
TAIL = 8             # trailing sentinel
TOTAL = HEADER + RECORDS * SLOT + TAIL


def build_container(texts):
    if len(texts) != RECORDS:
        raise AssertionError('fixture holds exactly %d records' % RECORDS)
    out = bytearray()
    out += b'TFX1'
    out += (1).to_bytes(2, 'little')
    out += RECORDS.to_bytes(2, 'little')
    out += bytes(8)                      # reserved: must stay zero
    for text in texts:
        raw = text.encode('utf-8')
        if len(raw) > SLOT:
            raise AssertionError('fixture text does not fit its slot')
        out += raw + bytes(SLOT - len(raw))
    out += b'\xa5' * TAIL                # sentinel
    assert len(out) == TOTAL
    return bytes(out)


def slot_offset(index):
    return HEADER + index * SLOT


def read_entries(blob):
    """Entry-centric read: exactly what a title adapter's verify would do."""
    out = {}
    count = int.from_bytes(blob[6:8], 'little')
    for i in range(count):
        start = slot_offset(i)
        raw = blob[start:start + SLOT]
        out['fixture/%d' % i] = raw.rstrip(b'\x00').decode('utf-8')
    return out


def entry_verify(blob, sealed):
    """The existing contract: did every sealed entry survive, byte for byte?

    Mirrors `Adapter.verify`: missing, truncated or differing text is a problem.
    Bytes nobody declared are outside its question entirely.
    """
    problems = []
    found = read_entries(blob)
    for key, expected in sealed.items():
        actual = found.get(key)
        if actual is None:
            problems.append('%s: missing' % key)
        elif actual != expected:
            problems.append('%s: %r != %r' % (key, actual, expected))
    return problems


def write_slot(blob, index, text):
    raw = text.encode('utf-8')
    if len(raw) > SLOT:
        raise AssertionError('text does not fit')
    out = bytearray(blob)
    start = slot_offset(index)
    out[start:start + SLOT] = raw + bytes(SLOT - len(raw))
    return bytes(out)


def protected_spans():
    return [
        (0, HEADER, 'header: magic, version, count and reserved bytes'),
        (TOTAL - TAIL, TAIL, 'trailing sentinel'),
    ]


SOURCE = build_container(['alpha', 'beta', 'gamma'])


class PlanShape(unittest.TestCase):
    def test_write_without_a_precondition_is_refused(self):
        with self.assertRaises(ew.PlanError) as ctx:
            ew.WriteEntry(offset=0, length=4, owner='x')
        self.assertIn('precondition', str(ctx.exception))

    def test_owner_is_required(self):
        with self.assertRaises(ew.PlanError):
            ew.WriteEntry(offset=0, length=4, owner='', original_hex='00' * 4)

    def test_precondition_length_must_match(self):
        with self.assertRaises(ew.PlanError):
            ew.WriteEntry(offset=0, length=4, owner='x', original_hex='00' * 3)

    def test_protected_region_needs_a_reason(self):
        with self.assertRaises(ew.PlanError):
            ew.ProtectedRegion(offset=0, length=4, reason='')

    def test_unknown_plan_key_is_refused_not_ignored(self):
        # A typo'd `orginal_hex` silently ignored is a plan with no precondition.
        doc = {'schemaVersion': 1,
               'writes': [{'offset': 0, 'length': 4, 'owner': 'x',
                           'orginal_hex': '00000000'}]}
        with self.assertRaises(ew.PlanError) as ctx:
            ew.WritePlan.from_dict(doc)
        self.assertIn('orginal_hex', str(ctx.exception))

    def test_negative_and_zero_spans_are_refused(self):
        with self.assertRaises(ew.PlanError):
            ew.WriteEntry(offset=-1, length=4, owner='x', original_hex='00' * 4)
        with self.assertRaises(ew.PlanError):
            ew.WriteEntry(offset=0, length=0, owner='x', original_hex='')

    def test_bool_is_not_an_int_offset(self):
        with self.assertRaises(ew.PlanError):
            ew.WriteEntry(offset=True, length=4, owner='x', original_hex='00' * 4)

    def test_wrong_schema_version_is_refused(self):
        with self.assertRaises(ew.PlanError):
            ew.WritePlan.from_dict({'schemaVersion': 99})


class FourRefusals(unittest.TestCase):
    """Each rejection reason, isolated so one cannot mask another."""

    def _plan(self):
        return ew.plan_from_writes(
            SOURCE,
            [(slot_offset(0), SLOT, 'fixture/0')],
            protected=protected_spans())

    def test_a_clean_declared_write_is_accepted(self):
        plan = self._plan()
        final = write_slot(SOURCE, 0, '알파')
        self.assertEqual(plan.verify(SOURCE, final), [])

    def test_wrong_original_bytes(self):
        plan = self._plan()
        # The plan was computed against a different source revision.
        other = write_slot(SOURCE, 0, 'ALPHA-DIFFERENT')
        findings = plan.verify_source(other)
        self.assertTrue(findings)
        self.assertEqual({f.reason for f in findings}, {ew.WRONG_ORIGINAL})

    def test_overlapping_writes(self):
        plan = ew.plan_from_writes(
            SOURCE,
            [(slot_offset(0), SLOT, 'owner-a'),
             (slot_offset(0) + 4, SLOT, 'owner-b')])
        findings = plan.verify_source(SOURCE)
        reasons = {f.reason for f in findings}
        self.assertIn(ew.OVERLAPPING_WRITES, reasons)
        overlap = [f for f in findings if f.reason == ew.OVERLAPPING_WRITES][0]
        self.assertIn('owner-a', overlap.owner)
        self.assertIn('owner-b', overlap.owner)

    def test_protected_region_write(self):
        plan = ew.plan_from_writes(
            SOURCE,
            [(0, 4, 'clobbers-magic')],
            protected=protected_spans())
        findings = plan.verify_source(SOURCE)
        self.assertIn(ew.PROTECTED_REGION, {f.reason for f in findings})

    def test_unregistered_final_diff(self):
        plan = self._plan()
        final = bytearray(write_slot(SOURCE, 0, '알파'))
        final[HEADER - 1] = 0xFF          # a reserved header byte nobody declared
        findings = plan.verify_final(SOURCE, bytes(final))
        self.assertEqual([f.reason for f in findings], [ew.UNREGISTERED_DIFF])
        self.assertEqual(findings[0].offset, HEADER - 1)
        self.assertEqual(findings[0].length, 1)

    def test_length_change_is_refused_plainly(self):
        plan = self._plan()
        findings = plan.verify_final(SOURCE, SOURCE + b'\x00')
        self.assertEqual([f.reason for f in findings], [ew.LENGTH_CHANGED])

    def test_each_refusal_is_independent(self):
        # All four reasons reachable without any other being present.
        seen = set()
        seen.update(f.reason for f in self._plan().verify_source(
            write_slot(SOURCE, 0, 'different')))
        seen.update(f.reason for f in ew.plan_from_writes(
            SOURCE, [(slot_offset(0), SLOT, 'a'),
                     (slot_offset(0) + 1, SLOT, 'b')]).verify_source(SOURCE))
        seen.update(f.reason for f in ew.plan_from_writes(
            SOURCE, [(0, 4, 'hdr')],
            protected=protected_spans()).verify_source(SOURCE))
        tampered = bytearray(SOURCE)
        tampered[HEADER - 2] = 0x01
        seen.update(f.reason for f in self._plan().verify_final(
            SOURCE, bytes(tampered)))
        self.assertEqual(
            seen,
            {ew.WRONG_ORIGINAL, ew.OVERLAPPING_WRITES, ew.PROTECTED_REGION,
             ew.UNREGISTERED_DIFF})


class EntryVerifyVersusByteOwnership(unittest.TestCase):
    """The differential proof: entry verify clean, Expected Write refuses.

    Without this, adding a byte-ownership checker rests on "no generic API
    exists", which is a statement about the codebase rather than about a defect
    it would catch.
    """

    def _capture_independently(self, path):
        """Read the artifact back from disk, not from the writer's return value."""
        with open(path, 'rb') as fh:
            return fh.read()

    def test_declared_text_correct_container_valid_reserved_byte_clobbered(self):
        sealed = {'fixture/0': '알파', 'fixture/1': 'beta', 'fixture/2': 'gamma'}

        with tempfile.TemporaryDirectory() as tmp:
            source_path = os.path.join(tmp, 'source.bin')
            with open(source_path, 'wb') as fh:
                fh.write(SOURCE)
            # Independent capture of the *original* boundary, before any writing.
            original = self._capture_independently(source_path)

            plan = ew.plan_from_writes(
                original,
                [(slot_offset(0), SLOT, 'fixture/0')],
                protected=protected_spans())

            # A writer that does its declared job perfectly and also corrupts one
            # reserved byte - a plausible off-by-one into the header.
            built = bytearray(write_slot(original, 0, '알파'))
            built[HEADER - 3] = 0x7F
            built_path = os.path.join(tmp, 'built.bin')
            with open(built_path, 'wb') as fh:
                fh.write(bytes(built))

            final = self._capture_independently(built_path)

            # 1. The container is still structurally valid.
            self.assertEqual(final[:4], b'TFX1')
            self.assertEqual(int.from_bytes(final[6:8], 'little'), RECORDS)
            self.assertEqual(len(final), len(original))

            # 2. Every sealed entry survived: the existing contract is satisfied.
            self.assertEqual(entry_verify(final, sealed), [],
                             'entry-centric verify must be clean for this case, '
                             'otherwise the differential proves nothing')

            # 3. Byte ownership refuses it.
            findings = plan.verify(original, final)
            self.assertEqual([f.reason for f in findings], [ew.UNREGISTERED_DIFF])
            self.assertEqual(findings[0].offset, HEADER - 3)

    def test_noop_rebuild_is_a_separate_property_and_still_holds(self):
        # Round-trip identity and byte ownership are different guarantees; the
        # first must not be quietly used as evidence for the second.
        rebuilt = build_container(['alpha', 'beta', 'gamma'])
        self.assertEqual(rebuilt, SOURCE)
        empty = ew.plan_from_writes(SOURCE, [], protected=protected_spans())
        self.assertEqual(empty.verify(SOURCE, rebuilt), [])

    def test_a_noop_rebuild_that_corrupts_a_reserved_byte_is_caught(self):
        # The round-trip property alone would pass a container whose declared
        # content is unchanged but whose reserved bytes moved.
        tampered = bytearray(SOURCE)
        tampered[HEADER - 1] = 0x02
        self.assertEqual(entry_verify(bytes(tampered),
                                      read_entries(SOURCE)), [])
        empty = ew.plan_from_writes(SOURCE, [], protected=protected_spans())
        findings = empty.verify_final(SOURCE, bytes(tampered))
        self.assertEqual([f.reason for f in findings], [ew.UNREGISTERED_DIFF])

    def test_checker_never_consults_the_writer(self):
        # verify_final's whole surface is (source, final) bytes. A checker that
        # accepted the writer's own account could only confirm self-consistency.
        import inspect
        sig = inspect.signature(ew.WritePlan.verify_final)
        self.assertEqual(list(sig.parameters), ['self', 'source', 'final'])


class Persistence(unittest.TestCase):
    def test_plan_round_trips_through_disk(self):
        plan = ew.plan_from_writes(
            SOURCE, [(slot_offset(1), SLOT, 'fixture/1')],
            protected=protected_spans())
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'plan.json')
            plan.save(path)
            with open(path, encoding='utf-8') as fh:
                doc = json.load(fh)
            reloaded = ew.WritePlan.from_dict(doc)
            self.assertEqual(reloaded.as_dict(), plan.as_dict())
            final = write_slot(SOURCE, 1, '베타')
            self.assertEqual(reloaded.verify(SOURCE, final), [])

    def test_no_temp_file_survives_a_save(self):
        plan = ew.plan_from_writes(SOURCE, [], protected=protected_spans())
        with tempfile.TemporaryDirectory() as tmp:
            plan.save(os.path.join(tmp, 'plan.json'))
            leftovers = [f for f in os.listdir(tmp) if f.startswith('.write-plan-')]
            self.assertEqual(leftovers, [])

    def test_load_uses_the_validating_reader(self):
        # A list-shaped document must be named, not crash later on .get().
        from hanpatch import config
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'plan.json')
            with open(path, 'w', encoding='utf-8') as fh:
                json.dump([], fh)
            with self.assertRaises(SystemExit) as ctx:
                ew.WritePlan.load(path)
            self.assertIn('write plan', str(ctx.exception))
            del config


# --------------------------------------------------------------------------
# Append ownership: the suffix beyond the original EOF is declared, hashed
# before injection and authenticated whole - filler included.
# --------------------------------------------------------------------------

PAYLOAD = b'appended-payload'
ALIGN_GAP = bytes(3)
FILLER = b'\xff' * 13
SUFFIX = PAYLOAD + ALIGN_GAP + FILLER
FINAL_LENGTH = TOTAL + len(SUFFIX)


def _sha(data):
    import hashlib
    return hashlib.sha256(data).hexdigest()


def append_hash(owner='ext', suffix=SUFFIX, final_length=None):
    return ew.AppendDeclaration(
        final_length=TOTAL + len(suffix) if final_length is None else final_length,
        owner=owner, expected_sha256=_sha(suffix))


def append_hex(owner='ext', suffix=SUFFIX):
    return ew.AppendDeclaration(final_length=TOTAL + len(suffix), owner=owner,
                                expected_hex=suffix.hex())


def append_plan(writes=(), protected=None, append=None):
    return ew.plan_from_writes(
        SOURCE, list(writes),
        protected=protected_spans() if protected is None else protected,
        append=append_hash() if append is None else append)


class AppendDeclarationShape(unittest.TestCase):
    def test_both_expectation_modes_construct(self):
        self.assertEqual(append_hash().as_dict(),
                         {'final_length': FINAL_LENGTH, 'owner': 'ext',
                          'expected_sha256': _sha(SUFFIX)})
        self.assertEqual(append_hex().as_dict(),
                         {'final_length': FINAL_LENGTH, 'owner': 'ext',
                          'expected_hex': SUFFIX.hex()})

    def test_exactly_one_expectation(self):
        with self.assertRaises(ew.PlanError):
            ew.AppendDeclaration(final_length=FINAL_LENGTH, owner='ext')
        with self.assertRaises(ew.PlanError):
            ew.AppendDeclaration(final_length=FINAL_LENGTH, owner='ext',
                                 expected_sha256=_sha(SUFFIX),
                                 expected_hex=SUFFIX.hex())

    def test_owner_must_be_nonblank(self):
        for owner in ('', '   ', None, 3):
            with self.assertRaises(ew.PlanError):
                ew.AppendDeclaration(final_length=FINAL_LENGTH, owner=owner,
                                     expected_sha256=_sha(SUFFIX))

    def test_bool_and_nonpositive_final_length_refused(self):
        for bad in (True, 0, -1, '32', 1.5):
            with self.assertRaises(ew.PlanError):
                ew.AppendDeclaration(final_length=bad, owner='ext',
                                     expected_sha256=_sha(SUFFIX))

    def test_bad_digest_and_bad_hex_refused(self):
        for bad in ('abc', 'G' * 64, _sha(SUFFIX).upper(), 5):
            with self.assertRaises(ew.PlanError):
                ew.AppendDeclaration(final_length=FINAL_LENGTH, owner='ext',
                                     expected_sha256=bad)
        for bad in ('zz', 'abc', 7):
            with self.assertRaises(ew.PlanError):
                ew.AppendDeclaration(final_length=FINAL_LENGTH, owner='ext',
                                     expected_hex=bad)

    def test_hex_length_must_match_the_suffix(self):
        short = ew.AppendDeclaration(final_length=FINAL_LENGTH, owner='ext',
                                     expected_hex=SUFFIX[:-1].hex())
        with self.assertRaises(ew.PlanError) as ctx:
            append_plan(append=short)
        self.assertIn('bytes', str(ctx.exception))

    def test_final_length_must_grow(self):
        for final_length in (TOTAL, TOTAL - 1):
            with self.assertRaises(ew.PlanError):
                append_plan(append=append_hash(final_length=final_length))

    def test_plan_with_append_needs_exact_source_identity(self):
        app = append_hash()
        with self.assertRaises(ew.PlanError):
            ew.WritePlan(append=app)
        with self.assertRaises(ew.PlanError):
            ew.WritePlan(append=app, source_length=TOTAL)
        with self.assertRaises(ew.PlanError):
            ew.WritePlan(append=app, source_sha256=_sha(SOURCE))
        with self.assertRaises(ew.PlanError):
            ew.WritePlan(append=app, source_sha256=_sha(SOURCE),
                         source_length=True)
        with self.assertRaises(ew.PlanError):
            ew.WritePlan(append=app, source_sha256='nothex',
                         source_length=TOTAL)
        with self.assertRaises(ew.PlanError):
            ew.WritePlan(append={'final_length': FINAL_LENGTH, 'owner': 'ext',
                                 'expected_sha256': _sha(SUFFIX)},
                         source_sha256=_sha(SOURCE), source_length=TOTAL)
        ok = ew.WritePlan(append=app, source_sha256=_sha(SOURCE),
                          source_length=TOTAL)
        self.assertIs(ok.append, app)

    def test_plan_without_append_is_unchanged(self):
        plan = ew.WritePlan()
        self.assertIsNone(plan.append)
        self.assertNotIn('append', plan.as_dict())


class AppendDocumentLoading(unittest.TestCase):
    def _doc(self, **append):
        base = {'final_length': FINAL_LENGTH, 'owner': 'ext',
                'expected_sha256': _sha(SUFFIX)}
        base.update(append)
        return {'schemaVersion': 1, 'source_sha256': _sha(SOURCE),
                'source_length': TOTAL, 'writes': [], 'protected': [],
                'append': base}

    def test_hash_and_literal_documents_round_trip(self):
        for app in (append_hash(), append_hex()):
            plan = append_plan(writes=[(slot_offset(0), SLOT, 'fixture/0')],
                               append=app)
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, 'plan.json')
                plan.save(path)
                reloaded = ew.WritePlan.load(path)
            self.assertEqual(reloaded.as_dict(), plan.as_dict())
            self.assertEqual(reloaded.as_dict()['append'], app.as_dict())
            final = write_slot(SOURCE, 0, '알파') + SUFFIX
            self.assertEqual(reloaded.verify(SOURCE, final), [])

    def test_constructor_and_loader_agree(self):
        loaded = ew.WritePlan.from_dict(self._doc())
        built = ew.WritePlan(source_sha256=_sha(SOURCE), source_length=TOTAL,
                             append=append_hash())
        self.assertEqual(loaded.as_dict(), built.as_dict())

    def test_unknown_top_level_key_is_refused(self):
        doc = self._doc()
        doc['apend'] = doc.pop('append')
        with self.assertRaises(ew.PlanError) as ctx:
            ew.WritePlan.from_dict(doc)
        self.assertIn('apend', str(ctx.exception))

    def test_unknown_nested_append_key_is_refused(self):
        with self.assertRaises(ew.PlanError) as ctx:
            ew.WritePlan.from_dict(self._doc(offset=TOTAL))
        self.assertIn('offset', str(ctx.exception))

    def test_malformed_append_documents_are_refused(self):
        cases = [
            self._doc(final_length=True),
            self._doc(final_length=TOTAL),
            self._doc(owner=''),
            self._doc(expected_sha256='xyz'),
            self._doc(expected_hex='00'),
        ]
        both = self._doc(expected_hex=SUFFIX.hex())
        neither = self._doc()
        del neither['append']['expected_sha256']
        missing_owner = self._doc()
        del missing_owner['append']['owner']
        not_object = self._doc()
        not_object['append'] = [FINAL_LENGTH]
        no_source = self._doc()
        del no_source['source_sha256']
        bool_source_len = self._doc()
        bool_source_len['source_length'] = True
        cases += [both, neither, missing_owner, not_object, no_source,
                  bool_source_len]
        for doc in cases:
            with self.assertRaises(ew.PlanError, msg=repr(doc.get('append'))):
                ew.WritePlan.from_dict(doc)


class AppendVerification(unittest.TestCase):
    def test_append_only_clean_build(self):
        plan = append_plan()
        self.assertEqual(plan.verify(SOURCE, SOURCE + SUFFIX), [])

    def test_append_plus_original_write_clean_build(self):
        plan = append_plan(writes=[(slot_offset(0), SLOT, 'fixture/0')],
                           append=append_hex())
        final = write_slot(SOURCE, 0, '알파') + SUFFIX
        self.assertEqual(plan.verify(SOURCE, final), [])

    def test_growth_and_truncation_without_append_still_refused(self):
        plan = ew.plan_from_writes(SOURCE, [], protected=protected_spans())
        for final in (SOURCE + SUFFIX, SOURCE[:-1]):
            findings = plan.verify_final(SOURCE, final)
            self.assertEqual([f.reason for f in findings], [ew.LENGTH_CHANGED])

    def test_wrong_final_sizes_are_refused_as_length_changed(self):
        plan = append_plan()
        for final in (SOURCE,                        # unchanged length
                      SOURCE + SUFFIX[:-1],          # short suffix
                      SOURCE + SUFFIX + b'\x00',     # extra undeclared byte
                      SOURCE + SUFFIX + SUFFIX,      # oversized
                      SOURCE[:-1]):                  # truncated
            findings = plan.verify_final(SOURCE, final)
            self.assertEqual([f.reason for f in findings], [ew.LENGTH_CHANGED],
                             'final length %d' % len(final))

    def test_wrong_payload_is_a_distinct_finding(self):
        plan = append_plan()
        bad = bytearray(SUFFIX)
        bad[0] ^= 0x01
        findings = plan.verify_final(SOURCE, SOURCE + bytes(bad))
        self.assertEqual([f.reason for f in findings],
                         [ew.APPENDED_CONTENT_MISMATCH])
        self.assertEqual(findings[0].offset, TOTAL)
        self.assertEqual(findings[0].length, len(SUFFIX))
        self.assertEqual(findings[0].owner, 'ext')

    def test_wrong_filler_is_refused_even_with_correct_payload(self):
        # Filler and alignment gaps are owned bytes too, in both modes.
        wrong = PAYLOAD + ALIGN_GAP + b'\x00' * len(FILLER)
        for app in (append_hash(), append_hex()):
            plan = append_plan(append=app)
            findings = plan.verify_final(SOURCE, SOURCE + wrong)
            self.assertEqual([f.reason for f in findings],
                             [ew.APPENDED_CONTENT_MISMATCH])

    def test_undeclared_prefix_mutation_with_correct_suffix(self):
        plan = append_plan()
        final = bytearray(SOURCE + SUFFIX)
        final[HEADER - 1] = 0xFF
        findings = plan.verify_final(SOURCE, bytes(final))
        self.assertEqual([f.reason for f in findings], [ew.UNREGISTERED_DIFF])
        self.assertEqual(findings[0].offset, HEADER - 1)

    def test_insertion_that_shifts_original_bytes_is_refused(self):
        # Same final length as a legitimate append, but bytes inserted mid-file.
        shifted = SOURCE[:HEADER] + SUFFIX + SOURCE[HEADER:]
        self.assertEqual(len(shifted), FINAL_LENGTH)
        findings = append_plan().verify_final(SOURCE, shifted)
        reasons = {f.reason for f in findings}
        self.assertIn(ew.UNREGISTERED_DIFF, reasons)
        self.assertNotIn(ew.LENGTH_CHANGED, reasons)

    def test_raw_source_mismatch_is_refused_before_inject(self):
        plan = append_plan()
        padded = SOURCE + bytes(len(SUFFIX))       # source padded to final size
        other = write_slot(SOURCE, 0, 'other-revision')
        for src in (padded, other, SOURCE[:-1]):
            findings = plan.verify_source(src)
            self.assertTrue(findings)
            self.assertEqual({f.reason for f in findings}, {ew.WRONG_ORIGINAL})
        # And verify_final refuses to split prefix/suffix on a wrong-size source.
        findings = plan.verify_final(padded, padded + SUFFIX)
        self.assertEqual([f.reason for f in findings], [ew.WRONG_ORIGINAL])

    def test_ordinary_write_may_not_cross_eof_even_with_append(self):
        with self.assertRaises(ew.PlanError):
            append_plan(writes=[(TOTAL - 4, 8, 'crosses-eof')])
        entry = ew.WriteEntry(offset=TOTAL - 4, length=8, owner='crosses-eof',
                              original_hex='00' * 8)
        plan = ew.WritePlan(writes=[entry], source_sha256=_sha(SOURCE),
                            source_length=TOTAL, append=append_hash())
        findings = plan.verify_source(SOURCE)
        self.assertIn(ew.WRONG_ORIGINAL, {f.reason for f in findings})
        self.assertTrue(any(f.owner == 'crosses-eof' for f in findings))

    def test_source_overlap_and_protection_still_refused_with_append(self):
        plan = append_plan(writes=[(slot_offset(0), SLOT, 'a'),
                                   (slot_offset(0) + 4, SLOT, 'b'),
                                   (0, 4, 'hdr')])
        reasons = {f.reason for f in plan.verify_source(SOURCE)}
        self.assertIn(ew.OVERLAPPING_WRITES, reasons)
        self.assertIn(ew.PROTECTED_REGION, reasons)

    def test_protected_suffix_intersection_is_refused(self):
        # Protected spans beyond original EOF are enforced against the append.
        for span in ((TOTAL + 4, 4, 'reserved beyond eof'),
                     (TOTAL - 2, 4, 'straddles eof'),
                     (FINAL_LENGTH - 1, 8, 'runs past final')):
            plan = append_plan(protected=protected_spans() + [span])
            findings = plan.verify_source(SOURCE)
            self.assertEqual([f.reason for f in findings], [ew.PROTECTED_REGION],
                             span)
            self.assertEqual(findings[0].owner, 'ext')
        clear = append_plan(protected=protected_spans()
                            + [(FINAL_LENGTH, 4, 'past the final artifact')])
        self.assertEqual(clear.verify_source(SOURCE), [])

    def test_plan_from_writes_derives_identity_from_raw_source(self):
        plan = append_plan()
        self.assertEqual(plan.source_length, TOTAL)
        self.assertEqual(plan.source_sha256, _sha(SOURCE))


class AppendThroughThePipeline(unittest.TestCase):
    """pipeline.build() with collaborators mocked; the artifact is read back."""

    def _run_build(self, tmp, plan_factory, inject_suffix, tamper=None):
        from hanpatch import adapter, config, manifest, pipeline, qagate
        from hanpatch import stage_ledger as sl

        rom = os.path.join(tmp, 'source.bin')
        with open(rom, 'wb') as fh:
            fh.write(SOURCE)
        out_path = os.path.join(tmp, 'built.bin')
        out_dir = os.path.join(tmp, 'work')
        os.makedirs(out_dir, exist_ok=True)
        calls = {'inject': 0, 'revoke': 0}

        class Stub:
            def write_plan(self, rom_path, sealed):
                return plan_factory(rom_path)

            def inject(self, sealed, rom_path, out_path_):
                calls['inject'] += 1
                with open(rom_path, 'rb') as fh:
                    data = fh.read() + inject_suffix
                with open(out_path_, 'wb') as fh:
                    fh.write(data)
                if tamper is not None:
                    tamper(out_path_)
                # Deliberately claims the declared suffix regardless of what
                # landed on disk: the pipeline must not believe this.
                return {'appended': len(SUFFIX)}

        def revoke():
            calls['revoke'] += 1

        saved = (pipeline.gates, config.out, config.profile, manifest.load,
                 adapter.project_adapter, config.cfg, config.dist,
                 config.built_name, qagate.revoke)
        try:
            pipeline.gates = lambda quiet=False: {'inputs': {}}
            config.out = lambda *p: os.path.join(out_dir, *p) if p else out_dir
            config.profile = lambda: {sl.ACTIVATION_KEY: {
                'schema_version': sl.SCHEMA_VERSION}}
            manifest.load = lambda: {'entries': {'x/0': 'text'},
                                     'digest': 'd' * 64,
                                     'ruleset': manifest.RULESET}
            adapter.project_adapter = lambda: Stub()
            config.cfg = lambda: {'rom': rom}
            config.dist = lambda *a: out_path
            config.built_name = lambda: 'built.bin'
            qagate.revoke = revoke

            sl.bootstrap(ruleset=manifest.RULESET, force=True)
            for gate in sl.GATE_TOKEN:
                sl.record_gate_stage(gate, checked=1)
            try:
                report = pipeline.build(rom=rom, out=out_path, quiet=True)
            finally:
                self._ledger = sl.summary()
            return report, calls
        finally:
            (pipeline.gates, config.out, config.profile, manifest.load,
             adapter.project_adapter, config.cfg, config.dist,
             config.built_name, qagate.revoke) = saved

    @staticmethod
    def _factory(rom_path):
        with open(rom_path, 'rb') as fh:
            src = fh.read()
        return ew.plan_from_writes(src, [], protected=protected_spans(),
                                   append=append_hash())

    def test_valid_append_only_plan_is_accepted_and_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            report, calls = self._run_build(tmp, self._factory, SUFFIX)
        self.assertEqual(calls, {'inject': 1, 'revoke': 0})
        self.assertIn('0 declared write(s)', report['expected_write'])
        self.assertIn('%d appended byte(s)' % len(SUFFIX),
                      report['expected_write'])
        self.assertIn("'ext'", report['expected_write'])

    def test_truly_empty_plan_is_still_refused_before_inject(self):
        from hanpatch import pipeline

        def factory(rom_path):
            with open(rom_path, 'rb') as fh:
                return ew.plan_from_writes(fh.read(), [],
                                           protected=protected_spans())

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pipeline.GateFailed) as ctx:
                self._run_build(tmp, factory, SUFFIX)
        self.assertEqual(ctx.exception.stage, 'expected_write')
        self.assertIn('no append', ctx.exception.detail)

    def test_wrong_raw_source_refuses_before_inject(self):
        from hanpatch import pipeline

        def factory(rom_path):
            # Plan pinned to a different revision than the file on disk.
            other = write_slot(SOURCE, 1, 'other-revision')
            return ew.plan_from_writes(other, [], protected=protected_spans(),
                                       append=append_hash())

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pipeline.GateFailed) as ctx:
                report, calls = self._run_build(tmp, factory, SUFFIX)
        self.assertEqual(ctx.exception.stage, 'expected_write')
        self.assertIn('precondition', ctx.exception.detail)
        # inject never ran: no artifact exists.
        self.assertFalse(os.path.exists(os.path.join(tmp, 'built.bin')))

    def test_changed_on_disk_suffix_revokes_despite_inject_statistics(self):
        from hanpatch import pipeline
        from hanpatch import stage_ledger as sl

        def tamper(path):
            with open(path, 'r+b') as fh:
                fh.seek(TOTAL + len(PAYLOAD) + len(ALIGN_GAP))
                fh.write(b'\x00')            # one filler byte flipped on disk

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pipeline.GateFailed) as ctx:
                self._run_build(tmp, self._factory, SUFFIX, tamper=tamper)
        self.assertEqual(ctx.exception.stage, 'expected_write')
        self.assertIn(ew.APPENDED_CONTENT_MISMATCH, ctx.exception.detail)
        self.assertEqual(self._ledger['STATIC_BINARY_QA'], sl.FAIL)

    def test_short_on_disk_suffix_revokes_approval(self):
        from hanpatch import pipeline

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(pipeline.GateFailed) as ctx:
                self._run_build(tmp, self._factory, SUFFIX[:-1])
        self.assertIn(ew.LENGTH_CHANGED, ctx.exception.detail)


class NoFixtureLeakIntoProduction(unittest.TestCase):
    def test_production_module_holds_no_fixture_constants(self):
        with open(os.path.join(ROOT, 'hanpatch', 'expected_write.py'),
                  encoding='utf-8') as fh:
            src = fh.read()
        for token in ('TFX1', 'FXR1', 'IAR1'):
            self.assertNotIn(token, src,
                             'a container magic must never reach generic code')


if __name__ == '__main__':
    unittest.main()
