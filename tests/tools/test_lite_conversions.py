"""The viewer's state boundaries, stage edges and move labels mirror Tracker."""
import json
import subprocess

import pytest

from tests.paths import BACKEND, REPO


@pytest.mark.slow
def test_conversion_tables_match_analyzer(monkeypatch):
    monkeypatch.syspath_prepend(str(BACKEND))
    from tracker.stats import analyzer

    names = ["DAMAGE_STATES", "DOWN_STATES", "GRABBED", "THROWN", "TUMBLE",
             "STAGE_EDGE", "ATTACK_NAMES"]
    script = """
        import * as tables from './app/frontend/src/tracker/replays/liteDeriver/constants.js'
        const names = JSON.parse(process.argv[1])
        console.log(JSON.stringify(Object.fromEntries(names.map(name => {
          const value = tables[name]
          return [name, value instanceof Set ? [...value].sort((a, b) => a - b) : value]
        }))))
    """
    actual = subprocess.check_output(
        ["node", "--input-type=module", "-e", script, json.dumps(names)], cwd=REPO)
    expected = {name: getattr(analyzer, name) for name in names}
    assert json.loads(actual) == json.loads(json.dumps(expected, default=sorted))
