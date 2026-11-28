"""Rewrite the golden snapshots from the code of this checkout:
tests/golden/demo_long.json and demo_wide.json (the synthetic demo) and
tests/golden/scenario_<case>.json (the synthetic scenarios).

The snapshots are the reference that tests/test_golden.py::test_golden_demo
and tests/test_golden_scenarios.py::test_golden_scenario compare every run
output against. Rewriting them accepts whatever the code
now produces. A change that moves a number is a statistical change: it is
decided in the design session and recorded in CHANGELOG.md before the
snapshots are regenerated. A refactor never regenerates them.

    python tests/golden/regenerate.py --i-know-this-changes-the-reference [CASE ...]

CASE is long, wide or a scenario name (s1, ...); the default is all of them.
"""

import argparse
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))       # the checkout under test, not the env's install
sys.path.insert(0, str(REPO / "tests"))

FLAG = "--i-know-this-changes-the-reference"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(FLAG, dest="confirmed", action="store_true",
                    help="required: confirms that the golden reference is meant to change")
    ap.add_argument("cases", nargs="*", metavar="CASE", help="long, wide or a scenario; default: all")
    a = ap.parse_args(argv)
    import test_golden_scenarios as S
    known = ["long", "wide"] + list(S.SCENARIOS)
    a.cases = a.cases or known
    if set(a.cases) - set(known):
        ap.error(f"cases must be among {known}")
    if not a.confirmed:
        print(f"Refusing to rewrite the golden snapshots without {FLAG}.\n"
              "They are the reference for test_golden_demo and test_golden_scenario; see this script's docstring.", file=sys.stderr)
        return 2

    import test_golden as G
    import vsctrl
    print(f"vsctrl from {Path(vsctrl.__file__).resolve().parent}")
    for case in a.cases:
        demo = case in ("long", "wide")
        with tempfile.TemporaryDirectory() as td:
            doc = G.demo_snapshot(G.run_demo(case, Path(td)) if demo else S.run_scenario(case, Path(td)))
        out = HERE / (f"demo_{case}.json" if demo else f"scenario_{case}.json")
        out.write_text(G.dumps(doc) + "\n", encoding="utf-8")
        print(f"Written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
