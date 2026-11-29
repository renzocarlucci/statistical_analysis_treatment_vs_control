"""Integrity check of a run folder: were its files changed after the run?
With --rerun, also the reproducibility check: do its results follow from its
plan, its data and the current code?

    vsctrl verify RUN_DIR [--data PATH ...] [--rerun]

Checks, in this order, one output line per item:
  inventory  every line of outputs.sha256 (OK / MODIFIED / MISSING + path),
             then UNLISTED + path for every file in RUN_DIR not listed there,
             except operating-system files (named exactly Thumbs.db,
             desktop.ini or .DS_Store, or whose name starts with "~$"):
             IGNORED + path, not a failure;
  plan       plan_used.yaml against the manifest's plan_sha256 (the SHA-256 of
             the plan file's raw bytes, which plan_used.yaml reproduces);
             "none recorded" when plan_sha256 is null in a run that is not
             EXPLORATORY (it predates plan recording), "not applicable" for an
             EXPLORATORY run (manifest run_label);
  data       with --data, every data file in the manifest, found by file name
             (OK / MODIFIED / NOT FOUND + name);
  rerun      with --rerun (needs --data): one line with the original
             vsctrl_version, vsctrl_git_commit and library versions next to
             the current ones (a difference is not a failure by itself). Then,
             only if the plan check and every data file are OK, the run's own
             plan is re-run on those data files (RunSpec rebuilt by
             plan.resolve_run from plan_used.yaml and the manifest's
             overrides, override_reason and sensitivity_name) into a temporary
             folder outside RUN_DIR, removed afterwards. The re-run's run
             label must equal the manifest's (RERUN LABEL <original> !=
             <rerun> otherwise), and every sheet of every workbook is compared
             by compare.compare_workbooks in mode "rerun": RERUN OK + workbook,
             or RERUN DIFFERS + workbook and at most MAX_LISTED differences
             (plus the count of the rest); in both cases followed by one
             RERUN NOTE line per provenance note of that workbook (a
             description change, e.g. a field a later version records; notes
             never change the exit code). The data files are read with the default
             sheet and format: no manifest records --sheet or --format yet,
             which gives "RERUN NOTE sheet/format not recorded; defaults
             used" once. A run whose
             label cannot be rebuilt from the manifest (EXPLORATORY: its
             command-line options are not recorded) gives "rerun: not
             supported for <label>", an incomplete item; it is never guessed.

The integrity checks prove that nothing changed since the run, not
reproducibility: Excel files embed their write time, so a re-run gives
different hashes; --rerun compares their content instead. Nothing is ever
written into RUN_DIR or the --data paths. A run that predates outputs.sha256
is not given one after the fact: hashes made later prove nothing about the
earlier state.

Exit codes: 0 nothing failed and nothing incomplete; 1 anything MODIFIED,
MISSING, UNLISTED, NOT FOUND, a plan mismatch, or a re-run that differs,
has another label or raises an error; 3 nothing failed but at least one item
is incomplete (outputs.sha256 absent, no plan recorded, or re-run not
supported); 2 RUN_DIR unreadable or without a manifest, or --rerun without
--data. The summary line names every incomplete item.

Without --rerun, uses only the standard library and io.sha256 (the helper
that hashes the data files); --rerun imports families, plan and compare
lazily."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath, PureWindowsPath

from .io import sha256

MANIFEST = "run_manifest.json"
INVENTORY = "outputs.sha256"           # families.OUTPUTS_SHA256
PLAN_COPY = "plan_used.yaml"
_LINE = re.compile(r"([0-9a-f]{64})  (.+)")
OS_FILE_NAMES = ("Thumbs.db", "desktop.ini", ".DS_Store")   # exact names
OS_FILE_PREFIX = "~$"                                        # Office lock files

EXIT_OK, EXIT_FAILED, EXIT_UNREADABLE, EXIT_INCOMPLETE = 0, 1, 2, 3
RERUN_KINDS = ("primary", "primary_post", "sensitivity")   # manifest run_kind values --rerun can rebuild
RERUN_KEYS = ("run_label", "run_kind", "overrides", "override_reason", "sensitivity_name", "data_files")
VERSION_KEYS = ("vsctrl_version", "vsctrl_git_commit", "python", "numpy", "scipy", "pandas", "matplotlib")
MAX_LISTED = 20                                            # differences listed per workbook
# data_files keys that would record how a file was read (--sheet, --format); no manifest records them yet
DATA_READ_KEYS = {"sheet", "format"}


def _file_name(recorded: str) -> str:
    """File name of a manifest data path, recorded on POSIX or Windows."""
    return (PureWindowsPath if "\\" in recorded else PurePosixPath)(recorded).name


def _listed_path(run_dir: Path, rel: str) -> Path | None:
    """rel inside run_dir, or None when it is absolute or leaves the folder."""
    pure = PurePosixPath(rel)
    if pure.is_absolute() or ".." in pure.parts:
        return None
    return run_dir / pure


def _is_os_file(rel: str) -> bool:
    name = PurePosixPath(rel).name
    return name in OS_FILE_NAMES or name.startswith(OS_FILE_PREFIX)


def _check_inventory(run_dir: Path, out, counts) -> bool:
    """Inventory lines; returns whether outputs.sha256 was present."""
    inv = run_dir / INVENTORY
    if not inv.is_file():
        out(f"inventory: {INVENTORY} absent (run predates the integrity inventory); not checked")
        return False
    listed = set()
    for n, line in enumerate(inv.read_bytes().decode("utf-8", errors="replace").split("\n"), start=1):
        if line == "":
            continue
        m = _LINE.fullmatch(line)
        target = _listed_path(run_dir, m.group(2)) if m else None
        if target is None:
            counts["MALFORMED"] += 1
            out(f"MALFORMED {INVENTORY} line {n}")
            continue
        rel = m.group(2)
        listed.add(rel)
        if not target.is_file():
            status = "MISSING"
        else:
            status = "OK" if sha256(target) == m.group(1) else "MODIFIED"
        counts[status] += 1
        out(f"{status} {rel}")
    on_disk = sorted(p.relative_to(run_dir).as_posix() for p in run_dir.rglob("*") if p.is_file())
    for rel in on_disk:
        if rel != INVENTORY and rel not in listed:
            if _is_os_file(rel):
                counts["IGNORED"] += 1
                out(f"IGNORED {rel} (operating-system file)")
                continue
            counts["UNLISTED"] += 1
            out(f"UNLISTED {rel}")
    return True


def _check_plan(run_dir: Path, manifest: dict, out, counts) -> bool:
    """Plan line; returns whether the plan check is complete."""
    expected = manifest.get("plan_sha256")
    copy = run_dir / PLAN_COPY
    if expected is None and not copy.exists():
        if str(manifest.get("run_label") or "").startswith("EXPLORATORY"):
            out("plan: not applicable (exploratory run)")
            return True
        out("plan: none recorded (run predates plan recording)")
        return False
    if not copy.is_file():
        status = "ABSENT"
    else:
        status = "OK" if expected is not None and sha256(copy) == expected else "MODIFIED"
    counts["PLAN " + status] += 1
    out(f"{status} {PLAN_COPY} (manifest plan_sha256)")
    return True


def _check_data(manifest: dict, data_paths, out, counts) -> list:
    """Data lines; returns (manifest entry, path found) of every file that is OK."""
    if not data_paths:
        out("data: not checked")
        return []
    ok = []
    for entry in manifest.get("data_files") or []:
        name = _file_name(str(entry.get("path", "")))
        found = None
        for p in map(Path, data_paths):
            if p.is_file() and p.name == name:
                found = p
            elif p.is_dir() and (p / name).is_file():
                found = p / name
            if found is not None:
                break
        if found is None:
            counts["NOT FOUND"] += 1
            out(f"NOT FOUND {name} (data file)")
            continue
        status = "OK" if sha256(found) == entry.get("sha256") else "MODIFIED"
        counts["DATA " + status] += 1
        out(f"{status} {name} (data file: {found})")
        if status == "OK":
            ok.append((entry, found))
    return ok


def _versions_line(manifest: dict, out) -> None:
    """The versions the run recorded next to the running ones."""
    import platform

    import matplotlib
    import numpy
    import pandas
    import scipy

    from . import __version__, families
    current = {"vsctrl_version": __version__, "vsctrl_git_commit": families._git_commit(),
               "python": platform.python_version(), "numpy": numpy.__version__, "scipy": scipy.__version__,
               "pandas": pandas.__version__, "matplotlib": matplotlib.__version__}
    out("versions (original -> current): "
        + ", ".join(f"{k} {manifest.get(k)} -> {current[k]}" for k in VERSION_KEYS))


def _rerun(run_dir: Path, manifest: dict, data_ok: list, out, counts) -> str:
    """Re-run the run's plan on the verified data in a temporary folder and
    compare; returns the summary status."""
    import tempfile

    from . import families
    from .compare import compare_workbooks, workbook_paths
    from .io import DataError
    from .plan import PlanError, load_plan, resolve_run

    try:
        spec = resolve_run(load_plan(run_dir / PLAN_COPY), manifest["overrides"] or {},
                           manifest["override_reason"] or "", sensitivity=manifest["sensitivity_name"])
        specs = [families.DataSpec(path, entry.get("family")) for entry, path in data_ok]
        if not all(DATA_READ_KEYS <= set(entry) for entry, _ in data_ok):
            out("RERUN NOTE sheet/format not recorded; defaults used")
        with tempfile.TemporaryDirectory(prefix="vsctrl-rerun-") as tmp:
            if Path(tmp).resolve().is_relative_to(run_dir.resolve()):
                raise OSError(f"the temporary folder {tmp} is inside {run_dir}")
            rd = families.run(spec, specs, Path(tmp))
            label = json.loads((rd / MANIFEST).read_bytes().decode("utf-8"))["run_label"]
            if label != manifest["run_label"]:
                counts["RERUN LABEL"] += 1
                out(f"RERUN LABEL {manifest['run_label']} != {label}")
                return "rerun LABEL MISMATCH"
            differences, notes = compare_workbooks(run_dir, rd, mode="rerun")
            workbooks = list(dict.fromkeys(workbook_paths(run_dir) + workbook_paths(rd)))
    except (PlanError, DataError, ValueError, KeyError) as e:
        counts["RERUN ERROR"] += 1
        out(f"RERUN ERROR {type(e).__name__}: {e}")
        return "rerun ERROR"
    for wb in workbooks:
        mine = [d for d in differences if d.workbook == wb]
        if not mine:
            out(f"RERUN OK {wb}")
        else:
            counts["RERUN DIFFERS"] += 1
            out(f"RERUN DIFFERS {wb}")
            for d in mine[:MAX_LISTED]:
                out(f"  {d.describe(workbook=False)}")
            if len(mine) > MAX_LISTED:
                out(f"  ... and {len(mine) - MAX_LISTED} more difference(s)")
        for n in notes:                                 # never change the exit code
            if n.workbook == wb:
                counts["RERUN NOTE"] += 1
                out(f"RERUN NOTE {n.describe()}")
    if counts["RERUN DIFFERS"]:
        return "rerun DIFFERS"
    return f"rerun OK ({counts['RERUN NOTE']} provenance notes)" if counts["RERUN NOTE"] else "rerun OK"


def verify(run_dir, data_paths=None, out=print, err=print, rerun: bool = False) -> int:
    """Check run_dir and print one line per item through out; returns the exit
    code. Reads only (rerun writes only into a temporary folder it removes)."""
    run_dir = Path(run_dir)
    if rerun and not data_paths:
        err("ERROR: --rerun needs --data.")
        return EXIT_UNREADABLE
    try:
        manifest = json.loads((run_dir / MANIFEST).read_bytes().decode("utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        err(f"ERROR: {run_dir} is not a readable run folder ({MANIFEST}: {e}).")
        return EXIT_UNREADABLE
    counts = {k: 0 for k in ("OK", "MODIFIED", "MISSING", "UNLISTED", "MALFORMED", "IGNORED", "PLAN OK",
                             "PLAN MODIFIED", "PLAN ABSENT", "DATA OK", "DATA MODIFIED", "NOT FOUND",
                             "RERUN DIFFERS", "RERUN LABEL", "RERUN ERROR", "RERUN NOTE")}
    rerun_status, rerun_supported = None, True
    try:
        has_inventory = _check_inventory(run_dir, out, counts)
        plan_recorded = _check_plan(run_dir, manifest, out, counts)
        data_ok = _check_data(manifest, data_paths, out, counts)
        if rerun:
            _versions_line(manifest, out)
            if manifest.get("run_kind") not in RERUN_KINDS or any(k not in manifest for k in RERUN_KEYS):
                rerun_supported, rerun_status = False, "rerun not supported"
                out(f"rerun: not supported for {manifest.get('run_label')}")
            elif not plan_recorded:
                rerun_status = "rerun skipped"
                out("rerun: skipped (no plan recorded)")
            elif not counts["PLAN OK"] or not data_ok or len(data_ok) != len(manifest["data_files"]):
                rerun_status = "rerun skipped"
                out("rerun: skipped (plan or data mismatch)")
            else:
                rerun_status = _rerun(run_dir, manifest, data_ok, out, counts)
    except OSError as e:
        err(f"ERROR: cannot read {run_dir}: {e}")
        return EXIT_UNREADABLE
    failed = sum(counts[k] for k in counts if k not in ("OK", "IGNORED", "PLAN OK", "DATA OK", "RERUN NOTE"))
    incomplete = [item for item, ok in (("NO INVENTORY", has_inventory), ("NO PLAN RECORD", plan_recorded),
                                        ("RERUN NOT SUPPORTED", rerun_supported)) if not ok]
    code = EXIT_FAILED if failed else (EXIT_INCOMPLETE if incomplete else EXIT_OK)
    inv = (f"inventory {counts['OK']} OK, {counts['MODIFIED']} MODIFIED, {counts['MISSING']} MISSING, "
           f"{counts['UNLISTED']} UNLISTED" + (f", {counts['MALFORMED']} MALFORMED" if counts["MALFORMED"] else "")
           + (f", {counts['IGNORED']} IGNORED" if counts["IGNORED"] else "")
           if has_inventory else "inventory absent")
    plan = ("plan OK" if counts["PLAN OK"] else "plan MODIFIED" if counts["PLAN MODIFIED"]
            else "plan ABSENT" if counts["PLAN ABSENT"] else "plan none recorded" if not plan_recorded
            else "plan not applicable")
    data = (f"data {counts['DATA OK']} OK, {counts['DATA MODIFIED']} MODIFIED, {counts['NOT FOUND']} NOT FOUND"
            if data_paths else "data not checked")
    verdict = {EXIT_OK: "PASSED", EXIT_FAILED: "FAILED", EXIT_INCOMPLETE: ", ".join(incomplete)}[code]
    out(f"Summary: {inv}; {plan}; {data}{'; ' + rerun_status if rerun_status else ''}. {verdict} (exit {code})")
    return code
