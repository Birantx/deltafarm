from __future__ import annotations
from dataclasses import dataclass

BUILDER_FEE_CAP_TENTHS_BP = 100  # 0.10% perp cap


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
    size_usd: float
    expected_hold_hours: float
    taker_fee_bps: float
    network: str
    main_key: str | None = None
    max_spread_bps: float = 50.0      # refuse entry if book spread wider (bad-fill guard)
    slippage_bps: float = 5.0         # marketable buffer BEYOND the far touch
    poll_interval_secs: float = 60.0  # monitor loop cadence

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

        return Config(
            agent_key=req("HL_AGENT_KEY"),
            account_address=req("HL_ACCOUNT_ADDRESS").lower(),
            builder_address=req("BUILDER_ADDRESS").lower(),
            builder_fee_tenths_bp=fee,
            max_notional_usd=float(req("MAX_NOTIONAL_USD")),
            max_order_usd=float(req("MAX_ORDER_USD")),
            pair_coin=req("PAIR_COIN"),
            size_usd=float(req("SIZE_USD")),
            expected_hold_hours=float(req("EXPECTED_HOLD_HOURS")),
            taker_fee_bps=float(req("TAKER_FEE_BPS")),
            network=network,
            main_key=env.get("HL_MAIN_KEY") or None,
            max_spread_bps=float(env.get("MAX_SPREAD_BPS", "50")),
            slippage_bps=float(env.get("SLIPPAGE_BPS", "5")),
            poll_interval_secs=float(env.get("POLL_INTERVAL_SECS", "60")),
        )
