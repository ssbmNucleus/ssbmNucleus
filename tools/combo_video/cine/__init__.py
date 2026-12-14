"""Cinematic camera renders of Slippi replays, outside the editor.

    from tools.combo_video.cine import render
    render(replay, start_frame, end_frame, {"camera": "orbit", "target": {"port": 1}},
           "out.mp4", {"hud": False, "widescreen": True, "scale": 3})

CLI: python -m tools.combo_video.cine --help (from the repo root).
Shot specs: shots.py. The camera hook: hook.py / cine_hook.s. Dolphin: dolphin.py.
"""
from .render import contact_sheet, hero_jobs, render, render_batch

__all__ = ["contact_sheet", "hero_jobs", "render", "render_batch"]
