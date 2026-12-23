"""Check strategy G against the independent solver on real commits."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tests")]

from helpers import check_against_oracle  # noqa: E402
from impact.engine import ImpactEngine  # noqa: E402
from impact.extension import register  # noqa: E402
from studies.git_history import History, Repo  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--commits", type=int, default=600)
    parser.add_argument("--skip", type=int, default=100)
    parser.add_argument("--every", type=int, default=100)
    options = parser.parse_args()
    register()
    repo = Repo(options.repo)
    history = History(repo, options.commits, options.skip)
    steps = [history.first()]
    engine = ImpactEngine(steps, scratch=True)
    checked = 0
    for number, commit in enumerate(history.commits, 1):
        steps.append(history.step(commit))
        engine.update(steps[-1], "G")
        if number % options.every == 0:
            check_against_oracle(engine, steps)
            checked += 1
            print("solver agrees after commit", number, flush=True)
    repo.close()
    print(f"CLEAN: {checked} full states of {len(engine.decisions)} records agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
