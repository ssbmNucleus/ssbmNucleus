"""assemble.py pure-helper tests (no Dolphin, subprocess mocked)."""
from pathlib import Path

from tracker.video.combo_video import assemble, store


def inline_graph(cmd):
    """The command with its filter graph file read back inline as -filter_complex (the file goes after the run)."""
    for flag in ("-/filter_complex", "-filter_complex_script"):
        if flag in cmd:
            i = cmd.index(flag)
            return [*cmd[:i], "-filter_complex", Path(cmd[i + 1]).read_text(encoding="utf-8"), *cmd[i + 2:]]
    return cmd


def _capture_cmd(monkeypatch):
    calls = []

    def fake_run(cmd, timeout=None):
        calls.append(inline_graph(cmd))
        class R:
            returncode = 0
            stderr = b""
            stdout = b"frame=601\nprogress=end\n"
        # _cut_clip / _assemble check for the output file
        out = Path(cmd[-1])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"mp4")
        return R()

    monkeypatch.setattr(assemble, "_run_ffmpeg", fake_run)
    monkeypatch.setattr(assemble, "_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setitem(assemble._GRAPH_OPTION, "ffmpeg", "-/filter_complex")
    return calls


def test_cut_clip_frame_math(tmp_path, monkeypatch):
    calls = _capture_cmd(monkeypatch)
    entry = {"start_frame": -122, "end_frame": 478}  # the first frame in the dump on
    out = tmp_path / "clip.mp4"
    dump = tmp_path / "framedump0.avi"     # 601 frame slots (RIFF, then a movi list)
    dump.write_bytes(b"RIFF" + bytes(4) + b"AVI LIST" + bytes(4) + b"movi" + b"00dc\x01\x00\x00\x00x\x00" * 601)
    assemble._cut_clip(str(dump), entry, out)
    vf = calls[0][calls[0].index("-vf") + 1]
    # -122 → dump slot 0; 478 → dump slot 600; trim end is exclusive, and it
    # counts slots: fps lays the dump on its timeline before the trim
    assert vf.startswith("fps=60:start_time=0,trim=start_frame=0:end_frame=601,")
    assert "960:720" in vf
    # the editor seeks these frame by frame: no B-frames, a keyframe each 30
    cmd = calls[0]
    assert cmd[cmd.index("-bf") + 1] == "0" and cmd[cmd.index("-g") + 1] == "30"
    assert "+faststart" in cmd


def test_assemble_applies_fades_without_overlapping_frames(tmp_path, monkeypatch):
    calls = _capture_cmd(monkeypatch)
    entries = [
        {"start_frame": 10, "end_frame": 309},
        {"start_frame": 0, "end_frame": 239, "transition": "fade"},
    ]
    clips = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    for c in clips:
        c.write_bytes(b"x")
    out = tmp_path / "final.mp4"
    music = {"offset": 1.5, "volume": 55, "fade_out": 0.5}
    assemble._assemble(entries, clips, tmp_path / "song.mp3", out, music)
    cmd = calls[0]
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "fade=t=out:start_frame=287:nb_frames=12" in fc
    assert "fade=t=in:start_frame=0:nb_frames=12" in fc
    assert "concat=n=2:v=1:a=0,settb=1/60,setpts=N" in fc
    assert "end_sample=432000" in fc and "atrim=start=1.5" in fc and "volume=0.55" in fc
    assert "afade=t=out:st=8.500000000:d=0.500000000" in fc
    assert "-shortest" not in cmd and out.exists()


def test_assemble_contiguous_no_extras(tmp_path, monkeypatch):
    calls = _capture_cmd(monkeypatch)
    entries = [
        {"start_frame": 0, "end_frame": 300},
        {"start_frame": 8, "end_frame": 300},
    ]
    clips = [tmp_path / "a.mp4", tmp_path / "b.mp4"]
    for c in clips:
        c.write_bytes(b"x")
    assemble._assemble(entries, clips, None, tmp_path / "o.mp4", {})
    fc = calls[0][calls[0].index("-filter_complex") + 1]
    assert "fade=" not in fc and "[aout]" not in fc
    assert "concat=n=2" in fc


def test_start_export_refuses_unknown_timeline(tmp_path, monkeypatch):
    from tracker.store import indexer
    monkeypatch.setattr(indexer, "DB_PATH", tmp_path / "db.sqlite")
    monkeypatch.setattr(store, "SONGS_DIR", tmp_path / "songs")
    job_id, err = assemble.start_export(424242)
    assert job_id is None and "timeline" in err
