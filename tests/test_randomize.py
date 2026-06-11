"""Randomization stays within bounds and is deterministic under a seeded rng."""
import random

from deltafarm.core.execution.randomize import jitter_size, jitter_delay


def test_size_jitter_within_bounds_over_many_draws():
    rng = random.Random(1234)
    for _ in range(1000):
        s = jitter_size(0.5, 0.1, rng)
        assert 0.45 <= s <= 0.55  # ±10%
        assert s > 0


def test_delay_jitter_within_bounds_and_nonnegative():
    rng = random.Random(99)
    for _ in range(1000):
        d = jitter_delay(60.0, 0.25, rng)
        assert 45.0 <= d <= 75.0
        assert d >= 0


def test_frac_zero_is_identity():
    rng = random.Random(7)
    assert jitter_size(0.5, 0.0, rng) == 0.5
    assert jitter_delay(60.0, 0.0, rng) == 60.0


def test_seeded_rng_is_deterministic():
    a = jitter_size(0.5, 0.2, random.Random(42))
    b = jitter_size(0.5, 0.2, random.Random(42))
    assert a == b


def test_negative_frac_clamped_to_identity():
    rng = random.Random(3)
    assert jitter_size(0.5, -1.0, rng) == 0.5


def test_nonpositive_size_rejected_loudly():
    import pytest
    rng = random.Random(3)
    for bad in (0.0, -0.1):
        with pytest.raises(ValueError):
            jitter_size(bad, 0.0, rng)   # even the identity path must reject it
