"""Figures (PNG). All labels in English."""

from __future__ import annotations

import numpy as np
import pandas as pd

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

BLUE, RED, GREY = "#2a6f97", "#c0392b", "0.45"


def _save(fig, path):
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return path


def raw_data(fam, masks, units, path, title_suffix=""):
    rng = np.random.default_rng(0)
    groups, blocks = fam.groups, fam.blocks
    fig, ax = plt.subplots(figsize=(1.6 + 0.95 * len(groups), 4.8))
    if blocks is not None:
        allb = sorted(set(np.concatenate(list(blocks.values()))))
        cmap = plt.get_cmap("tab20")
        bcol = {b: cmap(i % 20) for i, b in enumerate(allb)}
    for i, (g, x) in enumerate(groups.items()):
        jit = rng.uniform(-0.12, 0.12, len(x))
        m = masks[g]
        cols = ([GREY if i == 0 else BLUE] * len(x)) if blocks is None else [bcol[b] for b in blocks[g]]
        for j in range(len(x)):
            ax.scatter(i + jit[j], x[j], s=46 if m[j] else 24, marker="x" if m[j] else "o",
                       color=RED if m[j] else cols[j], alpha=0.9, zorder=4 if m[j] else 3)
        ax.errorbar(i + 0.3, x.mean(), yerr=x.std(ddof=1), fmt="_", color="k", capsize=4,
                    markersize=12, zorder=5)
    if blocks is not None:
        for b, col in bcol.items():
            ax.scatter([], [], color=col, s=24, label=f"block {b}")
        ax.legend(frameon=False, fontsize=7, loc="center left", bbox_to_anchor=(1, 0.5))
    ax.set_xticks(range(len(groups)))
    ax.set_xticklabels(list(groups), rotation=45, ha="right")
    ax.set_ylabel(f"response{f' ({units})' if units else ''}")
    ax.set_title(f"Raw data (mean ± SD; red x = flagged){title_suffix}", fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    return _save(fig, path)


def qq(qqd, p_cal, path):
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.fill_between(qqd["ref"], qqd["envelope"][0], qqd["envelope"][1], color="0.92",
                    label="95 % simultaneous envelope")
    ax.fill_between(qqd["ref"], qqd["band"][0], qqd["band"][1], color="0.80",
                    label="95 % pointwise band (~5 % outside expected)")
    ax.plot(qqd["ref"], qqd["ref"], color="0.5", lw=1)
    ax.plot(qqd["ref"], qqd["obs"], "o", ms=4, color=BLUE)
    ax.set_xlabel("expected quantile (simulated with the same n)")
    ax.set_ylabel("observed standardized residual")
    ax.set_title(f"Calibrated Q–Q (calibrated p = {p_cal:.3g})", fontsize=10)
    ax.legend(frameon=False, fontsize=7, loc="upper left")
    return _save(fig, path)


def residuals(groups, path):
    rng = np.random.default_rng(1)
    means = np.array([x.mean() for x in groups.values()])
    sds = np.array([x.std(ddof=1) for x in groups.values()])
    w = 0.01 * (np.ptp(means) or 1)
    fig, axs = plt.subplots(1, 2, figsize=(10, 4.2))
    for g, x in groups.items():
        axs[0].scatter(x.mean() + rng.uniform(-w, w, len(x)), x - x.mean(), s=18)
    axs[0].axhline(0, color="0.5", lw=1)
    axs[0].set_xlabel("group mean")
    axs[0].set_ylabel("raw residual (x − mean)")
    axs[0].set_title("Residuals vs fitted: funnel = unequal variances", fontsize=10)
    axs[1].scatter(np.abs(means), sds, color=BLUE)
    for g, mx, s in zip(groups, np.abs(means), sds):
        axs[1].annotate(g, (mx, s), fontsize=7, xytext=(3, 3), textcoords="offset points")
    axs[1].set_xlabel("|mean|")
    axs[1].set_ylabel("SD")
    axs[1].set_title("Mean–dispersion relation (for planning)", fontsize=10)
    for a in axs:
        a.spines[["top", "right"]].set_visible(False)
    return _save(fig, path)


def estimates(res, cfg, title, units, path):
    y = np.arange(len(res))[::-1]
    fig, ax = plt.subplots(figsize=(7.2, 0.55 * len(res) + 1.8))
    if "p_hat" in res:
        ax.hlines(y, res["ci_phat_lower"], res["ci_phat_upper"], color=BLUE, lw=3,
                  label=f"asymptotic CI of p̂ ({cfg.sidedness})")
        ax.plot(res["p_hat"], y, "o", color="k")
        ax.axvline(0.5, color="0.4", lw=1, ls="--")
        ax.set_xlabel("p̂ = P(treated > control)")
        ax.set_xlim(-0.02, 1.02)
    else:
        lo_s, hi_s = res["ci_sim_lower"].to_numpy(float), res["ci_sim_upper"].to_numpy(float)
        lo_i, hi_i = res["ci_ind_lower"].to_numpy(float), res["ci_ind_upper"].to_numpy(float)
        finite = np.concatenate([v[np.isfinite(v)] for v in (lo_s, hi_s, lo_i, hi_i, res["difference"].to_numpy())])
        span = np.ptp(finite) or 1
        xmin, xmax = finite.min() - 0.08 * span, finite.max() + 0.08 * span
        if cfg.delta is not None:
            xmin, xmax = min(xmin, -cfg.delta * 1.1), max(xmax, cfg.delta * 1.1)
        clip = lambda v: np.clip(v, xmin, xmax)
        ax.hlines(y, clip(lo_s), clip(hi_s), color="0.6", lw=1.3, label=f"simultaneous ({cfg.sidedness})")
        ax.hlines(y, clip(lo_i), clip(hi_i), color=BLUE, lw=3.5, label=f"individual ({cfg.sidedness})")
        for arr, xe, mk in ((hi_s, xmax, ">"), (lo_s, xmin, "<")):
            inf = ~np.isfinite(arr)
            if inf.any():
                ax.plot(np.full(inf.sum(), xe), y[inf], mk, color="0.6", ms=6)
        ax.plot(res["difference"], y, "o", color="k", zorder=3)
        ax.axvline(0, color="0.4", lw=1)
        if cfg.delta is not None:
            sides = {"two-sided": (-cfg.delta, cfg.delta), "greater": (cfg.delta,),
                     "less": (-cfg.delta,)}[cfg.direction]
            for i, v in enumerate(sides):
                ax.axvline(v, color=RED, lw=1, ls="--", label="δ" if i == 0 else None)
        ax.set_xlim(xmin, xmax)
        ax.set_xlabel(f"difference vs control{f' ({units})' if units else ''}")
    ax.set_yticks(y)
    ax.set_yticklabels(res["treatment"])
    ax.set_title(title, fontsize=9)
    ax.legend(frameon=False, fontsize=7, loc="best")
    ax.spines[["top", "right"]].set_visible(False)
    return _save(fig, path)


def block_means(long, control, path):
    piv = long.groupby(["group", "block"])["value"].mean().unstack()
    piv = piv.reindex(list(dict.fromkeys(long["group"])))
    fig, ax = plt.subplots(figsize=(1.5 + 0.7 * piv.shape[1], 4.5))
    xs = np.arange(piv.shape[1])
    for g in piv.index:
        ax.plot(xs, piv.loc[g].to_numpy(), marker="o", lw=2.8 if g == control else 1.2,
                color="k" if g == control else None, label=g)
    ax.set_xticks(xs)
    ax.set_xticklabels(piv.columns, rotation=45, ha="right")
    ax.set_xlabel("block")
    ax.set_ylabel("mean per block")
    ax.set_title("Block means: parallel lines = additive block effect", fontsize=10)
    ax.legend(frameon=False, fontsize=7, loc="center left", bbox_to_anchor=(1, 0.5))
    ax.spines[["top", "right"]].set_visible(False)
    return _save(fig, path)


def precision_plot(prec, cfg, power, units, path):
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    cmap = plt.get_cmap("tab10")
    for i, (g, d) in enumerate(prec.groupby("treatment", sort=False)):
        for lab, ls in (("obs", "-"), ("cons", "--")):
            s = d[d["sd_type"] == lab]
            ax.plot(s["n_per_group"], s["mde"], ls, color=cmap(i % 10), label=g if lab == "obs" else None)
    if cfg.delta is not None:
        ax.axhline(cfg.delta, color=RED, lw=1, ls=":", label="δ")
    ax.set_xlabel("independent n per group")
    ax.set_ylabel(f"MDE at {power:.0%} power{f' ({units})' if units else ''}")
    ax.set_title(f"Prospective precision, {prec['sidedness'].iloc[0]} "
                 "(— observed SD, -- conservative SD)", fontsize=9)
    ax.legend(frameon=False, fontsize=7, loc="center left", bbox_to_anchor=(1, 0.5))
    ax.spines[["top", "right"]].set_visible(False)
    return _save(fig, path)


def all_figures(fr, eff, outdir, stem):
    units = eff["response"]["units"]
    figs = {}
    figs["raw_data"] = raw_data(fr.fam, fr.plot_data["masks"], units, outdir / f"{stem}_raw_data.png")
    figs["qq_calibrated"] = qq(fr.plot_data["qq"], fr.globals["normality"]["p_calibrated"],
                               outdir / f"{stem}_qq_calibrated.png")
    figs["residuals"] = residuals(fr.fam.groups, outdir / f"{stem}_residuals.png")
    figs["estimates"] = estimates(fr.primary, fr.cfg, f"{fr.method_name} vs '{fr.control}'", units,
                                  outdir / f"{stem}_estimates.png")
    figs["precision"] = precision_plot(fr.tables["precision"], fr.cfg, eff["analysis"]["power"], units,
                                       outdir / f"{stem}_precision.png")
    if fr.plot_data.get("block_long") is not None:
        figs["block_means"] = block_means(fr.plot_data["block_long"], fr.control,
                                          outdir / f"{stem}_block_means.png")
    return figs
