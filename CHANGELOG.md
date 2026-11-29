# Changelog

## Unreleased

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
