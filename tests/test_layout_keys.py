"""A fixed-slot row's padding is a coordinate system, not layout to be normalised.

`normalise_ja_layout` assumes the source's padding is an artefact and that `wrap.fits`
re-flows the text afterwards. That premise fails on a row written back into a byte slot
the engine draws into verbatim: `歩き` + 5 spaces + `走り` + 4 spaces is a 13-column
header the game prints numbers into. Collapsed and run on the device, the labels landed
on top of their values - `걷기 21.5리기 140` (2026-08-29 capture).

The exemption is DECLARED, never guessed. The source's shape cannot tell the two apart:
52 rows on this disc carry a padding run of three or more and 42 of them are string-table
rows the engine really does re-flow. And the declaration is verified, because an exemption
nobody can check is the same thing as a rule switched off.

Run: python3 tests/test_layout_keys.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch import translate, wrap  # noqa: E402

PASS, FAIL = [], []

HEADER_JA = '歩き     走り    \n①      ④    \n'
HEADER_KO = '걷기     뛰기    \n①      ④    \n'
DECLARED = 'eboot.elf/off245830'


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print('  %s %s' % ('ok  ' if ok else 'FAIL', name))


class Profile:
    """Swap the profile reader for one case."""

    def __init__(self, mapping):
        self.mapping = mapping

    def __enter__(self):
        from hanpatch import config
        self.saved = config.prof
        self.saved_lang = config.source_lang
        config.prof = lambda key: self.mapping.get(key)
        config.source_lang = lambda: 'ja'
        return self

    def __exit__(self, *exc):
        from hanpatch import config
        config.prof = self.saved
        config.source_lang = self.saved_lang
        return False


def test_declared_row_keeps_its_padding():
    with Profile({'layout_keys': [DECLARED]}):
        got = translate.normalise_ja_layout(HEADER_JA, HEADER_KO, DECLARED)
    case('선언한 행은 정렬 공백을 그대로 지킨다', got == HEADER_KO)


def test_undeclared_row_is_still_collapsed():
    with Profile({'layout_keys': [DECLARED]}):
        got = translate.normalise_ja_layout(HEADER_JA, HEADER_KO,
                                            'eboot.elf/off999999')
    case('선언하지 않은 행은 여전히 접힌다', got == '걷기 뛰기\n① ④\n')


def test_no_key_behaves_as_before():
    # Callers that have no key must not accidentally gain the exemption.
    with Profile({'layout_keys': [DECLARED]}):
        got = translate.normalise_ja_layout(HEADER_JA, HEADER_KO)
    case('키를 넘기지 않으면 예외가 붙지 않는다', got == '걷기 뛰기\n① ④\n')


def test_wrap_leaves_a_declared_row_alone():
    ko, probs = wrap.fits(HEADER_JA, HEADER_KO, 'eboot.elf', None,
                          preserve_layout=True)
    case('wrap.fits 도 선언한 행을 재배치하지 않는다', ko == HEADER_KO and not probs)


def test_a_string_table_key_is_refused():
    # A string-table row is re-flowed, so declaring one preserves nothing - it only
    # switches the rule off. That must fail loudly rather than quietly widen the gate.
    with Profile({'layout_keys': ['db__STRTBL.DAT/s253']}):
        try:
            translate.layout_keys()
        except SystemExit as exc:
            case('문자열 테이블 키는 거부한다', 'db__STRTBL.DAT/s253' in str(exc))
            return
    case('문자열 테이블 키는 거부한다', False)


def test_empty_declaration_is_fine():
    with Profile({'layout_keys': None}):
        case('선언이 없으면 빈 집합이다', translate.layout_keys() == frozenset())


def main():
    print('layout_keys')
    test_declared_row_keeps_its_padding()
    test_undeclared_row_is_still_collapsed()
    test_no_key_behaves_as_before()
    test_wrap_leaves_a_declared_row_alone()
    test_a_string_table_key_is_refused()
    test_empty_declaration_is_fine()
    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
