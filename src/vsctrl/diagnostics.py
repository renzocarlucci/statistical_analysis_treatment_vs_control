"""Diagnostics. They DESCRIBE how adequate the model is and trigger
pre-specified sensitivity analyses; they never choose the primary method.

Warnings are appended as RunWarning (vsctrl.warn) to the list the caller passes.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
from itertools import combinations

import numpy as np
import pandas as pd
from scipy import stats

from .io import label_key, normalize_label
from .warn import RunWarning


# ---------------------------------------------------------------------------
# Descriptives and robust flags
# ---------------------------------------------------------------------------
def descriptives(groups: dict) -> pd.DataFrame:
    """Per-group descriptives. The 95 % CI of the mean is individual (unadjusted)."""
    rows = []
    for g, x in groups.items():
        n, m, s = len(x), x.mean(), x.std(ddof=1)
        q = stats.t.ppf(0.975, n - 1)
        med = np.median(x)
        rows.append({"group": g, "n": n, "mean": m, "sd": s, "se": s / np.sqrt(n),
                     "ci95_mean_lower": m - q * s / np.sqrt(n),
                     "ci95_mean_upper": m + q * s / np.sqrt(n),
                     "median": med, "mad_scaled": 1.4826 * np.median(np.abs(x - med)),
                     "min": x.min(), "max": x.max()})
    return pd.DataFrame(rows)


def robust_z(x: np.ndarray) -> np.ndarray:
    """0.6745 (x − median) / MAD (Iglewicz & Hoaglin 1993). With n ≤ 7 the MAD
    is unstable: a tight group gives a tiny MAD and inflated z. An alert, not a test."""
    med = np.median(x)
    mad = np.median(np.abs(x - med))
    if mad > 0:
        return 0.6745 * (x - med) / mad
    meanad = np.mean(np.abs(x - med))
    return (x - med) / (1.253314 * meanad) if meanad > 0 else np.zeros_like(x)


def flag_outliers(fam, threshold: float):
    rows, masks = [], {}
    for g, x in fam.groups.items():
        z = robust_z(x)
        m = np.abs(z) > threshold
        masks[g] = m
        for i in np.flatnonzero(m):
            r = {"group": g, "value": x[i], "robust_z": z[i], "group_median": np.median(x),
                 "source_row": fam.rows[g][i]}
            if fam.blocks is not None:
                r["block"] = fam.blocks[g][i]
            rows.append(r)
    cols = ["group", "value", "robust_z", "group_median", "source_row"] + (["block"] if fam.blocks is not None else [])
    return pd.DataFrame(rows, columns=cols), masks


def check_range(groups: dict, control: str, lower: float, upper: float, applies_to: str,
                tolerance: float, ceiling_fraction: float, warnings: list):
    """Proximity to bounds and values outside them.

    applies_to = 'mean': the bounds constrain the true mean; single noisy
    measurements may cross them by up to `tolerance` units without comment.
    applies_to = 'measurement': every value outside [lower, upper] is flagged.
    """
    tol_ceiling = ceiling_fraction * (upper - lower)
    slack = tolerance if applies_to == "mean" else 0.0
    rows, out_masks = [], {}
    for g, x in groups.items():
        med = np.median(x)
        beyond = (x < lower - slack) | (x > upper + slack)
        out_masks[g] = beyond
        rows.append({"group": g, "median": med,
                     "frac_near_floor": np.mean(x <= lower + tol_ceiling),
                     "frac_near_ceiling": np.mean(x >= upper - tol_ceiling),
                     "frac_outside_bounds": np.mean((x < lower) | (x > upper)),
                     "n_beyond_tolerance": int(beyond.sum())})
        if beyond.any():
            how = (f"more than {tolerance:g} units outside [{lower:g}, {upper:g}]" if applies_to == "mean"
                   else f"outside [{lower:g}, {upper:g}]")
            warnings.append(RunWarning("DIAG_OUT_OF_RANGE",
                                       f"'{g}': {int(beyond.sum())} value(s) {how}. Check how the response is "
                                       "computed (e.g. drift or run-up producing negative % inhibition).",
                                       treatments=() if g == control else (g,)))
        if g == control:
            continue
        med_c = np.median(groups[control])
        # A bound shared with the control (e.g. inactive at the floor like vehicle)
        # is not truncation of the effect.
        if med >= upper - tol_ceiling and med_c < upper - tol_ceiling:
            warnings.append(RunWarning("DIAG_CEILING",
                                       f"CEILING effect in '{g}' (median {med:.3g}): truncated variance; its "
                                       "potency cannot be ranked against other actives at this concentration.",
                                       treatments=(g,)))
        if med <= lower + tol_ceiling and med_c > lower + tol_ceiling:
            warnings.append(RunWarning("DIAG_FLOOR",
                                       f"FLOOR effect in '{g}' (median {med:.3g}): truncated variance.",
                                       treatments=(g,)))
    return pd.DataFrame(rows), out_masks


# ---------------------------------------------------------------------------
# Variances (descriptive)
# ---------------------------------------------------------------------------
def variances(groups: dict, control: str):
    """Brown–Forsythe (median-centred Levene), global and vs control, plus
    variance ratios. Low power at n = 5–7: 'not rejected' is not 'equal'."""
    c = groups[control]
    vc = c.var(ddof=1)
    rows = []
    for g, x in groups.items():
        r = {"group": g, "n": len(x), "variance": x.var(ddof=1), "sd": x.std(ddof=1),
             "variance_ratio_vs_control": x.var(ddof=1) / vc, "bf_vs_control_F": np.nan,
             "bf_vs_control_p": np.nan}
        if g != control:
            F, p = stats.levene(x, c, center="median")
            r.update(bf_vs_control_F=F, bf_vs_control_p=p)
        rows.append(r)
    tab = pd.DataFrame(rows)
    F, p = stats.levene(*groups.values(), center="median")
    v = tab["variance"]
    return tab, {"bf_global_F": F, "bf_global_p": p, "variance_ratio_max_min": v.max() / v.min()}


def mean_variance_relation(groups: dict) -> dict:
    """Does dispersion grow with the mean? For PLANNING a transformation of the
    next experiment only. Slope of log(SD) on log(mean): ~0 constant variance,
    ~0.5 Poisson-like (square root), ~1 SD ∝ mean (log)."""
    m = np.array([x.mean() for x in groups.values()])
    s = np.array([x.std(ddof=1) for x in groups.values()])
    rho, p = (stats.spearmanr(np.abs(m), s) if len(m) >= 4 else (np.nan, np.nan))
    slope = np.polyfit(np.log(m), np.log(s), 1)[0] if (np.all(m > 0) and len(m) >= 3) else np.nan
    return {"spearman_abs_mean_vs_sd": rho, "p_spearman": p, "slope_log_sd_on_log_mean": slope,
            "note": "Descriptive only. A transformation must be pre-specified."}


# ---------------------------------------------------------------------------
# Normality: calibrated Shapiro–Wilk, pointwise and simultaneous Q–Q bands
# ---------------------------------------------------------------------------
def _standardize(arrays):
    return np.concatenate([(x - x.mean()) / x.std(ddof=1) for x in arrays])


def normality(groups: dict, n_sim: int, rng: np.random.Generator):
    """Shapiro–Wilk on residuals standardized by each group's own mean and SD.

    Such residuals are light-tailed by construction (|r| ≤ (n−1)/√n), so the
    classical p is misleading. Their null distribution is exact and can be
    simulated with the same n: p_calibrated compares the observed W with
    simulated W. Two bands are returned:
      * pointwise 95 %: about 5 % of points fall outside it under exact
        normality, so a few points outside is NOT evidence of heavy tails;
      * simultaneous 95 % envelope: 95 % of whole simulated samples lie
        entirely inside it; any point outside is a global signal at 5 %.
    Per-group Shapiro is descriptive only (no power at n = 5–7).
    """
    rows = []
    for g, x in groups.items():
        W, p = stats.shapiro(x)
        rows.append({"on": g, "n": len(x), "W": W, "p_classical": p, "p_calibrated": np.nan})
    resid = _standardize(groups.values())
    W, p_ref = stats.shapiro(resid)
    ns = [len(x) for x in groups.values()]
    sims = np.empty((n_sim, len(resid)))
    Wsim = np.empty(n_sim)
    for b in range(n_sim):
        r = _standardize([rng.standard_normal(n) for n in ns])
        Wsim[b] = stats.shapiro(r)[0]
        sims[b] = np.sort(r)
    p_cal = (np.sum(Wsim <= W) + 1) / (n_sim + 1)
    rows.append({"on": "STANDARDIZED RESIDUALS (pooled)", "n": len(resid), "W": W,
                 "p_classical": p_ref, "p_calibrated": p_cal})
    ref = sims.mean(axis=0)
    band = np.quantile(sims, [0.025, 0.975], axis=0)
    # simultaneous envelope via ranks (each simulated sample's most extreme position)
    ranks = sims.argsort(axis=0).argsort(axis=0)  # 0..B-1 per column
    extremity = np.minimum(ranks, n_sim - 1 - ranks).min(axis=1)
    k = int(np.quantile(extremity, 0.05))  # 95 % of samples have all ranks within [k, B-1-k]
    srt = np.sort(sims, axis=0)
    env = np.vstack([srt[k], srt[n_sim - 1 - k]])
    obs = np.sort(resid)
    out_pw = (obs < band[0]) | (obs > band[1])
    out_sim = (obs < env[0]) | (obs > env[1])
    glob = {"W": W, "p_classical": p_ref, "p_calibrated": p_cal,
            "frac_outside_pointwise_band": float(out_pw.mean()),
            "expected_frac_outside_pointwise_under_normality": 0.05,
            "n_outside_simultaneous_envelope": int(out_sim.sum())}
    return pd.DataFrame(rows), glob, {"obs": obs, "ref": ref, "band": band, "envelope": env}


# ---------------------------------------------------------------------------
# Gaps / bimodality: "is the mean a meaningful summary?"
# ---------------------------------------------------------------------------
def gap_statistic(x: np.ndarray):
    """Largest standardized gap: for each split of the sorted values into a
    lower and an upper cluster, gap / pooled within-cluster SD (df = n − 2);
    the maximum over splits. For a 1 | n−1 split this is a Dixon-type
    statistic for an isolated value; for k | n−k (k ≥ 2) a cluster separation."""
    s = np.sort(np.asarray(x, float))
    n = len(s)
    best = (0.0, 1, 0.0)
    for i in range(1, n):
        a, b = s[:i], s[i:]
        ss = ((a - a.mean()) ** 2).sum() + ((b - b.mean()) ** 2).sum()
        sw = np.sqrt(ss / (n - 2)) if ss > 0 else 1e-12
        gap = s[i] - s[i - 1]
        G = gap / sw
        if G > best[0]:
            best = (G, i, gap)
    return best  # (G, size of lower cluster, gap in response units)


@lru_cache(maxsize=64)
def _gap_null(n: int, n_sim: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(np.random.SeedSequence(entropy=seed, spawn_key=(n,)))
    return np.sort([gap_statistic(rng.standard_normal(n))[0] for _ in range(n_sim)])


def gaps(groups: dict, threshold_p: float, relevant_gap: float | None, n_sim: int, seed: int,
         warnings: list) -> pd.DataFrame:
    """Gap table. Two separate flags, neither leads to exclusion:
      * calibrated: G is unusually large for a normal sample of the same n
        (very low power at n = 5–7: a single value 66 units away from four
        others can still give p ≈ 0.05);
      * relevant: the gap itself exceeds `relevant_gap` (response units, by
        default δ), i.e. the group contains both relevant and irrelevant
        responders, so the mean describes no measurement.
    """
    rows = []
    for g, x in groups.items():
        n = len(x)
        G, k, gap = gap_statistic(x)
        null = _gap_null(n, n_sim, seed)
        p = (len(null) - np.searchsorted(null, G, side="left") + 1) / (len(null) + 1)
        minority = min(k, n - k)
        kind = "isolated value" if minority == 1 else "two clusters"
        f_cal = p < threshold_p
        f_rel = relevant_gap is not None and gap >= relevant_gap
        s = np.sort(x)
        rows.append({"group": g, "n": n, "largest_gap": gap, "split": f"{k}|{n - k}",
                     "gap_between": f"{s[k - 1]:.4g} → {s[k]:.4g}", "G": G, "p_calibrated": p,
                     "pattern": kind, "flag_calibrated": f_cal, "flag_gap_ge_relevant": f_rel})
        if f_cal or f_rel:
            why = []
            if f_rel:
                why.append(f"gap {gap:.3g} ≥ relevant gap {relevant_gap:g}")
            if f_cal:
                why.append(f"calibrated p = {p:.3g}")
            head = (f"'{g}': {kind} ({'; '.join(why)}); split {k}|{n - k} between {s[k - 1]:.3g} and "
                    f"{s[k]:.3g}.")
            if f_rel or minority >= 2:
                warnings.append(RunWarning("DIAG_GAP_MEAN_NOT_MEANINGFUL",
                                           head + " The mean may not be a meaningful summary of this group: report its "
                                           "individual values and look for a technical or biological cause."))
            else:
                warnings.append(RunWarning("DIAG_GAP_SINGLE_VALUE",
                                           head + " The mean is sensitive to this single value (see the sensitivity "
                                           "without flagged values); look for a technical cause."))
    return pd.DataFrame(rows)


def gap_minority_masks(groups: dict, gap_table: pd.DataFrame) -> dict:
    """Mask of the minority side of each flagged gap (for co-location)."""
    masks = {}
    for _, r in gap_table.iterrows():
        x = groups[r["group"]]
        m = np.zeros(len(x), bool)
        if r["flag_calibrated"] or r["flag_gap_ge_relevant"]:
            k = int(r["split"].split("|")[0])
            order = np.argsort(x, kind="stable")
            side = order[:k] if k <= len(x) - k else order[k:]
            m[side] = True
        masks[r["group"]] = m
    return masks


# ---------------------------------------------------------------------------
# Co-location of flagged values
# ---------------------------------------------------------------------------
def colocation(fam, flag_masks: dict, locator: str, rng: np.random.Generator,
               n_sim: int, warnings: list, caveat: str | None = None):
    """Do flagged values share a block / row / session more than chance?

    locator: 'block' (long format with block) or 'row' (spreadsheet row; only
    meaningful if rows correspond to recording sessions).
    Probability: chance, under random placement of the same number of flags
    among all measurements, that some level holds at least as many flags as
    the most-flagged observed level. Descriptive (no multiplicity control).
    """
    labels, flags = [], []
    for g in fam.groups:
        loc = fam.blocks[g] if locator == "block" else fam.rows[g]
        labels.extend([str(v) for v in loc])
        flags.extend(list(flag_masks.get(g, np.zeros(len(loc), bool))))
    labels, flags = np.array(labels), np.array(flags, bool)
    F = int(flags.sum())
    if F < 2:
        return None
    levels, inv = np.unique(labels, return_inverse=True)
    counts = np.bincount(inv[flags], minlength=len(levels))
    sizes = np.bincount(inv, minlength=len(levels))
    obs_max = counts.max()
    hits = 0
    for _ in range(n_sim):
        pick = rng.choice(len(labels), F, replace=False)
        if np.bincount(inv[pick], minlength=len(levels)).max() >= obs_max:
            hits += 1
    p = (hits + 1) / (n_sim + 1)
    tab = pd.DataFrame({locator: levels, "n_measurements": sizes, "n_flagged": counts})
    tab = tab[tab["n_flagged"] > 0].sort_values("n_flagged", ascending=False)
    tab["groups_flagged"] = [", ".join(sorted({g for g in fam.groups
                                               for v, f in zip((fam.blocks[g] if locator == "block" else fam.rows[g]),
                                                               flag_masks.get(g, []))
                                               if f and str(v) == lev}))
                             for lev in tab[locator]]
    tab.attrs["p_chance"] = p
    if obs_max >= 2 and p < 0.05:
        lev = tab.iloc[0]
        loc_word = "spreadsheet row" if locator == "row" else "block"
        warnings.append(RunWarning("DIAG_COLOCATION",
                                   f"CO-LOCATION: {int(lev['n_flagged'])} of {F} flagged values sit in the same "
                                   f"{loc_word} ({lev[locator]}: {lev['groups_flagged']}); chance probability ≈ {p:.3g}. "
                                   "Look for a common technical cause in that session." + (f" {caveat}" if caveat else "")))
    return tab


# ---------------------------------------------------------------------------
# Group-label consistency
# ---------------------------------------------------------------------------
def _series_variant(a: str, b: str) -> bool:
    """True for intended members of a series ('Compound A'/'Compound B',
    'Drug 1'/'Drug 12', 'T1'/'T2'): the labels differ only in digits, or in a
    single short (≤ 2 characters) token."""
    import re
    ka, kb = label_key(a), label_key(b)
    if re.sub(r"\d+", "#", ka) == re.sub(r"\d+", "#", kb):
        return True
    ta, tb = ka.split(), kb.split()
    if len(ta) == len(tb):
        diff = [(x, y) for x, y in zip(ta, tb) if x != y]
        if len(diff) == 1 and len(diff[0][0]) <= 2 and len(diff[0][1]) <= 2:
            return True
    return False


def label_consistency(sources: dict, threshold: float = 0.85) -> pd.DataFrame:
    """Compare group labels across sources (files, families, the plan).

    sources: {source_name: [labels]}. Reports pairs of DIFFERENT labels that
    are identical after normalization (case/space/Unicode), or that are
    similar (difflib ratio ≥ threshold, e.g. 'Clevidipine' vs 'Clevidipin',
    0.95) unless they are members of a series ('Compound A'/'Compound B') or,
    with several sources, appear together in one source (then they are
    evidently distinct groups).
    """
    items = [(s, normalize_label(l)) for s, labs in sources.items() for l in labs]
    uniq = sorted({l for _, l in items})
    where = {l: sorted({s for s, x in items if x == l}) for l in uniq}
    rows = []
    for a, b in combinations(uniq, 2):
        if label_key(a) == label_key(b):
            kind, r = "same after normalization (case/spacing)", 1.0
        else:
            r = SequenceMatcher(None, label_key(a), label_key(b)).ratio()
            if r < threshold or _series_variant(a, b):
                continue
            if len(sources) > 1 and set(where[a]) & set(where[b]):
                continue
            kind = "similar spelling"
        rows.append({"label_a": a, "in_a": ", ".join(where[a]), "label_b": b,
                     "in_b": ", ".join(where[b]), "similarity": r, "kind": kind})
    return pd.DataFrame(rows, columns=["label_a", "in_a", "label_b", "in_b", "similarity", "kind"])
