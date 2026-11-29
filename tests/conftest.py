import importlib.util
import os
from pathlib import Path

import numpy as np
import pytest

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


# --- git commit in run manifests ---------------------------------------------
# families._git_commit runs two git subprocesses per run (slow on WSL drives).
# Every run in the suite records GIT_COMMIT_STUB instead; the value is masked
# in all snapshot comparisons. Session scope, so that the session fixtures
# below are covered too. A test marked real_git gets the real function back.
GIT_COMMIT_STUB = "0000000-test"


@pytest.fixture(scope="session", autouse=True)
def _stub_git_commit():
    from vsctrl import families
    with pytest.MonkeyPatch.context() as mp:
        real = families._git_commit
        mp.setattr(families, "_git_commit", lambda: GIT_COMMIT_STUB)
        yield real


@pytest.fixture(autouse=True)
def _real_git_opt_out(request, _stub_git_commit, monkeypatch):
    if request.node.get_closest_marker("real_git"):
        from vsctrl import families
        monkeypatch.setattr(families, "_git_commit", _stub_git_commit)


# --- analyses run once per session and shared between tests -----------------
# Each fixture runs one distinct analysis once. Tests that use it only read
# its run folder and returned values; they must not mutate them.
@pytest.fixture(scope="session")
def demo_root(tmp_path_factory):
    """examples/make_demo_data.py, run once: <root>/data holds demo_data_long.xlsx
    and demo_data_wide.xlsx; both demo cases write their runs to <root>/runs."""
    from test_golden import make_demo_data
    root = tmp_path_factory.mktemp("demo")
    make_demo_data(root / "data")
    return root


@pytest.fixture(scope="session")
def demo_long(demo_root):
    """The long demo (blocks, one excluded row, δ = 10) with all sensitivities,
    run once with the stream recorder installed; the recorder keeps the
    recorded (prefix, name) list and gap seeds as tuples."""
    from test_golden import Recorder, run_demo
    rec = Recorder()
    with pytest.MonkeyPatch.context() as mp:
        rec.install(mp)
        demo = run_demo("long", demo_root, generate=False)
    rec.streams, rec.gap_seeds = tuple(rec.streams), tuple(rec.gap_seeds)
    return {**demo, "recorder": rec}


@pytest.fixture(scope="session")
def demo_wide(demo_root):
    from test_golden import run_demo
    return run_demo("wide", demo_root, generate=False)


@pytest.fixture(scope="session")
def few_shared_run(tmp_path_factory):
    """test_warning_codes._few_shared_run (DrugB shares 2 blocks with the
    control), run once. Keeps the RunSpec, the data specs, the run folder,
    the run-level warnings families.run passes to the reports (as a tuple)
    and the WriteResult of families.write_run. Run with figures=False: its
    users (test_dedup, test_warning_codes) read only warnings, never figures;
    test_families_phases checks its output inventory."""
    from test_warning_codes import _few_shared_run
    from vsctrl import families, report
    from vsctrl.families import run
    tmp = tmp_path_factory.mktemp("few_shared")
    spec, specs = _few_shared_run(tmp)
    seen = {}
    real = report.write_interpretation
    real_write_run = families.write_run

    def spy(path, header_lines, fam_results, label, diff, global_warnings):
        seen["global"] = tuple(global_warnings)
        return real(path, header_lines, fam_results, label, diff, global_warnings)

    def write_run_spy(*args, **kwargs):
        seen["write_result"] = real_write_run(*args, **kwargs)
        return seen["write_result"]

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(report, "write_interpretation", spy)
        mp.setattr(families, "write_run", write_run_spy)
        rd = run(spec, specs, tmp / "runs", figures=False)
    return {"spec": spec, "specs": specs, "run_dir": rd, "global_warnings": seen["global"],
            "write_result": seen["write_result"]}
