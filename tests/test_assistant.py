"""The guided assistant, driven by scripted answers."""

import yaml

from vsctrl.assistant import Assistant
from vsctrl.plan import dump_plan, load_plan


def _script(answers):
    it = iter(answers)
    out = []
    return (lambda prompt="": next(it)), out.append, out


def test_assistant_builds_valid_plan(tmp_path):
    answers = [
        "Cav3 screen", "R. C.",            # title, author
        "?", "Y", "v1 results",            # data_seen with help, details
        "", "",                            # estimand (default), protocol
        "inhibition", "%",                 # response, units
        "0 100", "mean", "5",              # bounds, applies_to, tolerance
        "one cell",                        # experimental unit
        "",                                # block (default recording_date)
        "Vehicle",                         # control
        "Clevidipine", "Clevidipin", "N", "Mestranol", "",   # treatments; reject near-duplicate
        "",                                # family var (none)
        "two-sided",                       # direction
        "30", "below 30 % not pursued",    # delta + justification
        "", "",                            # noise
        "", "", "",                        # alpha, adjustment, method (defaults)
        "SEAL: seal < 1 GOhm", "",         # exclusions
        "",                                # sensitivity (keep all)
        "6", "", "",                       # planned n, blocks, basis
        "",                                # seed
        "",                                # accept
    ]
    inp, pr, printed = _script(answers)
    plan = Assistant(inp, pr).run()
    p = tmp_path / "plan.yaml"
    p.write_text(dump_plan(plan), encoding="utf-8")
    loaded = load_plan(p)
    d = loaded.data
    assert d["groups"]["treatments"] == ["Clevidipine", "Mestranol"]
    assert d["study"]["data_seen"] is True and d["analysis"]["delta"] == 30
    assert d["block"]["variable"] == "recording_date"
    assert d["response"]["bounds"] == {"lower": 0.0, "upper": 100.0, "applies_to": "mean"}
    assert d["exclusion_criteria"] == [{"code": "SEAL", "rule": "seal < 1 GOhm"}]
    text = "\n".join(map(str, printed))
    assert "What:" in text and "Why:" in text and "Consequences:" in text and "Example:" in text
    assert "very similar" in text


def test_assistant_validates_answers():
    from vsctrl.assistant import QUESTIONS
    a = Assistant(lambda p="": "", lambda *x: None)
    q_alpha = next(q for q in QUESTIONS if q.key == "alpha")
    q_dir = next(q for q in QUESTIONS if q.key == "direction")
    q_bounds = next(q for q in QUESTIONS if q.key == "bounds")
    for q, bad, msg in ((q_alpha, "0.7", "(0, 0.5)"), (q_dir, "up", "Choose one of"),
                        (q_bounds, "100 0", "MIN must be < MAX")):
        try:
            a._parse(q, bad)
        except ValueError as e:
            assert msg in str(e)
        else:
            raise AssertionError(f"{q.key} accepted {bad!r}")
