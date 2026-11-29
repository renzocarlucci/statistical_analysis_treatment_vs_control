"""Direct tests of the pure phases of families.run: the α scope across
families, the de-duplication of run-level warnings (warn.SUPERSEDED_BY) and
the run manifest (build_manifest); and the output inventory of write_run
(WriteResult.written) against what lands on disk."""

import copy
import dataclasses
import hashlib
import re
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from vsctrl import families, report
from vsctrl.families import (DataSpec, Prepared, WriteResult, alpha_scope, build_manifest, common_alpha, family_eff,
                             reconcile_warnings)
from vsctrl.plan import DEFAULT_PLAN, load_plan, resolve_run
from vsctrl.warn import SUPERSEDED_BY, RunWarning

REPO = Path(__file__).resolve().parents[1]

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


# ---------------------------------------------------------------------------
# build_manifest and the α guard
# ---------------------------------------------------------------------------
MANIFEST_KEYS = [
    "run_label", "run_kind", "created", "plan_file", "plan_sha256", "plan_date_written", "plan_data_seen",
    "plan_data_seen_details", "overrides", "override_reason", "sensitivity_name", "data_files", "data_format",
    "data_cleaning_label_map", "families", "control", "method", "adjustment", "direction", "alpha_per_family",
    "delta", "seed", "random_streams", "vsctrl_version", "vsctrl_git_commit", "python", "numpy", "scipy",
    "pandas", "matplotlib",
]
VERSIONS = {"vsctrl": "v-vsctrl", "python": "v-python", "numpy": "v-numpy", "scipy": "v-scipy",
            "pandas": "v-pandas", "matplotlib": "v-matplotlib"}
DATA_FILES = ({"path": "/data/a.xlsx", "family": "A", "sha256": "aa"},
              {"path": "/data/b.xlsx", "family": "B", "sha256": "bb"})


def _prepared(names):
    return Prepared(frames=tuple((f, pd.DataFrame()) for f in names), fmt="long", label_map={"ctl": "control"},
                    labels=pd.DataFrame(), data_files=DATA_FILES, control="control", order=None)


def _spec():
    return resolve_run(load_plan(REPO / "examples" / "plan_demo.yaml"), {}, "")


def test_build_manifest_keys_and_values():
    spec = _spec()
    plan, a = spec.plan, spec.effective["analysis"]
    m = build_manifest(spec, _prepared(["A", "B"]), {"A": 0.025, "B": 0.025}, "control",
                       "2026-01-02T03:04:05", "abc1234", VERSIONS)
    assert list(m) == MANIFEST_KEYS
    assert m == {
        "run_label": "PRIMARY", "run_kind": "primary", "created": "2026-01-02T03:04:05",
        "plan_file": str(plan.path), "plan_sha256": plan.sha256,
        "plan_date_written": str(plan.data["study"]["date_written"]),
        "plan_data_seen": plan.data["study"]["data_seen"],
        "plan_data_seen_details": plan.data["study"]["data_seen_details"],
        "overrides": {}, "override_reason": None, "sensitivity_name": None,
        "data_files": list(DATA_FILES), "data_format": "long", "data_cleaning_label_map": {"ctl": "control"},
        "families": ["A", "B"], "control": "control",
        "method": a["method"], "adjustment": a["adjustment"], "direction": a["direction"],
        "alpha_per_family": 0.025, "delta": a["delta"], "seed": a["seed"],
        "random_streams": "independent per component (SeedSequence(seed, crc32(name)))",
        "vsctrl_version": "v-vsctrl", "vsctrl_git_commit": "abc1234", "python": "v-python",
        "numpy": "v-numpy", "scipy": "v-scipy", "pandas": "v-pandas", "matplotlib": "v-matplotlib",
    }
    assert spec.effective["analysis"]["alpha"] == 0.05       # the plan's α is not touched


def test_build_manifest_auto_filled_and_unnamed_family():
    spec = dataclasses.replace(_spec(), auto_filled={"analysis.direction_justification": "default"})
    m = build_manifest(spec, _prepared([None]), {None: 0.05}, "control", "t", None, VERSIONS)
    keys = list(MANIFEST_KEYS)
    keys.insert(keys.index("sensitivity_name"), "auto_filled")
    assert list(m) == keys
    assert m["auto_filled"] == {"analysis.direction_justification": "default"}
    assert m["families"] == [] and m["vsctrl_git_commit"] is None and m["alpha_per_family"] == 0.05


def test_build_manifest_without_plan():
    spec = resolve_run(None, exploratory_config={})
    m = build_manifest(spec, _prepared([None]), {None: 0.05}, None, "t", "g", VERSIONS)
    assert list(m) == MANIFEST_KEYS
    assert [m[k] for k in ("plan_file", "plan_sha256", "plan_date_written", "plan_data_seen",
                           "plan_data_seen_details")] == [None] * 5


def test_build_manifest_is_pure():
    spec, alphas = _spec(), {"A": 0.025, "B": 0.025}
    eff_before = copy.deepcopy(spec.effective)
    args = (spec, _prepared(["A", "B"]), alphas, "control", "t", "g", VERSIONS)
    assert build_manifest(*args) == build_manifest(*args)
    assert spec.effective == eff_before and alphas == {"A": 0.025, "B": 0.025}


def test_alpha_guard_raises_and_names_families():
    alphas = {"A": 0.025, "B": 0.05, "C": 0.025}
    with pytest.raises(ValueError) as e:
        build_manifest(_spec(), _prepared(["A", "B", "C"]), alphas, "control", "t", "g", VERSIONS)
    assert all(s in str(e.value) for s in ("'A': 0.025", "'B': 0.05", "'C': 0.025"))
    assert common_alpha({"A": 0.025, "B": 0.025}) == 0.025 and common_alpha({None: 0.05}) == 0.05


# ---------------------------------------------------------------------------
# write_run: the output inventory (WriteResult.written)
# ---------------------------------------------------------------------------
# Every file a run writes must appear in WriteResult.written, once, in write order.
FIGURES = ("raw_data", "qq_calibrated", "residuals", "estimates", "precision", "block_means")


def _run_capturing(spec, data_specs, outdir, **kwargs):
    """families.run, keeping the WriteResult that write_run returns."""
    seen = {}
    real = families.write_run

    def spy(*args, **kw):
        seen["result"] = real(*args, **kw)
        return seen["result"]

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(families, "write_run", spy)
        rd = families.run(spec, data_specs, outdir, **kwargs)
    assert rd == seen["result"].run_dir
    return seen["result"]


@pytest.fixture(scope="module")
def demo_long_r(demo_root, tmp_path_factory):
    """The long demo (one unnamed family, blocks), primary, figures and R script on."""
    spec = resolve_run(load_plan(REPO / "examples" / "plan_demo.yaml"), {}, "")
    data = [DataSpec(demo_root / "data" / "demo_data_long.xlsx")]
    return {"spec": spec, "families": [None], "figures": True, "r_script": True,
            "write_result": _run_capturing(spec, data, tmp_path_factory.mktemp("inventory_demo"), write_r=True)}


@pytest.fixture(scope="module")
def s1_r(tmp_path_factory):
    """Scenario S1 (families HEK and CHO, blocks), primary, figures and R script on."""
    from test_golden_scenarios import make_s1
    tmp = tmp_path_factory.mktemp("inventory_s1")
    spec = resolve_run(load_plan(REPO / "tests" / "golden" / "plans" / "s1.yaml"), {}, "")
    data = [DataSpec(make_s1(tmp / "s1_data.xlsx"))]
    return {"spec": spec, "families": ["HEK", "CHO"], "figures": True, "r_script": True,
            "write_result": _run_capturing(spec, data, tmp / "runs", write_r=True)}


@pytest.fixture
def few_shared_inventory(few_shared_run):
    """conftest.few_shared_run: a plan built from a dict (it writes plan_used.yaml
    like a file plan), one unnamed family, figures=False, no R script."""
    return {"spec": few_shared_run["spec"], "families": [None], "figures": False, "r_script": False,
            "write_result": few_shared_run["write_result"]}


@pytest.fixture(scope="module")
def exploratory_inventory(tmp_path_factory):
    """An EXPLORATORY run (no plan, so no plan_used.yaml), one unnamed family,
    figures=False, no R script."""
    from test_warning_codes import SMALL_N_SIM, long_df
    tmp = tmp_path_factory.mktemp("inventory_exploratory")
    long_df().to_excel(tmp / "d.xlsx", index=False)
    spec = resolve_run(None, exploratory_config={"groups.control": "Vehicle", **{
        f"analysis.n_sim.{k}": v for k, v in SMALL_N_SIM.items()}})
    assert spec.plan is None
    return {"spec": spec, "families": [None], "figures": False, "r_script": False,
            "write_result": _run_capturing(spec, [DataSpec(tmp / "d.xlsx")], tmp / "runs", figures=False)}


def expected_written(spec, family_names, figures, r_script):
    """The write order of write_run: manifest, plan copy, per family the Excel
    workbook, figures and R script (data file first), then the summary
    workbook (several families), interpretation.txt, report.html, and last
    the integrity inventory outputs.sha256."""
    out = ["run_manifest.json"] + (["plan_used.yaml"] if spec.plan is not None else [])
    for f in family_names:
        sub, stem = ("", "results") if f is None else (f"{f}/", f)
        out.append(f"{sub}{stem}_results.xlsx")
        out += [f"{sub}{stem}_{name}.png" for name in FIGURES] if figures else []
        out += [f"{sub}mixed_model_data.csv", f"{sub}mixed_model.R"] if r_script else []
    if len(family_names) > 1:
        out.append("summary_families.xlsx")
    return out + ["interpretation.txt", "report.html", "outputs.sha256"]


@pytest.mark.parametrize("case", ["demo_long_r", "s1_r", "few_shared_inventory", "exploratory_inventory"])
def test_written_is_every_file_in_write_order(case, request):
    c = request.getfixturevalue(case)
    wr = c["write_result"]
    assert isinstance(wr, WriteResult) and isinstance(wr.written, tuple)
    on_disk = {p.relative_to(wr.run_dir).as_posix() for p in wr.run_dir.rglob("*") if p.is_file()}
    assert len(set(wr.written)) == len(wr.written), "a file is listed twice"
    assert set(wr.written) == on_disk
    assert list(wr.written) == expected_written(c["spec"], c["families"], c["figures"], c["r_script"])


# outputs.sha256: what `sha256sum` writes and `sha256sum -c` reads.
SHA256SUM_LINE = re.compile(r"[0-9a-f]{64}  [^\r\n]+")


@pytest.mark.parametrize("case", ["demo_long_r", "s1_r", "few_shared_inventory", "exploratory_inventory"])
def test_outputs_sha256_hashes_every_other_written_file(case, request):
    wr = request.getfixturevalue(case)["write_result"]
    assert wr.written[-1] == "outputs.sha256"
    lines = (wr.run_dir / "outputs.sha256").read_text(encoding="utf-8").splitlines()
    pairs = [line.split("  ", 1) for line in lines]
    assert [path for _, path in pairs] == list(wr.written[:-1])
    for digest, path in pairs:
        assert digest == hashlib.sha256((wr.run_dir / path).read_bytes()).hexdigest(), path


@pytest.mark.parametrize("case", ["demo_long_r", "s1_r", "few_shared_inventory", "exploratory_inventory"])
def test_outputs_sha256_format(case, request):
    wr = request.getfixturevalue(case)["write_result"]
    raw = (wr.run_dir / "outputs.sha256").read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n") and not raw.endswith(b"\n\n")
    lines = raw.decode("utf-8").split("\n")[:-1]
    assert lines and all(SHA256SUM_LINE.fullmatch(line) for line in lines), lines
    assert all("\\" not in line and not line.split("  ", 1)[1].startswith("/") for line in lines)


def test_write_result_is_frozen(few_shared_run):
    with pytest.raises(dataclasses.FrozenInstanceError):
        few_shared_run["write_result"].written = ()
