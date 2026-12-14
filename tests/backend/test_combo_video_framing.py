"""Aiming the Path camera (framing.py): the projection against a real render, the fit solver, the framing warnings,
keyframes that follow a fighter, the schematic, the dump's slot drift (assemble.dump_slot) and the hits' move names
and kill direction. Positions are built here (replay_positions.Positions), so no replay or game file is read."""
import io
import math

import pytest

from tracker.video.combo_video import assemble, camera, camera_path, framing, hits, tracked
from tracker.video.combo_video.replay_positions import Fighter, Positions

FOX, FALCO = 2, 20
FIRST = -123


def fighters(n, me_x, opp_x, me_y=None, opp_y=None, opp_state=None, opp_pct=None, me_attack=None):
    """Two fighters on Battlefield over Slippi frames FIRST..FIRST + n - 1; the arguments are functions of the
    frame (or None for standing at 0)."""
    frames = range(FIRST, FIRST + n)

    def make(port, char, fx, fy, state, pct, attack):
        return Fighter(port=port, character=char, x=[float(fx(f)) for f in frames],
                       y=[float(fy(f)) if fy else 0.0 for f in frames],
                       state=[state(f) if state else 14 for f in frames],
                       percent=[float(pct(f)) if pct else 0.0 for f in frames],
                       facing=[1] * n, airborne=[False] * n,
                       last_attack=[attack(f) if attack else 0 for f in frames])
    return Positions(stage=31, first=FIRST, last=FIRST + n - 1, fighters={
        1: make(1, FOX, me_x, me_y, None, None, me_attack),
        2: make(2, FALCO, opp_x, opp_y, opp_state, opp_pct, None)})


# ------------------------------------------------------------------ the projection

def test_the_projection_lands_on_the_real_render():
    """A real Dolphin render of a Path clip on Battlefield (t114, 2026-12-08; the clip and its frames stay in the
    worktree's scratch, never in git): at replay frame 630 the camera table row below, front on, showed the main
    stage's ledges at x 126 and 833 px of the 960x720 clip (the 642x528 picture is 875.5 px wide there, from x
    42.25). The collision ledges (+-68.4, 0) must land within 8 px of them: the model's rim is about 1.4 stage units
    wider than its collision line. The same check over seven frames at other angles (yaw -50 to 45, pitch -10 to 55,
    fov 24 to 50) is docs/dev/APP_MCP.md's manual check; the lines landed on the platforms in all of them."""
    view = framing.View((0.0, 45.0458, 229.1248), (0.0, 25.0, 0.0), 34.0)
    width, left = 720 * 642 / 528, (960 - 720 * 642 / 528) / 2
    px = [left + (view.project(x, 0.0)[0] + 1) / 2 * width for x in (-68.4, 68.4)]
    assert abs(px[0] - 126) < 8 and abs(px[1] - 833) < 8
    # the picture's shape: the game's 642x528 dump, the lens 1.2173 times wider than tall
    assert framing.LENS_ASPECT == pytest.approx(642 / 528, abs=0.002)


def test_a_point_projects_where_the_worked_example_says():
    eye, interest, fov = camera_path.camera({"x": 0, "y": 20, "distance": 140, "yaw": 20, "pitch": 10, "fov": 34})
    assert [round(v, 1) for v in eye] == [47.2, 44.3, 129.6]       # positive yaw: the eye is right of the point
    view = framing.View(eye, interest, fov)
    assert [round(v, 2) for v in view.project(30, 20)[:2]] == [0.58, -0.04]
    assert [round(v, 2) for v in view.project(-30, 20)[:2]] == [-0.5, 0.04]
    assert [round(v, 2) for v in view.project(0, 0)[:2]] == [0.0, -0.45]
    # straight on, a point at the edge of what the lens takes in lands on the picture's edge
    straight = framing.View((0, 0, 100), (0, 0, 0), 34)
    half = 100 * math.tan(math.radians(17))
    assert straight.project(half * framing.LENS_ASPECT, half)[:2] == pytest.approx((1.0, 1.0))


# ------------------------------------------------------------------ fit

@pytest.mark.parametrize("yaw, pitch, fov, fill", [(0, 8, 34, 0.6), (-35, 20, 30, 0.9), (50, -15, 45, 0.3),
                                                   (10, 60, 24, 0.75)])
def test_a_fit_fills_the_safe_area_as_asked(yaw, pitch, fov, fill):
    pos = fighters(400, lambda f: -40.0, lambda f: 25.0, opp_y=lambda f: 30.0)
    keys, solved = framing.resolve([{"frame": 100, "fit": "both", "fill": fill, "yaw": yaw, "pitch": pitch,
                                     "fov": fov}], pos, 1, 2)
    view = framing.View(*camera_path.camera(keys[0]))
    boxes = [framing.box_on_picture(view, framing.body(pos.fighters[p], pos.index(100))) for p in (1, 2)]
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    sx0, sy0, sx1, sy1 = framing.SAFE
    reached = max((x1 - x0) / (sx1 - sx0), (y1 - y0) / (sy1 - sy0))
    assert reached == pytest.approx(fill, abs=0.01) and solved[0]["reached"] == pytest.approx(fill, abs=0.01)
    # centred in the safe area, not the picture (the HUD's bands are uneven)
    assert (x0 + x1) / 2 == pytest.approx((sx0 + sx1) / 2, abs=0.01)
    assert (y0 + y1) / 2 == pytest.approx((sy0 + sy1) / 2, abs=0.01)
    assert keys[0]["fit"] == "both" and (keys[0]["yaw"], keys[0]["pitch"], keys[0]["fov"]) == (yaw, pitch, fov)


def test_a_fit_over_a_window_keeps_everyone_in_it_and_one_fighter_fits_alone():
    pos = fighters(400, lambda f: -60.0 + f * 0.5, lambda f: 20.0)
    keys, _ = framing.resolve([{"frame": 100, "fit": "both", "fill": 1.0, "window": [60, 140]}], pos, 1, 2)
    view = framing.View(*camera_path.camera(keys[0]))
    for frame in range(60, 141):
        for port in (1, 2):
            box = framing.box_on_picture(view, framing.body(pos.fighters[port], pos.index(frame)))
            assert framing.SAFE[0] - 1e-3 <= box[0] and box[2] <= framing.SAFE[2] + 1e-3
    alone, _ = framing.resolve([{"frame": 100, "fit": "me", "fill": 0.5}], pos, 1, 2)
    assert alone[0]["x"] == pytest.approx(pos.fighters[1].x[pos.index(100)], abs=0.5)


# ------------------------------------------------------------------ warnings

def test_a_fighter_running_out_of_the_picture_is_warned_for_exactly_those_frames():
    # straight on at 100 units, fov 34: the picture's edge at the fighters' depth is x = 100 tan 17 x 1.2173
    # = 37.2; Falco runs right 3 units a frame from frame 100, so its middle passes the edge between 112 (x 36)
    # and 113 (x 39) and stays out
    pos = fighters(500, lambda f: -10.0, lambda f: 3.0 * max(0, f - 100) if f < 200 else 300.0)
    h = tracked.HEIGHTS[FOX]
    keys = [{"frame": 50, "x": 0, "y": h, "distance": 100, "yaw": 0, "pitch": 0, "fov": 34}]
    rows = camera_path.table(keys, 50, 250)
    warnings = framing.check(rows, 50, pos, 60, 250)
    assert warnings == [{"kind": "outside", "port": 2, "from": 113, "to": 250, "frames": 138,
                         "what": framing.KINDS["outside"]}]


def test_the_hud_small_fighters_the_floor_and_the_backdrop_are_warned():
    pos = fighters(400, lambda f: 0.0, lambda f: 0.0)
    h = tracked.HEIGHTS[FOX]
    # aimed so the fighters' middles sit on picture y -0.7: under P1's and P2's percent displays (both on the left)
    far = math.tan(math.radians(17)) * 100
    low = camera_path.table([{"frame": 0, "x": 25, "y": h + 0.7 * far, "distance": 100, "yaw": 0, "pitch": 0,
                              "fov": 34}], 0, 20)
    kinds = {(w["kind"], w.get("port")) for w in framing.check(low, 0, pos, 0, 20)}
    assert ("under_percent", 1) in kinds and ("under_percent", 2) in kinds
    # far away and narrow: small; the eye under the floor; a turn past 25 degrees: past the backdrop
    tiny = camera_path.table([{"frame": 0, "x": 0, "y": h, "distance": 500, "yaw": 0, "pitch": 0, "fov": 60}], 0, 5)
    assert {w["kind"] for w in framing.check(tiny, 0, pos, 0, 5)} == {"small"}
    under = camera_path.table([{"frame": 0, "x": 0, "y": h, "distance": 80, "yaw": 0, "pitch": -20, "fov": 34}], 0, 5)
    assert "below_floor" in {w["kind"] for w in framing.check(under, 0, pos, 0, 5)}
    turned = camera_path.table([{"frame": 0, "x": 0, "y": h, "distance": 80, "yaw": 40, "pitch": 5, "fov": 34}], 0, 5)
    assert "past_backdrop" in {w["kind"] for w in framing.check(turned, 0, pos, 0, 5)}
    # and a dead fighter is never warned about
    dead = fighters(400, lambda f: 0.0, lambda f: 500.0, opp_state=lambda f: 1)
    rows = camera_path.table([{"frame": 0, "x": 0, "y": h, "distance": 100}], 0, 20)
    assert framing.check(rows, 0, dead, 0, 20) == []


# ------------------------------------------------------------------ following a fighter

def test_keyframes_that_name_a_fighter_follow_it_and_survive_a_retrim():
    still = fighters(600, lambda f: -30.0, lambda f: 40.0)
    moved = fighters(600, lambda f: -30.0 + 0.4 * f, lambda f: 40.0)
    keys = [{"frame": 100, "x": "me", "y": "me", "distance": 120}, {"frame": 300, "x": "me", "y": 30}]
    h = tracked.HEIGHTS[FOX]
    rows, info = framing.path_table(keys, 100, 300, moved, 100, 300)
    for frame in (150, 200, 250):        # mid-run, the smoothing has no lag on steady motion
        assert rows[frame - 100][1][0] == pytest.approx(-30.0 + 0.4 * frame, abs=0.05)
    assert rows[0][1][1] == pytest.approx(h, abs=0.05) and rows[-1][1][1] == pytest.approx(30.0)
    # the fighter moved: the camera moved with it, by as much
    rows_still, _ = framing.path_table(keys, 100, 300, still, 100, 300)
    assert rows[100][1][0] - rows_still[100][1][0] == pytest.approx(0.4 * 200, abs=0.05)
    # a retrim keeps the camera on every frame both trims share
    retrimmed, _ = framing.path_table(keys, 150, 300, moved, 150, 300)
    flat = lambda row: [*row[0], *row[1], row[2]]  # noqa: E731
    assert flat(retrimmed[50]) == pytest.approx(flat(rows[100]))
    # from a fixed number to a fighter: it eases across, never past either
    mixed, _ = framing.path_table([{"frame": 100, "x": 0, "y": 20}, {"frame": 200, "x": "opponent", "y": 20}],
                                  100, 200, still, 100, 200)
    xs = [row[1][0] for row in mixed]
    assert xs[0] == pytest.approx(0) and xs[-1] == pytest.approx(40.0, abs=0.05)
    assert all(a <= b + 1e-9 for a, b in zip(xs, xs[1:]))
    both, _ = framing.path_table([{"frame": 100, "x": "both"}], 100, 101, still, 100, 101)
    assert both[0][1][0] == pytest.approx(5.0, abs=0.05)
    with pytest.raises(ValueError, match="needs the clip's replay"):
        framing.path_table(keys, 100, 300)


def test_old_paths_load_unchanged_and_new_keyframes_are_kept_clean():
    old = [{"frame": 10, "x": 1.5, "y": 2, "distance": 90, "yaw": 3, "pitch": 4, "fov": 30}]
    assert camera.camera_settings({"mode": "path", "keyframes": old})["keyframes"] == [
        {"frame": 10, "x": 1.5, "y": 2.0, "distance": 90.0, "yaw": 3.0, "pitch": 4.0, "fov": 30.0}]
    kept = camera_path.keyframes([
        {"frame": 5, "x": "me", "y": "both", "distance": 100},
        {"frame": 9, "fit": "opponent", "fill": 2, "window": [3, 12], "x": "me"},
        {"frame": 12, "x": "nobody", "fit": "everyone", "fill": 0.5}])
    assert kept[0] == {"frame": 5, "x": "me", "y": "both", "distance": 100.0, "yaw": 0.0, "pitch": 8.0, "fov": 34.0}
    assert kept[1]["fit"] == "opponent" and kept[1]["fill"] == 1.0 and kept[1]["window"] == [3, 12]
    assert kept[1]["x"] == 0.0                       # a fit solves x: it never follows
    assert "fit" not in kept[2] and kept[2]["x"] == 0.0
    assert not camera_path.follows(camera_path.keyframes(old)) and camera_path.follows(kept)


# ------------------------------------------------------------------ the schematic

def test_the_schematic_is_a_png_strip_with_the_fighters_in_their_colours():
    from PIL import Image
    pos = fighters(400, lambda f: -20.0, lambda f: 20.0)
    rows = camera_path.table([{"frame": 0, "x": 0, "y": 15, "distance": 120}], 0, 40)
    png = framing.schematic(rows, 0, pos, [0, 20, 40], width=300)
    image = Image.open(io.BytesIO(png)).convert("RGB")
    height = round(300 / framing.PICTURE_ASPECT)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and image.size == (3 * 300 + 2 * 6, height + 30)
    view = framing.View(*rows[20])
    for port in (1, 2):
        x, y, _w, h = framing.body(pos.fighters[port], pos.index(20))
        px, py = view.project(x, y + h / 2)[:2]
        r, g, b = image.getpixel((306 + round((px + 1) / 2 * 300), round((1 - py) / 2 * height)))
        want = framing.PORT_COLOURS[port]
        assert max(range(3), key=lambda c: (r, g, b)[c]) == max(range(3), key=lambda c: want[c])


# ------------------------------------------------------------------ the cut

def test_the_dump_slot_follows_its_measured_drift():
    """Slot - frame as measured: the cine hook (frame 77), fighter positions (1947) and the in-game timer of four
    real Path renders (t144, 2026-12-08). The model may miss one by a frame; the old constant (121) missed the late
    clips by up to seven."""
    measured = {77: {122}, 600: {122}, 720: {122}, 780: {121}, 839: {121}, 1947: {121}, 4689: {118, 119},
                5089: {118, 119}, 7143: {115, 116}, 7283: {114, 115}, 7589: {114, 115}, 7832: {114, 115}}
    misses = [f for f, ok in measured.items() if assemble.dump_slot(f) - f not in ok]
    assert len(misses) <= 1 and all(min(abs(assemble.dump_slot(f) - f - o) for o in measured[f]) == 1 for f in misses)
    assert assemble.dump_slot(-122) == 0
    assert min(abs(121 - o) for o in measured[7832]) >= 6


# ------------------------------------------------------------------ hits

def test_hits_name_their_move_and_a_kill_its_blast_zone():
    # Fox hits Falco with a fair (attack id 14) at frame 120 for 12%, then an up-B (20) at 160 for 15%;
    # Falco is dead from frame 190 off the right side (DeadRight, 2)
    pos = fighters(400, lambda f: 0.0, lambda f: 10.0,
                   opp_pct=lambda f: 0 if f < 120 else 12 if f < 160 else 27,
                   opp_state=lambda f: 2 if f >= 190 else 14,
                   me_attack=lambda f: 14 if 120 <= f < 160 else 20 if f >= 160 else 0)
    found = hits.analyse(pos, 100, 250)
    assert [(h["frame"], h["damage"], h["move_id"]) for h in found["hits"]] == [(120, 12.0, 14), (160, 15.0, 20)]
    assert found["killed"] and found["death_frame"] == 190 and found["kill_direction"] == "right"
    top = fighters(400, lambda f: 0.0, lambda f: 10.0, opp_pct=lambda f: 0 if f < 120 else 12,
                   opp_state=lambda f: 4 if f >= 150 else 14)
    assert hits.analyse(top, 100, 250)["kill_direction"] == "top"
