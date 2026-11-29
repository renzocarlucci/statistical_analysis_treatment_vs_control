"""The steps of pipeline.analyze_family, called directly (no run folder).

Each step returns (result, warnings, extras). These tests pin each step's
result type and warning codes on small synthetic groups, the position of
DIAG_ROBUST_Z_FLAGGED at the end of sens_flagged, that conditional streams
are requested only when their step runs, and (on golden scenario S1, by
spying on the steps during one analyze_family call) that each step runs once,
in order, and that concatenating their warnings and extras in step order gives
exactly FamilyResult.warnings / extras.
"""

import copy

import numpy as np
import pandas as pd
import pytest

from vsctrl import inference as I
from vsctrl import pipeline as P
from vsctrl.families import DataSpec, alpha_scope, family_eff, load_inputs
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
    dg, w_dg, x_dg = P.diagnose(fam, analysis=eff["analysis"], thresholds=eff["thresholds"], response=eff["response"],
                                normality_rng=s.get("normality"))
    pr, w_pr, x_pr = P.primary_analysis(fam.groups, "control", method="welch", adjustment="holm", cfg=cfg,
                                        sensitivity_analyses=eff["sensitivity_analyses"], compute_concordance=True,
                                        var_glob=dg.var_glob, thresholds=eff["thresholds"],
                                        method_rng=lambda m: s.get(f"method:{m}"))
    return {"long": long, "eff": eff, "cfg": cfg, "fam": fam, "s": s, "dg": dg, "w_dg": w_dg, "x_dg": x_dg,
            "pr": pr, "w_pr": w_pr, "x_pr": x_pr}


@pytest.fixture(scope="module")
def plain():
    """No blocks, no flagged values, no excluded rows, T2 with n = 4."""
    long = make_long(blocks=False, outliers=False, excluded=False, small=True)
    eff = make_eff()
    fam = to_family(long, control="control")
    dg, w, x = P.diagnose(fam, analysis=eff["analysis"], thresholds=eff["thresholds"], response=eff["response"],
                          normality_rng=Streams(1).get("normality"))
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
    pr, w, x = P.primary_analysis(full["fam"].groups, "control", method="dunnett", adjustment="holm", cfg=cfg,
                                  sensitivity_analyses=eff["sensitivity_analyses"], compute_concordance=True,
                                  var_glob=full["dg"].var_glob, thresholds=eff["thresholds"],
                                  method_rng=lambda m: s.get(f"method:{m}"))
    assert isinstance(pr, P.PrimaryResult)
    assert codes(w) == ["METHOD_DUNNETT_VARIANCE_RATIO", "METHOD_DISCORDANT"]
    assert x == []


def test_sens_flagged_robust_z_warning_last(full):
    s = full["s"]
    sf, w, x = P.sens_flagged(full["fam"].groups, "control", masks=full["dg"].masks, outl=full["dg"].outl,
                              method="welch", cfg=full["cfg"], primary=full["pr"].primary,
                              rng=lambda: s.get("sens:flagged"))
    assert isinstance(sf, P.SensFlaggedResult) and isinstance(sf.table, pd.DataFrame)
    # DIAG_ROBUST_Z_FLAGGED is emitted after the sensitivity warnings (golden order).
    assert codes(w) == ["SENS_FLAGGED_CHANGES", "DIAG_ROBUST_Z_FLAGGED"]
    assert x == []


def test_sens_flagged_nothing_flagged(plain):
    pr, _, _ = P.primary_analysis(plain["fam"].groups, "control", method="welch", adjustment="holm",
                                  cfg=plain["cfg"], sensitivity_analyses=[], compute_concordance=False,
                                  var_glob=plain["dg"].var_glob, thresholds=plain["eff"]["thresholds"],
                                  method_rng=lambda m: Streams(1).get(f"method:{m}"))
    sf, w, x = P.sens_flagged(plain["fam"].groups, "control", masks=plain["dg"].masks, outl=plain["dg"].outl,
                              method="welch", cfg=plain["cfg"], primary=pr.primary, rng=never)
    assert isinstance(sf, P.SensFlaggedResult) and sf.table is None
    assert w == [] and x == []


def test_sens_excluded(full, plain):
    s = full["s"]
    se, w, x = P.sens_excluded(full["long"], "control", order=None, name=None, method="welch", cfg=full["cfg"],
                               primary=full["pr"].primary, rng=lambda: s.get("sens:excluded"))
    assert isinstance(se, P.SensExcludedResult) and isinstance(se.table, pd.DataFrame)
    assert codes(w) == []
    assert x == ["1 measurement(s) excluded by pre-specified technical criteria: PIPET: 1"]
    se, w, x = P.sens_excluded(plain["long"], "control", order=None, name=None, method="welch", cfg=plain["cfg"],
                               primary=full["pr"].primary, rng=never)
    assert se.table is None and w == [] and x == []


def test_block_analysis(full, plain):
    ba, w, x = P.block_analysis(full["fam"], cfg=full["cfg"], primary=full["pr"].primary)
    assert isinstance(ba, P.BlockAnalysis)
    assert list(ba.tables) == ["block_table", "block_summary", "block_global", "within_block_contrasts"]
    assert isinstance(ba.block_long, pd.DataFrame)
    assert codes(w) == ["BLOCK_FEW_BLOCKS"]
    assert len(x) == 1 and x[0].startswith("Blocks: 4 | ICC ≈ ")
    ba, w, x = P.block_analysis(plain["fam"], cfg=plain["cfg"], primary=full["pr"].primary)
    assert ba == P.BlockAnalysis(tables={}, block_long=None)
    assert codes(w) == ["BLOCK_NONE"] and x == []


def test_colocation_step(full, plain):
    dg = full["dg"]
    co, w, x = P.colocation_step(full["fam"], masks=dg.masks, out_masks=dg.out_masks, gap_tab=dg.gap_tab,
                                 fmt="long", wide_rows_are_sessions="unknown", n_sim=200,
                                 rng=lambda: full["s"].get("colocation"))
    assert isinstance(co, P.ColocationResult) and isinstance(co.table, pd.DataFrame)
    assert codes(w) == []
    assert len(x) == 1 and x[0].startswith("Co-location chance probability of the most-flagged block: ")
    dg = plain["dg"]
    co, w, x = P.colocation_step(plain["fam"], masks=dg.masks, out_masks=dg.out_masks, gap_tab=dg.gap_tab,
                                 fmt="long", wide_rows_are_sessions="unknown", n_sim=200, rng=never)
    assert co.table is None and w == [] and x == []


def test_precision_step(full):
    pc, w, x = P.precision_step(full["fam"].groups, "control", cfg=full["cfg"], power=0.8, n_sim_maxt=500,
                                rng=full["s"].get("precision"))
    assert isinstance(pc, P.PrecisionResult) and isinstance(pc.table, pd.DataFrame)
    assert w == [] and x == []


def test_closing_warnings(full):
    res, w, x = P.closing_warnings(method="welch", primary=full["pr"].primary, cfg=full["cfg"])
    assert res is None and codes(w) == ["INFER_NO_DELTA"] and x == []
    cfg = P.inference_config(make_eff(direction="greater", delta=2.0))
    res, w, x = P.closing_warnings(method="welch", primary=full["pr"].primary, cfg=cfg)
    assert res is None and codes(w) == ["INFER_ONE_SIDED"] and x == []


# ---------------------------------------------------------------------------
# Equivalence on golden scenario S1
# ---------------------------------------------------------------------------
STEPS = ["diagnose", "primary_analysis", "sens_flagged", "sens_excluded", "block_analysis", "colocation_step",
         "precision_step", "closing_warnings"]


def spy_steps(monkeypatch):
    """Wrap the eight steps in vsctrl.pipeline; each call records (step, warnings, extras)."""
    calls = []
    for step in STEPS:
        def wrapper(*args, _step=step, _orig=getattr(P, step), **kwargs):
            out = _orig(*args, **kwargs)
            calls.append((_step, out[1], out[2]))
            return out
        monkeypatch.setattr(P, step, wrapper)
    return calls


def test_steps_concatenate_to_analyze_family_s1(tmp_path, monkeypatch):
    from test_golden_scenarios import PLANS, make_s1

    data = make_s1(tmp_path / "s1_data.xlsx")
    spec = resolve_run(load_plan(PLANS / "s1.yaml"))
    eff, plan = spec.effective, spec.plan
    long, fmt = load_inputs([DataSpec(data)], eff["data_cleaning"]["label_map"], eff["families"]["variable"])
    fams = list(dict.fromkeys(long["family"]))
    assert fams == ["HEK", "CHO"]
    alphas, _ = alpha_scope(eff, fams)  # as families.run
    for f in fams:
        sub = long[long["family"] == f]
        eff_f = family_eff(eff, alphas[f])
        with monkeypatch.context() as m:
            calls = spy_steps(m)
            fr = P.analyze_family(sub, eff_f, Streams(eff["analysis"]["seed"]), name=f, control=plan.control,
                                  order=plan.groups, fmt=fmt)
        assert [c[0] for c in calls] == STEPS  # each step exactly once, in this order
        assert fr.warnings and fr.extras
        assert fr.warnings == [w for _, ws, _ in calls for w in ws]
        assert fr.extras == [x for _, _, xs in calls for x in xs]
