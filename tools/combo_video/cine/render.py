"""render(): replay + frames + shot spec -> an mp4 with exactly the asked
output frames and a JSON sidecar. render_batch(): several shots of one
replay, one Dolphin boot for every group of shots whose frames do not overlap.
"""
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from . import dolphin, hook, replay as replays, shots

REPO = Path(__file__).resolve().parents[3]
DEFAULT_WORK = REPO / "app" / "scratch" / "cine"
FPS = 60
DEFAULTS = {
    "iso": None,            # vanilla NTSC 1.02 ISO (defaults to CINE_ISO or NUCLEUS_VANILLA_ISO)
    "work": None,           # kit + dumps (default: app/scratch/cine)
    "scale": 1,             # internal resolution 1x / 2x / 3x
    "widescreen": False,    # 16:9 (Slippi's widescreen code + Dolphin aspect)
    "hud": True,            # False: no timer, percents, stocks or name tags
    "names": True,          # False: no Slippi name tags (HUD stays)
    "music": True,          # False: Slippi's Game Music OFF code (matters with audio)
    "shake": True,          # False: no screen shake
    "audio": False,         # dump game audio and cut it with the picture
    "audio_offset": 0.0,    # seconds the wav runs ahead of slot 0
    "height": None,         # output height (default: 480 x scale, at most 1080)
    "crf": 14,
    "codec": "auto",        # Dolphin's dump codec: ffv1 (lossless; 1x) or mpeg4 (fast; 2x/3x)
    "keep_dump": False,
    "sheet": False,         # also write <out>.sheet.png (12 frames)
}


def _tool(name):
    found = shutil.which(name)
    if found:
        return found
    near = REPO / "app" / "utility" / "ffmpeg" / f"{name}.exe"
    if near.exists():
        return str(near)
    raise RuntimeError(f"{name} not found")


def _run(cmd, timeout=1800):
    proc = subprocess.run([cmd[0], "-nostdin", *cmd[1:]] if cmd[0].endswith(("ffmpeg", "ffmpeg.exe")) else cmd,
                          capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace")[-600:])
    return proc.stdout.decode("utf-8", "replace")


def probe(path):
    out = _run([_tool("ffprobe"), "-v", "error", "-count_frames", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,nb_read_frames,r_frame_rate",
                "-of", "json", str(path)])
    s = json.loads(out)["streams"][0]
    return {"width": s["width"], "height": s["height"], "frames": int(s["nb_read_frames"]),
            "rate": s["r_frame_rate"]}


def output_size(opts):
    h = int(opts["height"] or min(1080, 480 * int(opts["scale"])))
    h -= h % 2
    w = round(h * (16 / 9 if opts["widescreen"] else 4 / 3) / 2) * 2
    return w, h


def cut(avi, wav, first_slot, count, out_path, opts):
    """Slots [first_slot, first_slot + count) of the dump, by slot: an empty
    slot repeats the frame before it, so the cut never drifts."""
    a, b = first_slot, first_slot + count - 1
    w, h = output_size(opts)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.stem + ".part.mp4")
    vf = (f"fps={FPS}:start_time=0,trim=start_frame={a}:end_frame={b + 1},setpts=PTS-STARTPTS,"
          f"scale={w}:{h}:flags=lanczos,setsar=1")
    cmd = [_tool("ffmpeg"), "-y", "-v", "error", "-i", str(avi)]
    if wav:
        cmd += ["-i", str(wav)]
    cmd += ["-vf", vf, "-map", "0:v:0"]
    if wav:
        t0 = a / FPS + float(opts["audio_offset"])
        cmd += ["-map", "1:a:0", "-af",
                f"atrim=start={t0:.5f}:duration={count / FPS:.5f},asetpts=PTS-STARTPTS",
                "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-preset", "slow", "-crf", str(opts["crf"]), "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(tmp)]
    _run(cmd)
    info = probe(tmp)
    if info["frames"] != count:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{out_path.name}: cut has {info['frames']} frames, not {count}")
    os.replace(tmp, out_path)
    return info


def contact_sheet(mp4, png, *, count=12, cols=4, width=480):
    """``count`` frames spread over the clip, tiled, each stamped with its
    output frame number."""
    total = probe(mp4)["frames"]
    picks = sorted({round(i * (total - 1) / max(1, count - 1)) for i in range(count)})
    sel = "+".join(f"eq(n\\,{n})" for n in picks)
    font = "C\\:/Windows/Fonts/arial.ttf"
    rows = -(-len(picks) // cols)
    vf = (f"drawtext=fontfile='{font}':text='%{{n}}':x=8:y=8:fontsize=36:fontcolor=white:"
          f"box=1:boxcolor=black@0.6,select='{sel}',scale={width}:-2,tile={cols}x{rows}")
    _run([_tool("ffmpeg"), "-y", "-v", "error", "-i", str(mp4), "-vf", vf, "-frames:v", "1",
          "-update", "1", str(png)])
    return picks


def _runs(frames):
    """Game frame per output frame, as [[first game frame, last, times each], ...]:
    [[40, 89, 1], [90, 99, 3], [100, 100, 151], ...]."""
    each = []
    for f in frames:
        if each and each[-1][0] == f:
            each[-1][1] += 1
        else:
            each.append([f, 1])
    out = []
    for f, n in each:
        if out and out[-1][2] == n and out[-1][1] == f - 1:
            out[-1][1] = f
        else:
            out.append([f, f, n])
    return out


def render_batch(replay_path, jobs, opts=None, *, log=print):
    """``jobs``: [(shot spec, out path)]. Returns the sidecars in input order."""
    opts = {**DEFAULTS, **(opts or {})}
    work = Path(opts["work"] or DEFAULT_WORK)
    iso = opts["iso"] or os.environ.get("CINE_ISO") or os.environ.get("NUCLEUS_VANILLA_ISO")
    if not iso:
        raise RuntimeError("Pass --iso or set CINE_ISO or NUCLEUS_VANILLA_ISO to your Melee 1.02 ISO")
    if not Path(iso).is_file():
        raise RuntimeError(f"no vanilla ISO at {iso}")
    kit = dolphin.Kit(work / "kit").ensure()
    rep = replays.load(replay_path)
    specs = [dict(spec) for spec, _out in jobs]
    for spec in specs:
        if spec["start"] < rep.first or spec["end"] > rep.last:
            raise ValueError(f"frames {spec['start']}..{spec['end']} are outside the replay "
                             f"({rep.first}..{rep.last})")
    recordings, order = shots.plan_recordings(
        rep, specs, max_table_entries=hook.MAX_TABLE_BYTES // hook.ENTRY_BYTES)
    outs = [Path(out) for _spec, out in jobs]
    sidecars = [None] * len(jobs)
    k = 0
    for rec in recordings:
        t0 = time.time()
        codec = opts["codec"] if opts["codec"] != "auto" else (
            "ffv1" if int(opts["scale"]) == 1 else "mpeg4")
        kit.configure(scale=opts["scale"], widescreen=opts["widescreen"], audio=opts["audio"],
                      codec=codec, bitrate_kbps=min(100000, 25000 * int(opts["scale"]) ** 2))
        needs_hook = any(e[0] for e in rec.table)
        kit.write_codes(hook.gecko_lines(rec.table_first, rec.table) if needs_hook else None,
                        hud=opts["hud"], names=opts["names"], widescreen=opts["widescreen"],
                        music=opts["music"], shake=opts["shake"])
        avi, wav, info = dolphin.record(kit, iso, replay_path, rec.last_frame, rec.last_slot, log=log)
        record_s = time.time() - t0
        for plan, first_slot in zip(rec.shots, rec.first_slots):
            i = order[k]
            k += 1
            c0 = time.time()
            video = cut(avi, wav if opts["audio"] else None, first_slot, plan.count, outs[i], opts)
            sheet = None
            if opts["sheet"]:
                sheet = str(outs[i].with_suffix(".sheet.png"))
                contact_sheet(outs[i], sheet)
            cut_s = time.time() - c0
            empty = [s - first_slot for s in info["empty"] if first_slot <= s < first_slot + plan.count]
            sidecar = {
                "tool": "tools/combo_video/cine", "replay": str(replay_path),
                "stage": rep.stage, "spec": plan.spec,
                "options": {k2: v for k2, v in opts.items() if k2 not in ("work",)},
                "output": {"path": str(outs[i]), **video, "sheet": sheet},
                "frames": {"requested": plan.count, "written": video["frames"],
                           "game": _runs(plan.frames),
                           "first_slot": first_slot, "last_slot": first_slot + plan.count - 1,
                           "empty_slots_repeated": empty},
                "camera": plan.stats, "warnings": plan.warnings,
                "dolphin": {"boot_s": info["boot_s"], "record_s": info["record_s"],
                            "slots": info["slots"], "shots_in_boot": len(rec.shots),
                            "codec": codec, "desktop": info.get("desktop"),
                            "windows_on_own_desktop": info.get("windows_on_own_desktop"),
                            "windows_seen_on_user_desktop": info["windows_caught"]},
                "seconds": {"boot_share": round(record_s / len(rec.shots), 2),
                            "cut": round(cut_s, 2),
                            "total": round(record_s / len(rec.shots) + cut_s, 2)},
            }
            outs[i].with_suffix(".json").write_text(json.dumps(sidecar, indent=1), encoding="utf-8")
            sidecars[i] = sidecar
            log(f"{outs[i].name}: {video['frames']} frames {video['width']}x{video['height']} "
                f"({sidecar['seconds']['total']} s)")
        if opts["keep_dump"]:
            keep = outs[order[k - 1]].with_suffix(".dump.avi")
            shutil.copy2(avi, keep)
        kit.clear_dumps()
    return sidecars


def render(replay, start_frame, end_frame, shot_spec, out_path, opts=None, *, log=print):
    """One shot: frames start_frame..end_frame (Slippi frames, inclusive) of
    ``replay`` filmed as ``shot_spec`` (see shots.py) into ``out_path``."""
    spec = {**(shot_spec or {}), "start": int(start_frame), "end": int(end_frame)}
    return render_batch(replay, [(spec, out_path)], opts, log=log)[0]


def hero_jobs(replay_path, who, out_dir, *, count=3, length=150, costume=None, replay_dir=None):
    """Staged 'hero' shots of one fighter from a replay: stretches where it is
    alone (taunts first, then standing, crouching or walking), each filmed with
    a different hero camera. Returns ([(spec, out)], replay to render)."""
    rep = replays.load(replay_path)
    me = rep.fighter(who)
    if costume is not None:
        replay_path = replays.with_costume(replay_path, me.port, costume,
                                           Path(replay_dir or out_dir))
    found = []
    for kind in ("taunt", "idle", "crouch", "walk", "special", "smash"):
        for a, b in replays.find_moments(rep, me.port, kind, min_frames=20):
            found.append((kind, a, b))
    cameras = [("hero", {}), ("behind", {}),
               ("custom", {"keys": [{"t": 0, "yaw": 125, "pitch": -4, "dist": 40, "fov": 30},
                                    {"t": 1, "yaw": 25, "pitch": 6, "dist": 30, "fov": 28}]})]
    jobs, used = [], []
    first, last = rep.first + 130, rep.last - 5       # from GO, short of the end

    def place(a, b):
        seg = replays.segment(rep, me, (a + b) // 2)       # never across a respawn
        first_, last_ = max(first, seg[0]), min(last, seg[1])
        lo = max(first_, (a + b) // 2 - length // 2)
        hi = min(last_, lo + length - 1)
        lo = max(first_, min(lo, hi - length + 1))
        for _ in range(4):
            clash = next(((u0, u1) for u0, u1 in used if not (hi < u0 or lo > u1)), None)
            if clash is None:
                return (lo, hi) if hi >= b - (b - a) // 2 and lo <= a + (b - a) // 2 else None
            if lo < clash[0]:
                hi = clash[0] - 1
                lo = max(first_, hi - length + 1)
            else:
                lo = clash[1] + 1
                hi = min(last_, lo + length - 1)
        return None

    for kind, a, b in found:
        window = place(a, b)
        if window is None or window[1] - window[0] < 30:
            continue
        lo, hi = window
        used.append((lo, hi))
        cam, extra = cameras[len(jobs) % len(cameras)]
        spec = {"start": lo, "end": hi, "camera": cam, "target": {"port": me.port},
                "yaw_mode": "facing", "moment": [kind, a, b], **extra}
        jobs.append((spec, Path(out_dir) / f"hero{len(jobs) + 1}-{kind}-{cam}.mp4"))
        if len(jobs) == count:
            break
    return jobs, replay_path
