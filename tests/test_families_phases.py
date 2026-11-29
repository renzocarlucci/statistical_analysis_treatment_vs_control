"""Direct tests of the pure phases of families.run: the α scope across
families and the de-duplication of run-level warnings (warn.SUPERSEDED_BY)."""

import copy

import pytest

from vsctrl import report
from vsctrl.families import alpha_scope, family_eff
from vsctrl.plan import DEFAULT_PLAN

ALPHA = 0.05


def _eff(scope):
    """The plan sections alpha_scope reads, with the schema's other keys in them."""
    return {"analysis": {**copy.deepcopy(DEFAULT_PLAN["analysis"]), "alpha": ALPHA},
            "families": {**copy.deepcopy(DEFAULT_PLAN["families"]), "alpha_scope": scope}}


# ---------------------------------------------------------------------------
# alpha_scope
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("names", [[None], ["A"]])
@pytest.mark.parametrize("scope", ["per_family", "across_families"])
def test_alpha_scope_one_family(scope, names):
    eff = _eff(scope)
    alphas, warnings = alpha_scope(eff, names)
    assert alphas == {names[0]: ALPHA}
    assert warnings == []


@pytest.mark.parametrize("names", [["A", "B"], ["A", "B", "C"]])
def test_alpha_scope_per_family(names):
    k = len(names)
    alphas, warnings = alpha_scope(_eff("per_family"), names)
    assert alphas == {f: ALPHA for f in names}
    assert list(alphas) == names
    assert [w.code for w in warnings] == ["ALPHA_PER_FAMILY", "ALPHA_BETWEEN_FAMILIES_NOT_TESTED"]
    assert warnings[0].message == (f"α = {ALPHA} per family: the error rate across the {k} families is "
                                   "not controlled.")
    assert warnings[1].message == report.BETWEEN_FAMILY_WARNING
    assert all(w.family is None and w.treatments == () for w in warnings)


@pytest.mark.parametrize("names", [["A", "B"], ["A", "B", "C"]])
def test_alpha_scope_across_families(names):
    k = len(names)
    alphas, warnings = alpha_scope(_eff("across_families"), names)
    assert alphas == {f: ALPHA / k for f in names}      # Bonferroni, the same α for every family
    assert list(alphas) == names
    assert [w.code for w in warnings] == ["ALPHA_ACROSS_FAMILIES", "ALPHA_BETWEEN_FAMILIES_NOT_TESTED"]
    assert warnings[0].message == (f"α controlled across {k} families: each family is tested at "
                                   f"α/{k} = {ALPHA / k:.4g} (Bonferroni).")
    assert warnings[1].message == report.BETWEEN_FAMILY_WARNING


@pytest.mark.parametrize("scope", ["per_family", "across_families"])
def test_alpha_scope_is_pure(scope):
    eff = _eff(scope)
    before = copy.deepcopy(eff)
    alpha_scope(eff, ["A", "B", "C"])
    assert eff == before


def test_family_eff():
    eff = _eff("across_families")
    assert family_eff(eff, ALPHA) is eff
    scoped = family_eff(eff, ALPHA / 2)
    assert scoped["analysis"]["alpha"] == ALPHA / 2 and eff["analysis"]["alpha"] == ALPHA
    assert {**scoped["analysis"], "alpha": ALPHA} == eff["analysis"]
    assert {k: v for k, v in scoped.items() if k != "analysis"} == {k: v for k, v in eff.items() if k != "analysis"}
