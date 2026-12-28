"""changes.tsv: what was changed in each version of a pipeline, and what was expected of it."""
import csv
import os
from datetime import date

from . import db
from .benchmark import Problem

COLUMNS = ["pipeline", "version", "date", "runs_before", "change", "expected"]


def read(benchmark):
    path = benchmark.path("changes.tsv")
    if not os.path.exists(path):
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def add(benchmark, pipeline, change, expected):
    """Note a change to the pipeline as it is now, and how many runs of it there
    were by then: with none, the expectation really came first."""
    if pipeline not in benchmark.pipelines:
        raise Problem(f"There is no pipeline {pipeline}. There are: {', '.join(benchmark.pipelines)}")
    version = benchmark.version(benchmark.pipelines[pipeline])
    if any(c["pipeline"] == pipeline and c["version"] == version for c in read(benchmark)):
        raise Problem(f"changes.tsv has a note on version {version} of {pipeline} already")
    runs = db.connect(benchmark.path("harness.db")).execute(
        "SELECT count(*) FROM job WHERE pipeline = ? AND version = ?", [pipeline, version]).fetchone()[0]
    new = not os.path.exists(benchmark.path("changes.tsv"))
    with open(benchmark.path("changes.tsv"), "a", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        if new:
            w.writerow(COLUMNS)
        w.writerow([pipeline, version, date.today().isoformat(), runs, *(" ".join(x.split()) for x in (change, expected))])
    return version, runs
