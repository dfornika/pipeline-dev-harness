"""Screening: which settings matter, and which matter together, in 16 runs per sample.

A two-level fractional factorial design. Each setting has a low and a high value. The first
four take every combination of these, and the others follow from them (Box, Hunter and
Hunter, Statistics for Experimenters). The price: some pairs of settings can't be told apart.
"""
import itertools

MOST = 8  # with more settings in 16 runs, a setting can't be told from a pair of others
# Which of the first four settings each one follows, as bits. It is high if an odd number of
# those is high. Two pairs can't be told apart if they come to the same bits.
OTHERS = {5: [0b1111], 6: [0b0111, 0b1110], 7: [0b0111, 0b1110, 0b1101], 8: [0b0111, 0b1110, 0b1101, 0b1011]}


def columns(names):
    """{setting: its bits}"""
    return dict(zip(names, [0b0001, 0b0010, 0b0100, 0b1000][:len(names)] + OTHERS.get(len(names), [])))


def runs(names):
    """[{setting: is it high?}] of each run. The first has them all low."""
    return [{k: (i & bits).bit_count() % 2 == 1 for k, bits in columns(names).items()} for i in range(2 ** min(4, len(names)))]


def pairs(names):
    """[[pair]]: every pair of settings, the ones that can't be told apart together."""
    bits, found = columns(names), {}
    for a, b in itertools.combinations(names, 2):
        found.setdefault(bits[a] ^ bits[b], []).append((a, b))
    return list(found.values())


def effect(design, settings, values):
    """What one setting, or two together, do to a value of each run. Of one: the average
    with it high, less that with it low. Of two: half of how much more the first does with
    the second high than with it low."""
    total = 0
    for run, value in zip(design, values):
        total += value if sum(not run[k] for k in settings) % 2 == 0 else -value
    return total / (len(design) / 2)


def names_of(group):
    return " or ".join(f"{a} × {b}" for a, b in group)
