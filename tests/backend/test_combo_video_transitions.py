"""Combo Video transitions (tracker/video/combo_video/transitions.py): the timeline data, the custom expression's
allow-list, the ffmpeg graph both exports draw them with, and (slow) that graph run by a real ffmpeg."""
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tracker.video.combo_video import assemble, transitions
from tracker.video.combo_video.timeline import normalize_clips


def inline_graph(cmd):
    """The command with its filter graph file read back inline as -filter_complex (the file goes after the run)."""
    for flag in ("-/filter_complex", "-filter_complex_script"):
        if flag in cmd:
            i = cmd.index(flag)
            return [*cmd[:i], "-filter_complex", Path(cmd[i + 1]).read_text(encoding="utf-8"), *cmd[i + 2:]]
    return cmd


def clip(start, end, transition='cut', **extra):
    return {'start_frame': start, 'end_frame': end, 'transition': transition, **extra}


@pytest.mark.parametrize('expr', [
    'if(gt(X,W*P),B,A)',
    'A*P+B*(1-P)',
    'if(lt(hypot(X-W/2,Y-H/2),(1-P)*hypot(W,H)/2),B,A)',
    'if(eq(PLANE,2),lerp(B,255,P*(1-P)*4),lerp(B,A,P))',
    'a0(X*P+W*(1-P)/2,Y)*P + b1(X, Y) * (1 - P)',
    'clip(A+B*sin(PI*P)/2,0,255)',
    '  if(gt(mod(X+Y,64)/64,P),B,A)  ',
    '1.5e2*P+.5',
])
def test_good_custom_expressions_pass(expr):
    assert transitions.check_expr(expr) == ''.join(expr.split())


@pytest.mark.parametrize('expr, words', [
    ("movie='x.mp4'", 'only use letters'),                       # another source: a file
    ('amovie(x)', 'unknown name'),
    ('A,B];[0:v]movie=c:/x', 'only use letters'),                 # ending the filter or the graph
    ("if(1,A,B)':enable='1", 'only use letters'),                 # ending the quoted option
    ('A\\,B', 'only use letters'),
    ('A;B', 'only use letters'),
    ('A:B', 'only use letters'),
    ('"A"', 'only use letters'),
    ('while(1,A)', 'loops are not allowed'),
    ('root(X,1)', 'root()'),
    ('taylor(A,1)', 'taylor()'),
    ('st(0,A)+ld(0)', 'st()'),
    ('print(A)', 'print()'),
    ('random(0)', 'random()'),
    ('file(A)', 'unknown name'),
    ('PI(2)', 'not a function'),
    ('sin+A', 'is a function'),
    ('(' * 25 + 'A' + ')' * 25, 'nests too deep'),
    ('if(A,B', 'without its )'),
    ('A)', 'without its ('),
    ('A' * 401, 'too long'),
    ('', 'needs transition_expr'),
    ('   ', 'needs transition_expr'),
    (None, 'needs transition_expr'),
    (42, 'needs transition_expr'),
    ('https://x/A', 'only use letters'),
    ('A\nB', 'unknown name'),                                    # ffmpeg drops spaces: it would read AB
    ('w hile(1,A)', 'loops are not allowed'),                    # a space cannot hide a name
])
def test_bad_custom_expressions_are_refused(expr, words):
    with pytest.raises(ValueError, match=words.replace('(', r'\(').replace(')', r'\)')):
        transitions.check_expr(expr)


def test_spaces_are_dropped_as_ffmpeg_drops_them():
    # An AI may wrap a long expression; ffmpeg removes every space before it parses, so the check does too.
    assert transitions.check_expr('if(gt(X,W*P),\n B, A)') == 'if(gt(X,W*P),B,A)'


def test_clip_transition_kinds_lengths_and_custom():
    assert transitions.clip_transition({}) == ('cut', {})
    assert transitions.clip_transition({'transition': 'fade'}) == ('fade', {})
    assert transitions.clip_transition({'transition': 'wipeleft', 'transition_frames': 30}) == (
        'wipeleft', {'transition_frames': 30})
    assert transitions.clip_transition({'transition': 'cut', 'transition_frames': 30}) == ('cut', {})
    kind, extra = transitions.clip_transition({'transition': 'custom', 'transition_expr': 'A', 'transition_frames': 2})
    assert (kind, extra) == ('custom', {'transition_expr': 'A', 'transition_frames': 2})
    # the editor's footage check sends only the kind: no expression is a cut, never an error
    assert transitions.clip_transition({'transition': 'custom'}) == ('cut', {})
    for bad in ({'transition': 'spin'}, {'transition': 'fade', 'transition_frames': 1},
                {'transition': 'fade', 'transition_frames': 121}, {'transition': 'fade', 'transition_frames': 2.5},
                {'transition': 'custom', 'transition_expr': 'while(1,A)'}):
        with pytest.raises(ValueError):
            transitions.clip_transition(bad)


def test_the_timeline_keeps_the_new_fields_and_only_them():
    rows = normalize_clips([
        {'id': 'a', 'game_id': 1, 'start_frame': 0, 'end_frame': 99},
        {'id': 'b', 'game_id': 1, 'start_frame': 0, 'end_frame': 99, 'transition': 'fade'},
        {'id': 'c', 'game_id': 1, 'start_frame': 0, 'end_frame': 99, 'transition': 'custom',
         'transition_expr': 'if(gt(X,W*P),B,A)', 'transition_frames': 40},
        {'id': 'd', 'game_id': 1, 'start_frame': 0, 'end_frame': 99, 'transition': 'crossfade',
         'transition_expr': 'ignored for a built-in'},
    ], lambda game, end: 900)
    assert 'transition_frames' not in rows[1] and 'transition_expr' not in rows[1]
    assert rows[2]['transition_expr'] == 'if(gt(X,W*P),B,A)' and rows[2]['transition_frames'] == 40
    assert rows[3]['transition'] == 'crossfade' and 'transition_expr' not in rows[3]


def test_without_blends_the_graph_is_the_one_the_final_render_always_had(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, timeout=None):
        calls.append(inline_graph(cmd))
        Path(cmd[-1]).write_bytes(b'mp4')
        return type('R', (), {'returncode': 0, 'stderr': b''})()
    monkeypatch.setattr(assemble, '_run_ffmpeg', fake_run)
    monkeypatch.setattr(assemble, '_ffmpeg', lambda: 'ffmpeg')
    monkeypatch.setitem(assemble._GRAPH_OPTION, 'ffmpeg', '-/filter_complex')
    entries = [clip(10, 309), clip(0, 239, 'fade'), clip(0, 99)]
    assemble._assemble(entries, [tmp_path / f'{i}.mp4' for i in range(3)], None, tmp_path / 'out.mp4', {})
    fc = calls[0][calls[0].index('-filter_complex') + 1]
    pad = 'pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1'
    assert fc == (f'[0:v]{pad},fade=t=out:start_frame=287:nb_frames=12[v0];'
                  f'[1:v]{pad},fade=t=in:start_frame=0:nb_frames=12[v1];'
                  f'[2:v]{pad}[v2];[v0][v1][v2]concat=n=3:v=1:a=0,settb=1/60,setpts=N[vout]')


def test_blends_hold_the_edge_frames_and_keep_the_cut_where_it_was():
    entries = [clip(0, 99), clip(0, 79, 'wipeleft'), clip(0, 89, 'custom', transition_expr='if(gt(X,W*P),B,A)',
                                                          transition_frames=30), clip(0, 9, 'crossfade')]
    graph = ';'.join(transitions.video_graph([f'{i}:v' for i in range(4)], entries, lambda i: 'null'))
    assert 'tpad=start=0:stop=12:' in graph and 'tpad=start=12:stop=15:' in graph
    # the second blend covers the last 15 frames of clip 2 and the first 15 of clip 3, from frame 165
    assert "xfade=transition=wipeleft:duration=0.400000:offset=1.466667" in graph
    assert "xfade=transition=custom:expr='if(gt(X,W*P),B,A)':duration=0.500000:offset=2.750000" in graph
    # a clip of 10 frames can give 4 on its side of a cut
    assert 'xfade=transition=fade:duration=0.133333' in graph
    assert transitions.cuts(entries) == [
        {'clip': 2, 'at': 100, 'kind': 'wipeleft', 'label': 'Wipe left', 'before': 12, 'after': 12},
        {'clip': 3, 'at': 180, 'kind': 'custom', 'label': 'Custom', 'before': 15, 'after': 15},
        {'clip': 4, 'at': 270, 'kind': 'crossfade', 'label': 'Crossfade', 'before': 4, 'after': 4}]


def test_the_light_mux_blends_only_what_the_window_did_not_draw():
    clips = [{'frames': 100, 'transition': 'cut'}, {'frames': 80, 'transition': 'fade'}]
    assert transitions.mux_graph(json.dumps(clips), 180) is None
    assert transitions.mux_graph(None, 180) is None
    clips.append({'frames': 90, 'transition': 'slideup', 'transition_frames': 20})
    graph = transitions.mux_graph(json.dumps(clips), 270)
    assert graph.startswith('[0:v]split=3[s0][s1][s2];[s0]trim=start_frame=0:end_frame=100,')
    assert 'fade=t=' not in graph and 'xfade=transition=slideup' in graph and graph.endswith('[vout]')
    for bad, total in ((clips, 271), ('not json', 270), ([{'frames': 0}], 0), ({'frames': 1}, 1),
                       ([{'frames': 5, 'transition': 'custom', 'transition_expr': "movie='a'"}], 5)):
        with pytest.raises(ValueError):
            transitions.mux_graph(bad if isinstance(bad, str) else json.dumps(bad), total)


def test_the_light_export_route_blends_with_its_clips(tmp_path, monkeypatch):
    from flask import Flask
    import tracker.routes.combo_video as routes
    monkeypatch.setattr(routes, 'get_ffmpeg', lambda: 'ffmpeg')
    monkeypatch.setattr(routes.recording, 'recording_dir', lambda: tmp_path)
    calls = []

    def run(args, timeout):
        calls.append(inline_graph(args))
        Path(args[-1]).write_bytes(b'mp4')
        return type('R', (), {'returncode': 0})()
    monkeypatch.setattr(routes.assemble, '_run_ffmpeg', run)
    monkeypatch.setitem(routes.assemble._GRAPH_OPTION, 'ffmpeg', '-/filter_complex')
    app = Flask(__name__)
    app.register_blueprint(routes.combo_video_bp)
    clips = [{'frames': 60, 'transition': 'cut'}, {'frames': 60, 'transition': 'pixelize'}]
    form = {'frames': '120', 'codec': 'avc', 'name': 'x', 'clips': json.dumps(clips),
            'video': (io.BytesIO(b'webcodecs'), 'video.mp4')}
    assert app.test_client().post('/api/nucleome/combo-video/export/mux', data=form).status_code == 200
    args = calls[0]
    assert 'xfade=transition=pixelize' in args[args.index('-filter_complex') + 1]
    assert args[args.index('-map') + 1] == '[vout]' and args[args.index('-c:v') + 1] == 'libx264'
    form.update(clips=json.dumps(clips[:1]), video=(io.BytesIO(b'webcodecs'), 'video.mp4'))
    assert app.test_client().post('/api/nucleome/combo-video/export/mux', data=form).status_code == 400


FFMPEG = shutil.which('ffmpeg')


@pytest.mark.slow
@pytest.mark.skipif(not FFMPEG, reason='needs ffmpeg on PATH')
def test_a_real_ffmpeg_blends_every_kind_and_keeps_every_frame(tmp_path):
    """Three solid clips joined by a wipe and a custom wipe: the video is exactly as long as the clips, the cut
    sits where it was, and P runs from 1 (the clip before) to 0 (the next)."""
    lengths = (100, 80, 90)
    for name, colour, n in zip('abc', ('red', 'green', 'blue'), lengths):
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', f'color=c={colour}:s=320x240:r=60',
                        '-frames:v', str(n), '-pix_fmt', 'yuv420p', str(tmp_path / f'{name}.mp4')], check=True)
    entries = [clip(0, 99), clip(0, 79, 'wipeleft'),
               clip(0, 89, 'custom', transition_expr='if(gt(X,W*P),B,A)', transition_frames=30)]
    graph = transitions.video_graph([f'{i}:v' for i in range(3)], entries, lambda i: 'setsar=1')
    out = tmp_path / 'out.mp4'
    cmd = [FFMPEG, '-v', 'error']
    for name in 'abc':
        cmd += ['-i', str(tmp_path / f'{name}.mp4')]
    subprocess.run(cmd + ['-filter_complex', ';'.join(graph), '-map', '[vout]', '-pix_fmt', 'yuv420p', str(out)],
                   check=True, timeout=120)
    from PIL import Image
    frames = subprocess.run([FFMPEG, '-v', 'error', '-i', str(out), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                            capture_output=True, check=True).stdout
    size = 320 * 240 * 3
    assert len(frames) == size * sum(lengths)

    def rgb(n, x):
        image = Image.frombytes('RGB', (320, 240), frames[n * size:(n + 1) * size])
        return image.getpixel((x, 120))
    red, green, blue = (lambda c: c[0] > 200), (lambda c: c[1] > 100 and c[0] < 60), (lambda c: c[2] > 200)
    assert red(rgb(87, 160)) and green(rgb(112, 160))           # the wipe starts and ends on its frames
    assert red(rgb(100, 20)) and green(rgb(100, 300))           # mid-wipe: half and half
    assert green(rgb(164, 300)) and blue(rgb(176, 300)) and green(rgb(176, 20))   # custom: B from the right
    assert blue(rgb(195, 20))


@pytest.mark.slow
@pytest.mark.skipif(not FFMPEG, reason='needs ffmpeg on PATH')
def test_ffmpeg_checks_a_custom_expression_it_cannot_run():
    assert transitions.ffmpeg_check('if(gt(X,W*P),B,A)', FFMPEG) == 'if(gt(X,W*P),B,A)'
    with pytest.raises(ValueError, match='ffmpeg could not use'):
        transitions.ffmpeg_check('if(gt(X),B,A)', FFMPEG)       # gt needs two arguments
