"""Run the shared Tracker replay analyzer from a repository checkout."""
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2] / "app/backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

if __name__ == "__main__":
    from runpy import run_module

    run_module("tracker.stats.analyzer", run_name="__main__")
else:
    from tracker.stats.analyzer import analyze_game
