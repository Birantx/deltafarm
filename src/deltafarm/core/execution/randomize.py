from __future__ import annotations

import random

# Points-program safety (spec): cross-venue delta-neutral legs must not
# pattern-match wash trading. Randomize size and timing within bounded fractions.
# The rng is injected so behavior is deterministic under test (fixed seed).

MAX_FRAC = 0.99  # never let a jitter fraction flip the sign or zero a size


def _clamp_frac(frac: float) -> float:
    if frac < 0:
        return 0.0
    return min(frac, MAX_FRAC)


def jitter_size(sz: float, frac: float, rng: random.Random) -> float:
    """Size jittered within ±frac of `sz`. Stays strictly positive for sz>0
    (a zero/negative size would break the order). frac=0 is the identity.
    Rejects a non-positive input size loudly rather than letting a near-zero
    size clear silently (a bad mid/feed must not place a degenerate order)."""
    if sz <= 0:
        raise ValueError(f"jitter_size requires sz > 0, got {sz}")
    f = _clamp_frac(frac)
    if f == 0.0:
        return sz
    factor = 1.0 + rng.uniform(-f, f)
    return sz * factor


def jitter_delay(base_secs: float, frac: float, rng: random.Random) -> float:
    """Delay jittered within ±frac of `base_secs`, floored at 0. frac=0 is the
    identity. Use to vary inter-leg / inter-poll timing."""
    f = _clamp_frac(frac)
    if f == 0.0:
        return base_secs
    return max(0.0, base_secs * (1.0 + rng.uniform(-f, f)))
