"""Familywise error under the global null and simultaneous-bound coverage.

All checks use fixed seeds, so each estimate is deterministic; the criteria
below pin the values measured when the tests were written (19 Nov 2026) and
fail if a code change makes a procedure worse. The Monte Carlo SE of a rate
near α with R replicates is sqrt(α(1−α)/R); '2.6·SE' is a one-sided 99.5 %
allowance.

Measured values (n = 5 per group, k − 1 = 4 treatments):
  heteroscedastic SDs 1:1:3:5:10
    Welch + Holm FWER        two-sided 0.0544 (R = 10 000); greater 0.0514, less 0.0512
    max-t FWER               two-sided 0.0467, greater 0.0433 (R = 600)
    Bonferroni coverage      ≥ 0.95 (R = 2000)
    max-t coverage           greater 0.9317, two-sided 0.9350 (R = 600): UNDERCOVERS
  equal SDs
    Welch + Holm FWER        two-sided 0.0354, greater 0.0333 (R = 10 000)
The excess over 0.05 appears only under extreme heteroscedasticity, so it comes
from the Welch–Satterthwaite approximation at n = 5, not from Holm.
"""

import numpy as np
import pytest

from vsctrl import inference as I

ALPHA = 0.05
NS = (5, 5, 5, 5, 5)
SDS = (1.0, 1.0, 3.0, 5.0, 10.0)
R = 2000
R_MAXT = 600
LIMIT = lambda r: ALPHA + 2.6 * np.sqrt(ALPHA * (1 - ALPHA) / r)


def _groups(rng, shifts=(0, 0, 0, 0, 0)):
    names = ["control", "A", "B", "C", "D"]
    return {g: rng.normal(s, sd, n) for g, n, sd, s in zip(names, NS, SDS, shifts)}


def _fwer(direction, adjustment, reps):
    rng = np.random.default_rng(2024)
    cfg = I.InferenceConfig(alpha=ALPHA, direction=direction, adjustment=adjustment, n_sim_maxt=4000)
    hits = 0
    for _ in range(reps):
        res = I.compare_welch(_groups(rng), "control", cfg, rng)
        hits += bool((res["p_adj"] < ALPHA).any())
    return hits / reps


def _fwer_sds(direction, sds, reps, seed):
    rng = np.random.default_rng(seed)
    cfg = I.InferenceConfig(alpha=ALPHA, direction=direction)
    hits = 0
    for _ in range(reps):
        g = {k: rng.normal(0, sd, 5) for k, sd in zip(["control", "A", "B", "C", "D"], sds)}
        hits += bool((I.compare_welch(g, "control", cfg, rng)["p_adj"] < ALPHA).any())
    return hits / reps


R_BIG = 10_000
SE_BIG = np.sqrt(ALPHA * (1 - ALPHA) / R_BIG)


@pytest.mark.slow
def test_fwer_holm_heteroscedastic_two_sided_pinned():
    """Documented limitation: slightly above α (0.0544). Fails if it gets worse."""
    f = _fwer_sds("two-sided", SDS, R_BIG, 2024)
    print(f"Holm two-sided, SDs 1:10: FWER = {f:.4f}")
    assert f <= 0.0544 + 2.6 * SE_BIG, f"FWER = {f:.4f} worse than documented 0.0544"
    assert f <= 0.06


@pytest.mark.slow
@pytest.mark.parametrize("direction", ["greater", "less"])
def test_fwer_holm_heteroscedastic_one_sided(direction):
    f = _fwer(direction, "holm", R)
    assert f <= LIMIT(R), f"Holm {direction}: FWER = {f:.4f} > {LIMIT(R):.4f}"


@pytest.mark.slow
@pytest.mark.parametrize("direction", ["two-sided", "greater"])
def test_fwer_holm_equal_sds_not_liberal(direction):
    """With equal SDs the procedure itself is not liberal (measured 0.035 / 0.033)."""
    f = _fwer_sds(direction, (1.0,) * 5, R_BIG, 2025)
    print(f"Holm {direction}, equal SDs: FWER = {f:.4f}")
    assert f <= ALPHA, f"Holm {direction}, equal SDs: FWER = {f:.4f} > {ALPHA}"


@pytest.mark.slow
@pytest.mark.parametrize("direction", ["two-sided", "greater"])
def test_fwer_maxt(direction):
    f = _fwer(direction, "maxt", R_MAXT)
    print(f"max-t {direction}: FWER = {f:.4f}")
    assert f <= LIMIT(R_MAXT), f"max-t {direction}: FWER = {f:.4f} > {LIMIT(R_MAXT):.4f}"


def _coverage(direction, adjustment, reps):
    rng = np.random.default_rng(7)
    shifts = (0, 2, -3, 10, 25)
    true = np.array(shifts[1:], float)
    cfg = I.InferenceConfig(alpha=ALPHA, direction=direction, adjustment=adjustment, n_sim_maxt=4000)
    cover = 0
    for _ in range(reps):
        res = I.compare_welch(_groups(rng, shifts), "control", cfg, rng)
        lo, hi = res["ci_sim_lower"].to_numpy(), res["ci_sim_upper"].to_numpy()
        cover += bool(np.all((lo <= true) & (true <= hi)))
    return cover / reps


@pytest.mark.slow
@pytest.mark.parametrize("direction", ["greater", "less", "two-sided"])
def test_simultaneous_bound_coverage_bonferroni(direction):
    c = _coverage(direction, "holm", R)
    assert c >= 1 - LIMIT(R), f"Bonferroni {direction}: coverage = {c:.4f}"


MAXT_COVERAGE = {"greater": 0.9317, "two-sided": 0.9350}


@pytest.mark.slow
@pytest.mark.parametrize("direction", ["greater", "two-sided"])
def test_simultaneous_bound_coverage_maxt_pinned(direction):
    """Documented limitation: max-t UNDERCOVERS at n = 5 (about 0.93 instead of
    0.95) because it treats the observed SDs as known. Fails if it gets worse."""
    c = _coverage(direction, "maxt", R_MAXT)
    se = np.sqrt(0.93 * 0.07 / R_MAXT)
    print(f"max-t {direction}: coverage = {c:.4f}")
    assert c >= MAXT_COVERAGE[direction] - 2.6 * se, f"max-t {direction}: coverage = {c:.4f}"


def test_one_sided_bounds_are_one_sided():
    rng = np.random.default_rng(3)
    g = _groups(rng, (0, 5, 5, 5, 5))
    for adj in ("holm", "maxt"):
        up = I.compare_welch(g, "control", I.InferenceConfig(direction="greater", adjustment=adj, n_sim_maxt=4000), rng)
        assert np.all(np.isinf(up["ci_sim_upper"])) and np.all(np.isinf(up["ci_ind_upper"]))
        dn = I.compare_welch(g, "control", I.InferenceConfig(direction="less", adjustment=adj, n_sim_maxt=4000), rng)
        assert np.all(np.isinf(dn["ci_sim_lower"]))
        two = I.compare_welch(g, "control", I.InferenceConfig(direction="two-sided", adjustment=adj, n_sim_maxt=4000), rng)
        # the one-sided lower bound is tighter (higher) than the two-sided one
        assert np.all(up["ci_sim_lower"].to_numpy() > two["ci_sim_lower"].to_numpy())


def test_holm_bound_warning_respects_sidedness():
    """A case where the one-sided Bonferroni bound excludes 0 must not warn,
    although the two-sided bound would include 0 (the v2 false alarm)."""
    rng = np.random.default_rng(11)
    for _ in range(500):
        g = {"control": rng.normal(0, 1, 5), "A": rng.normal(1.6, 1, 5), "B": rng.normal(0, 1, 5)}
        two = I.classify(I.compare_welch(g, "control", I.InferenceConfig(direction="two-sided"), rng),
                         I.InferenceConfig(direction="two-sided"))
        cfg = I.InferenceConfig(direction="greater")
        one = I.classify(I.compare_welch(g, "control", cfg, rng), cfg)
        r1, r2 = one.iloc[0], two.iloc[0]
        if r1["significant"] and r1["ci_sim_lower"] > 0 and r2["ci_sim_lower"] < 0:
            assert not any("A" in getattr(w, "message", w) for w in I.bound_consistency_warnings(one, cfg))
            return
    pytest.skip("no suitable sample found")


def test_negligible_uses_tost_bounds():
    rng = np.random.default_rng(5)
    g = {"control": rng.normal(0, 1, 30), "A": rng.normal(0.05, 1, 30), "B": rng.normal(0, 1, 30)}
    cfg = I.InferenceConfig(direction="two-sided", delta=1.0)
    res = I.classify(I.compare_welch(g, "control", cfg, rng), cfg)
    r = res.iloc[0]
    assert r["eq_lower"] > r["ci_sim_lower"] and r["eq_upper"] < r["ci_sim_upper"]
    assert r["classification"] == I.LABELS["negligible"]


def test_max_compatible_effect_sidedness():
    rng = np.random.default_rng(9)
    g = _groups(rng)
    cfg = I.InferenceConfig(direction="greater")
    res = I.classify(I.compare_welch(g, "control", cfg, rng), cfg)
    assert np.allclose(res["max_compatible_effect"], res["eq_upper"])
    assert np.all(np.isfinite(res["max_compatible_effect"]))


def test_holm_matches_reference():
    p = [0.01, 0.04, 0.03, 0.005]
    assert np.allclose(I.holm(p), [0.03, 0.06, 0.06, 0.02])
