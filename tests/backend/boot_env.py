"""Environment for tests that boot the Flask app in a child process."""
import os

from tests.paths import BACKEND


def backend_boot_env(data, **settings):
    data.mkdir()
    env = {key: value for key, value in os.environ.items() if not key.startswith('NUCLEUS_')}
    # Keep the test runner's dependency paths and startup hooks when starting
    # a fresh interpreter, with this checkout's backend first on the path.
    pythonpath = os.pathsep.join(filter(None, (str(BACKEND), env.get('PYTHONPATH'))))
    env.update(settings)
    env.update(PYTHONPATH=pythonpath, NUCLEUS_DATA_ROOT=str(data),
               NUCLEUS_ALLOW_DEV_DATA_ROOT='1', NUCLEUS_WORKER='1')
    return env
