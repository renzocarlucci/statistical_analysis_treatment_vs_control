"""The steps of pipeline.analyze_family, called directly (no run folder).

Each step returns (result, warnings, extras). These tests pin each step's
result type and warning codes on small synthetic groups, the position of
DIAG_ROBUST_Z_FLAGGED at the end of sens_flagged, that conditional streams
are requested only when their step runs, and (on golden scenario S1) that
concatenating the steps' warnings and extras in step order gives exactly
FamilyResult.warnings / extras.
"""

import copy

import numpy as np
import pandas as pd
import pytest

from vsctrl import inference as I
from vsctrl import pipeline as P
from vsctrl.families import DataSpec, load_inputs
from vsctrl.io import LONG_COLUMNS, to_family
from vsctrl.plan import DEFAULT_PLAN, load_plan, resolve_run
from vsctrl.rng import Streams
from vsctrl.warn import RunWarning

GAP_EXTRA = "Gap check: no δ or relevant gap declared"


def make_long(blocks=True, outliers=True, excluded=True, small=False, seed=7) -> pd.DataFrame:
    """control/T1/T2 in long format. outliers: one robust-z outlier in T1 and
    one in the control, both in block b1. excluded: one technically excluded
    control row (reason PIPET). small: T2 has n = 4."""
    rng = np.random.default_rng(seed)
    rows = []
    spec = {"control": (10, 2, 8), "T1": (14, 2, 8), "T2": (30, 8, 4 if small else 8)}
    for g, (m, sd, n) in spec.items():
        for i in range(n):
            rows.append({"family": None, "group": g, "value": float(m + rng.normal(0, sd)),
                         "block": f"b{i % 4 + 1}" if blocks else None, "date": None,
                         "measurement_id": None, "excluded": False, "exclusion_reason": None,
                         "source": "synthetic", "row": len(rows) + 2})
    df = pd.DataFrame(rows, columns=LONG_COLUMNS)
    if outliers:
        df.loc[df.index[df["group"] == "T1"][0], "value"] = 60.0
        df.loc[df.index[df["group"] == "control"][0], "value"] = 40.0
    if excluded:
        df = pd.concat([df, pd.DataFrame([{**rows[0], "value": 99.0, "excluded": True,
                                           "exclusion_reason": "PIPET", "row": len(rows) + 2}])],
                       ignore_index=True)
    df.attrs["format"] = "long"
    return df


def make_eff(**analysis) -> dict:
    eff = copy.deepcopy(DEFAULT_PLAN)
    eff["analysis"].update({"n_sim": {"maxt": 500, "normality": 200, "permutation_mc": 500, "gap": 200,
                                      "colocation": 200}, **analysis})
    return eff


def codes(warnings):
    assert all(isinstance(w, RunWarning) for w in warnings)
    return [w.code for w in warnings]


def never(*_):
    raise AssertionError("stream requested although the step does not run")


@pytest.fixture(scope="module")
def full():
    """Blocks, two flagged values, one excluded row: diagnose + primary done."""
    long = make_long()
    eff = make_eff()
    cfg = P.inference_config(eff)
    fam = to_family(long, control="control")
    s = Streams(1)
    dg, w_dg, x_dg = P.diagnose(fam, eff["analysis"], eff["thresholds"], eff["response"], s.get("normality"))
    pr, w_pr, x_pr = P.primary_analysis(fam.groups, "control", "welch", "holm", cfg, eff["sensitivity_analyses"],
                                        True, dg.var_glob, eff["thresholds"], lambda m: s.get(f"method:{m}"))
    return {"long": long, "eff": eff, "cfg": cfg, "fam": fam, "s": s, "dg": dg, "w_dg": w_dg, "x_dg": x_dg,
            "pr": pr, "w_pr": w_pr, "x_pr": x_pr}


@pytest.fixture(scope="module")
def plain():
    """No blocks, no flagged values, no excluded rows, T2 with n = 4."""
    long = make_long(blocks=False, outliers=False, excluded=False, small=True)
    eff = make_eff()
    fam = to_family(long, control="control")
    dg, w, x = P.diagnose(fam, eff["analysis"], eff["thresholds"], eff["response"], Streams(1).get("normality"))
    return {"long": long, "eff": eff, "cfg": P.inference_config(eff), "fam": fam, "dg": dg, "w": w, "x": x}


# ---------------------------------------------------------------------------
# One test per step
# ---------------------------------------------------------------------------
def test_diagnose(full, plain):
    assert isinstance(full["dg"], P.Diagnosis)
    assert codes(full["w_dg"]) == ["DIAG_NORMALITY_DOUBTFUL", "DIAG_QQ_ENVELOPE",
                                   "DIAG_GAP_SINGLE_VALUE", "DIAG_GAP_SINGLE_VALUE"]
    assert len(full["x_dg"]) == 1 and full["x_dg"][0].startswith(GAP_EXTRA)
    assert len(full["dg"].outl) == 2 and sum(int(m.sum()) for m in full["dg"].masks.values()) == 2
    assert isinstance(plain["dg"], P.Diagnosis)
    assert codes(plain["w"]) == ["DIAG_SMALL_N"]


def test_primary_analysis(full):
    pr = full["pr"]
    assert isinstance(pr, P.PrimaryResult)
    assert list(pr.results) == ["welch", "brunner_munzel", "dunnett"]
    assert pr.primary is pr.results["welch"] and pr.conc is not None
    assert pr.method_name == I.METHOD_NAMES["welch"] + " + holm"
    assert codes(full["w_pr"]) == ["METHOD_DISCORDANT"]
    assert full["x_pr"] == []


def test_primary_analysis_dunnett_variance_ratio(full):
    eff = make_eff(method="dunnett")
    cfg = P.inference_config(eff)
    s = full["s"]
    pr, w, x = P.primary_analysis(full["fam"].groups, "control", "dunnett", "holm", cfg, eff["sensitivity_analyses"],
                                  True, full["dg"].var_glob, eff["thresholds"], lambda m: s.get(f"method:{m}"))
    assert isinstance(pr, P.PrimaryResult)
    assert codes(w) == ["METHOD_DUNNETT_VARIANCE_RATIO", "METHOD_DISCORDANT"]
    assert x == []


def test_sens_flagged_robust_z_warning_last(full):
    s = full["s"]
    sf, w, x = P.sens_flagged(full["fam"].groups, "control", full["dg"].masks, full["dg"].outl, "welch",
                              full["cfg"], full["pr"].primary, lambda: s.get("sens:flagged"))
    assert isinstance(sf, P.SensFlaggedResult) and isinstance(sf.table, pd.DataFrame)
    # DIAG_ROBUST_Z_FLAGGED is emitted after the sensitivity warnings (golden order).
    assert codes(w) == ["SENS_FLAGGED_CHANGES", "DIAG_ROBUST_Z_FLAGGED"]
    assert x == []


def test_sens_flagged_nothing_flagged(plain):
    pr, _, _ = P.primary_analysis(plain["fam"].groups, "control", "welch", "holm", plain["cfg"], [], False,
                                  plain["dg"].var_glob, plain["eff"]["thresholds"],
                                  lambda m: Streams(1).get(f"method:{m}"))
    sf, w, x = P.sens_flagged(plain["fam"].groups, "control", plain["dg"].masks, plain["dg"].outl, "welch",
                              plain["cfg"], pr.primary, never)
    assert isinstance(sf, P.SensFlaggedResult) and sf.table is None
    assert w == [] and x == []


def test_sens_excluded(full, plain):
    s = full["s"]
    se, w, x = P.sens_excluded(full["long"], "control", None, None, "welch", full["cfg"], full["pr"].primary,
                               lambda: s.get("sens:excluded"))
    assert isinstance(se, P.SensExcludedResult) and isinstance(se.table, pd.DataFrame)
    assert codes(w) == []
    assert x == ["1 measurement(s) excluded by pre-specified technical criteria: PIPET: 1"]
    se, w, x = P.sens_excluded(plain["long"], "control", None, None, "welch", plain["cfg"], full["pr"].primary,
                               never)
    assert se.table is None and w == [] and x == []


def test_block_analysis(full, plain):
    ba, w, x = P.block_analysis(full["fam"], full["cfg"], full["pr"].primary)
    assert isinstance(ba, P.BlockAnalysis)
    assert list(ba.tables) == ["block_table", "block_summary", "block_global", "within_block_contrasts"]
    assert isinstance(ba.block_long, pd.DataFrame)
    assert codes(w) == ["BLOCK_FEW_BLOCKS"]
    assert len(x) == 1 and x[0].startswith("Blocks: 4 | ICC ≈ ")
    ba, w, x = P.block_analysis(plain["fam"], plain["cfg"], full["pr"].primary)
    assert ba == P.BlockAnalysis(tables={}, block_long=None)
    assert codes(w) == ["BLOCK_NONE"] and x == []


def test_colocation_step(full, plain):
    dg = full["dg"]
    co, w, x = P.colocation_step(full["fam"], dg.masks, dg.out_masks, dg.gap_tab, "long", "unknown", 200,
                                 lambda: full["s"].get("colocation"))
    assert isinstance(co, P.ColocationResult) and isinstance(co.table, pd.DataFrame)
    assert codes(w) == []
    assert len(x) == 1 and x[0].startswith("Co-location chance probability of the most-flagged block: ")
    dg = plain["dg"]
    co, w, x = P.colocation_step(plain["fam"], dg.masks, dg.out_masks, dg.gap_tab, "long", "unknown", 200, never)
    assert co.table is None and w == [] and x == []


def test_precision_step(full):
    pc, w, x = P.precision_step(full["fam"].groups, "control", full["cfg"], 0.8, 500, full["s"].get("precision"))
    assert isinstance(pc, P.PrecisionResult) and isinstance(pc.table, pd.DataFrame)
    assert w == [] and x == []


def test_closing_warnings(full):
    res, w, x = P.closing_warnings("welch", full["pr"].primary, full["cfg"])
    assert res is None and codes(w) == ["INFER_NO_DELTA"] and x == []
    cfg = P.inference_config(make_eff(direction="greater", delta=2.0))
    res, w, x = P.closing_warnings("welch", full["pr"].primary, cfg)
    assert res is None and codes(w) == ["INFER_ONE_SIDED"] and x == []


# ---------------------------------------------------------------------------
# Equivalence on golden scenario S1
# ---------------------------------------------------------------------------
def run_steps(long, eff, streams, name, control, order, fmt):
    """The steps in analyze_family's order, with its stream names."""
    a, th = eff["analysis"], eff["thresholds"]
    cfg = P.inference_config(eff)
    long = long.copy()
    long.attrs["format"] = fmt
    fam = to_family(long, control=control, order=order, name=name)
    rngs = streams if name is None else streams.child(f"family={name}")
    g, c, m = fam.groups, fam.control, a["method"]
    dg, *o_dg = P.diagnose(fam, a, th, eff["response"], rngs.get("normality"))
    pr, *o_pr = P.primary_analysis(g, c, m, a["adjustment"], cfg, eff["sensitivity_analyses"], True, dg.var_glob,
                                   th, lambda k: rngs.get(f"method:{k}"))
    _, *o_sf = P.sens_flagged(g, c, dg.masks, dg.outl, m, cfg, pr.primary, lambda: rngs.get("sens:flagged"))
    _, *o_se = P.sens_excluded(long, c, order, name, m, cfg, pr.primary, lambda: rngs.get("sens:excluded"))
    _, *o_ba = P.block_analysis(fam, cfg, pr.primary)
    _, *o_co = P.colocation_step(fam, dg.masks, dg.out_masks, dg.gap_tab, fmt, eff["block"]["wide_rows_are_sessions"],
                                 a["n_sim"]["colocation"], lambda: rngs.get("colocation"))
    _, *o_pc = P.precision_step(g, c, cfg, a["power"], a["n_sim"]["maxt"], rngs.get("precision"))
    _, *o_cl = P.closing_warnings(m, pr.primary, cfg)
    outs = [o_dg, o_pr, o_sf, o_se, o_ba, o_co, o_pc, o_cl]
    return [w for o in outs for w in o[0]], [x for o in outs for x in o[1]]


def test_steps_concatenate_to_analyze_family_s1(tmp_path):
    from test_golden_scenarios import PLANS, make_s1

    data = make_s1(tmp_path / "s1_data.xlsx")
    spec = resolve_run(load_plan(PLANS / "s1.yaml"))
    eff, plan = spec.effective, spec.plan
    long, fmt = load_inputs([DataSpec(data)], eff["data_cleaning"]["label_map"], eff["families"]["variable"])
    fams = list(dict.fromkeys(long["family"]))
    assert fams == ["HEK", "CHO"]
    eff = {**eff, "analysis": {**eff["analysis"], "alpha": eff["analysis"]["alpha"] / len(fams)}}  # as families.run
    for f in fams:
        sub = long[long["family"] == f]
        fr = P.analyze_family(sub, eff, Streams(eff["analysis"]["seed"]), name=f, control=plan.control,
                              order=plan.groups, fmt=fmt)
        warnings, extras = run_steps(sub, eff, Streams(eff["analysis"]["seed"]), f, plan.control, plan.groups, fmt)
        assert fr.warnings and fr.extras
        assert warnings == fr.warnings
        assert extras == fr.extras
