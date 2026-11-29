"""Blocks (day, batch, plate, culture, animal): design checks, ICC, design
effect, within-block contrasts, and an optional R mixed-model script.

Independence is the assumption that matters most and that no test on the
response values can check. With block information:
  * the design table shows whether each treatment shares blocks with the
    control (if not, treatment and block are CONFOUNDED: no model fixes it);
  * the ICC / design effect show how anticonservative a per-measurement
    analysis is;
  * within-block contrasts take the block as the experimental unit:
    for each treatment and each block containing both it and the control,
    d_b = mean(treatment in b) − mean(control in b); then a t-test of the
    d_b across blocks (df = B − 1) with Holm. The block effect cancels
    within each block, so this is design-based and needs no assumption about
    the block-effect distribution or about equal variances across groups.
    It ignores measurements of a treatment in blocks without control, and it
    weights blocks equally whatever their number of measurements.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

from .inference import holm, p_from_t
from .warn import RunWarning


def block_design(fam, warnings: list):
    groups, blocks, control = fam.groups, fam.blocks, fam.control
    long = pd.DataFrame([{"group": g, "block": b, "value": v, "resid": v - groups[g].mean()}
                         for g in groups for v, b in zip(groups[g], blocks[g])])
    table = pd.crosstab(long["group"], long["block"]).reindex(list(groups))
    bl_ctrl = set(blocks[control])
    rows = []
    for g in groups:
        bg = set(blocks[g])
        rows.append({"group": g, "n": len(groups[g]), "n_blocks": len(bg),
                     "blocks_shared_with_control": len(bg & bl_ctrl),
                     "mean_measurements_per_block": len(groups[g]) / len(bg)})
        if g == control:
            continue
        if not bg & bl_ctrl:
            warnings.append(RunWarning("BLOCK_CONFOUNDED",
                                       f"CONFOUNDING: '{g}' was never measured in a block that also contains the "
                                       "control. Its difference from control includes the block effect; no analysis "
                                       "can separate them.",
                                       treatments=(g,)))
        elif len(bg & bl_ctrl) < 3:
            warnings.append(RunWarning("BLOCK_FEW_SHARED",
                                       f"'{g}' shares only {len(bg & bl_ctrl)} block(s) with the control: the "
                                       "analysis with the block as experimental unit is not possible for it.",
                                       treatments=(g,)))
    no_ctrl = [b for b in table.columns if b not in bl_ctrl]
    if no_ctrl:
        warnings.append(RunWarning("BLOCK_NO_CONTROL",
                                   f"Blocks without control: {', '.join(str(b) for b in no_ctrl)}. The control should be measured in EVERY "
                                   "block (interleaved)."))
    summary = pd.DataFrame(rows)

    k = long["block"].nunique()
    icc = np.nan
    if k >= 2:
        N = len(long)
        gb = long.groupby("block")["resid"]
        nb, mb = gb.size(), gb.mean()
        gm = long["resid"].mean()
        msb = (nb * (mb - gm) ** 2).sum() / (k - 1)
        msw = ((long["resid"] - long["block"].map(mb)) ** 2).sum() / (N - k)
        n0 = (N - (nb ** 2).sum() / N) / (k - 1)
        den = msb + (n0 - 1) * msw
        icc = max(0.0, (msb - msw) / den) if den > 0 else np.nan
    mbar = long.groupby(["group", "block"]).size().mean()
    deff = 1 + (mbar - 1) * icc if np.isfinite(icc) else np.nan
    glob = {"n_blocks": k, "icc_approx": icc, "measurements_per_group_block_cell": mbar,
            "design_effect": deff}
    if k < 5:
        warnings.append(RunWarning("BLOCK_FEW_BLOCKS",
                                   f"Only {k} blocks: the ICC is very poorly estimated, and a mixed model could not "
                                   "estimate the between-block variance well."))
    if np.isfinite(deff) and deff > 1.5:
        warnings.append(RunWarning("BLOCK_DESIGN_EFFECT",
                                   f"Design effect ≈ {deff:.2f}: the per-measurement analysis is anticonservative. "
                                   "Give priority to the within-block analysis."))
    return table, summary, glob, long


def confounded_treatments(fam) -> list:
    bl_ctrl = set(fam.blocks[fam.control])
    return [g for g in fam.treatments if not set(fam.blocks[g]) & bl_ctrl]


def within_block_contrasts(fam, alpha: float, direction: str, min_blocks: int = 3) -> pd.DataFrame | None:
    """Treatment − control difference of block means, t-test across blocks, Holm.

    Bounds follow the test's sidedness (Bonferroni simultaneous)."""
    c_by = pd.Series(fam.groups[fam.control]).groupby(fam.blocks[fam.control]).mean()
    rows = []
    for g in fam.treatments:
        t_by = pd.Series(fam.groups[g]).groupby(fam.blocks[g]).mean()
        shared = sorted(set(t_by.index) & set(c_by.index))
        db = (t_by[shared] - c_by[shared]).to_numpy(float)
        B = len(db)
        r = {"treatment": g, "n_blocks_used": B, "blocks_used": ", ".join(map(str, shared)),
             "n_measurements_ignored": int(np.isin(fam.blocks[g], shared, invert=True).sum())}
        if B >= min_blocks and np.var(db, ddof=1) > 0:
            se = db.std(ddof=1) / np.sqrt(B)
            r.update(difference=db.mean(), se=se, df=B - 1, t=db.mean() / se,
                     p_raw=float(p_from_t(db.mean() / se, B - 1, direction)))
        else:
            r.update(difference=db.mean() if B else np.nan, se=np.nan, df=np.nan, t=np.nan, p_raw=np.nan)
        rows.append(r)
    res = pd.DataFrame(rows)
    ok = res["p_raw"].notna()
    if not ok.any():
        return None
    m = int(ok.sum())
    res["p_adj"] = np.nan
    res.loc[ok, "p_adj"] = holm(res.loc[ok, "p_raw"])
    d, se, df = res["difference"], res["se"], res["df"]
    if direction == "two-sided":
        q = stats.t.ppf(1 - alpha / (2 * m), df)
        res["ci_sim_lower"], res["ci_sim_upper"] = d - q * se, d + q * se
    elif direction == "greater":
        q = stats.t.ppf(1 - alpha / m, df)
        res["ci_sim_lower"], res["ci_sim_upper"] = d - q * se, np.inf
    else:
        q = stats.t.ppf(1 - alpha / m, df)
        res["ci_sim_lower"], res["ci_sim_upper"] = -np.inf, d + q * se
    res["significant"] = res["p_adj"] < alpha
    res["adjustment"] = "Holm (simultaneous bounds: Bonferroni), block = experimental unit"
    return res


def unpaired_block_means(fam) -> dict:
    """Block means per group (v2 'block means' analysis; unpaired)."""
    return {g: pd.Series(fam.groups[g]).groupby(fam.blocks[g]).mean().to_numpy() for g in fam.groups}


# ---------------------------------------------------------------------------
# R export (optional; for a reviewer or collaborator who uses R)
# ---------------------------------------------------------------------------
R_TEMPLATE = r'''# Mixed model for k-1 treatments vs one control, generated by vsctrl {version}
# Run label of the generating run: {label}
# Plan SHA-256: {plan_hash}
#
# Ready to run:  Rscript mixed_model.R   (needs packages nlme and emmeans:
#                install.packages(c("nlme", "emmeans")) once)
#
# Model: value ~ group, random intercept per block, one residual variance per
# group (varIdent), REML. Contrasts: each treatment vs control, adjusted
# ("{r_adjust}"), {side_text}.
# Degrees of freedom: emmeans' default for lme ("containment"); state this in
# any report. With fewer than ~5 blocks the between-block variance is poorly
# estimated: prefer the within-block contrasts computed by vsctrl.

suppressPackageStartupMessages({{ library(nlme); library(emmeans) }})
d <- read.csv("mixed_model_data.csv", stringsAsFactors = FALSE)
d$group <- factor(d$group, levels = c({levels}))
d$block <- factor(d$block)
fit <- lme(value ~ group, random = ~ 1 | block,
           weights = varIdent(form = ~ 1 | group), data = d, method = "REML")
print(summary(fit))
emm <- emmeans(fit, "group")
ct <- contrast(emm, "trt.vs.ctrl", ref = 1)
print(summary(ct, infer = c(TRUE, TRUE), adjust = "{r_adjust}", level = {level}, side = "{side}"))
'''


def export_r(fam, path_dir, alpha, direction, adjustment, label, plan_hash, version):
    """Write mixed_model_data.csv, then mixed_model.R, into path_dir. Returns
    both paths in write order (data file, script)."""
    from pathlib import Path
    path_dir = Path(path_dir)
    rows = [{"group": g, "block": b, "value": v}
            for g in fam.groups for v, b in zip(fam.groups[g], fam.blocks[g])]
    data_path = path_dir / "mixed_model_data.csv"
    pd.DataFrame(rows).to_csv(data_path, index=False)
    side = {"two-sided": "two-sided", "greater": ">", "less": "<"}[direction]
    side_text = "two-sided" if direction == "two-sided" else f"one-sided ({direction})"
    levels = ", ".join('"' + g.replace('"', '\\"') + '"' for g in fam.groups)
    txt = R_TEMPLATE.format(version=version, label=label, plan_hash=plan_hash,
                            r_adjust="mvt" if adjustment == "maxt" else "holm",
                            side_text=side_text, levels=levels, level=1 - alpha, side=side)
    script_path = path_dir / "mixed_model.R"
    script_path.write_text(txt, encoding="utf-8")
    return data_path, script_path
