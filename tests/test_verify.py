"""vsctrl verify: the integrity check of a run folder (outputs.sha256, the
plan copy, the data files) and its exit codes. Every test works on its own
copy of one fresh long-demo primary run, so the mutations never interact."""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from vsctrl.cli import main
from vsctrl.families import DataSpec, run
from vsctrl.plan import load_plan, resolve_run

REPO = Path(__file__).resolve().parents[1]
DATA_NAME = "demo_data_long.xlsx"


@pytest.fixture(scope="module")
def demo_run(demo_root, tmp_path_factory):
    """The long demo, primary, with figures: a run folder never modified here."""
    spec = resolve_run(load_plan(REPO / "examples" / "plan_demo.yaml"), {}, "")
    rd = run(spec, [DataSpec(demo_root / "data" / DATA_NAME)], tmp_path_factory.mktemp("verify_demo"))
    return {"run_dir": rd, "data": demo_root / "data" / DATA_NAME}


@pytest.fixture
def rd(demo_run, tmp_path):
    """A copy of the demo run folder that the test may modify."""
    return Path(shutil.copytree(demo_run["run_dir"], tmp_path / demo_run["run_dir"].name))


def verify(capsys, *args):
    code = main(["verify", *map(str, args)])
    captured = capsys.readouterr()
    return code, captured.out.splitlines(), captured.err


def test_clean_run_passes(rd, capsys):
    code, out, _ = verify(capsys, rd)
    assert code == 0
    listed = (rd / "outputs.sha256").read_text(encoding="utf-8").splitlines()
    assert out[:len(listed)] == [f"OK {line.split('  ', 1)[1]}" for line in listed]
    assert out[len(listed):] == ["OK plan_used.yaml (manifest plan_sha256)", "data: not checked", out[-1]]
    assert out[-1].startswith("Summary: ") and out[-1].endswith("PASSED (exit 0)")


def test_modified_excel(rd, capsys):
    wb = rd / "results_results.xlsx"
    raw = bytearray(wb.read_bytes())
    raw[len(raw) // 2] ^= 0x01
    wb.write_bytes(bytes(raw))
    code, out, _ = verify(capsys, rd)
    assert code == 1 and "MODIFIED results_results.xlsx" in out
    assert out[-1].endswith("FAILED (exit 1)")


def test_deleted_figure(rd, capsys):
    (rd / "results_estimates.png").unlink()
    code, out, _ = verify(capsys, rd)
    assert code == 1 and "MISSING results_estimates.png" in out


def test_extra_file(rd, capsys):
    (rd / "notes.txt").write_text("added later\n", encoding="utf-8")
    code, out, _ = verify(capsys, rd)
    assert code == 1 and "UNLISTED notes.txt" in out


@pytest.mark.parametrize("rel", ["Thumbs.db", "desktop.ini", ".DS_Store", "~$results_results.xlsx",
                                 "sub/.DS_Store"])
def test_os_file_ignored(rd, rel, capsys):
    (rd / rel).parent.mkdir(exist_ok=True)
    (rd / rel).write_bytes(b"os")
    code, out, _ = verify(capsys, rd)
    assert code == 0 and f"IGNORED {rel} (operating-system file)" in out
    assert not any(line.startswith("UNLISTED") for line in out)
    assert ", 1 IGNORED;" in out[-1] and out[-1].endswith("PASSED (exit 0)")


@pytest.mark.parametrize("name", ["a~$b.xlsx", "thumbs.db", "Thumbs.db.bak"])
def test_os_file_names_are_exact(rd, name, capsys):
    """"~$" counts only as a prefix and the other names only exactly."""
    (rd / name).write_bytes(b"x")
    code, out, _ = verify(capsys, rd)
    assert code == 1 and f"UNLISTED {name}" in out and not any(line.startswith("IGNORED") for line in out)


def test_edited_plan_copy(rd, capsys):
    p = rd / "plan_used.yaml"
    p.write_bytes(p.read_bytes() + b"# edited\n")
    code, out, _ = verify(capsys, rd)
    assert code == 1
    assert "MODIFIED plan_used.yaml" in out and "MODIFIED plan_used.yaml (manifest plan_sha256)" in out


def test_no_inventory(rd, capsys):
    (rd / "outputs.sha256").unlink()
    code, out, _ = verify(capsys, rd)
    assert code == 3
    assert out[0].startswith("inventory: outputs.sha256 absent")
    assert not any(line.startswith("UNLISTED") for line in out)
    assert out[-1].endswith("NO INVENTORY (exit 3)")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _as_unrecorded_plan(rd: Path):
    """Turn rd into what a dict-plan run wrote before plans built from a dict
    were recorded: manifest plan_file and plan_sha256 null, no plan_used.yaml,
    and outputs.sha256 rewritten consistently (plan copy line dropped,
    manifest line re-hashed)."""
    mpath = rd / "run_manifest.json"
    m = json.loads(mpath.read_text(encoding="utf-8"))
    m["plan_file"] = m["plan_sha256"] = None
    mpath.write_text(json.dumps(m, indent=2), encoding="utf-8")
    (rd / "plan_used.yaml").unlink()
    lines = []
    for line in (rd / "outputs.sha256").read_text(encoding="utf-8").splitlines():
        path = line.split("  ", 1)[1]
        if path == "plan_used.yaml":
            continue
        lines.append(f"{_sha(rd / path)}  {path}" if path == "run_manifest.json" else line)
    (rd / "outputs.sha256").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def test_plan_none_recorded_is_incomplete(rd, capsys):
    _as_unrecorded_plan(rd)
    code, out, _ = verify(capsys, rd)
    assert code == 3
    assert not any(line.split(" ", 1)[0] in ("MODIFIED", "MISSING", "UNLISTED") for line in out), out
    assert "plan: none recorded (run predates plan recording)" in out
    assert "; plan none recorded; " in out[-1] and out[-1].endswith("NO PLAN RECORD (exit 3)")
    (rd / "outputs.sha256").unlink()                     # both incomplete: the summary names both
    code, out, _ = verify(capsys, rd)
    assert code == 3 and out[-1].endswith("NO INVENTORY, NO PLAN RECORD (exit 3)")


@pytest.fixture(scope="module")
def exploratory_run(tmp_path_factory):
    """An EXPLORATORY run (no plan), figures off: a run folder never modified here."""
    from test_warning_codes import SMALL_N_SIM, long_df
    tmp = tmp_path_factory.mktemp("verify_exploratory")
    long_df().to_excel(tmp / "d.xlsx", index=False)
    spec = resolve_run(None, exploratory_config={"groups.control": "Vehicle", **{
        f"analysis.n_sim.{k}": v for k, v in SMALL_N_SIM.items()}})
    return run(spec, [DataSpec(tmp / "d.xlsx")], tmp / "runs", figures=False)


def test_exploratory_run_with_inventory_passes(exploratory_run, capsys):
    code, out, _ = verify(capsys, exploratory_run)
    assert code == 0
    assert "plan: not applicable (exploratory run)" in out
    assert "; plan not applicable; " in out[-1] and out[-1].endswith("PASSED (exit 0)")


def test_data_ok(rd, demo_run, capsys):
    code, out, _ = verify(capsys, rd, "--data", demo_run["data"].parent)
    assert code == 0 and any(line.startswith(f"OK {DATA_NAME} (data file: ") for line in out)
    code, out, _ = verify(capsys, rd, "--data", demo_run["data"])            # a file instead of a folder
    assert code == 0 and any(line.startswith(f"OK {DATA_NAME} (data file: ") for line in out)


def test_data_modified(rd, demo_run, tmp_path, capsys):
    changed = tmp_path / "changed" / DATA_NAME
    changed.parent.mkdir()
    changed.write_bytes(demo_run["data"].read_bytes() + b"\0")
    code, out, _ = verify(capsys, rd, "--data", changed.parent)
    assert code == 1 and any(line.startswith(f"MODIFIED {DATA_NAME} (data file: ") for line in out)


def test_data_not_found(rd, tmp_path, capsys):
    code, out, _ = verify(capsys, rd, "--data", tmp_path / "nowhere")
    assert code == 1 and f"NOT FOUND {DATA_NAME} (data file)" in out


def test_no_manifest(tmp_path, capsys):
    (tmp_path / "report.html").write_text("<html></html>", encoding="utf-8")
    code, out, err = verify(capsys, tmp_path)
    assert code == 2 and out == [] and err.startswith("ERROR: ")
    code, _, _ = verify(capsys, tmp_path / "does-not-exist")
    assert code == 2


def _state(folder: Path) -> dict:
    return {p.relative_to(folder).as_posix(): p.stat().st_mtime_ns for p in sorted(folder.rglob("*"))}


def test_verify_leaves_folder_unchanged(rd, demo_run, capsys):
    """Same file list and mtimes in the run folder, its parent and the data
    folder before and after verify, with and without an inventory."""
    data_dir = demo_run["data"].parent
    state = lambda: (_state(rd), _state(rd.parent), _state(data_dir))
    before = state()
    assert verify(capsys, rd)[0] == 0
    assert verify(capsys, rd, "--data", data_dir)[0] == 0
    assert state() == before
    (rd / "outputs.sha256").unlink()                     # the no-inventory path writes nothing either
    before = state()
    assert verify(capsys, rd, "--data", data_dir)[0] == 3
    assert state() == before


# ---------------------------------------------------------------------------
# --rerun: the reproducibility check. The originals are the session demo_long
# runs (primary, then the maxt_adjustment sensitivity); a test that alters a
# run works on a copy in tmp_path.
# ---------------------------------------------------------------------------
@pytest.fixture
def rerun_tmp(tmp_path_factory, monkeypatch):
    """tempfile's folder for this test, empty and outside tmp_path (the parent
    of the run copies): the re-run's temporary folder goes there, so the test
    can check that it is removed."""
    import tempfile
    t = tmp_path_factory.mktemp("tempdir")
    monkeypatch.setattr(tempfile, "tempdir", str(t))
    return t


def _demo(demo_long, name):
    r = next(r for r in demo_long["runs"] if r["spec"].sensitivity_name == name)
    return r["run_dir"], demo_long["data"]


def _workbooks(run_dir: Path) -> list:
    return sorted(p.relative_to(run_dir).as_posix() for p in run_dir.rglob("*.xlsx"))


def _rewrite_inventory_line(rd: Path, rel: str):
    """outputs.sha256 with rel's line re-hashed, so the inventory still passes."""
    lines = [f"{_sha(rd / rel)}  {rel}" if line.split("  ", 1)[1] == rel else line
             for line in (rd / "outputs.sha256").read_text(encoding="utf-8").splitlines()]
    (rd / "outputs.sha256").write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


SHEET_FORMAT_NOTE = "RERUN NOTE sheet/format not recorded; defaults used"


@pytest.fixture(scope="session")
def primary_rerun(demo_long, tmp_path_factory):
    """One `vsctrl verify RUN_DIR --data DATA --rerun` of the shared demo-long
    primary run, for the whole session (the OK test and the unchanged-folder
    test read it). Records the file list and mtimes of the run folder, its
    parent and the data folder just before and just after that single
    invocation, and what is left in tempfile's folder (a fresh one, set for
    this invocation only)."""
    import contextlib
    import io
    import tempfile
    run_dir, data = _demo(demo_long, None)
    tempdir = tmp_path_factory.mktemp("rerun_tempdir")
    state = lambda: (_state(run_dir), _state(run_dir.parent), _state(data.parent))
    stdout, stderr = io.StringIO(), io.StringIO()
    before = state()
    with pytest.MonkeyPatch.context() as mp, contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        mp.setattr(tempfile, "tempdir", str(tempdir))
        code = main(["verify", str(run_dir), "--data", str(data), "--rerun"])
    after = state()
    return {"run_dir": run_dir, "code": code, "out": stdout.getvalue().splitlines(), "err": stderr.getvalue(),
            "before": before, "after": after, "tempdir_left": sorted(tempdir.iterdir())}


def test_rerun_ok_primary(primary_rerun):
    run_dir, code, out = primary_rerun["run_dir"], primary_rerun["code"], primary_rerun["out"]
    assert code == 0, out
    assert [line for line in out if line.startswith("RERUN")] == \
        [SHEET_FORMAT_NOTE] + [f"RERUN OK {wb}" for wb in _workbooks(run_dir)]
    versions = next(line for line in out if line.startswith("versions (original -> current): "))
    assert "vsctrl_version " in versions and "vsctrl_git_commit " in versions and "numpy " in versions
    assert out[-1].endswith("; rerun OK. PASSED (exit 0)")


def test_rerun_ok_maxt_adjustment_with_a_provenance_note(demo_long, tmp_path, rerun_tmp, capsys):
    """The SENSITIVITY run re-runs OK. A 'run' row that is not an identity
    field (added to a copy of the original, outputs.sha256 rewritten; the
    re-run does not have it, so it is "removed") is a RERUN NOTE under
    RERUN OK, counted in the summary, and leaves the exit code at 0."""
    from openpyxl import load_workbook
    run_dir, data = _demo(demo_long, "maxt_adjustment")
    rd = Path(shutil.copytree(run_dir, tmp_path / run_dir.name))
    wb = load_workbook(rd / "results_results.xlsx")
    wb["run"].append(["extra_field", "described differently"])
    wb.save(rd / "results_results.xlsx")
    _rewrite_inventory_line(rd, "results_results.xlsx")
    code, out, _ = verify(capsys, rd, "--data", data, "--rerun")
    assert code == 0, out
    assert [line for line in out if line.startswith("RERUN")] == \
        [SHEET_FORMAT_NOTE, "RERUN OK results_results.xlsx",
         "RERUN NOTE results_results.xlsx run: removed extra_field"]      # in the original, not in the re-run
    assert out[-1].endswith("; rerun OK (1 provenance notes). PASSED (exit 0)")


def test_rerun_detects_a_changed_cell(demo_long, tmp_path, rerun_tmp, capsys):
    """One numeric cell changed and one extra non-identity 'run' row, with
    outputs.sha256 rewritten to match: only the re-run can see them. The
    DIFFERS block names the sheet, column and row of the cell, and the
    workbook's RERUN NOTE line follows it; the note does not change exit 1."""
    from openpyxl import load_workbook
    run_dir, data = _demo(demo_long, None)
    rd = Path(shutil.copytree(run_dir, tmp_path / run_dir.name))
    wb_path = rd / "results_results.xlsx"
    wb = load_workbook(wb_path)
    ws = wb["comparisons"]
    col = [c.value for c in ws[1]].index("difference") + 1
    ws.cell(row=3, column=col).value += 0.5                  # data row 1
    wb["run"].append(["extra_field", "described differently"])
    wb.save(wb_path)
    _rewrite_inventory_line(rd, "results_results.xlsx")
    code, out, _ = verify(capsys, rd, "--data", data, "--rerun")
    assert code == 1
    assert "OK results_results.xlsx" in out and not any(line.startswith(("MODIFIED", "UNLISTED")) for line in out)
    i = out.index("RERUN DIFFERS results_results.xlsx")
    assert out[i + 1].startswith("  sheet 'comparisons' column 'difference' row 1: value: expected ")
    assert not out[i + 2].startswith("  "), out[i:]                 # the only difference
    assert out[i + 2] == "RERUN NOTE results_results.xlsx run: removed extra_field"   # in the original only
    assert out[-1].endswith("; rerun DIFFERS. FAILED (exit 1)")


def test_rerun_label_mismatch(demo_long, rerun_tmp, monkeypatch, capsys):
    """Unit level (no analysis): the rebuilt RunSpec of the maxt_adjustment
    SENSITIVITY run is given the label PRIMARY, and families.run is replaced
    by a stub that writes only a manifest with the spec's label. The labels
    differ and the run fails."""
    from vsctrl import families, plan
    run_dir, data = _demo(demo_long, "maxt_adjustment")
    real_resolve = plan.resolve_run

    def resolve_as_primary(*args, **kwargs):
        spec = real_resolve(*args, **kwargs)
        assert spec.label == "SENSITIVITY: maxt_adjustment"           # what the manifest rebuilds to
        spec.label = "PRIMARY"
        return spec

    def run_stub(spec, data_specs, outdir, **kwargs):
        rd = Path(outdir) / "stub_run"
        rd.mkdir()
        (rd / "run_manifest.json").write_text(json.dumps({"run_label": spec.label}), encoding="utf-8")
        return rd

    monkeypatch.setattr(plan, "resolve_run", resolve_as_primary)
    monkeypatch.setattr(families, "run", run_stub)
    code, out, _ = verify(capsys, run_dir, "--data", data, "--rerun")
    assert code == 1
    assert "RERUN LABEL SENSITIVITY: maxt_adjustment != PRIMARY" in out
    assert out[-1].endswith("; rerun LABEL MISMATCH. FAILED (exit 1)")


def test_rerun_skipped_when_plan_changed(rd, demo_run, rerun_tmp, capsys):
    p = rd / "plan_used.yaml"
    p.write_bytes(p.read_bytes() + b"# edited\n")
    code, out, _ = verify(capsys, rd, "--data", demo_run["data"], "--rerun")
    assert code == 1
    assert "rerun: skipped (plan or data mismatch)" in out and not any(line.startswith("RERUN") for line in out)
    assert out[-1].endswith("; rerun skipped. FAILED (exit 1)")


def test_rerun_needs_data(rd, capsys):
    code, out, err = verify(capsys, rd, "--rerun")
    assert code == 2 and out == [] and "--rerun needs --data" in err


def test_rerun_not_supported_for_exploratory(exploratory_run, capsys):
    code, out, _ = verify(capsys, exploratory_run, "--data", exploratory_run.parent.parent / "d.xlsx", "--rerun")
    assert code == 3
    assert "rerun: not supported for EXPLORATORY (NO PLAN)" in out
    assert out[-1].endswith("; rerun not supported. RERUN NOT SUPPORTED (exit 3)")


def test_rerun_leaves_folder_unchanged(primary_rerun):
    """Same file list and mtimes in the run folder, its parent and the data
    folder after --rerun, and the temporary folder is gone."""
    assert primary_rerun["code"] == 0
    assert primary_rerun["after"] == primary_rerun["before"]
    assert primary_rerun["tempdir_left"] == []
