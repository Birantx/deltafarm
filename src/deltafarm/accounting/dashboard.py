from __future__ import annotations

import time
from dataclasses import dataclass

from .summary import AccountingSummary

# Terminal-style, no framework (spec review note #7: one local page, ASCII box,
# positions / delta / funding / fee-accrued). Stdlib only.
_W = 61                       # inner content width
_FLAT_TOL_FRAC = 0.02         # net delta within 2% of per-side notional = flat


@dataclass(frozen=True)
class Leg:
    label: str            # "HL perp", "HL spot", "Lighter perp"
    coin: str
    size: float           # signed units (+long / -short)
    notional_usd: float   # signed USD = size * mark
    mark_px: float


@dataclass(frozen=True)
class DashboardSnapshot:
    network: str          # "testnet" | "mainnet"
    mode: str             # "live" | "paper"
    venue_mode: str       # "single" | "cross"
    coin: str
    legs: list[Leg]
    net_delta_usd: float
    funding_hl: float            # current hourly funding (fraction)
    funding_hedge: float | None  # hedge venue hourly funding, cross mode only
    summary: AccountingSummary
    recent: list[dict]           # most-recent events (already trimmed)
    generated_ts: float


def legs_single(positions, spot_units: float, coin: str,
                perp_mid: float, spot_mid: float) -> list[Leg]:
    """Single-venue legs: HL perp position(s) + the spot hedge balance."""
    legs = [Leg("HL perp", p.coin, p.szi, p.szi * perp_mid, perp_mid)
            for p in positions]
    if abs(spot_units) > 1e-9:
        legs.append(Leg("HL spot", coin, spot_units,
                        spot_units * spot_mid, spot_mid))
    return legs


def legs_cross(hl_positions, hedge_positions,
               perp_mid: float, hedge_mid: float) -> list[Leg]:
    """Cross-venue legs: HL perp (builder) + hedge venue perp (neutralizer)."""
    legs = [Leg("HL perp", p.coin, p.szi, p.szi * perp_mid, perp_mid)
            for p in hl_positions]
    legs += [Leg("Lighter perp", p.coin, p.szi, p.szi * hedge_mid, hedge_mid)
             for p in hedge_positions]
    return legs


def net_delta_usd(legs: list[Leg]) -> float:
    """Signed USD exposure across all legs. ~0 when delta-neutral."""
    return sum(leg.notional_usd for leg in legs)


def is_exposed(legs: list[Leg], net_usd: float) -> bool:
    """True when net delta exceeds the flat tolerance (2% of per-side notional).
    No legs ⇒ flat. Mirrors the monitor's delta-tolerance band."""
    gross = sum(abs(leg.notional_usd) for leg in legs)
    if gross == 0:
        return False
    per_side = gross / 2.0
    return abs(net_usd) > _FLAT_TOL_FRAC * per_side


# --- rendering helpers -------------------------------------------------------

def _row(text: str = "") -> str:
    if len(text) > _W:
        text = text[: _W - 1] + "~"
    return f"| {text.ljust(_W)} |"


def _rule() -> str:
    return "+" + "-" * (_W + 2) + "+"


def _pct(frac: float) -> str:
    return f"{frac * 100:+.4f}%"


def _usd(x: float) -> str:
    # negative reads as -$502.20, not $-502.20
    return f"-${abs(x):,.2f}" if x < 0 else f"${x:,.2f}"


def _hhmmss(ts: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(ts))


def render_dashboard(snap: DashboardSnapshot) -> str:
    lines: list[str] = []
    lines.append("+" + "-" * (_W + 2) + "+")

    title = "deltafarm - live dashboard"
    badge = f"{snap.network} | {snap.mode}"
    lines.append(_row(f"{title}{badge.rjust(_W - len(title))}"))
    lines.append(_rule())

    # --- positions ---
    lines.append(_row(f"POSITIONS ({snap.coin})"))
    if not snap.legs:
        lines.append(_row("  (none — flat, no open positions)"))
    else:
        for leg in snap.legs:
            lines.append(_row(
                f"  {leg.label.ljust(13)}{leg.size:+.4f} {leg.coin}"
                f"  @ {_usd(leg.mark_px)}"
                f"{_usd(leg.notional_usd).rjust(_W - 13 - 34)}"))
    exposed = is_exposed(snap.legs, snap.net_delta_usd)
    flag = "!! STILL EXPOSED - naked delta" if exposed else "[flat]"
    lines.append(_row(f"  NET DELTA    {_usd(snap.net_delta_usd).ljust(14)}{flag}"))
    lines.append(_rule())

    # --- funding ---
    lines.append(_row("FUNDING (hourly)"))
    lines.append(_row(f"  HL           {_pct(snap.funding_hl)}"))
    if snap.venue_mode == "cross" and snap.funding_hedge is not None:
        lines.append(_row(f"  Lighter      {_pct(snap.funding_hedge)}   (hedge)"))
    lines.append(_rule())

    # --- accounting ---
    s = snap.summary
    lines.append(_row("ACCOUNTING"))
    lines.append(_row(
        f"  enters {s.enters}   exits {s.exits}   refusals {s.refusals}"))
    lines.append(_row(
        f"  builder fee routed (est)   "
        f"{_usd(s.builder_fee_routed_est_usd)}"))
    rf = (_usd(s.realized_funding_usd) if s.realized_funding_usd is not None
          else "n/a")
    lines.append(_row(f"  realized funding (24h)     {rf}"))
    lines.append(_rule())

    # --- recent activity ---
    lines.append(_row("RECENT"))
    if not snap.recent:
        lines.append(_row("  (no events logged yet)"))
    else:
        for e in snap.recent:
            ts = e.get("ts")
            when = _hhmmss(ts) if ts is not None else "  --  "
            kind = str(e.get("kind", "?"))
            extra = ""
            if "size_usd" in e:
                extra = f"${e['size_usd']:g}"
            elif "reason" in e:
                extra = str(e["reason"])
            elif "error" in e:
                extra = str(e["error"])
            elif "orders" in e:
                extra = f"{e['orders']} ord"
            # ljust pads short kinds into a column; the explicit space
            # guarantees a separator even when a kind is >= the pad width
            # (e.g. "cross_flatten_error" / "cross_enter_refused" are 19).
            lines.append(_row(f"  {when}  {kind.ljust(19)} {extra}".rstrip()))

    lines.append("+" + "-" * (_W + 2) + "+")
    return "\n".join(lines)
