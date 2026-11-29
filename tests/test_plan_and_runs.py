"""Plan handling, run labels, never-overwrite, template round trip, multi-family,
reproducibility of random streams, HTML report."""

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml
from openpyxl import load_workbook

from vsctrl import cli
from vsctrl import inference as I
from vsctrl.families import DataSpec, ValidationFailed, new_run_dir, run
from vsctrl.io import read_data
from vsctrl.pipeline import analyze_family
from vsctrl.plan import PlanError, load_plan, plan_from_dict, resolve_run
from vsctrl.rng import Streams
from vsctrl.template import write_template
from vsctrl.validate import validate_data

GROUPS = ["Vehicle", "DrugA", "DrugB", "DrugC"]


def _plan_dict(**kw):
    d = {
        "study": {"title": "test", "date_written": "2026-01-01", "data_seen": False},
        "groups": {"control": "Vehicle", "treatments": GROUPS[1:]},
        "block": {"variable": "day"},
        "response": {"units": "%", "bounds": {"lower": 0, "upper": 100, "applies_to": "mean"},
                     "out_of_range_tolerance": 5},
        "analysis": {"n_sim": {"maxt": 2000, "normality": 300, "permutation_mc": 2000, "gap": 300,
                               "colocation": 300}},
        "exclusion_criteria": [{"code": "SEAL", "rule": "seal < 1 GOhm"}],
        "sensitivity_analyses": ["without_flagged_values", "brunner_munzel_holm", "block_analysis",
                                 "including_excluded_rows",
                                 {"name": "one_sided", "override": {"analysis.direction": "greater"},
                                  "reason": "pre-declared"}],
    }
    for k, v in kw.items():
        cur = d
        parts = k.split("__")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = v
    return d


def _write_plan(tmp_path, **kw):
    p = tmp_path / "plan.yaml"
    p.write_text(yaml.safe_dump(_plan_dict(**kw), sort_keys=False), encoding="utf-8")
    return p


def _long_df(seed=0, families=None, n_blocks=5, per=2):
    rng = np.random.default_rng(seed)
    rows = []
    fams = families or [None]
    eff = {"Vehicle": 0, "DrugA": 40, "DrugB": 3, "DrugC": 80}
    k = 0
    for f in fams:
        for b in range(n_blocks):
            for g in GROUPS:
                for _ in range(per):
                    k += 1
                    r = {"group": g, "value": float(np.clip(eff[g] + rng.normal(0, 5), -3, 103)),
                         "block": f"d{b}", "date": f"2026-02-0{b + 1}", "measurement_id": f"m{k}",
                         "excluded": "N", "exclusion_reason": None}
                    if f:
                        r["family"] = f
                    rows.append(r)
    return pd.DataFrame(rows)


def _fill_template(template, df, out):
    wb = load_workbook(template)
    ws = wb["data"]
    cols = [c.value for c in ws[1]]
    for i, r in enumerate(df.to_dict("records"), 2):
        for j, c in enumerate(cols, 1):
            ws.cell(row=i, column=j, value=r.get(c))
    wb.save(out)
    return out


# ---------------------------------------------------------------- plan
def test_plan_requires_honest_fields(tmp_path):
    d = _plan_dict()
    del d["study"]["data_seen"]
    p = tmp_path / "p.yaml"
    p.write_text(yaml.safe_dump(d))
    with pytest.raises(PlanError, match="data_seen"):
        load_plan(p)


def test_plan_unknown_key_rejected(tmp_path):
    with pytest.raises(PlanError, match="Unknown key 'analysis.directon'"):
        load_plan(_write_plan(tmp_path, analysis__directon="greater"))


def test_one_sided_needs_justification(tmp_path):
    with pytest.raises(PlanError, match="direction_justification"):
        load_plan(_write_plan(tmp_path, analysis__direction="greater"))


def test_labels_primary_post_and_sensitivity(tmp_path):
    plan = load_plan(_write_plan(tmp_path))
    assert resolve_run(plan).label == "PRIMARY"
    plan2 = load_plan(_write_plan(tmp_path, study__data_seen=True, study__data_seen_details="v1"))
    assert resolve_run(plan2).label == "PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)"
    s = resolve_run(plan, {"analysis.adjustment": "maxt"}, "check max-t")
    assert s.kind == "sensitivity" and s.label.startswith("SENSITIVITY (POST HOC)")
    s2 = resolve_run(plan, sensitivity="one_sided")
    assert s2.label == "SENSITIVITY: one_sided" and s2.effective["analysis"]["direction"] == "greater"
    with pytest.raises(PlanError, match="--reason"):
        resolve_run(plan, {"analysis.alpha": 0.1}, "")
    with pytest.raises(PlanError, match="cannot be overridden"):
        resolve_run(plan, {"study.data_seen": True}, "x")


def test_default_reason_of_plan_sensitivity_without_reason():
    """A plan sensitivity without 'reason': the default says whether it was
    declared post hoc, and a one-sided entry's auto-filled
    direction_justification carries that default."""
    d = _plan_dict()
    d["sensitivity_analyses"] = [
        {"name": "greater_post", "override": {"analysis.direction": "greater"}, "label_post_hoc": True},
        {"name": "greater_pre", "override": {"analysis.direction": "greater"}},
        {"name": "greater_post_why", "override": {"analysis.direction": "greater"}, "label_post_hoc": True,
         "reason": "reviewer asked"}]
    plan = plan_from_dict(d)
    post = resolve_run(plan, sensitivity="greater_post")
    assert post.label == "SENSITIVITY (POST HOC): greater_post"
    assert post.reason == "declared in the plan as post hoc; no reason given"
    assert post.effective["analysis"]["direction_justification"] == (
        "(sensitivity run) declared in the plan as post hoc; no reason given")
    assert post.auto_filled == {"analysis.direction_justification": "from override_reason"}
    pre = resolve_run(plan, sensitivity="greater_pre")
    assert pre.label == "SENSITIVITY: greater_pre" and pre.reason == "pre-declared sensitivity analysis"
    assert pre.effective["analysis"]["direction_justification"] == "(sensitivity run) pre-declared sensitivity analysis"
    assert resolve_run(plan, sensitivity="greater_post_why").reason == "reviewer asked"
    assert resolve_run(plan, {}, "from the CLI", sensitivity="greater_post").reason == "from the CLI"


def test_cli_conflict_is_error(tmp_path, capsys=None):
    p = _write_plan(tmp_path)
    df = _long_df()
    df.to_excel(tmp_path / "d.xlsx", index=False)
    with pytest.raises(SystemExit, match="differ from the plan"):
        cli.main(["analyze", str(p), "--data", str(tmp_path / "d.xlsx"), "--direction", "greater",
                  "--outdir", str(tmp_path / "runs")])


def test_never_overwrite(tmp_path):
    a = new_run_dir(tmp_path, "PRIMARY", "abc")
    b = new_run_dir(tmp_path, "PRIMARY", "abc")
    assert a != b and a.exists() and b.exists()


# ---------------------------------------------------------------- template + validator
def test_template_round_trip_and_validation(tmp_path):
    plan = load_plan(_write_plan(tmp_path))
    t = write_template(plan, tmp_path / "template.xlsx")
    wb = load_workbook(t)
    assert wb.sheetnames[0] == "instructions" and "data" in wb.sheetnames
    dvs = wb["data"].data_validations.dataValidation
    assert any("lists!$A$2" in (dv.formula1 or "") for dv in dvs)
    good = _fill_template(t, _long_df(), tmp_path / "filled.xlsx")
    long = read_data(good)
    errors, warnings = validate_data(long, plan, "long")
    assert errors == [], errors

    bad = _long_df()
    bad.loc[0, "group"] = "Druga"                         # case mismatch
    bad.loc[1, "group"] = "DrugX"                         # unknown
    bad.loc[2, ["excluded", "exclusion_reason"]] = ["Y", "outlier"]  # not a criterion
    bad.loc[3, "excluded"] = "Y"                          # no reason
    bad.loc[5, "measurement_id"] = bad.loc[4, "measurement_id"]
    f = _fill_template(t, bad, tmp_path / "bad.xlsx")
    errors, _ = validate_data(read_data(f), plan, "long")
    txt = "\n".join(errors)
    assert "only in case" in txt and "'DrugX' is not in the plan" in txt
    assert "'outlier' is not a pre-specified" in txt and "without an exclusion_reason" in txt
    assert "Duplicate measurement_id" in txt


def test_validator_requires_block_when_declared(tmp_path):
    plan = load_plan(_write_plan(tmp_path))
    df = _long_df().drop(columns=["block"])
    df.to_excel(tmp_path / "d.xlsx", index=False)
    errors, _ = validate_data(read_data(tmp_path / "d.xlsx"), plan, "long")
    assert any("block" in e for e in errors)


# ---------------------------------------------------------------- full runs
@pytest.fixture
def no_text_write_of_plan_used(monkeypatch):
    """pathlib.Path.write_text raises for a file named plan_used.yaml: a run
    that still succeeds wrote plan_used.yaml as bytes (on every platform)."""
    real = Path.write_text

    def write_text(self, *args, **kwargs):
        if self.name == "plan_used.yaml":
            raise AssertionError("plan_used.yaml written in text mode")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", write_text)


@pytest.mark.usefixtures("no_text_write_of_plan_used")
def test_dict_plan_run_writes_plan_used(tmp_path):
    """A plan built from a dict carries its YAML text: the run writes it as
    plan_used.yaml, whose raw-bytes hash is the manifest's plan_sha256, and
    which loads back to the same effective configuration."""
    d = _plan_dict()
    _long_df().to_excel(tmp_path / "d.xlsx", index=False)
    plan = plan_from_dict(d)
    assert plan.path is None
    assert plan.raw_text == yaml.safe_dump(d, sort_keys=False, allow_unicode=True)
    assert plan.sha256 == hashlib.sha256(plan.raw_text.encode("utf-8")).hexdigest()
    spec = resolve_run(plan)
    rd = run(spec, [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs", figures=False)
    m = json.loads((rd / "run_manifest.json").read_text())
    assert m["plan_file"] is None and m["plan_sha256"] == plan.sha256
    copy = rd / "plan_used.yaml"
    assert hashlib.sha256(copy.read_bytes()).hexdigest() == m["plan_sha256"]
    assert "plan_used.yaml" in (rd / "outputs.sha256").read_text(encoding="utf-8")
    again = load_plan(copy)
    assert again.sha256 == plan.sha256
    assert resolve_run(again).effective == spec.effective
    assert resolve_run(again, sensitivity="one_sided").effective == resolve_run(plan, sensitivity="one_sided").effective


@pytest.mark.parametrize("encode", [
    pytest.param(lambda text: text.replace("\n", "\r\n").encode("utf-8"), id="crlf"),
    pytest.param(lambda text: b"\xef\xbb\xbf" + text.encode("utf-8"), id="utf8-bom"),
])
def test_plan_used_is_byte_identical(tmp_path, encode, no_text_write_of_plan_used):
    """plan_used.yaml is the plan file's raw bytes, unchanged (no text-mode
    write, no decode/encode round trip), so its SHA-256 is plan_sha256. The
    CRLF and BOM cases document the requirement; on Linux a text-mode write
    would also keep these bytes, so no_text_write_of_plan_used is what makes
    the test fail there if plan_used.yaml were written as text."""
    p = tmp_path / "plan.yaml"
    p.write_bytes(encode(yaml.safe_dump(_plan_dict(), sort_keys=False)))
    original = p.read_bytes()
    _long_df().to_excel(tmp_path / "d.xlsx", index=False)
    plan = load_plan(p)
    rd = run(resolve_run(plan), [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs", figures=False)
    m = json.loads((rd / "run_manifest.json").read_text(encoding="utf-8"))
    copy = (rd / "plan_used.yaml").read_bytes()
    assert hashlib.sha256(copy).hexdigest() == m["plan_sha256"] == hashlib.sha256(original).hexdigest()
    assert copy == original


def test_full_run_outputs_and_html(tmp_path):
    p = _write_plan(tmp_path)
    df = _long_df()
    df.loc[0, ["excluded", "exclusion_reason"]] = ["Y", "SEAL"]
    df.to_excel(tmp_path / "d.xlsx", index=False)
    plan = load_plan(p)
    rd = run(resolve_run(plan), [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs")
    sx = pd.read_excel(rd / "results_results.xlsx", sheet_name="sens_excluded")
    if sx["conclusion_changes"].any():
        assert "Including the technically excluded" in (rd / "interpretation.txt").read_text()
    m = json.loads((rd / "run_manifest.json").read_text())
    assert m["run_label"] == "PRIMARY" and m["plan_sha256"] == plan.sha256
    assert plan.sha256 == hashlib.sha256(p.read_bytes()).hexdigest()   # a file plan: its raw bytes
    assert (rd / "plan_used.yaml").read_text() == p.read_text()
    html = (rd / "report.html").read_text()
    assert "PRIMARY" in html and "Plan vs run" in html and "data:image/png;base64" in html
    assert "http://" not in html and "https://" not in html
    wb = load_workbook(rd / "results_results.xlsx", read_only=True)
    assert wb.sheetnames[0] == "README"
    for s in ("comparisons", "within_block_contrasts", "block_table", "sens_excluded", "gaps", "precision"):
        assert s in wb.sheetnames, s
    rd2 = run(resolve_run(plan, sensitivity="one_sided"), [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs")
    assert rd2 != rd
    assert "SENSITIVITY" in (rd2 / "report.html").read_text()
    diff = pd.read_excel(rd2 / "results_results.xlsx", sheet_name="plan_vs_run")
    # the plan gives no direction_justification: it is auto-filled from the reason and shown
    assert list(diff["field"]) == ["analysis.direction", "analysis.direction_justification"]


def test_one_sided_auto_fill_visible(tmp_path):
    """A one-sided override without a plan justification auto-fills
    analysis.direction_justification from --reason; plan_vs_run (Excel and
    report.html) and the manifest show it next to the override."""
    import html

    _long_df().to_excel(tmp_path / "d.xlsx", index=False)
    spec = resolve_run(load_plan(_write_plan(tmp_path)), {"analysis.direction": "greater"}, "visibility check")
    rd = run(spec, [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs", figures=False)
    expected = {"analysis.direction": ("'two-sided'", "'greater'"),
                "analysis.direction_justification": ("''", "'(sensitivity run) visibility check'")}

    diff = pd.read_excel(rd / "results_results.xlsx", sheet_name="plan_vs_run", keep_default_na=False)
    assert {r.field: (r.plan, r.run) for r in diff.itertuples()} == expected

    page = (rd / "report.html").read_text(encoding="utf-8")
    section = page.split("<h2>Plan vs run</h2>", 1)[1].split("<h2>", 1)[0]
    cells = re.findall(r"<tr>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*<td>(.*?)</td>\s*</tr>", section, re.S)
    assert {html.unescape(f): (html.unescape(p), html.unescape(r)) for f, p, r in cells} == expected

    m = json.loads((rd / "run_manifest.json").read_text(encoding="utf-8"))
    assert m["overrides"] == {"analysis.direction": "greater"}
    assert m["override_reason"] == "visibility check"
    assert m["auto_filled"] == {"analysis.direction_justification": "from override_reason"}


def test_multi_family_summary_and_warning(tmp_path):
    p = _write_plan(tmp_path, families={"variable": "channel", "levels": ["Cav3.1", "Cav3.2"]})
    df = _long_df(families=["Cav3.1", "Cav3.2"])
    df.to_excel(tmp_path / "d.xlsx", index=False)
    rd = run(resolve_run(load_plan(p)), [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs")
    s = pd.read_excel(rd / "summary_families.xlsx", sheet_name="summary")
    assert set(s["family"]) == {"Cav3.1", "Cav3.2"} and len(s) == 6
    txt = (rd / "interpretation.txt").read_text()
    assert "BETWEEN-FAMILY COMPARISONS WERE NOT TESTED" in txt and "per family" in txt


FIGURES = ("raw_data", "qq_calibrated", "residuals", "estimates", "precision", "block_means")
IMG = re.compile(r'\n<img alt="[^"]*" src="data:image/png;base64,[A-Za-z0-9+/=]*">')


def test_figures_false_omits_only_figures(tmp_path, monkeypatch):
    """A default run writes every figure; figures=False (tests only) differs
    from it only by the missing PNGs and the figure blocks in report.html."""
    import datetime as dt
    from types import SimpleNamespace
    from vsctrl import families

    frozen = dt.datetime(2026, 1, 2, 3, 4, 5)       # same 'created' and folder name in both runs
    monkeypatch.setattr(families, "dt", SimpleNamespace(datetime=SimpleNamespace(now=lambda: frozen)))
    p = _write_plan(tmp_path, families={"variable": "channel", "levels": ["Cav3.1", "Cav3.2"]})
    _long_df(families=["Cav3.1", "Cav3.2"]).to_excel(tmp_path / "d.xlsx", index=False)
    spec = resolve_run(load_plan(p))
    full = run(spec, [DataSpec(tmp_path / "d.xlsx")], tmp_path / "full")
    bare = run(spec, [DataSpec(tmp_path / "d.xlsx")], tmp_path / "bare", figures=False)
    assert full.name == bare.name

    files = lambda rd: {q.relative_to(rd).as_posix() for q in rd.rglob("*") if q.is_file()}
    pngs = {f"{s}/{s}_{f}.png" for s in ("Cav3-1", "Cav3-2") for f in FIGURES}
    assert {f for f in files(full) if f.endswith(".png")} == pngs
    assert files(bare) == files(full) - pngs
    for f in sorted(files(bare)):
        a, b = full / f, bare / f
        if f.endswith(".xlsx"):
            sa, sb = pd.read_excel(a, sheet_name=None), pd.read_excel(b, sheet_name=None)
            assert list(sa) == list(sb), f
            for name in sa:
                pd.testing.assert_frame_equal(sa[name], sb[name], check_exact=True, obj=f"{f}:{name}")
        elif f == "outputs.sha256":                  # same files, in the same order, less the PNGs
            paths = lambda q: [line.split("  ", 1)[1] for line in q.read_text(encoding="utf-8").splitlines()]
            assert paths(b) == [x for x in paths(a) if x not in pngs]
        elif f == "report.html":
            ha, hb = a.read_text(encoding="utf-8"), b.read_text(encoding="utf-8")
            assert len(IMG.findall(ha)) == len(pngs) and not IMG.findall(hb)
            assert IMG.sub("", ha) == hb
        else:                                        # interpretation.txt, run_manifest.json, plan_used.yaml
            assert a.read_bytes() == b.read_bytes(), f


@pytest.mark.real_git
def test_manifest_records_real_git_commit(tmp_path):
    """The only run in the suite with the real families._git_commit (conftest
    stubs it elsewhere): the short HEAD of the package's checkout, plus
    "+dirty" iff tracked files have changes (untracked files are ignored,
    as in _git_commit)."""
    import subprocess
    from vsctrl import families

    here = Path(families.__file__).resolve().parent
    git = lambda *a: subprocess.run(["git", "-C", str(here), *a], capture_output=True, text=True,
                                    check=True).stdout.strip()
    _long_df().to_excel(tmp_path / "d.xlsx", index=False)
    rd = run(resolve_run(load_plan(_write_plan(tmp_path))), [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs")
    commit = json.loads((rd / "run_manifest.json").read_text())["vsctrl_git_commit"]
    dirty = git("status", "--porcelain", "--untracked-files=no") != ""
    assert commit == git("rev-parse", "--short", "HEAD") + ("+dirty" if dirty else "")


def test_validation_failure_stops_run(tmp_path):
    p = _write_plan(tmp_path)
    df = _long_df()
    df.loc[df["group"] == "DrugC", "group"] = "Drug C"
    df.to_excel(tmp_path / "d.xlsx", index=False)
    with pytest.raises(ValidationFailed):
        run(resolve_run(load_plan(p)), [DataSpec(tmp_path / "d.xlsx")], tmp_path / "runs")
    assert not (tmp_path / "runs").exists() or not any((tmp_path / "runs").iterdir())


def test_random_streams_independent_of_other_components(tmp_path):
    """max-t p-values do not change when the concordance analyses are skipped."""
    plan = load_plan(_write_plan(tmp_path, analysis__adjustment="maxt"))
    long = read_data(_fill_template(write_template(plan, tmp_path / "t.xlsx"), _long_df(), tmp_path / "f.xlsx"))
    eff = resolve_run(plan).effective
    r1 = analyze_family(long, eff, Streams(1), control="Vehicle", order=plan.groups, compute_concordance=True)
    r2 = analyze_family(long, eff, Streams(1), control="Vehicle", order=plan.groups, compute_concordance=False)
    assert np.array_equal(r1.primary["p_adj"], r2.primary["p_adj"])
    assert np.array_equal(r1.primary["ci_sim_lower"], r2.primary["ci_sim_lower"])


# ---------------------------------------------------------------- plan-level warnings of a run
REPO = Path(__file__).resolve().parents[1]
GOLDEN_PLANS = {"demo_long": REPO / "examples" / "plan_demo.yaml",
                "demo_wide": REPO / "examples" / "plan_demo_wide.yaml",
                **{s: REPO / "tests" / "golden" / "plans" / f"{s}.yaml" for s in ("s1", "s2", "s3")}}


@pytest.mark.parametrize("case", [*GOLDEN_PLANS, "cav3_golden_run"])
def test_primary_run_warnings_equal_plan_warnings(case):
    """For a PRIMARY run the effective config is the plan, so RunSpec.warnings
    (validate_plan on the effective config) equals plan.warnings: every golden
    plan, and the frozen Cav3 study plan."""
    import os
    if case == "cav3_golden_run":
        golden = os.environ.get("VSCTRL_GOLDEN_RUN")
        if not golden or not Path(golden).is_dir():
            pytest.skip("VSCTRL_GOLDEN_RUN does not point to a run folder")
        path = Path(golden) / "plan_used.yaml"
    else:
        path = GOLDEN_PLANS[case]
    plan = load_plan(path)
    spec = resolve_run(plan)
    assert spec.is_primary
    assert spec.warnings == plan.warnings
