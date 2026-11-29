import numpy as np
import pandas as pd

from vsctrl import blocks as B
from vsctrl.io import FamilyData


def _fam(groups, blocks):
    return FamilyData(name=None, control="ctrl", groups=groups, blocks=blocks,
                      rows={g: np.arange(len(x)) for g, x in groups.items()},
                      sources={g: np.array(["f"] * len(x)) for g, x in groups.items()})


def test_confounding_detected():
    g = {"ctrl": np.array([1., 2, 3, 2, 1, 3]), "A": np.array([5., 6, 7, 6]), "B": np.array([3., 4, 5, 4])}
    b = {"ctrl": np.array(["d1", "d1", "d2", "d2", "d3", "d3"]), "A": np.array(["d4", "d4", "d5", "d5"]),
         "B": np.array(["d1", "d2", "d3", "d1"])}
    w = []
    B.block_design(_fam(g, b), w)
    assert any("CONFOUNDING" in x.message and "'A'" in x.message for x in w)
    assert not any("CONFOUNDING" in x.message and "'B'" in x.message for x in w)
    assert any("Blocks without control" in x.message for x in w)
    assert B.confounded_treatments(_fam(g, b)) == ["A"]


def test_balanced_design_no_confounding():
    rng = np.random.default_rng(0)
    bl = np.repeat([f"d{i}" for i in range(5)], 2)
    g = {k: rng.normal(0, 1, 10) for k in ("ctrl", "A", "B")}
    w = []
    B.block_design(_fam(g, {k: bl for k in g}), w)
    assert not any("CONFOUNDING" in x.message for x in w)


def test_within_block_contrasts_hand_computation():
    g = {"ctrl": np.array([1., 3, 2, 4, 3, 5]), "A": np.array([11., 12, 13, 15, 14, 18])}
    bl = np.array(["x", "x", "y", "y", "z", "z"])
    res = B.within_block_contrasts(_fam(g, {"ctrl": bl, "A": bl}), 0.05, "two-sided")
    db = np.array([11.5 - 2, 14 - 3, 16 - 4])
    r = res.iloc[0]
    assert np.isclose(r["difference"], db.mean())
    assert np.isclose(r["se"], db.std(ddof=1) / np.sqrt(3))
    assert r["df"] == 2 and r["n_blocks_used"] == 3


def test_block_effect_cancels():
    """A huge additive block effect does not widen the within-block SE."""
    rng = np.random.default_rng(1)
    bl = np.repeat([f"d{i}" for i in range(6)], 3)
    beff = np.repeat(rng.normal(0, 100, 6), 3)
    g = {"ctrl": beff + rng.normal(0, 1, 18), "A": beff + 5 + rng.normal(0, 1, 18)}
    res = B.within_block_contrasts(_fam(g, {"ctrl": bl, "A": bl}), 0.05, "two-sided")
    assert res.iloc[0]["se"] < 1.5 and res.iloc[0]["significant"]


def test_r_export(tmp_path):
    rng = np.random.default_rng(0)
    bl = np.repeat([f"d{i}" for i in range(5)], 2)
    g = {k: rng.normal(0, 1, 10) for k in ("ctrl", "A")}
    data_path, p = B.export_r(_fam(g, {k: bl for k in g}), tmp_path, 0.05, "greater", "maxt", "PRIMARY", "abc",
                              "3.0.0")
    assert (data_path, p) == (tmp_path / "mixed_model_data.csv", tmp_path / "mixed_model.R")
    txt = p.read_text()
    assert 'adjust = "mvt"' in txt and 'side = ">"' in txt and "varIdent" in txt and "trt.vs.ctrl" in txt
    assert txt.count("(") == txt.count(")")
    d = pd.read_csv(tmp_path / "mixed_model_data.csv")
    assert list(d.columns) == ["group", "block", "value"] and len(d) == 20
