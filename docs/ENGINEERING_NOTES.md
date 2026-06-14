# Engineering notes

deltafarm is a non-custodial, deterministic delta-neutral funding farmer for
Hyperliquid (HL), with an optional cross-venue (HL + Lighter) hedge. This document
is the part a code review actually cares about: how it's built, the invariants that
keep a money-handling bot honest, the bugs that were caught before they cost real
capital, and where the code's edges are.

The headline claim of the project is **verifiability** — the builder-fee rail is
on-chain and checkable, not a self-reported number. The same spirit applies here:
everything below is in the code and the test suite, not marketing.

---

## Architecture

Four layers, deliberately decoupled so the whole suite runs offline with no network
and no keys:

- **`core/exchanges/`** — adapters behind one `ExchangeAdapter` interface.
  `HyperliquidAdapter` wraps the HL SDK; `LighterAdapter` takes an **injected**
  client (no top-level SDK import), so tests construct a `FakeAdapter`/`PaperAdapter`
  and the suite never touches the network. `base.py` defines the contract
  (`book`, `spot_book`, `funding`, `place_perp_order`, `place_spot_order`,
  `perp_positions`, `spot_balance`, `set_perp_leverage`).
- **`core/execution/`** — `marketable.py` (cross the live book, not `mid ± fixed-%`),
  `resilient.py` (idempotent submit: one client-order-id reused across transient
  retries), `builder.py` (the builder-code param, capped).
- **`core/risk/`** — `caps.py` (per-order + total-notional spend caps),
  `killswitch.py` (reduce-only perp close + spot unwind, honest about unfilled legs).
- **`strategies/`** — `basis.py` (single-venue long-spot/short-perp), `crossvenue.py`
  (perp/perp across two venues, edge = the funding *spread*), `economics.py` (the
  cost/edge math), `monitor.py` / `crossmonitor.py` (poll funding/delta, graceful
  exit). `accounting/` reduces an append-only `events.jsonl` into PnL + a dashboard.

The perp leg **always** carries the builder code — it's an adapter-level invariant,
not a caller responsibility, so no strategy path can accidentally route un-monetized
volume. The hedge (Lighter) leg carries no builder param at all.

---

## The money-safety model

A delta-neutral bot's failure mode is not "loses a trade" — it's **silently holding
risk it believes is flat**. The design encodes a few hard invariants against that:

1. **Never claim flat on an unfilled close.** `exit()` / `flatten()` return every
   `OrderResult`; the caller MUST inspect `.filled`. An unfilled close surfaces as a
   loud `STILL EXPOSED` warning, never a success message. (See the bug log — this
   was learned the hard way.)
2. **Never hold a naked leg on entry.** If the second leg misses, the first is
   unwound against a **fresh** quote (the entry snapshot is already stale) and the
   unwind fill is confirmed; if it doesn't fill, it raises `LegFailure: STILL
   EXPOSED` rather than pretending.
3. **Position truth over endpoint optimism.** Fill detection polls to a terminal
   status and falls back to authoritative on-chain positions, so a lagging order
   endpoint can't trigger a false "leg failed" unwind (which would itself create a
   naked leg). Cross-venue refuses to auto-unwind while exposure is *unknown*.
4. **Isolated margin, pinned before any order.** The short perp leg is set to
   isolated, low leverage (default 1x) and the setting is **read back** after entry;
   entry is refused if the venue won't confirm it. HL spot does not collateralize
   the perp, so an isolated pin bounds a liquidation to that one leg's margin.
5. **Refuse bad fills.** A per-leg spread guard (`MAX_SPREAD_BPS`) refuses to cross a
   pathologically wide book; the edge gate refuses to enter unless expected funding
   over the stated hold clears the full round-trip cost (both legs, both sides,
   including the builder fee).
6. **Idempotent submission.** One client-order-id is reused across transient retries
   so a network blip can't double-fill.

---

## Bugs caught before they cost real money

Every one of these was caught by a review pass or a live testnet/mainnet walk — for
$0 — and each would have been a real loss or a silent safety hole on mainnet. This
log is the most honest signal of how the code was built.

1. **The kill switch lied.** `flatten` reported "flattened" on an **unfilled** close
   — the exact bug that turns a closed position into a naked overnight one. Fix: the
   close path returns results, the caller checks `.filled`, the CLI warns `STILL
   EXPOSED`. (Caught live: a one-sided book left a short open while it printed
   "flattened.")
2. **`spot_balance` read `hold`, not `total`.** `hold` is the slice locked in resting
   orders — always 0 after an IOC fill. Every `exit`/`flatten` would have sold
   **nothing** and left naked spot delta: "you think you're flat and you're not."
3. **The builder code was silently inert.** `approveBuilderFee` expects a percent
   *string* (`"0.02%"`), not a fraction (`"0.0002"`). With the fraction, the approval
   no-ops and the builder code earns zero — you'd believe you were monetized for
   weeks and not be.
4. **A racy fill query caused a false unwind.** A real fill briefly reported
   `filled=False` from a single-shot query → the cross-venue path read it as a leg
   failure → it would unwind the good leg into a **naked** position. Fix:
   poll-to-terminal + authoritative-position fallback.
5. **The Unit-spot naming gap (a latent kill-switch defeat).** HL lists BTC/ETH spot
   as the Unit-bridged `UBTC`/`UETH`, so the perp coin (`ETH`) and the spot token
   (`UETH`) differ. `exit()` called `spot_balance("ETH")` → `0.0` for a held `UETH`
   leg → sold nothing and reported flat, **silently defeating the kill switch** on
   any coin with that naming gap. Fix: a `SPOT_COIN` that separates the perp coin
   from the spot token, threaded through every spot call-site.
6. **Inherited leverage.** Without an explicit pin the short would open at the
   account's default (which can be high cross leverage). Fix: set isolated low
   leverage *before* the order and verify it *after*; refuse otherwise.
7. **Crash instead of refusal.** A halted/one-sided/empty book used to throw an
   uncaught error mid-close; now it raises `BookUnavailable` and the close path
   reports `STILL EXPOSED` and retries, rather than crashing the daemon.

---

## Known limitations

Stated plainly — this is where the code would need hardening to safely trade coins
beyond the tested, deep, szDecimals-matched set (HYPE, BTC, ETH). None of these bite
the documented path; all are real if you push past it.

1. **Partial-fill detection is boolean.** `enter()` checks `OrderResult.filled` (a
   bool), not the **filled size** vs the requested size. On a deep book at small size
   a partial is rare; on a thin book a one-leg partial fill leaves residual delta
   that is treated as flat. *Hardening:* compare `perp.sz` vs `spot.sz`, and
   reduce/unwind the larger leg before declaring entry.
2. **`szDecimals` match is documented, not enforced.** The size is computed once off
   the perp mid, then each leg rounds to its own `szDecimals`. If the spot token's
   `szDecimals` differs from the perp's (e.g. SOL perp `2` vs USOL spot `3`), the
   legs round to unequal sizes → residual naked delta on every entry. HYPE/BTC/ETH
   are matched; `.env.example` documents the requirement. *Hardening:* a
   universe filter that refuses a mismatched `SPOT_COIN`.
3. **The total-notional cap assumes one open position.** `check_order` is called with
   `current_total_usd=0.0`, which is correct for the single-position design but means
   the cap can't see concurrent positions. *Hardening:* pass the live sum of open
   notional — required before any multi-position / rotation mode.

---

## Why there is no multi-coin "scanner"

A natural next step would be to rank every coin by funding and rotate capital to the
best one. The data says don't — at least not single-venue:

- Across the liquid, szDecimals-matched, spot-eligible set, HL funding clusters at
  the **same ~+11% APR interest-rate floor** — there is no cross-sectional dispersion
  to rank, so a ranker would sort noise.
- Each rotation re-pays the ~14 bp round-trip, which at the floor takes days of carry
  to earn back — so a naive rank-and-rotate is a guaranteed fee bleed.
- The coins that *do* pay above the floor are thin and `szDecimals`-mismatched —
  exactly the un-hedgeable set.

The genuine edge is the **cross-venue funding spread** (HL vs Lighter), which this
codebase already models (`cross_funding_edge_ok`). Realizing it as a scanner needs
more Lighter market mappings and a spread-persistence study first — and at small
capital the whole strategy is **~break-even by design**. deltafarm is a rails +
safety reference implementation, not an alpha engine, and the docs say so.

---

## Testing

```bash
.venv\Scripts\pytest -v        # 189 passing (add `-p no:anchorpy` if that plugin is installed)
```

- The `core` rails are unit-tested against a fake adapter; HL SDK calls are mocked,
  so the suite runs with **no network and no keys**.
- **Paper mode** (`--paper`) runs the exact strategy against the live order book
  while placing **nothing** — the safe way to exercise the full path before funding.
- The network seams (HL adapter, Lighter client) are validated against the live
  books in the rails-proof milestones, the same discipline used for each venue.
