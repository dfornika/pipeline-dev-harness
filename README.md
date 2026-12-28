# pipeline-dev-harness

Find out how well a bioinformatics pipeline does while you develop it, and whether a
change makes it better.

You bring samples with known answers, and one or more pipelines: CWL, Nextflow, or
anything else that runs from a command line. The harness downloads the samples, cuts
them down to fewer reads, tries different settings, runs the pipelines, compares
what comes out with the known answers, and writes a report.

> **An early version, for development only.** Its results say how a pipeline did on
> some samples. They aren't a validation.

## Install

It needs Python 3.11 or later, and nothing else but what your pipelines need.

```bash
uv tool install --editable .
```

Or run it from this directory, without installing: `python3 -m harness.cli`.

## Use

A **benchmark** is a folder with a `benchmark.toml`, a list of samples and their known
answers. From that folder:

| Command | |
|---|---|
| `harness plan` | What there is to run, and what is done |
| `harness fetch --batch 1` | Download samples: a batch, some (`--sample`), or all |
| `harness run --batch 1 -j 3` | Run what hasn't been run yet, three at a time. Downloads samples as needed |
| `harness change mine "What is new" --expect "What it should do"` | Before running a new version: note in `changes.tsv` what you expect of it. The report shows it beside what came out |
| `harness next` | How sure the results are, how many samples it takes to be surer, and what to run for that |
| `harness judge` | Judge the results again, after a change to the judge. Runs no pipelines |
| `harness report` | Write `report.html` |
| `harness clean` | See what can be deleted and why, and delete it |

`run` can be stopped and started again: it goes on with the rest. Jobs that failed are
tried again. `plan`, `fetch`, `run` and `judge` can be limited to samples, batches, pipelines
and numbers of read pairs; see `harness run --help`.

## A benchmark

[examples/tiling-amplicons](examples/tiling-amplicons/) is a complete one, of a CWL and a
Nextflow pipeline.

### benchmark.toml

```toml
title = "My pipeline, from many reads to few"
read_pairs = [10_000, 100_000, "all"]    # a dilution series

margin = 0.1                             # how sure to be: within 10% to each side

[vars]                                   # names of your own, to use as {name} below
code = "~/code/my-pipeline"

[pipeline.mine]
source = "{code}"                        # its folder in git: a change makes a new version
command = "{code}/run.sh --min-depth {min_depth} {r1} {r2} {out}"
sweep = {min_depth = [10, 20, 50]}       # run it with each of these
keep = ["*.vcf"]                         # the results to keep, of what is in {out}
judge = "python3 judge.py {kept} answers/{id}.vcf {judged}"
```

| Setting of a pipeline | |
|---|---|
| `command` | How to run it on one sample |
| `judge` | How to compare the results with the known answers |
| `keep` | Files in `{out}` to keep. Keep them small, and enough to judge again |
| `source` or `version` | What tells versions apart: a folder in a git repository, as it is now, whether committed or not, or a command that prints a version |
| `settings` | Values to use in `command`, such as `{min_depth = 20}` |
| `sweep` | The same with several values each. Every combination is run |
| `ignore` | Files in `source` that don't make another version of the pipeline, such as `["*.md", "test"]` |
| `read_pairs` | For this pipeline, instead of the ones at the top |
| `samplesheet` | For pipelines that take one: its columns, such as `{id = "{id}", r1 = "{r1}"}`. Its path is `{samplesheet}` |

The commands can use `{id}`, the files (`{r1}`, `{r2}`), `{out}`, `{work}` for
temporary files, `{kept}`, `{benchmark}` (its folder), `{judged}`, `{samplesheet}`, and the `vars` and settings.
`command` runs in a folder of its own, and `judge` in the benchmark's.

What belongs to one computer, such as paths, goes in `local.toml`, which has the same
settings and isn't in git. Its `[env]` sets environment variables.

### samples.tsv

| Column | |
|---|---|
| `id` | Unique name |
| `r1`, `r2` | Web addresses, or paths relative to the benchmark's folder. For other files, list the columns in `benchmark.toml`: `files = ["reads"]` |
| `r1_md5`, `r2_md5` | Optional: checksums of the files. Without them, downloads aren't checked, and `clean` won't suggest to delete them |
| `batch` | Optional: to run a few samples at a time |
| `set` | Optional: `held-out` for samples to keep apart. Others are for `development` |

Other columns are ignored. **Held-out samples** are left out of everything unless you add
`--held-out`. Don't look at them until the pipeline is finished: they show how it does on
samples that it wasn't adjusted to.

### The judge

The judge is the part that knows what the results mean, so you write it, in any language.
It gets the results of one sample, and writes a tab-separated table to `{judged}`:

```
item          outcome   detail
C241T         right
G22992A       wrong     A
C815T         extra
A23403G       no_call
assessed      measure   yes
```

| Outcome | |
|---|---|
| `right` | A known answer that the pipeline gave |
| `wrong` | A known answer that it missed, or gave as something else |
| `no_call` | A known answer for which it said that it can't tell |
| `extra` | An answer that it gave, but that isn't known |
| `measure` | Not an answer but a fact, in `detail`. `assessed` with `no: ` and a reason means that the pipeline wouldn't judge the sample |

Leave out what the known answers aren't sure of themselves.

### notes.tsv

A sample and a note on each line, with a tab between: why its results are wrong or
unexpected. The report shows them, and `clean` keeps the files of a run that differs from the known answers
until there is a note on its sample.

## What it does and why

- **One run per sample.** A sample that makes a pipeline fail doesn't take others with it.
- **Dilutions are serial:** the reads of a lower level are all in the higher ones, and always
  the same. All pipelines get the same reads.
- **Samples that a pipeline fails on or won't assess count as nothing found.** Otherwise a pipeline would
  look better, the more difficult samples it gives up on. Whether what it does say is right is shown apart.
- **Intervals are over samples, not over answers,** as the answers of one sample stand or fall
  together. For the share of samples without errors, they are Clopper-Pearson intervals; for the average share
  of answers found, bootstrap intervals, from 5 samples up.
- **Reports compare** pipelines on the same reads, and the latest version of a pipeline with the one before.

**Versions and pipelines are compared within samples.** They run on the same reads, so each sample is a block, as in
Fisher's *The Design of Experiments*: that some samples are harder than others drops out. This tells
two versions apart with far fewer samples than their separate intervals suggest.

**Intervals get narrower with more samples,** but slowly: half the width takes four times the
samples. The report shows how they moved as samples were added. Decide how many to run, or on a `margin`,
beforehand: stopping when the numbers look good makes them look better than they are.

The more settings you try, the more likely it is that one looks best by chance. That
is what held-out samples are for.

## Where things are

| In the benchmark's folder | | In git |
|---|---|---|
| `harness.db` | What was run and what came out, in SQLite | |
| `kept/` | The results kept of each run | |
| `runs/` | Everything else of each run, with its `log.txt`. Can be deleted | |
| `data/` | Downloaded samples. Can be downloaded again | |
| `report.html` | The report, in one file | |
| the rest | | yes |

`clean` only ever deletes things in `runs/` and `data/`.

## Tests

```bash
python3 -m unittest
```

## Similar tools

Looked up on 2026-12-27, from their documentation rather than from using them:

- [Omnibenchmark](https://docs.omnibenchmark.org/) (University of Zurich) is the closest: benchmarks as a YAML
  plan of datasets, methods and metrics, run with Snakemake, with parameter sweeps, and only what changed runs again.
  Each step is a git repository with an entry point.
- [OpenEBench](https://openebench.bsc.es/) (ELIXIR) and [Open Problems](https://github.com/openproblems-bio/openproblems)
  are platforms where communities compare methods.
- [nf-core/variantbenchmarking](https://nf-co.re/variantbenchmarking) and
  [NCBench](https://github.com/ncbench/ncbench-workflow) compare variant calls with a truth set. A judge
  script could use the tools that they use.

Those are for comparing finished methods. This is for changing one: few reads to many, a version with the one
before it, expectations written down first, how sure the numbers are, samples held out, and cleaning up. We
haven't found a tool with those, which doesn't mean that there is none.

## Licence

[MIT](LICENSE)
