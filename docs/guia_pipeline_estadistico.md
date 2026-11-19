# Statistical pipeline guide: k − 1 treatments vs. one control

- **Tool:** `vsctrl` v3.0 (Python package and CLI). It replaces the `welch_vs_control.py` v2 script, which is frozen in `legacy/`.
- **Scope:** any continuous response in a one-factor design with one control (vehicle) group and k − 1 treated groups, with or without a grouping factor (day, batch, plate, culture, animal).
- **Date:** 23 October 2026

---

## 0. How to use this guide

Work through the phases in order: **A (before data) → B (data preparation) → C (run) → D (read outputs) → E (decide and report)**.

Phase A is the part most often skipped, and nothing done in phases C–E can compensate for skipping it. In v3, Phase A is a guided assistant, `vsctrl plan`, which writes it down as a plan file.

The rest of the guide is organised as follows:
- §2 answers the question *"which assumptions must be proven?"*.
- §3 explains why the pretest-driven flowchart was replaced.
- §6 lists the known limitations of v3.
- Appendix A applies the guide to the Cav3.1/Cav3.2 screening data. It is corrected and re-run with v3.

---

## 1. Five rules that govern everything else

1. **Decide the analysis before seeing the data.**
   - Fix the method, family, δ, direction, α and exclusion rules first.
   - A choice made after seeing results is part of the result and inflates the error rate, even when it feels principled.
   - In v3 these choices live in the plan file. A run that deviates from the plan is always labelled SENSITIVITY.
2. **Assumptions are assessed, not proven.**
   - No test proves an assumption.
   - With n ≤ 7 per group, assumption tests cannot even reliably detect gross violations.
   - Assumptions are justified by **design and prior knowledge**, then **described** with diagnostics.
3. **Diagnostics never choose the primary method.**
   - They describe how adequate the model is, and they trigger **pre-specified sensitivity analyses**.
   - If a sensitivity analysis disagrees with the primary, report both. Never swap them.
4. **The experimental unit decides everything.** If the "n" are not independent, every p-value and CI in the output is wrong, whatever the diagnostics say.
5. **Absence of evidence is not evidence of absence.**
   - A non-significant result is reported as *"no effect larger than X"*, using the simultaneous bound.
   - It is never reported as *"inactive"* unless an equivalence criterion (δ) was pre-specified and met.

---

## 2. Which assumptions must hold, and how each is assessed

None of these can be *proven*. The table ranks them by **how much damage a violation does**, which is the reverse of the order in which most textbooks test them.

| # | Assumption | Needed by | Consequence if violated | How it is assessed | What to do |
|---|---|---|---|---|---|
| 1 | **Independence** of observations (each n is a separate experimental unit) | Every method | **Severe.** SEs too small, p-values too small, false positives. Not detectable from the response values. | Design knowledge only: what is one n? Were several n recorded on the same day, batch or preparation? If block information exists: block table, ICC, design effect. | Record a block ID for every measurement and declare it in the plan. vsctrl then reports the **within-block contrasts** (block = experimental unit). |
| 2 | **No confounding** between treatment and block/time (randomisation, interleaved controls) | Every method | **Severe.** The "treatment effect" includes a day or batch effect, and no model can remove it. | Design table (`block_table`). The validator and the analysis warn when a treatment never shares a block with the control. | Measure the control in every block. Randomise the order. Blind the analysis where possible. |
| 3 | **Measurement validity**: the response measures what you think. Time-matched vehicle, stable recording, consistent protocol. | Every method | **Severe and invisible.** Systematic bias. | QC criteria fixed in advance. Protocol documentation. | Technical exclusion criteria **only**, pre-specified as codes in the plan. The template accepts only those codes. |
| 4 | **The mean is a meaningful summary** (no bimodality, no mixture of responders and non-responders) | Welch, Dunnett, max-t | **Moderate to severe.** The mean describes no real cell, and the CI is very wide. | Raw-data plot. `gaps` sheet: calibrated gap statistic and "gap ≥ relevant gap" (see §4 D3). | Investigate the cause (delivery, solubility, a subpopulation). Report the distribution, not only the mean. |
| 5 | **No heavy tails / outliers** that dominate a group | Welch, Dunnett (strongly); Brunner–Munzel (weakly) | **Moderate.** One value can move a group mean by 10+ points at n = 5. | Robust-z flags (`outliers`), Q–Q simultaneous envelope, sensitivity without flagged values, co-location of flags. | Never delete a value for being extreme. Look for a technical cause. Report fragility. |
| 6 | **Approximate normality of each group mean's sampling distribution** | Welch, Dunnett, max-t | **Mild to moderate.** With skew, one-sided tests are the most affected. | Calibrated Shapiro on standardised residuals, and the **simultaneous** Q–Q envelope. Concordance with Brunner–Munzel. | If methods disagree, report the disagreement. Do not switch methods. |
| 7 | **Equal variances** | **Dunnett and classical ANOVA only.** Welch and Brunner–Munzel do **not** assume this. | **Severe for Dunnett** with small, unequal n: its CIs are falsely narrow for dispersed groups. **None for Welch.** | Variance ratios (`variances`). | Use Welch, the default. With a max/min ratio above 4, Dunnett is marked *invalid* in the concordance table. |
| 8 | **Response bounds respected** (if theoretically bounded) | Models for bounded outcomes (not used here) | Ceiling or floor: truncated variance, so groups cannot be ranked. | Plan field `response.bounds`, which declares whether the bounds apply to the **mean** or to each **measurement**, and a tolerance. | Use lower concentrations or concentration–response curves. Never clip values. |
| 9 | **Random effects normal and enough blocks** | Mixed models only | Variance components poorly estimated. | Number of blocks (< 5 is too few). | Within-block contrasts (Python, default), or the optional R script. |

**Key point:** assumptions 1–4 concern **design and data provenance**. They cause the largest errors, and no statistical test checks them. Assumptions 6–7 are the ones the classical flowchart tests, and they are the least consequential for Welch.

---

## 3. Why the "homoscedasticity → normality → choose test" flowchart is replaced

| Step of the original flowchart | Problem | Replacement in this pipeline |
|---|---|---|
| Test homoscedasticity; if it "passes", test normality | A non-significant pretest proves nothing. With n = 5–7, Brown–Forsythe misses variance ratios of 133:1 (Cav3.2: p = 0.40). Two-stage procedures distort α (Zimmerman 2004; Rasch et al. 2011). | Welch by default. It is valid with or without equal variances, so no gate is needed. |
| Normality of residuals of the whole dataset | Pooled raw residuals under unequal variances look non-normal even when every group is normal. Residuals standardised by group SD look *too* normal. | Standardised residuals with a **calibrated** p, a pointwise band and a simultaneous envelope, simulated with the same n. Descriptive only. |
| Non-normal and homoscedastic → Mann–Whitney / Kruskal–Wallis | These test a different hypothesis. Mann–Whitney is invalid under unequal variances. | Brunner–Munzel + Holm as a **pre-declared sensitivity** analysis (or as primary if pre-specified). |
| Kruskal–Wallis followed by Dunnett | Incoherent: a rank omnibus followed by a parametric, equal-variance procedure. | Steel's test, or Brunner–Munzel + Holm. |
| Heteroscedastic → transform → retest, until a test passes | A transformation chosen because it passes a test on the same data is a hidden multiple comparison, and it changes the estimand. | A transformation must be pre-specified. The `mean_variance` sheet helps plan one for the **next** study. |
| Heteroscedastic and normal → "robust statistics" | Mislabelled: this is exactly what Welch solves. | Welch. |
| Non-normal → redefine residuals and retest until normal | **Not acceptable.** | The residual definition follows from the model. |
| *(missing)* Independence | The most important assumption is absent from the flowchart. | Phase A2, the block analysis, within-block contrasts. |

v3 enforces this: the plan schema has no `auto` method. The pretest-driven choice can be run only as an exploratory analysis without a plan.

---

## 4. The pipeline, step by step

### Phase A — Before data collection (`vsctrl plan`)

The assistant asks the questions below. Before each one it explains **what** it is, **why** it matters, the **consequences** of each choice, the **default** and an **example**. Type `?` for more help. At the end it shows the whole plan for review, writes `plan.yaml` and offers to write the data template.

**A0. Honesty about timing.** The first questions ask whether you have already seen any of the data or results, and what.
- If you have, every primary output is labelled **"PLAN WRITTEN AFTER DATA WERE SEEN"**.
- Commit the plan to git or e-mail it to a collaborator **immediately**. The SHA-256 hash recorded in every run proves the plan's content; only a timestamp outside your computer proves its date.

**A1. Estimand and protocol.** Write the estimand in one sentence:
> Δᵢ = mean response under treatment i minus mean response under time-matched vehicle, in [system], measured with [protocol], in recordings that pass [QC].

The protocol is part of the estimand. For patch clamp, for example: holding potential, test pulse, frequency, perfusion time.

**A2. Response, units and bounds.**
- Give the **theoretical** bounds, and say whether they constrain the true **mean** (usual) or each **measurement**.
- A per-cell % inhibition can be −2 % by noise. With `applies_to: mean`, only values beyond bound ± tolerance are flagged. A sensible tolerance is about 3 × the SD of single vehicle measurements.

**A3. Experimental unit and block.**
- Decide what one n is, and what could make two n's correlated (same day, transfection, passage, plate, animal, solution batch).
- Declare the block variable. The template will then require it for **every** measurement.
- For wide-format data, say whether spreadsheet rows correspond to recording sessions. This tells the co-location diagnostic whether "same row" means anything.

**A4. Allocation.**
- Measure the control in every block.
- Spread every treatment over ≥ 3 blocks, ideally ≥ 5.
- Randomise the order within a block.
- Code the solutions so that the analyst is blind to treatment.

**A5. Hypothesis family and decision rule.**

| Item | Plan key | Default / guidance |
|---|---|---|
| Family | `groups`, `families` | The k − 1 treatment-vs-control comparisons. Treatment-vs-treatment comparisons are a different family. With several systems (e.g. channels) declare `families`. Between-family comparisons are then **not** tested (see Phase E). |
| α scope | `families.alpha_scope` | `per_family` (usual). Use `across_families` only if a claim spans families. |
| Primary method | `analysis.method` | `welch`. Change it only with a written reason. |
| Multiplicity | `analysis.adjustment` | `holm`, or `maxt` if family-level "no effect larger than X" claims matter: max-t decisions and simultaneous bounds always agree. |
| Direction | `analysis.direction` | `two-sided`. One-sided requires `direction_justification`, and is allowed only if an effect in the opposite direction would **never be reported**, not merely "is not expected". |
| α | `analysis.alpha` | 0.05 per family. |
| δ (smallest effect of interest) | `analysis.delta` + `delta_justification_biology` | See below. |

**How to set δ.**
- δ is a property of the **science**: the smallest effect that would change a decision, e.g. "below 30 % block at 10 µM a compound is not pursued".
- It is **not** a property of the assay noise. Noise determines how many n are needed to *detect* δ, which is what the precision sheet is for.
- Assay noise enters only as a **floor**. If δ is not larger than the between-session SD of the vehicle **mean**, then "effect > δ" cannot be distinguished from run-to-run drift. Declare both noise figures (`assay_noise`) if historical data exist; the plan validator warns in that case.
- (v2 recommended "δ = larger of the biological threshold and 2 × vehicle SD". That rule conflated relevance with noise, and it compared a single-cell SD with an effect on means.)

**A6. Exclusion rules.**
- List technical QC criteria as `CODE: rule with threshold`.
- The template's `exclusion_reason` column accepts only these codes.
- Statistical outliers are **never** an exclusion criterion.

**A7. Sensitivity analyses.** These are pre-declared and reported whatever they show:
- without flagged values;
- Brunner–Munzel + Holm;
- Dunnett, for concordance only;
- within-block contrasts, if blocks exist;
- including the technically excluded rows;
- named deviations, e.g. `{name: one_sided, override: {analysis.direction: greater}}`.

**A8. Sample size.**
- Use the `precision` sheet from a pilot or a previous run, which has the plan's sidedness and adjustment.
- Plan with the conservative SD (`sd_type = cons`).
- To show "effect > δ", the true effect must be about δ + MDE.
- With clustering, increase the number of **blocks**, not the number of measurements per block.

### Phase B — Data preparation

1. **Use the template** (`vsctrl template plan.yaml --out data.xlsx`).
   - It has one row per measurement, with the columns `group, value, block, date, measurement_id, excluded, exclusion_reason` (plus `family` if declared).
   - The `instructions` sheet comes first.
   - The group names, exclusion codes and family names are drop-downs taken from the plan.
   - v2 wide files (one column per group) are still read, but they carry no block information.
2. **Group names must be identical across files and experiments.**
   - The validator rejects names that are not in the plan and suggests the closest one.
   - The analysis also reports similar labels across files ("Clevidipine" vs "Clevidipin", similarity 0.95).
   - If an existing file must be corrected, use `data_cleaning.label_map` in the plan. It is applied on reading and recorded in every run's manifest, and the file is not edited.
3. **Never edit values by hand.** Never clip negative values to 0, and never replace values. Exclusions are `excluded = Y` with a pre-specified code.
4. **Run `vsctrl validate plan.yaml --data data.xlsx`** and fix every ERROR. Warnings (blocks without control, treatments in < 3 blocks, data dates earlier than the plan while `data_seen: false`) are carried into the run outputs.
5. **Keep the raw file read-only.** Every run records its SHA-256 hash.

### Phase C — Run

```
vsctrl analyze plan.yaml --data data.xlsx                        # primary
vsctrl analyze plan.yaml --data data.xlsx --all-sensitivities    # + named sensitivity runs
vsctrl analyze plan.yaml --data Cav3.1=cav31.xlsx --data Cav3.2=cav32.xlsx   # one file per family
```

- Each run writes a **new** folder: `runs/<timestamp>_<LABEL>_<planhash>/`. Nothing is ever overwritten.
- Command-line analysis options that contradict the plan are an **error**.
- A deviation must be written as `--override key=value --reason "why"`. It is labelled `SENSITIVITY (POST HOC)` and is never primary.
- `--no-plan` runs are labelled `EXPLORATORY (NO PLAN)`.

### Phase D — Reading the outputs (in this order)

Open `report.html`: run label first, then plan vs run, then warnings, then results. Alternatively, open the per-family `*_results.xlsx`, whose `README` sheet comes first.

| Order | Where | Question to answer | Red flag |
|---|---|---|---|
| D0 | Banner / `run` sheet | Which analysis is this? | Anything other than `PRIMARY` cannot be reported as the pre-specified result |
| D1 | `warnings` sheet / warnings section | What does the tool already know is wrong? | Confounding, label mismatch, method dependence, fragility, one-sided |
| D2 | `block_table`, `block_global`, `within_block_contrasts` | Is the design analysable? Does the conclusion survive with the block as unit? | Treatment never on a day with control; < 5 blocks; design effect > 1.5; different conclusion in within-block contrasts |
| D3 | `*_raw_data.png`, `gaps` | Does the mean describe each group? | `flag_gap_ge_relevant` (a gap ≥ δ: the group mixes relevant and irrelevant responders). Two clusters. |
| D4 | `range` | Ceiling/floor? Values beyond the bounds plus tolerance? | Treated median at a bound means the group cannot be ranked |
| D5 | `outliers`, `colocation` | Which values are extreme, and do they share a session? | Several flags in one block/row with a small chance probability |
| D6 | `variances`, `*_residuals.png` | How unequal are the variances? | Max/min > 4 means Dunnett is unusable (Welch is fine) |
| D7 | `normality`, `*_qq_calibrated.png` | Are the tails heavier than normal? | Points outside the **simultaneous envelope** (light grey). About 5 % of points outside the *pointwise* band (dark grey) is expected under normality and means nothing. |
| D8 | `comparisons`, `*_estimates.png` | Primary result: Δ, bounds (with the test's sidedness), classification | Simultaneous bound spanning tens of points means the estimate is uninformative |
| D9 | `concordance` | Does the conclusion depend on the method? | `concordant = False` (methods marked "not counted" are ignored) |
| D10 | `sens_flagged`, `sens_excluded` | Does the conclusion depend on a few values or on the exclusions? | `conclusion_changes = True` |
| D11 | `precision`, `*_precision.png` | What could this design detect? What n is needed next time? | MDE at the current n larger than δ |
| D12 | `summary_families.xlsx` (several families) | Per-family classifications side by side | Remember that it is **not** a between-family test |

**Gaps (D3): what the statistic can and cannot do.**
- The calibrated gap statistic is the largest gap divided by the pooled within-cluster SD, compared with normal samples of the same n.
- It has almost no power at n = 5–7. Cav3.2 Clevidipine (one cell at 7 %, four at 73–94 %) gives only p ≈ 0.05.
- The substantive criterion is "gap ≥ relevant gap" (default δ). It needs a δ.
- An *isolated value* (split 1 | n − 1) means the mean is sensitive to it. *Two clusters*, or a gap ≥ δ, means the mean may not be a meaningful summary.

### Phase E — Decide and report

**Classification (requires δ).** Bounds below have the sidedness of the test.

| Label | Meaning | How to write it |
|---|---|---|
| RELEVANT (effect > δ) | Evidence that the effect exceeds δ (familywise) | "X reduced the response by Δ (95 % CI a–b); the effect exceeds the pre-specified threshold δ." |
| DIFFERENT; RELEVANCE NOT ESTABLISHED | Δ ≠ 0, not shown to exceed δ | "X differed from vehicle (Δ, CI), but the data cannot establish that the effect exceeds δ." |
| DIFFERENT BUT NEGLIGIBLE (< δ) | Δ ≠ 0 and equivalence within δ | "A small effect, below the relevance threshold." |
| NEGLIGIBLE (equivalence within δ) | Family-wise TOST: one-sided simultaneous bounds inside δ | "No effect larger than δ (equivalence at the family level)." |
| INCONCLUSIVE | Compatible with 0 and with δ | "The data are compatible with no effect and with a relevant effect." **Never write "inactive".** |
| NO DIFFERENCE DETECTED (no δ) | Not significant | "No effect larger than [max_compatible_effect] was detected." |

**Always report:**
- the run label (PRIMARY / PLAN WRITTEN AFTER DATA WERE SEEN), with the plan hash and date;
- n of measurements **and** n of blocks per group;
- the protocol;
- method, multiplicity procedure and direction;
- individual and simultaneous bounds;
- every warning that affects interpretation;
- the sensitivity analyses, including the ones that agree.

**Never claim from single-concentration data:**
- potency (IC₅₀) or potency ranking;
- **selectivity in the IC₅₀-ratio sense**;
- clinical relevance, unless the concentration tested is compared with free plasma or tissue exposure.

**What single-concentration data do support, and what they do not.**
- The difference in % effect between two systems *at that concentration* is a well-defined estimand. For example, Aripiprazole gives 86.9 pp on Cav3.1 vs 0.7 pp on Cav3.2.
- It is **not tested** by vsctrl, which compares each family with its own control only.
- If such a claim matters, pre-specify it as its own family of contrasts.
- Even then it is not a potency ratio: it depends on where that concentration lies on each curve and on ceiling/floor compression.

### Phase F — Troubleshooting

| Situation | Action |
|---|---|
| Method concordance fails for a treatment | Keep the primary. Report: "conclusion for X depends on the analysis method". Treat it as fragile. |
| Sensitivity without flagged values changes a conclusion | Look for a technical cause in that cell's record and in `colocation`. If none is found, keep the value and report the fragility. |
| Holm significant but the simultaneous bound (Bonferroni, same sidedness) does not exclude 0 / δ | Expected occasionally, because Holm is more powerful. Report both, or pre-specify `maxt` next time. (In v2 this warning was also triggered spuriously by one-sided tests with two-sided bounds; v3 fixes that.) |
| Gap ≥ relevant gap, or two clusters | The mean is not a summary of that group. Report its individual values. Investigate delivery, solubility or subpopulations. |
| Points outside the simultaneous Q–Q envelope | The extremes are more extreme than normal tails predict. Check concordance and sensitivity. If they are stable, report as is. |
| Variance ratio > 4 | Nothing to do if Welch is primary. Do not transform post hoc. |
| Ceiling/floor | The group cannot be graded at this concentration. Plan concentration–response. |
| Label mismatch across files | Fix the data, or add a documented `data_cleaning.label_map` entry to the plan. |
| No block information | State: "independence of measurements was assumed and could not be verified". |
| Treatment confounded with block | No analysis fixes it. Treat the data as pilot data and redesign. |
| INCONCLUSIVE | Increase **independent** units (blocks). Use the `precision` sheet. |
| A reviewer asks for a mixed model | `--export-r` writes `mixed_model.R` (`nlme::lme` + `varIdent` + `emmeans` `trt.vs.ctrl`, with `mvt` for max-t), ready for `Rscript`. The within-block contrasts are the Python analysis for the same question. |

---

## 5. Command and plan reference

| Command | Purpose |
|---|---|
| `vsctrl plan --out plan.yaml` | Guided assistant (Phase A). Plans are never overwritten. |
| `vsctrl template plan.yaml --out data.xlsx` | Data template with drop-downs |
| `vsctrl validate plan.yaml --data data.xlsx` | Check the data against the plan |
| `vsctrl analyze plan.yaml --data data.xlsx` | The plan's analysis |
| `... --sensitivity NAME` / `--all-sensitivities` | Pre-declared deviations, labelled SENSITIVITY |
| `... --override KEY=VALUE --reason "..."` | Ad-hoc deviation, labelled SENSITIVITY (POST HOC) |
| `... --export-r` | Optional R mixed-model script (needs blocks) |
| `vsctrl analyze --no-plan --data d.xlsx [--method --adjustment --direction --alpha --delta --bounds MIN MAX --robust-z --power --seed --control]` | EXPLORATORY run |

**v2 → v3 mapping:**

| v2 option | v3 plan key |
|---|---|
| `--metodo` | `analysis.method` (`welch` / `dunnett` / `brunner_munzel`; no `auto`) |
| `--ajuste` | `analysis.adjustment` |
| `--direccion ambas/mayor/menor` | `analysis.direction two-sided/greater/less` |
| `--delta` | `analysis.delta` |
| `--rango` | `response.bounds` (+ `applies_to`, `out_of_range_tolerance`) |
| `--z-outlier` | `thresholds.robust_z` |
| `--potencia` | `analysis.power` |
| `--semilla` | `analysis.seed` |
| `--n-sim`, `--n-sim-normalidad` | `analysis.n_sim.*` |
| `--formato`, `--col-*` | Automatic: v2 Spanish column names (grupo, valor, bloque, …) are accepted |

---

## 6. Known limitations of v3

1. **Welch is slightly liberal at n = 5 with strong heteroscedasticity.**
   - Under the global null, with n = 5 per group and SDs 1:1:3:5:10, the familywise error of Welch + Holm is **0.054** two-sided and 0.051 one-sided (10 000 replicates each; MC SE 0.0022). An earlier independent run of 20 000 replicates gave 0.053.
   - With **equal** SDs the same procedure gives 0.035 two-sided and 0.033 one-sided. The excess therefore comes from the Welch–Satterthwaite approximation at n = 5 under extreme variance ratios, not from Holm.
   - It is small, but it is not zero. The slow test suite pins these values, so a code change that makes them worse fails the tests.
2. **Max-t is approximate.** It plugs in the observed SDs.
   - Under the null its familywise error was 0.047 (two-sided) and 0.043 (one-sided) in 600 replicates.
   - With true effects present, simultaneous coverage was **0.932 (one-sided) and 0.935 (two-sided)** instead of 0.95 (600 replicates; MC SE about 0.010). The tests pin these values.
   - Prefer Holm when n ≤ 5 and the SDs differ greatly.
3. **Within-block contrasts use Holm only** (max-t is not implemented for them). They ignore measurements of a treatment in blocks without control, and they weight blocks equally.
4. **No mixed model in Python.** statsmodels cannot fit group-specific residual variances (varIdent). The optional R script fills that gap for reviewers.
5. **The ICC is a crude moment estimator**, unreliable with fewer than 5 blocks.
6. **Robust z, gap statistic and Shapiro have almost no power at n ≤ 7.** A flag is an alert, not a test, and the absence of a flag means little.
7. **A plan hash proves content, not date.** Pre-specification can be demonstrated only with an external timestamp.

---

## 7. Plan file

The assistant writes the full plan. The fields are:
- `study`: title, author, date written, data seen and what;
- `estimand`;
- `response`: name, units, bounds and what they apply to, tolerance;
- `experimental_unit`;
- `block`;
- `groups`;
- `families`;
- `analysis`: method, adjustment, direction and justification, α, δ and justification, assay noise, relevant gap, power, seed, simulation sizes;
- `thresholds`;
- `exclusion_criteria`;
- `sensitivity_analyses`;
- `data_cleaning.label_map`;
- `planned_n`;
- `claims`.

Unknown keys are rejected, so a typo cannot silently fall back to a default. A complete example is the Cav3 plan in Appendix A (`plan_cav3_v3.yaml` in the study folder).

---

## Appendix A — Worked example: the Cav3.1 and Cav3.2 data (corrected, re-run with v3)

**History.**
- v1 ran Welch + Holm **two-sided** with no δ.
- v2 ran it **one-sided** (`greater`), after the v1 results had been seen.

**v3 configuration.** On 23 October 2026 the v1 configuration was recorded as a plan (`plan_cav3_v3.yaml`):
- `data_seen: true`;
- two-sided Welch + Holm, α = 0.05 per channel (family), no δ;
- bounds 0–100 applying to the mean, with a tolerance of 5;
- `Clevidipin → Clevidipine` in `data_cleaning.label_map`.

**v3 runs.**
- The primary run is labelled **PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)**.
- The v2 configuration was run as **SENSITIVITY (POST HOC): one_sided_greater_v2**.
- The primary numbers reproduce v2 run two-sided exactly; this is checked by the regression test.

### A.1 Findings, in order of importance

**1. The direction was changed to one-sided after the v1 results had been seen, and this changed two conclusions.**
- For Cav3.2, Dabigatran etexilate and Clevidipine have Holm-adjusted p = 0.057 two-sided (not significant) and 0.028 one-sided (significant).
- The two-sided analysis is the legitimate primary; the one-sided one is a post hoc sensitivity analysis.
- With v3's one-sided simultaneous bounds, Clevidipine's one-sided lower bound is +0.2 pp, so v2's "Holm significant but CI includes 0" warning was a sidedness artefact for Clevidipine.
- For Dabigatran (lower bound −1.1 pp) it is a genuine Holm-vs-Bonferroni disagreement.

**2. The activity pattern is almost a mirror image between channels. Verify the data provenance before interpreting it.**

| Compound | Cav3.1 Δ (pp) | Cav3.2 Δ (pp) |
|---|---|---|
| Aripiprazole | 86.9 | 0.7 |
| Dabigatran etexilate | 90.7 | 16.5 |
| Clevidipine | 56.7 | 66.9 |
| Revefenacin | 67.0 | 1.8 |
| Buparvaquone | 4.9 | 77.9 |
| Mestranol | 6.5 | 77.3 |
| Bempedoic acid | 3.3 | 75.9 |

- Five structurally unrelated drugs switch from about 70–90 % inhibition in one channel to about 0–7 % in the other, in opposite directions. This must be checked against swapped or mislabelled files, and against drug × channel combinations recorded on their own days (confounding).
- This is a data-provenance question that no p-value addresses.
- Between-channel differences were not tested, and a % difference at one concentration is not a potency ratio (Phase E).

**3. Independence is unverified.** No block information exists. Every p-value assumes that each cell is an independent experiment. Ask the collaborators for the recording date and session of every cell, then re-run with the long-format template.

**4. Recurrent single high values in otherwise inactive groups. Correction to v2's Appendix A: Cav3.2 Clevidipine is fragile.**
- Isolated values:
  - Cav3.1: Buparvaquone 23.1 (gap statistic p = 0.013) and Bempedoic acid 19.8 (p = 0.015). Mestranol 19.0 is not flagged.
  - Cav3.2: Revefenacin 23.3 (p = 0.009).
  - Vehicle maxima are 5.4 and 7.6.
- Row co-location: Buparvaquone 23.1, Mestranol 19.0 (Cav3.1) and Revefenacin 23.3 (Cav3.2) sit in the same spreadsheet row. The co-location check, which counts only *flagged* values, does not find a significant concentration (chance probability 0.87 for Cav3.1). Whether rows are sessions is unknown, so this remains a question for the collaborators.
- **Correction:** v2's Appendix A said conclusions were stable without flagged values. That was true only for the one-sided run. Under the two-sided primary, **Cav3.2 Clevidipine changes conclusion**: Holm p goes from 0.057 to 0.0005 without the 7.1 % cell. The Cav3.1 conclusions are stable.

**5. Clevidipine is dispersed in Cav3.1 and has an isolated non-responding cell in Cav3.2.**
- Cav3.2: four cells at 73–94 % and one at 7 %. The gap is 66 pp, yet the calibrated gap statistic gives only p = 0.049, an illustration of how little any data-driven check can do at n = 5.
- Cav3.1: range 30–81 %, with no gap (two clusters are not supported, p = 0.76).
- With a δ declared (e.g. 30 pp), the Cav3.2 gap would be flagged as "the mean is not a meaningful summary".
- A delivery problem (a lipophilic, labile ester) is a plausible hypothesis to check, not a conclusion.
- Cav3.2 simultaneous CI: −14 to 148 pp, i.e. uninformative.

**6. The pretests demonstrate their own weakness, and v2's Q–Q reading was over-interpreted.**
- Cav3.2 has a 133:1 variance ratio, yet Brown–Forsythe gives p = 0.40. A pretest gate would have chosen Dunnett, which makes Dabigatran non-significant (p = 0.41 two-sided).
- In v3, Dunnett is shown in the concordance table but marked not counted.
- **Correction:** v2's Appendix A cited "two residuals outside the 95 % Q–Q band" as evidence of heavy tails. That band is pointwise; under normality about 5 % of points fall outside it, and Cav3.1 had 3/46.
- The **simultaneous** envelope is the valid check. In Cav3.1 one residual (Buparvaquone 23.1) lies outside it: a global signal at 5 % that the most extreme value is more extreme than normal tails predict. Calibrated Shapiro is p = 0.99. In Cav3.2 nothing lies outside it.

**7. Method concordance, two-sided (correction).** For Cav3.2, Brunner–Munzel + Holm declares both Dabigatran (p = 0.032) and Clevidipine (p = 0.048) different from vehicle; Welch + Holm does not (0.057). Both conclusions therefore depend on the method. v2's Appendix A reported this only for Dabigatran (the one-sided result).

**8. No δ was defined**, so no compound can be called inactive. Family-level bounds ("no effect larger than X", two-sided simultaneous, pp):
- Cav3.1: Buparvaquone ≤ 16.3, Mestranol ≤ 17.8, Bempedoic acid ≤ 16.1.
- Cav3.2: Aripiprazole ≤ 8.4, Revefenacin ≤ 23.3, Dabigatran ≤ 37.6, Clevidipine ≤ 148.
- Any δ chosen now is post-unblinding and can enter only as a labelled post-hoc sensitivity analysis.

**9. Label inconsistency.** "Clevidipine" (Cav3.1) vs "Clevidipin" (Cav3.2) is detected (similarity 0.95). It is resolved by a documented `label_map` entry recorded in the manifest. The source files were not edited.

**10. Ceiling.** Aripiprazole and Dabigatran in Cav3.1 have medians of about 93–94 %, below the 95 % ceiling threshold, so no automatic flag is raised. They still cannot be ranked against each other at 10 µM.

### A.2 What can be stated now (PRIMARY, plan written after data were seen; two-sided Welch + Holm; independence assumed)

| | Differs from vehicle | No difference detected |
|---|---|---|
| **Cav3.1** | Aripiprazole, Dabigatran, Revefenacin, Clevidipine (imprecise: simultaneous CI 8.7–105) | Buparvaquone, Mestranol, Bempedoic acid |
| **Cav3.2** | Buparvaquone, Mestranol, Bempedoic acid | Aripiprazole, Revefenacin, Dabigatran (p = 0.057; method-dependent), Clevidipine (p = 0.057; method-dependent and fragile) |

All of this is conditional on findings 2 and 3 being resolved.

### A.3 Precision for the next experiment (two-sided, Holm first step, 80 % power; MDE in pp)

| n per group | Cav3.1, observed SD | Cav3.1, conservative SD | Cav3.2, observed SD | Cav3.2, conservative SD |
|---|---|---|---|---|
| 6 | 9–24 (Clevidipine 48) | 13–37 (Clevidipine 76) | 8–38 (Clevidipine 82) | 13–56 (Clevidipine 127) |
| 10 | 6–15 (30) | 9–24 (47) | 6–24 (51) | 9–35 (79) |
| 15 | 5–12 (23) | 7–18 (35) | 5–18 (38) | 7–26 (59) |

Plan with the conservative SD. For Clevidipine, more cells will not help: the variability itself must be solved (delivery/solubility) first.

### A.4 Recommended next steps, in order

1. Verify the provenance of the Cav3.1/Cav3.2 data (finding 2).
2. Obtain the recording date/session per cell. Re-collect or re-enter the data with the v3 template (`block = recording date`), then re-run.
3. For any new experiment, write the plan **before** the data (`vsctrl plan`), with a δ justified by pharmacology, and commit it.
4. Report the v3 PRIMARY run, with its label, as the main result. Report the one-sided run as a post hoc sensitivity analysis.
5. Run concentration–response for confirmed actives before any potency or selectivity claim.

---

## Appendix B — References

- Brunner E, Munzel U (2000). The nonparametric Behrens–Fisher problem. *Biom J* 42:17–25.
- Delacre M, Lakens D, Leys C (2017). Why psychologists should by default use Welch's t-test. *Int Rev Soc Psychol* 30:92–101.
- Iglewicz B, Hoaglin DC (1993). *How to Detect and Handle Outliers.* ASQC.
- Lakens D (2017). Equivalence tests. *Soc Psychol Personal Sci* 8:355–362.
- Lazic SE (2010). The problem of pseudoreplication in neuroscientific studies. *BMC Neurosci* 11:5.
- Neubert K, Brunner E (2007). A studentized permutation test for the non-parametric Behrens–Fisher problem. *Comput Stat Data Anal* 51:5192–5204.
- Rasch D, Kubinger KD, Moder K (2011). The two-sample t test: pre-testing its assumptions does not pay off. *Stat Papers* 52:219–231.
- Zimmerman DW (2004). A note on preliminary tests of equality of variances. *Br J Math Stat Psychol* 57:173–181.
