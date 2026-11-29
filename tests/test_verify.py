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
