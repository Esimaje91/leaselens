"""Small-sample statistics: percentile bootstrap intervals, and paired comparisons.

With ~100 items per split, a few points' difference is often noise; every headline number is
reported with a 95% interval, and comparisons are paired (same items, two configurations).
Pure Python and seeded, so intervals are reproducible.
"""

import random
from collections.abc import Sequence
from dataclasses import dataclass

RESAMPLES = 2000
SEED = 20261210


@dataclass(frozen=True, slots=True)
class Estimate:
    value: float
    low: float
    high: float
    n: int

    def __str__(self) -> str:
        if self.n == 0:
            return "n/a (n=0)"
        return f"{self.value:.3f} [{self.low:.3f}, {self.high:.3f}] (n={self.n})"


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _percentiles(samples: list[float]) -> tuple[float, float]:
    samples.sort()
    return samples[int(0.025 * len(samples))], samples[int(0.975 * len(samples)) - 1]


def bootstrap(values: Sequence[float], *, resamples: int = RESAMPLES, seed: int = SEED) -> Estimate:
    """Mean of ``values`` (e.g. 0/1 per item) with a 95% percentile-bootstrap interval."""
    if not values:
        return Estimate(0.0, 0.0, 0.0, 0)
    rng = random.Random(seed)
    n = len(values)
    samples = [mean([values[rng.randrange(n)] for _ in range(n)]) for _ in range(resamples)]
    low, high = _percentiles(samples)
    return Estimate(mean(values), low, high, n)


@dataclass(frozen=True, slots=True)
class PairedDiff:
    diff: Estimate  # mean(b) - mean(a), with interval
    a_only: list[str]  # items where a scored and b did not (b got worse)
    b_only: list[str]  # items where b scored and a did not (b got better)


def paired_diff(
    a: dict[str, float], b: dict[str, float], *, resamples: int = RESAMPLES, seed: int = SEED
) -> PairedDiff:
    """Difference b - a over the items both runs scored. Resampling items (not runs) keeps the
    pairing, which is far more sensitive than comparing two independent intervals."""
    ids = sorted(a.keys() & b.keys())
    deltas = [b[i] - a[i] for i in ids]
    return PairedDiff(
        diff=bootstrap(deltas, resamples=resamples, seed=seed),
        a_only=[i for i in ids if a[i] > b[i]],
        b_only=[i for i in ids if b[i] > a[i]],
    )
