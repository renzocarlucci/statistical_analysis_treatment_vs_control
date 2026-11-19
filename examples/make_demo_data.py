"""Create a synthetic, study-agnostic demo dataset for the user guide.

Scenario: cell-viability screen (% of untreated), 4 compounds vs DMSO,
measured on 6 plates (blocks), 2 wells per group and plate. One well is
excluded for a technical reason (code PIPET). Values are simulated; nothing
here is real data.

    python examples/make_demo_data.py examples/demo
creates  examples/demo/demo_data_long.xlsx  (long format, one row per well)
         examples/demo/demo_data_wide.xlsx  (wide format, no blocks)
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

out = Path(sys.argv[1] if len(sys.argv) > 1 else "examples/demo")
out.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(2026)

true_mean = {"DMSO": 100.0, "Compound A": 98.0, "Compound B": 80.0,
             "Compound C": 55.0, "Compound D": 92.0}
true_sd = {"DMSO": 4.0, "Compound A": 4.0, "Compound B": 6.0,
           "Compound C": 12.0, "Compound D": 5.0}
plate_effect = rng.normal(0, 4, 6)          # additive plate-to-plate shift

rows, k = [], 0
for p in range(6):
    for g in true_mean:
        for w in range(2):
            k += 1
            rows.append({
                "group": g,
                "value": round(true_mean[g] + plate_effect[p] + rng.normal(0, true_sd[g]), 2),
                "block": f"plate{p + 1}",
                "date": f"2026-11-{p + 2:02d}",
                "measurement_id": f"P{p + 1}-W{k:03d}",
                "excluded": "N",
                "exclusion_reason": None,
            })
df = pd.DataFrame(rows)
# one technically excluded well (pipetting error noted in the lab book)
i = df.index[(df["group"] == "Compound D") & (df["block"] == "plate3")][0]
df.loc[i, ["value", "excluded", "exclusion_reason"]] = [41.0, "Y", "PIPET"]
df.to_excel(out / "demo_data_long.xlsx", sheet_name="data", index=False)

kept = df[df["excluded"] == "N"]
wide = pd.DataFrame({g: pd.Series(kept.loc[kept["group"] == g, "value"].to_numpy())
                     for g in true_mean})
wide.to_excel(out / "demo_data_wide.xlsx", index=False)
print(f"Written: {out / 'demo_data_long.xlsx'}, {out / 'demo_data_wide.xlsx'}")
