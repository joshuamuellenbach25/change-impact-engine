"""Strategy G, added after the frozen six-strategy study. Importing this changes nothing.

Call `register()` to make "G" available next to A to F. It lives in its own folder because the
study's code fingerprint covers the other folders, and the finished evidence must keep matching.
"""

from types import SimpleNamespace

from ..algorithms import STRATEGIES
from . import ledger


def register(ablation: bool = False) -> None:
    """Add G. With `ablation`, also add N: strategy B with only G's cheaper order repair."""
    STRATEGIES[ledger.ID] = ledger
    if ablation:
        STRATEGIES["N"] = SimpleNamespace(
            ID="N", NAME="B with net order repair",
            run=lambda context: ledger.run(context, ledger.NetRun))
