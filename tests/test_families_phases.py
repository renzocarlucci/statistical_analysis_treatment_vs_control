"""Direct tests of the pure phases of families.run: the α scope across
families and the de-duplication of run-level warnings (warn.SUPERSEDED_BY)."""

import copy
from types import SimpleNamespace

import pytest

from vsctrl import report
from vsctrl.families import alpha_scope, family_eff, reconcile_warnings
from vsctrl.plan import DEFAULT_PLAN
from vsctrl.warn import SUPERSEDED_BY, RunWarning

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


# ---------------------------------------------------------------------------
# reconcile_warnings (warn.SUPERSEDED_BY)
# ---------------------------------------------------------------------------
# Only .name and .warnings of a FamilyResult are read.
def _fr(name, *warnings):
    return SimpleNamespace(name=name, warnings=list(warnings))


def _w(code, family=None, treatments=()):
    return RunWarning(code, f"message of {code}", family, tuple(treatments))


FAMILY_PAIRS = [(old, new) for old, new in SUPERSEDED_BY.items() if old != "PLAN_NO_DELTA"]


def test_pairs_cover_superseded_by():
    assert {old for old, _ in FAMILY_PAIRS} | {"PLAN_NO_DELTA"} == set(SUPERSEDED_BY)


# (case, family results for a run-level warning of family "A", treatments ("T1",), kept?)
FAMILY_CASES = [
    ("same_family_same_treatments", lambda new: [_fr("A", _w(new, "A", ["T1"]))], False),
    ("not_emitted", lambda new: [_fr("A", _w("INFER_NO_DELTA", "A"))], True),
    ("other_family", lambda new: [_fr("A"), _fr("B", _w(new, "B", ["T1"]))], True),
    ("other_treatments", lambda new: [_fr("A", _w(new, "A", ["T2"]))], True),
    ("nothing_emitted", lambda new: [_fr("A"), _fr("B")], True),
]


@pytest.mark.parametrize("case,emitted,kept", FAMILY_CASES, ids=[c[0] for c in FAMILY_CASES])
@pytest.mark.parametrize("old,new", FAMILY_PAIRS, ids=[p[0] for p in FAMILY_PAIRS])
def test_reconcile_family_pairs(old, new, case, emitted, kept):
    target = _w(old, "A", ["T1"])
    before, after = _w("LABEL_MISMATCH"), _w("ALPHA_PER_FAMILY")
    got = reconcile_warnings([before, target, after], emitted(new))
    assert got == ([before, target, after] if kept else [before, after])


@pytest.mark.parametrize("results,kept", [
    ([_fr("A", _w("INFER_NO_DELTA", "A"))], False),
    ([_fr("A"), _fr("B", _w("INFER_NO_DELTA", "B"))], False),     # any family
    ([_fr(None, _w("INFER_NO_DELTA"))], False),
    ([_fr("A"), _fr("B")], True),
    ([_fr("A", _w("BLOCK_CONFOUNDED", "A"))], True),
], ids=["family_A", "other_family", "single_unnamed_family", "none", "other_code"])
def test_reconcile_plan_no_delta(results, kept):
    w = _w("PLAN_NO_DELTA")
    others = [_w("LABEL_MISMATCH"), _w("ALPHA_PER_FAMILY")]
    got = reconcile_warnings([others[0], w, others[1]], results)
    assert got == ([others[0], w, others[1]] if kept else others)


def test_reconcile_keeps_codes_without_counterpart_and_is_pure():
    ws = [_w("LABEL_MISMATCH"), _w("ALPHA_ACROSS_FAMILIES"), _w("ALPHA_BETWEEN_FAMILIES_NOT_TESTED")]
    results = [_fr("A", _w("BLOCK_CONFOUNDED", "A", ["T1"]), _w("INFER_NO_DELTA", "A"))]
    before = list(ws)
    assert reconcile_warnings(ws, results) == before
    assert ws == before
