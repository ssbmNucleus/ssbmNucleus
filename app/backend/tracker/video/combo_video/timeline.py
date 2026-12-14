"""Frame ranges, speed, transitions, looks and audio shared by the Combo Video exports.

A clip's Dolphin footage (``raw``) holds its replay frames at 60 a second, with the frames its
freeze holds after the last hit (camera.py). Its length in the video (``frame_count``) can differ: ``speed``
(0.25x to 2x) plays the replay frames slower or faster, and ``warp`` (Sync hits to the beat, beat_sync.py) nudges
runs of them by 0.85x-1.15x more so hits land on beats. The freeze's hold always plays at 1x. Slow motion repeats
frames (each replay frame shows on 1/speed video frames, evenly; no blending, no interpolation), so Melee's crisp
pixels stay crisp; faster than 1x skips frames. The same timing is in the editor (frontend timeline.js) and in
the final render's ffmpeg graph (effects.py). Unlocked records on this timeline's clock directly.
"""
import math

from .camera import camera_settings, camera_style, freeze_frames

FPS = 60
FIRST_FRAME = -123
FADE_FRAMES = 12

SPEED_MIN, SPEED_MAX = 0.25, 2.0
CUT_AFTER_DEFAULT, CUT_AFTER_MIN, CUT_AFTER_MAX = 34, 10, 120
EFFECTS = ("off", "subtle", "strong")
WARP_MIN, WARP_MAX = 0.85, 1.15
WARP_POINTS = 32


def clip_speed(entry):
    speed = entry.get("speed", 1)
    return speed if type(speed) in (int, float) and SPEED_MIN <= speed <= SPEED_MAX else 1


def out_len(frames, rate):
    """Video frames for ``frames`` replay frames at ``rate`` (half up, like the editor's Math.round)."""
    return max(1, int(math.floor(frames / rate + 0.5)))


def runs(entry):
    """The clip's replay frames in runs of one rate each: [(first, last, rate)]. The rate is the clip's speed
    times the beat sync's nudge for that run (``warp``: [[first replay frame, nudge], ...])."""
    start, end = entry["start_frame"], entry["end_frame"]
    base = clip_speed(entry)
    marks = {start: 1.0}
    for frame, nudge in entry.get("warp") or ():
        if start <= frame <= end:
            marks[frame] = nudge
    keys = sorted(marks)
    return [(first, (keys[i + 1] - 1) if i + 1 < len(keys) else end, base * marks[first])
            for i, first in enumerate(keys)]


def raw_frames(entry):
    """The frames of a clip's footage: its replay frames plus its freeze's hold (what Dolphin records)."""
    return entry["end_frame"] - entry["start_frame"] + 1 + freeze_frames(entry.get("camera"))


def frame_count(entry):
    """A clip's length in the video: its replay frames at its speed, plus the frames its freeze on the last hit
    holds (camera.py), which are never slowed."""
    return sum(out_len(last - first + 1, rate) for first, last, rate in runs(entry)) \
        + freeze_frames(entry.get("camera"))


def plain(entry):
    """True when the video shows the footage frame for frame (1x, no beat sync)."""
    return all(rate == 1 for _first, _last, rate in runs(entry))


def pieces(entry, freeze_at=None):
    """The clip's video frames as pieces of its footage: [(raw from, raw count, video count)] in order. The
    freeze's hold (after ``freeze_at``, the replay frame it holds; the clip's last frame when unknown) is a piece
    of its own at 1x; it splits the run it falls in, which keeps its video count."""
    start, end = entry["start_frame"], entry["end_frame"]
    hold = freeze_frames(entry.get("camera"))
    at = freeze_at if hold and freeze_at is not None and start <= freeze_at <= end else end
    out = []
    for first, last, rate in runs(entry):
        n, total = last - first + 1, out_len(last - first + 1, rate)
        shift = hold if hold and first > at else 0
        if hold and first <= at < last:
            n1 = at - first + 1
            o1 = min(total, out_len(n1, rate))
            out += [(first - start, n1, o1), (at - start + 1, hold, hold),
                    (at - start + 1 + hold, n - n1, total - o1)]
        else:
            out.append((first - start + shift, n, total))
            if hold and last == at:
                out.append((at - start + 1, hold, hold))
    return out


def raw_local(entry, local, freeze_at=None):
    """The footage frame shown on video frame ``local`` of the clip."""
    at = 0
    for raw_from, raw_count, count in pieces(entry, freeze_at):
        if count and local < at + count:
            return raw_from + min(raw_count - 1, (local - at) * raw_count // count)
        at += count
    return raw_frames(entry) - 1


def replay_frame(entry, raw, freeze_at=None):
    """The replay frame on footage frame ``raw`` (the hold shows the frame it holds)."""
    start, end = entry["start_frame"], entry["end_frame"]
    hold = freeze_frames(entry.get("camera"))
    if not hold:
        return start + raw
    at = freeze_at if freeze_at is not None and start <= freeze_at <= end else end
    if raw <= at - start:
        return start + raw
    return at if raw <= at - start + hold else start + raw - hold


def video_local(entry, frame, freeze_at=None):
    """The first video frame of the clip that shows replay frame ``frame`` (or a later one)."""
    start = entry["start_frame"]
    hold = freeze_frames(entry.get("camera"))
    at = freeze_at if hold and freeze_at is not None and start <= freeze_at <= entry["end_frame"] \
        else entry["end_frame"]
    raw = frame - start + (hold if hold and frame > at else 0)
    out = 0
    for raw_from, raw_count, count in pieces(entry, freeze_at):
        if raw < raw_from + raw_count and count:
            first = -(-max(0, raw - raw_from) * count // raw_count)
            if first < count:
                return out + first
            # skipped (faster than 1x) past this piece's last video frame: the next piece shows a later one
        out += count
    return max(0, out - 1)


def clip_timing(clip):
    """A clip's speed and its options about time, as the timeline keeps them (defaults left out). Raises
    ValueError for a value out of range; a beat sync's warp that no longer fits the clip is dropped."""
    out = {}
    if clip.get("recorder") == "unlocked":
        out["recorder"] = "unlocked"
    speed = clip.get("speed")
    if speed is not None:
        if type(speed) not in (int, float) or not math.isfinite(speed) or not SPEED_MIN <= speed <= SPEED_MAX:
            raise ValueError(f"speed must be a number from {SPEED_MIN} to {SPEED_MAX}")
        if round(speed, 3) != 1:
            out["speed"] = round(speed, 3)
    cut = clip.get("cut_after_hit")
    if cut is not None:
        if type(cut) is not int or not CUT_AFTER_MIN <= cut <= CUT_AFTER_MAX:
            raise ValueError(f"cut_after_hit must be a whole number of frames from {CUT_AFTER_MIN} "
                             f"to {CUT_AFTER_MAX}")
        out["cut_after_hit"] = cut
    effects = clip.get("effects")
    if effects is not None:
        if effects not in EFFECTS:
            raise ValueError(f"effects must be one of {', '.join(EFFECTS)}")
        out["effects"] = effects
    warp = clip.get("warp")
    if isinstance(warp, list) and 0 < len(warp) <= WARP_POINTS:
        points, previous = [], None
        for point in warp:
            if not (isinstance(point, (list, tuple)) and len(point) == 2):
                break
            frame, nudge = point
            if (type(frame) is not int or not clip["start_frame"] <= frame <= clip["end_frame"]
                    or type(nudge) not in (int, float) or not WARP_MIN <= nudge <= WARP_MAX
                    or (previous is not None and frame <= previous)):
                break
            points.append([frame, round(float(nudge), 3)])
            previous = frame
        else:
            # nudges of 1 are kept: each starts a run of its own, which the sync counted on (beat_sync.py)
            out["warp"] = points
    return out


def project_options(value):
    """The project's impact effects default and its beat sync, stored only when on."""
    value = value if isinstance(value, dict) else {}
    out = {}
    effects = value.get("effects", "off")
    if effects not in EFFECTS:
        raise ValueError(f"effects must be one of {', '.join(EFFECTS)}")
    if effects != "off":
        out["effects"] = effects
    if value.get("beat_sync") is True:
        out["beat_sync"] = True
    return out


def clip_effects(entry, project_effects="off"):
    """The impact effects a clip renders with: its own, else the project's."""
    own = entry.get("effects")
    return own if own in EFFECTS else (project_effects if project_effects in EFFECTS else "off")


def style_settings(value):
    """The project's camera style for clips without a camera of their own
    (camera.py): stored only when it is not the game's camera."""
    style = camera_style(value)
    return {} if style == "game" else {"camera_style": style}


def music_settings(value):
    if not isinstance(value, dict):
        raise ValueError("music settings must be an object")
    result = {}
    for key, default, maximum in (("offset", 0, 7 * 86400), ("volume", 100, 100),
                                  ("fade_out", 0, 7 * 86400)):
        number = value.get(key, default)
        if type(number) not in (int, float) or not 0 <= number <= maximum:
            raise ValueError(f"invalid music {key}")
        result[key] = number
    return result


def audio_filter(stream, music, frames):
    duration = frames / FPS
    fade = min(music["fade_out"], duration)
    # Use a silent track of the exact sample count as the mix clock, including
    # when the song is shorter or the offset is past the end of the song.
    filters = (
        f"anullsrc=r=48000:cl=stereo,atrim=end_sample={frames * 800}[silence];"
        f"[{stream}]atrim=start={music['offset']:.9f},asetpts=PTS-STARTPTS,"
        f"aformat=sample_rates=48000:channel_layouts=stereo,"
        f"volume={music['volume'] / 100}[song];"
        "[silence][song]amix=inputs=2:duration=first:normalize=0")
    if fade:
        filters += f",afade=t=out:st={duration - fade:.9f}:d={fade:.9f}"
    return filters + "[aout]"


def normalize_clips(clips, source_end):
    if not isinstance(clips, list):
        raise ValueError("clips must be a list")
    result = []
    seen = set()
    for clip in clips:
        if not isinstance(clip, dict):
            raise ValueError("invalid clip")
        key, game_id = clip.get("id"), clip.get("game_id")
        start, end = clip.get("start_frame"), clip.get("end_frame")
        if not isinstance(key, str) or not 1 <= len(key) <= 80 or key in seen:
            raise ValueError("each clip needs a unique ID")
        if type(game_id) is not int or not 0 < game_id < 2**53:
            raise ValueError("invalid replay ID")
        if (type(start) is not int or type(end) is not int
                or not FIRST_FRAME <= start <= end <= 2**31 - 1):
            raise ValueError("invalid replay frame range")
        hint = clip.get("source_end")
        if type(hint) is not int or not end <= hint <= 2**31 - 1:
            hint = end
        last = source_end(game_id, hint)
        if end > last:
            raise ValueError(f"clip ends after replay {game_id}'s last frame ({last})")
        name = clip.get("name")
        from .transitions import clip_transition  # the kinds, their length and a custom expression
        transition, transition_extra = clip_transition(clip)
        seen.add(key)
        entry = {"id": key, "game_id": game_id, "start_frame": start,
                 "end_frame": end, "source_end": last,
                 "name": name.strip()[:120] if isinstance(name, str) and name.strip()
                 else f"Replay {game_id}", "transition": transition,
                 "camera": camera_settings(clip.get("camera")) or []}
        entry.update(transition_extra)
        entry.update(clip_timing(clip))
        look = clip_look(clip.get("look"))
        if look:
            entry["look"] = look
        result.append(entry)
    return result


# ------------------------------------------------------------------- looks
#
# What a real render dresses a clip in: Vault skins per character and a Vault
# stage skin, the vocabulary of the Combos tab's playlist watch
# (watch-mods/playlist-start: a character id -> a skin id, a stage id -> a
# variant id). The project holds the defaults; a clip may override any of them.
# The light preview cannot show either: it draws outlines in port colors.

_MAX_PICK = 200


def _pick_id(value, *, allow_vanilla):
    """A skin or variant id, '' for an explicit Vanilla, or None to drop."""
    if not isinstance(value, str) or len(value) > _MAX_PICK:
        return None
    value = value.strip()
    if not value:
        return "" if allow_vanilla else None
    return value


def _char_key(key):
    try:
        number = int(key)
    except (TypeError, ValueError):
        return None
    return str(number) if 0 <= number < 64 and str(number) == str(key).strip() else None


def look_settings(value):
    """The project's default look: ``{"characters": {"<char id>": skin id},
    "stages": {"<stage id>": variant id}}``. A missing or empty pick is Vanilla."""
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError("skins must be an object")
    out = {"characters": {}, "stages": {}}
    for field, limit in (("characters", 64), ("stages", 1024)):
        picks = value.get(field) or {}
        if not isinstance(picks, dict) or len(picks) > limit:
            raise ValueError(f"invalid {field} skins")
        for key, pick in picks.items():
            number = _char_key(key) if field == "characters" else (
                str(int(key)) if str(key).strip().isdigit() and int(key) < 4096 else None)
            pick = _pick_id(pick, allow_vanilla=False)
            if number is not None and pick:
                out[field][number] = pick
    return out


def clip_look(value):
    """A clip's overrides: ``{"characters": {"<char id>": skin id or ''},
    "stage": variant id or ''}``, where '' is an explicit Vanilla and a missing
    key inherits the project's default. Returns {} for nothing to override."""
    if not isinstance(value, dict):
        return {}
    out = {}
    chars = value.get("characters")
    if isinstance(chars, dict):
        picked = {}
        for key, pick in list(chars.items())[:64]:
            number, pick = _char_key(key), _pick_id(pick, allow_vanilla=True)
            if number is not None and pick is not None:
                picked[number] = pick
        if picked:
            out["characters"] = picked
    if "stage" in value:
        stage = _pick_id(value.get("stage"), allow_vanilla=True)
        if stage is not None:
            out["stage"] = stage
    return out


def effective_look(project_look, entry_look, characters, stage):
    """The skins one clip renders with: its overrides over the project's
    defaults, for the characters and the stage of its replay only. Vanilla
    picks are left out, so an undressed clip's look is {}."""
    project_look = project_look or {}
    entry_look = entry_look or {}
    defaults = project_look.get("characters") or {}
    overrides = entry_look.get("characters") or {}
    chars = {}
    for cid in sorted({int(c) for c in characters if c is not None}):
        key = str(cid)
        pick = overrides[key] if key in overrides else defaults.get(key, "")
        if pick:
            chars[key] = pick
    if "stage" in entry_look:
        stage_pick = entry_look["stage"]
    else:
        stage_pick = (project_look.get("stages") or {}).get(str(stage), "")
    look = {}
    if chars:
        look["characters"] = chars
    if stage_pick:
        look["stage"] = stage_pick
    return look
