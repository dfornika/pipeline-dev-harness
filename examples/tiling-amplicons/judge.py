#!/usr/bin/env python3
"""Compare a consensus genome with the published one.

Usage: judge.py GENOME.fasta PUBLISHED.fasta REFERENCE.fasta JUDGED.tsv

Both are aligned to the reference. The known answers are the differences of the
published genome from the reference. Not counted: positions where the published
genome is N, or mixed (such as Y), as the answer isn't clear there.
"""
import csv
import os
import sys

K = 31  # stretches this long, and only once in the reference, are taken to be the same place


def read(path):
    with open(path) as f:
        return "".join(line.strip() for line in f if line[0] != ">").upper()


def align_piece(r, q):
    """Align two short pieces with affine gaps. Returns [(reference base or -, base or -)]."""
    n, m, low = len(r), len(q), -10**9
    M, X, Y = ([[low] * (m + 1) for _ in range(n + 1)] for _ in range(3))
    M[0][0] = 0
    for i in range(n + 1):
        for j in range(m + 1):
            if i and j:
                s = 0 if q[j - 1] not in "ACGT" else 1 if r[i - 1] == q[j - 1] else -2
                M[i][j] = s + max(M[i - 1][j - 1], X[i - 1][j - 1], Y[i - 1][j - 1])
            if i:
                X[i][j] = max(max(M[i - 1][j], Y[i - 1][j]) - 6, X[i - 1][j] - 0.1)
            if j:
                Y[i][j] = max(max(M[i][j - 1], X[i][j - 1]) - 6, Y[i][j - 1] - 0.1)
    out, i, j = [], n, m
    state = max((M, X, Y), key=lambda t: t[n][m])
    while i or j:
        if state is M:
            out.append((r[i - 1], q[j - 1]))
            i, j = i - 1, j - 1
            state = max((M, X, Y), key=lambda t: t[i][j])
        elif state is X:
            out.append((r[i - 1], "-"))
            state = X if X[i][j] == X[i - 1][j] - 0.1 else M if M[i - 1][j] >= Y[i - 1][j] else Y
            i -= 1
        else:
            out.append(("-", q[j - 1]))
            state = Y if Y[i][j] == Y[i][j - 1] - 0.1 else M if M[i][j - 1] >= X[i][j - 1] else X
            j -= 1
    return out[::-1]


def align(ref, seq):
    """(base of `seq`, or -, at each position of `ref`; {position: bases inserted after it})."""
    places = {}
    for i in range(len(ref) - K + 1):
        places[ref[i:i + K]] = None if ref[i:i + K] in places else i
    pairs, i, j = [], 0, 0
    while i < len(ref) or j < len(seq):
        if i < len(ref) and j < len(seq) and ref[i] == seq[j]:
            pairs.append((ref[i], seq[j]))
            i, j = i + 1, j + 1
            continue
        for b in range(j, len(seq) - K + 1):  # the next place where the two are surely the same
            a = places.get(seq[b:b + K])
            if a is not None and a >= i:
                break
        else:
            a, b = len(ref), len(seq)
        r, q = ref[i:a], seq[j:b]
        if len(r) != len(q) and len(r) * len(q) > 25_000_000:
            sys.exit(f"Can't align around position {i + 1} of the reference")
        pairs += list(zip(r, q)) if len(r) == len(q) else align_piece(r, q)
        i, j = a, b

    bases, inserted = [], {}
    for r, q in pairs:
        if r == "-":
            inserted[len(bases)] = inserted.get(len(bases), "") + q
        else:
            bases.append(q)
    # Move deletions as far left as they go, so that the same one is always at the same place
    p = 0
    while p < len(bases):
        if bases[p] != "-":
            p += 1
            continue
        end = p
        while end < len(bases) and bases[end] == "-":
            end += 1
        a, b = p, end
        while a > 0 and bases[a - 1] == ref[a - 1] == ref[b - 1]:
            bases[b - 1], bases[a - 1] = bases[a - 1], "-"
            a, b = a - 1, b - 1
        p = end
    moved = {}
    for p, text in inserted.items():
        while p > 0 and bases[p - 1] == ref[p - 1] == text[-1]:
            p, text = p - 1, text[-1] + text[:-1]
        moved[p] = text
    return bases, moved


def runs(positions):
    """[first, last] of each run of neighbouring positions."""
    found = []
    for p in positions:
        if found and p == found[-1][1] + 1:
            found[-1][1] = p
        else:
            found.append([p, p])
    return found


def judge(ref, published, genome):
    """[(item, outcome, detail)] and the share of the reference that the genome covers."""
    known, known_in = align(ref, published)
    ours, ours_in = align(ref, genome)
    out = []
    for p, (r, k, o) in enumerate(zip(ref, known, ours), 1):
        if k not in "ACGT":  # a deletion, N, or mixed
            continue
        if k != r:
            out.append((f"{r}{p}{k}", "right" if o == k else "no_call" if o == "N" else "wrong", "" if o in (k, "N") else o))
        elif o not in (r, "N", "-"):
            out.append((f"{r}{p}{o}", "extra", ""))
    span = lambda a, b: f"del {a}-{b}" if b > a else f"del {a}"
    for a, b in runs(p for p, k in enumerate(known, 1) if k == "-"):
        there = set(ours[a - 1:b])
        out.append((span(a, b), "right" if there == {"-"} else "no_call" if "N" in there else "wrong", "" if there == {"-"} else "".join(ours[a - 1:b])))
    for a, b in runs(p for p, (k, o) in enumerate(zip(known, ours), 1) if o == "-" and k in "ACGT"):
        out.append((span(a, b), "extra", ""))
    around = lambda bases, p: "N" in bases[max(0, p - 1):p + 1]
    for p, text in known_in.items():
        right = ours_in.get(p) == text
        out.append((f"ins {p}{text}", "right" if right else "no_call" if around(ours, p) else "wrong", "" if right else ours_in.get(p, "")))
    for p, text in ours_in.items():
        if p not in known_in and not around(known, p):
            out.append((f"ins {p}{text}", "extra", ""))
    return out, 100 * sum(o != "N" for o in ours) / len(ref)


def main():
    genome, published, reference, path = sys.argv[1:]
    rows, covered = [], 0
    if os.path.exists(genome):
        rows, covered = judge(read(reference), read(published), read(genome))
    if covered < 50:  # what both pipelines call a failure
        rows = []
    rows += [("genome_covered", "measure", f"{covered:.2f}"),
             ("assessed", "measure", "yes" if covered >= 50 else f"no: {covered:.0f}% of the genome covered")]
    with open(path, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["item", "outcome", "detail"])
        w.writerows(rows)


if __name__ == "__main__":
    main()
