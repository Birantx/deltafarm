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

    # --- Trader account: margins the pair. Spot and perp are SEPARATE wallets
    # (HL spot does NOT collateralize the perp), so each leg needs its own funds:
    # the long leg buys from spot USDC, the short leg posts perp margin. ---
    t_state = info.user_state(cfg.account_address)
    t_perp = float(t_state.get("marginSummary", {}).get("accountValue", 0.0))
    t_spot = _spot_usdc(info, cfg.account_address)
    need_perp = cfg.size_usd / max(cfg.hl_perp_leverage, 1)
    print(f"TRADER  {cfg.account_address}")
    print(f"  spot USDC (long)   : ${t_spot:.2f}   "
          f"{'OK' if t_spot >= cfg.size_usd else 'TOO LOW'} (need >= ${cfg.size_usd:.0f})")
    print(f"  perp value (short) : ${t_perp:.2f}   "
          f"{'OK' if t_perp >= need_perp else 'TOO LOW'} "
          f"(need >= ${need_perp:.0f} margin at {cfg.hl_perp_leverage}x)")

    # --- Builder account: HL requires the FEE RECEIVER (not the trader) to hold
    # >= 100 USDC perps account value AND be in Standard ("disabled") mode for
    # fees to accrue. Docs: hyperliquid.gitbook.io/.../trading/builder-codes ---
    b_state = info.user_state(cfg.builder_address)
    b_perp = float(b_state.get("marginSummary", {}).get("accountValue", 0.0))
    try:
        b_mode = info.post("/info", {"type": "userAbstraction",
                                     "user": cfg.builder_address})
    except Exception as e:  # a read-only preflight must never crash on a read
        b_mode = f"<unreadable: {e}>"
    ok_builder = b_perp >= BUILDER_THRESHOLD_USD
    mode_ok = b_mode == "disabled"   # "disabled" == Standard abstraction mode
    print(f"BUILDER {cfg.builder_address}")
    print(f"  perp account value : ${b_perp:.2f}   "
          f"{'OK' if ok_builder else 'TOO LOW'} (need >= ${BUILDER_THRESHOLD_USD:.0f})")
    print(f"  abstraction mode   : {b_mode}   {'OK' if mode_ok else 'NEED Standard'}")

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
