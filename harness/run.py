"""Running jobs: cut the reads down, run the pipeline, judge, record, keep what matters."""
import csv
import glob
import json
import os
import shlex
import shutil
import signal
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from . import data, db
from .benchmark import Problem, fill


def shell(command, cwd, env, log, running):
    """Run `command`, with its output in `log`. Returns its exit status."""
    with open(log, "ab") as f:
        f.write(f"$ {command}\n".encode())
        f.flush()
        p = subprocess.Popen(command, shell=True, cwd=cwd, env={**os.environ, **env}, stdin=subprocess.DEVNULL,
                             stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        running.add(p)
        try:
            return p.wait()
        finally:
            running.discard(p)


def values(benchmark, job, folder, files=None, quote=shlex.quote):
    """What the commands of benchmark.toml can refer to. The columns of the list of samples
    are among them, but the files only once they are here."""
    row = {k: x or "" for k, x in benchmark.samples[job.sample].items() if k and k not in benchmark.files}
    v = {**json.loads(job.settings), "id": job.sample, "folder": folder, "out": os.path.join(folder, "out"),
         "work": os.path.join(folder, "work"), "samplesheet": os.path.join(folder, "samples.csv"),
         "kept": benchmark.path("kept", job.folder), "judged": os.path.join(folder, "judged.tsv"), **(files or {})}
    quoted = lambda d: {k: quote(str(x)) for k, x in d.items()}
    return {**quoted(row), **benchmark.vars, **quoted(v)}  # vars as they are: they can be several options


def read_judged(path):
    """The judge's table: columns item, outcome and detail; measures have the outcome 'measure'."""
    answers, measures = [], {}
    with open(path, newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if r["outcome"] == "measure":
                measures[r["item"]] = r["detail"]
            elif r["outcome"] in db.OUTCOMES:
                answers.append((r["item"], r["outcome"], r["detail"]))
            else:
                raise Problem(f"The judge gave {r['item']} the outcome {r['outcome']!r}; it must be one of "
                              f"{', '.join(db.OUTCOMES)} or measure")
    if len({a[0] for a in answers}) < len(answers):
        raise Problem("The judge gave the same item twice")
    return {"answers": answers, "measures": measures}


def judge(benchmark, job, folder, log, running):
    """Judge the files kept of a job."""
    out = os.path.join(folder, "judged.tsv")
    if os.path.exists(out):
        os.remove(out)
    status = shell(fill(benchmark.pipelines[job.pipeline].judge, values(benchmark, job, folder)), benchmark.folder, benchmark.env, log, running)
    if status or not os.path.exists(out):
        raise Problem(f"the judge failed (exit {status})")
    return read_judged(out)


def keep(patterns, out, kept):
    """Copy the results worth keeping, whatever happens to the rest."""
    shutil.rmtree(kept, ignore_errors=True)
    os.makedirs(kept)
    for pattern in patterns:
        for path in glob.glob(os.path.join(out, pattern), recursive=True):
            if os.path.isfile(path):
                target = os.path.join(kept, os.path.relpath(path, out))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                shutil.copyfile(path, target)


def last_lines(log, n=3):
    with open(log, "rb") as f:
        lines = [x.strip() for x in f.read()[-4000:].decode(errors="replace").splitlines() if x.strip()]
    return " | ".join(lines[-n:])[:500]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def run_job(benchmark, job, running):
    """Run one job. Returns what to record."""
    p, folder = benchmark.pipelines[job.pipeline], benchmark.path("runs", job.folder)
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    files = {c: data.file_of(benchmark, job.sample, c) for c in benchmark.files}
    if job.pairs is None:
        used = data.count_reads(next(iter(files.values())))
    else:
        cut = data.dilute(list(files.values()), job.pairs, os.path.join(folder, "reads"), benchmark.seed, job.sample)
        if cut is None:
            shutil.rmtree(folder)
            return {"status": "skipped", "finished_at": now()}
        files, used = dict(zip(files, cut[0])), cut[1]
    log, started = os.path.join(folder, "log.txt"), time.monotonic()
    v = values(benchmark, job, folder, files)
    if p.samplesheet:
        plain = values(benchmark, job, folder, files, quote=str)
        with open(os.path.join(folder, "samples.csv"), "w", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(
                [list(p.samplesheet), [fill(str(x), plain) for x in p.samplesheet.values()]])
    facts = {"pairs_used": used, "status": "done", "error": None}
    status = shell(fill(p.command, v), folder, benchmark.env, log, running)
    facts["seconds"] = round(time.monotonic() - started, 1)
    # The reads can be cut again any time, to the same ones
    shutil.rmtree(os.path.join(folder, "reads"), ignore_errors=True)
    if status:
        facts.update(status="failed", error=f"the pipeline failed (exit {status}): {last_lines(log)}")
    else:
        keep([fill(k, v) for k in p.keep], os.path.join(folder, "out"), benchmark.path("kept", job.folder))
        try:
            facts["judged"] = judge(benchmark, job, folder, log, running)
        except Problem as e:
            facts.update(status="failed", error=f"{e}: {last_lines(log)}")
    facts["finished_at"] = now()
    return facts


def run(benchmark, jobs, workers, say=print):
    """Run the jobs that aren't in the database yet, sample by sample. Returns how many failed."""
    con = db.connect(benchmark.path("harness.db"))
    done = {r["id"] for r in con.execute("SELECT id FROM job WHERE status != 'failed'")}
    todo = [j for j in jobs if j.id not in done]
    say(f"{len(jobs)} jobs: {len(jobs) - len(todo)} done before, {len(todo)} to run")
    running, failed, skipped, n = set(), 0, 0, 0
    fetching, stop = {}, threading.Event()
    guard = threading.Lock()

    def one(job):
        with guard:
            lock = fetching.setdefault(job.sample, threading.Lock())
        with lock:
            if stop.is_set():
                return "stopped"
            data.fetch(benchmark, job.sample)
        return "stopped" if stop.is_set() else run_job(benchmark, job, running)

    pool = ThreadPoolExecutor(workers)
    try:
        futures = {pool.submit(one, j): j for j in todo}
        for f in as_completed(futures):
            job, n = futures[f], n + 1
            level = "all reads" if job.pairs is None else f"{job.pairs:,} read pairs"
            settings = benchmark.pipelines[job.pipeline].settings_text(json.loads(job.settings))
            name = f"[{n}/{len(todo)}] {job.pipeline}{settings}, {job.sample}, {level}"
            try:
                facts = f.result()
            except Problem as e:  # such as a failed download: not the pipeline's doing, so not recorded
                failed += 1
                say(f"{name}: {e}")
                continue
            db.record(con, job, job.folder, benchmark.samples[job.sample]["set"] == "held-out", **facts)
            if facts["status"] == "skipped":
                skipped += 1
                continue
            if facts["status"] == "failed":
                failed += 1
                say(f"{name}: FAILED, {facts['error']}")
            else:
                counts = [a[1] for a in facts["judged"]["answers"]]
                text = ", ".join(f"{counts.count(o)} {o.replace('_', ' ')}" for o in db.OUTCOMES)
                verdict = facts["judged"]["measures"].get("assessed", "yes")
                if verdict.startswith("no"):
                    text = "not assessed" + verdict[2:]
                say(f"{name}: {text} ({facts['seconds']:.0f} s)")
    except BaseException:
        stop.set()
        for p in list(running):
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        pool.shutdown(cancel_futures=True)
        raise
    pool.shutdown()
    if skipped:
        say(f"{skipped} skipped: the sample has fewer reads than that")
    return failed


def rejudge(benchmark, jobs, say=print):
    """Judge the results kept of finished jobs again, without running anything."""
    con, n = db.connect(benchmark.path("harness.db")), 0
    done = {r["id"] for r in con.execute("SELECT id FROM job WHERE status = 'done'")}
    for job in jobs:
        if job.id in done:
            folder = benchmark.path("runs", job.folder)
            os.makedirs(folder, exist_ok=True)
            try:
                judged = judge(benchmark, job, folder, os.path.join(folder, "log.txt"), set())
            except Problem as e:
                raise Problem(f"{job.pipeline}, {job.sample}: {e}. See {folder}/log.txt")
            with con:
                for table in ("answer", "measure"):
                    con.execute(f"DELETE FROM {table} WHERE job = ?", [job.id])
                db.put_judged(con, job.id, judged)
            n += 1
    say(f"Judged {n} jobs again")
