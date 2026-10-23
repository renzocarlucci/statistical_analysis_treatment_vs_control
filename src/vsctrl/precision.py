"""Prospective precision: minimum detectable effect (MDE) for the NEXT
experiment. Not post hoc ('observed') power, which is a transformation of p.

MDE = smallest true Δ detected with the requested power, n equal per group,
Welch t, with the SAME sidedness and adjustment as the plan:
  * holm: the first Holm step (α/m), conservative;
  * maxt: the simulated max-t critical value at that n.
SD_obs: observed SDs (optimistic: with n = 5 an SD can be badly
underestimated). SD_cons: 80 % upper confidence limit of each SD (plan with
this). To show 'effect > δ' the true effect must be about δ + MDE.
Assumes independence: with clustering, multiply n by the design effect, and
increase BLOCKS, not measurements per block.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import optimize, stats

from .inference import simulate_welch_t, welch_df

N_GRID = [3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30]


def _mde(se, df, tcrit, power):
    ncp = optimize.brentq(lambda d: stats.nct.sf(tcrit, df, d) - power, 0, 200)
    return ncp * se


def _sd_cons(x):
    n = len(x)
    return x.std(ddof=1) * np.sqrt((n - 1) / stats.chi2.ppf(0.20, n - 1))


def precision(groups: dict, control: str, alpha: float, direction: str, adjustment: str,
              power: float, delta: float | None, rng=None, n_sim: int = 20000) -> pd.DataFrame:
    trt = [g for g in groups if g != control]
    m = len(trt)
    one_sided = direction != "two-sided"
    c = groups[control]
    sd_sets = {"obs": {g: x.std(ddof=1) for g, x in groups.items()},
               "cons": {g: _sd_cons(x) for g, x in groups.items()}}
    crit_maxt = {}
    if adjustment == "maxt":
        for lab, sds in sd_sets.items():
            for n in N_GRID:
                T = simulate_welch_t(sds, {g: n for g in groups}, control, n_sim, rng)
                M = T.max(1) if one_sided else np.abs(T).max(1)
                crit_maxt[(lab, n)] = np.quantile(M, 1 - alpha)
    rows = []
    for g in trt:
        for lab, sds in sd_sets.items():
            st, sc = sds[g], sds[control]
            for n in N_GRID:
                se = np.sqrt(st ** 2 / n + sc ** 2 / n)
                df = welch_df(st ** 2, n, sc ** 2, n)
                if adjustment == "maxt":
                    tcrit = crit_maxt[(lab, n)]
                else:
                    tcrit = stats.t.ppf(1 - alpha / m / (1 if one_sided else 2), df)
                rows.append({"treatment": g, "sd_type": lab, "sd_trt": st, "sd_ctrl": sc,
                             "n_per_group": n, "mde": _mde(se, df, tcrit, power),
                             "sidedness": "two-sided" if not one_sided else f"one-sided ({direction})",
                             "adjustment": "max-t" if adjustment == "maxt" else "Holm first step (α/m)"})
    t = pd.DataFrame(rows)
    if delta is not None:
        t["true_effect_needed_to_show_gt_delta"] = t["mde"] + delta
    return t
