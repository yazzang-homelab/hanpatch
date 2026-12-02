"""translate._in_font must trust the selected adapter's coverage reader.

The adapter call used to sit inside a broad `except Exception` that fell back
to the 3DS BCFNT reader. A reader that rejected the built font (GTA) then had
its corruption report turned into a BCFNT parse failure or a silent pass.
These pin: the supplied set is used, explicit None selects BCFNT, an empty
set is valid coverage that rejects every character except newline, and errors
surface untouched with the cache left empty.
"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hanpatch import adapter, config, translate    # noqa: E402


class _Stub:
    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc
        self.calls = []

    def font_coverage(self, paths):
        self.calls.append(list(paths))
        if self.exc is not None:
            raise self.exc
        return self.result


class TranslateAdapterCoverage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'font.bin')
        with open(self.path, 'wb') as fh:
            fh.write(b'not-a-bcfnt')
        self.saved = (translate._FONT_OK, translate._FONT_KEY,
                      adapter.project_adapter, config.prof, config.p)
        translate._FONT_OK = None
        translate._FONT_KEY = None
        prof = {'font_out': [self.path], 'glyph_authority': 'font'}
        config.prof = lambda key: prof.get(key)
        config.p = lambda x: x

    def tearDown(self):
        (translate._FONT_OK, translate._FONT_KEY,
         adapter.project_adapter, config.prof, config.p) = self.saved
        self.tmp.cleanup()

    def _select(self, stub):
        adapter.project_adapter = lambda: stub
        return stub

    def test_supplied_coverage_is_used(self):
        stub = self._select(_Stub(result={'가', 'A'}))
        self.assertTrue(translate._in_font('가'))
        self.assertFalse(translate._in_font('나'))
        self.assertTrue(translate._in_font('\n'))
        self.assertEqual(stub.calls, [[self.path]])
        self.assertEqual(translate._FONT_OK, {'가', 'A', '\n'})
        self.assertIsNotNone(translate._FONT_KEY)

    def test_empty_set_is_valid_coverage_rejecting_characters(self):
        self._select(_Stub(result=set()))
        self.assertFalse(translate._in_font('가'))
        self.assertFalse(translate._in_font('A'))
        self.assertTrue(translate._in_font('\n'))
        self.assertEqual(translate._FONT_OK, {'\n'})

    def test_explicit_none_selects_bcfnt(self):
        self._select(_Stub(result=None))
        from hanpatch.platforms.threeds import bcfnt as bcfnt_mod
        saved = bcfnt_mod.Bcfnt
        calls = []

        class FakeBcfnt:
            cmap = [(0x41, 0x42, 0, None)]

            def __init__(self, blob):
                calls.append(blob)
        bcfnt_mod.Bcfnt = FakeBcfnt
        try:
            self.assertTrue(translate._in_font('A'))
            self.assertFalse(translate._in_font('C'))
        finally:
            bcfnt_mod.Bcfnt = saved
        self.assertEqual(calls, [b'not-a-bcfnt'])
        self.assertEqual(translate._FONT_OK, {'A', 'B', '\n'})

    def test_validation_error_propagates_and_cache_untouched(self):
        self._select(_Stub(exc=ValueError('GTA font: bad glyph table')))
        with self.assertRaises(ValueError) as cm:
            translate._in_font('가')
        self.assertEqual(str(cm.exception), 'GTA font: bad glyph table')
        self.assertIsNone(translate._FONT_OK)
        self.assertIsNone(translate._FONT_KEY)

    def test_unknown_adapter_error_is_not_hidden(self):
        adapter.project_adapter = lambda: (_ for _ in ()).throw(
            SystemExit('hanpatch.json has no "adapter"'))
        with self.assertRaises(SystemExit):
            translate._in_font('가')
        self.assertIsNone(translate._FONT_OK)
        self.assertIsNone(translate._FONT_KEY)

    def test_cache_reused_while_fonts_unchanged(self):
        stub = self._select(_Stub(result={'가'}))
        self.assertTrue(translate._in_font('가'))
        self.assertFalse(translate._in_font('나'))
        self.assertTrue(translate._in_font('가'))
        self.assertEqual(len(stub.calls), 1)

    def test_build_authority_bypasses_adapter(self):
        stub = self._select(_Stub(exc=ValueError('must not be called')))
        config.prof = lambda key: {'font_out': [self.path],
                                   'glyph_authority': 'build'}.get(key)
        self.assertTrue(translate._in_font('가'))
        self.assertEqual(stub.calls, [])


if __name__ == '__main__':
    unittest.main()
