"""Reading data (wide, long or the v3 template) into one long table.

Internal long table columns:
    family, group, value, block, date, measurement_id, excluded,
    exclusion_reason, source, row
`row` is the 1-based spreadsheet row of the measurement in its source file
(used by the co-location diagnostic in wide format).
"""

from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd


class DataError(ValueError):
    """Input data cannot be analysed as given."""


# Canonical column -> accepted spellings (v2 Spanish names kept as aliases).
ALIASES = {
    "group": ["group", "grupo", "treatment", "tratamiento"],
    "value": ["value", "valor", "response", "respuesta"],
    "block": ["block", "bloque", "day", "dia", "día", "batch", "lote"],
    "date": ["date", "fecha"],
    "measurement_id": ["measurement_id", "id_medicion", "id_medición", "id"],
    "excluded": ["excluded", "excluido"],
    "exclusion_reason": ["exclusion_reason", "motivo_exclusion", "motivo_exclusión"],
    "family": ["family", "familia"],
}
LONG_COLUMNS = ["family", "group", "value", "block", "date", "measurement_id",
                "excluded", "exclusion_reason", "source", "row"]
TRUE_STRINGS = {"y", "yes", "true", "1", "s", "si", "sí", "x"}
FALSE_STRINGS = {"", "n", "no", "false", "0", "nan", "none"}


def normalize_label(s) -> str:
    """Unicode NFKC, trimmed, internal whitespace collapsed (case preserved)."""
    s = unicodedata.normalize("NFKC", str(s))
    return " ".join(s.split())


def label_key(s) -> str:
    """Comparison key: normalized and case-folded."""
    return normalize_label(s).casefold()


def sha256(path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_table(path, sheet=None) -> pd.DataFrame:
    p = str(path).lower()
    if p.endswith((".csv", ".tsv")):
        df = pd.read_csv(path, sep="\t" if p.endswith(".tsv") else ",")
    else:
        if sheet is None:
            # a vsctrl template keeps the data in the sheet named 'data'
            names = pd.ExcelFile(path).sheet_names
            sh = "data" if "data" in names else 0
        else:
            sh = int(sheet) if str(sheet).isdigit() else sheet
        df = pd.read_excel(path, sheet_name=sh)
    df.columns = [normalize_label(c) for c in df.columns]
    return df.loc[:, ~pd.Index(df.columns).str.startswith("Unnamed")]


def _resolve_columns(df: pd.DataFrame, colmap: dict | None = None) -> dict:
    """Map canonical names to actual column names (explicit colmap wins)."""
    lower = {c.casefold(): c for c in df.columns}
    out = {}
    for canon, names in ALIASES.items():
        if colmap and colmap.get(canon):
            want = colmap[canon]
            if want not in df.columns:
                raise DataError(f"Column '{want}' (for '{canon}') not found. Columns: {list(df.columns)}")
            out[canon] = want
            continue
        for n in names:
            if n.casefold() in lower:
                out[canon] = lower[n.casefold()]
                break
    return out


def detect_format(df: pd.DataFrame, colmap=None) -> str:
    cols = _resolve_columns(df, colmap)
    return "long" if ("group" in cols and "value" in cols) else "wide"


def _parse_excluded(series: pd.Series) -> np.ndarray:
    out = []
    for v in series:
        if isinstance(v, (bool, np.bool_)):
            out.append(bool(v))
            continue
        s = "" if pd.isna(v) else str(v).strip().casefold()
        if s in TRUE_STRINGS:
            out.append(True)
        elif s in FALSE_STRINGS:
            out.append(False)
        else:
            raise DataError(f"Column 'excluded' has an unreadable value {v!r} (use Y or N).")
    return np.array(out, dtype=bool)


def read_data(path, fmt: str = "auto", sheet=None, family=None, colmap=None,
              label_map: dict | None = None) -> pd.DataFrame:
    """Read one file into the internal long table.

    fmt: 'auto' | 'wide' | 'long'.  Wide: one column per group, row 1 = names,
    numbers below (blanks allowed); no block information.  Long: one row per
    measurement with at least group and value columns.
    label_map: {old_label: new_label} applied to group names after
    normalization (a documented data-cleaning step, recorded in the manifest).
    """
    path = Path(path)
    if not path.exists():
        raise DataError(f"File not found: {path}")
    df = _read_table(path, sheet)
    if fmt == "auto":
        fmt = detect_format(df, colmap)
    lm = {normalize_label(k): normalize_label(v) for k, v in (label_map or {}).items()}

    if fmt == "wide":
        rows = []
        for col in df.columns:
            serie = df[col]
            num = pd.to_numeric(serie, errors="coerce")
            bad = serie[num.isna() & serie.notna()]
            if len(bad):
                raise DataError(f"Column '{col}' in {path.name} has non-numeric values: {list(bad.values)[:5]}.")
            g = lm.get(normalize_label(col), normalize_label(col))
            for idx, v in num.items():
                if pd.isna(v):
                    continue
                rows.append({"family": family, "group": g, "value": float(v), "block": None,
                             "date": None, "measurement_id": None, "excluded": False,
                             "exclusion_reason": None, "source": path.name, "row": int(idx) + 2})
        out = pd.DataFrame(rows, columns=LONG_COLUMNS)
    elif fmt == "long":
        cols = _resolve_columns(df, colmap)
        for need in ("group", "value"):
            if need not in cols:
                raise DataError(f"Long format needs a '{need}' column. Columns: {list(df.columns)}")
        d = df.copy()
        d["_row"] = np.arange(len(d)) + 2
        d = d[d[cols["group"]].notna() | d[cols["value"]].notna()]
        if d[cols["group"]].isna().any():
            raise DataError(f"Rows {list(d.loc[d[cols['group']].isna(), '_row'])[:5]} have a value but no group.")
        num = pd.to_numeric(d[cols["value"]], errors="coerce")
        bad = d.loc[num.isna() & d[cols["value"]].notna(), cols["value"]]
        if len(bad):
            raise DataError(f"Column '{cols['value']}' has non-numeric values: {list(bad)[:5]}.")
        d = d[num.notna()]
        num = num[num.notna()]
        g = d[cols["group"]].map(normalize_label).map(lambda s: lm.get(s, s))
        fam = (d[cols["family"]].map(normalize_label) if "family" in cols else pd.Series(family, index=d.index))
        out = pd.DataFrame({
            "family": fam.to_numpy(object),
            "group": g.to_numpy(object),
            "value": num.to_numpy(float),
            "block": (d[cols["block"]].map(lambda v: None if pd.isna(v) else normalize_label(v)).to_numpy(object)
                      if "block" in cols else None),
            "date": (pd.to_datetime(d[cols["date"]], errors="coerce").to_numpy() if "date" in cols else None),
            "measurement_id": (d[cols["measurement_id"]].to_numpy(object) if "measurement_id" in cols else None),
            "excluded": (_parse_excluded(d[cols["excluded"]]) if "excluded" in cols else False),
            "exclusion_reason": (d[cols["exclusion_reason"]].map(lambda v: None if pd.isna(v) else normalize_label(v)).to_numpy(object)
                                 if "exclusion_reason" in cols else None),
            "source": path.name,
            "row": d["_row"].to_numpy(int),
        }, columns=LONG_COLUMNS)
    else:
        raise DataError(f"Unknown format '{fmt}'.")
    if out.empty:
        raise DataError(f"No numeric data in {path.name}.")
    out.attrs["format"] = fmt
    return out


@dataclass
class FamilyData:
    """Values of one family, ready for analysis (control first)."""
    name: str | None
    control: str
    groups: dict           # name -> np.ndarray of values
    blocks: dict | None    # name -> np.ndarray of block labels (or None)
    rows: dict             # name -> np.ndarray of source row numbers
    sources: dict          # name -> np.ndarray of source file names
    dates: dict | None = None
    fmt: str = "wide"
    n_excluded: dict = field(default_factory=dict)

    @property
    def treatments(self):
        return [g for g in self.groups if g != self.control]


def to_family(long: pd.DataFrame, control: str | None, order: list | None = None,
              name=None, use_excluded: bool = False, min_n: int = 3) -> FamilyData:
    """Build FamilyData; drops excluded rows unless use_excluded."""
    d = long if use_excluded else long[~long["excluded"].astype(bool)]
    n_excl = long[long["excluded"].astype(bool)].groupby("group").size().to_dict()
    seen = list(dict.fromkeys(d["group"]))
    if control is None:
        control = seen[0]
    if control not in seen:
        raise DataError(f"Control '{control}' not found. Groups: {seen}")
    if order:
        missing = [g for g in order if g not in seen]
        extra = [g for g in seen if g not in order]
        if missing or extra:
            raise DataError(f"Groups do not match the plan. Missing: {missing}; not in plan: {extra}")
        seen = list(order)
    ordered = [control] + [g for g in seen if g != control]
    has_block = d["block"].notna().any()
    if has_block and d["block"].isna().any():
        raise DataError("Some measurements have no block although others do.")
    groups, blocks, rows, srcs, dates = {}, {}, {}, {}, {}
    for g in ordered:
        s = d[d["group"] == g]
        x = s["value"].to_numpy(float)
        if len(x) < min_n:
            raise DataError(f"Group '{g}' has n={len(x)} (< {min_n}).")
        if np.var(x, ddof=1) == 0:
            raise DataError(f"Group '{g}' has zero variance (copied values?).")
        groups[g] = x
        blocks[g] = s["block"].astype(str).to_numpy() if has_block else None
        rows[g] = s["row"].to_numpy()
        srcs[g] = s["source"].to_numpy()
        dates[g] = s["date"].to_numpy() if s["date"].notna().any() else None
    return FamilyData(name=name, control=control, groups=groups,
                      blocks=blocks if has_block else None, rows=rows, sources=srcs,
                      dates=dates if any(v is not None for v in dates.values()) else None,
                      fmt=long.attrs.get("format", "long"), n_excluded=n_excl)
