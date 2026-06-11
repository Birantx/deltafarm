import pytest
from deltafarm.core.execution.builder import build_builder_param, BuilderError


def test_builds_param_lowercased():
    p = build_builder_param("0xABCdef", 20)
    assert p == {"b": "0xabcdef", "f": 20}


def test_rejects_zero_or_negative_fee():
    with pytest.raises(BuilderError):
        build_builder_param("0xabc", 0)


def test_rejects_fee_over_perp_cap():
    with pytest.raises(BuilderError, match="cap"):
        build_builder_param("0xabc", 101)


def test_fee_is_int():
    p = build_builder_param("0xabc", 30)
    assert isinstance(p["f"], int)
