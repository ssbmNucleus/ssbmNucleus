"""Record one timeline clip with Nucleus Unlocked's scheduled replay renderer."""
import json
import logging
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import file_retry
from core import child_procs, gates
from core.config import get_subprocess_args
from ...store.slpz import playable
from .timeline import FPS, frame_count, pieces, replay_frame

logger = logging.getLogger(__name__)
RECORDER = "unlocked"
POLL_SECONDS = 0.25


class RecordingError(RuntimeError):
    """The Unlocked recording failed. The clip can use Dolphin instead."""


def _supports_recording():
    return os.name == "nt"


def _play():
    """Play's client and launch modules, or None in a build that leaves Unlocked out or has it off."""
    if gates.enabled("play"):
        from play import client, launch
        return client, launch
    return None


def installed():
    """The recording client folder and disc, or a reason they cannot be used."""
    if not _supports_recording():
        return None, "Nucleus Unlocked recording requires Windows and Direct3D 12."
    play = _play()
    if play is None:
        return None, "Nucleus Unlocked recording is unavailable in this build."
    client, launch = play
    try:
        folder = launch.ready_client()
        if not (client.known_facts(folder) or {}).get("record_video"):
            return None, "Update Nucleus Unlocked to a version that can record video."
        if not client.sys_directory(folder, playback=True).is_dir():
            return None, launch.REPLAY_NO_PLAYBACK
        iso = launch.retail_iso()
        if iso is None:
            return None, launch.NEEDS_ISO
    except (client.ClientError, launch.PlayError, OSError) as e:
        return None, str(e)
    return (folder, iso), None


def schedule(entry, freeze_at=None):
    """One sample per timeline frame, including beat nudges and any hold.

    Use the same piece boundaries and rounded counts as the editor. Sample
    fractional replay times between them, stopping at the trim or the held
    frame when a sample would go past it.
    """
    clip_end = entry["end_frame"]
    parts = pieces(entry, freeze_at)
    for i, (raw_from, raw_count, count) in enumerate(parts):
        start = replay_frame(entry, raw_from, freeze_at)
        end = replay_frame(entry, raw_from + raw_count - 1, freeze_at)
        # The next piece starts on the same replay frame for a hold or its lead-in.
        limit = replay_frame(entry, parts[i + 1][0], freeze_at) if i + 1 < len(parts) else clip_end
        if raw_count > 1 and start == end:
            limit = end
        for frame in range(count):
            yield min(limit, start + frame * raw_count / count)


def clean_work(path):
    path = Path(path)
    if path.name.startswith(".unlocked-clip-") and path.is_dir():
        shutil.rmtree(path)


def _run(job, args, output, *, cwd, progress, timeout, env=None):
    options = {**get_subprocess_args(), **child_procs.own_group()}
    # Always a filtered environment: the game's own (launch.game_environment) or the shared helper one.
    helper_env = options.pop("env")
    if env is None:
        env = helper_env
    elif os.name == "nt":
        options["creationflags"] |= subprocess.BELOW_NORMAL_PRIORITY_CLASS
    job.check_stop()
    # A file keeps a noisy or wedged child from blocking on an undrained pipe.
    with output.open("wb") as log:
        proc = child_procs.own(subprocess.Popen(args, cwd=cwd, stdin=subprocess.DEVNULL,
                                                stdout=log, stderr=subprocess.STDOUT, env=env, **options))
        last = 0
        deadline = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                job.check_stop()
                current = progress()
                if current > last:
                    last = current
                    deadline = time.monotonic() + timeout
                if time.monotonic() >= deadline:
                    raise RecordingError("Nucleus Unlocked recording stopped making progress.")
                time.sleep(POLL_SECONDS)
            job.check_stop()
            return proc.returncode
        finally:
            if proc.poll() is None:
                child_procs.stop_tree(proc)
                proc.wait()


def record(job, clip, *, ffmpeg, width, height, gop, span=None):
    """Record in isolated scratch, encode to the clip cache, and remove scratch."""
    source, reason = installed()
    if source is None:
        raise RecordingError(reason)
    client, launch = _play()

    folder, iso = source
    parent = clip.path.parent
    total = frame_count(clip.entry)
    work = parent / f".unlocked-clip-{uuid.uuid4().hex}"
    try:
        parent.mkdir(parents=True, exist_ok=True)
        # Budget more than RGB plus PNG overhead for every frame, with room for
        # the MP4 and the client's scratch files. Check the cache's actual drive.
        required = total * width * height * 4 + 64 * 1024**2
        free = shutil.disk_usage(parent).free
        if free < required:
            raise RuntimeError(f"Not enough disk space for Nucleus Unlocked recording "
                               f"({required / 1024**3:.2f} GB needed, {free / 1024**3:.2f} GB free).")
        job.check_stop()
        launch.check_retail_iso(iso)
        job.own("unlocked_clip", str(work), required=True)
        work.mkdir()
        images = work / "frames"
        plan = work / "schedule.txt"
        with plan.open("w", encoding="ascii", newline="\n") as lines:
            for i, sample in enumerate(schedule(clip.entry)):
                if i % 1024 == 0:
                    job.check_stop()
                lines.write(f"{sample:.9f}\n")

        command = launch.replay_command(
            client_folder=folder, replay=playable(clip.replay), retail_iso=iso, play_root=work,
            options=(client.FIGHTERS_DIR_OPTION, client.NO_DIALOGS_OPTION, client.NO_REMEMBER_ISO_OPTION),
            extra_args=("--backend", "d3d12", "--record-video", images, "--record-fps", FPS,
                        "--record-schedule", plan, "--record-size", f"{width}x{height}",
                        "--hidden", "--volume", "0", "--no-music", "--aspect", "4:3"))
        for directory in command.make_dirs:
            directory.mkdir(parents=True, exist_ok=True)
        count = 0
        name = clip.entry.get("name", "clip")
        job.progress(detail=f"Recording {name} in Nucleus Unlocked…", phase="recording", game_progress=0)

        def recording_progress():
            nonlocal count
            previous = count
            while count < total and (images / f"frame_{count:06}.png").is_file():
                count += 1
            if count != previous:
                ratio = count / total
                pct = span[0] + (span[1] - span[0]) * ratio if span else None
                job.progress(pct, game_progress=ratio)
            return count

        code = _run(job, command.args, command.console, cwd=command.cwd, progress=recording_progress,
                    timeout=120, env={**command.environment(), "MELEE_AGENT_COPY": "1"})
        if code == 5:
            raise RecordingError("Nucleus Unlocked refused this replay.")
        if code != 0:
            raise RecordingError(f"Nucleus Unlocked stopped recording (exit code {code}).")
        sidecar = json.loads((images / "frames.json").read_text(encoding="utf-8"))
        if (recording_progress() != total or len(sidecar["frames"]) != total
                or (sidecar["width"], sidecar["height"], sidecar["fps"]) != (width, height, FPS)):
            raise RecordingError("Nucleus Unlocked returned an incomplete recording.")

        job.progress(detail=f"Encoding {name}…", phase="cutting")
        partial, output = work / "clip.mp4", work / "encode.log"
        args = [ffmpeg, "-nostdin", "-y", "-v", "error", "-framerate", str(FPS),
                "-i", str(images / "frame_%06d.png"), "-frames:v", str(total), "-an",
                "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-g", str(gop), "-bf", "0",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-progress", "pipe:1", str(partial)]
        code = _run(job, args, output, cwd=work, progress=lambda: output.stat().st_size, timeout=120)
        counts = [int(line.removeprefix(b"frame=")) for line in output.read_bytes().splitlines()
                  if line.startswith(b"frame=")]
        if code != 0 or not partial.is_file() or not counts or counts[-1] != total:
            raise RecordingError("Could not encode all the Nucleus Unlocked recording's frames.")
        job.check_stop()
        file_retry.replace(partial, clip.path)
    except (OSError, ValueError, KeyError, TypeError, client.ClientError, launch.PlayError) as e:
        raise RecordingError(f"Nucleus Unlocked could not finish recording ({e}).") from e
    finally:
        if job.owned.get("unlocked_clip") == str(work):
            try:
                clean_work(work)
                job.release("unlocked_clip")
            except OSError:
                logger.warning("Could not remove Nucleus Unlocked recording scratch", exc_info=True)
