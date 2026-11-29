# vsctrl: k−1 treatments vs one control

`vsctrl` analyses a continuous response measured in a one-factor design with **one control (vehicle) group and k−1 treatments**, with or without a block factor (day, batch, plate, culture). Typical use is screening.

The workflow is built around a **pre-specified analysis plan**:
- a guided assistant writes the plan before data collection;
- a data template and a validator keep the data consistent with it;
- every run is labelled as PRIMARY, SENSITIVITY or EXPLORATORY, and is never overwritten;
- each run produces an Excel workbook, an interpretation text with a checklist, and a self-contained HTML report.

- **How to use it** (installation, every command, input formats, plan reference, outputs, Python API, recipes, error messages): [`docs/user_guide.md`](docs/user_guide.md). It is built on a synthetic demo you can reproduce (`examples/make_demo_data.py`, `examples/plan_demo.yaml`).
- **Why it does what it does** (statistical reasoning, how to read each output): [`docs/guia_pipeline_estadistico.md`](docs/guia_pipeline_estadistico.md). Read Phase A before collecting data.

## Install

Python ≥ 3.10.

```
cd statistical-analysis
python -m pip install -e .[test]
```

R is **not** required. An optional R mixed-model script can be exported for a reviewer who uses R (see below).

## Workflow

```
vsctrl plan --out plan.yaml                       # 1. guided questions -> plan.yaml (+ data template)
                                                  #    commit or e-mail plan.yaml NOW (external timestamp)
vsctrl template plan.yaml --out data.xlsx         # (if you did not create it in step 1)
vsctrl validate plan.yaml --data data.xlsx        # 2. after filling the template; fix every ERROR
vsctrl analyze  plan.yaml --data data.xlsx        # 3. the plan's analysis
vsctrl analyze  plan.yaml --data data.xlsx --all-sensitivities   # primary + pre-declared sensitivities
```

| Situation | Command |
|---|---|
| One file per family | `--data Cav3.1=cav31.xlsx --data Cav3.2=cav32.xlsx`. Alternatively, use one long file with a `family` column. |
| A deviation from the plan | `--override analysis.direction=greater --reason "why"`. The run is labelled `SENSITIVITY (POST HOC)`. |
| No plan | `--no-plan --data d.xlsx [--direction ... --delta ...]`. The run is labelled `EXPLORATORY (NO PLAN)`. |
| Wide v1/v2 files (one column per group) | Read automatically. They carry no block information. |
| Optional R script | `--export-r`. Needs blocks. Writes `mixed_model.R` + `mixed_model_data.csv`, which run with `Rscript mixed_model.R`. |

Analysis options given on the command line (`--direction`, `--delta`, …) must agree with the plan. A disagreement is an error, and the error message tells you to use `--override`.

## Run labels

| Label | Meaning |
|---|---|
| `PRIMARY` | The plan's analysis. The plan was written before the data were seen. |
| `PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)` | The plan's analysis, but it cannot be called pre-specified. |
| `SENSITIVITY: name` | A pre-declared sensitivity analysis. It is never the primary result. |
| `SENSITIVITY (POST HOC): …` | A deviation decided at run time. |
| `EXPLORATORY (NO PLAN)` | No plan file. |

Each run folder, `runs/<timestamp>_<label>_<planhash>/`, contains:
- `run_manifest.json`: plan and data SHA-256, overrides and reason, versions, seed;
- `plan_used.yaml`;
- `interpretation.txt`;
- `report.html`;
- per family: `<family>_results.xlsx` (README sheet first) and figures;
- `summary_families.xlsx` when there are several families.

Warnings are grouped under three headings, in this order: *Affects a conclusion*, *Assumptions and data quality*,
*Design and context*. The grouping is the same in `interpretation.txt`, in the "Warnings (read first)" list of
`report.html` and in the Excel `warnings` sheet, whose columns are `warning`, `code` and `category`. Each
condition is reported once per output. A data-validation warning (blocks without control, confounding, fewer
than 3 shared blocks) and the plan's "No δ" warning are dropped from a run when the analysis of that family
reports the same condition under its own code. `vsctrl validate` still prints them. See
[`docs/user_guide.md`](docs/user_guide.md#warnings-layout).

## What it does (summary)

**Primary analysis.** Welch t vs control (default), Holm or parametric max-t. Dunnett and Brunner–Munzel are available as primary methods if pre-specified. Pretest-driven method choice is not allowed as primary.

**Bounds with the test's sidedness.** One-sided tests get one-sided individual and simultaneous bounds, a matching Holm-vs-bound check, a matching "maximum compatible effect", and a matching precision table.

**δ classification.** RELEVANT / DIFFERENT; RELEVANCE NOT ESTABLISHED / DIFFERENT BUT NEGLIGIBLE / NEGLIGIBLE / INCONCLUSIVE. Negligibility uses a family-wise TOST on one-sided simultaneous bounds.

**Diagnostics.** Diagnostics only describe the data; they never change the primary method.
- Descriptives, robust-z flags, ceiling/floor, bounds with tolerance.
- Variance ratios and Brown–Forsythe.
- Calibrated Shapiro with a pointwise Q–Q band and a simultaneous envelope.
- Gaps / bimodality ("the mean may not be a meaningful summary").
- Co-location of flagged values in one block or row.
- Group-label consistency across files, families and the plan.

**Sensitivity analyses.**
- Without flagged values.
- Including technically excluded rows.
- Method concordance; Dunnett is marked invalid under strong heteroscedasticity.
- Within-block contrasts, with the block as the experimental unit.

**Blocks.** Design table, confounding, ICC and design effect, within-block contrasts, optional R mixed-model script.

**Prospective precision.** MDE by n, using observed and conservative SDs.

## Tests

```
pytest                                # fast suite
pytest --runslow                      # + Monte Carlo familywise-error and coverage checks
set VSCTRL_REGRESSION_DATA=D:\...\analisis_estadistico\v3\data   # Windows (export on Linux/macOS)
pytest -m regression                  # v3 vs frozen v2 (two-sided) on the study data
```

The regression test compares v3 with `legacy/welch_vs_control_v2.py`. It runs the legacy script in-process: on synthetic data always, and on your study data when `VSCTRL_REGRESSION_DATA` is set. Study data are never stored in this repository.

## Reproducing a run

How to rebuild the environment, install from a release archive, and verify or re-run a run folder: [`docs/reproduce.md`](docs/reproduce.md).

## Layout

```
src/vsctrl/   io, rng, diagnostics, inference, blocks, precision, pipeline, plan, validate,
              families (runs), plots, report, template, assistant, cli
tests/        pytest suite
legacy/       v1 and v2 single-file scripts (frozen)
docs/         operating guide (v3), design proposal, v2 exports
```

## Licence

vsctrl is released under the MIT License (see LICENSE).
