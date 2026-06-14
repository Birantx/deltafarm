from __future__ import annotations
from dataclasses import dataclass

BUILDER_FEE_CAP_TENTHS_BP = 100  # 0.10% perp cap
# A delta-neutral basis book wants LOW leverage (1-2x): the spot leg is fully
# funded and the short perp's only job is to neutralize delta, not to lever up.
# This cap blocks the two footguns — inheriting a high cross default, and a
# fat-fingered HL_PERP_LEVERAGE — that can liquidate the short on a pump even
# while net delta is flat (HL spot does NOT collateralize the perp).
MAX_PERP_LEVERAGE = 10


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    agent_key: str
    account_address: str
    builder_address: str
    builder_fee_tenths_bp: int
    max_notional_usd: float
    max_order_usd: float
    pair_coin: str
    # Spot token for the long leg. Defaults to pair_coin (perp name == spot name,
    # the HYPE case). HL lists BTC/ETH spot as the Unit-bridged UETH/UBTC, so the
    # perp and spot names DIFFER there — set SPOT_COIN to bridge the gap.
    spot_coin: str
    size_usd: float
    expected_hold_hours: float
    taker_fee_bps: float
    network: str
    main_key: str | None = None
    # Perp leverage for the short leg, applied as ISOLATED margin in the enter
    # path. Default 1x = safest (widest liquidation distance for a given margin).
    hl_perp_leverage: int = 1
    max_spread_bps: float = 50.0      # refuse entry if book spread wider (bad-fill guard)
    slippage_bps: float = 5.0         # marketable buffer BEYOND the far touch
    poll_interval_secs: float = 60.0  # monitor loop cadence
    # --- Cross-venue — all optional; absent ⇒ single-venue unchanged. ---
    hedge_venue: str | None = None       # e.g. "lighter"
    hedge_taker_bps: float = 2.0         # hedge-venue taker fee per side (no builder)
    size_jitter_frac: float = 0.0        # ± fraction for points-safety size jitter
    lighter_url: str | None = None
    lighter_account_index: int | None = None
    lighter_api_key: str | None = None   # hedge signing key — gitignored, never logged
    lighter_market_index: int | None = None
    lighter_size_decimals: int = 6
    lighter_price_decimals: int = 6
    lighter_api_key_index: int = 0       # which registered L2 api-key slot the signing key occupies

    @staticmethod
    def from_env(env: dict[str, str]) -> "Config":
        def req(key: str) -> str:
            val = env.get(key)
            if not val:
                raise ConfigError(f"missing required env: {key}")
            return val

        fee = int(req("BUILDER_FEE_TENTHS_BP"))
        if not 1 <= fee <= BUILDER_FEE_CAP_TENTHS_BP:
            raise ConfigError(
                f"builder fee {fee} out of range 1..{BUILDER_FEE_CAP_TENTHS_BP}"
            )
        network = req("NETWORK")
        if network not in ("testnet", "mainnet"):
            raise ConfigError(f"NETWORK must be testnet|mainnet, got {network}")

        size_jitter_frac = float(env.get("SIZE_JITTER_FRAC", "0"))
        if not 0.0 <= size_jitter_frac < 1.0:
            raise ConfigError(
                f"SIZE_JITTER_FRAC must be in [0, 1), got {size_jitter_frac}")

        hl_perp_leverage = int(env.get("HL_PERP_LEVERAGE", "1"))
        if not 1 <= hl_perp_leverage <= MAX_PERP_LEVERAGE:
            raise ConfigError(
                f"HL_PERP_LEVERAGE must be in 1..{MAX_PERP_LEVERAGE} "
                f"(delta-neutral wants 1-2x), got {hl_perp_leverage}")

        return Config(
            agent_key=req("HL_AGENT_KEY"),
            account_address=req("HL_ACCOUNT_ADDRESS").lower(),
            builder_address=req("BUILDER_ADDRESS").lower(),
            builder_fee_tenths_bp=fee,
            max_notional_usd=float(req("MAX_NOTIONAL_USD")),
            max_order_usd=float(req("MAX_ORDER_USD")),
            pair_coin=req("PAIR_COIN"),
            # Verbatim (NOT lowercased): the token name is case-sensitive on HL.
            spot_coin=(env.get("SPOT_COIN") or req("PAIR_COIN")),
            size_usd=float(req("SIZE_USD")),
            expected_hold_hours=float(req("EXPECTED_HOLD_HOURS")),
            taker_fee_bps=float(req("TAKER_FEE_BPS")),
            network=network,
            main_key=env.get("HL_MAIN_KEY") or None,
            hl_perp_leverage=hl_perp_leverage,
            max_spread_bps=float(env.get("MAX_SPREAD_BPS", "50")),
            slippage_bps=float(env.get("SLIPPAGE_BPS", "5")),
            poll_interval_secs=float(env.get("POLL_INTERVAL_SECS", "60")),
            hedge_venue=(env.get("HEDGE_VENUE") or None),
            hedge_taker_bps=float(env.get("HEDGE_TAKER_BPS", "2.0")),
            size_jitter_frac=size_jitter_frac,
            lighter_url=(env.get("LIGHTER_URL") or None),
            lighter_account_index=(
                int(env["LIGHTER_ACCOUNT_INDEX"])
                if env.get("LIGHTER_ACCOUNT_INDEX") else None),
            lighter_api_key=(env.get("LIGHTER_API_KEY") or None),
            lighter_market_index=(
                int(env["LIGHTER_MARKET_INDEX"])
                if env.get("LIGHTER_MARKET_INDEX") else None),
            lighter_size_decimals=int(env.get("LIGHTER_SIZE_DECIMALS", "6")),
            lighter_price_decimals=int(env.get("LIGHTER_PRICE_DECIMALS", "6")),
            lighter_api_key_index=int(env.get("LIGHTER_API_KEY_INDEX", "0")),
        )
