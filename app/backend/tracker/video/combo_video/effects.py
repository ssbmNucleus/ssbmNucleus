"""What the final render does to a clip's footage between its cut and the transitions: its speed and its impact
effects, as ffmpeg filters in the one assembly pass (assemble.py).

Speed (timeline.py): each video frame shows the footage frame timeline.raw_local names. In ffmpeg that is three
filters: ``setpts`` gives each footage frame the first video frame that shows it, ``select`` drops the frames no
video frame shows (faster than 1x), and ``fps`` repeats a frame until the next one's time (slower than 1x). Exact
integers all the way, so the render shows the frames the editor's preview shows.

Impact effects: on each impact (hits.py) a zoom punch, a white flash and a shake, with the decays of the Pichu
video's ``fx()`` (scratch edit.py): zoom 8.5% x strength decaying over 5 frames, a flash of 55% decaying over 2.6,
a shake of 14 px swinging at 1.9 rad a frame. ``strong`` is those strengths (the kill punch at 1.0, other big hits
0.45-0.9 by damage); ``subtle`` is half; ``off`` is none. A freeze gets a lighter punch when the game moves again.
In ffmpeg: ``zoompan`` (zoom and shake: it crops inside the zoomed picture, so a shake never shows an edge) and
``eq`` (the flash: brightness up, colour down). The light preview approximates the same numbers on its canvas.
"""
import math

from .camera import freeze_frames
from .timeline import FPS, pieces, plain, video_local

INTENSITY = {"off": 0.0, "subtle": 0.5, "strong": 1.0}
LIFE = 40                          # frames an impact lasts
ZOOM, ZOOM_DECAY = 0.085, 5.0
FLASH, FLASH_DECAY, FLASH_MAX = 0.55, 2.6, 0.85
SHAKE, SHAKE_SWING = 14.0, 1.9
UNFREEZE = 0.6                     # the punch when a freeze lets go
GOLDEN = 2.399963229728653         # the shake's direction turns by this much from one impact frame to the next


def angle(frame):
    return (frame * GOLDEN) % (2 * math.pi)


def events(entry, impacts, intensity, freeze_at=None):
    """The clip's impacts on its own video clock: [(video frame, strength, angle)]."""
    scale = INTENSITY.get(intensity, 0.0)
    if not scale or not impacts:
        return []
    start, end = entry["start_frame"], entry["end_frame"]
    out = []
    for impact in impacts:
        frame = impact["frame"]
        if start <= frame <= end:
            out.append((video_local(entry, frame, freeze_at), round(impact["strength"] * scale, 3), angle(frame)))
    if freeze_frames(entry.get("camera")) and freeze_at is not None and start <= freeze_at < end:
        out.append((video_local(entry, freeze_at + 1, freeze_at), round(UNFREEZE * scale, 3),
                    angle(freeze_at + 1)))
    return sorted(out)


def at(events_, local):
    """(zoom, flash, shake x, shake y) on video frame ``local`` of the clip; what the ffmpeg filters compute."""
    zoom, flash, sx, sy = 1.0, 0.0, 0.0, 0.0
    for frame, strength, ang in events_:
        dt = local - frame
        if 0 <= dt < LIFE:
            zoom += ZOOM * strength * math.exp(-dt / ZOOM_DECAY)
            flash += FLASH * strength * math.exp(-dt / FLASH_DECAY)
            swing = SHAKE * strength * math.exp(-dt / ZOOM_DECAY) * math.cos(dt * SHAKE_SWING)
            sx += swing * math.cos(ang)
            sy += swing * math.sin(ang)
    return zoom, min(FLASH_MAX, flash), sx, sy


def remap_filter(entry, freeze_at=None):
    """The filters that play a clip's footage at its speed (and beat sync), or '' at 1x. Its input is the clip's
    footage (frame k at k / 60 s); its output has exactly timeline.frame_count frames."""
    if plain(entry):
        return ""
    parts = pieces(entry, freeze_at)
    out = sum(count for _f, _r, count in parts)
    # One copy of the last footage frame at the end (tpad) is shown at video frame ``out``: fps then repeats
    # the real last frame up to it (fps holds a frame until the next one's time), and trim drops it.
    pts, used = str(out), "1"
    at_ = out
    for raw_from, raw_count, count in reversed(parts):
        at_ -= count
        if count:
            first = f"ceil((N-{raw_from})*{count}/{raw_count})"
            shown = "1" if count >= raw_count else (
                f"lt(ceil((n-{raw_from})*{count}/{raw_count}),{count})"
                f"*eq(floor(ceil((n-{raw_from})*{count}/{raw_count})*{raw_count}/{count}),n-{raw_from})")
            piece_pts = f"{at_}+{first}"
        else:
            shown, piece_pts = "0", str(at_)
        pts = f"if(lt(N,{raw_from + raw_count}),{piece_pts},{pts})"
        used = f"if(lt(n,{raw_from + raw_count}),{shown},{used})"
    return (f"tpad=stop_mode=clone:stop=1,setpts='({pts})/({FPS}*TB)',select='{used}',fps={FPS},"
            f"trim=end_frame={out},setpts=N/({FPS}*TB),")


def _sum(terms):
    return "+".join(terms) if terms else "0"


def effect_filter(events_, width, height):
    """The zoom punch, shake and flash of a clip's impacts as filters on its video frames ('' without any)."""
    if not events_:
        return ""
    zoom, flash, shake_x, shake_y = [], [], [], []
    for frame, strength, ang in events_:
        live = f"between(in,{frame},{frame + LIFE - 1})"
        lit = f"between(n,{frame},{frame + LIFE - 1})"
        zoom.append(f"if({live},{ZOOM * strength:.5f}*exp(-(in-{frame})/{ZOOM_DECAY}),0)")
        flash.append(f"if({lit},{FLASH * strength:.5f}*exp(-(n-{frame})/{FLASH_DECAY}),0)")
        for terms, part in ((shake_x, math.cos(ang)), (shake_y, math.sin(ang))):
            terms.append(f"if({live},{SHAKE * strength * part:.4f}*exp(-(in-{frame})/{ZOOM_DECAY})"
                         f"*cos((in-{frame})*{SHAKE_SWING}),0)")
    glow = f"min({FLASH_MAX},{_sum(flash)})"
    return (f"zoompan=z='1+{_sum(zoom)}':x='iw/2-iw/zoom/2+({_sum(shake_x)})'"
            f":y='ih/2-ih/zoom/2+({_sum(shake_y)})':d=1:s={width}x{height}:fps={FPS},"
            f"eq=brightness='{glow}':saturation='1-0.8*{glow}':eval=frame,")


def clip_filters(entry, impacts, intensity, freeze_at, width, height, *, at_speed=False):
    """Everything between a clip's footage and the transitions: its speed, then its impact effects."""
    remap = "" if at_speed else remap_filter(entry, freeze_at)
    return remap + effect_filter(events(entry, impacts, intensity, freeze_at), width, height)
