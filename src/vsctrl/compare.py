"""Comparison of the Excel workbooks of two run folders: is a re-run the same
run? Used by `vsctrl verify --rerun` and by tests/test_golden.py
(test_golden_study_run). The comparison rules live here and nowhere else.

    compare_workbooks(expected_dir, actual_dir, mode) -> (list[Difference], list[Note])

Two modes, no default:
  "strict"  every rule below applies to every sheet; notes are always empty.
            The tests (test_golden_study_run) use it.
  "rerun"   the result sheets (all but PROVENANCE_SHEETS) as in strict. The
            provenance sheets describe the run rather than give results:
            'run'          rows keyed by field; the IDENTITY_FIELDS are strict
                           (a missing, extra or changed identity row is a
                           Difference), masking applies as in strict;
            'plan_vs_run'  rows keyed by field; rows whose field is a key of
                           the expected run's overrides (its 'run' sheet) are
                           strict;
            'README'       description only (rows keyed by sheet).
            Every other change in a provenance sheet (a row added, removed or
            changed) is a Note, which does not fail. vsctrl verify --rerun
            uses it: code changes may describe a run differently (e.g. a new
            manifest field) without changing what was run or its results.

Rules (no Difference means identical):
  workbooks  the *.xlsx files below each folder (relative POSIX paths,
             sorted) must be the same list;
  sheets     the same sheet names in the same order;
  columns    every sheet: the same column names and value kinds (empty, bool,
             numeric, datetime, string), in order;
  rows       the same number of rows;
  values     cell by cell, as pandas reads them back
             (keep_default_na=False, na_values=[""]): strings, ints, bools and
             datetimes identical (type and value); floats within
             |expected - actual| <= ATOL + RTOL * |expected|, NaN equals NaN,
             ±inf must match exactly. The only other tolerance is
             SHAPIRO_EXCEPTION, which applies only inside its (sheet, column)
             pairs.
  masked     in the 'run' sheet (the manifest as field/value rows) the values
             that change from one run or machine to the next: MASKED_FIELDS,
             and the path of every data_files entry (its SHA-256 is compared).
  warnings   a 'warnings' sheet in the layout before warning categories
             (one column: warning) against the current layout (warning, code,
             category): the messages must be the same multiset, each row's
             category must be its code's, the rows are in category order, and
             within each category the expected order is kept. Two warnings
             sheets in the same layout are compared like any other sheet.

Reads only."""

from __future__ import annotations

import ast
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

RTOL, ATOL = 1e-10, 1e-12
# The single declared exception to RTOL: scipy's classical Shapiro-Wilk W and
# its p-value depend on the scipy version (measured differences < 5e-9). It
# covers these four (sheet, column) pairs and nothing else; the calibrated p
# and every other column keep RTOL.
SHAPIRO_EXCEPTION = {
    ("normality", "W"): 1e-7,
    ("normality", "p_classical"): 1e-7,
    ("normality_global", "W"): 1e-7,
    ("normality_global", "p_classical"): 1e-7,
}
# 'run' sheet fields that change from one run or machine to the next (masked).
MASKED_FIELDS = ("created", "vsctrl_version", "vsctrl_git_commit",
                 "python", "numpy", "scipy", "pandas", "matplotlib", "plan_file")
MASK = "<masked>"
LEGACY_WARNING_COLUMNS = ["warning"]
WARNING_COLUMNS = ["warning", "code", "category"]
MODES = ("strict", "rerun")
# "rerun" mode: sheets that describe the run (provenance) rather than give results
PROVENANCE_SHEETS = ("README", "run", "plan_vs_run")
# "rerun" mode: 'run' sheet fields that identify the run (compared strictly)
IDENTITY_FIELDS = ("run_label", "run_kind", "sensitivity_name", "overrides", "override_reason", "plan_sha256",
                   "data_files", "alpha_per_family", "data_cleaning_label_map", "data_format", "seed")


@dataclass(frozen=True)
class Difference:
    """One difference. workbook: path relative to the run folder; sheet and
    column: None when the difference is above that level; row: 0-based data
    row (the header is not counted), None above cell level. kind: workbook,
    sheets, columns, rows, value or warnings. expected/actual: the values
    compared (floats as float)."""
    workbook: str
    sheet: str | None
    column: Any
    row: int | None
    kind: str
    expected: Any
    actual: Any

    def describe(self, workbook: bool = True) -> str:
        """One line; workbook=False leaves out the workbook path."""
        where = " ".join(x for x in (self.workbook if workbook else "",
                                     f"sheet {self.sheet!r}" if self.sheet is not None else "",
                                     f"column {self.column!r}" if self.column is not None else "",
                                     f"row {self.row}" if self.row is not None else "") if x)
        return f"{where + ': ' if where else ''}{self.kind}: expected {self.expected!r}, actual {self.actual!r}"

    def __str__(self):
        return self.describe()


@dataclass(frozen=True)
class Note:
    """A change in a provenance sheet that does not fail ("rerun" mode only).
    change: added, removed or changed; key: the row's key (the 'field' of
    run and plan_vs_run, the 'sheet' of README)."""
    workbook: str
    sheet: str
    change: str
    key: Any

    def describe(self, workbook: bool = True) -> str:
        return f"{self.workbook + ' ' if workbook else ''}{self.sheet}: {self.change} {self.key}"

    def __str__(self):
        return self.describe()


# ---------------------------------------------------------------------------
# Reading a workbook as pandas reads it back
# ---------------------------------------------------------------------------
def _encode(v):
    """One cell: floats as {"f": repr} (so that NaN and ±inf survive), the
    rest as plain JSON values."""
    if v is None:
        return {"f": "nan"}
    if isinstance(v, (bool, np.bool_)):
        return bool(v)
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        return {"f": repr(float(v))}
    if isinstance(v, str):
        return v
    if isinstance(v, (pd.Timestamp, np.datetime64)):
        return {"datetime": pd.Timestamp(v).isoformat()}
    raise TypeError(f"Cannot encode {type(v).__name__}: {v!r}")


def _value_kind(col: pd.Series) -> str:
    if col.notna().sum() == 0:
        return "empty"
    if pd.api.types.is_bool_dtype(col):
        return "bool"
    if pd.api.types.is_numeric_dtype(col):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(col):
        return "datetime"
    return "string"


def _mask_run_sheet(sheet: dict) -> None:
    cols = [c for c, _ in sheet["columns"]]
    fi, vi = cols.index("field"), cols.index("value")
    for row in sheet["rows"]:
        if row[fi] in MASKED_FIELDS:
            row[vi] = MASK
        elif row[fi] == "data_files":
            row[vi] = str([{**f, "path": MASK} for f in ast.literal_eval(row[vi])])


def _read_workbook(path: Path) -> list:
    sheets = pd.read_excel(path, sheet_name=None, keep_default_na=False, na_values=[""])
    out = []
    for name, df in sheets.items():
        sheet = {"name": name,
                 "columns": [[_encode(c), _value_kind(df.iloc[:, i])] for i, c in enumerate(df.columns)],
                 "rows": [[_encode(v) for v in row] for row in df.to_numpy(dtype=object)]}
        if name == "run":
            _mask_run_sheet(sheet)
        out.append(sheet)
    return json.loads(json.dumps(out))      # plain JSON types


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------
def _is_float(x) -> bool:
    return isinstance(x, dict) and set(x) == {"f"}


def _decode(x):
    if _is_float(x):
        return float(x["f"])
    if isinstance(x, dict) and set(x) == {"datetime"}:
        return x["datetime"]
    return x


def _float_close(e: float, g: float, rtol: float) -> bool:
    if math.isnan(e) or math.isnan(g):
        return math.isnan(e) and math.isnan(g)
    if math.isinf(e) or math.isinf(g):
        return e == g
    return abs(e - g) <= ATOL + rtol * abs(e)


def _compare_sheet(wb: str, exp: dict, got: dict, out: list) -> None:
    name = exp["name"]
    if got["columns"] != exp["columns"]:
        out.append(Difference(wb, name, None, None, "columns", exp["columns"], got["columns"]))
        return
    if len(got["rows"]) != len(exp["rows"]):
        out.append(Difference(wb, name, None, None, "rows", len(exp["rows"]), len(got["rows"])))
        return
    cols = [c for c, _ in exp["columns"]]
    for i, (er, gr) in enumerate(zip(exp["rows"], got["rows"])):
        for c, e, g in zip(cols, er, gr):
            if not _cell_same(name, c, e, g):
                out.append(Difference(wb, name, c, i, "value", _decode(e), _decode(g)))


def _cell_same(sheet: str, column, e, g) -> bool:
    if _is_float(e) and _is_float(g):
        return _float_close(float(e["f"]), float(g["f"]), SHAPIRO_EXCEPTION.get((sheet, column), RTOL))
    return type(e) is type(g) and e == g


def _override_keys(exp_sheets: list) -> set:
    """The keys of the overrides recorded in the expected 'run' sheet."""
    run = next((s for s in exp_sheets if s["name"] == "run"), None)
    if run is None:
        return set()
    cols = [c for c, _ in run["columns"]]
    if "field" not in cols or "value" not in cols:
        return set()
    fi, vi = cols.index("field"), cols.index("value")
    for row in run["rows"]:
        if row[fi] == "overrides" and isinstance(row[vi], str):
            try:
                ov = ast.literal_eval(row[vi])
            except (ValueError, SyntaxError):
                return set()
            return set(ov) if isinstance(ov, dict) else set()
    return set()


def _compare_provenance(wb: str, exp: dict, got: dict, strict_keys, out: list, notes: list) -> None:
    """A provenance sheet in "rerun" mode: rows keyed by their first column;
    rows whose key is in strict_keys are compared strictly, any other change
    is a Note."""
    name = exp["name"]
    cols = [c for c, _ in exp["columns"]]
    if [c for c, _ in got["columns"]] != cols or not cols:
        if strict_keys:
            out.append(Difference(wb, name, None, None, "columns", exp["columns"], got["columns"]))
        else:
            notes.append(Note(wb, name, "changed", "(columns)"))
        return
    e_rows = {row[0]: (i, row) for i, row in enumerate(exp["rows"])}
    g_rows = {row[0]: row for row in got["rows"]}
    for key, (i, er) in e_rows.items():
        gr = g_rows.get(key)
        same = gr is not None and all(_cell_same(name, c, e, g) for c, e, g in zip(cols, er, gr))
        if same:
            continue
        if key in strict_keys:
            out.append(Difference(wb, name, None, i, "identity", [_decode(x) for x in er],
                                  None if gr is None else [_decode(x) for x in gr]))
        else:
            notes.append(Note(wb, name, "removed" if gr is None else "changed", key))
    for key, gr in g_rows.items():
        if key in e_rows:
            continue
        if key in strict_keys:
            out.append(Difference(wb, name, None, None, "identity", None, [_decode(x) for x in gr]))
        else:
            notes.append(Note(wb, name, "added", key))


def _compare_legacy_warnings(wb: str, exp: dict, got: dict, out: list) -> None:
    """Warnings sheet before categories (expected) against the current layout."""
    from .warn import CATEGORIES, CODES

    def bad(what, e, g):
        out.append(Difference(wb, "warnings", None, None, "warnings", f"{what}: {e!r}", g))

    old = [r[0] for r in exp["rows"]]
    new = [tuple(r) for r in got["rows"]]
    if Counter(m for m, _, _ in new) != Counter(old):
        bad("messages (multiset)", sorted(old), sorted(m for m, _, _ in new))
        return
    wrong = [(m, code, cat) for m, code, cat in new if code not in CODES or CODES[code][0] != cat]
    if wrong:
        bad("category of each code", "the code's category", wrong)
        return
    order = list(CATEGORIES)
    cats = [order.index(c) for _, _, c in new]
    if cats != sorted(cats):
        bad("category order", order, [c for _, _, c in new])
        return
    cat_of = {m: c for m, _, c in new}
    for c in order:
        e = [m for m in old if cat_of[m] == c]
        g = [m for m, _, cc in new if cc == c]
        if g != e:
            bad(f"order within category {c}", e, g)


def _compare_workbook(wb: str, expected: Path, actual: Path, mode: str, out: list, notes: list) -> None:
    exp, got = _read_workbook(expected), _read_workbook(actual)
    en, gn = [s["name"] for s in exp], [s["name"] for s in got]
    if en != gn:
        out.append(Difference(wb, None, None, None, "sheets", en, gn))
    by_name = {s["name"]: s for s in got}
    strict_keys = {"README": (), "run": IDENTITY_FIELDS, "plan_vs_run": _override_keys(exp)}
    for e in exp:
        g = by_name.get(e["name"])
        if g is None:
            continue
        if mode == "rerun" and e["name"] in PROVENANCE_SHEETS:
            _compare_provenance(wb, e, g, strict_keys[e["name"]], out, notes)
        elif (e["name"] == "warnings" and [c for c, _ in e["columns"]] == LEGACY_WARNING_COLUMNS
                and [c for c, _ in g["columns"]] == WARNING_COLUMNS):
            _compare_legacy_warnings(wb, e, g, out)
        else:
            _compare_sheet(wb, e, g, out)


def workbook_paths(folder) -> list:
    """The *.xlsx files below folder: paths relative to it (POSIX), sorted."""
    folder = Path(folder)
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.xlsx"))


def compare_workbooks(expected_dir, actual_dir, mode: str) -> tuple:
    """(differences, notes) between the workbooks of two run folders, by the
    rules in the module docstring for mode "strict" or "rerun" (no default).
    No Difference means the same; notes are empty in "strict" mode. Reads only."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, not {mode!r}")
    expected_dir, actual_dir = Path(expected_dir), Path(actual_dir)
    ef, af = workbook_paths(expected_dir), workbook_paths(actual_dir)
    out, notes = [], []
    for wb in ef:
        if wb not in af:
            out.append(Difference(wb, None, None, None, "workbook", "present", "absent"))
    for wb in af:
        if wb not in ef:
            out.append(Difference(wb, None, None, None, "workbook", "absent", "present"))
    for wb in ef:
        if wb in af:
            _compare_workbook(wb, expected_dir / wb, actual_dir / wb, mode, out, notes)
    return out, notes
