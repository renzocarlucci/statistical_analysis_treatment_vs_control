import numpy as np
import pandas as pd
import pytest

from vsctrl import diagnostics as D
from vsctrl.io import FamilyData


def _fam(groups, blocks=None, rows=None):
    rows = rows or {g: np.arange(len(x)) + 2 for g, x in groups.items()}
    return FamilyData(name=None, control=list(groups)[0], groups=groups, blocks=blocks, rows=rows,
                      sources={g: np.array(["f"] * len(x)) for g, x in groups.items()})


def test_label_mismatch_detected():
    t = D.label_consistency({"cav31": ["control", "Clevidipine", "Mestranol"],
                             "cav32": ["control", "Clevidipin", "Mestranol", "revefenacin "],
                             "plan": ["Revefenacin"]})
    pairs = {frozenset((a, b)) for a, b in zip(t["label_a"], t["label_b"])}
    assert frozenset(("Clevidipine", "Clevidipin")) in pairs
    assert frozenset(("Revefenacin", "revefenacin")) in pairs
    assert not any("Mestranol" in p and "Revefenacin" in p for p in pairs)


def test_series_names_are_not_mismatches():
    for labs in (["Compound A", "Compound B", "Compound C"], ["Drug 1", "Drug 2", "Drug 12"], ["T1", "T2"]):
        assert D.label_consistency({"plan": labs}).empty, labs
        assert D.label_consistency({"plan": labs, "data.xlsx": labs}).empty, labs
    # a real typo inside one list is still caught
    assert not D.label_consistency({"plan": ["Mestranol", "Mestranoll"]}).empty


def test_no_label_mismatch_for_distinct_names():
    t = D.label_consistency({"a": ["Mestranol", "Revefenacin", "Aripiprazole", "Buparvaquone"]})
    assert t.empty


def test_gap_flag_rate_under_normality_is_nominal():
    rng = np.random.default_rng(1)
    reps, n, flags = 1500, 6, 0
    null_seed = 99
    for _ in range(reps):
        w = []
        tab = D.gaps({"g": rng.normal(0, 1, n)}, 0.05, None, 2000, null_seed, w)
        flags += bool(tab["flag_calibrated"].iloc[0])
    rate = flags / reps
    assert abs(rate - 0.05) < 2.6 * np.sqrt(0.05 * 0.95 / reps) + 0.005, rate


def test_gap_relevant_flag_and_message():
    w = []
    tab = D.gaps({"Clev": np.array([73.4, 86.7, 93.6, 90.4, 7.1])}, 0.05, 30.0, 2000, 1, w)
    r = tab.iloc[0]
    assert r["flag_gap_ge_relevant"] and r["pattern"] == "isolated value" and r["split"] == "1|4"
    assert any("not be a meaningful summary" in x.message for x in w)


def test_simultaneous_envelope_coverage():
    """95 % of normal samples should lie entirely inside the envelope."""
    rng = np.random.default_rng(4)
    ns = [5, 6, 5, 7]
    _, _, qq = D.normality({f"g{i}": rng.normal(0, 1, n) for i, n in enumerate(ns)}, 3000, rng)
    env = qq["envelope"]
    inside = 0
    reps = 1000
    for _ in range(reps):
        r = np.sort(D._standardize([rng.normal(0, 1, n) for n in ns]))
        inside += bool(np.all((r >= env[0]) & (r <= env[1])))
    assert abs(inside / reps - 0.95) < 0.025, inside / reps


def test_colocation_detects_planted_block():
    rng = np.random.default_rng(2)
    blocks = [f"d{i}" for i in range(6)]
    groups, bl, masks = {}, {}, {}
    for g in ["ctrl", "A", "B", "C"]:
        groups[g] = rng.normal(0, 1, 12)
        bl[g] = np.repeat(blocks, 2)
        masks[g] = np.zeros(12, bool)
        masks[g][[4]] = True          # one flag per group, all in block d2
    w = []
    tab = D.colocation(_fam(groups, bl), masks, "block", np.random.default_rng(0), 4000, w)
    assert tab.iloc[0]["block"] == "d2" and tab.iloc[0]["n_flagged"] == 4
    assert tab.attrs["p_chance"] < 0.01 and any("CO-LOCATION" in x.message for x in w)


def test_colocation_quiet_for_scattered_flags():
    rng = np.random.default_rng(2)
    blocks = [f"d{i}" for i in range(6)]
    groups, bl, masks = {}, {}, {}
    for j, g in enumerate(["ctrl", "A", "B", "C"]):
        groups[g] = rng.normal(0, 1, 12)
        bl[g] = np.repeat(blocks, 2)
        masks[g] = np.zeros(12, bool)
        masks[g][2 * j] = True        # flags in different blocks
    w = []
    D.colocation(_fam(groups, bl), masks, "block", np.random.default_rng(0), 4000, w)
    assert not any("CO-LOCATION" in x.message for x in w)


def test_range_tolerance_for_mean_bounds():
    w = []
    g = {"ctrl": np.array([-0.001, 2, 3, 1, 4]), "A": np.array([50, 60, 55, 52, 58])}
    D.check_range(g, "ctrl", 0, 100, "mean", 5, 0.05, w)
    assert not w
    w = []
    D.check_range(g, "ctrl", 0, 100, "measurement", 0, 0.05, w)
    assert any("outside" in x.message for x in w)
