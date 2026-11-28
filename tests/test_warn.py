"""vsctrl.warn: the RunWarning type and the CODES registry."""

import dataclasses
import re

import pytest

from vsctrl.warn import CODES, PREFIXES, RunWarning


def test_run_warning_fields_and_defaults():
    w = RunWarning("DIAG_SMALL_N", "Some group has n < 5.")
    assert (w.code, w.message, w.family, w.treatments) == ("DIAG_SMALL_N", "Some group has n < 5.", None, ())
    w2 = RunWarning("BLOCK_CONFOUNDED", "x", family="HEK", treatments=("Drug A",))
    assert w2.family == "HEK" and w2.treatments == ("Drug A",)


def test_unknown_code_rejected():
    with pytest.raises(ValueError, match="Unknown warning code 'NOT_A_CODE'"):
        RunWarning("NOT_A_CODE", "text")


def test_run_warning_is_frozen():
    w = RunWarning("DIAG_SMALL_N", "text")
    with pytest.raises(dataclasses.FrozenInstanceError):
        w.message = "other"


def test_codes_are_upper_snake_with_origin_prefix():
    for code, desc in CODES.items():
        assert re.fullmatch(r"[A-Z][A-Z0-9]*(_[A-Z0-9]+)+", code), code
        assert code.startswith(PREFIXES), code
        assert isinstance(desc, str) and desc.strip() and "\n" not in desc, code
