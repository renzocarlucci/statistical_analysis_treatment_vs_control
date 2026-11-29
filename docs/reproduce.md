# Reproduce and verify a vsctrl run

## 1. Environment

The repository root holds two descriptions of the conda environment in which the Cav3 study runs were made and verified.

- **Exact rebuild on linux-64** (Linux, WSL) from the lock file, the explicit package list with MD5 checksums:

  ```bash
  conda create -n vsctrl --file conda-linux-64.lock.txt
  ```

- **Any platform** from `environment.yml`: the top-level packages are pinned to the same versions, and conda resolves their dependencies for your platform:

  ```bash
  conda env create -f environment.yml
  ```

Then activate the environment (`conda activate vsctrl`) and install vsctrl itself, without dependencies, so that pip cannot replace any conda package:

```bash
python -m pip install --no-deps --no-build-isolation .
```

**Install from a release archive.** A release archive has one top-level folder, `vsctrl-X.Y.Z/` (see [release.md](release.md)). In the activated environment:

```bash
mkdir vsctrl-src && tar -xf vsctrl-X.Y.Z.tar -C vsctrl-src --strip-components=1
cd vsctrl-src && python -m pip install --no-deps --no-build-isolation .
vsctrl --version
python -m pytest -rs        # the slow Monte Carlo tests are skipped unless --runslow (several minutes)
```

Without study data, four more tests skip, with the reasons `VSCTRL_REGRESSION_DATA not set` and `VSCTRL_GOLDEN_RUN does not point to a run folder`. They run when `VSCTRL_REGRESSION_DATA` points to a study's data folder and `VSCTRL_GOLDEN_RUN` to that study's PRIMARY run folder (absolute paths): `pytest -m regression` then re-runs the frozen v2 reference script and the analysis on those data, and compares every result sheet with the run folder.

## 2. Check a run folder

```bash
vsctrl verify RUN_DIR --data DATA_DIR            # integrity: outputs, plan copy, data files
vsctrl verify RUN_DIR --data DATA_DIR --rerun    # and re-run the plan on the data, compare every workbook
```

The checks, the exit codes and the `RERUN NOTE` lines are described in the user guide: [section 4.6](user_guide.md#46-vsctrl-verify-check-a-run-folder-for-later-modification) (exit codes) and [`--rerun`](user_guide.md#--rerun-do-the-results-follow-from-the-plan-the-data-and-the-code) (re-run, results vs provenance, `RERUN NOTE`).

`outputs.sha256` attests integrity, not reproducibility: it shows that the files are the ones the run wrote, but Excel files embed the time they were written, so a re-run gives other file hashes. `--rerun` compares the workbooks' contents instead.

## 3. What a manifest does not record

- **The `--sheet` and `--format` options.** A re-run (`vsctrl verify --rerun`) reads each data file with the defaults, as a plain `vsctrl analyze` without these options does: `verify` builds `families.DataSpec(path, family)`, whose defaults are `fmt="auto"` and `sheet=None` (the same defaults as the `--format` and `--sheet` options in `cli.py`).
  - Sheet (`io._read_table`): a CSV or TSV file has no sheet; in an Excel file, the sheet named `data` if there is one, otherwise the first sheet.
  - Format (`io.read_data` with `fmt="auto"`, which calls `io.detect_format`): long if the table has a group column and a value column (the column names and aliases in `io.ALIASES`), otherwise wide.

  The manifest's `data_format` records the format that was detected or given (`wide` or `long`), and `--rerun` checks it as an identity item; the option itself is not recorded. A run that used `--sheet` may differ on re-run, and the comparison shows it.
- **The openpyxl and PyYAML versions.** The manifest records the versions of vsctrl (and its git commit), Python, numpy, scipy, pandas and matplotlib only. openpyxl reads and writes the Excel files and PyYAML reads the plan; their versions are pinned in `environment.yml` and the lock file.

## 4. Worked example: the November 2026 Cav3 runs

The study folder `v3` holds the two Cav3 runs of November 2026, made with vsctrl 3.0.1. Layout relative to that folder:

```
data/cav31.xlsx
data/cav32.xlsx
plan_cav3_v3.yaml
runs/20261128-141951_PRIMARY-PLAN-WRITTEN-AFTER-DATA-WERE-SEEN_ca86720b/
runs/20261128-141956_SENSITIVITY-POST-HOC-one-sided-greater-v2_ca86720b/
```

From that folder:

```bash
vsctrl verify runs/20261128-141951_PRIMARY-PLAN-WRITTEN-AFTER-DATA-WERE-SEEN_ca86720b --data data --rerun
vsctrl verify runs/20261128-141956_SENSITIVITY-POST-HOC-one-sided-greater-v2_ca86720b --data data --rerun
```

Expected outcome: `RERUN OK` for each of the three workbooks of each run (`Cav3-1/Cav3-1_results.xlsx`, `Cav3-2/Cav3-2_results.xlsx`, `summary_families.xlsx`). Both commands exit with 3, because these runs predate `outputs.sha256`. The SENSITIVITY run also prints four `RERUN NOTE` lines (`auto_filled` and `direction_justification`, for each family's workbook): descriptions added by later versions of vsctrl, which never fail.

**Optional: a fresh analysis.** This writes new run folders under `my_runs/`; the original runs are not touched. The primary run:

```bash
vsctrl analyze plan_cav3_v3.yaml --data Cav3.1=data/cav31.xlsx --data Cav3.2=data/cav32.xlsx --outdir my_runs
```

The sensitivity analysis declared in the plan as `one_sided_greater_v2`:

```bash
vsctrl analyze plan_cav3_v3.yaml --data Cav3.1=data/cav31.xlsx --data Cav3.2=data/cav32.xlsx --outdir my_runs --sensitivity one_sided_greater_v2
```

The first prints the run label `PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)`, the second `SENSITIVITY (POST HOC): one_sided_greater_v2`.

Both runs were made with vsctrl 3.0.1 (commit faa672b). On 2026-11-29, `vsctrl verify --rerun` with vsctrl 3.1.0 gave RERUN OK for every workbook of both runs.
