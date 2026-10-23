"""Familywise error under the global null and simultaneous-bound coverage.

Criteria fixed in advance (not tuned): with R replicates the Monte Carlo SE of
a rate near α is sqrt(α(1−α)/R); a procedure passes if its estimated FWER is
≤ α + 2.6·SE (one-sided 99.5 %). Coverage passes if ≥ 1 − α − 2.6·SE.
Design: k−1 = 4 treatments, n = 5 per group, SDs 1:1:3:5:10 (strong
heteroscedasticity, the setting of the Cav3 data).

Max-t treats the observed SDs as known; at n = 5 it is expected to be somewhat
liberal. Its tests are xfail-tolerant: if they exceed the criterion they are
reported with the measured value instead of loosening the tolerance.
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


@pytest.mark.slow
@pytest.mark.parametrize("direction", ["two-sided", "greater", "less"])
def test_fwer_holm(direction):
    f = _fwer(direction, "holm", R)
    assert f <= LIMIT(R), f"Holm {direction}: FWER = {f:.4f} > {LIMIT(R):.4f}"


@pytest.mark.slow
@pytest.mark.xfail(reason="max-t plugs in observed SDs; may be liberal at n = 5 (documented limitation)")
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


@pytest.mark.slow
@pytest.mark.xfail(reason="max-t plugs in observed SDs; may undercover at n = 5 (documented limitation)")
@pytest.mark.parametrize("direction", ["greater", "two-sided"])
def test_simultaneous_bound_coverage_maxt(direction):
    c = _coverage(direction, "maxt", R_MAXT)
    print(f"max-t {direction}: coverage = {c:.4f}")
    assert c >= 1 - LIMIT(R_MAXT), f"max-t {direction}: coverage = {c:.4f}"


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
            assert not any("A" in w for w in I.bound_consistency_warnings(one, cfg))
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
