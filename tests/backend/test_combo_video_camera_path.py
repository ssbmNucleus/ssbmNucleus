"""The Path camera: the path maths (camera_path.py), its keyframes as saved, the
table the real render hands to the tracked hook, and the same table served to
the editor's preview. No Dolphin here: a real render of a path was not looked at
when this was added."""
import json
import math
import struct

import pytest
from flask import Flask

import tracker.routes.combo_video as routes
from tracker.store import indexer
from tracker.video.combo_video import assemble, camera, camera_path, clip_cache, store, tracked_hook

KEYS = camera_path.KEYS


def key(frame, **values):
    return {"frame": frame, **values}


# Uneven spacing and turns: a short hop after a long hold is where plain
# Catmull-Rom overshoots.
WIGGLY = [key(100, x=-40, y=10, distance=120, yaw=-30, pitch=5, fov=30),
          key(160, x=-40, y=40, distance=120, yaw=10, pitch=60, fov=30),
          key(166, x=30, y=45, distance=200, yaw=20, pitch=70, fov=50),
          key(260, x=60, y=0, distance=80, yaw=-10, pitch=-20, fov=20),
          key(275, x=90, y=20, distance=90, yaw=40, pitch=10, fov=45)]


def values(path, frame):
    return [path.at(frame)[k] for k in KEYS]


# ------------------------------------------------------------------ the maths

def test_the_path_passes_through_every_keyframe():
    keys = camera_path.keyframes(WIGGLY)
    rows = camera_path.table(keys, 90, 290)
    for k in keys:
        eye, interest, fov = rows[k["frame"] - 90]
        want_eye, want_interest, want_fov = camera_path.camera(k)
        assert math.dist(eye, want_eye) < 1e-9 and math.dist(interest, want_interest) < 1e-9
        assert fov == pytest.approx(want_fov)
    # the eye sits at the keyframe's distance, orbit and height from what it looks at
    eye, interest, _ = rows[166 - 90]
    assert math.dist(eye, interest) == pytest.approx(200)
    assert math.degrees(math.asin((eye[1] - interest[1]) / 200)) == pytest.approx(70)
    assert math.degrees(math.atan2(eye[0] - interest[0], eye[2] - interest[2])) == pytest.approx(20)


def test_no_kink_at_a_keyframe_and_no_stop_unless_the_camera_turns_there():
    path = camera_path.Path(WIGGLY)
    eps = 1e-4
    for k in WIGGLY[1:-1]:
        t = k["frame"]
        left = [(a - b) / eps for a, b in zip(values(path, t), values(path, t - eps))]
        right = [(a - b) / eps for a, b in zip(values(path, t + eps), values(path, t))]
        for name, lv, rv in zip(KEYS, left, right):
            assert abs(lv - rv) < 1e-2, (t, name, lv, rv)        # one tangent on both sides
    # so is the eye's flight: the same velocity arriving at a keyframe and leaving it
    def eye(t):
        return camera_path.camera(path.at(t))[0]
    for k in WIGGLY[1:-1]:
        t = k["frame"]
        arriving = [(a - b) / eps for a, b in zip(eye(t), eye(t - eps))]
        leaving = [(a - b) / eps for a, b in zip(eye(t + eps), eye(t))]
        assert math.dist(arriving, leaving) < 1e-2, (t, arriving, leaving)
    # x keeps rising through 166 and 260: it does not stop there
    for t in (166, 260):
        assert (path.at(t + eps)["x"] - path.at(t - eps)["x"]) / (2 * eps) > 0.2


def plain_catmull_rom(keys, name):
    """Without the limiter: each segment's lowest and highest value past its own keyframes."""
    t, p = [k["frame"] for k in keys], [k[name] for k in keys]
    m = [0.0] + [(p[i + 1] - p[i - 1]) / (t[i + 1] - t[i - 1]) for i in range(1, len(p) - 1)] + [0.0]
    worst = 0.0
    for i in range(len(p) - 1):
        h = t[i + 1] - t[i]
        for step in range(101):
            u = step / 100
            v = ((2 * u**3 - 3 * u**2 + 1) * p[i] + (u**3 - 2 * u**2 + u) * h * m[i]
                 + (3 * u**2 - 2 * u**3) * p[i + 1] + (u**3 - u**2) * h * m[i + 1])
            worst = max(worst, min(p[i], p[i + 1]) - v, v - max(p[i], p[i + 1]))
    return worst


def test_no_overshoot_so_the_camera_never_flips_or_dives_through_what_it_looks_at():
    path = camera_path.Path(WIGGLY)
    for a, b in zip(WIGGLY, WIGGLY[1:]):
        for frame in range(a["frame"], b["frame"] + 1):
            now = path.at(frame)
            for name in KEYS:
                low, high = sorted((a[name], b[name]))
                assert low - 1e-9 <= now[name] <= high + 1e-9, (frame, name, now[name])
    # The case is real: plain Catmull-Rom swings x 9 units back before the hop
    # at 160-166 and lifts the pitch past 70, its highest keyframe (and range).
    assert plain_catmull_rom(WIGGLY, "x") > 9 and plain_catmull_rom(WIGGLY, "pitch") > 0.1
    # Over any keyframes in range the pitch stays in range: never near straight
    # down or up, where the view would flip; the eye never reaches what it looks at.
    rows = camera_path.table(WIGGLY, 0, 400)
    for eye, interest, _fov in rows:
        d = math.dist(eye, interest)
        assert d >= 80 - 1e-9 and abs(math.degrees(math.asin((eye[1] - interest[1]) / d))) <= 70 + 1e-9


def test_two_keyframes_ease_exactly_like_move():
    a = key(200, x=-20, y=15, distance=150, yaw=-30, pitch=5, fov=34)
    b = key(320, x=40, y=35, distance=90, yaw=35, pitch=25, fov=28)
    path = camera_path.Path([b, a])                              # order does not matter
    for frame in range(190, 331):
        u = camera.ease((frame - 200) / 120)                     # Move's smoothstep, held outside
        for name in KEYS:
            assert path.at(frame)[name] == pytest.approx(a[name] + (b[name] - a[name]) * u, abs=1e-9)


def test_one_keyframe_is_a_fixed_camera():
    only = key(250, x=12, y=30, distance=110, yaw=15, pitch=12, fov=40)
    rows = camera_path.table([only], 100, 400)
    assert len(rows) == 301 and all(row == camera_path.camera(only) for row in rows)


# ------------------------------------------------------------------ settings

def test_keyframes_are_stored_clean_and_the_other_modes_are_untouched():
    settings = camera.camera_settings({"mode": "path", "keyframes": [
        {"frame": 300, "x": 999, "pitch": 89, "fov": "wide"},
        {"frame": 120, "distance": 5},
        {"frame": 300, "x": 10},                                  # the later one at a frame wins
        {"frame": 1.5}, "junk", {"x": 3}]})
    assert settings == {"mode": "path", "keyframes": [
        {"frame": 120, "x": 0.0, "y": 20.0, "distance": 20.0, "yaw": 0.0, "pitch": 8.0, "fov": 34.0},
        {"frame": 300, "x": 10.0, "y": 20.0, "distance": 140.0, "yaw": 0.0, "pitch": 8.0, "fov": 34.0}]}
    many = [{"frame": f} for f in range(100)]
    assert len(camera.camera_settings({"mode": "path", "keyframes": many})["keyframes"]) == camera_path.MAX_KEYFRAMES
    for nothing in ({"mode": "path"}, {"mode": "path", "keyframes": []}, {"mode": "path", "keyframes": "x"}):
        assert camera.camera_settings(nothing) is None            # no keyframe: no camera of its own
    path = camera.camera_settings({"mode": "path", "keyframes": [{"frame": 5}]})
    assert camera.effective(path, "follow") == path and camera.freeze_frames(path) == 0
    assert not camera.is_tracked(path) and camera.is_path(path)
    # a changed keyframe changes the clip's render key: a rendered clip goes stale ("camera")
    entry = {"game_id": 1, "start_frame": 0, "end_frame": 99, "camera": path}
    moved = {**entry, "camera": {"mode": "path", "keyframes": [{"frame": 6}]}}
    old, new = clip_cache.make_spec(entry, 1.0, {}), clip_cache.make_spec(moved, 1.0, {})
    assert old["options"] == {"camera": path} and clip_cache._changes(old, new) == ["camera"]


# ------------------------------------------------------------------ the render

def decode(lines):
    """The tracked hook's slots, stride and table rows back out of its Gecko lines."""
    code = bytes.fromhex("".join(line.replace(" ", "") for line in lines[1:]))
    pre = len(tracked_hook._PREFIX)
    first, count, _held, stride, hold_from, hold_to = struct.unpack(">6I", code[pre + 12:pre + 36])
    start = pre + 4 + tracked_hook._HEADER
    n = (count - 1) // stride + 2
    rows = [struct.unpack(">7f", code[start + 28 * i:start + 28 * (i + 1)]) for i in range(n)]
    return first, count, stride, (hold_from, hold_to), rows


def test_the_render_hands_the_tracked_hook_the_paths_own_table():
    entry = {"id": "c", "name": "clip", "start_frame": 150, "end_frame": 269,
             "camera": {"mode": "path", "keyframes": WIGGLY}}
    settings = camera.effective(entry["camera"])
    codes, extra = assemble.camera_hook(clip_cache.Clip(entry, {}, "k" * 32, {}, "game.slp", [], 31, settings))
    assert list(codes) == [tracked_hook.GECKO_NAME] and extra == 0          # no freeze: same length
    first, count, stride, hold, rows = decode(codes[tracked_hook.GECKO_NAME])
    pad = assemble.CAMERA_PAD_FRAMES
    assert first == 150 - pad + tracked_hook.SLOT_OFFSET and count == 120 + 2 * pad
    assert stride == 1 and hold == (0, 0)
    want = camera_path.table(settings["keyframes"], 150 - pad, 269 + pad)
    assert len(rows) == len(want) + 1 and rows[-1] == rows[-2]               # the last step, repeated
    for got, (eye, interest, fov) in zip(rows, want):
        assert got == pytest.approx((*eye, *interest, fov), rel=1e-6, abs=1e-4)
    # a clip at the replay's first frame is not padded before it, as a tracked plan is not
    early = {**entry, "start_frame": -123, "end_frame": -50}
    codes, _ = assemble.camera_hook(clip_cache.Clip(early, camera=settings))
    first, count, *_ = decode(codes[tracked_hook.GECKO_NAME])
    assert first == (-123 + tracked_hook.SLOT_OFFSET) & 0xFFFFFFFF and count == 74 + pad


# ------------------------------------------------------------------ preview and save

CV = "/api/nucleome/combo-video"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "nucleome.db")
    monkeypatch.setattr(store, "SONGS_DIR", tmp_path / "songs")
    conn = indexer.connect()
    try:
        with conn:
            conn.execute("INSERT INTO games(id,path,mtime,size,stage,last_frame) "
                         "VALUES(7,'synthetic.slp',1,1,31,900)")
    finally:
        conn.close()
    app = Flask(__name__)
    app.register_blueprint(routes.combo_video_bp)
    return app.test_client()


def test_the_preview_gets_the_same_table_the_render_plays(client):
    cam = {"mode": "path", "keyframes": WIGGLY}
    answer = client.post(f"{CV}/camera-path", json={"camera": cam, "start_frame": 150, "end_frame": 269})
    assert answer.status_code == 200
    body = answer.get_json()
    want = camera_path.table(camera.camera_settings(cam)["keyframes"], 150, 269)
    assert body["first"] == 150 and len(body["cameras"]) == 120
    for got, (eye, interest, fov) in zip(body["cameras"], want):
        assert got == pytest.approx([*eye, *interest, fov], abs=1e-3)
    for bad in ({"camera": {"mode": "move"}, "start_frame": 0, "end_frame": 9},
                {"camera": {"mode": "path", "keyframes": []}, "start_frame": 0, "end_frame": 9},
                {"camera": cam, "start_frame": 9, "end_frame": 0},
                {"camera": cam, "start_frame": 0, "end_frame": routes.CAMERA_PATH_MAX_FRAMES},
                {"camera": cam, "start_frame": "0", "end_frame": 9}):
        assert client.post(f"{CV}/camera-path", json=bad).status_code == 400


OLD_CAMERAS = [[], {"mode": "game"},
               {"mode": "fixed", "start": {"zoom": 0.7, "yaw": 0.0, "pan_x": 0.0, "pan_y": 0.0, "lift": 0.0},
                "end": {"zoom": 0.7, "yaw": 0.0, "pan_x": 0.0, "pan_y": 0.0, "lift": 0.0}},
               {"mode": "move", "start": {"zoom": 1.0, "yaw": -30.0, "pan_x": 0.0, "pan_y": 0.0, "lift": 0.0},
                "end": {"zoom": 0.6, "yaw": 20.0, "pan_x": 5.0, "pan_y": 0.0, "lift": 10.0}},
               {"mode": "follow", "freeze": True, "port": 2}]


def clip(i, cam):
    return {"id": f"c{i}", "game_id": 7, "name": f"Clip {i}", "start_frame": 100 * i, "end_frame": 100 * i + 80,
            "transition": "cut", "camera": cam}


def test_a_saved_path_keeps_its_keyframes_and_older_projects_open_unchanged(client):
    path = {"mode": "path", "keyframes": WIGGLY}
    body = {"name": "Paths", "song_id": None, "timeline": {
        "entries": [clip(1, path), *[clip(i + 2, c) for i, c in enumerate(OLD_CAMERAS)]], "bin": [],
        "music": {"offset": 0, "volume": 100, "fade_out": 0}}}
    saved = client.post(f"{CV}/timelines", json=body).get_json()
    reopened = client.get(f"{CV}/timelines/{saved['id']}").get_json()["timeline"]["entries"]
    assert reopened[0]["camera"] == camera.camera_settings(path)
    assert [k["frame"] for k in reopened[0]["camera"]["keyframes"]] == [100, 160, 166, 260, 275]
    assert reopened[0]["camera"]["keyframes"][2] == {"frame": 166, "x": 30.0, "y": 45.0, "distance": 200.0,
                                                     "yaw": 20.0, "pitch": 70.0, "fov": 50.0}
    assert [e["camera"] for e in reopened[1:]] == OLD_CAMERAS     # saved as before
    # a project stored before paths existed opens exactly as it was stored
    old = {"entries": [clip(i, c) for i, c in enumerate(OLD_CAMERAS)], "bin": [],
           "music": {"offset": 0, "volume": 100, "fade_out": 0}}
    conn = store.connect()
    try:
        with conn:
            row = conn.execute("INSERT INTO cv_timelines(name, song_id, timeline_json, version, created_at, updated_at)"
                               " VALUES('Old', NULL, ?, 1, 0, 0)", (json.dumps(old),))
            old_id = row.lastrowid
    finally:
        conn.close()
    assert client.get(f"{CV}/timelines/{old_id}").get_json()["timeline"] == old
