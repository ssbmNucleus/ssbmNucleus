"""Combo Video for the user's own AI over the app's MCP: what the editor's buttons do (docs/dev/APP_MCP.md "Tracker").

Each change runs the editor's own save (``PUT /timelines/<id>``, the route handler in-process), so a timeline the
AI made is checked exactly like one the window saves, and the window's open editor is told
(``mcp_combo_video_changed`` on Socket.IO: it reloads that project, or asks first when it has unsaved changes).
Renders are the editor's: the final render (``/export/start``), "Render this clip" (``/clip-renders``) and the
quick light export, which the window draws (mcp_light.py). ``job_status`` follows any of them and
``combo_video_frames`` shows frames of the result.

Gated with Combo Video: this module sits in the gate's package and randall/mcp/tracker_tools.py imports it only
while the gate is open.
"""
import base64
import math
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from core import jobs
from tracker.mcp import common
from tracker.mcp.common import allowed, char_id, char_name, choice, integer, stage_name, text

from . import assemble, beat_sync, clip_cache, framing, hits, mcp_light, replay_positions, store, transitions
from . import camera as cam
from . import camera_path
from . import timeline as tl
from .timeline import FIRST_FRAME, FPS, frame_count

EVENT_CHANGED = 'mcp_combo_video_changed'
MAX_OPS = 60
MAX_FRAMES_SHOWN = 8
MAX_POSITION_FRAMES = 600
MAX_PREVIEW_FRAMES = 8
WAIT_DEFAULT, WAIT_MAX = 25, 50
KINDS = {assemble.RENDER_KIND: 'real', assemble.CLIP_KIND: 'clip', mcp_light.KIND: 'light'}

_lock = threading.Lock()
_renders = {}           # job id -> {project_id, version, mode, cuts, frames, clip_id}: what frames to look at

_CLIP = {'type': ['string', 'integer'],
         'description': 'A clip on the timeline: its clip_id (a string) or its position (1 = first).'}
_UNITS = (
    'Units: start_frame, end_frame and trims are Slippi REPLAY frames (60 a second; -123 is the first frame of a '
    'replay, 0 is GO). Times in the finished video are VIDEO frames (60 a second, 0 = its first frame) or seconds '
    '(video frame / 60). The song plays from music.offset seconds at video time 0, so song time = offset + video '
    'time.')
_TRANSITION_HELP = (
    'Transitions (the transition INTO a clip, from the one before; the first clip has none): '
    + ', '.join(f'{kind} ({label})' for kind, label in transitions.LABELS.items() if kind != 'custom')
    + '; frames is the whole length in video frames (default 24 = 12 each side of the cut, 2 to 120, at most half '
    'of either clip). A transition never moves a clip or changes the video\'s length: the blend covers the last '
    'half of its frames of the clip before and the first half of the next, each held on its edge frame. custom '
    'takes expr, an ffmpeg xfade expression computing each pixel: values X, Y (pixel), W, H (1280x720), P '
    '(progress: 1 at the start = all of the clip before, 0 at the end = all of the next), PLANE (0 green, 1 blue, '
    '2 red), A and B (this pixel of the clip before / the next, 0-255), PI, E, PHI; functions a0(x,y)..a3, '
    'b0(x,y)..b3 (a pixel anywhere in a plane of either frame: a0 green, a1 blue, a2 red) and sin cos tan atan '
    'atan2 exp log abs sqrt floor ceil round mod min max clip lerp if ifnot between eq gt gte lt lte not pow '
    'hypot sgn gauss squish. Example wipe from the right: if(gt(X,W*P),B,A). At most 400 characters of letters, '
    'digits, spaces and . + - * / ^ ( ) , ; no loops (while, root, taylor), no st/ld/print/random. The editor '
    'previews only cut and fade; the exports draw them all.')
_AIM_HELP = (
    'The picture: the real render shows the game\'s 642x528 picture (1.216:1), pillarboxed in the 4:3 clip and the '
    '1280x720 video. Picture units run -1 to 1 across its width and height, x right, y up, 0, 0 the centre. The '
    'camera is a pinhole at the eye looking at x, y (z = 0, the stage\'s plane), no roll; fov is the vertical '
    'angle and the horizontal half-angle\'s tangent is 1.2173 times the vertical one\'s, so at distance d the '
    'picture is 2 d tan(fov/2) stage units tall and 1.2173 times that wide at the point it looks at. The eye: '
    'x + d cos(pitch) sin(yaw), y + d sin(pitch), z = d cos(pitch) cos(yaw). Positive yaw swings the eye to the '
    'right (+x) of what it looks at, so it looks back left and the stage\'s right side is nearer the lens; '
    'positive pitch raises the eye, looking down. Worked example: {x: 0, y: 20, distance: 140, yaw: 20, pitch: 10, '
    'fov: 34} puts the eye at (47.2, 44.3, 129.6); a point at (30, 20) lands at picture (0.58, -0.04), (-30, 20) at '
    '(-0.50, 0.04), the floor\'s middle (0, 0) at (0, -0.45), and Battlefield\'s ledges (+-68.4, 0) at x 1.43 and '
    '-1.04, out of the picture. The HUD covers: the timer, top centre (x -0.27 to 0.32, y 0.64 to 0.84), and each '
    'player\'s percent display in its port\'s slot along the bottom (centre x -0.71, -0.24, 0.24, 0.71 for ports 1-4, '
    '0.25 either side, y below -0.47). The safe area is x -0.94 to 0.94, y -0.44 to 0.62. combo_video_positions '
    'gives the fighters and the stage, combo_video_preview draws a schematic of a camera, and every edit that sets '
    'or retrims a path answers framing: per clip the solved fits and warnings (frame ranges where a fighter is '
    'outside the picture, under a percent display or the timer, smaller than 6% of the picture\'s height, or the '
    'eye is under the stage\'s floor or the view may pass the backdrop). Warnings never refuse an edit.')
_CAMERA_HELP = (
    'Camera (a clip\'s own view of the game, for the real render; the light export shows only its zoom and pan): '
    'mode "game" (the game\'s own camera), "fixed" (start held for the whole clip) or "move" (eases from start to '
    'end over the clip, smoothstep). A framing is relative to the game camera: '
    + ', '.join(f'{key} {low} to {high} (default {default})' for key, (default, low, high) in cam.LIMITS.items())
    + '; zoom scales the camera distance (below 1 is closer), yaw orbits around what the game looks at '
    '(degrees), pan_x/pan_y move that point and lift raises the eye (stage units). Omitted keys are defaults. '
    'Tracked presets film the clip with a free camera planned from the fighters\' real positions (no start/end): '
    '"follow" (both fighters in frame, distance fitted every frame), "close" (Close on me: weighted to the clip\'s '
    'own player, tighter), "sweep" (follow plus a slow turn around them across the clip), "finisher" (follow, '
    'then after the last hit it moves onto the opponent and pulls back). With a tracked preset, freeze: true '
    f'holds the clip\'s last hit (3 frames after it, or the clip\'s last frame when it has no hit) for '
    f'{cam.FREEZE_FRAMES} more frames while the camera swings around it: the clip gets {cam.FREEZE_FRAMES} '
    'frames longer in the video. port (1-4) picks the clip\'s own player (default: who did the damage). '
    'mode "path" flies a free camera through keyframes (the editor\'s Path; no start/end/freeze/port): keyframes '
    f'is a list of 1 to {camera_path.MAX_KEYFRAMES} objects, each a whole REPLAY frame plus a camera: '
    + ', '.join(f'{key} {low} to {high} (default {default})'
                for key, (default, low, high) in camera_path.LIMITS.items())
    + '. x, y are the point on the stage it looks at (stage units: 0, 0 is the middle of the main floor, y up), '
    'distance is the eye\'s distance from it, yaw orbits left/right and pitch raises the eye (degrees), fov is the '
    'vertical field of view (degrees). Between keyframes every number follows a smooth curve through them '
    '(Catmull-Rom, never overshooting); before the first and after the last the camera holds. One keyframe is a '
    'fixed camera; two ease from one to the other like move. Keyframes may lie outside the clip\'s trim and still '
    'shape the curve; frames must differ. x or y may be "me", "opponent" or "both" (their midpoint) instead of a '
    'number: that number then follows the fighter\'s middle on every frame (read from the replay, so it survives a '
    'retrim); a fit keyframe {frame, fit: "me"|"opponent"|"both", fill, window?, yaw, pitch, fov} says what to frame '
    'instead of x, y and distance: the app solves those so the fighters\' boxes (over window: [first, last] replay '
    'frames, else on the keyframe\'s frame) span fill (0.05-1, default 0.6) of the safe picture area, centred in it, '
    'and answers the solved numbers. ' + _AIM_HELP + ' '
    'mode "default" (or {op: "camera"} with no mode) uses the project\'s camera_style; "game" is the game\'s '
    'camera whatever the style. A tracked or path camera renders in a Dolphin boot of its own that plays the replay '
    'from the start, so a clip late in a long game takes longer, like a fixed or move camera.')
_TIME_HELP = (
    f'Speed: {{op: "speed", clip, speed}} plays a clip at {tl.SPEED_MIN}x to {tl.SPEED_MAX}x (1 = as played; 0.5 '
    'is slow motion: each replay frame shows on two video frames, repeated, not blended). The clip\'s length in '
    'the video changes with it (frames, starts_at_frame...), and so does every later clip\'s place; a freeze\'s '
    'hold is never slowed. No new Dolphin recording is needed: the footage is the same. Cut after the last hit: '
    f'{{op: "cut_after_hit", clip?, after?}} ends a clip {tl.CUT_AFTER_DEFAULT} (or after, {tl.CUT_AFTER_MIN}-'
    f'{tl.CUT_AFTER_MAX}) replay frames after its last real hit (the last move dealing 3% or more; '
    'combo_video_hits shows it), keeping the option on the clip; without clip, every clip that has a hit; '
    '{op: "cut_after_hit", clip, off: true} drops the option (the end stays). Impact effects: {op: "effects", '
    'clip?, intensity} with off, subtle or strong (or "default" on a clip: the project\'s), a zoom punch, white '
    'flash and shake on the clip\'s biggest hits (at most 4: its last hit and the biggest others; the kill '
    'punches hardest); without clip it sets the project\'s default. Beat sync: {op: "beat_sync", on} makes every '
    'save nudge each clip\'s speed between its hits by '
    f'{tl.WARP_MIN}x-{tl.WARP_MAX}x so its hits land on the song\'s beats (combo_video_song) and half beats; '
    'clips then read back with a warp ([[replay frame, nudge], ...]). To sync by hand instead, leave it off and '
    'set speeds from combo_video_hits and combo_video_song.')
_OPS_HELP = (
    'ops, applied in order and saved once: '
    '{op: "add", combo_id | game_id with start_frame and end_frame (replay frames; omit both for the whole '
    'game), lead_in, lead_out (replay frames added before/after, 0-600), name, position (1-based; default the '
    'end), to ("timeline", default, or "bin"), transition, frames, expr, camera: {mode, start, end, keyframes}}; '
    '{op: "remove", clip}; {op: "move", clip, position}; {op: "duplicate", clip}; '
    '{op: "trim", clip, start_frame, end_frame} (replay frames, either; within the replay); '
    '{op: "transition", clip, kind, frames, expr}; {op: "camera", clip, mode, start, end, keyframes, freeze, port}; '
    '{op: "look", clip, characters: {"Fox": "<skin id>"}, stage: "<variant id>"} (this clip\'s skins over the '
    'project\'s: a skin id from search_vault, a stage variant_id from search_vault_stages, "" for vanilla, null to '
    'use the project\'s again; only the real render shows skins); '
    '{op: "project_look", characters: {...}, stages: {"Battlefield": "<variant id>"}} (the defaults for every '
    'clip; null or "" removes one); {op: "camera_style", style} (game, follow, close, sweep or finisher: the '
    'camera of every clip that sets none of its own; Render for real\'s Camera style); {op: "song", song_id | path} (null song_id for none; path: an absolute path to '
    'a .mp3, .wav, .ogg, .m4a or .flac on this computer, copied into Combo Video\'s songs); {op: "music", offset '
    '(seconds into the song at video time 0), volume (0-100), fade_out (seconds at the end)}; {op: "rename", '
    'name}; {op: "speed", clip, speed}; {op: "cut_after_hit", clip?, after?, off?}; {op: "effects", clip?, '
    'intensity}; {op: "beat_sync", on}. clip is a clip_id or a position (1 = first).')


def _obj(properties, required=()):
    return {'type': 'object', 'additionalProperties': False, 'properties': properties,
            **({'required': list(required)} if required else {})}


_FRAMING = _obj({key: {'type': 'number', 'minimum': low, 'maximum': high, 'default': default}
                 for key, (default, low, high) in cam.LIMITS.items()})
_CAMERA_MODES = ['default', 'game', *cam.MODES, cam.PATH, *cam.TRACKED]
_TARGET = {'type': 'string', 'enum': list(camera_path.TARGETS)}


def _key_schema(key, default, low, high):
    number = {'type': 'number', 'minimum': low, 'maximum': high, 'default': default}
    if key in camera_path.FOLLOWING:
        return {'anyOf': [number, {**_TARGET, 'description': 'Follow this fighter (its middle) on every frame.'}]}
    return number


_KEYFRAMES = {'type': 'array', 'minItems': 1, 'maxItems': camera_path.MAX_KEYFRAMES,
              'description': 'Path only: the keyframes, each at a replay frame.',
              'items': _obj({'frame': {'type': 'integer', 'minimum': FIRST_FRAME, 'description': 'Replay frame.'},
                             **{key: _key_schema(key, *limits) for key, limits in camera_path.LIMITS.items()},
                             'fit': {**_TARGET, 'description': 'Frame these fighters: x, y and distance are solved.'},
                             'fill': {'type': 'number', 'minimum': camera_path.FILL[1], 'maximum': camera_path.FILL[2],
                                      'default': camera_path.FILL[0],
                                      'description': 'With fit: the share of the safe picture they span.'},
                             'window': {'type': 'array', 'minItems': 2, 'maxItems': 2, 'items': {'type': 'integer'},
                                        'description': 'With fit: [first, last] replay frames to frame them over.'}},
                            ['frame'])}
_CAMERA = _obj({'mode': {'type': 'string', 'enum': _CAMERA_MODES}, 'start': _FRAMING, 'end': _FRAMING,
                'keyframes': _KEYFRAMES,
                'freeze': {'type': 'boolean', 'description': 'Tracked presets only: freeze on the last hit.'},
                'port': {'type': 'integer', 'minimum': 1, 'maximum': 4,
                         'description': "Tracked presets only: the clip's own player."}},
               ['mode'])
_OP = {'type': 'object', 'additionalProperties': False, 'required': ['op'], 'properties': {
    'op': {'type': 'string', 'enum': ['add', 'remove', 'move', 'duplicate', 'trim', 'transition', 'camera', 'look',
                                      'project_look', 'camera_style', 'song', 'music', 'rename', 'speed',
                                      'cut_after_hit', 'effects', 'beat_sync']},
    'clip': _CLIP,
    'combo_id': {'type': 'integer', 'minimum': 1},
    'game_id': {'type': 'integer', 'minimum': 1},
    'start_frame': {'type': 'integer', 'minimum': FIRST_FRAME, 'description': 'Replay frame.'},
    'end_frame': {'type': 'integer', 'minimum': FIRST_FRAME, 'description': 'Replay frame, inclusive.'},
    'lead_in': {'type': 'integer', 'minimum': 0, 'maximum': 600, 'description': 'Replay frames.'},
    'lead_out': {'type': 'integer', 'minimum': 0, 'maximum': 600, 'description': 'Replay frames.'},
    'name': {'type': 'string', 'maxLength': 120},
    'position': {'type': 'integer', 'minimum': 1},
    'to': {'type': 'string', 'enum': ['timeline', 'bin']},
    'from': {'type': 'string', 'enum': ['timeline', 'bin']},
    'kind': {'type': 'string', 'enum': list(transitions.KINDS), 'description': 'The transition into the clip.'},
    'transition': {'type': 'string', 'enum': list(transitions.KINDS)},
    'frames': {'type': 'integer', 'minimum': transitions.MIN_FRAMES, 'maximum': transitions.MAX_FRAMES,
               'description': 'Transition length in video frames.'},
    'expr': {'type': 'string', 'maxLength': transitions.EXPR_MAX},
    'camera': _CAMERA,
    'mode': _CAMERA['properties']['mode'], 'start': _FRAMING, 'end': _FRAMING, 'keyframes': _KEYFRAMES,
    'freeze': _CAMERA['properties']['freeze'], 'port': _CAMERA['properties']['port'],
    'style': {'type': 'string', 'enum': ['game', *cam.TRACKED],
              'description': 'The project\'s camera style for clips without a camera of their own.'},
    'characters': {'type': 'object', 'description': 'Character name -> skin id ("" vanilla, null: the default).'},
    'stage': {'type': ['string', 'null']},
    'stages': {'type': 'object', 'description': 'Stage name -> stage variant id (null or "" removes one).'},
    'song_id': {'type': ['integer', 'null']},
    'path': {'type': 'string', 'description': 'An absolute path to an audio file on this computer.'},
    'offset': {'type': 'number', 'minimum': 0, 'description': 'Seconds into the song at video time 0.'},
    'volume': {'type': 'number', 'minimum': 0, 'maximum': 100},
    'fade_out': {'type': 'number', 'minimum': 0, 'description': 'Seconds of fade at the end.'},
    'speed': {'type': 'number', 'minimum': tl.SPEED_MIN, 'maximum': tl.SPEED_MAX,
              'description': 'Clip speed (1 = as played, 0.5 = half speed).'},
    'after': {'type': 'integer', 'minimum': tl.CUT_AFTER_MIN, 'maximum': tl.CUT_AFTER_MAX,
              'description': f'Replay frames kept after the last hit (default {tl.CUT_AFTER_DEFAULT}).'},
    'off': {'type': 'boolean', 'description': 'cut_after_hit: drop the option from the clip.'},
    'intensity': {'type': 'string', 'enum': [*tl.EFFECTS, 'default'],
                  'description': 'Impact effects: off, subtle, strong; "default" (a clip) uses the project\'s.'},
    'on': {'type': 'boolean', 'description': 'beat_sync: on or off.'},
}}
_PROJECT = {'type': 'integer', 'minimum': 1, 'description': 'A project_id from combo_video_projects.'}
TOOLS = [
    {'name': 'combo_video_projects',
     'description': (
         "The Combo Video editor's saved projects (project_id, name, clip count, length in seconds) and songs "
         '(song_id, length in seconds), and the transitions a timeline can use. The editor cuts replay moments '
         'into one video with a song: clips come from tracker_combos (combo_id), tracker_moments or any game\'s '
         'replay frames (tracker_games). It has no titles or text overlays. Reads only.'),
     'inputSchema': _obj({}),
     'annotations': {'title': 'Combo Video projects', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'combo_video_project',
     'description': (
         'One Combo Video project as the editor holds it, with its exact timing: version, song (with its length) '
         'and music, the project\'s skins, and every clip in order: clip_id, position, name, game_id, start_frame '
         'and end_frame in the replay and the replay\'s last frame, then where it sits in the video '
         '(starts_at_frame and ends_at_frame in video frames, inclusive; starts_at_seconds and ends_at_seconds, '
         'the end being when the next clip starts), frames and seconds, its speed, the transition into it, its '
         'camera, its impact effects, cut_after_hit and beat-sync warp when set, its skins, its replay\'s players '
         'and stage, and its footage (rendered, stale, failed, light or missing). The song carries its tempo and '
         'beat count (combo_video_song has the beats). '
         'Then the clip bin, total_frames and seconds, and each transition\'s place in the video (the cut and the '
         'frames and seconds its blend covers). ' + _UNITS + ' Reads only.'),
     'inputSchema': _obj({'project_id': _PROJECT}, ['project_id']),
     'annotations': {'title': 'Combo Video project', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'combo_video_hits',
     'description': (
         'The hits in a project\'s clips, read from their replays, to choose cuts, speeds and sync well: for each '
         'clip (or one: clip) the player and the opponent (port, character), every move that hit the opponent '
         '(frame = replay frame of its last damage, damage in percent, move: its name such as fair or up-B; '
         'multi-hits are one move), the last hit (the last move dealing 3% or more: what cut_after_hit cuts after '
         'and a freeze holds), whether it killed (death_frame) and the kill: the blast zone the opponent crossed '
         '(direction top, left, right or bottom), blast_frame (the replay frame it crossed, its first dead frame) '
         'and the move, the impacts (the hits impact effects and beat sync use, with their strength), and '
         'where each hit lands in the finished video (video_frame, seconds) at the clip\'s current speed. '
         + _UNITS + ' Reads only.'),
     'inputSchema': _obj({'project_id': _PROJECT, 'clip': _CLIP}, ['project_id']),
     'annotations': {'title': 'Combo Video hits', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'combo_video_song',
     'description': (
         'A Combo Video song\'s beats (song_id from combo_video_projects), found once when the song was added: '
         'tempo (beats a minute), seconds, and the beat times in seconds into the song (from_seconds/to_seconds '
         'pick a window; at most 600 beats an answer). With project_id, also each beat on that project\'s video '
         'clock (video_frame = (beat - music.offset) x 60), to line hits up with (combo_video_hits gives where '
         'they land). Reads only.'),
     'inputSchema': _obj({'song_id': {'type': 'integer', 'minimum': 1}, 'project_id': _PROJECT,
                          'from_seconds': {'type': 'number', 'minimum': 0},
                          'to_seconds': {'type': 'number', 'minimum': 0}}, ['song_id']),
     'annotations': {'title': 'Combo Video song beats', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'combo_video_edit',
     'description': (
         'Make or change a Combo Video project, as the editor\'s buttons do, in one save: without project_id it '
         'makes a new project (name needed). ' + _OPS_HELP + ' ' + _TIME_HELP + ' ' + _TRANSITION_HELP + ' '
         + _CAMERA_HELP + ' '
         + _UNITS + ' Pass base_version (the version you read) to be refused if the project changed since, for '
         'example in the window. A refused op saves nothing (a song file copied in by an earlier op stays in the '
         'songs). The open editor in Nucleus shows the change. The answer is the project as saved, with its '
         'timing (as combo_video_project) and warnings (a skin that cannot be found, a replay that is gone). No '
         'video is made until combo_video_render.'),
     'inputSchema': _obj({'project_id': _PROJECT,
                          'name': {'type': 'string', 'maxLength': 120,
                                   'description': 'For a new project: its name (or a new name).'},
                          'base_version': {'type': 'integer', 'minimum': 1},
                          'ops': {'type': 'array', 'maxItems': MAX_OPS, 'items': _OP,
                                  'description': 'The changes, in order (see the description).'}}),
     'annotations': {'title': 'Edit Combo Video', 'readOnlyHint': False, 'destructiveHint': False,
                     'openWorldHint': False}},
    {'name': 'combo_video_add_song',
     'description': (
         "Add a song from this computer to Combo Video's songs (the editor's Upload song): path is an absolute path "
         'to a .mp3, .wav, .ogg, .m4a or .flac file, copied in; the original is not changed. Answers its song_id '
         'and length in seconds; combo_video_edit {op: "song", song_id} puts it on a project (or pass the path '
         'there directly).'),
     'inputSchema': _obj({'path': {'type': 'string'}, 'name': {'type': 'string', 'maxLength': 120}}, ['path']),
     'annotations': {'title': 'Add Combo Video song', 'readOnlyHint': False, 'destructiveHint': False,
                     'openWorldHint': False}},
    {'name': 'combo_video_render',
     'description': (
         'Make the video of a saved project, as the editor\'s export buttons do, and answer a job_id at once: call '
         'job_status with it (it waits up to 50 s a call) until done (its output is the file), then '
         'combo_video_frames to look at it. mode "light" (default) is the editor\'s Quick export: Watch Lite '
         'drawings of the players (real footage for clips rendered on their own), the song and every '
         'transition; the Nucleus window draws it (any page; Nucleus must be open), usually in under a minute. '
         'mode "real" is Render for real: Slippi Dolphin records every clip with its skins and camera (needs the '
         'Melee ISO set in Slippi Launcher; minutes per clip; Dolphin windows may open), then assembles the '
         'video; no window needed. mode "clip" renders one clip (clip) for real and keeps it with the project, '
         'so later exports reuse it. The finished file is in the Tracker\'s recordings folder. Only one of each '
         'runs at a time.'),
     'inputSchema': _obj({'project_id': _PROJECT, 'mode': {'type': 'string', 'enum': ['light', 'real', 'clip']},
                          'clip': _CLIP}, ['project_id']),
     'annotations': {'title': 'Render Combo Video', 'readOnlyHint': False, 'destructiveHint': False,
                     'openWorldHint': False}},
    {'name': 'combo_video_frames',
     'description': (
         'Pictures of a finished Combo Video render (job_id from combo_video_render), to check it, e.g. its sync '
         'with the song: seconds (times in the video, at most '
         f'{MAX_FRAMES_SHOWN}) or frames (video frames, 60 a second, 0 = the first); by default the first, middle '
         'and last frame of every transition (four frames through the video when it has none). Each picture is '
         'labelled with its video frame and second. width 320-1280 (default 640). Reads only.'),
     'inputSchema': _obj({'job_id': {'type': 'string'},
                          'seconds': {'type': 'array', 'maxItems': MAX_FRAMES_SHOWN,
                                      'items': {'type': 'number', 'minimum': 0}},
                          'frames': {'type': 'array', 'maxItems': MAX_FRAMES_SHOWN,
                                     'items': {'type': 'integer', 'minimum': 0}},
                          'width': {'type': 'integer', 'minimum': 320, 'maximum': 1280}}, ['job_id']),
     'annotations': {'title': 'Combo Video frames', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'combo_video_positions',
     'description': (
         'Where everything is in a replay, to aim a Path camera: for a clip (project_id and clip: its trim, its '
         '"me" and "opponent") or any game (game_id with start_frame and end_frame), per fighter one list per '
         'field over the frames asked (every step-th replay frame, default 1, or frames: a list): x, y (its feet, '
         'stage units), facing (1 right, -1 left), alive, airborne, action (the game\'s action state name; '
         'specials are Special<n>) and percent, plus its port, role (me/opponent), character and box size '
         f'(height and width, stage units). Once per answer the stage: its collision lines, main floor, platforms, '
         f'blast zones and the game camera\'s bounds (legal stages; others say so). At most '
         f'{MAX_POSITION_FRAMES} frames an answer: ask a step. ' + _UNITS + ' Reads only.'),
     'inputSchema': _obj({'project_id': _PROJECT, 'clip': _CLIP, 'game_id': {'type': 'integer', 'minimum': 1},
                          'start_frame': {'type': 'integer', 'minimum': FIRST_FRAME, 'description': 'Replay frame.'},
                          'end_frame': {'type': 'integer', 'minimum': FIRST_FRAME, 'description': 'Replay frame.'},
                          'step': {'type': 'integer', 'minimum': 1, 'maximum': 120},
                          'frames': {'type': 'array', 'maxItems': MAX_POSITION_FRAMES,
                                     'items': {'type': 'integer', 'minimum': FIRST_FRAME}}}),
     'annotations': {'title': 'Combo Video positions', 'readOnlyHint': True, 'openWorldHint': False}},
    {'name': 'combo_video_preview',
     'description': (
         'A schematic picture of a clip\'s Path camera, without Dolphin: for each replay frame asked (frames, at '
         f'most {MAX_PREVIEW_FRAMES}; or count frames spread over the clip, default 4) the real picture\'s shape '
         'with the stage\'s lines (floors and platforms cyan, the rest grey), the blast zones (red) and the game '
         'camera\'s bounds (olive) projected through the camera, each fighter as a box of its size in its port\'s '
         'colour (P1 red, P2 blue, P3 yellow, P4 green) with a nose on the side it faces, the HUD\'s areas shaded '
         'and the safe area dashed. camera ({mode: "path", keyframes}, as in combo_video_edit) previews a path '
         'before setting it; without it, the clip\'s own path. Answers the picture (PNG), each frame\'s camera and '
         'fighter boxes in picture units, the solved fits and the framing warnings over the clip. A wireframe of '
         'the same projection the render uses: no models, no backdrop. width 240-640 (default 400) per frame. '
         + _AIM_HELP + ' Reads only.'),
     'inputSchema': _obj({'project_id': _PROJECT, 'clip': _CLIP, 'camera': _CAMERA,
                          'frames': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PREVIEW_FRAMES,
                                     'items': {'type': 'integer', 'minimum': FIRST_FRAME}},
                          'count': {'type': 'integer', 'minimum': 1, 'maximum': MAX_PREVIEW_FRAMES},
                          'width': {'type': 'integer', 'minimum': 240, 'maximum': 640}}, ['project_id', 'clip']),
     'annotations': {'title': 'Combo Video camera preview', 'readOnlyHint': True, 'openWorldHint': False}},
]
NAMES = frozenset(tool['name'] for tool in TOOLS)
READ_ONLY = frozenset(tool['name'] for tool in TOOLS if tool['annotations']['readOnlyHint'])
INSTRUCTIONS = ('Combo Video (montages of replay moments): combo_video_projects, combo_video_project (exact timing in '
                'video frames and seconds), combo_video_hits and combo_video_song (hit frames, kills, beats), '
                'combo_video_edit (clips from any replay frames, trims, order, speed, cut after the last hit, '
                'impact effects, beat sync, transitions including custom ffmpeg xfade expressions, camera, skins, '
                'song from a file), '
                'combo_video_render then job_status, and combo_video_frames to look at the result at given times. '
                'To aim a Path camera: combo_video_positions (fighters and stage), fit and follow keyframes, the '
                'framing warnings every path edit answers, and combo_video_preview (a schematic picture).')


# ------------------------------------------------------------------ reading

def _stored(project_id):
    if type(project_id) is not int or project_id < 1:
        raise ValueError('project_id must be a project_id from combo_video_projects.')
    stored = store.get_timeline(project_id)
    if stored is None:
        raise ValueError(f'No Combo Video project {project_id}. combo_video_projects lists them.')
    return stored


def _games(game_ids):
    if not game_ids:
        return {}
    from tracker.store import indexer
    import json
    conn = indexer.connect()
    try:
        marks = ','.join('?' for _ in game_ids)
        rows = conn.execute(f'SELECT id, stage, last_frame, players, start_at FROM games '
                            f'WHERE parse_ok=1 AND id IN ({marks})', list(game_ids)).fetchall()
    finally:
        conn.close()
    return {r['id']: {'stage': r['stage'], 'last_frame': r['last_frame'], 'date': r['start_at'],
                      'players': json.loads(r['players']) if r['players'] else []} for r in rows}


def _named_look(look):
    out = {}
    if look.get('characters'):
        out['characters'] = {char_name(int(k)): v for k, v in look['characters'].items()}
    if 'stage' in look:
        out['stage'] = look['stage']
    if look.get('stages'):
        out['stages'] = {stage_name(int(k)): v for k, v in look['stages'].items()}
    return out


_durations = {}


def _song_seconds(song):
    """A song's length in seconds (ffmpeg reads it once), or None."""
    if not song:
        return None
    key = (song['id'], song['ext'])
    if key not in _durations:
        import re
        from core.config import get_subprocess_args
        from core.media_tools import get_ffmpeg
        seconds, ffmpeg = None, get_ffmpeg()
        path = store.song_path(song['id'], song['ext'])
        if ffmpeg and path.is_file():
            try:
                proc = subprocess.run([ffmpeg, '-nostdin', '-hide_banner', '-i', str(path)], capture_output=True,
                                      timeout=30, stdin=subprocess.DEVNULL, **get_subprocess_args())
                found = re.search(rb'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', proc.stderr or b'')
                if found:
                    h, m, sec = found.groups()
                    seconds = round(int(h) * 3600 + int(m) * 60 + float(sec), 3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        _durations[key] = seconds
    return _durations[key]


def _camera_view(entry, style='game'):
    """A clip's camera as the AI reads it: its own, or the project's style."""
    settings = cam.camera_settings(entry.get('camera'))
    if settings is None:
        return {'mode': 'default', 'renders_with': cam.camera_style(style)}
    out = dict(settings)
    if out.get('freeze'):
        out['freeze_frames'] = cam.FREEZE_FRAMES
    return out


def _transition(entry):
    kind = entry.get('transition', 'cut')
    out = {'kind': kind, 'label': transitions.LABELS.get(kind, kind)}
    if kind != 'cut':
        out['frames'] = entry.get('transition_frames') or transitions.DEFAULT_FRAMES
    if entry.get('transition_expr'):
        out['expr'] = entry['transition_expr']
    return out


def view(stored):
    """A project as the AI reads it."""
    timeline = stored['timeline']
    entries, held = timeline.get('entries') or [], timeline.get('bin') or []
    games = _games({e['game_id'] for e in entries + held})
    try:
        footage = clip_cache.status(stored['id'], {'entries': entries, 'look': timeline.get('look'),
                                                   'camera_style': timeline.get('camera_style')})['clips']
    except Exception:  # noqa: BLE001 - the timeline still reads without footage states
        footage = {}
    clips, at = [], 0
    for i, entry in enumerate(entries):
        frames = frame_count(entry)
        game = games.get(entry['game_id'])
        clip = {'position': i + 1, 'clip_id': entry['id'], 'name': entry['name'], 'game_id': entry['game_id'],
                'start_frame': entry['start_frame'], 'end_frame': entry['end_frame'],
                'replay_last_frame': entry.get('source_end'), 'frames': frames, 'seconds': round(frames / FPS, 2),
                'starts_at_frame': at, 'ends_at_frame': at + frames - 1,
                'starts_at_seconds': round(at / FPS, 3), 'ends_at_seconds': round((at + frames) / FPS, 3),
                'speed': tl.clip_speed(entry),
                'transition_in': _transition(entry) if i else None,
                'camera': _camera_view(entry, timeline.get('camera_style')),
                'effects': entry.get('effects') or {'mode': 'default',
                                                    'renders_with': timeline.get('effects') or 'off'},
                'cut_after_hit': entry.get('cut_after_hit'),
                'beat_sync_warp': entry.get('warp'),
                'look': _named_look(entry.get('look') or {}) or None,
                'footage': (footage.get(entry['id']) or {}).get('state')}
        if game:
            clip['stage'] = stage_name(game['stage'])
            clip['players'] = [{'character': char_name(p.get('character')), 'tag': p.get('name'),
                                'code': p.get('code')} for p in game['players']]
        else:
            clip['missing'] = 'The replay is no longer in the Tracker.'
        clips.append({k: v for k, v in clip.items() if v is not None})
        at += frames
    song = store.get_song(stored['song_id']) if stored.get('song_id') else None
    cuts = []
    for cut in transitions.cuts(entries):
        where, first, last = cut['at'], cut['at'] - cut['before'], cut['at'] + cut['after'] - 1
        cuts.append({'clip': cut['clip'], 'kind': cut['kind'], 'label': cut['label'],
                     'cut_frame': where, 'cut_seconds': round(where / FPS, 3),
                     'blend_from_frame': first, 'blend_to_frame': last,
                     'blend_from_seconds': round(first / FPS, 3), 'blend_to_seconds': round((last + 1) / FPS, 3)})
    music = timeline.get('music') or {}
    return {'project_id': stored['id'], 'name': stored.get('name'), 'version': stored['version'],
            'song': _song_view(song) if song else None,
            'music': music, 'look': _named_look(timeline.get('look') or {}),
            'camera_style': cam.camera_style(timeline.get('camera_style')),
            'effects': timeline.get('effects') or 'off', 'beat_sync': bool(timeline.get('beat_sync')),
            'total_frames': at, 'seconds': round(at / FPS, 3), 'clips': clips,
            'bin': [{'clip_id': e['id'], 'name': e['name'], 'game_id': e['game_id'], 'start_frame': e['start_frame'],
                     'end_frame': e['end_frame']} for e in held],
            'transitions': cuts,
            'timing': ('Video frames at 60 a second; a clip fills starts_at_frame..ends_at_frame and the next starts '
                       'at ends_at_seconds. Transitions move nothing: a blend covers blend_from..blend_to around the '
                       f"cut. The song plays from {music.get('offset', 0)} s at video time 0.")}


def _song_view(song):
    out = {'song_id': song['id'], 'name': song['name'], 'seconds': _song_seconds(song)}
    analysis = store.song_analysis(song)
    if analysis:
        out.update(tempo=analysis.get('tempo'), beats=len(analysis.get('beats') or []),
                   first_beat_seconds=(analysis.get('beats') or [None])[0])
    return out


def projects(arguments):
    allowed(arguments, ())
    listed = []
    for row in store.list_timelines()[:100]:
        stored = store.get_timeline(row['id'])
        entries = (stored or {}).get('timeline', {}).get('entries') or []
        frames = sum(frame_count(e) for e in entries)
        listed.append({'project_id': row['id'], 'name': row['name'], 'clips': len(entries),
                       'seconds': round(frames / FPS, 2), 'updated_at': row['updated_at']})
    return {'projects': listed,
            'songs': [{'song_id': s['id'], 'name': s['name'], 'format': s['ext'].lstrip('.'),
                       'seconds': _song_seconds(s)} for s in store.list_songs()[:200]],
            'transitions': [{'kind': kind, 'label': label} for kind, label in transitions.LABELS.items()],
            'text_overlays': False}


# ------------------------------------------------------------------ editing

def _position(entries, ref, key='clip'):
    if type(ref) is int:
        if 1 <= ref <= len(entries):
            return ref - 1
        raise ValueError(f'{key}: there is no clip at position {ref} (the timeline has {len(entries)}).')
    if isinstance(ref, str) and ref.strip():
        for i, entry in enumerate(entries):
            if entry['id'] == ref.strip():
                return i
        raise ValueError(f'{key}: no clip with clip_id {ref!r}. combo_video_project lists them.')
    raise ValueError(f'{key} must be a clip_id or a position (1 = first).')


def _insert_at(op, length):
    position = op.get('position')
    if position is None:
        return length
    if type(position) is not int or not 1 <= position <= length + 1:
        raise ValueError(f'position must be from 1 to {length + 1}.')
    return position - 1


def _source(op):
    """What an add op takes from: a combo or a game's frames. -> (game_id, start, end, last frame, name)."""
    from tracker.store import indexer
    import json
    conn = indexer.connect()
    try:
        if op.get('combo_id') is not None:
            if type(op['combo_id']) is not int:
                raise ValueError('combo_id must be a combo_id from tracker_combos.')
            row = conn.execute('SELECT game_id, start_frame, end_frame, character, opp_character FROM combos '
                               'WHERE id=?', (op['combo_id'],)).fetchone()
            if row is None:
                raise ValueError(f"No combo {op['combo_id']}. tracker_combos lists them.")
            game_id, start, end = row['game_id'], row['start_frame'], row['end_frame']
            name = f"{char_name(row['character'])} vs {char_name(row['opp_character'])}"
        elif op.get('game_id') is not None:
            game_id = op['game_id']
            if type(game_id) is not int:
                raise ValueError('game_id must be a game_id from tracker_games.')
            start, end, name = op.get('start_frame'), op.get('end_frame'), None
        else:
            raise ValueError('add needs combo_id (tracker_combos) or game_id (tracker_games).')
        game = conn.execute('SELECT last_frame, players FROM games WHERE id=? AND parse_ok=1', (game_id,)).fetchone()
    finally:
        conn.close()
    if game is None:
        raise ValueError(f'No game {game_id} in the Tracker.')
    last = game['last_frame'] if game['last_frame'] is not None else end
    if name is None:
        players = json.loads(game['players']) if game['players'] else []
        name = ' vs '.join(char_name(p.get('character')) for p in players) or f'Replay {game_id}'
    if start is None and end is None:
        start, end = FIRST_FRAME, last
    if type(start) is not int or type(end) is not int:
        raise ValueError('add with game_id needs start_frame and end_frame (whole Slippi frames), or neither.')
    lead_in = integer(op, 'lead_in', low=0, high=600, default=0)
    lead_out = integer(op, 'lead_out', low=0, high=600, default=0)
    start, end = start - lead_in, end + lead_out
    if last is not None:
        end = min(end, last)
    start = max(FIRST_FRAME, start)
    if not start <= end:
        raise ValueError(f'Frames {start} to {end} are not a range in game {game_id} (it runs {FIRST_FRAME} to {last}).')
    return game_id, start, end, last if last is not None else end, name


def _set_transition(entry, op):
    kind = op.get('kind', op.get('transition'))
    probe = {'transition': kind}
    if op.get('frames') is not None:
        probe['transition_frames'] = op['frames']
    if kind == transitions.CUSTOM:
        if not op.get('expr'):
            raise ValueError('A custom transition needs expr. ' + 'Example: if(gt(X,W*P),B,A).')
        probe['transition_expr'] = op['expr']
    kind, extra = transitions.clip_transition(probe)
    if extra.get('transition_expr'):
        from core.media_tools import get_ffmpeg
        ffmpeg = get_ffmpeg()
        if ffmpeg:
            transitions.ffmpeg_check(extra['transition_expr'], ffmpeg)
    for key in ('transition_frames', 'transition_expr'):
        entry.pop(key, None)
    entry['transition'] = kind
    entry.update(extra)


def _camera(value, key='camera'):
    """A camera from an op, refused (with its range) rather than clamped. -> the stored form ([] = the project's
    camera style)."""
    if not isinstance(value, dict):
        raise ValueError(f'{key} must be an object: {{mode, start, end, keyframes}}.')
    mode = value.get('mode', 'default')
    if mode not in _CAMERA_MODES:
        raise ValueError(f'{key}.mode must be one of {", ".join(_CAMERA_MODES)}.')
    tracked_only = sorted(k for k in ('freeze', 'port') if value.get(k) is not None)
    if mode not in cam.TRACKED and tracked_only:
        raise ValueError(f'{key}: {" and ".join(tracked_only)} go with a tracked preset '
                         f'({", ".join(cam.TRACKED)}), not mode {mode!r}.')
    if mode in ('default', 'game', cam.PATH) or mode in cam.TRACKED:
        framed = sorted(k for k in ('start', 'end') if value.get(k) is not None)
        if framed:
            raise ValueError(f'{key}: mode {mode!r} takes no {" or ".join(framed)} (those are for fixed and move).')
    if mode != cam.PATH and value.get('keyframes') is not None:
        raise ValueError(f'{key}: keyframes go with mode "path", not mode {mode!r}.')
    if mode == 'default':
        return []
    if mode == 'game':
        return {'mode': 'game'}
    if mode == cam.PATH:
        return _path(value.get('keyframes'), key)
    if mode in cam.TRACKED:
        freeze, port = value.get('freeze', False), value.get('port')
        if type(freeze) is not bool:
            raise ValueError(f'{key}.freeze must be true or false.')
        if port is not None and (type(port) is not int or not 1 <= port <= 4):
            raise ValueError(f'{key}.port must be a port from 1 to 4.')
        return cam.camera_settings({'mode': mode, 'freeze': freeze, 'port': port})
    if mode == 'fixed' and value.get('end') is not None:
        raise ValueError(f'{key}: a fixed camera has only start (use mode "move" to go from start to end).')
    framings = {}
    for side in ('start', 'end'):
        framing = value.get(side) or {}
        if not isinstance(framing, dict):
            raise ValueError(f'{key}.{side} must be an object of {", ".join(cam.LIMITS)}.')
        extra = sorted(set(framing) - set(cam.LIMITS))
        if extra:
            raise ValueError(f'{key}.{side}: unknown {", ".join(extra)}; a framing has {", ".join(cam.LIMITS)}.')
        for name, number in framing.items():
            _default, low, high = cam.LIMITS[name]
            if type(number) not in (int, float) or not low <= number <= high:
                raise ValueError(f'{key}.{side}.{name} must be a number from {low} to {high}.')
        framings[side] = framing
    return cam.camera_settings({'mode': mode, **framings}) or []


def _path(keyframes, key='camera'):
    """A path camera's keyframes, refused (with the range) rather than clamped."""
    limit = camera_path.MAX_KEYFRAMES
    if not isinstance(keyframes, list) or not 1 <= len(keyframes) <= limit:
        raise ValueError(f'{key}.keyframes must be a list of 1 to {limit} keyframes: '
                         f'{{frame, {", ".join(camera_path.KEYS)}}}.')
    seen = set()
    for i, item in enumerate(keyframes):
        where = f'{key}.keyframes[{i}]'
        if not isinstance(item, dict):
            raise ValueError(f'{where} must be an object: {{frame, {", ".join(camera_path.KEYS)}}}.')
        extra = sorted(set(item) - {'frame', *camera_path.KEYS, *_FIT_KEYS})
        if extra:
            raise ValueError(f'{where}: unknown {", ".join(extra)}; '
                             f'a keyframe has frame, {", ".join(camera_path.KEYS)} (or fit, fill, window).')
        frame = item.get('frame')
        if type(frame) is not int or frame < FIRST_FRAME:
            raise ValueError(f'{where}.frame must be a whole replay frame, {FIRST_FRAME} or later.')
        if frame in seen:
            raise ValueError(f'{where}: two keyframes at frame {frame}; each needs its own frame.')
        seen.add(frame)
        targets = ' or '.join(f'"{t}"' for t in camera_path.TARGETS)
        for name in camera_path.KEYS:
            if name in item:
                _default, low, high = camera_path.LIMITS[name]
                if name in camera_path.FOLLOWING and isinstance(item[name], str):
                    if item[name] not in camera_path.TARGETS:
                        raise ValueError(f'{where}.{name} must be a number from {low} to {high} or {targets}.')
                elif type(item[name]) not in (int, float) or not low <= item[name] <= high:
                    raise ValueError(f'{where}.{name} must be a number from {low} to {high}'
                                     + (f' or {targets}.' if name in camera_path.FOLLOWING else '.'))
        _check_fit(item, where, frame, targets)
    return cam.camera_settings({'mode': cam.PATH, 'keyframes': keyframes})


_FIT_KEYS = ('fit', 'fill', 'window')


def _check_fit(item, where, frame, targets):
    if 'fit' not in item:
        extra = [k for k in ('fill', 'window') if k in item]
        if extra:
            raise ValueError(f'{where}: {" and ".join(extra)} go with fit.')
        return
    if item['fit'] not in camera_path.TARGETS:
        raise ValueError(f'{where}.fit must be {targets}.')
    solved = [k for k in ('x', 'y', 'distance') if k in item]
    if solved:
        raise ValueError(f'{where}: a fit keyframe solves x, y and distance; leave out {", ".join(solved)}.')
    _default, low, high = camera_path.FILL
    if 'fill' in item and (type(item['fill']) not in (int, float) or not low <= item['fill'] <= high):
        raise ValueError(f'{where}.fill must be a number from {low} to {high} (the share of the safe picture).')
    window = item.get('window')
    if window is not None and not (isinstance(window, list) and len(window) == 2
                                   and all(type(v) is int for v in window)
                                   and FIRST_FRAME <= window[0] <= window[1] <= window[0] + camera_path.WINDOW_MAX):
        raise ValueError(f'{where}.window must be [first, last] replay frames, first <= last, at most '
                         f'{camera_path.WINDOW_MAX} frames apart.')


def _look_pick(value, key):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 200:
        raise ValueError(f'{key} must be a skin id (a string), "" for vanilla, or null.')
    return value.strip()


def _clip_look(entry, op):
    look = dict(entry.get('look') or {})
    chars = dict(look.get('characters') or {})
    for name, pick in (op.get('characters') or {}).items():
        cid = str(char_id(name, 'characters'))
        pick = _look_pick(pick, f'characters.{name}')
        if pick is None:
            chars.pop(cid, None)
        else:
            chars[cid] = pick
    if chars:
        look['characters'] = chars
    else:
        look.pop('characters', None)
    if 'stage' in op:
        pick = _look_pick(op['stage'], 'stage')
        if pick is None:
            look.pop('stage', None)
        else:
            look['stage'] = pick
    if look:
        entry['look'] = look
    else:
        entry.pop('look', None)


def _project_look(timeline, op):
    look = timeline.get('look') or {'characters': {}, 'stages': {}}
    look = {'characters': dict(look.get('characters') or {}), 'stages': dict(look.get('stages') or {})}
    for name, pick in (op.get('characters') or {}).items():
        cid, pick = str(char_id(name, 'characters')), _look_pick(pick, f'characters.{name}')
        if pick:
            look['characters'][cid] = pick
        else:
            look['characters'].pop(cid, None)
    for name, pick in (op.get('stages') or {}).items():
        sid, pick = str(common.stage_id(name, 'stages')), _look_pick(pick, f'stages.{name}')
        if pick:
            look['stages'][sid] = pick
        else:
            look['stages'].pop(sid, None)
    timeline['look'] = look


_OP_KEYS = {
    'add': ('combo_id', 'game_id', 'start_frame', 'end_frame', 'lead_in', 'lead_out', 'name', 'position', 'to',
            'transition', 'kind', 'frames', 'expr', 'camera'),
    'remove': ('clip', 'from'), 'move': ('clip', 'position'), 'duplicate': ('clip',),
    'trim': ('clip', 'start_frame', 'end_frame'), 'transition': ('clip', 'kind', 'transition', 'frames', 'expr'),
    'camera': ('clip', 'mode', 'start', 'end', 'keyframes', 'freeze', 'port'), 'camera_style': ('style',),
    'look': ('clip', 'characters', 'stage'), 'project_look': ('characters', 'stages'),
    'music': ('offset', 'volume', 'fade_out'), 'song': ('song_id', 'path'), 'rename': ('name',),
    'speed': ('clip', 'speed'), 'cut_after_hit': ('clip', 'after', 'off'), 'effects': ('clip', 'intensity'),
    'beat_sync': ('on',),
}


def _replay(entry):
    path = beat_sync.replay_paths([entry['game_id']]).get(entry['game_id'])
    if not path or not Path(path).is_file():
        raise ValueError(f"The replay of clip {entry['name']!r} is no longer in the Tracker.")
    return path


def _cut_after_hit(entry, after):
    """End the clip ``after`` replay frames after its last hit. -> the new end, or None (no hit)."""
    info = hits.of_clip(_replay(entry), entry, hits.clip_port(entry))
    end = hits.cut_end(info, after, entry.get('source_end') if entry.get('source_end') is not None else 2**31 - 1)
    if end is None:
        return None
    entry['end_frame'] = max(entry['start_frame'], end)
    entry['cut_after_hit'] = after
    entry.pop('warp', None)
    return entry['end_frame']


def _apply(project, op, index):
    """One op on the working copy ``project`` ({name, song_id, timeline})."""
    if not isinstance(op, dict):
        raise ValueError('each op must be an object with an "op".')
    kind = op.get('op')
    if kind not in _OP_KEYS:
        raise ValueError(f"op must be one of: {', '.join(_OP_KEYS)}.")
    allowed({k: v for k, v in op.items() if k != 'op'}, _OP_KEYS[kind])
    timeline = project['timeline']
    entries = timeline['entries']
    if kind == 'add':
        game_id, start, end, last, name = _source(op)
        clip = {'id': str(uuid.uuid4()), 'game_id': game_id, 'name': text(op, 'name', limit=120) or name,
                'start_frame': start, 'end_frame': end, 'source_end': last, 'transition': 'cut',
                'camera': _camera(op['camera']) if op.get('camera') is not None else []}
        where = choice(op, 'to', ('timeline', 'bin'), 'timeline')
        target = entries if where == 'timeline' else timeline['bin']
        at = _insert_at(op, len(target))
        if where == 'timeline' and (op.get('kind') or op.get('transition')) not in (None, 'cut'):
            if at == 0:
                raise ValueError('The first clip has no transition into it.')
            _set_transition(clip, op)
        target.insert(at, clip)
        project['added'].append(clip['id'])
        project['touched'].add(clip['id'])
    elif kind == 'remove':
        source = timeline['bin'] if op.get('from') == 'bin' else entries
        source.pop(_position(source, op.get('clip')))
    elif kind == 'move':
        i = _position(entries, op.get('clip'))
        clip = entries.pop(i)
        entries.insert(_insert_at(op, len(entries)), clip)
    elif kind == 'duplicate':
        i = _position(entries, op.get('clip'))
        copy = {k: v for k, v in entries[i].items()}
        copy['id'] = str(uuid.uuid4())
        entries.insert(i + 1, copy)
        project['added'].append(copy['id'])
        project['touched'].add(copy['id'])
    elif kind == 'trim':
        entry = entries[_position(entries, op.get('clip'))]
        project['touched'].add(entry['id'])
        for edge in ('start_frame', 'end_frame'):
            if op.get(edge) is not None:
                if type(op[edge]) is not int:
                    raise ValueError(f'{edge} must be a whole Slippi frame.')
                entry[edge] = op[edge]
        if op.get('end_frame') is not None:
            entry.pop('cut_after_hit', None)      # a hand-set end replaces the cut after the last hit
        last = entry.get('source_end')
        if not FIRST_FRAME <= entry['start_frame'] <= entry['end_frame'] or (last is not None and entry['end_frame'] > last):
            raise ValueError(f"Clip {entry['name']!r} can run from frame {FIRST_FRAME} to {last}, with start_frame "
                             'at most end_frame.')
    elif kind == 'transition':
        i = _position(entries, op.get('clip'))
        if i == 0 and (op.get('kind') or op.get('transition')) != 'cut':
            raise ValueError('The first clip has no transition into it: set it on the clip after the cut.')
        _set_transition(entries[i], op)
    elif kind == 'camera':
        entry = entries[_position(entries, op.get('clip'))]
        entry['camera'] = _camera({k: op[k] for k in ('mode', 'start', 'end', 'keyframes', 'freeze', 'port')
                                   if k in op})
        project['touched'].add(entry['id'])
    elif kind == 'camera_style':
        style = op.get('style')
        if style not in ('game', *cam.TRACKED):
            raise ValueError(f'style must be one of game, {", ".join(cam.TRACKED)}.')
        timeline['camera_style'] = style
    elif kind == 'look':
        _clip_look(entries[_position(entries, op.get('clip'))], op)
    elif kind == 'project_look':
        _project_look(timeline, op)
    elif kind == 'music':
        music = dict(timeline.get('music') or {})
        music.update({k: op[k] for k in ('offset', 'volume', 'fade_out') if k in op})
        from .timeline import music_settings
        timeline['music'] = music_settings(music)
    elif kind == 'song':
        if op.get('path') is not None:
            if 'song_id' in op:
                raise ValueError('song takes song_id or path, not both.')
            project['song_id'] = _upload_song(project['app'], op['path'])['id']
            return
        song_id = op.get('song_id')
        if song_id is not None and (type(song_id) is not int or store.get_song(song_id) is None):
            raise ValueError('song_id must be a song_id from combo_video_projects (or null for none).')
        project['song_id'] = song_id
    elif kind == 'rename':
        project['name'] = text(op, 'name', required=True, limit=120)
    elif kind == 'speed':
        entry = entries[_position(entries, op.get('clip'))]
        speed = op.get('speed')
        if type(speed) not in (int, float) or not tl.SPEED_MIN <= speed <= tl.SPEED_MAX:
            raise ValueError(f'speed must be a number from {tl.SPEED_MIN} to {tl.SPEED_MAX} (1 = as played).')
        if round(speed, 3) == 1:
            entry.pop('speed', None)
        else:
            entry['speed'] = round(speed, 3)
    elif kind == 'cut_after_hit':
        if op.get('off') is not None and type(op['off']) is not bool:
            raise ValueError('off must be true or false.')
        targets = [entries[_position(entries, op['clip'])]] if op.get('clip') is not None else entries
        if not targets:
            raise ValueError('The timeline has no clips.')
        if op.get('off'):
            if op.get('after') is not None:
                raise ValueError('off takes no after.')
            for entry in targets:
                entry.pop('cut_after_hit', None)
            return
        if 'after' in op and op['after'] is None:
            raise ValueError(f'after must be a whole number of frames from {tl.CUT_AFTER_MIN} to {tl.CUT_AFTER_MAX} '
                             f'(leave it out for {tl.CUT_AFTER_DEFAULT}).')
        after = integer(op, 'after', low=tl.CUT_AFTER_MIN, high=tl.CUT_AFTER_MAX, default=tl.CUT_AFTER_DEFAULT)
        for entry in targets:
            project['touched'].add(entry['id'])
            try:
                end = _cut_after_hit(entry, after)
            except ValueError as exc:
                if op.get('clip') is not None:
                    raise
                project['notes'].append(f'{exc} It was left as it was.')
                continue
            if end is None:
                if op.get('clip') is not None:
                    raise ValueError(f"Clip {entry['name']!r} has no hit on the opponent to cut after.")
                project['notes'].append(f"Clip {entry['name']!r} has no hit to cut after; it was left as it was.")
    elif kind == 'effects':
        intensity = op.get('intensity')
        if op.get('clip') is None:
            if intensity not in tl.EFFECTS:
                raise ValueError(f"intensity must be one of {', '.join(tl.EFFECTS)} for the project.")
            timeline['effects'] = intensity
        else:
            if intensity not in (*tl.EFFECTS, 'default'):
                raise ValueError(f"intensity must be one of {', '.join(tl.EFFECTS)} or default.")
            entry = entries[_position(entries, op['clip'])]
            if intensity == 'default':
                entry.pop('effects', None)
            else:
                entry['effects'] = intensity
    elif kind == 'beat_sync':
        if type(op.get('on')) is not bool:
            raise ValueError('beat_sync needs on: true or false.')
        timeline['beat_sync'] = op['on']


def edit(arguments, app):
    allowed(arguments, ('project_id', 'name', 'base_version', 'ops'))
    ops = arguments.get('ops') or []
    if not isinstance(ops, list) or len(ops) > MAX_OPS:
        raise ValueError(f'ops must be a list of at most {MAX_OPS} changes.')
    from tracker.routes import combo_video as routes
    project_id = arguments.get('project_id')
    if project_id is None:
        name = text(arguments, 'name', required=True, limit=120)
        stored = None
        project = {'name': name, 'song_id': None, 'timeline': {
            'entries': [], 'bin': [], 'music': {'offset': 0, 'volume': 100, 'fade_out': 0},
            'look': {'characters': {}, 'stages': {}}, 'camera_style': 'game'}}
    else:
        stored = _stored(project_id)
        base = arguments.get('base_version')
        if base is not None and base != stored['version']:
            raise ValueError(f"Project {project_id} changed since version {base} (it is version {stored['version']} "
                             'now, maybe edited in the window). Read it again with combo_video_project.')
        timeline = stored['timeline']
        project = {'name': text(arguments, 'name', limit=120) or stored.get('name') or 'Untitled video',
                   'song_id': stored.get('song_id'), 'timeline': {
                       'entries': [dict(e) for e in timeline.get('entries') or []],
                       'bin': [dict(e) for e in timeline.get('bin') or []],
                       'music': dict(timeline.get('music') or {}),
                       'look': timeline.get('look') or {'characters': {}, 'stages': {}},
                       'camera_style': cam.camera_style(timeline.get('camera_style')),
                       'effects': timeline.get('effects') or 'off',
                       'beat_sync': bool(timeline.get('beat_sync'))}}
    project['added'] = []
    project['notes'] = []
    project['touched'] = set()
    project['app'] = app
    for index, op in enumerate(ops):
        try:
            _apply(project, op, index)
        except ValueError as exc:
            raise ValueError(f'ops[{index}] ({(op or {}).get("op") if isinstance(op, dict) else op}): {exc} '
                             'Nothing was saved.') from None
    framed = _frame_touched(project)
    body = {'name': project['name'], 'song_id': project['song_id'], 'timeline': project['timeline']}
    if stored is None:
        status, saved = common.route(app, routes.create_timeline, body=body)
    else:
        status, saved = common.route(app, routes.update_timeline, method='PUT',
                                     body=dict(body, base_version=stored['version']),
                                     args={'timeline_id': stored['id']})
    common.checked(status, saved, 'Saving the project')
    common.emit(EVENT_CHANGED, {'timeline_id': saved['id'], 'version': saved['version'], 'name': saved.get('name')})
    stored = store.get_timeline(saved['id'])
    out = view(stored)
    warnings = []
    problem = assemble.check_looks(stored['timeline'])
    if problem:
        warnings.append(f'A skin cannot be found, so a real render would refuse: {problem}')
    warnings += [f"Clip {c['position']} ({c['name']}): {c['missing']}" for c in out['clips'] if c.get('missing')]
    warnings += project['notes']
    if stored['timeline'].get('beat_sync') and not any(e.get('warp') for e in stored['timeline']['entries']):
        warnings.append('Beat sync is on but no clip was nudged: the project needs a song whose beats were found, '
                        'and clips with hits a beat is within reach of.')
    if warnings:
        out['warnings'] = warnings
    if project['added']:
        out['added_clip_ids'] = project['added']
    if framed:
        out['framing'] = framed
    out['saved'] = True
    return out


def _framing_of(entry, keyframes, frames=None):
    """A path camera on a clip, through its replay: (rows from ``first``, first, positions, info) with every fit
    solved (framing.path_table), covering the clip and ``frames``."""
    positions = replay_positions.load(_replay(entry))
    start, end = entry['start_frame'], entry['end_frame']
    first, last = min([start, *(frames or [])]), max([end, *(frames or [])])
    rows, info = framing.path_table(keyframes, first, last, positions, start, end)
    return rows, first, positions, info


def _frame_touched(project):
    """Each path clip an op touched: its fits solved from the replay (stored with the clip) and its framing
    warnings. -> [{position, clip_id, name, me, opponent, solved?, warnings}] for the answer."""
    out = []
    for position, entry in enumerate(project['timeline']['entries'], 1):
        settings = cam.camera_settings(entry.get('camera'))
        if entry['id'] not in project['touched'] or not cam.is_path(settings):
            continue
        item = {'position': position, 'clip_id': entry['id'], 'name': entry['name']}
        try:
            rows, first, positions, info = _framing_of(entry, settings['keyframes'])
        except Exception as exc:  # noqa: BLE001 - the edit saves; the AI is told the framing was not checked
            item['error'] = f'The framing could not be checked: {str(exc)[:200]}'
            out.append(item)
            continue
        entry['camera'] = cam.camera_settings({'mode': cam.PATH, 'keyframes': info['keys']})
        warnings = framing.check(rows, first, positions, entry['start_frame'], entry['end_frame'])
        item.update(me=info['me'], opponent=info['opponent'], warnings=warnings)
        if info['solved']:
            item['solved'] = info['solved']
        out.append(item)
    return out


def _upload_song(app, value, name=None):
    """The editor's Upload song with a file on this computer (the request-path gate first). -> the song."""
    path = common.local_file(value)
    if path.suffix.lower() not in store.ALLOWED_EXTS:
        raise ValueError(f"Songs can be {', '.join(store.ALLOWED_EXTS)}; {path.name} is not.")
    from tracker.routes import combo_video as routes
    with open(path, 'rb') as handle:
        status, data = common.route(app, routes.upload_song, files=[(handle, path.name)],
                                    form={'name': name or path.stem})
    return common.checked(status, data, 'Adding the song')['song']


def add_song(arguments, app):
    allowed(arguments, ('path', 'name'))
    song = _upload_song(app, arguments.get('path'), text(arguments, 'name', limit=120))
    return {'song_id': song['id'], 'name': song['name'], 'seconds': _song_seconds(song),
            'next': 'combo_video_edit {project_id, ops: [{op: "song", song_id}]} puts it on a project.'}


# ------------------------------------------------------------------ rendering

def render(arguments, app):
    allowed(arguments, ('project_id', 'mode', 'clip'))
    stored = _stored(arguments.get('project_id'))
    mode = choice(arguments, 'mode', ('light', 'real', 'clip'), 'light')
    timeline = stored['timeline']
    entries = timeline.get('entries') or []
    if not entries:
        raise ValueError('The project has no clips on its timeline. combo_video_edit adds some.')
    from tracker.routes import combo_video as routes
    total = sum(frame_count(e) for e in entries)
    info = {'project_id': stored['id'], 'version': stored['version'], 'mode': mode,
            'cuts': transitions.cuts(entries), 'frames': total}
    if mode == 'light':
        try:
            job_id = mcp_light.start(stored, total)
        except jobs.JobBusy as busy:
            raise ValueError(f'A quick export is already running (job {busy.job_id}): wait for it with job_status.')
        note = 'The Nucleus window draws it; Nucleus must stay open.'
    elif mode == 'real':
        status, data = common.route(app, routes.export_start, body={'timeline_id': stored['id'],
                                                                    'version': stored['version']})
        job_id = common.checked(status, data, 'Starting the render')['job_id']
        note = 'Slippi Dolphin records each clip that has no footage yet; this takes minutes.'
    else:
        entry = entries[_position(entries, arguments.get('clip'))]
        status, data = common.route(app, routes.clip_render_start, body={
            'timeline_id': stored['id'], 'clip': entry, 'look': timeline.get('look'),
            'camera_style': timeline.get('camera_style')})
        data = common.checked(status, data, 'Starting the clip render')
        info.update(cuts=[], frames=frame_count(entry), clip_id=entry['id'])
        if data.get('rendered'):
            job_id = f"rendered-{data['rendered']}"
            info['output'] = str(clip_cache.clip_path(data['rendered']))
            with _lock:
                _renders[job_id] = info
            return {'job_id': job_id, 'status': 'done', 'mode': mode, 'output': info['output'],
                    'note': 'This clip already has real footage at this trim and skins.',
                    'next': 'combo_video_frames with this job_id shows it.'}
        job_id = data['job_id']
        note = 'Slippi Dolphin records this clip; it is kept with the project.'
    with _lock:
        _renders[job_id] = info
    return {'job_id': job_id, 'status': 'started', 'mode': mode, 'frames': total if mode != 'clip' else info['frames'],
            'note': note, 'next': 'Call job_status with this job_id until status is done.'}


def is_job(job_id):
    if not isinstance(job_id, str):
        return False
    with _lock:
        if job_id in _renders and job_id.startswith('rendered-'):
            return True
    record = jobs.get(job_id) if re_job(job_id) else None
    return bool(record and record.get('kind') in KINDS)


def re_job(job_id):
    import re
    return bool(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', job_id))


def _output(record):
    result = record.get('result') or {}
    if result.get('output'):
        return result['output']
    if result.get('key'):
        return str(clip_cache.clip_path(result['key']))
    return None


def job_status(arguments):
    allowed(arguments, ('job_id', 'wait_seconds'))
    job_id = text(arguments, 'job_id', required=True, limit=200)
    wait = integer(arguments, 'wait_seconds', low=0, high=WAIT_MAX, default=WAIT_DEFAULT)
    with _lock:
        info = dict(_renders.get(job_id) or {})
    if job_id.startswith('rendered-') and info:
        return {'job_id': job_id, 'mode': 'clip', 'status': 'done', 'output': info.get('output'),
                'next': 'combo_video_frames with this job_id shows frames of it.'}
    record = jobs.get(job_id)
    if record is None or record.get('kind') not in KINDS:
        raise ValueError(f'No Combo Video render {job_id}.')
    deadline = time.monotonic() + wait
    while record.get('status') in jobs.ACTIVE and time.monotonic() < deadline:
        time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))
        record = jobs.get(job_id) or record
    extra = record.get('extra') or {}
    progress = record.get('progress')
    out = {'job_id': job_id, 'mode': KINDS[record['kind']], 'status': record.get('status'),
           'label': record.get('label'), 'percent': round(progress * 100) if isinstance(progress, (int, float)) else None,
           'detail': record.get('detail') or None, 'phase': extra.get('phase'),
           'clips_done': extra.get('clip_done'), 'clips': (record.get('params') or {}).get('clip_total'),
           'seconds': round((record.get('ended_at') or time.time()) - record['started_at'], 1)
           if record.get('started_at') else None}
    if record.get('status') == 'done':
        out['output'] = _output(record)
        out['next'] = 'combo_video_frames with this job_id shows frames of it (around each transition by default).'
    elif record.get('status') in jobs.ACTIVE:
        out['note'] = 'Still working. Call job_status again.'
    else:
        out['error'] = record.get('error') or record.get('status')
    if record.get('notes'):
        out['notes'] = record['notes'][:5]
    return {k: v for k, v in out.items() if v is not None}


def _picks(info, total, asked):
    if asked is not None and not asked:
        raise ValueError('Ask for at least one frame or second.')
    if asked:
        bad = [f for f in asked if type(f) is not int or not 0 <= f < total]
        if bad:
            raise ValueError(f'frames must be from 0 to {total - 1} (the video has {total} frames, '
                             f'{total / FPS:.3f} s).')
        return [(f, 'asked') for f in sorted(set(asked))][:MAX_FRAMES_SHOWN], None
    picks = []
    for cut in info.get('cuts') or []:
        start, end = cut['at'] - cut['before'], cut['at'] + cut['after'] - 1
        label = f"{cut['label']} into clip {cut['clip']}"
        picks += [(max(0, start), f'{label}: first frame'), (cut['at'], f'{label}: the cut'),
                  (min(total - 1, end), f'{label}: last frame')]
    note = None
    if len(picks) > MAX_FRAMES_SHOWN:
        shown = MAX_FRAMES_SHOWN // 3 * 3
        note = f'{(len(picks) - shown) // 3} more transitions not shown: ask for their frames.'
        picks = picks[:shown]
    if not picks:
        picks = [(min(total - 1, round(total * k / 4)), 'through the video') for k in (0, 1, 2, 3)]
        picks[-1] = (total - 1, 'last frame')
    seen, unique = set(), []
    for frame, what in picks:
        if frame not in seen:
            seen.add(frame)
            unique.append((frame, what))
    return unique, note


def frames(arguments):
    allowed(arguments, ('job_id', 'frames', 'seconds', 'width'))
    job_id = text(arguments, 'job_id', required=True, limit=200)
    width = integer(arguments, 'width', low=320, high=1280, default=640)
    asked = arguments.get('frames')
    if asked is not None and (not isinstance(asked, list) or len(asked) > MAX_FRAMES_SHOWN):
        raise ValueError(f'frames must be a list of at most {MAX_FRAMES_SHOWN} video frame numbers.')
    times = arguments.get('seconds')
    if times is not None:
        if asked is not None:
            raise ValueError('Ask by frames or by seconds, not both.')
        if (not isinstance(times, list) or len(times) > MAX_FRAMES_SHOWN
                or any(type(t) not in (int, float) or t < 0 for t in times)):
            raise ValueError(f'seconds must be a list of at most {MAX_FRAMES_SHOWN} times in the video (0 or more).')
        asked = [int(t * FPS + 1e-6) for t in times]
    with _lock:
        info = dict(_renders.get(job_id) or {})
    if job_id.startswith('rendered-') and info:
        output = info.get('output')
    else:
        record = jobs.get(job_id) if re_job(job_id) else None
        if record is None or record.get('kind') not in KINDS:
            raise ValueError(f'No Combo Video render {job_id}.')
        if record.get('status') != 'done':
            raise ValueError(f"The render is {record.get('status')}; job_status says when it is done.")
        output = _output(record)
        if not info:
            # A render this process did not start (an earlier session, the window): the project as it is now.
            params = record.get('params') or {}
            stored = store.get_timeline(params.get('timeline_id')) if params.get('timeline_id') else None
            entries = (stored or {}).get('timeline', {}).get('entries') or []
            info = {'cuts': transitions.cuts(entries) if record['kind'] != assemble.CLIP_KIND else [],
                    'frames': params.get('frames') or sum(frame_count(e) for e in entries)}
    if not output or not Path(output).is_file():
        raise ValueError('The video of that render is no longer on disk.')
    total = info.get('frames') or 1
    picks, note = _picks(info, total, asked)
    from core.media_tools import get_ffmpeg
    ffmpeg = get_ffmpeg()
    if not ffmpeg:
        raise ValueError('ffmpeg is needed to take frames and was not found.')
    select = '+'.join(f'eq(n,{frame})' for frame, _what in picks)
    from core.config import get_subprocess_args
    with tempfile.TemporaryDirectory(prefix='cv-frames-') as work:
        proc = subprocess.run(
            [ffmpeg, '-nostdin', '-v', 'error', '-i', output, '-vf', f"select='{select}',scale={width}:-2",
             '-fps_mode', 'passthrough', '-q:v', '4', str(Path(work) / 'f%02d.jpg')],
            capture_output=True, timeout=120, stdin=subprocess.DEVNULL, **get_subprocess_args())
        files = sorted(Path(work).glob('f*.jpg'))
        if proc.returncode != 0 or not files:
            said = (proc.stderr or b'').decode('utf-8', 'replace').strip()[-300:]
            raise ValueError(f'Taking frames failed: {said or "no frames came out"}')
        images = [{'data': base64.b64encode(f.read_bytes()).decode('ascii'), 'mimeType': 'image/jpeg'}
                  for f in files]
    shown = [{'frame': frame, 'seconds': round(frame / FPS, 3), 'what': what}
             for (frame, what), _image in zip(picks, images)]
    out = {'job_id': job_id, 'output': output, 'video_frames': total, 'pictures': shown, '_images': images}
    if note:
        out['cut'] = note
    return out


def clip_hits(arguments):
    """combo_video_hits: each clip's hits, with where they land in the video."""
    allowed(arguments, ('project_id', 'clip'))
    stored = _stored(arguments.get('project_id'))
    timeline = stored['timeline']
    entries = timeline.get('entries') or []
    if not entries:
        raise ValueError('The project has no clips on its timeline.')
    wanted = None if arguments.get('clip') is None else _position(entries, arguments['clip'])
    planned = clip_cache.plan(timeline, entries)
    games = _games({e['game_id'] for e in entries})
    out, at = [], 0
    for i, (entry, clip) in enumerate(zip(entries, planned)):
        frames = frame_count(entry)
        if wanted is None or wanted == i:
            item = {'position': i + 1, 'clip_id': entry['id'], 'name': entry['name'], 'starts_at_frame': at,
                    'speed': tl.clip_speed(entry)}
            info = None
            if not clip.replay or not Path(clip.replay).is_file():
                item['missing'] = 'The replay is no longer in the Tracker.'
            else:
                try:
                    info = hits.of_clip(clip.replay, entry, hits.clip_port(entry))
                except Exception as exc:  # noqa: BLE001 - said for this clip; the others still answer
                    item['error'] = f'Its replay could not be read: {str(exc)[:200]}'
            if info is not None:
                freeze_at = clip_cache.freeze_at(clip)
                players = {p.get('port'): p for p in (games.get(entry['game_id']) or {}).get('players', [])}

                def who(port):
                    if port is None:
                        return None
                    player = players.get(port) or {}
                    return {'port': port, 'character': char_name(player.get('character')),
                            'tag': player.get('name')}

                def where(frame):
                    local = tl.video_local(entry, frame, freeze_at)
                    return {'video_frame': at + local, 'seconds': round((at + local) / FPS, 3)}

                named = [_named_hit(h) for h in info['hits']]
                item.update(player=who(info['player']), opponent=who(info['opponent']),
                            hits=[{**h, **where(h['frame'])} for h in named
                                  if entry['start_frame'] <= h['frame'] <= entry['end_frame']],
                            last_hit=info['last_hit'], killed=info['killed'], death_frame=info['death_frame'],
                            impacts=[{**h, **where(h['frame'])} for h in info['impacts']])
                if info['last_hit'] is not None:
                    item['last_hit_at'] = where(info['last_hit'])
                    item['frames_after_last_hit'] = entry['end_frame'] - info['last_hit']
                if info['killed']:
                    last = next((h for h in named if h['frame'] == info['last_hit']), {})
                    item['kill'] = {k: v for k, v in (('direction', info.get('kill_direction')),
                                                      ('blast_frame', info['death_frame']),
                                                      ('move', last.get('move'))) if v is not None}
            out.append({k: v for k, v in item.items() if v is not None})
        at += frames
    return {'project_id': stored['id'], 'version': stored['version'], 'clips': out,
            'note': 'frame, last_hit and death_frame are replay frames; video_frame and seconds are where they '
                    'land in the finished video at the clip\'s current speed.'}


def _named_hit(hit):
    out = {k: v for k, v in hit.items() if k != 'move_id'}
    if hit.get('move_id'):
        out['move'] = common.move_name(hit['move_id'])
    return out


# ------------------------------------------------------------------ aiming a path camera

def _clip_entry(arguments):
    stored = _stored(arguments.get('project_id'))
    entries = stored['timeline'].get('entries') or []
    if not entries:
        raise ValueError('The project has no clips on its timeline.')
    return stored, entries[_position(entries, arguments.get('clip'))]


def positions(arguments):
    """combo_video_positions: the fighters and the stage over replay frames."""
    allowed(arguments, ('project_id', 'clip', 'game_id', 'start_frame', 'end_frame', 'step', 'frames'))
    entry = None
    if arguments.get('project_id') is not None:
        if arguments.get('game_id') is not None:
            raise ValueError('Ask for a clip (project_id and clip) or a game (game_id), not both.')
        if arguments.get('clip') is None:
            raise ValueError('clip: which clip of the project (a clip_id or a position).')
        _stored_project, entry = _clip_entry(arguments)
        replay, game_id = _replay(entry), entry['game_id']
        start = arguments.get('start_frame', entry['start_frame'])
        end = arguments.get('end_frame', entry['end_frame'])
    elif arguments.get('game_id') is not None:
        game_id = arguments['game_id']
        if type(game_id) is not int:
            raise ValueError('game_id must be a game_id from tracker_games.')
        replay = beat_sync.replay_paths([game_id]).get(game_id)
        if not replay or not Path(replay).is_file():
            raise ValueError(f'The replay of game {game_id} is not in the Tracker.')
        start, end = arguments.get('start_frame'), arguments.get('end_frame')
        if start is None and end is None and not arguments.get('frames'):
            raise ValueError('With game_id, give start_frame and end_frame (replay frames) or frames.')
    else:
        raise ValueError('Ask for a clip (project_id and clip) or a game (game_id).')
    pos = replay_positions.load(replay)
    frames = arguments.get('frames')
    if frames is not None:
        if (not isinstance(frames, list) or not frames or len(frames) > MAX_POSITION_FRAMES
                or any(type(f) is not int for f in frames)):
            raise ValueError(f'frames must be a list of 1 to {MAX_POSITION_FRAMES} replay frames.')
        frames = sorted(set(frames))
        start = frames[0] if start is None else start
        end = frames[-1] if end is None else end
    for key, value in (('start_frame', start), ('end_frame', end)):
        if type(value) is not int:
            raise ValueError(f'{key} must be a whole replay frame.')
    if not pos.first <= start <= end <= pos.last:
        raise ValueError(f'Frames {start} to {end} are not inside the replay ({pos.first} to {pos.last}).')
    step = integer(arguments, 'step', low=1, high=120, default=1)
    if frames is None:
        frames = list(range(start, end + 1, step))
        if frames[-1] != end:
            frames.append(end)
        if len(frames) > MAX_POSITION_FRAMES:
            need = -(-(end - start + 1) // MAX_POSITION_FRAMES)
            raise ValueError(f'{end - start + 1} frames is more than {MAX_POSITION_FRAMES} an answer: ask step '
                             f'{need} or more, or a shorter range.')
    elif any(not pos.first <= f <= pos.last for f in frames):
        raise ValueError(f'frames must lie inside the replay ({pos.first} to {pos.last}).')
    me, opp = framing.players(pos, start, end)
    fighters = framing.positions_view(pos, frames, me, opp)
    for fighter in fighters:
        fighter['character'] = char_name(fighter['character'])
    stage = framing.stage_view(pos.stage) or {
        'id': pos.stage, 'name': stage_name(pos.stage),
        'note': 'No geometry for this stage here (the legal stages have it): use the fighters\' positions.'}
    out = {'game_id': game_id, 'start_frame': start, 'end_frame': end, 'frames': frames, 'stage': stage,
           'me': me, 'opponent': opp, 'fighters': fighters,
           'units': 'Replay frames (60 a second). Stage units: x right, y up, 0, 0 the middle of the main floor\'s '
                    'top; x, y are a fighter\'s feet; its box is height tall and width wide, centred on x. '
                    'The camera looks at z = 0, where the fighters and these lines stand.'}
    if entry is not None:
        out.update(clip_id=entry['id'], clip_name=entry['name'])
    return out


def _preview_frames(arguments, start, end):
    frames = arguments.get('frames')
    if frames is not None:
        if arguments.get('count') is not None:
            raise ValueError('Ask by frames or by count, not both.')
        if (not isinstance(frames, list) or not 1 <= len(frames) <= MAX_PREVIEW_FRAMES
                or any(type(f) is not int or not start <= f <= end for f in frames)):
            raise ValueError(f'frames must be 1 to {MAX_PREVIEW_FRAMES} replay frames of the clip ({start} to {end}).')
        return sorted(set(frames))
    count = integer(arguments, 'count', low=1, high=MAX_PREVIEW_FRAMES, default=4)
    if count == 1:
        return [start]
    return sorted({start + round((end - start) * k / (count - 1)) for k in range(count)})


def preview(arguments):
    """combo_video_preview: a schematic strip of a clip's path camera, its fits and warnings."""
    allowed(arguments, ('project_id', 'clip', 'camera', 'frames', 'count', 'width'))
    _project, entry = _clip_entry(arguments)
    if arguments.get('camera') is not None:
        settings = _camera(arguments['camera'])
        if not cam.is_path(settings):
            raise ValueError('camera: the preview draws a path camera ({mode: "path", keyframes}).')
    else:
        settings = cam.camera_settings(entry.get('camera'))
        if not cam.is_path(settings):
            raise ValueError(f"Clip {entry['name']!r} has no path camera: pass camera {{mode: \"path\", keyframes}} "
                             'to preview one.')
    width = integer(arguments, 'width', low=240, high=640, default=400)
    start, end = entry['start_frame'], entry['end_frame']
    frames = _preview_frames(arguments, start, end)
    rows, first, pos, info = _framing_of(entry, settings['keyframes'], frames)
    png = framing.schematic(rows, first, pos, frames, width)
    shown = []
    for frame in frames:
        view = framing.View(*rows[frame - first])
        i = pos.index(frame)
        boxes = {}
        for port, fighter in sorted(pos.fighters.items()):
            if framing.in_fight(fighter, i):
                pic = framing.box_on_picture(view, framing.body(fighter, i))
                boxes[f'P{port}'] = [round(v, 3) for v in pic] if pic else 'behind the camera'
        eye, look = view.eye, view.interest
        shown.append({'frame': frame, 'eye': [round(v, 1) for v in eye], 'look_at': [round(v, 1) for v in look[:2]],
                      'fov': round(view.fov, 1), 'fighter_boxes': boxes})
    out = {'clip_id': entry['id'], 'name': entry['name'], 'me': info['me'], 'opponent': info['opponent'],
           'frames': shown, 'warnings': framing.check(rows, first, pos, start, end),
           'picture': 'fighter_boxes are [x0, y0, x1, y1] in picture units (x right, y up, -1 to 1).',
           '_images': [{'data': base64.b64encode(png).decode('ascii'), 'mimeType': 'image/png'}]}
    if info['solved']:
        out['solved'] = info['solved']
    if arguments.get('camera') is not None:
        out['keyframes'] = info['keys']
    return out


def song_beats(arguments):
    """combo_video_song: a song's beats."""
    allowed(arguments, ('song_id', 'project_id', 'from_seconds', 'to_seconds'))
    song_id = arguments.get('song_id')
    song = store.get_song(song_id) if type(song_id) is int else None
    if song is None:
        raise ValueError('song_id must be a song_id from combo_video_projects.')
    analysis = store.song_analysis(song)
    if not analysis:
        raise ValueError(f"The beats of song {song_id} could not be found (ffmpeg could not read it).")
    low = arguments.get('from_seconds')
    high = arguments.get('to_seconds')
    for key, value in (('from_seconds', low), ('to_seconds', high)):
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
            raise ValueError(f'{key} must be a number of seconds, 0 or more.')
    low = low or 0
    if high is not None and high < low:
        raise ValueError(f'to_seconds ({high}) is before from_seconds ({low}).')
    beats = [b for b in analysis.get('beats') or [] if b >= low and (high is None or b <= high)]
    out = {'song_id': song_id, 'name': song['name'], 'seconds': analysis.get('seconds'),
           'tempo': analysis.get('tempo'), 'beat_count': len(analysis.get('beats') or []),
           'beats': beats[:600]}
    if len(beats) > 600:
        out['cut'] = f'{len(beats) - 600} more beats: ask from_seconds past {beats[599]}.'
    if arguments.get('project_id') is not None:
        stored = _stored(arguments['project_id'])
        offset = (stored['timeline'].get('music') or {}).get('offset', 0)
        total = sum(frame_count(e) for e in stored['timeline'].get('entries') or [])
        out['video'] = {'project_id': stored['id'], 'offset': offset,
                        'beat_frames': [f for f in (int(math.floor((b - offset) * FPS + 0.5)) for b in beats
                                                    if b >= offset) if f < total][:600],
                        'note': 'video frames (60 a second) on which a beat plays, while the song plays from '
                                'music.offset at video time 0.'}
    return out


_RUN = {'combo_video_projects': lambda a, app: projects(a),
        'combo_video_project': lambda a, app: (allowed(a, ('project_id',)), view(_stored(a.get('project_id'))))[1],
        'combo_video_edit': edit, 'combo_video_add_song': add_song, 'combo_video_render': render,
        'combo_video_frames': lambda a, app: frames(a), 'combo_video_hits': lambda a, app: clip_hits(a),
        'combo_video_song': lambda a, app: song_beats(a), 'combo_video_positions': lambda a, app: positions(a),
        'combo_video_preview': lambda a, app: preview(a)}


def call(name, arguments, *, app):
    if name in READ_ONLY:
        return _RUN[name](arguments, app)
    with _lock_changes:
        return _RUN[name](arguments, app)


_lock_changes = threading.Lock()
