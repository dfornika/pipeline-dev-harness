"""The statistics of the report. The unit is always the sample: answers of one
sample stand or fall together, so counting them all as separate would make the
intervals much too narrow."""
import math
import random


def binomial_tail(k, n, p):
    """P(X >= k) of a binomial distribution."""
    if p <= 0:
        return 1.0 if k <= 0 else 0.0
    if p >= 1:
        return 1.0
    log = [math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p) + (n - i) * math.log1p(-p)
           for i in range(k, n + 1)]
    return min(1.0, math.fsum(math.exp(x) for x in log))


def share_interval(k, n, level=0.95):
    """Clopper-Pearson interval of k out of n."""
    if n == 0:
        return 0.0, 1.0
    a = (1 - level) / 2

    def solve(f):
        low, high = 0.0, 1.0
        for _ in range(60):
            middle = (low + high) / 2
            low, high = (middle, high) if f(middle) else (low, middle)
        return (low + high) / 2
    low = 0.0 if k == 0 else solve(lambda p: binomial_tail(k, n, p) < a)
    high = 1.0 if k == n else solve(lambda p: 1 - binomial_tail(k + 1, n, p) > a)
    return low, high


def mean_interval(values, level=0.95, times=4000):
    """Bootstrap interval of the mean of one value per sample, or None of fewer than 5,
    or if they are all the same: drawing again from those says nothing."""
    if len(values) < 5 or len(set(values)) == 1:
        return None
    rng, n = random.Random(1), len(values)
    means = sorted(math.fsum(rng.choices(values, k=n)) / n for _ in range(times))
    a = (1 - level) / 2
    return means[int(a * times)], means[min(times - 1, int((1 - a) * times))]


def samples_needed(share, margin, most=5000):
    """How many samples it takes for the interval of a share to be no wider than
    `margin` to each side on average, if the share stays as it is. None if over `most`."""
    def fits(n):
        low, high = share_interval(round(share * n), n)
        return high - low <= 2 * margin
    low, high = 1, 2
    while not fits(high):
        low, high = high, high * 2
        if high > 2 * most:
            return None
    while high - low > 1:
        middle = (low + high) // 2
        low, high = (low, middle) if fits(middle) else (middle, high)
    return high if high <= most else None


def sign_test(better, worse):
    """How often chance alone would give a split at least this uneven, if better and
    worse were equally likely. Samples that came out the same say nothing about it."""
    n = better + worse
    return min(1.0, 2 * binomial_tail(max(better, worse), n, 0.5)) if n else 1.0
