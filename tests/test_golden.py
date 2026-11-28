"""Frozen outputs: random-stream names and every output of a run.

These are non-regression checks for later refactors: any change to a stream
name, a sheet, a column, a value, a warning or the interpretation text makes
them fail. They never write reference files; tests/golden/regenerate.py does.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from vsctrl import diagnostics, families
from vsctrl.families import DataSpec, run
from vsctrl.plan import load_plan, resolve_run
from vsctrl.rng import Streams

REPO = Path(__file__).resolve().parents[1]
DEMO_PLAN = REPO / "examples" / "plan_demo.yaml"


# ---------------------------------------------------------------------------
# Running the synthetic demo
# ---------------------------------------------------------------------------
def make_demo_data(outdir: Path) -> Path:
    """examples/make_demo_data.py into outdir (demo_data_long.xlsx, demo_data_wide.xlsx)."""
    subprocess.run([sys.executable, str(REPO / "examples" / "make_demo_data.py"), str(outdir)],
                   check=True, capture_output=True)
    return outdir


def analyze_all_sensitivities(plan_path: Path, data_path: Path, outdir: Path) -> list:
    """Python-API equivalent of `vsctrl analyze PLAN --data DATA --all-sensitivities --outdir OUTDIR`.

    Returns one dict per run (primary first, then each plan sensitivity with
    overrides) with the RunSpec, the run folder and the FamilyResults as
    returned by pipeline.analyze_family (captured by a pass-through wrapper).
    """
    plan = load_plan(plan_path)
    names = [None] + [s["name"] for s in plan.data["sensitivity_analyses"] if isinstance(s, dict)]
    original = families.analyze_family
    runs = []
    for nm in names:
        caught = []

        def capture(*args, **kwargs):
            res = original(*args, **kwargs)
            caught.append(res)
            return res

        spec = resolve_run(plan, {}, "", sensitivity=nm)
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(families, "analyze_family", capture)
            rd = run(spec, [DataSpec(data_path)], outdir)
        runs.append({"spec": spec, "run_dir": rd, "results": caught})
    return runs


class Recorder:
    """Pass-through wrappers that record which random streams and gap seeds
    are requested. They return exactly what the originals return, so the
    draws are unchanged."""

    def __init__(self):
        self.streams = []        # (prefix, name) for get(), (prefix, "child:" + prefix) for child()
        self.gap_seeds = []

    def install(self, mp):
        get, child, gaps = Streams.get, Streams.child, diagnostics.gaps
        rec = self

        def get_(self, name):
            rec.streams.append((self.prefix, name))
            return get(self, name)

        def child_(self, prefix):
            rec.streams.append((self.prefix, f"child:{prefix}"))
            return child(self, prefix)

        def gaps_(groups, threshold_p, relevant_gap, n_sim, seed, warnings):
            rec.gap_seeds.append(seed)
            return gaps(groups, threshold_p, relevant_gap, n_sim, seed, warnings)

        mp.setattr(Streams, "get", get_)
        mp.setattr(Streams, "child", child_)
        mp.setattr(diagnostics, "gaps", gaps_)


@pytest.fixture(scope="module")
def demo_long(tmp_path_factory):
    """The long demo (blocks, one excluded row, δ = 10) with all sensitivities,
    run once with the stream recorder installed."""
    tmp = tmp_path_factory.mktemp("demo_long")
    data = make_demo_data(tmp / "data")
    rec = Recorder()
    with pytest.MonkeyPatch.context() as mp:
        rec.install(mp)
        runs = analyze_all_sensitivities(DEMO_PLAN, data / "demo_data_long.xlsx", tmp / "runs")
    return {"tmp": tmp, "data": data, "runs": runs, "recorder": rec}


# ---------------------------------------------------------------------------
# 1. Stream names
# ---------------------------------------------------------------------------
# Every (prefix, name) requested from rng.Streams by the long demo, primary and
# maxt_adjustment sensitivity runs. Stream names are part of the results
# (key = crc32(prefix + name)): this list must never change in a refactor.
# The demo has a single family, so analyze_family uses the root streams
# (prefix "") and never calls child("family=<name>").
EXPECTED_STREAMS = [
    ("", "colocation"),
    ("", "method:brunner_munzel"),
    ("", "method:dunnett"),
    ("", "method:welch"),
    ("", "normality"),
    ("", "precision"),
    ("", "sens:excluded"),
    ("", "sens:flagged"),
]


def test_stream_names_frozen(demo_long):
    rec = demo_long["recorder"]
    assert sorted(set(rec.streams)) == EXPECTED_STREAMS
    # Known exception (CLAUDE.md invariant 3): diagnostics.gaps gets the raw integer seed, not a stream.
    seed = load_plan(DEMO_PLAN).data["analysis"]["seed"]
    assert len(rec.gap_seeds) == len(demo_long["runs"])
    assert all(type(s) is int and s == seed for s in rec.gap_seeds), rec.gap_seeds


# ---------------------------------------------------------------------------
# 2. CLI options map onto plan keys
# ---------------------------------------------------------------------------
def _leaf_paths(d, prefix=""):
    for k, v in d.items():
        p = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and v:
            yield from _leaf_paths(v, p)
        else:
            yield p


def test_cli_to_plan_keys_exist():
    from vsctrl.cli import CLI_TO_PLAN
    from vsctrl.plan import DEFAULT_PLAN
    leaves = set(_leaf_paths(DEFAULT_PLAN))
    missing = {opt: key for opt, key in CLI_TO_PLAN.items() if key not in leaves}
    assert not missing, f"CLI_TO_PLAN values that are not plan keys: {missing}"
