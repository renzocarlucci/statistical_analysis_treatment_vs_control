"""Rewrite the golden snapshots tests/golden/demo_long.json and demo_wide.json
from the code of this checkout.

The snapshots are the reference that tests/test_golden.py::test_golden_demo
compares every run output against. Rewriting them accepts whatever the code
now produces. A change that moves a number is a statistical change: it is
decided in the design session and recorded in CHANGELOG.md before the
snapshots are regenerated. A refactor never regenerates them.

    python tests/golden/regenerate.py --i-know-this-changes-the-reference [long] [wide]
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
    ap.add_argument("cases", nargs="*", metavar="long|wide", help="default: both")
    a = ap.parse_args(argv)
    a.cases = a.cases or ["long", "wide"]
    if set(a.cases) - {"long", "wide"}:
        ap.error("cases must be 'long' and/or 'wide'")
    if not a.confirmed:
        print(f"Refusing to rewrite the golden snapshots without {FLAG}.\n"
              "They are the reference for test_golden_demo; see this script's docstring.", file=sys.stderr)
        return 2

    import test_golden as G
    import vsctrl
    print(f"vsctrl from {Path(vsctrl.__file__).resolve().parent}")
    for case in a.cases:
        with tempfile.TemporaryDirectory() as td:
            doc = G.demo_snapshot(G.run_demo(case, Path(td)))
        out = HERE / f"demo_{case}.json"
        out.write_text(G.dumps(doc) + "\n", encoding="utf-8")
        print(f"Written: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
