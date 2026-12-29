#!/usr/bin/env python3
"""Compare the sequence type and resistance genes of an isolate with the known ones.

Usage: judge.py RESULTS ID ANSWERS JUDGED.tsv

RESULTS has the workflow's summary.tsv and genes.tsv, and ANSWERS types.tsv, genes.tsv
and gene-names.tsv. The rules are those of bacterial-typing/development/report.py:

- The names of a gene match if one is a broader name for the other, or if they are
  alleles of the same gene. Several alleles of one gene are one answer.
- Neither right nor wrong: genes that are incomplete in the finished genome (under 80%
  of it, or interrupted), and those outside NCBI's core set of resistance genes, such as
  the blaEC that every E. coli has.
- An isolate that the workflow fails for its quality isn't assessed.
- No sequence type is no call; another one is wrong.
"""
import csv
import os
import sys


def read(*path):
    with open(os.path.join(*path), newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


class Names:
    """How the names of genes are related: NCBI's Reference Gene Hierarchy."""

    def __init__(self, rows):
        self.nodes = {r["name"]: r for r in rows}

    def broader(self, name):
        """The name and all broader ones."""
        names = [name]
        while name in self.nodes:
            name = self.nodes[name]["broader"]
            names.append(name)
        return names

    def gene(self, name):
        """The gene that an allele is one of: blaSHV for blaSHV-11."""
        while name in self.nodes and self.nodes[name]["allele"] == "1" and self.nodes[name]["broader"] in self.nodes:
            name = self.nodes[name]["broader"]
        symbol = self.nodes[name]["symbol"] if name in self.nodes else name
        # blaOXA is the symbol of unrelated groups, such as those of OXA-1 and OXA-48
        return name if symbol == "blaOXA" else symbol

    def same(self, a, b):
        return a in self.broader(b) or b in self.broader(a) or self.gene(a) == self.gene(b)


def judge(sequence_type, found, known_type, known, names):
    """[(item, outcome, detail)]"""
    outcome = "right" if sequence_type == known_type else "wrong" if sequence_type.isdigit() else "no_call"
    out = [(f"ST{known_type}", outcome, "" if outcome == "right" else sequence_type)]
    whole, either = {}, []
    for g in known:
        if g["scope"] != "core" or float(g["coverage"]) < 80 or g["method"].startswith(("PARTIAL", "INTERNAL_STOP")):
            either.append(g["node"])
        else:
            whole.setdefault(names.gene(g["node"]), []).append(g["node"])
    for gene, nodes in sorted(whole.items()):
        as_named = sorted(f for f in found if any(names.same(n, f) for n in nodes))
        out.append((gene, "right" if as_named else "wrong", ", ".join(as_named) or "not found"))
    everything = [n for nodes in whole.values() for n in nodes] + either
    out += [(f, "extra", "") for f in sorted(found) if not any(names.same(n, f) for n in everything)]
    return out


def main():
    results, sample, answers, path = sys.argv[1:]
    row = next(r for r in read(results, "summary.tsv") if r["sample"] == sample)
    known_type = next((r["sequence_type"] for r in read(answers, "types.tsv") if r["sample"] == sample), None)
    if known_type is None:
        sys.exit(f"{answers} has no known answers for {sample}")
    rows, assessed = [], "yes"
    if row["qc"] == "fail":
        assessed = f"no: {row['qc_notes'].removeprefix('fail: ')}"
    else:
        found = {g["name"] for g in read(results, "genes.tsv") if g["sample"] == sample and g["kind"] == "resistance gene"}
        rows = judge(row["sequence_type"], found, known_type, [g for g in read(answers, "genes.tsv") if g["sample"] == sample],
                     Names(read(answers, "gene-names.tsv")))
    rows += [("assessed", "measure", assessed)] + [(m, "measure", row[m]) for m in ("qc", "depth", "length", "contigs", "n50")]
    with open(path, "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["item", "outcome", "detail"])
        w.writerows(rows)


if __name__ == "__main__":
    main()
