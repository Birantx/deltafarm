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


import argparse
import os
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
from .core.execution.marketable import SpreadTooWide
from .core.risk.killswitch import flatten
from .strategies.basis import BasisStrategy, EdgeTooThin, LegFailure
from .strategies.monitor import run_monitor
from .accounting.log import append_event
from .accounting.funding import realized_funding_usd
from .accounting.pnl import compute_pnl, builder_fee_usd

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
                         cfg.max_spread_bps)


def main() -> None:
    # Windows consoles default to cp1252 and mojibake unicode (em-dashes etc.).
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # pragma: no cover - non-reconfigurable stream
        pass
    # Parse args BEFORE touching config so `--help` and usage errors work
    # without a fully-populated .env.
    p = argparse.ArgumentParser(prog="deltafarm")
    p.add_argument("cmd", choices=["approve-builder", "run", "status",
                                   "flatten", "monitor", "pnl"])
    p.add_argument("--force", action="store_true",
                   help="run: bypass the funding-edge gate (rails proof only; "
                        "caps + leg unwind still apply)")
    p.add_argument("--paper", action="store_true",
                   help="dry-run: live data, simulated orders, places NOTHING")
    p.add_argument("--iters", type=int, default=None,
                   help="monitor: stop after N polls (default: run forever)")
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

    a = _adapter(cfg, paper=args.paper)
    if args.cmd == "status":
        print("perp:", a.perp_positions())
        print("spot:", cfg.pair_coin, a.spot_balance(cfg.pair_coin))
    elif args.cmd == "flatten":
        try:
            results = flatten(a, spot_coin=cfg.pair_coin)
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
            sleep=time.sleep, max_iters=args.iters)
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
