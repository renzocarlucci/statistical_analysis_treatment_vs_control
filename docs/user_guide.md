# vsctrl user guide

**Version:** vsctrl 3.0 · 19 November 2026

This guide explains how to use the package on **any** study with the design "k − 1 treatments vs one control, continuous response, optional block factor". It covers installation, every command, the input formats, the plan file, the outputs and how to script the package from Python.

The *statistical reasoning* behind each choice (why Welch, why no pretests, what δ means, how to read each output) is in the companion document `docs/guia_pipeline_estadistico.md`. Read its Phase A before you design an experiment.

Every command and number in this guide comes from the bundled synthetic demo (`examples/`), so you can reproduce all of them.

---

## Contents

1. What the package does and does not do
2. Installation
3. A five-minute tour (demo data)
4. The workflow, command by command
5. Input data
6. The plan file: complete reference
7. Outputs
8. Reading the results
9. Using vsctrl from Python
10. Recipes for common situations
11. Error messages and fixes
12. Reproducibility and provenance

---

## 1. What the package does and does not do

**Design it handles:**
- one control (vehicle) group and k − 1 treatment groups (k ≥ 2);
- one continuous response (any units: %, pA, ng/mL, OD, seconds…);
- optionally, a **block** variable: day, plate, batch, culture, animal… anything that makes measurements non-independent;
- optionally, several **families**, which are separate analyses of the same groups in different systems (e.g. two cell lines, two channels, two time points).

**Questions it answers, for each treatment i:**
- Does Δᵢ = mean(treatment i) − mean(control) differ from 0?
- Does it exceed a pre-specified relevance threshold δ?
- Is it negligible, i.e. inside ±δ (equivalence)?
- Which magnitudes of effect are compatible with the data (individual and simultaneous bounds)?

**Questions it does not answer:**
- **Treatment-vs-treatment comparisons.** Those are a different family and need a different tool or plan.
- **Potency** (EC₅₀/IC₅₀), Hill slope, or potency ranking. These need concentration–response data.
- **Comparisons between families** (e.g. "more active in system 1 than in system 2"). The package warns explicitly that these were not tested.
- **Longitudinal or repeated-measures designs**, beyond the one block factor.

---

## 2. Installation

You need Python ≥ 3.10. R is **not** needed.

### Option A: conda (recommended; Linux, WSL or macOS)

```bash
conda create -n vsctrl_env -c conda-forge python=3.11 pip "setuptools>=77" \
      "numpy>=1.24" "scipy>=1.11" "pandas>=2.0" "matplotlib>=3.7" "openpyxl>=3.1" "pyyaml>=6" pytest
conda activate vsctrl_env
cd /path/to/statistical-analysis
python -m pip install -e . --no-deps --no-build-isolation
vsctrl --version          # prints the installed version
```

To rebuild the exact environment of the Cav3 study runs, use environment.yml or conda-linux-64.lock.txt in the repository root (docs/reproduce.md).

The dependencies come from conda. pip only links the package (`--no-deps`), so it cannot replace conda's numpy or scipy.

### Option B: venv

```bash
python3 -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
python -m pip install -e ".[test]"
```

### Checking the installation

```bash
pytest                                 # fast suite (~10 s)
pytest --runslow                       # + Monte Carlo error-rate checks (~2–3 min)
```

`-e` (editable) means that a `git pull` of the repository takes effect without reinstalling.

---

## 3. A five-minute tour (demo data)

The demo is a synthetic cytotoxicity screen:
- response: viability as % of untreated;
- groups: DMSO plus Compounds A–D;
- design: 6 plates (blocks) with 2 wells per group and plate;
- one well is excluded for a pipetting error.

```bash
cd /path/to/statistical-analysis
python examples/make_demo_data.py ~/vsctrl_demo        # creates the demo data files
vsctrl validate examples/plan_demo.yaml --data ~/vsctrl_demo/demo_data_long.xlsx
vsctrl analyze  examples/plan_demo.yaml --data ~/vsctrl_demo/demo_data_long.xlsx --all-sensitivities
```

`validate` answers `0 error(s), 0 warning(s). Data are ready for analysis.`

`make_demo_data.py` also writes `demo_data_wide.xlsx`, the same wells in wide format (one column per group, no plates). Wide data carry no blocks, and `plan_demo.yaml` declares `block.variable: "plate"`, which validation rejects for wide data. Analyse the wide file with `examples/plan_demo_wide.yaml`, which differs from `plan_demo.yaml` only in `block.variable: null`:

```bash
vsctrl analyze  examples/plan_demo_wide.yaml --data ~/vsctrl_demo/demo_data_wide.xlsx --all-sensitivities
```

`analyze` creates two run folders under `~/vsctrl_demo/runs/`:

```
20261119-021304_PRIMARY_0b7f2263/
20261119-021308_SENSITIVITY-maxt-adjustment_0b7f2263/
```

Open `report.html` in the PRIMARY folder. The interpretation reads:

```
Welch t + holm vs 'DMSO' | α = 0.05 | two-sided | δ = 10
- Compound A: Δ = -0.797 [...; simultaneous -8.84, 7.24], adjusted p = 0.787 -> NEGLIGIBLE (equivalence within δ)
- Compound B: Δ = -19.6  [...; simultaneous -26.8, -12.4], adjusted p = 1.02e-06 -> RELEVANT (effect > δ)
- Compound C: Δ = -45.4  [...; simultaneous -55.4, -35.4], adjusted p = 4.09e-09 -> RELEVANT (effect > δ)
- Compound D: Δ = -5.95  [...; simultaneous -12.5, 0.556], adjusted p = 0.0416 -> DIFFERENT; RELEVANCE NOT ESTABLISHED
```

It also carries three warnings about Compound D:
- its conclusion depends on the method;
- the Holm decision disagrees with the Bonferroni interval;
- putting the excluded well back changes the conclusion.

That is the intended behaviour: the result for D is fragile, and the report says so.

---

## 4. The workflow, command by command

```
   vsctrl plan  ──►  plan.yaml  ──►  vsctrl template  ──►  data.xlsx (filled in the lab)
                        │                                        │
                        └──────────►  vsctrl validate  ◄─────────┘
                                            │ 0 errors
                                            ▼
                                     vsctrl analyze  ──►  runs/<timestamp>_<LABEL>_<hash>/
```

### 4.1 `vsctrl plan`: write the analysis plan (before the data)

```bash
vsctrl plan --out plan.yaml
```

An interactive assistant asks about 30 questions:
- study and timing: title, author, whether you have already seen data;
- the measurement: estimand, protocol, response and units, bounds, experimental unit, block;
- the groups and families;
- the decision rule: direction, δ and its justification, assay noise, α, multiplicity, method;
- exclusion criteria, sensitivity analyses, planned n, seed.

Before each question it prints:

```
What: ...           Why: ...           Consequences: ...
Example: ...        Default: ...       (type ? for more help)
```

How to answer:
- Press **Enter** to accept the default.
- Type **?** for extended help.
- Invalid answers are rejected with a reason.

At the end it shows the whole plan as YAML. To change an answer, type the question's key (e.g. `delta`); otherwise press Enter to accept. It then writes `plan.yaml` and offers to write the data template. The assistant never overwrites an existing file.

Immediately afterwards, **commit or e-mail `plan.yaml`**. The run records the plan's SHA-256 hash, which proves its content; only an external timestamp proves its date.

You can also write or edit the YAML by hand (§6). `vsctrl validate` and `vsctrl analyze` reject invalid plans with a list of every problem.

### 4.2 `vsctrl template`: the data-entry workbook

```bash
vsctrl template plan.yaml --out data.xlsx [--rows 300]
```

The workbook has three sheets:
- **`instructions`**: the study summary, the meaning of every column, and the exclusion criteria.
- **`data`**: one row per measurement. `group`, `excluded`, `exclusion_reason` and `family` are drop-downs restricted to the values in the plan, and `value` must be numeric.
- **`lists`** (hidden): the drop-down sources.

Fill only the `data` sheet. Do not rename or reorder its columns.

### 4.3 `vsctrl validate`: check the data against the plan

```bash
vsctrl validate plan.yaml --data data.xlsx
```

**ERRORS** block the analysis:
- a group not in the plan (with a "did you mean …?" hint), or one differing only in case or spacing;
- a plan group with no data, or with n < 3 after exclusions;
- a family missing from or extra to the plan;
- `excluded = Y` without a reason, or with a reason that is not a plan code;
- a block variable declared in the plan but absent from the data, or rows without a block;
- duplicate `measurement_id`.

**WARNINGS** are carried into the run outputs:
- blocks without control;
- treatments sharing fewer than 3 blocks with the control, or none (confounding);
- data dated before the plan while the plan says `data_seen: false`.

`validate` prints every plan and data warning, one per line and not grouped by category. In a run, the
block warnings above (and the plan's "No δ" warning) are reported once, by the analysis itself; see
[Warnings layout](#warnings-layout).

The exit code is 1 if there are errors, so the command can be used in scripts.

### 4.4 `vsctrl analyze`: run the analysis

```bash
vsctrl analyze plan.yaml --data data.xlsx                     # the plan's analysis
vsctrl analyze plan.yaml --data data.xlsx --all-sensitivities # + named sensitivity runs
vsctrl analyze plan.yaml --data data.xlsx --sensitivity maxt_adjustment
vsctrl analyze plan.yaml --data data.xlsx --override analysis.direction=less --reason "why"
vsctrl analyze --no-plan --data data.xlsx --control DMSO --delta 10   # exploratory
```

| Option | Meaning |
|---|---|
| `--data [FAMILY=]PATH` | Data file. Repeat for one file per family: `--data Line1=a.xlsx --data Line2=b.xlsx`. |
| `--format auto\|wide\|long` | Input layout (default `auto`: long if `group` and `value` columns exist). |
| `--sheet NAME\|INDEX` | Sheet to read (default: `data` if present, else the first). |
| `--outdir DIR` | Parent folder for run folders (default: `<data folder>/runs`). |
| `--all-sensitivities` | Run the primary plus every plan sensitivity analysis that has overrides. |
| `--sensitivity NAME` | Run one named sensitivity analysis. |
| `--override KEY=VALUE` (repeatable) + `--reason TEXT` | Deviate from the plan. The run is labelled `SENSITIVITY (POST HOC)`. |
| `--export-r` | Also write `mixed_model.R` and `mixed_model_data.csv` (needs blocks). |
| `--no-plan` + `--method --adjustment --direction --alpha --delta --bounds MIN MAX --robust-z --power --seed --control` | Exploratory run, configured from the command line. |

**The plan always wins.** Passing `--direction greater` with a two-sided plan is an error:

```
ERROR: command-line options differ from the plan:
  analysis.direction: plan = 'two-sided', command line = 'greater'
The plan decides the primary analysis. To run a deviation, use
  --override KEY=VALUE --reason "why"
```

Override keys are dotted plan paths (`analysis.delta`, `thresholds.robust_z`, `response.bounds.upper`…). Values are parsed as YAML: `10`, `null`, `true`, `greater`. Fields under `study`, `groups` and `data_cleaning` cannot be overridden.

### 4.5 Run labels

| Label | When |
|---|---|
| `PRIMARY` | Plan given, no overrides, `data_seen: false` |
| `PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)` | Plan given, no overrides, `data_seen: true` |
| `SENSITIVITY: <name>` | Named sensitivity analysis declared in the plan |
| `SENSITIVITY (POST HOC): …` | `--override`, or a plan sensitivity marked `label_post_hoc: true` |
| `EXPLORATORY (NO PLAN)` | `--no-plan` |

Only a `PRIMARY` run can be reported as the pre-specified result.

A plan sensitivity without `reason` gets a default reason in the manifest (and, if it is one-sided, in the auto-filled `direction_justification`): "pre-declared sensitivity analysis", or "declared in the plan as post hoc; no reason given" when it is marked `label_post_hoc: true`.

### 4.6 `vsctrl verify`: check a run folder for later modification

```bash
vsctrl verify runs/20261119-021304_PRIMARY_0b7f2263
vsctrl verify runs/20261119-021304_PRIMARY_0b7f2263 --data data/      # also check the data files
vsctrl verify runs/20261119-021304_PRIMARY_0b7f2263 --data data/ --rerun   # and re-run (below)
```

Every run folder ends with `outputs.sha256`, written last: the SHA-256 of every other file the run wrote (the manifest included), in write order. `vsctrl verify` reads it and prints one line per item, in this order:

| Check | Lines |
|---|---|
| Inventory | `OK`, `MODIFIED` or `MISSING` + path for each line of `outputs.sha256`; then `UNLISTED` + path for every file in the folder that it does not list, except operating-system files (below) |
| Plan | `OK`, `MODIFIED` or `ABSENT plan_used.yaml`: the copy against the manifest's `plan_sha256` (the SHA-256 of the plan file's bytes). `plan: not applicable (exploratory run)` for an `EXPLORATORY` run; `plan: none recorded (run predates plan recording)` when any other run's manifest has no plan SHA-256 (a run from a plan built in Python before such plans were recorded) |
| Data (only with `--data`) | `OK`, `MODIFIED` or `NOT FOUND` + file name, for each data file in the manifest. `--data` takes a file or a folder (searched by file name) and can be repeated. Without it: `data: not checked` |

A summary line with the counts comes last.

**Operating-system files** that Windows, macOS or Office create when a folder is opened are not failures: a file not listed in `outputs.sha256` whose name is exactly `Thumbs.db`, `desktop.ini` or `.DS_Store`, or starts with `~$` (an Office lock file, e.g. `~$results_results.xlsx` while the workbook is open), gives `IGNORED <path> (operating-system file)`. Nothing else is ignored: `a~$b.xlsx` or `thumbs.db` are still `UNLISTED`.

| Exit code | Meaning |
|---|---|
| 0 | Nothing failed and nothing is incomplete |
| 1 | Something is `MODIFIED`, `MISSING`, `UNLISTED` or `NOT FOUND`, or the plan copy does not match; with `--rerun`, also `RERUN DIFFERS`, `RERUN LABEL` or `RERUN ERROR` |
| 2 | The folder cannot be read or has no `run_manifest.json`, or `--rerun` was given without `--data` |
| 3 | Nothing failed, but something could not be checked: `outputs.sha256` is absent (a run made before this feature), the plan was not recorded (`plan: none recorded`), or the run cannot be re-run (`rerun: not supported`). The summary names each one: `NO INVENTORY`, `NO PLAN RECORD`, `RERUN NOT SUPPORTED` |

**What it proves without `--rerun`:** that the files are the ones the run wrote, i.e. nothing was changed, removed or added since. **What it does not prove:** reproducibility. Excel files store the time they were written, so re-running the same plan on the same data gives the same numbers but different file hashes; `--rerun` compares their content instead.

`verify` writes nothing into the run folder or the data folders. A run made before this feature is never given an `outputs.sha256` afterwards: hashes made later would prove nothing about the earlier state. For such runs `verify` still checks the plan copy and, with `--data`, the data files (and with `--rerun`, re-runs), and exits 3 if they pass.

#### `--rerun`: do the results follow from the plan, the data and the code?

`--rerun` (needs `--data`) re-runs the run's own plan on the verified data files with the current vsctrl, in a temporary folder outside the run folder that is removed afterwards, and compares every sheet of every workbook with the run's. **What it certifies:** that the results reproduce from `plan_used.yaml` + the data + the current code. Integrity (above) shows the files were not changed; `--rerun` shows they follow from their inputs.

- It runs only when the plan copy and every data file are `OK`; otherwise `rerun: skipped (plan or data mismatch)` (the run already fails).
- The run is rebuilt from `plan_used.yaml` and the manifest's `overrides`, `override_reason` and `sensitivity_name`, which covers `PRIMARY`, `PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)` and `SENSITIVITY` runs (plan entries and `--override`). The re-run's label must equal the manifest's: `RERUN LABEL <original> != <rerun>` is a failure.
- **`EXPLORATORY` runs are not supported:** their command-line options are not recorded, so they cannot be rebuilt without guessing. `rerun: not supported for EXPLORATORY (NO PLAN)` is an incomplete item (exit 3).
- **Sheet and format:** no manifest records `--sheet` or `--format` yet, so the data files are read with the defaults (format detected, sheet `data` or the first) and one line says so: `RERUN NOTE sheet/format not recorded; defaults used`. A run that used `--sheet` may then differ, which the comparison shows.
- Per workbook: `RERUN OK <workbook>`, or `RERUN DIFFERS <workbook>` followed by at most 20 differences (sheet, column, row, expected and actual) and a count of the rest. Any difference is exit 1.

**Results vs provenance.** The result sheets (every sheet except `run`, `plan_vs_run` and `README`) must match as in the golden tests: same columns and value kinds, strings identical, numbers within 1e-12 + 1e-10 × |expected| (the classical Shapiro–Wilk W and p within 1e-7, the single declared exception). The provenance sheets describe the run, and only their **identity** items must match: in `run`, `run_label`, `run_kind`, `sensitivity_name`, `overrides`, `override_reason`, `plan_sha256`, `data_files` (SHA-256s), `alpha_per_family`, `data_cleaning_label_map`, `data_format` and `seed`; in `plan_vs_run`, the rows of the overridden keys. Volatile fields (creation time, versions, git commit, paths) are ignored. Any other change in a provenance sheet is **description**, not identity: a later vsctrl may record a run more fully (for example `auto_filled`, added after 3.0.1, records a direction justification filled in from the override reason) without changing what was run or its results. Such a change is printed after the workbook's `RERUN OK` line (or after its `RERUN DIFFERS` block) as `RERUN NOTE <workbook> <sheet>: added|removed|changed <key>`, counted in the summary (`rerun OK (N provenance notes)` when there are no differences), and never changes the exit code.

**Versions.** `--rerun` always prints one line with the run's `vsctrl_version`, `vsctrl_git_commit` and library versions next to the current ones. A version difference is not a failure by itself: `RERUN OK` with other versions means the results did not depend on the difference. If the re-run differs, the version line is the first place to look (e.g. a scipy change in the classical Shapiro–Wilk p beyond its declared tolerance).

The inventory check does not need vsctrl:

```bash
cd runs/20261119-021304_PRIMARY_0b7f2263 && sha256sum -c outputs.sha256
```

It reports the same `OK` / `FAILED` per listed file (it does not report unlisted files).

---

## 5. Input data

### 5.1 Long format (recommended; the template)

One row per measurement:

| column | required | content |
|---|---|---|
| `group` | yes | Group name, exactly as in the plan |
| `value` | yes | Number |
| `block` | if the plan declares one | Block / session label |
| `date` | no | Measurement date (checked against the plan date) |
| `measurement_id` | no | Unique ID (duplicates are an error) |
| `excluded` | no | `Y` / `N` (also yes/no, true/false, 1/0, sí) |
| `exclusion_reason` | if excluded | One of the plan's exclusion codes |
| `family` | if the plan declares families and you use one file | Family name |

Column names are case-insensitive. v2 Spanish names are accepted too: `grupo`, `valor`, `bloque`/`dia`/`lote`, `fecha`, `id_medicion`, `excluido`, `motivo_exclusion`, `familia`.

### 5.2 Wide format (legacy)

One column per group, row 1 = names, numbers below (blank cells allowed). It carries no blocks, no dates and no exclusions. It is read automatically when there are no `group`/`value` columns.

If spreadsheet rows correspond to recording sessions, say so in the plan (`block.wide_rows_are_sessions: true`). The co-location check then treats "same row" as "same session".

### 5.3 File types

`.xlsx` (sheet `data`, else the first sheet, else `--sheet`), `.csv` and `.tsv`.

### 5.4 Several families

You can give one file per family (`--data Cav3.1=a.xlsx --data Cav3.2=b.xlsx`), or one long file with a `family` column. Declare them in the plan:

```yaml
families: {variable: channel, levels: [Cav3.1, Cav3.2], alpha_scope: per_family}
```

### 5.5 Correcting labels without editing the raw file

```yaml
data_cleaning:
  label_map: {"Clevidipin": "Clevidipine"}
```

The map is applied on reading and recorded in every run manifest. The run reports the mismatch as "resolved by label_map".

---

## 6. The plan file: complete reference

Unknown keys are an error, so a typo cannot silently fall back to a default. Fields marked **required** have no default.

```yaml
schema_version: 3
study:
  title: "..."                      # required
  author: ""
  date_written: 2026-11-01          # required, YYYY-MM-DD
  data_seen: false                  # required, true/false (honest)
  data_seen_details: ""             # required text when data_seen is true
estimand:
  statement: ""                     # one sentence: what Δ is
  protocol: ""                      # measurement conditions (part of the estimand)
response:
  name: "value"
  units: ""
  bounds: {lower: null, upper: null, applies_to: mean}   # both or neither; mean | measurement
  out_of_range_tolerance: 0.0       # units beyond a bound before a value is flagged (applies_to: mean)
experimental_unit: ""
block:
  variable: null                    # e.g. "plate"; null = no blocks (independence assumed)
  wide_rows_are_sessions: unknown   # true | false | unknown (wide format only)
groups:
  control: "..."                    # required
  treatments: ["...", "..."]        # required, ≥ 1
families:
  variable: null                    # e.g. "channel"
  levels: []
  alpha_scope: per_family           # per_family | across_families (Bonferroni over families)
analysis:
  method: welch                     # welch | dunnett | brunner_munzel
  adjustment: holm                  # holm | maxt
  direction: two-sided              # two-sided | greater | less
  direction_justification: ""       # required if one-sided
  alpha: 0.05
  delta: null                       # smallest effect of interest (units), > 0
  delta_justification_biology: ""   # required if delta is given
  assay_noise: {vehicle_sd: null, between_session_sd_of_mean: null, source: ""}
  relevant_gap: null                # gap that makes a mean meaningless (default: delta)
  power: 0.80                       # for the precision table
  seed: 12345
  n_sim: {maxt: 20000, normality: 4000, permutation_mc: 100000, gap: 4000, colocation: 10000}
thresholds:
  robust_z: 3.5                     # |robust z| above this is flagged (never excluded)
  ceiling_floor_fraction: 0.05      # median within this fraction of the range = ceiling/floor
  gap_p_calibrated: 0.05
  label_similarity: 0.85
  variance_ratio_dunnett_invalid: 4.0
exclusion_criteria:                 # technical only
  - {code: PIPET, rule: "pipetting error recorded in the lab book"}
sensitivity_analyses:               # built-in names or {name, override, reason, label_post_hoc}
  - without_flagged_values
  - brunner_munzel_holm
  - dunnett_concordance
  - block_analysis
  - including_excluded_rows
  - {name: maxt_adjustment, override: {analysis.adjustment: maxt}, reason: "..."}
data_cleaning:
  label_map: {}
planned_n: {per_group: null, blocks: null, basis: ""}
claims: ""
```

The built-in sensitivity analyses run inside every analysis; they appear as sheets, not as separate runs:

| Name | Effect |
|---|---|
| `without_flagged_values` | Primary repeated without robust-z flagged values (`sens_flagged`) |
| `brunner_munzel_holm` | Brunner–Munzel + Holm in the concordance table |
| `dunnett_concordance` | Dunnett in the concordance table (marked "not counted" if the variance ratio exceeds the threshold) |
| `block_analysis` | Within-block contrasts (needs a block variable) |
| `including_excluded_rows` | Primary repeated including excluded rows (`sens_excluded`) |

Named entries with `override` become **separate runs** (`--sensitivity NAME` or `--all-sensitivities`).

The plan validator also checks:
- a one-sided direction without justification, and δ without justification;
- δ not larger than the between-session SD of the vehicle mean (a warning);
- duplicate group names after normalisation, and very similar names that are not series members (`Compound A`/`Compound B` are fine; `Mestranol`/`Mestranoll` is flagged);
- unknown sensitivity names, and a sensitivity analysis identical to the primary.

---

## 7. Outputs

Each run creates a **new** folder; nothing is overwritten:

```
runs/20261119-021304_PRIMARY_0b7f2263/
├── run_manifest.json        plan + data SHA-256, label, overrides, reason, versions, seed
├── plan_used.yaml           byte-for-byte copy of the plan (YAML text of a plan built from a dict)
├── interpretation.txt       results in words + warnings + checklist
├── report.html              self-contained report (open this first)
├── results_results.xlsx     all tables (one family) – or <family>/<family>_results.xlsx
├── results_*.png            figures
├── summary_families.xlsx    (several families) classifications side by side
├── mixed_model.R/.csv       (only with --export-r)
└── outputs.sha256           written last: SHA-256 of every other file (vsctrl verify, sha256sum -c)
```

### Excel sheets (README sheet first)

| Sheet | Content |
|---|---|
| `README` | What each sheet contains and how to read it |
| `run` | The manifest as a table |
| `plan_vs_run` | Every field that differs from the plan (empty for a primary run) |
| `comparisons` | **Primary result**: Δ, SE, df, t, raw and adjusted p, individual and simultaneous bounds (same sidedness as the test; `inf` = one-sided), `eq_lower`/`eq_upper` (one-sided simultaneous bounds used for equivalence), δ test, `max_compatible_effect`, classification |
| `concordance` | Conclusion under Welch, Brunner–Munzel and Dunnett |
| `sens_flagged`, `sens_excluded` | Sensitivity analyses, with `conclusion_changes` |
| `block_table`, `block_summary`, `block_global` | Group × block design, shared blocks, ICC, design effect |
| `within_block_contrasts` | Block as experimental unit |
| `gaps`, `colocation`, `outliers`, `range` | Data-quality diagnostics |
| `variances`, `variances_global`, `mean_variance`, `normality`, `normality_global` | Model diagnostics |
| `omnibus` | Welch ANOVA (informative only) |
| `precision` | MDE by n for the next experiment (observed and conservative SD) |
| `descriptives` | n, mean, SD, SE, 95 % CI of the mean, median, MAD, min, max |
| `warnings` | Everything that needs attention: columns `warning`, `code`, `category` (see below) |

### Warnings layout

Every warning has a stable `code` and exactly one category. All outputs group warnings under three
headings, always in this order. Within a heading, warnings keep the order in which they were raised:

| Category | Heading | Meaning |
|---|---|---|
| `conclusion` | Affects a conclusion | The warning can change what the run concludes |
| `assumption` | Assumptions and data quality | An assumption of the analysis, or the quality of the data |
| `context` | Design and context | How the design, the plan or the error control frame the results |

- `interpretation.txt`: each family's section ends with its WARNINGS, and a final RUN-LEVEL WARNINGS
  section holds the plan, validation and across-family warnings, each grouped under the headings above.
- `report.html`: one "Warnings (read first)" list with the three headings. Family warnings are prefixed with
  `[family]` when there are several families. The family interpretation embedded below it does not repeat them.
- Excel `warnings` sheet: one row per warning, columns `warning` (the message), `code` and `category`, sorted
  by category. A family's sheet holds its own warnings plus the run-level warnings that are untagged or
  tagged for that family. A validation warning about family A does not appear in family B's workbook.

**Each condition is reported once.** Some conditions are found both when the data are validated and again
when a family is analysed. In a run, the run-level warning is dropped when the analysis reports the same
condition for the same family and treatments:

| Validation / plan warning | Reported in the run as |
|---|---|
| `VALIDATE_BLOCKS_NO_CONTROL` (blocks without control) | `BLOCK_NO_CONTROL` |
| `VALIDATE_CONFOUNDED` (treatment never shares a block with the control) | `BLOCK_CONFOUNDED` |
| `VALIDATE_FEW_SHARED_BLOCKS` (fewer than 3 shared blocks) | `BLOCK_FEW_SHARED` |
| `PLAN_NO_DELTA` (the plan declares no δ) | `INFER_NO_DELTA` (in any family) |

If the analysis does not report the condition, the validation warning is kept, so no condition is ever lost.
For example, a SENSITIVITY run that sets δ on a plan without δ keeps `PLAN_NO_DELTA`. `vsctrl validate` is
unchanged: it still prints the validation warnings.

### Figures

| File | Shows |
|---|---|
| `*_raw_data.png` | Every value (coloured by block if available), mean ± SD, flagged values as red ×. |
| `*_estimates.png` | Δ with individual and simultaneous bounds, and δ lines. One-sided bounds are drawn with arrows. |
| `*_qq_calibrated.png` | Standardised residuals with a pointwise band (dark) and a simultaneous envelope (light). |
| `*_residuals.png` | Residuals vs group mean, and SD vs mean. |
| `*_precision.png` | MDE vs n. |
| `*_block_means.png` | Group means per block (only with blocks). |

---

## 8. Reading the results

**Order of reading:** run label → plan vs run → warnings → design (blocks) → raw data and gaps → primary comparisons → concordance and sensitivities → precision. The guide (`guia_pipeline_estadistico.md`, Phase D) gives the red flag for each step.

**Classifications** (with δ; without δ only the last two apply):

| Label | Meaning | How to write it |
|---|---|---|
| `RELEVANT (effect > δ)` | The effect exceeds δ at family level | "X changed the response by Δ (CI); the effect exceeds δ." |
| `DIFFERENT; RELEVANCE NOT ESTABLISHED` | Δ ≠ 0, not shown to exceed δ | "X differed from control, but not demonstrably by more than δ." |
| `DIFFERENT BUT NEGLIGIBLE (< δ)` | Δ ≠ 0 and within ±δ | "A small effect, below the relevance threshold." |
| `NEGLIGIBLE (equivalence within δ)` | Bounds inside ±δ | "No effect larger than δ." |
| `INCONCLUSIVE` | Compatible with 0 and with δ | "Data insufficient." **Never "inactive".** |
| `DIFFERENT FROM CONTROL` | (no δ) adjusted p < α | |
| `NO DIFFERENCE DETECTED` | (no δ) adjusted p ≥ α | "No effect larger than `max_compatible_effect`." |

**Warnings and what they ask of you:**

| Warning starts with | Action |
|---|---|
| `CONFOUNDING` | Treatment never shares a block with the control. No analysis fixes it: redesign. |
| `LABEL MISMATCH` | Fix the data, or add `data_cleaning.label_map`. |
| `The conclusion … DEPENDS ON THE METHOD` | Report the primary result and declare the disagreement. |
| `The conclusion CHANGES without the flagged values` | Fragile result. Look for a technical cause; do not drop values. |
| `Including the technically excluded measurements CHANGES…` | The exclusions decide the result. Document their cause. |
| `Holm declares significant but … does not exclude 0` | Holm is more powerful than Bonferroni. Report both, or pre-specify `maxt`. |
| `… isolated value / two clusters …` | Report individual values. The mean may not summarise the group. |
| `CO-LOCATION` | Flagged values share a session: check that session. |
| `CEILING/FLOOR effect` | Not gradable at this concentration. |
| `No block information` | State that independence was assumed and not verified. |
| `BETWEEN-FAMILY COMPARISONS WERE NOT TESTED` | No claims comparing families. |

---

## 9. Using vsctrl from Python

Full run, same as the CLI:

```python
from pathlib import Path
from vsctrl.plan import load_plan, resolve_run
from vsctrl.families import DataSpec, run

plan = load_plan("examples/plan_demo.yaml")
spec = resolve_run(plan)                                  # or resolve_run(plan, sensitivity="maxt_adjustment")
run_dir = run(spec, [DataSpec(Path("demo_data_long.xlsx"))], outdir="runs")
print(spec.label, run_dir)                                # PRIMARY runs/2026..._PRIMARY_0b7f2263
```

A plan can also be built from a dict with `vsctrl.plan.plan_from_dict(d)`. It is recorded like a plan file: its text is `yaml.safe_dump(d, sort_keys=False, allow_unicode=True)` of the dict as given (before defaults are filled in), the manifest's `plan_sha256` is the SHA-256 of that text in UTF-8, `plan_file` is null, and the run writes the text as `plan_used.yaml`. `load_plan("plan_used.yaml")` gives back the same effective configuration.

One comparison table, with no files written (e.g. inside a notebook):

```python
import numpy as np
from vsctrl.io import read_data, to_family
from vsctrl.inference import InferenceConfig, compare

fam = to_family(read_data("demo_data_long.xlsx"), control="DMSO")   # drops excluded rows
cfg = InferenceConfig(alpha=0.05, direction="two-sided", adjustment="holm", delta=10)
res = compare(fam.groups, fam.control, "welch", cfg, np.random.default_rng(1))
res[["treatment", "difference", "ci_sim_lower", "ci_sim_upper", "p_adj", "classification"]]
```

```
 treatment  difference  ci_sim_lower  ci_sim_upper  p_adj                       classification
Compound A      -0.797        -8.837         7.244  0.787    NEGLIGIBLE (equivalence within δ)
Compound B     -19.571       -26.765       -12.376  0.000                RELEVANT (effect > δ)
Compound C     -45.396       -55.415       -35.377  0.000                RELEVANT (effect > δ)
Compound D      -5.954       -12.464         0.556  0.042 DIFFERENT; RELEVANCE NOT ESTABLISHED
```

A calculation in a notebook is **exploratory**. It carries no plan hash, no label and no manifest. Use `run()` or the CLI for anything you will report.

### Module map

| Module | Main functions | Purpose |
|---|---|---|
| `vsctrl.io` | `read_data`, `to_family`, `normalize_label` | Read wide/long/template files into one long table, then one family |
| `vsctrl.plan` | `load_plan`, `resolve_run`, `dump_plan`, `validate_plan` | Plan schema, hash, overrides, run labels |
| `vsctrl.validate` | `validate_data` | Data-vs-plan checks |
| `vsctrl.inference` | `compare`, `compare_welch`, `compare_dunnett`, `compare_bm`, `holm`, `classify`, `concordance`, `welch_anova` | Tests, bounds, classification |
| `vsctrl.diagnostics` | `descriptives`, `robust_z`, `flag_outliers`, `check_range`, `variances`, `normality`, `gaps`, `colocation`, `label_consistency` | Diagnostics |
| `vsctrl.blocks` | `block_design`, `within_block_contrasts`, `export_r` | Clustered data |
| `vsctrl.precision` | `precision` | Prospective MDE |
| `vsctrl.pipeline` | `analyze_family` | Everything for one family, from an effective plan |
| `vsctrl.families` | `run`, `DataSpec` | Multi-family runs, output folders |
| `vsctrl.report`, `vsctrl.plots` | — | Excel, text, HTML, figures |
| `vsctrl.template`, `vsctrl.assistant` | `write_template`, `Assistant` | Data template, guided plan |
| `vsctrl.rng` | `Streams` | Independent random stream per component |
| `vsctrl.verify` | `verify` | Integrity check of a run folder, and with `rerun=True` the reproducibility check (writes only into a temporary folder) |
| `vsctrl.compare` | `compare_workbooks`, `Difference`, `Note` | Workbook comparison of two run folders, mode `"strict"` (tests) or `"rerun"` (`verify --rerun`) |

---

## 10. Recipes for common situations

**A new screen, done properly**

```bash
vsctrl plan --out plan.yaml            # answer honestly; data_seen: N
git add plan.yaml && git commit -m "Analysis plan before data"
vsctrl template plan.yaml --out data.xlsx
# ... fill data.xlsx in the lab ...
vsctrl validate plan.yaml --data data.xlsx
vsctrl analyze plan.yaml --data data.xlsx --all-sensitivities
```

**Old data, plan written afterwards (honest re-analysis).** Write the plan with `data_seen: true` and describe what was seen. Every run is labelled `PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)`. See `examples/plan_example_cav3.yaml`.

**Same compounds in two systems**

```bash
vsctrl analyze plan.yaml --data LineA=lineA.xlsx --data LineB=lineB.xlsx
```

Declare `families` in the plan. Read `summary_families.xlsx`, and remember that it does not compare the systems.

**A reviewer wants one-sided tests, max-t, or another δ.** Do not edit the plan. Instead:

```bash
vsctrl analyze plan.yaml --data d.xlsx --override analysis.direction=less --reason "Reviewer 2, comment 4"
```

The run is labelled `SENSITIVITY (POST HOC)`, and its `plan_vs_run` sheet shows exactly what changed.

**A reviewer asks for a mixed model.** Add `--export-r`. The run writes `mixed_model.R`, which runs with `Rscript mixed_model.R`. The Python answer to the same question is the `within_block_contrasts` sheet.

**Quick look at someone else's spreadsheet**

```bash
vsctrl analyze --no-plan --data their_file.xlsx --control Vehicle --bounds 0 100
```

The run is labelled `EXPLORATORY (NO PLAN)`.

**Planning sample size.** Run a pilot (or use a previous run) and open the `precision` sheet. Read the `sd_type = cons` rows for the n at which the MDE is at or below δ. With blocks, add blocks rather than measurements per block.

---

## 11. Error messages and fixes

| Message | Cause | Fix |
|---|---|---|
| `Missing required field 'study.data_seen'` | Plan incomplete | Add the field (true/false). |
| `Unknown key 'analysis.directon'` | Typo in the plan | Correct the spelling. |
| `A one-sided direction needs 'analysis.direction_justification'` | One-sided without a reason | Justify it, or use two-sided. |
| `command-line options differ from the plan` | CLI option contradicts the plan | Remove it, or use `--override ... --reason`. |
| `Overrides need --reason` | Override without a reason | Add `--reason`. |
| `Group 'X' is not in the plan. Did you mean 'Y'?` | Spelling or label mismatch | Fix the data, or add `label_map`. |
| `exclusion reason 'outlier' is not a pre-specified criterion code` | Statistical exclusion | Keep the value. Exclusions are technical codes only. |
| `Group 'X' has n = 2 after exclusions (< 3)` | Too few values | Add data. Inference needs n ≥ 3 per group. |
| `Group 'X' has zero variance` | Copied values or a constant group | Check the data entry. |
| `Mixing wide and long input files…` | Mixed formats | Convert one of them. |
| `Several input files: give each a family` | Several files without names | Use `--data NAME=path`. |
| `pip: externally-managed-environment` | System Python | Use conda or a venv (§2). |
| `No module named pip` (conda env) | Env created without pip | `conda install -c conda-forge pip setuptools`. |

---

## 12. Reproducibility and provenance

- **Same inputs give the same numbers.** Every simulation and permutation uses a named, independent random stream derived from `analysis.seed`. A component's result does not change when you switch another component on or off.
- **The manifest records what identifies a run:** plan and data SHA-256, overrides and reason, package version and git commit (`+dirty` if uncommitted changes), and the versions of Python and the libraries. It does not record the --sheet and --format options or the openpyxl and PyYAML versions; see docs/reproduce.md.
- **Run folders are never overwritten.** Keep them: the set of runs *is* the analysis record, sensitivity runs included.
- **A run folder can be checked for later changes** with `vsctrl verify` or `sha256sum -c outputs.sha256` (section 4.6). This is integrity, not reproducibility: a re-run gives the same numbers but different Excel file hashes.
- **A run can be re-run and compared** with `vsctrl verify RUN_DIR --data DATA --rerun` (section 4.6): it certifies that the results follow from the plan, the data and the current code.
- **Regression against the frozen v2 script:**

  ```bash
  export VSCTRL_REGRESSION_DATA=/path/to/folder/with/cav31.xlsx_and_cav32.xlsx
  pytest -m regression
  ```

  This checks that v3 reproduces v2 (two-sided) to 1e-10.
