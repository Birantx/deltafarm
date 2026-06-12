"""One-time TESTNET setup for the dedicated Standard-mode builder wallet.

Topology (production-shaped):
  - TRADER  = HL_ACCOUNT_ADDRESS (your trading account, unifiedAccount) — places orders.
  - BUILDER = a fresh, dedicated wallet in STANDARD mode holding >=100 USDC perp
              account value — receives builder fees. (HL requires builder addresses
              to be in standard mode.)

Idempotent: generates the builder once (persisted to .env as BUILDER_KEY /
BUILDER_ADDRESS), and skips any step already satisfied. Prints addresses + the
on-chain result of each action. Never prints private keys.

Run: .venv\\Scripts\\python scripts\\setup_builder_testnet.py
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import eth_account
from dotenv import load_dotenv
from hyperliquid.exchange import Exchange
from hyperliquid.info import Info
from hyperliquid.utils import constants

FUND_USDC = 150.0          # sent trader -> builder (spot)
PERP_USDC = 120.0          # builder spot -> perp (clears >=100 threshold + buffer)
ENV = Path(".env")


def _upsert_env(key: str, value: str) -> None:
    text = ENV.read_text(encoding="utf-8")
    line = f"{key}={value}"
    if re.search(rf"(?m)^{re.escape(key)}=.*$", text):
        text = re.sub(rf"(?m)^{re.escape(key)}=.*$", line, text)
    else:
        text = text.rstrip("\n") + "\n" + line + "\n"
    ENV.write_text(text, encoding="utf-8")


def main() -> None:
    load_dotenv()
    url = constants.TESTNET_API_URL
    info = Info(url, skip_ws=True)

    trader_key = os.environ["HL_AGENT_KEY"]
    trader_addr = os.environ["HL_ACCOUNT_ADDRESS"]

    # 1) Builder wallet (generate once, persist to .env)
    builder_key = os.environ.get("BUILDER_KEY")
    if not builder_key:
        acct = eth_account.Account.create()
        builder_key = acct.key.hex()
        if not builder_key.startswith("0x"):
            builder_key = "0x" + builder_key
        _upsert_env("BUILDER_KEY", builder_key)
        _upsert_env("BUILDER_ADDRESS", acct.address)
        print(f"[gen] new builder wallet: {acct.address}")
    builder = eth_account.Account.from_key(builder_key)
    baddr = builder.address
    print(f"trader : {trader_addr}")
    print(f"builder: {baddr}")

    def builder_spot_usdc() -> float:
        st = info.spot_user_state(baddr)
        return next((float(b["total"]) for b in st.get("balances", [])
                     if b["coin"] == "USDC"), 0.0)

    def builder_perp_value() -> float:
        return float(info.user_state(baddr).get("marginSummary", {})
                     .get("accountValue", 0.0))

    # 2) Fund builder from trader (spot USDC) — skip if already has funds
    if builder_spot_usdc() + builder_perp_value() < 100.0:
        trader = eth_account.Account.from_key(trader_key)
        ex_t = Exchange(trader, url, account_address=trader_addr)
        r = ex_t.spot_transfer(FUND_USDC, baddr, "USDC")
        print(f"[fund] spot_transfer {FUND_USDC} USDC -> {r}")
    else:
        print(f"[fund] skip — builder already holds "
              f"${builder_spot_usdc():.2f} spot / ${builder_perp_value():.2f} perp")

    # 3) Builder -> Standard mode (disabled abstraction), if not already
    ex_b = Exchange(builder, url)
    mode = info.post("/info", {"type": "userAbstraction", "user": baddr})
    print(f"[mode] builder abstraction = {mode}")
    if mode != "disabled":
        r = ex_b.user_set_abstraction(baddr.lower(), "disabled")
        print(f"[mode] set standard (disabled) -> {r}")

    # 4) Builder spot -> perp so perp account value >= 100
    if builder_perp_value() < 100.0:
        r = ex_b.usd_class_transfer(PERP_USDC, True)
        print(f"[perp] usd_class_transfer {PERP_USDC} to perp -> {r}")
    else:
        print(f"[perp] skip — builder perp value already ${builder_perp_value():.2f}")

    print("-" * 56)
    print(f"FINAL builder spot USDC : ${builder_spot_usdc():.2f}")
    print(f"FINAL builder perp value: ${builder_perp_value():.2f}")
    print(f"FINAL builder mode      : "
          f"{info.post('/info', {'type':'userAbstraction','user':baddr})}")
    print("Set .env BUILDER_ADDRESS =", baddr, "(done). Trader can now approve-builder.")


if __name__ == "__main__":
    main()
