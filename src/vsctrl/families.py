"""Run orchestration: read data, validate against the plan, analyse each
family, write a new (never overwritten) run folder with all outputs."""

from __future__ import annotations

import datetime as dt
import platform
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from . import __version__
from . import diagnostics as D
from . import plots, report
from .blocks import export_r
from .io import DataError, normalize_label, read_data, sha256
from .pipeline import analyze_family
from .plan import RunSpec
from .rng import Streams
from .validate import validate_data
from .warn import RunWarning, drop_superseded


@dataclass
class DataSpec:
    path: Path
    family: str | None = None
    fmt: str = "auto"
    sheet: str | None = None


class ValidationFailed(DataError):
    pass


def _slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:60]


def new_run_dir(outdir: Path, label: str, plan_hash: str | None) -> Path:
    """Create a fresh run folder; never reuse an existing one."""
    outdir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"{ts}_{_slug(label)}_{(plan_hash or 'noplan')[:8]}"
    for i in range(1000):
        p = outdir / (base if i == 0 else f"{base}_{i + 1}")
        try:
            p.mkdir()
            return p
        except FileExistsError:
            continue
    raise RuntimeError("Could not create a new run folder.")


def _git_commit():
    try:
        here = Path(__file__).resolve().parent
        out = subprocess.run(["git", "-C", str(here), "rev-parse", "--short", "HEAD"], capture_output=True,
                             text=True, timeout=5)
        dirty = subprocess.run(["git", "-C", str(here), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=5)
        return (out.stdout.strip() + ("+dirty" if dirty.stdout.strip() else "")) if out.returncode == 0 else None
    except Exception:
        return None


def raw_labels(specs: list[DataSpec]) -> dict:
    """Group labels per source BEFORE data cleaning (for the consistency check)."""
    out = {}
    for s in specs:
        d = read_data(s.path, fmt=s.fmt, sheet=s.sheet, family=s.family)
        for fam, sub in d.groupby(d["family"].fillna(s.family or "")):
            out[f"{s.path.name}{f' [{fam}]' if fam else ''}"] = list(dict.fromkeys(sub["group"]))
    return out


def load_inputs(specs: list[DataSpec], label_map: dict, plan_family_var: str | None):
    parts, fmts = [], set()
    for s in specs:
        d = read_data(s.path, fmt=s.fmt, sheet=s.sheet, family=s.family, label_map=label_map)
        fmts.add(d.attrs["format"])
        if s.family is not None:
            d["family"] = normalize_label(s.family)
        parts.append(d)
    if len(fmts) > 1:
        raise DataError("Mixing wide and long input files in one run is not supported.")
    long = pd.concat(parts, ignore_index=True)
    fmt = fmts.pop()
    if len(specs) > 1 and long["family"].isna().any():
        raise DataError("Several input files: give each a family (FAMILY=path).")
    return long, fmt


@dataclass(frozen=True)
class Prepared:
    """The inputs of one run, as every phase after prepare_inputs reads them."""
    frames: tuple           # ((family name, or None for a single unnamed family), long frame), in family order
    fmt: str                # "long" or "wide"
    label_map: dict         # data_cleaning.label_map as given (recorded in the manifest)
    labels: pd.DataFrame    # label consistency table, with resolved_by_label_map
    data_files: tuple       # manifest records {"path", "family", "sha256"}, one per data spec, in order
    control: str | None
    order: list | None

    @property
    def family_names(self) -> list:
        return [f for f, _ in self.frames]


def prepare_inputs(data_specs: list[DataSpec], eff: dict, plan) -> tuple[Prepared, list]:
    """Load the data, check label consistency across sources and the plan, and
    validate the data against the plan. Returns the inputs and the run-level
    warnings these checks emit, in emission order. Raises ValidationFailed
    when the data do not match the plan."""
    label_map = eff["data_cleaning"]["label_map"] or {}
    long, fmt = load_inputs(data_specs, label_map, eff["families"]["variable"])
    warnings = []

    # label consistency across sources and families, on the labels as found in the files
    srcs = raw_labels(data_specs)
    if plan is not None:
        srcs["plan"] = plan.groups
    labels = D.label_consistency(srcs, eff["thresholds"]["label_similarity"])
    lm = {normalize_label(k): normalize_label(v) for k, v in label_map.items()}
    resolved = []
    for _, r in labels.iterrows():
        a_, b_ = r["label_a"], r["label_b"]
        if lm.get(a_) == b_ or lm.get(b_) == a_:
            resolved.append(True)
            warnings.append(RunWarning("LABEL_MISMATCH_RESOLVED",
                                       f"Label mismatch '{a_}' ({r['in_a']}) vs '{b_}' ({r['in_b']}) resolved by "
                                       f"data_cleaning.label_map ({'→'.join((a_, b_) if lm.get(a_) == b_ else (b_, a_))}); "
                                       "recorded in the manifest."))
        else:
            resolved.append(False)
            warnings.append(RunWarning("LABEL_MISMATCH",
                                       f"LABEL MISMATCH: '{a_}' ({r['in_a']}) vs '{b_}' ({r['in_b']}), {r['kind']}, "
                                       f"similarity {r['similarity']:.2f}. Fix the data (or add a documented "
                                       "data_cleaning.label_map entry) before any joint analysis."))
    labels["resolved_by_label_map"] = resolved
    if plan is not None:
        errors, warns = validate_data(long, plan, fmt)
        warnings += warns
        if errors:
            raise ValidationFailed("Data do not match the plan:\n  - " + "\n  - ".join(errors))

    if long["family"].isna().all():
        frames = ((None, long),)
    else:
        frames = tuple((f, long[long["family"] == f]) for f in dict.fromkeys(long["family"]))
    control = plan.control if plan else eff["groups"]["control"] if isinstance(eff["groups"]["control"], str) else None
    order = plan.groups if plan else None
    data_files = tuple({"path": str(s.path), "family": s.family, "sha256": sha256(s.path)} for s in data_specs)
    return Prepared(frames, fmt, label_map, labels, data_files, control, order), warnings


def alpha_scope(eff: dict, family_names: list) -> tuple[dict, list]:
    """The α each family is tested at, keyed by family name, and the ALPHA_*
    run-level warnings. With several families and families.alpha_scope =
    across_families every family gets α/k (Bonferroni); otherwise each gets
    the plan's α. Every family gets the same α. Pure: no I/O, eff unchanged."""
    alpha = eff["analysis"]["alpha"]
    k = len(family_names)
    each = alpha
    warnings = []
    if k > 1 and eff["families"]["alpha_scope"] == "across_families":
        each = alpha / k
        warnings.append(RunWarning("ALPHA_ACROSS_FAMILIES",
                                   f"α controlled across {k} families: each family is tested at "
                                   f"α/{k} = {each:.4g} (Bonferroni)."))
    elif k > 1:
        warnings.append(RunWarning("ALPHA_PER_FAMILY",
                                   f"α = {alpha} per family: the error rate across the {k} families is "
                                   "not controlled."))
    if k > 1:
        warnings.append(RunWarning("ALPHA_BETWEEN_FAMILIES_NOT_TESTED", report.BETWEEN_FAMILY_WARNING))
    return {f: each for f in family_names}, warnings


def family_eff(eff: dict, alpha: float) -> dict:
    """The effective config a family is analysed with: eff with
    analysis.alpha = alpha. When alpha already equals eff's α, returns eff
    itself (the same object, not a copy); only when α differs does it
    return a new dict, shallow-copying eff and its analysis section. eff is
    never modified."""
    if alpha == eff["analysis"]["alpha"]:
        return eff
    return {**eff, "analysis": {**eff["analysis"], "alpha": alpha}}


def common_alpha(alphas: dict) -> float:
    """The α shared by every family (alphas as from alpha_scope). The manifest
    records one alpha_per_family, so unequal α values are an error: raises
    ValueError naming each family and its α. Pure."""
    values = list(alphas.values())
    if any(a != values[0] for a in values[1:]):
        listed = ", ".join(f"{f!r}: {a!r}" for f, a in alphas.items())
        raise ValueError(f"Families are tested at different α ({listed}); the run manifest records a single "
                         "alpha_per_family.")
    return values[0]


def build_manifest(spec: RunSpec, prepared: Prepared, alphas: dict, control, created: str,
                   git_commit: str | None, versions: dict) -> dict:
    """The run manifest as a dict, in its key order. Pure: no I/O, no clock, no
    git. The volatile values come in as arguments: created (ISO timestamp),
    git_commit (as from _git_commit) and versions, with keys vsctrl, python,
    numpy, scipy, pandas, matplotlib. control is the control group the
    families were analysed against. Raises ValueError (common_alpha) when the
    families' α values differ."""
    plan = spec.plan
    eff = family_eff(spec.effective, common_alpha(alphas))
    return {
        "run_label": spec.label, "run_kind": spec.kind, "created": created,
        "plan_file": str(plan.path) if plan and plan.path else None,
        "plan_sha256": plan.sha256 if plan else None,
        "plan_date_written": str(plan.data["study"]["date_written"]) if plan else None,
        "plan_data_seen": plan.data["study"]["data_seen"] if plan else None,
        "plan_data_seen_details": plan.data["study"]["data_seen_details"] if plan else None,
        "overrides": spec.overrides, "override_reason": spec.reason or None,
        **({"auto_filled": spec.auto_filled} if spec.auto_filled else {}),
        "sensitivity_name": spec.sensitivity_name,
        "data_files": list(prepared.data_files),
        "data_format": prepared.fmt, "data_cleaning_label_map": prepared.label_map,
        "families": [f for f in prepared.family_names if f is not None], "control": control,
        "method": eff["analysis"]["method"], "adjustment": eff["analysis"]["adjustment"],
        "direction": eff["analysis"]["direction"], "alpha_per_family": eff["analysis"]["alpha"],
        "delta": eff["analysis"]["delta"], "seed": eff["analysis"]["seed"],
        "random_streams": "independent per component (SeedSequence(seed, crc32(name)))",
        "vsctrl_version": versions["vsctrl"], "vsctrl_git_commit": git_commit,
        "python": versions["python"], "numpy": versions["numpy"], "scipy": versions["scipy"],
        "pandas": versions["pandas"], "matplotlib": versions["matplotlib"],
    }


def analyze_families(prepared: Prepared, eff: dict, alphas: dict, streams: Streams) -> list:
    """pipeline.analyze_family once per family, in family order, each at its
    α from alpha_scope. All families share the run's Streams; analyze_family
    takes the child stream family=<name> itself."""
    return [analyze_family(sub, family_eff(eff, alphas[f]), streams, name=f, control=prepared.control,
                           order=prepared.order, fmt=prepared.fmt)
            for f, sub in prepared.frames]


def reconcile_warnings(run_warnings: list, family_results: list) -> list:
    """run_warnings without those whose condition a family-level warning
    reports again (warn.SUPERSEDED_BY, rule in warn.drop_superseded). Order
    is kept. Pure."""
    return drop_superseded(run_warnings, [(fr.name, w) for fr in family_results for w in fr.warnings])


@dataclass(frozen=True)
class WriteResult:
    """What write_run wrote: the run folder, and the path relative to it
    (POSIX separators) of every file written, in write order."""
    run_dir: Path
    written: tuple


# The integrity inventory write_run writes last (read by vsctrl verify).
OUTPUTS_SHA256 = "outputs.sha256"


def write_run(spec: RunSpec, prepared: Prepared, alphas: dict, results: list, run_warnings: list, outdir,
              write_r: bool = False, title: str | None = None, figures: bool = True) -> WriteResult:
    """Create a new run folder and write every output into it, in this order:
    manifest, plan copy, per family the Excel workbook, figures and R script,
    the summary workbook (several families), interpretation.txt, report.html,
    and last outputs.sha256: the SHA-256 of every file written before it, in
    write order, in the format of `sha256sum` (checked by `sha256sum -c` and
    by vsctrl verify). Called only after every family was analysed, so a
    failing analysis leaves no folder behind. Returns the run folder and every
    file written, in write order (WriteResult)."""
    written = []

    def wrote(path):
        written.append(Path(path).relative_to(rd).as_posix())

    plan = spec.plan
    eff = family_eff(spec.effective, common_alpha(alphas))     # raises before any folder exists if α differs
    labels = prepared.labels
    global_warnings = run_warnings

    rd = new_run_dir(Path(outdir), spec.label, plan.sha256 if plan else None)
    created = dt.datetime.now().isoformat(timespec="seconds")
    import numpy, scipy, matplotlib
    versions = {"vsctrl": __version__, "python": platform.python_version(), "numpy": numpy.__version__,
                "scipy": scipy.__version__, "pandas": pd.__version__, "matplotlib": matplotlib.__version__}
    manifest = build_manifest(spec, prepared, alphas, results[0].control, created, _git_commit(), versions)
    report.write_manifest(rd / "run_manifest.json", manifest)
    wrote(rd / "run_manifest.json")
    if plan is not None and plan.raw_bytes:
        (rd / "plan_used.yaml").write_bytes(plan.raw_bytes)     # the bytes plan_sha256 hashes, unchanged
        wrote(rd / "plan_used.yaml")
    diff = report.plan_diff_table(spec)
    mrows = [(k, report._fmt(v) if not isinstance(v, (list, dict)) else str(v)) for k, v in manifest.items()]
    figs = {}
    for fr in results:
        sub = rd if fr.name is None else (rd / _slug(fr.name))
        sub.mkdir(exist_ok=True)
        stem = _slug(fr.name) if fr.name else "results"
        allw = [w for w in global_warnings if w.family is None or w.family == fr.name] + fr.warnings
        report.write_excel(sub / f"{stem}_results.xlsx", fr, mrows, diff, allw)
        wrote(sub / f"{stem}_results.xlsx")
        figs[fr.name] = plots.all_figures(fr, eff, sub, stem) if figures else {}
        for p in figs[fr.name].values():                    # all_figures returns its paths in write order
            wrote(p)
        if write_r and fr.fam.blocks is not None:
            for p in export_r(fr.fam, sub, eff["analysis"]["alpha"], eff["analysis"]["direction"],
                              eff["analysis"]["adjustment"], spec.label, manifest["plan_sha256"], __version__):
                wrote(p)                                    # export_r returns its paths in write order
    summary = None
    if len(results) > 1:
        rows = []
        for fr in results:
            for _, r in fr.primary.iterrows():
                rows.append({"family": fr.name, "treatment": r["treatment"],
                             "difference": r.get("difference", np.nan), "p_hat": r.get("p_hat", np.nan),
                             "ci_sim_lower": r.get("ci_sim_lower", np.nan), "ci_sim_upper": r.get("ci_sim_upper", np.nan),
                             "p_adj": r["p_adj"], "classification": r["classification"],
                             "max_compatible_effect": r.get("max_compatible_effect", np.nan)})
        summary = pd.DataFrame(rows)
        piv = summary.pivot(index="treatment", columns="family", values="classification")
        piv = piv.reindex([t for t in results[0].primary["treatment"]])
        with pd.ExcelWriter(rd / "summary_families.xlsx") as w:
            pd.DataFrame({"note": [report.BETWEEN_FAMILY_WARNING, f"Run label: {spec.label}"]}).to_excel(
                w, sheet_name="README", index=False)
            summary.to_excel(w, sheet_name="summary", index=False, inf_rep="inf")
            piv.to_excel(w, sheet_name="classification_by_family")
            labels.to_excel(w, sheet_name="label_consistency", index=False)
        wrote(rd / "summary_families.xlsx")
    head =[f"vsctrl {__version__} | {spec.label}",
            f"Created {created} | plan SHA-256 {manifest['plan_sha256'] or '—'} | written "
            f"{manifest['plan_date_written'] or '—'} | data seen before plan: {manifest['plan_data_seen']}"]
    if spec.reason:
        head.append(f"Reason for deviation: {spec.reason}")
    report.write_interpretation(rd / "interpretation.txt", head, results, spec.label, diff, global_warnings)
    wrote(rd / "interpretation.txt")
    t = title or (plan.data["study"]["title"] if plan else "Exploratory run")
    report.write_html(rd / "report.html", t, spec, manifest, diff, results, figs, summary, global_warnings)
    wrote(rd / "report.html")
    # integrity inventory, written last: "<sha256>  <path>" per line, LF, every file above (not itself)
    inventory = "".join(f"{sha256(rd / p)}  {p}\n" for p in written)
    (rd / OUTPUTS_SHA256).write_bytes(inventory.encode("utf-8"))
    wrote(rd / OUTPUTS_SHA256)
    return WriteResult(rd, tuple(written))


def run(spec: RunSpec, data_specs: list[DataSpec], outdir, write_r: bool = False,
        title: str | None = None, figures: bool = True) -> Path:
    """Analyse every family and write a new run folder. figures=False draws no
    PNGs and leaves the figure blocks out of report.html; every other output is
    the same. It is for tests only and is not exposed in the CLI."""
    prepared, input_warnings = prepare_inputs(data_specs, spec.effective, spec.plan)
    alphas, alpha_warnings = alpha_scope(spec.effective, prepared.family_names)
    streams = Streams(spec.effective["analysis"]["seed"])
    results = analyze_families(prepared, spec.effective, alphas, streams)
    # run-level warnings in emission order: the effective plan's, the input checks', the α scope's
    run_warnings = reconcile_warnings(list(spec.warnings) + input_warnings + alpha_warnings, results)
    write_result = write_run(spec, prepared, alphas, results, run_warnings, outdir,
                             write_r=write_r, title=title, figures=figures)
    return write_result.run_dir
