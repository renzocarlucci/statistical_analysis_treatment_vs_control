"""Every warning code is reachable.

A code is covered either by a golden snapshot (tests/golden/*.json record the
codes of each family's warnings) or by a trigger test below: a minimal valid
input that produces the warning, asserting its code and a stable substring of
its message. TRIGGERED lists the codes the trigger tests assert; the meta-test
checks that snapshots and trigger tests together cover CODES exactly.
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vsctrl import blocks as B
from vsctrl import diagnostics as D
from vsctrl import inference as I
from vsctrl import report
from vsctrl.families import DataSpec, run
from vsctrl.io import FamilyData, read_data
from vsctrl.pipeline import analyze_family
from vsctrl.plan import plan_from_dict, resolve_run
from vsctrl.rng import Streams
from vsctrl.validate import validate_data
from vsctrl.warn import CODES

GOLDEN = Path(__file__).resolve().parent / "golden"

# Codes asserted by the trigger tests in this module (read by the meta-test).
TRIGGERED = [
    "PLAN_DELTA_BELOW_DRIFT", "PLAN_DUNNETT_EQUAL_VARIANCES", "PLAN_DELTA_NOT_FOR_BM", "PLAN_NO_DELTA",
    "PLAN_SIMILAR_GROUP_NAMES",
    "VALIDATE_REASON_NOT_EXCLUDED", "VALIDATE_BLOCKS_NO_CONTROL", "VALIDATE_CONFOUNDED",
    "VALIDATE_FEW_SHARED_BLOCKS", "VALIDATE_DATES_BEFORE_PLAN",
    "LABEL_MISMATCH_RESOLVED", "LABEL_MISMATCH",
    "ALPHA_ACROSS_FAMILIES", "ALPHA_PER_FAMILY", "ALPHA_BETWEEN_FAMILIES_NOT_TESTED",
    "DIAG_CEILING", "DIAG_FLOOR",
    "INFER_HOLM_BOUND_DELTA", "INFER_BM_P_MIN_UNATTAINABLE",
    "METHOD_DUNNETT_VARIANCE_RATIO",
    "BLOCK_CONFOUNDED", "BLOCK_FEW_SHARED", "BLOCK_NO_CONTROL", "BLOCK_FEW_BLOCKS", "BLOCK_DESIGN_EFFECT",
    "BLOCK_WITHIN_NOT_POSSIBLE",
]

GROUPS = ["Vehicle", "DrugA", "DrugB"]
SMALL_N_SIM = {"maxt": 500, "normality": 100, "permutation_mc": 500, "gap": 100, "colocation": 100}


def find(warnings, code):
    """The single warning with this code."""
    hits = [w for w in warnings if w.code == code]
    assert len(hits) == 1, (code, [w.code for w in warnings])
    return hits[0]


def plan_dict(**kw):
    """A minimal valid plan; kw sets nested keys written as 'analysis__delta'."""
    d = {"study": {"title": "t", "date_written": "2026-01-01", "data_seen": False},
         "groups": {"control": "Vehicle", "treatments": GROUPS[1:]},
         "analysis": {"n_sim": dict(SMALL_N_SIM)},
         "exclusion_criteria": [{"code": "SEAL", "rule": "seal < 1 GOhm"}]}
    for k, v in kw.items():
        cur = d
        *head, last = k.split("__")
        for p in head:
            cur = cur.setdefault(p, {})
        cur[last] = v
    return d


def long_df(effects=None, n_blocks=5, per=2, family=None, sd=1.0):
    """Long data: every group in every block, `per` measurements per cell, fixed values."""
    effects = effects or {"Vehicle": 0.0, "DrugA": 40.0, "DrugB": 3.0}
    offs = np.linspace(-1, 1, per) if per > 1 else np.zeros(1)
    rows, k = [], 0
    for b in range(n_blocks):
        for g, e in effects.items():
            for o in offs:
                k += 1
                rows.append({"group": g, "value": e + sd * (o + 0.1 * b), "block": f"d{b}",
                             "date": f"2026-02-0{b + 1}", "measurement_id": f"m{k}", "excluded": "N",
                             "exclusion_reason": None, **({"family": family} if family else {})})
    return pd.DataFrame(rows)


def read(df, tmp_path, name="d.xlsx"):
    p = tmp_path / name
    df.to_excel(p, index=False)
    return read_data(p), p


# ---------------------------------------------------------------------------
# plan.validate_plan
# ---------------------------------------------------------------------------
def test_plan_delta_below_drift():
    p = plan_from_dict(plan_dict(analysis__delta=5, analysis__delta_justification_biology="b",
                                 analysis__assay_noise={"between_session_sd_of_mean": 8}))
    assert "is not larger than the between-session SD" in find(p.warnings, "PLAN_DELTA_BELOW_DRIFT").message


def test_plan_dunnett_equal_variances():
    p = plan_from_dict(plan_dict(analysis__method="dunnett"))
    assert "Dunnett assumes equal variances" in find(p.warnings, "PLAN_DUNNETT_EQUAL_VARIANCES").message


def test_plan_delta_not_for_bm():
    p = plan_from_dict(plan_dict(analysis__method="brunner_munzel", analysis__delta=5,
                                 analysis__delta_justification_biology="b"))
    assert "δ does not apply to Brunner–Munzel" in find(p.warnings, "PLAN_DELTA_NOT_FOR_BM").message


def test_plan_no_delta():
    p = plan_from_dict(plan_dict())
    assert find(p.warnings, "PLAN_NO_DELTA").message.startswith("No δ: 'inactive' cannot be distinguished")


def test_plan_similar_group_names():
    p = plan_from_dict(plan_dict(groups__treatments=["Mestranol", "Mestranoll"]))
    assert "are very similar" in find(p.warnings, "PLAN_SIMILAR_GROUP_NAMES").message


# ---------------------------------------------------------------------------
# validate.validate_data
# ---------------------------------------------------------------------------
def _validate(df, tmp_path, **plan_kw):
    long, _ = read(df, tmp_path)
    errors, warnings = validate_data(long, plan_from_dict(plan_dict(block__variable="day", **plan_kw)), "long")
    assert errors == [], errors
    return warnings


def test_validate_reason_not_excluded(tmp_path):
    df = long_df()
    df.loc[0, "exclusion_reason"] = "SEAL"
    w = find(_validate(df, tmp_path), "VALIDATE_REASON_NOT_EXCLUDED")
    assert "have an exclusion_reason but excluded = N" in w.message


def test_validate_blocks_without_control(tmp_path):
    df = long_df()
    df = df[~((df["group"] == "Vehicle") & (df["block"] == "d4"))]
    w = find(_validate(df, tmp_path), "VALIDATE_BLOCKS_NO_CONTROL")
    assert w.message == "Blocks without control: d4." and w.family is None


def test_validate_confounded(tmp_path):
    df = long_df()
    df.loc[df["group"] == "DrugA", "block"] = "x"
    w = find(_validate(df, tmp_path), "VALIDATE_CONFOUNDED")
    assert w.message == "CONFOUNDING: 'DrugA' never shares a block with the control." and w.treatments == ("DrugA",)


def test_validate_few_shared_blocks_with_family(tmp_path):
    df = long_df(family="Cav3.1")
    df = df[~((df["group"] == "DrugB") & df["block"].isin(["d2", "d3", "d4"]))]
    w = find(_validate(df, tmp_path, families={"variable": "channel", "levels": ["Cav3.1"]}),
             "VALIDATE_FEW_SHARED_BLOCKS")
    assert w.message == "'DrugB' shares only 2 block(s) with the control [family Cav3.1]."
    assert w.family == "Cav3.1" and w.treatments == ("DrugB",)


def test_validate_dates_before_plan(tmp_path):
    w = find(_validate(long_df(), tmp_path, study__date_written="2026-03-01"), "VALIDATE_DATES_BEFORE_PLAN")
    assert "before the plan was written (2026-03-01)" in w.message


# ---------------------------------------------------------------------------
# families.run: label consistency and α across families (run-level warnings)
# ---------------------------------------------------------------------------
@pytest.fixture
def run_level(monkeypatch):
    """Run families.run and return the run-level warnings it passes to the reports."""
    seen = {}
    real = report.write_interpretation

    def spy(path, header_lines, fam_results, label, diff, global_warnings):
        seen["global"] = list(global_warnings)
        return real(path, header_lines, fam_results, label, diff, global_warnings)

    monkeypatch.setattr(report, "write_interpretation", spy)

    def go(spec, specs, outdir):
        run(spec, specs, outdir, figures=False)
        return seen["global"]
    return go


def _two_family_files(tmp_path, rename_b=None):
    specs = []
    for fam in ("Cav3.1", "Cav3.2"):
        df = long_df(per=1)
        df["measurement_id"] = fam + "-" + df["measurement_id"]
        if fam == "Cav3.2" and rename_b:
            df["group"] = df["group"].replace(rename_b)
        p = tmp_path / f"{fam}.xlsx"
        df.to_excel(p, index=False)
        specs.append(DataSpec(p, family=fam))
    return specs


def test_alpha_across_families_and_label_map(tmp_path, run_level):
    specs = _two_family_files(tmp_path, rename_b={"DrugB": "Drug-B"})
    plan = plan_from_dict(plan_dict(families={"variable": "channel", "levels": ["Cav3.1", "Cav3.2"],
                                              "alpha_scope": "across_families"},
                                    data_cleaning={"label_map": {"Drug-B": "DrugB"}}))
    w = run_level(resolve_run(plan), specs, tmp_path / "runs")
    assert "resolved by data_cleaning.label_map (Drug-B→DrugB)" in find(w, "LABEL_MISMATCH_RESOLVED").message
    assert "each family is tested at α/2 = 0.025 (Bonferroni)" in find(w, "ALPHA_ACROSS_FAMILIES").message
    assert find(w, "ALPHA_BETWEEN_FAMILIES_NOT_TESTED").message == report.BETWEEN_FAMILY_WARNING
    assert not any(x.code == "PLAN_NO_DELTA" for x in w)          # dropped by families.run


def test_alpha_per_family(tmp_path, run_level):
    plan = plan_from_dict(plan_dict(families={"variable": "channel", "levels": ["Cav3.1", "Cav3.2"]}))
    w = run_level(resolve_run(plan), _two_family_files(tmp_path), tmp_path / "runs")
    assert "per family: the error rate across the 2 families is not controlled" in find(w, "ALPHA_PER_FAMILY").message
    assert find(w, "ALPHA_BETWEEN_FAMILIES_NOT_TESTED").message.startswith("BETWEEN-FAMILY COMPARISONS WERE NOT TESTED")


def test_label_mismatch_unresolved_exploratory(tmp_path, run_level):
    """With a plan, an unresolved mismatch also fails validation (the run stops);
    an EXPLORATORY run has no validation, so the warning reaches the outputs."""
    specs = _two_family_files(tmp_path, rename_b={"DrugB": "Drug-B"})
    spec = resolve_run(None, exploratory_config={"groups.control": "Vehicle", **{
        f"analysis.n_sim.{k}": v for k, v in SMALL_N_SIM.items()}})
    w = run_level(spec, specs, tmp_path / "runs")
    m = find(w, "LABEL_MISMATCH").message
    assert m.startswith("LABEL MISMATCH: 'Drug-B'") and "before any joint analysis" in m


# ---------------------------------------------------------------------------
# diagnostics.check_range
# ---------------------------------------------------------------------------
def test_ceiling_and_floor():
    g = {"ctrl": np.array([50., 52, 48, 51]), "hi": np.array([99., 100, 98, 99]), "lo": np.array([0., 1, 2, 1])}
    w = []
    D.check_range(g, "ctrl", 0, 100, "mean", 5, 0.05, w)
    assert [x.code for x in w] == ["DIAG_CEILING", "DIAG_FLOOR"]
    assert w[0].message.startswith("CEILING effect in 'hi' (median 99)") and w[0].treatments == ("hi",)
    assert w[1].message == "FLOOR effect in 'lo' (median 1): truncated variance." and w[1].treatments == ("lo",)


# ---------------------------------------------------------------------------
# inference.bound_consistency_warnings
# ---------------------------------------------------------------------------
def test_holm_bound_delta():
    """Holm's step-down rejects 'effect > δ' for C, the Bonferroni bound does not clear δ."""
    base = np.array([-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5])
    g = {"control": base, "A": base + 40, "B": base + 40, "C": base + 11.5}
    cfg = I.InferenceConfig(direction="two-sided", delta=10.0)
    res = I.compare(g, "control", "welch", cfg, np.random.default_rng(0))
    w = find(I.bound_consistency_warnings(res, cfg), "INFER_HOLM_BOUND_DELTA")
    assert w.message == "Holm declares 'effect > δ' but the simultaneous bound does not exceed δ for: C."
    assert w.treatments == ("C",)


# ---------------------------------------------------------------------------
# pipeline.analyze_family
# ---------------------------------------------------------------------------
def _analyze(df, tmp_path, **plan_kw):
    long, _ = read(df, tmp_path)
    plan = plan_from_dict(plan_dict(**plan_kw))
    return analyze_family(long, resolve_run(plan).effective, Streams(1), control="Vehicle",
                          order=plan.groups, fmt="long").warnings


def test_bm_min_p_unattainable(tmp_path):
    w = _analyze(long_df(n_blocks=1, per=3), tmp_path, analysis__method="brunner_munzel")
    assert "cannot reach significance after Holm" in find(w, "INFER_BM_P_MIN_UNATTAINABLE").message


def test_dunnett_variance_ratio(tmp_path):
    df = long_df(n_blocks=1, per=6)
    df.loc[df["group"] == "DrugB", "value"] = 3 + 10 * (df.loc[df["group"] == "DrugB", "value"] - 3)
    w = _analyze(df, tmp_path, analysis__method="dunnett")
    assert "bounds are falsely narrow" in find(w, "METHOD_DUNNETT_VARIANCE_RATIO").message


def test_within_block_not_possible(tmp_path):
    w = _analyze(long_df(n_blocks=2, per=3), tmp_path, block__variable="day")
    assert "the within-block analysis is not possible" in find(w, "BLOCK_WITHIN_NOT_POSSIBLE").message


# ---------------------------------------------------------------------------
# blocks.block_design
# ---------------------------------------------------------------------------
def _fam(groups, blocks):
    return FamilyData(name=None, control="ctrl", groups=groups, blocks=blocks,
                      rows={g: np.arange(len(x)) for g, x in groups.items()},
                      sources={g: np.array(["f"] * len(x)) for g, x in groups.items()})


def test_block_confounded_few_shared_no_control_few_blocks():
    g = {"ctrl": np.array([1., 2, 3, 2, 1, 3]), "A": np.array([5., 6, 7, 6]), "B": np.array([3., 4, 5, 4])}
    b = {"ctrl": np.array(["d1", "d1", "d2", "d2", "d3", "d3"]), "A": np.array(["d4", "d4", "d4", "d4"]),
         "B": np.array(["d1", "d1", "d2", "d2"])}
    w = []
    B.block_design(_fam(g, b), w)
    assert find(w, "BLOCK_CONFOUNDED").message.startswith("CONFOUNDING: 'A' was never measured")
    assert find(w, "BLOCK_FEW_SHARED").message.startswith("'B' shares only 2 block(s) with the control")
    assert find(w, "BLOCK_NO_CONTROL").message == ("Blocks without control: d4. The control should be measured "
                                                   "in EVERY block (interleaved).")
    assert find(w, "BLOCK_FEW_BLOCKS").message.startswith("Only 4 blocks: the ICC is very poorly estimated")
    assert find(w, "BLOCK_CONFOUNDED").treatments == ("A",) and find(w, "BLOCK_FEW_SHARED").treatments == ("B",)


def test_block_design_effect():
    offs = np.repeat(np.arange(6) * 10.0, 4) + np.tile([-0.1, 0.0, 0.1, 0.05], 6)
    blk = np.repeat([f"d{i}" for i in range(6)], 4)
    w = []
    _, _, glob, _ = B.block_design(_fam({"ctrl": offs, "A": offs + 5}, {"ctrl": blk, "A": blk}), w)
    assert glob["design_effect"] > 1.5
    assert "the per-measurement analysis is anticonservative" in find(w, "BLOCK_DESIGN_EFFECT").message


# ---------------------------------------------------------------------------
# De-duplication: SUPERSEDED_BY (families.run), per-family Excel, HTML
# ---------------------------------------------------------------------------
def test_drop_superseded_rules():
    from vsctrl.warn import RunWarning, SUPERSEDED_BY, drop_superseded
    assert SUPERSEDED_BY == {"VALIDATE_BLOCKS_NO_CONTROL": "BLOCK_NO_CONTROL",
                             "VALIDATE_CONFOUNDED": "BLOCK_CONFOUNDED",
                             "VALIDATE_FEW_SHARED_BLOCKS": "BLOCK_FEW_SHARED",
                             "PLAN_NO_DELTA": "INFER_NO_DELTA"}
    v_few = RunWarning("VALIDATE_FEW_SHARED_BLOCKS", "v", family="HEK", treatments=("A",))
    v_conf = RunWarning("VALIDATE_CONFOUNDED", "c", family=None, treatments=("B",))
    v_noc = RunWarning("VALIDATE_BLOCKS_NO_CONTROL", "n", family="HEK")
    p_nod = RunWarning("PLAN_NO_DELTA", "d")
    other = RunWarning("ALPHA_PER_FAMILY", "a")
    run_level = [other, v_few, v_conf, v_noc, p_nod]
    b_few = RunWarning("BLOCK_FEW_SHARED", "b", treatments=("A",))
    # superseding code emitted for the same family (and treatments): dropped
    got = drop_superseded(run_level, [("HEK", b_few), ("HEK", RunWarning("BLOCK_NO_CONTROL", "x")),
                                      (None, RunWarning("BLOCK_CONFOUNDED", "y", treatments=("B",))),
                                      ("CHO", RunWarning("INFER_NO_DELTA", "z"))])
    assert got == [other]
    # superseding code absent, in another family, or for another treatment: kept
    assert drop_superseded(run_level, []) == run_level
    assert drop_superseded([v_few], [("CHO", b_few)]) == [v_few]
    assert drop_superseded([v_few], [("HEK", RunWarning("BLOCK_FEW_SHARED", "b", treatments=("Z",)))]) == [v_few]


def _few_shared_run(tmp_path):
    df = long_df()
    df = df[~((df["group"] == "DrugB") & df["block"].isin(["d2", "d3", "d4"]))]
    p = tmp_path / "fewshared.xlsx"
    df.to_excel(p, index=False)
    plan = plan_from_dict(plan_dict(block__variable="day"))
    return resolve_run(plan), [DataSpec(p)]


def test_validation_warning_superseded_in_run_outputs(tmp_path, few_shared_run):
    """_few_shared_run, run once per session (conftest.few_shared_run)."""
    spec, specs = few_shared_run["spec"], few_shared_run["specs"]
    long, _ = read(pd.read_excel(specs[0].path), tmp_path, "v.xlsx")
    assert find(validate_data(long, spec.plan, "long")[1], "VALIDATE_FEW_SHARED_BLOCKS")   # still emitted
    w = few_shared_run["global_warnings"]
    assert not any(x.code in ("VALIDATE_FEW_SHARED_BLOCKS", "PLAN_NO_DELTA") for x in w)
    rd = few_shared_run["run_dir"]
    xl = pd.read_excel(rd / "results_results.xlsx", sheet_name="warnings")
    assert list(xl["code"]).count("BLOCK_FEW_SHARED") == 1 and "VALIDATE_FEW_SHARED_BLOCKS" not in set(xl["code"])
    page = (rd / "report.html").read_text(encoding="utf-8")
    assert page.count("shares only 2 block(s) with the control") == 1      # list only, not the embedded text
    assert "Warnings: see &#x27;Warnings (read first)&#x27;." in page
    txt = (rd / "interpretation.txt").read_text(encoding="utf-8")
    assert txt.count("shares only 2 block(s) with the control") == 1


def test_excel_gets_only_own_family_run_level_warnings(tmp_path, monkeypatch):
    """A family-tagged run-level warning that nothing supersedes (injected)."""
    from vsctrl import families
    from vsctrl.warn import RunWarning
    real = families.validate_data

    def extra(long, plan, fmt):
        errors, warns = real(long, plan, fmt)
        return errors, warns + [RunWarning("VALIDATE_FEW_SHARED_BLOCKS", "only for Cav3.1", family="Cav3.1",
                                           treatments=("Ghost",))]
    monkeypatch.setattr(families, "validate_data", extra)
    plan = plan_from_dict(plan_dict(families={"variable": "channel", "levels": ["Cav3.1", "Cav3.2"]}))
    rd = run(resolve_run(plan), _two_family_files(tmp_path), tmp_path / "runs", figures=False)
    m1 = list(pd.read_excel(rd / "Cav3-1" / "Cav3-1_results.xlsx", sheet_name="warnings")["warning"])
    m2 = list(pd.read_excel(rd / "Cav3-2" / "Cav3-2_results.xlsx", sheet_name="warnings")["warning"])
    assert "only for Cav3.1" in m1 and "only for Cav3.1" not in m2
    assert report.BETWEEN_FAMILY_WARNING in m1 and report.BETWEEN_FAMILY_WARNING in m2   # family None: both


# ---------------------------------------------------------------------------
# Coverage
# ---------------------------------------------------------------------------
def snapshot_codes() -> set:
    codes = set()
    for f in GOLDEN.glob("*.json"):
        for r in json.loads(f.read_text(encoding="utf-8"))["runs"]:
            for fw in r["family_warnings"]:
                codes.update(fw["codes"])
    return codes


def test_every_code_is_covered():
    triggered = set(TRIGGERED)
    assert len(triggered) == len(TRIGGERED), "duplicate in TRIGGERED"
    covered = snapshot_codes() | triggered
    assert set(CODES) == covered, {"not covered": sorted(set(CODES) - covered),
                                   "not in CODES": sorted(covered - set(CODES))}
