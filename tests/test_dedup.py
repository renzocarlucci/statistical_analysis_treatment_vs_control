"""De-duplication of run-level warnings (warn.SUPERSEDED_BY, families.run).

For every SUPERSEDED_BY pair, on the smallest synthetic run that triggers it:
the condition appears exactly once in interpretation.txt, in the HTML
"Warnings (read first)" list and in the family Excel warnings sheet, under the
superseding (family-level) code; `vsctrl validate` still reports the
validation code. When the superseding warning is not emitted, the validation
warning is kept in all three outputs. Run-level warnings tagged for one family
reach only that family's Excel sheet.
"""

import html

import pandas as pd
import pytest
import yaml

from vsctrl import blocks as B
from vsctrl.cli import main
from vsctrl.families import DataSpec, run
from vsctrl.io import read_data
from vsctrl.plan import plan_from_dict, resolve_run
from vsctrl.validate import validate_data
from vsctrl.warn import SUPERSEDED_BY

from test_warning_codes import long_df, plan_dict


# ---------------------------------------------------------------------------
# The smallest runs (the validation trigger cases of test_warning_codes)
# ---------------------------------------------------------------------------
def _no_control(df):
    return df[~((df["group"] == "Vehicle") & (df["block"] == "d4"))]


def _confounded(df):
    df = df.copy()
    df.loc[df["group"] == "DrugA", "block"] = "x"
    return df


def _few_shared(df):
    return df[~((df["group"] == "DrugB") & df["block"].isin(["d2", "d3", "d4"]))]


# case: (data transform, plan kw, validation code, validation message, superseding code, family-level message)
NO_CONTROL_BLOCK = ("Blocks without control: d4. The control should be measured in EVERY block (interleaved).")
CONFOUNDED_BLOCK = ("CONFOUNDING: 'DrugA' was never measured in a block that also contains the control. Its "
                    "difference from control includes the block effect; no analysis can separate them.")
FEW_SHARED_BLOCK = ("'DrugB' shares only 2 block(s) with the control: the analysis with the block as experimental "
                    "unit is not possible for it.")
NO_DELTA = ("No δ: 'inactive' cannot be distinguished from 'inconclusive', and relevance cannot be decided.")

CASES = {
    "no_control": (_no_control, {"block__variable": "day"}, "VALIDATE_BLOCKS_NO_CONTROL",
                   "Blocks without control: d4.", "BLOCK_NO_CONTROL", NO_CONTROL_BLOCK),
    "confounded": (_confounded, {"block__variable": "day"}, "VALIDATE_CONFOUNDED",
                   "CONFOUNDING: 'DrugA' never shares a block with the control.", "BLOCK_CONFOUNDED",
                   CONFOUNDED_BLOCK),
    "few_shared": (_few_shared, {"block__variable": "day"}, "VALIDATE_FEW_SHARED_BLOCKS",
                   "'DrugB' shares only 2 block(s) with the control.", "BLOCK_FEW_SHARED", FEW_SHARED_BLOCK),
    "no_delta": (lambda df: df, {}, "PLAN_NO_DELTA", NO_DELTA, "INFER_NO_DELTA", NO_DELTA),
}


def test_cases_cover_superseded_by():
    assert {(c[2], c[4]) for c in CASES.values()} == set(SUPERSEDED_BY.items())


def _setup(tmp_path, case, overrides=None):
    transform, kw, *_ = CASES[case]
    p = tmp_path / f"{case}.xlsx"
    transform(long_df()).to_excel(p, index=False)
    d = plan_dict(**kw)
    plan = plan_from_dict(d)
    reason = "test" if overrides else ""
    return d, plan, resolve_run(plan, overrides=overrides, reason=reason), p


def _outputs(rd, stem="results", sub=None):
    """(interpretation.txt, HTML warnings list, Excel warnings sheet) of a run folder."""
    txt = (rd / "interpretation.txt").read_text(encoding="utf-8")
    page = (rd / "report.html").read_text(encoding="utf-8")
    start = page.index("<h2>Warnings (read first)</h2>")
    wlist = page[start:page.index("<h2>", start + 1)]
    xl = pd.read_excel((sub or rd) / f"{stem}_results.xlsx", sheet_name="warnings")
    return txt, wlist, xl


def _validation_codes(plan, path):
    long = read_data(path)
    errors, warns = validate_data(long, plan, "long")
    assert errors == [], errors
    return [w.code for w in plan.warnings + warns]


def _cli_validate(tmp_path, plan_d, path, capsys):
    pf = tmp_path / "plan.yaml"
    pf.write_text(yaml.safe_dump(plan_d, allow_unicode=True), encoding="utf-8")
    assert main(["validate", str(pf), "--data", str(path)]) == 0
    return capsys.readouterr().out


# ---------------------------------------------------------------------------
# 1. Each pair: once, under the superseding code; validation unchanged
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("case", list(CASES))
def test_condition_reported_once_under_superseding_code(tmp_path, case, capsys, request):
    _, _, v_code, v_msg, f_code, f_msg = CASES[case]
    plan_d, plan, spec, path = _setup(tmp_path, case)

    # vsctrl validate still reports the validation code (and the CLI prints its message)
    assert _validation_codes(plan, path).count(v_code) == 1
    assert f"WARNING: {v_msg}" in _cli_validate(tmp_path, plan_d, path, capsys).splitlines()

    if case == "few_shared":
        # the same analysis as test_warning_codes._few_shared_run: run once per session (conftest)
        shared = request.getfixturevalue("few_shared_run")
        assert shared["spec"].effective == spec.effective and shared["spec"].label == spec.label
        assert pd.read_excel(shared["specs"][0].path).equals(pd.read_excel(path))
        rd = shared["run_dir"]
    else:
        rd = run(spec, [DataSpec(path)], tmp_path / "runs", figures=False)
    txt, wlist, xl = _outputs(rd)
    codes = list(xl["code"])
    assert codes.count(f_code) == 1 and v_code not in codes
    assert list(xl["warning"]).count(f_msg) == 1
    assert wlist.count(html.escape(f_msg)) == 1
    assert txt.count(f" - {f_msg}") == 1
    if v_msg != f_msg:                     # the validation wording is absent
        assert html.escape(v_msg) not in wlist.replace(html.escape(f_msg), "")
        assert f" - {v_msg}\n" not in txt and v_msg not in list(xl["warning"])


# ---------------------------------------------------------------------------
# 2. Superseding warning not emitted: the validation warning is kept
# ---------------------------------------------------------------------------
@pytest.fixture
def silent_block_design(monkeypatch):
    """block_design that emits no warnings (no valid input stops it emitting the
    block-level counterpart of a validation warning)."""
    real = B.block_design

    def silent(fam, warnings):
        return real(fam, [])
    monkeypatch.setattr(B, "block_design", silent)


@pytest.mark.parametrize("case", ["no_control", "confounded", "few_shared"])
def test_validation_warning_kept_without_counterpart(tmp_path, case, silent_block_design):
    _, _, v_code, v_msg, f_code, _ = CASES[case]
    _, _, spec, path = _setup(tmp_path, case)
    rd = run(spec, [DataSpec(path)], tmp_path / "runs", figures=False)
    txt, wlist, xl = _outputs(rd)
    assert list(xl["code"]).count(v_code) == 1 and f_code not in set(xl["code"])
    assert list(xl["warning"]).count(v_msg) == 1
    assert wlist.count(html.escape(v_msg)) == 1
    assert txt.count(f" - {v_msg}\n") == 1


def test_sensitivity_with_delta_reports_no_delta_warning(tmp_path):
    """A SENSITIVITY run that sets δ on a plan without δ. Plan-level warnings
    come from the run's effective config (RunSpec.warnings), so the run has
    neither PLAN_NO_DELTA nor INFER_NO_DELTA."""
    _, plan, spec, path = _setup(tmp_path, "no_delta", overrides={"analysis.delta": 5,
                                                                  "analysis.delta_justification_biology": "b"})
    assert spec.label.startswith("SENSITIVITY")
    assert "PLAN_NO_DELTA" in [w.code for w in plan.warnings]          # the plan file still has no δ
    rd = run(spec, [DataSpec(path)], tmp_path / "runs", figures=False)
    txt, wlist, xl = _outputs(rd)
    assert not {"PLAN_NO_DELTA", "INFER_NO_DELTA"} & set(xl["code"])
    assert NO_DELTA not in list(xl["warning"])
    assert html.escape(NO_DELTA) not in wlist
    assert NO_DELTA not in txt


@pytest.fixture
def silent_infer_no_delta(monkeypatch):
    """analyze_family without INFER_NO_DELTA in its warnings (no valid input
    stops it emitting the family-level counterpart of PLAN_NO_DELTA)."""
    from dataclasses import replace

    from vsctrl import families
    real = families.analyze_family

    def silent(*args, **kwargs):
        res = real(*args, **kwargs)
        return replace(res, warnings=[w for w in res.warnings if w.code != "INFER_NO_DELTA"])
    monkeypatch.setattr(families, "analyze_family", silent)


def test_plan_no_delta_kept_without_counterpart(tmp_path, silent_infer_no_delta):
    _, _, spec, path = _setup(tmp_path, "no_delta")
    assert spec.is_primary
    rd = run(spec, [DataSpec(path)], tmp_path / "runs", figures=False)
    txt, wlist, xl = _outputs(rd)
    assert list(xl["code"]).count("PLAN_NO_DELTA") == 1 and "INFER_NO_DELTA" not in set(xl["code"])
    assert list(xl["warning"]).count(NO_DELTA) == 1
    assert wlist.count(html.escape(NO_DELTA)) == 1
    assert txt.count(f" - {NO_DELTA}") == 1


# ---------------------------------------------------------------------------
# 4. Plan-level warnings follow the run's effective config
# ---------------------------------------------------------------------------
DUNNETT_PLAN = ("Primary method Dunnett assumes equal variances; it is invalid when the max/min variance ratio "
                "exceeds about 4. Welch is the recommended default.")


def test_sensitivity_dunnett_reports_dunnett_warning(tmp_path):
    """A SENSITIVITY run overriding analysis.method=dunnett on a Welch plan
    reports PLAN_DUNNETT_EQUAL_VARIANCES in all three outputs."""
    _, plan, spec, path = _setup(tmp_path, "no_delta", overrides={"analysis.method": "dunnett"})
    assert spec.label.startswith("SENSITIVITY")
    assert "PLAN_DUNNETT_EQUAL_VARIANCES" not in [w.code for w in plan.warnings]
    rd = run(spec, [DataSpec(path)], tmp_path / "runs", figures=False)
    txt, wlist, xl = _outputs(rd)
    assert list(xl["code"]).count("PLAN_DUNNETT_EQUAL_VARIANCES") == 1
    assert list(xl["warning"]).count(DUNNETT_PLAN) == 1
    assert wlist.count(html.escape(DUNNETT_PLAN)) == 1
    assert txt.count(f" - {DUNNETT_PLAN}") == 1


# ---------------------------------------------------------------------------
# 3. Two families: a validation warning tagged for one family
# ---------------------------------------------------------------------------
def _two_families(tmp_path):
    specs = []
    for fam in ("Cav3.1", "Cav3.2"):
        df = long_df()
        df["measurement_id"] = fam + "-" + df["measurement_id"]
        if fam == "Cav3.1":
            df = _few_shared(df)
        p = tmp_path / f"{fam}.xlsx"
        df.to_excel(p, index=False)
        specs.append(DataSpec(p, family=fam))
    plan = plan_from_dict(plan_dict(block__variable="day",
                                    families={"variable": "channel", "levels": ["Cav3.1", "Cav3.2"]}))
    return resolve_run(plan), specs


def _family_sheets(rd):
    return [pd.read_excel(rd / s / f"{s}_results.xlsx", sheet_name="warnings") for s in ("Cav3-1", "Cav3-2")]


def test_family_tagged_validation_warning_only_in_its_sheet(tmp_path, silent_block_design):
    spec, specs = _two_families(tmp_path)
    msg = "'DrugB' shares only 2 block(s) with the control [family Cav3.1]."
    a, b = _family_sheets(run(spec, specs, tmp_path / "runs", figures=False))
    assert list(a["code"]).count("VALIDATE_FEW_SHARED_BLOCKS") == 1 and msg in list(a["warning"])
    assert "VALIDATE_FEW_SHARED_BLOCKS" not in set(b["code"]) and msg not in list(b["warning"])


def test_family_tagged_condition_superseded_in_its_sheet(tmp_path):
    spec, specs = _two_families(tmp_path)
    a, b = _family_sheets(run(spec, specs, tmp_path / "runs", figures=False))
    assert list(a["code"]).count("BLOCK_FEW_SHARED") == 1 and "VALIDATE_FEW_SHARED_BLOCKS" not in set(a["code"])
    assert not {"BLOCK_FEW_SHARED", "VALIDATE_FEW_SHARED_BLOCKS"} & set(b["code"])
