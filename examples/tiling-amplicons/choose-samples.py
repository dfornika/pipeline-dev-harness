#!/usr/bin/env python3
"""Write samples.tsv and answers/, from amplicon-nf's own list of test samples.

Usage: choose-samples.py AMPLICON_NF_DIR PRIMERSCHEMES_DIR

Which samples are held out is decided by a hash of their accession, so by nothing
about them, but for three that had been looked at before. The answers are the genomes that COG-UK
published of the same samples.
"""
import csv
import hashlib
import io
import os
import re
import shutil
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SEEN = ["ERR7367919", "ERR7367158", "ERR7375698"]  # the test data of fleur-cwl/workflows
HELD_OUT, BATCH = 10, 5


def get(url, **form):
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, urllib.parse.urlencode(form).encode() if form else None, timeout=60) as r:
                return r.read().decode()
        except OSError:
            if attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))


def search(**form):
    text = get("https://www.ebi.ac.uk/ena/portal/api/search", format="tsv", limit=0, **form)
    return list(csv.DictReader(io.StringIO(text), delimiter="\t"))


def main():
    amplicon_nf, schemes = sys.argv[1:]
    with open(os.path.join(amplicon_nf, "assets", "samplesheet.test_full.csv")) as f:
        accessions = sorted(set(re.findall(r"(ERR\d+)_1\.fastq", f.read())))
    runs = {r["run_accession"]: r for r in search(
        result="read_run", includeAccessions=",".join(accessions), fields="run_accession,sample_accession,read_count,fastq_ftp,fastq_md5")}
    genomes = {s["sample_accession"]: s["accession"] for s in search(
        result="sequence", fields="accession,sample_accession",
        query=" OR ".join(f'sample_accession="{r["sample_accession"]}"' for r in runs.values()))}
    order = SEEN + sorted(set(accessions) - set(SEEN), key=lambda a: hashlib.sha256(a.encode()).hexdigest())
    os.makedirs(os.path.join(HERE, "answers"), exist_ok=True)
    with open(os.path.join(HERE, "samples.tsv"), "w", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(["id", "set", "batch", "genome", "r1", "r1_md5", "r2", "r2_md5"])
        for n, a in enumerate(order):
            files = {u.rsplit("_", 1)[-1][0]: (u, m) for u, m in zip(runs[a]["fastq_ftp"].split(";"), runs[a]["fastq_md5"].split(";")) if "_" in u}
            genome = genomes[runs[a]["sample_accession"]]
            held_out = n >= len(order) - HELD_OUT
            w.writerow([a, "held-out" if held_out else "development", "" if held_out else n // BATCH + 1, genome]
                       + [x for i in "12" for x in ("https://" + files[i][0], files[i][1])])
            with open(os.path.join(HERE, "answers", f"{a}.fasta"), "w") as g:
                g.write(get(f"https://www.ebi.ac.uk/ena/browser/api/fasta/{genome}"))
    shutil.copy(os.path.join(schemes, "primerschemes/artic-sars-cov-2/400/v4.0.0/reference.fasta"), os.path.join(HERE, "answers"))


if __name__ == "__main__":
    main()
