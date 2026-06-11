import pytest
from deltafarm.core.risk.caps import check_order, CapExceeded


def test_allows_order_within_caps():
    check_order(notional_usd=60, current_total_usd=0,
                max_order_usd=120, max_notional_usd=120)  # no raise


def test_rejects_over_per_order_cap():
    with pytest.raises(CapExceeded, match="per-order"):
        check_order(130, 0, max_order_usd=120, max_notional_usd=500)


def test_rejects_over_total_notional_cap():
    with pytest.raises(CapExceeded, match="total notional"):
        check_order(60, 80, max_order_usd=120, max_notional_usd=120)
