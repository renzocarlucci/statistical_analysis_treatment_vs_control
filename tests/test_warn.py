"""vsctrl.warn: the RunWarning type and the CODES registry."""

import dataclasses
import re

import pytest

from vsctrl.warn import CATEGORIES, CODES, PREFIXES, RunWarning


def test_run_warning_fields_and_defaults():
    w = RunWarning("DIAG_SMALL_N", "Some group has n < 5.")
    assert (w.code, w.message, w.family, w.treatments) == ("DIAG_SMALL_N", "Some group has n < 5.", None, ())
    w2 = RunWarning("BLOCK_CONFOUNDED", "x", family="HEK", treatments=("Drug A",))
    assert w2.family == "HEK" and w2.treatments == ("Drug A",)


def test_unknown_code_rejected():
    with pytest.raises(ValueError, match="Unknown warning code 'NOT_A_CODE'"):
        RunWarning("NOT_A_CODE", "text")


def test_run_warning_is_frozen():
    w = RunWarning("DIAG_SMALL_N", "text")
    with pytest.raises(dataclasses.FrozenInstanceError):
        w.message = "other"


def test_codes_are_upper_snake_with_origin_prefix():
    for code, (_, desc) in CODES.items():
        assert re.fullmatch(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)+", code), code
        assert code.startswith(PREFIXES), code
        assert isinstance(desc, str) and desc.strip() and "\n" not in desc, code


def test_categories_display_order_and_headings():
    assert list(CATEGORIES.items()) == [("conclusion", "Affects a conclusion"),
                                        ("assumption", "Assumptions and data quality"),
                                        ("context", "Design and context")]


def test_every_code_has_exactly_one_category_9_15_19():
    conclusion = {"METHOD_DISCORDANT", "SENS_FLAGGED_CHANGES", "SENS_EXCLUDED_CHANGES", "BLOCK_WITHIN_CHANGES",
                  "INFER_HOLM_BOUND_ZERO", "INFER_HOLM_BOUND_DELTA", "LABEL_MISMATCH", "VALIDATE_CONFOUNDED",
                  "BLOCK_CONFOUNDED"}
    assumption = {"DIAG_SMALL_N", "DIAG_NORMALITY_DOUBTFUL", "DIAG_QQ_ENVELOPE", "DIAG_ROBUST_Z_FLAGGED",
                  "DIAG_OUT_OF_RANGE", "DIAG_CEILING", "DIAG_FLOOR", "DIAG_GAP_MEAN_NOT_MEANINGFUL",
                  "DIAG_GAP_SINGLE_VALUE", "DIAG_COLOCATION", "METHOD_DUNNETT_VARIANCE_RATIO",
                  "INFER_BM_P_MIN_UNATTAINABLE", "SENS_FLAGGED_KEPT_ALL", "VALIDATE_REASON_NOT_EXCLUDED",
                  "PLAN_DUNNETT_EQUAL_VARIANCES"}
    context = {"ALPHA_ACROSS_FAMILIES", "ALPHA_PER_FAMILY", "ALPHA_BETWEEN_FAMILIES_NOT_TESTED", "INFER_ONE_SIDED",
               "INFER_NO_DELTA", "PLAN_NO_DELTA", "BLOCK_NONE", "BLOCK_FEW_BLOCKS", "BLOCK_DESIGN_EFFECT",
               "BLOCK_NO_CONTROL", "VALIDATE_BLOCKS_NO_CONTROL", "BLOCK_FEW_SHARED", "VALIDATE_FEW_SHARED_BLOCKS",
               "BLOCK_WITHIN_NOT_POSSIBLE", "PLAN_DELTA_BELOW_DRIFT", "PLAN_DELTA_NOT_FOR_BM",
               "PLAN_SIMILAR_GROUP_NAMES", "VALIDATE_DATES_BEFORE_PLAN", "LABEL_MISMATCH_RESOLVED"}
    assert (len(conclusion), len(assumption), len(context)) == (9, 15, 19)
    for code, entry in CODES.items():
        assert isinstance(entry, tuple) and len(entry) == 2 and entry[0] in CATEGORIES, code
    counts = {c: sum(cat == c for cat, _ in CODES.values()) for c in CATEGORIES}
    assert counts == {"conclusion": 9, "assumption": 15, "context": 19}
    expected = {**dict.fromkeys(conclusion, "conclusion"), **dict.fromkeys(assumption, "assumption"),
                **dict.fromkeys(context, "context")}
    assert {code: cat for code, (cat, _) in CODES.items()} == expected


def test_category_is_a_read_only_property_from_codes():
    w = RunWarning("BLOCK_CONFOUNDED", "x", family="HEK")
    assert w.category == "conclusion"
    assert RunWarning("DIAG_SMALL_N", "x").category == "assumption"
    assert RunWarning("BLOCK_NONE", "x").category == "context"
    assert "category" not in {f.name for f in dataclasses.fields(RunWarning)}
    with pytest.raises(TypeError):
        RunWarning("BLOCK_NONE", "x", category="conclusion")
    with pytest.raises(AttributeError):
        w.category = "context"


def test_warnings_grouped_by_category_in_display_order():
    from vsctrl import report
    ws = [RunWarning("BLOCK_NONE", "c1"), RunWarning("DIAG_SMALL_N", "a1"), RunWarning("METHOD_DISCORDANT", "k1"),
          RunWarning("INFER_ONE_SIDED", "c2"), RunWarning("SENS_FLAGGED_CHANGES", "k2")]
    assert [(h, [w.message for w in g]) for h, g in report.group_warnings(ws)] == [
        ("Affects a conclusion", ["k1", "k2"]), ("Assumptions and data quality", ["a1"]),
        ("Design and context", ["c1", "c2"])]
    assert [h for h, _ in report.group_warnings(ws[:1])] == ["Design and context"]     # empty headings omitted
    assert report.warning_section("WARNINGS", ws[:2]) == [
        "", "WARNINGS", " Assumptions and data quality:", " - a1", " Design and context:", " - c1"]
