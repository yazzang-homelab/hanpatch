"""wrap.font() must trust the selected adapter's font reader.

`_adapter_metrics` used to swallow every exception and fall back to the 3DS
BCFNT reader. An adapter that validates the packed font (GTA) then had its
corruption report turned into "unsupported format" or a BCFNT parse failure.
These pin: the adapter's reader is used when returned, explicit None selects
BCFNT, a falsey reader is still a reader, and errors surface untouched with
the cache left empty.
"""

import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from hanpatch import adapter, config, wrap    # noqa: E402


class _FalseyReader:
    def_cw = 8

    def __bool__(self):
        return False

    def char_to_index(self, ch):
        return 0

    def width_of(self, idx):
        return self.def_cw


class _Stub:
    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc
        self.calls = []

    def font_metrics(self, blob):
        self.calls.append(blob)
        if self.exc is not None:
            raise self.exc
        return self.result


class WrapAdapterMetrics(unittest.TestCase):
    BLOB = b'not-a-bcfnt-at-all'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, 'font.bin')
        with open(self.path, 'wb') as fh:
            fh.write(self.BLOB)
        self.saved = (wrap._font, wrap.Bcfnt, adapter.project_adapter,
                      config.prof)
        wrap._font = None
        config.prof = lambda key: []
        self.bcfnt_calls = []

        def fake_bcfnt(blob):
            self.bcfnt_calls.append(blob)
            return ('BCFNT', blob)
        wrap.Bcfnt = fake_bcfnt

    def tearDown(self):
        (wrap._font, wrap.Bcfnt, adapter.project_adapter,
         config.prof) = self.saved
        self.tmp.cleanup()

    def _select(self, stub):
        adapter.project_adapter = lambda: stub
        return stub

    def test_custom_reader_from_adapter_is_used(self):
        reader = object()
        stub = self._select(_Stub(result=reader))
        self.assertIs(wrap.font(path=self.path), reader)
        self.assertEqual(stub.calls, [self.BLOB])
        self.assertEqual(self.bcfnt_calls, [])
        self.assertIs(wrap._font, reader)

    def test_explicit_none_selects_bcfnt(self):
        self._select(_Stub(result=None))
        got = wrap.font(path=self.path)
        self.assertEqual(got, ('BCFNT', self.BLOB))
        self.assertEqual(self.bcfnt_calls, [self.BLOB])
        self.assertIs(wrap._font, got)

    def test_falsey_reader_is_still_the_reader(self):
        reader = _FalseyReader()
        self._select(_Stub(result=reader))
        self.assertIs(wrap.font(path=self.path), reader)
        self.assertEqual(self.bcfnt_calls, [])

    def test_validation_error_propagates_and_bcfnt_not_called(self):
        self._select(_Stub(exc=ValueError('GTA font: table count mismatch')))
        with self.assertRaises(ValueError) as cm:
            wrap.font(path=self.path)
        self.assertEqual(str(cm.exception), 'GTA font: table count mismatch')
        self.assertEqual(self.bcfnt_calls, [])
        self.assertIsNone(wrap._font)

    def test_unknown_adapter_error_is_not_hidden(self):
        adapter.project_adapter = lambda: (_ for _ in ()).throw(
            SystemExit('hanpatch.json has no "adapter"'))
        with self.assertRaises(SystemExit):
            wrap.font(path=self.path)
        self.assertEqual(self.bcfnt_calls, [])
        self.assertIsNone(wrap._font)

    def test_cache_stable_on_success(self):
        reader = object()
        stub = self._select(_Stub(result=reader))
        first = wrap.font(path=self.path)
        second = wrap.font(path=self.path)
        self.assertIs(first, second)
        self.assertEqual(len(stub.calls), 1)


if __name__ == '__main__':
    unittest.main()
