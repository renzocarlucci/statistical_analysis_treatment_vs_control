"""Check a data table (template or other input) against the plan BEFORE analysis.

Errors stop the analysis; warnings are carried into the run outputs.
"""

from __future__ import annotations

import datetime as dt
from difflib import get_close_matches

import numpy as np
import pandas as pd

from .io import label_key, normalize_label
from .warn import RunWarning


def validate_data(long: pd.DataFrame, plan, fmt: str) -> tuple[list, list[RunWarning]]:
    P = plan.data
    errors, warnings = [], []
    want = plan.groups
    want_keys = {label_key(g): g for g in want}
    seen = list(dict.fromkeys(long["group"]))
    for g in seen:
        if g in want:
            continue
        if label_key(g) in want_keys:
            errors.append(f"Group '{g}' differs from the plan's '{want_keys[label_key(g)]}' only in case or "
                          "spacing. Use the exact plan name (or add it to data_cleaning.label_map).")
        else:
            close = get_close_matches(g, want, n=1, cutoff=P["thresholds"]["label_similarity"])
            hint = f" Did you mean '{close[0]}'? (fix the data or add it to data_cleaning.label_map)" if close else ""
            errors.append(f"Group '{g}' is not in the plan.{hint}")

    fam_var = P["families"]["variable"]
    fams = [None]
    if fam_var:
        if long["family"].isna().any():
            errors.append(f"The plan defines families ('{fam_var}') but some rows have no family.")
        fams = list(dict.fromkeys(long["family"].dropna()))
        levels = [normalize_label(l) for l in P["families"]["levels"]]
        if levels:
            miss = [l for l in levels if l not in fams]
            extra = [f for f in fams if f not in levels]
            if miss:
                errors.append(f"Families in the plan but not in the data: {miss}.")
            if extra:
                errors.append(f"Families in the data but not in the plan: {extra}.")
    for f in fams:
        sub = long if f is None else long[long["family"] == f]
        tag = f" [family {f}]" if f is not None else ""
        present = set(sub["group"])
        for g in want:
            if g not in present:
                errors.append(f"Plan group '{g}' has no data{tag}.")
        kept = sub[~sub["excluded"].astype(bool)]
        for g, n in kept.groupby("group").size().items():
            if g in want and n < 3:
                errors.append(f"Group '{g}' has n = {n} after exclusions{tag} (< 3).")

    codes = plan.exclusion_codes
    ex = long[long["excluded"].astype(bool)]
    for _, r in ex.iterrows():
        reason = r["exclusion_reason"]
        if reason is None or (isinstance(reason, float) and np.isnan(reason)) or not str(reason).strip():
            errors.append(f"Row {r['row']} ({r['source']}) is excluded without an exclusion_reason.")
        elif normalize_label(reason) not in codes:
            errors.append(f"Row {r['row']} ({r['source']}): exclusion reason '{reason}' is not a pre-specified "
                          f"criterion code {codes}. Statistical outliers are never an exclusion reason.")
    nonex = long[~long["excluded"].astype(bool) & long["exclusion_reason"].notna()]
    nonex = nonex[nonex["exclusion_reason"].astype(str).str.strip() != ""]
    if len(nonex):
        warnings.append(RunWarning("VALIDATE_REASON_NOT_EXCLUDED",
                                   f"{len(nonex)} row(s) have an exclusion_reason but excluded = N; they were kept."))

    if P["block"]["variable"]:
        if fmt == "wide":
            errors.append("The plan declares a block variable but the data are in wide format (no blocks). "
                          "Use the long-format template.")
        elif long["block"].isna().all():
            errors.append(f"The plan declares the block variable '{P['block']['variable']}' but the data have "
                          "no block column (or it is empty).")
        elif long["block"].isna().any():
            errors.append("Some rows have no block.")
        else:
            for f in fams:
                sub = long if f is None else long[long["family"] == f]
                sub = sub[~sub["excluded"].astype(bool)]
                ctrl_blocks = set(sub.loc[sub["group"] == plan.control, "block"])
                tag = f" [family {f}]" if f is not None else ""
                no_ctrl = sorted(set(sub["block"]) - ctrl_blocks)
                if no_ctrl:
                    warnings.append(RunWarning("VALIDATE_BLOCKS_NO_CONTROL",
                                               f"Blocks without control{tag}: {', '.join(str(b) for b in no_ctrl)}.",
                                               family=f))
                for g in want[1:]:
                    shared = set(sub.loc[sub["group"] == g, "block"]) & ctrl_blocks
                    if len(shared) == 0:
                        warnings.append(RunWarning("VALIDATE_CONFOUNDED",
                                                   f"CONFOUNDING{tag}: '{g}' never shares a block with the control.",
                                                   family=f, treatments=(g,)))
                    elif len(shared) < 3:
                        warnings.append(RunWarning("VALIDATE_FEW_SHARED_BLOCKS",
                                                   f"'{g}' shares only {len(shared)} block(s) with the control{tag}.",
                                                   family=f, treatments=(g,)))
    if long["measurement_id"].notna().any():
        dup = long["measurement_id"].dropna()
        dup = dup[dup.duplicated()]
        if len(dup):
            errors.append(f"Duplicate measurement_id values: {list(dup.unique())[:5]}.")

    if long["date"].notna().any():
        from .plan import _as_date
        dmin = pd.to_datetime(long["date"]).min().date()
        pdate = _as_date(P["study"]["date_written"])
        if dmin < pdate and not P["study"]["data_seen"]:
            warnings.append(RunWarning("VALIDATE_DATES_BEFORE_PLAN",
                                       f"Measurements start on {dmin}, before the plan was written ({pdate}), yet the plan "
                                       "says the data were not seen. Make sure that is true; otherwise set data_seen: true."))
    return errors, warnings
