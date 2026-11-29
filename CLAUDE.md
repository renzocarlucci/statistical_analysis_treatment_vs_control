# CLAUDE.md

Guidance for Claude Code in this repository.

## Your role
Design decisions are made in a separate claude.ai design session. They arrive here as handoff prompts: goal, files, acceptance criteria, tests to run, invariants, commit granularity.
- Implement exactly what the handoff asks.
- If the handoff is ambiguous, or meeting it would break an invariant below, stop and report. Never improvise a statistical change.
- End every handoff with a report: `git log --oneline` of the new commits, `git diff --stat` against the starting commit, and the full summary lines of every test command the handoff names (passed/skipped/failed counts).
- A skipped test is not a passed test. Report every skip.

## What this is
`vsctrl` is a Python package and CLI for a continuous response in a one-factor design: k−1 treatments against one control, optionally with blocks (day/batch/plate). It is driven by a pre-specified analysis plan (YAML). Read before changing behaviour:
- `docs/user_guide.md`: commands, plan reference, outputs, Python API.
- `docs/guia_pipeline_estadistico.md`: statistical rationale; limitations in §6.
- `docs/design_v3_proposal.md`: the v3 design.
- `CHANGELOG.md`: what v3 corrected relative to v2; the pinned error rates.

## Environment
WSL, conda env `gaided_stat`, Python 3.11.

    conda activate gaided_stat
    python -m pip install -e . --no-deps --no-build-isolation

Never install or upgrade packages in this env without a handoff that says so (the editable install uses --no-deps on purpose).

## Tests
    pytest                                    # fast suite; must pass after every commit
    VSCTRL_REGRESSION_DATA=/mnt/d/Investigacion/MedChem/Epilepsia/Calcium_Channels/ChEMBL/procesado/Candidates_cav31_32/analisis_estadistico/v3/data \
    VSCTRL_GOLDEN_RUN=/mnt/d/Investigacion/MedChem/Epilepsia/Calcium_Channels/ChEMBL/procesado/Candidates_cav31_32/analisis_estadistico/v3/runs/20261128-141951_PRIMARY-PLAN-WRITTEN-AFTER-DATA-WERE-SEEN_ca86720b \
    pytest -m regression                      # expect 3 passed, 0 skipped
    pytest --runslow                          # Monte Carlo pins, several minutes
    pytest tests/test_blocks.py::test_confounding_detected   # a single test

- `-m regression` selects only `test_regression_cav3[cav31|cav32]` and `test_golden_study_run`. The synthetic v2 comparison (`test_regression_synthetic`) is not marked and runs in plain `pytest`.
- `VSCTRL_GOLDEN_RUN` is the frozen PRIMARY run folder of the Cav3 study (20261128-141951, above). `test_golden_study_run` checks that its plan and data files match the SHA-256s in its manifest, that the run label resolves the same, then re-runs the analysis and compares every sheet of every workbook with the frozen ones with `compare.compare_workbooks(..., mode="strict")` (column names, value kinds, values at rel 1e-10; the only exception is the Shapiro W and classical p columns, rel 1e-7). It skips when `VSCTRL_GOLDEN_RUN` or `VSCTRL_REGRESSION_DATA` is unset. Never write into that folder.
- The study-data cases skip when `VSCTRL_REGRESSION_DATA` is unset. Use the v3/data folder above: its files are the ones the runs analysed (the SHA-256s match the run manifests). The cav3*.xlsx files one level up are different files.
- `--runslow` is required whenever a change touches inference.py, precision.py, blocks.py, diagnostics.py, rng.py or pipeline.py.
- `--runslow` is a custom option defined in `tests/conftest.py`.
- `tests/golden/*.json` are a reference: the synthetic demo (`demo_long`, `demo_wide`, `test_golden.py`) and the synthetic scenarios S1–S3 (`scenario_s*`, plans in `tests/golden/plans/`, `test_golden_scenarios.py`). Regenerating them (`tests/golden/regenerate.py`) is a behaviour change: it is never part of a refactor and needs an explicit handoff that says which snapshots change and why. The same holds for the scenario generators, the scenario plans and the frozen stream lists.

Synthetic end-to-end demo:

    python examples/make_demo_data.py ~/vsctrl_demo
    vsctrl validate examples/plan_demo.yaml --data ~/vsctrl_demo/demo_data_long.xlsx
    vsctrl analyze  examples/plan_demo.yaml --data ~/vsctrl_demo/demo_data_long.xlsx --all-sensitivities

Run outputs go to `runs/` (gitignored).

## Architecture
Data flow: CLI → plan → run orchestration → per-family analysis → reports.

Module dependencies (internal imports only):
- Leaf modules: rng, io, warn, plots, template.
- warn is imported by inference, diagnostics, blocks, plan, validate, pipeline, families, report and compare (lazy).
- diagnostics → io; blocks → inference; precision → inference.
- plan → io (+ lazy diagnostics); validate → io (+ lazy plan._as_date); report → (lazy plan.get).
- pipeline → blocks, diagnostics, inference, io, precision, rng.
- families → pipeline, diagnostics, blocks, io, plan, plots, report, rng, validate.
- compare → warn (lazy). Imported by verify (lazy) and tests/test_golden.py.
- verify → io (io.sha256 only; otherwise standard library, no pandas use of its own); with --rerun only, lazily families, plan, io.DataError and compare. Nothing but cli imports verify.
- assistant → io, plan; cli → families, io, plan, assistant, template, validate, verify (lazy).

Modules:
- `cli.py`: subcommands plan, template, validate, analyze, verify. `CLI_TO_PLAN` maps CLI options to plan keys. An option that contradicts the plan is an error (`plan.cli_conflicts`).
- `plan.py`: the single source of truth for analysis choices.
  - `DEFAULT_PLAN` is the schema: unknown keys are rejected; `REQUIRED` marks mandatory keys.
  - `resolve_run()` returns a `RunSpec` with the effective config dict and the run label: PRIMARY / PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN) / SENSITIVITY[ (POST HOC)] / EXPLORATORY.
  - `NOT_OVERRIDABLE` sections cannot be overridden.
  - Pre-declared sensitivities are either built-in names (`BUILTIN_SENSITIVITY`, computed inside every run) or dicts with `override` (run as separate SENSITIVITY runs).
- `families.py: run()`: the orchestrator. It contains no analysis or I/O logic and calls five phases in this order; each returns explicit values, and no phase receives or mutates a shared warnings list.
  - `prepare_inputs(data_specs, eff, plan) -> (Prepared, warnings)`: loads inputs, checks label consistency, validates the data against the plan (raises `ValidationFailed`). `Prepared` is a frozen dataclass: per-family long frames in family order, format, label map, label table, data file records with SHA-256s, control, group order.
  - `alpha_scope(eff, family_names) -> (dict[family, α], warnings)`: α per family and the `ALPHA_*` warnings. `family_eff(eff, α)` sets `analysis.alpha`.
  - `analyze_families(prepared, eff, alphas, streams) -> list[FamilyResult]`: `pipeline.analyze_family` once per family, in family order. The `Streams` object is created in `run()`.
  - `reconcile_warnings(run_warnings, family_results)`: applies `warn.SUPERSEDED_BY` (see Warnings below).
  - `write_run(...)`: creates a new run folder `runs/<timestamp>_<label>_<planhash>/` and writes the manifest, plan copy, per family the Excel file, figures and optional R script, the summary workbook (several families), interpretation.txt, report.html and, last, outputs.sha256, in that order. It runs only after every family was analysed, so a failing analysis leaves no folder behind.
    - It returns a frozen `WriteResult(run_dir, written)`: `written` is the path, relative to the run folder (POSIX separators), of every file it wrote, in write order. `run()` returns `write_result.run_dir`. Every file a run writes must appear in `written`, exactly once: a new output records its path where it is written, and a writer that writes files whose names write_run does not know returns their paths (as `plots.all_figures` does). `tests/test_families_phases.py` compares `written` with the files found on disk and with the write order above.
    - `outputs.sha256` (`OUTPUTS_SHA256`) is written last and is the last element of `written`. It lists every other element of `written` (the manifest included, itself excluded), in order, one `<64 lowercase hex>  <path>` line each, LF endings: the format `sha256sum` writes and `sha256sum -c` reads. Hashes use `io.sha256`, the data-file helper. The manifest is written first and does not hash the outputs. The inventory is for integrity only (Excel files embed write timestamps, so a re-run gives other hashes). A new output is covered automatically when it is recorded in `written`.
    - The manifest dict is built by `build_manifest(spec, prepared, alphas, control, created, git_commit, versions)`, which is pure: no I/O, no clock, no git. Volatile values (the `created` timestamp, the `_git_commit()` result, the versions dict) are computed in write_run and passed in, so the test stub of `_git_commit` applies. Key order is part of the manifest file.
    - α guard: the manifest records one `alpha_per_family`. `common_alpha(alphas)` raises `ValueError`, naming each family and its α, when the families' α values differ; `build_manifest` calls it, and write_run calls it before creating the run folder.
  - Run-level warnings are concatenated in emission order: `spec.warnings`, then `prepare_inputs`, then `alpha_scope`; then reconciled. This order is part of the golden snapshots.
  - `alpha_scope`, `reconcile_warnings` and `build_manifest` are pure functions and are tested directly (`tests/test_families_phases.py`). Tests that need the α scope or the de-duplication call them; they never copy the Bonferroni division or the superseding rule.
- `pipeline.py: analyze_family()`: one family's analysis. Returns a `FamilyResult`: primary table, `tables` (= the Excel sheets), warnings, plot data.
  - It is an orchestrator only. It calls the steps in this order: `diagnose`, `primary_analysis`, `sens_flagged`, `sens_excluded`, `block_analysis`, `colocation_step`, `precision_step`, `closing_warnings`. It then concatenates their warnings and extras in that order and assembles `tables` (sheet keys and order fixed).
  - Each step takes explicit inputs and returns `(result, warnings, extras)`. The result is a frozen dataclass (`Diagnosis`, `PrimaryResult`, …; `closing_warnings` returns None). Steps never receive or mutate a shared list. Where a step calls an API that appends to a list (`D.check_range`, `D.gaps`, `D.colocation`, `B.block_design`), it passes a list local to the step and returns it.
  - Warning order and extras order are emission order, and both are part of the golden snapshots. That is why `DIAG_ROBUST_Z_FLAGGED` is emitted at the end of `sens_flagged` and not in `diagnose`.
  - A new analysis (e.g. within-block max-t, mixed model) is added as a new step returning `(result, warnings, extras)` and called from `analyze_family`. Its stream name is fixed at the call site: pass `rngs.get("<name>")`, or a factory such as `lambda: rngs.get("<name>")` when the stream is requested only if the step runs. A step never builds stream names itself. Adding a step changes outputs only through what it emits, its tables and its new stream; `tests/test_pipeline_steps.py` tests the steps directly.
- `verify.py`: `vsctrl verify RUN_DIR [--data PATH ...]`, the integrity check of a run folder: outputs.sha256 (OK / MODIFIED / MISSING, then UNLISTED; unlisted Thumbs.db, desktop.ini, .DS_Store and `~$*` files are IGNORED, not failures), plan_used.yaml against the manifest's `plan_sha256` (SHA-256 of the plan file's raw bytes, which plan_used.yaml reproduces; a dict plan's is the SHA-256 of its YAML text, `plan.plan_from_dict`), and with `--data` the manifest's data files, found by file name. A null `plan_sha256` is "not applicable" for an EXPLORATORY run and "none recorded" (incomplete) otherwise. Exit 0 passed, 1 failed, 2 no readable manifest (or --rerun without --data), 3 nothing failed but something incomplete (no outputs.sha256, no plan recorded, or re-run not supported). It never writes into RUN_DIR or the --data paths, and never gives an old run an inventory after the fact (invariant 7). `tests/test_verify.py`.
  - `--rerun` (needs --data): only if the plan copy and every data file are OK, rebuilds the RunSpec with `plan.resolve_run` from plan_used.yaml and the manifest's overrides, override_reason and sensitivity_name (EXPLORATORY: "rerun: not supported", incomplete; never guessed), runs `families.run` into a `tempfile.TemporaryDirectory` outside RUN_DIR, checks the re-run's run_label against the manifest's, and compares with `compare_workbooks(..., mode="rerun")`: RERUN OK / RERUN NOTE / RERUN DIFFERS per workbook. It always prints the original and current versions (not a failure). No manifest records --sheet/--format: "RERUN NOTE sheet/format not recorded; defaults used". Notes never change the exit code.
- `compare.py`: `compare_workbooks(expected_dir, actual_dir, mode) -> (differences, notes)`, mode "strict" or "rerun", no default. The comparison rules (RTOL/ATOL, the single declared exception `SHAPIRO_EXCEPTION`, masked 'run' fields, the warnings layout before categories, `PROVENANCE_SHEETS`, `IDENTITY_FIELDS`) live only here; tests and verify never copy them.
  - "strict": every sheet compared fully; notes always empty. Tests use it (`test_golden_study_run`).
  - "rerun" (`verify --rerun` only): result sheets as strict; in run / plan_vs_run / README the identity items (`IDENTITY_FIELDS` in 'run', plan_vs_run rows of the expected run's override keys) are strict, any other added/removed/changed row is a `Note` that does not fail. `tests/test_compare.py`.
- `report.py`, `plots.py`, `template.py`, `assistant.py`: outputs, the Excel data template, and the interactive plan questionnaire.

External interfaces:
- The Excel sheet names and column names are read by scripts outside this repo, e.g. the Cav3 presentation reads `comparisons.p_adj`, `concordance.p_adj_brunner_munzel`, `sens_flagged.p_adj_sensitivity`, `variances_global`. Renaming a sheet or column is a breaking change and needs a handoff that says so.
- Warnings are `warn.RunWarning(code, message, family, treatments)`, in lists that are passed into `diagnostics.check_range`, `diagnostics.gaps`, `diagnostics.colocation` and `blocks.block_design` and appended to in `pipeline.analyze_family` (run level: `plan.validate_plan`, `validate.validate_data`, `families.prepare_inputs`, `families.alpha_scope`). Select warnings by `code`, never by text.
  - A new warning needs a code in `warn.CODES` (prefixed by origin) and, unless a golden snapshot records it, a trigger test in `tests/test_warning_codes.py` listed in `TRIGGERED`. The meta-test there checks that snapshots and trigger tests cover CODES exactly.
  - Every code has exactly one category, `CODES[code] = (category, description)`, with category one of `warn.CATEGORIES`: conclusion, assumption or context. `RunWarning.category` reads it. The category of a new code is decided in the design session, and `tests/test_warn.py` pins the mapping and the counts. Changing a category is a behaviour change.
  - Outputs group warnings by category, in `CATEGORIES` order, keeping the original order within a category: interpretation.txt sections, the report.html "Warnings (read first)" list, and the Excel warnings sheet (columns warning, code, category). `vsctrl validate` prints them ungrouped.
  - `warn.SUPERSEDED_BY` maps a run-level code to the family-level code that reports the same condition after the analysis. `families.reconcile_warnings` drops the run-level warning only if the superseding code was emitted for the same family and treatments (`PLAN_NO_DELTA`: `INFER_NO_DELTA` in any family), so a condition is never lost. Validation keeps emitting it. A new pair needs a handoff.
  - Each family's warnings sheet gets only the run-level warnings whose `family` is None or that family. The family interpretation embedded in report.html omits its WARNINGS section, because the warnings list above it already shows them.
  - Messages (text and order) appear in interpretation.txt, report.html and the Excel warnings sheet, and are part of the golden snapshots, together with each family's codes. Changing a message or a code is a behaviour change.

## Invariants
A change that breaks one of these is not a refactor: stop and report.

1. **Numbers unchanged.** `pytest -m regression` reproduces frozen v2 (two-sided) on cav31/cav32:
   - rel 1e-10 for descriptives, variances, Welch Δ/SE/df/t, permutation p, Welch ANOVA and precision;
   - Dunnett adjusted p within atol 1e-3;
   - MDE rel 1e-8.
   Max-t and calibrated normality are not compared with v2. They are protected only by invariant 3 and the slow pins.
2. **Pinned slow tests (`--runslow`).**
   - Holm FWER under SDs 1:10: 0.0544 two-sided, 0.0514 greater, 0.0512 less.
   - Holm FWER with equal SDs: 0.0354 / 0.0333.
   - max-t FWER: 0.0467 / 0.0433.
   - max-t coverage: 0.9317 greater, 0.9350 two-sided.
   Never edit a pin, a tolerance or a Monte Carlo R to make a test pass. A change that moves a pin is a statistical change: it is decided in the design session and recorded in CHANGELOG.md.
3. **Random streams.** Every component draws from `Streams.get(name)` or `.child(prefix)` (rng.py). The stream key is crc32(prefix + name), so names are part of the results.
   - Never rename, re-prefix or merge a stream, and never change the order or number of draws within one.
   - Current names in `analyze_family`: child `family=<name>`, then `normality`, `method:<method>`, `sens:flagged`, `sens:excluded`, `colocation`, `precision`.
   - Known exceptions, which stay as they are unless a handoff says otherwise: `diagnostics.gaps` gets the raw seed (no stream); plots use fixed `default_rng(0)` / `default_rng(1)` for jitter; precision uses n_sim = min(n_sim.maxt, 10000).
4. **Sidedness is consistent everywhere.** With direction greater/less, all of these are one-sided: individual and simultaneous bounds, the Holm-vs-bound check, the max compatible effect, negligibility (family-wise TOST) and the precision table. The table in the `inference.py` docstring is the spec.
5. **Diagnostics never select the primary method.**
6. **The plan always wins.**
   - A CLI option that contradicts the plan is an error.
   - Deviations go only through `--override key=value --reason "..."` and are labelled SENSITIVITY.
   - `NOT_OVERRIDABLE` stays not overridable. Unknown plan keys are errors.
7. **Run folders are never overwritten.** `new_run_dir` always creates a fresh folder. The manifest records the plan SHA-256, data SHA-256s, versions, seed and git commit; do not drop or weaken any of these. A run meant to be kept must come from a clean, committed tree: "+dirty" in the manifest means the run cannot be reproduced.
8. **`legacy/` is frozen.** `welch_vs_control_v2.py` is the reference for `tests/test_regression_v2.py`. Never edit legacy files.
9. **No study data or run outputs in the repo** (see .gitignore). Never write into the study folders or the `VSCTRL_REGRESSION_DATA` folder; read them only.
10. **All user-facing text in English**: outputs, sheet and column names, labels, figures, warnings. v2 Spanish column names stay accepted on input (`io.py` aliases).

## Commits
- Small and focused: one logical change per commit.
- Imperative subject line of at most 72 characters. The body says what changed, why, and which test commands ran.
- A refactor commit changes no behaviour. It may add tests; it may not loosen existing tests or pins.
- End every commit message with the attribution lines your session provides.
- Do not push unless asked. Never commit run outputs, study data or CLAUDE.local.md.
