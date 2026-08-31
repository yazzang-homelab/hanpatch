"""Whole-member replacements must reach the disc, or the build must refuse.

This file exists because the same failure landed twice in one project, and both
times the artefact was fine while the pipeline that was supposed to produce it
was not. Korean artwork for the prologue, the UI sheet and the magic-circle
screen, and a Korean system-menu title, were finished and verified inside an ISO
some script assembled by hand. Every gate passed. The ledger recorded the track
as complete. A later build from the adapter then emitted the ORIGINAL Japanese
members and reported success, because passing an untouched member through is
what the injector normally does and nothing distinguishes that from "nobody
asked for a replacement here".

So the two rules under test are about detectability, not about images:

* a surface the profile DECLARES and cannot open is a hard error - never a skip,
* an undeclared surface is skipped in silence, because a title with no such
  artwork is not a broken build.

Run: python3 tests/test_cdx2_surfaces.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from hanpatch import config                              # noqa: E402
from hanpatch.adapters import cdx2                       # noqa: E402
from hanpatch.platforms.psp import ldtimg                # noqa: E402

PASS, FAIL = [], []


def case(name, ok):
    (PASS if ok else FAIL).append(name)
    print('  %s %s' % ('ok  ' if ok else 'FAIL', name))


class FakeFs:
    """What `_graphic_surfaces` asks a PSPFS for.

    It reads the ORIGINAL member as well as listing names, because a replacement
    is only usable if it keeps that member's gzip blocks where they were - a
    container on this disc is addressed from outside itself, so a shifted block
    crashes the game even when every decoded byte is right.
    """

    def __init__(self, names, members=None):
        self._names = tuple(names)
        self._members = dict(members or {})

    def names(self):
        return self._names

    def read(self, member):
        return self._members.get(member, b'')


class Profile:
    """Swap the profile for the duration of one case."""

    def __init__(self, mapping):
        self.mapping = mapping

    def __enter__(self):
        self.saved = getattr(config, 'prof')
        config.prof = lambda key: self.mapping.get(key)
        return self

    def __exit__(self, *exc):
        config.prof = self.saved
        return False


ALL_MEMBERS = ('OPENING.LDT', 'SYSGRA.ARC', 'MGSQANM.LDT', 'SCRIPT.SDT')


def test_undeclared_surfaces_are_skipped():
    with Profile({cdx2.BUILD_INPUTS: {}}):
        got = cdx2.ClassicDungeonX2._graphic_surfaces(FakeFs(ALL_MEMBERS))
    case('선언하지 않은 표면은 조용히 건너뛴다', got == {})


def test_declared_but_missing_file_is_refused():
    with Profile({cdx2.BUILD_INPUTS: {'SYSGRA_ko.ARC': 'work/nope.ARC'}}):
        try:
            cdx2.ClassicDungeonX2._graphic_surfaces(FakeFs(ALL_MEMBERS))
        except SystemExit as exc:
            msg = str(exc)
            case('선언했는데 파일이 없으면 빌드를 거부한다',
                 'SYSGRA_ko.ARC' in msg)
            case('거부문이 왜 위험한지 말한다 — 원본 일본어가 나간다',
                 'Japanese' in msg and 'success' in msg)
            return
        case('선언했는데 파일이 없으면 빌드를 거부한다', False)
        case('거부문이 왜 위험한지 말한다 — 원본 일본어가 나간다', False)


def test_declared_file_is_read_and_keyed_by_member(tmp='/tmp/_cdx2_surface.bin'):
    payload = b'KOREAN-SURFACE'
    with open(tmp, 'wb') as fh:
        fh.write(payload)
    try:
        with Profile({cdx2.BUILD_INPUTS: {'SYSGRA_ko.ARC': tmp}}):
            got = cdx2.ClassicDungeonX2._graphic_surfaces(FakeFs(ALL_MEMBERS))
        case('선언한 표면은 아카이브 멤버 이름으로 실린다',
             got == {'SYSGRA.ARC': payload})
    finally:
        os.unlink(tmp)


def test_member_absent_from_the_disc_is_refused(tmp='/tmp/_cdx2_surface2.bin'):
    # A replacement for a member this disc does not carry cannot land, and a
    # silent skip would look exactly like a build nobody asked to change.
    with open(tmp, 'wb') as fh:
        fh.write(b'x')
    try:
        with Profile({cdx2.BUILD_INPUTS: {'SYSGRA_ko.ARC': tmp}}):
            try:
                cdx2.ClassicDungeonX2._graphic_surfaces(FakeFs(('SCRIPT.SDT',)))
            except SystemExit as exc:
                case('디스크에 없는 멤버를 겨냥하면 거부한다',
                     'no member SYSGRA.ARC' in str(exc))
                return
            case('디스크에 없는 멤버를 겨냥하면 거부한다', False)
    finally:
        os.unlink(tmp)


def test_every_surface_maps_to_a_distinct_member():
    names = list(cdx2.GRAPHIC_SURFACES.values())
    case('표면 하나가 두 멤버를 가리키지 않는다',
         len(set(names)) == len(names) == len(cdx2.GRAPHIC_SURFACES))


def test_title_is_written_only_when_declared():
    with Profile({cdx2.SFO_TITLE_PROF: None}):
        case('한글 제목을 선언하지 않으면 PARAM.SFO 를 건드리지 않는다',
             cdx2.ClassicDungeonX2._rewrite_sfo('/nonexistent.iso') is None)



def test_sysgra2_is_a_declared_surface():
    """The save-data thumbnails must travel with the other graphic surfaces.

    Their blocks are 8bpp LINEAR, not swizzled. Reading them as 4bpp+swizzle
    produced noise, and noise looks exactly like an asset with no text in it -
    which is how they sat in the ledger as `geometry unknown` while carrying the
    Japanese title logo.
    """
    case('SYSGRA2.ARC 가 그래픽 표면으로 선언돼 있다',
         cdx2.GRAPHIC_SURFACES.get('SYSGRA2.ARC') == 'SYSGRA2_ko.ARC')


def test_every_surface_names_a_distinct_input():
    names = list(cdx2.GRAPHIC_SURFACES.values())
    case('표면마다 서로 다른 입력 파일을 가리킨다', len(set(names)) == len(names))


def test_a_surface_that_moved_its_blocks_is_refused():
    """A container addressed from outside must keep every block where it was.

    Measured 2026-08-31: an unmodified `ldtimg.rebuild` of ANIME002.LDT - same
    decoded payload in all 117 blocks, consistent header - crashed the game
    before the title screen, reproduced twice. Splicing at the original stream
    length passed.

    The check belongs at the build, not in the tool that draws the artwork:
    MGSQANM_ko.LDT was built with `rebuild`, moved three blocks, and SHIPPED.
    The runtime gate passed it only because its route never opens that screen,
    and a gate that cannot reach a screen cannot vouch for it.
    """
    import zlib

    def container(payloads):
        out = bytearray(b'\x00' * 16)
        for p in payloads:
            obj = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
            out += obj.compress(p) + obj.flush()
        return bytes(out)

    a = container([b'\x11' * 4096, bytes(range(256)) * 16, b'\x33' * 4096])
    same = container([b'\x11' * 4096, bytes(range(256)) * 16, b'\x33' * 4096])
    case('같은 배치는 이동 0', cdx2._blocks_moved(a, same) == [])

    moved = ldtimg.rebuild(a, 0, b'\x44' * 8192)
    case('블록이 밀린 교체본은 이동을 보고한다', cdx2._blocks_moved(a, moved) != [])

    spliced = ldtimg.splice(a, {1: b'\x44' * 4096})
    case('같은 길이 스플라이스는 이동 0', cdx2._blocks_moved(a, spliced) == [])


def test_a_container_without_gzip_blocks_is_not_guessed_at():
    """An IMY archive is not this shape; reporting it as moved would be a lie."""
    case('gzip 블록이 없으면 이동 없음으로 본다',
         cdx2._blocks_moved(b'\x00' * 64, b'\x00' * 64) == [])


def main():
    print('그래픽 표면')
    test_undeclared_surfaces_are_skipped()
    test_declared_but_missing_file_is_refused()
    test_declared_file_is_read_and_keyed_by_member()
    test_member_absent_from_the_disc_is_refused()
    test_every_surface_maps_to_a_distinct_member()
    test_sysgra2_is_a_declared_surface()
    test_every_surface_names_a_distinct_input()
    test_a_surface_that_moved_its_blocks_is_refused()
    test_a_container_without_gzip_blocks_is_not_guessed_at()
    print('시스템 메뉴 제목')
    test_title_is_written_only_when_declared()
    print('\n%d passed, %d failed' % (len(PASS), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
