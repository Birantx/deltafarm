from __future__ import annotations


def _max_fee_rate_str(builder_fee_tenths_bp: int) -> str:
    """HL `approveBuilderFee` wants a PERCENT string with a '%' sign, e.g.
    "0.02%". The fee is in tenths of a basis point: 1 tenth-bp = 0.001%, so
    percent = tenths_bp / 1000. 20 -> "0.02%", 100 -> "0.1%"."""
    pct = builder_fee_tenths_bp / 1000.0          # tenths-of-bp -> percent
    s = f"{pct:.3f}".rstrip("0").rstrip(".")
    return f"{s}%"


def approve_builder(exchange, builder_address: str,
                    builder_fee_tenths_bp: int) -> dict:
    """Approve the builder fee ceiling. `exchange` MUST be built from the
    MAIN wallet key, never the agent key."""
    return exchange.approve_builder_fee(
        builder_address.lower(), _max_fee_rate_str(builder_fee_tenths_bp))


def approve_agent(exchange, name: str = "deltafarm") -> tuple[dict, str]:
    """Approve a dedicated, limited agent (API) wallet. `exchange` MUST be built
    from the MAIN wallet key (the approveAgent action is signed by the account
    owner), never the agent key. The SDK GENERATES the agent keypair and returns
    (response, agent_private_key) — paste that key into HL_AGENT_KEY, then UNSET
    HL_MAIN_KEY. A *named* agent: re-approving the same name cleanly replaces it."""
    return exchange.approve_agent(name=name)


import argparse
import os
import random
import sys
import time
import eth_account
from dotenv import load_dotenv
from hyperliquid.exchange import Exchange
from hyperliquid.info import Info
from hyperliquid.utils import constants

from .config import Config
from .core.exchanges.base import BookUnavailable
from .core.exchanges.hyperliquid import HyperliquidAdapter
from .core.exchanges.paper import PaperAdapter
from .core.exchanges.lighter import LighterAdapter
from .core.exchanges.paper_hedge import PaperHedgeAdapter
from .core.execution.marketable import SpreadTooWide
from .core.risk.killswitch import flatten
from .strategies.basis import BasisStrategy, EdgeTooThin, LegFailure
from .strategies.crossvenue import CrossVenueStrategy
from .strategies.monitor import run_monitor
from .strategies.crossmonitor import run_cross_monitor
from .accounting.log import append_event, read_events
from .accounting.funding import realized_funding_usd
from .accounting.pnl import compute_pnl, builder_fee_usd
from .accounting.summary import summarize
from .accounting.dashboard import (
    legs_single, legs_cross, net_delta_usd, DashboardSnapshot, render_dashboard,
)

RECENT_EVENTS = 8

LOG_PATH = "events.jsonl"


def _url(network: str) -> str:
    return constants.MAINNET_API_URL if network == "mainnet" \
        else constants.TESTNET_API_URL


def _adapter(cfg: Config, paper: bool = False):
    url = _url(cfg.network)
    agent = eth_account.Account.from_key(cfg.agent_key)
    exch = Exchange(agent, url, account_address=cfg.account_address)
    info = Info(url, skip_ws=True)
    live = HyperliquidAdapter(info, exch, cfg.account_address,
                              cfg.builder_address, cfg.builder_fee_tenths_bp)
    return PaperAdapter(live) if paper else live


def _strategy(adapter, cfg: Config) -> BasisStrategy:
    return BasisStrategy(adapter, cfg.pair_coin, cfg.size_usd,
                         cfg.expected_hold_hours, cfg.taker_fee_bps,
                         cfg.builder_fee_tenths_bp, cfg.max_order_usd,
                         cfg.max_notional_usd, cfg.slippage_bps,
                         cfg.max_spread_bps, leverage=cfg.hl_perp_leverage,
                         spot_coin=cfg.spot_coin)


def _verify_perp_leverage(adapter, cfg: Config, paper: bool) -> None:
    """Post-enter assert: the OPEN HL perp position must sit at the configured
    leverage in ISOLATED margin. Enter() already set it and aborts if the venue
    rejects; this confirms the setting actually stuck on-chain. Loud WARNING on
    mismatch (the position is open — the operator must SEE it, not have it
    buried). Skipped in paper (nothing real was opened)."""
    if paper:
        return
    actual = adapter.perp_leverage(cfg.pair_coin)
    if actual is None:
        print(f"NOTE: could not read back {cfg.pair_coin} perp leverage to "
              f"verify (no position reported yet).")
        return
    value, is_cross = actual
    if value != cfg.hl_perp_leverage or is_cross:
        mode = "cross" if is_cross else "isolated"
        print(f"WARNING: {cfg.pair_coin} perp leverage is {value}x {mode}, "
              f"expected {cfg.hl_perp_leverage}x isolated — margin posture is "
              f"NOT what was configured. Check the position before it pumps.")
    else:
        print(f"verified: {cfg.pair_coin} perp leverage = {value}x isolated")


def build_lighter_client(cfg: Config):
    """Construct the live Lighter read+sign facade from the real SDK
    (`pip install lighter-sdk`, elliottech/lighter-python). Imported lazily so
    the rest of the CLI and the whole test suite run with no SDK installed.

    Reads (book/funding/positions) are public HTTP, validated live against the
    mainnet book; the signed order path is built lazily on first order (so the
    paper/read path needs neither the key nor the native signer) and is the
    LIVE-VALIDATE seam confirmed on the first tiny live cross pair — the same way
    the HL adapter's mappings were validated.
    """
    if (cfg.lighter_url is None or cfg.lighter_market_index is None
            or cfg.lighter_account_index is None):
        raise SystemExit(
            "Lighter not configured: set LIGHTER_URL, LIGHTER_MARKET_INDEX, and "
            "LIGHTER_ACCOUNT_INDEX (see .env.example) to use --cross.")
    try:
        from .core.exchanges.lighter_client import LighterLiveClient
    except ImportError as e:
        raise SystemExit(
            "lighter-sdk not installed — run `pip install lighter-sdk` to use "
            f"--cross with HEDGE_VENUE=lighter. ({e})")
    return LighterLiveClient(
        host=cfg.lighter_url, market_index=cfg.lighter_market_index,
        account_index=cfg.lighter_account_index, api_key=cfg.lighter_api_key,
        size_decimals=cfg.lighter_size_decimals,
        price_decimals=cfg.lighter_price_decimals, coin=cfg.pair_coin,
        api_key_index=cfg.lighter_api_key_index)


def _hedge_adapter(cfg: Config, paper: bool = False):
    if cfg.hedge_venue != "lighter":
        raise SystemExit(
            f"unsupported HEDGE_VENUE={cfg.hedge_venue!r}; only 'lighter' is "
            f"wired (venue decision). Set HEDGE_VENUE=lighter.")
    client = build_lighter_client(cfg)
    live = LighterAdapter(client, cfg.lighter_size_decimals,
                          cfg.lighter_price_decimals)
    return PaperHedgeAdapter(live) if paper else live


def _cross_strategy(hl_adapter, hedge_adapter, cfg: Config) -> CrossVenueStrategy:
    """Pure factory (no I/O) — unit-tested with fakes."""
    return CrossVenueStrategy(
        hl_adapter, hedge_adapter, cfg.pair_coin, cfg.size_usd,
        cfg.expected_hold_hours, cfg.taker_fee_bps, cfg.hedge_taker_bps,
        cfg.builder_fee_tenths_bp, cfg.max_order_usd, cfg.max_notional_usd,
        cfg.slippage_bps, cfg.max_spread_bps, cfg.size_jitter_frac,
        random.Random(), hl_leverage=cfg.hl_perp_leverage)


def _run_cross(cfg: Config, args) -> None:
    """Cross-venue command routing (status/run/flatten/monitor). The HL leg
    carries the builder code; the hedge leg neutralizes. `--paper` simulates
    both legs against live data and places nothing."""
    hl = _adapter(cfg, paper=args.paper)
    hedge = _hedge_adapter(cfg, paper=args.paper)
    tag = "[paper] " if args.paper else ""

    if args.cmd == "status":
        print("HL perp:", hl.perp_positions())
        print("hedge perp:", hedge.perp_positions())
        return

    s = _cross_strategy(hl, hedge, cfg)

    if args.cmd == "run":
        try:
            s.enter(force=args.force)
        except (EdgeTooThin, SpreadTooWide, BookUnavailable, LegFailure) as e:
            append_event(LOG_PATH, {"kind": "cross_enter_refused",
                                    "coin": cfg.pair_coin, "paper": args.paper,
                                    "reason": str(e)})
            print(tag + f"cross entry refused: {type(e).__name__}: {e}")
            return
        append_event(LOG_PATH, {"kind": "cross_enter", "coin": cfg.pair_coin,
                                "size_usd": cfg.size_usd, "paper": args.paper,
                                "forced": args.force})
        print(tag + "entered cross-venue pair"
              + (" (forced)" if args.force else ""))
        _verify_perp_leverage(hl, cfg, args.paper)
    elif args.cmd == "flatten":
        try:
            results = s.exit()
        except BookUnavailable as e:
            # A halted/one-sided book on either venue means we cannot price a
            # close leg. Say so honestly — do NOT pretend we're flat. (Mirrors
            # the single-venue flatten guard.)
            append_event(LOG_PATH, {"kind": "cross_flatten_error",
                                    "error": str(e)})
            print(f"CANNOT FLATTEN — {e}. STILL EXPOSED; retry when both books "
                  f"have two sides (check 'status --cross').")
            return
        unfilled = [r for r in results if not r.filled]
        append_event(LOG_PATH, {"kind": "cross_flatten", "coin": cfg.pair_coin,
                                "orders": len(results), "unfilled": len(unfilled)})
        if not results:
            print("already flat — no positions to close")
        elif unfilled:
            print(f"WARNING: {len(unfilled)}/{len(results)} close order(s) did "
                  f"NOT fill — STILL EXPOSED. Re-run 'flatten --cross'.")
        else:
            print(f"flattened — {len(results)} close order(s) filled")
    elif args.cmd == "monitor":
        delta_tol = 0.02 * cfg.size_usd

        def _on_event(e):
            append_event(LOG_PATH, e)
            if e.get("kind") in ("exit_warn", "exit_error"):
                print(f"WARNING [{e['kind']}]: {e.get('msg') or e.get('error')}")

        action = run_cross_monitor(
            s, hl, hedge, coin=cfg.pair_coin, delta_tolerance_usd=delta_tol,
            poll_interval_secs=cfg.poll_interval_secs, on_event=_on_event,
            sleep=time.sleep, max_iters=args.iters)
        print(f"cross monitor stopped: {action.value}")
    else:
        raise SystemExit(f"--cross does not support '{args.cmd}'")


def _since_24h_ms() -> int:
    return int((time.time() - 24 * 3600) * 1000)


def _build_snapshot(cfg: Config, args) -> DashboardSnapshot:
    """Gather live (or paper) adapter state + the local event log into a
    render-ready snapshot. All adapter I/O lives here; the renderer is pure."""
    coin = cfg.pair_coin
    events = read_events(LOG_PATH)
    mode = "paper" if args.paper else "live"

    if args.cross:
        hl = _adapter(cfg, paper=args.paper)
        hedge = _hedge_adapter(cfg, paper=args.paper)
        perp_mid, hedge_mid = hl.mid(coin), hedge.mid(coin)
        legs = legs_cross(hl.perp_positions(), hedge.perp_positions(),
                          perp_mid, hedge_mid)
        funding_hl, funding_hedge = hl.funding(coin), hedge.funding(coin)
        realized = (None if args.paper else
                    realized_funding_usd(hl.funding_history(_since_24h_ms()), coin))
        venue_mode = "cross"
    else:
        a = _adapter(cfg, paper=args.paper)
        perp_mid = a.mid(coin)
        # Spot data keys on spot_coin (UETH/USDC for ETH); the display label
        # stays the perp `coin` (cosmetic) in legs_single.
        spot_mid = a.spot_mid(f"{cfg.spot_coin}/USDC")
        legs = legs_single(a.perp_positions(), a.spot_balance(cfg.spot_coin),
                           coin, perp_mid, spot_mid)
        funding_hl, funding_hedge = a.funding(coin), None
        realized = (None if args.paper else
                    realized_funding_usd(a.funding_history(_since_24h_ms()), coin))
        venue_mode = "single"

    summary = summarize(events, cfg.builder_fee_tenths_bp, cfg.size_usd,
                        realized_funding_usd=realized)
    return DashboardSnapshot(
        network=cfg.network, mode=mode, venue_mode=venue_mode, coin=coin,
        legs=legs, net_delta_usd=net_delta_usd(legs), funding_hl=funding_hl,
        funding_hedge=funding_hedge, summary=summary,
        recent=events[-RECENT_EVENTS:], generated_ts=time.time())


def _dashboard(cfg: Config, args) -> None:
    """Terminal-style local view: positions / delta / funding / fee-accrued.
    One render by default; `--watch` refreshes every poll interval."""
    try:
        if not args.watch:
            print(render_dashboard(_build_snapshot(cfg, args)))
            return
        while True:
            snap = _build_snapshot(cfg, args)
            print("\x1b[2J\x1b[H", end="")        # clear + home (terminal refresh)
            print(render_dashboard(snap))
            print(f"\n  refreshing every {cfg.poll_interval_secs:.0f}s "
                  f"- Ctrl-C to quit")
            time.sleep(cfg.poll_interval_secs)
    except BookUnavailable as e:
        # e.g. a SPOT_COIN fat-finger (ETH instead of UETH) means the spot pair
        # doesn't resolve. Print the reason, not a traceback. (Read-only path —
        # no position at risk; matches the run/flatten honesty guards.)
        print(f"CANNOT RENDER DASHBOARD — {e}. Check SPOT_COIN and that both "
              f"books are live ('status').")
    except KeyboardInterrupt:
        print("\ndashboard stopped.")


def main() -> None:
    # Windows consoles default to cp1252 and mojibake unicode (em-dashes etc.).
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # pragma: no cover - non-reconfigurable stream
        pass
    # Parse args BEFORE touching config so `--help` and usage errors work
    # without a fully-populated .env.
    p = argparse.ArgumentParser(prog="deltafarm")
    p.add_argument("cmd", choices=["approve-builder", "approve-agent", "run",
                                   "status", "flatten", "monitor", "pnl",
                                   "dashboard"])
    p.add_argument("--force", action="store_true",
                   help="run: bypass the funding-edge gate (rails proof only; "
                        "caps + leg unwind still apply)")
    p.add_argument("--paper", action="store_true",
                   help="dry-run: live data, simulated orders, places NOTHING")
    p.add_argument("--cross", action="store_true",
                   help="cross-venue: HL perp (builder) hedged on the hedge "
                        "venue. Requires HEDGE_VENUE configured.")
    p.add_argument("--iters", type=int, default=None,
                   help="monitor: stop after N polls (default: run forever)")
    p.add_argument("--watch", action="store_true",
                   help="dashboard: refresh in place every poll interval")
    args = p.parse_args()

    load_dotenv()
    cfg = Config.from_env(dict(os.environ))

    if args.cmd == "approve-builder":
        if not cfg.main_key:
            raise SystemExit("set HL_MAIN_KEY (main wallet) for approve-builder")
        main_wallet = eth_account.Account.from_key(cfg.main_key)
        exch = Exchange(main_wallet, _url(cfg.network))
        print(approve_builder(exch, cfg.builder_address,
                              cfg.builder_fee_tenths_bp))
        return

    if args.cmd == "approve-agent":
        if not cfg.main_key:
            raise SystemExit("set HL_MAIN_KEY (main wallet) for approve-agent")
        main_wallet = eth_account.Account.from_key(cfg.main_key)
        exch = Exchange(main_wallet, _url(cfg.network))  # no account_address: master signs for itself
        resp, agent_key = approve_agent(exch, name="deltafarm")
        print(resp)
        print("\nAGENT APPROVED. Replace HL_AGENT_KEY in .env with the line "
              "below, then UNSET HL_MAIN_KEY. Do not paste this key anywhere "
              "else; clear your terminal scrollback afterward:")
        print(f"HL_AGENT_KEY={agent_key}")
        return

    if args.cmd == "dashboard":
        _dashboard(cfg, args)
        return

    if args.cross:
        _run_cross(cfg, args)
        return

    a = _adapter(cfg, paper=args.paper)
    if args.cmd == "status":
        print("perp:", a.perp_positions())
        print("spot:", cfg.spot_coin, a.spot_balance(cfg.spot_coin))
    elif args.cmd == "flatten":
        try:
            results = flatten(a, spot_coin=cfg.spot_coin)
        except BookUnavailable as e:
            # e.g. closing a short needs to BUY but the book has no asks — we
            # cannot price the close. Say so honestly; do NOT pretend we're flat.
            append_event(LOG_PATH, {"kind": "flatten_error", "error": str(e)})
            print(f"CANNOT FLATTEN — {e}. STILL EXPOSED; retry when the book "
                  f"has both sides (check 'status').")
            return
        unfilled = [r for r in results if not r.filled]
        append_event(LOG_PATH, {"kind": "flatten", "coin": cfg.pair_coin,
                                "orders": len(results),
                                "unfilled": len(unfilled)})
        if not results:
            print("already flat — no positions to close")
        elif unfilled:
            print(f"WARNING: {len(unfilled)}/{len(results)} close order(s) did "
                  f"NOT fill — STILL EXPOSED. Re-run 'flatten' or check 'status'.")
        else:
            print(f"flattened — {len(results)} close order(s) filled")
    elif args.cmd == "run":
        s = _strategy(a, cfg)
        try:
            s.enter(force=args.force)
        except (EdgeTooThin, SpreadTooWide, BookUnavailable, LegFailure) as e:
            # The risk core refused (thin edge / wide or one-sided book) or a
            # leg failed and unwound. Report the reason; nothing naked was left
            # open (LegFailure already unwinds or warns STILL EXPOSED).
            append_event(LOG_PATH, {"kind": "enter_refused", "coin": cfg.pair_coin,
                                    "paper": args.paper, "reason": str(e)})
            print(("[paper] " if args.paper else "")
                  + f"entry refused: {type(e).__name__}: {e}")
            return
        append_event(LOG_PATH, {"kind": "enter", "coin": cfg.pair_coin,
                                "size_usd": cfg.size_usd,
                                "paper": args.paper, "forced": args.force,
                                "funding": a.funding(cfg.pair_coin)})
        print(("[paper] " if args.paper else "") + "entered basis pair"
              + (" (forced)" if args.force else ""))
        _verify_perp_leverage(a, cfg, args.paper)
    elif args.cmd == "monitor":
        s = _strategy(a, cfg)
        delta_tol = 0.02 * cfg.size_usd   # 2% of notional

        def _on_monitor_event(e):
            append_event(LOG_PATH, e)
            # Surface exposure/errors to stdout — a daemon operator must SEE
            # "still exposed", not have it buried in the log.
            if e.get("kind") in ("exit_warn", "exit_error"):
                print(f"WARNING [{e['kind']}]: {e.get('msg') or e.get('error')}")

        action = run_monitor(
            s, a, coin=cfg.pair_coin, delta_tolerance_usd=delta_tol,
            poll_interval_secs=cfg.poll_interval_secs,
            on_event=_on_monitor_event,
            sleep=time.sleep, max_iters=args.iters,
            spot_coin=cfg.spot_coin)
        print(f"monitor stopped: {action.value}")
    elif args.cmd == "pnl":
        # NOTE: rough estimate. Funding is the realized last-24h figure; the fee
        # lines assume a full enter+exit round trip (sides=2) and apply the PERP
        # taker rate to both legs (conservative — HL spot fees often differ).
        start_ms = int((time.time() - 24 * 3600) * 1000)
        funding = realized_funding_usd(a.funding_history(start_ms), cfg.pair_coin)
        bfee = builder_fee_usd(cfg.size_usd, cfg.builder_fee_tenths_bp, sides=2)
        taker = cfg.size_usd * (cfg.taker_fee_bps / 1e4) * 2 * 2  # 2 legs x 2 sides
        p = compute_pnl(funding, taker, bfee)
        print(f"funding_24h={p.funding_usd:.4f}  fees={p.fees_usd:.4f}  "
              f"builder_fee_routed={p.builder_fee_usd:.4f}  net={p.net_usd:.4f}")


if __name__ == "__main__":
    main()
