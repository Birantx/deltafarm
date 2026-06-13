"""Live Lighter client facade over the real `lighter-sdk` (elliottech/lighter-python).

This is the SDK-specific glue that `build_lighter_client` (in cli.py) constructs at
cross-venue runtime. It exposes the small sync `client` contract that `LighterAdapter`
expects, wrapping the SDK's async calls in `asyncio.run`:

    mid(coin) -> float
    top_of_book(coin) -> (bid|None, ask|None)
    funding(coin) -> float            # hourly, positive = longs pay shorts
    raw_positions() -> list[dict]      # [{coin, szi, entry_px}]
    submit_order(coin, is_buy, sz, limit_px, reduce_only) -> {ok, filled, avg_px, sz, oid}
    cancel(coin, oid) -> dict

`import lighter` is at module top, but this module is imported ONLY lazily from
build_lighter_client (a cross-venue-runtime path), so the offline test suite — which
never touches build_lighter_client — runs with no SDK installed. The bug-prone field
mappings live in `lighter_mappings` (no SDK import) and are unit-tested offline; the SDK
stays behind the live-validated seam.

READ path (mid/top_of_book/funding/raw_positions): public HTTP via `lighter.ApiClient`,
NO signing key, NO native binary. Validated live against mainnet market_id=24 (HYPE).
WRITE path (submit_order/cancel): `lighter.SignerClient` with the L2 api key, built +
closed INSIDE each call's event loop (never cached — aiohttp clients are loop-bound, and
each call is its own asyncio.run). The read/paper path builds no signer, so it needs
neither the key nor the native signer. The order + fill-confirmation mapping is the
LIVE-VALIDATE seam — exercised the first time a real tiny cross pair runs.
"""
from __future__ import annotations

import asyncio
import time

import lighter

from .lighter_mappings import best_bid_ask, lighter_funding, position_dict

# Default api_key_index slot if none is configured. The slot the L2 signing key is
# actually registered under is account-specific — pass it in (LIGHTER_API_KEY_INDEX).
# (Live-caught: this account's key is at slot 4, not 0; a hardcoded 0 made check_client
# reject the signer with "private key does not match the one on Lighter".)
DEFAULT_API_KEY_INDEX = 0


class LighterLiveClient:
    def __init__(self, *, host: str, market_index: int, account_index: int,
                 api_key: str | None, size_decimals: int, price_decimals: int,
                 coin: str, api_key_index: int = DEFAULT_API_KEY_INDEX):
        self._host = host
        self._coin_to_market = {coin: int(market_index)}
        self._account_index = int(account_index)
        self._api_key = api_key
        self._api_key_index = int(api_key_index)
        self._szdec = int(size_decimals)
        self._pxdec = int(price_decimals)
        self._coid = int(time.time() * 1000) % 1_000_000_000   # unique-ish base

    def _market(self, coin: str) -> int:
        try:
            return self._coin_to_market[coin]
        except KeyError:
            raise KeyError(f"no Lighter market_index configured for {coin!r} "
                           f"(set LIGHTER_MARKET_INDEX for the active PAIR_COIN)")

    # --- read path: public, no auth, fresh ApiClient per call (aiohttp loop-bound) ---
    def _read(self, coro_fn):
        async def run():
            client = lighter.ApiClient(lighter.Configuration(host=self._host))
            try:
                return await coro_fn(client)
            finally:
                await client.close()
        return asyncio.run(run())

    def top_of_book(self, coin: str):
        mkt = self._market(coin)

        async def fn(client):
            ob = await lighter.OrderApi(client).order_book_orders(market_id=mkt, limit=1)
            return best_bid_ask(ob)
        return self._read(fn)

    def mid(self, coin: str) -> float:
        mkt = self._market(coin)

        async def fn(client):
            oa = lighter.OrderApi(client)
            bid, ask = best_bid_ask(await oa.order_book_orders(market_id=mkt, limit=1))
            if bid is not None and ask is not None:
                return (bid + ask) / 2.0
            # one side empty: fall back to last trade so mid never divides by a gap.
            d = await oa.order_book_details(market_id=mkt)
            return float(d.order_book_details[0].last_trade_price)
        return self._read(fn)

    def funding(self, coin: str) -> float:
        mkt = self._market(coin)

        async def fn(client):
            fr = await lighter.FundingApi(client).funding_rates()
            return lighter_funding(fr.funding_rates, mkt)
        return self._read(fn)

    def raw_positions(self) -> list[dict]:
        async def fn(client):
            resp = await lighter.AccountApi(client).account(
                by="index", value=str(self._account_index))
            return [d for d in (position_dict(p) for p in resp.accounts[0].positions) if d]
        return self._read(fn)

    # --- write path: LIVE-VALIDATE seam (not exercised in paper) ---
    # The signer is built + closed INSIDE each call's event loop, never cached. Two
    # reasons, both live-caught: (1) SignerClient.__init__ builds an aiohttp
    # ApiClient, whose TCPConnector requires a RUNNING loop — building it in sync
    # context raised "no running event loop"; (2) an aiohttp client is bound to the
    # loop that created it, so a cached signer would break on the 2nd order (each
    # call is its own asyncio.run loop → "Event loop is closed"). Per-call build also
    # re-runs check_client every order and re-syncs the nonce from chain.
    async def _open_signer(self):
        if not self._api_key:
            raise RuntimeError("LIGHTER_API_KEY required to place live Lighter orders")
        signer = lighter.SignerClient(
            url=self._host, account_index=self._account_index,
            api_private_keys={self._api_key_index: self._api_key})
        err = signer.check_client()                 # sync FFI; None == OK
        if err is not None:
            await signer.close()
            raise RuntimeError(f"Lighter signer check failed: {err}")
        return signer

    def submit_order(self, coin, is_buy, sz, limit_px, reduce_only=False) -> dict:
        mkt = self._market(coin)
        self._coid += 1
        coid = self._coid
        base_amount = round(sz * 10 ** self._szdec)        # signed path scales to ints
        price = round(limit_px * 10 ** self._pxdec)

        async def run():
            signer = await self._open_signer()
            try:
                # Snapshot the position BEFORE ordering — it is the authoritative
                # fallback if the (eventually-consistent) order endpoint lags past
                # our poll budget. Can't be read after the fact, so capture it now.
                pre_szi, _pre_entry = await self._coin_position(signer.api_client, coin)
                api_key_index, nonce = signer.nonce_manager.next_nonce(self._api_key_index)
                # marketable LIMIT-IOC: cross the spread up to limit_px, cancel the rest —
                # no resting order, bounded slippage. is_ask is the INVERSE of is_buy.
                _tx, resp, err = await signer.create_order(
                    market_index=mkt, client_order_index=coid,
                    base_amount=base_amount, price=price, is_ask=(not is_buy),
                    order_type=signer.ORDER_TYPE_LIMIT,
                    time_in_force=signer.ORDER_TIME_IN_FORCE_IMMEDIATE_OR_CANCEL,
                    order_expiry=signer.DEFAULT_IOC_EXPIRY,
                    reduce_only=reduce_only, trigger_price=0,
                    nonce=nonce, api_key_index=api_key_index)
                if err is not None or resp is None or getattr(resp, "code", None) != 200:
                    return {"ok": False, "filled": False, "avg_px": None, "sz": 0.0,
                            "oid": coid, "fill_status": "rejected"}
                # The ack carries NO fill; confirm via a follow-up authed query. Wait for
                # the predicted execution time first. predicted_execution_time_ms is an
                # ABSOLUTE epoch-ms timestamp, NOT a duration (live-caught: feeding it
                # straight to sleep()/1000 slept ~56 YEARS and hung the bot after every
                # order). Take the remaining time-to-execution, clamped to [0.25s, 3s] so
                # a stale/garbage value can never stall the fill query.
                wait_s = (getattr(resp, "predicted_execution_time_ms", 0) - time.time() * 1000) / 1000.0
                await asyncio.sleep(min(max(wait_s, 0.25), 3.0))
                avg_px, filled_sz, oid, terminal = await self._fill_status(signer, coid)
                if terminal:
                    # Authoritative: the order reached a terminal (inactive) state.
                    return {"ok": True, "filled": filled_sz > 0, "avg_px": avg_px,
                            "sz": filled_sz if filled_sz > 0 else sz,
                            "oid": oid if oid is not None else coid,
                            "fill_status": "confirmed"}
                # Endpoint lagged past budget. NEVER conclude filled=False from a silent
                # order row — the position is the source of truth. Reconcile against it.
                post_szi, post_entry = await self._coin_position(signer.api_client, coin)
                return self._reconcile_fill(coid, is_buy, sz, pre_szi, post_szi, post_entry)
            finally:
                await signer.close()
        return asyncio.run(run())

    async def _fill_status(self, signer, coid: int, budget_s: float = 5.0,
                           cadence_s: float = 0.4):
        """Poll the (eventually-consistent) inactive-orders endpoint until OUR order
        reaches a terminal state, or the budget expires.

        Returns (avg_px, filled_sz, order_index, terminal):
          terminal=True  -> the order row was found; filled_sz is authoritative
                            (read off the row even when status is 'canceled', since a
                            partial-fill IOC cancels the remainder with a REAL fill).
          terminal=False -> the order never appeared within budget; the caller MUST
                            fall back to position truth, NOT assume no fill.
        A missed fill is catastrophic (false leg-failure -> naked unwind); extra
        latency is free, so the budget is generous and terminal-driven."""
        auth, _ = signer.create_auth_token_with_expiry(api_key_index=self._api_key_index)
        oa = lighter.OrderApi(signer.api_client)
        mkt = next(iter(self._coin_to_market.values()))
        deadline = time.time() + budget_s
        while True:
            res = await oa.account_inactive_orders(
                authorization=auth, account_index=self._account_index,
                market_id=mkt, limit=50)
            for o in res.orders:
                if o.client_order_index == coid:
                    f = float(o.filled_base_amount)
                    avg = (float(o.filled_quote_amount) / f) if f > 0 else None
                    return avg, f, o.order_index, True
            if time.time() >= deadline:
                return None, 0.0, None, False
            await asyncio.sleep(cadence_s)

    async def _coin_position(self, api_client, coin: str):
        """(signed_size, entry_px) for `coin`, or (0.0, None) if flat. Account-by-index
        is a public read; reuse whatever ApiClient the caller already holds."""
        resp = await lighter.AccountApi(api_client).account(
            by="index", value=str(self._account_index))
        for p in resp.accounts[0].positions:
            d = position_dict(p)
            if d and d["coin"] == coin:
                return d["szi"], d.get("entry_px")
        return 0.0, None

    def _reconcile_fill(self, coid, is_buy, sz, pre_szi, post_szi, post_entry) -> dict:
        """Decide the fill from POSITION DELTA when the order endpoint lagged. Three
        outcomes: confirmed-no-fill (position didn't move -> safe), filled (moved ~the
        order size), or UNKNOWN (ambiguous partial -> exposure_unknown -> STILL EXPOSED;
        the strategy must halt, never auto-unwind on this)."""
        delta = post_szi - pre_szi
        signed_expect = sz if is_buy else -sz
        tol = max(0.02 * sz, 10 ** -self._szdec)
        if abs(delta) <= tol:
            # Position did not move -> the order genuinely took nothing. Safe.
            return {"ok": True, "filled": False, "avg_px": None, "sz": 0.0,
                    "oid": coid, "fill_status": "no-fill-by-position"}
        if abs(delta - signed_expect) <= tol:
            # Moved ~the order size in the expected direction -> it filled. Use the
            # post entry_px as the avg only if we opened from flat (else it is blended).
            avg = post_entry if abs(pre_szi) <= tol else None
            return {"ok": True, "filled": True, "avg_px": avg, "sz": abs(delta),
                    "oid": coid, "fill_status": "fill-by-position"}
        # Ambiguous (partial / unexpected delta) -> cannot confirm. Surface as exposed.
        return {"ok": True, "filled": False, "avg_px": None, "sz": 0.0, "oid": coid,
                "exposure_unknown": True, "fill_status": "unknown",
                "position_delta": delta}

    def cancel(self, coin, oid) -> dict:
        mkt = self._market(coin)

        async def run():
            signer = await self._open_signer()
            try:
                api_key_index, nonce = signer.nonce_manager.next_nonce(self._api_key_index)
                _tx, resp, err = await signer.cancel_order(
                    market_index=mkt, order_index=oid,
                    nonce=nonce, api_key_index=api_key_index)
                return {"ok": err is None and resp is not None
                        and getattr(resp, "code", None) == 200, "oid": oid}
            finally:
                await signer.close()
        return asyncio.run(run())
