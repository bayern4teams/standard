"""P2-S02 contract test T09 (M): the backoff schedule `gpuqueue.backoff(n, rng)` (30-phase-2.md
P2-S02, retries: exponential, jitter, start 1 s, cap 60 s).

A pure function. For attempts 1..5 the delay lies in [base*2^(n-1)*0.5, base*2^(n-1)*1.5] with
base 1 s (the plan's bounds, L2); the cap of 60 s holds for every attempt. The bounds are also
reached (so a fixed delay or a wrong factor fails), the jitter comes from `rng` (same seed, same
delays), and the seed of the random generator is printed (L6).
"""

from __future__ import annotations

import random

CAP_S = 60
BASE_S = 1
SEEDS = 300


def test_P2_S02_T09_backoff_schedule_is_exponential_with_jitter_and_capped(
    rng: random.Random,
) -> None:
    from standard.models.gpuqueue import backoff

    seed = rng.randrange(2**32)
    print(f"seed={seed}")
    for n in range(1, 6):
        low, high = BASE_S * 2 ** (n - 1) * 0.5, BASE_S * 2 ** (n - 1) * 1.5
        delays = [backoff(n, random.Random(seed + i)) for i in range(SEEDS)]
        assert all(low <= d <= high for d in delays), (
            f"attempt {n}: a delay outside [{low}, {high}]"
        )
        assert all(d <= CAP_S for d in delays), f"attempt {n}: a delay above the cap"
        # Jitter spans the interval: uniform draws over 300 seeds reach the outer tenths.
        assert min(delays) < low + 0.1 * (high - low), (
            f"attempt {n}: the lower bound is not reached"
        )
        assert max(delays) > high - 0.1 * (high - low), (
            f"attempt {n}: the upper bound is not reached"
        )
    # The jitter comes from rng: the same generator state gives the same delay.
    assert backoff(3, random.Random(seed)) == backoff(3, random.Random(seed))
    # The cap: attempts far past 1 s * 2^5 never exceed 60 s, and reach it (2^9 s >> 60 s).
    late = [backoff(n, random.Random(seed + n)) for n in range(6, 40)]
    assert all(d <= CAP_S for d in late), "a delay above the cap of 60 s"
    assert max(late) == CAP_S, "the delay does not reach the cap of 60 s"
