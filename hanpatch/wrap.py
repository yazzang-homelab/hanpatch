"""Tag-aware line measurement and re-wrapping using the real BCFNT metrics.

The engine renders proportional text; English source lines are hand-wrapped for
English metrics, so Korean output must be re-wrapped against the actual glyph
advances of the patched font.
"""
import json
import os
import re
import sys

from hanpatch.platforms.threeds.bcfnt import Bcfnt

from hanpatch import config

TAG = config.tag_re()
HARD_BREAK = set(config.prof('hard_break'))
PAGE = set(config.prof('page_break'))

# measured from the shipped English text (max authored line width per family)
# Proven text-box capacity: the largest page the shipped English text actually
# renders in each family. A translation may use up to this many lines even if
# its own source page is shorter, but never more.
CAPACITY = config.prof('capacity')

def _budget(profile_budget):
    """Validate the layout budgets, with no generic fallback for anyone.

    A budget is a MEASURED fact: the widest page the title actually renders. The
    reference title's 384 is that measurement FOR THAT TITLE and is declared in
    its own profile, so nothing here supplies it. Granting the same number to
    another title - even another English one - would be a generic default wearing
    a language carve-out: source language cannot prove that a different game
    rendered a 384px page, and the capacity gate would then report a width nobody
    measured.
    """
    budget = dict(profile_budget)
    if 'default' in budget:
        return budget
    raise SystemExit(
        'budget.default is missing: measure the widest page this title renders '
        'and declare it in the profile. There is deliberately no generic '
        'fallback - a width nobody measured makes the capacity gate meaningless.')


# Raw, unvalidated at import: a project that has not measured its widths yet must
# still be able to run `info`, `keys` or `release inspect`. The demand for a
# measured width belongs where a width is actually consumed, which is why callers
# go through `budget_for()` rather than reading this mapping directly.
BUDGET = dict(config.prof('budget'))


def budget_for(kind):
    """Pixel width for a layout group, or fail closed if none was measured."""
    resolved = _budget(BUDGET)
    return resolved.get(kind, resolved['default'])


def declared_substitution_tags():
    """Substitution tags this title declares a rendered width for."""
    return set(SUBST_WIDTHS)


def assert_layout_declared(source_max_width=None):
    """Refuse a title whose layout facts were assumed rather than declared.

    Two defects shipped from the same root cause - a number nobody measured -
    and both are cheap to refuse up front instead of discovering them on a
    device:

      * a substitution tag with no declared width. `substitution_width` fails
        closed where the width is consumed, but that surfaces as a ValueError
        from inside a rewrap in the middle of a gate run. Checking the profile
        first turns it into a refusal that names the tags.
      * a budget equal to the widest SOURCE line. That equality is the
        signature of a budget derived from the text instead of measured from
        the box: DQ7 declared 321px that way and 287px lines still spilled
        outside the frame on a real screen. A title may declare
        `budget_measured` to say where its number came from, which is exactly
        the sentence that was missing.
    """
    missing = sorted(tag for tag in SUBST_TAGS if tag not in SUBST_WIDTHS)
    if missing and SUBST_WIDTH_DEFAULT is None:
        raise SystemExit(
            f'these substitution tags render a runtime value and have no declared '
            f'width: {missing}. Measure what the engine draws in their place and '
            f'declare `substitution_widths`, or declare `substitution_width_default` '
            f'for the whole title. There is deliberately no zero fallback - a tag '
            f'measured as 0px is how overflowing dialogue passed the layout gate.')
    if source_max_width is None:
        return
    provenance = config.prof('budget_measured')
    equal = sorted(kind for kind, width in _budget(BUDGET).items()
                   if width == source_max_width)
    if equal and not provenance:
        raise SystemExit(
            f'budget {equal} equals the widest source line this title renders '
            f'({source_max_width}px), which is what a budget derived from the TEXT '
            f'looks like. A budget is the width of the BOX. Measure it - a '
            f'screenshot and one glyph-advance ratio is enough - and record where '
            f'the number came from in `budget_measured`.')


#: A family's own widest source line is a LOWER BOUND on its box: the container
#: drew that line, so the box is at least that wide. `EVIDENCE_RATIO` is how far a
#: declared budget may sit above that bound before the declaration stops being about
#: this family's box at all. Two is not a tuning knob - it is the point where the
#: profile claims a box more than twice as wide as anything the container has ever
#: drawn, which no authoring style explains.
EVIDENCE_RATIO = 2
#: Below this many measured lines the maximum is noise, not a bound: a table of
#: three short rows says nothing about how wide its box is.
EVIDENCE_LINES = 20


def assert_budget_matches_evidence(evidence):
    """Refuse a family that inherited the width of a box it never renders in.

    `evidence` maps family -> (widest source line in px, number of measured lines).

    Only for a container that lays out its own text. There the stored lines ARE the
    display lines, every one of them was authored to fit this family's box, and the
    widest of them is therefore evidence about THAT box. Where the engine wraps, a
    stored row is not a display line and this comparison would mean nothing.

    The defect this exists for shipped: DQ7's profile gave every `#` family the
    278px it had measured from the dialogue box, including `#845000` and `#846000` -
    the spell and item description panels, whose own 512 and 1112 source lines never
    exceed 104px and 119px. Against 278px the wrapper never found a line to break,
    so 570 descriptions went out as one long line each and ran outside the panel on
    a real console, with every gate reporting the corpus clean. Nothing else could
    have caught it: the text fits the width it was measured against, and the width
    was declared, just for a different box.
    """
    # The accessor returns the declared `engine_wraps`: True means the ENGINE wraps and
    # a stored row is not a display line, so there is nothing here to compare against a
    # box. None means undeclared, which `engine_lays_out` already refuses.
    if title_lays_out_own_text() is not False:
        return
    resolved = _budget(BUDGET)
    contradicted = sorted(
        (family, width, resolved.get(family, resolved['default']))
        for family, (width, lines) in evidence.items()
        if not family_engine_wraps(family)
        and lines >= EVIDENCE_LINES and width > 0
        and width * EVIDENCE_RATIO < resolved.get(family, resolved['default']))
    if not contradicted:
        return
    named = ', '.join(f'{family} (widest source line {width:.0f}px, budget {budget}px)'
                      for family, width, budget in contradicted[:6])
    raise SystemExit(
        f'these containers lay out their own text and have been given a budget more '
        f'than {EVIDENCE_RATIO}x their own widest source line: {named}. That is the '
        f'signature of a family inheriting another box\'s width. Measure each one and '
        f'declare its own `budget`, or declare the shared width deliberately - there '
        f'is no default here, because a translation measured against a box it is not '
        f'drawn in passes the layout gate and overflows on the device.')


# Tags that substitute a runtime value and therefore render glyphs. Every other
# tag is a zero-width control tag: it must not keep a space alive at the start
# of a line, while `<num1> 이상` must.
SUBST_TAGS = set(config.prof('movable_tags'))
# Render widths are title evidence. Fixed substitutions such as a character name
# declare their measured glyph advance here. A title may also declare one
# conservative width for its variable name field; absent data fails closed.
SUBST_WIDTHS = dict(config.prof('substitution_widths') or ())
SUBST_WIDTH_DEFAULT = config.prof('substitution_width_default')
# Which tags actually break a line is a per-title fact, not an assumption:
# `hard_break` lists tags the engine treats as a break, and it may be empty. In
# Crimson Shroud only `\n` breaks a line and `<br>` is a message-advance marker,
# so treating `<br>` as a break hides Korean lines that really run on past the
# right edge of the screen.
# Widths are always measured with font_text, the widest font we ship, so the
# check is conservative for the smaller font_system UI.

_font = None


def _adapter_metrics(blob):
    """Ask the title's adapter for a width source before assuming BCFNT.

    A platform whose font is not a 3DS BCFNT returns its own reader from
    `Adapter.font_metrics`. Without this the layout gate reported "no font to
    measure against" for such a title, which reads as a missing profile entry
    rather than as the core being coupled to one platform's format.

    Errors from the adapter propagate: a reader that rejects the packed font
    is reporting corruption, and hiding that behind the BCFNT fallback would
    misreport it as an unsupported format.
    """
    from hanpatch import adapter as _adapter
    return _adapter.project_adapter().font_metrics(blob)


def font(path=None, ko=None):
    """Measurement font: the built target font when present, else the source.

    Widths must come from the font that actually ships, otherwise a line that
    measures safe here overflows on the device."""
    global _font
    if _font is None:
        cands = []
        if ko:
            cands.append(ko)
        cands += [config.p(x) for x in config.prof('font_out')]
        if path:
            cands.append(path)
        cands += [config.p(x) for x in config.prof('font_src')]
        for c in cands:
            if c and os.path.exists(c):
                with open(c, 'rb') as fh:
                    blob = fh.read()
                metrics = _adapter_metrics(blob)
                _font = Bcfnt(blob) if metrics is None else metrics
                return _font
        raise SystemExit('no font to measure against; set font_src/font_out '
                         'in the title profile')
    return _font


def have_font():
    """True when a measurement font exists, i.e. layout gates can run at all."""
    if _font is not None:
        return True
    cands = [config.p(x) for x in config.prof('font_out')]
    cands += [config.p(x) for x in config.prof('font_src')]
    return any(c and os.path.exists(c) for c in cands)

def reset():
    """Re-read profile-derived layout constants (after config.set_root)."""
    global _font, TAG, HARD_BREAK, PAGE, CAPACITY, BUDGET
    global SUBST_TAGS, SUBST_WIDTHS, SUBST_WIDTH_DEFAULT
    _font = None
    invalidate_capacity()
    TAG = config.tag_re()
    HARD_BREAK = set(config.prof('hard_break'))
    PAGE = set(config.prof('page_break'))
    CAPACITY = config.prof('capacity')
    BUDGET = dict(config.prof('budget'))
    SUBST_TAGS = set(config.prof('movable_tags'))
    SUBST_WIDTHS = dict(config.prof('substitution_widths') or ())
    SUBST_WIDTH_DEFAULT = config.prof('substitution_width_default')


def char_width(ch):
    f = font()
    i = f.char_to_index(ch)
    if i is None:
        return f.def_cw
    return f.width_of(i)[2]


def substitution_width(tag):
    """Return a substitution's title-declared rendered width.

    Fixed tags use their individual measurement. A variable tag may use the
    title's explicit conservative name-field width. Missing data is an error:
    zero width or an invented fallback hides a real overflow.
    """
    width = SUBST_WIDTHS.get(tag, SUBST_WIDTH_DEFAULT)
    if width is None:
        raise ValueError(
            f'no declared render width for substitution tag {tag}; declare '
            f'substitution_widths[{tag!r}] or substitution_width_default')
    if not isinstance(width, int) or isinstance(width, bool) or width < 0:
        raise ValueError(
            f'substitution width for {tag} must be a non-negative integer, got {width!r}')
    return width


def text_width(s):
    width = 0
    for kind, value in tokenize(s):
        if kind == 'g':
            if value in SUBST_TAGS:
                width += substitution_width(value)
        else:
            width += sum(char_width(c) for c in value if c != '\n')
    return width


def tokenize(s):
    out = []
    pos = 0
    for m in TAG.finditer(s):
        if m.start() > pos:
            out.append(('t', s[pos:m.start()]))
        out.append(('g', m.group()))
        pos = m.end()
    if pos < len(s):
        out.append(('t', s[pos:]))
    return out


def atoms(s):
    """`s` as breakable pieces: ('br',) | ('sp',) | ('g', tag) | ('t', word).

    A word is a run with no space in it, and a tag is its own atom because the
    engine can substitute a value there. What must NOT happen is treating the two
    as independent when nothing separates them - see `units`.
    """
    out = []
    for kind, val in tokenize(s):
        if kind == 'g':
            out.append(('g', val))
            continue
        for piece in re.split(r'(\n| )', val):
            if piece == '':
                continue
            out.append(('br',) if piece == '\n'
                       else ('sp',) if piece == ' '
                       else ('t', piece))
    return out


def units(s):
    """Atoms grouped into the smallest pieces a line break may fall between.

    Everything with no whitespace between it is ONE unit, so a substitution token
    and the text welded to it move together. Measured on the shipped DQ7 corpus
    before this existed: 58 rows put a runtime name at the end of a line and its
    particle at the head of the next one - the player reads `아루스` and then a line
    starting `에게` - and 116 rows opened a line on punctuation. Both are the same
    defect: `rewrap` treated `{HERO}` and `에게` as two words because a tag ended one
    token and started the next, and nothing in the gate could see it.
    """
    out = []
    cur = []
    for atom in atoms(s):
        # A break tag ends a line by itself, so it can never be welded to the word
        # in front of it even when no space separates them.
        breaker = atom[0] in ('br', 'sp') or (atom[0] == 'g'
                                             and atom[1] in HARD_BREAK | PAGE)
        if breaker:
            if cur:
                out.append(cur)
                cur = []
            out.append([atom])
            continue
        cur.append(atom)
    if cur:
        out.append(cur)
    return out


# A display line may not OPEN with these. Korean typography forbids a leading
# closing mark, and the reader has no way to tell a line that starts on `에게` or
# `?` from a broken word. This is a property of the TARGET language, so it is not
# a per-title declaration - every title this pipeline builds writes Korean.
NO_LINE_START = tuple('.,!?…‥~〜:;)]}»」』〉》”’·、。！？')


def unit_text(unit):
    return ''.join(val for _kind, val in unit if _kind != 'br')


def unit_width(unit):
    w = 0
    for kind, val in unit:
        w += substitution_width(val) if kind == 'g' and val in SUBST_TAGS \
            else 0 if kind == 'g' else text_width(val)
    return w


def overlong_units(s, budget):
    """Units that cannot fit one line of `budget` pixels even alone.

    Reported rather than split: a unit is one word, or a name welded to its
    particle, and there is no place inside it where a break is right. Splitting it
    anyway is what "단어 중간에서 줄이 넘어간다" means to a reader, and it used to
    happen silently: the old character-by-character fallback emitted the break and
    no problem.
    """
    return [unit_text(u) for u in units(s)
            if u[0][0] not in ('br', 'sp') and unit_width(u) > budget]


def prohibited_line_starts(s):
    """Display lines that open on a character which may not open a line.

    The FIRST line of a page is exempt, and deliberately: `……그런 생각을` opening a
    record is what the script wrote, not what the wrapper did. This looks for the
    break the wrapper chose.

    Only ZERO-WIDTH tags are stripped before looking at the first character. A
    substitution token draws a name, so a line that opens `{HERO}.` opens on the
    name - measured while this landed: dropping every tag first reported 78 such
    rows as broken lines, which would have sent correct text back for rewording.
    """
    bad = []
    for part in (re.split('|'.join(re.escape(t) for t in PAGE), s) if PAGE
                 else [s]):
        for t in HARD_BREAK:
            part = part.replace(t, '\n')
        for line in part.split('\n')[1:]:
            text = TAG.sub(lambda m: m.group() if m.group() in SUBST_TAGS else '',
                           line).lstrip(' \u3000')
            if text.startswith(NO_LINE_START):
                bad.append(text[:12])
    return bad


def soften(s):
    """Turn cosmetic English line breaks into spaces.

    A `\\n` in the middle of a sentence was placed for the source language's word
    lengths, so keeping it would leave orphan fragments. A `\\n` attached to a
    control tag is structural: it is where the script itself starts a new line,
    and losing it merges two sentences into one overlong line.
    """
    s = re.sub(r'(<[^>\n]*>)\n', lambda m: m.group(1) + '\x00', s)
    s = s.replace('\n', ' ')
    return s.replace('\x00', '\n')


def rewrap(s, budget, soft=False):
    """Re-flow `s`, preserving every tag in order; \\n and <br> stay hard breaks.

    Breaks fall BETWEEN units, never inside one, so a name and the particle welded
    to it stay together and no line opens on a closing mark. A unit too wide for
    the box is emitted whole and overflows: `overlong_units` reports it and the
    gate refuses the row. Splitting it instead is how the old loop turned an
    unfittable word into a break in the middle of a word with no problem raised.

    No line ends in a space, INCLUDING the last. A space at the end of a line is
    not layout - nothing renders there - and leaving one on the final line made
    this function's output depend on whether its input ended in a newline:
    `soften` turns the source's terminal `\n` into a space, so the first pass
    baked that space into the value and `normalise_ja_layout` stripped it on the
    next. Measured on DQ7: 3751 of 14004 sampled rows changed under a second
    `translate.check`, which is what the audit gate reports as normalisation
    drift, and every one of them differed by exactly that one space.
    """
    if soft:
        s = soften(s)
    out = []
    cur = 0.0
    started = False   # something is already on this line (text or a tag)

    def newline():
        nonlocal cur, started
        while out and out[-1] == ' ':
            out.pop()
        out.append('\n')
        cur = 0
        started = False

    for unit in units(s):
        kind = unit[0][0]
        if kind == 'br':
            newline()
            continue
        if kind == 'sp':
            if started:
                w = char_width(' ')
                if cur + w <= budget:
                    out.append(' ')
                    cur += w
            continue
        if kind == 'g' and unit[0][1] in HARD_BREAK | PAGE:
            out.append(unit[0][1])
            if unit[0][1] in HARD_BREAK or unit[0][1] in PAGE:
                cur = 0
                started = False
            continue
        w = unit_width(unit)
        if cur > 0 and cur + w > budget:
            newline()
        out.append(unit_text(unit))
        cur += w
        # A control tag renders nothing, so a unit made only of control tags must
        # not make a following space count as content.
        started = started or bool(unit_width(unit)) or any(
            k == 't' for k, _v in unit)
    txt = ''.join(out)
    return re.sub(r' +(\n|$)', r'\1', txt)


def pages(s):
    """Split into pages on <page>; returns list of line counts."""
    parts = re.split(r'<page>', s)
    counts = []
    for p in parts:
        for t in HARD_BREAK:
            p = p.replace(t, '\n')
        lines = [ln for ln in p.split('\n')]
        while lines and not TAG.sub('', lines[-1]).strip():
            lines.pop()
        counts.append(len(lines))
    return counts


def is_freeform(en):
    """True when the source row carries no line break of its own.

    This is a SHAPE fact about the row. It says nothing about who lays the row
    out - see `engine_lays_out`, which is the question every caller actually
    wants answered.
    """
    return '\n' not in en and not any(t in en for t in HARD_BREAK)


def title_lays_out_own_text():
    """Does the CONTAINER own layout for this title, rather than the engine?

    The single reader of the declared `engine_wraps` fact. Two call sites need it -
    whether an unbroken row is measured at all, and how much a measured row may grow
    - and letting each read the profile is exactly how a fact ends up honoured in one
    place and ignored in the other.

    Returns None when the title has not declared it; callers must refuse rather than
    guess.
    """
    return config.prof('engine_wraps')


def row_draws_its_own_lines(en):
    """True when THIS row's stored lines are the display lines the player sees.

    Three facts have to hold, and each is declared or measured elsewhere: the row
    carries a line break of its own, so the container drew more than one line for
    it; the title declares that the container owns layout; and the title declares
    that its family budgets are lower bounds rather than measured boxes. Only then
    are the row's own lines the BEST evidence available about the row's own box -
    see `row_budget` and `row_line_slots`.

    That last condition is what keeps this from breaking a title whose box really
    was measured. DQ7 measured 321px for its dialogue frame and its rows fill it;
    holding those rows to the widest line each one happens to draw would refuse
    7980 correct translations. Classic Dungeon X2 has no measured box at all - its
    budgets are the widest line each family renders - so there the row is all the
    evidence there is.

    A separate predicate from `engine_lays_out` because it answers a different
    question. That one asks whether a row may be measured AT ALL; this one asks
    whether the row measures itself. Undeclared (`engine_wraps` absent) answers
    False here rather than raising: a title that has not declared it is refused by
    `engine_lays_out` on its first unbroken row, and raising here as well would
    turn one clear refusal into two.
    """
    return (not is_freeform(en) and title_lays_out_own_text() is False
            and bool(config.prof('budget_is_lower_bound')))


def engine_lays_out(en):
    """True when this row is the ENGINE's to lay out, so we must not measure it.

    An unbroken row means one of two very different things and only the title
    knows which: either the engine wraps it, or the container simply stores one
    display line per row and the layout is ours to respect. Crimson Shroud is the
    first; Dragon Quest VII stores one line per record line, so treating its rows
    as engine-laid-out would discard the pixel budget and never consult the
    measured line capacity.

    Every place that decides whether a row gets measured MUST route through this
    predicate. Consulting `is_freeform` directly is how the fact ends up honoured
    in one gate and ignored in the next - and the half that works makes the other
    half look done.
    """
    if not is_freeform(en):
        return False
    declared = title_lays_out_own_text()
    if declared is None:
        raise SystemExit(
            'a source row has no line break, so whether the engine wraps it is '
            'what decides if this row is measured at all, and the profile does '
            'not say. Declare "engine_wraps": true if the engine lays these rows '
            'out, or false if the container stores one display line per row and '
            'the budget must be enforced. There is deliberately no default - '
            'guessing true silently disables the layout gate for every unbroken '
            'row.')
    return declared


_CAP = None


def invalidate_capacity():
    """Drop the cached derived table after something rewrites it.

    Exported rather than letting callers assign `wrap._CAP` directly: attribute
    assignment cannot fail, so a rename of the cache would turn every such write
    into a silent no-op and bring the stale-table bug straight back.
    """
    global _CAP
    _CAP = None


def capacity(group, kind):
    """Proven line capacity for a layout group, falling back to the family.

    Like a pixel budget, a line capacity is a MEASURED fact: the most lines the
    source itself ever rendered in that layout group. The old tail of this
    function invented a limit - the family maximum, or a hardcoded 10 - whenever
    nothing had been measured, which is the same defect as the generic 384px
    width: the capacity gate would then pass a translation against a limit the
    title never proved. Measured evidence, in falling order of specificity: the
    group's own derived capacity, its family's derived maximum, then a limit the
    profile explicitly declares. If none exists, fail closed.
    """
    global _CAP
    if _CAP is None:
        path = config.out('capacity.json')
        _CAP = (config.load_object(path, 'the derived capacity table')
                if os.path.exists(path) else {})
        bad = {k: v for k, v in _CAP.items()
               if not isinstance(v, int) or isinstance(v, bool) or v <= 0}
        if bad:
            raise SystemExit(f'the derived capacity table holds values that are not '
                             f'positive line counts: {bad} in {path}')
    if group and group in _CAP:
        return _CAP[group]
    fam = [v for k, v in _CAP.items() if k.split('/')[0] == kind]
    if fam:
        return max(fam)
    if kind in CAPACITY:
        return CAPACITY[kind]
    raise SystemExit(
        f'no measured line capacity for {kind!r}'
        + (f' (group {group!r})' if group else '')
        + ': run `hanpatch gates` so the capacity gate derives it from the '
          'source, or declare it in the profile. There is deliberately no '
          'invented limit - a capacity nobody measured lets overflowing text '
          'through the gate.')


def structural_breaks(en):
    """Control-tag positions the source follows with a line break.

    Where the script wants a new line it writes the break right after a control
    tag, so those positions are layout, not source-language word wrap, and the
    translation has to reproduce them or two sentences end up on one line.
    """
    want = set()
    n = -1
    for kind, val in tokenize(en):
        if kind == 'g':
            if val not in SUBST_TAGS:
                n += 1
            continue
        if val.startswith('\n') and n >= 0:
            want.add(n)
    return want


def transplant_breaks(en, ko):
    """Put the source's structural breaks back into a re-flowed translation.

    Control tags keep their order and count in the translation (the tag-skeleton
    gate enforces that), so the n-th control tag is the same layout position in
    both languages.
    """
    want = structural_breaks(en)
    if not want:
        return ko
    out = []
    n = -1
    for kind, val in tokenize(ko):
        if kind == 'g':
            out.append(val)
            if val not in SUBST_TAGS:
                n += 1
                if n in want:
                    out.append('\n')
            continue
        if out and out[-1] == '\n':
            val = val.lstrip(' \n')
        out.append(val)
    return ''.join(out)


def family_engine_wraps(kind):
    """Does the ENGINE lay out this family, against the title-wide declaration?

    `engine_wraps` is one boolean for a whole title, and it is derived from the
    container the title's text mostly lives in. A title can nonetheless hold a
    SECOND container with the opposite property, and then the title-wide answer is
    wrong for it in the direction that blocks correct translations.

    Measured on Classic Dungeon X2. The title declares `engine_wraps: false`,
    which is right for the script: one stored line is one display line, so a
    translation that re-flows cannot be stored. The executable is not that. Its
    strings are NUL-terminated byte slots overwritten whole, and its own source
    lines are up to 511px wide on a 480px screen - physically impossible as one
    display line, so the engine demonstrably wraps them. Under the title-wide rule
    those rows are unstorable no matter what they say: the Japanese itself rewraps
    from 2 stored lines to 3 display lines, so the check refused every possible
    translation of them, including a faithful one.

    Declared per family, never inferred: the same shape - a long row with one
    newline - occurs in both containers, and exempting the wrong one disables the
    line-count rule where it is the only thing preventing a corrupt record.
    """
    return kind in set(config.prof('engine_wraps_families') or ())


def composed(kind):
    """Whether this container stores FRAGMENTS the engine joins before drawing.

    A fragment is not a display line, so measuring one against a box width answers a
    question nobody asked. DQ7's StreetPass lithograph-name tables are the case that forced
    this: the rows are pieces like `となりの`, `なマクドナルド`, `荒海を`, `空と海と` -
    several end in a grammatical particle - and the engine concatenates two of them into one
    name that is drawn in a wider field. Deriving a budget from the widest FRAGMENT then
    yields 55px, under which no four-syllable Korean word fits at all (four Hangul syllables
    measure 56px against four kanji at 55px in this font), so the check rejected correct
    translations and asked for text that would be wrong.

    This is a per-title container fact and must be declared, never inferred: a table of
    short standalone labels looks identical from here, and exempting one of those would let
    real overflow through. Declared families skip WIDTH enforcement only; tags, glossary,
    register, kana and the soft-break marker are still checked.
    """
    return kind in set(config.prof('composed_families') or ())


def width_advisory(kind):
    """Whether a width overrun in this container is reported but not blocking.

    The budget this module enforces is derived from the widest line the SOURCE renders, which
    is a lower bound on the box: it proves the box is at least that wide and says nothing
    about slack. For the dialogue box that is enough, because 343 message families share one
    UI element and the widest of them pins it at 321px. For a per-slot string table it is
    not: each slot is sized independently, so its own longest Japanese string is all the
    evidence there is, and Hangul runs about 9% wider per character than kana in this font
    (14.0px against 12.8px). Enforcing the bound there does not shorten prose, it truncates
    proper nouns - measured on DQ7, `ベアトリス` had to become `베아트` and `プロビナ神父`
    had to lose the place name entirely to satisfy a 67px and 77px slot.

    The empirical half of the argument matters more than the arithmetic: the previously
    shipped DQ7 build enforced NO width at all (its profile carried an empty capacity), a
    player completed the early game on it, and the defect reported was dialogue running past
    the box - not clipped menu entries or names. So the table slots demonstrably tolerated
    these widths, while the dialogue box demonstrably did not.

    Declared per title, never inferred, and it downgrades WIDTH only: tags, glossary,
    register, kana, the soft-break marker and the line/page structure are still enforced,
    and a violation is still printed so nobody can claim it was measured clean.
    """
    if not config.prof('width_advisory_tables'):
        return False
    return kind.startswith('@')


def row_line_slots(page):
    """Indexes of the lines this source page actually draws text on.

    Blank lines are not filler: where the container stores one display line per
    record line, a leading blank is vertical POSITION. `db__STRTBL.DAT/s756`
    stores eleven empty lines and then `ＳＰが全回復した！`, which is how that
    message reaches the bottom of its box. A translation that puts its text on
    line 1 and the blanks after it renders in the wrong place on the screen even
    though the line count matches.

    A line holding nothing but a tag is content unless that tag is a declared
    zero-width CONTROL token: `%s` on its own line draws a name. Removing every
    tag before looking measured `eboot.elf/off241da8` as 5 lines where the
    container draws 6, so its re-flow had one line too many to place and the row
    came back refused for a tag it had not actually lost. Control tags are the
    ones the title declares in `control_tags`; a printf-style title declares none,
    because every token it has renders a value.
    """
    control = set(config.prof('control_tags') or ())

    def drawn(line):
        return TAG.sub(lambda m: '' if m.group() in control else m.group(),
                       line).strip()

    return [i for i, line in enumerate(page.split('\n')) if drawn(line)]


def row_budget(page):
    """The widest line this source page itself draws, in px.

    A family budget cannot answer this question. A string table sizes every slot
    independently, so the widest line anywhere in the family belongs to some other
    slot's box: `db__STRTBL.DAT` runs to ~800px while `s22` renders in 267px, and a
    459px Korean line in that 267px box passed the family check and ran off both
    edges of a 480px screen. The row's own drawn lines are the only evidence about
    the row's own box - the container drew them, so each is a proven lower bound.
    """
    return max((text_width(line) for line in page.split('\n')), default=0)


def row_layout(en, ko):
    """Re-flow `ko` into the line slots `en` uses, at `en`'s OWN line width.

    Only for a row whose SOURCE carries a line break, and only where the container
    stores one display line per record line. There the source's own lines are two
    measured facts about this row: how wide its box is (`row_budget`) and where in
    the box its text sits (`row_line_slots`).

    This replaces padding with placement. Padding made the stored line COUNT match
    by appending blanks, which a 2-line source satisfies with all its text on one
    line - so 376 rows shipped as one long line, clipped by the box, and the gate
    reported them clean. Returns (new_ko, problems); a row whose Korean cannot be
    broken to fit its own source's lines is REFUSED here rather than shortened by
    guesswork, because only a translator can decide what to drop.
    """
    src_pages = re.split(r'<page>', en)
    ko_pages = re.split(r'<page>', ko)
    if len(ko_pages) != len(src_pages):
        return ko, [f'page count {len(ko_pages)} != source {len(src_pages)}']
    out, probs = [], []
    for i, (src, page) in enumerate(zip(src_pages, ko_pages)):
        slots = row_line_slots(src)
        budget = row_budget(src)
        lines = src.split('\n')
        # Same rule as `row_line_slots`: a line that draws a runtime value is a line
        # of content and must travel into the re-flow, or the value is lost.
        ko_lines = [page.split('\n')[j].strip() for j in row_line_slots(page)] \
            if '\n' in page else [page.strip()]
        body = ' '.join(ko_lines)
        if not slots or budget <= 0 or not body:
            out.append(page)
            continue
        # Line-for-line already, and every line fits: KEEP the translator's own
        # breaks. Re-flowing regardless turned `eboot.elf/off241da8` - a label/value
        # table, one stat per line - into three lines of prose reading
        # `몬스터 레벨 %4d 출구 / 출현율 %4d 건너가기 / 출현율 %4d`. Joining is only
        # right when the line COUNT has to change; where it does not, the existing
        # breaks carry meaning this function cannot see.
        if len(ko_lines) == len(slots) and all(
                text_width(line) <= budget for line in ko_lines):
            placed = [''] * len(lines)
            for slot, text in zip(slots, ko_lines):
                placed[slot] = text
            out.append('\n'.join(placed))
            continue
        for word in overlong_units(body, budget)[:1]:
            probs.append(f'"{word}" is {unit_width(units(word)[0]):.0f}px and this '
                         f'row\'s own source draws {budget:.0f}px lines, so it would '
                         f'have to break inside the word (shorten it)')
        wrapped = [ln for ln in rewrap(body, budget, soft=True).split('\n') if ln]
        if len(wrapped) > len(slots):
            probs.append(f'page {i + 1} needs {len(wrapped)} lines of {budget:.0f}px, '
                         f'which is the widest line this row\'s own source draws, but '
                         f'the source draws only {len(slots)} line(s) of text here '
                         f'(shorten the translation)')
            out.append(page)
            continue
        placed = [''] * len(lines)
        for slot, text in zip(slots, wrapped):
            placed[slot] = text
        out.append('\n'.join(placed))
    new = '<page>'.join(out)
    for head in prohibited_line_starts(new)[:1]:
        probs.append(f'a display line would open on "{head}", which may not start '
                     f'a Korean line (move it up or reword)')
    return new, probs


def fits(en, ko, kind, group=None, preserve_layout=False):
    """Return (rewrapped_ko, problems).

    `preserve_layout` is for a FIXED-SLOT row whose padding is a coordinate system
    (`translate.layout_keys`). Re-flowing it would replace the padding with placement,
    which is right for a row the container re-wraps and wrong for one it draws into
    verbatim - the measured symptom was labels landing on top of their values.
    """
    if preserve_layout:
        return ko, []
    if composed(kind):
        return ko.replace('\n', ' '), []
    if width_advisory(kind):
        return ko.replace('\n', ' '), []
    # A source row that carries its own line break is measured against ITSELF, and
    # before anything else, because the two facts it proves are narrower than any
    # family-wide number: the width of this row's box and where in the box its text
    # sits. This runs ahead of `family_engine_wraps` deliberately. That declaration
    # exists for rows with no break of their own, where there is genuinely nothing
    # to measure; using it to skip a row the container DID draw is what left 34
    # clipped lines in `eboot.elf`. Re-flowing them is safe under either reading of
    # that family - an engine that wraps re-wraps our lines anyway, and one that
    # clips needs exactly this.
    if row_draws_its_own_lines(en):
        return row_layout(en, ko)
    # The engine owns layout for this family, so the stored newlines are content
    # rather than display lines: keep them exactly as authored. Width and line
    # count are not enforceable here - there is no measured box - and the real
    # constraint on these rows, the byte budget, is enforced in `translate.check`.
    if family_engine_wraps(kind):
        return ko, []
    budget = budget_for(kind)
    if engine_lays_out(en):
        return ko.replace('\n', ' '), []
    new = rewrap(transplant_breaks(en, ko), budget, soft=True)
    src = rewrap(en, budget)
    p_new, p_src = pages(new), pages(src)
    probs = []
    # Two reader-visible line defects the wrapper can no longer cause but the
    # WORDING still can: a word wider than the box, and a line the script's own
    # structural break opens on a closing mark. Both are refused rather than
    # rendered, because there is no correct place to put either.
    for word in overlong_units(new, budget)[:1]:
        probs.append(f'"{word}" is {unit_width(units(word)[0]):.0f}px and the box '
                     f'holds {budget}px on one line, so it would have to break '
                     f'inside the word (shorten it)')
    for head in prohibited_line_starts(new)[:1]:
        probs.append(f'a display line would open on "{head}", which may not start '
                     f'a Korean line (move it up or reword)')
    if len(p_new) != len(p_src):
        probs.append(f'page count {len(p_new)} != {len(p_src)}')
    else:
        limit = capacity(group, kind)
        # How much the translation may GROW depends on who owns the layout, and the
        # two answers are far apart. Where the engine wraps, a row may occupy the
        # whole box, so `max(source_lines, box_limit)` is right. Where the CONTAINER
        # owns it - one stored line per display line, `engine_wraps: false` - a line
        # that rewraps to two cannot be stored at all: the record layer refuses a
        # line-count change, so such a translation would be rejected at inject with
        # the gate having reported it clean. Measured on DQ7: a Korean line
        # overflowing a 400px box against a one-line source produced NO problem,
        # because one page with two lines is still under a box limit of four.
        engine_wraps = title_lays_out_own_text()
        for i, (a, b) in enumerate(zip(p_new, p_src)):
            allowed = max(b, limit) if engine_wraps else b
            if a > allowed:
                if engine_wraps:
                    probs.append(f'page {i + 1} needs {a} lines, box holds {limit} '
                                 f'(shorten the translation)')
                else:
                    probs.append(f'page {i + 1} needs {a} lines but the container '
                                 f'stores {b}; this title lays out its own text, so '
                                 f'a line that rewraps cannot be stored '
                                 f'(shorten the translation)')
        if not probs and not engine_wraps:
            # FEWER lines is just as unstorable as more, and it was the failure that
            # actually happened: Korean is denser than Japanese, so a re-flowed
            # translation of a 3-line record lands on 1 or 2 lines. Measured across 7770
            # translated rows, 7724 had fewer newlines than their source and the gate
            # flagged NONE of them, because the check only looked for growth - every one
            # of those rows would have been refused at inject with the gate reporting
            # clean.
            #
            # Padding is not a guess: the source corpus writes short records the same way.
            # Of 66208 records, 22345 already carry one empty display line, 6733 carry
            # two and 372 are entirely empty, and the empty line sits last in 29449 of
            # them. So trailing blanks are the container's own idiom for "this record
            # needs fewer lines than it stores".
            new = _pad_to_source_lines(new, en)
            # Verify, do not assume. Padding is the only writer here, so if the count
            # still differs the record is unstorable and must be REFUSED rather than
            # handed to inject to discover.
            if new.count('\n') != en.count('\n'):
                probs.append(f'stored line count {new.count(chr(10)) + 1} != source '
                             f'{en.count(chr(10)) + 1}; this title lays out its own '
                             f'text, so the record cannot hold it')
    return new, probs


def _pad_to_source_lines(ko, en):
    """Pad each page of `ko` with trailing blanks to the source page's RAW line count.

    Raw, not the `pages()` count: `pages()` deliberately drops trailing blank lines before
    counting, while the injector compares `len(translation.split(chr(10)))` against the
    record's stored line count. Padding to the trimmed number would still be refused at
    inject, which is the failure this exists to prevent.
    """
    out = []
    src_pages = re.split(r'<page>', en)
    ko_pages = re.split(r'<page>', ko)
    if len(ko_pages) != len(src_pages):
        return ko
    for page, src in zip(ko_pages, src_pages):
        want = src.count('\n') + 1
        lines = page.split('\n')
        if len(lines) < want:
            lines += [''] * (want - len(lines))
        out.append('\n'.join(lines))
    return '<page>'.join(out)
