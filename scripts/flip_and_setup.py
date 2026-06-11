"""Fund the dedicated builder wallet via a temporary trader mode-flip, then
configure the builder into Standard mode with >=100 USDC perp value.

Steps (all TESTNET, verified at each stage):
  A. trader unifiedAccount -> disabled (Standard)         [so it can send USDC]
  B. trader spot_transfer 150 USDC -> builder
  C. trader disabled -> unifiedAccount  + ASSERT unified  [hard stop if not]
  D. builder -> Standard (disabled) mode
  E. builder spot -> perp 120 USDC  (clears >=100 builder threshold)

Never prints private keys.
Run: .venv\\Scripts\\python scripts\\flip_and_setup.py
"""
from __future__ import annotations

import os
import sys
import eth_account
from dotenv import load_dotenv
from hyperliquid.exchange import Exchange
from hyperliquid.info import Info
from hyperliquid.utils import constants

FUND_USDC = 150.0
PERP_USDC = 120.0


def main() -> None:
    load_dotenv()
    url = constants.TESTNET_API_URL
    info = Info(url, skip_ws=True)

    trader = eth_account.Account.from_key(os.environ["HL_AGENT_KEY"])
    taddr = os.environ["HL_ACCOUNT_ADDRESS"]
    builder = eth_account.Account.from_key(os.environ["BUILDER_KEY"])
    baddr = builder.address

    ex_t = Exchange(trader, url, account_address=taddr)
    ex_b = Exchange(builder, url)

    def mode(addr: str) -> str:
        return info.post("/info", {"type": "userAbstraction", "user": addr})

    def spot_usdc(addr: str) -> float:
        st = info.spot_user_state(addr)
        return next((float(b["total"]) for b in st.get("balances", [])
                     if b["coin"] == "USDC"), 0.0)

    def perp_value(addr: str) -> float:
        return float(info.user_state(addr).get("marginSummary", {})
                     .get("accountValue", 0.0))

    print(f"trader  {taddr}  mode={mode(taddr)}  spot=${spot_usdc(taddr):.2f}")
    print(f"builder {baddr}  mode={mode(baddr)}  spot=${spot_usdc(baddr):.2f}")
    print("-" * 56)

    builder_funded = spot_usdc(baddr) + perp_value(baddr)
    if builder_funded < 100.0:
        # A. flip trader -> standard
        if mode(taddr) != "disabled":
            r = ex_t.user_set_abstraction(taddr.lower(), "disabled")
            print(f"A. trader -> standard: {r}  (now mode={mode(taddr)})")
        # B. fund builder
        r = ex_t.spot_transfer(FUND_USDC, baddr, "USDC")
        print(f"B. spot_transfer {FUND_USDC} -> builder: {r}")
        print(f"   builder spot now ${spot_usdc(baddr):.2f}")
    else:
        print(f"A/B skip — builder already funded (${builder_funded:.2f})")

    # C. flip trader back -> unified + ASSERT
    if mode(taddr) != "unifiedAccount":
        r = ex_t.user_set_abstraction(taddr.lower(), "unifiedAccount")
        print(f"C. trader -> unifiedAccount: {r}")
    tmode = mode(taddr)
    print(f"C. trader mode after flip-back = {tmode}")
    if tmode != "unifiedAccount":
        sys.exit(f"ABORT: trader mode is '{tmode}', expected unifiedAccount. "
                 f"Fix before approve-builder.")
    print("   [ok] trader confirmed unifiedAccount")

    # D. builder -> standard
    if mode(baddr) != "disabled":
        r = ex_b.user_set_abstraction(baddr.lower(), "disabled")
        print(f"D. builder -> standard: {r}  (now mode={mode(baddr)})")
    else:
        print("D. builder already standard")

    # E. builder spot -> perp
    if perp_value(baddr) < 100.0:
        r = ex_b.usd_class_transfer(PERP_USDC, True)
        print(f"E. builder spot->perp {PERP_USDC}: {r}")
    else:
        print(f"E. skip — builder perp already ${perp_value(baddr):.2f}")

    print("-" * 56)
    print(f"FINAL trader : mode={mode(taddr)}  spot=${spot_usdc(taddr):.2f}")
    print(f"FINAL builder: mode={mode(baddr)}  "
          f"spot=${spot_usdc(baddr):.2f}  perp=${perp_value(baddr):.2f}")
    ready = mode(taddr) == "unifiedAccount" and mode(baddr) == "disabled" \
        and perp_value(baddr) >= 100.0
    print(f"READY for approve-builder: {ready}")


if __name__ == "__main__":
    main()
