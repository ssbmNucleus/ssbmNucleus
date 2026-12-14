"""python -m tools.combo_video.cine {render,batch,hero,moments} ..."""
import argparse
import json
import sys
from pathlib import Path

from . import replay as replays
from .render import DEFAULTS, hero_jobs, render, render_batch


def _opts(a):
    return {"iso": a.iso, "work": a.work, "scale": a.scale, "widescreen": a.widescreen,
            "hud": not a.no_hud, "names": not a.no_names, "music": not a.no_music,
            "shake": not a.no_shake, "audio": a.audio, "audio_offset": a.audio_offset,
            "height": a.height, "crf": a.crf, "codec": a.codec, "keep_dump": a.keep_dump,
            "sheet": a.sheet}


def _spec(a):
    spec = {}
    if a.spec:
        text = Path(a.spec).read_text(encoding="utf-8") if Path(a.spec).exists() else a.spec
        spec = json.loads(text)
    if a.camera:
        spec["camera"] = a.camera
    if a.port:
        spec.setdefault("target", {})["port"] = a.port
    if a.freeze:
        at, n = a.freeze.split(":")
        spec.setdefault("freeze", []).append({"at": int(at), "frames": int(n)})
    if a.slowmo:
        lo, hi, f = a.slowmo.split(":")
        spec.setdefault("slowmo", []).append({"from": int(lo), "to": int(hi), "factor": int(f)})
    return spec


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m tools.combo_video.cine",
                                description="Cinematic camera renders of Slippi replays.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(q):
        q.add_argument("replay")
        q.add_argument("--iso")
        q.add_argument("--work", help="kit + dump folder (default app/scratch/cine)")
        q.add_argument("--scale", type=int, default=DEFAULTS["scale"], choices=(1, 2, 3))
        q.add_argument("--widescreen", action="store_true")
        q.add_argument("--no-hud", action="store_true")
        q.add_argument("--no-names", action="store_true")
        q.add_argument("--no-music", action="store_true")
        q.add_argument("--no-shake", action="store_true")
        q.add_argument("--audio", action="store_true")
        q.add_argument("--audio-offset", type=float, default=DEFAULTS["audio_offset"])
        q.add_argument("--height", type=int)
        q.add_argument("--crf", type=int, default=DEFAULTS["crf"])
        q.add_argument("--codec", default=DEFAULTS["codec"], choices=("auto", "ffv1", "mpeg4"))
        q.add_argument("--keep-dump", action="store_true")
        q.add_argument("--sheet", action="store_true", help="also write a contact sheet")

    r = sub.add_parser("render", help="one shot")
    common(r)
    r.add_argument("--start", type=int, required=True)
    r.add_argument("--end", type=int, required=True)
    r.add_argument("--out", required=True)
    r.add_argument("--spec", help="shot spec JSON (file or inline)")
    r.add_argument("--camera", help="game | orbit | hero | behind | push_in | custom")
    r.add_argument("--port", type=int)
    r.add_argument("--freeze", help="AT:FRAMES")
    r.add_argument("--slowmo", help="FROM:TO:FACTOR")

    b = sub.add_parser("batch", help="several shots of one replay, one boot where possible")
    common(b)
    b.add_argument("shots", help='JSON list of shot specs, each with "out"')

    h = sub.add_parser("hero", help="staged hero shots of one fighter")
    common(h)
    h.add_argument("--who", default="1", help="port, connect code")
    h.add_argument("--out-dir", required=True)
    h.add_argument("--count", type=int, default=3)
    h.add_argument("--length", type=int, default=150)
    h.add_argument("--costume", type=int)

    m = sub.add_parser("moments", help="list stretches where a fighter is alone in an action")
    m.add_argument("replay")
    m.add_argument("--who", default="1")
    m.add_argument("--kind", default="taunt", choices=sorted(replays.STATES))

    a = p.parse_args(argv)
    who = (int(a.who) if str(a.who).isdigit() else a.who) if hasattr(a, "who") else None
    if a.cmd == "moments":
        print(json.dumps(replays.find_moments(replays.load(a.replay), who, a.kind)))
        return 0
    if a.cmd == "render":
        out = render(a.replay, a.start, a.end, _spec(a), a.out, _opts(a))
        print(json.dumps({"out": out["output"], "frames": out["frames"]["written"],
                          "seconds": out["seconds"]}))
        return 0
    if a.cmd == "batch":
        items = json.loads(Path(a.shots).read_text(encoding="utf-8"))
        jobs = [({k: v for k, v in s.items() if k != "out"}, s["out"]) for s in items]
        render_batch(a.replay, jobs, _opts(a))
        return 0
    if a.cmd == "hero":
        jobs, rp = hero_jobs(a.replay, who, a.out_dir, count=a.count, length=a.length,
                             costume=a.costume)
        if not jobs:
            print("no stretch where the fighter is alone", file=sys.stderr)
            return 1
        render_batch(rp, jobs, _opts(a))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
