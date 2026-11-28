"""Golden synthetic scenarios: branches of pipeline.analyze_family and
families.run that the demo snapshots leave unexercised.

Each scenario generates its data in the test from a fixed numpy seed, runs
its committed plan (tests/golden/plans/<case>.yaml) with every pre-declared
sensitivity, and compares every output with tests/golden/scenario_<case>.json
(same normalisation and tolerances as test_golden.test_golden_demo).

Each scenario also has a checklist test that asserts its targeted branches
actually fire (a sheet exists, a warning with a stable substring is present).
If a generator or the code drifts so that a branch no longer runs, the
checklist fails, instead of the snapshot silently no longer covering it.

The snapshots are written only by tests/golden/regenerate.py.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from test_golden import GOLDEN, Recorder, analyze_all_sensitivities, assert_same, demo_snapshot

PLANS = GOLDEN / "plans"


# ---------------------------------------------------------------------------
# Scenario data
# ---------------------------------------------------------------------------
def make_s1(path: Path) -> Path:
    """S1: long format, plates as blocks, two families (HEK, CHO).

    HEK: four robust-z outliers on plate3 in three groups (co-location by
    block warns); Compound C has n = 4 with fixed values that robust z does
    not flag (n < 5 warning).
    CHO: every Compound B label is misspelled 'Compund B' (repaired by the
    plan's label map); Compound A has n = 3 with one outlier (removing it
    would leave n = 2: the sensitivity falls back to all values); a low
    outlier in Compound B hides a real effect (the conclusion changes
    without the flagged values).
    """
    rng = np.random.default_rng(1001)
    plates = [f"plate{p}" for p in range(1, 7)]
    rows = []

    def add(fam, g, plate, v):
        rows.append({"family": fam, "group": g, "value": round(float(v), 2), "block": plate})

    for fam, mean, sd in (("HEK", {"Vehicle": 10, "Compound A": 14, "Compound B": 25, "Compound C": 30},
                           {"Vehicle": 3, "Compound A": 3, "Compound B": 4, "Compound C": 4}),
                          ("CHO", {"Vehicle": 12, "Compound A": 50, "Compound B": 20, "Compound C": 13},
                           {"Vehicle": 3, "Compound A": 2, "Compound B": 3, "Compound C": 3})):
        shift = rng.normal(0, 2, 6)
        for p, plate in enumerate(plates):
            for g in mean:
                label = "Compund B" if (fam == "CHO" and g == "Compound B") else g
                if fam == "HEK" and g == "Compound C":
                    if p < 4:       # n = 4, fixed values that robust z does not flag
                        add(fam, label, plate, (28.4, 30.9, 29.6, 31.8)[p])
                    continue
                if fam == "CHO" and g == "Compound A":
                    if p < 3:       # n = 3
                        add(fam, label, plate, mean[g] + shift[p] + rng.normal(0, sd[g]))
                    continue
                for w in range(2):
                    add(fam, label, plate, mean[g] + shift[p] + rng.normal(0, sd[g]))
    df = pd.DataFrame(rows)

    def setv(fam, g, plate, v, k=0):
        i = df.index[(df["family"] == fam) & (df["group"] == g) & (df["block"] == plate)][k]
        df.loc[i, "value"] = v

    setv("HEK", "Vehicle", "plate3", 40.0)
    setv("HEK", "Compound A", "plate3", 55.0)
    setv("HEK", "Compound B", "plate3", 75.0)
    setv("HEK", "Compound B", "plate3", 72.0, k=1)
    setv("CHO", "Compound A", "plate2", 90.0)
    setv("CHO", "Compund B", "plate5", -40.0)
    df.to_excel(path, sheet_name="data", index=False)
    return path


def make_s2(path: Path) -> Path:
    """S2: wide format (no blocks; the plan says rows are sessions).

    Spreadsheet row 5 (index 3) holds a robust-z outlier in Vehicle and in
    Drug 1, a value of 112 in Drug 3 (outside the plan's [0, 100] per
    measurement) and one of the upper Drug 2 cluster: co-location by row.
    Drug 2 has two clusters (6 values near 25, 4 near 70): a gap warning.
    """
    rng = np.random.default_rng(2002)
    cols = {
        "Vehicle": rng.normal(20, 3, 8),
        "Drug 1": rng.normal(35, 3, 8),
        "Drug 2": np.r_[rng.normal(25, 1.5, 6), rng.normal(70, 1.5, 4)],
        "Drug 3": rng.normal(22, 3, 8),
    }
    cols["Vehicle"][3] = 45.0
    cols["Drug 1"][3] = 70.0
    cols["Drug 3"][3] = 112.0
    cols["Drug 2"][[3, 6]] = cols["Drug 2"][[6, 3]]
    wide = pd.DataFrame({g: pd.Series(np.round(v, 2)) for g, v in cols.items()})
    wide.to_excel(path, index=False)
    return path


def make_s3(path: Path) -> Path:
    """S3: long format, plates as blocks, similar variances (Dunnett valid).

    Dose 1 is clearly non-normal: 3 wells per plate, 17 values tightly
    clustered near 99 and one at 83 on plate4 (normality and envelope
    warnings; the far value is flagged by robust z, so the sensitivity
    without flagged values runs Dunnett on its own stream).
    """
    rng = np.random.default_rng(3003)
    plates = [f"plate{p}" for p in range(1, 7)]
    mean = {"Vehicle": 100, "Dose 1": 99, "Dose 2": 85, "Dose 3": 70}
    shift = rng.normal(0, 1, 6)
    rows = []
    for p, plate in enumerate(plates):
        for g in mean:
            if g == "Dose 1":
                for w in range(3):
                    v = 83.0 if (plate == "plate4" and w == 0) else mean[g] + rng.normal(0, 0.3)
                    rows.append({"group": g, "value": round(float(v), 2), "block": plate})
                continue
            for w in range(2):
                rows.append({"group": g, "value": round(float(mean[g] + shift[p] + rng.normal(0, 4)), 2),
                             "block": plate})
    pd.DataFrame(rows).to_excel(path, sheet_name="data", index=False)
    return path


SCENARIOS = {"s1": make_s1, "s2": make_s2, "s3": make_s3}


def run_scenario(case: str, tmp: Path) -> dict:
    """Generate the scenario data into tmp and run its plan with all sensitivities."""
    data = SCENARIOS[case](tmp / f"{case}_data.xlsx")
    runs = analyze_all_sensitivities(PLANS / f"{case}.yaml", data, tmp / "runs")
    return {"case": case, "tmp": tmp, "data": data, "runs": runs}


@pytest.fixture(scope="module")
def scenario(tmp_path_factory):
    """Each scenario is run once per module, with the stream recorder installed."""
    cache = {}

    def get(case):
        if case not in cache:
            rec = Recorder()
            with pytest.MonkeyPatch.context() as mp:
                rec.install(mp)
                sc = run_scenario(case, tmp_path_factory.mktemp(f"scenario_{case}"))
            cache[case] = {**sc, "recorder": rec}
        return cache[case]

    return get


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("case", list(SCENARIOS))
def test_golden_scenario(case, scenario):
    ref = GOLDEN / f"scenario_{case}.json"
    assert ref.is_file(), f"{ref} missing: write it with tests/golden/regenerate.py"
    expected = json.loads(ref.read_text(encoding="utf-8"))
    assert_same(expected, demo_snapshot(scenario(case)))


# ---------------------------------------------------------------------------
# Checklists: the targeted branches fire
# ---------------------------------------------------------------------------
def primary(sc) -> dict:
    """The PRIMARY run of a scenario: run folder and {family name: FamilyResult}."""
    r = sc["runs"][0]
    assert r["spec"].label == "PRIMARY"
    return {"run_dir": r["run_dir"], "fams": {fr.name: fr for fr in r["results"]}}


def run_warnings(fr_dir: Path) -> list:
    """Run-level + family warnings, as written to the family workbook."""
    wb = next(fr_dir.glob("*_results.xlsx"))
    return list(pd.read_excel(wb, sheet_name="warnings")["warning"])


def has(warnings: list, text: str) -> bool:
    return any(text in getattr(w, "message", w) for w in warnings)   # Excel strings or RunWarning


# Every (prefix, name) requested from rng.Streams by S1 (primary run only: the
# plan has no sensitivity with overrides). With several families,
# analyze_family draws from child("family=<name>"), whose prefix is
# "family=<name>/". Stream names are part of the results: never edit this
# list in a refactor.
S1_STREAMS = sorted(
    [("", "child:family=CHO"), ("", "child:family=HEK")]
    + [(f"family={fam}/", name) for fam in ("CHO", "HEK")
       for name in ("colocation", "method:brunner_munzel", "method:dunnett", "method:welch",
                    "normality", "precision", "sens:flagged")])


def test_s1_checklist(scenario):
    sc = scenario("s1")
    p = primary(sc)
    rd, fams = p["run_dir"], p["fams"]
    hek, cho = fams["HEK"], fams["CHO"]

    # several families: one folder and workbook each, plus the summary workbook
    assert list(fams) == ["HEK", "CHO"]
    assert (rd / "HEK").is_dir() and (rd / "CHO").is_dir()
    summary = pd.read_excel(rd / "summary_families.xlsx", sheet_name=None)
    assert list(summary) == ["README", "summary", "classification_by_family", "label_consistency"]
    # α scope across families (Bonferroni)
    manifest = json.loads((rd / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["families"] == ["HEK", "CHO"]
    assert manifest["alpha_per_family"] == pytest.approx(0.025)
    for fam in ("HEK", "CHO"):
        w = run_warnings(rd / fam)
        assert has(w, "α controlled across 2 families: each family is tested at α/2")
        assert has(w, "(Bonferroni)")
        # label map repairs the misspelled label
        assert has(w, "resolved by data_cleaning.label_map (Compund B→Compound B)")
    assert summary["label_consistency"]["resolved_by_label_map"].tolist() == [True]
    # each family draws from its own child streams, never from the root ones
    assert sorted(set(sc["recorder"].streams)) == S1_STREAMS
    for fr in (hek, cho):
        # direction greater: one-sided everywhere; no δ
        assert has(fr.warnings, "One-sided tests (greater)")
        assert set(fr.primary["sidedness"]) == {"one-sided (greater)"}
        assert has(fr.warnings, "No δ: 'inactive' cannot be distinguished")
        assert "p_delta_adj" not in fr.primary
    # HEK: co-location by block runs and warns; n < 5
    assert "colocation" in hek.tables
    assert has(hek.warnings, "CO-LOCATION: ")
    assert has(hek.warnings, "flagged values sit in the same block (plate3")
    assert has(hek.warnings, "Some group has n < 5")
    assert hek.tables["descriptives"]["n"].min() == 4
    # a conclusion changes without the flagged values (in CHO: Compound B)
    assert has(cho.warnings, "The conclusion CHANGES without the flagged values for: ")
    sens = cho.tables["sens_flagged"].set_index("treatment")
    assert bool(sens.loc["Compound B", "conclusion_changes"])
    # CHO: n < 3 fallback in the sensitivity without flagged values
    assert has(cho.warnings, "Sensitivity: 'Compound A' would keep n < 3 or zero variance")


def test_s2_checklist(scenario):
    sc = scenario("s2")
    p = primary(sc)
    fr = p["fams"][None]
    t = fr.tables
    manifest = json.loads((p["run_dir"] / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["data_format"] == "wide" and manifest["method"] == "brunner_munzel"

    # primary Brunner–Munzel (p̂ scale, permutation p)
    assert fr.method_name == "Brunner–Munzel (permutation) + Holm"
    assert "p_hat" in t["comparisons"] and "difference" not in t["comparisons"]
    assert "p_hat_primary" in t["sens_flagged"]
    # no blocks: independence warning; co-location by spreadsheet row (rows are sessions: no caveat)
    assert fr.fam.blocks is None
    assert has(fr.warnings, "No block information: each measurement is assumed")
    assert "colocation" in t and list(t["colocation"].columns)[0] == "row"
    assert has(fr.warnings, "flagged values sit in the same spreadsheet row (5: Drug 1, Drug 2, Drug 3, Vehicle)")
    assert not has(fr.warnings, "Rows are only meaningful")
    # gap in Drug 2 (two clusters), with no δ or relevant gap declared
    gaps = t["gaps"].set_index("group")
    assert bool(gaps.loc["Drug 2", "flag_calibrated"]) and gaps.loc["Drug 2", "pattern"] == "two clusters"
    assert has(fr.warnings, "'Drug 2': two clusters (calibrated p")
    assert has(fr.extras, "Gap check: no δ or relevant gap declared")
    # out-of-range value (bounds per measurement)
    rng_tab = t["range"].set_index("group")
    assert rng_tab.loc["Drug 3", "n_beyond_tolerance"] == 1
    assert has(fr.warnings, "'Drug 3': 1 value(s) outside [0, 100]")


def test_s3_checklist(scenario):
    sc = scenario("s3")
    p = primary(sc)
    fr = p["fams"][None]
    t = fr.tables
    w = run_warnings(p["run_dir"])

    # primary Dunnett, valid: variances similar, so no 'falsely narrow' warning
    assert fr.method_name == "Dunnett"
    assert "hedges_g" in t["comparisons"]
    assert has(w, "Primary method Dunnett assumes equal variances")          # plan warning
    assert t["variances_global"]["variance_ratio_max_min"].iloc[0] <= 4
    assert not has(fr.warnings, "Primary method Dunnett with variance ratio")
    # direction less with δ: one-sided, relevance classes produced
    assert set(t["comparisons"]["sidedness"]) == {"one-sided (less)"}
    assert has(fr.warnings, "One-sided tests (less)")
    assert "p_delta_adj" in t["comparisons"]
    assert not has(fr.warnings, "No δ")
    assert "RELEVANT (effect > δ)" in set(t["comparisons"]["classification"])
    # clearly non-normal residuals (Dose 1): calibrated Shapiro and simultaneous envelope
    assert t["normality_global"]["p_calibrated"].iloc[0] < 0.05
    assert t["normality_global"]["n_outside_simultaneous_envelope"].iloc[0] > 0
    assert has(fr.warnings, "Normality doubtful (calibrated Shapiro p")
    assert has(fr.warnings, "standardized residual(s) outside the 95 % simultaneous Q–Q envelope")
    # the flagged value makes the sensitivity run Dunnett on the 'sens:flagged' stream
    assert "sens_flagged" in t
    assert ("", "sens:flagged") in sc["recorder"].streams
