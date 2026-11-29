"""Integrity check of a run folder: were its files changed after the run?

    vsctrl verify RUN_DIR [--data PATH ...]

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
             (OK / MODIFIED / NOT FOUND + name).

This proves integrity since the run, not reproducibility: Excel files embed
their write time, so a re-run gives different hashes. Nothing is ever
written, anywhere. A run that predates outputs.sha256 is not given one after
the fact: hashes made later prove nothing about the earlier state.

Exit codes: 0 nothing failed and nothing incomplete; 1 anything MODIFIED,
MISSING, UNLISTED, NOT FOUND or a plan mismatch; 3 nothing failed but at
least one item is incomplete (outputs.sha256 absent, or no plan recorded);
2 RUN_DIR unreadable or without a manifest. The summary line names every
incomplete item.

Uses only the standard library and io.sha256 (the helper that hashes the
data files)."""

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


def _check_data(manifest: dict, data_paths, out, counts):
    if not data_paths:
        out("data: not checked")
        return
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


def verify(run_dir, data_paths=None, out=print, err=print) -> int:
    """Check run_dir and print one line per item through out; returns the exit
    code. Reads only."""
    run_dir = Path(run_dir)
    try:
        manifest = json.loads((run_dir / MANIFEST).read_bytes().decode("utf-8"))
        if not isinstance(manifest, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as e:
        err(f"ERROR: {run_dir} is not a readable run folder ({MANIFEST}: {e}).")
        return EXIT_UNREADABLE
    counts = {k: 0 for k in ("OK", "MODIFIED", "MISSING", "UNLISTED", "MALFORMED", "IGNORED", "PLAN OK",
                             "PLAN MODIFIED", "PLAN ABSENT", "DATA OK", "DATA MODIFIED", "NOT FOUND")}
    try:
        has_inventory = _check_inventory(run_dir, out, counts)
        plan_recorded = _check_plan(run_dir, manifest, out, counts)
        _check_data(manifest, data_paths, out, counts)
    except OSError as e:
        err(f"ERROR: cannot read {run_dir}: {e}")
        return EXIT_UNREADABLE
    failed = sum(counts[k] for k in counts if k not in ("OK", "IGNORED", "PLAN OK", "DATA OK"))
    incomplete = [item for item, ok in (("NO INVENTORY", has_inventory), ("NO PLAN RECORD", plan_recorded))
                  if not ok]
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
    out(f"Summary: {inv}; {plan}; {data}. {verdict} (exit {code})")
    return code
