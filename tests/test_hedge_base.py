"""HedgeAdapter is a perp-only contract: no builder code, no spot leg."""
import inspect
import pytest

from deltafarm.core.exchanges.hedge import HedgeAdapter
from deltafarm.core.exchanges.base import OrderResult, Position, BookQuote


def test_hedge_adapter_is_perp_only_no_builder_no_spot():
    methods = set(HedgeAdapter.__abstractmethods__)
    # perp-only surface
    assert methods == {"mid", "book", "funding", "perp_positions",
                       "place_perp_order", "cancel"}
    # the monetized-leg / spot surface must NOT exist on the hedge venue
    for absent in ("place_spot_order", "spot_book", "spot_balance", "spot_mid"):
        assert not hasattr(HedgeAdapter, absent)
    # place_perp_order signature carries no builder param
    sig = inspect.signature(HedgeAdapter.place_perp_order)
    assert "builder" not in sig.parameters


def test_incomplete_subclass_cannot_instantiate():
    class Partial(HedgeAdapter):
        def mid(self, coin): return 1.0
    with pytest.raises(TypeError):
        Partial()  # missing abstract methods


def test_minimal_concrete_subclass_satisfies_contract():
    class Tiny(HedgeAdapter):
        def mid(self, coin): return 100.0
        def book(self, coin): return BookQuote(bid=99.0, ask=101.0)
        def funding(self, coin): return 0.00005
        def perp_positions(self): return [Position("ETH", -0.5, 100.0)]
        def place_perp_order(self, coin, is_buy, sz, limit_px, reduce_only=False):
            return OrderResult(True, True, limit_px, sz, 7, {})
        def cancel(self, coin, oid): return {"ok": True}

    a = Tiny()
    assert a.mid("ETH") == 100.0
    assert a.book("ETH").ask == 101.0
    assert a.funding_history(0) == []  # default no-op
    r = a.place_perp_order("ETH", True, 0.5, 101.0)
    assert r.filled and r.sz == 0.5
