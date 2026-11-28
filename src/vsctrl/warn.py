"""Structured run warnings.

Every warning a run produces is a RunWarning: a code from CODES plus the
message text that the reports print. Code selects a warning (tests, filters);
the message is what a reader sees, and it is part of the golden snapshots.

Codes are UPPER_SNAKE, prefixed by origin:
  PLAN_      plan.validate_plan          VALIDATE_  validate.validate_data
  LABEL_     label consistency (families) ALPHA_    α across families (families)
  DIAG_      diagnostics                 INFER_     inference decisions and bounds
  SENS_      built-in sensitivity runs   BLOCK_     block design and contrasts
  PREC_      precision                   METHOD_    primary method and concordance
"""

from __future__ import annotations

from dataclasses import dataclass

PREFIXES = ("PLAN_", "VALIDATE_", "LABEL_", "ALPHA_", "DIAG_", "INFER_", "SENS_", "BLOCK_", "PREC_", "METHOD_")

CODES: dict[str, str] = {
    # plan.validate_plan
    "PLAN_DELTA_BELOW_DRIFT": "δ is not larger than the declared between-session SD of the vehicle mean.",
    "PLAN_DUNNETT_EQUAL_VARIANCES": "The primary method is Dunnett, which assumes equal variances.",
    "PLAN_DELTA_NOT_FOR_BM": "δ is declared but the primary method is Brunner–Munzel (p̂ scale).",
    "PLAN_NO_DELTA": "The plan declares no δ (dropped from run outputs; the family-level INFER_NO_DELTA replaces it).",
    "PLAN_SIMILAR_GROUP_NAMES": "Two plan group names are very similar.",
    # validate.validate_data
    "VALIDATE_REASON_NOT_EXCLUDED": "Rows have an exclusion_reason but excluded = N; they were kept.",
    "VALIDATE_BLOCKS_NO_CONTROL": "Some blocks in the data contain no control measurement.",
    "VALIDATE_CONFOUNDED": "A treatment never shares a block with the control in the data.",
    "VALIDATE_FEW_SHARED_BLOCKS": "A treatment shares fewer than 3 blocks with the control in the data.",
    "VALIDATE_DATES_BEFORE_PLAN": "Measurements predate the plan, yet the plan says the data were not seen.",
    # families: label consistency
    "LABEL_MISMATCH_RESOLVED": "A label mismatch between sources was resolved by data_cleaning.label_map.",
    "LABEL_MISMATCH": "An unresolved label mismatch between sources.",
    # families: α across families
    "ALPHA_ACROSS_FAMILIES": "α is Bonferroni-split across families.",
    "ALPHA_PER_FAMILY": "α is per family: the error rate across families is not controlled.",
    "ALPHA_BETWEEN_FAMILIES_NOT_TESTED": "Several families: between-family comparisons were not tested.",
    # diagnostics
    "DIAG_SMALL_N": "Some group has n < 5.",
    "DIAG_NORMALITY_DOUBTFUL": "Calibrated Shapiro p < 0.05.",
    "DIAG_QQ_ENVELOPE": "Standardized residuals outside the simultaneous Q–Q envelope.",
    "DIAG_ROBUST_Z_FLAGGED": "Values flagged by robust z (not excluded).",
    "DIAG_OUT_OF_RANGE": "Values outside the declared response bounds (beyond the tolerance).",
    "DIAG_CEILING": "Ceiling effect in a treatment (not shared with the control).",
    "DIAG_FLOOR": "Floor effect in a treatment (not shared with the control).",
    "DIAG_GAP_MEAN_NOT_MEANINGFUL": "A gap splits a group into clusters or exceeds the relevant gap.",
    "DIAG_GAP_SINGLE_VALUE": "A calibrated gap isolates a single value.",
    "DIAG_COLOCATION": "Flagged values co-locate in one block or spreadsheet row beyond chance.",
    # inference
    "INFER_HOLM_BOUND_ZERO": "Holm declares significance but the Bonferroni simultaneous bound includes 0.",
    "INFER_HOLM_BOUND_DELTA": "Holm declares 'effect > δ' but the simultaneous bound does not exceed δ.",
    "INFER_BM_P_MIN_UNATTAINABLE": "Brunner–Munzel: some permutation p cannot reach significance after Holm.",
    "INFER_ONE_SIDED": "One-sided tests and bounds.",
    "INFER_NO_DELTA": "No δ: 'inactive' and 'inconclusive' cannot be told apart.",
    # primary method and concordance
    "METHOD_DUNNETT_VARIANCE_RATIO": "Primary Dunnett with a variance ratio above the invalidity threshold.",
    "METHOD_DISCORDANT": "The conclusion for H0: Δ = 0 depends on the method.",
    # built-in sensitivity analyses
    "SENS_FLAGGED_KEPT_ALL": "Without flagged values a group would keep n < 3 or zero variance; all kept.",
    "SENS_FLAGGED_CHANGES": "The conclusion changes without the flagged values.",
    "SENS_EXCLUDED_CHANGES": "The conclusion changes when technically excluded rows are included.",
    # blocks
    "BLOCK_CONFOUNDED": "A treatment was never measured in a block with the control.",
    "BLOCK_FEW_SHARED": "A treatment shares fewer than 3 blocks with the control.",
    "BLOCK_NO_CONTROL": "Some blocks contain no control measurement.",
    "BLOCK_FEW_BLOCKS": "Fewer than 5 blocks: the ICC is poorly estimated.",
    "BLOCK_DESIGN_EFFECT": "Design effect > 1.5: the per-measurement analysis is anticonservative.",
    "BLOCK_WITHIN_CHANGES": "With the block as experimental unit the conclusion changes.",
    "BLOCK_WITHIN_NOT_POSSIBLE": "No treatment shares ≥ 3 blocks with the control.",
    "BLOCK_NONE": "No block information: independence assumed, not verified.",
}


@dataclass(frozen=True)
class RunWarning:
    code: str
    message: str
    family: str | None = None
    treatments: tuple[str, ...] = ()

    def __post_init__(self):
        if self.code not in CODES:
            raise ValueError(f"Unknown warning code {self.code!r}: add it to vsctrl.warn.CODES.")
