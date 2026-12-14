"""Combo Video round two: clip speed, cut after the last hit, impact effects, the song's beats and Sync hits to the
beat; the timing model, the hits read from a replay, the ffmpeg filters, the routes and the editor's save. No
Dolphin here (one real export was looked at by hand: the commit that added this). Replays are synthetic positions."""
import io
import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from flask import Flask

import tracker.routes.combo_video as routes
from tracker.store import indexer
from tracker.video.combo_video import (assemble, beat_sync, beats, effects, hits, replay_positions as rp, store,
                                       timeline as tl, transitions)

N = 1200
FIRST = -123
FFMPEG = shutil.which('ffmpeg')
CV = '/api/nucleome/combo-video'


def clip(start=0, end=99, **extra):
    return {'id': 'a', 'game_id': 7, 'name': 'Fox vs Falco', 'start_frame': start, 'end_frame': end,
            'transition': 'cut', 'camera': [], **extra}


FROZEN = {'mode': 'follow', 'freeze': True}


# ------------------------------------------------------------------ the timing model

def test_speed_changes_the_length_but_never_the_freeze():
    assert tl.frame_count(clip(0, 99)) == 100
    assert tl.frame_count(clip(0, 99, speed=0.5)) == 200
    assert tl.frame_count(clip(0, 99, speed=0.25)) == 400
    assert tl.frame_count(clip(0, 99, speed=2)) == 50
    assert tl.frame_count(clip(0, 99, camera=FROZEN)) == 180                # 80 held frames at 1x
    assert tl.frame_count(clip(0, 99, speed=0.5, camera=FROZEN)) == 280     # the hold is not slowed
    assert tl.raw_frames(clip(0, 99, speed=0.5, camera=FROZEN)) == 180     # the footage is the same


def test_slow_motion_repeats_frames_evenly_and_fast_skips_them():
    slow = clip(0, 9, speed=0.5)
    assert [tl.raw_local(slow, o) for o in range(20)] == [o // 2 for o in range(20)]
    quarter = clip(0, 9, speed=0.25)
    assert [tl.raw_local(quarter, o) for o in range(8)] == [0, 0, 0, 0, 1, 1, 1, 1]
    fast = clip(0, 9, speed=2)
    assert [tl.raw_local(fast, o) for o in range(5)] == [0, 2, 4, 6, 8]
    # where each replay frame first shows
    assert [tl.video_local(slow, f) for f in (0, 1, 5, 9)] == [0, 2, 10, 18]
    assert tl.video_local(fast, 3) == 2                       # frame 3 is skipped: the next shown is 4


def test_the_freeze_holds_at_1x_inside_a_slowed_clip():
    entry = clip(0, 99, speed=0.5, camera=FROZEN)
    parts = tl.pieces(entry, freeze_at=40)
    assert parts == [(0, 41, 82), (41, 80, 80), (121, 59, 118)]
    assert sum(count for _f, _r, count in parts) == tl.frame_count(entry)
    assert tl.replay_frame(entry, tl.raw_local(entry, 81, 40), 40) == 40     # the last slowed frame before it
    assert {tl.replay_frame(entry, tl.raw_local(entry, o, 40), 40) for o in range(82, 162)} == {40}
    assert tl.replay_frame(entry, tl.raw_local(entry, 162, 40), 40) == 41
    assert tl.video_local(entry, 41, 40) == 162


def test_a_beat_sync_warp_nudges_runs_of_the_clip():
    entry = clip(0, 99, speed=0.5, warp=[[30, 0.9], [60, 1.0]])
    assert tl.runs(entry) == [(0, 29, 0.5), (30, 59, 0.45), (60, 99, 0.5)]
    assert tl.frame_count(entry) == 60 + 67 + 80
    assert tl.video_local(entry, 60) == 127


def test_clip_options_are_checked_and_defaults_left_out():
    keep = tl.clip_timing(clip(speed=0.5, cut_after_hit=34, effects='strong', warp=[[10, 0.9], [50, 1.1]]))
    assert keep == {'speed': 0.5, 'cut_after_hit': 34, 'effects': 'strong', 'warp': [[10, 0.9], [50, 1.1]]}
    assert tl.clip_timing(clip(speed=1.0)) == {}
    for bad in ({'speed': 0.2}, {'speed': 2.5}, {'speed': 'fast'}, {'cut_after_hit': 9},
                {'cut_after_hit': 121}, {'cut_after_hit': 34.5}, {'effects': 'loud'}):
        with pytest.raises(ValueError):
            tl.clip_timing(clip(**bad))
    # a warp that no longer fits (a trim moved the clip) is dropped, never refused
    assert 'warp' not in tl.clip_timing(clip(0, 40, warp=[[10, 0.9], [50, 1.1]]))
    assert 'warp' not in tl.clip_timing(clip(warp=[[10, 0.5]]))
    assert tl.project_options({'effects': 'subtle', 'beat_sync': True}) == {'effects': 'subtle', 'beat_sync': True}
    assert tl.project_options({}) == {}
    with pytest.raises(ValueError):
        tl.project_options({'effects': 'huge'})


def test_transitions_and_the_cuts_follow_the_new_length():
    entries = [clip(0, 99, speed=0.5), {**clip(0, 99), 'id': 'b', 'transition': 'fade'}]
    fades = transitions.video_graph(['0:v', '1:v'], entries, lambda _i: 'null')
    assert 'fade=t=out:start_frame=187:nb_frames=12' in fades[0]     # 200 frames long, not 100
    assert transitions.cuts(entries)[0]['at'] == 200


# ------------------------------------------------------------------ hits from a replay

def fighter(port, percent=None, state=None, character=20, x=0.0):
    return rp.Fighter(port=port, character=character, x=[x] * N, y=[0.0] * N, state=list(state or [14] * N),
                      percent=list(percent or [0.0] * N))


def positions(*fighters):
    return rp.Positions(stage=31, first=FIRST, last=FIRST + N - 1, fighters={f.port: f for f in fighters})


def track(*hits_):
    """A percent track: (frame, damage) rises."""
    out, total = [], 0.0
    for i in range(N):
        total += sum(d for f, d in hits_ if f == i + FIRST)
        out.append(total)
    return out


def test_hits_are_moves_with_their_damage_and_the_kill_is_the_last_hit_s():
    pct = track((100, 4), (104, 4), (160, 12), (220, 2), (300, 18), (304, 1))
    state = [14] * N
    for i in range(400 - FIRST, 460 - FIRST):
        state[i] = 3                                           # dead (a blast zone) from frame 400
    me, opp = fighter(1, x=-10.0), fighter(2, pct, state, x=10.0)
    info = hits.analyse(positions(me, opp), 0, 350)
    assert (info['player'], info['opponent']) == (1, 2)
    assert info['hits'] == [{'frame': 104, 'damage': 8.0}, {'frame': 160, 'damage': 12.0},
                            {'frame': 220, 'damage': 2.0}, {'frame': 304, 'damage': 19.0}]
    assert info['last_hit'] == 304 and info['killed'] and info['death_frame'] == 400
    # the last hit hits hardest; big others by damage; a 2% jab gets none
    assert info['impacts'] == [{'frame': 104, 'strength': 0.67}, {'frame': 160, 'strength': 0.83},
                               {'frame': 304, 'strength': 1.0}]
    assert hits.cut_end(info, 34, 900) == 338 and hits.cut_end(info, 34, 320) == 320


def test_a_death_after_another_real_hit_is_not_the_last_hit_s_kill():
    pct = track((100, 10), (200, 5))
    state = [14] * N
    for i in range(260 - FIRST, 300 - FIRST):
        state[i] = 3
    info = hits.analyse(positions(fighter(1, x=-5.0), fighter(2, pct, state, x=5.0)), 0, 150)
    assert info['last_hit'] == 100 and not info['killed'] and info['death_frame'] is None
    nothing = hits.analyse(positions(fighter(1), fighter(2, x=3.0)), 0, 150)
    assert nothing['last_hit'] is None and nothing['impacts'] == [] and hits.cut_end(nothing, 34, 900) is None


def test_impacts_are_capped_and_never_crowd_each_other():
    pct = track(*[(f, 9) for f in (100, 140, 145, 200, 260, 320)], (400, 20))
    info = hits.analyse(positions(fighter(1, x=-5.0), fighter(2, pct, x=5.0)), 0, 500)
    frames = [i['frame'] for i in info['impacts']]
    assert len(frames) == hits.MAX_IMPACTS and 400 in frames
    assert all(b - a >= hits.IMPACT_GAP for a, b in zip(frames, frames[1:]))


# ------------------------------------------------------------------ the ffmpeg filters

def test_effects_land_on_their_hits_at_the_clip_s_speed():
    entry = clip(0, 99, speed=0.5)
    impacts = [{'frame': 40, 'strength': 1.0}, {'frame': 70, 'strength': 0.6}]
    events = effects.events(entry, impacts, 'strong')
    assert [e[:2] for e in events] == [(80, 1.0), (140, 0.6)]
    assert [e[:2] for e in effects.events(entry, impacts, 'subtle')] == [(80, 0.5), (140, 0.3)]
    assert effects.events(entry, impacts, 'off') == []
    zoom, flash, _x, _y = effects.at(events, 80)
    assert zoom == pytest.approx(1.085) and flash == pytest.approx(0.55)
    assert effects.at(events, 79) == (1.0, 0.0, 0.0, 0.0)
    assert effects.at(events, 80 + effects.LIFE) == (1.0, 0.0, 0.0, 0.0)
    # a freeze gets a lighter punch when the game moves again
    frozen = effects.events(clip(0, 99, camera=FROZEN), impacts[:1], 'strong', freeze_at=43)
    assert [e[:2] for e in frozen] == [(40, 1.0), (124, 0.6)]


def test_the_clip_filters_are_empty_at_1x_without_effects():
    assert effects.clip_filters(clip(), [], 'off', None, 960, 720) == ''
    remap = effects.remap_filter(clip(0, 99, speed=0.5))
    assert remap.startswith('tpad=stop_mode=clone:stop=1,setpts=') and 'trim=end_frame=200' in remap
    fx = effects.effect_filter([(10, 1.0, 0.0)], 960, 720)
    assert fx.startswith('zoompan=') and ':d=1:s=960x720:fps=60,' in fx and 'eq=brightness=' in fx


def assembly_runs(monkeypatch):
    """The assembly's ffmpeg runs, each (command line, filter graph read from its file during the run)."""
    calls = []

    def fake_run(cmd, timeout=None):
        flag = cmd.index('-/filter_complex')
        calls.append((cmd, Path(cmd[flag + 1]).read_text(encoding='utf-8')))
        open(cmd[-1], 'wb').close()
        return type('R', (), {'returncode': 0, 'stderr': b'', 'stdout': b''})()

    monkeypatch.setattr(assemble, '_run_ffmpeg', fake_run)
    monkeypatch.setattr(assemble, '_ffmpeg', lambda: 'ffmpeg')
    monkeypatch.setitem(assemble._GRAPH_OPTION, 'ffmpeg', '-/filter_complex')
    return calls


def test_the_assembly_runs_each_clip_s_filters_before_the_transitions(tmp_path, monkeypatch):
    calls = assembly_runs(monkeypatch)
    entries = [clip(0, 99, speed=0.5), {**clip(0, 99), 'id': 'b'}]
    plans = [effects.remap_filter(entries[0]), '']
    assemble._assemble(entries, [tmp_path / 'a.mp4', tmp_path / 'b.mp4'], None, tmp_path / 'o.mp4', {}, plans)
    graph = calls[0][1]
    assert graph.startswith('[0:v]tpad=stop_mode=clone:stop=1,setpts=') and '[1:v]pad=1280:720' in graph
    assert not list(tmp_path.glob('*.graph.txt'))                # the graph file goes after the run


def test_a_long_montage_s_graph_goes_in_a_file_not_on_the_command_line(tmp_path, monkeypatch):
    """25 clips at half speed with a freeze, four impacts each and a crossfade: the graph alone is longer than a
    Windows command line may be (32,767 characters), so it is handed over in a file."""
    calls = assembly_runs(monkeypatch)
    entries, plans = [], []
    impacts = [{'frame': f, 'strength': 0.8} for f in (130, 160, 190, 230)]
    for i in range(25):
        entry = {**clip(100, 300, speed=0.5, camera=FROZEN, effects='strong'), 'id': f'c{i}',
                 'transition': 'crossfade' if i else 'cut', 'warp': [[150, 0.9], [200, 1.1], [230, 1.0]]}
        entries.append(entry)
        plans.append(effects.clip_filters(entry, impacts, 'strong', 233, assemble.CLIP_W, assemble.CLIP_H))
    paths = [tmp_path / f'clip-{i:02d}-0123456789abcdef0123456789abcdef.mp4' for i in range(25)]
    music = {'offset': 1.5, 'volume': 80, 'fade_out': 2.0}
    assemble._assemble(entries, paths, tmp_path / 'song.mp3', tmp_path / 'final.mp4', music, plans)
    cmd, graph = calls[0]
    assert len(graph) > 40_000                                    # it would not fit
    assert len(subprocess.list2cmdline(cmd)) < 8_000              # the command line is the inputs and a path
    assert graph.count('zoompan=') == 25 and graph.count('xfade=') == 24 and '[aout]' in graph


@pytest.mark.slow
@pytest.mark.skipif(not FFMPEG, reason='needs ffmpeg on PATH')
@pytest.mark.parametrize('entry,freeze_at', [
    (clip(0, 99, speed=0.5), None), (clip(10, 140, speed=0.7), None), (clip(10, 140, speed=1.35), None),
    (clip(0, 200, speed=0.5, warp=[[40, 0.9], [90, 1.12], [150, 1.0]]), None),
    (clip(0, 120, speed=0.5, camera=FROZEN), 70), (clip(0, 120, speed=1.6, camera=FROZEN), 120)])
def test_a_real_ffmpeg_shows_the_frames_the_editor_shows(tmp_path, entry, freeze_at):
    count = tl.raw_frames(entry)
    frames = np.zeros((count, 16, 16, 3), np.uint8)
    for k in range(count):
        frames[k, :, :, 0], frames[k, :, :, 1] = k % 256, k // 256
    src = tmp_path / 'footage.mkv'
    made = subprocess.run([FFMPEG, '-v', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', '16x16', '-r', '60',
                           '-i', '-', '-c:v', 'ffv1', '-pix_fmt', 'bgr0', str(src)], input=frames.tobytes(),
                          capture_output=True)
    assert made.returncode == 0, made.stderr
    out = subprocess.run([FFMPEG, '-v', 'error', '-i', str(src), '-vf', effects.remap_filter(entry, freeze_at)
                          .rstrip(','), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True)
    assert out.returncode == 0, out.stderr
    shown = np.frombuffer(out.stdout, np.uint8).reshape(-1, 16, 16, 3)
    assert [int(f[0, 0, 0]) + 256 * int(f[0, 0, 1]) for f in shown] == [
        tl.raw_local(entry, o, freeze_at) for o in range(tl.frame_count(entry))]


# ------------------------------------------------------------------ the song's beats and the sync

def clicks(bpm=120.0, seconds=20.0, start=0.5):
    rate = beats.RATE
    samples = np.zeros(int(seconds * rate))
    rng = np.random.default_rng(3)
    t = start
    while t < seconds - 0.1:
        at = int(t * rate)
        burst = rng.standard_normal(600) * np.exp(-np.arange(600) / 120)
        samples[at:at + 600] += burst
        t += 60 / bpm
    return samples


def test_the_beats_of_a_click_track_are_its_clicks():
    found = beats.analyse_samples(clicks(120.0))
    assert found['tempo'] == pytest.approx(120, abs=2)
    gaps = np.diff(found['beats'])
    assert np.median(gaps) == pytest.approx(0.5, abs=0.02)
    # each beat sits on a click (placed where librosa places it: a little after the click's start)
    assert all(-0.02 < (b - 0.5) % 0.5 < 0.1 or (b - 0.5) % 0.5 > 0.48 for b in found['beats'])
    assert beats.video_beats({'beats': [0.5, 1.0, 1.5]}, 0.75) == [15, 45]


def test_the_sync_puts_hits_on_beats_within_the_nudge():
    full = list(range(30, 3000, 40))                          # a beat every 40 video frames
    half = sorted(set(full + [f + 20 for f in full]))
    entry = clip(0, 300)
    warp = beat_sync.plan_clip(entry, [60, 130, 215], 5, full, half)
    assert warp and all(tl.WARP_MIN <= n <= tl.WARP_MAX for _f, n in warp)
    synced = {**entry, 'warp': warp}
    landed = [5 + tl.video_local(synced, h) for h in (60, 130, 215)]
    assert landed == [70, 150, 230]                           # beat, half beat, beat
    assert tl.clip_timing(synced)['warp'] == warp             # it saves as it is
    # nothing within reach: the clip keeps its own speed
    assert beat_sync.plan_clip(entry, [52], 5, [500], [500]) is None


def test_sync_plans_each_clip_where_the_one_before_ends(monkeypatch):
    hit = {'a': 56, 'b': 60}
    monkeypatch.setattr(hits, 'of_clip', lambda _r, entry, _p: {'impacts': [{'frame': hit[entry['id']],
                                                                             'strength': 1.0}]})
    entries = [clip(0, 105), {**clip(0, 99), 'id': 'b'}]
    warps = beat_sync.sync(entries, {'beats': [i * 0.5 for i in range(1, 60)]}, 0.0, lambda _e: 'x.slp')
    assert warps['a'] and warps['b']
    a, b = ({**e, 'warp': warps[e['id']]} for e in entries)
    assert tl.video_local(a, 56) == 60                        # a beat every 30 frames
    assert tl.frame_count(a) + tl.video_local(b, 60) == 180   # b planned from where a ends


# ------------------------------------------------------------------ the routes and the save

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, 'DB_PATH', tmp_path / 'nucleome.db')
    monkeypatch.setattr(store, 'SONGS_DIR', tmp_path / 'songs')
    replay = tmp_path / 'synthetic.slp'
    replay.write_bytes(b'slp')
    conn = indexer.connect()
    try:
        with conn:
            conn.execute('INSERT INTO games(id,path,mtime,size,stage,last_frame,parse_ok) VALUES(7,?,1,1,31,900,1)',
                         (str(replay),))
    finally:
        conn.close()
    pct = track((100, 4), (104, 4), (160, 12), (304, 19))
    fake = positions(fighter(1, x=-10.0), fighter(2, pct, x=10.0))
    monkeypatch.setattr(rp, 'load', lambda _path: fake)
    hits._cache.clear()
    app = Flask(__name__)
    app.register_blueprint(routes.combo_video_bp)
    return app.test_client()


def song(client, monkeypatch, beats_=None):
    monkeypatch.setattr(store, 'song_analysis', lambda _song, compute=True: beats_)
    return client.post(f'{CV}/songs', data={'file': (io.BytesIO(b'audio'), 'Beat.wav')}).get_json()['song']['id']


def test_the_save_keeps_speed_cut_and_effects_and_refuses_bad_ones(client):
    body = {'name': 'P', 'song_id': None, 'timeline': {
        'entries': [clip(0, 338, speed=0.5, cut_after_hit=34, effects='strong')], 'bin': [], 'music': {},
        'effects': 'subtle'}}
    saved = client.post(f'{CV}/timelines', json=body).get_json()
    entry = saved['timeline']['entries'][0]
    assert (entry['speed'], entry['cut_after_hit'], entry['effects']) == (0.5, 34, 'strong')
    assert saved['timeline']['effects'] == 'subtle' and 'beat_sync' not in saved['timeline']
    body['timeline']['entries'][0]['speed'] = 3
    refused = client.post(f'{CV}/timelines', json=body)
    assert refused.status_code == 400 and 'speed' in refused.get_json()['error']


def test_the_editor_reads_a_clip_s_hits(client):
    found = client.post(f'{CV}/clip-hits', json={'clips': [clip(0, 400)]}).get_json()['clips']['a']
    assert found['last_hit'] == 304 and found['killed'] is False
    assert [h['frame'] for h in found['impacts']] == [104, 160, 304]
    gone = client.post(f'{CV}/clip-hits', json={'clips': [{**clip(), 'game_id': 99}]}).get_json()['clips']['a']
    assert 'no longer' in gone['error']


def test_beat_sync_is_kept_on_save_and_dropped_when_off(client, monkeypatch):
    song_id = song(client, monkeypatch, {'v': 1, 'beats': [i * 0.25 for i in range(1, 400)], 'tempo': 240,
                                         'seconds': 100})
    body = {'name': 'P', 'song_id': song_id, 'timeline': {
        'entries': [clip(90, 340)], 'bin': [], 'music': {'offset': 0.07}, 'beat_sync': True}}
    saved = client.post(f'{CV}/timelines', json=body).get_json()
    entry = saved['timeline']['entries'][0]
    assert saved['timeline']['beat_sync'] is True and entry['warp']
    beat_frames = set(beats.video_beats({'beats': [i * 0.25 for i in range(1, 400)]}, 0.07))
    assert tl.video_local(entry, 304) in beat_frames            # the last hit on a beat
    preview = client.post(f'{CV}/beat-sync', json={'song_id': song_id, 'timeline': body['timeline']}).get_json()
    assert preview['warps']['a'] == entry['warp']
    body['timeline']['beat_sync'] = False
    body['timeline']['entries'] = saved['timeline']['entries']
    again = client.put(f"{CV}/timelines/{saved['id']}", json={**body, 'base_version': saved['version']}).get_json()
    assert 'warp' not in again['timeline']['entries'][0]


def test_a_song_s_beats_are_served_once_found(client, monkeypatch):
    song_id = song(client, monkeypatch, {'v': 1, 'beats': [0.5, 1.0], 'tempo': 120.0, 'seconds': 2.0})
    assert client.get(f'{CV}/songs/{song_id}/beats').get_json() == {
        'song_id': song_id, 'seconds': 2.0, 'tempo': 120.0, 'beats': [0.5, 1.0]}
    monkeypatch.setattr(store, 'song_analysis', lambda _song, compute=True: None)
    assert client.get(f'{CV}/songs/{song_id}/beats').status_code == 422


def test_a_song_analysis_is_kept_in_its_record(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, 'DB_PATH', tmp_path / 'nucleome.db')
    monkeypatch.setattr(store, 'SONGS_DIR', tmp_path / 'songs')
    made = store.create_song('S', '.wav', type('F', (), {'save': lambda self, p: open(p, 'wb').close()})())
    asked = []
    monkeypatch.setattr(beats, 'analyse', lambda path, ff: asked.append(path) or {'v': beats.VERSION,
                                                                                    'beats': [1.0], 'tempo': 60})
    monkeypatch.setattr('core.media_tools.get_ffmpeg', lambda: 'ffmpeg')
    assert store.song_analysis(made)['beats'] == [1.0]
    assert store.song_analysis(made)['beats'] == [1.0] and len(asked) == 1     # found once


# ------------------------------------------------------------------ review fixes (12-04)

def test_the_planner_s_target_is_where_the_saved_warp_puts_each_hit():
    # 0.9x, hits on replay frames 14, 28 and 71: the first two find no beat in reach and keep the clip's speed,
    # the last goes to video frame 80. Joining the first two runs into one rounded them as one and put it on 79.
    entry = clip(0, 100, speed=0.9)
    full, half = list(range(0, 400, 40)), list(range(0, 400, 20))
    targets = {}
    warp = beat_sync.plan_clip(entry, [14, 28, 71], 0, full, half, targets)
    assert targets == {71: 80}
    synced = {**entry, **tl.clip_timing({**entry, 'warp': warp})}     # as the save keeps it
    assert synced['warp'] == warp and tl.video_local(synced, 71) == 80
    # every placed hit lands exactly on its beat over many cases
    for speed in (0.5, 0.75, 1, 1.3):
        for t0 in range(0, 40, 7):
            entry, targets = clip(0, 300, speed=speed), {}
            warp = beat_sync.plan_clip(entry, [31, 77, 140, 222], t0, list(range(3, 2000, 37)),
                                       list(range(3, 2000, 18)), targets)
            synced = {**entry, **tl.clip_timing({**entry, 'warp': warp})} if warp else entry
            assert all(t0 + tl.video_local(synced, hit) == at for hit, at in targets.items()), (speed, t0)


def test_silence_and_a_flat_tone_have_no_beats():
    assert beats.analyse_samples(np.zeros(beats.RATE * 10))['beats'] == []
    quiet = np.random.default_rng(1).standard_normal(beats.RATE * 10) * 1e-4      # about -80 dBFS
    assert beats.analyse_samples(quiet)['beats'] == []
    tone = 0.3 * np.sin(2 * np.pi * 440 * np.arange(beats.RATE * 10) / beats.RATE)
    assert beats.analyse_samples(tone)['beats'] == []
    assert beats.track(np.zeros(500), 30.0) == []


def test_a_hit_skipped_at_speed_is_found_where_it_first_shows():
    entry = clip(0, 20, speed=2, camera=FROZEN)          # the freeze holds replay frame 5
    shown = [tl.replay_frame(entry, tl.raw_local(entry, o, 5), 5) for o in range(4)]
    assert shown == [0, 2, 4, 5]                          # 5 is skipped by 2x and first shows in the hold
    assert tl.video_local(entry, 5, 5) == 3 and tl.video_local(entry, 4, 5) == 2
    assert tl.video_local(clip(0, 9, speed=2), 3) == 2    # no hold: the next frame shown


def test_the_preview_says_synced_only_when_a_clip_got_a_warp(client, monkeypatch):
    song_id = song(client, monkeypatch, {'v': 1, 'beats': [], 'tempo': None, 'seconds': 10})
    body = {'song_id': song_id, 'timeline': {'entries': [clip(90, 340)], 'music': {}}}
    answer = client.post(f'{CV}/beat-sync', json=body).get_json()
    assert answer == {'warps': {'a': None}, 'synced': False}


def test_beats_are_not_written_onto_a_song_that_replaced_the_one_read(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, 'DB_PATH', tmp_path / 'nucleome.db')
    monkeypatch.setattr(store, 'SONGS_DIR', tmp_path / 'songs')
    monkeypatch.setattr('core.media_tools.get_ffmpeg', lambda: 'ffmpeg')
    saver = type('F', (), {'save': lambda self, p: Path(p).write_bytes(b'first')})()
    first = store.create_song('First', '.wav', saver)
    replaced = {}

    def slow_analyse(path, _ffmpeg):
        # while the old song is read, it is deleted and a new song takes its id
        store.delete_song(first['id'])
        replaced['song'] = store.create_song('Second', '.wav', type('F', (), {
            'save': lambda self, p: Path(p).write_bytes(b'second song')})())
        return {'v': beats.VERSION, 'beats': [1.0, 2.0], 'tempo': 60}

    monkeypatch.setattr(beats, 'analyse', slow_analyse)
    assert store.song_analysis(first) is None
    assert replaced['song']['id'] == first['id']
    conn = store.connect()
    try:
        row = conn.execute('SELECT analysis_json FROM cv_songs WHERE id=?', (first['id'],)).fetchone()
    finally:
        conn.close()
    assert row['analysis_json'] is None
