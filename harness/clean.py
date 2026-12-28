"""Assisted clean-up: what could be deleted, why, and what had better stay."""
import os
import shutil

from . import data, db
from .benchmark import Problem


def size(path):
    if os.path.isfile(path):
        return os.path.getsize(path)
    return sum(os.lstat(os.path.join(d, f)).st_size for d, _, files in os.walk(path) for f in files)


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") or n >= 10 else f"{n:.1f} {unit}"
        n /= 1000


def notes(benchmark):
    """{sample} with a note on why its results are as they are."""
    path = benchmark.path("notes.tsv")
    if not os.path.exists(path):
        return set()
    with open(path) as f:
        return {line.split("\t")[0] for line in f if len(line.strip().split("\t")) > 1}


def plan(benchmark):
    """[(group, title, why, may it be deleted, [paths])], from most to least dispensable."""
    jobs = {j["folder"]: j for held_out in (False, True) for j in db.load(db.connect(benchmark.path("harness.db")), held_out)}
    noted = notes(benchmark)
    finished, look, unknown = [], [], []
    runs = benchmark.path("runs")
    for pipeline in sorted(os.listdir(runs)) if os.path.isdir(runs) else []:
        for name in sorted(os.listdir(os.path.join(runs, pipeline))):
            folder = os.path.join(pipeline, name)
            j, path = jobs.get(folder), os.path.join(runs, folder)
            if j is None:
                unknown.append(path)
            elif j["status"] == "done" and not os.path.isdir(benchmark.path("kept", folder)):
                look.append(path)
            elif j["status"] == "failed" or any(o in ("wrong", "extra") for o, _ in j["answers"].values()):
                (finished if j["sample"] in noted else look).append(path)
            else:
                finished.append(path)

    done = {r["id"] for r in db.connect(benchmark.path("harness.db")).execute("SELECT id FROM job WHERE status != 'failed'")}
    todo = {}
    for held_out in (False, True):
        for j in benchmark.jobs(held_out=held_out):
            todo.setdefault(j.sample, []).append(j.id in done)
    again, needed, only = [], [], []
    for sample, row in benchmark.samples.items():
        for column in benchmark.files:
            path = data.file_of(benchmark, sample, column)
            if not os.path.exists(path):
                continue
            if not data.is_url(row[column]):
                only.append(path)
            elif not row.get(column + "_md5"):
                only.append(path)
            else:
                (again if all(todo.get(sample, [])) else needed).append(path)
    return [
        ("runs", "Files of finished runs", "their results are in harness.db and kept/", True, finished),
        ("data", "Samples that can be downloaded again", "they have a checksum, and every run that benchmark.toml asks for is done", True, again),
        ("look", "Runs that failed, or differ from the known answers", "look into them first, and say why in notes.tsv", False, look),
        ("needed", "Samples still needed", "benchmark.toml asks for more runs of them", False, needed),
        ("unknown", "Runs without a result", "stopped halfway, or still running", False, unknown),
        ("only", "Samples that can't be downloaded again", "your own files, or without a checksum", False, only),
    ]


def delete(benchmark, paths):
    """Delete `paths`, which must be in the benchmark's own runs/ or data/."""
    allowed = [os.path.realpath(benchmark.path(d)) + os.sep for d in ("runs", "data")]
    for path in paths:
        if os.path.islink(path) or not os.path.realpath(path).startswith(tuple(allowed)):
            raise Problem(f"Not deleted: {path} isn't one of the harness's own files")
    for path in paths:
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)


def clean(benchmark, groups, ask, say=print):
    """Show the plan, and delete the groups that the user agrees to."""
    chosen = []
    for group, title, why, may, paths in plan(benchmark):
        if not paths:
            continue
        say(f"{title}: {len(paths)}, {human(sum(map(size, paths)))}\n  {why}")
        if group in groups or (may and not groups and ask(f"  Delete {'them' if len(paths) > 1 else 'it'}? [y/N] ")):
            if group == "only":
                raise Problem("Samples that can't be downloaded again are never deleted")
            chosen += paths
        elif not may:
            for path in paths[:5]:
                say(f"    {os.path.relpath(path, benchmark.folder)}")
            if len(paths) > 5:
                say(f"    and {len(paths) - 5} more")
    total = sum(map(size, chosen))
    delete(benchmark, chosen)
    say(f"Deleted {human(total)}" if chosen else "Nothing deleted")
