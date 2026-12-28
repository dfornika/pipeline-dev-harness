"""The harness command."""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from . import clean, data, db, report, run
from .benchmark import Problem, Benchmark


def level(text):
    return None if text == "all" else int(text)


def jobs_of(benchmark, a):
    names = a.sample or None
    if getattr(a, "batch", None):
        names = [i for i, r in benchmark.samples.items() if r.get("batch") in a.batch and (not names or i in names)]
        if not names:
            raise Problem(f"No samples in batch {', '.join(a.batch)}")
    return benchmark.jobs(names, a.pipeline, a.pairs, a.held_out)


def cmd_plan(benchmark, a):
    jobs = jobs_of(benchmark, a)
    con = db.connect(benchmark.path("harness.db"))
    status = dict(con.execute("SELECT id, status FROM job").fetchall())
    seconds = dict(con.execute("SELECT pipeline, avg(seconds) FROM job WHERE status = 'done' GROUP BY pipeline").fetchall())
    here = sum(not data.missing(benchmark, s) for s in benchmark.samples)
    held = sum(r["set"] == "held-out" for r in benchmark.samples.values())
    print(f"{benchmark.title}\n{len(benchmark.samples)} samples, {held} of them held out; the files of {here} are here")
    for p in dict.fromkeys(j.pipeline for j in jobs):
        mine = [j for j in jobs if j.pipeline == p]
        done, failed = (sum(status.get(j.id) in s for j in mine) for s in (("done", "skipped"), ("failed",)))
        left = len(mine) - done
        time = f", about {left * seconds[p] / 60:.0f} minutes one at a time" if left and p in seconds else ""
        print(f"  {p} (version {mine[0].version}): {len(mine)} jobs, {done} done, {failed} failed{time}")


def cmd_fetch(benchmark, a):
    samples = list(dict.fromkeys(j.sample for j in jobs_of(benchmark, a)))
    failed = 0
    with ThreadPoolExecutor(a.jobs) as pool:
        for sample, f in [(s, pool.submit(data.fetch, benchmark, s)) for s in samples]:
            try:
                print(f"  {sample}: {'downloaded' if f.result() else 'there already'}", flush=True)
            except Problem as e:
                failed += 1
                print(f"  {sample}: {e}", flush=True)
    return failed


def cmd_run(benchmark, a):
    return run.run(benchmark, jobs_of(benchmark, a), a.jobs, lambda text: print(text, flush=True))


def cmd_judge(benchmark, a):
    run.rejudge(benchmark, jobs_of(benchmark, a))


def cmd_report(benchmark, a):
    report.write(benchmark, a.output or benchmark.path("report.html"), a.held_out)


def cmd_clean(benchmark, a):
    def ask(question):
        if not sys.stdin.isatty():
            print(question + "(no answer: not deleted; use --delete)")
            return False
        return input(question).strip().lower() in ("y", "yes")
    clean.clean(benchmark, a.delete, ask)


def main(argv=None):
    p = argparse.ArgumentParser(prog="harness", description="Find out how well a pipeline does, and whether a change makes it better.")
    p.add_argument("-C", "--benchmark", default=".", help="folder with the benchmark.toml (default: this one)")
    sub = p.add_subparsers(dest="command", required=True)
    for name, f, text in [("plan", cmd_plan, "what there is to run"), ("fetch", cmd_fetch, "download samples"),
                          ("run", cmd_run, "run what hasn't been run yet, downloading samples as needed"),
                          ("judge", cmd_judge, "judge the results kept again, after a change to the judge"),
                          ("report", cmd_report, "write report.html"), ("clean", cmd_clean, "see what can be deleted, and delete it")]:
        c = sub.add_parser(name, help=text, description=text[0].upper() + text[1:] + ".")
        c.set_defaults(f=f)
        if name in ("plan", "fetch", "run", "judge"):
            c.add_argument("-s", "--sample", action="append", help="only this sample (repeatable)")
            c.add_argument("-b", "--batch", action="append", help="only the samples of this batch (repeatable)")
            c.add_argument("-p", "--pipeline", action="append", help="only this pipeline (repeatable)")
            c.add_argument("-n", "--pairs", action="append", type=level, metavar="N", help="this number of read pairs, or all, instead of benchmark.toml's (repeatable)")
        if name in ("fetch", "run"):
            c.add_argument("-j", "--jobs", type=int, default=2, help="how many at a time (default: 2)")
        if name != "clean":
            c.add_argument("--held-out", action="store_true", help="the held-out samples, instead of those for development")
        if name == "report":
            c.add_argument("-o", "--output")
        if name == "clean":
            c.add_argument("--delete", action="append", default=[], choices=["runs", "data", "look", "needed", "unknown"],
                           help="delete this group without asking (repeatable)")
    a = p.parse_args(argv)
    try:
        sys.exit(1 if a.f(Benchmark(a.benchmark), a) else 0)
    except Problem as e:
        sys.exit(f"harness: {e}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run it again to go on with the rest.")


if __name__ == "__main__":
    main()
