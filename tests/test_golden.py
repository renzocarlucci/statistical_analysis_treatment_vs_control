"""Frozen outputs: random-stream names and every output of a run.

These are non-regression checks for later refactors: any change to a stream
name, a sheet, a column, a value, a warning or the interpretation text makes
them fail. They never write reference files; tests/golden/regenerate.py does.
"""

import ast
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from vsctrl import diagnostics, families
from vsctrl.families import DataSpec, run
from vsctrl.plan import load_plan, resolve_run
from vsctrl.rng import Streams

REPO = Path(__file__).resolve().parents[1]
DEMO_PLAN = REPO / "examples" / "plan_demo.yaml"
DEMO_PLAN_WIDE = REPO / "examples" / "plan_demo_wide.yaml"
GOLDEN = REPO / "tests" / "golden"


# ---------------------------------------------------------------------------
# Running the synthetic demo
# ---------------------------------------------------------------------------
def make_demo_data(outdir: Path) -> Path:
    """examples/make_demo_data.py into outdir (demo_data_long.xlsx, demo_data_wide.xlsx)."""
    subprocess.run([sys.executable, str(REPO / "examples" / "make_demo_data.py"), str(outdir)],
                   check=True, capture_output=True)
    return outdir


def analyze_all_sensitivities(plan_path: Path, data_path: Path, outdir: Path) -> list:
    """Python-API equivalent of `vsctrl analyze PLAN --data DATA --all-sensitivities --outdir OUTDIR`.

    Returns one dict per run (primary first, then each plan sensitivity with
    overrides) with the RunSpec, the run folder and the FamilyResults as
    returned by pipeline.analyze_family (captured by a pass-through wrapper).
    """
    plan = load_plan(plan_path)
    names = [None] + [s["name"] for s in plan.data["sensitivity_analyses"] if isinstance(s, dict)]
    original = families.analyze_family
    runs = []
    for nm in names:
        caught = []

        def capture(*args, **kwargs):
            res = original(*args, **kwargs)
            caught.append(res)
            return res

        spec = resolve_run(plan, {}, "", sensitivity=nm)
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(families, "analyze_family", capture)
            rd = run(spec, [DataSpec(data_path)], outdir)
        runs.append({"spec": spec, "run_dir": rd, "results": caught})
    return runs


class Recorder:
    """Pass-through wrappers that record which random streams and gap seeds
    are requested. They return exactly what the originals return, so the
    draws are unchanged."""

    def __init__(self):
        self.streams = []        # (prefix, name) for get(), (prefix, "child:" + prefix) for child()
        self.gap_seeds = []

    def install(self, mp):
        get, child, gaps = Streams.get, Streams.child, diagnostics.gaps
        rec = self

        def get_(self, name):
            rec.streams.append((self.prefix, name))
            return get(self, name)

        def child_(self, prefix):
            rec.streams.append((self.prefix, f"child:{prefix}"))
            return child(self, prefix)

        def gaps_(groups, threshold_p, relevant_gap, n_sim, seed, warnings):
            rec.gap_seeds.append(seed)
            return gaps(groups, threshold_p, relevant_gap, n_sim, seed, warnings)

        mp.setattr(Streams, "get", get_)
        mp.setattr(Streams, "child", child_)
        mp.setattr(diagnostics, "gaps", gaps_)


def demo_plan(case: str) -> Path:
    """The plan for one demo case.

    long: examples/plan_demo.yaml.
    wide: examples/plan_demo_wide.yaml. The wide file carries no blocks, and
    plan_demo.yaml declares block.variable = "plate", which validation rejects
    for wide data; plan_demo_wide.yaml differs from it only in
    block.variable: null (wide_rows_are_sessions stays at its default,
    "unknown", so co-location by spreadsheet row runs with its caveat).
    """
    return DEMO_PLAN if case == "long" else DEMO_PLAN_WIDE


def run_demo(case: str, tmp: Path) -> dict:
    """Generate the demo data into tmp and run the case with all sensitivities."""
    data = make_demo_data(tmp / "data")
    runs = analyze_all_sensitivities(demo_plan(case), data / f"demo_data_{case}.xlsx", tmp / "runs")
    return {"case": case, "tmp": tmp, "data": data / f"demo_data_{case}.xlsx", "runs": runs}


@pytest.fixture(scope="module")
def demo_long(tmp_path_factory):
    """The long demo (blocks, one excluded row, δ = 10) with all sensitivities,
    run once with the stream recorder installed."""
    rec = Recorder()
    with pytest.MonkeyPatch.context() as mp:
        rec.install(mp)
        demo = run_demo("long", tmp_path_factory.mktemp("demo_long"))
    return {**demo, "recorder": rec}


# ---------------------------------------------------------------------------
# 1. Stream names
# ---------------------------------------------------------------------------
# Every (prefix, name) requested from rng.Streams by the long demo, primary and
# maxt_adjustment sensitivity runs. Stream names are part of the results
# (key = crc32(prefix + name)): this list must never change in a refactor.
# The demo has a single family, so analyze_family uses the root streams
# (prefix "") and never calls child("family=<name>").
EXPECTED_STREAMS = [
    ("", "colocation"),
    ("", "method:brunner_munzel"),
    ("", "method:dunnett"),
    ("", "method:welch"),
    ("", "normality"),
    ("", "precision"),
    ("", "sens:excluded"),
    ("", "sens:flagged"),
]


def test_stream_names_frozen(demo_long):
    rec = demo_long["recorder"]
    assert sorted(set(rec.streams)) == EXPECTED_STREAMS
    # Known exception (CLAUDE.md invariant 3): diagnostics.gaps gets the raw integer seed, not a stream.
    seed = load_plan(DEMO_PLAN).data["analysis"]["seed"]
    assert len(rec.gap_seeds) == len(demo_long["runs"])
    assert all(type(s) is int and s == seed for s in rec.gap_seeds), rec.gap_seeds


# ---------------------------------------------------------------------------
# 2. CLI options map onto plan keys
# ---------------------------------------------------------------------------
def _leaf_paths(d, prefix=""):
    for k, v in d.items():
        p = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict) and v:
            yield from _leaf_paths(v, p)
        else:
            yield p


def test_cli_to_plan_keys_exist():
    from vsctrl.cli import CLI_TO_PLAN
    from vsctrl.plan import DEFAULT_PLAN
    leaves = set(_leaf_paths(DEFAULT_PLAN))
    missing = {opt: key for opt, key in CLI_TO_PLAN.items() if key not in leaves}
    assert not missing, f"CLI_TO_PLAN values that are not plan keys: {missing}"


# ---------------------------------------------------------------------------
# 3. Golden snapshots: normalising a run folder to JSON
# ---------------------------------------------------------------------------
MASK = "<masked>"
# Manifest fields that change from one run or machine to the next.
VOLATILE_MANIFEST = ("created", "vsctrl_version", "vsctrl_git_commit",
                     "python", "numpy", "scipy", "pandas", "matplotlib")
PATH_MANIFEST = ("plan_file",)        # plus data_files[].path


def encode(v):
    """One cell as JSON. Floats are stored as {"f": repr} so that NaN and ±inf
    survive and the comparison can apply a float tolerance."""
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


def value_kind(col: pd.Series) -> str:
    """Coarse kind of a column as read back: empty (no non-missing value),
    bool, numeric, datetime or string. Kinds instead of pandas dtype names, so
    that a pandas upgrade (e.g. object -> str, int64 -> Int64) does not change
    the snapshots; the values themselves are compared cell by cell."""
    if col.notna().sum() == 0:
        return "empty"
    if pd.api.types.is_bool_dtype(col):
        return "bool"
    if pd.api.types.is_numeric_dtype(col):
        return "numeric"
    if pd.api.types.is_datetime64_any_dtype(col):
        return "datetime"
    return "string"


def read_workbook(path: Path) -> list:
    """Every sheet: name, column names and value kinds in order, values row by
    row, as pandas reads them back (this is what scripts outside the repo see)."""
    sheets = pd.read_excel(path, sheet_name=None, keep_default_na=False, na_values=[""])
    out = []
    for name, df in sheets.items():
        out.append({"name": name,
                    "columns": [[encode(c), value_kind(df.iloc[:, i])] for i, c in enumerate(df.columns)],
                    "rows": [[encode(v) for v in row] for row in df.to_numpy(dtype=object)]})
    return out


def _mask_data_files(files, mask_sha: bool):
    return [{**f, "path": MASK, **({"sha256": MASK} if mask_sha else {})} for f in files]


def mask_run_sheet(sheet: dict, mask_data_sha: bool) -> None:
    """The 'run' sheet repeats the manifest as field/value rows: mask the same fields."""
    cols = [c for c, _ in sheet["columns"]]
    fi, vi = cols.index("field"), cols.index("value")
    for row in sheet["rows"]:
        if row[fi] in VOLATILE_MANIFEST + PATH_MANIFEST:
            row[vi] = MASK
        elif row[fi] == "data_files":
            row[vi] = str(_mask_data_files(ast.literal_eval(row[vi]), mask_data_sha))


def mask_manifest(m: dict, mask_data_sha: bool) -> dict:
    out = {k: (MASK if k in VOLATILE_MANIFEST + PATH_MANIFEST else v) for k, v in m.items()}
    out["data_files"] = _mask_data_files(m["data_files"], mask_data_sha)
    return out


def mask_text(line: str, manifest: dict, run_dir: Path, tmp: Path | None) -> str:
    """Mask volatile values in interpretation.txt: tmp paths, run folder name,
    timestamp, versions and git commit."""
    if tmp is not None:
        line = line.replace(str(tmp), "<tmp>")
    line = line.replace(run_dir.name, "<run_dir>")
    for k in VOLATILE_MANIFEST:
        v = manifest.get(k)
        if v:
            line = re.sub(rf"(?<![\w.]){re.escape(str(v))}(?![\w.])", f"<{k}>", line)
    return line


def normalise_run_dir(run_dir: Path, mask_data_sha: bool, tmp: Path | None = None) -> dict:
    """A run folder as a JSON-able document (workbooks, manifest, interpretation, figures)."""
    manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
    workbooks = []
    for p in sorted(run_dir.rglob("*.xlsx")):
        sheets = read_workbook(p)
        for s in sheets:
            if s["name"] == "run":
                mask_run_sheet(s, mask_data_sha)
        workbooks.append({"file": p.relative_to(run_dir).as_posix(), "sheets": sheets})
    lines = (run_dir / "interpretation.txt").read_text(encoding="utf-8").split("\n")
    return {
        "manifest": mask_manifest(manifest, mask_data_sha),
        "figures": sorted(p.relative_to(run_dir).as_posix() for p in run_dir.rglob("*.png")),
        "interpretation": [mask_text(l, manifest, run_dir, tmp) for l in lines],
        "workbooks": workbooks,
    }


def demo_snapshot(demo: dict) -> dict:
    """Golden document of one demo case. The demo xlsx files are not
    byte-reproducible (openpyxl stores the creation time), so their SHA-256s
    are masked; their content is frozen under input_data instead."""
    runs = []
    for r in demo["runs"]:
        runs.append({"label": r["spec"].label,
                     "family_warnings": [{"family": fr.name, "codes": [w.code for w in fr.warnings],
                                          "warnings": [w.message for w in fr.warnings]}
                                         for fr in r["results"]],
                     **normalise_run_dir(r["run_dir"], mask_data_sha=True, tmp=demo["tmp"])})
    doc = {"case": demo["case"], "input_data": read_workbook(demo["data"]), "runs": runs}
    return json.loads(json.dumps(doc))      # plain JSON types, as when read from the file


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------
RTOL, ATOL = 1e-10, 1e-12


def _float_close(e: float, g: float, rtol: float) -> bool:
    if math.isnan(e) or math.isnan(g):
        return math.isnan(e) and math.isnan(g)
    if math.isinf(e) or math.isinf(g):
        return e == g
    return abs(e - g) <= ATOL + rtol * abs(e)


def _is_float(x) -> bool:
    return isinstance(x, dict) and set(x) == {"f"}


def compare(exp, got, where="", out=None, col_rtol=None):
    """Mismatches between two documents. Strings, ints, bools, keys and order
    must be identical; floats ({"f": repr}) agree within RTOL/ATOL, NaN equals
    NaN and ±inf must match exactly. col_rtol: {(sheet, column): rtol} for
    explicitly declared exceptions, applied only inside that sheet's column."""
    out = [] if out is None else out
    col_rtol = col_rtol or {}
    if _is_float(exp):
        if not _is_float(got):
            out.append(f"{where}: expected float {exp['f']}, got {got!r}")
        elif not _float_close(float(exp["f"]), float(got["f"]), RTOL):
            out.append(f"{where}: expected {exp['f']}, got {got['f']}")
    elif isinstance(exp, dict) and set(exp) == {"name", "columns", "rows"}:
        compare_sheet(exp, got, where, out, col_rtol)
    elif isinstance(exp, dict):
        if not isinstance(got, dict) or list(exp) != list(got):
            out.append(f"{where}: keys {list(exp)} != {list(got) if isinstance(got, dict) else got!r}")
        else:
            for k in exp:
                compare(exp[k], got[k], f"{where}.{k}", out, col_rtol)
    elif isinstance(exp, list):
        if not isinstance(got, list) or len(exp) != len(got):
            out.append(f"{where}: expected list of {len(exp)}, got "
                       f"{len(got) if isinstance(got, list) else type(got).__name__}")
            if isinstance(got, list):
                for i, (e, g) in enumerate(zip(exp, got)):
                    if e != g:
                        out.append(f"{where}[{i}]: first difference: expected {e!r}, got {g!r}")
                        break
        else:
            for i, (e, g) in enumerate(zip(exp, got)):
                compare(e, g, f"{where}[{i}]", out, col_rtol)
    elif type(exp) is not type(got) or exp != got:
        out.append(f"{where}: expected {exp!r}, got {got!r}")
    return out


def compare_sheet(exp, got, where, out, col_rtol):
    where = f"{where}[sheet {exp['name']!r}]"
    if not isinstance(got, dict) or got.get("name") != exp["name"]:
        out.append(f"{where}: got sheet {got.get('name') if isinstance(got, dict) else got!r}")
        return
    if got["columns"] != exp["columns"]:
        out.append(f"{where}: columns/kinds expected {exp['columns']}, got {got['columns']}")
        return
    if len(got["rows"]) != len(exp["rows"]):
        out.append(f"{where}: expected {len(exp['rows'])} rows, got {len(got['rows'])}")
        return
    cols = [c for c, _ in exp["columns"]]
    for i, (er, gr) in enumerate(zip(exp["rows"], got["rows"])):
        for c, e, g in zip(cols, er, gr):
            rtol = col_rtol.get((exp["name"], c), RTOL)
            w = f"{where}[row {i}][{c!r}]"
            if _is_float(e) and _is_float(g):
                if not _float_close(float(e["f"]), float(g["f"]), rtol):
                    out.append(f"{w}: expected {e['f']}, got {g['f']}")
            else:
                compare(e, g, w, out)


def assert_same(exp, got, col_rtol=None):
    bad = compare(exp, got, col_rtol=col_rtol)
    assert not bad, f"{len(bad)} difference(s) from the golden reference:\n  " + "\n  ".join(bad[:40])


def dumps(obj, ind=0, row=False) -> str:
    """JSON for readable diffs: one table row per line (a list of scalars inside
    a list), every other list element and dict entry on its own line."""
    def scalar(x):
        return not isinstance(x, (dict, list)) or (isinstance(x, dict) and set(x) in ({"f"}, {"datetime"}))

    if scalar(obj) or not obj or (row and isinstance(obj, list) and all(scalar(x) for x in obj)):
        return json.dumps(obj, ensure_ascii=False)
    pad = " " * (ind + 1)
    if isinstance(obj, dict):
        body = ",\n".join(f"{pad}{json.dumps(k, ensure_ascii=False)}: {dumps(v, ind + 1)}"
                          for k, v in obj.items())
        return "{\n" + body + "\n" + " " * ind + "}"
    body = ",\n".join(pad + dumps(v, ind + 1, row=True) for v in obj)
    return "[\n" + body + "\n" + " " * ind + "]"


@pytest.fixture(scope="module")
def demo_wide(tmp_path_factory):
    return run_demo("wide", tmp_path_factory.mktemp("demo_wide"))


@pytest.mark.parametrize("case", ["long", "wide"])
def test_golden_demo(case, request):
    ref = GOLDEN / f"demo_{case}.json"
    assert ref.is_file(), f"{ref} missing: write it with tests/golden/regenerate.py"
    expected = json.loads(ref.read_text(encoding="utf-8"))
    got = demo_snapshot(request.getfixturevalue(f"demo_{case}"))
    assert_same(expected, got)


# ---------------------------------------------------------------------------
# 4. Golden run on the study data (read in place; nothing is copied into the repo)
# ---------------------------------------------------------------------------
# The single declared exception to RTOL: scipy's classical Shapiro-Wilk W and
# its p-value depend on the scipy version (measured differences < 5e-9). It
# covers these four (sheet, column) pairs and nothing else; the calibrated p
# and every other column keep RTOL.
SHAPIRO_RTOL = 1e-7
STUDY_COL_RTOL = {
    ("normality", "W"): SHAPIRO_RTOL,
    ("normality", "p_classical"): SHAPIRO_RTOL,
    ("normality_global", "W"): SHAPIRO_RTOL,
    ("normality_global", "p_classical"): SHAPIRO_RTOL,
}


@pytest.mark.regression
def test_golden_study_run(tmp_path):
    import os

    from conftest import regression_data_dir
    from vsctrl.io import sha256

    golden = os.environ.get("VSCTRL_GOLDEN_RUN")
    if not golden or not Path(golden).is_dir():
        pytest.skip("VSCTRL_GOLDEN_RUN does not point to a run folder")
    data_dir = regression_data_dir()
    if data_dir is None:
        pytest.skip("VSCTRL_REGRESSION_DATA not set")
    golden = Path(golden)
    manifest = json.loads((golden / "run_manifest.json").read_text(encoding="utf-8"))

    plan = load_plan(golden / "plan_used.yaml")
    assert plan.sha256 == manifest["plan_sha256"]
    specs = []
    for f in manifest["data_files"]:
        p = data_dir / Path(f["path"]).name
        assert sha256(p) == f["sha256"], f"{p} is not the file the golden run analysed"
        specs.append(DataSpec(p, f["family"]))
    spec = resolve_run(plan, manifest["overrides"], manifest["override_reason"] or "",
                       sensitivity=manifest["sensitivity_name"])
    assert spec.label == manifest["run_label"]
    rd = run(spec, specs, tmp_path / "runs")

    expected = normalise_run_dir(golden, mask_data_sha=False)["workbooks"]
    got = json.loads(json.dumps(normalise_run_dir(rd, mask_data_sha=False, tmp=tmp_path)["workbooks"]))
    assert [w["file"] for w in got] == [w["file"] for w in expected]
    for e, g in zip(expected, got):
        ew = [s for s in e["sheets"] if s["name"] == "warnings"]
        gw = [s for s in g["sheets"] if s["name"] == "warnings"]
        assert len(ew) == len(gw), e["file"]
        if ew:
            check_study_warnings(ew[0], gw[0], e["file"])
            e["sheets"] = [s for s in e["sheets"] if s["name"] != "warnings"]
            g["sheets"] = [s for s in g["sheets"] if s["name"] != "warnings"]
    assert_same(expected, got, col_rtol=STUDY_COL_RTOL)


def check_study_warnings(exp: dict, got: dict, file: str) -> None:
    """The frozen run's warnings sheet has one column (warning, in emission
    order); the current layout adds code and category and orders the rows by
    category. The messages must be the same multiset, each row's category
    must be its code's, and within each category the frozen order is kept."""
    from collections import Counter

    from vsctrl.warn import CATEGORIES, CODES

    assert [c for c, _ in exp["columns"]] == ["warning"], file
    assert [c for c, _ in got["columns"]] == ["warning", "code", "category"], file
    old = [r[0] for r in exp["rows"]]
    new = [tuple(r) for r in got["rows"]]
    assert Counter(m for m, _, _ in new) == Counter(old), file
    assert all(CODES[code][0] == cat for _, code, cat in new), file
    order = list(CATEGORIES)
    assert [order.index(c) for _, _, c in new] == sorted(order.index(c) for _, _, c in new), file
    cat_of = {m: c for m, _, c in new}
    for c in order:
        assert [m for m, _, cc in new if cc == c] == [m for m in old if cat_of[m] == c], (file, c)
