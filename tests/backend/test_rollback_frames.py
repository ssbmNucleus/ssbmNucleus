"""A netplay replay records a frame again on each rollback, so peppi's rows
run ahead of Slippi frames by the re-recordings before them. Code that counts
rows as frames, or adds a row index to the first frame, lands early or counts
rolled-back states (the audit in the camera-presets change)."""
from tracker.mcp import data_tools
from tracker.store.game_trace import settled_rows
from tracker.video import viz_export


class _FakeTrace:
    """A GameTrace stand-in: two fighters over n rows (as in test_viz_export_followers)."""

    def __init__(self, n):
        self.n, self.path, self.stage, self.is_teams = n, "fake.slp", 31, False
        self.start_frame, self.frame_ids, self.followers = -123, None, []
        self.players = [object(), object()]

        def port(char):
            return {"char": char, "team": None, "state": [14] * n, "pct": [0.0] * n, "stocks": [4] * n,
                    "lcan": [0] * n, "buttons": [0] * n, "x": [float(i) for i in range(n)], "y": [0.0] * n,
                    "air": [0] * n, "lastatk": [0] * n, "dir": [1] * n, "joy_x": [0.0] * n,
                    "joy_y": [0.0] * n, "cstick_x": [0.0] * n, "cstick_y": [0.0] * n, "form": [10] * n,
                    "state_age": [0.0] * n, "shield": [60.0] * n}
        self.data = [port(2), port(20)]

    def index_of_frame(self, slippi_frame):
        return max(0, min(slippi_frame - self.start_frame, self.n - 1))

    def form_series(self, i):
        return None

    def display_char(self, i):
        return "Fox" if i == 0 else "Falco"


def test_settled_rows_keep_the_last_recording_of_each_frame():
    assert settled_rows([0, 1, 2, 3, 2, 3, 4, 5]) == [0, 1, 4, 5, 6, 7]
    assert settled_rows([0, 2, 3]) == [0, 0, 1, 2]          # a gap repeats the frame before
    assert settled_rows([]) == []


class _Trace:
    def __init__(self, ids, states):
        self.frame_ids = ids
        self.start_frame = ids[0] if ids else -123
        self.data = [{"state": states}]


def test_a_moment_is_as_long_as_its_frames_not_its_rows():
    shield = 179
    # 24 frames of shield (100..123), with frames 110..119 recorded again: 34 rows
    ids = list(range(90, 124)) + list(range(110, 120)) + list(range(124, 140))
    states = [shield if 100 <= f <= 123 else 14 for f in ids]
    raw = data_tools._runs(states, {shield}, 30)
    assert raw                                                 # the old row count found one
    settled, first = data_tools._settled_states(_Trace(ids, states), 0)
    assert first == 90 and len(settled) == 50
    assert data_tools._runs(settled, {shield}, 30) == []       # 24 frames is not 30
    (a, b), = data_tools._runs(settled, {shield}, 20)
    assert (first + a, first + b) == (100, 123)
    # a state that only existed in a rolled-back timeline is not a moment
    ids = list(range(0, 50)) + list(range(20, 50))
    states = [14] * 50 + [shield] * 30                         # the re-recording replaced it
    settled, first = data_tools._settled_states(_Trace(ids, states), 0)
    assert data_tools._runs(settled, {shield}, 10) == [(20, 49)]
    states = [shield if 20 <= i < 50 else 14 for i in range(50)] + [14] * 30
    settled, _ = data_tools._settled_states(_Trace(ids, states), 0)
    assert data_tools._runs(settled, {shield}, 10) == []


def test_a_bundle_window_keeps_the_conversions_inside_it_in_frames(monkeypatch):
    trace = _FakeTrace(n=40)
    # frames -123..-104 then -113..-94 again (a rollback re-recorded ten frames)
    trace.frame_ids = list(range(-123, -103)) + list(range(-113, -93))

    def convs(_trace, i):
        return [{"start_frame": -120, "end_frame": -119}, {"start_frame": -106, "end_frame": -104},
                {"start_frame": -90, "end_frame": -88}]

    monkeypatch.setattr(viz_export, "detect_conversions", convs)
    bundle = viz_export.build_viz_bundle(trace, 25, 39)        # rows 25..39 = frames -108..-94
    starts = [c["start_frame"] for c in bundle["conversions"]["0"]]
    # the old window (first frame + row) was frames -98..-84: it dropped -106 and kept -90
    assert starts == [-106]
