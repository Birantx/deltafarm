"""Pure Lighter SDK -> facade field mappings, isolated from `import lighter` so they
unit-test OFFLINE (no SDK). Used by lighter_client.LighterLiveClient.

The traps these guard (all flagged by live-API research, all real-money on the live
cross pair):
  - order-book prices/sizes are ALREADY decimal strings — just float(); the size/price
    decimals apply ONLY to the signed order path, never to reads;
  - funding_rates() republishes several venues' rates per market — filter
    exchange=='lighter' or you'd hedge off the wrong venue's funding;
  - a position's `position` is the UNSIGNED magnitude; direction is the SEPARATE integer
    `sign` (+1 long, -1 short) — forgetting the multiply makes a short look like a long.
"""
from __future__ import annotations


def best_bid_ask(ob):
    """(bid, ask) from an order_book_orders response; bids[0]=highest, asks[0]=lowest.
    `price` is an already-decimal string. None on an empty side."""
    bid = float(ob.bids[0].price) if ob.bids else None
    ask = float(ob.asks[0].price) if ob.asks else None
    return bid, ask


def lighter_funding(funding_rows, market_id):
    """Lighter's OWN hourly funding for `market_id` (filter exchange=='lighter').
    `rate` is already per-hour, + = longs pay shorts. Raises if no row."""
    for r in funding_rows:
        if r.market_id == market_id and r.exchange == "lighter":
            return float(r.rate)
    raise KeyError(f"no Lighter funding row for market {market_id}")


def position_dict(p):
    """{coin, szi, entry_px} from an AccountPosition, or None if flat. szi is
    signed: magnitude(`position`) * `sign`."""
    mag = float(p.position)
    if mag == 0.0:
        return None
    return {"coin": p.symbol, "szi": mag * p.sign, "entry_px": float(p.avg_entry_price)}
