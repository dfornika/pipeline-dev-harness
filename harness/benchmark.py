"""A benchmark: benchmark.toml, the samples, and the jobs to run."""
import csv
import hashlib
import itertools
import json
import os
import re
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass, field

from . import screen


class Problem(Exception):
    """Something the user has to put right."""


@dataclass
class Pipeline:
    name: str
    command: str
    judge: str
    samplesheet: dict = field(default_factory=dict)
    keep: list = field(default_factory=list)
    source: str = None
    version: str = None
    ignore: list = field(default_factory=list)  # files that don't make another version
    settings: dict = field(default_factory=dict)
    sweep: dict = field(default_factory=dict)
    perturb: dict = field(default_factory=dict)  # other values of settings, to try one at a time
    screen: dict = field(default_factory=dict)  # a low and a high value of settings, to find those that matter together
    read_pairs: list = None  # instead of the benchmark's


    def combinations(self):
        """The settings of each run on a sample: every combination of the sweep, the settings
        as they are and then with one at a time changed, or those of the screening design."""
        if self.perturb:
            return [self.settings] + [{**self.settings, k: v} for k, values in self.perturb.items() for v in values]
        if self.screen:
            return [{**self.settings, **{k: self.screen[k][high] for k, high in run.items()}} for run in screen.runs(list(self.screen))]
        return [{**self.settings, **dict(zip(self.sweep, values))} for values in itertools.product(*self.sweep.values())]

    def settings_text(self, settings):
        """The settings of a run; of a pipeline with `perturb`, only what was changed, and
        with `screen`, only what is screened."""
        if self.perturb:
            settings = {k: v for k, v in settings.items() if k not in self.settings or v != self.settings[k]}
            if not settings:
                return ", defaults"
        if self.screen:
            settings = {k: settings[k] for k in self.screen}
        return "".join(f", {k} {v}" for k, v in settings.items())


@dataclass(frozen=True)
class Job:
    pipeline: str
    version: str
    sample: str
    pairs: int | None      # read pairs to cut the sample down to; None = all
    settings: str          # JSON of the pipeline's settings, sorted

    @property
    def id(self):
        text = json.dumps([self.pipeline, self.version, self.sample, self.pairs, self.settings])
        return hashlib.sha256(text.encode()).hexdigest()[:12]

    @property
    def folder(self):
        level = "all" if self.pairs is None else str(self.pairs)
        return os.path.join(self.pipeline, f"{self.sample}-{level}-{self.id}")


def merge(a, b):
    """`a` with the settings of `b` over it."""
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def fill(text, values):
    """`text` with each {name} filled in."""
    def value(m):
        if m.group(1) not in values:
            raise Problem(f"{{{m.group(1)}}} in the settings isn't known. Known: {', '.join(sorted(values))}")
        return str(values[m.group(1)])
    return re.sub(r"\{(\w+)\}", value, text)


class Benchmark:
    def __init__(self, folder):
        self.folder = os.path.abspath(folder)
        path = self.path("benchmark.toml")
        if not os.path.exists(path):
            raise Problem(f"There is no benchmark.toml in {self.folder}")
        settings = {}
        for name in ("benchmark.toml", "local.toml"):  # local.toml: this computer's, not in git
            if os.path.exists(self.path(name)):
                with open(self.path(name), "rb") as f:
                    try:
                        settings = merge(settings, tomllib.load(f))
                    except tomllib.TOMLDecodeError as e:
                        raise Problem(f"{name}: {e}")
        self.title = settings.get("title", os.path.basename(self.folder))
        self.vars = {k: os.path.expanduser(str(v)) for k, v in settings.get("vars", {}).items()}
        self.vars["benchmark"] = self.folder
        self.env = {k: os.path.expandvars(os.path.expanduser(str(v))) for k, v in settings.get("env", {}).items()}
        self.files = settings.get("files", ["r1", "r2"])
        self.levels = settings.get("read_pairs", ["all"])
        self.seed = settings.get("seed", 1)
        self.margin = settings.get("margin", 0.1)
        self.samples = self.read_samples(settings.get("samples", "samples.tsv"))
        self.pipelines = {}
        for name, p in settings.get("pipeline", {}).items():
            unknown = set(p) - set(Pipeline.__dataclass_fields__)
            missing = {"command", "judge"} - set(p)
            if unknown or missing:
                raise Problem(f"pipeline.{name}: " + "; ".join(
                    [f"unknown setting {u}" for u in sorted(unknown)] + [f"{m} is missing" for m in sorted(missing)]))
            self.pipelines[name] = Pipeline(name=name, **p)
            used = [x for x in ("sweep", "perturb", "screen") if p.get(x)]
            if len(used) > 1:
                raise Problem(f"pipeline.{name}: use {' or '.join(used)}, not both")
            if p.get("screen"):
                if not 2 <= len(p["screen"]) <= screen.MOST:
                    raise Problem(f"pipeline.{name}: screen takes 2 to {screen.MOST} settings, not {len(p['screen'])}")
                for k, v in p["screen"].items():
                    if not isinstance(v, list) or len(v) != 2 or v[0] == v[1]:
                        raise Problem(f"pipeline.{name}: screen needs a low and a high value for {k}, such as [10, 40]")
            if p.get("perturb"):
                for k, v in p["perturb"].items():
                    if k not in p.get("settings", {}):
                        raise Problem(f"pipeline.{name}: perturb has {k}, but settings doesn't have its usual value")
                    if not isinstance(v, list):
                        raise Problem(f"pipeline.{name}: perturb needs a list of values for {k}")
        if not self.pipelines:
            raise Problem("benchmark.toml has no [pipeline.NAME]")
        self._versions = {}

    def path(self, *parts):
        return os.path.join(self.folder, *parts)

    def read_samples(self, name):
        with open(self.path(name), newline="") as f:
            rows = list(csv.DictReader(f, delimiter="\t"))
        ids = [r.get("id") for r in rows]
        for i in ids:
            if not i or not re.fullmatch(r"[\w.-]+", i):
                raise Problem(f"{name}: every sample needs an id of letters, digits, '.', '_' and '-', not {i!r}")
        if len(set(ids)) < len(ids):
            raise Problem(f"{name}: sample ids must be unique")
        for r in rows:
            r["set"] = r.get("set") or "development"
            if r["set"] not in ("development", "held-out"):
                raise Problem(f"{name}: the set of {r['id']} must be development or held-out, not {r['set']}")
            if r.get("first_pairs") and not re.fullmatch("[1-9][0-9]*", r["first_pairs"]):
                raise Problem(f"{name}: first_pairs of {r['id']} must be a number of read pairs, not {r['first_pairs']!r}")
        return {r["id"]: r for r in rows}

    def version(self, pipeline):
        """What tells one version of the pipeline from another."""
        if pipeline.name not in self._versions:
            if pipeline.version:
                p = subprocess.run(fill(pipeline.version, self.vars), shell=True, capture_output=True, text=True,
                                   env={**os.environ, **self.env})
                if p.returncode or not p.stdout.strip():
                    raise Problem(f"pipeline.{pipeline.name}: its version command failed: {p.stderr.strip()}")
                v = "+".join(p.stdout.split())
            elif pipeline.source:
                v = git_version(fill(pipeline.source, self.vars), pipeline.ignore)
            else:
                raise Problem(f"pipeline.{pipeline.name} needs a source (its folder in a git repository) or a version (a command)")
            self._versions[pipeline.name] = v
        return self._versions[pipeline.name]

    def jobs(self, samples=None, pipelines=None, levels=None, held_out=False):
        """Every job that the benchmark asks for."""
        for wanted, known, what in [(samples, self.samples, "sample"), (pipelines, self.pipelines, "pipeline")]:
            for w in wanted or []:
                if w not in known:
                    raise Problem(f"There is no {what} {w}. There are: {', '.join(known)}")
        found = []
        for s in self.samples.values():
            if (samples and s["id"] not in samples) or (s["set"] == "held-out") != held_out:
                continue
            for p in self.pipelines.values():
                if pipelines and p.name not in pipelines:
                    continue
                for level in levels or [None if x == "all" else int(x) for x in p.read_pairs or self.levels]:
                    for settings in p.combinations():
                        found.append(Job(p.name, self.version(p), s["id"], level, json.dumps(settings, sort_keys=True)))
        return list(dict.fromkeys(found))


def git_version(folder, ignore=()):
    """The git hash of the folder's contents as they are now, committed or not: so
    committing a change doesn't make another version of it."""
    with tempfile.TemporaryDirectory() as t:
        def git(*args, env=None):
            p = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, env={**os.environ, **(env or {})})
            if p.returncode:
                raise Problem(f"{folder} isn't in a git repository, or has no commits: {p.stderr.strip()}")
            return p.stdout.strip()
        prefix = git("rev-parse", "--show-prefix")
        # An index and objects of our own, to leave the repository's alone
        own = {"GIT_INDEX_FILE": os.path.join(t, "index"), "GIT_OBJECT_DIRECTORY": os.path.join(t, "objects"),
               "GIT_ALTERNATE_OBJECT_DIRECTORIES": git("rev-parse", "--path-format=absolute", "--git-path", "objects")}
        os.mkdir(own["GIT_OBJECT_DIRECTORY"])
        git("read-tree", "HEAD", env=own)
        git("add", "-A", ".", env=own)
        if ignore:
            git("rm", "-r", "-q", "--cached", "--ignore-unmatch", "--", *ignore, env=own)
        return git("write-tree", *([f"--prefix={prefix}"] if prefix else []), env=own)[:10]
