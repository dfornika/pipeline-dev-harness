"""harness.db: what was run, and what came out."""
import json
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS job (
  id TEXT PRIMARY KEY, pipeline TEXT, version TEXT, sample TEXT,
  pairs INTEGER,            -- read pairs asked for; NULL = all
  pairs_used INTEGER, settings TEXT, held_out INTEGER,
  status TEXT,              -- done; failed: the pipeline or the judge stopped with an error;
                            -- skipped: the sample has fewer reads than asked for
  error TEXT, seconds REAL, finished_at TEXT, folder TEXT);
CREATE TABLE IF NOT EXISTS answer (
  job TEXT REFERENCES job(id), item TEXT,
  outcome TEXT,             -- right, wrong, extra, or no_call: the pipeline said it couldn't tell
  detail TEXT);
CREATE INDEX IF NOT EXISTS answer_job ON answer(job);
CREATE TABLE IF NOT EXISTS measure (
  job TEXT REFERENCES job(id), name TEXT, value TEXT, PRIMARY KEY (job, name));
"""
OUTCOMES = ("right", "wrong", "extra", "no_call")


def connect(path):
    db = sqlite3.connect(path, timeout=60)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def record(db, job, folder, held_out, **facts):
    """Record a job, and what the judge made of it, all or nothing."""
    judged = facts.pop("judged", None) or {"answers": [], "measures": {}}
    row = {"id": job.id, "pipeline": job.pipeline, "version": job.version, "sample": job.sample, "pairs": job.pairs,
           "settings": job.settings, "held_out": int(held_out), "folder": folder, **facts}
    with db:
        for table in ("answer", "measure"):
            db.execute(f"DELETE FROM {table} WHERE job = ?", [job.id])
        db.execute(f"INSERT OR REPLACE INTO job ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))
        put_judged(db, job.id, judged)


def put_judged(db, job_id, judged):
    db.executemany("INSERT INTO answer VALUES (?, ?, ?, ?)", [[job_id, *a] for a in judged["answers"]])
    db.executemany("INSERT INTO measure VALUES (?, ?, ?)", [[job_id, k, v] for k, v in judged["measures"].items()])


def load(db, held_out=False):
    """Every job as a dict, with its answers {item: (outcome, detail)} and measures."""
    jobs = {r["id"]: {**dict(r), "settings": json.loads(r["settings"]), "answers": {}, "measures": {}}
            for r in db.execute("SELECT * FROM job WHERE held_out = ? AND status != 'skipped' ORDER BY finished_at, id", [int(held_out)])}
    for r in db.execute("SELECT * FROM answer ORDER BY rowid"):
        if r["job"] in jobs:
            jobs[r["job"]]["answers"][r["item"]] = (r["outcome"], r["detail"])
    for r in db.execute("SELECT * FROM measure"):
        if r["job"] in jobs:
            jobs[r["job"]]["measures"][r["name"]] = r["value"]
    return list(jobs.values())
