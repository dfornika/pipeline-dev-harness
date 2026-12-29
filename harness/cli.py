"""The harness command."""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from . import changes, clean, data, db, report, run, screen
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
        mixed = [g for g in screen.pairs(list(benchmark.pipelines[p].screen)) if len(g) > 1]
        if mixed:
            print("    Settings that matter together can't be told apart in each of these:")
            print("".join(f"      {screen.names_of(g)}\n" for g in mixed), end="")


def cmd_next(benchmark, a):
    """How sure the results are, and what to run to be more so."""
    results = db.load(db.connect(benchmark.path("harness.db")))
    todo = {}
    done = {r[0] for r in db.connect(benchmark.path("harness.db")).execute("SELECT id FROM job WHERE status != 'failed'")}
    for j in benchmark.jobs():
        if j.id not in done:
            todo.setdefault(j.sample, []).append(j)
    arms = {k: v for k, v in report.arms(results).items() if k[0] not in report.exploring(benchmark)}
    names = report.arm_names(arms)
    for k, versions in arms.items():
        jobs = list(versions.values())[-1]
        top = max((j["pairs"] for j in jobs), key=report.level_key)
        print(f"{names[k]}, {report.level_name(top)} read pairs: {report.outlook(benchmark, report.summarize([j for j in jobs if j['pairs'] == top]))}")
    if not todo:
        held = sum(r["set"] == "held-out" for r in benchmark.samples.values())
        print(f"Every sample for development has been run. For more, add samples to the list. {held} are held out, for when the pipeline is finished.")
        return
    first = next(iter(todo))
    batch = benchmark.samples[first].get("batch")
    group = [s for s in todo if batch and benchmark.samples[s].get("batch") == batch] or list(todo)[:5]
    jobs = [j for s in group for j in todo[s]]
    here = sum(not data.missing(benchmark, s) for s in group)
    print(f"{len(todo)} samples have runs to do. Next: {len(group)} samples, {len(jobs)} runs; the files of {here} are here\n  harness run "
          + (f"--batch {batch}" if batch else " ".join(f"--sample {s}" for s in group)))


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


def cmd_change(benchmark, a):
    version, runs = changes.add(benchmark, a.name, a.change, a.expect)
    print(f"Noted for version {version} of {a.name}" + (f", which has been run {runs} times already" if runs else ", which hasn't been run yet"))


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
                          ("next", cmd_next, "how sure the results are, and what to run to be surer"),
                          ("run", cmd_run, "run what hasn't been run yet, downloading samples as needed"),
                          ("change", cmd_change, "note what is new in a pipeline and what you expect of it, before running it"),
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
        if name == "change":
            c.add_argument("name", metavar="PIPELINE")
            c.add_argument("change", help="what is new")
            c.add_argument("-e", "--expect", required=True, help="what you expect to see")
        if name not in ("clean", "change", "next"):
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
