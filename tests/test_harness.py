import contextlib
import gzip
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import itertools

from harness import clean, cli, data, db, report, screen
from harness.stats import mean_interval, samples_needed, share_interval, sign_test
from harness.benchmark import Problem, Benchmark

# A pipeline that counts the reads, and a judge that wants to see enough of them
PIPELINE = """#!/bin/sh
mkdir -p "$2"; n=$(($(zcat "$1" | wc -l) / 4)); echo $n > "$2/count.txt"; head -c 1000 /dev/zero > "$2/big.bin"
[ "$n" != 77 ]
"""
JUDGE = """import sys
n, least = int(open(sys.argv[1] + "/count.txt").read()), int(sys.argv[3])
with open(sys.argv[2], "w") as f:
    print("item", "outcome", "detail", sep="\\t", file=f)
    print("a", "right", "", sep="\\t", file=f)
    print("b", "right" if n >= least else "wrong", f"{n} reads", sep="\\t", file=f)
    print("assessed", "measure", "yes" if n > 30 else "no: too few", sep="\\t", file=f)
"""
BENCHMARK = """title = "Toy"
read_pairs = [20, 100, 5000, "all"]
[vars]
py = "%s"
[pipeline.toy]
command = "sh {benchmark}/code/pipe.sh {r1} {out}"
judge = "{py} {benchmark}/judge.py {kept} {judged} {least}"
keep = ["count.txt"]
version = "cat {benchmark}/version"
sweep = {least = [50, 150]}
"""


def fastq(n):
    return "".join(f"@r{i}\nACGT\n+\nIIII\n" for i in range(n)).encode()


class Toy(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = os.path.join(t.name, "benchmark")
        self.web = os.path.join(t.name, "web")
        os.makedirs(self.dir + "/code"), os.makedirs(self.dir + "/mine"), os.makedirs(self.web)
        handler = partial(type("Quiet", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=self.web)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close), self.addCleanup(server.shutdown)
        rows = ["id\tset\tbatch\tr1\tr1_md5\tr2"]
        for name, n in [("s1", 200), ("s2", 300), ("bad", 77)]:
            content = gzip.compress(fastq(n))
            for r in "12":
                self.write(f"{name}_{r}.fastq.gz", content, self.web)
            url = f"http://127.0.0.1:{server.server_port}/{name}"
            rows.append(f"{name}\tdevelopment\t1\t{url}_1.fastq.gz\t{hashlib.md5(content).hexdigest()}\t{url}_2.fastq.gz")
        for r in "12":
            self.write(f"mine/own_{r}.fastq.gz", gzip.compress(fastq(400)))
        rows.append("own\theld-out\t2\tmine/own_1.fastq.gz\t\tmine/own_2.fastq.gz")
        self.write("samples.tsv", "\n".join(rows) + "\n")
        self.write("benchmark.toml", BENCHMARK % sys.executable)
        self.write("code/pipe.sh", PIPELINE), self.write("judge.py", JUDGE), self.write("version", "1")

    def write(self, name, content, folder=None):
        with open(os.path.join(folder or self.dir, name), "wb" if isinstance(content, bytes) else "w") as f:
            f.write(content)

    def harness(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                cli.main(["-C", self.dir, *args])
            except SystemExit as e:
                return e.code, out.getvalue()

    def jobs(self, **k):
        return db.load(db.connect(self.dir + "/harness.db"), **k)

    def test_run(self):
        code, out = self.harness("run")
        self.assertEqual(code, 1, out)  # the pipeline fails on 77 reads
        jobs = self.jobs()
        # s1 and s2 at three levels, bad at two, each with two settings; 5000 is more than any has
        self.assertEqual(len(jobs), 2 * (3 + 3 + 2))
        self.assertEqual({(j["sample"], j["pairs"]) for j in jobs if j["status"] == "failed"}, {("bad", None)})
        self.assertNotIn("own", {j["sample"] for j in jobs})
        self.assertIn("exit 1", next(j["error"] for j in jobs if j["status"] == "failed"))
        # Only what's asked for is kept, and the reads are gone
        folder = next(j["folder"] for j in jobs if j["sample"] == "s1")
        self.assertEqual(os.listdir(f"{self.dir}/kept/{folder}"), ["count.txt"])
        self.assertFalse(os.path.exists(f"{self.dir}/runs/{folder}/reads"))
        # Again: only the failed ones
        self.assertIn(" 2 to run", self.harness("run")[1])

    def test_only_new_versions_run_again(self):
        self.harness("run", "-s", "s1")
        self.assertIn(" 0 to run", self.harness("run", "-s", "s1", "-n", "100")[1])
        out = self.harness("next")[1]
        self.assertIn("--batch 1", out)
        self.assertIn("of 1 without errors", out)
        self.write("version", "2")
        self.assertIn(" 2 to run", self.harness("run", "-s", "s1", "-n", "100")[1])
        self.assertEqual(self.harness("report")[0], 0)
        with open(self.dir + "/report.html") as f:
            self.assertIn("version 1, then 2", f.read())

    def test_changes(self):
        self.harness("run", "-s", "s1", "-n", "all")
        self.assertIn("run 2 times already", self.harness("change", "toy", "Nothing", "-e", "Nothing")[1])
        self.assertIn("already", self.harness("change", "toy", "Nothing", "-e", "Nothing")[0])
        self.write("version", "2")
        self.assertIn("hasn't been run yet", self.harness("change", "toy", "A <b> thing", "-e", "All better")[1])
        self.harness("run", "-s", "s1", "-n", "all"), self.harness("report")
        with open(self.dir + "/report.html") as f:
            page = f.read()
        self.assertIn("A &lt;b&gt; thing", page)
        self.assertIn("(before it was run", page)
        self.write("version", "3")
        self.harness("run", "-s", "s1", "-n", "all"), self.harness("report")
        with open(self.dir + "/report.html") as f:
            page = f.read()
        self.assertLess(page.index("version 2, then 3"), page.index("version 1, then 2"))

    def test_judge_again(self):
        self.harness("run", "-s", "s1", "-n", "all")
        self.write("judge.py", JUDGE.replace('"b", "right"', '"c", "right"'))
        self.assertEqual(self.harness("judge", "-s", "s1", "-n", "all")[0], 0)
        self.assertEqual({tuple(j["answers"]) for j in self.jobs()}, {("a", "c")})

    def test_dilution_is_serial_and_paired(self):
        benchmark = Benchmark(self.dir)
        self.harness("fetch", "-s", "s2")
        files = [data.file_of(benchmark, "s2", c) for c in ("r1", "r2")]
        names = {}
        for pairs in (50, 150):
            new, n = data.dilute(files, pairs, f"{self.dir}/d{pairs}", 1, "s2")
            reads = [data.opened(f).read().split(b"\n")[::4] for f in new]
            self.assertEqual(*reads)
            self.assertEqual(n, len(reads[0]) - 1)
            self.assertLess(abs(n - pairs), 40)
            names[pairs] = set(reads[0])
        self.assertLess(names[50], names[150])
        self.assertIsNone(data.dilute(files, 301, self.dir + "/x", 1, "s2"))

    def test_checksum(self):
        self.write("s1_1.fastq.gz", gzip.compress(fastq(9)), self.web)
        code, out = self.harness("fetch", "-s", "s1")
        self.assertEqual(code, 1)
        self.assertIn("checksum", out)
        self.assertFalse(os.path.exists(f"{self.dir}/data/s1/s1_1.fastq.gz"))

    def add_column(self, name, values):
        with open(self.dir + "/samples.tsv") as f:
            lines = f.read().splitlines()
        self.write("samples.tsv", "".join(f"{x}\t{v}\n" for x, v in zip(lines, [name, *values])))

    def test_columns_in_commands(self):
        self.add_column("species", ["E. coli; 'x'", "", "", ""])
        toml = (BENCHMARK % sys.executable).replace("{r1} {out}\"", "{r1} {out} && printf %s {species} > {out}/species.txt\"")
        toml = toml.replace('["count.txt"]', '["*.txt"]')
        self.write("benchmark.toml", toml + 'samplesheet = {id = "{id}", name = "{species}", r1 = "{r1}"}\n')
        self.assertEqual(self.harness("run", "-s", "s1", "-s", "s2", "-n", "all")[0], 0)
        for job in self.jobs():
            expected = "E. coli; 'x'" if job["sample"] == "s1" else ""
            with open(f"{self.dir}/kept/{job['folder']}/species.txt") as f:
                self.assertEqual(f.read(), expected)
            with open(f"{self.dir}/runs/{job['folder']}/samples.csv") as f:
                self.assertEqual(f.read().splitlines()[1], f"{job['sample']},{expected},{self.dir}/data/{job['sample']}/{job['sample']}_1.fastq.gz")

    def test_first_pairs(self):
        self.add_column("first_pairs", ["50", "1000", "", ""])
        with open(self.dir + "/samples.tsv") as f:
            text = f.read()
        wrong = hashlib.md5(gzip.compress(fastq(200))).hexdigest()
        self.assertIn("checksum", self.harness("fetch", "-s", "s1")[1])
        self.assertEqual(os.listdir(self.dir + "/data/s1"), [])
        self.assertIn(wrong, text)
        self.write("samples.tsv", text.replace(wrong, hashlib.md5(fastq(50)).hexdigest(), 1))
        self.assertEqual(self.harness("fetch", "-s", "s1")[0], 0)
        benchmark = Benchmark(self.dir)
        for column in ("r1", "r2"):
            with data.opened(data.file_of(benchmark, "s1", column)) as f:
                self.assertEqual(f.read(), fastq(50))
        data.download_first(benchmark.samples["s2"]["r1"], self.dir + "/x.gz", 1000)  # it has fewer
        self.assertEqual(data.count_reads(self.dir + "/x.gz"), 300)
        self.write("samples.tsv", text.replace("\t50\n", "\tmany\n"))
        self.assertIn("first_pairs", str(self.harness("plan")[0]))

    def test_clean(self):
        self.harness("run", "-n", "100", "-n", "all")
        benchmark = Benchmark(self.dir)
        groups = {g: paths for g, _, _, _, paths in clean.plan(benchmark)}
        samples = lambda paths: {os.path.basename(p).split("-")[0] for p in paths}
        self.assertIn("s2", samples(groups["runs"]))
        self.assertIn("bad", samples(groups["look"]))
        self.assertEqual(groups["data"], [])  # 20 and 5000 pairs haven't been run
        self.assertEqual(len(groups["only"]), 3 + 2)  # r2 has no checksum; and the user's own
        # A note is what lets go of a run to look into
        self.write("notes.tsv", "bad\tBroken on purpose\n")
        self.assertIn("bad", samples({g: p for g, _, _, _, p in clean.plan(benchmark)}["runs"]))
        # Nothing goes without an answer, and never the user's own files
        self.assertIn("Nothing deleted", self.harness("clean")[1])
        self.assertIn("Deleted", self.harness("clean", "--delete", "runs", "--delete", "needed")[1])
        self.assertTrue(os.path.exists(self.dir + "/mine/own_1.fastq.gz"))
        for path in (self.dir + "/mine/own_1.fastq.gz", self.dir + "/runs/../samples.tsv", self.dir + "/runs"):
            with self.assertRaises(Problem):
                clean.delete(benchmark, [path])
        # The results are still there
        self.assertEqual(self.harness("report")[0], 0)
        self.assertEqual(self.harness("judge", "-n", "100", "-s", "s1")[0], 0)

    def test_levels_of_one_pipeline(self):
        self.write("benchmark.toml", BENCHMARK % sys.executable + "read_pairs = [20]\n")
        self.assertEqual({j.pairs for j in Benchmark(self.dir).jobs()}, {20})

    def test_report_of_several_settings(self):
        single = """[pipeline.other]
command = "sh {study}/code/pipe.sh {r1} {out}"
judge = "{py} {study}/judge.py {kept} {judged} 50"
keep = ["count.txt"]
version = "echo 1"
"""
        single = single.replace("{study}", "{benchmark}") if "{benchmark}" in BENCHMARK else single
        self.write("benchmark.toml", BENCHMARK % sys.executable + single)
        self.harness("run", "-s", "s1")
        self.assertEqual(self.harness("report")[0], 0)
        with open(self.dir + "/report.html") as f:
            page = f.read()
        self.assertIn("Other settings: toy", page)
        self.assertNotIn("Do they agree", page)  # there is only one other pipeline

    def perturbed(self, changes='perturb = {least = [50, 250], other = [2]}'):
        self.write("benchmark.toml", (BENCHMARK % sys.executable).replace("{judged} {least}", "{judged} {least} {other}").replace(
            "sweep = {least = [50, 150]}", "settings = {least = 150, other = 1}\n" + changes))

    def test_one_setting_at_a_time(self):
        self.perturbed()
        jobs = Benchmark(self.dir).jobs(["s1"], levels=[100])
        self.assertEqual([json.loads(j.settings) for j in jobs], [{"least": a, "other": b} for a, b in [(150, 1), (50, 1), (250, 1), (150, 2)]])
        out = self.harness("run", "-s", "s1", "-s", "s2", "-n", "100", "-n", "all")[1]
        self.assertIn("toy, defaults, s1", out)
        self.assertIn("toy, least 50, s1", out)
        self.assertEqual(self.harness("report")[0], 0)
        with open(self.dir + "/report.html") as f:
            page = f.read()
        self.assertIn("Which settings matter? toy", page)
        self.assertIn("Changed no answers or measures: other.", page)
        self.assertNotIn("Other settings", page)
        benchmark = Benchmark(self.dir)
        (first, rows), (last, _) = report.sensitivity(benchmark, "toy", report.arms(self.jobs()))
        self.assertEqual((first, last), ("least", "other"))
        # With 50, 100 pairs are enough for both samples; with 250, all 200 of s1 no longer are
        self.assertEqual([(r["value"], r["pairs"], len(r["changes"]), r["better"], r["errors"]) for r in rows],
                         [(50, 100, 2, 2, -2), (50, None, 0, 0, 0), (250, 100, 0, 0, 0), (250, None, 1, 0, 1)])
        # A new version is only compared with itself
        self.write("version", "2")
        self.harness("run", "-s", "s1", "-n", "all")
        found = dict(report.sensitivity(benchmark, "toy", report.arms(self.jobs())))
        self.assertEqual({r["n"] for rows in found.values() for r in rows}, {1})
        self.assertEqual(self.harness("report")[0], 0)
        self.assertEqual(self.harness("next")[0], 0)

    def test_one_setting_at_a_time_mistakes(self):
        for changes, message in [("perturb = {most = [1]}", "usual value"), ("perturb = {least = 5}", "list"),
                                 ("perturb = {least = [5]}\nsweep = {other = [1]}", "not both")]:
            self.perturbed(changes)
            self.assertIn(message, str(self.harness("plan")[0]))

    def screened(self, settings, rule, version="1"):
        """A pipeline that only writes down its settings, and a judge with `rule`: which answers come out how."""
        self.write("version", version)
        self.write("rule.py", "import json, sys\ns = json.load(open(sys.argv[1] + '/settings.json'))\n"
                   "rows = [('a', 'right')]\n" + rule + "\nwith open(sys.argv[2], 'w') as f:\n    print('item', 'outcome', 'detail', sep='\\t', file=f)\n"
                   "    for r in rows:\n        print(*r, *[''] * (3 - len(r)), sep='\\t', file=f)\n")
        names = list(dict.fromkeys(settings["settings"] | settings.get("screen", {})))
        command = "mkdir -p {out} && printf '{%s}' > {out}/settings.json" % ", ".join(f'\\"{k}\\": {{{k}}}' for k in names)
        table = lambda d: "{" + ", ".join(f"{k} = {json.dumps(v)}" for k, v in d.items()) + "}"
        self.write("benchmark.toml", f"""read_pairs = ["all"]
[pipeline.toy]
command = "{command}"
judge = "{sys.executable} {{benchmark}}/rule.py {{kept}} {{judged}}"
keep = ["settings.json"]
version = "cat {{benchmark}}/version"
""" + "".join(f"{k} = {table(v)}\n" for k, v in settings.items()))

    def page(self):
        self.assertEqual(self.harness("report")[0], 0)
        with open(self.dir + "/report.html") as f:
            return f.read()

    # An answer goes wrong if distance and depth are both high, but not with only one of them
    USUAL = dict(quality=1, cap=1, distance=1, share=1, fixed=1, strand=1, depth=1)
    RULE = ("rows.append(('b', 'wrong' if s['distance'] == 2 and s['depth'] == 2 else 'right'))\n"
            "rows += [('c', 'extra')] * (s['share'] == 1)\nrows.append(('covered', 'measure', str(90 + s['cap'])))")

    def test_settings_that_matter_together(self):
        # One at a time, neither seems to do anything
        self.screened({"settings": self.USUAL, "perturb": {k: [2] for k in self.USUAL}}, self.RULE)
        self.harness("run", "-s", "s1", "-s", "s2")
        page = self.page()
        self.assertIn("Changed no answers or measures: depth, distance, fixed, quality, strand.", page)
        # The screening design finds them
        os.remove(self.dir + "/harness.db")
        self.screened({"settings": self.USUAL, "screen": {k: [1, 2] for k in self.USUAL}}, self.RULE)
        out = self.harness("plan", "-s", "s1", "-s", "s2")[1]
        self.assertIn("32 jobs", out)
        self.assertIn("quality × share or distance × depth or fixed × strand", out)
        self.assertIn("toy, quality 1, cap 1, distance 1, share 1, fixed 1, strand 1, depth 1, s1", self.harness("run", "-s", "s1", "-s", "s2")[1])
        found = report.together(Benchmark(self.dir), "toy", report.arms(self.jobs()))
        numbers = {g[0][0]: by[None] for g, by in found["settings"]}
        self.assertEqual({k: (r["better"], r["worse"], r["errors"], r["samples"]) for k, r in numbers.items() if r["answers"]},
                         {"share": (2, 0, -2, 2), "distance": (0, 1, 1, 2), "depth": (0, 1, 1, 2)})
        self.assertEqual({k: r["measures"] for k, r in numbers.items() if r["measures"]}, {"cap": {"covered": 1}})
        # Of the three pairs that can't be told apart, the right one comes first, though it isn't the first in the design
        strongest = [(g, by[None]) for g, by in found["pairs"] if by[None]["answers"]]
        self.assertEqual(len(strongest), 1)
        self.assertEqual(strongest[0][0][0], ("distance", "depth"))
        self.assertEqual(set(strongest[0][0]), {("distance", "depth"), ("quality", "share"), ("fixed", "strand")})
        self.assertEqual((strongest[0][1]["worse"], strongest[0][1]["errors"], strongest[0][1]["samples"]), (1, 1, 2))
        page, out = self.page(), self.harness("report")[1]
        self.assertIn("Which settings matter together? toy", page)
        self.assertIn("What it can't tell apart", page)
        self.assertIn("<td>distance × depth</td><td class=num>4 right, 1 error</td><td class=num>4 right, 1 error</td><td class=num>4 right, 1 error</td><td class=num>2 right, 3 errors</td>", page)
        self.assertIn("b of s1, b of s2.", page)
        self.assertNotIn("How much is found?", page)  # there is nothing but the design
        self.assertIn("answers together: distance × depth or", out)
        self.assertEqual(self.harness("next")[0], 0)

    def test_two_pairs_that_matter(self):
        # The likeliest of each three is told by the answers that it changes, not by what else its settings do
        self.screened({"settings": self.USUAL, "screen": {k: [1, 2] for k in self.USUAL}},
                      self.RULE + "\nrows += [('z', 'extra')] * (s['strand'] == 2 and s['quality'] == 2)")
        self.harness("run", "-s", "s1")
        found = report.together(Benchmark(self.dir), "toy", report.arms(self.jobs()))
        self.assertEqual({g[0] for g, by in found["pairs"] if by[None]["answers"]}, {("distance", "depth"), ("quality", "strand")})

    def test_screen_of_a_few_settings(self):
        # With five settings every pair can be told apart
        few = {k: [1, 2] for k in ["distance", "share", "fixed", "cap", "depth"]}
        self.screened({"settings": self.USUAL, "screen": few}, self.RULE)
        self.harness("run", "-s", "s1")
        found = report.together(Benchmark(self.dir), "toy", report.arms(self.jobs()))
        self.assertEqual([g for g, by in found["pairs"] if by[None]["answers"]], [[("distance", "depth")]])
        self.assertIn("every pair can be told from the others", self.page())
        self.assertNotIn("told apart", self.harness("plan")[1])
        # A new version with only some of its runs done doesn't hide the last complete one
        self.screened({"settings": self.USUAL, "screen": few}, self.RULE + "\nif s['cap'] == 2: sys.exit('no')", version="2")
        self.assertEqual(self.harness("run", "-s", "s2")[0], 1)
        con = db.connect(self.dir + "/harness.db")
        with con:
            con.execute("DELETE FROM job WHERE status = 'failed'")
        found = report.together(Benchmark(self.dir), "toy", report.arms(self.jobs()))
        self.assertEqual((found["left_out"], [len(x) for x in found["levels"].values()]), (0, [1]))
        with con:
            con.execute("DELETE FROM job WHERE version = '1'")
        self.assertIn("Left out", self.page())
        # Failed runs count as nothing found, but not as errors
        self.assertEqual(self.harness("run", "-s", "s2")[0], 1)
        found = report.together(Benchmark(self.dir), "toy", report.arms(self.jobs()))
        cap = next(by[None] for g, by in found["settings"] if g == [("cap",)])
        self.assertEqual(cap["measures"], {"assessed": -1})
        self.assertGreater(cap["worse"], 1)

    def test_screen_mistakes(self):
        for changes, message in [({"screen": {"cap": [1, 2]}}, "2 to 8 settings, not 1"), ({"screen": {"cap": [1, 2], "depth": [1]}}, "low and a high value for depth"),
                                 ({"screen": {"cap": [1, 2], "depth": [3, 3]}}, "low and a high value for depth"),
                                 ({"screen": {f"s{i}": [1, 2] for i in range(9)}}, "not 9"),
                                 ({"screen": {"cap": [1, 2], "depth": [1, 2]}, "perturb": {"cap": [3]}}, "perturb or screen, not both")]:
            self.screened({"settings": self.USUAL, **changes}, self.RULE)
            self.assertIn(message, str(self.harness("plan")[0]))

    def test_held_out(self):
        self.harness("run", "--held-out", "-n", "all")
        self.assertEqual(self.jobs(), [])
        self.assertEqual({j["sample"] for j in self.jobs(held_out=True)}, {"own"})
        self.assertIn("no results", self.harness("report")[1])

    def test_mistakes(self):
        for old, new, message in [("keep =", "kep =", "unknown setting kep"), ("{least}\"", "{most}\"", "{most}"),
                                  ("version =", "# version =", "needs a source")]:
            self.write("benchmark.toml", (BENCHMARK % sys.executable).replace(old, new))
            self.assertIn(message, str(self.harness("run", "-s", "s1")))

    def test_git_version(self):
        repo = self.dir + "/code"
        git = lambda *a: subprocess.run(["git", "-C", repo, "-c", "user.name=x", "-c", "user.email=x@example.com", *a], check=True, capture_output=True)
        git("init"), git("add", "."), git("commit", "-m", "x")
        self.write("benchmark.toml", (BENCHMARK % sys.executable).replace('version = "cat {benchmark}/version"', 'source = "{benchmark}/code"'))
        version = lambda: (lambda s: s.version(s.pipelines["toy"]))(Benchmark(self.dir))
        first = version()
        self.assertEqual(first, git("rev-parse", "HEAD:").stdout.decode()[:10])
        self.write("code/new.txt", "1")
        second = version()
        self.write("code/new.txt", "2")
        third = version()
        self.assertEqual(len({first, second, third}), 3)
        self.assertIn("?? new.txt", git("status", "--short").stdout.decode())  # the repository is left as it was
        git("add", "."), git("commit", "-m", "y")
        self.assertEqual(version(), third)  # committing makes no new version
        os.mkdir(repo + "/sub")
        self.write("code/sub/x", "1")
        self.write("benchmark.toml", (BENCHMARK % sys.executable).replace('version = "cat {benchmark}/version"', 'source = "{benchmark}/code/sub"'))
        sub = version()
        git("add", "."), git("commit", "-m", "z")
        self.assertEqual((sub, sub), (version(), git("rev-parse", "HEAD:sub").stdout.decode()[:10]))
        with open(self.dir + "/benchmark.toml") as f:
            toml = f.read()
        self.write("benchmark.toml", toml + 'ignore = ["*.md", "test"]\n')
        os.makedirs(repo + "/sub/test/data")
        self.write("code/sub/README.md", "1"), self.write("code/sub/test/data/x", "1")
        self.assertEqual(version(), sub)
        self.write("code/sub/x", "2")
        self.assertNotEqual(version(), sub)


class Screen(unittest.TestCase):
    def test_designs(self):
        for n in range(2, screen.MOST + 1):
            names = "abcdefgh"[:n]
            design = screen.runs(names)
            self.assertEqual(len(design), min(16, 2**n))
            self.assertEqual(len({tuple(r.values()) for r in design}), len(design))
            column = lambda *settings: [(-1) ** sum(not r[k] for k in settings) for r in design]
            product = lambda a, b: sum(x * y for x, y in zip(a, b))
            singles = [column(k) for k in names]
            groups = screen.pairs(names)
            self.assertEqual(sorted(p for g in groups for p in g), list(itertools.combinations(names, 2)))
            # Each setting is high in half of the runs, and can be told from every other and from every pair
            for i, a in enumerate(singles):
                self.assertEqual(sum(a), 0)
                self.assertFalse(any(product(a, b) for b in singles[:i]))
                self.assertFalse(any(product(a, column(*p)) for g in groups for p in g))
            # Pairs come out the same if they are in one group, and can be told apart if they aren't
            for g, h in itertools.product(groups, groups):
                for p, q in itertools.product(g, h):
                    self.assertEqual(product(column(*p), column(*q)), len(design) if g == h else 0)
            self.assertEqual(max(map(len, groups)), 1 if n <= 5 else n // 2)

    def test_effect(self):
        design = screen.runs("ab")
        values = [10 + 4 * r["a"] + 2 * (r["a"] and r["b"]) for r in design]
        self.assertEqual([screen.effect(design, k, values) for k in ("a", "b", "ab")], [5, 1, 1])


class Stats(unittest.TestCase):
    def test_clopper_pearson(self):  # against R's binom.test
        for k, n, low, high in [(9, 10, 0.5550, 0.9975), (0, 10, 0, 0.3085), (10, 10, 0.6915, 1), (15, 23, 0.4273, 0.8362)]:
            got = share_interval(k, n)
            self.assertAlmostEqual(got[0], low, 3)
            self.assertAlmostEqual(got[1], high, 3)

    def test_mean(self):
        self.assertIsNone(mean_interval([1, 0, 1, 1]))
        self.assertIsNone(mean_interval([0] * 10))
        low, high = mean_interval([0, 1] * 10)
        self.assertTrue(0.2 < low < 0.35 and 0.65 < high < 0.8)

    def test_sign_test(self):
        self.assertAlmostEqual(sign_test(8, 0), 2 / 2**8)
        self.assertAlmostEqual(sign_test(0, 8), 2 / 2**8)
        self.assertEqual((sign_test(3, 3), sign_test(0, 0)), (1, 1))

    def test_within_samples(self):
        job = lambda s, *outcomes: {"sample": s, "pairs": None, "status": "done", "measures": {}, "answers": {str(i): (o, "") for i, o in enumerate(outcomes)}}
        text = report.within_samples([job(s, "right", "extra") for s in "abcdef"] + [job("g", "right")], [job(s, "right") for s in "abcdef"] + [job("g", "right"), job("h", "wrong")])
        self.assertIn("0.031", text)  # 6 better, 0 worse, 1 the same; h isn't in both

    def test_answer_changes(self):
        job = lambda assessed="yes", **answers: {"status": "done", "measures": {"assessed": assessed}, "answers": {i: (o, "") for i, o in answers.items()}}
        a = job(a="right", b="no_call", c="wrong", d="extra", e="right")
        self.assertEqual({i: better for i, _, _, better in report.answer_changes(a, job(a="no_call", b="wrong", c="right", e="right", f="extra"))},
                         {"a": False, "b": False, "c": True, "d": True, "f": False})
        # Not assessed: nothing is told, right or wrong
        self.assertEqual({i: better for i, _, _, better in report.answer_changes(a, job("no: too few", a="right"))},
                         {"a": False, "c": True, "d": True, "e": False})

    def test_samples_needed(self):
        n = samples_needed(0.8, 0.1)
        width = lambda n: (lambda i: i[1] - i[0])(share_interval(round(0.8 * n), n))
        self.assertTrue(55 < n < 85 and width(n) <= 0.2)
        self.assertGreater(samples_needed(0.8, 0.05), 3 * n)
        self.assertIsNone(samples_needed(0.5, 0.001))

    def test_growth_is_in_the_order_of_the_list(self):
        job = lambda s, outcome: {"sample": s, "status": "done", "answers": {"a": (outcome, "")}, "measures": {}}
        benchmark = type("B", (), {"samples": dict.fromkeys("abcdefg")})
        g = report.growth(benchmark, [job(s, "right" if s < "f" else "wrong") for s in "gfedcba"])
        self.assertEqual({n: (s["clean"], s["n"]) for n, s in g.items()}, {5: (5, 5), 7: (5, 7)})

    def test_not_assessed_counts_as_nothing_found(self):
        job = lambda n, **m: {"status": "done", "answers": {"a": ("right", "")}, "measures": m}
        s = report.summarize([job(1), job(2, assessed="no: too few")])
        self.assertEqual((s["found"], s["clean"], s["assessed"], s["n"]), (0.5, 1, 1, 2))


if __name__ == "__main__":
    unittest.main()
