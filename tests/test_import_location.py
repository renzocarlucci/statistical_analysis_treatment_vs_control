"""The tests must exercise the code of the checkout (or worktree) they run in,
not whatever copy of vsctrl the environment's editable install points at."""

from pathlib import Path

import vsctrl


def test_vsctrl_imported_from_this_checkout():
    repo = Path(__file__).resolve().parents[1]
    location = Path(vsctrl.__file__).resolve()
    assert location.is_relative_to(repo), f"vsctrl imported from {location}, outside {repo}"
