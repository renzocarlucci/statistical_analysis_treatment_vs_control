"""Command-line interface.

    vsctrl plan      --out plan.yaml                       guided assistant -> plan (+ template)
    vsctrl template  plan.yaml --out data.xlsx             Excel data template from a plan
    vsctrl validate  plan.yaml --data data.xlsx            check data against the plan
    vsctrl analyze   plan.yaml --data data.xlsx            the plan's analysis (PRIMARY)
    vsctrl analyze   plan.yaml --data d.xlsx --sensitivity NAME
    vsctrl analyze   plan.yaml --data d.xlsx --override analysis.direction=greater --reason "..."
    vsctrl analyze   --no-plan --data d.xlsx [--direction ... --delta ...]   (EXPLORATORY)
    vsctrl verify    RUN_DIR [--data PATH ...]             were the run's files changed since?
    vsctrl verify    RUN_DIR --data PATH --rerun           ... and does a re-run give the same results?

Several families: repeat --data FAMILY=path (one file per family), or use a
'family' column in a single long file.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .families import DataSpec, ValidationFailed, load_inputs, run
from .io import DataError
from .plan import PlanError, cli_conflicts, dump_plan, load_plan, parse_value, resolve_run

# CLI option -> plan key (used for conflict detection and exploratory runs)
CLI_TO_PLAN = {
    "method": "analysis.method", "adjustment": "analysis.adjustment", "direction": "analysis.direction",
    "alpha": "analysis.alpha", "delta": "analysis.delta", "power": "analysis.power", "seed": "analysis.seed",
    "robust_z": "thresholds.robust_z", "control": "groups.control",
}


def _data_specs(items, fmt, sheet):
    out = []
    for it in items or []:
        fam, path = (it.split("=", 1) if "=" in it and not Path(it).exists() else (None, it))
        out.append(DataSpec(Path(path), fam, fmt, sheet))
    if not out:
        raise DataError("Give at least one --data file.")
    return out


def _overrides(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise PlanError(f"Override '{it}' must be key=value (e.g. analysis.direction=greater).")
        k, v = it.split("=", 1)
        out[k.strip()] = parse_value(v)
    return out


def cmd_plan(a):
    from .assistant import Assistant
    out = Path(a.out)
    if out.exists():
        sys.exit(f"ERROR: {out} exists. Plans are never overwritten; choose another name.")
    plan = Assistant().run()
    out.write_text(dump_plan(plan), encoding="utf-8")
    print(f"\nPlan written: {out}\nCommit or e-mail it NOW (external timestamp).")
    ans = input("> Write the Excel data template now? (Y/N) [Y]: ").strip().casefold()
    if ans in ("", "y", "yes"):
        from .template import write_template
        t = out.with_name(out.stem + "_data_template.xlsx")
        if t.exists():
            print(f"{t} exists; not overwritten.")
        else:
            write_template(load_plan(out), t)
            print(f"Template written: {t}")


def cmd_template(a):
    from .template import write_template
    out = Path(a.out)
    if out.exists():
        sys.exit(f"ERROR: {out} exists; not overwritten.")
    write_template(load_plan(a.plan), out, a.rows)
    print(f"Template written: {out}")


def cmd_validate(a):
    from .validate import validate_data
    plan = load_plan(a.plan)
    long, fmt = load_inputs(_data_specs(a.data, a.format, a.sheet), plan.data["data_cleaning"]["label_map"],
                            plan.data["families"]["variable"])
    errors, warnings = validate_data(long, plan, fmt)
    for w in plan.warnings + warnings:
        print(f"WARNING: {w.message}")
    for e in errors:
        print(f"ERROR: {e}")
    print(f"\n{len(errors)} error(s), {len(plan.warnings) + len(warnings)} warning(s). "
          + ("Data are ready for analysis." if not errors else "Fix the errors before analysis."))
    return 1 if errors else 0


def cmd_analyze(a):
    specs = _data_specs(a.data, a.format, a.sheet)
    cli_vals = {CLI_TO_PLAN[k]: getattr(a, k) for k in CLI_TO_PLAN if getattr(a, k) is not None}
    if a.bounds is not None:
        cli_vals["response.bounds.lower"], cli_vals["response.bounds.upper"] = a.bounds
    outdir = Path(a.outdir) if a.outdir else specs[0].path.parent / "runs"
    if a.no_plan:
        if a.plan:
            sys.exit("ERROR: --no-plan given together with a plan file.")
        spec = resolve_run(None, exploratory_config=cli_vals)
        rd = run(spec, specs, outdir, write_r=a.export_r, title="Exploratory run (no plan)")
        print(f"\n{spec.label}\nOutputs: {rd}")
        return 0
    if not a.plan:
        sys.exit("ERROR: give a plan file, or --no-plan for an EXPLORATORY run.")
    plan = load_plan(a.plan)
    ov = _overrides(a.override)
    conflicts = [c for c in cli_conflicts(plan, cli_vals) if c[0] not in ov]
    if conflicts:
        lines = "\n".join(f"  {k}: plan = {pv!r}, command line = {cv!r}" for k, pv, cv in conflicts)
        sys.exit("ERROR: command-line options differ from the plan:\n" + lines +
                 "\nThe plan decides the primary analysis. To run a deviation, use\n"
                 "  --override KEY=VALUE --reason \"why\"\nIt will be labelled SENSITIVITY.")
    names = ([s["name"] for s in plan.data["sensitivity_analyses"] if isinstance(s, dict)]
             if a.all_sensitivities else ([a.sensitivity] if a.sensitivity else [None]))
    if a.all_sensitivities:
        names = [None] + names
    for nm in names:
        spec = resolve_run(plan, ov if nm is None else {}, a.reason or "", sensitivity=nm)
        rd = run(spec, specs, outdir, write_r=a.export_r)
        print(f"\n{spec.label}\nOutputs: {rd}")
    return 0


def cmd_verify(a):
    from .verify import verify
    return verify(a.run_dir, a.data, err=lambda m: print(m, file=sys.stderr), rerun=a.rerun)


def build_parser():
    ap = argparse.ArgumentParser(prog="vsctrl", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"vsctrl {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("plan", help="guided assistant: write an analysis plan")
    p.add_argument("--out", default="plan.yaml")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("template", help="Excel data template from a plan")
    p.add_argument("plan")
    p.add_argument("--out", default="data_template.xlsx")
    p.add_argument("--rows", type=int, default=300, help="rows with drop-down validation")
    p.set_defaults(func=cmd_template)

    def data_args(p):
        p.add_argument("--data", action="append", metavar="[FAMILY=]PATH",
                       help="data file; repeat for one file per family (FAMILY=path)")
        p.add_argument("--format", choices=["auto", "wide", "long"], default="auto")
        p.add_argument("--sheet", default=None, help="sheet name or index (default: 'data' or the first)")

    p = sub.add_parser("validate", help="check data against the plan")
    p.add_argument("plan")
    data_args(p)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("analyze", help="run the analysis")
    p.add_argument("plan", nargs="?")
    data_args(p)
    p.add_argument("--outdir", default=None, help="parent folder for run folders (default: <data folder>/runs)")
    p.add_argument("--override", action="append", metavar="KEY=VALUE",
                   help="deviate from the plan (labels the run SENSITIVITY; needs --reason)")
    p.add_argument("--reason", default=None)
    p.add_argument("--sensitivity", default=None, help="run a pre-declared sensitivity analysis by name")
    p.add_argument("--all-sensitivities", action="store_true",
                   help="run the primary and every pre-declared sensitivity analysis with overrides")
    p.add_argument("--export-r", action="store_true",
                   help="also write a ready-to-run R mixed-model script (optional; needs blocks)")
    p.add_argument("--no-plan", action="store_true", help="EXPLORATORY run configured from the options below")
    g = p.add_argument_group("analysis options (must agree with the plan, or use --override)")
    g.add_argument("--method", choices=["welch", "dunnett", "brunner_munzel"])
    g.add_argument("--adjustment", choices=["holm", "maxt"])
    g.add_argument("--direction", choices=["two-sided", "greater", "less"])
    g.add_argument("--alpha", type=float)
    g.add_argument("--delta", type=float)
    g.add_argument("--bounds", type=float, nargs=2, metavar=("MIN", "MAX"))
    g.add_argument("--robust-z", type=float)
    g.add_argument("--power", type=float)
    g.add_argument("--seed", type=int)
    g.add_argument("--control")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("verify", help="check a run folder for later modification (reads only)",
                       description="Check a run folder against its outputs.sha256, plan_used.yaml against the "
                                   "manifest's plan SHA-256 and, with --data, the data files against the manifest; "
                                   "with --rerun, re-run the run's plan on the verified data in a temporary folder "
                                   "and compare every sheet of every workbook. "
                                   "Exit 0 all passed; 1 a file was modified, missing, unlisted or not found, or the "
                                   "re-run differs; 2 not a readable run folder, or --rerun without --data; "
                                   "3 nothing failed but verification is incomplete "
                                   "(outputs.sha256 absent, no plan record, or re-run not supported).")
    p.add_argument("run_dir", metavar="RUN_DIR")
    p.add_argument("--data", action="append", metavar="PATH",
                   help="data file, or folder searched by file name; repeat for several")
    p.add_argument("--rerun", action="store_true",
                   help="re-run the run's plan on the verified data (in a temporary folder) and compare "
                        "every workbook; needs --data")
    p.set_defaults(func=cmd_verify)
    return ap


def main(argv=None):
    a = build_parser().parse_args(argv)
    try:
        rc = a.func(a)
    except (PlanError, DataError, ValidationFailed) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    return rc or 0


if __name__ == "__main__":
    sys.exit(main())
