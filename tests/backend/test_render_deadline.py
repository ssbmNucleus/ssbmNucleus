"""An install's portrait render has a time limit (issue 71): a renderer still
running at the deadline is killed, and a timeout is a failed render."""
import logging
import subprocess
import sys
import threading
import time
import zipfile
from contextlib import contextmanager

import pytest

import generate_csp
from core import active_portrait as ap
from shared.rendering import costume_assets, csp_pool

_HANG = [sys.executable, '-c', 'import time; time.sleep(60)']


def test_a_renderer_past_the_deadline_is_killed(tmp_path):
    started = time.monotonic()
    with generate_csp.render_deadline(0.5), pytest.raises(generate_csp.RenderTimeout):
        generate_csp._spawn_renderer(_HANG, str(tmp_path))
    # Popen's exit waits for the process, so returning at all means it was killed.
    assert time.monotonic() - started < 20


def test_no_renderer_starts_once_the_deadline_has_passed(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(generate_csp.subprocess, 'Popen', lambda *a, **kw: started.append(a))
    with generate_csp.render_deadline(0):
        with pytest.raises(generate_csp.RenderTimeout):
            generate_csp._spawn_renderer(_HANG, str(tmp_path))
    assert not started


def test_without_a_deadline_a_render_runs_to_the_end(tmp_path):
    result, _ = generate_csp._spawn_renderer([sys.executable, '-c', 'print("done")'], str(tmp_path))
    assert result.returncode == 0 and result.stdout.strip() == 'done'
    assert generate_csp.render_time_left() is None


def test_deadlines_are_per_thread_and_a_nested_one_keeps_the_earlier():
    with generate_csp.render_deadline(30):
        with generate_csp.render_deadline(60):
            assert generate_csp.render_time_left() <= 30
        other = []
        thread = threading.Thread(target=lambda: other.append(generate_csp.render_time_left()))
        thread.start()
        thread.join()
        assert other == [None]
    assert generate_csp.render_time_left() is None


def test_a_pooled_render_gets_only_the_time_that_is_left(monkeypatch):
    calls = []
    monkeypatch.setattr(csp_pool._Worker, 'render',
                        lambda w, args, timeout, until=None: calls.append((timeout, until)) or True)
    monkeypatch.setattr(csp_pool, '_output_looks_blank', lambda _: False)
    with csp_pool.CspRenderPool('fake', workers=1, job_timeout=90) as pool:
        before = time.monotonic()
        assert pool.render(['--csp', 'in.dat', 'out.png'], timeout=5) is True
        after = time.monotonic()
        assert pool.render(['--csp', 'in.dat', 'out.png']) is True
    (limit, until), plain = calls
    assert limit == 90 and before + 5 <= until <= after + 5   # the job ends by the caller's deadline
    assert plain == (90, None)


def test_a_pooled_render_with_no_free_worker_gives_up_at_its_deadline(monkeypatch):
    with csp_pool.CspRenderPool('fake', workers=1) as pool:
        held = pool._idle.get()          # the only worker is busy elsewhere
        try:
            started = time.monotonic()
            assert pool.render(['--csp', 'in.dat', 'out.png'], timeout=0.2) is False
            assert time.monotonic() - started < 5
        finally:
            pool._idle.put(held)


def test_the_install_rule_falls_back_when_the_render_times_out(tmp_path, monkeypatch):
    monkeypatch.setattr(ap, 'RENDER_LIMIT_S', 0.5)

    def hung_render():
        generate_csp._spawn_renderer(_HANG, str(tmp_path))
        return b'never'
    png, rendered = ap.install_portrait(hung_render, lambda: b'slot-portrait', label='test costume')
    assert (png, rendered) == (b'slot-portrait', False)


# ---- start-up timing, and what a timeout leaves behind ---------------------------

# The real interpreter, not a venv launcher, so a stand-in renderer's own pid is Popen's.
_PY = getattr(sys, '_base_executable', None) or sys.executable

# A stand-in --csp-server worker: READY after argv[1] seconds, then DONE for each job.
_WORKER = "\n".join([
    "import sys, time",
    "time.sleep(float(sys.argv[1]))",
    "print('READY', flush=True)",
    "for line in sys.stdin:",
    "    if line.startswith('QUIT'):",
    "        break",
    "    print('DONE' + chr(9) + line.rstrip().split(chr(9))[2], flush=True)",
])

# A stand-in one-shot renderer: like HSDRawViewer it opens csp_debug_<pid>.log in the
# temp folder first, then it never finishes.
_HANG_WITH_LOG = "\n".join([
    "import os, time",
    "folder = os.environ['TMP']",
    "open(os.path.join(folder, 'csp_debug_%d.log' % os.getpid()), 'w').write('log')",
    "open(os.path.join(folder, 'started'), 'w').write('yes')",
    "time.sleep(60)",
])


def _stand_in_workers(monkeypatch, start_up, stagger=0.0):
    """Pool workers that take `start_up` seconds to say READY, launched after a
    `stagger` second launch spacing. -> the processes started."""
    started = []
    real_popen = subprocess.Popen

    def popen(cmd, **kwargs):
        proc = real_popen([_PY, '-c', _WORKER, str(start_up)], **kwargs)
        started.append(proc)
        return proc

    @contextmanager
    def spaced(**_):
        time.sleep(stagger)
        yield
    monkeypatch.setattr(csp_pool.subprocess, 'Popen', popen)
    monkeypatch.setattr(csp_pool, 'staggered_launch', spaced)
    monkeypatch.setattr(csp_pool, '_output_looks_blank', lambda _: False)
    return started


def _renderer_temp(tmp_path, monkeypatch):
    """The renderers' temp folder (csp_logs.temp_dir), here a fresh one."""
    scratch = tmp_path / 'scratch'
    scratch.mkdir()
    for key in ('TMP', 'TEMP', 'TMPDIR'):
        monkeypatch.setenv(key, str(scratch))
    return scratch


def test_without_a_caller_deadline_a_cold_start_does_not_count_against_the_job(monkeypatch):
    # Import scans, texture-pack exports and HD preseed keep their timing: the job
    # limit starts once the job is sent, after the worker said READY.
    _stand_in_workers(monkeypatch, start_up=1.5)
    with csp_pool.CspRenderPool('fake', workers=1, job_timeout=1.0) as pool:
        assert pool.render(['--csp', 'in.dat', 'out.png']) is True


def test_with_a_caller_deadline_the_start_up_counts_and_ready_waits_no_longer(monkeypatch):
    monkeypatch.setattr(csp_pool, '_READY_TIMEOUT', 20.0)
    started = _stand_in_workers(monkeypatch, start_up=60, stagger=0.3)
    with csp_pool.CspRenderPool('fake', workers=1, job_timeout=90) as pool:
        began = time.monotonic()
        assert pool.render(['--csp', 'in.dat', 'out.png'], timeout=1.0) is False
        took = time.monotonic() - began
        stopped_at_deadline_is_a_fault = pool._all[0].failed
    assert took < 5                                   # not the 20 s READY limit
    assert stopped_at_deadline_is_a_fault is False    # so the worker's log is not kept
    assert len(started) == 1 and started[0].poll() is not None   # and the worker is gone


def test_a_timed_out_renderer_leaves_no_debug_log(tmp_path, monkeypatch):
    scratch = _renderer_temp(tmp_path, monkeypatch)
    with generate_csp.render_deadline(3.0), pytest.raises(generate_csp.RenderTimeout) as stopped:
        generate_csp._run_render_process([_PY, '-c', _HANG_WITH_LOG], str(tmp_path), str(tmp_path / 'out.png'))
    assert stopped.value.pid is not None
    assert (scratch / 'started').exists()               # it ran and opened its log...
    assert not list(scratch.glob('csp_debug_*.log'))    # ...which went with it


def test_a_render_timeout_is_one_warning_line_with_no_traceback(tmp_path, monkeypatch, caplog):
    scratch = _renderer_temp(tmp_path, monkeypatch)
    # The real one-shot path (generate_single_csp_internal) with its DAT readers stubbed,
    # reached through the Vault's own render (build_csp_and_stock).
    monkeypatch.setattr(generate_csp, '_renderer_command', lambda *a, **kw: [_PY, '-c', _HANG_WITH_LOG])
    monkeypatch.setattr(generate_csp, 'normalized_render_dat', lambda dat, character: (dat, None))
    monkeypatch.setattr(generate_csp, 'model_is_replacement', lambda *a, **kw: False)
    monkeypatch.setattr(generate_csp, 'low_poly_dobjs', lambda *a, **kw: None)
    monkeypatch.setattr(generate_csp, 'skeleton_is_deformed', lambda *a, **kw: False)
    monkeypatch.setattr(generate_csp, '_gw_diffuse_args', lambda *a, **kw: [])
    monkeypatch.setattr(generate_csp, 'get_active_pool', lambda: None)
    monkeypatch.setattr(costume_assets, 'generate_csp', lambda dat, **kw:
                        generate_csp.generate_single_csp_internal(dat, 'Mario', costume_slot=0))
    framed = []
    monkeypatch.setattr(costume_assets, '_fitted_portrait', lambda *a: framed.append(a))
    vanilla = tmp_path / 'vanilla'
    (vanilla / 'Mario' / 'PlMrNr').mkdir(parents=True)
    (vanilla / 'Mario' / 'PlMrNr' / 'csp.png').write_bytes(b'vanilla-mario')
    monkeypatch.setattr(ap, 'VANILLA_ASSETS_DIR', vanilla)
    monkeypatch.setattr(ap, 'RENDER_LIMIT_S', 3.0)
    costume = tmp_path / 'mario-mod.zip'
    with zipfile.ZipFile(costume, 'w') as z:
        z.writestr('PlMrNrMod.dat', b'costume-payload')

    with caplog.at_level(logging.DEBUG):
        png, rendered = ap.costume_portrait('Mario', costume)
    assert (png, rendered) == (b'vanilla-mario', False)
    loud = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert [r.levelno for r in loud] == [logging.WARNING], [r.getMessage() for r in loud]
    assert 'limit' in loud[0].getMessage()
    assert not any(r.exc_info for r in caplog.records)
    assert not framed                                    # no second render after the deadline
    assert not list(scratch.glob('csp_debug_*.log'))
