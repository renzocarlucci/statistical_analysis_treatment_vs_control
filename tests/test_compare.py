"""compare.compare_workbooks: the "rerun" mode (identity vs description in the
provenance sheets) and the "strict" mode. Every test compares the session
demo-long maxt_adjustment SENSITIVITY run (never modified) with an altered
copy in tmp_path."""

import shutil
from pathlib import Path

import pytest
from openpyxl import load_workbook

from vsctrl.compare import Difference, Note, compare_workbooks

WB = "results_results.xlsx"


@pytest.fixture
def pair(demo_long, tmp_path):
    """(original run folder, a copy the test may alter)."""
    original = next(r["run_dir"] for r in demo_long["runs"] if r["spec"].sensitivity_name == "maxt_adjustment")
    return original, Path(shutil.copytree(original, tmp_path / original.name))


def _edit(run_dir: Path, sheet: str, change):
    path = run_dir / WB
    wb = load_workbook(path)
    change(wb[sheet])
    wb.save(path)


def _set(ws, key, column, value):
    """Set column of the row whose first cell is key."""
    j = [c.value for c in ws[1]].index(column) + 1
    row = next(r[0].row for r in ws.iter_rows(min_row=2) if r[0].value == key)
    ws.cell(row=row, column=j).value = value


def test_unaltered_copy_is_identical_in_both_modes(pair):
    original, copy = pair
    assert compare_workbooks(original, copy, mode="rerun") == ([], [])
    assert compare_workbooks(original, copy, mode="strict") == ([], [])


def test_mode_is_required(pair):
    with pytest.raises(TypeError):
        compare_workbooks(*pair)
    with pytest.raises(ValueError):
        compare_workbooks(*pair, mode="lenient")


def _extra_run_row(ws):
    ws.append(["extra_field", "described differently"])


def _extra_plan_vs_run_row(ws):
    ws.append(["analysis.delta_justification_biology", "''", "'added by a later version'"])


def test_a_extra_non_identity_run_row_is_a_note(pair):
    original, copy = pair
    _edit(copy, "run", _extra_run_row)
    assert compare_workbooks(original, copy, mode="rerun") == ([], [Note(WB, "run", "added", "extra_field")])


def test_b_changed_overrides_is_a_difference(pair):
    original, copy = pair
    _edit(copy, "run", lambda ws: _set(ws, "overrides", "value", "{'analysis.adjustment': 'holm'}"))
    differences, notes = compare_workbooks(original, copy, mode="rerun")
    assert notes == []
    assert len(differences) == 1
    d = differences[0]
    assert (d.workbook, d.sheet, d.kind) == (WB, "run", "identity")
    assert d.expected == ["overrides", "{'analysis.adjustment': 'maxt'}"]
    assert d.actual == ["overrides", "{'analysis.adjustment': 'holm'}"]


def test_c_changed_override_row_in_plan_vs_run_is_a_difference(pair):
    original, copy = pair
    _edit(copy, "plan_vs_run", lambda ws: _set(ws, "analysis.adjustment", "run", "'holm'"))
    differences, notes = compare_workbooks(original, copy, mode="rerun")
    assert notes == []
    assert [(d.workbook, d.sheet, d.kind, d.expected[0]) for d in differences] == \
        [(WB, "plan_vs_run", "identity", "analysis.adjustment")]
    assert differences[0].actual == ["analysis.adjustment", "'holm'", "'holm'"]


def test_d_extra_non_override_plan_vs_run_row_is_a_note(pair):
    original, copy = pair
    _edit(copy, "plan_vs_run", _extra_plan_vs_run_row)
    assert compare_workbooks(original, copy, mode="rerun") == \
        ([], [Note(WB, "plan_vs_run", "added", "analysis.delta_justification_biology")])


def test_e_changed_result_cell_is_a_difference(pair):
    original, copy = pair
    _edit(copy, "comparisons", lambda ws: setattr(
        ws.cell(row=3, column=[c.value for c in ws[1]].index("difference") + 1), "value",
        ws.cell(row=3, column=[c.value for c in ws[1]].index("difference") + 1).value + 0.5))
    differences, notes = compare_workbooks(original, copy, mode="rerun")
    assert notes == []
    assert [(d.workbook, d.sheet, d.column, d.row, d.kind) for d in differences] == \
        [(WB, "comparisons", "difference", 1, "value")]


def test_f_strict_flags_the_rerun_notes(pair):
    """The changes that are notes in "rerun" mode, (a) and (d), are differences in "strict" mode."""
    original, copy = pair
    _edit(copy, "run", _extra_run_row)
    _edit(copy, "plan_vs_run", _extra_plan_vs_run_row)
    differences, notes = compare_workbooks(original, copy, mode="strict")
    assert notes == []
    assert [(d.sheet, d.kind) for d in differences] == [("run", "rows"), ("plan_vs_run", "rows")]
    assert all(isinstance(d, Difference) for d in differences)
    assert len(compare_workbooks(original, copy, mode="rerun")[1]) == 2
