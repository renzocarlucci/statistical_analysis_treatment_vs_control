"""Pre-specified analysis plan: schema, validation, hashing, overrides and
run labels.

The plan is the single source of truth for every analysis choice. A run may
deviate from it only through explicit overrides (each with a reason); such a
run is always labelled SENSITIVITY and is never primary.

Run labels
  PRIMARY                                      plan, no overrides, data_seen = false
  PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)  plan, no overrides, data_seen = true
  SENSITIVITY: <name>                          any override / named sensitivity analysis
  EXPLORATORY (NO PLAN)                        no plan file

A SHA-256 of the plan proves its content, not its date. Evidence of timing
must come from outside your computer (a commit, an e-mail, OSF).
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .io import label_key, normalize_label
from .warn import RunWarning

SCHEMA_VERSION = 3

# Default plan. Keys set to REQUIRED must be given by the user.
REQUIRED = object()
DEFAULT_PLAN = {
    "schema_version": SCHEMA_VERSION,
    "study": {
        "title": REQUIRED,
        "author": "",
        "date_written": REQUIRED,
        "data_seen": REQUIRED,
        "data_seen_details": "",
    },
    "estimand": {"statement": "", "protocol": ""},
    "response": {
        "name": "value",
        "units": "",
        "bounds": {"lower": None, "upper": None, "applies_to": "mean"},
        "out_of_range_tolerance": 0.0,
    },
    "experimental_unit": "",
    "block": {"variable": None, "wide_rows_are_sessions": "unknown"},
    "groups": {"control": REQUIRED, "treatments": REQUIRED},
    "families": {"variable": None, "levels": [], "alpha_scope": "per_family"},
    "analysis": {
        "method": "welch",
        "adjustment": "holm",
        "direction": "two-sided",
        "direction_justification": "",
        "alpha": 0.05,
        "delta": None,
        "delta_justification_biology": "",
        "assay_noise": {"vehicle_sd": None, "between_session_sd_of_mean": None, "source": ""},
        "relevant_gap": None,
        "power": 0.80,
        "seed": 12345,
        "n_sim": {"maxt": 20000, "normality": 4000, "permutation_mc": 100000, "gap": 4000,
                  "colocation": 10000},
    },
    "thresholds": {
        "robust_z": 3.5,
        "ceiling_floor_fraction": 0.05,
        "gap_p_calibrated": 0.05,
        "label_similarity": 0.85,
        "variance_ratio_dunnett_invalid": 4.0,
    },
    "exclusion_criteria": [],
    "sensitivity_analyses": [
        "without_flagged_values",
        "brunner_munzel_holm",
        "dunnett_concordance",
        "block_analysis",
        "including_excluded_rows",
    ],
    "data_cleaning": {"label_map": {}},
    "planned_n": {"per_group": None, "blocks": None, "basis": ""},
    "claims": "",
}

BUILTIN_SENSITIVITY = {
    "without_flagged_values": "primary analysis repeated without robust-z flagged values",
    "brunner_munzel_holm": "Brunner–Munzel + Holm (stochastic dominance), concordance",
    "dunnett_concordance": "Dunnett (pooled variance), concordance only",
    "block_analysis": "within-block contrasts (block = experimental unit)",
    "including_excluded_rows": "primary analysis including technically excluded rows",
}
METHODS = ("welch", "dunnett", "brunner_munzel")
ADJUSTMENTS = ("holm", "maxt")
DIRECTIONS = ("two-sided", "greater", "less")
NOT_OVERRIDABLE = ("schema_version", "study", "groups", "data_cleaning")


class PlanError(ValueError):
    pass


def _merge(default, user, path, errors):
    """Merge user values into defaults; unknown keys are errors (catch typos)."""
    if not isinstance(default, dict):
        return user
    if user is None:
        user = {}
    if not isinstance(user, dict):
        errors.append(f"'{path}' must be a mapping.")
        return copy.deepcopy(default)
    out = {}
    for k in user:
        if k not in default:
            errors.append(f"Unknown key '{path + '.' if path else ''}{k}'.")
    for k, dv in default.items():
        p = f"{path}.{k}" if path else k
        if k in user:
            out[k] = _merge(dv, user[k], p, errors) if isinstance(dv, dict) and dv else user[k]
        else:
            out[k] = copy.deepcopy(dv)
    return out


def _walk(d, path=""):
    for k, v in d.items():
        p = f"{path}.{k}" if path else k
        if isinstance(v, dict) and v:
            yield from _walk(v, p)
        else:
            yield p, v


def get(plan: dict, dotted: str):
    cur = plan
    for part in dotted.split("."):
        cur = cur[part]
    return cur


def set_value(plan: dict, dotted: str, value):
    parts = dotted.split(".")
    cur = plan
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value


def validate_plan(plan: dict, check_sensitivity: bool = True) -> tuple[list, list[RunWarning]]:
    """Return (errors, warnings) for a merged plan."""
    errors, warnings = [], []
    for p, v in _walk(plan):
        if v is REQUIRED:
            errors.append(f"Missing required field '{p}'.")
    if errors:
        return errors, warnings
    s, a, g = plan["study"], plan["analysis"], plan["groups"]
    if not isinstance(s["data_seen"], bool):
        errors.append("'study.data_seen' must be true or false (answer honestly).")
    elif s["data_seen"] and not str(s["data_seen_details"]).strip():
        errors.append("'study.data_seen' is true: say what was seen in 'study.data_seen_details'.")
    try:
        _as_date(s["date_written"])
    except Exception:
        errors.append("'study.date_written' must be a date (YYYY-MM-DD).")
    if a["method"] not in METHODS:
        errors.append(f"'analysis.method' must be one of {METHODS} ('auto' is not allowed as primary).")
    if a["adjustment"] not in ADJUSTMENTS:
        errors.append(f"'analysis.adjustment' must be one of {ADJUSTMENTS}.")
    if a["direction"] not in DIRECTIONS:
        errors.append(f"'analysis.direction' must be one of {DIRECTIONS}.")
    elif a["direction"] != "two-sided" and not str(a["direction_justification"]).strip():
        errors.append("A one-sided direction needs 'analysis.direction_justification' (why an effect in "
                      "the opposite direction would never be reported).")
    if not (isinstance(a["alpha"], (int, float)) and 0 < a["alpha"] < 0.5):
        errors.append("'analysis.alpha' must be in (0, 0.5).")
    if a["delta"] is not None:
        if not (isinstance(a["delta"], (int, float)) and a["delta"] > 0):
            errors.append("'analysis.delta' must be a positive number (a magnitude) or null.")
        elif not str(a["delta_justification_biology"]).strip():
            errors.append("'analysis.delta' needs 'analysis.delta_justification_biology'.")
        else:
            bs = a["assay_noise"]["between_session_sd_of_mean"]
            if bs is not None and a["delta"] <= bs:
                warnings.append(RunWarning("PLAN_DELTA_BELOW_DRIFT",
                                           f"δ = {a['delta']} is not larger than the between-session SD of the vehicle "
                                           f"mean ({bs}): 'effect > δ' cannot be told apart from run-to-run drift."))
    if a["method"] == "dunnett":
        warnings.append(RunWarning("PLAN_DUNNETT_EQUAL_VARIANCES",
                                   "Primary method Dunnett assumes equal variances; it is invalid when the max/min "
                                   "variance ratio exceeds about 4. Welch is the recommended default."))
    if a["method"] == "brunner_munzel" and a["delta"] is not None:
        warnings.append(RunWarning("PLAN_DELTA_NOT_FOR_BM",
                                   "δ does not apply to Brunner–Munzel (p̂ scale); relevance labels will not be produced."))
    if a["delta"] is None:
        warnings.append(RunWarning("PLAN_NO_DELTA",
                                   "No δ: 'inactive' cannot be distinguished from 'inconclusive', and relevance "
                                   "cannot be decided."))
    if plan["response"]["bounds"]["applies_to"] not in ("mean", "measurement"):
        errors.append("'response.bounds.applies_to' must be 'mean' or 'measurement'.")
    b = plan["response"]["bounds"]
    if (b["lower"] is None) != (b["upper"] is None):
        errors.append("Give both response bounds or neither.")
    elif b["lower"] is not None and not b["lower"] < b["upper"]:
        errors.append("'response.bounds.lower' must be < 'upper'.")
    if plan["block"]["wide_rows_are_sessions"] not in (True, False, "unknown"):
        errors.append("'block.wide_rows_are_sessions' must be true, false or unknown.")
    # groups
    tr = g["treatments"]
    if not isinstance(tr, list) or len(tr) < 1:
        errors.append("'groups.treatments' must list at least one treatment.")
    else:
        allg = [g["control"]] + list(tr)
        keys = [label_key(x) for x in allg]
        dup = sorted({allg[i] for i, k in enumerate(keys) if keys.count(k) > 1})
        if dup:
            errors.append(f"Duplicate group names (after case/space normalization): {dup}.")
        from .diagnostics import label_consistency
        sim = label_consistency({"plan": allg}, plan["thresholds"]["label_similarity"])
        for _, r in sim.iterrows():
            warnings.append(RunWarning("PLAN_SIMILAR_GROUP_NAMES",
                                       f"Plan group names '{r['label_a']}' and '{r['label_b']}' are very similar "
                                       f"({r['similarity']:.2f}). Intended?"))
    # families
    f = plan["families"]
    if f["alpha_scope"] not in ("per_family", "across_families"):
        errors.append("'families.alpha_scope' must be 'per_family' or 'across_families'.")
    if f["variable"] is None and f["levels"]:
        errors.append("'families.levels' given without 'families.variable'.")
    # exclusions
    codes = []
    for i, e in enumerate(plan["exclusion_criteria"] or []):
        if not isinstance(e, dict) or not e.get("code") or not e.get("rule"):
            errors.append(f"exclusion_criteria[{i}] needs 'code' and 'rule'.")
        else:
            codes.append(normalize_label(e["code"]))
    if len(codes) != len(set(codes)):
        errors.append("Exclusion criterion codes must be unique.")
    # sensitivity analyses
    names = []
    for i, sa in enumerate((plan["sensitivity_analyses"] or []) if check_sensitivity else []):
        if isinstance(sa, str):
            if sa not in BUILTIN_SENSITIVITY:
                errors.append(f"Unknown sensitivity analysis '{sa}'. Built-ins: {list(BUILTIN_SENSITIVITY)}.")
            names.append(sa)
        elif isinstance(sa, dict):
            if not sa.get("name") or not isinstance(sa.get("override"), dict) or not sa["override"]:
                errors.append(f"sensitivity_analyses[{i}] needs 'name' and a non-empty 'override' mapping.")
                continue
            names.append(sa["name"])
            for k, v in sa["override"].items():
                try:
                    _check_override_key(plan, k)
                except PlanError as e:
                    errors.append(f"sensitivity '{sa['name']}': {e}")
                    continue
                if get(plan, k) == v:
                    errors.append(f"sensitivity '{sa['name']}' sets {k} = {v!r}, the same as the primary.")
        else:
            errors.append(f"sensitivity_analyses[{i}] must be a name or a mapping.")
    if len(names) != len(set(names)):
        errors.append("Sensitivity analysis names must be unique.")
    return errors, warnings


def _as_date(v) -> dt.date:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v))


def _check_override_key(plan, key):
    if key.split(".")[0] in NOT_OVERRIDABLE:
        raise PlanError(f"'{key}' cannot be overridden (part of the study record or the group list).")
    try:
        cur = get(plan, key)
    except (KeyError, TypeError):
        raise PlanError(f"Unknown plan key '{key}'.")
    if isinstance(cur, dict) and cur:
        raise PlanError(f"'{key}' is a section; override a single field (e.g. '{key}.{next(iter(cur))}').")


def parse_value(text: str):
    """Parse an override value with YAML rules (numbers, null, true/false, lists)."""
    return yaml.safe_load(text)


@dataclass
class Plan:
    data: dict
    path: Path | None
    sha256: str | None
    raw_text: str | None
    warnings: list[RunWarning] = field(default_factory=list)
    # the exact bytes whose SHA-256 is sha256 (a file's raw bytes; a dict plan's text as UTF-8),
    # written unchanged as plan_used.yaml
    raw_bytes: bytes | None = None

    @property
    def control(self):
        return normalize_label(self.data["groups"]["control"])

    @property
    def groups(self):
        return [self.control] + [normalize_label(t) for t in self.data["groups"]["treatments"]]

    @property
    def exclusion_codes(self):
        return [normalize_label(e["code"]) for e in self.data["exclusion_criteria"] or []]


def load_plan(path) -> Plan:
    path = Path(path)
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    try:
        user = yaml.safe_load(text) if path.suffix.lower() in (".yaml", ".yml") else __import__("json").loads(text)
    except Exception as e:
        raise PlanError(f"Cannot parse plan {path.name}: {e}")
    errors = []
    data = _merge(DEFAULT_PLAN, user or {}, "", errors)
    e2, warnings = validate_plan(data)
    errors += e2
    if errors:
        raise PlanError("Invalid plan:\n  - " + "\n  - ".join(errors))
    return Plan(data=data, path=path, sha256=hashlib.sha256(raw).hexdigest(), raw_text=text,
                warnings=warnings, raw_bytes=raw)


def plan_from_dict(d: dict) -> Plan:
    """A plan built in Python (no file). Its raw text is the YAML dump of the
    dict as given, before default-filling, and its SHA-256 is that of the
    text's UTF-8 encoding: the run writes those bytes as plan_used.yaml, whose
    raw-bytes hash then equals the manifest's plan_sha256, as for a file."""
    text = yaml.safe_dump(d, sort_keys=False, allow_unicode=True)
    raw = text.encode("utf-8")
    errors = []
    data = _merge(DEFAULT_PLAN, d, "", errors)
    e2, warnings = validate_plan(data)
    if errors + e2:
        raise PlanError("Invalid plan:\n  - " + "\n  - ".join(errors + e2))
    return Plan(data=data, path=None, sha256=hashlib.sha256(raw).hexdigest(), raw_text=text,
                warnings=warnings, raw_bytes=raw)


def dump_plan(data: dict) -> str:
    """YAML text of a plan, with a header that explains how it is used."""
    clean = {k: v for k, v in data.items()}
    header = (
        "# vsctrl analysis plan (schema v3). Write it BEFORE seeing the data.\n"
        "# Every analysis choice comes from this file. Do not edit it after the data are\n"
        "# seen: run deviations as `vsctrl analyze ... --override key=value --reason \"...\"`,\n"
        "# which are always labelled SENSITIVITY. Commit or e-mail this file now: its\n"
        "# SHA-256 proves its content, an external timestamp proves its date.\n")
    return header + yaml.safe_dump(clean, sort_keys=False, allow_unicode=True, width=100)


# ---------------------------------------------------------------------------
# Runs: effective configuration and label
# ---------------------------------------------------------------------------
@dataclass
class RunSpec:
    plan: Plan | None
    effective: dict
    overrides: dict
    reason: str
    label: str
    kind: str                # primary | primary_post | sensitivity | exploratory
    sensitivity_name: str | None = None
    # plan-level warnings of this run: validate_plan on the effective config (empty for EXPLORATORY)
    warnings: list[RunWarning] = field(default_factory=list)
    # plan keys filled in by resolve_run, not by the user -> where the value came from
    auto_filled: dict = field(default_factory=dict)

    @property
    def is_primary(self):
        return self.kind in ("primary", "primary_post")


def resolve_run(plan: Plan | None, overrides: dict | None = None, reason: str = "",
                sensitivity: str | None = None, exploratory_config: dict | None = None) -> RunSpec:
    """Build the effective configuration of one run and its label."""
    overrides = dict(overrides or {})
    if plan is None:
        eff = copy.deepcopy(DEFAULT_PLAN)
        for k, v in (exploratory_config or {}).items():
            set_value(eff, k, v)
        return RunSpec(None, eff, {}, reason, "EXPLORATORY (NO PLAN)", "exploratory")
    eff = copy.deepcopy(plan.data)
    post_hoc = False
    if sensitivity is not None:
        entry = next((s for s in plan.data["sensitivity_analyses"]
                      if isinstance(s, dict) and s["name"] == sensitivity), None)
        if entry is None:
            names = [s["name"] for s in plan.data["sensitivity_analyses"] if isinstance(s, dict)]
            raise PlanError(f"No sensitivity analysis named '{sensitivity}' with overrides in the plan "
                            f"(available: {names}).")
        post_hoc = bool(entry.get("label_post_hoc", False))
        merged = dict(entry["override"])
        merged.update(overrides)
        overrides = merged
        reason = reason or entry.get("reason", "declared in the plan as post hoc; no reason given" if post_hoc
                                     else "pre-declared sensitivity analysis")
    for k, v in overrides.items():
        _check_override_key(plan.data, k)
        set_value(eff, k, v)
    if overrides:
        if not str(reason).strip():
            raise PlanError("Overrides need --reason.")
        a = eff["analysis"]
        auto_filled = {}
        if a["direction"] != "two-sided" and not str(a["direction_justification"]).strip():
            a["direction_justification"] = f"(sensitivity run) {reason}"
            auto_filled["analysis.direction_justification"] = "from override_reason"
        e2, run_warnings = validate_plan(eff, check_sensitivity=False)
        if e2:
            raise PlanError("The overridden configuration is invalid:\n  - " + "\n  - ".join(e2))
        name = sensitivity or ", ".join(f"{k}={v}" for k, v in overrides.items())
        label = f"SENSITIVITY{' (POST HOC)' if post_hoc or sensitivity is None else ''}: {name}"
        return RunSpec(plan, eff, overrides, reason, label, "sensitivity", sensitivity, run_warnings, auto_filled)
    # no overrides: eff equals the plan, which load_plan already validated (errors raised there)
    _, run_warnings = validate_plan(eff, check_sensitivity=False)
    if plan.data["study"]["data_seen"]:
        return RunSpec(plan, eff, {}, reason, "PRIMARY (PLAN WRITTEN AFTER DATA WERE SEEN)", "primary_post",
                       warnings=run_warnings)
    return RunSpec(plan, eff, {}, reason, "PRIMARY", "primary", warnings=run_warnings)


def cli_conflicts(plan: Plan, cli_values: dict) -> list:
    """CLI analysis options that differ from the plan (dotted key -> value)."""
    out = []
    for k, v in cli_values.items():
        if v is None:
            continue
        pv = get(plan.data, k)
        if pv != v:
            out.append((k, pv, v))
    return out
