import importlib.util
import os
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]


def load_legacy_v2():
    """Import legacy/welch_vs_control_v2.py as a module (frozen reference)."""
    import matplotlib
    matplotlib.use("Agg")
    spec = importlib.util.spec_from_file_location("wvc_v2", REPO / "legacy" / "welch_vs_control_v2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def regression_data_dir():
    """Folder with cav31.xlsx / cav32.xlsx, from VSCTRL_REGRESSION_DATA (not in the repo)."""
    p = os.environ.get("VSCTRL_REGRESSION_DATA")
    return Path(p) if p and Path(p).is_dir() else None


def synthetic_groups(seed=1, ns=(6, 5, 5, 6, 7), sds=(3, 3, 10, 30, 8), shifts=(0, 1, 15, 60, 80)):
    rng = np.random.default_rng(seed)
    names = ["control"] + [f"T{i}" for i in range(1, len(ns))]
    return {g: rng.normal(s, sd, n) for g, n, sd, s in zip(names, ns, sds, shifts)}


# --- slow tests (Monte Carlo error-rate checks) run only with --runslow -------
def pytest_addoption(parser):
    parser.addoption("--runslow", action="store_true", default=False,
                     help="run slow Monte Carlo tests (familywise error, coverage)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--runslow"):
        return
    import pytest
    skip = pytest.mark.skip(reason="slow: use --runslow")
    for item in items:
        if "slow" in item.keywords:
            item.add_marker(skip)
