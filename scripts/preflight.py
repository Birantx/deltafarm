"""Read-only preflight: verify .env + account state before any live run.

Places NOTHING. Loads config, connects to the configured network, and reports
the facts that decide whether `deltafarm run` will work:
  - perp account value vs the >=100 USDC builder threshold
  - spot USDC available for the long leg
  - HYPE mid + funding, and whether the (non-forced) edge gate would pass

Run: .venv\\Scripts\\python scripts\\preflight.py
"""
from __future__ import annotations

import os

from dotenv import load_dotenv
from hyperliquid.info import Info
from hyperliquid.utils import constants

from deltafarm.config import Config
from deltafarm.strategies.economics import (
    funding_edge_ok,
    round_trip_cost_usd,
    expected_funding_usd,
)

BUILDER_THRESHOLD_USD = 100.0


def _url(network: str) -> str:
    return (constants.MAINNET_API_URL if network == "mainnet"
            else constants.TESTNET_API_URL)


def _spot_usdc(info: Info, addr: str) -> float:
    state = info.spot_user_state(addr)
    for b in state.get("balances", []):
        if b["coin"] == "USDC":
            return float(b.get("total", 0.0))
    return 0.0


def main() -> None:
    load_dotenv()
    cfg = Config.from_env(dict(os.environ))
    info = Info(_url(cfg.network), skip_ws=True)

    print(f"network            : {cfg.network}")
    print(f"account            : {cfg.account_address}")
    print(f"builder            : {cfg.builder_address}  f={cfg.builder_fee_tenths_bp} (tenths-bp)")
    print(f"pair / size        : {cfg.pair_coin}  ${cfg.size_usd:.2f}  hold={cfg.expected_hold_hours}h")
    print("-" * 56)

    state = info.user_state(cfg.account_address)
    acct_value = float(state.get("marginSummary", {}).get("accountValue", 0.0))
    spot_usdc = _spot_usdc(info, cfg.account_address)
    print(f"perp account value : ${acct_value:.2f}")
    print(f"spot USDC          : ${spot_usdc:.2f}")

    ok_builder = acct_value >= BUILDER_THRESHOLD_USD
    print(f"builder threshold  : {'OK' if ok_builder else 'TOO LOW'} "
          f"(need >= ${BUILDER_THRESHOLD_USD:.0f} perp account value)")

    mid = float(info.all_mids().get(cfg.pair_coin, 0.0))
    meta, ctxs = info.meta_and_asset_ctxs()
    funding = next((float(c["funding"]) for a, c in zip(meta["universe"], ctxs)
                    if a["name"] == cfg.pair_coin), 0.0)
    print("-" * 56)
    print(f"{cfg.pair_coin} perp mid       : {mid}")
    print(f"{cfg.pair_coin} funding/hr     : {funding:.8f}  ({funding*24*365*100:.1f}% APR)")

    cost = round_trip_cost_usd(cfg.size_usd, cfg.taker_fee_bps,
                               cfg.builder_fee_tenths_bp)
    rev = expected_funding_usd(funding, cfg.expected_hold_hours, cfg.size_usd)
    gate = funding_edge_ok(funding, cfg.expected_hold_hours, cfg.size_usd,
                           cfg.taker_fee_bps, cfg.builder_fee_tenths_bp)
    print(f"round-trip cost    : ${cost:.4f}")
    print(f"expected funding   : ${rev:.4f} over {cfg.expected_hold_hours}h")
    print(f"edge gate          : {'PASS' if gate else 'FAIL -> use `run --force` for a rails proof'}")
    if funding > 0 and not gate:
        breakeven = cost / (funding * cfg.size_usd) if funding > 0 else float("inf")
        print(f"  (break-even hold : ~{breakeven:.0f}h at current funding)")
    print("-" * 56)
    print("preflight only — no orders placed.")


if __name__ == "__main__":
    main()
