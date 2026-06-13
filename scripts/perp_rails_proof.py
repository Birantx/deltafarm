"""RAILS PROOF (testnet): place ONE real HYPE perp short with the builder code
attached (adapter invariant), confirm the fill, and confirm the builder fee
accrues on-chain to the dedicated builder wallet.

The spot hedge leg is skipped here because the TESTNET HYPE/USDC book has an ~8%
spread (no liquidity to cross with a sane marketable price) — a testnet artifact.
The success criterion is the on-chain builder fee on the perp fill, which this
proves end-to-end through deltafarm's real adapter code.

Run: .venv\\Scripts\\python scripts\\perp_rails_proof.py
"""
from __future__ import annotations

import json
import os

import eth_account
from dotenv import load_dotenv
from hyperliquid.exchange import Exchange
from hyperliquid.info import Info
from hyperliquid.utils import constants

from deltafarm.config import Config
from deltafarm.core.exchanges.hyperliquid import HyperliquidAdapter

NOTIONAL_USD = 15.0   # tiny, > HL $10 min


def main() -> None:
    load_dotenv()
    cfg = Config.from_env(dict(os.environ))
    url = constants.TESTNET_API_URL
    agent = eth_account.Account.from_key(cfg.agent_key)
    exch = Exchange(agent, url, account_address=cfg.account_address)
    info = Info(url, skip_ws=True)
    a = HyperliquidAdapter(info, exch, cfg.account_address,
                           cfg.builder_address, cfg.builder_fee_tenths_bp)

    coin = cfg.pair_coin
    mid = a.mid(coin)
    sz = NOTIONAL_USD / mid
    print(f"trader  : {cfg.account_address}")
    print(f"builder : {cfg.builder_address}  fee={cfg.builder_fee_tenths_bp} tenths-bp")
    print(f"{coin} perp mid={mid}  short sz~{sz:.3f}  (~${NOTIONAL_USD})")
    print("-" * 56)

    # builder reward BEFORE
    ref_before = info.post("/info", {"type": "referral", "user": cfg.builder_address})
    rewards_before = ref_before.get("builderRewards") or ref_before.get("rewards") \
        if isinstance(ref_before, dict) else None
    print(f"builder rewards BEFORE: {rewards_before}")

    # place the short perp — builder code attached by the adapter invariant
    r = a.place_perp_order(coin, is_buy=False, sz=sz, limit_px=mid * 0.99)
    print(f"perp short -> ok={r.ok} filled={r.filled} avg_px={r.avg_px} sz={r.sz}")
    if not r.filled:
        print("RAW:", json.dumps(r.raw)[:300])
        print("NOT FILLED — stopping.")
        return

    # inspect the fill for a builderFee field
    fills = info.user_fills(cfg.account_address)
    print("-" * 56)
    print("recent fills (newest first):")
    for f in fills[:3]:
        print(f"  {f.get('coin')} dir={f.get('dir')} px={f.get('px')} "
              f"sz={f.get('sz')} fee={f.get('fee')} "
              f"builderFee={f.get('builderFee')} oid={f.get('oid')}")

    # builder reward AFTER
    ref_after = info.post("/info", {"type": "referral", "user": cfg.builder_address})
    print("-" * 56)
    print("builder referral/reward state AFTER:")
    print(json.dumps(ref_after, indent=1)[:1200])


if __name__ == "__main__":
    main()
