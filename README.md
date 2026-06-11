# deltafarm

A **non-custodial, deterministic** delta-neutral funding/points farming bot for
[Hyperliquid](https://hyperliquid.xyz). It runs a long-spot / short-perp basis
pair so your net price exposure stays ~flat while the short perp leg collects
funding (and accrues points/volume on your own account).

> **Status: Week-1 rails proof.** Single-venue (Hyperliquid only): long HL spot,
> short HL perp. Cross-venue hedging, paper-mode hardening, and a dashboard are
> later milestones. This is working, tested software — not investment advice and
> not a yield guarantee.

## What it does

- **Strategy:** `long {COIN} spot` + `short {COIN} perp` on Hyperliquid. Delta ≈ 0.
- **Edge gate:** it only enters when the expected funding over your stated hold
  period clears the full round-trip cost (both legs, both sides, including the
  builder fee). Thin or negative funding ⇒ it refuses to trade. See
  `strategies/economics.py`.
- **Risk rails:** per-order and total-notional spend caps, plus a one-command
  kill switch that flattens the perp (reduce-only) and unwinds the spot hedge.
- **Accounting:** every enter / flatten / funding event is appended to a local
  `events.jsonl` from day one.

## Non-custodial guarantee

**Your keys never leave your machine.** deltafarm signs locally with keys you put
in a `.env` file (which is gitignored and never tracked). There is no server, no
hosted wallet, and no LLM with wallet authority — the strategy is fully
deterministic code you can read.

Two keys, clearly separated:

- `HL_AGENT_KEY` — an API/agent wallet that signs orders. This is **not** your
  main wallet.
- `HL_MAIN_KEY` — your main wallet key, used **only once** by
  `deltafarm approve-builder`. Leave it unset for all normal runs.

## Builder fee — stated plainly

deltafarm attaches a **builder code** to every Hyperliquid perp order. The
declared builder fee is **0.02–0.03%** (configurable, `BUILDER_FEE_TENTHS_BP`,
hard-capped at the protocol perp ceiling of 0.10%). This fee is shown to you in
plain config and is part of the round-trip cost the edge gate must clear before
any entry — it is never hidden from the economics.

The builder fee accrues on-chain to the builder address. We describe this only as
**"the fee rail is live and on-chain verifiable."** We make no claim that it is
"customer revenue."

## Mandatory first-run step: `approve-builder`

Hyperliquid requires a one-time `approveBuilderFee` signed by your **main
wallet** before any builder code can apply. Skip it and the builder code is
silently inert. Run this once:

```bash
# HL_MAIN_KEY must be set for this command only.
deltafarm approve-builder
```

Then **unset `HL_MAIN_KEY`** so normal runs can never touch your main wallet.

### No account changes needed for you (the trader)

You can run deltafarm from **any** Hyperliquid account mode — Unified Account (the
default), Portfolio Margin, or Standard. Your order pays the builder fee regardless;
**you don't have to change your account settings.**

The one account that *does* need Standard mode is the **builder's** fee-receiving
wallet — that's a one-time setup on the operator's side, not yours. (Hyperliquid
requires builder-code addresses to be in Standard mode to accrue fees; trader
accounts have no such requirement.)

## Operator onboarding gotchas (learned the hard way on testnet)

Setting up the **builder** wallet for the first time? Two Hyperliquid behaviors
will bite you if you don't know them:

1. **A brand-new wallet must receive a deposit before it can do *anything*.**
   HL rejects mode changes, transfers, and approvals from an unfunded address
   with `"Must deposit before performing actions"`. Fund the wallet first (faucet
   on testnet, or a deposit on mainnet), *then* configure it.
2. **A Unified Account can't send USDC out** (`"Action disabled when unified
   account is active"`), and **builder addresses must be in Standard mode anyway**
   (see above). So the builder wallet is a *dedicated, Standard-mode* wallet,
   funded independently — not your unified trading account, and not funded by an
   outbound transfer from it.

To switch a wallet to Standard mode programmatically:
`Exchange(wallet, url).user_set_abstraction(addr.lower(), "disabled")`.

Again: **this is operator (builder) setup. Traders/users do none of it.**

## Quick start

```bash
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
copy .env.example .env        # then fill it in (see comments in the file)

deltafarm approve-builder     # once, with HL_MAIN_KEY set (main wallet)
deltafarm run                 # enters the basis pair (if the edge clears cost)
deltafarm status              # show perp + spot positions (delta should be ~0)
deltafarm flatten             # close both legs, return to flat
```

Start on `NETWORK=testnet` with faucet funds before risking real capital.

## Registration / capital note

The Hyperliquid builder-code requirement is **≥100 USDC of held perps account
value** — a *threshold that stays in your account*, not a burned fee. The same
~$100 both satisfies registration and margins a tiny week-1 pair. Use the
**standard** account abstraction mode.

## Points-program sybil disclaimer

If you use deltafarm to farm a points or rewards program, **you bear the sybil /
eligibility risk on your own account.** Points programs set and change their own
rules; this tool makes no representation that any given account or activity
pattern will qualify, and it cannot protect you from a program clawing back or
denying points. Farm responsibly and read each program's terms.

## Testing

```bash
.venv\Scripts\pytest -v
```

The rails core (`deltafarm/core`) is unit-tested with a fake adapter; the
Hyperliquid SDK calls are mocked. Live network behavior is validated manually in
the Week-1 rails-proof milestone.

## License

See `LICENSE` (to be added).
