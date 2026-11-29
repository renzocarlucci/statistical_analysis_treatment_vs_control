"""Analysis of one family: the v2 'main' logic, driven by an effective plan."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

from . import blocks as B
from . import diagnostics as D
from . import inference as I
from .io import FamilyData, to_family
from .precision import precision
from .rng import Streams
from .warn import RunWarning


@dataclass
class FamilyResult:
    name: str | None
    control: str
    method_name: str
    cfg: I.InferenceConfig
    fam: FamilyData
    primary: pd.DataFrame
    tables: dict = field(default_factory=dict)     # sheet name -> DataFrame
    globals: dict = field(default_factory=dict)    # scalar summaries
    warnings: list[RunWarning] = field(default_factory=list)
    extras: list = field(default_factory=list)
    plot_data: dict = field(default_factory=dict)


def inference_config(eff: dict) -> I.InferenceConfig:
    a = eff["analysis"]
    return I.InferenceConfig(alpha=a["alpha"], direction=a["direction"], adjustment=a["adjustment"],
                             delta=a["delta"], n_sim_maxt=a["n_sim"]["maxt"],
                             n_perm_mc=a["n_sim"]["permutation_mc"])


# ---------------------------------------------------------------------------
# Steps. Each step takes explicit inputs and returns (result, warnings, extras),
# with warnings and extras in emission order. Steps never share or mutate a
# common list; analyze_family concatenates them in step order. Random streams
# are passed in by the caller, so stream names are fixed at the call site.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Diagnosis:
    desc: pd.DataFrame
    outl: pd.DataFrame
    masks: dict                     # group -> robust-z flag mask
    rng_tab: pd.DataFrame | None
    out_masks: dict                 # group -> out-of-range mask
    var_tab: pd.DataFrame
    var_glob: dict
    mv: dict
    norm_tab: pd.DataFrame
    norm_glob: dict
    qq: object
    gap_tab: pd.DataFrame


def diagnose(fam: FamilyData, analysis: dict, thresholds: dict, response: dict,
             normality_rng: np.random.Generator) -> tuple[Diagnosis, list[RunWarning], list[str]]:
    """Descriptives, outliers, range, small n, variances, mean–variance,
    normality (+ Q–Q envelope) and gaps. D.gaps gets the raw seed
    analysis["seed"] (known exception, CLAUDE.md invariant 3)."""
    a, th, resp = analysis, thresholds, response
    groups, ctrl = fam.groups, fam.control
    warnings, extras = [], []

    desc = D.descriptives(groups)
    outl, masks = D.flag_outliers(fam, th["robust_z"])
    rng_tab, out_masks = None, {}
    bnd = resp["bounds"]
    if bnd["lower"] is not None:
        rng_tab, out_masks = D.check_range(groups, ctrl, bnd["lower"], bnd["upper"], bnd["applies_to"],
                                           resp["out_of_range_tolerance"], th["ceiling_floor_fraction"],
                                           warnings)
    if min(len(x) for x in groups.values()) < 5:
        warnings.append(RunWarning("DIAG_SMALL_N",
                                   "Some group has n < 5: diagnostics are almost blind and only very large effects "
                                   "are detectable."))
    var_tab, var_glob = D.variances(groups, ctrl)
    mv = D.mean_variance_relation(groups)
    norm_tab, norm_glob, qq = D.normality(groups, a["n_sim"]["normality"], normality_rng)
    n_env = norm_glob["n_outside_simultaneous_envelope"]
    if norm_glob["p_calibrated"] < 0.05:
        warnings.append(RunWarning("DIAG_NORMALITY_DOUBTFUL",
                                   f"Normality doubtful (calibrated Shapiro p = {norm_glob['p_calibrated']:.3g}). Look at "
                                   "the Q–Q plot and the concordance sheet; do not change the primary method."))
    if n_env > 0:
        warnings.append(RunWarning("DIAG_QQ_ENVELOPE",
                                   f"{n_env} standardized residual(s) outside the 95 % simultaneous Q–Q envelope (a global "
                                   "check at 5 %): the most extreme values are more extreme than normal tails predict"
                                   + (f", although Shapiro is unremarkable (calibrated p = {norm_glob['p_calibrated']:.3g})"
                                      if norm_glob["p_calibrated"] >= 0.05 else "")
                                   + ". Check the concordance and outlier sensitivity; do not change the primary method."))
    relevant_gap = a["relevant_gap"] if a["relevant_gap"] is not None else a["delta"]
    gap_tab = D.gaps(groups, th["gap_p_calibrated"], relevant_gap, a["n_sim"]["gap"], a["seed"], warnings)
    if relevant_gap is None:
        extras.append("Gap check: no δ or relevant gap declared, so only the calibrated gap statistic is "
                      "available, and it has almost no power at n = 5–7.")
    return (Diagnosis(desc=desc, outl=outl, masks=masks, rng_tab=rng_tab, out_masks=out_masks,
                      var_tab=var_tab, var_glob=var_glob, mv=mv, norm_tab=norm_tab, norm_glob=norm_glob,
                      qq=qq, gap_tab=gap_tab),
            warnings, extras)


@dataclass(frozen=True)
class PrimaryResult:
    method_name: str
    results: dict                   # method -> comparison table (primary + concordance methods)
    primary: pd.DataFrame
    invalid: dict                   # method -> reason it is not counted in the concordance
    conc: pd.DataFrame | None
    omni: object


def primary_analysis(groups: dict, ctrl: str, method: str, adjustment: str, cfg: I.InferenceConfig,
                     sensitivity_analyses: list, compute_concordance: bool, var_glob: dict, thresholds: dict,
                     method_rng: Callable[[str], np.random.Generator]
                     ) -> tuple[PrimaryResult, list[RunWarning], list[str]]:
    """Primary method, concordance methods, Dunnett validity, discordance,
    bound-consistency warnings and omnibus. method_rng(m) returns the stream
    of method m (the caller fixes its name)."""
    th = thresholds
    warnings, extras = [], []
    nm = I.METHOD_NAMES[method] + (f" + {adjustment}" if method == "welch" else "")
    results = {method: I.compare(groups, ctrl, method, cfg, method_rng(method))}
    sa = [s for s in sensitivity_analyses if isinstance(s, str)]
    if compute_concordance:
        for m, key in (("welch", None), ("brunner_munzel", "brunner_munzel_holm"),
                       ("dunnett", "dunnett_concordance")):
            if m not in results and (key is None or key in sa):
                results[m] = I.compare(groups, ctrl, m, cfg, method_rng(m))
    primary = results[method]
    invalid = {}
    vr = var_glob["variance_ratio_max_min"]
    if "dunnett" in results and vr > th["variance_ratio_dunnett_invalid"]:
        invalid["dunnett"] = f"variance ratio max/min = {vr:.3g} > {th['variance_ratio_dunnett_invalid']:g}"
    if method in invalid:
        invalid.pop(method)
        warnings.append(RunWarning("METHOD_DUNNETT_VARIANCE_RATIO",
                                   f"Primary method Dunnett with variance ratio max/min = {vr:.3g}: bounds are falsely "
                                   "narrow for the dispersed groups."))
    conc = I.concordance(results, invalid) if len(results) > 1 else None
    if conc is not None and not conc["concordant"].all():
        warnings.append(RunWarning("METHOD_DISCORDANT",
                                   "The conclusion (H0: Δ = 0) DEPENDS ON THE METHOD for: "
                                   + ", ".join(conc.loc[~conc["concordant"], "treatment"])
                                   + ". Report the primary and declare the disagreement."
                                   + (f" (Dunnett not counted: {invalid['dunnett']}.)" if "dunnett" in invalid else ""),
                                   treatments=tuple(conc.loc[~conc["concordant"], "treatment"])))
    warnings += I.bound_consistency_warnings(primary, cfg)
    omni = I.omnibus(groups, method)
    return (PrimaryResult(method_name=nm, results=results, primary=primary, invalid=invalid, conc=conc,
                          omni=omni),
            warnings, extras)


@dataclass(frozen=True)
class SensFlaggedResult:
    table: pd.DataFrame | None      # None when no value is flagged


def sens_flagged(groups: dict, ctrl: str, masks: dict, outl: pd.DataFrame, method: str, cfg: I.InferenceConfig,
                 primary: pd.DataFrame, rng: Callable[[], np.random.Generator]
                 ) -> tuple[SensFlaggedResult, list[RunWarning], list[str]]:
    """Primary method without the robust-z flagged values. Ends with
    DIAG_ROBUST_Z_FLAGGED, which is emitted after the sensitivity warnings.
    rng() is called only when some value is flagged."""
    warnings, extras = [], []
    sens = None
    if any(m.any() for m in masks.values()):
        g2 = {}
        for g, x in groups.items():
            xr = x[~masks[g]]
            if len(xr) < 3 or np.var(xr, ddof=1) == 0:
                warnings.append(RunWarning("SENS_FLAGGED_KEPT_ALL",
                                           f"Sensitivity: '{g}' would keep n < 3 or zero variance; all its values used.",
                                           treatments=() if g == ctrl else (g,)))
                xr = x
            g2[g] = xr
        s = I.compare(g2, ctrl, method, cfg, rng())
        eff_col = "difference" if "difference" in primary else "p_hat"
        sens = pd.DataFrame({
            "treatment": primary["treatment"],
            "removed_trt": [int(masks[g].sum()) for g in primary["treatment"]],
            "removed_ctrl": int(masks[ctrl].sum()),
            f"{eff_col}_primary": primary[eff_col], f"{eff_col}_sensitivity": s[eff_col],
            "p_adj_primary": primary["p_adj"], "p_adj_sensitivity": s["p_adj"],
            "class_primary": primary["classification"], "class_sensitivity": s["classification"]})
        sens["conclusion_changes"] = sens["class_primary"] != sens["class_sensitivity"]
        if sens["conclusion_changes"].any():
            warnings.append(RunWarning("SENS_FLAGGED_CHANGES",
                                       "The conclusion CHANGES without the flagged values for: "
                                       + ", ".join(sens.loc[sens["conclusion_changes"], "treatment"])
                                       + " (fragile result).",
                                       treatments=tuple(sens.loc[sens["conclusion_changes"], "treatment"])))
    if len(outl):
        warnings.append(RunWarning("DIAG_ROBUST_Z_FLAGGED",
                                   f"{len(outl)} value(s) flagged by robust z: look for a common technical cause "
                                   "(day/batch/plate/session). They were not excluded."))
    return SensFlaggedResult(table=sens), warnings, extras


@dataclass(frozen=True)
class SensExcludedResult:
    table: pd.DataFrame | None      # None when no row is technically excluded


def sens_excluded(long: pd.DataFrame, ctrl: str, order, name, method: str, cfg: I.InferenceConfig,
                  primary: pd.DataFrame, rng: Callable[[], np.random.Generator]
                  ) -> tuple[SensExcludedResult, list[RunWarning], list[str]]:
    """Primary method including the technically excluded rows. rng() is
    called only when some row is excluded."""
    warnings, extras = [], []
    sens_excl = None
    n_excl = int(long["excluded"].astype(bool).sum())
    if n_excl:
        fam_all = to_family(long, control=ctrl, order=order, name=name, use_excluded=True)
        s = I.compare(fam_all.groups, ctrl, method, cfg, rng())
        sens_excl = pd.DataFrame({"treatment": primary["treatment"],
                                  "class_primary": primary["classification"],
                                  "class_including_excluded": s["classification"],
                                  "p_adj_primary": primary["p_adj"], "p_adj_including_excluded": s["p_adj"]})
        sens_excl["conclusion_changes"] = sens_excl["class_primary"] != sens_excl["class_including_excluded"]
        if sens_excl["conclusion_changes"].any():
            warnings.append(RunWarning("SENS_EXCLUDED_CHANGES",
                                       "Including the technically excluded measurements CHANGES the conclusion for: "
                                       + ", ".join(sens_excl.loc[sens_excl["conclusion_changes"], "treatment"])
                                       + ". The exclusions are decisive here: report them and their documented cause.",
                                       treatments=tuple(sens_excl.loc[sens_excl["conclusion_changes"], "treatment"])))
        extras.append(f"{n_excl} measurement(s) excluded by pre-specified technical criteria: "
                      + ", ".join(f"{k}: {v}" for k, v in long.loc[long['excluded'].astype(bool), 'exclusion_reason']
                                  .value_counts().items()))
    return SensExcludedResult(table=sens_excl), warnings, extras


@dataclass(frozen=True)
class BlockAnalysis:
    tables: dict                    # sheet name -> DataFrame, in sheet order; empty without blocks
    block_long: pd.DataFrame | None


def block_analysis(fam: FamilyData, cfg: I.InferenceConfig, primary: pd.DataFrame
                   ) -> tuple[BlockAnalysis, list[RunWarning], list[str]]:
    """Block design, within-block contrasts and their warnings. B.block_design
    appends to a list local to the step."""
    warnings, extras = [], []
    blk = {}
    if fam.blocks is not None:
        btab, bsum, bglob, blong = B.block_design(fam, warnings)
        blk = {"block_table": btab, "block_summary": bsum, "block_global": pd.DataFrame([bglob])}
        wbc = B.within_block_contrasts(fam, cfg.alpha, cfg.direction)
        if wbc is not None:
            blk["within_block_contrasts"] = wbc
            ok = wbc["p_adj"].notna()
            prim_sig = primary.set_index("treatment")["significant"]
            changed = [t for t, s in zip(wbc.loc[ok, "treatment"], wbc.loc[ok, "significant"]) if s != prim_sig[t]]
            if changed:
                warnings.append(RunWarning("BLOCK_WITHIN_CHANGES",
                                           "With the block as experimental unit the conclusion (H0: Δ = 0) changes for: "
                                           + ", ".join(changed) + ". The primary result depends on assuming independence.",
                                           treatments=tuple(changed)))
            if cfg.adjustment == "maxt":
                extras.append("Within-block contrasts use Holm (max-t is not implemented for them).")
        else:
            warnings.append(RunWarning("BLOCK_WITHIN_NOT_POSSIBLE",
                                       "No treatment shares ≥ 3 blocks with the control: the within-block analysis "
                                       "is not possible."))
        extras.append(f"Blocks: {bglob['n_blocks']} | ICC ≈ {bglob['icc_approx']:.3g} | "
                      f"design effect ≈ {bglob['design_effect']:.3g}")
        blk["_long"] = blong
    else:
        warnings.append(RunWarning("BLOCK_NONE",
                                   "No block information: each measurement is assumed to be an independent "
                                   "experimental unit. This is the most influential assumption and it was not verified."))
    blong = blk.pop("_long", None)
    return BlockAnalysis(tables=blk, block_long=blong), warnings, extras


@dataclass(frozen=True)
class ColocationResult:
    table: pd.DataFrame | None      # None when neither blocks nor usable wide rows exist


def colocation_step(fam: FamilyData, masks: dict, out_masks: dict, gap_tab: pd.DataFrame, fmt: str,
                    wide_rows_are_sessions, n_sim: int, rng: Callable[[], np.random.Generator]
                    ) -> tuple[ColocationResult, list[RunWarning], list[str]]:
    """Co-location of flagged values (robust z, out of range, gap minority)
    by block, or by row in wide format. D.colocation appends to a list local
    to the step. rng() is called only when the check runs."""
    groups = fam.groups
    warnings, extras = [], []
    flags = {g: masks[g] | out_masks.get(g, np.zeros(len(x), bool)) for g, x in groups.items()}
    gm = D.gap_minority_masks(groups, gap_tab)
    flags = {g: flags[g] | gm[g] for g in groups}
    coloc = None
    if fam.blocks is not None:
        coloc = D.colocation(fam, flags, "block", rng(), n_sim, warnings)
    elif fmt == "wide" and wide_rows_are_sessions is not False:
        cav = (None if wide_rows_are_sessions is True else
               "(Rows are only meaningful if they correspond to recording sessions; the plan says this is unknown.)")
        coloc = D.colocation(fam, flags, "row", rng(), n_sim, warnings, cav)
    if coloc is not None:
        extras.append(f"Co-location chance probability of the most-flagged {'block' if fam.blocks is not None else 'row'}: "
                      f"{coloc.attrs['p_chance']:.3g}")
    return ColocationResult(table=coloc), warnings, extras


def analyze_family(long: pd.DataFrame, eff: dict, streams: Streams, name=None, control=None,
                   order=None, fmt="long", compute_concordance=True) -> FamilyResult:
    a, th, resp = eff["analysis"], eff["thresholds"], eff["response"]
    cfg = inference_config(eff)
    method = a["method"]
    warnings, extras = [], []
    long = long.copy()
    long.attrs["format"] = fmt
    fam = to_family(long, control=control, order=order, name=name)
    groups, ctrl = fam.groups, fam.control
    rngs = streams if name is None else streams.child(f"family={name}")

    dg, w, ex = diagnose(fam, a, th, resp, rngs.get("normality"))
    warnings += w
    extras += ex
    desc, outl, masks, rng_tab, out_masks = dg.desc, dg.outl, dg.masks, dg.rng_tab, dg.out_masks
    var_tab, var_glob, mv = dg.var_tab, dg.var_glob, dg.mv
    norm_tab, norm_glob, qq, gap_tab = dg.norm_tab, dg.norm_glob, dg.qq, dg.gap_tab

    pr, w, ex = primary_analysis(groups, ctrl, method, a["adjustment"], cfg, eff["sensitivity_analyses"],
                                 compute_concordance, dg.var_glob, th, lambda m: rngs.get(f"method:{m}"))
    warnings += w
    extras += ex
    nm, primary, conc, omni = pr.method_name, pr.primary, pr.conc, pr.omni

    sf, w, ex = sens_flagged(groups, ctrl, masks, outl, method, cfg, primary, lambda: rngs.get("sens:flagged"))
    warnings += w
    extras += ex
    sens = sf.table

    se, w, ex = sens_excluded(long, ctrl, order, name, method, cfg, primary, lambda: rngs.get("sens:excluded"))
    warnings += w
    extras += ex
    sens_excl = se.table

    ba, w, ex = block_analysis(fam, cfg, primary)
    warnings += w
    extras += ex
    blk = ba.tables

    co, w, ex = colocation_step(fam, masks, out_masks, gap_tab, fmt, eff["block"]["wide_rows_are_sessions"],
                                a["n_sim"]["colocation"], lambda: rngs.get("colocation"))
    warnings += w
    extras += ex
    coloc = co.table

    # ---- precision
    prec = precision(groups, ctrl, cfg.alpha, cfg.direction, cfg.adjustment, a["power"], cfg.delta,
                     rngs.get("precision"), n_sim=min(a["n_sim"]["maxt"], 10000))

    # ---- more warnings
    if method == "brunner_munzel" and (primary["p_min_attainable"] * len(primary) > cfg.alpha).any():
        warnings.append(RunWarning("INFER_BM_P_MIN_UNATTAINABLE",
                                   "With these n, some permutation p cannot reach significance after Holm even under "
                                   "complete separation."))
    if cfg.direction != "two-sided":
        warnings.append(RunWarning("INFER_ONE_SIDED",
                                   f"One-sided tests ({cfg.direction}); bounds are one-sided too. Valid only if the "
                                   "direction was fixed before seeing the data."))
    if cfg.delta is None:
        warnings.append(RunWarning("INFER_NO_DELTA",
                                   "No δ: 'inactive' cannot be distinguished from 'inconclusive', and relevance cannot "
                                   "be decided."))

    tables = {"comparisons": primary.drop(columns=[c for c in ("adjustment",) if c in primary]),
              "concordance": conc, "sens_flagged": sens, "sens_excluded": sens_excl, **blk,
              "omnibus": omni, "variances": var_tab, "variances_global": pd.DataFrame([var_glob]),
              "mean_variance": pd.DataFrame([mv]), "normality": norm_tab,
              "normality_global": pd.DataFrame([norm_glob]), "gaps": gap_tab, "outliers": outl,
              "range": rng_tab, "colocation": coloc, "precision": prec, "descriptives": desc}
    res = FamilyResult(name=name, control=ctrl, method_name=nm, cfg=cfg, fam=fam, primary=primary,
                       tables={k: v for k, v in tables.items() if v is not None},
                       globals={"variance": var_glob, "normality": norm_glob},
                       warnings=warnings, extras=extras,
                       plot_data={"masks": masks, "qq": qq, "block_long": ba.block_long})
    return res
