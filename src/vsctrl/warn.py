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

Every code has one fixed category: CODES[code] = (category, description).
The reports group warnings by category, in the order of CATEGORIES:
  conclusion   the warning can change what the run concludes
  assumption   an assumption of the analysis, or the quality of the data
  context      how the design, the plan or the error control frame the results
"""

from __future__ import annotations

from dataclasses import dataclass

PREFIXES = ("PLAN_", "VALIDATE_", "LABEL_", "ALPHA_", "DIAG_", "INFER_", "SENS_", "BLOCK_", "PREC_", "METHOD_")

# category -> display heading, in display order
CATEGORIES: dict[str, str] = {
    "conclusion": "Affects a conclusion",
    "assumption": "Assumptions and data quality",
    "context": "Design and context",
}

# code -> (category, description)
CODES: dict[str, tuple[str, str]] = {
    # plan.validate_plan
    "PLAN_DELTA_BELOW_DRIFT": ("context", "δ is not larger than the declared between-session SD of the vehicle mean."),
    "PLAN_DUNNETT_EQUAL_VARIANCES": ("assumption", "The primary method is Dunnett, which assumes equal variances."),
    "PLAN_DELTA_NOT_FOR_BM": ("context", "δ is declared but the primary method is Brunner–Munzel (p̂ scale)."),
    "PLAN_NO_DELTA": ("context", "The plan declares no δ (superseded in run outputs by the family-level INFER_NO_DELTA)."),
    "PLAN_SIMILAR_GROUP_NAMES": ("context", "Two plan group names are very similar."),
    # validate.validate_data
    "VALIDATE_REASON_NOT_EXCLUDED": ("assumption", "Rows have an exclusion_reason but excluded = N; they were kept."),
    "VALIDATE_BLOCKS_NO_CONTROL": ("context", "Some blocks in the data contain no control measurement."),
    "VALIDATE_CONFOUNDED": ("conclusion", "A treatment never shares a block with the control in the data."),
    "VALIDATE_FEW_SHARED_BLOCKS": ("context", "A treatment shares fewer than 3 blocks with the control in the data."),
    "VALIDATE_DATES_BEFORE_PLAN": ("context", "Measurements predate the plan, yet the plan says the data were not seen."),
    # families: label consistency
    "LABEL_MISMATCH_RESOLVED": ("context", "A label mismatch between sources was resolved by data_cleaning.label_map."),
    "LABEL_MISMATCH": ("conclusion", "An unresolved label mismatch between sources."),
    # families: α across families
    "ALPHA_ACROSS_FAMILIES": ("context", "α is Bonferroni-split across families."),
    "ALPHA_PER_FAMILY": ("context", "α is per family: the error rate across families is not controlled."),
    "ALPHA_BETWEEN_FAMILIES_NOT_TESTED": ("context", "Several families: between-family comparisons were not tested."),
    # diagnostics
    "DIAG_SMALL_N": ("assumption", "Some group has n < 5."),
    "DIAG_NORMALITY_DOUBTFUL": ("assumption", "Calibrated Shapiro p < 0.05."),
    "DIAG_QQ_ENVELOPE": ("assumption", "Standardized residuals outside the simultaneous Q–Q envelope."),
    "DIAG_ROBUST_Z_FLAGGED": ("assumption", "Values flagged by robust z (not excluded)."),
    "DIAG_OUT_OF_RANGE": ("assumption", "Values outside the declared response bounds (beyond the tolerance)."),
    "DIAG_CEILING": ("assumption", "Ceiling effect in a treatment (not shared with the control)."),
    "DIAG_FLOOR": ("assumption", "Floor effect in a treatment (not shared with the control)."),
    "DIAG_GAP_MEAN_NOT_MEANINGFUL": ("assumption", "A gap splits a group into clusters or exceeds the relevant gap."),
    "DIAG_GAP_SINGLE_VALUE": ("assumption", "A calibrated gap isolates a single value."),
    "DIAG_COLOCATION": ("assumption", "Flagged values co-locate in one block or spreadsheet row beyond chance."),
    # inference
    "INFER_HOLM_BOUND_ZERO": ("conclusion", "Holm declares significance but the Bonferroni simultaneous bound includes 0."),
    "INFER_HOLM_BOUND_DELTA": ("conclusion", "Holm declares 'effect > δ' but the simultaneous bound does not exceed δ."),
    "INFER_BM_P_MIN_UNATTAINABLE": ("assumption", "Brunner–Munzel: some permutation p cannot reach significance after Holm."),
    "INFER_ONE_SIDED": ("context", "One-sided tests and bounds."),
    "INFER_NO_DELTA": ("context", "No δ: 'inactive' and 'inconclusive' cannot be told apart."),
    # primary method and concordance
    "METHOD_DUNNETT_VARIANCE_RATIO": ("assumption", "Primary Dunnett with a variance ratio above the invalidity threshold."),
    "METHOD_DISCORDANT": ("conclusion", "The conclusion for H0: Δ = 0 depends on the method."),
    # built-in sensitivity analyses
    "SENS_FLAGGED_KEPT_ALL": ("assumption", "Without flagged values a group would keep n < 3 or zero variance; all kept."),
    "SENS_FLAGGED_CHANGES": ("conclusion", "The conclusion changes without the flagged values."),
    "SENS_EXCLUDED_CHANGES": ("conclusion", "The conclusion changes when technically excluded rows are included."),
    # blocks
    "BLOCK_CONFOUNDED": ("conclusion", "A treatment was never measured in a block with the control."),
    "BLOCK_FEW_SHARED": ("context", "A treatment shares fewer than 3 blocks with the control."),
    "BLOCK_NO_CONTROL": ("context", "Some blocks contain no control measurement."),
    "BLOCK_FEW_BLOCKS": ("context", "Fewer than 5 blocks: the ICC is poorly estimated."),
    "BLOCK_DESIGN_EFFECT": ("context", "Design effect > 1.5: the per-measurement analysis is anticonservative."),
    "BLOCK_WITHIN_CHANGES": ("conclusion", "With the block as experimental unit the conclusion changes."),
    "BLOCK_WITHIN_NOT_POSSIBLE": ("context", "No treatment shares ≥ 3 blocks with the control."),
    "BLOCK_NONE": ("context", "No block information: independence assumed, not verified."),
}

# Run-level code -> family-level code that reports the same condition after the
# analysis. families.run drops the run-level warning only when the superseding
# code was emitted for the same family (PLAN_NO_DELTA: in any family), so a
# condition is never lost. `vsctrl validate` still shows the run-level ones.
SUPERSEDED_BY: dict[str, str] = {
    "VALIDATE_BLOCKS_NO_CONTROL": "BLOCK_NO_CONTROL",
    "VALIDATE_CONFOUNDED": "BLOCK_CONFOUNDED",
    "VALIDATE_FEW_SHARED_BLOCKS": "BLOCK_FEW_SHARED",
    "PLAN_NO_DELTA": "INFER_NO_DELTA",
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

    @property
    def category(self) -> str:
        """The code's fixed category (a key of CATEGORIES)."""
        return CODES[self.code][0]


def drop_superseded(run_level: list, emitted: list) -> list:
    """run_level without the warnings that SUPERSEDED_BY lets a family-level
    warning replace. emitted: (family name, RunWarning) for every family-level
    warning of the run. A run-level warning is dropped only if its superseding
    code was emitted for the same family and the same treatments; PLAN_NO_DELTA
    only needs INFER_NO_DELTA in any family. Order is kept."""
    def superseded(w):
        new = SUPERSEDED_BY.get(w.code)
        if new is None:
            return False
        if w.code == "PLAN_NO_DELTA":
            return any(x.code == new for _, x in emitted)
        return any(x.code == new and fam == w.family and x.treatments == w.treatments for fam, x in emitted)
    return [w for w in run_level if not superseded(w)]
