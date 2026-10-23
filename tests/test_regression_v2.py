"""REGRESSION: v3 must reproduce the v2 two-sided numbers.

Compared exactly (rel. 1e-10): descriptives, variances, Welch Δ/SE/df/t,
raw and Holm p, individual and Bonferroni intervals, Brunner–Munzel exact
permutation p, Welch ANOVA, precision (Holm). Dunnett p within 1e-3
(scipy integrates numerically with a random state). Max-t and the calibrated
normality p are NOT compared: v2 drew them from a different random stream.

The Cav3 data are not in the repository; point VSCTRL_REGRESSION_DATA to the
folder that holds cav31.xlsx and cav32.xlsx. The synthetic case always runs.
"""

from types import SimpleNamespace

import numpy as np
import pytest

from conftest import load_legacy_v2, regression_data_dir, synthetic_groups
from vsctrl import diagnostics as D
from vsctrl import inference as I
from vsctrl import io as IO
from vsctrl.precision import precision

v2 = load_legacy_v2()
REL = 1e-10


def _close(a, b, rel=REL):
    a, b = np.asarray(a, float), np.asarray(b, float)
    assert a.shape == b.shape
    assert np.allclose(a, b, rtol=rel, atol=1e-12, equal_nan=True), (a, b)


def _check(groups, control):
    cfg2 = SimpleNamespace(alpha=0.05, delta=None, direccion="ambas", ajuste="holm",
                           n_sim=2000, potencia=0.8)
    cfg3 = I.InferenceConfig(alpha=0.05, direction="two-sided", adjustment="holm")
    rng = np.random.default_rng(0)

    d2, d3 = v2.descriptivos(groups), D.descriptives(groups)
    for a, b in [("media", "mean"), ("DE", "sd"), ("IC95_media_inf", "ci95_mean_lower"),
                 ("IC95_media_sup", "ci95_mean_upper"), ("MAD_escalada", "mad_scaled")]:
        _close(d2[a], d3[b])

    v2t, v2g = v2.analizar_varianzas(groups, control)
    v3t, v3g = D.variances(groups, control)
    _close(v2t["BF_vs_control_p"], v3t["bf_vs_control_p"])
    _close(v2g["BF_global_p"], v3g["bf_global_p"])

    w2 = v2.comparar(groups, control, "welch", cfg2, rng)
    w3 = I.compare(groups, control, "welch", cfg3, rng)
    for a, b in [("diferencia", "difference"), ("EE", "se"), ("gl", "df"), ("t", "t"),
                 ("p_crudo", "p_raw"), ("p_ajustado", "p_adj"), ("IC_ind_inf", "ci_ind_lower"),
                 ("IC_ind_sup", "ci_ind_upper"), ("ICsim_inf", "ci_sim_lower"),
                 ("ICsim_sup", "ci_sim_upper"), ("efecto_max_compatible", "max_compatible_effect")]:
        _close(w2[a], w3[b])
    assert list(w2["signif"]) == list(w3["significant"])

    b2 = v2.comparar(groups, control, "bm", cfg2, np.random.default_rng(0))
    b3 = I.compare(groups, control, "brunner_munzel", cfg3, np.random.default_rng(0))
    _close(b2["p_hat"], b3["p_hat"])
    _close(b2["p_ajustado"], b3["p_adj"])

    s2 = v2.comparar(groups, control, "student", cfg2, np.random.default_rng(0))
    s3 = I.compare(groups, control, "dunnett", cfg3, np.random.default_rng(0))
    _close(s2["diferencia"], s3["difference"])
    _close(s2["p_ajustado"], s3["p_adj"], rel=1e-2)
    assert np.allclose(s2["p_ajustado"], s3["p_adj"], atol=1e-3)

    _close(v2.welch_anova(groups), I.welch_anova(groups))

    p2 = v2.precision(groups, control, cfg2)
    p3 = precision(groups, control, 0.05, "two-sided", "holm", 0.8, None)
    _close(p2["MDE"], p3["mde"], rel=1e-8)


def test_regression_synthetic():
    _check(synthetic_groups(), "control")


@pytest.mark.regression
@pytest.mark.parametrize("name", ["cav31", "cav32"])
def test_regression_cav3(name):
    d = regression_data_dir()
    if d is None:
        pytest.skip("VSCTRL_REGRESSION_DATA not set")
    groups2, _, control = v2.leer_datos(d / f"{name}.xlsx")
    long = IO.read_data(d / f"{name}.xlsx")
    fam = IO.to_family(long, control=None)
    assert list(fam.groups) == list(groups2)
    for g in groups2:
        _close(fam.groups[g], groups2[g])
    _check(fam.groups, fam.control)
