"""The seal is read by key, and keys move. Audit must notice instead of blaming the text.

Record keys on this disc are `chunkid:ordinal`. A reader that starts seeing one more
record renumbers every ordinal after it, so a seal looked up by key hands back the Korean
written for a DIFFERENT Japanese line.

Measured 2026-08-29: recovering 171 records the script reader's codec had been swallowing
made `scr01.dsf/48:33` report source `こ、これは⑨さん～。` against sealed Korean
`배에 귀빈 전용 비밀 상점이 열렸습니다요~`. Audit raised 233 failures - 133 of them
`tag multiset mismatch` - and every one dissolved once the rows were rebound by source.
They were mis-bindings, not bad translations, and the report sent the reader to rewrite
text that was already correct.

The seal cannot just be dropped: it carries the normalisation `translate.check` applies on
its return path, so auditing the raw TM would report that normalisation as drift on every
already-repaired row. It is kept and verified against the row's own source instead.

Run: python3 tests/test_audit_seal_binding.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch import audit, translate  # noqa: E402


def _fake_check(en, ko, sub, family, group, key=None):
    """`translate.check` without a profile.

    The rule under test is the KEY BINDING, not the normalisation. Driving the real
    `check` here would need a measured page budget from a profile, which this unit has
    no business loading - and a stub keeps the test honest about what it covers: the
    seal is compared against what the source produces, whatever that comparison is.
    """
    return ko.replace('\u2026.', '\u2026'), []


translate.check = _fake_check

PASS, FAIL = [], []


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print('  %s %s' % ('ok  ' if ok else 'FAIL', name))


def seal_for(sealed, tm_value, en='⑨さん', family='scr01.dsf', key='48:33'):
    """Drive the helper with a fake seal/TM pair and collect what it reports."""
    fails = {}

    class _Fails(dict):
        def __missing__(self, k):
            self[k] = []
            return self[k]

    fails = _Fails()
    saved = {}
    for name, value in (('man_entries', {'%s/%s' % (family, key): sealed}),):
        saved[name] = value
    got = audit._seal_for_test(saved['man_entries'], tm_value, family, key, en, fails)
    return got, dict(fails)


def test_agreeing_seal_is_used():
    got, fails = seal_for(sealed='아홉 번째', tm_value='아홉 번째')
    case('원문에서 도출한 값과 같은 봉인은 그대로 쓴다',
         got == '아홉 번째' and not fails)


def test_disagreeing_seal_is_reported_as_key_drift():
    got, fails = seal_for(sealed='배에 귀빈 전용 비밀 상점이 열렸습니다요~',
                          tm_value='아홉 번째')
    case('원문과 어긋나는 봉인은 seal-key-drift 로 보고한다',
         'seal-key-drift' in fails and len(fails['seal-key-drift']) == 1)
    case('보고문이 봉인값과 원문 도출값을 함께 적는다',
         '배에 귀빈' in fails.get('seal-key-drift', [''])[0]
         and '아홉 번째' in fails.get('seal-key-drift', [''])[0])
    case('키가 어긋나면 원문에서 도출한 값을 쓴다', got == '아홉 번째')
    case('번역 결함으로 뒤집어씌우지 않는다',
         'tag' not in ' '.join(fails) and 'register' not in ' '.join(fails))


def test_seal_only_row_survives():
    # A row the TM has no record of is the seal's alone; there is nothing to verify it
    # against and dropping it would report finished work as untranslated.
    got, fails = seal_for(sealed='봉인만 있는 값', tm_value=None)
    case('TM 에 원문이 없으면 봉인을 그대로 쓴다',
         got == '봉인만 있는 값' and not fails)


def test_absent_seal_returns_none():
    fails = {}
    got = audit._seal_for_test({}, '무엇', 'scr01.dsf', '48:33', '⑨さん', fails)
    case('봉인이 없으면 None 을 돌려 TM 으로 넘긴다', got is None and not fails)


def main():
    print('봉인 키 결속')
    test_agreeing_seal_is_used()
    test_disagreeing_seal_is_reported_as_key_drift()
    test_seal_only_row_survives()
    test_absent_seal_returns_none()
    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
