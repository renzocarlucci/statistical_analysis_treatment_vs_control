# welch_vs_control v3: review and design proposal

- **Status:** PROPOSAL, no code written yet.
- **Date:** 23 October 2026
- **Inputs read:** `welch_vs_control_v2.py` (the copy on disk is identical to the project copy, 1384 lines), `guia_pipeline_estadistico.md`, `statistical_decisions_summary.md`, and `cav31.xlsx`/`cav32.xlsx` with their v1 and v2 logs.
- **Extra evidence generated:** I re-ran v2 **two-sided** on both datasets (Welch + Holm, `--rango 0 100`, seed 12345). This run did not exist before: v1 was a different script, and both v2 runs were one-sided. Its outputs will become the regression reference.

---

## Part 1. Problems found beyond the ones already listed in guide §6

Ranked by consequence. **[G]** marks a problem in the guide; **[C]** marks a problem in the code.

### 1.1 Errors in Appendix A of the guide (they change what you would report)

1. **[G] A.1 finding 4 is wrong under the legitimate primary analysis.** It says conclusions are stable without the flagged values ("no `cambia_conclusion`"). That is true only for the one-sided v2 run. In the two-sided run, Cav3.2 **Clevidipine changes conclusion**: Holm p goes from 0.057 to 0.0005 when the 7.09 % cell is removed, and v2 two-sided warns about it. The primary Cav3.2 result for Clevidipine is therefore **fragile**, not stable.
2. **[G] Cav3.2 method concordance also fails for both borderline drugs under two-sided testing.** For Dabigatran and Clevidipine, Brunner–Munzel p_adj is 0.032 and 0.048 (significant), against Welch 0.057 (not significant). The guide reports the concordance failure only for Dabigatran, which was the one-sided result. Two-sided, both are discordant.
3. **[G] A.1 finding 6 over-reads the Q–Q band.** The v2 band is **pointwise** 95 %. Under exact normality, about 5 % of points fall outside it by construction:
   - Cav3.1: 3/46 points are outside (6.5 %), which is about what chance predicts.
   - Cav3.2: 1/44 (2.3 %).

   "Points outside the band" is therefore not evidence of heavy tails. The D7 row of the reading table ("red flag even if p_calibrado is high") is wrong for the same reason. Fix: add a **simultaneous** envelope, calibrated so that 95 % of whole simulated samples fall entirely inside it.
4. **[G] The A.3 precision table is one-sided** (it comes from the v2 runs) while the primary is two-sided. It has to be recomputed. This is exactly your item A1.
5. **[G] The A.2 table's "Not established" column mixes vocabularies.** Without δ, the only categories are *differs* / *no difference detected*. Dabigatran and Clevidipine in Cav3.2 are "no difference detected (Holm p = 0.057; Clevidipine fragile and discordant)". "Relevance not established" is a δ category and does not apply here.

### 1.2 Statistical design problems in the guide

6. **[G] "δ = larger of (biological threshold, about 2 × vehicle SD)" mixes two different things.** δ defines what effect *matters*, so it is a property of the pharmacology, not of the assay. Assay noise determines how many cells you need to *detect* δ, which is the job of the precision sheet. Tying δ to the vehicle SD makes the hypothesis depend on how noisy this week's cells were. There is also a level mismatch: the SD of single cells says nothing about the reproducibility of a *mean*. The one defensible role for assay noise is a **floor**: if δ were below the between-session reproducibility of the vehicle *mean*, then "effect > δ" could not be distinguished from run-to-run drift. Your spec repeats this conflation ("δ (biological threshold + assay noise)"). The assistant will ask for the two separately and treat noise only as that floor check.
7. **[G] The selectivity statement is too strong, and so is your A4 wording.** "Selectivity cannot be established at a single concentration" conflates two estimands:
   - **Δ₃.₁ − Δ₃.₂ at 10 µM, under matched protocol and normalisation.** This is a well-defined contrast and *can* be estimated, e.g. Aripiprazole 86.9 vs 0.7 pp.
   - **Potency-ratio selectivity (an IC₅₀ ratio).** This is what "selectivity" normally means, and it cannot be identified from one concentration. At one concentration the % difference is compressed by ceiling and floor effects and depends on Hill slopes.

   The v3 warning should say: *"Between-family differences were not tested. A difference in % effect at one concentration is not a potency ratio, and the two assays (different cell lines and expression levels) are only comparable to the extent that protocol and normalisation were matched."* Saying that nothing can be concluded is false. Saying that selectivity was shown is also false.
8. **[G] Bounds.** `--rango 0 100` flags the Cav3.2 vehicle value −0.001 as "outside the bounds, the variable is not bounded as assumed". A per-cell % inhibition is a noisy measurement of a bounded quantity, so values slightly below 0 are expected noise, not a modelling failure. The plan has to say whether the bounds apply to the **true mean** (the usual case) or to **each measurement**. It also needs a tolerance (for example, ± 3 × assay SD) before an out-of-range value counts as an error.

### 1.3 Code problems in v2

9. **[C] Shared random stream.** One RNG is consumed in sequence by the normality simulation, max-t, Dunnett, BM Monte Carlo and the sensitivity runs. Turning on any component changes the random numbers every other component gets. For example, `--sin-concordancia` changes the max-t p-values. This makes reproducibility and regression testing ill-defined. Fix: `SeedSequence(seed)` with an independent, named child stream per component.
10. **[C] Outputs are overwritten** (`{stem}_resultados.xlsx`). That runs against your no-overwrite rule and against the hash logic: the record of a run disappears when the next run is made.
11. **[C] The block-means analysis ignores the pairing.** When the control is in every block, block means of treatment and control share the block effect. v2 runs an *unpaired* Welch on the block means, so the variance contains the block variance twice instead of cancelling it. The result is valid but needlessly conservative; with 3–5 blocks it can lose most of the power. When every treatment shares blocks with the control, the correct design-based analysis is **within-block contrasts** (treatment mean − control mean in each block, then a t-test across blocks with Holm or max-t). This is also my proposed Python fallback for the mixed model (see Q4).
12. **[C] Negligibility uses the 1 − α simultaneous CI.** In TOST terms that is an equivalence test at α/2 per side. It is conservative and nowhere declared. The consistent rule is: the one-sided simultaneous bounds at level α on each side fall inside ±δ (TOST, family-wise). With direction = greater, only the upper bound matters. This changes only the DESPRECIABLE/negligible labels, and it does not affect the Cav3 runs because they have no δ.
13. **[C] Concordance includes methods that are invalid for the data.** Dunnett with a 133:1 variance ratio is not a sensitivity analysis, it is a known-wrong analysis. Its disagreement produced the Cav3.2 two-sided warnings. v3 will keep Dunnett in the concordance table but mark it as `invalid under observed heteroscedasticity` (variance ratio > 4) and exclude it from the "conclusion depends on method" warning.
14. **[C] `efecto_max_compatible` always uses the two-sided interval.** For one-sided analyses it should be the one-sided bound. This is part of item A1.
15. **[C] The thresholds for ceiling (5 % of the range), outliers (3.5) and range tolerance are hard-coded or CLI-only.** They belong in the plan, because changing them after seeing the data is a forking path.
16. **[C] `--metodo auto` can still be chosen as the primary method.** In v3 it can only be run as a labelled SENSITIVITY analysis. The plan schema has no `auto` value.
17. **[C] Minor:**
   - `--sheet` cannot take a sheet index.
   - Wide-format row position is discarded, so the co-location check cannot be done.
   - Group names are stripped but not Unicode- or case-normalised.
   - The Dunnett p-value uses scipy's randomised integration, so it changes across seeds; regression tests need a tolerance for it.

### 1.4 A limit you should know about before asking for "bimodality detection"

I computed a calibrated **gap statistic** for every group: the largest gap between sorted values divided by the pooled within-cluster SD, with its null distribution simulated under normality for the same n. **Cav3.2 Clevidipine (7 | 73, 87, 90, 94) gives p_cal = 0.045.** That is the most extreme group in your data, a 66-point gap, and it barely registers. At n = 5, a single distant value cannot be distinguished statistically from normal variation within the group.

A purely scale-free rule (gap / range) does no better: it flags 12 of 16 groups, because n = 5 always has large gaps. The *meaningful* criterion is substantive: **the largest gap exceeds δ**, or a plan-declared "relevant gap" in response units. In that case the group contains both relevant and irrelevant responders, and the mean describes no cell.

v3 will therefore report both, without any exclusion consequence:
- **(a)** the calibrated statistic, labelled "isolated value" (split 1 | n−1) or "two clusters" (k | n−k, k ≥ 2);
- **(b)** a "gap ≥ relevant gap" flag.

Both lead to the same message: **"mean may not be a meaningful summary"**. If no δ and no relevant gap is declared, only (a) is available, and the output will say that it has almost no power at this n.

---

## Part 2. v3 architecture

### 2.1 Package layout (Python ≥ 3.10; dependencies numpy, scipy ≥ 1.11, pandas, matplotlib, openpyxl, pyyaml)

```
statistical-analysis/
├── pyproject.toml            # package "vsctrl", console script "vsctrl"
├── README.md  CHANGELOG.md  .gitignore
├── src/vsctrl/
│   ├── __init__.py  __main__.py
│   ├── plan.py          # schema, load/validate, canonical hash, CLI-override diff → run label
│   ├── io.py            # wide/long/template readers, column aliases, label normalisation, exclusions
│   ├── validate.py      # filled template vs plan (errors / warnings), used by `validate` and `analyze`
│   ├── rng.py           # named SeedSequence streams
│   ├── diagnostics.py   # descriptives, robust z, range/bounds, variances, mean–var, normality
│   │                    #   (pointwise + simultaneous band), gap/bimodality, co-location, label consistency
│   ├── inference.py     # Welch, Dunnett, Brunner–Munzel; Holm; Bonferroni & max-t bounds (1- and 2-sided);
│   │                    #   δ tests; TOST negligibility; classification
│   ├── blocks.py        # design table, confounding, ICC, design effect, within-block contrasts,
│   │                    #   R script export (+ Python fallback)
│   ├── precision.py     # prospective MDE, sidedness and adjustment consistent with the plan
│   ├── families.py      # multi-family orchestration, summary table, between-family warning
│   ├── plots.py         # all figures, English labels
│   ├── report.py        # Excel (README sheet first), interpretation.txt, checklist, HTML report
│   ├── assistant.py     # interactive questions + help texts → plan.yaml + data template
│   ├── template.py      # Excel data template with drop-downs and instructions sheet
│   └── cli.py           # subcommands (below)
├── tests/               # pytest (Part 5)
├── legacy/              # welch_vs_control_v1.py, welch_vs_control_v2.py (frozen, for regression)
├── docs/                # guia_pipeline_estadistico.md (v3), statistical_decisions_summary.md, this file
└── examples/            # example plan.yaml, filled synthetic template
```

The software repository contains **no study data**: no runs and no Cav3 files (see Q3). Each study lives in its own folder (e.g. `…/analisis_estadistico/`) with `plan.yaml`, `data.xlsx` and `runs/`.

### 2.2 CLI

```
vsctrl plan       --out plan.yaml                  # guided assistant (Phase A)
vsctrl template   plan.yaml --out data.xlsx        # long-format template from the plan
vsctrl validate   plan.yaml data.xlsx              # errors block analysis; warnings are listed
vsctrl analyze    plan.yaml data.xlsx [--outdir runs/] [--override key=value ... --reason "..."]
vsctrl analyze    --no-plan data.xlsx [v2-style options]      # always labelled EXPLORATORY
vsctrl export-r   plan.yaml data.xlsx                         # also produced automatically when ≥ 5 blocks
```

### 2.3 Run labels and provenance (item A2)

| Label | Condition |
|---|---|
| `PRIMARY` | Plan given, `data_seen: false`, no overrides, and the plan file is older than the earliest data date in the template (checked; a mismatch adds a warning) |
| `PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)` | Plan given and `data_seen: true`. It is the plan's analysis, but it cannot be called pre-specified, and every output says so. |
| `SENSITIVITY: <name or override list>` | Any `--override`, which also requires `--reason`, or a sensitivity analysis listed in the plan |
| `EXPLORATORY (NO PLAN)` | `--no-plan` |

Rules:
- Analysis parameters come **only** from the plan. A CLI value that contradicts the plan is a *hard error* unless it is passed as `--override`. That way nothing can be "flagged and accidentally kept".
- Each run writes to a new folder, `runs/<family>/<YYYYMMDD-HHMMSS>_<LABEL>_<planhash8>/`, created with exclusive create; an existing folder is never touched.
- `run_manifest.json` records: the plan SHA-256 (raw bytes) and the plan's date written; data SHA-256; overrides and reason; software version and git commit (if available); package versions; seed and the stream names.
- A **hash proves the content, not the date.** The README will recommend committing or e-mailing the plan before data collection, because a timestamp outside your own computer is the only real evidence of pre-specification.

### 2.4 Statistical changes (A1, A3–A5)

**Sidedness consistency.** Notation: m = number of comparisons; t_ν(p) = the p-quantile of the t distribution.

| Direction | Individual bound | Bonferroni simultaneous bound | max-t simultaneous bound | Holm-vs-bound check |
|---|---|---|---|---|
| two-sided | d ± t_ν(1−α/2)·se | d ± t_ν(1−α/(2m))·se | d ± q₁₋α(max\|T\|)·se | bound excludes 0 (and δ) |
| greater | [d − t_ν(1−α)·se, ∞) | [d − t_ν(1−α/m)·se, ∞) | [d − q₁₋α(max T)·se, ∞) | lower bound > 0 (> δ) |
| less | (−∞, d + t_ν(1−α)·se] | analogous | q₁₋α(max(−T)) | upper bound < 0 (< −δ) |

- In the one-sided rows, "maximum compatible effect" is the single finite bound.
- The **precision/MDE table** uses the same sidedness and adjustment. For max-t, the critical value is simulated at each planned n.
- Dunnett uses scipy's one-sided CIs when the direction is one-sided.
- Every table carries a `sidedness` column, and figures draw one-sided bounds as half-open arrows.

**New diagnostics:**
- Simultaneous Q–Q envelope.
- Gap statistic and relevant-gap flag (§1.4).
- **Co-location:** for each block/session/date (long format), or row (wide format, only if the plan says `wide_rows_are_sessions: true`), count the flagged values it contains (robust-z, gap minority, out of range). An exact permutation probability, computed under random placement of the flags, quantifies "same session"; it is descriptive only.
- **Label consistency:** Unicode NFKC + casefold + whitespace collapse is treated as an exact match. A fuzzy similarity ≥ 0.85 (difflib) is a mismatch warning ("Clevidipine" vs "Clevidipin" scores 0.95). The check runs across families and against the plan's group list; in `validate` it is an error.

**Multi-family (A4):**
- α is controlled per family (see Q5 in Part 6).
- The summary table has one row per (family, treatment): Δ, simultaneous bound(s), classification, flags.
- The between-family warning uses the wording in §1.2 item 7.
- Families come from a `family` column in the template, or from one file per family listed in the plan.

**Blocks (A5):** at ≥ 5 blocks, with control in every block and no confounding, v3 writes `mixed_model.R`:

```r
lme(value ~ group, random = ~1 | block, weights = varIdent(form = ~1 | group))
emmeans(..., "trt.vs.ctrl", ref = <control>, adjust = <holm|mvt>, side = <sidedness>)
```

- `mvt` is the max-t analogue, which keeps the adjustment consistent with the plan.
- Degrees of freedom: Satterthwaite if available; otherwise containment, stated in the script header.
- The Python fallback is decided in Q4.

**Exclusions:**
- `excluded = Y` requires an `exclusion_reason` that is one of the plan's criterion codes; anything else is a validation error.
- The primary analysis drops excluded rows. An automatic SENSITIVITY run puts them back in.

**Kept from v2:** Welch default, Holm/max-t, δ classification, calibrated normality, Brown–Forsythe and variance ratios, mean–variance, concordance, outlier sensitivity, ceiling/floor, omnibus (informative only), precision, README sheet (the former LEEME), interpretation file and checklist. All text is English.

**HTML report (optional C):** one self-contained file per run with embedded PNGs, run label banner, plan-vs-run diff table, warnings first, then results and interpretation. This is cheap with a string template, so I propose including it. **No GUI**: a tkinter GUI adds a fragile dependency for no statistical gain.

---

## Part 3. Plan-file schema (YAML; JSON accepted)

```yaml
schema_version: 3
study:
  title: "Repurposed drugs vs vehicle on Cav3.x, 10 µM"
  date_written: 2026-10-23
  author: "R. Carluccio"
  data_seen: true                       # honest
  data_seen_details: "v1 (two-sided) and v2 (one-sided) results for both channels seen 19–22 Oct 2026"
estimand:
  statement: "Δi = mean % inhibition under drug i − mean under time-matched vehicle, ..."
  protocol: "holding −100 mV, test pulse ..., 0.1 Hz, perfusion 5 min, QC: ..."
response:
  name: "inhibition"
  units: "% of baseline current"
  bounds: {lower: 0, upper: 100, applies_to: mean}     # mean | measurement | none
  out_of_range_tolerance: 5                            # units; values beyond bound ± tol → error flag
experimental_unit: "one cell, one coverslip"
block:
  variable: null                         # e.g. "recording_day"; null = none recorded
  wide_rows_are_sessions: unknown        # true | false | unknown (wide format only)
groups:
  control: "Vehicle"
  treatments: ["Aripiprazole", "Dabigatran etexilate", "Clevidipine", ...]
families:
  variable: "channel"                    # column in the data, or null for a single family
  levels: ["Cav3.1", "Cav3.2"]
  alpha_scope: per_family                # per_family | across_families
analysis:
  method: welch                          # welch | dunnett | brunner_munzel
  adjustment: holm                       # holm | maxt
  direction: two-sided                   # two-sided | greater | less
  direction_justification: ""            # required if one-sided
  alpha: 0.05
  delta: null                            # units of the response, or null
  delta_justification_biology: ""
  assay_noise:
    vehicle_sd: null                     # from historical data, if available
    between_session_sd_of_mean: null
    source: ""
  relevant_gap: null                     # default: delta
  power: 0.80
  seed: 20261023
  n_sim: {maxt: 20000, normality: 4000, permutation_mc: 100000}
thresholds:
  robust_z: 3.5
  ceiling_floor_fraction: 0.05
  gap_p_calibrated: 0.05
  label_similarity: 0.85
exclusion_criteria:                      # technical only; codes used in the template
  - {code: SEAL, rule: "seal resistance < 1 GΩ"}
  - {code: RS,   rule: "series resistance > 10 MΩ or change > 20 %"}
sensitivity_analyses:                    # each becomes a labelled run
  - without_flagged_values
  - brunner_munzel_holm
  - block_means                          # only if a block variable exists
  - including_excluded_rows
  - {name: one_sided_greater, override: {direction: greater}, label_post_hoc: true}
planned_n: {per_group: 6, blocks: null, basis: "precision sheet of v2, conservative SD"}
claims:                                  # what will be written for each classification (free text)
  ...
```

`vsctrl plan` and `vsctrl validate` reject plans in which:
- a one-sided direction has no justification;
- δ is given without a biology justification;
- a sensitivity analysis duplicates the primary;
- a group appears twice after normalisation;
- the method is `dunnett` and `thresholds` would allow it under a variance ratio > 4 (the last case is a warning, not a rejection).

---

## Part 4. Assistant: question list and help text

Each question prints its help block (what / why / consequences / default / example), then the prompt. Answers are validated. `?` prints the extended help, which includes the reference and a pointer to the guide section.

1. **Study title and author.** What: a free-text label stored in every output. Why: it identifies the run. Default: none. Example: "Cav3 repurposing screen, 10 µM".
2. **Have you already seen any of these data or results? (Y/N, and what).** What: an honest record of when the plan was written relative to the data. Why: an analysis can only be called pre-specified if the choices were made before seeing results. Consequence: Y means every primary output is labelled "plan written after data were seen". Nothing is blocked, but the label cannot be removed. Default: none, the question must be answered. Example: "Y: saw v1 two-sided results".
3. **Estimand (one sentence).** What: the quantity each comparison estimates. Why: it fixes the question, so a different protocol or QC defines a different estimand. Consequence: reported verbatim. Default: a template sentence with blanks. Example: "Mean % inhibition under drug i minus under time-matched vehicle, HEK-Cav3.1, protocol P, cells passing QC".
4. **Protocol.** What: the measurement conditions that define the estimand. Why: results do not transfer across protocols. Example: holding potential, test pulse, frequency, perfusion time.
5. **Response variable, units, and theoretical bounds (and whether the bounds apply to the mean or to each measurement).** Why: bounds drive the ceiling/floor and out-of-range checks. Bounds on individual noisy measurements are usually *not* hard: % inhibition can be −2 % by noise. Consequence: "measurement" makes every out-of-range value an error; "mean" makes it a flag beyond the tolerance. Default: no bounds. Example: `0 100 mean, tolerance 5`.
6. **What is one n (the experimental unit)?** Why: it is the most consequential assumption; if two n's share a day, culture or coverslip, p-values are too small. Default: none. Example: "one cell; up to 3 cells per coverslip". Follow-up: if the answer mentions sharing, the assistant asks for the block variable.
7. **Block variable (day / batch / plate / culture), or none.** Why: it allows confounding checks, the ICC, within-block contrasts and the mixed model. Consequence: none means independence is assumed and unverified, and every output says so. Default: "recording_date", strongly recommended. For wide format only, a follow-up asks whether rows correspond to sessions.
8. **Control group name.** Why: the reference for every comparison, and the template drop-downs use it exactly. Example: "Vehicle".
9. **Treatment group names.** Why: they are frozen into the template drop-down, and spelling mismatches are caught here (fuzzy check against each other). Example: one per line.
10. **Families.** What: sets of comparisons that each get their own α. Why: one family per channel/system is usual, but between-family comparisons are then **not** tested. Consequence: per-family α means the error rate across families is not controlled. Default: single family.
11. **Direction.** Why: one-sided tests are valid only if an effect in the opposite direction would *never be reported or acted upon*, not merely "is not expected". Consequence: bounds, MDE and checks all become one-sided; a justification is required. Default: two-sided. Example: two-sided (potentiation would be reported).
12. **δ, the smallest effect of interest (biological threshold).** Why: without δ, "inactive" cannot be distinguished from "inconclusive". δ comes from pharmacology, not from the assay noise. Consequence: it enables the RELEVANT / NEGLIGIBLE / INCONCLUSIVE labels. Default: none (with a warning). Example: "30 pp: < 30 % block at 10 µM is not pursued".
13. **Assay noise (optional): vehicle SD of single measurements and between-session SD of the vehicle mean, from historical data.** Why: used for sample-size planning, and as a floor check (δ should exceed the between-session SD of the mean). It is never used to define δ. Default: none.
14. **α.** Default 0.05 per family. Why: the familywise error rate.
15. **Multiplicity adjustment (Holm / max-t).** Holm: no assumptions about dependence, but its decisions can disagree with the Bonferroni bounds. Max-t: decisions and simultaneous bounds always agree and use the shared-control correlation, but it is approximate at small n because it treats the SDs as known. Default: Holm if only p-values matter; max-t if "no effect larger than X" claims matter.
16. **Primary method (Welch / Dunnett / Brunner–Munzel).** Default: Welch. Dunnett is valid only with similar variances; Brunner–Munzel answers a different question (stochastic dominance). The assistant warns if the choice is not Welch, and refuses `auto`.
17. **Technical exclusion criteria (code + rule with threshold).** Why: these are the only legitimate exclusions; statistical outliers are never excluded. Consequence: the template's reason column accepts only these codes. Example: `SEAL: seal < 1 GΩ`.
18. **Sensitivity analyses.** A pre-ticked list (without flagged values, Brunner–Munzel + Holm, block means/within-block if blocks exist, including excluded rows), plus custom overrides. Why: they are pre-declared, so their results cannot be cherry-picked afterwards.
19. **Planned n per group and blocks, and their basis.** Why: it records the stopping rule; if the precision sheet from a pilot exists, the assistant points to it.
20. **Review screen.** The full plan is shown with its hash. The user can edit any answer, then confirm. On confirmation the assistant writes `plan.yaml` and offers to write the data template.

---

## Part 5. Test list (pytest)

| # | Test | Criterion (fixed now, not tuned later) |
|---|---|---|
| T1 | FWER under the global null, Welch + Holm, two-sided, k−1 = 4, n = 5, SD ratio 1:10 | FWER ≤ α + 2.6·MC-SE (5000 reps) |
| T2 | Same, one-sided greater and less | same |
| T3 | Same, max-t two-sided and one-sided | same. **If max-t is liberal at n = 5, the test reports it as a documented limitation and is marked xfail with the measured value; the tolerance will not be loosened.** |
| T4 | One-sided simultaneous bound coverage (Bonferroni and max-t), Δ ≠ 0 | coverage ≥ 1 − α − 2.6·MC-SE |
| T5 | Holm-vs-bound warning respects sidedness: a known case where the one-sided bound excludes 0 must not warn | exact |
| T6 | MDE sidedness: one-sided MDE < two-sided MDE, and the plan's direction is used | exact |
| T7 | Block confounding: a treatment measured only in blocks without control → CONFOUNDING warning; a balanced design → none | exact |
| T8 | Within-block contrasts equal a hand computation on a toy design | 1e-12 |
| T9 | Label mismatch: "Clevidipine"/"Clevidipin" and "clevidipine " → warning or error; "Mestranol"/"Revefenacin" → none | exact |
| T10 | Gap statistic calibration: flag rate under normality ≈ nominal | within MC error |
| T11 | Co-location: flags planted in one block are detected; random flags are not | exact / probabilistic with a fixed seed |
| T12 | Plan: CLI value conflicting with the plan without `--override` → error; with override → SENSITIVITY label; `data_seen: true` → post-data label | exact |
| T13 | Never overwrite: two runs in the same second → two folders, or an error, never an overwrite | exact |
| T14 | Template round-trip: generated template → filled synthetic data → `validate` passes; invalid group, bad exclusion code, missing block → specific errors | exact |
| T15 | RNG independence: max-t p-values unchanged when concordance is switched on or off | exact |
| T16 | **Regression vs v2 two-sided** on cav31/cav32: Δ, SE, Welch df, t, raw and Holm p, individual and Bonferroni CIs, descriptives, variance table, BM exact-permutation p, Welch ANOVA | rel. 1e-10 (deterministic parts). Dunnett p within 1e-3. Calibrated normality p within MC error. Max-t not compared, because v2 used a different random stream. |
| T17 | Multi-family run produces a summary table and the between-family warning; per-family α is applied | exact |
| T18 | R export: script parses (string check), and runs if `Rscript` is available, otherwise skipped | — |
| T19 | HTML report is self-contained (no external URLs) and contains the run label and the plan-diff table | exact |

---

## Part 6. Implementation sequence (one commit each)

1. Scaffold: pyproject, `legacy/` (v1, v2 frozen), README stub, CHANGELOG, `docs/` (moved guide files), `.gitignore`.
2. Regression fixtures: v2 two-sided reference numbers, then T16 against `legacy/v2` (proves the harness).
3. `io` + `rng` + `diagnostics` (v2 parity), with tests.
4. `inference` with sidedness-consistent bounds, TOST negligibility, then T1–T6 and T15.
5. `blocks` (within-block contrasts, R export, Python fallback), then T7, T8, T18.
6. New diagnostics (gap, co-location, labels, simultaneous Q–Q), then T9–T11.
7. `plan` + labels + no-overwrite runs, then T12, T13.
8. `precision`, `plots`, `report` (Excel, txt, HTML), then T19.
9. `families` + CLI, then T17; T16 against v3.
10. `assistant` + `template` + `validate`, then T14.
11. README, CHANGELOG 3.0.0.
12. Cav3 re-run (below) and guide v3.

**Cav3 re-run:**
- Plan with `data_seen: true`; two-sided Welch + Holm primary (= v1); no δ in the primary.
- One-sided greater as a SENSITIVITY run labelled post hoc.
- If you want a δ now, it enters only as a labelled post-hoc sensitivity, with the date it was fixed.
- Both channels as one multi-family run, with the label fix "Clevidipin" → "Clevidipine" recorded in the manifest as a data-cleaning step. The validator would otherwise stop the run.
- Data stay in the study folder. Outputs go to `analisis_estadistico/runs/`.
