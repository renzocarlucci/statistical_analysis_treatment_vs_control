"""Guided assistant (Phase A of the guide): asks the questions that define
the analysis plan, explaining each one before asking, and writes plan.yaml
(plus, optionally, the Excel data template).

Every question prints: WHAT it is, WHY it matters, the CONSEQUENCES of the
choices, the DEFAULT and an EXAMPLE. Type '?' at any prompt for more help,
press Enter to accept the default (shown in brackets).
"""

from __future__ import annotations

import datetime as dt
import textwrap
from dataclasses import dataclass, field
from typing import Callable

from .io import label_key, normalize_label
from .plan import DEFAULT_PLAN, BUILTIN_SENSITIVITY, dump_plan, plan_from_dict, PlanError
from .report import _msg

WRAP = 92


@dataclass
class Q:
    key: str
    title: str
    what: str
    why: str
    consequences: str
    example: str
    more: str = ""
    kind: str = "text"          # text | yesno | choice | number | optnumber | list | exclusions | sensitivity
    choices: tuple = ()
    default: object = None
    required: bool = True
    when: Callable | None = None
    default_fn: Callable | None = None


QUESTIONS = [
    Q("title", "Study title",
      "A short name for the study, stored in every output.",
      "It identifies the plan and the runs made from it.",
      "None (a label only).", "Cav3 repurposing screen, 10 µM"),
    Q("author", "Author", "Who wrote the plan.", "Accountability of the pre-specification.",
      "None (a label only).", "R. Carluccio", required=False, default=""),
    Q("data_seen", "Have you already seen any of these data or results?",
      "An honest record of whether the plan is written before or after looking at the data "
      "(raw values, plots, or any result from a previous analysis).",
      "An analysis can only be called pre-specified if its choices were made before seeing results. "
      "A choice made after seeing them (e.g. switching to one-sided because p was 0.057) is part of "
      "the result and inflates the error rate, even when it feels principled.",
      "Y -> every primary output is labelled 'PLAN WRITTEN AFTER DATA WERE SEEN'. Nothing is blocked, but "
      "the label cannot be removed. N -> outputs are labelled PRIMARY.",
      "Y", kind="yesno",
      more="If you saw only part of the data (e.g. one channel), answer Y and say exactly what in the next "
           "question. The tool cannot verify this answer; reviewers will trust it only if it is honest. "
           "Evidence of timing comes from outside your computer: commit or e-mail the plan before data collection."),
    Q("data_seen_details", "What exactly was seen, and when?",
      "Free text describing what you saw before writing this plan.",
      "Readers can judge which choices could have been influenced.",
      "Stored verbatim in every output.", "v1 two-sided and v2 one-sided results for both channels, 19–22 Oct 2026",
      when=lambda a: a.get("data_seen") is True),
    Q("estimand", "Estimand (one sentence)",
      "The quantity each comparison estimates.",
      "It fixes the question. A different protocol, system or QC rule defines a different estimand.",
      "Reported verbatim; results do not transfer to other estimands.",
      "Mean % inhibition under drug i minus mean under time-matched vehicle, HEK293-Cav3.1, protocol P, cells passing QC",
      default_fn=lambda a: "Mean response under treatment i minus mean response under the time-matched control, "
                           "in [system], measured with [protocol], in measurements that pass [QC]."),
    Q("protocol", "Measurement protocol",
      "The measurement conditions that define the estimand.",
      "Results obtained with a different protocol answer a different question.",
      "Reported verbatim.", "holding −100 mV, test pulse to −30 mV, 0.1 Hz, 5 min perfusion", required=False, default=""),
    Q("response_name", "Response variable name", "Name of the measured variable.",
      "Used in labels and reports.", "None.", "inhibition", default="value"),
    Q("units", "Units of the response", "Units of the response and therefore of Δ and δ.",
      "All effects, bounds and δ are in these units.", "None.", "% of baseline current", required=False, default=""),
    Q("bounds", "Theoretical bounds of the response (MIN MAX), or empty for none",
      "Bounds the response cannot exceed in theory (e.g. 0 and 100 for % inhibition). Use THEORETICAL bounds, "
      "never the observed range.",
      "They drive the ceiling/floor checks (a group at a bound cannot be graded) and the out-of-range check.",
      "Empty -> no bound checks.", "0 100", kind="text", required=False, default=""),
    Q("bounds_applies_to", "Do the bounds apply to the true MEAN or to each MEASUREMENT?",
      "Whether single noisy measurements may cross the bounds.",
      "A per-cell % inhibition is a noisy measurement of a bounded quantity: values slightly below 0 are "
      "noise, not an error.",
      "mean -> values beyond bound ± tolerance are flagged; measurement -> every value outside is flagged.",
      "mean", kind="choice", choices=("mean", "measurement"), default="mean",
      when=lambda a: bool(a.get("bounds"))),
    Q("tolerance", "Tolerance beyond the bounds (units)",
      "How far a single measurement may lie outside the bounds before it is flagged.",
      "Avoids flagging measurement noise (e.g. −0.001 %) as a modelling failure.",
      "Values beyond bound ± tolerance are flagged and their computation should be checked.",
      "5", kind="number", default=0.0, when=lambda a: bool(a.get("bounds")) and a.get("bounds_applies_to") == "mean",
      more="A sensible tolerance is about 3 × the SD of single vehicle measurements."),
    Q("experimental_unit", "What is one n (the experimental unit)?",
      "The independent unit each value comes from.",
      "This is the most consequential assumption and no test can check it. If several n share a day, "
      "transfection, passage, plate, coverslip or animal, they are correlated: standard errors are too small "
      "and p-values too small.",
      "Stated in every output. If n are not independent, record a block variable (next question).",
      "one cell; up to 3 cells per coverslip, coverslips from 2 transfections per day"),
    Q("block", "Block variable (day / batch / plate / culture), or empty for none",
      "The name of the grouping variable you will record for EVERY measurement.",
      "It allows checks for confounding (a treatment never measured on a day with control), the ICC and design "
      "effect, and the within-block analysis with the block as experimental unit.",
      "Empty -> independence is assumed and cannot be verified; every output says so.",
      "recording_date", required=False, default="recording_date",
      more="Record it even if you do not plan to use it. Measure the control in every block, spread every "
           "treatment over ≥ 3 (ideally ≥ 5) blocks, randomize the order within a block."),
    Q("wide_rows", "If you use wide format (no block column): do spreadsheet rows correspond to recording sessions?",
      "Whether the row position in a one-column-per-group sheet means something.",
      "If rows are sessions, flagged values sitting in the same row point to a common technical cause.",
      "yes -> co-location by row is reported; no -> skipped; unknown -> reported with a caveat.",
      "unknown", kind="choice", choices=("yes", "no", "unknown"), default="unknown",
      when=lambda a: not a.get("block")),
    Q("control", "Control group name",
      "The reference group (vehicle). Every treatment is compared with it.",
      "The data template's drop-down uses this exact spelling.",
      "None.", "Vehicle"),
    Q("treatments", "Treatment group names (one per line; empty line to finish)",
      "The k − 1 treatments compared with the control.",
      "They are frozen into the template drop-down and the validator; spelling mismatches across files "
      "('Clevidipine' vs 'Clevidipin') are caught here.",
      "Defines the family size m = k − 1 used by the multiplicity adjustment.",
      "Aripiprazole / Dabigatran etexilate / Clevidipine ...", kind="list"),
    Q("family_var", "Family variable (e.g. channel), or empty for a single family",
      "Sets of comparisons analysed separately, each with its own error control (e.g. one family per channel).",
      "Typical when the same treatments are tested in several systems.",
      "Between-family comparisons (e.g. selectivity) are NOT tested; outputs say so.",
      "channel", required=False, default=""),
    Q("family_levels", "Family names (one per line; empty line to finish)",
      "The families, exactly as they will appear in the data.", "Used in the template drop-down and validator.",
      "Data with other family names are rejected.", "Cav3.1 / Cav3.2", kind="list", when=lambda a: bool(a.get("family_var"))),
    Q("alpha_scope", "Error control per family or across families?",
      "Whether α applies to each family separately or to all families together.",
      "per_family is usual when each family answers its own question. across_families is needed if a claim "
      "spans families (e.g. 'active in at least one channel').",
      "per_family -> error across families not controlled (stated). across_families -> each family at α/F.",
      "per_family", kind="choice", choices=("per_family", "across_families"), default="per_family",
      when=lambda a: bool(a.get("family_var"))),
    Q("direction", "Direction of the tests",
      "two-sided, or one-sided (greater: treatment > control; less: treatment < control).",
      "A one-sided test is valid only if an effect in the opposite direction would NEVER be reported or acted "
      "upon — not merely 'is not expected'.",
      "One-sided -> tests, bounds, precision and checks all become one-sided, and a written justification is required.",
      "two-sided (a potentiation would be reported)", kind="choice", choices=("two-sided", "greater", "less"),
      default="two-sided"),
    Q("direction_justification", "Why would an effect in the opposite direction never be reported?",
      "Written justification of the one-sided direction.", "Reviewers will ask for it.",
      "Stored in the plan.", "the assay cannot measure potentiation (current normalized to a saturating baseline)",
      when=lambda a: a.get("direction") in ("greater", "less")),
    Q("delta", "δ, the smallest effect of interest (units), or empty for none",
      "The smallest effect that would matter biologically / pharmacologically.",
      "Without δ, 'inactive' cannot be told apart from 'inconclusive', and relevance cannot be decided. δ is a "
      "property of the science, NOT of the assay noise (noise decides how many n you need to detect δ).",
      "Enables RELEVANT / NEGLIGIBLE / INCONCLUSIVE labels and equivalence (TOST) statements.",
      "30", kind="optnumber", required=False, default=None,
      more="Example justification: 'below 30 % block at 10 µM a compound would not be pursued as a Cav3 "
           "inhibitor'. A δ fixed after seeing the data must be declared as post hoc."),
    Q("delta_justification", "Biological justification of δ",
      "Why this threshold matters.", "δ without justification looks chosen to fit the data.",
      "Stored in the plan and reports.", "< 30 % block at 10 µM is not pursued", when=lambda a: a.get("delta") is not None),
    Q("noise_vehicle_sd", "Assay noise: SD of single vehicle measurements from historical data (units), or empty",
      "Typical cell-to-cell SD of the control, from data OTHER than this experiment.",
      "Used for planning sample size, and as the scale of the out-of-range tolerance; never to define δ.",
      "Stored; optional.", "3", kind="optnumber", required=False, default=None),
    Q("noise_between_session", "Assay noise: between-session SD of the vehicle MEAN (units), or empty",
      "How much the control mean moves from day to day, from historical data.",
      "δ should exceed it; otherwise 'effect > δ' cannot be told apart from run-to-run drift.",
      "A warning is issued if δ ≤ this value.", "2", kind="optnumber", required=False, default=None),
    Q("alpha", "α (familywise error rate)", "The probability of at least one false positive in a family.",
      "Standard is 0.05 per family.", "Smaller α -> fewer false positives, less power.", "0.05",
      kind="number", default=0.05),
    Q("adjustment", "Multiplicity adjustment",
      "holm: step-down, no assumption about dependence. maxt: max-t from the joint distribution of the "
      "Welch statistics (uses the correlation from the shared control).",
      "Holm decisions can disagree with the Bonferroni simultaneous bounds; max-t decisions and bounds always "
      "agree and the bounds are narrower, but max-t is approximate at small n (treats SDs as known).",
      "holm if only p-values matter; maxt if family-level 'no effect larger than X' claims matter.",
      "holm", kind="choice", choices=("holm", "maxt"), default="holm"),
    Q("method", "Primary method",
      "welch: Welch t vs control (valid with unequal variances). dunnett: pooled variance (valid only with "
      "similar variances). brunner_munzel: stochastic dominance (a different question).",
      "The primary method is fixed now; diagnostics never change it. 'auto' (pretest-driven) is not allowed "
      "as primary.",
      "Welch is the recommended default.", "welch", kind="choice", choices=("welch", "dunnett", "brunner_munzel"),
      default="welch"),
    Q("exclusions", "Technical exclusion criteria: one per line as CODE: rule (empty line to finish)",
      "QC rules with numeric thresholds, decided now.",
      "These are the ONLY legitimate exclusions. Statistical outliers are never an exclusion criterion.",
      "The template's exclusion_reason accepts only these codes; anything else is a validation error.",
      "SEAL: seal resistance < 1 GΩ  /  RS: series resistance > 10 MΩ", kind="exclusions", required=False),
    Q("sensitivity", "Pre-declared sensitivity analyses (comma-separated numbers to REMOVE, Enter keeps all)",
      "Analyses run alongside the primary and reported whatever they show.",
      "Pre-declaring them prevents choosing afterwards the one that 'works'.",
      "Each is reported with its result; disagreements are flagged, never used to replace the primary.",
      "Enter", kind="sensitivity", required=False),
    Q("planned_n", "Planned n per group (independent units), or empty",
      "The stopping rule.", "Prevents adding data until significance.", "Stored.", "6", kind="optnumber",
      required=False, default=None),
    Q("planned_blocks", "Planned number of blocks, or empty", "How many independent blocks.",
      "More blocks, not more measurements per block, increase the effective n.", "Stored.", "6",
      kind="optnumber", required=False, default=None),
    Q("planned_basis", "Basis for the planned n", "Where the number comes from.",
      "e.g. the precision sheet of a pilot, using the conservative SD.", "Stored.",
      "precision sheet of the 2026 pilot, conservative SD, MDE ≈ δ", required=False, default=""),
    Q("seed", "Random seed", "Seed for all simulations and permutations.",
      "Fixing it makes every number reproducible.", "Change only before data are analysed.", "12345",
      kind="number", default=12345),
]


class Assistant:
    def __init__(self, input_fn=input, print_fn=print):
        self.input, self.print = input_fn, print_fn
        self.answers = {}

    # ---------------- printing
    def _block(self, q: Q, i, n):
        p = self.print
        p("")
        p("─" * WRAP)
        p(f"[{i}/{n}] {q.title}")
        for lab, txt in (("What", q.what), ("Why", q.why), ("Consequences", q.consequences),
                         ("Example", q.example)):
            p(textwrap.fill(f"{lab}: {txt}", WRAP, subsequent_indent="    "))
        d = self._default(q)
        if d not in (None, ""):
            p(f"Default: {d}")
        p("(type ? for more help)")

    def _default(self, q):
        return q.default_fn(self.answers) if q.default_fn else q.default

    def _more(self, q):
        self.print(textwrap.fill(q.more or "No further help for this question; see "
                                 "docs/guia_pipeline_estadistico.md, Phase A.", WRAP))

    # ---------------- parsing
    def _read(self, prompt):
        return self.input(prompt).strip()

    def _ask_one(self, q: Q):
        d = self._default(q)
        if q.kind == "list":
            return self._ask_list(q)
        if q.kind == "exclusions":
            return self._ask_exclusions(q)
        if q.kind == "sensitivity":
            return self._ask_sensitivity(q)
        while True:
            suffix = f" [{d}]" if d not in (None, "") else ""
            if q.kind == "choice":
                suffix = f" ({'/'.join(q.choices)})" + suffix
            if q.kind == "yesno":
                suffix = " (Y/N)"
            raw = self._read(f"> {q.title}{suffix}: ")
            if raw == "?":
                self._more(q)
                continue
            if raw == "":
                if d not in (None, "") or not q.required:
                    return d
                self.print("  An answer is required.")
                continue
            try:
                return self._parse(q, raw)
            except ValueError as e:
                self.print(f"  {e}")

    def _parse(self, q, raw):
        if q.kind == "yesno":
            r = raw.casefold()
            if r in ("y", "yes", "s", "si", "sí"):
                return True
            if r in ("n", "no"):
                return False
            raise ValueError("Answer Y or N.")
        if q.kind == "choice":
            if raw not in q.choices:
                raise ValueError(f"Choose one of: {', '.join(q.choices)}.")
            return raw
        if q.kind in ("number", "optnumber"):
            try:
                v = float(raw)
            except ValueError:
                raise ValueError("Enter a number.")
            if q.key == "alpha" and not 0 < v < 0.5:
                raise ValueError("α must be in (0, 0.5).")
            if q.key in ("delta", "tolerance", "noise_vehicle_sd", "noise_between_session") and v < 0:
                raise ValueError("Must be ≥ 0.")
            if q.key == "delta" and v == 0:
                raise ValueError("δ must be > 0 (or leave empty for none).")
            if q.key in ("seed", "planned_n", "planned_blocks"):
                return int(v)
            return v
        if q.key == "bounds":
            parts = raw.replace(",", " ").split()
            if len(parts) != 2:
                raise ValueError("Give two numbers: MIN MAX.")
            lo, hi = float(parts[0]), float(parts[1])
            if not lo < hi:
                raise ValueError("MIN must be < MAX.")
            return (lo, hi)
        return raw

    def _ask_list(self, q):
        items = []
        while True:
            raw = self._read(f"  {q.title.split('(')[0].strip()} #{len(items) + 1}: ")
            if raw == "?":
                self._more(q)
                continue
            if raw == "":
                if items:
                    break
                self.print("  At least one is required.")
                continue
            name = normalize_label(raw)
            allg = items + ([self.answers["control"]] if q.key == "treatments" else [])
            if label_key(name) in {label_key(x) for x in allg}:
                self.print(f"  '{name}' is already listed (case/spacing ignored).")
                continue
            from difflib import SequenceMatcher
            close = [x for x in allg if SequenceMatcher(None, label_key(x), label_key(name)).ratio() >= 0.85]
            if close:
                self.print(f"  Note: '{name}' is very similar to '{close[0]}'. Keep both? (Y/N)")
                if self._read("  > ").casefold() not in ("y", "yes"):
                    continue
            items.append(name)
        return items

    def _ask_exclusions(self, q):
        items = []
        while True:
            raw = self._read(f"  criterion #{len(items) + 1} (CODE: rule): ")
            if raw == "?":
                self._more(q)
                continue
            if raw == "":
                break
            if ":" not in raw:
                self.print("  Use the form CODE: rule (e.g. SEAL: seal resistance < 1 GΩ).")
                continue
            code, rule = (s.strip() for s in raw.split(":", 1))
            if not code or not rule or code in [c["code"] for c in items]:
                self.print("  Need a unique code and a rule.")
                continue
            items.append({"code": code, "rule": rule})
        return items

    def _ask_sensitivity(self, q):
        names = list(BUILTIN_SENSITIVITY)
        if not self.answers.get("block"):
            names.remove("block_analysis")
        for i, n in enumerate(names, 1):
            self.print(f"  {i}. {n}: {BUILTIN_SENSITIVITY[n]}")
        while True:
            raw = self._read("> numbers to remove (Enter keeps all): ")
            if raw == "?":
                self._more(q)
                continue
            try:
                drop = {int(s) for s in raw.replace(",", " ").split()}
            except ValueError:
                self.print("  Enter numbers separated by commas.")
                continue
            if any(d < 1 or d > len(names) for d in drop):
                self.print("  Out of range.")
                continue
            keep = [n for i, n in enumerate(names, 1) if i not in drop]
            if "without_flagged_values" not in keep:
                self.print("  Note: the sensitivity without flagged values is recommended.")
            return keep

    # ---------------- main
    def run(self) -> dict:
        self.print(__doc__)
        qs = QUESTIONS
        i = 0
        while i < len(qs):
            q = qs[i]
            if q.when and not q.when(self.answers):
                self.answers.pop(q.key, None)
                i += 1
                continue
            self._block(q, i + 1, len(qs))
            self.answers[q.key] = self._ask_one(q)
            i += 1
        while True:
            plan = self.build_plan()
            text = dump_plan(plan)
            self.print("\n" + "═" * WRAP + "\nREVIEW\n" + text)
            try:
                p = plan_from_dict(plan)
                for w in p.warnings:
                    self.print(f"  warning: {_msg(w)}")
            except PlanError as e:
                self.print(str(e))
            raw = self._read("> Accept (Enter), or type a question key to change it "
                             f"({', '.join(q.key for q in qs)}): ")
            if raw == "":
                try:
                    return plan_from_dict(plan).data   # full plan, defaults made explicit
                except PlanError:
                    self.print("  The plan is invalid; change the fields listed above.")
                    continue
            q = next((q for q in qs if q.key == raw), None)
            if q is None:
                self.print("  Unknown key.")
                continue
            self._block(q, qs.index(q) + 1, len(qs))
            self.answers[q.key] = self._ask_one(q)
            # questions that became relevant (or irrelevant) after the change
            for j, q2 in enumerate(qs):
                active = q2.when is None or q2.when(self.answers)
                if not active:
                    self.answers.pop(q2.key, None)
                elif q2.key not in self.answers:
                    self._block(q2, j + 1, len(qs))
                    self.answers[q2.key] = self._ask_one(q2)

    def build_plan(self) -> dict:
        a = self.answers
        bounds = a.get("bounds") or None
        sens = a.get("sensitivity")
        if sens is None:
            sens = [s for s in DEFAULT_PLAN["sensitivity_analyses"] if a.get("block") or s != "block_analysis"]
        wr = {"yes": True, "no": False}.get(a.get("wide_rows", "unknown"), "unknown")
        return {
            "schema_version": 3,
            "study": {"title": a["title"], "author": a.get("author", ""),
                      "date_written": dt.date.today().isoformat(), "data_seen": a["data_seen"],
                      "data_seen_details": a.get("data_seen_details", "")},
            "estimand": {"statement": a.get("estimand", ""), "protocol": a.get("protocol", "")},
            "response": {"name": a.get("response_name", "value"), "units": a.get("units", ""),
                         "bounds": {"lower": bounds[0] if bounds else None, "upper": bounds[1] if bounds else None,
                                    "applies_to": a.get("bounds_applies_to", "mean")},
                         "out_of_range_tolerance": a.get("tolerance", 0.0) or 0.0},
            "experimental_unit": a.get("experimental_unit", ""),
            "block": {"variable": a.get("block") or None, "wide_rows_are_sessions": wr},
            "groups": {"control": a["control"], "treatments": a["treatments"]},
            "families": {"variable": a.get("family_var") or None, "levels": a.get("family_levels", []) or [],
                         "alpha_scope": a.get("alpha_scope", "per_family")},
            "analysis": {"method": a.get("method", "welch"), "adjustment": a.get("adjustment", "holm"),
                         "direction": a.get("direction", "two-sided"),
                         "direction_justification": a.get("direction_justification", ""),
                         "alpha": a.get("alpha", 0.05), "delta": a.get("delta"),
                         "delta_justification_biology": a.get("delta_justification", ""),
                         "assay_noise": {"vehicle_sd": a.get("noise_vehicle_sd"),
                                         "between_session_sd_of_mean": a.get("noise_between_session"),
                                         "source": ""},
                         "seed": a.get("seed", 12345)},
            "exclusion_criteria": a.get("exclusions") or [],
            "sensitivity_analyses": sens,
            "planned_n": {"per_group": a.get("planned_n"), "blocks": a.get("planned_blocks"),
                          "basis": a.get("planned_basis", "")},
        }
