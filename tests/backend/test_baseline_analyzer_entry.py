import runpy

import pytest

from tests.paths import REPO
from tracker.stats import analyzer


def test_offline_miner_uses_tracker_analyzer():
    entry = REPO / 'tools/rank-baselines/analyzer_v2.py'
    if not entry.is_file():
        pytest.skip('tools/rank-baselines is outside this checkout')
    assert runpy.run_path(str(entry))['analyze_game'] is analyzer.analyze_game
