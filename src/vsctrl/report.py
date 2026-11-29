"""Reports: Excel workbook (README sheet first), interpretation text,
self-contained HTML, run manifest."""

from __future__ import annotations

import base64
import html
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .warn import CATEGORIES


def group_warnings(warnings) -> list:
    """[(heading, warnings)] in CATEGORIES order. A heading with no warnings is
    omitted; within a heading the original order is kept."""
    return [(head, [w for w in warnings if w.category == cat]) for cat, head in CATEGORIES.items()
            if any(w.category == cat for w in warnings)]


def by_category(warnings) -> list:
    """The warnings ordered by category (CATEGORIES order), then original order."""
    return [w for _, ws in group_warnings(warnings) for w in ws]


def warning_section(title, warnings) -> list:
    """Text lines of a warnings section, grouped under category headings."""
    L = ["", title]
    for head, ws in group_warnings(warnings):
        L += [f" {head}:"] + [f" - {w.message}" for w in ws]
    return L

README_SHEET = [
    ("run", "Run label, plan hash and date, data hashes, overrides, versions, seed.",
     "Paste into the analysis record. Only a PRIMARY run is the pre-specified result; "
     "'PLAN WRITTEN AFTER DATA WERE SEEN' cannot be called pre-specified; SENSITIVITY runs are never primary."),
    ("plan_vs_run", "Every plan field that differs in this run.", "Empty for a primary run."),
    ("comparisons", "PRIMARY analysis of this run.",
     "difference = Δ in response units. ci_ind_*: individual; ci_sim_*: simultaneous (family). "
     "Bounds have the same sidedness as the test (an infinite bound = one-sided). p_adj: H0 Δ = 0. "
     "p_delta_adj: H0 effect ≤ δ. eq_lower/eq_upper: one-sided simultaneous bounds used for negligibility "
     "(TOST). max_compatible_effect: 'no effect larger than X' at family level. classification: see guide."),
    ("concordance", "Conclusion for H0: Δ = 0 with Welch, Brunner–Munzel and Dunnett.",
     "Sensitivity. Methods invalid for these data are shown but not counted. NEVER choose the method by significance."),
    ("sens_flagged", "Primary repeated without robust-z flagged values.",
     "conclusion_changes = TRUE -> fragile result. Do not report the version without them unless a technical cause is documented."),
    ("sens_excluded", "Primary repeated including technically excluded rows.", "Shows the influence of the exclusions."),
    ("block_table / block_summary / block_global", "Design group × block, ICC, design effect.",
     "Empty control cells or groups without shared blocks = confounding. Design effect > 1.5 = per-measurement analysis anticonservative."),
    ("within_block_contrasts", "Block as experimental unit: treatment − control within each block, t across blocks, Holm.",
     "If it differs from the primary, the conclusion depends on assuming independence."),
    ("gaps", "Largest gap per group: calibrated statistic and 'gap ≥ relevant gap'.",
     "A flag means the mean may not summarize the group. Never a reason to exclude."),
    ("colocation", "Flagged values per block (or spreadsheet row).",
     "Several flags in one session point to a common technical cause. Rows are meaningful only if they are sessions."),
    ("omnibus", "ANOVA of the same type.", "Informative; gates nothing."),
    ("variances / variances_global", "Brown–Forsythe and variance ratios.",
     "Read the ratios; a non-significant test does not mean equal variances at small n."),
    ("mean_variance", "SD vs mean.", "For planning a transformation of the next study only."),
    ("normality / normality_global", "Shapiro: classical and calibrated p; Q–Q band counts.",
     "Use the calibrated p and the simultaneous envelope; ~5 % of points outside the pointwise band is expected."),
    ("outliers", "Values with |robust z| > threshold.", "An alert, not a test."),
    ("range", "Proximity to bounds and values beyond them.", "Ceiling/floor = cannot be graded at this concentration."),
    ("precision", "Prospective MDE by n, same sidedness and adjustment as the plan.",
     "Plan with sd_type = cons. For the NEXT experiment, not post hoc power."),
    ("descriptives", "Mean, SD, 95 % CI of the mean, median, MAD.", ""),
    ("warnings", "Everything that needs attention before reporting.", "Always read."),
]

CHECKLIST = """
CHECKLIST BEFORE REPORTING
 [ ] What is one n? Independent units, or measurements within the same day/batch?
 [ ] Does every treatment share blocks with the control? (design table)
 [ ] Were method, family, δ, direction and exclusions fixed BEFORE seeing the data? (run label)
 [ ] Is δ justified by biology/pharmacology (not by assay noise)?
 [ ] Do exclusions follow documented technical criteria only (never robust z)?
 [ ] Is the conclusion stable across: sensitivity without flagged values, method
     concordance and (if blocks exist) the within-block analysis?
 [ ] Any group at ceiling/floor? -> not gradable at this concentration.
 [ ] Any group whose mean is not a meaningful summary (gaps)? -> report its values.
 [ ] Nulls reported as 'no effect larger than X', never as 'inactive'.
 [ ] No claim of potency, potency ranking or potency-ratio selectivity from one concentration.
 [ ] Measurement protocol reported (it defines the estimand).
"""

BETWEEN_FAMILY_WARNING = (
    "BETWEEN-FAMILY COMPARISONS WERE NOT TESTED. Each family has its own error control; a treatment "
    "that differs from control in one family and not in another has NOT been shown to differ between "
    "families. A difference in % effect at a single concentration is not a potency ratio (selectivity in "
    "the usual IC50-ratio sense): it depends on where that concentration lies on each concentration–"
    "response curve and on ceiling/floor compression, and the assays are comparable only to the extent "
    "that protocol and normalization were matched.")


def _fmt(v, nd=3):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "NA"
    if isinstance(v, (float, np.floating)):
        if np.isinf(v):
            return "∞" if v > 0 else "−∞"
        return f"{v:.{nd}g}"
    return str(v)


def interpretation_lines(fr, label, warnings: bool = True):
    """Interpretation text of one family. warnings=False (report.html) replaces
    the WARNINGS section by a pointer to the page's warnings list."""
    cfg = fr.cfg
    P = round(100 * (1 - cfg.alpha))
    L = [f"Family: {fr.name}" if fr.name else "",
         f"{fr.method_name} vs '{fr.control}' | α = {cfg.alpha} | {cfg.sidedness} | "
         f"δ = {cfg.delta if cfg.delta is not None else 'not defined'}", ""]
    if cfg.delta is None:
        L.append("Without δ only 'different from 0' vs 'not detected' can be distinguished. To decide "
                 "relevance (screening), define δ BEFORE seeing the data.")
    for _, r in fr.primary.iterrows():
        if "p_hat" in fr.primary:
            L.append(f"- {r['treatment']}: p̂ = {r['p_hat']:.3f} [{P}% CI {_fmt(r['ci_phat_lower'])}, "
                     f"{_fmt(r['ci_phat_upper'])}], adjusted p = {r['p_adj']:.3g} -> {r['classification']}.")
        else:
            L.append(f"- {r['treatment']}: Δ = {r['difference']:.3g} [{P}% individual {_fmt(r['ci_ind_lower'])}, "
                     f"{_fmt(r['ci_ind_upper'])}; simultaneous {_fmt(r['ci_sim_lower'])}, {_fmt(r['ci_sim_upper'])}], "
                     f"adjusted p = {r['p_adj']:.3g} -> {r['classification']}. At family level, "
                     f"{'|Δ|' if cfg.direction == 'two-sided' else 'the effect'} ≤ {_fmt(r['max_compatible_effect'])}.")
    L += [""] + fr.extras
    if fr.warnings and warnings:
        L += warning_section("WARNINGS", fr.warnings)
    elif fr.warnings:
        L += ["", "Warnings: see 'Warnings (read first)'."]
    return [l for l in L]


def plan_diff_table(spec) -> pd.DataFrame:
    if spec.plan is None:
        return pd.DataFrame([{"field": "(no plan)", "plan": "", "run": "all options from the command line"}])
    from .plan import get
    rows = [{"field": k, "plan": repr(get(spec.plan.data, k)), "run": repr(v)} for k, v in spec.overrides.items()]
    rows += [{"field": k, "plan": repr(get(spec.plan.data, k)), "run": repr(get(spec.effective, k))}
             for k in spec.auto_filled]
    return pd.DataFrame(rows, columns=["field", "plan", "run"])


def write_excel(path, fr, manifest_rows, diff, warnings_all):
    with pd.ExcelWriter(path) as w:
        pd.DataFrame(README_SHEET, columns=["sheet", "content", "how_to_read"]).to_excel(
            w, sheet_name="README", index=False)
        pd.DataFrame(manifest_rows, columns=["field", "value"]).to_excel(w, sheet_name="run", index=False)
        diff.to_excel(w, sheet_name="plan_vs_run", index=False)
        for name, t in fr.tables.items():
            idx = name == "block_table"
            t.to_excel(w, sheet_name=name[:31], index=idx, inf_rep="inf")
        ws = by_category(warnings_all)
        pd.DataFrame({"warning": [x.message for x in ws], "code": [x.code for x in ws],
                      "category": [x.category for x in ws]},
                     columns=["warning", "code", "category"]).to_excel(w, sheet_name="warnings", index=False)


def write_interpretation(path, header_lines, fam_results, label, diff, global_warnings):
    L = list(header_lines)
    if len(diff) and diff["field"].iloc[0] != "(no plan)":
        L += ["", "PLAN vs RUN DIFFERENCES"] + [f" - {r.field}: plan {r.plan} -> run {r.run}" for r in diff.itertuples()]
    for fr in fam_results:
        L += ["", "=" * 78] + interpretation_lines(fr, label)
    if global_warnings:
        L += warning_section("RUN-LEVEL WARNINGS", global_warnings)
    L.append(CHECKLIST)
    Path(path).write_text("\n".join(L), encoding="utf-8")


def _img(path):
    b = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return f'<img alt="{html.escape(Path(path).stem)}" src="data:image/png;base64,{b}">'


HTML_CSS = """
:root{--bg:#fff;--fg:#1d2329;--muted:#5b6670;--line:#d9dee3;--warn:#8a5a00;--warnbg:#fff6e0;
--pri:#0f5132;--pribg:#d1e7dd;--sen:#7a2e00;--senbg:#fde2cf}
@media (prefers-color-scheme:dark){:root{--bg:#15191d;--fg:#e6e9ec;--muted:#a3adb6;--line:#2f363d;
--warn:#ffd27a;--warnbg:#3a2f12;--pri:#a3e2c0;--pribg:#16362a;--sen:#ffc39e;--senbg:#40230f}}
body{background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif;margin:0 auto;max-width:1100px;padding:16px}
h1{font-size:22px;margin:.2em 0} h2{font-size:17px;border-bottom:1px solid var(--line);padding-bottom:4px;margin-top:28px}
.banner{padding:10px 14px;border-radius:8px;font-weight:600;margin:10px 0}
.primary{background:var(--pribg);color:var(--pri)} .other{background:var(--senbg);color:var(--sen)}
.warn{background:var(--warnbg);color:var(--warn);padding:8px 12px;border-radius:6px;margin:6px 0}
table{border-collapse:collapse;font-size:12px;display:block;overflow-x:auto;max-width:100%}
td,th{border:1px solid var(--line);padding:3px 6px;text-align:right;white-space:nowrap}
th{background:color-mix(in srgb,var(--line) 40%,transparent)} td:first-child{text-align:left}
img{max-width:100%;height:auto;background:#fff;border-radius:6px;margin:8px 0}
pre{white-space:pre-wrap;font-size:12px;color:var(--muted)} .meta{color:var(--muted);font-size:12px}
"""


def _table(df, cols=None, nd=4):
    if df is None or len(df) == 0:
        return "<p class='meta'>none</p>"
    d = df[cols] if cols else df
    return d.to_html(index=False, escape=True, na_rep="NA",
                     float_format=lambda v: _fmt(v, nd), border=0)


def write_html(path, title, spec, manifest, diff, fam_results, figs, summary, global_warnings):
    primary_like = spec.is_primary
    parts = [f"<!doctype html><html lang='en'><head><meta charset='utf-8'>"
             f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
             f"<title>{html.escape(title)}</title><style>{HTML_CSS}</style></head><body>",
             f"<h1>{html.escape(title)}</h1>",
             f"<div class='banner {'primary' if primary_like else 'other'}'>{html.escape(spec.label)}</div>",
             "<p class='meta'>" + " · ".join(html.escape(f"{k}: {v}") for k, v in manifest.items()
                                             if k in ("created", "plan_sha256", "plan_date_written", "vsctrl_version", "seed")) + "</p>"]
    parts.append("<h2>Plan vs run</h2>" + (_table(diff) if len(diff) else "<p class='meta'>No differences: this run is the plan's analysis.</p>"))
    allw = [(w, w.message) for w in global_warnings] + [(w, f"[{fr.name}] {w.message}" if fr.name else w.message)
                                                      for fr in fam_results for w in fr.warnings]
    parts.append("<h2>Warnings (read first)</h2>" + "".join(
        f"<h3>{html.escape(head)}</h3>" + "".join(f"<div class='warn'>{html.escape(text)}</div>"
                                                  for w, text in allw if w.category == cat)
        for cat, head in CATEGORIES.items() if any(w.category == cat for w, _ in allw)))
    if summary is not None:
        parts.append("<h2>Summary across families</h2>" + _table(summary))
    for fr in fam_results:
        parts.append(f"<h2>{html.escape(fr.name or 'Results')}: {html.escape(fr.method_name)} vs '{html.escape(fr.control)}'</h2>")
        cols = [c for c in ("treatment", "n_trt", "difference", "p_hat", "ci_ind_lower", "ci_ind_upper",
                            "ci_sim_lower", "ci_sim_upper", "p_adj", "max_compatible_effect", "classification")
                if c in fr.primary]
        parts.append(_table(fr.primary, cols))
        if "concordance" in fr.tables:
            parts.append("<h3>Method concordance</h3>" + _table(fr.tables["concordance"]))
        if "within_block_contrasts" in fr.tables:
            parts.append("<h3>Within-block contrasts</h3>" + _table(fr.tables["within_block_contrasts"]))
        if "gaps" in fr.tables:
            parts.append("<h3>Gaps</h3>" + _table(fr.tables["gaps"]))
        for key, p in figs.get(fr.name, {}).items():
            parts.append(_img(p))
        parts.append("<h3>Interpretation</h3><pre>" + html.escape("\n".join(interpretation_lines(fr, spec.label, warnings=False))) + "</pre>")
    parts.append("<h2>Checklist</h2><pre>" + html.escape(CHECKLIST) + "</pre>")
    if spec.plan is not None and spec.plan.raw_text:
        parts.append("<h2>Plan file (verbatim)</h2><pre>" + html.escape(spec.plan.raw_text) + "</pre>")
    parts.append("</body></html>")
    Path(path).write_text("\n".join(parts), encoding="utf-8")


def write_manifest(path, manifest):
    Path(path).write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
