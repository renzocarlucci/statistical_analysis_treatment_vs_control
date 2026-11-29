"""The package version is written in two places: pyproject.toml and
vsctrl.__version__. The run manifest's vsctrl_version reads __version__, so
the two must agree."""

import tomllib
from pathlib import Path

import vsctrl


def test_pyproject_version_matches_dunder_version():
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    with pyproject.open("rb") as f:
        declared = tomllib.load(f)["project"]["version"]
    assert declared == vsctrl.__version__
