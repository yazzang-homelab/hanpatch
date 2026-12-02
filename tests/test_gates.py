"""Adversarial regression tests for the validation gates.

Run:  python3 tests/test_gates.py
      HANPATCH_PROJECT=/path/to/project python3 tests/test_gates.py

Every case is a concrete attack that once slipped through.  Cases that only
exercise validation logic run anywhere; cases that audit a real corpus are
skipped with a printed notice when no project with translated data is given.
"""
import glob
import json
import os
import subprocess
import sys
import shutil
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch import config  # noqa: E402

# Without a real project, run against a throwaway one using the bundled
# reference profile, so the logic cases still have a markup grammar to check.
if not os.environ.get('HANPATCH_PROJECT'):
    _tmp = tempfile.mkdtemp(prefix='hanpatch-test-')
    json.dump({'title': 'Crimson Shroud', 'platform': 'threeds',
               'adapter': 'crimson_shroud', 'target': 'ko',
               'profile': 'profiles/crimson_shroud.json'},
              open(os.path.join(_tmp, config.PROJECT_FILE), 'w'), indent=1)
    os.environ['HANPATCH_PROJECT'] = _tmp

from hanpatch import capacity as capmod  # noqa: E402
from hanpatch import glossary  # noqa: E402
from hanpatch import josa  # noqa: E402
from hanpatch import manifest as manmod  # noqa: E402
from hanpatch import qa as qamod  # noqa: E402
from hanpatch import qagate  # noqa: E402
from hanpatch import qarelabel  # noqa: E402
from hanpatch import qapurge  # noqa: E402
from hanpatch import qacarry  # noqa: E402
from hanpatch import star as _starmod  # noqa: E402
from hanpatch import tm  # noqa: E402
from hanpatch import wrap as _wrap  # noqa: E402
from hanpatch import audit as _ad_audit  # noqa: E402
from hanpatch import translate as tr  # noqa: E402
from hanpatch import wrap  # noqa: E402

#: A real measurement font, borrowed from the reference project when it is built. Layout
#: and carry rules cannot be exercised without one - `text_width` needs glyph advances.
_EW_FONT_EARLY = '/mnt/ssd256/m0a-crimson/work/ko/font_text.bcfnt'
_HAVE_EW_FONT_EARLY = os.path.exists(_EW_FONT_EARLY)

HAVE_CORPUS = (os.path.exists(config.src_path())
               and os.path.exists(config.out('manifest.json'))
               and os.path.exists(config.out('qa.json')))
# line measurement needs a real font; without one the layout cases cannot run
HAVE_FONT = any(os.path.exists(config.p(x))
                for x in (list(config.prof('font_out'))
                          + list(config.prof('font_src'))))

# The glyph gate's authority is the BUILT target font, and it now fails closed
# instead of guessing coverage from euc-kr. A logic-only run has no built font,
# so the coverage check is replaced by a declared test double and reported as
# NOT EXERCISED further down — never as a pass.
HAVE_TARGET_FONT = (bool(config.prof('font_out'))
                    and all(os.path.exists(config.p(x))
                            for x in config.prof('font_out')))
_real_in_font = tr._in_font
if not HAVE_TARGET_FONT:
    tr._in_font = lambda ch: True

GL = glossary.load() if os.path.exists(glossary.GLOSSARY_PATH()) else {}
PASS, FAIL, SKIP = [], [], []


def skip(name):
    SKIP.append(name)
    print('  skip ' + name)


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print(('  ok   ' if ok else '  FAIL ') + name)


def rejects(en, ko, kind='dialogue', group=None, needle=None):
    _, probs = tr.check(en, ko, glossary.relevant(GL, [en], kind), kind, group)
    if needle:
        return any(needle in p for p in probs)
    return bool(probs)


def _prov_refuses(fn, needle):
    """True when `fn` fails closed with `needle` in its diagnostic.

    Generic, and defined here rather than beside the provider cases that named
    it: every fail-closed rule in the pipeline is asserted this way, including
    the profile-validation ones far above them.
    """
    try:
        fn()
        return False
    except SystemExit as exc:
        return needle in str(exc)


def accepts(en, ko, kind='dialogue', group=None):
    _, probs = tr.check(en, ko, glossary.relevant(GL, [en], kind), kind, group)
    if probs:
        print(f'        unexpected: {probs}')
    return not probs


print('== language / copy gates ==')
case('fullwidth English copied verbatim is rejected',
     rejects('Ｎｏ ｐｏｉｎｔ ｌｉｎｇｅｒｉｎｇ ｈｅｒｅ ａｎｙ ｌｏｎｇｅｒ．',
             'Ｎｏ ｐｏｉｎｔ ｌｉｎｇｅｒｉｎｇ ｈｅｒｅ ａｎｙ ｌｏｎｇｅｒ．'))
case('ASCII English copied verbatim is rejected',
     rejects('The danger is past and the dead rest.',
             '위험은 지나갔다. the dead rest 라고 생각했다.'))
case('copy fragmented by punctuation is still rejected',
     rejects('Humility may not come easy to a mage, Frea, but stay back.',
             '겸손은: may not; come easy: to a mage 뒤로 물러나.',
             needle='copied'))
case('copy containing digits is rejected',
     rejects('Go over 255 and I will not be able to pick up any more.',
             '이건 go over 255 and 라서 안 된다.', needle='copied'))
case('isolated fullwidth Latin letters are rejected',
     rejects('Ｉｓｎ゜ｔ ｔｈａｔ ｗｈｙ？', '그러니까 ｙ원로 ｏ이 아니야？',
             needle='fullwidth'))
case('a single surviving fullwidth letter is rejected',
     rejects('Ｂｅｓｔ ｎｏｔ， you think.', 'Ｂ안 되겠지, 라고 생각한다.',
             needle='fullwidth'))
case('fullwidth punctuation from the source is kept',
     accepts('。Ｆｉｅｎｄｓ！。 he signals.', '。적이다！。 그가 신호를 보낸다.'))
case('a single latin letter that is meaningful in the source is kept',
     accepts('X rarely marks the spot.', 'X가 진짜 자리를 가리키는 일은 드물다.'))
case('lowercase English leftover is rejected',
     rejects('The knight raised his blade.', '기사가 his blade 를 들었다.'))
case('acronyms and source-capitalised titles are allowed',
     accepts('Restores 50 MP to a SINGLE TARGET.', 'MP를 50 회복한다. 단일 대상.',
             kind='item'))
case('clean Korean is accepted',
     accepts('The danger is past.', '위험은 지나갔다.'))

print('== markup gates ==')
case('missing tag rejected',
     rejects('<color=red>피해<color=default>', '<color=red>피해'))
case('reordered control tags rejected',
     rejects('<color=otherline2>A<color=default>B',
             '<color=default>가<color=otherline2>나', needle='order'))
case('text moved out of a control span rejected',
     rejects('<color=red>A<color=default>B', '<color=red><color=default>가나',
             needle='boundary'))
case('runtime placeholders may be reordered',
     accepts('<player> swings <item> at <enemy>.',
             '<player>가 <enemy>에게 <item>을 내리쳤다.', kind='battle'))

print('== layout gates ==')
if not HAVE_FONT:
    skip('layout gates (no measurement font in this project)')
else:
    long_en = ('You look around but fail to spot anything\nresembling a passage out.'
               '<key> A dead end.<br><page>')
    case('overlong translation rejected for a 2-line-capacity group',
         rejects('Saving game. Do not turn off the system\nor remove the SD Card.',
                 '게임을 저장하는 중입니다. ' * 8,
                 kind='system', group='system/option', needle='box holds'))
    _ST_EN = ('<lineheight=8>Of course, all began with one, single gift.<br><key>\n'
              "<lineheight=0>But you already knew that, didn't you?<br><page>")
    _ST_KO = ('<lineheight=8>물론, 모든 것은 단 하나의 기프트에서 시작되었다.<br><key>'
              '<lineheight=0>하지만 그건 이미 알고 있었겠지?<br><page>')
    _st_new, _st_probs = wrap.fits(_ST_EN, _ST_KO, 'dialogue', 'dialogue/mes_ch#_#')
    case('a line break the script attaches to a control tag is reproduced',
         not _st_probs and _st_new.count('\n') == 1
         and _st_new.split('\n')[1].startswith('<lineheight=0>하지만'))
    case('a tag the profile does not call a break is not one',
         wrap.pages('가<br>나')[0] == 1 and wrap.rewrap('가<br>나', 392) == '가<br>나')
    case('freeform (engine-wrapped) source is not line-limited',
         accepts('The chest is empty.', '상자는 텅 비어 있다. ' * 12, kind='system',
                 group='system/treasure'))
    case('normal length accepted for dialogue capacity',
         accepts(long_en, '주변을 둘러보지만 밖으로 이어질 통로는 보이지 않는다.<key> 막다른 길이다.<br><page>',
                 group='dialogue/mes#_FM'))
    case('engine-wrapped source: stray newline is folded, not rejected',
         accepts('A terrace fronting on a small pond.', '작은 연못을\n마주한 테라스다.',
                 kind='system', group='system/help'))

print('== glossary gates ==')
# these assert against the project's own term table, so they need a built glossary
if GL:
    case('hard proper noun must use the fixed form',
         rejects('Frea calls out to Lippi.', '프로우가 리피를 부른다.',
                 needle='glossary'))
    case('fixed form split by wrapping is still accepted',
         accepts('Touch the Circle Pad.', '슬라이드\n패드를 조작한다.',
                 group='dialogue/mes_tutorial'))
    case('UI status label is not forced into narrative prose',
         'Dead' not in glossary.relevant(GL, ["You're profaning the dead!"],
                                         'dialogue'))
    case('UI status label is enforced in battle text',
         'Dead' in glossary.relevant(GL, ['Dead'], 'battle'))
else:
    for _n in ('hard proper noun must use the fixed form',
               'fixed form split by wrapping is still accepted',
               'UI status label is not forced into narrative prose',
               'UI status label is enforced in battle text'):
        skip(_n)
# scoping logic itself is testable without any project data
_synthetic = {'Frea': {'ko': '프레아', 'hard': True, 'families': []},
              'Dead': {'ko': '전투 불능', 'hard': False,
                       'families': ['battle']}}
case('a UI-scoped term is offered only inside its families',
     'Dead' in glossary.relevant(_synthetic, ['Dead'], 'battle')
     and 'Dead' not in glossary.relevant(_synthetic, ['Dead'], 'dialogue'))

print('== josa repair ==')
case('particle after a fixed proper noun is corrected',
     josa.fix_after('지오크은 검을 들었다', {'지오크'})[0] == '지오크는 검을 들었다')
case('eu-ro after a vowel-final syllable is corrected',
     josa.fix_eu_ro('서고으로 돌아왔다') == '서고로 돌아왔다')

# A particle after a RUNTIME substitution agrees with a syllable that does not
# exist until the engine draws the line. 2416 shipped rows had one guessed by the
# model - 1084 `는` against 500 `은` - which is wrong for about half the values the
# token can take, and the reader sees `아루스은`. The three outcomes below are the
# whole policy: resolve it where the title declares the rendering is fixed, write
# the both-forms particle where it is not, and refuse the row where the particle
# has no readable both-forms shape.
_jsroot = tempfile.mkdtemp(prefix='hanpatch-josa-')
json.dump({'title': 'js', 'platform': 'threeds', 'adapter': 'crimson_shroud',
           'target': 'ko', 'profile': 'p.json'},
          open(os.path.join(_jsroot, config.PROJECT_FILE), 'w'))


def _with_profile(prof, fn):
    json.dump(prof, open(os.path.join(_jsroot, 'p.json'), 'w'))
    _prev = config.root()
    config.set_root(_jsroot)
    try:
        return fn()
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


_JS_PROF = {'budget': {'default': 64}, 'engine_wraps': True,
            'movable_tags': ['{HERO}', '{I_NAME}', '{KEAFA}', '{MALIBELL}'],
            'substitution_values': {'{KEAFA}': '키파', '{MALIBELL}': '마리벨'}}


def _josa(text, prof=None):
    return _with_profile(prof or _JS_PROF, lambda: josa.auto(text))


case('a declared fixed substitution resolves to one particle',
     _josa('{KEAFA}은 웃었다')[0] == '{KEAFA}는 웃었다'
     and _josa('{MALIBELL}는 웃었다')[0] == '{MALIBELL}은 웃었다')
case('a runtime substitution gets the both-forms particle, not a guess',
     _josa('{HERO}은 검을 들었다')[0] == '{HERO}은(는) 검을 들었다'
     and _josa('{I_NAME}를 얻었다')[0] == '{I_NAME}을(를) 얻었다')
case('the both-forms shape follows Korean convention, not a mechanical join',
     _josa('{HERO}으로 정했다')[0] == '{HERO}(으)로 정했다'
     and _josa('{HERO}이라 불린다')[0] == '{HERO}(이)라 불린다')
case('a particle with no readable both-forms shape is refused, not invented',
     any('both-forms' in p for p in _josa('{HERO}였다')[1])
     and _josa('{HERO}였다')[0] == '{HERO}였다')
case('hand-written both-forms shapes are folded into one',
     {_josa('{HERO}' + v + ' 갔다')[0] for v in ('(은)는', '은/는', '은 (는)', '는(은)')}
     == {'{HERO}은(는) 갔다'})
# A line break between the token and its particle is the old wrapper's signature,
# and it also hid the particle from the resolver: 58 shipped rows carried both
# defects at once. A plain space in the same position is a wording decision and is
# left alone.
case('a particle pushed onto the next line is rejoined and then resolved',
     _josa('왜하면 {HERO}\n에게 물어봐')[0] == '왜하면 {HERO}에게 물어봐'
     and _josa('왜하면 {HERO}\n은 갔다')[0] == '왜하면 {HERO}은(는) 갔다'
     and _josa('왜하면 {HERO} 에게 물어봐')[0] == '왜하면 {HERO} 에게 물어봐')
case('a both-forms particle after real Korean is resolved instead of kept',
     _josa('마리벨은(는) 웃었다')[0] == '마리벨은 웃었다'
     and _josa('키파은(는) 웃었다')[0] == '키파는 웃었다')
# `placeholder_text` names ONE example rendering so the script book can be
# searched by what a player saw, and its {HERO} entry is a name the player renames
# at will. Resolving a particle from it would be correct only for the default name.
case('an example rendering is not evidence that a substitution is fixed',
     _josa('{HERO}은 갔다', dict(_JS_PROF, placeholder_text={'{HERO}': '아루스'},
                              substitution_values={}))[0]
     == '{HERO}은(는) 갔다')
case('a fixed rendering declared for an unknown token is refused',
     _prov_refuses(lambda: _josa('x', dict(_JS_PROF,
                                           substitution_values={'{NOPE}': '없음'})),
                   'not declared movable_tags'))

print('== Korean punctuation ==')
# The kuten and the touten are the Japanese source's punctuation. Converting them
# is not new; leaving the converted stop standing next to a mark that already ended
# the sentence was. Measured on the shipped DQ7 corpus: 7795 rows carried `….` and
# 470 `~.`, all of them this pipeline's own rendering of `……。` and `～。`.
def _punct(ko, lang='ja'):
    return _with_profile({'budget': {'default': 64}, 'engine_wraps': True,
                          'source_lang': lang},
                         lambda: tr.normalise_punctuation(ko))


case('the kuten becomes a full stop and the touten a comma',
     _punct('그렇군。 하지만、 아니다。') == '그렇군. 하지만, 아니다.')
case('a sentence does not end twice',
     _punct('불의 산이……。') == '불의 산이……'
     and _punct('그런가～。') == '그런가~'
     and _punct('정말!。') == '정말!')
case('a real full stop is not eaten',
     _punct('그렇군. 하지만 아니다.') == '그렇군. 하지만 아니다.')
case('whitespace in front of a closing mark is not a word gap',
     _punct('몰라 ……이런 생각을') == '몰라……이런 생각을'
     and _punct('그런 일이\n」') == '그런 일이」')
case('a Latin-source title keeps its authored fullwidth punctuation',
     _punct('。적이다！。 그가 신호를 보낸다.', 'en') == '。적이다！。 그가 신호를 보낸다.')

print('== manifest gates ==')
case('the digest changes when any value changes',
     manmod.digest({'a/b': 'x'}) != manmod.digest({'a/b': 'y'}))
case('the digest changes when a key is added',
     manmod.digest({'a/b': 'x'}) != manmod.digest({'a/b': 'x', 'a/c': 'x'}))
case('the digest is order independent',
     manmod.digest({'a/b': 'x', 'a/c': 'y'})
     == manmod.digest({'a/c': 'y', 'a/b': 'x'}))
# A seal built under an older ruleset is REFUSED by `manifest.load`, which is the
# point of the ruleset - it holds text the current rules would change. That is a
# skip with a stated reason here, never a crash halfway through the suite.
_seal_ruleset = None
if HAVE_CORPUS:
    _seal_ruleset = json.load(open(config.out('manifest.json'))).get('ruleset')
if HAVE_CORPUS and _seal_ruleset != manmod.RULESET:
    skip(f'manifest corpus cases (sealed under ruleset {_seal_ruleset}, this build '
         f'is {manmod.RULESET}: reseal with `hanpatch gates`)')
elif HAVE_CORPUS:
    doc = manmod.load()
    case('manifest holds a full corpus', len(doc['entries']) > 3000)
    tampered = dict(doc['entries'])
    first = sorted(tampered)[0]
    tampered[first] = tampered[first] + '!'
    case('tampered manifest is detected',
         manmod.digest(tampered) != doc['digest'])
    case('every shippable source key is in the manifest',
         all(f'{fam}/{it["key"]}' in doc['entries']
             for fam, items in json.load(open(config.src_path())).items()
             for it in items
             if not (tm.is_skip(it['en'], it['key']) or not it['en'].strip())))
    # The load-bearing claim of the language-neutralisation work is that a
    # space-separated source still seals byte-for-byte. Pinning the digest here
    # means a future change cannot alter it quietly: re-baselining becomes an
    # explicit, reviewed edit to this line.
    _BASELINE_DIGEST = ('0915bba6ffecb3678b734f022d917da84e84ea5b41edc511'
                        'fa4b7e54834dbeee')
    if len(doc['entries']) == 3262:
        case('the reference corpus still seals to its recorded digest',
             doc['digest'] == _BASELINE_DIGEST)
    else:
        skip('the recorded digest belongs to the 3262-entry reference corpus')
else:
    for _n in ('manifest holds a full corpus', 'tampered manifest is detected',
               'every shippable source key is in the manifest'):
        skip(_n)

print('== semantic QA gate binding ==')
man = (json.load(open(config.out('manifest.json'))) if HAVE_CORPUS
       else {'entries': {}, 'digest': ''})
qa = json.load(open(config.out('qa.json'))) if HAVE_CORPUS else {}
src_all = json.load(open(config.src_path())) if HAVE_CORPUS else {}
bykey = {f'{f}/{i["key"]}': i for f, items in src_all.items() for i in items}
if HAVE_CORPUS:
    case('every manifest value has a verdict keyed to that exact pair',
         all(qamod.pair_key(bykey[k]['jp']
                            if (tm.is_skip(bykey[k]['en'], bykey[k]['key'])
                                or not bykey[k]['en'].strip())
                            else bykey[k]['en'], v) in qa
             for k, v in man['entries'].items() if k in bykey))
else:
    skip('every manifest value has a verdict keyed to that exact pair')
case('an edited manifest value invalidates its verdict',
     qamod.pair_key('The danger is past.', '위험은 지나갔다.') !=
     qamod.pair_key('The danger is past.', '위험은 지나갔다!'))
case('a layout-only rewrap keeps the same wording identity',
     qamod.wording_key('ja', '소중히\n여기는 마음') ==
     qamod.wording_key('ja', '소중히 여기는\n마음'))
case('wording identity still rejects a non-whitespace edit',
     qamod.wording_key('ja', '기적이라는 걸') !=
     qamod.wording_key('ja', '기이라는 걸'))
case('a defect disposition blocks release',
     qagate.verdict_problem({'a': 4, 'f': 5, 'd': 'defect', 'judge': 'j',
                             'en': 'en', 'ko': 'ko', 'r': 'fishbone 오역'},
                            'en', 'ko', '') is not None)
case('a policy disposition blocks release without a waiver',
     qagate.verdict_problem({'a': 5, 'f': 5, 'd': 'policy', 'judge': 'j',
                             'en': 'en', 'ko': 'ko', 'r': '표기 선호 차이'},
                            'en', 'ko', '') is not None)
case('an unknown judge id is rejected',
     qagate.verdict_problem({'a': 5, 'f': 5, 'd': 'pass', 'judge': 'forged',
                             'en': 'en', 'ko': 'ko', 'r': ''},
                            'en', 'ko', '') is not None)
_qamod = qamod
case('a clean pass verdict from a configured judge is accepted',
     qagate.verdict_problem({'a': 5, 'f': 5, 'd': 'pass',
                             'judge': _qamod.JUDGES[0],
                             'en': 'en', 'ko': 'ko', 'r': ''},
                            'en', 'ko', 'other') is None)
case('the packer revalidates QA in-process, not just the token',
     'qagate.validate(' in open(os.path.join(ROOT, 'hanpatch/pipeline.py')).read())
if HAVE_CORPUS:
    case('a coordinated manifest+token edit is rejected by revalidation',
         bool(qagate.validate({sorted(man['entries'])[0]: '조작된 값'})[0]))
else:
    skip('a coordinated manifest+token edit is rejected by revalidation')
case('the judge reader never synthesises a disposition',
     "d = 'pass' if" not in open(os.path.join(ROOT, 'hanpatch/qa.py')).read())
def _src_of(it):
    en = it['en']
    if tm.is_skip(en, it['key']) or not en.strip():
        return it.get('jp', en)
    return en


_wp = config.out('qa_waivers.json')
_waivers = json.load(open(_wp)) if os.path.exists(_wp) else {}
case('every waiver hash equals pair_key(source, shipped value)',
     all(qamod.pair_key(_src_of(bykey[w['key']]), man['entries'][w['key']]) == pk
         for pk, w in _waivers.items()
         if w['key'] in man['entries'] and w['key'] in bykey))
case('a waiver with a foreign key is rejected',
     qagate.waiver_problem({'key': 'x/y', 'category': 'JP_NAMING',
                            'reason': '충분히 긴 이유 문장'}, 'a/b') is not None)
case('an empty waiver object is rejected',
     qagate.waiver_problem({}, 'a/b') is not None)
case('an unknown waiver category is rejected',
     qagate.waiver_problem({'key': 'a/b', 'category': 'WHATEVER',
                            'reason': '충분히 긴 이유 문장'}, 'a/b') is not None)
case('a forged 5/5 verdict without judge metadata is rejected',
     qagate.verdict_problem({'a': 5, 'f': 5, 'd': 'pass'}, 'en', 'ko', '')
     is not None)
case('a verdict carrying a different pair is rejected',
     qagate.verdict_problem({'a': 5, 'f': 5, 'd': 'pass', 'judge': 'x',
                             'en': 'other', 'ko': 'ko'}, 'en', 'ko', '')
     is not None)
case('a defect disposition blocks even at score 4',
     qagate.verdict_problem({'a': 4, 'f': 4, 'd': 'defect',
                             'judge': _qamod.JUDGES[0],
                             'en': 'en', 'ko': 'ko', 'r': '조사 오류'},
                            'en', 'ko', '') is not None)
case('a producer may not judge its own output',
     qagate.verdict_problem({'a': 5, 'f': 5, 'd': 'pass',
                             'judge': _qamod.JUDGES[0], 'en': 'en',
                             'ko': 'ko'}, 'en', 'ko', _qamod.JUDGES[0])
     is not None)
# The panel must separate "this verdict is not evidence" from "this verdict found a
# defect". Conflating them deadlocked 25152 DQ7 pairs: the judging pass refuses to count
# a verdict from the producing model toward coverage, so it reported nothing left to
# judge, while the gate treated that same record as a permanent block that no repair
# could clear (verdicts are kept forever by design).
_P1 = 'agy:gemini-3-pro'
_P2 = 'agy:claude-sonnet-4.6'
_PROD = 'codex1:gpt-5.6-luna'
_SELF = 'codex2:gpt-5.6-luna'          # a sibling ACCOUNT of the producing model


def _v(judge, d='pass', a=5, f=5):
    return {'a': a, 'f': f, 'd': d, 'judge': judge, 'en': 'en', 'ko': 'ko', 'r': ''}


case('a self-serving pass does not veto an otherwise independent panel',
     qagate.panel_problem([_v(_SELF), _v(_P1), _v(_P2)], 'en', 'ko', _PROD) is None)
case('a self-serving pass is not counted toward the panel',
     qagate.panel_problem([_v(_SELF), _v(_P1)], 'en', 'ko', _PROD) is not None)
case('a pair judged only by its own model never passes',
     qagate.panel_problem([_v(_SELF), _v(_PROD)], 'en', 'ko', _PROD) is not None)
case('a defect from the producing model still blocks - it is against interest',
     qagate.panel_problem([_v(_SELF, d='defect', a=2), _v(_P1), _v(_P2)],
                          'en', 'ko', _PROD) is not None)
case('a corrupt score blocks even when the judge is disqualified',
     qagate.panel_problem([_v(_SELF, a=70), _v(_P1), _v(_P2)],
                          'en', 'ko', _PROD) is not None)
# The agy-c gateway answered every request as Gemini 3.6 Flash under three lane names.
# `qarelabel` renames those verdicts to the model that actually answered, so that name has
# to be a known judge identity - otherwise 39236 relabelled verdicts read as forgeries and
# blocked 13002 shipped pairs - while the lanes themselves must never be callable again.
case('the relabelled true identity is a known judge',
     qarelabel.TRUE_IDENTITY in qamod.JUDGES)
case('the retired identity is never dialled by a panel run',
     qarelabel.TRUE_IDENTITY not in qamod.active_judges())
case('a revoked gateway lane is never dialled by a panel run',
     not [j for j in qamod.active_judges() if j in qamod.REVOKED_GATEWAY_LANES])
# The lanes are now DELETED, not merely un-dialled: they are absent from the identity set too.
# That is sound only because no verdict names them - `qarelabel` had already rewritten all
# 39236 - so nothing in the ledger can be rejected as `unknown judge` by their removal.
case('a revoked lane is not a recorded identity either, since no verdict names one',
     not [j for j in qamod.JUDGES if j in qamod.REVOKED_GATEWAY_LANES])
case('a revoked lane name still collapses to its sibling model if it ever reappears',
     qamod.lane_model('agy:gemini-3-pro-biz') == qamod.lane_model('agy:gemini-3-pro'))
# Bit-rot in the ledger is not a vote and must not be treated as one: a score of 70 on
# this corpus blocked its pair permanently, because no number of clean judges can outvote
# a record the gate reads as corruption. `qapurge` removes exactly those and nothing else
# - a purge that could drop a defect verdict would be a way to launder a bad translation.
_GOOD = _qamod.JUDGES[0]
_PK = qamod.pair_key('en', 'ko')


def _rec(judge=_GOOD, d='pass', a=5, f=5, en='en', ko='ko'):
    return {'a': a, 'f': f, 'd': d, 'judge': judge, 'en': en, 'ko': ko, 'r': ''}


case('a score outside 1..5 is damage, not a verdict',
     qapurge.record_damage(_PK, _rec(a=70)) is not None)
case('a record that does not hash to its own key is damage',
     qapurge.record_damage(_PK, _rec(en='other')) is not None)
case('a defect verdict is never purged',
     qapurge.record_damage(_PK, _rec(d='defect', a=2)) is None)
case('a clean verdict is never purged',
     qapurge.record_damage(_PK, _rec()) is None)
case('purging keeps the surviving verdicts of a partly damaged pair',
     qapurge.purge({_PK: [_rec(a=70), _rec(d='defect', a=2)]})
     == {_PK: [_rec(d='defect', a=2)]})
case('a pair with nothing but damage is dropped, not left empty',
     qapurge.purge({_PK: [_rec(a=70)]}) == {})
case('purging is idempotent',
     not qapurge.plan(qapurge.purge({_PK: [_rec(a=70), _rec()]}))[0])

# Discovery-by-directory is right for CALLING an account and wrong for RECOGNISING one.
# When `codex3` left the disk it took 98,707 recorded verdicts out of the identity set with
# it, and the next reseal had the gate reject 26,719 shipped pairs as `unknown judge` -
# coverage those calls had already paid for. The Claude side already had this list; the
# Codex side did not, and the two are the same rule.
case('a departed judge account keeps its identity',
     all(f'codex{a}:{qamod.CODEX_MODEL}' in qamod.JUDGES
         for a in qamod.DEPARTED_CODEX_ACCOUNTS))
def _pool_with(spec):
    prev = os.environ.get('HANPATCH_QA_MODELS')
    os.environ['HANPATCH_QA_MODELS'] = spec
    try:
        return qamod.active_judges()
    finally:
        if prev is None:
            os.environ.pop('HANPATCH_QA_MODELS', None)
        else:
            os.environ['HANPATCH_QA_MODELS'] = prev


_departed_lane = next((lane for lane in qamod.JUDGES if qamod.departed(lane)), None)
if _departed_lane:
    # Identity and runtime are separate lists. Naming an account that is not on the box is
    # refused with a diagnostic rather than handed to a provider factory that returns None.
    case('a departed account is refused as a runtime lane, not silently dropped',
         _prov_refuses(lambda: _pool_with(_departed_lane), 'departed judge lane'))
else:
    skip('departed judge lane refusal (every listed account is present on this box)')

# A verdict is filed under the exact pair a judge saw, so a reseal that only re-applies
# the pipeline's own deterministic passes orphans it - measured on DQ7 when the
# description panels got their own budgets: 61114 of 78642 sealed rows lost their verdict
# without a single word being rewritten. `qacarry` moves a verdict only when running
# today's full ruleset over the exact string that was judged reproduces the sealed string,
# which is a proof rather than a similarity.
_carry_root = tempfile.mkdtemp(prefix='hanpatch-qacarry-')


# The fixture's source lines are 56px, which holds `가나` but not `가나 다라`, so the
# wrapper's break is the thing being carried. Latin `a b` is 22px - narrower than two
# Hangul syllables - and a row measured against its own source lines is refused there
# before any derivation can be attempted, which is a property of the fixture rather
# than of the rule under test.
_CARRY_EN = 'aaa bbb\naaa bbb\n'


def _carry_fixture(sealed, judged, en=_CARRY_EN):
    """A one-row project whose ledger holds `judged` and whose manifest ships `sealed`."""
    json.dump({'title': 'c', 'platform': 'threeds', 'adapter': 'crimson_shroud',
               'target': 'ko', 'profile': 'p.json'},
              open(os.path.join(_carry_root, config.PROJECT_FILE), 'w'))
    prof = {'budget': {'default': 64}, 'capacity': {'fam': 4}, 'engine_wraps': False}
    if _HAVE_EW_FONT_EARLY:
        prof['font_src'] = [_EW_FONT_EARLY]
        prof['font_out'] = [_EW_FONT_EARLY]
    json.dump(prof, open(os.path.join(_carry_root, 'p.json'), 'w'))
    os.makedirs(os.path.join(_carry_root, 'work', 'ko'), exist_ok=True)
    json.dump({'fam': [{'key': 'k1', 'en': en, 'jp': ''}]},
              open(os.path.join(_carry_root, 'work', 'text_src.json'), 'w'),
              ensure_ascii=False)
    entries = {'fam/k1': sealed}
    json.dump({'ruleset': manmod.RULESET, 'generated': '', 'count': 1,
               'digest': manmod.digest(entries), 'entries': entries},
              open(os.path.join(_carry_root, 'work', 'ko', 'manifest.json'), 'w'),
              ensure_ascii=False)
    doc = {qamod.pair_key(en, judged):
           [_rec(judge=j, en=en, ko=judged) for j in _qamod.JUDGES[:2]]}
    json.dump(doc, open(os.path.join(_carry_root, 'work', 'ko', 'qa.json'), 'w'),
              ensure_ascii=False)
    return doc


def _carry_plan(sealed, judged, en=_CARRY_EN):
    doc = _carry_fixture(sealed, judged, en)
    _prev = config.root()
    config.set_root(_carry_root)
    try:
        return doc, qacarry.plan(doc)[0]
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


if _HAVE_EW_FONT_EARLY:
    # Whitespace moved: the wrapper put the break somewhere else.
    _doc, _moves = _carry_plan('\uac00\ub098\n\ub2e4\ub77c\n', '\uac00\ub098 \ub2e4\ub77c\n')
    case('a verdict carries onto the value the rules derive from the judged text',
         len(_moves) == 1)
    _carried = qacarry.carry(_doc, _moves) if _moves else 0
    _moved = _doc[_moves[0][2]] if _moves else []
    case('the carried record names the pair it was inherited from',
         _carried == 2 and all(rec.get('carried_from') == _moves[0][1]
                               for rec in _moved))
    # Filed under the pair being SHIPPED, with the judged text kept verbatim beside it -
    # a record whose stored pair disagrees with its key is what the gate reads as a
    # corrupt ledger, and the judged text is what makes the inheritance re-checkable.
    case('the carried record is filed under the pair it is shipped for',
         all(rec['ko'] == _moves[0][3] and rec['ko_judged'] == '\uac00\ub098 \ub2e4\ub77c\n'
             for rec in _moved))
    case('the carried record names which ground moved it',
         all(rec['carried_by'] == 'derivation' for rec in _moved))
    # The weaker ground, and the reason it exists: a source space the wrapper turns into a
    # line break regroups the units around a substitution token, so neither string derives
    # the other while not one character of the wording differs.
    case('wording identity moves a separator but never adds or removes one',
         qamod.wording_key('ja', '\uc18c\uc911\ud788\n\uc5ec\uae30\ub294')
         == qamod.wording_key('ja', '\uc18c\uc911\ud788 \uc5ec\uae30\ub294')
         and qamod.wording_key('ja', '\uc18c\uc911\ud788')
         != qamod.wording_key('ja', '\uc18c\uc911\ud558'))
    # Korean spacing is orthography. Deleting whitespace outright made `아루스왕자` and
    # `아루스 왕자` one wording, so a judge that had filed "띄어쓰기가 누락됨" against the
    # first carried its defect onto the second, where the spacing had just been fixed.
    case('a missing space is a different wording, not a different layout',
         qamod.wording_key('ja', '\uc544\ub8e8\uc2a4\uc655\uc790')
         != qamod.wording_key('ja', '\uc544\ub8e8\uc2a4 \uc655\uc790'))
    case('the gate accepts a carried verdict whose inheritance holds',
         all(qagate.record_problem(rec, _CARRY_EN, _moves[0][3]) is None
             for rec in _moved))
    # Every carry rule is checked by the GATE, not trusted from the command that wrote it.
    case('a carry that names a pair it was not judged under is refused',
         qagate.record_problem(dict(_moved[0], carried_from='0' * 16),
                               _CARRY_EN, _moves[0][3])
         == 'carried verdict does not name the pair it was judged under')
    case('a half-written carry blocks instead of reading as an ordinary verdict',
         'incomplete carried verdict' in (qagate.record_problem(
             {k: v for k, v in _moved[0].items() if k != 'carried_ruleset'},
             _CARRY_EN, _moves[0][3]) or ''))
    # A record that stores the exact text it was judged on makes no inheritance claim, so
    # naming a source pair does not turn on the carry rules. 307669 ledger records predate
    # this command and are ordinary verdicts by every rule that applies to them.
    case('a record that stores the text it was judged on is not a carry claim',
         qagate.record_problem(
             _rec(judge=_qamod.JUDGES[0], en=_CARRY_EN, ko='\uac00\ub098\n\ub2e4\ub77c\n')
             | {'carried_from': '0' * 16},
             _CARRY_EN, '\uac00\ub098\n\ub2e4\ub77c\n') is None)
    # A derivation proven under one ruleset can be false under the next, so the stamp is
    # what stops a stale inheritance from surviving a ruleset change unnoticed.
    case('a carry proven under a superseded ruleset is refused',
         're-run' in (qagate.record_problem(dict(_moved[0], carried_ruleset='0'),
                                            _CARRY_EN, _moves[0][3]) or ''))
    # The weaker ground is re-proved from the record on every run, never trusted from the
    # stamp: a carry made when a missing space still looked like a moved one has to stop
    # counting the moment the rule tightens.
    _bad_wording = dict(_moved[0], carried_by='wording',
                        ko_judged='\uac00\ub098\ub2e4\ub77c\n',
                        carried_from=qamod.pair_key(_CARRY_EN, '\uac00\ub098\ub2e4\ub77c\n'))
    case('a wording carry whose identity no longer holds is refused',
         'no longer holds' in (qagate.record_problem(
             _bad_wording, _CARRY_EN, _moves[0][3]) or ''))
    _rdoc = {'p': [_bad_wording, _rec(judge=_qamod.JUDGES[1], en=_CARRY_EN,
                                      ko=_moves[0][3])]}
    case('revoking a stale carry keeps the verdicts that still stand',
         qacarry.revoke_stale_carries(_rdoc) == 1 and len(_rdoc['p']) == 1)
    case('a pair left with nothing after revocation is dropped, not left empty',
         qacarry.revoke_stale_carries({'p': [_bad_wording]}) == 1)
    _prev_root = config.root()
    config.set_root(_carry_root)
    try:
        case('carrying is idempotent', not qacarry.plan(_doc)[0])
    finally:
        if os.path.exists(os.path.join(_prev_root, config.PROJECT_FILE)):
            config.set_root(_prev_root)
    # A judge already on the target must not be counted twice: two records from one lane
    # would let a single judge satisfy a panel that requires independent ones.
    _doc2, _moves2 = _carry_plan('\uac00\ub098\n\ub2e4\ub77c\n', '\uac00\ub098 \ub2e4\ub77c\n')
    _target2 = _moves2[0][2]
    _doc2[_target2] = [_rec(judge=_qamod.JUDGES[0], en=_CARRY_EN,
                            ko='\uac00\ub098\n\ub2e4\ub77c\n')]
    qacarry.carry(_doc2, _moves2)
    case('a lane already on the target is not duplicated by the carry',
         len({rec['judge'] for rec in _doc2[_target2]}) == len(_doc2[_target2]))
    # Wording changed: not the same claim, and no rule derives one from the other.
    case('a verdict does not carry onto different wording',
         not _carry_plan('\uac00\ub098\n\ub9c8\ubc14\n', '\uac00\ub098 \ub2e4\ub77c\n')[1])
    # A waiver is an operator decision about one exact translation. It re-keys on the same
    # proof and never on the manifest key alone - 658 of them were reported stale after a
    # reseal, still true and filed against text the build no longer ships.
    _wdoc = _carry_fixture('\uac00\ub098\n\ub2e4\ub77c\n', '\uac00\ub098 \ub2e4\ub77c\n')
    _wfrom = qamod.pair_key(_CARRY_EN, '\uac00\ub098 \ub2e4\ub77c\n')
    _wv = {_wfrom: {'key': 'fam/k1', 'category': 'JUDGE_ERROR',
                    'reason': 'recorded by the operator for this exact row'}}
    _prev_root = config.root()
    config.set_root(_carry_root)
    try:
        _wmoves = qacarry.plan(_wdoc, _wv)[1]
        case('a waiver re-keys onto the pair now shipped', len(_wmoves) == 1)
        case('a waiver move records its ground too', _wmoves[0][3] in ('derivation',
                                                                      'wording'))
        qacarry.move_waivers(_wv, _wmoves)
        case('the waiver moves rather than being copied, so nothing goes stale',
             _wfrom not in _wv and len(_wv) == 1)
        # Two manifest keys may share one pair, so two waivers can re-key onto the same
        # target. A pair carries exactly one, and the duplicate is dropped rather than
        # left behind to be reported as stale.
        _wdup = {_wfrom: {'key': 'fam/k1', 'category': 'JUDGE_ERROR',
                          'reason': 'a duplicate decision about identical text'},
                 next(iter(_wv)): next(iter(_wv.values()))}
        case('a duplicate waiver on a shared pair is superseded, not left stale',
             qacarry.move_waivers(_wdup,
                                  [('fam/k1', _wfrom, next(iter(_wv)), 'derivation')])
             == (0, 1) and _wfrom not in _wdup)
        case('the moved waiver records the pair it was written against',
             next(iter(_wv.values()))['carried_from'] == _wfrom)
        case('re-keying waivers is idempotent', not qacarry.plan(_wdoc, _wv)[1])
        # A waiver the build cannot use and no ground can move is obsolete - it grants
        # nothing where it sits and the gate refuses the build while it is there. It is
        # REPORTED, and removed only when `--prune` says so.
        _obs = {'0' * 16: {'key': 'fam/k1', 'category': 'JUDGE_ERROR',
                           'reason': 'written against text nobody ships'}}
        _stale = qagate.validate(manmod.load()['entries'])[2]
        case('staleness comes from the gate, not a second copy of the rule',
             qacarry.obsolete_waivers(_wdoc, _obs, [])
             == sorted(p for p in _stale if p in _obs))
        case('a waiver that can still move is not called obsolete',
             qacarry.obsolete_waivers(_wdoc, _obs, [('fam/k1', '0' * 16, 'x', 'wording')])
             == [])
        # A waiver whose translation is not derivable from the shipped one stays put: it
        # was a decision about different text.
        _wdoc2 = _carry_fixture('\uac00\ub098\n\ub9c8\ubc14\n', '\uac00\ub098 \ub2e4\ub77c\n')
        case('a waiver does not re-key onto different wording',
             not qacarry.plan(_wdoc2, {_wfrom: dict(_wv and next(iter(_wv.values())))})[1])
    finally:
        if os.path.exists(os.path.join(_prev_root, config.PROJECT_FILE)):
            config.set_root(_prev_root)
else:
    skip('qacarry proof rules (no built reference font to measure with)')
_pipe = open(os.path.join(ROOT, 'hanpatch/pipeline.py')).read()
case('the packer requires the approved manifest digest',
     'approve(' in _pipe and 'SKIP_GATE' not in _pipe)
import ast as _ast  # noqa: E402
# The gate sequence lives in the inner runner; the public `gates` is the wrapper
# that revokes the approval token when a gate fails, so the order analysis has to
# read the runner and the wrapper has to be proven to delegate to it.
_pipefns = {n.name: n for n in _ast.parse(_pipe).body
            if isinstance(n, _ast.FunctionDef)}
_gatefn = _pipefns.get('_gates') or _pipefns['gates']
_refs = []
for _n in _ast.walk(_gatefn):
    if isinstance(_n, _ast.Attribute) and isinstance(_n.value, _ast.Name):
        _refs.append(((_n.lineno, _n.col_offset), f'{_n.value.id}.{_n.attr}'))
_seq = [r for _, r in sorted(_refs)]
_want = ['glossary.build', 'capacity.build', 'materialize.main', 'audit.main',
         'manifest.build', 'qagate.validate']
case('the gates run in the order glossary->capacity->materialize->audit'
     '->manifest->qagate',
     [c for c in _seq if c in _want] == _want)
case('approval happens only after the QA panel validates',
     _seq.index('qagate.validate') < _seq.index('qagate.approve'))
# The floor is enforced through `note`, so approving before the last `note` call
# would hand a failed run a release-ready token.
case('the qagate floor is enforced before the approval token is written',
     _seq.index('qagate.approve') > max(
         i for i, c in enumerate(_seq) if c == 'qagate.LAST_EXAMINED'))
# The pipeline is the ONLY authority for the approval token. `qagate.main` runs
# the panel in isolation, without the five gates before it, without the input
# floors and without re-deriving the digest, so re-adding an `approve()` call
# there would restore a second, weaker authority for the same artifact with a
# green suite.
_qagate_src = open(os.path.join(ROOT, 'hanpatch/qagate.py')).read()
_qamain = next((n for n in _ast.parse(_qagate_src).body
                if isinstance(n, _ast.FunctionDef) and n.name == 'main'), None)
_main_calls = [] if _qamain is None else [
    getattr(n.func, 'id', getattr(n.func, 'attr', ''))
    for n in _ast.walk(_qamain) if isinstance(n, _ast.Call)]
case('the report-only qa panel never writes an approval token',
     _qamain is not None and 'approve' not in _main_calls
     and 'revoke' in _main_calls)
_wrapper = _pipefns['gates']
_wrapper_calls = [f'{n.value.id}.{n.attr}' for n in _ast.walk(_wrapper)
                  if isinstance(n, _ast.Attribute) and isinstance(n.value, _ast.Name)]
case('a failed gate run revokes the approval token',
     'qagate.revoke' in _wrapper_calls
     and any(isinstance(n, _ast.Call) and getattr(n.func, 'id', '') == '_gates'
             for n in _ast.walk(_wrapper)))
_adapter_srcs = [os.path.join(ROOT, 'hanpatch/adapter.py')] + [
    os.path.join(ROOT, 'hanpatch/adapters', f)
    for f in os.listdir(os.path.join(ROOT, 'hanpatch/adapters'))
    if f.endswith('.py')]
_leak = [(p, m) for p in _adapter_srcs
         for m in ('translate', 'glossary', 'josa', 'providers', 'wrap')
         if f'import {m}' in open(p).read()]
case('the container layer never imports the wording layer', not _leak)

if HAVE_CORPUS:
    print('== corrected-string regressions ==')
    _man = json.load(open(config.out('manifest.json')))['entries']
    case('the alchemical stone is not a tombstone',
         '비석' not in _man['item/item_001_help'])
    case('무얼 하겠는가 is spaced correctly',
         '무얼하겠는가' not in _man['dialogue/mes21_FM_001'])
    case('the ring band is a ring, not a belt',
         '띠를 장식' not in _man['arms_help/arms_238_help'])
    for _k, _bad in [('dialogue/mes14_FM_001', '없다, 라고'),
                     ('dialogue/mes14_FM_002', '정면으로 꽂힌다'),
                     ('dialogue/mes14_FM_004', '공격을 포효한다'),
                     ('dialogue/mes24_FM_001', '보물상자가 둔 곳')]:
        case(f'{_k} no longer contains {_bad!r}', _bad not in _man[_k])


else:
    skip('corrected-string regressions (needs a translated corpus)')

print('== glyph authority ==')
if HAVE_TARGET_FONT:
    case('glyph coverage comes from the built fonts',
         tr._in_font('가') and not tr._in_font('\u4e00'))
else:
    try:
        _real_in_font('가')
        _closed = False
    except SystemExit as e:
        _closed = 'glyph authority' in str(e) or 'target font' in str(e)
    case('the glyph gate fails closed when no target font is built', _closed)
    skip('glyph coverage comes from the built fonts (needs built fonts)')

# ---------------------------------------------------------------- source language
# Every case below proves a heuristic that was silently Latin-only now fires on a
# spaceless source, and is inert for `source_lang == 'en'`. The module-level
# constants of translate/glossary/wrap are built from the profile at import time,
# so a Japanese profile has to be exercised in its own interpreter.
print('== japanese source (M0b) ==')
_JP_PROFILE = {
    'source_lang': 'ja',
    'fullwidth_is_content': False,
    # residual_script_flag is deliberately NOT declared here: the AUTO rule must
    # supply kana+kanji for a Japanese source. A second fixture below declares it
    # explicitly, so removing the AUTO resolution fails this project's cases.
    'kanji_allowlist': [],
    # A non-Latin source must declare its own measured width: the pipeline now
    # refuses to inherit the reference title's 384px, because a budget nobody
    # measured lets the capacity gate pass while text runs off the screen.
    'budget': {'default': 256},
    # Whether the engine lays out a row that carries no break is a measured
    # title fact with no default, for the same reason the width has none: a row
    # assumed engine-laid-out is never measured at all. This fixture declares
    # the reference behaviour so its subject stays the Japanese-source rules.
    'engine_wraps': True,
    'terms': {'勇者': '용사'},
    'hard_terms': ['勇者'],
    'judge_policy': '[정책] 원문 표기를 기준으로 판단한다.',
}
_jp_root = tempfile.mkdtemp(prefix='hanpatch-test-ja-')
json.dump(_JP_PROFILE, open(os.path.join(_jp_root, 'profile.json'), 'w'))
json.dump({'title': 'JP fixture', 'platform': 'threeds', 'adapter': 'crimson_shroud',
           'target': 'ko', 'profile': 'profile.json'},
          open(os.path.join(_jp_root, config.PROJECT_FILE), 'w'))


def jp_probe(body):
    """Run `body` in a fresh interpreter bound to the Japanese fixture project.

    `body` prints one JSON value. The glyph authority is stubbed exactly as it is
    for this harness's own logic cases, because no font is built here.
    """
    code = ('import json,sys\n'
            f'sys.path.insert(0, {ROOT!r})\n'
            'from hanpatch import config, glossary, qa, translate as tr, wrap\n'
            'tr._in_font = lambda ch: True\n' + body)
    env = dict(os.environ, HANPATCH_PROJECT=_jp_root)
    out = subprocess.run([sys.executable, '-c', code], capture_output=True,
                         text=True, env=env)
    if out.returncode != 0:
        print('        probe failed: ' + (out.stderr.strip().splitlines() or [''])[-1])
        return None
    return json.loads(out.stdout.strip().splitlines()[-1])


_jp = jp_probe(
    "gl = {'勇者': '용사'}\n"
    "subset = glossary.relevant(gl, ['むかし勇者がいた。'])\n"
    "_, omitted = tr.check('むかし勇者がいた。', '옛날에 영웅이 있었다.', subset)\n"
    "_, kept = tr.check('むかし勇者がいた。', '옛날에 용사가 있었다.', subset)\n"
    "_, raw = tr.check('こんにちは世界', 'こんにちは世界', {})\n"
    "_, tagonly = tr.check('<player>', '<player>', {})\n"
    "_, digits = tr.check('255', '255', {})\n"
    # The production path builds the prompt subset with relevant() first, so a
    # term the prefilter cannot see never reaches enforcement at all. Both halves
    # must therefore look through markup and row breaks for a spaceless source.
    "split_tag = 'むかし勇<color=red>者<color=default>がいた。'\n"
    "split_nl = 'むかし勇\\n者がいた。'\n"
    "sub_tag = glossary.relevant(gl, [split_tag])\n"
    "sub_nl = glossary.relevant(gl, [split_nl])\n"
    # Layout measurement needs a built font this fixture has no reason to carry,
    # and a wrapped row would fail on measurement before enforcement is reached.
    # These two cases are about term matching only, so measurement is stubbed for
    # exactly their duration; the real layout gates run in corpus mode.
    "_fits = wrap.fits\n"
    "wrap.fits = lambda en, ko, kind='default', group=None, preserve_layout=False: (ko, [])\n"
    "_, ptag = tr.check(split_tag, '옛날에 영웅이<color=red>가<color=default> 있었다.', sub_tag)\n"
    "_, pnl = tr.check(split_nl, '옛날에 영웅이\\n있었다.', sub_nl)\n"
    "wrap.fits = _fits\n"
    "print(json.dumps({'subset': subset, 'hard': '勇者' in glossary.hard(),\n"
    "                  'omitted': omitted, 'kept': kept, 'raw': raw,\n"
    "                  'tagonly': tagonly, 'digits': digits,\n"
    "                  'sub_tag': sub_tag, 'sub_nl': sub_nl,\n"
    "                  'ptag': ptag, 'pnl': pnl,\n"
    "                  'residual': config.prof('residual_script_flag'),\n"
    "                  'prompt': tr.SYSTEM_PROMPT, 'judge': qa.system_prompt()}))")

# A probe that cannot run is a FAILURE, not a skip: every Japanese-source
# assertion lives inside it, so treating a crashed fixture as "skipped" would let
# the whole M0b surface disappear while the suite still exits 0.
case('the japanese-source fixture runs at all', _jp is not None)
if _jp is not None:
    case('a spaceless Japanese term is found by the glossary subset',
         _jp['subset'] == {'勇者': '용사'})
    case('a declared Japanese hard term is promoted without orthography',
         _jp['hard'] is True)
    case('a Japanese hard term omitted from the translation is flagged',
         any('용사' in p for p in _jp['omitted']))
    # Discriminating form: the correct rendering must produce NO problem at all,
    # so the case also fails if enforcement starts rejecting valid rows.
    case('the same row using the fixed form is accepted', _jp['kept'] == [])
    # A spaceless source hides a term behind markup and row breaks unless BOTH
    # the relevance prefilter and enforcement look through them.
    case('a Japanese term split by markup still reaches the prompt subset',
         _jp['sub_tag'] == {'勇者': '용사'})
    case('a Japanese term split by a row break still reaches the prompt subset',
         _jp['sub_nl'] == {'勇者': '용사'})
    case('a Japanese term split by markup is still enforced',
         any('용사' in p for p in _jp['ptag']))
    case('a Japanese term split by a row break is still enforced',
         any('용사' in p for p in _jp['pnl']))
    case('an untranslated Japanese row is flagged, not passed',
         any('no hangul' in p for p in _jp['raw'])
         and any('kana' in p for p in _jp['raw'])
         and any('kanji' in p for p in _jp['raw']))
    # The guard must demand Hangul only where the source carries Japanese: a
    # placeholder-only or numeric row has nothing to translate.
    case('a tag-only row is not demanded to produce hangul',
         not any('no hangul' in p for p in _jp['tagonly']))
    case('a digits-only row is not demanded to produce hangul',
         not any('no hangul' in p for p in _jp['digits']))
    case('a japanese profile gets residual detection without declaring it',
         _jp['residual'] == 'kana+kanji')
    case('the translator prompt declares the Japanese source',
         '일본어→' in _jp['prompt'])
    case('the translator rule 5 forbids leaving Japanese, not English',
         '일본어(가나·한자)를 그대로 남기지 않는다' in _jp['prompt']
         and '영어 단어를 그대로 남기지 않는다' not in _jp['prompt'])
    case('the fullwidth-Latin authoring rule is dropped when not declared',
         '전각 영문' not in _jp['prompt'])
    case('the judge prompt declares the Japanese source and the title policy',
         '일본어' in _jp['judge'] and '[정책]' in _jp['judge'])
    # The core judge template must not carry another title's naming policy, its
    # battle-log conventions or an English-edition precedence rule.
    case('the core judge prompt carries no foreign title policy',
         not any(n in _jp['judge']
                 for n in ('큐어 리프', '전투 로그', 'jp_original', '영어판'))
         and 'adequacy' in _jp['judge'])

# Whole-term matching is one matcher with two contracts: OFFERING a term to a
# prompt folds case, ENFORCING a fixed rendering does not. Collapsing them
# breaks the reference build, so the asymmetry is pinned here.
case('offering a term folds case but enforcing it does not',
     glossary.matches_term('paling', 'Behind the Paling.', fold_case=True)
     and not glossary.matches_term('paling', 'Behind the Paling.'))

print('== source language declaration (M0b) ==')
_unknown = subprocess.run(
    [sys.executable, '-c',
     'import json,sys,os,tempfile\n'
     f'sys.path.insert(0, {ROOT!r})\n'
     'root = tempfile.mkdtemp()\n'
     "json.dump({'source_lang': 'kl'}, open(os.path.join(root, 'profile.json'), 'w'))\n"
     "json.dump({'title': 'x', 'platform': 'threeds', 'adapter': 'crimson_shroud',\n"
     "           'target': 'ko', 'profile': 'profile.json'},\n"
     "          open(os.path.join(root, 'hanpatch.json'), 'w'))\n"
     "os.environ['HANPATCH_PROJECT'] = root\n"
     'from hanpatch import config\n'
     "print('ACCEPTED ' + repr(config.prof('source_lang')))\n"],
    capture_output=True, text=True)
# The pipeline refuses an unimplemented language by exiting, so the evidence is
# the non-zero status plus the offending value named in the diagnostic.
_refused = (_unknown.stdout + _unknown.stderr).strip()
case('an undeclared source language is refused, not guessed',
     _unknown.returncode != 0 and 'ACCEPTED' not in _unknown.stdout
     and 'kl' in _refused and 'en, ja' in _refused)

# `config.set_root` promises to repoint the WHOLE pipeline. Modules cache
# profile facts at import time, so a switch that leaves those caches behind keeps
# translating under the previous title while the accessor already reports the new
# one. Run in its own interpreter so the switch cannot contaminate this suite.
_reload = subprocess.run(
    [sys.executable, '-c',
     'import json,os,sys,tempfile\n'
     f'sys.path.insert(0, {ROOT!r})\n'
     'def mk(prof, title):\n'
     '    d = tempfile.mkdtemp()\n'
     "    prof = dict({'budget': {'default': 320}}, **prof)\n"
     "    json.dump(prof, open(os.path.join(d, 'profile.json'), 'w'))\n"
     "    json.dump({'title': title, 'platform': 'threeds',\n"
     "               'adapter': 'crimson_shroud', 'target': 'ko',\n"
     "               'profile': 'profile.json'},\n"
     "              open(os.path.join(d, 'hanpatch.json'), 'w'))\n"
     '    return d\n'
     "en = mk({'source_lang': 'en', 'terms': {'Paling': '결계'},\n"
     "         'hard_terms': ['Paling']}, 'EN')\n"
     "ja = mk({'source_lang': 'ja', 'terms': {'勇者': '용사'},\n"
     "         'budget': {'default': 256},\n"
     "         'hard_terms': ['勇者']}, 'JA')\n"
     "os.environ['HANPATCH_PROJECT'] = en\n"
     'from hanpatch import config, glossary, translate as tr\n'
     "assert '영어→' in tr.SYSTEM_PROMPT and 'Paling' in glossary.hard()\n"
     'config.set_root(ja)\n'
     "assert config.source_lang() == 'ja'\n"
     "assert '일본어→' in tr.SYSTEM_PROMPT, 'stale translator prompt'\n"
     "assert '勇者' in glossary.hard(), 'stale hard terms'\n"
     'config.set_root(en)\n'
     "assert '영어→' in tr.SYSTEM_PROMPT and 'Paling' in glossary.hard()\n"
     "print('RELOADED')\n"],
    capture_output=True, text=True)
case('switching project repoints the cached profile-derived state',
     _reload.returncode == 0 and 'RELOADED' in _reload.stdout)
if _reload.returncode != 0:
    print('        ' + (_reload.stderr.strip().splitlines() or [''])[-1])

# A switch that cannot resolve its new profile must not half-apply: the pipeline
# has to stay on the project it was already serving, caches included.
_atomic = subprocess.run(
    [sys.executable, '-c',
     'import json,os,sys,tempfile\n'
     f'sys.path.insert(0, {ROOT!r})\n'
     'def mk(prof, title):\n'
     '    d = tempfile.mkdtemp()\n'
     "    prof = dict({'budget': {'default': 320}}, **prof)\n"
     "    json.dump(prof, open(os.path.join(d, 'profile.json'), 'w'))\n"
     "    json.dump({'title': title, 'platform': 'threeds',\n"
     "               'adapter': 'crimson_shroud', 'target': 'ko',\n"
     "               'profile': 'profile.json'},\n"
     "              open(os.path.join(d, 'hanpatch.json'), 'w'))\n"
     '    return d\n'
     "good = mk({'source_lang': 'en', 'terms': {'Paling': '결계'},\n"
     "           'hard_terms': ['Paling']}, 'EN')\n"
     "bad = mk({'source_lang': 'kl'}, 'BROKEN')\n"
     "os.environ['HANPATCH_PROJECT'] = good\n"
     'from hanpatch import config, glossary, translate as tr\n'
     'before = config.root()\n'
     'raised = False\n'
     'try:\n'
     '    config.set_root(bad)\n'
     'except BaseException:\n'
     '    raised = True\n'
     "assert raised, 'a broken profile was accepted'\n"
     "assert config.root() == before, 'root moved to the broken project'\n"
     "assert config.source_lang() == 'en'\n"
     "assert '영어→' in tr.SYSTEM_PROMPT, 'prompt cache half-applied'\n"
     "assert 'Paling' in glossary.hard(), 'term cache half-applied'\n"
     "print('ATOMIC')\n"],
    capture_output=True, text=True)
case('a failed project switch leaves the previous project intact',
     _atomic.returncode == 0 and 'ATOMIC' in _atomic.stdout)
if _atomic.returncode != 0:
    print('        ' + (_atomic.stderr.strip().splitlines() or [''])[-1])

# Every rejection mode a switch can hit must be rejected AT switch time, not at
# first use, and must leave the previous project serving.
_MODES = {
    'a missing project file': "os.path.join(tempfile.mkdtemp(), 'nowhere')",
    'malformed project json': "mkraw('hanpatch.json', '{not json')",
    'a missing profile file': "mkraw('profile.json', None)",
    'malformed profile json': "mkbadprofile('{not json')",
    'a profile that is not an object': "mkbadprofile('[]')",
    'an unsupported residual mode':
        "mk({'source_lang': 'ja', 'residual_script_flag': 'kana+kanj'}, 'BAD')",
    'an uncompilable tag pattern': "mk({'tag_pattern': '<(unclosed'}, 'BAD')",
    'a budget of the wrong shape': "mk({'budget': []}, 'BAD')",
    'a non-positive budget width': "mk({'budget': {'default': 0}}, 'BAD')",
    # A missing measured width is deliberately NOT a profile-resolution error:
    # `info`, `keys` and `release inspect` must work before anything is measured.
    # The refusal is proven at the point that consumes a width instead, below.
}
for _name, _expr in _MODES.items():
    _probe = subprocess.run(
        [sys.executable, '-c',
         'import json,os,sys,tempfile\n'
         f'sys.path.insert(0, {ROOT!r})\n'
         'def mk(prof, title):\n'
         '    d = tempfile.mkdtemp()\n'
         "    prof = dict({'budget': {'default': 320}}, **prof)\n"
         "    json.dump(prof, open(os.path.join(d, 'profile.json'), 'w'))\n"
         "    json.dump({'title': title, 'platform': 'threeds',\n"
         "               'adapter': 'crimson_shroud', 'target': 'ko',\n"
         "               'profile': 'profile.json'},\n"
         "              open(os.path.join(d, 'hanpatch.json'), 'w'))\n"
         '    return d\n'
         'def mkbadprofile(body):\n'
         '    d = tempfile.mkdtemp()\n'
         "    open(os.path.join(d, 'profile.json'), 'w').write(body)\n"
         "    json.dump({'title': 'x', 'platform': 'threeds',\n"
         "               'adapter': 'crimson_shroud', 'target': 'ko',\n"
         "               'profile': 'profile.json'},\n"
         "              open(os.path.join(d, 'hanpatch.json'), 'w'))\n"
         '    return d\n'
         'def mkraw(which, body):\n'
         '    d = tempfile.mkdtemp()\n'
         "    if which == 'hanpatch.json':\n"
         "        open(os.path.join(d, 'hanpatch.json'), 'w').write(body)\n"
         '    else:\n'
         "        json.dump({'title': 'x', 'platform': 'threeds',\n"
         "                   'adapter': 'crimson_shroud', 'target': 'ko',\n"
         "                   'profile': 'absent-profile.json'},\n"
         "                  open(os.path.join(d, 'hanpatch.json'), 'w'))\n"
         '    return d\n'
         "good = mk({'source_lang': 'en', 'terms': {'Paling': '결계'},\n"
         "           'hard_terms': ['Paling']}, 'EN')\n"
         "os.environ['HANPATCH_PROJECT'] = good\n"
         'from hanpatch import config, glossary, translate as tr\n'
         'before = config.root()\n'
         f'target = {_expr}\n'
         'raised = False\n'
         'try:\n'
         '    config.set_root(target)\n'
         'except BaseException:\n'
         '    raised = True\n'
         "assert raised, 'the switch was accepted'\n"
         "assert config.root() == before, 'root moved'\n"
         "assert config.source_lang() == 'en'\n"
         "assert '영어→' in tr.SYSTEM_PROMPT, 'prompt cache half-applied'\n"
         "assert 'Paling' in glossary.hard(), 'term cache half-applied'\n"
         "print('REJECTED')\n"],
        capture_output=True, text=True)
    case(f'a switch with {_name} is rejected at switch time',
         _probe.returncode == 0 and 'REJECTED' in _probe.stdout)
    if _probe.returncode != 0:
        print('        ' + (_probe.stderr.strip().splitlines() or [''])[-1])

# The rejections above all run through `set_root`, where an already-imported
# layout module would also catch a bad tag pattern during its reset. This case
# pins the guard to profile RESOLUTION instead: a cold interpreter that only ever
# reads the profile must still refuse it.
_cold = subprocess.run(
    [sys.executable, '-c',
     'import json,os,sys,tempfile\n'
     f'sys.path.insert(0, {ROOT!r})\n'
     'd = tempfile.mkdtemp()\n'
     "json.dump({'tag_pattern': '<(unclosed'},\n"
     "          open(os.path.join(d, 'profile.json'), 'w'))\n"
     "json.dump({'title': 'x', 'platform': 'threeds',\n"
     "           'adapter': 'crimson_shroud', 'target': 'ko',\n"
     "           'profile': 'profile.json'},\n"
     "          open(os.path.join(d, 'hanpatch.json'), 'w'))\n"
     "os.environ['HANPATCH_PROJECT'] = d\n"
     'from hanpatch import config\n'
     'try:\n'
     '    config.profile()\n'
     "    print('ACCEPTED')\n"
     'except BaseException as e:\n'
     "    print('REFUSED ' + str(e))\n"],
    capture_output=True, text=True)
case('an invalid profile is refused when it is first resolved, not at first use',
     'REFUSED' in _cold.stdout and 'tag_pattern' in _cold.stdout)

print('== gate input floors (M0b) ==')
# Exercised against the REAL gate runner with the six emitters stubbed, so the
# case proves the runner's floor contract rather than any gate's internals. The
# fixture declares no name tables, so the glossary gate genuinely examines zero
# rows: exactly the "an empty gate must not read clean" hole the floor closes.
os.makedirs(os.path.join(_jp_root, 'work'), exist_ok=True)
json.dump({'dialogue': [{'key': 'k1', 'en': 'こんにちは', 'jp': ''}]},
          open(os.path.join(_jp_root, 'work', 'text_src.json'), 'w'))
_floor = jp_probe(
    "from hanpatch import audit, capacity, manifest, materialize, pipeline, qagate\n"
    "glossary.build = lambda *a, **k: {}\n"
    "capacity.build = lambda *a, **k: {}\n"
    "materialize.main = lambda *a, **k: 0\n"
    "audit.main = lambda *a, **k: 0\n"
    "manifest.build = lambda *a, **k: {'digest': 'd' * 64, 'entries': {}}\n"
    "qagate.validate = lambda entries: ([], [], [])\n"
    "qagate.approve = lambda digest, n: None\n"
    "res = {}\n"
    "for thresholds, label in (({}, 'absent'), ({'glossary': 5}, 'glossary'),\n"
    "                          ({'audit': 5}, 'audit')):\n"
    "    config._profile = dict(config._profile, gate_thresholds=thresholds)\n"
    "    try:\n"
    "        report = pipeline.gates(quiet=True)\n"
    "        res[label] = {'ok': True, 'inputs': report['inputs']}\n"
    "    except pipeline.GateFailed as e:\n"
    "        res[label] = {'ok': False, 'error': str(e)}\n"
    "    except BaseException as e:\n"
    "        res[label] = {'ok': False, 'error': type(e).__name__ + ': ' + str(e)[:80]}\n"
    "print(json.dumps(res, ensure_ascii=False))")
if _floor is None:
    case('the gate-floor fixture runs at all', False)
else:
    case('an absent gate threshold applies no floor', _floor['absent']['ok'])
    # Every gate must report a count, not just the one under test: a missing
    # counter would otherwise hide behind an unfloored gate forever.
    case('all six gates report an examined-input count',
         _floor['absent']['ok']
         and sorted(_floor['absent']['inputs']) == sorted(
             ['audit', 'capacity', 'glossary', 'manifest', 'materialize',
              'qagate']))
    for _g in ('glossary', 'audit'):
        _r = _floor[_g]
        case(f'a declared floor above the observed count fails {_g} closed',
             not _r['ok'] and _g in _r['error']
             and 'required minimum' in _r['error'])

# A failed floor must not leave a release-ready approval standing.
# `release.create` authorises on the token plus a digest match and never re-runs
# the gates, so a token surviving a failed run would make that run distributable.
_token = jp_probe(
    "import os\n"
    "from hanpatch import audit, capacity, manifest, materialize, pipeline, qagate\n"
    "glossary.build = lambda *a, **k: {}\n"
    "capacity.build = lambda *a, **k: {}\n"
    "materialize.main = lambda *a, **k: 0\n"
    "audit.main = lambda *a, **k: 0\n"
    "manifest.build = lambda *a, **k: {'digest': 'd' * 64, 'entries': {'a/b': 'c'}}\n"
    "qagate.validate = lambda entries: ([], [], [])\n"
    "config._profile = dict(config._profile, gate_thresholds={})\n"
    "pipeline.gates(quiet=True)\n"
    "had_token = os.path.exists(qagate.APPROVAL())\n"
    "config._profile = dict(config._profile, gate_thresholds={'qagate': 99})\n"
    "failed = False\n"
    "try:\n"
    "    pipeline.gates(quiet=True)\n"
    "except pipeline.GateFailed:\n"
    "    failed = True\n"
    "print(json.dumps({'had_token': had_token, 'failed': failed,\n"
    "                  'token_after': os.path.exists(qagate.APPROVAL())}))")
if _token is None:
    case('the approval-token fixture runs at all', False)
else:
    case('a passing gate run writes the approval token', _token['had_token'])
    case('a run that fails its floor leaves no approval token',
         _token['failed'] and not _token['token_after'])

# Revocation must cover EVERY failure path, not just a gate verdict: an unsealed
# manifest and a failing adapter injection both used to leave the previous run's
# approval standing, and `release.create` authorises on that token alone.
_revoke = jp_probe(
    "import os\n"
    "from hanpatch import audit, capacity, manifest, materialize, pipeline, qagate\n"
    "import hanpatch.adapter as adapter_mod\n"
    "glossary.build = lambda *a, **k: {}\n"
    "capacity.build = lambda *a, **k: {}\n"
    "materialize.main = lambda *a, **k: 0\n"
    "audit.main = lambda *a, **k: 0\n"
    "sealed = {'digest': 'd' * 64, 'entries': {'a/b': 'c'}}\n"
    "manifest.build = lambda *a, **k: sealed\n"
    "manifest.load = lambda *a, **k: sealed\n"
    "qagate.validate = lambda entries: ([], [], [])\n"
    "config._profile = dict(config._profile, gate_thresholds={})\n"
    "res = {}\n"
    "def token():\n"
    "    return os.path.exists(qagate.APPROVAL())\n"
    "pipeline.gates(quiet=True)\n"
    "res['token_after_pass'] = token()\n"
    "manifest.build = lambda *a, **k: None\n"
    "try:\n"
    "    pipeline.gates(quiet=True)\n"
    "    res['unsealed'] = 'accepted'\n"
    "except pipeline.GateFailed as e:\n"
    "    res['unsealed'] = 'gate-failed' if 'not sealed' in str(e) else str(e)[:40]\n"
    "except BaseException as e:\n"
    "    res['unsealed'] = 'unexpected ' + type(e).__name__\n"
    "res['token_after_unsealed'] = token()\n"
    "manifest.build = lambda *a, **k: sealed\n"
    "pipeline.gates(quiet=True)\n"
    "res['token_before_inject'] = token()\n"
    "class Boom:\n"
    "    def inject(self, entries, rom, out):\n"
    "        raise OSError('disk full')\n"
    "adapter_mod.project_adapter = lambda *a, **k: Boom()\n"
    "try:\n"
    "    pipeline.build(rom='r', out='o', quiet=True)\n"
    "    res['inject_raised'] = False\n"
    "except OSError:\n"
    "    res['inject_raised'] = True\n"
    "res['token_after_inject_failure'] = token()\n"
    "print(json.dumps(res))")
if _revoke is None:
    case('the revocation fixture runs at all', False)
else:
    case('an unsealed manifest is a gate failure, not a bare crash',
         _revoke['unsealed'] == 'gate-failed')
    case('an unsealed manifest leaves no approval token',
         _revoke['token_after_pass'] and not _revoke['token_after_unsealed'])
    case('a failing adapter injection leaves no approval token',
         _revoke['token_before_inject'] and _revoke['inject_raised']
         and not _revoke['token_after_inject_failure'])

# A threshold the runner cannot honour must fail before any gate runs, and must
# not leave an approval standing either.
_badthresh = jp_probe(
    "import os\n"
    "from hanpatch import audit, capacity, manifest, materialize, pipeline, qagate\n"
    "glossary.build = lambda *a, **k: {}\n"
    "capacity.build = lambda *a, **k: {}\n"
    "materialize.main = lambda *a, **k: 0\n"
    "audit.main = lambda *a, **k: 0\n"
    "manifest.build = lambda *a, **k: {'digest': 'd' * 64, 'entries': {'a/b': 'c'}}\n"
    "qagate.validate = lambda entries: ([], [], [])\n"
    "res = {}\n"
    "for label, value in (('unknown', {'imaginary': 1}), ('zero', {'glossary': 0}),\n"
    "                     ('negative', {'glossary': -1}),\n"
    "                     ('boolean', {'glossary': True}),\n"
    "                     ('nonmapping', [])):\n"
    "    config._profile = dict(config._profile, gate_thresholds={})\n"
    "    pipeline.gates(quiet=True)\n"
    "    config._profile = dict(config._profile, gate_thresholds=value)\n"
    "    try:\n"
    "        pipeline.gates(quiet=True)\n"
    "        res[label] = 'accepted'\n"
    # Either refusal point is correct: the gate runner rejects a threshold it
    # cannot honour, and profile validation rejects a wrongly shaped value even
    # earlier. What must hold in both cases is that no approval survives.
    "    except (pipeline.GateFailed, SystemExit):\n"
    "        res[label] = ('refused' if not os.path.exists(qagate.APPROVAL())\n"
    "                      else 'refused-but-token-left')\n"
    "    except BaseException as e:\n"
    "        res[label] = type(e).__name__\n"
    "print(json.dumps(res))")
if _badthresh is None:
    case('the invalid-threshold fixture runs at all', False)
else:
    for _label in ('unknown', 'zero', 'negative', 'boolean', 'nonmapping'):
        case(f'a {_label} gate threshold is refused and revokes the token',
             _badthresh[_label] == 'refused')

# `hanpatch all` chains build into verify, and `release.create` authorises on the
# token plus a digest match without re-running anything, so a ROM that failed its
# own round trip must not leave an approval standing.
_verify = jp_probe(
    "import os\n"
    "from hanpatch import audit, capacity, manifest, materialize, pipeline, qagate\n"
    "import hanpatch.adapter as adapter_mod\n"
    "sealed = {'digest': 'd' * 64, 'entries': {'a/b': 'c'}}\n"
    "glossary.build = lambda *a, **k: {}\n"
    "capacity.build = lambda *a, **k: {}\n"
    "materialize.main = lambda *a, **k: 0\n"
    "audit.main = lambda *a, **k: 0\n"
    "manifest.build = lambda *a, **k: sealed\n"
    "manifest.load = lambda *a, **k: sealed\n"
    "qagate.validate = lambda entries: ([], [], [])\n"
    "config._profile = dict(config._profile, gate_thresholds={})\n"
    "res = {}\n"
    "class Bad:\n"
    "    checked = 0\n"
    "    def verify(self, rom, entries):\n"
    "        return ['a/b lost in the rebuild']\n"
    "class Boom:\n"
    "    checked = 0\n"
    "    def verify(self, rom, entries):\n"
    "        raise OSError('unreadable rom')\n"
    "for label, ad in (('problems', Bad()), ('exception', Boom())):\n"
    "    pipeline.gates(quiet=True)\n"
    "    before = os.path.exists(qagate.APPROVAL())\n"
    "    adapter_mod.project_adapter = (lambda a: (lambda *x, **k: a))(ad)\n"
    "    raised = False\n"
    "    try:\n"
    "        pipeline.verify(rom='r', quiet=True)\n"
    "    except BaseException:\n"
    "        raised = True\n"
    "    res[label] = {'before': before, 'raised': raised,\n"
    "                  'after': os.path.exists(qagate.APPROVAL())}\n"
    "print(json.dumps(res))")
if _verify is None:
    case('the verify-revocation fixture runs at all', False)
else:
    for _label in ('problems', 'exception'):
        _r = _verify[_label]
        case(f'a verify failure by {_label} leaves no approval token',
             _r['before'] and _r['raised'] and not _r['after'])

# Both late release-integrity fixes shipped with no case of their own: reverting
# either left the suite green, which is exactly the gap that let the original
# ordering defect through. These two close it.
#
# 1) `verify` must revoke BEFORE it prints. The fixture above runs quiet, so it
#    cannot see the ordering; here stdout raises while the problems are printed.
_verify_order = jp_probe(
    "import os, sys\n"
    "from hanpatch import audit, capacity, manifest, materialize, pipeline, qagate\n"
    "import hanpatch.adapter as adapter_mod\n"
    "sealed = {'digest': 'd' * 64, 'entries': {'a/b': 'c'}}\n"
    "glossary.build = lambda *a, **k: {}\n"
    "capacity.build = lambda *a, **k: {}\n"
    "materialize.main = lambda *a, **k: 0\n"
    "audit.main = lambda *a, **k: 0\n"
    "manifest.build = lambda *a, **k: sealed\n"
    "manifest.load = lambda *a, **k: sealed\n"
    "qagate.validate = lambda entries: ([], [], [])\n"
    "config._profile = dict(config._profile, gate_thresholds={})\n"
    "pipeline.gates(quiet=True)\n"
    "before = os.path.exists(qagate.APPROVAL())\n"
    "class Bad:\n"
    "    checked = 0\n"
    "    def verify(self, rom, entries):\n"
    "        return ['a/b lost in the rebuild']\n"
    "adapter_mod.project_adapter = lambda *a, **k: Bad()\n"
    "class Dead:\n"
    "    def write(self, *a):\n"
    "        raise BrokenPipeError('closed')\n"
    "    def flush(self):\n"
    "        pass\n"
    "real_stdout = sys.stdout\n"
    "sys.stdout = Dead()\n"
    "raised = ''\n"
    "try:\n"
    "    pipeline.verify(rom='r', quiet=False)\n"
    "except BaseException as e:\n"
    "    raised = type(e).__name__\n"
    "finally:\n"
    "    sys.stdout = real_stdout\n"
    "print(json.dumps({'before': before, 'raised': raised,\n"
    "                  'after': os.path.exists(qagate.APPROVAL())}))")
if _verify_order is None:
    case('the verify-ordering fixture runs at all', False)
else:
    case('a verify failure revokes even when reporting it fails',
         _verify_order['before'] and not _verify_order['after']
         and _verify_order['raised'] == 'BrokenPipeError')

# 2) The direct `qagate` entry point must not delete a token on SUCCESS.
#    `sys.exit(main())` raises SystemExit(0), so a blanket `except BaseException`
#    revoked on the clean path and deleted the token `hanpatch gates` had written.
#
# The invariant is NOT "every revoke is code-guarded": the trailing
# `except BaseException: revoke()` is correct precisely because a clean
# `SystemExit(0)` never reaches it. What must hold is that a SystemExit handler
# comes FIRST and that ITS revoke is guarded by the exit code. Delete that clause,
# reorder the handlers, or drop the guard, and the blanket handler starts revoking
# on success again - all three mutations were run against this case and all three
# fail it. A live run also confirmed the behaviour (token present before and after
# a clean `python -m hanpatch.qagate`, exit 0).
_qa_src = open(os.path.join(ROOT, 'hanpatch/qagate.py')).read()
_main_block = _ast.parse('if True:' + _qa_src.split("if __name__ == '__main__':")[1])
_handlers = [n for n in _ast.walk(_main_block) if isinstance(n, _ast.ExceptHandler)]


def _catches(handler, name):
    t = handler.type
    if isinstance(t, _ast.Name):
        return t.id == name
    if isinstance(t, _ast.Tuple):
        return any(getattr(e, 'id', '') == name for e in t.elts)
    return False


_sysexit_at = [i for i, h in enumerate(_handlers) if _catches(h, 'SystemExit')]
_broad_at = [i for i, h in enumerate(_handlers) if _catches(h, 'BaseException')]
_first_sysexit = _sysexit_at[0] if _sysexit_at else None
_ordered = (_first_sysexit is not None
            and (not _broad_at or _first_sysexit < min(_broad_at)))
_code_guarded = False
if _first_sysexit is not None:
    _h = _handlers[_first_sysexit]
    _revokes = [n for n in _ast.walk(_h)
                if isinstance(n, _ast.Call) and getattr(n.func, 'id', '') == 'revoke']
    _guards = [n for n in _ast.walk(_h)
               if isinstance(n, _ast.If) and 'code' in _ast.dump(n.test)]
    # every revoke in that handler must live inside a code-testing branch
    _code_guarded = bool(_guards) and all(
        any(r in list(_ast.walk(g)) for g in _guards) for r in _revokes)
case('a clean exit from the direct qa panel cannot reach an unconditional revoke',
     _ordered and _code_guarded)

print('== document shape (M0b) ==')
# Every state document this pipeline reads is a mapping. `json.load` returns a
# list or a scalar just as happily, after which `dict.update` silently no-ops and
# `.items()` raises a bare AttributeError deep inside a gate. That produced 18
# red-team findings, including a waiver file of `[]` coerced into an empty waiver
# state while a release bundle was still emitted.
_docdir = tempfile.mkdtemp(prefix='hanpatch-test-doc-')
for _name, _body in (('array.json', '[]'), ('scalar.json', '1'),
                     ('broken.json', '{not json')):
    open(os.path.join(_docdir, _name), 'w').write(_body)
open(os.path.join(_docdir, 'object.json'), 'w').write('{"a": 1}')


def refuses(name, needle):
    try:
        config.load_object(os.path.join(_docdir, name), 'the test document')
        return False
    except SystemExit as exc:
        return needle in str(exc) and 'the test document' in str(exc)


case('a document that is a JSON array is refused',
     refuses('array.json', 'must be a JSON object'))
case('a document that is a JSON scalar is refused',
     refuses('scalar.json', 'must be a JSON object'))
case('a document that is not JSON at all is refused',
     refuses('broken.json', 'not valid JSON'))
case('a well-formed object still loads',
     config.load_object(os.path.join(_docdir, 'object.json'), 'x') == {'a': 1})

_star_doc = os.path.join(_docdir, 'star-array.json')
open(_star_doc, 'w').write('[1, 2]')
case('the star state reader validates its own shape instead of coercing',
     _starmod.load(_star_doc) == {}
     and _starmod.load(os.path.join(_docdir, 'scalar.json')) == {}
     and _starmod.load(os.path.join(_docdir, 'broken.json')) == {}
     and _starmod.load(os.path.join(_docdir, 'object.json')) == {'a': 1})

# The contract only matters if the readers use it: a bare `json.load(open(...))`
# in a reader is exactly how the silent coercion survived.
# The guard walks the package rather than a hand-maintained list, so a module
# nobody remembered to add cannot slip a bare load past it.
_READER_EXCLUDE = {
    # The validating loader itself lives in config.py and is skipped by body
    # below. `capacity.py` and `wrap.py` carry uncommitted operator work that is
    # out of scope for this change set; their remaining bare loads are recorded
    # as follow-up rather than edited here.
    'capacity.py',
    'wrap.py',
    # `star.py` is the one reader whose document is NOT a state document a gate
    # reads: it is a per-user nag counter that must never raise, so it cannot use
    # the project loader, which refuses by SystemExit. It validates its own shape
    # instead, and the case below is what proves that claim.
    'star.py',
    # `channel.py` arrived from a concurrent change set (published-patch
    # supersession) and carries its own bare loads. Recorded here as follow-up
    # rather than edited from this change set, which is exactly the treatment
    # `capacity.py` and `wrap.py` already have.
    'channel.py',
    # `loop.py` is the second reader that must not refuse: its state document is a
    # durable work queue, so a damaged one is renamed aside and rebuilt rather than
    # aborting the run the operator is in the middle of. `load_object` exits instead.
    # It validates its own shape in `_valid_state` and quarantines what fails, which
    # `tests/test_loop.py::test_corrupt_state_is_preserved` is what proves.
    'loop.py',
}
_bare_loads = []
for _path in sorted(glob.glob(os.path.join(ROOT, 'hanpatch', '*.py'))):
    _f = os.path.basename(_path)
    if _f in _READER_EXCLUDE:
        continue
    _src = open(_path).read()
    # The validating loader is the one place allowed to call `json.load`; skip its
    # own body so the guard checks its CALLERS.
    _skip = set()
    for _n in _ast.walk(_ast.parse(_src)):
        if isinstance(_n, _ast.FunctionDef) and _n.name == 'load_object':
            _skip = set(range(_n.lineno, (_n.end_lineno or _n.lineno) + 1))
    for _i, _line in enumerate(_src.splitlines(), 1):
        if _i in _skip:
            continue
        if 'json.load(' in _line and 'load_object' not in _line:
            _bare_loads.append(f'{_f}:{_i}')
case('no state-document reader loads JSON without shape validation',
     not _bare_loads)
if _bare_loads:
    print('        ' + ', '.join(_bare_loads[:8]))

# A wrongly shaped profile VALUE is the same defect one level down: `"terms": []`
# would silently empty the glossary the title declared.
for _key, _bad, _want in (('terms', '[]', 'must be a JSON object'),
                          ('hard_terms', '{}', 'must be a JSON list'),
                          # A mode this build does not implement must be refused
                          # at resolution: it used to surface as a bare
                          # ValueError inside translate.copied_spans, mid-gate.
                          ('copied_spans_tokenizer', '"mecab"', 'unsupported'),
                          ('fullwidth_is_content', '"yes"',
                           'must be true, false or absent'),
                          ('judge_policy', '[]', 'must be a string')):
    _shape = subprocess.run(
        [sys.executable, '-c',
         'import json,os,sys,tempfile\n'
         f'sys.path.insert(0, {ROOT!r})\n'
         'd = tempfile.mkdtemp()\n'
         f'json.dump(dict({{"budget": {{"default": 320}}}}, **{{{_key!r}: {_bad}}}),'
         ' open(os.path.join(d, "profile.json"), "w"))\n'
         "json.dump({'title': 'x', 'platform': 'threeds',\n"
         "           'adapter': 'crimson_shroud', 'target': 'ko',\n"
         "           'profile': 'profile.json'},\n"
         "          open(os.path.join(d, 'hanpatch.json'), 'w'))\n"
         "os.environ['HANPATCH_PROJECT'] = d\n"
         'from hanpatch import config\n'
         'try:\n'
         '    config.profile()\n'
         "    print('ACCEPTED')\n"
         'except BaseException as e:\n'
         "    print('REFUSED ' + str(e))\n"],
        capture_output=True, text=True)
    case(f'a profile whose {_key} has the wrong shape is refused',
         'REFUSED' in _shape.stdout and _want in _shape.stdout)

# A width nobody measured makes the capacity gate meaningless, so the demand is
# enforced where a width is CONSUMED rather than where a profile is resolved.
# There is no generic fallback and no per-language carve-out: source language
# cannot prove that THIS title rendered a given width.
_widths = jp_probe(
    "from hanpatch import wrap\n"
    "res = {}\n"
    "for label, budget in (('declared', {'default': 256}),\n"
    "                      ('empty', {}),\n"
    "                      ('family-only', {'dialogue': 392})):\n"
    "    config._profile = dict(config._profile, budget=budget)\n"
    "    wrap.reset()\n"
    "    try:\n"
    "        res[label] = {'width': wrap.budget_for('dialogue')}\n"
    "    except SystemExit as e:\n"
    "        res[label] = {'refused': 'measure the widest page' in str(e)}\n"
    "print(json.dumps(res))")
if _widths is None:
    case('the measured-width fixture runs at all', False)
else:
    case('a declared width is used as measured',
         _widths['declared'].get('width') == 256)
    case('an empty budget is refused where a width is consumed',
         _widths['empty'].get('refused') is True)
    case('a family budget with no default is refused the same way',
         _widths['family-only'].get('refused') is True)

# Both layout facts are now checked BEFORE anything measures with them, because a
# missing declaration surfaced as a ValueError from inside a rewrap halfway
# through a gate run, and a budget copied out of the source text surfaced as
# overflowing dialogue on a device.
_layout = jp_probe(
    "from hanpatch import wrap\n"
    "res = {}\n"
    "def check(label, profile, source_max=None):\n"
    "    config._profile = dict(config._profile, **profile)\n"
    "    wrap.reset()\n"
    "    try:\n"
    "        wrap.assert_layout_declared(source_max)\n"
    "        res[label] = 'ok'\n"
    "    except SystemExit as e:\n"
    "        res[label] = str(e)\n"
    "check('undeclared', {'movable_tags': ['<player>'], 'budget': {'default': 256}})\n"
    "check('default-declared', {'movable_tags': ['<player>'],\n"
    "                           'substitution_width_default': 0,\n"
    "                           'budget': {'default': 256}})\n"
    "check('per-tag-declared', {'movable_tags': ['<player>'],\n"
    "                          'substitution_widths': {'<player>': 42},\n"
    "                          'budget': {'default': 256}})\n"
    "check('budget-is-source-max', {'movable_tags': [],\n"
    "                              'substitution_width_default': 0,\n"
    "                              'budget': {'default': 321}}, 321)\n"
    "check('budget-measured', {'movable_tags': [],\n"
    "                         'substitution_width_default': 0,\n"
    "                         'budget_measured': 'device screenshot 2026-08-12',\n"
    "                         'budget': {'default': 321}}, 321)\n"
    "check('budget-below-source-max', {'movable_tags': [],\n"
    "                                 'substitution_width_default': 0,\n"
    "                                 'budget': {'default': 278}}, 321)\n"
    "print(json.dumps(res))")
if _layout is None:
    case('the layout-declaration fixture runs at all', False)
else:
    case('a substitution tag with no declared width is refused by name',
         "<player>" in _layout['undeclared']
         and 'no zero fallback' in _layout['undeclared'])
    case('a declared title-wide default satisfies the tag check',
         _layout['default-declared'] == 'ok')
    case('a per-tag declared width satisfies the tag check',
         _layout['per-tag-declared'] == 'ok')
    # 321px was DQ7's widest Japanese source line, declared as if it were the box.
    case('a budget equal to the widest source line is refused as text-derived',
         'width of the BOX' in _layout['budget-is-source-max'])
    case('declaring where the number came from lifts that refusal',
         _layout['budget-measured'] == 'ok')
    case('a budget below the source maximum is not suspected',
         _layout['budget-below-source-max'] == 'ok')

# The resolver alone is not the contract: the gate that DERIVES capacity must
# also refuse an unmeasured width, or rerouting `capacity.build` back to a direct
# `wrap.BUDGET` read would silently restore the hole while the resolver test
# stayed green.
_capacity_width = jp_probe(
    "import json\n"
    "from hanpatch import capacity, wrap\n"
    "res = {}\n"
    "for label, budget in (('declared', {'default': 256}), ('empty', {})):\n"
    "    config._profile = dict(config._profile, budget=budget)\n"
    "    wrap.reset()\n"
    "    seen = []\n"
    "    real = wrap.budget_for\n"
    "    wrap.budget_for = lambda kind: seen.append(kind) or real(kind)\n"
    "    try:\n"
    "        capacity.build()\n"
    "        res[label] = {'ok': True, 'consulted': seen}\n"
    "    except SystemExit as e:\n"
    "        res[label] = {'refused': 'measure the widest page' in str(e),\n"
    "                      'consulted': seen}\n"
    "    finally:\n"
    "        wrap.budget_for = real\n"
    "print(json.dumps(res))")
if _capacity_width is None:
    case('the capacity-width fixture runs at all', False)
else:
    case('the capacity gate consults the measured-width resolver',
         _capacity_width['declared'].get('consulted'))
    case('the capacity gate refuses an unmeasured width',
         _capacity_width['empty'].get('refused') is True)

print('== waivers for the new categories (M0b) ==')
for _cat in ('JP_SOURCE_AMBIGUITY', 'DECLARED_REGISTER_CONFLICT'):
    case(f'a waiver in category {_cat} is accepted',
         _cat in qagate.WAIVER_CATEGORIES)
case('the dropped human-anchor waiver category is gone',
     'HUMAN_ANCHOR' not in qagate.WAIVER_CATEGORIES)
case('the release floor and judge count are untouched',
     qagate.FLOOR == 4 and qagate.REQUIRED_JUDGES == 2)

# A bare intra-package import resolves to a different module object when the
# project directory happens to shadow it, which is how two glossaries once
# existed at once.
_bare = []
for _f in sorted(os.listdir(os.path.join(ROOT, 'hanpatch'))):
    if not _f.endswith('.py'):
        continue
    for _i, _line in enumerate(open(os.path.join(ROOT, 'hanpatch', _f)), 1):
        _s = _line.strip()
        for _m in ('config', 'glossary', 'tm', 'translate', 'wrap', 'josa', 'qa',
                   'qagate', 'audit', 'capacity', 'manifest', 'materialize',
                   'pipeline', 'providers', 'release', 'scriptbook', 'tmpl'):
            if _s == f'import {_m}':
                _bare.append(f'{_f}:{_i}')
case('no module imports a sibling by bare name', not _bare)

print()
print('== free-provider rotation wiring ==')
# Every endpoint must be a LOCAL ROTATOR. A direct upstream base URL loses the
# key rotation, the per-account budget, the cooldowns and the vendor
# compatibility patches, and it burns quota shared with every other consumer.
# This is not hypothetical: `groq:openai/gpt-oss-120b` sat in this file recorded
# as permanently broken on HTTP 403, which was urllib's default User-Agent
# tripping Cloudflare on api.groq.com. Through the rotator the same spec answers.
from hanpatch import providers as _prov  # noqa: E402


# The rotator rule is narrowed, not dropped. Every FREE endpoint is still a loopback
# rotator that owns its own credentials - that is what keeps budgets, retries and vendor
# compatibility patches in one place. A KEYED lane is the exception: either a paid
# upstream (`a6`) or a remote rotator that authorises callers itself (the OCI hub, which
# holds the ChatGPT seats and rotates them). The two properties are checked as a
# partition: an endpoint either goes through a local rotator with no key here, or it is a
# declared keyed lane. What must never happen is a keyed upstream that a registry role or
# a default pool can reach by accident, so that is asserted separately below.
_PAID = {n for n, (_b, k, _r) in _prov.ENDPOINTS.items() if k is not None}
case('every unkeyed provider endpoint is a loopback rotator, never an upstream',
     all(b.startswith('http://127.0.0.1:')
         for n, (b, k, _r) in _prov.ENDPOINTS.items() if k is None))
case('a keyed endpoint is the paid exception and is not a loopback rotator',
     all(not b.startswith('http://127.0.0.1:')
         for n, (b, k, _r) in _prov.ENDPOINTS.items() if k is not None))
case('a paid lane is never reachable from the pinned fallback specs',
     not any(s.split(':', 1)[0] in _PAID for s in _prov.DEFAULT_MODELS))
case('a paid lane declares its key variable rather than reading a hardcoded name',
     all(isinstance(k, str) and k.isupper()
         for _n, (_b, k, _r) in _prov.ENDPOINTS.items() if k is not None))
case('the Groq endpoint is the general rotator, not the subagent server',
     '18096' in _prov.ENDPOINTS['groq'][0]
     and not any('18091' in b for b, _k, _r in _prov.ENDPOINTS.values()))
case('every pinned fallback spec names a configured endpoint',
     all(s.split(':', 1)[0] in _prov.ENDPOINTS for s in _prov.DEFAULT_MODELS))
case('no pinned fallback spec is a known-dead or paid-slug model',
     not any(m in s for s in _prov.DEFAULT_MODELS for m in (
         'qwen3.5-397b', 'kimi-k2.6', 'glm-5.2', 'deepseek-v4-pro')))

# Subscription lanes are a THIRD kind, and the kind is carried by a set rather than by
# the key column: `webgpt` is keyless, `oci` is keyed, both draw on a flat allowance.
# Getting the kind wrong in either direction misreports what a run spends - a hub lane
# reported as "bills per token" invents an invoice, and one admitted by role would put
# corpus volume on a weekly allowance nobody chose to spend.
case('every subscription endpoint is a configured endpoint',
     all(n in _prov.ENDPOINTS for n in _prov.SUBSCRIPTION_ENDPOINTS))
case('the OCI hub is a subscription lane, not a free rotator',
     'oci' in _prov.SUBSCRIPTION_ENDPOINTS and _prov.ENDPOINTS['oci'][1] is not None)
case('a subscription lane is never in the pinned fallback specs',
     not any(s.split(':', 1)[0] in _prov.SUBSCRIPTION_ENDPOINTS
             for s in _prov.DEFAULT_MODELS))


class _IdOnly:
    def __init__(self, i):
        self.id = i


_kinds = [_IdOnly('oci:gpt-6-astra'), _IdOnly('a6:deepseek-v4-flash'),
          _IdOnly('groq:openai/gpt-oss-120b'), _IdOnly('webgpt:gpt-5.6-luna')]
case('metered() reports the paid lane and not the subscription lanes',
     [p.id for p in _prov.metered(_kinds)] == ['a6:deepseek-v4-flash'])
case('subscription() reports both subscription lanes and nothing else',
     [p.id for p in _prov.subscription(_kinds)] == ['oci:gpt-6-astra', 'webgpt:gpt-5.6-luna'])
case('the all alias carries one path onto the team seats, not two',
     'oci:gpt-5.6-luna' in _prov.POOL_ALIASES['all']
     and not any(s.startswith(('codex2', 'codex3', 'codex4', 'codex5'))
                 for s in _prov.POOL_ALIASES['all']))
case('the oci alias expands to hub specs only',
     all(s.startswith('oci:') for s in _prov.expand_aliases(['oci'])))

# The hub's 429 body outranks its Retry-After header. Measured 2026-09-11: an exhausted
# weekly allowance arrives as "The usage limit has been reached" with `Retry-After: 2`,
# and honouring the 2 produced 104 recorded 429s against a wall that stands for days.
_hub_hdr = {'Retry-After': '2'}
case('an exhausted-allowance 429 parks for the subscription park, not the header',
     _prov._retry_after(_hub_hdr, '{"error":{"message":"The usage limit has been reached"}}')
     == _prov.SUBSCRIPTION_EXHAUSTED_PARK_S)
case('a hub cooldown 429 parks until the deadline it names',
     abs(_prov._retry_after(
         _hub_hdr,
         'Selected Codex account (account-…7165) shared native quota is cooling down '
         'until 2026-09-11T02:05:07.983Z (source: reset-derived).',
         now=1789092000.0) - (1789092307.0 - 1789092000.0)) < 1.0)
case('a hub cooldown that has already passed parks for at least a second',
     _prov._retry_after(_hub_hdr, 'cooling down until 2026-09-11T02:05:07Z',
                        now=1789099999.0) == 1.0)
case('an ordinary 429 still reads the header first',
     _prov._retry_after({'Retry-After': '34'}, 'retry in 5s') == 34.0)
case('an ordinary 429 with no header still reads the rotator body',
     _prov._retry_after({}, 'all 4 Groq key(s) are parked; retry in 34s') == 34.0)

# The registry is the SSOT. Absent means fall back; malformed must be loud,
# because a corrupt SSOT read as "no models" is indistinguishable from a
# deliberate empty configuration and would silently resurrect retired pins.
_rtmp = tempfile.mkdtemp(prefix='hanpatch-registry-')
_absent = os.path.join(_rtmp, 'missing.json')
case('an absent registry falls back rather than failing',
     _prov.registry_models(path=_absent) == [])
for _bad, _needle in (('[1, 2]', 'must be a JSON object'),
                      ('{"no_payload": 1}', 'no "payload" object'),
                      ('{ not json', 'not valid JSON')):
    _p = os.path.join(_rtmp, 'bad.json')
    open(_p, 'w').write(_bad)
    case(f'a malformed registry is refused loudly ({_needle})',
         _prov_refuses(lambda p=_p: _prov.registry_models(path=p), _needle))
_good = os.path.join(_rtmp, 'good.json')
json.dump({'payload': {'models': {
    'groq:openai/gpt-oss-120b': {'state': 'ok', 'roles_allowed': ['batch_translation']},
    'groq:probe-model': {'state': 'probe', 'roles_allowed': ['batch_translation']},
    'groq:judge-only': {'state': 'ok', 'roles_allowed': ['qa_judging']},
    'unknownprov:x': {'state': 'ok', 'roles_allowed': ['batch_translation']},
    'groq:bad-meta': 'not-a-dict',
}}}, open(_good, 'w'))
case('the registry selects by role and admits only verified states',
     _prov.registry_models(path=_good) == ['groq:openai/gpt-oss-120b'])
case('the registry honours a different role',
     _prov.registry_models('qa_judging', path=_good) == ['groq:judge-only'])
case('a registry spec for an unconfigured endpoint is dropped',
     'unknownprov:x' not in _prov.registry_models(path=_good, states=None))
case('an unverified probe-state model can be requested explicitly',
     'groq:probe-model' in _prov.registry_models(path=_good, states=('ok', 'probe')))

# build_pool is the entire point of the providers change and had no test. It
# needs no network: Provider construction only records a base URL and a model.
_penv = os.path.join(_rtmp, 'empty.env')
open(_penv, 'w').write('')
_prev_env = os.environ.get('HANPATCH_ENV')
_prev_reg = os.environ.get('HANPATCH_MODEL_REGISTRY')
os.environ['HANPATCH_ENV'] = _penv
os.environ['HANPATCH_MODEL_REGISTRY'] = _good
case('the pool is derived from the registry when one is present',
     [p.id for p in _prov.build_pool()] == ['groq:openai/gpt-oss-120b'])
case('the registry env override is honoured with no explicit path',
     _prov.registry_models() == ['groq:openai/gpt-oss-120b'])
case('the pool never merges the pins into a registry answer',
     not [p.id for p in _prov.build_pool()
          if p.id in _prov.DEFAULT_MODELS and p.id != 'groq:openai/gpt-oss-120b'])
os.environ['HANPATCH_MODEL_REGISTRY'] = _absent
# The pool is compared as a SET: build_pool now interleaves by endpoint so that
# consecutive seats hit different rotators, so order is no longer the contract. What must
# hold is that the pins are what gets used and nothing else leaks in.
case('an absent registry falls back to the pinned specs',
     sorted(p.id for p in _prov.build_pool()) == sorted(_prov.DEFAULT_MODELS))
os.environ['HANPATCH_MODEL_REGISTRY'] = _good
case('an explicit caller list beats the registry',
     [p.id for p in _prov.build_pool(['groq:llama-3.3-70b-versatile'])]
     == ['groq:llama-3.3-70b-versatile'])
case('a registry answer is used instead of the pins, not alongside them',
     sorted(p.id for p in _prov.build_pool()) != sorted(_prov.DEFAULT_MODELS))
case('a role nobody is seated for falls back rather than emptying the pool',
     sorted(p.id for p in _prov.build_pool(role='no_such_role'))
     == sorted(_prov.DEFAULT_MODELS))
for _k, _v in (('HANPATCH_ENV', _prev_env), ('HANPATCH_MODEL_REGISTRY', _prev_reg)):
    if _v is None:
        os.environ.pop(_k, None)
    else:
        os.environ[_k] = _v

print()
print('== engine layout authority ==')
# `wrap.fits` short-circuits on a row whose SOURCE has no line break. For Crimson
# Shroud that is right - the engine lays such rows out. For a container that
# stores one display line per row, such as DQ7's .txt records, the same
# short-circuit would discard the pixel budget and never consult the measured
# line capacity, turning the layout gate into a no-op for the whole title. So the
# fact is declared, demanded where it decides something, and has no default.
_ewroot = tempfile.mkdtemp(prefix='hanpatch-enginewrap-')
json.dump({'title': 'ew', 'platform': 'threeds', 'adapter': 'crimson_shroud',
           'target': 'ko', 'profile': 'p.json'},
          open(os.path.join(_ewroot, config.PROJECT_FILE), 'w'))


def _reread_cap():
    _prev = config.root()
    config.set_root(_ewroot)
    try:
        wrap.invalidate_capacity()
        return wrap.capacity('dialogue/x', 'dialogue')
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


_EW_FONT = _EW_FONT_EARLY
_HAVE_EW_FONT = _HAVE_EW_FONT_EARLY


def _ew(profile_extra, en, ko, kind='dialogue'):
    prof = {'budget': {'default': 64}, 'capacity': {'dialogue': 2}}
    if _HAVE_EW_FONT:
        prof['font_src'] = [_EW_FONT]
        prof['font_out'] = [_EW_FONT]
    prof.update(profile_extra)
    json.dump(prof, open(os.path.join(_ewroot, 'p.json'), 'w'))
    _prev = config.root()
    config.set_root(_ewroot)
    try:
        return wrap.fits(en, ko, kind)
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


case('an unbroken source row with no declared layout authority fails closed',
     _prov_refuses(lambda: _ew({}, 'a short line', '짧은 줄'), 'the profile does not say'))
case('a declared engine-laid-out row is passed through unmeasured',
     _ew({'engine_wraps': True}, 'a short line', '아주 긴 한국어 문장 ' * 6)[1] == [])
# Declaring the container per-line sends the row into measurement instead of past
# it. With a real font available the measurement itself is the observable: an
# overflowing Korean row must produce a problem. Without one, the font demand is.
if _HAVE_EW_FONT:
    case('a declared per-line container measures the unbroken row instead',
         _ew({'engine_wraps': False}, 'a short line', '\uac00' * 60)[1] != [])
else:
    case('a declared per-line container measures the unbroken row instead',
         _prov_refuses(lambda: _ew({'engine_wraps': False}, 'a short line',
                                   '아주 긴 한국어 문장 ' * 6),
                       'no font to measure against'))
# A row that carries its own break never asks who lays it out, so an UNDECLARED
# engine_wraps must not stop it.
if _HAVE_EW_FONT:
    case('a broken source row never consults the layout authority',
         _ew({}, 'two\nlines', '\uac00\uac00\n\uac00\uac00')[1] == [])
else:
    case('a broken source row never consults the layout authority',
         _prov_refuses(lambda: _ew({}, 'two\nlines', '두\n줄'),
                       'no font to measure against'))
case('a non-boolean engine_wraps is refused, not treated as truthy',
     _prov_refuses(lambda: _ew({'engine_wraps': 'false'}, 'x', 'x'),
                   'engine_wraps'))
case('engine_wraps is a registered profile key with no default',
     'engine_wraps' in config._BOOL_KEYS
     and config.DEFAULT_PROFILE['engine_wraps'] is None)
# The fact has to reach the DERIVATION too. Honouring it in the gate but not in
# capacity.build would leave a per-line title with an empty derived table, and
# the gate it feeds with nothing measured to enforce.
_capsrc = {'dialogue': [{'key': 'k1', 'en': 'one unbroken source line', 'jp': ''}]}


def _derive(engine_wraps):
    prof = {'budget': {'default': 64}, 'engine_wraps': engine_wraps}
    json.dump(prof, open(os.path.join(_ewroot, 'p.json'), 'w'))
    os.makedirs(os.path.join(_ewroot, 'work', 'ko'), exist_ok=True)
    _src = os.path.join(_ewroot, 'src.json')
    json.dump(_capsrc, open(_src, 'w'), ensure_ascii=False)
    _prev = config.root()
    config.set_root(_ewroot)
    try:
        return capmod.build(_src)
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


# A per-line container must take its unbroken rows INTO derivation; measurement
# then demands the font, which is the observable that the row was not skipped.
# An engine-laid-out title skips them and needs no font at all - so the two
# outcomes differ in kind, not merely in value.
# The predicate must be the ONLY authority: a call site that reverts to the shape
# test would honour the fact in one gate and ignore it in the next.
_wsrc = open(os.path.join(ROOT, 'hanpatch', 'wrap.py')).read()
_csrc = open(os.path.join(ROOT, 'hanpatch', 'capacity.py')).read()
_psrc = open(os.path.join(ROOT, 'hanpatch', 'pipeline.py')).read()
def _freeform_callers():
    """Functions in wrap.py that call `is_freeform`.

    A count is the wrong shape for this rule: the point is not how many calls exist
    but that every one of them sits inside a NAMED predicate, so no gate can reach
    the raw shape test and answer a layout-authority question with it.
    """
    tree = _ast.parse(_wsrc)
    out = set()
    for node in _ast.walk(tree):
        if not isinstance(node, _ast.FunctionDef):
            continue
        for inner in _ast.walk(node):
            if (isinstance(inner, _ast.Call)
                    and isinstance(inner.func, _ast.Name)
                    and inner.func.id == 'is_freeform'):
                out.add(node.name)
    return out


case('is_freeform is consumed only inside the named predicates',
     _freeform_callers() == {'engine_lays_out', 'row_draws_its_own_lines'}
     and 'is_freeform' not in _csrc and 'is_freeform' not in _psrc)
case('every module that decides whether a row is measured calls the predicate',
     'wrap.engine_lays_out(' in _csrc and 'wrap.engine_lays_out(' in _psrc
     and 'if engine_lays_out(en):' in _wsrc)
case('engine_wraps has exactly one reader in the package',
     sum(open(os.path.join(ROOT, 'hanpatch', f)).read().count("prof('engine_wraps')")
         for f in os.listdir(os.path.join(ROOT, 'hanpatch'))
         if f.endswith('.py')) == 1)
case('every layout decision goes through the named accessor, not the profile',
     _wsrc.count('title_lays_out_own_text()') == 5)
case('a per-line container takes its unbroken rows into derivation',
     _prov_refuses(lambda: _derive(False), 'no font to measure against'))
case('an engine-laid-out title skips them and derives nothing',
     _derive(True) == {})
def _poisoned_cap():
    """Write a bad derived table, assert the refusal, then CLEAN UP.

    Leaving it behind poisoned every later case in this project: the next
    wrap.capacity() call loaded it and aborted the suite after the case had already
    reported ok.
    """
    path = os.path.join(_ewroot, 'work', 'ko', 'capacity.json')
    json.dump({'dialogue/x': 0}, open(path, 'w'))
    try:
        return _prov_refuses(_reread_cap, 'not positive line counts')
    finally:
        os.remove(path)
        wrap.invalidate_capacity()


case('the derived capacity table is validated, not trusted', _poisoned_cap())
case('a capacity value that is not a positive line count is refused',
     _prov_refuses(lambda: _ew({'engine_wraps': True, 'capacity': {'dialogue': 0}},
                               'x', 'x'),
                   'capacity values must be positive line counts'))

# How much a translation may GROW depends on who owns the layout. Where the engine
# wraps, a row may fill the box. Where the CONTAINER owns it, a line that rewraps to
# two cannot be stored at all, and the gate used to pass exactly that: measured on
# DQ7, an overflowing Korean line against a one-line source produced no problem,
# because one page holding two lines is still under a box limit of four - and inject
# would then refuse it, with the gate having reported clean.
if _HAVE_EW_FONT:
    # Spaced words, so the row rewraps at a legitimate break: a 60-syllable single
    # word is refused one step earlier now, for not fitting one line at all, and
    # would no longer exercise the storage rule this case is about.
    _EW_LONG = '\uac00\ub098 ' * 30
    case('a per-line container refuses a line that rewraps, even under the box limit',
         any('cannot be stored' in p for p in
             _ew({'engine_wraps': False, 'capacity': {'dialogue': 4}},
                 'a b', _EW_LONG)[1]))
    case('an engine-laid-out title may still grow a row up to the box limit',
         _ew({'engine_wraps': True, 'capacity': {'dialogue': 4}},
             'a b', _EW_LONG)[1] == [])
    # A word wider than the box has no correct break point inside it, and the old
    # loop emitted one anyway - character by character, with no problem raised.
    case('a word too wide for the box is refused instead of broken mid-word',
         any('inside the word' in p for p in
             _ew({'engine_wraps': False, 'capacity': {'dialogue': 4}},
                 'a b', '\uac00' * 60)[1]))

    # A row whose SOURCE carries a break is measured against ITSELF. The family
    # budget cannot see this defect: it is the widest row anywhere in the family, so
    # a 459px Korean line in a 267px slot passed it and ran off both edges of the
    # screen. 376 rows shipped that way, every one of them reported clean, because
    # padding made the stored line COUNT match while all the text sat on line 1.
    _ROW_SRC = 'aaaaaaaaaa bbbbbbbbbb\ncccccccccc dddddddddd'

    def _row(en, ko, budget=4096, lower_bound=True):
        prof = {'budget': {'default': budget}, 'capacity': {'dialogue': 40},
                'engine_wraps': False, 'budget_is_lower_bound': lower_bound,
                'font_src': [_EW_FONT], 'font_out': [_EW_FONT]}
        return _ew(prof, en, ko)

    def _measured(fn):
        """Run `fn` with the engine-wrap project active, so the font is loadable.

        Measuring outside it reads whichever project the suite is pointed at, which
        may have no font at all - the assertion then dies on a missing font instead
        of reporting what it measured.
        """
        _prev = config.root()
        config.set_root(_ewroot)
        try:
            return fn()
        finally:
            if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
                config.set_root(_prev)

    # A title whose budget IS the measured box keeps the whole box: holding its rows
    # to the widest line each one happens to draw would refuse 7980 correct DQ7 rows,
    # so the row rule is off until the title says its budgets are lower bounds.
    _kept, _kprobs = _row(_ROW_SRC, '\uac00\ub098 ' * 7, lower_bound=False)
    case('a measured box is not narrowed to the widest line one row draws',
         _kprobs == []
         and len([ln for ln in _kept.split('\n') if ln.strip()]) == 1)
    _flowed, _fprobs = _row(_ROW_SRC, '\uac00\ub098 ' * 7)
    case('a collapsed row is re-flowed across the lines its own source draws',
         _fprobs == [] and _flowed.count('\n') == 1
         and all(line.strip() for line in _flowed.split('\n')))
    case('no re-flowed line is wider than the widest line that row itself draws',
         _measured(lambda: max(wrap.text_width(line)
                               for line in _flowed.split('\n'))
                   <= wrap.row_budget(_ROW_SRC)))
    # The family budget here is 4096px, far wider than any real box: without the
    # per-row bound this same value is clean on one line, which is precisely how it
    # shipped.
    case('the family budget alone would have passed the same text on one line',
         _measured(lambda: wrap.rewrap('\uac00\ub098 ' * 7, 4096).count('\n') == 0))
    # A leading blank line is vertical POSITION, not filler: STRTBL/s756 stores
    # eleven empty lines and then its message, which is how the text reaches the
    # bottom of its box. Moving it to line 1 renders in the wrong place while the
    # line count still matches.
    _pos, _pprobs = _row('\n\n\uac00\ub098\ub2e4\ub77c\ub9c8\ubc14\uc0ac\uc544',
                         '\ub9c8\ubc14\uc0ac \uc544\uc790\uc728')
    case('a blank line before the text keeps the text where the source drew it',
         _pprobs == [] and _pos.split('\n')[:2] == ['', '']
         and _pos.split('\n')[2].strip())
    # A lone substitution tag is a line of content: the engine draws a number or a
    # name there. Counting it blank measured eboot.elf/off241da8 as 5 lines where
    # the container draws 6 and refused a correct translation.
    case('a line holding only a substitution tag counts as a drawn line',
         _measured(lambda: wrap.row_line_slots('\uac00\ub098\n{HERO}\n\ub2e4\ub77c')
                   == [0, 1, 2]))
    # Refusal, not silent shortening: only a translator can decide what to drop.
    _over, _oprobs = _row(_ROW_SRC, '\uac00\ub098 ' * 40)
    case('Korean that cannot be broken onto its own source lines is refused',
         any('shorten the translation' in p for p in _oprobs))
    case('a refused row still settles instead of oscillating',
         _row(_ROW_SRC, _over)[0] == _over)
    # A trailing space on the LAST line is the whole normalisation-drift defect.
    # `soften` turns the source's terminal newline into a space, the wrapper used to
    # keep it (it only stripped spaces before a newline), and `normalise_ja_layout`
    # then removed it on the next pass - so `check(check(x)) != check(x)` for 3751 of
    # 14004 sampled DQ7 rows and the audit gate's demand became unsatisfiable.
    def _ew_wrapped(text):
        prof = {'budget': {'default': 64}, 'capacity': {'dialogue': 2},
                'engine_wraps': False,
                'font_src': [_EW_FONT], 'font_out': [_EW_FONT]}
        json.dump(prof, open(os.path.join(_ewroot, 'p.json'), 'w'))
        _prev = config.root()
        config.set_root(_ewroot)
        try:
            return wrap.rewrap(text, 64)
        finally:
            if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
                config.set_root(_prev)

    case('the wrapper ends no line in a space, including the last',
         not any(line.endswith(' ')
                 for line in _ew_wrapped('\uac00\ub098 \ub2e4\ub77c \ub9c8 ').split('\n')))
    # The property the audit gate actually demands. A rule that only becomes
    # reachable after the wrapper joined two display lines must still settle, or the
    # sealed value and the rules can never agree.
    def _ew_check(en, ko):
        prof = {'budget': {'default': 64}, 'capacity': {'dialogue': 4},
                'engine_wraps': False,
                'font_src': [_EW_FONT], 'font_out': [_EW_FONT]}
        json.dump(prof, open(os.path.join(_ewroot, 'p.json'), 'w'))
        _prev = config.root()
        config.set_root(_ewroot)
        try:
            return tr.check(en, ko, {}, 'dialogue')
        finally:
            if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
                config.set_root(_prev)

    # The source shape that caused it: a record ending in a newline, which `soften`
    # turns into a trailing space. Under the pre-fix wrapper this row never settles -
    # each pass appends another space - so the case fails without the fix.
    # The source lines are long enough to hold the Korean: this case is about
    # settling, and a row measured against its OWN source lines has to be given
    # source lines that can hold it, or it refuses first and never reaches the
    # property under test.
    _SETTLE_SRC = 'aaaaaaaaaa bbbbbbbbbb\ncccccccccc dddddddddd\n'
    _once, _p1 = _ew_check(_SETTLE_SRC, '\uac00\ub098 \ub2e4\ub77c\n')
    _twice, _p2 = _ew_check(_SETTLE_SRC, _once)
    case('check settles: normalising an already-normalised row changes nothing',
         _p1 == [] and _p2 == [] and _once == _twice)
else:
    skip('layout growth rules (no built reference font to measure with)')

# Two rules undoing each other must be REPORTED, not resolved by whichever side the
# loop happened to stop on: that would ship text the build's own rules disagree with,
# which is the exact failure the audit gate exists to catch.
def _oscillating_check():
    _real_once = tr._check_once
    flip = {'n': 0}

    def once(en, ko, gl, kind='default', group=None, key=None):
        flip['n'] += 1
        return ('a' if ko == 'b' else 'b'), []

    tr._check_once = once
    try:
        return tr.check('src', 'a', {}, 'dialogue')
    finally:
        tr._check_once = _real_once


case('a value that never settles is reported instead of shipped',
     any('did not settle' in p for p in _oscillating_check()[1]))

print()
print('== a budget belongs to a box, not to a family that inherited it ==')
# DQ7 gave every `#` family the 278px measured from its dialogue box. Two of them
# are the spell and item description panels, whose own 512 and 1112 source lines
# never reach 104px and 119px. Against 278px the wrapper found no line to break, so
# 570 descriptions shipped as one long line each and ran outside the panel on a real
# console - with every gate reporting the corpus clean, because the text did fit the
# width it was measured against.
_evsrc = {
    'panel': [{'key': f'k{i}', 'en': 'aa\nbb\ncc', 'jp': ''} for i in range(20)],
    'dialogue': [{'key': f'd{i}', 'en': 'a much longer authored line here\nand another one',
                  'jp': ''} for i in range(20)],
}
_tinysrc = {'panel': [{'key': 'k1', 'en': 'aa\nbb', 'jp': ''}]}


def _derive_ev(profile_extra, src=None):
    # 400 is under twice the dialogue fixture's own widest authored line, so that
    # family is NOT contradicted and only the narrow one is reported.
    prof = {'budget': {'default': 400}, 'engine_wraps': False}
    if _HAVE_EW_FONT:
        prof['font_src'] = [_EW_FONT]
        prof['font_out'] = [_EW_FONT]
    prof.update(profile_extra)
    json.dump(prof, open(os.path.join(_ewroot, 'p.json'), 'w'))
    os.makedirs(os.path.join(_ewroot, 'work', 'ko'), exist_ok=True)
    _path = os.path.join(_ewroot, 'ev.json')
    json.dump(src if src is not None else _evsrc, open(_path, 'w'), ensure_ascii=False)
    _prev = config.root()
    config.set_root(_ewroot)
    try:
        return capmod.build(_path)
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


if _HAVE_EW_FONT:
    case('a family given more than twice its own widest source line is refused',
         _prov_refuses(lambda: _derive_ev({}), 'panel'))
    case('the refusal names the family and both numbers, not just the rule',
         _prov_refuses(lambda: _derive_ev({}), 'widest source line'))
    case('declaring that family its own budget clears the refusal',
         bool(_derive_ev({'budget': {'default': 400, 'panel': 32}})))
    # Where the ENGINE wraps, a stored row is not a display line, so its width is not
    # evidence about any box and the comparison must not run at all.
    case('an engine-laid-out title is not held to its stored line widths',
         _derive_ev({'engine_wraps': True, 'budget': {'default': 400}},
                    src={'panel': [{'key': f'k{i}', 'en': 'aa', 'jp': ''}
                                   for i in range(20)]}) == {})
    # A handful of short rows is noise, not a bound on a box.
    case('too few measured lines to be evidence does not trigger the refusal',
         bool(_derive_ev({}, src=_tinysrc)))
else:
    skip('budget-versus-evidence rules (no built reference font to measure with)')

print()
print('== built artifact naming and the font gate ==')
# A cartridge project used to emit `<title> (ko).cia` - an NCSD image with a CIA
# extension - so the operator's first action was a CIA installer that rejects it
# for reasons unrelated to the real cause. Both closures below shipped without a
# test in the round that added them, which is the same shape as the defect they
# were fixing.
_bn_root = tempfile.mkdtemp(prefix='hanpatch-builtname-')
json.dump({'budget': {'default': 64}, 'engine_wraps': True},
          open(os.path.join(_bn_root, 'p.json'), 'w'))


def _built_for(rom):
    json.dump({'title': 'T', 'platform': 'threeds', 'adapter': 'crimson_shroud',
               'target': 'ko', 'profile': 'p.json', 'rom': rom},
              open(os.path.join(_bn_root, config.PROJECT_FILE), 'w'))
    _prev = config.root()
    config.set_root(_bn_root)
    try:
        return config.built_name()
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


case('a cartridge project builds a .3ds, not a .cia', _built_for('game.3ds') == 'T (ko).3ds')
case('a CIA project still builds a .cia', _built_for('game.cia') == 'T (ko).cia')
case('a CCI extension is carried through too', _built_for('game.cci') == 'T (ko).cci')
def _built_no_rom():
    json.dump({'title': 'T', 'platform': 'threeds', 'adapter': 'crimson_shroud',
               'target': 'ko', 'profile': 'p.json'},
              open(os.path.join(_bn_root, config.PROJECT_FILE), 'w'))
    _prev = config.root()
    config.set_root(_bn_root)
    try:
        return config.built_name()
    finally:
        if os.path.exists(os.path.join(_prev, config.PROJECT_FILE)):
            config.set_root(_prev)


# This case used to call the helper that WRITES `rom: game.cia` before reading, so
# it re-asserted the previous case and left both defaults in built_name untested.
case('a project with no declared rom falls back to .cia',
     _built_no_rom() == 'T (ko).cia')
case('an extensionless rom still yields a .cia name',
     _built_for('gamedata') == 'T (ko).cia')

# The font gate: a build that INTRODUCES characters the source never used cannot be
# verified while no target font exists. The predicate is deliberately not "the
# manifest has non-ASCII text" - a Japanese source is non-ASCII and the shipped
# font renders it, so that version refused an identity rebuild.
from hanpatch.adapters import dq7 as _dq7mod  # noqa: E402

_fg_root = tempfile.mkdtemp(prefix='hanpatch-fontgate-')
os.makedirs(os.path.join(_fg_root, 'work'), exist_ok=True)
json.dump({'budget': {'default': 64}, 'engine_wraps': False, 'source_lang': 'ja',
           'font_out': []},
          open(os.path.join(_fg_root, 'p.json'), 'w'))
json.dump({'title': 'DQ7', 'platform': 'threeds', 'adapter': 'dq7', 'target': 'ko',
           'profile': 'p.json', 'rom': 'game.3ds'},
          open(os.path.join(_fg_root, config.PROJECT_FILE), 'w'))
json.dump({'fam': [{'key': 'k.txt', 'en': '\u3053\u3093\u306b\u3061\u306f', 'jp': ''}]},
          open(os.path.join(_fg_root, 'work', 'text_src.json'), 'w'), ensure_ascii=False)
_prev_fg = config.root()
config.set_root(_fg_root)
try:
    _ad = _dq7mod.DragonQuest7()
    case('text identical to the source introduces no glyph',
         _ad._chars_absent_from_source({'fam/k.txt': '\u3053\u3093\u306b\u3061\u306f'}) == set())
    case('ASCII-only text introduces no glyph',
         _ad._chars_absent_from_source({'fam/k.txt': 'OK 123'}) == set())
    case('Hangul is counted as a glyph the source never used',
         len(_ad._chars_absent_from_source({'fam/k.txt': '\ud55c\uae00'})) == 2)
    case('a Japanese character the source never used still counts',
         _ad._chars_absent_from_source({'fam/k.txt': '\u4e00'}) == {'\u4e00'})
    # Absent evidence must REFUSE, not report "no new glyphs". The first version of
    # this predicate returned an empty set there, which handed a Korean build a
    # green verify precisely because the comparison basis was missing - and
    # `pipeline.verify` does not require the extracted source to exist.
    _src_file = os.path.join(_fg_root, 'work', 'text_src.json')
    os.rename(_src_file, _src_file + '.hidden')
    try:
        case('a missing extracted source is refused, not read as no-new-glyphs',
             _prov_refuses(
                 lambda: _ad._chars_absent_from_source({'fam/k.txt': '\ud55c'}),
                 'Run `hanpatch extract` first'))
        case('an empty manifest needs no comparison basis',
             _ad._chars_absent_from_source({}) == set())
    finally:
        os.rename(_src_file + '.hidden', _src_file)
finally:
    if os.path.exists(os.path.join(_prev_fg, config.PROJECT_FILE)):
        config.set_root(_prev_fg)


print('== anchor versioning and the drift report ==')
_av_root = tempfile.mkdtemp(prefix='hp-anchorver-')
_av_prev = config.root()
try:
    # the working directory is work/<target>, not work/ - writing to the wrong one
    # made the report examine nothing and call it clean, which is why it now refuses
    os.makedirs(os.path.join(_av_root, 'profiles'))
    # Two enforced names and one soft hint. The soft one is the point of the design:
    # it must not be part of the contract, so editing it must cost no revalidation.
    _av_prof = {'source_lang': 'ja', 'target_lang': 'ko', 'engine_wraps': False,
                'terms': {'アアア': '가가', 'イイイ': '나나', 'ウウウ': '다다'},
                'hard_terms': ['アアア', 'イイイ']}
    json.dump(_av_prof, open(os.path.join(_av_root, 'profiles', 'p.json'), 'w'),
              ensure_ascii=False)
    json.dump({'profile': 'profiles/p.json'},
              open(os.path.join(_av_root, config.PROJECT_FILE), 'w'))
    _av_work = os.path.join(_av_root, 'work', 'ko')
    os.makedirs(_av_work)
    _av_src = {'fam': [{'key': 'k1', 'en': 'アアアの話', 'jp': ''},
                       {'key': 'k2', 'en': 'イイイの話', 'jp': ''},
                       {'key': 'k3', 'en': 'ウウウの話', 'jp': ''}]}
    json.dump(_av_src, open(os.path.join(_av_root, 'work', 'text_src.json'), 'w'),
              ensure_ascii=False)
    json.dump({'アアアの話': '가가 이야기', 'イイイの話': '나나 이야기',
               'ウウウの話': '다다 이야기'},
              open(os.path.join(_av_work, 'tm.json'), 'w'), ensure_ascii=False)
    config.set_root(_av_root)
    _av_rows = ['アアアの話', 'イイイの話', 'ウウウの話']
    _v1 = glossary.record_version()
    _rec = {r: _v1 for r in _av_rows}
    case('the enforced contract holds only the hard terms, not the hints',
         set(glossary.enforced_contract()) == {'アアア', 'イイイ'})
    case('an unchanged contract re-sweeps nothing',
         glossary.resweep(_av_rows, _rec) == [])
    case('a row with no recorded version is re-swept fail-closed',
         len(glossary.resweep(_av_rows, {})) == 3)

    def _edit(term, ko):
        pr = json.load(open(os.path.join(_av_root, 'profiles', 'p.json')))
        pr['terms'][term] = ko
        json.dump(pr, open(os.path.join(_av_root, 'profiles', 'p.json'), 'w'),
                  ensure_ascii=False)
        config.set_root(_av_root)

    _edit('ウウウ', '다다다')
    case('editing a HINT does not move the version',
         glossary.anchor_version() == _v1)
    case('editing a hint re-sweeps nothing',
         glossary.resweep(_av_rows, _rec) == [])
    _edit('ウウウ', '다다')

    _edit('アアア', '가가가')
    case('editing an ENFORCED term moves the version',
         glossary.anchor_version() != _v1)
    case('the re-sweep selects only the rows carrying that term',
         glossary.resweep(_av_rows, _rec) == ['アアアの話'])
    _edit('アアア', '가가')
    case('restoring the enforced form restores the version',
         glossary.anchor_version() == _v1)

    # the ja drift report: reporting, never gating
    json.dump({'アアアの話': '가가 이야기', 'イイイの話': '나나 이야기',
               'ウウウの話': '이야기'},          # hint dropped: inconsistent, not a failure
              open(os.path.join(_av_work, 'tm.json'), 'w'), ensure_ascii=False)
    json.dump({'fam': [{'key': 'k3', 'en': 'ウウウの話', 'jp': ''},
                       {'key': 'k4', 'en': 'ウウウの村', 'jp': ''}]},
              open(os.path.join(_av_root, 'work', 'text_src.json'), 'w'),
              ensure_ascii=False)
    json.dump({'ウウウの話': '다다 이야기', 'ウウウの村': '이야기'},
              open(os.path.join(_av_work, 'tm.json'), 'w'), ensure_ascii=False)
    config.set_root(_av_root)
    _src2 = json.load(open(os.path.join(_av_root, 'work', 'text_src.json')))
    _in, _co, _ex = _ad_audit.term_rendering(_src2, tm.load())
    case('one run rendered two ways is reported',
         any(t == 'ウウウ' and have == 1 and miss == 1 for t, have, miss in _in))
    # a Korean form turning up where its source run is absent is a collision, but ONLY
    # for a proper noun: a common noun's Korean rendering legitimately occurs anywhere
    json.dump({'fam': [{'key': 'k1', 'en': 'アアアの話', 'jp': ''},
                       {'key': 'k5', 'en': 'ほかの話', 'jp': ''}]},
              open(os.path.join(_av_root, 'work', 'text_src.json'), 'w'),
              ensure_ascii=False)
    json.dump({'アアアの話': '가가 이야기', 'ほかの話': '가가 다른 이야기'},
              open(os.path.join(_av_work, 'tm.json'), 'w'), ensure_ascii=False)
    config.set_root(_av_root)
    _src3 = json.load(open(os.path.join(_av_root, 'work', 'text_src.json')))
    _in3, _co3, _ex3 = _ad_audit.term_rendering(_src3, tm.load())
    case('an enforced name used where its source run is absent is a collision',
         any(t == 'アアア' and n == 1 for t, n in _co3))
    _p3 = json.load(open(os.path.join(_av_root, 'profiles', 'p.json')))
    _p3['hard_terms'] = []
    json.dump(_p3, open(os.path.join(_av_root, 'profiles', 'p.json'), 'w'),
              ensure_ascii=False)
    config.set_root(_av_root)
    _in4, _co4, _ex4 = _ad_audit.term_rendering(_src3, tm.load())
    case('a hint is not collision-checked, because common Korean occurs everywhere',
         _co4 == [])
finally:
    config.set_root(_av_prev)
    shutil.rmtree(_av_root, ignore_errors=True)


print('== short enforced names need a word boundary ==')
_mp = glossary.mandate_present
for _kt, _flat, _want, _why in [
        ('마석', '족장의 마석', True, 'a mandate after a space is present'),
        ('마석', '수정 마석에서', True,
         'the right-hand side is NOT checked: Korean continues a name with 에서'),
        ('키슈', '키슈족의 전사', True, 'nor is a compound suffix like 족 a rejection'),
        ('매복', '매복당했다', True, 'nor a verbalising suffix'),
        ('결계', '방호 결계였다', True, 'nor the contracted copula'),
        ('장', '족장이 말했다', False,
         'but a mandate that is the TAIL of a longer word is not present'),
        ('마석', '흑마석을 들었다', False, 'nor when a modifier runs into it'),
        ('반즈', '반즈 왕', True, 'a name at the start of the line is present'),
        ('반즈', '왕 반즈', True, 'and after a space'),
        ('반즈', '그반즈가', False, 'and not inside another word'),
]:
    case(_why, _mp(_kt, _flat) is _want)
case('an empty mandate is never present', _mp('', '아무것') is False)

print('== an unenforceable mandate is refused at declaration ==')
case('a one-syllable enforced rendering is refused, not silently passed',
     _prov_refuses(lambda: glossary._refuse_unenforceable({'x': '얀'}, ['x']),
                   'one-syllable rendering is contained in ordinary Korean words'))
case('a two-syllable enforced rendering is accepted',
     glossary._refuse_unenforceable({'x': '반즈'}, ['x']) is None)


print('== register is derived from the source, not declared per family ==')
from hanpatch import register as _reg
case('a polite sentence-final marker is detected',
     _reg.marker_of('こちらへどうぞ。ご案内します。') == _reg.POLITE)
case('a plain sentence-final marker is detected',
     _reg.marker_of('もう行くのだ。') == _reg.PLAIN)
case('a politeness formula is NOT read as a plain ender',
     _reg.marker_of('こちらへどうぞ。') is None)
case('a bare sentence ender too weak to trust declares nothing',
     _reg.marker_of('もう行くぞ。') is None)
case('a polite clause closed by a japanese bracket is still polite',
     _reg.marker_of('「わかりました」') == _reg.POLITE)
case('a string with BOTH levels declares nothing rather than picking one',
     _reg.marker_of('「行きます」と言っただろう。') is None)
case('a string with no marker declares nothing',
     _reg.marker_of('アアア') is None)
case('an empty string declares nothing', _reg.marker_of('') is None)
case('ます inside a verb stem is not a polite marker',
     _reg.marker_of('用事を済ませておいた') is None)
_reg_prev = config.root()
_reg_root = tempfile.mkdtemp(prefix='hp-register-')
try:
    os.makedirs(os.path.join(_reg_root, 'profiles'))
    os.makedirs(os.path.join(_reg_root, 'work'))
    json.dump({'source_lang': 'ja', 'target_lang': 'ko'},
              open(os.path.join(_reg_root, 'profiles', 'p.json'), 'w'))
    json.dump({'profile': 'profiles/p.json'},
              open(os.path.join(_reg_root, config.PROJECT_FILE), 'w'))
    json.dump({'fam': []}, open(os.path.join(_reg_root, 'work', 'text_src.json'), 'w'))
    config.set_root(_reg_root)
    case('an undeclared fallback register is refused, not guessed',
         _prov_refuses(_reg.declared_default, 'REGISTER UNDECLARED'))
    case('a marker-less string refuses when the fallback is undeclared',
         _prov_refuses(lambda: _reg.instruction('アアア'), 'REGISTER UNDECLARED'))
    for _bad in ('Plain', '', 'formal', None):
        _pr = json.load(open(os.path.join(_reg_root, 'profiles', 'p.json')))
        _pr['register_default'] = _bad
        json.dump(_pr, open(os.path.join(_reg_root, 'profiles', 'p.json'), 'w'))
        config.set_root(_reg_root)
        case(f'register_default {_bad!r} is refused',
             _prov_refuses(_reg.declared_default, 'REGISTER UNDECLARED'))
    _pr = json.load(open(os.path.join(_reg_root, 'profiles', 'p.json')))
    _pr['register_default'] = 'plain'
    json.dump(_pr, open(os.path.join(_reg_root, 'profiles', 'p.json'), 'w'))
    config.set_root(_reg_root)
    case('a row is a record, so a marker on any of its lines settles it',
         _reg.marker_of('アアア\nもう行くのだ。') == _reg.PLAIN)
    case('a record carrying both levels declares nothing',
         _reg.marker_of('ご案内します。\nもう行くのだ。') is None)
    case('a derived polite string is instructed as polite',
         '존댓말' in _reg.instruction('ご案内します。'))
    case('a derived plain string is instructed as plain',
         '평서형' in _reg.instruction('もう行くのだ。'))
finally:
    config.set_root(_reg_prev)
    shutil.rmtree(_reg_root, ignore_errors=True)
case('an english-source title is told no register at all',
     _reg.instruction('Go now.') == '')


print('== pool seats spread across endpoints, not models ==')
class _FakeProv:
    def __init__(self, i): self.id = i
_il = _prov.interleave
case('two models on one endpoint are separated by the other endpoints',
     [p.id for p in _il([_FakeProv('groq:a'), _FakeProv('groq:b'),
                         _FakeProv('nim:c'), _FakeProv('zen:d')])]
     == ['groq:a', 'nim:c', 'zen:d', 'groq:b'])
case('an endpoint with more models keeps its extras at the tail',
     [p.id for p in _il([_FakeProv('groq:a'), _FakeProv('groq:b'),
                         _FakeProv('groq:c'), _FakeProv('nim:d')])]
     == ['groq:a', 'nim:d', 'groq:b', 'groq:c'])
case('a single-endpoint pool is unchanged',
     [p.id for p in _il([_FakeProv('groq:a'), _FakeProv('groq:b')])]
     == ['groq:a', 'groq:b'])
case('an empty pool interleaves to empty', _il([]) == [])
case('every input provider survives interleaving',
     len(_il([_FakeProv(f'e{i%3}:m{i}') for i in range(9)])) == 9)


print('== a parked endpoint is not scheduled again until it says so ==')
case('a rotator park message yields its own wait',
     _prov._retry_after(None, 'all 4 Groq key(s) are parked; retry in 34s') == 34.0)
case('a Retry-After header wins when present',
     _prov._retry_after({'Retry-After': '12'}, 'retry in 99s') == 12.0)
case('a 429 with no number still parks for the default',
     _prov._retry_after(None, 'too many requests') == 20.0)
case('a fractional wait is honoured',
     _prov._retry_after(None, 'retry in 8.8s') == 8.8)
class _PP:
    def __init__(self, i, until=0.0): self.id, self.parked_until = i, until
_now = 1000.0
case('a parked provider is filtered out of the live pool',
     [p.id for p in _prov.available([_PP('a', _now + 5), _PP('b')], now=_now)] == ['b'])
case('a provider whose park has expired comes back',
     [p.id for p in _prov.available([_PP('a', _now - 1), _PP('b')], now=_now)]
     == ['a', 'b'])
case('an all-parked pool reports empty rather than pretending',
     _prov.available([_PP('a', _now + 5)], now=_now) == [])


print('== every adapter that ships fonts reports them through the CLI ==')
from hanpatch import adapter as _ad_mod
import hanpatch.adapters.dq7            # noqa: F401  (registers the adapter)
import hanpatch.adapters.crimson_shroud  # noqa: F401
for _name in ('dq7', 'crimson_shroud'):
    _cls = type(_ad_mod.get(_name))
    case(f'{_name} overrides build_fonts rather than inheriting the no-op',
         _cls.build_fonts is not _ad_mod.Adapter.build_fonts)
    case(f'{_name} declares its font paths for width measurement',
         _cls.font_paths is not _ad_mod.Adapter.font_paths)


print('== a container that owns layout keeps the stored line count exactly ==')
_pad = _wrap._pad_to_source_lines
case('a shorter translation is padded with trailing blanks',
     _pad('한 줄', 'a\nb\nc') == '한 줄\n\n')
case('an equal-length translation is untouched',
     _pad('가\n나\n다', 'a\nb\nc') == '가\n나\n다')
case('a longer translation is left alone for the refusal to catch',
     _pad('가\n나\n다\n라', 'a\nb') == '가\n나\n다\n라')
case('padding is per page, not across the whole string',
     _pad('가<page>나', 'a\nb<page>c\nd\ne') == '가\n<page>나\n\n')
case('a page-count mismatch is not padded, it is returned for refusal',
     _pad('가<page>나<page>다', 'a\nb') == '가<page>나<page>다')
case('a single-line source needs no padding',
     _pad('가', 'a') == '가')


print('== the register the source declares is verified, not merely requested ==')
for _ja, _ko, _want, _why in [
        ('ご案内します。', '안내하겠습니다', None,
         'a polite source with a polite translation passes'),
        ('ご案内します。', '안내한다', 'plain',
         'a polite source translated plain is reported'),
        ('もう行くのだ。', '이제 간다', None,
         'a plain source with a plain translation passes'),
        ('もう行くのだ。', '이제 갑니다', 'polite',
         'a plain source translated polite is reported'),
        ('アアア', '아아아', None,
         'a source that declares nothing is never reported'),
        ('ご案内します。', '안내해요', None,
         'the informal polite -해요 counts as polite'),
        ('ご案内します。', '이쪽으로 오세요', None,
         'an imperative -세요 counts as polite'),
        ('もう行くのだ。', '이제 가자', None,
         'a propositive is plain'),
        ('ご案内します。', '이쪽', None,
         'a one-word fragment cannot carry a speech level and is not reported'),
        # A mother waking her son. なさい commands a subordinate; it does not defer to the
        # listener, and scoring it polite put Korean honorifics in a parent's mouth.
        ('起きなさい！', '일어나렴!', None,
         'なさい alone does not declare a polite source'),
        ('ごめんなさい。', '미안', None,
         'ごめんなさい does not declare a register either'),
        ('早く行きなさい。ご案内します。', '어서 가라', 'plain',
         'a real politeness marker in the same line still declares polite'),
]:
    _d = _reg.divergence(_ja, _ko)
    case(_why, (_d is None) if _want is None
         else (_d is not None and _d.endswith(_want)))
case('a -ㅂ니다 form on any stem reads as polite, not just 습니다',
     _reg.of_korean('갑니다') == _reg.POLITE
     and _reg.of_korean('봅니다') == _reg.POLITE)
case('a plain declarative reads as plain', _reg.of_korean('간다') == _reg.PLAIN)
# -니까 is the tail of the polite question -ㅂ니까 AND an everyday plain connective.
# Measured: every one of the 24 rows it wrongly marked polite was 그러니까 / 없으니까 /
# 테니까 / 다니까 - 'because', not a question. The polite reading is the one whose
# preceding syllable ends in ㅂ.
for _s, _want, _why in [
        ('그러니까 가자', _reg.PLAIN, 'the causal 그러니까 is not polite'),
        ('없다니까!', _reg.PLAIN, 'nor the emphatic -다니까'),
        ('좋습니까', _reg.POLITE, 'but -습니까 is'),
        ('정말입니까', _reg.POLITE, 'and -입니까 is'),
        ('가십니까', _reg.POLITE, 'and -십니까 is'),
        ('어디 갔죠', _reg.POLITE, 'the -죠 contraction is polite'),
]:
    case(_why, _reg.of_korean(_s) == _want)
case('an empty translation carries no speech level',
     _reg.of_korean('') is None)
case('a noun fragment carries no speech level, so it is never a violation',
     _reg.of_korean('왕의 검') is None
     and _reg.divergence('ご案内します。', '왕의 검') is None)
case('a line ending mid-sentence carries no speech level',
     _reg.of_korean('그리고 그때') is None)
case('a markup-only tail does not hide a real plain ending',
     _reg.of_korean('간다<wait=0.5>') == _reg.PLAIN)
case('a real plain ending against a polite source is still reported',
     _reg.divergence('ご案内します。', '안내한다') is not None)
case('mixed target evidence does not invent a whole-record register',
     _reg.of_korean('이쪽으로 오세요. 이제 간다') is None
     and _reg.divergence('もう行くのだ。', '이쪽으로 오세요. 이제 간다') is None)
case('numeric spans are not mistaken for copied Latin words',
     tr.copied_spans('10 10 1000', '10 10 1000') == [])
# A stat token fused to a digit run is still a stat token. The exemption tested
# only bare words, so `HP100` fell outside it and every correct translation of a
# stat line read as copied prose: measured on Classic Dungeon X2, 57 sources
# carry such a token (`lv999`, `sp12`, `atk999`, `x2`) and 32 STRTBL rows plus 15
# WEAPON rows were IMPOSSIBLE to pass - satisfying the rule required corrupting
# the digits the engine reads.
case('an allow-listed stat token fused to digits is not a copied span',
     tr.copied_spans('HP100 MP50 LV20', 'HP100 MP50 LV20') == [])
case('digits alone do not launder a genuinely copied span',
     tr.copied_spans('the ancient sword 10', 'the ancient sword 10') != [])
case('a copied span is still caught when it is pure prose',
     tr.copied_spans('the ancient sword', 'the ancient sword') != [])
case('an embedded polite marker without a final ending is undecided',
     _reg.of_korean('이쪽으로 오세요. 그리고 그때') is None)

print('== the QA repair pass reads the verdict file it actually has ==')
from hanpatch import run as _runmod
_qf = {'aaaa': [{'d': 'defect', 'a': 2, 'f': 3, 'en': 'src1', 'ko': 'ko1', 'r': '오역'},
                {'d': 'pass', 'a': 5, 'f': 5, 'en': 'src1', 'ko': 'ko1', 'r': ''}],
       'bbbb': [{'d': 'defect', 'a': 2, 'f': 2, 'en': 'src2', 'ko': 'stale', 'r': '비문'}]}
_qr = _runmod.qa_reasons(_qf, {'src1': 'ko1', 'src2': 'ko2'}, 4)
case('a flagged pair is keyed by source, not by the pair hash',
     list(_qr) == ['src1'] and _qr['src1'] == ['오역'])
case('a verdict about a value no longer shipped is not repair work',
     'src2' not in _qr)
case('a low-scoring pass is still repair work',
     list(_runmod.qa_reasons({'c': [{'d': 'pass', 'a': 3, 'f': 5,
                                     'en': 'src1', 'ko': 'ko1', 'r': 'x'}]},
                             {'src1': 'ko1'}, 4)) == ['src1'])
# The judged value is the SEALED one, so freshness is decided against the manifest.
case('shipped values come from the manifest, not the raw memory',
     _runmod.shipped_values({'f': [{'en': 'src1', 'key': 'k1'}]},
                            {'f/k1': 'sealed'}) == {'src1': 'sealed'})
case('a source with no manifest entry is not shippable and carries no verdict',
     _runmod.shipped_values({'f': [{'en': 'src1', 'key': 'k1'}]}, {}) == {})
# The repair loop asks for an attempt cap. When `run` did not offer one the whole loop
# died on TypeError at startup, was restarted by its supervisor every five minutes, and
# the corpus sat unrepaired for two days while every log line said `repair=up`.
_LEDGER = {'k1': [{'en': 'src1', 'ko': 'try1', 'd': 'defect', 'a': 2, 'f': 2,
                   'judge': 'j'},
                  {'en': 'src1', 'ko': 'try1', 'd': 'defect', 'a': 2, 'f': 2,
                   'judge': 'j2'}],
           'k2': [{'en': 'src1', 'ko': 'try2', 'd': 'defect', 'a': 2, 'f': 2,
                   'judge': 'j'}],
           'k3': [{'en': 'src1', 'ko': 'ko1', 'd': 'defect', 'a': 2, 'f': 2,
                   'judge': 'j'}]}
case('an attempt is a distinct judged value, not a verdict',
     _runmod.judged_values(_LEDGER) == {'src1': {'try1', 'try2', 'ko1'}})
case('a source that has spent its attempts is not queued again',
     'src1' not in _runmod.qa_reasons(_qf, {'src1': 'ko1'}, 4,
                                      ledger=_LEDGER, max_attempts=3))
case('a source with attempts left is still queued',
     'src1' in _runmod.qa_reasons(_qf, {'src1': 'ko1'}, 4,
                                  ledger=_LEDGER, max_attempts=4))
case('no cap means no source is withheld from repair',
     'src1' in _runmod.qa_reasons(_qf, {'src1': 'ko1'}, 4, ledger=_LEDGER))
case('a stalled source is reported with the attempts it burned',
     _runmod.qa_stalled(_qf, {'src1': 'ko1'}, 4, _LEDGER, 3)['src1']['attempts'] == 3)
case('a source still inside the cap is not called stalled',
     _runmod.qa_stalled(_qf, {'src1': 'ko1'}, 4, _LEDGER, 4) == {})
case('the repair queue and the stalled list never overlap',
     not (set(_runmod.qa_reasons(_qf, {'src1': 'ko1'}, 4,
                                 ledger=_LEDGER, max_attempts=3))
          & set(_runmod.qa_stalled(_qf, {'src1': 'ko1'}, 4, _LEDGER, 3))))
print('== a closed account is refused at the call, not at the evidence ==')


def _judges_with(spec):
    prev = _qamod._POOL_OVERRIDE
    try:
        _qamod._POOL_OVERRIDE = spec
        return _qamod.active_judges()
    finally:
        _qamod._POOL_OVERRIDE = prev


# The two lists must stay separate. This box holds 49,807 verdicts from the retired lane, so
# dropping it from JUDGES to stop the spending would have the gate reject every one of them
# as an unknown judge - discarding coverage that was already paid for in order to avoid
# paying again.
case('a retired lane keeps its judge identity so its recorded verdicts stay valid',
     all(l in _qamod.JUDGES for l in _qamod.RETIRED_LANES))
case('a retired lane is no longer counted as a metered lane to reach for',
     not (set(_qamod.RETIRED_LANES) & set(_qamod.METERED_LANES)))
case('naming a retired lane is refused loudly rather than silently dropped',
     _prov_refuses(lambda: _judges_with(
         'codex1:gpt-5.6-luna,' + _qamod.RETIRED_LANES[0]), 'retired judge lane'))
case('the default cheap panel does not contain a retired lane',
     not (set(_qamod.RETIRED_LANES) & set(_qamod.CHEAP_QA_JUDGES)))
_provmod = __import__('hanpatch.providers', fromlist=['x'])
case('the retired provider has no endpoint left in the registry',
     not (set(_provmod.RETIRED_PROVIDERS) & set(_provmod.ENDPOINTS)))
case('a stale pool string naming the retired provider fails at build, not at billing',
     _prov_refuses(lambda: _provmod.build_pool(['deepseek:deepseek-v4-pro']),
                   'retired provider'))

print('== a below-floor score blocks unless a different scale contradicts it ==')
_qg = __import__('hanpatch.qagate', fromlist=['x'])


def _v(judge, d='pass', a=5, f=5, r=''):
    return {'judge': judge, 'd': d, 'a': a, 'f': f, 'r': r, 'en': 'EN', 'ko': 'KO'}

# The strict default assumes the judges share a scale. Measured on DQ7, the share of
# verdicts below the floor over the SAME corpus ran 0.14% to 14.62% across lanes, and three
# accounts of ONE model supplied most of the low scores. So the knob exists; it is off
# unless a profile declares it, and it never touches a mechanical check.
_fc_prev = (_qg.floor_corroboration, _qg.independence, _qg.judge_identity, _qg.JUDGES,
            _qg.defect_corroboration)
try:
    _qg.JUDGES = {'la:m1', 'lb:m2', 'lc:m3'}
    _qg.independence = lambda: 'lane'
    _qg.judge_identity = lambda j: j
    _qg.defect_corroboration = lambda: 1
    _qg.floor_corroboration = lambda: 1
    case('by default one below-floor score blocks',
         'below floor' in (_qg.panel_problem([_v('la:m1'), _v('lb:m2', a=2)],
                                             'EN', 'KO', '') or ''))
    _qg.floor_corroboration = lambda: 2
    case('a lone low score contradicted by an independent judge no longer blocks',
         _qg.panel_problem([_v('la:m1'), _v('lb:m2', a=2)], 'EN', 'KO', '') is None)
    case('two judges below the floor still blocks',
         'corroborated' in (_qg.panel_problem(
             [_v('la:m1', a=2), _v('lb:m2', f=3)], 'EN', 'KO', '') or ''))
    # Nobody passed it, so the low score is the only reading anyone has. Ignoring it would
    # not be corroboration, it would be discarding the sole verdict.
    case('an UNCONTRADICTED low score still blocks on one vote',
         'uncontradicted' in (_qg.panel_problem([_v('la:m1', a=2)], 'EN', 'KO', '') or ''))
    # A pass from the producing model is self-serving, so it cannot be the contradiction
    # that clears a low score - otherwise a model could rescue its own row by praising it.
    case("the producing model's own pass does not contradict a low score",
         'below floor' in (_qg.panel_problem(
             [_v('la:m1', a=2), _v('lb:m2')], 'EN', 'KO', 'lb:m2') or ''))
    # Mechanical problems are decided before any of this and are not votes.
    case('a mechanical problem still blocks regardless of the floor policy',
         _qg.panel_problem([_v('la:m1'), _v('lb:m2')], 'EN', '', '') is not None)
finally:
    (_qg.floor_corroboration, _qg.independence, _qg.judge_identity, _qg.JUDGES,
     _qg.defect_corroboration) = _fc_prev
_fc_cfg = config.prof
try:
    config.prof = lambda k, *a: 0 if k == 'floor_corroboration' else _fc_cfg(k, *a)
    case('a floor threshold of zero is refused',
         _prov_refuses(_qg.floor_corroboration, 'at least 1'))
    config.prof = lambda k, *a: 'two' if k == 'floor_corroboration' else _fc_cfg(k, *a)
    case('a non-integer floor threshold is refused',
         _prov_refuses(_qg.floor_corroboration, 'must be an integer'))
    config.prof = lambda k, *a: None if k == 'floor_corroboration' else _fc_cfg(k, *a)
    case('an absent floor declaration keeps the strict default of one',
         _qg.floor_corroboration() == 1)
finally:
    config.prof = _fc_cfg
_qg_src = open(os.path.join(ROOT, 'hanpatch/qagate.py')).read()
case('the floor policy is printed by the gate and recorded in the approval token',
     "'floor_corroboration': floor_corroboration()" in _qg_src
     and 'floor corroboration' in _qg_src)

print('== accounts reserved for translation are never spent on judging ==')
# The operator keeps Claude for translation. A list of lanes would be wrong here: the same
# accounts reach Claude directly, through the `agy` gateway, and through the `a6` relay, so
# the rule has to be about the account, not about the spelling of one path.
for _lane in ('claudelee:sonnet', 'claudedrtechmes:opus', 'agy:claude-sonnet-4.6',
              'a6:claude-sonnet-5'):
    case(f'{_lane} is recognised as reserved', _qamod.reserved(_lane))
for _lane in ('codex1:gpt-5.6-luna', 'a6:deepseek-v4-flash',
              'nimproxy:google/gemma-4-31b-it'):
    case(f'{_lane} is not reserved', not _qamod.reserved(_lane))
case('the default cheap panel contains no reserved lane',
     not [j for j in _qamod.CHEAP_QA_JUDGES if _qamod.reserved(j)])
case('naming a reserved lane is refused rather than silently dropped',
     _prov_refuses(lambda: _judges_with('codex1:gpt-5.6-luna,claudelee:sonnet'),
                   'reserved lane'))
# Widening is the path that spends without a decision, and it is reached exactly when the
# panel is short - the moment a rescue looks justified. Every "do not call" rule must hold
# there too, so assert the source of that loop skips all four categories.
_qa_src = open(os.path.join(ROOT, 'hanpatch/qa.py')).read()
_widen = _qa_src.split('for spec in LEGACY_JUDGES:', 1)[-1].split('return pool', 1)[0]
case('automatic widening skips metered, parked, retired and reserved lanes',
     all(t in _widen for t in ('METERED_LANES', 'PARKED_RUNTIME_LANES',
                               'RETIRED_LANES', 'reserved(spec)')))
# Reserved is about the next call, not the evidence: those verdicts were already paid for.
case('a reserved lane keeps its judge identity so recorded verdicts stay valid',
     'claudelee:sonnet' in _qamod.JUDGES)
# An account can leave the box; the calls it already made cannot be unmade. Discovering
# judge identity from the credentials directory turned 680 recorded verdicts into
# `unknown judge` the moment `lee2` was removed, which is the same coverage collapse the
# retirement rule exists to prevent.
case('a departed Claude account keeps its judge identity',
     all(f'claude{_a}:{_m}' in _qamod.JUDGES
         for _a in _qamod.DEPARTED_CLAUDE_ACCOUNTS for _m in _qamod.CLAUDE_MODELS))
case('a departed Claude account is still refused for new calls',
     all(_qamod.reserved(f'claude{_a}:{_m}')
         for _a in _qamod.DEPARTED_CLAUDE_ACCOUNTS for _m in _qamod.CLAUDE_MODELS))

print('== the repair selector blocks on the same evidence as the gate ==')
# If the selector is looser than the gate, every extra row it queues is a rewrite of text
# that was already releasable - and the rewrite gets a fresh, differently-opinionated
# verdict. That is the loop this policy exists to stop, so the two must agree.
_cf = {'p1': [{'en': 's1', 'ko': 'k1', 'd': 'defect', 'a': 5, 'f': 5, 'r': '취향',
               'judge': 'la:m1'}],
       'p2': [{'en': 's2', 'ko': 'k2', 'd': 'defect', 'a': 5, 'f': 5, 'r': '오역',
               'judge': 'la:m1'},
              {'en': 's2', 'ko': 'k2', 'd': 'defect', 'a': 5, 'f': 5, 'r': '오역',
               'judge': 'lb:m2'}],
       'p3': [{'en': 's3', 'ko': 'k3', 'd': 'pass', 'a': 2, 'f': 5, 'r': '점수',
               'judge': 'la:m1'}]}
_cs = {'s1': 'k1', 's2': 'k2', 's3': 'k3'}
case('with corroboration of one, a lone complaint is work',
     's1' in _runmod.qa_reasons(_cf, _cs, 4, corroboration=1))
case('with corroboration of two, a lone complaint is not work',
     's1' not in _runmod.qa_reasons(_cf, _cs, 4, corroboration=2))
case('two judges agreeing is work even under corroboration',
     's2' in _runmod.qa_reasons(_cf, _cs, 4, corroboration=2))
case('a score below the floor is work on one vote, being a measurement',
     's3' in _runmod.qa_reasons(_cf, _cs, 4, corroboration=2))
# A complaint about a value no longer shipped is already answered, whatever the threshold.
case('a stale complaint is never work',
     _runmod.qa_reasons(_cf, {'s1': 'R', 's2': 'R', 's3': 'R'}, 4, corroboration=1) == {})
# The producing model calling its own row bad is an admission, so it needs no second vote.
case("the producer's own defect is work on one vote",
     's1' in _runmod.qa_reasons(_cf, _cs, 4, corroboration=2,
                                producers={'s1': 'la:m1'}))
case('the selector default stays strict when no policy is passed',
     's1' in _runmod.qa_reasons(_cf, _cs, 4))

# The repair loop runs one `hanpatch translate` per family and hands it the actionable map
# it already computed. Without the option every one of those 332 processes re-read - and
# re-verified - an 80MB verdict file for an identical answer, 120s of the 135s a family
# took; with the option missing from the parser, argparse rejected the whole command and
# the loop repaired nothing at all.
_cli_src = open(os.path.join(ROOT, 'hanpatch/cli.py')).read()
case('the translate CLI accepts a precomputed QA list',
     "'--qa-list'" in _cli_src and 'qa_list' in _cli_src)


def _translate_argv(**kw):
    import argparse as _ap
    from hanpatch import cli as _cli
    seen = {}
    real = _runmod.main
    try:
        _runmod.main = lambda argv: seen.setdefault('argv', argv) and 0
        _cli.cmd_translate(_ap.Namespace(family='f', models='', limit=0, workers=0,
                                         batch=0, refail=False, qafail=True, **kw))
    finally:
        _runmod.main = real
    return seen.get('argv', [])


case('the precomputed list reaches the translate runner',
     '--qa-list' in _translate_argv(qa_list='/tmp/actionable.json'))
case('no list means the runner is not handed an empty path',
     '--qa-list' not in _translate_argv(qa_list=''))
# `--batch` is not an option of the runner: argparse abbreviation resolves it to
# `--batch-chars`, so `--batch 8` silently capped a batch at eight CHARACTERS of source
# and turned a 22-row family into 34 calls.
case('the runner has no --batch to be mistaken for --batch-chars',
     '--batch-chars' in open(os.path.join(ROOT, 'hanpatch/run.py')).read()
     and "'--batch'," not in open(os.path.join(ROOT, 'hanpatch/run.py')).read())

print('== the judge panel is scaled by identity, not by spend ==')
# Every account on the machine, PLUS every account that has left it. Dropping a departed
# account from the identity set is how 98,707 recorded verdicts stopped counting and 26,719
# shipped pairs blocked as `unknown judge`.
case('every Codex account on the machine is a judge identity',
     _qamod.codex_judges()
     == [f'codex{a}:{_qamod.CODEX_MODEL}'
         for a in list(_prov.codex_accounts())
         + [a for a in _qamod.DEPARTED_CODEX_ACCOUNTS
            if a not in _prov.codex_accounts()]])
case('the runtime panel is the explicit cheap QA tier',
     _qamod.active_judges() == _qamod.CHEAP_QA_JUDGES)
case('the cheap QA tier offers three independent models',
     len({_qamod.lane_model(s) for s in _qamod.active_judges()})
     >= qagate.REQUIRED_JUDGES + 1)
case('the cheap QA tier contains no subscription or paid endpoint',
     not any(s.startswith(('agy:', 'claude', 'codex', 'deepseek:'))
             for s in _qamod.active_judges()))
case('the isolated A6 translation lane is not a QA judge',
     not any(s.startswith('a6') for s in _qamod.active_judges()))
case('a metered lane is never in the preferred runtime panel',
     not any(s.startswith('deepseek:') for s in _qamod.active_judges()))
case('the preferred panel offers at least three independent models',
     len({_qamod.lane_model(s) for s in _qamod.active_judges()})
     >= qagate.REQUIRED_JUDGES + 1)
case('two accounts of one gateway model are one judge identity',
     _qamod.lane_model('agy:gemini-3-pro') == _qamod.lane_model('agy:gemini-3-pro-biz'))
case('a lane that recorded a verdict stays an accepted identity',
     set(_qamod.LEGACY_JUDGES) <= set(_qamod.JUDGES)
     and set(_qamod.codex_judges()) <= set(_qamod.JUDGES))
case('the panel needs one more lane than the release rule requires',
     qagate.REQUIRED_JUDGES + 1 <= len(_qamod.JUDGES))
class _Lane:
    def __init__(self, lane_id, live=True):
        self.id = lane_id
        self._live = live

    def chat(self, *a, **k):
        if not self._live:
            raise RuntimeError('usage limit')
        return '{"0":"ok"}'


case('a lane that refuses the probe is not counted as a judge',
     not _qamod.alive(_Lane('dead:m1', live=False))
     and _qamod.alive(_Lane('live:m1')))
# Judge identity is the MODEL. Two accounts of one model are one opinion, so a panel of
# three same-model accounts cannot satisfy a rule about independent models.
case('accounts and endpoints of one model collapse to one identity',
     _qamod.lane_model('codex1:gpt-5.6-luna') == _qamod.lane_model('codex2:gpt-5.6-luna')
     and (_qamod.lane_model('deepseek:deepseek-v4-pro')
          == _qamod.lane_model('nimproxy:deepseek-ai/deepseek-v4-pro'))
     and _qamod.lane_model('codex1:gpt-5.6-luna') != _qamod.lane_model('groq:gpt-oss-120b'))
_lp_made = {'acctA:luna': _Lane('acctA:luna'), 'acctB:luna': _Lane('acctB:luna'),
            'acctC:luna': _Lane('acctC:luna', live=False),
            'free:qwen3': _Lane('free:qwen3'), 'free:oss120b': _Lane('free:oss120b')}
_lp_prev = (_qamod.active_judges, _qamod.LEGACY_JUDGES, _prov.make)
try:
    _qamod.active_judges = lambda: ['acctA:luna', 'acctB:luna', 'acctC:luna']
    _qamod.LEGACY_JUDGES = ['free:qwen3', 'free:oss120b']
    _prov.make = lambda s, **k: _lp_made.get(s)
    _lp_pool = [p.id for p in _qamod.live_panel(3)]
    case('a same-model panel is widened until three distinct models answer',
         _lp_pool == ['acctA:luna', 'acctB:luna', 'free:qwen3', 'free:oss120b'])
    case('one model is one judge no matter how many accounts answer',
         [p.id for p in _qamod.live_panel(1)] == ['acctA:luna', 'acctB:luna'])
finally:
    _qamod.active_judges, _qamod.LEGACY_JUDGES, _prov.make = _lp_prev
# Fallback order is a cost order: a metered lane must be the last resort, not the first.
# Stated over the whole metered SET rather than one lane id, because the set grows: the
# invariant is "nothing that bills per token is reached before the free lanes", and a test
# pinned to one endpoint stops enforcing it the moment a second metered lane is added.
_metered = set(_qamod.METERED_LANES)
case('a metered lane is the last resort, never the first fallback',
     set(_qamod.LEGACY_JUDGES[-len(_metered):]) == _metered
     and _qamod.LEGACY_JUDGES[0] not in _metered
     and all(m in _qamod.JUDGES for m in _metered))

print('== a subjective finding needs corroboration when the profile asks for it ==')


_cor_prev = (_qg.defect_corroboration, _qg.independence, _qg.judge_identity, _qg.JUDGES)
try:
    _qg.JUDGES = {'la:m1', 'lb:m2', 'lc:m3'}
    _qg.independence = lambda: 'lane'
    _qg.judge_identity = lambda j: j
    # Default: one judge's defect blocks, which is what the strict reading wants.
    _qg.defect_corroboration = lambda: 1
    case('by default a single defect blocks',
         _qg.panel_problem([_v('la:m1'), _v('lb:m2', d='defect', r='취향')],
                           'EN', 'KO', '') is not None)
    _qg.defect_corroboration = lambda: 2
    case('with corroboration asked for, a lone defect does not block',
         _qg.panel_problem([_v('la:m1'), _v('lb:m2', d='defect', r='취향')],
                           'EN', 'KO', '') is None)
    case('two judges agreeing on a defect still blocks',
         'corroborated' in (_qg.panel_problem(
             [_v('la:m1', d='defect', r='오역'), _v('lb:m2', d='defect', r='오역')],
             'EN', 'KO', '') or ''))
    # A score is a measurement, not a preference: one judge below the floor still blocks.
    case('a single score below the floor blocks even with corroboration asked for',
         'below floor' in (_qg.panel_problem(
             [_v('la:m1'), _v('lb:m2', a=2)], 'EN', 'KO', '') or ''))
    # Corroboration must not manufacture coverage: a dissent is still one examination.
    case('a dissenting judge still counts as having examined the pair',
         _qg.panel_problem([_v('la:m1', d='defect', r='취향')], 'EN', 'KO', '')
         is not None)
    # The producing model's PASS is self-serving and counts for nothing, but its DEFECT is
    # an admission against interest: corroboration does not apply to it, because the reason
    # for corroboration is noisy disagreement BETWEEN independent judges, and a model
    # calling its own output wrong is not that.
    case('a defect from the producing lane still blocks on its own',
         'produced it' in (_qg.panel_problem(
             [_v('la:m1'), _v('lb:m2'), _v('lc:m3', d='defect', r='자기 판정')],
             'EN', 'KO', 'lc:m3') or ''))
    case("the producing lane's pass still counts for nothing",
         _qg.panel_problem([_v('la:m1'), _v('lb:m2')], 'EN', 'KO', 'lb:m2') is not None)
finally:
    (_qg.defect_corroboration, _qg.independence,
     _qg.judge_identity, _qg.JUDGES) = _cor_prev
# The threshold comes from a profile, so a wrong value must be refused rather than guessed.
# Zero would let a unanimous defect ship, which is the opposite of what the knob is for.
def _refuses(fn, needle):
    try:
        fn()
    except BaseException as exc:        # SystemExit is how this layer refuses
        return needle in str(exc)
    return False


_cor_cfg_prev = config.prof
try:
    config.prof = lambda k, *a: 0 if k == 'defect_corroboration' else _cor_cfg_prev(k, *a)
    case('a threshold of zero is refused, not silently accepted',
         _refuses(_qg.defect_corroboration, 'at least 1'))
    config.prof = lambda k, *a: 'two' if k == 'defect_corroboration' else _cor_cfg_prev(k, *a)
    case('a non-integer threshold is refused',
         _refuses(_qg.defect_corroboration, 'must be an integer'))
    config.prof = lambda k, *a: None if k == 'defect_corroboration' else _cor_cfg_prev(k, *a)
    case('an absent declaration keeps the strict default of one',
         _qg.defect_corroboration() == 1)
finally:
    config.prof = _cor_cfg_prev

print('== a repair is remembered until the seal makes it visible again ==')
# The selector compares a verdict against the SEALED value, so a repair cannot be seen
# until the next seal. Without a memory, a second pass over one seal re-translates every
# row the first pass fixed - at full cost, reporting success both times.
from hanpatch import run as _run  # noqa: E402
_rs_dir = tempfile.mkdtemp()
_rs_prev = _run.REPAIRED_PATH
try:
    _run.REPAIRED_PATH = lambda: os.path.join(_rs_dir, 'repaired-since-seal.json')
    case('nothing is remembered before any repair', _run.repaired_since_seal() == set())
    _run.note_repaired({'あ': 'ko1', 'い': 'ko2'})
    case('a repair is remembered', _run.repaired_since_seal() == {'あ', 'い'})
    _run.note_repaired({'う': 'ko3'})
    case('a later family adds to the record rather than replacing it',
         _run.repaired_since_seal() == {'あ', 'い', 'う'})
    _run.note_repaired({})
    case('storing nothing records nothing',
         _run.repaired_since_seal() == {'あ', 'い', 'う'})
    _run.clear_repaired()
    case('the seal clears the record, so the selector reads the new values itself',
         _run.repaired_since_seal() == set())
    _run.clear_repaired()
    case('clearing twice is not an error', _run.repaired_since_seal() == set())
finally:
    _run.REPAIRED_PATH = _rs_prev
    shutil.rmtree(_rs_dir, ignore_errors=True)

print('== the script book stays openable on a full-size corpus ==')
from hanpatch import scriptbook as _sb
case('a family-shaped section id is safe in a file name and a fragment',
     _sb.slug('#100000') == '100000' and _sb.slug('ch1_0') == 'ch1_0')
case('an id with nothing safe in it still yields a usable name',
     _sb.slug('###') == 'sec')
_sb_src = {'fam': [{'key': 'k1', 'en': 'hello'}, {'key': 'k2', 'en': '   '}]}
_sb_secs = _sb.family_sections(_sb_src, {'fam/k1': '안녕'})
case('a title without the reference scene grammar still gets sections',
     list(_sb_secs) == ['fam'] and _sb_secs['fam']['rows'] == [('k1', 'hello', '안녕')])
case('a row with no sealed value is not in the book',
     _sb.family_sections(_sb_src, {}) == {})
case('the book prints the declared title, never another game\'s',
     _sb.book_name() == (config.prof('book_title_ko')
                         or config.cfg().get('title') or '한글화'))

# A reader saw `{1@x}` in the published book: the source's reading annotations were
# printed verbatim, and on a device with no Japanese font the reading degraded to
# boxes. They are declared source-only, so the book must draw them as furigana.
_sb_ruby_prev = config.source_only_re
config.source_only_re = lambda: _sb.re.compile(r'\{[0-9]+[^}\n]*\}')
try:
    case('a reading annotation is drawn as furigana over the characters it counts',
         _sb.ruby('漁{1りょう}の日{1ひ}')
         == '<ruby>漁<rt>りょう</rt></ruby>の<ruby>日<rt>ひ</rt></ruby>')
    case('a multi-character base takes exactly the declared character count',
         _sb.ruby('城下町{3じょうかまち}から')
         == '<ruby>城下町<rt>じょうかまち</rt></ruby>から')
    case('an annotation with no reading is dropped rather than printed',
         _sb.ruby('あ{2}い') == 'あい')
    case('an annotation with no base to attach to is dropped, not misattributed',
         _sb.ruby('{2あ}い') == 'い')
    case('a runtime substitution token is not a reading annotation',
         _sb.ruby('{HERO}と') == '{HERO}と')
    case('markup is still escaped so the book cannot inject html',
         _sb.ruby('<b>&') == '&lt;b&gt;&amp;')
    case('the korean column never grows ruby markup',
         _sb.paras('漁{1りょう}', 'ko') == '<div class="ko"><p>漁{1りょう}</p></div>')
finally:
    config.source_only_re = _sb_ruby_prev

# A donation target belongs to whoever deploys the book. Undeclared means the
# header link and the index callout do not exist at all - a book that asks a
# stranger's readers for money is worse than one with no link.
_dn_prev = os.environ.pop('HANPATCH_DONATE_URL', None)
try:
    case('no donate target means no donate markup',
         _sb.donate_url() == '' and 'btn donate' not in _sb.page('t', '', ''))
    os.environ['HANPATCH_DONATE_URL'] = '/dq7/donate.html'
    _dn_page = _sb.page('t', '', '')
    case('a declared donate target renders one header link',
         _dn_page.count('<a class="btn donate" href="/dq7/donate.html">') == 1)
    case('the donate callout carries the same target',
         '/dq7/donate.html' in _sb.donate_intro())
    os.environ['HANPATCH_DONATE_URL'] = '" onmouseover="x'
    case('a donate target is escaped into the attribute',
         'onmouseover="x' not in _sb.page('t', '', ''))
finally:
    os.environ.pop('HANPATCH_DONATE_URL', None)
    if _dn_prev is not None:
        os.environ['HANPATCH_DONATE_URL'] = _dn_prev


print('== the system prompt follows the declared facts, not a frozen assumption ==')
_sp_prev = config.root()
_sp_root = tempfile.mkdtemp(prefix='hp-sysprompt-')
try:
    os.makedirs(os.path.join(_sp_root, 'profiles'))
    os.makedirs(os.path.join(_sp_root, 'work'))
    json.dump({'fam': []}, open(os.path.join(_sp_root, 'work', 'text_src.json'), 'w'))
    json.dump({'profile': 'profiles/p.json'},
              open(os.path.join(_sp_root, config.PROJECT_FILE), 'w'))

    def _prompt(prof):
        json.dump(prof, open(os.path.join(_sp_root, 'profiles', 'p.json'), 'w'))
        config.set_root(_sp_root)
        return tr.SYSTEM_PROMPT

    _narrow = _prompt({'source_lang': 'ja', 'target_lang': 'ko',
                       'register_default': 'plain', 'font_charset': 'ksx1001'})
    case('a KS-X-1001 title is still told to stay inside that set',
         'KS X 1001' in _narrow)
    _wide = _prompt({'source_lang': 'ja', 'target_lang': 'ko',
                     'register_default': 'plain', 'font_charset': 'hangul-all'})
    case('a full-coverage title is NOT told to avoid its own syllables',
         'KS X 1001' not in _wide)
    case('a japanese source gets an absolute rule about register',
         any(l.strip().startswith('8.') for l in _wide.splitlines()))
    _en = _prompt({'source_lang': 'en', 'target_lang': 'ko'})
    case('an english source gets no register rule, having no register markers',
         not any(l.strip().startswith('8.') for l in _en.splitlines()))
finally:
    config.set_root(_sp_prev)
    shutil.rmtree(_sp_root, ignore_errors=True)


print('== source-only markup: recognised, excluded from comparison, refused in output ==')
_so_prev = config.root()
_so_root = tempfile.mkdtemp(prefix='hp-sourceonly-')
try:
    os.makedirs(os.path.join(_so_root, 'profiles'))
    os.makedirs(os.path.join(_so_root, 'work', 'ko'))
    json.dump({'fam': []}, open(os.path.join(_so_root, 'work', 'text_src.json'), 'w'))
    json.dump({'profile': 'profiles/p.json'},
              open(os.path.join(_so_root, config.PROJECT_FILE), 'w'))
    _so_prof = {'adapter': 'dq7', 'source_lang': 'ja', 'target_lang': 'ko',
                'engine_wraps': False, 'register_default': 'plain',
                'tag_pattern': r'<[^>\n]*>|\{[A-Z0-9_]+\}',
                'source_only_pattern': r'\{[0-9]+[^}\n]*\}',
                'literal_delimiters': ['}'],
                'movable_tags': ['{HERO}'], 'control_tags': ['<NOTICE>']}

    json.dump(_so_prof, open(os.path.join(_so_root, 'profiles', 'p.json'), 'w'))
    config.set_root(_so_root)
    _en = '\u77f3{1\u3044\u3057}\u3092{HERO}\u304c\u62bc\u3059'
    case('the recogniser matches a source-only token, so it is not a stray delimiter',
         tr.dq7_delimiter_problems(_en) == [])
    case('a measured literal delimiter is accepted',
         tr.dq7_delimiter_problems('{HERO}}') == [])

    case('a source-only token is excluded from the tag multiset',
         tr.tags(_en) == ['{HERO}'])
    case('a source-only token is excluded from the tag skeleton',
         tr.tag_skeleton(_en) == ['*'])
    case('the batch normalizer removes a source-only wrapper before validation',
         tr.strip_source_only('\ub3cc{2\uc871\uc7a5}') == '\ub3cc')
    case('source-only wrappers are removed from the model prompt',
         '{1' not in tr.build_prompt([{'en': _en}], {}, 'default', ()))
    case('a declared movable tag still counts',
         tr.tags('{HERO}\uac00') == ['{HERO}'])
    _, _so_probs = tr.check(_en, '\ub3cc{1\ub3cc}\ub97c {HERO}\uac00 \ubc00\ub2e4', {}, 'plain')
    case('a source-only token surviving in the target is rejected',
         any('source-only markup' in p for p in _so_probs))

    _so = config.source_only_re()
    case('the source-only pattern matches source and translated wrapper shapes',
         all(_so.fullmatch(t) for t in ('{1\u3044}', '{2\u307e\u3082\u306e}',
                                        '{7\u304b\u307f}', '{2\uc871\uc7a5}')))

    case('it does not match a declared substitution tag',
         not _so.fullmatch('{HERO}'))
    case('a declared title gets source-only checking',
         config.source_only_re() is not None)
    _p2 = dict(_so_prof); _p2.pop('source_only_pattern')
    json.dump(_p2, open(os.path.join(_so_root, 'profiles', 'p.json'), 'w'))
    config.set_root(_so_root)
    case('an absent declaration means none, not match-everything',
         config.source_only_re() is None)
finally:
    config.set_root(_so_prev)
    shutil.rmtree(_so_root, ignore_errors=True)

print('== DQ7 rendered substitution widths ==')
_dq7_root = '/mnt/ssd256/dq7-kr'
_dq7_record = os.path.join(_dq7_root, 'work', 'ko', 'text_ko.json')
_dq7_font = os.path.join(_dq7_root, 'work', 'ko', 'iwamaru_p15.bcfnt')
if (os.path.exists(os.path.join(_dq7_root, config.PROJECT_FILE))
        and os.path.exists(_dq7_record) and os.path.exists(_dq7_font)):
    _dq7_prev = config.root()
    try:
        config.set_root(_dq7_root)
        _dq7_text = json.load(open(_dq7_record))['#000000']['#000005.txt']
        _dq7_budget = wrap.budget_for('#000000')
        _dq7_rewrapped = wrap.rewrap(_dq7_text, _dq7_budget, soft=True)
        case('fixed party substitutions use their measured Korean widths',
             {tag: wrap.text_width(tag) for tag in ('{AILA}', '{GABO}', '{KEAFA}',
                                                     '{MALIBELL}', '{MELBIN}')}
             == {'{AILA}': 42, '{GABO}': 28, '{KEAFA}': 28,
                 '{MALIBELL}': 42, '{MELBIN}': 28})
        case('the declared player-name default keeps a fitting HERO greeting together',
             wrap.rewrap('{HERO} 안녕', _dq7_budget) == '{HERO} 안녕')
        _dq7_widths, _dq7_default = wrap.SUBST_WIDTHS, wrap.SUBST_WIDTH_DEFAULT
        try:
            wrap.SUBST_WIDTHS, wrap.SUBST_WIDTH_DEFAULT = {}, None
            try:
                wrap.rewrap('{HERO} 안녕', _dq7_budget)
                _dq7_missing_width_refused = False
            except ValueError:
                _dq7_missing_width_refused = True
        finally:
            wrap.SUBST_WIDTHS, wrap.SUBST_WIDTH_DEFAULT = _dq7_widths, _dq7_default
        case('a substitution without title width evidence fails closed',
             _dq7_missing_width_refused)
        # The boundary is the BOX, measured on the device, not the longest source
        # line. 321px came from the Japanese text and let 287px lines spill
        # outside the frame on a real screen; 278px is the measured interior and
        # this record now breaks into three lines that all stay inside it.
        case('the declared dialogue budget is the measured box, not the source width',
             _dq7_budget == 278)
        case('the reported KEAFA record wraps before the visible boundary',
             all(wrap.text_width(line) <= _dq7_budget
                 for line in _dq7_rewrapped.splitlines())
             and _dq7_rewrapped.startswith(
                 '{KEAFA}「우리가 마음대로 여기 출입하고\n있다는 게 성 안의'))
        # Two shipped defects, reproduced against the real box: 58 rows put a
        # runtime name at the end of a line and its particle at the head of the
        # next one, and 116 rows opened a line on punctuation. Both are rows the
        # box cannot hold as written, so the break has to move to the space in
        # front of the name - never between the name and what is welded to it.
        _dq7_welded = wrap.rewrap(
            '「그것은 그것대로 여기서 잠시 기다려봐 {HERO}에게 물어봐.',
            _dq7_budget, soft=True)
        case('a runtime name is never split from the particle welded to it',
             '{HERO}에게' in _dq7_welded.replace('\n', '|')
             and not any(line.startswith('에게')
                         for line in _dq7_welded.splitlines()))
        _dq7_long = ('「이러면 공평하지 않다고 항의하고 싶지만 말이지, '
                     '그러니까 지금은 참기로 했어 ……이렇게')
        _dq7_orphan = wrap.rewrap(_dq7_long, _dq7_budget, soft=True)
        case('no display line opens on punctuation once the wrapper is done',
             wrap.prohibited_line_starts(
                 wrap.rewrap(_dq7_long.replace(' ……', '……'),
                             _dq7_budget, soft=True)) == []
             # ... and where a space still separates it, the gate says so rather
             # than drawing it: `normalise_punctuation` is what removes the space.
             and wrap.prohibited_line_starts(_dq7_orphan) != [])
    finally:
        config.set_root(_dq7_prev)
else:
    skip('DQ7 rendered substitution widths (shipped project or font unavailable)')
print()
print(f'{len(PASS)} passed, {len(FAIL)} failed, {len(SKIP)} skipped')
if SKIP and not HAVE_CORPUS:
    print('  (set HANPATCH_PROJECT to a project with translated data to run '
          'the corpus cases)')
if FAIL:
    for f in FAIL:
        print('  FAILED:', f)
sys.exit(1 if FAIL else 0)
