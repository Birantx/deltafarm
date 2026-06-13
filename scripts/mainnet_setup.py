"""Mainnet account setup before the rails-proof run. Idempotent + read-mostly.

Run this AFTER depositing USDC to both mainnet accounts (builder >= ~$105 so it
clears the >=100 perps threshold; trader >= ~$120 for the $60 pair). It then:

  1. BUILDER -> Standard ("disabled") abstraction mode  [HL requires this for
     builder fees to accrue; a fresh account is in "default" mode].
  2. TRADER perp -> spot transfer so the LONG leg is funded. The Arbitrum bridge
     credits the PERPS wallet, but the long spot buy spends SPOT USDC, and HL
     spot does NOT collateralize the perp, so each leg needs its own balance.

Safe to run before funding: every action is GUARDED on the account being funded,
so an unfunded run just reports state and does nothing (HL rejects actions from
unfunded addresses anyway). Never prints private keys.

Run:  .venv\\Scripts\\python scripts\\mainnet_setup.py
"""
from __future__ import annotations

import os

import eth_account
from dotenv import load_dotenv
from hyperliquid.exchange import Exchange
from hyperliquid.info import Info
from hyperliquid.utils import constants

from deltafarm.config import Config

BUILDER_THRESHOLD_USD = 100.0
LONG_LEG_BUFFER = 1.05   # fund spot a hair above size_usd (the buy crosses the ask)


def _spot_usdc(info: Info, addr: str) -> float:
    state = info.spot_user_state(addr)
    for b in state.get("balances", []):
        if b["coin"] == "USDC":
            return float(b.get("total", 0.0))
    return 0.0


def _perp_value(info: Info, addr: str) -> float:
    return float(info.user_state(addr).get("marginSummary", {})
                 .get("accountValue", 0.0))


def _mode(info: Info, addr: str) -> str:
    try:
        return info.post("/info", {"type": "userAbstraction", "user": addr})
    except Exception as e:  # never crash a setup/inspection run on a read
        return f"<unreadable: {e}>"


def main() -> None:
    load_dotenv()
    cfg = Config.from_env(dict(os.environ))
    if cfg.network != "mainnet":
        raise SystemExit(f"refusing to run: NETWORK={cfg.network} (set mainnet)")

    url = constants.MAINNET_API_URL
    info = Info(url, skip_ws=True)

    taddr = cfg.account_address
    baddr = cfg.builder_address
    trader = eth_account.Account.from_key(cfg.agent_key)   # == main key here
    builder = eth_account.Account.from_key(os.environ["BUILDER_KEY"])
    ex_t = Exchange(trader, url, account_address=taddr)
    ex_b = Exchange(builder, url)

    print(f"network : mainnet   size_usd ${cfg.size_usd:.0f}   "
          f"leverage {cfg.hl_perp_leverage}x")
    print(f"trader  {taddr}  mode={_mode(info, taddr)}  "
          f"spot=${_spot_usdc(info, taddr):.2f}  perp=${_perp_value(info, taddr):.2f}")
    print(f"builder {baddr}  mode={_mode(info, baddr)}  "
          f"spot=${_spot_usdc(info, baddr):.2f}  perp=${_perp_value(info, baddr):.2f}")
    print("-" * 60)

    # --- 1. builder -> Standard mode (guarded on funding) ---
    b_perp = _perp_value(info, baddr)
    if b_perp < BUILDER_THRESHOLD_USD:
        print(f"1. builder SKIP — perp value ${b_perp:.2f} < ${BUILDER_THRESHOLD_USD:.0f}. "
              f"Deposit to the builder first, then re-run.")
    elif _mode(info, baddr) == "disabled":
        print("1. builder already Standard (disabled) — nothing to do.")
    else:
        r = ex_b.user_set_abstraction(baddr.lower(), "disabled")
        print(f"1. builder -> Standard: {r}  (now mode={_mode(info, baddr)})")

    # --- 2. trader perp -> spot so the long leg is funded (guarded on funding) ---
    t_perp = _perp_value(info, taddr)
    t_spot = _spot_usdc(info, taddr)
    target_spot = cfg.size_usd * LONG_LEG_BUFFER
    if t_perp < cfg.size_usd and t_spot < target_spot:
        print(f"2. trader SKIP — not funded (perp ${t_perp:.2f}, spot ${t_spot:.2f}). "
              f"Deposit to the trader first, then re-run.")
    elif t_spot >= target_spot:
        print(f"2. trader spot ${t_spot:.2f} already >= ${target_spot:.2f} — "
              f"long leg funded, no transfer.")
    else:
        move = round(target_spot - t_spot, 2)
        if move > t_perp:
            print(f"2. trader SKIP — need ${move:.2f} to spot but perp only "
                  f"${t_perp:.2f}. Deposit more to the trader.")
        else:
            r = ex_t.usd_class_transfer(move, False)   # False = perp -> spot
            print(f"2. trader perp->spot ${move:.2f}: {r}  "
                  f"(spot now ${_spot_usdc(info, taddr):.2f}, "
                  f"perp now ${_perp_value(info, taddr):.2f})")

    print("-" * 60)
    # --- readiness summary (mirrors preflight) ---
    b_ok = _perp_value(info, baddr) >= BUILDER_THRESHOLD_USD and _mode(info, baddr) == "disabled"
    t_long_ok = _spot_usdc(info, taddr) >= cfg.size_usd
    t_short_ok = _perp_value(info, taddr) >= cfg.size_usd / max(cfg.hl_perp_leverage, 1)
    print(f"builder ready (>=${BUILDER_THRESHOLD_USD:.0f} + Standard) : {b_ok}")
    print(f"trader long leg funded  (spot >= ${cfg.size_usd:.0f})      : {t_long_ok}")
    print(f"trader short leg funded (perp >= margin)         : {t_short_ok}")
    print(f"READY for approve-builder + run : {b_ok and t_long_ok and t_short_ok}")


if __name__ == "__main__":
    main()
