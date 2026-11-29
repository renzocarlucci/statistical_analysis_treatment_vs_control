# Changelog

## Unreleased

## 3.1.1 – 2026-11-29

- **New:** `environment.yml` (top-level packages pinned to the environment the Cav3 runs were made and verified in) and `conda-linux-64.lock.txt` (exact linux-64 package list from `conda list --explicit --md5`).
- **Docs:** `docs/reproduce.md`: rebuild the environment, install from a release archive, verify and re-run a run folder; the November 2026 Cav3 runs as the worked example.
- **Docs:** `docs/release.md`: how a release archive is made, hashed and checked against the tag.
- **Erratum (3.1.0 entry):** the plan-level warnings entry says a SENSITIVITY run "overrides δ, the adjustment or the method". None of the four codes depends on the adjustment: they depend on δ and the method, and `PLAN_DELTA_BELOW_DRIFT` also on `analysis.assay_noise.between_session_sd_of_mean`. Behaviour is unchanged; the 3.1.0 entry is left as released.
- **New:** MIT licence (`LICENSE`); `pyproject.toml` declares `license = "MIT"` (SPDX) and `license-files`, which needs setuptools ≥ 77 to build (the user guide's conda command now asks for it).

### Compatibility

- No numerical result, result sheet, column, warning or manifest key changed. This release adds documentation, environment files and the licence.

## 3.1.0 – 2026-11-29

- **New:** every warning has a structured code (`warn.RunWarning(code, message, family, treatments)`, codes listed in `warn.CODES`) and exactly one category: `conclusion` (affects a conclusion), `assumption` (assumptions and data quality) or `context` (design and context). `interpretation.txt`, the report.html "Warnings (read first)" list and the Excel `warnings` sheet group warnings by category in that order, keeping the original order within a category. The `warnings` sheet has the columns `warning`, `code`, `category`. `vsctrl validate` still prints warnings ungrouped. Warning messages are unchanged.
- **Changed:** a validation warning that the analysis later reports itself is shown once: `VALIDATE_BLOCKS_NO_CONTROL`, `VALIDATE_CONFOUNDED`, `VALIDATE_FEW_SHARED_BLOCKS` and `PLAN_NO_DELTA` are dropped from a run's outputs only when the corresponding family-level warning (`BLOCK_NO_CONTROL`, `BLOCK_CONFOUNDED`, `BLOCK_FEW_SHARED`, `INFER_NO_DELTA`) fired for the same family and treatments (`PLAN_NO_DELTA`: `INFER_NO_DELTA` in any family), so no condition is lost. `vsctrl validate` still shows them. Each family's `warnings` sheet gets only the run-level warnings for that family or for no family, and the family interpretation embedded in report.html refers to the warnings list instead of repeating it.
- **Fix:** plan-level warnings (`PLAN_NO_DELTA`, `PLAN_DELTA_BELOW_DRIFT`, `PLAN_DUNNETT_EQUAL_VARIANCES`, `PLAN_DELTA_NOT_FOR_BM`) are computed from each run's effective configuration, not from the plan file. A SENSITIVITY run that overrides δ, the adjustment or the method no longer reports the plan's situation (e.g. "No δ" in a run with δ = 5). EXPLORATORY runs carry no plan-level warnings. `vsctrl validate` still reports the plan file's warnings.
- **New:** a key that `resolve_run` fills in automatically (currently `analysis.direction_justification` of a one-sided override without one in the plan, filled from the override reason) is shown: `plan_vs_run` (Excel, report.html, interpretation.txt) adds a row with its plan and effective values, and the manifest gets an `auto_filled` entry right after `override_reason` (key → source, e.g. `"from override_reason"`), only when something was filled in. PRIMARY runs are unchanged.
- **New:** every run folder ends with `outputs.sha256`, written last after `report.html`. It holds the SHA-256 of every other file the run wrote, the manifest included, in write order, in the format `sha256sum -c` reads. The manifest and all other outputs are unchanged.
- **New:** `vsctrl verify RUN_DIR [--data PATH ...]` checks a run folder for later modification: the inventory (modified, missing and unlisted files), `plan_used.yaml` against the manifest's plan SHA-256 and, with `--data`, the data files against the manifest. Exit codes: 0 passed, 1 failed, 2 not a run folder, 3 no inventory (older runs). It only reads, and it proves integrity since the run, not reproducibility (Excel files embed their write time). Older runs are not given an inventory afterwards.
- **Internal:** `blocks.export_r` returns both paths it writes (data CSV, then R script).
- **New:** a plan built from a dict (`plan_from_dict`) is now recorded like a plan file: its YAML text (`yaml.safe_dump` of the dict as given, key order kept) is written as `plan_used.yaml`, listed in `outputs.sha256`, and its SHA-256 is the manifest's `plan_sha256` (null before). `plan_file` stays null. Numbers, warnings and sheets are unchanged.
- **Changed:** `vsctrl verify` exit 3 now means "nothing failed, something incomplete": the inventory is absent, or a non-exploratory run recorded no plan (`plan: none recorded (run predates plan recording)`). An `EXPLORATORY` run prints `plan: not applicable (exploratory run)` and can pass with exit 0. The summary names every incomplete item.
- **Changed:** `vsctrl verify` ignores operating-system files that are not in the inventory (named exactly `Thumbs.db`, `desktop.ini`, `.DS_Store`, or starting with `~$`): `IGNORED <path> (operating-system file)`, not a failure.
- **New:** `vsctrl verify RUN_DIR --data PATH --rerun`, the reproducibility check. When the plan copy and every data file pass, it re-runs the run's own plan (rebuilt from `plan_used.yaml` and the manifest's overrides, override reason and sensitivity name) on those data with the current vsctrl, in a temporary folder outside the run folder that is removed afterwards, checks the run label and compares every workbook: `RERUN OK` / `RERUN DIFFERS` (exit 1). Result sheets must match as in the golden tests; in the provenance sheets (`run`, `plan_vs_run`, `README`) only the identity items must match, and other description changes (e.g. `auto_filled`, recorded since after 3.0.1) are `RERUN NOTE` lines that never fail. It always prints the original and current versions (a difference is not a failure by itself). `EXPLORATORY` runs are not supported (exit 3); `--sheet`/`--format` are not recorded, so the defaults are used and noted. `--rerun` without `--data` is exit 2. Integrity runs only read, as before.
- **Internal:** the workbook comparison of `test_golden_study_run` moved to `vsctrl.compare.compare_workbooks(expected_dir, actual_dir, mode)`, mode `"strict"` (tests; unchanged behaviour) or `"rerun"` (`verify --rerun`).
- **Fix:** `plan_used.yaml` is written as the exact bytes whose SHA-256 is `plan_sha256` (no text-mode write), so it is byte-identical to the plan file on every platform, CRLF and UTF-8 BOM included.
- **Fix:** the `vsctrl verify --help` text for exit 3 names both incomplete cases.
- **Changed:** a plan sensitivity marked `label_post_hoc: true` without `reason` now gets the default reason "declared in the plan as post hoc; no reason given" (previously "pre-declared sensitivity analysis", which is kept for entries not marked post hoc). It also reaches the auto-filled `direction_justification` of a one-sided entry.

### Compatibility

- No numerical result changed: the v2 regression (`pytest -m regression`) and the Monte Carlo pins (`--runslow`) are unchanged.
- Result sheet and column names are unchanged.
- Output changes are additive: the `warnings` sheet's columns (`warning`, `code`, `category`) and its grouping by category; `outputs.sha256` in every run folder; `plan_used.yaml` (and `plan_sha256`) for plans built from a dict; the manifest's `auto_filled` entry and the matching `plan_vs_run` rows.
- Runs made with 3.0.x pass `vsctrl verify` with exit 3 at best (no inventory), and under `--rerun` they may show provenance notes (`RERUN NOTE`), which never fail.

## 3.0.1 – 2026-11-19

- **Fix:** the label check no longer reports series names ('Compound A' / 'Compound B', 'Drug 1' / 'Drug 2') as typos.
- **Fix:** a warning is now issued when putting back the technically excluded rows changes a conclusion (the table already showed it).
- **Tests:** the error-rate tests now pin the measured values instead of using wide tolerances or `xfail`:
  - Holm FWER under heteroscedasticity (0.0544, 10 000 runs);
  - a new equal-SD control (0.035), which shows that the excess comes from Welch, not from Holm;
  - max-t coverage pinned at its documented undercoverage (0.932 / 0.935).
- **Docs:** `docs/user_guide.md` (study-agnostic guide to every command, the plan file, the outputs and the Python API), with a reproducible synthetic demo (`examples/make_demo_data.py`, `examples/plan_demo.yaml`).

## 3.0.0 – 2026-10-23

The single script has been replaced by the `vsctrl` package with a CLI. The design is in `docs/design_v3_proposal.md`, and the operating guide is `docs/guia_pipeline_estadistico.md`.

### Statistical corrections

- **One-sided tests now use one-sided bounds.** This fixes guide §6.1 of v2.
  - Individual bounds use t(1−α).
  - Simultaneous bounds use Bonferroni t(1−α/m) or the one-sided max-t quantile.
  - The Holm-vs-bound warning, the maximum compatible effect and the precision/MDE table use the same sidedness as the test.
- **Negligibility (equivalence within δ) is a family-wise TOST** on one-sided simultaneous bounds. v2 used the 1−α two-sided interval without saying so, which was conservative.
- **Random streams are independent per component.** In v2, switching concordance on or off changed the max-t p-values.
- **Method concordance marks Dunnett as invalid** when the max/min variance ratio exceeds 4 (a plan threshold), so its disagreement no longer triggers "depends on method".
- **Bounds declare whether they apply to the mean or to each measurement, with a tolerance.** v2 called −0.001 % a modelling failure.
- **Block analysis:** within-block contrasts (treatment − control inside each block, then a t-test across blocks) replace v2's unpaired Welch on block means, which counted the block variance twice.

### New

- **Analysis plan** (YAML/JSON):
  - strict schema: unknown keys are rejected;
  - honest `data_seen` field;
  - SHA-256 of the plan recorded in every run;
  - CLI options that contradict the plan are an error;
  - `--override` + `--reason` produces a run labelled `SENSITIVITY (POST HOC)`;
  - pre-declared sensitivity analyses can be run by name.
- **Run labels:** PRIMARY, PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN), SENSITIVITY, EXPLORATORY. Run folders are never overwritten.
- **Diagnostics:**
  - simultaneous Q–Q envelope (the pointwise band leaves about 5 % of points outside under normality);
  - calibrated gap statistic plus a "gap ≥ relevant gap" flag;
  - co-location of flagged values by block or spreadsheet row;
  - fuzzy group-label consistency across files, families and the plan.
- **Multi-family runs:**
  - a summary table across families;
  - a between-family warning: differences between families are not tested, and a % difference at one concentration is not a potency ratio;
  - α per family, or across families with Bonferroni.
- **Guided assistant** (`vsctrl plan`): each question explains what / why / consequences / default / example, and `?` gives more help.
- **Data template** (`vsctrl template`): Excel workbook with drop-downs.
- **Validator** (`vsctrl validate`).
- **Self-contained HTML report**, JSON manifest, and a `plan_vs_run` sheet.
- **Optional ready-to-run R script** (`--export-r`): `nlme::lme` + `varIdent` + `emmeans` `trt.vs.ctrl`, with `mvt` for max-t.
- **English everywhere.** v2 Spanish column names are still accepted on input.
- **Test suite**, including a regression test against frozen v2 (two-sided) to 1e-10.

### Removed

- `--metodo auto` (pretest-driven choice of method) can no longer be the primary analysis.
- Spanish output labels.

## 2.0 – 2026-10-22

Single script `welch_vs_control.py`, frozen in `legacy/welch_vs_control_v2.py`.

## 1.0 – 2026-10-21

Single script, frozen in `legacy/welch_vs_control_v1.py`.
