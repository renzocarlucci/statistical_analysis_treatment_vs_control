"""Comparisons of k−1 treatments against one control.

Sidedness is consistent everywhere (v3 correction of v2 limitation 6.1):
with direction 'greater' or 'less' the individual and simultaneous bounds,
the Holm-vs-bound check, the 'maximum compatible effect' and the precision
table are all one-sided at level α, exactly like the test.

    direction     individual bound        Bonferroni simult.        max-t simult.
    two-sided     d ± t(1−α/2)·se         d ± t(1−α/(2m))·se        d ± q(max|T|)·se
    greater       [d − t(1−α)·se, ∞)      [d − t(1−α/m)·se, ∞)      [d − q(max T)·se, ∞)
    less          (−∞, d + t(1−α)·se]     (−∞, d + t(1−α/m)·se]     (−∞, d + q(max −T)·se]

Negligibility (equivalence within δ) is a family-wise TOST: the one-sided
simultaneous bounds at level α on the relevant side(s) lie inside δ.
'Maximum compatible effect' (the bound behind "no effect larger than X"):
two-sided -> max(|lower|, |upper|) of the two-sided simultaneous interval;
one-sided -> the one-sided simultaneous bound on the side of the effect
(the same bound used for negligibility).
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from math import comb

import numpy as np
import pandas as pd
from scipy import stats

from .warn import RunWarning

DIRECTIONS = ("two-sided", "greater", "less")
MAX_EXACT_PERMUTATIONS = 200_000


@dataclass
class InferenceConfig:
    alpha: float = 0.05
    direction: str = "two-sided"
    adjustment: str = "holm"        # holm | maxt
    delta: float | None = None
    n_sim_maxt: int = 20000
    n_perm_mc: int = 100_000

    def __post_init__(self):
        if self.direction not in DIRECTIONS:
            raise ValueError(f"direction must be one of {DIRECTIONS}")
        if self.adjustment not in ("holm", "maxt"):
            raise ValueError("adjustment must be 'holm' or 'maxt'")
        if self.delta is not None and self.delta <= 0:
            raise ValueError("delta must be positive (a magnitude); the sign goes in direction")

    @property
    def sidedness(self):
        return "two-sided" if self.direction == "two-sided" else f"one-sided ({self.direction})"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def holm(p) -> np.ndarray:
    p = np.asarray(p, dtype=float)
    m = len(p)
    adj = np.empty(m)
    run = 0.0
    for rank, i in enumerate(np.argsort(p, kind="stable")):
        run = max(run, (m - rank) * p[i])
        adj[i] = min(1.0, run)
    return adj


def welch_df(vt, nt, vc, nc):
    a, b = vt / nt, vc / nc
    return (a + b) ** 2 / (a ** 2 / (nt - 1) + b ** 2 / (nc - 1))


def p_from_t(t, df, direction):
    if direction == "two-sided":
        return 2 * stats.t.sf(np.abs(t), df)
    if direction == "greater":
        return stats.t.sf(t, df)
    return stats.t.cdf(t, df)


def p_delta(d, se, df, delta, direction):
    """Minimum-effect test. greater: H0 Δ ≤ δ; less: H0 Δ ≥ −δ;
    two-sided: H0 |Δ| ≤ δ (union of two one-sided tests, p = 2·min: consistent
    with the two-sided bounds)."""
    if direction == "greater":
        return stats.t.sf((d - delta) / se, df)
    if direction == "less":
        return stats.t.cdf((d + delta) / se, df)
    return np.minimum(1.0, 2 * np.minimum(stats.t.sf((d - delta) / se, df),
                                          stats.t.cdf((d + delta) / se, df)))


def simulate_welch_t(sds: dict, ns: dict, control: str, n_sim: int, rng) -> np.ndarray:
    """Joint null distribution of the Welch t statistics vs the shared control,
    simulating normal data with the given SDs (parametric; treats the SDs as
    true, hence approximate at small n). Captures the correlation induced by
    the shared control, which Holm/Bonferroni ignore."""
    nc = ns[control]
    Zc = rng.standard_normal((n_sim, nc)) * sds[control]
    mc, vc = Zc.mean(1), Zc.var(1, ddof=1)
    trt = [g for g in ns if g != control]
    T = np.empty((n_sim, len(trt)))
    for j, g in enumerate(trt):
        n = ns[g]
        Z = rng.standard_normal((n_sim, n)) * sds[g]
        T[:, j] = (Z.mean(1) - mc) / np.sqrt(Z.var(1, ddof=1) / n + vc / nc)
    return T


def _p_maxt(M, est):
    M = np.sort(M)
    return (len(M) - np.searchsorted(M, est, side="left") + 1) / (len(M) + 1)


def _bounds(d, se, q_two, q_one, direction):
    """Return (lower, upper) of the interval with the test's sidedness."""
    if direction == "two-sided":
        return d - q_two * se, d + q_two * se
    if direction == "greater":
        return d - q_one * se, np.full_like(d, np.inf)
    return np.full_like(d, -np.inf), d + q_one * se


def _max_compatible(lo, hi, eq_lo, eq_hi, direction):
    if direction == "two-sided":
        return np.maximum(np.abs(lo), np.abs(hi))
    if direction == "greater":
        return eq_hi          # upper one-sided simultaneous bound
    return -eq_lo             # magnitude of the lower bound (effects < 0)


# ---------------------------------------------------------------------------
# Welch t vs control (primary default)
# ---------------------------------------------------------------------------
def compare_welch(groups: dict, control: str, cfg: InferenceConfig, rng) -> pd.DataFrame:
    """Welch t vs control with Holm (Bonferroni simultaneous bounds) or
    parametric max-t (decisions and simultaneous bounds always agree)."""
    c = groups[control]
    nc, mc, vc = len(c), c.mean(), c.var(ddof=1)
    trt = [g for g in groups if g != control]
    m = len(trt)
    rows = []
    for g in trt:
        x = groups[g]
        nt, mt, vt = len(x), x.mean(), x.var(ddof=1)
        rows.append({"treatment": g, "n_trt": nt, "n_ctrl": nc, "mean_trt": mt, "mean_ctrl": mc,
                     "difference": mt - mc, "se": np.sqrt(vt / nt + vc / nc),
                     "df": welch_df(vt, nt, vc, nc)})
    res = pd.DataFrame(rows)
    d, se, df = (res[k].to_numpy() for k in ("difference", "se", "df"))
    t = d / se
    a = cfg.alpha
    res["t"] = t
    res["p_raw"] = p_from_t(t, df, cfg.direction)
    lo, hi = _bounds(d, se, stats.t.ppf(1 - a / 2, df), stats.t.ppf(1 - a, df), cfg.direction)
    res["ci_ind_lower"], res["ci_ind_upper"] = lo, hi
    if cfg.delta is not None:
        res["p_delta_raw"] = p_delta(d, se, df, cfg.delta, cfg.direction)

    if cfg.adjustment == "holm":
        res["p_adj"] = holm(res["p_raw"])
        q_two, q_one = stats.t.ppf(1 - a / (2 * m), df), stats.t.ppf(1 - a / m, df)
        if cfg.delta is not None:
            res["p_delta_adj"] = holm(res["p_delta_raw"])
        res["adjustment"] = "Holm (simultaneous bounds: Bonferroni)"
    else:
        sds = {g: x.std(ddof=1) for g, x in groups.items()}
        ns = {g: len(x) for g, x in groups.items()}
        T = simulate_welch_t(sds, ns, control, cfg.n_sim_maxt, rng)
        M_abs, M_up, M_dn = np.abs(T).max(1), T.max(1), (-T).max(1)
        c_two, c_one_up, c_one_dn = (np.quantile(M_abs, 1 - a), np.quantile(M_up, 1 - a),
                                     np.quantile(M_dn, 1 - a))
        q_two = np.full(m, c_two)
        q_one = np.full(m, c_one_up if cfg.direction != "less" else c_one_dn)
        Mdir = {"two-sided": M_abs, "greater": M_up, "less": M_dn}[cfg.direction]
        est = {"two-sided": np.abs(t), "greater": t, "less": -t}[cfg.direction]
        res["p_adj"] = _p_maxt(Mdir, est)
        if cfg.delta is not None:
            est_d = {"two-sided": (np.abs(d) - cfg.delta) / se, "greater": (d - cfg.delta) / se,
                     "less": (-d - cfg.delta) / se}[cfg.direction]
            res["p_delta_adj"] = _p_maxt(Mdir, est_d)
        res["adjustment"] = f"max-t parametric Welch ({cfg.n_sim_maxt} sim.)"
        res.attrs["maxt_critical"] = {"two-sided": c_two, "greater": c_one_up, "less": c_one_dn}
    lo, hi = _bounds(d, se, q_two, q_one, cfg.direction)
    res["ci_sim_lower"], res["ci_sim_upper"] = lo, hi
    # one-sided simultaneous bounds on both sides (TOST / max compatible effect)
    q1_up = q_one if cfg.adjustment == "holm" else np.full(m, res.attrs["maxt_critical"]["greater"])
    q1_dn = q_one if cfg.adjustment == "holm" else np.full(m, res.attrs["maxt_critical"]["less"])
    res["eq_lower"], res["eq_upper"] = d - q1_dn * se, d + q1_up * se
    res["sidedness"] = cfg.sidedness
    return res


# ---------------------------------------------------------------------------
# Dunnett (pooled variance; valid only with similar variances)
# ---------------------------------------------------------------------------
_ALT = {"two-sided": "two-sided", "greater": "greater", "less": "less"}


def compare_dunnett(groups: dict, control: str, cfg: InferenceConfig, rng) -> pd.DataFrame:
    """Dunnett with the variance pooled over ALL groups. With a max/min
    variance ratio > 4 its bounds for the dispersed groups are falsely narrow.
    Hedges' g is meaningful only here."""
    c = groups[control]
    nc, mc = len(c), c.mean()
    trt = [g for g in groups if g != control]
    samples = [groups[g] for g in trt]
    r = stats.dunnett(*samples, control=c, alternative=_ALT[cfg.direction], random_state=rng)
    ci = r.confidence_interval(confidence_level=1 - cfg.alpha)
    r_up = stats.dunnett(*samples, control=c, alternative="greater", random_state=rng)
    r_dn = stats.dunnett(*samples, control=c, alternative="less", random_state=rng)
    eq_lo = r_up.confidence_interval(1 - cfg.alpha).low
    eq_hi = r_dn.confidence_interval(1 - cfg.alpha).high
    N, k = sum(len(x) for x in groups.values()), len(groups)
    df = N - k
    mse = sum((len(x) - 1) * x.var(ddof=1) for x in groups.values()) / df
    rows = []
    for i, g in enumerate(trt):
        x = groups[g]
        nt, mt, vt = len(x), x.mean(), x.var(ddof=1)
        d = mt - mc
        se = np.sqrt(mse * (1 / nt + 1 / nc))
        sp = np.sqrt(((nt - 1) * vt + (nc - 1) * c.var(ddof=1)) / (nt + nc - 2))
        J = 1 - 3 / (4 * (nt + nc) - 9)
        rows.append({"treatment": g, "n_trt": nt, "n_ctrl": nc, "mean_trt": mt, "mean_ctrl": mc,
                     "difference": d, "se": se, "df": df, "t": d / se,
                     "p_raw": float(p_from_t(d / se, df, cfg.direction)), "p_adj": r.pvalue[i],
                     "ci_sim_lower": ci.low[i], "ci_sim_upper": ci.high[i],
                     "eq_lower": eq_lo[i], "eq_upper": eq_hi[i], "hedges_g": J * d / sp})
    res = pd.DataFrame(rows)
    a = cfg.alpha
    lo, hi = _bounds(res["difference"].to_numpy(), res["se"].to_numpy(),
                     stats.t.ppf(1 - a / 2, df), stats.t.ppf(1 - a, df), cfg.direction)
    res.insert(res.columns.get_loc("p_raw"), "ci_ind_lower", lo)
    res.insert(res.columns.get_loc("p_raw"), "ci_ind_upper", hi)
    if cfg.delta is not None:
        res["p_delta_raw"] = p_delta(res["difference"].to_numpy(), res["se"].to_numpy(), df,
                                     cfg.delta, cfg.direction)
        res["p_delta_adj"] = holm(res["p_delta_raw"])
    res["adjustment"] = "Dunnett (test against δ: Holm)"
    res["sidedness"] = cfg.sidedness
    return res


# ---------------------------------------------------------------------------
# Brunner–Munzel with studentized permutation p (Neubert & Brunner 2007)
# ---------------------------------------------------------------------------
def brunner_munzel(x, y):
    """x = control, y = treated. Returns W, df, p̂, SE(p̂);
    p̂ = P(Ctrl < Trt) + 0.5 P(tie); W > 0 if the treated group tends to be larger."""
    nx, ny = len(x), len(y)
    rc = stats.rankdata(np.concatenate([x, y]))
    rcx, rcy = rc[:nx], rc[nx:]
    rx, ry = stats.rankdata(x), stats.rankdata(y)
    mx, my = rcx.mean(), rcy.mean()
    Sx = ((rcx - rx - mx + (nx + 1) / 2) ** 2).sum() / (nx - 1)
    Sy = ((rcy - ry - my + (ny + 1) / 2) ** 2).sum() / (ny - 1)
    den = nx * Sx + ny * Sy
    phat = (my - (ny + 1) / 2) / nx
    num = nx * ny * (phat - 0.5)
    if den <= 1e-12:                      # complete separation
        W = np.sign(num) * np.inf if num != 0 else 0.0
        df = np.nan
    else:
        W = num / np.sqrt(den)
        a, b = (nx * Sx) ** 2 / (ny - 1), (ny * Sy) ** 2 / (nx - 1)
        df = den ** 2 / (a + b) if (a + b) > 0 else np.nan
    return W, df, phat, np.sqrt(den) / (nx * ny)


def _bm_W_batch(z, rc, masks):
    """Vectorized Brunner–Munzel W for many splits of the pooled sample z.
    masks: (B, N) boolean, True = control. rc: pooled ranks of z."""
    B, N = masks.shape
    nx = int(masks[0].sum())
    ny = N - nx
    order = np.argsort(~masks, axis=1, kind="stable")      # control indices first
    ix, iy = order[:, :nx], order[:, nx:]
    X, Y = z[ix], z[iy]
    rcx, rcy = rc[ix], rc[iy]
    rx, ry = stats.rankdata(X, axis=1), stats.rankdata(Y, axis=1)
    mx, my = rcx.mean(1), rcy.mean(1)
    Sx = ((rcx - rx - mx[:, None] + (nx + 1) / 2) ** 2).sum(1) / (nx - 1)
    Sy = ((rcy - ry - my[:, None] + (ny + 1) / 2) ** 2).sum(1) / (ny - 1)
    den = nx * Sx + ny * Sy
    phat = (my - (ny + 1) / 2) / nx
    num = nx * ny * (phat - 0.5)
    with np.errstate(divide="ignore", invalid="ignore"):
        W = np.where(den <= 1e-12, np.sign(num) * np.inf, num / np.sqrt(den))
    W[(den <= 1e-12) & (num == 0)] = 0.0
    return W


def _bm_perm_p(x, y, rng, direction, n_mc, chunk=20000):
    """Studentized permutation p (exact enumeration up to MAX_EXACT_PERMUTATIONS
    splits, Monte Carlo above)."""
    f = {"two-sided": np.abs, "greater": lambda w: w, "less": lambda w: -w}[direction]
    W_obs = f(np.array([brunner_munzel(x, y)[0]]))[0]
    z = np.concatenate([x, y])
    N, nx = len(z), len(x)
    rc = stats.rankdata(z)
    total = comb(N, nx)
    thr = W_obs * (1 - 1e-10 if W_obs >= 0 else 1 + 1e-10)
    count = 0
    if total <= MAX_EXACT_PERMUTATIONS:
        it = combinations(range(N), nx)
        while True:
            block = list(__import__("itertools").islice(it, chunk))
            if not block:
                break
            masks = np.zeros((len(block), N), bool)
            masks[np.repeat(np.arange(len(block)), nx), np.array(block).ravel()] = True
            count += int((f(_bm_W_batch(z, rc, masks)) >= thr).sum())
        return count / total, "exact", (2 if direction == "two-sided" else 1) / total
    done = 0
    while done < n_mc:
        b = min(chunk, n_mc - done)
        keys = rng.random((b, N))
        masks = np.zeros((b, N), bool)
        masks[np.repeat(np.arange(b), nx), np.argsort(keys, axis=1)[:, :nx].ravel()] = True
        count += int((f(_bm_W_batch(z, rc, masks)) >= thr).sum())
        done += b
    return (count + 1) / (n_mc + 1), f"Monte Carlo ({n_mc})", 1 / (n_mc + 1)


def compare_bm(groups: dict, control: str, cfg: InferenceConfig, rng) -> pd.DataFrame:
    """Brunner–Munzel vs control, permutation p + Holm. Answers a different
    question than Welch (stochastic dominance, p̂ ≠ 0.5); δ does not apply.
    CIs of p̂ are asymptotic (approximate at n < 10; not estimable under
    complete separation)."""
    c = groups[control]
    rows = []
    for g in [g for g in groups if g != control]:
        x = groups[g]
        W, df, ph, se = brunner_munzel(c, x)
        p, kind, pmin = _bm_perm_p(c, x, rng, cfg.direction, cfg.n_perm_mc)
        if np.isfinite(df) and se > 0:
            if cfg.direction == "two-sided":
                q = stats.t.ppf(1 - cfg.alpha / 2, df)
                lo, hi = max(0.0, ph - q * se), min(1.0, ph + q * se)
            else:
                q = stats.t.ppf(1 - cfg.alpha, df)
                lo, hi = ((max(0.0, ph - q * se), 1.0) if cfg.direction == "greater"
                          else (0.0, min(1.0, ph + q * se)))
        else:
            lo = hi = np.nan
        rows.append({"treatment": g, "n_trt": len(x), "n_ctrl": len(c), "median_trt": np.median(x),
                     "median_ctrl": np.median(c), "median_difference": np.median(x) - np.median(c),
                     "p_hat": ph, "ci_phat_lower": lo, "ci_phat_upper": hi, "W": W, "df": df,
                     "p_raw": p, "p_min_attainable": pmin, "permutation": kind})
    res = pd.DataFrame(rows)
    res["p_adj"] = holm(res["p_raw"])
    res["adjustment"] = "Holm"
    res["sidedness"] = cfg.sidedness
    return res


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------
LABELS = {
    "relevant": "RELEVANT (effect > δ)",
    "diff_negl": "DIFFERENT BUT NEGLIGIBLE (< δ)",
    "diff_notest": "DIFFERENT; RELEVANCE NOT ESTABLISHED",
    "negligible": "NEGLIGIBLE (equivalence within δ)",
    "inconclusive": "INCONCLUSIVE (compatible with 0 and with δ)",
    "different": "DIFFERENT FROM CONTROL",
    "none": "NO DIFFERENCE DETECTED",
    "dominance": "STOCHASTIC DOMINANCE (p̂ ≠ 0.5)",
}


def _negligible(eq_lo, eq_hi, delta, direction):
    if direction == "two-sided":
        return (eq_lo > -delta) and (eq_hi < delta)
    if direction == "greater":
        return eq_hi < delta
    return eq_lo > -delta


def classify(res: pd.DataFrame, cfg: InferenceConfig) -> pd.DataFrame:
    res = res.copy()
    res["significant"] = res["p_adj"] < cfg.alpha
    if "p_hat" in res:
        res["classification"] = [LABELS["dominance"] if s else LABELS["none"] for s in res["significant"]]
        return res
    res["max_compatible_effect"] = _max_compatible(res["ci_sim_lower"].to_numpy(), res["ci_sim_upper"].to_numpy(),
                                                   res["eq_lower"].to_numpy(), res["eq_upper"].to_numpy(),
                                                   cfg.direction)
    out = []
    for _, r in res.iterrows():
        dist = r["significant"]
        if cfg.delta is None:
            out.append(LABELS["different"] if dist else LABELS["none"])
            continue
        rel = r["p_delta_adj"] < cfg.alpha
        negl = _negligible(r["eq_lower"], r["eq_upper"], cfg.delta, cfg.direction)
        if rel:
            out.append(LABELS["relevant"])
        elif dist and negl:
            out.append(LABELS["diff_negl"])
        elif dist:
            out.append(LABELS["diff_notest"])
        elif negl:
            out.append(LABELS["negligible"])
        else:
            out.append(LABELS["inconclusive"])
    res["classification"] = out
    return res


METHODS = {"welch": compare_welch, "dunnett": compare_dunnett, "brunner_munzel": compare_bm}
METHOD_NAMES = {"welch": "Welch t", "dunnett": "Dunnett",
                "brunner_munzel": "Brunner–Munzel (permutation) + Holm"}


def compare(groups, control, method, cfg, rng) -> pd.DataFrame:
    return classify(METHODS[method](groups, control, cfg, rng), cfg)


def bound_consistency_warnings(res: pd.DataFrame, cfg: InferenceConfig) -> list[RunWarning]:
    """Holm decisions vs Bonferroni simultaneous bounds, with matched sidedness.
    (Holm is more powerful than Bonferroni, so they can disagree.)"""
    if "ci_sim_lower" not in res or not str(res["adjustment"].iloc[0]).startswith("Holm"):
        return []
    w = []
    lo, hi = res["ci_sim_lower"], res["ci_sim_upper"]
    excl0 = (lo > 0) | (hi < 0)
    bad = res[res["significant"] & ~excl0]
    if len(bad):
        side = "bound" if cfg.direction != "two-sided" else "interval"
        w.append(RunWarning("INFER_HOLM_BOUND_ZERO",
                            f"Holm declares significant but the {cfg.sidedness} Bonferroni simultaneous {side} "
                            f"does not exclude 0 for: {', '.join(bad['treatment'])}. A consequence of Holm being "
                            "more powerful; pre-specify max-t for decisions and bounds that always agree.",
                            treatments=tuple(bad["treatment"])))
    if cfg.delta is not None and "p_delta_adj" in res:
        beyond = (lo > cfg.delta) | (hi < -cfg.delta)
        bad = res[(res["p_delta_adj"] < cfg.alpha) & ~beyond]
        if len(bad):
            w.append(RunWarning("INFER_HOLM_BOUND_DELTA",
                                f"Holm declares 'effect > δ' but the simultaneous bound does not exceed δ for: "
                                f"{', '.join(bad['treatment'])}.",
                                treatments=tuple(bad["treatment"])))
    return w


# ---------------------------------------------------------------------------
# Omnibus (informative only)
# ---------------------------------------------------------------------------
def welch_anova(groups):
    x = list(groups.values())
    k = len(x)
    n = np.array([len(v) for v in x], dtype=float)
    m = np.array([v.mean() for v in x])
    w = n / np.array([v.var(ddof=1) for v in x])
    W = w.sum()
    mw = (w * m).sum() / W
    A = (w * (m - mw) ** 2).sum() / (k - 1)
    lam = ((1 - w / W) ** 2 / (n - 1)).sum()
    F = A / (1 + 2 * (k - 2) / (k ** 2 - 1) * lam)
    df2 = (k ** 2 - 1) / (3 * lam)
    return F, k - 1, df2, stats.f.sf(F, k - 1, df2)


def omnibus(groups, method) -> pd.DataFrame:
    """Omnibus of the same type as the method. It does NOT gate the comparisons."""
    if method == "welch":
        F, g1, g2, p = welch_anova(groups)
        return pd.DataFrame([{"test": "Welch ANOVA", "statistic": F, "df1": g1, "df2": g2, "p": p}])
    if method == "dunnett":
        F, p = stats.f_oneway(*groups.values())
        N = sum(len(x) for x in groups.values())
        return pd.DataFrame([{"test": "classical ANOVA", "statistic": F, "df1": len(groups) - 1,
                              "df2": N - len(groups), "p": p}])
    H, p = stats.kruskal(*groups.values())
    return pd.DataFrame([{"test": "Kruskal–Wallis", "statistic": H, "df1": len(groups) - 1,
                          "df2": np.nan, "p": p}])


def concordance(results: dict, invalid: dict | None = None) -> pd.DataFrame:
    """Conclusion for H0: Δ = 0 under each method. Sensitivity only: if they
    disagree, report the primary and declare the disagreement.
    invalid: {method: reason} for methods whose assumptions are known to fail
    on these data; they are shown but ignored by the 'concordant' column."""
    invalid = invalid or {}
    keys = list(results)
    base = results[keys[0]][["treatment"]].copy()
    for m in keys:
        base[f"p_adj_{m}"] = results[m]["p_adj"].to_numpy()
        base[f"significant_{m}"] = results[m]["significant"].to_numpy()
    valid_cols = [f"significant_{m}" for m in keys if m not in invalid]
    base["concordant"] = base[valid_cols].nunique(axis=1) == 1
    for m, why in invalid.items():
        base[f"note_{m}"] = f"not counted: {why}"
    return base
