"""Standalone Linux subreaper for one Play launch and its descendants."""

import ctypes
import io
import json
import os
import select
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil


def _identity(process):
    return {'pid': process.pid, 'created': process.create_time(), 'exe': process.exe()}


class LinuxWatch:
    def __init__(self, command):
        from core.child_env import child_environment

        frozen = getattr(sys, 'frozen', False)
        args = [sys.executable, '--play-watch'] if frozen else [sys.executable, str(Path(__file__).resolve())]
        # A one-file build needs its own extraction because this process can outlive the backend.
        env = child_environment(same_program=frozen, extra={'PYINSTALLER_RESET_ENVIRONMENT': '1'} if frozen else None)
        config = dict(args=command.args, env=command.environment(), console=command.console)
        worker = subprocess.Popen(args, cwd=command.cwd, env=env, start_new_session=True, bufsize=0,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=worker.wait, name='play-linux-reaper', daemon=True).start()
        self.output = worker.stdout
        try:
            with io.BufferedWriter(worker.stdin) as config_pipe:
                config_pipe.write(json.dumps(config, default=os.fspath).encode())
            first = self._read()
            self.process = first['process']
            self.supervisor = first['supervisor']
        except BaseException:
            self.output.close()
            raise

    def _read(self):
        line = self.output.readline()
        if not line:
            raise OSError('The Linux game watcher exited unexpectedly.')
        update = json.loads(line)
        if 'error' in update:
            raise OSError(update['error'])
        return update

    def events(self, should_stop, poll):
        with self.output:
            while not should_stop():
                if select.select([self.output], [], [], poll)[0]:
                    update = self._read()
                    yield update
                    if 'exitCode' in update:
                        return


def _send(**event):
    try:
        os.write(sys.stdout.fileno(), (json.dumps(event) + '\n').encode())
    except BrokenPipeError:
        pass  # Nucleus closed. Keep reaping until the game and its descendants exit.


def _game_children(supervisor, pid, exe, session):
    """Keep candidate restarts for their exit status and reap every other exited child."""
    candidates = []
    name = Path(exe).name
    for child in supervisor.children():
        if child.pid == pid:
            continue
        try:
            if child.name() == name and os.getsid(child.pid) == session:
                try:
                    child_exe = child.exe()
                except psutil.ZombieProcess:
                    # Linux has already removed /proc/<pid>/exe for an exited replacement.
                    child_exe = exe
                if child_exe == exe:
                    candidates.append((child.create_time(), child.pid))
                    continue
        except (psutil.Error, OSError):
            pass  # A helper may have changed its credentials before exit.
        try:
            os.waitpid(child.pid, os.WNOHANG)
        except ChildProcessError:
            pass
    return candidates


def _follow(game, exe, supervisor):
    session = os.getsid(0)
    pid = game.pid
    while True:
        if game.returncode is None:
            code = game.poll()
        else:
            done, status = os.waitpid(pid, os.WNOHANG)
            code = os.waitstatus_to_exitcode(status) if done else None
        if code is None:
            if os.waitid(os.P_ALL, 0, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                _game_children(supervisor, pid, exe, session)
            time.sleep(0.25)
            continue
        if code != 0:
            return code
        candidates = _game_children(supervisor, pid, exe, session)
        if not candidates:
            return code
        created, pid = min(candidates)
        _send(process={'pid': pid, 'created': created, 'exe': exe})


def main():
    try:
        config = json.load(sys.stdin)
        # PR_SET_CHILD_SUBREAPER is process-wide. Only this process starts the game, so
        # it owns every wait here and cannot steal a status from a backend subprocess.
        prctl = ctypes.CDLL(None, use_errno=True).prctl
        if prctl(36, 1, 0, 0, 0) != 0:
            raise OSError(ctypes.get_errno(), 'Could not watch Linux game restarts')
        args = config['args']
        console = config['console'] or os.devnull
        supervisor = psutil.Process()
        identity = _identity(supervisor)
        with open(console, 'wb') as output:
            game = subprocess.Popen(args, env=config['env'], stdin=subprocess.DEVNULL, stdout=output,
                                    stderr=subprocess.STDOUT)
        exe = os.path.realpath(args[0])
        _send(process={'pid': game.pid, 'created': psutil.Process(game.pid).create_time(), 'exe': exe},
              supervisor=identity)
        code = _follow(game, exe, supervisor)
        _send(exitCode=code)
    except (OSError, ValueError, psutil.Error) as error:
        _send(error=str(error))
        result = 1
    else:
        result = 0
    # A game helper can outlive the game window. Its exit still belongs to us.
    while True:
        try:
            os.waitpid(-1, 0)
        except ChildProcessError:
            return result


if __name__ == '__main__':
    raise SystemExit(main())
