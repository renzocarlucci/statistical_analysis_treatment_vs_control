# Statistical pipeline guide: k − 1 treatments vs. one control

- **Tool:** `welch_vs_control.py` v2.0
- **Scope:** any continuous response in a one-factor design with one control (vehicle) group and k − 1 treated groups, with or without a grouping factor (day, batch, plate, culture, animal).
- **Date:** 22 October 2026

---

## 0. How to use this guide

Work through the phases in order: **A (before data) → B (data preparation) → C (run) → D (read outputs) → E (decide and report)**. Phase A is the part most often skipped, and nothing done in phases C–E can compensate for skipping it.

Section 2 answers the question *"which assumptions must be proven?"*. Section 3 explains why the pretest-driven flowchart was replaced. Appendix A applies the guide to the Cav3.1/Cav3.2 screening data as a worked example.

---

## 1. Five rules that govern everything else

1. **Decide the analysis before seeing the data.** Fix the method, family, δ, direction, α and exclusion rules first. A choice made after seeing results is part of the result and inflates the error rate, even when it feels principled.
2. **Assumptions are assessed, not proven.** No test proves an assumption. With n ≤ 7 per group, assumption tests cannot even reliably detect gross violations. Assumptions are justified by **design and prior knowledge**, then **described** with diagnostics.
3. **Diagnostics never choose the primary method.** They describe how adequate the model is and trigger **pre-specified sensitivity analyses**. If a sensitivity analysis disagrees with the primary, report both; never swap them.
4. **The experimental unit decides everything.** If the "n" are not independent, every p-value and CI in the output is wrong, whatever the diagnostics say.
5. **Absence of evidence is not evidence of absence.** A non-significant result is reported as *"no effect larger than X"*, using the upper limit of the simultaneous CI. It is never reported as *"inactive"* unless an equivalence criterion (δ) was pre-specified and met.

---

## 2. Which assumptions must hold, and how each is assessed

None of these can be *proven*. The table ranks them by **how much damage a violation does**, which is the reverse of the order in which most textbooks test them.

| # | Assumption | Needed by | Consequence if violated | How it is assessed | What to do |
|---|---|---|---|---|---|
| 1 | **Independence** of observations (each n is a separate experimental unit) | Every method in the script | **Severe.** SEs too small, p-values too small, false positives. Not detectable from the response values. | Design knowledge only: what is one n? Were several n recorded on the same day, batch or preparation? Block table and ICC, if block information exists. | Record a block ID for every measurement. Analyse with blocks (`--col-bloque`), or use a mixed model with ≥ 5 blocks. |
| 2 | **No confounding** between treatment and block/time (randomisation, interleaved controls) | Every method | **Severe.** The "treatment effect" includes a day or batch effect. No model can remove it. | Design table (`bloque_tabla`): does each treatment share blocks with the control? Recording order. | Measure the control in every block. Randomise the order. Blind the analysis where possible. |
| 3 | **Measurement validity**: the response measures what you think it measures. Time-matched vehicle, stable recording, consistent protocol. | Every method | **Severe and invisible.** Systematic bias. | QC criteria fixed in advance (seal, series resistance, leak, rundown, perfusion time). Protocol documentation. | Apply technical exclusion criteria **only**, and pre-specify them. |
| 4 | **The mean is a meaningful summary** (no bimodality, no mixture of responders and non-responders) | Welch, Dunnett, max-t | **Moderate to severe.** The mean describes no real cell, and the CI is very wide. | Raw-data plot. Gaps or clusters inside a group. | Investigate the cause (delivery, solubility, a subpopulation). Report the distribution, not only the mean. |
| 5 | **No heavy tails / outliers** that dominate a group | Welch, Dunnett (strongly); Brunner–Munzel (weakly) | **Moderate.** One value can move a group mean by 10+ points at n = 5. | Robust z flags (`outliers`). Calibrated Q–Q band. Sensitivity analysis without the flagged values. | Never delete a value for being extreme. Look for a technical cause. Report fragility. |
| 6 | **Approximate normality of each group mean's sampling distribution** | Welch, Dunnett, max-t | **Mild to moderate.** With skew, one-sided tests are the most affected. | Calibrated Shapiro on standardised residuals + **Q–Q band** (the band is more informative than the p-value). Concordance with Brunner–Munzel. | If the methods disagree, report the disagreement. Do not switch methods. |
| 7 | **Equal variances** | **Dunnett and classical ANOVA only.** Welch and Brunner–Munzel do **not** assume this. | **Severe for Dunnett** when n are small and unequal: CIs are falsely narrow for the dispersed groups. **None for Welch.** | Variance ratios (`varianzas`). Brown–Forsythe is reported but has little power. | Use Welch, which is why it is the default. Never use Dunnett with a max/min variance ratio > 4. |
| 8 | **Response bounds respected** (if the variable is theoretically bounded) | Only models built for bounded outcomes (not used by this script) | Ceiling or floor: truncated variance, so groups cannot be ranked. | `--rango`: ceiling/floor flags, out-of-range fraction. | Use lower concentrations or concentration–response curves. Never clip values. |
| 9 | **Random effects are normal and there are enough blocks** | Mixed models only | Variance components poorly estimated. | Number of blocks (< 5 is too few). | Fall back to block means or a fixed block effect. |

**Key point:** assumptions 1–4 are about **design and data provenance**. They cause the largest errors, and no statistical test checks them. Assumptions 6–7 are the ones the classical flowchart tests, and they are the least consequential for Welch.

---

## 3. Why the "homoscedasticity → normality → choose test" flowchart is replaced

| Step of the original flowchart | Problem | Replacement in this pipeline |
|---|---|---|
| Test homoscedasticity; if it "passes", test normality | A non-significant pretest proves nothing. With n = 5–7, Levene/Brown–Forsythe misses variance ratios of 100:1. Two-stage procedures distort α (Zimmerman 2004; Rasch et al. 2011). | Welch by default. It is valid with or without equal variances, so no gate is needed. |
| Normality of residuals of the whole dataset | Pooled raw residuals under unequal variances look non-normal even when every group is normal. Residuals standardised by group SD look *too* normal (they are bounded by construction). | Standardised residuals + **calibrated** p-value and Q–Q band, simulated with the same n. Descriptive only. |
| Non-normal and homoscedastic → Mann–Whitney / Kruskal–Wallis | These test a different hypothesis (stochastic dominance, not means). Kruskal–Wallis is omnibus, not vs-control. Mann–Whitney is invalid under unequal variances. | Brunner–Munzel + Holm as a **pre-declared sensitivity** analysis (or as primary if pre-specified for ordinal data). |
| Kruskal–Wallis followed by Dunnett | Incoherent: a rank omnibus followed by a parametric equal-variance procedure. Dunnett reintroduces the assumptions that were abandoned, and the gate costs power. | Steel's test (rank-based Dunnett) or Brunner–Munzel + Holm. |
| Heteroscedastic → transform → retest, until a test passes | A transformation chosen because it passes a test on the same data is a hidden multiple comparison, and it changes the estimand. | A transformation is allowed only if it is pre-specified from the measurement model or from historical data (`relacion_media_var` helps plan it for the **next** study). |
| Heteroscedastic and normal → "robust statistics" | This is mislabelled: unequal variances with normal data is exactly what Welch solves. Robust methods target outliers. | Welch. Robust methods (trimmed means, Yuen) only as pre-declared sensitivity analyses. |
| Non-normal → redefine residuals (studentised, …) and retest until normal | **Not acceptable.** Changing the definition of the check until it passes makes the check meaningless. | The residual definition follows from the model. It is never tuned. |
| *(missing)* Independence | The most important assumption is absent from the flowchart. | Phase A2 and the block analysis. |

If a reviewer insists on a decision tree, the only defensible version makes its decisions on **independent historical or pilot data** from the same assay, never on the data being analysed.

---

## 4. The pipeline, step by step

### Phase A — Before data collection (design and pre-specification)

**A1. Estimand and protocol.** Write the estimand in one sentence:
> Δᵢ = mean response under treatment i minus mean response under time-matched vehicle, in [system], measured with [protocol], in recordings that pass [QC].

The protocol (for patch clamp, for example: holding potential, test pulse, frequency, perfusion time) is part of the estimand. Results under a different protocol answer a different question.

**A2. Experimental unit.** Decide what one n is, and what could make two n's correlated (same day, transfection, passage, plate, animal, solution batch). Record a block ID for **every** measurement, even if you plan not to use it.

**A3. Allocation.**
- Measure the control in every block.
- Spread every treatment over ≥ 3 blocks, ideally ≥ 5.
- Randomise the recording order within a block.
- Code the solutions so that the person analysing traces is blind to treatment.

**A4. Hypothesis family and decision rule.** Fix all of these:

| Item | Choice | Default / guidance |
|---|---|---|
| Family | the k − 1 treatment-vs-control comparisons | Treatment-vs-treatment comparisons are a separate family, declared separately |
| Primary method | `--metodo welch` | Change only with a written reason |
| Multiplicity | `--ajuste holm` or `maxt` | `maxt` if family-level CI claims ("no effect > X") matter |
| Direction | `--direccion ambas` | One-sided only if the opposite effect would never be reported (not "is not expected") |
| α | 0.05 | Per family (one family per channel/system) |
| δ (smallest effect of interest) | `--delta` | Larger of (a) the biological/pharmacological threshold and (b) about 2 × vehicle SD. Write down the justification. |

**A5. Exclusion rules.** List technical QC criteria with numeric thresholds. Statistical outliers are **never** an exclusion criterion.

**A6. Sample size.**
- Use the `precision` sheet from a pilot or a previous run.
- Plan with the conservative SD (`DE_tipo = cons`).
- To test against δ, the true effect must be about δ + MDE.
- If there is clustering, multiply n by the design effect. **Increase the number of blocks, not the number of measurements per block.**

**A7. Write the plan down** (template in §7) and date it. If possible, deposit it somewhere time-stamped (OSF, institutional repository, or an e-mail to a collaborator).

### Phase B — Data preparation

1. **Wide format** (one column per group) only if there is no block information. Otherwise use **long format**: columns `grupo`, `valor`, `dia`/`bloque`.
2. Group names must be **identical across files and experiments** (for example, "Clevidipine" ≠ "Clevidipin").
3. Never edit values by hand. Never clip negative values to 0. Never replace values. Exclusions follow the A5 rules and are logged in a separate column or sheet with the reason.
4. Keep the raw input file read-only. The script records its SHA-256 hash, which proves which file was analysed.

### Phase C — Run

Standard command (fill in your pre-specified values):

```
python welch_vs_control.py data.xlsx --rango 0 100 --delta <δ> --direccion ambas
```

With block information:

```
python welch_vs_control.py data_long.xlsx --formato largo --col-grupo grupo \
       --col-valor valor --col-bloque dia --rango 0 100 --delta <δ>
```

- One run per family (for example, one per channel).
- Save the console output to a log file.
- Use one output folder per run (`--outdir`).
- **Do not re-run with different options in search of a better result.** Any extra run is a sensitivity analysis and must be labelled as such.

### Phase D — Reading the outputs (in this order)

| Order | Where | Question to answer | Red flag |
|---|---|---|---|
| D1 | `advertencias` sheet / end of log | What does the script already know is wrong? | Any warning about confounding, method dependence, fragility, or a one-sided test |
| D2 | `bloque_tabla`, `bloque_global` | Is the design analysable? | Treatment never measured on a day with control; < 5 blocks; design effect > 1.5 |
| D3 | `*_datos_crudos.png` | Does the mean describe each group? | Gaps or clusters (bimodality); one point far from the rest; points coloured by one block sitting apart |
| D4 | `rango` | Ceiling/floor? Values outside the theoretical bounds? | Treated median at a bound means the group can't be ranked |
| D5 | `outliers` | Which values are extreme, and do they share a block? | Several flagged values from the same block or row |
| D6 | `varianzas`, `*_residuos.png` | How unequal are the variances? | Max/min ratio > 4 means Dunnett results are not usable (Welch is fine) |
| D7 | `normalidad`, `*_qq_calibrado.png` | Are the tails heavier than normal? | Points outside the grey band, **even if p_calibrado is high** |
| D8 | `comparaciones`, `*_estimaciones.png` | Primary result: Δ, individual and simultaneous CIs, classification | Simultaneous CI spanning tens of points means the estimate is uninformative |
| D9 | `concordancia` | Does the conclusion depend on the method? | `concordante = False` |
| D10 | `sensib_outliers` | Does the conclusion depend on a few values? | `cambia_conclusion = True` |
| D11 | `comparaciones_medias_bloque` | Does it survive when the block is the unit? | A different classification means the result depends on assuming independence |
| D12 | `precision`, `*_precision.png` | What could this design detect? What n is needed next time? | MDE at the current n larger than δ |

### Phase E — Decide and report

**Classification (requires δ):**

| Label | Meaning | How to write it |
|---|---|---|
| RELEVANTE | Evidence that \|Δ\| > δ (familywise) | "X reduced the response by Δ (95% CI a–b); the effect exceeds the pre-specified threshold δ." |
| DISTINTO; RELEVANCIA NO ESTABLECIDA | Δ ≠ 0, but not shown to exceed δ | "X differed from vehicle (Δ, CI), but the data cannot establish that the effect exceeds δ." |
| DISTINTO PERO DESPRECIABLE | Δ ≠ 0, CI entirely below δ | "A small effect, below the relevance threshold." |
| DESPRECIABLE | Simultaneous CI inside ±δ | "No effect larger than δ (equivalence at the family level)." |
| INCONCLUSO | CI includes both 0 and δ | "The data are compatible with no effect and with a relevant effect; more data are needed." **Never write "inactive".** |
| SIN DIFERENCIA DETECTADA (no δ) | Not significant | "No effect larger than [efecto_max_compatible] was detected." |

**Always report:**
- n of measurements **and** n of blocks per group;
- the protocol;
- the method, multiplicity procedure and direction, with a statement that they were pre-specified (or honestly, that they were not);
- individual and simultaneous CIs;
- every warning that affects interpretation;
- the sensitivity analyses, including the ones that agree.

**Never claim from single-concentration data:**
- potency (IC₅₀) or potency ranking;
- selectivity between two systems;
- clinical relevance, unless the concentration tested is compared with free (unbound) plasma or tissue exposure.

### Phase F — Troubleshooting

| Situation | Action |
|---|---|
| Method concordance fails for a treatment | Keep the primary. Report: "conclusion for X depends on the analysis method". Treat it as fragile. |
| Sensitivity without flagged values changes a conclusion | Look for a technical cause in that cell's record. If none is found, keep the value and report the fragility. |
| Holm significant but simultaneous CI (Bonferroni) includes 0 / δ | Expected occasionally (Holm is more powerful than Bonferroni). Report both, or pre-specify `--ajuste maxt` next time. |
| A group is bimodal | The mean is not a summary of that group. Report its individual values. Investigate drug delivery, solubility or cell subpopulations. |
| Variance ratio > 4 | Nothing to do if Welch is primary. Do not transform post hoc. |
| Q–Q points outside the band | Tails heavier than normal. Check concordance and sensitivity. If they are stable, report as is. |
| Ceiling/floor | The group cannot be graded at this concentration. Plan concentration–response. |
| No block information exists | State it explicitly: "independence of measurements was assumed and could not be verified". |
| Treatment confounded with block | No analysis fixes it. Treat the data as pilot data and redesign. |
| INCONCLUSIVE results | Increase **independent** units (blocks). Use the `precision` sheet. |

---

## 5. Flag reference

| Flag | Purpose | When to use |
|---|---|---|
| `--metodo welch` / `student` / `bm` / `auto` | Primary method | Always `welch` unless pre-specified otherwise. Never use `auto` as primary (it is a two-stage procedure). |
| `--ajuste holm` / `maxt` | Multiplicity for Welch | `maxt`: decisions agree with the simultaneous CIs, and the CIs are narrower. Approximate at small n. |
| `--delta` | Smallest effect of interest | Always, for screening. Fix it before seeing the data. |
| `--direccion ambas` / `mayor` / `menor` | Two- or one-sided tests | `ambas` unless an effect in the opposite direction would never be reported |
| `--rango MIN MAX` | Theoretical bounds of the response | Bounded variables (%, fractions). Give the **theoretical** bounds, never the observed ones. |
| `--formato largo --col-bloque` | Clustering analysis | Whenever block information exists |
| `--alpha` | Familywise α | 0.05 unless pre-specified otherwise |
| `--alpha-diag` | Threshold used only by `--metodo auto` | Ignore |
| `--z-outlier` | Robust-z flag threshold (3.5) | Leave at the default |
| `--potencia` | Target power for the precision sheet | 0.80–0.90 |
| `--n-sim`, `--n-sim-normalidad`, `--semilla` | Simulation size and seed | Keep the seed fixed for reproducibility |
| `--sin-concordancia` | Skip the alternative methods | Only for large datasets where speed matters |

---

## 6. Known limitations of v2.0

1. **One-sided tests are paired with two-sided intervals.** With `--direccion mayor` or `menor`, the p-values are one-sided but the simultaneous CIs are two-sided. As a result, the script can warn "Holm significant but CI includes 0" when the one-sided bound actually excludes 0. One-sided simultaneous bounds should be added. Until then, prefer `--direccion ambas`.
2. **The mixed model is not implemented in Python.** Use the R snippet in the script header (`nlme::lme` with `varIdent` + `emmeans`) when there are ≥ 5 blocks.
3. **Max-t is approximate.** It treats the observed SDs as true. With n = 5 they are uncertain.
4. **The ICC is a crude moment estimator.** It is unreliable with fewer than 5 blocks.
5. **The robust z is unstable at n ≤ 7.** A tight group gives a tiny MAD and inflated z values. A flag is an alert, not a test.

---

## 7. Pre-registration template

```
Title / study:
Date plan written:                 Data seen before this date? (Y/N; if Y, what)
Response variable and units:       Theoretical bounds:
Protocol (defines the estimand):
Experimental unit:                 Block variable(s) recorded:
Allocation: control in every block (Y/N); randomised order (Y/N); blinded analysis (Y/N)
Groups (control first):
Family: k−1 = __ comparisons vs control, per [channel/system]
Primary method: Welch t vs control       Multiplicity: Holm / max-t
Direction: two-sided / one-sided (justify)      α = 0.05
δ = __ units; justification (biology): __ ; (assay noise, vehicle SD = __): __
Technical exclusion criteria (with thresholds):
Sensitivity analyses: (a) without flagged values; (b) Brunner–Munzel + Holm;
   (c) block means; (d) Dunnett, for concordance only
Planned n per group / blocks: __ ; basis (precision sheet, SD used):
What will be claimed for each classification: (see §4 Phase E)
```

---

## Appendix A — Worked example: review of the Cav3.1 and Cav3.2 v2 runs

**Configuration found in both v2 runs** (from the `metodo` sheet): Welch + Holm, `--direccion mayor` (one-sided), `--rango 0 100`, no δ, wide format with no block information. The v1 runs used the same method, **two-sided**.

### A.1 Findings, in order of importance

**1. The test direction was changed to one-sided after the v1 results had been seen, and this changed two conclusions.**
For Cav3.2, Dabigatran etexilate and Clevidipine had Holm-adjusted p = 0.057 (two-sided, v1, not significant). They became p = 0.028 (one-sided, v2, significant). A direction chosen after seeing the data is a post hoc choice: the **v1 two-sided analysis is the legitimate primary**, and v2 is a sensitivity analysis. Cav3.1 conclusions do not change. The script's warning that Holm and the Bonferroni CI disagree for these two drugs is partly caused by limitation 6.1 (one-sided test, two-sided CI).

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

Five of the seven compounds go from roughly 70–90% inhibition in one channel to roughly 0–7% in the other, in opposite directions. Clevidipine is the only clear inhibitor in both.

Strong opposite subtype preference for five structurally unrelated drugs is unusual enough that it must be checked before it is interpreted:
- whether the spreadsheet columns or files were swapped or mislabelled;
- whether each drug × channel combination was recorded on its own day(s), which would confound drug with recording day.

This is a data-provenance question, not a statistical one, and no p-value addresses it. Even if the data are confirmed, a single concentration cannot establish selectivity.

**3. Independence is unverified.** No block information exists, so every p-value assumes that each cell is an independent experiment. This remains the most influential untested assumption. Ask the collaborators for the recording date of every cell.

**4. Recurrent single high values in otherwise inactive groups.**
- Cav3.1: Buparvaquone 23.1, Mestranol 19.0, Bempedoic acid 19.8.
- Cav3.2: Revefenacin 23.3, Aripiprazole 10.0.
- Vehicle maxima: 5.4 (Cav3.1) and 7.6 (Cav3.2).

In the spreadsheet, Buparvaquone 23.1 and Mestranol 19.0 (Cav3.1) and Revefenacin 23.3 (Cav3.2) all sit in the same row. If rows correspond to recording sessions, this points to one session with extra rundown and no matching vehicle cell. Ask the collaborators. Conclusions are stable without these values (no `cambia_conclusion`), but they widen the "no effect larger than X" bounds.

**5. Clevidipine is bimodal or widely dispersed in both channels.**
- Cav3.2: four cells at 73–94% and one at 7%.
- Cav3.1: range 30–81%.

Its mean is a poor summary in both channels. A delivery problem (a lipophilic, labile ester that may adsorb to tubing or precipitate) is a plausible hypothesis to check, not a conclusion. Cav3.2 simultaneous CI: −14 to 148 pp, i.e. uninformative.

**6. The pretests demonstrate their own weakness.**
- Cav3.2 has a 133:1 variance ratio, yet Brown–Forsythe gives p = 0.40 ("passes").
- Cav3.1: calibrated Shapiro p = 0.994, yet the two highest standardised residuals lie outside the 95% Q–Q band (the single high values from finding 4).

A gate based on these tests would have chosen Dunnett for Cav3.2. Dunnett makes Dabigatran non-significant (p = 0.21), purely because the pooled variance is inflated by Clevidipine.

**7. No δ was defined**, so no compound can be called inactive. Family-level upper bounds for the non-significant compounds:
- Cav3.1: Buparvaquone ≤ 16.3, Mestranol ≤ 17.8, Bempedoic acid ≤ 16.1 pp.
- Cav3.2: Aripiprazole ≤ 8.4, Revefenacin ≤ 23.3 pp.

Any δ chosen now is post-unblinding and must be declared as such.

**8. Label inconsistency:** "Clevidipine" (Cav3.1) vs "Clevidipin" (Cav3.2). Fix this before any joint analysis.

**9. Ceiling:** Aripiprazole and Dabigatran in Cav3.1 have medians of about 93–94%. They cannot be ranked against each other at 10 µM.

### A.2 What can be stated now (two-sided Welch + Holm, v1; independence assumed)

| | Differs from vehicle | Not established | No difference detected |
|---|---|---|---|
| **Cav3.1** | Aripiprazole, Dabigatran, Revefenacin, Clevidipine (imprecise: simultaneous CI 9–105) | — | Buparvaquone, Mestranol, Bempedoic acid |
| **Cav3.2** | Buparvaquone, Mestranol, Bempedoic acid | Dabigatran, Clevidipine (Holm p = 0.057; Clevidipine bimodal) | Aripiprazole, Revefenacin |

All of this is conditional on findings 2 and 3 being resolved.

### A.3 Precision for the next experiment (from the `precision` sheet; observed SD, one-sided, 80% power)

| n per group | Typical MDE, well-behaved groups | Clevidipine |
|---|---|---|
| 6 | 8–20 pp (Cav3.1); 8–33 pp (Cav3.2) | 42 (Cav3.1); 70 (Cav3.2) |
| 10 | 6–14 pp; 5–22 pp | 27; 45 |
| 15 | 5–11 pp; 4–17 pp | 21; 35 |

For Clevidipine, more cells will not help. The variability itself has to be solved (delivery/solubility) before adding n is useful.

### A.4 Recommended next steps, in order

1. Verify the provenance of the Cav3.1/Cav3.2 data (finding 2).
2. Obtain recording dates per cell, then re-run in long format with `--col-bloque`.
3. Fix δ with an external justification and declare when it was fixed.
4. Report v1 (two-sided) as primary, and v2 as a one-sided sensitivity analysis, labelled post hoc.
5. Run concentration–response for confirmed actives before making any potency or selectivity claim.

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
