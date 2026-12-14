"""Transitions between Combo Video clips: the timeline's data, its checks, and the ffmpeg graph that draws them.

A clip's ``transition`` is the one INTO it from the clip before (the first clip's is ignored, as the editor shows):

* ``cut`` and ``fade`` (a dip through black) are the editor's own. The dip is drawn without moving or
  overlapping any frame: the last frames of one clip fade out, the first frames of the next fade in. The light
  export draws it in the window; the final render with ffmpeg's ``fade``.
* The rest are ffmpeg ``xfade`` transitions (``BUILTINS``), and ``custom``: an ``xfade`` custom expression
  (``transition_expr``) checked against an allow-list (``check_expr``). They blend the two clips over the cut,
  but still move no frame and change no length: the end of one clip and the start of the next are each held on
  their edge frame for the other half (``tpad`` clone), so the blend covers the last ``h`` frames of one clip and
  the first ``h`` of the next, and the video stays exactly as long as its clips. The music stays in sync.

``transition_frames`` is the whole transition's length (default 24: 12 on each side, the dip's old length), at
most what the shorter neighbour can give (half its frames).

What a custom expression can do: compute each output pixel from the two frames at the cut (``A``, ``B`` at the
same spot, or any spot with ``a0(x,y)`` / ``b0(x,y)``...), the position ``X``, ``Y``, the frame size ``W``, ``H``,
the plane ``PLANE`` (0 green, 1 blue, 2 red: the blend runs in ``gbrp``) and the progress ``P`` (1 at the start,
all of the clip before; 0 at the end, all of the next). So wipes, irises, dissolves, warps, zooms and tints are
in reach. What it cannot do: read files, other clips, text or pictures, audio, or anything outside those two
frames; loop (``while``, ``root``, ``taylor`` are refused); or run longer than ``MAX_FRAMES``.
"""
import json
import re
import subprocess

FPS = 60
DEFAULT_FRAMES = 24
MIN_FRAMES = 2
MAX_FRAMES = 120
EXPR_MAX = 400
EXPR_DEPTH = 24

#: kind -> (label, the xfade transition that draws it, or None for the editor's own)
BUILTINS = {
    'cut': ('Cut', None),
    'fade': ('Fade through black', None),
    'fadewhite': ('Fade through white', 'fadewhite'),
    'crossfade': ('Crossfade', 'fade'),
    'wipeleft': ('Wipe left', 'wipeleft'),
    'wiperight': ('Wipe right', 'wiperight'),
    'wipeup': ('Wipe up', 'wipeup'),
    'wipedown': ('Wipe down', 'wipedown'),
    'slideleft': ('Slide left', 'slideleft'),
    'slideright': ('Slide right', 'slideright'),
    'slideup': ('Slide up', 'slideup'),
    'slidedown': ('Slide down', 'slidedown'),
    'circleopen': ('Circle open', 'circleopen'),
    'circleclose': ('Circle close', 'circleclose'),
    'pixelize': ('Pixelize', 'pixelize'),
}
CUSTOM = 'custom'
KINDS = tuple(BUILTINS) + (CUSTOM,)
LABELS = {**{kind: label for kind, (label, _x) in BUILTINS.items()}, CUSTOM: 'Custom'}

# ffmpeg's expression evaluator (libavutil/eval.c), minus what can loop or keep state, plus xfade's own names.
FUNCTIONS = frozenset((
    'sin', 'cos', 'tan', 'sinh', 'cosh', 'tanh', 'asin', 'acos', 'atan', 'atan2', 'exp', 'log', 'abs', 'sqrt',
    'floor', 'ceil', 'trunc', 'round', 'mod', 'max', 'min', 'eq', 'gte', 'gt', 'lte', 'lt', 'not', 'pow',
    'hypot', 'if', 'ifnot', 'between', 'clip', 'lerp', 'sgn', 'squish', 'gauss', 'isnan', 'isinf', 'bitand',
    'bitor', 'gcd',
    'a0', 'a1', 'a2', 'a3', 'b0', 'b1', 'b2', 'b3'))
VARIABLES = frozenset(('X', 'Y', 'W', 'H', 'P', 'PLANE', 'A', 'B', 'PI', 'E', 'PHI'))
REFUSED = {
    'while': 'loops are not allowed (a loop that never ends would hang the render)',
    'root': 'root() searches in a loop and is not allowed',
    'taylor': 'taylor() loops and is not allowed',
    'st': 'st() keeps state between pixels and is not allowed',
    'ld': 'ld() keeps state between pixels and is not allowed',
    'print': 'print() is not allowed',
    'random': 'random() keeps state and is not allowed',
}
_CHARS = re.compile(r'[A-Za-z0-9_.+\-*/^(),]*')
_TOKEN = re.compile(r'(?:(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<name>[A-Za-z_][A-Za-z0-9_]*)'
                    r'|(?P<op>[-+*/^(),]))')


def check_expr(expr):
    """An xfade custom expression, refused unless it is plain arithmetic on the names above.

    -> the expression without spaces (as ffmpeg reads it). Raises ValueError saying what is wrong. Only these characters pass: letters,
    digits, ``_``, spaces and ``. + - * / ^ ( ) ,``, so nothing can end the quoted option or the filter it sits
    in (no quote, backslash, colon, semicolon or bracket), and only the names above (no file, device, protocol
    or other filter can be named)."""
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError('A custom transition needs transition_expr, an xfade expression such as '
                         "if(gt(X,W*P),B,A).")
    # ffmpeg drops every space before it parses (libavutil/eval.c), so what is checked is what it reads.
    expr = ''.join(expr.split())
    if len(expr) > EXPR_MAX:
        raise ValueError(f'transition_expr is too long ({len(expr)} characters; at most {EXPR_MAX}).')
    if not _CHARS.fullmatch(expr):
        bad = sorted({c for c in expr if not _CHARS.fullmatch(c)})
        raise ValueError('transition_expr may only use letters, digits, spaces and . + - * / ^ ( ) , '
                         f"(found {' '.join(repr(c) for c in bad)}).")
    depth = 0
    pos = 0
    previous = None
    while pos < len(expr):
        match = _TOKEN.match(expr, pos)
        if not match or match.end() == pos:
            raise ValueError(f'transition_expr cannot be read at {expr[pos:pos + 12]!r}.')
        pos = match.end()
        name, op = match.group('name'), match.group('op')
        if name is not None:
            following = expr[pos:pos + 1]
            if name in REFUSED:
                raise ValueError(f'transition_expr: {REFUSED[name]}.')
            if name in FUNCTIONS:
                if following != '(':
                    raise ValueError(f'transition_expr: {name} is a function; call it as {name}(...).')
            elif name in VARIABLES:
                if following == '(':
                    raise ValueError(f'transition_expr: {name} is a value, not a function.')
            else:
                raise ValueError(f'transition_expr: unknown name {name!r}. Values: '
                                 f"{', '.join(sorted(VARIABLES))}; functions: {', '.join(sorted(FUNCTIONS))}.")
        elif op == '(':
            depth += 1
            if depth > EXPR_DEPTH:
                raise ValueError(f'transition_expr nests too deep (more than {EXPR_DEPTH} brackets).')
        elif op == ')':
            depth -= 1
            if depth < 0:
                raise ValueError('transition_expr has a ) without its (.')
        previous = match
    if depth:
        raise ValueError('transition_expr has a ( without its ).')
    if previous is None:
        raise ValueError('transition_expr is empty.')
    return expr


def clip_transition(clip):
    """A clip's transition as the timeline keeps it: (kind, extra fields). Raises ValueError.

    ``transition_frames`` is kept only when given and not for a cut; ``transition_expr`` only for ``custom``. A
    ``custom`` with no expression at all is a cut: requests that are not about transitions (the editor's
    footage check) send only the kind."""
    kind = clip.get('transition', 'cut')
    if kind not in KINDS:
        raise ValueError('invalid transition')
    extra = {}
    if kind == CUSTOM:
        expr = clip.get('transition_expr')
        if expr is None:
            return 'cut', extra
        extra['transition_expr'] = check_expr(expr)
    frames = clip.get('transition_frames')
    if frames is not None and kind != 'cut':
        if type(frames) is not int or not MIN_FRAMES <= frames <= MAX_FRAMES:
            raise ValueError(f'transition_frames must be a whole number from {MIN_FRAMES} to {MAX_FRAMES}')
        extra['transition_frames'] = frames
    return kind, extra


def xfade_of(entry):
    """The xfade transition that draws the transition into ``entry``, or None (a cut or the dip)."""
    kind = entry.get('transition', 'cut')
    if kind == CUSTOM:
        return CUSTOM if entry.get('transition_expr') else None
    return (BUILTINS.get(kind) or (None, None))[1]


def _frames(entry):
    """A clip's length in the video (its speed and its freeze's hold included)."""
    from .timeline import frame_count
    return frame_count(entry)


def _side(entry):
    """Frames on each side of the cut the transition into ``entry`` asks for."""
    return (entry.get('transition_frames') or DEFAULT_FRAMES) // 2


def dip_ramps(entries, i):
    """(fade in, fade out) frames of clip ``i`` for the dip through black: each its own share, as before."""
    entry = entries[i]
    cap = (_frames(entry) - 1) // 2
    nxt = entries[i + 1] if i + 1 < len(entries) else None
    fade_in = min(_side(entry), cap) if i and entry.get('transition') == 'fade' else 0
    fade_out = min(_side(nxt), cap) if nxt is not None and nxt.get('transition') == 'fade' else 0
    return max(0, fade_in), max(0, fade_out)


def blend_frames(entries, i):
    """Frames on each side of the cut into clip ``i`` an xfade transition blends (0: none, or no room)."""
    if not i or xfade_of(entries[i]) is None:
        return 0
    return max(0, min(_side(entries[i]), (_frames(entries[i - 1]) - 1) // 2, (_frames(entries[i]) - 1) // 2))


def cuts(entries):
    """Where each transition sits in the finished video: [{clip, at, kind, label, before, after}], ``at`` the
    first frame of the clip after the cut, ``before``/``after`` the frames it covers on each side."""
    out, at = [], 0
    for i, entry in enumerate(entries):
        if i:
            kind = entry.get('transition', 'cut')
            if kind == 'fade':
                after, _ = dip_ramps(entries, i)
                before = dip_ramps(entries, i - 1)[1]
            else:
                before = after = blend_frames(entries, i)
            if kind != 'cut' and (before or after):
                out.append({'clip': i + 1, 'at': at, 'kind': kind, 'label': LABELS.get(kind, kind),
                            'before': before, 'after': after})
        at += _frames(entry)
    return out


def _xfade(entry, frames):
    name = xfade_of(entry)
    duration = f'duration={frames / FPS:.6f}'
    if name == CUSTOM:
        # check_expr leaves no quote, backslash, colon or graph character, so the quotes hold it whole.
        return f"xfade=transition=custom:expr='{check_expr(entry['transition_expr'])}':{duration}"
    return f'xfade=transition={name}:{duration}'


def video_graph(inputs, entries, prepare, *, dips=True, out='vout'):
    """The filters that join the clips into ``[out]``: ``inputs[i]`` is clip i's stream label and ``prepare(i)``
    the filters it runs through first (a pad, a trim). ``dips`` draws the dips through black (the light export
    has them drawn already). With no xfade transition this is the graph the final render always had."""
    n = len(entries)
    blend = [blend_frames(entries, i) for i in range(n)] + [0]
    filters = []
    for i, entry in enumerate(entries):
        video = f'[{inputs[i]}]{prepare(i)}'
        if dips:
            fade_in, fade_out = dip_ramps(entries, i)
            if fade_in:
                video += f',fade=t=in:start_frame=0:nb_frames={fade_in}'
            if fade_out:
                video += f',fade=t=out:start_frame={_frames(entry) - fade_out - 1}:nb_frames={fade_out}'
        held_in, held_out = blend[i], blend[i + 1]
        if held_in or held_out:
            # One clock and a plane layout where every plane has the frame's own size, then the edge frames held.
            video += f',settb=1/{FPS},setpts=N,format=gbrp'
            video += f',tpad=start={held_in}:stop={held_out}:start_mode=clone:stop_mode=clone'
        filters.append(f'{video}[v{i}]')
    segments, i = [], 0
    while i < n:
        if not blend[i + 1]:
            segments.append(f'[v{i}]')
            i += 1
            continue
        current, length = f'v{i}', _frames(entries[i]) + blend[i + 1]
        j = i + 1
        while True:
            held = blend[j]
            filters.append(f'[{current}][v{j}]{_xfade(entries[j], 2 * held)}:'
                           f'offset={(length - 2 * held) / FPS:.6f}[x{j}]')
            length += held + _frames(entries[j]) + blend[j + 1] - 2 * held
            current = f'x{j}'
            if not blend[j + 1]:
                break
            j += 1
        filters.append(f'[{current}]format=yuv420p,setsar=1[g{i}]')
        segments.append(f'[g{i}]')
        i = j + 1
    filters.append(f"{''.join(segments)}concat=n={len(segments)}:v=1:a=0,settb=1/{FPS},setpts=N[{out}]")
    return filters


def mux_graph(clips_json, total_frames):
    """The light export's transitions: the window draws the clips (and the dips) one after another, and the mux
    blends what it cannot draw. ``clips_json`` is the editor's ``[{frames, transition, transition_frames?,
    transition_expr?}]``. -> the filters ending in ``[vout]``, or None when there is nothing to blend (the video
    is then copied as before). Raises ValueError."""
    if clips_json in (None, ''):
        return None
    try:
        clips = json.loads(clips_json)
    except ValueError:
        raise ValueError('clips must be JSON') from None
    if not isinstance(clips, list) or not 0 < len(clips) <= 1000:
        raise ValueError('clips must be a list of the clips in the video')
    entries, start = [], 0
    for clip in clips:
        if not isinstance(clip, dict):
            raise ValueError('invalid clip')
        frames = clip.get('frames')
        if type(frames) is not int or not 0 < frames <= 2**31 - 1:
            raise ValueError('each clip needs its frame count')
        kind, extra = clip_transition(clip)
        entries.append({'start_frame': start, 'end_frame': start + frames - 1, 'transition': kind, **extra})
        start += frames
    if start != total_frames:
        raise ValueError(f'the clips add up to {start} frames, not {total_frames}')
    if not any(blend_frames(entries, i) for i in range(len(entries))):
        return None
    split = f"[0:v]split={len(entries)}{''.join(f'[s{i}]' for i in range(len(entries)))}"
    trims = lambda i: (f"trim=start_frame={entries[i]['start_frame']}:end_frame={entries[i]['end_frame'] + 1},"
                       'setpts=PTS-STARTPTS')
    return ';'.join([split, *video_graph([f's{i}' for i in range(len(entries))], entries, trims, dips=False)])


def ffmpeg_check(expr, ffmpeg, *, timeout=20):
    """Run a custom expression once on two tiny generated frames, so a mistake ffmpeg alone can see (a wrong
    number of arguments) is said now, not at the end of a render. Raises ValueError with ffmpeg's words."""
    expr = check_expr(expr)
    graph = ('color=c=red:s=64x36:r=60:d=0.2,format=gbrp[a];color=c=blue:s=64x36:r=60:d=0.2,format=gbrp[b];'
             f"[a][b]xfade=transition=custom:expr='{expr}':duration=0.1:offset=0.05,format=yuv420p")
    from core.config import get_subprocess_args
    proc = subprocess.run([ffmpeg, '-nostdin', '-v', 'error', '-filter_complex', graph, '-f', 'null', '-'],
                          capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL, **get_subprocess_args())
    if proc.returncode != 0:
        said = (proc.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
        said = [line for line in said if line.strip()][-3:]
        raise ValueError('ffmpeg could not use transition_expr: ' + (' / '.join(said) or 'it failed')[:400])
    return expr
