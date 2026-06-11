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
import eth_account
from dotenv import load_dotenv
from hyperliquid.exchange import Exchange
from hyperliquid.info import Info
from hyperliquid.utils import constants

from .config import Config
from .core.exchanges.hyperliquid import HyperliquidAdapter
from .core.risk.killswitch import flatten
from .strategies.basis import BasisStrategy
from .accounting.log import append_event

LOG_PATH = "events.jsonl"


def _url(network: str) -> str:
    return constants.MAINNET_API_URL if network == "mainnet" \
        else constants.TESTNET_API_URL


def _adapter(cfg: Config) -> HyperliquidAdapter:
    url = _url(cfg.network)
    agent = eth_account.Account.from_key(cfg.agent_key)
    exch = Exchange(agent, url, account_address=cfg.account_address)
    info = Info(url, skip_ws=True)
    return HyperliquidAdapter(info, exch, cfg.account_address,
                              cfg.builder_address, cfg.builder_fee_tenths_bp)


def main() -> None:
    # Parse args BEFORE touching config so `--help` and usage errors work
    # without a fully-populated .env.
    p = argparse.ArgumentParser(prog="deltafarm")
    p.add_argument("cmd", choices=["approve-builder", "run", "status", "flatten"])
    p.add_argument("--force", action="store_true",
                   help="run: bypass the funding-edge gate (rails proof only; "
                        "caps + leg unwind still apply)")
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

    a = _adapter(cfg)
    if args.cmd == "status":
        print("perp:", a.perp_positions())
        print("spot:", cfg.pair_coin, a.spot_balance(cfg.pair_coin))
    elif args.cmd == "flatten":
        results = flatten(a, spot_coin=cfg.pair_coin)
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
        s = BasisStrategy(a, cfg.pair_coin, cfg.size_usd,
                          cfg.expected_hold_hours, cfg.taker_fee_bps,
                          cfg.builder_fee_tenths_bp, cfg.max_order_usd,
                          cfg.max_notional_usd)
        s.enter(force=args.force)
        append_event(LOG_PATH, {"kind": "enter", "coin": cfg.pair_coin,
                                "size_usd": cfg.size_usd,
                                "forced": args.force,
                                "funding": a.funding(cfg.pair_coin)})
        print("entered basis pair" + (" (forced)" if args.force else ""))


if __name__ == "__main__":
    main()
