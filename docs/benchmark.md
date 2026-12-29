# Files of a benchmark

A benchmark is a folder with these files. [examples/tiling-amplicons](https://github.com/dfornika/pipeline-dev-harness/tree/main/examples/tiling-amplicons)
is a complete one, and [examples/bacterial-typing](https://github.com/dfornika/pipeline-dev-harness/tree/main/examples/bacterial-typing) another.

| File | |
|---|---|
| [benchmark.toml](#benchmarktoml) | The pipelines, and how to run and judge them |
| `local.toml` | Optional: settings of this computer, such as paths |
| [samples.tsv](#samplestsv) | The samples, and where to get them |
| [The judge](#the-judge) | Your script that compares results with the known answers |
| [notes.tsv](#notestsv) | Optional: why a sample's results are as they are |
| `changes.tsv` | What each version changed, written by [`harness change`](commands.md#change) |

## benchmark.toml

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
| `perturb` | Other values for some of the `settings`, to change [one at a time](#one-setting-at-a-time) |
| `screen` | A low and a high value for 2 to 8 settings, to find [those that matter together](#settings-that-matter-together) |
| `ignore` | Files in `source` that don't make another version of the pipeline, such as `["*.md", "test"]` |
| `read_pairs` | For this pipeline, instead of the ones at the top |
| `samplesheet` | For pipelines that take one: its columns, such as `{id = "{id}", r1 = "{r1}"}`. Its path is `{samplesheet}` |

The commands can use `{id}`, the files (`{r1}`, `{r2}`), `{out}`, `{work}` for
temporary files, `{kept}`, `{benchmark}` (its folder), `{judged}`, `{samplesheet}`, the `vars` and settings, and the columns of `samples.tsv`.
`command` runs in a folder of its own, and `judge` in the benchmark's. The pipeline has to make `{out}`
itself, as some tools refuse a folder that exists. If yours doesn't, start `command` with `mkdir -p {out} &&`.

What belongs to one computer, such as paths, goes in `local.toml`, which has the same
settings and isn't in git. Its `[env]` sets environment variables.

### One setting at a time

Most settings are left as they are, without knowing if they matter. To find out, give the usual values in
`settings`, and others to try in `perturb`:

```toml
settings = {min_depth = 20, min_quality = 30}
perturb = {min_depth = [10, 40], min_quality = [20, 35]}
```

Each sample is run with the usual settings, and then with one of them changed at a time: 5 runs here, where a
`sweep` of the same values would take 9. The report lists the settings from the most answers changed to the
fewest. A pipeline has only one of `perturb`, `sweep` and `screen`; make another `[pipeline.NAME]` for each.
[What it can and can't tell](methods.md#which-settings-matter).

### Settings that matter together

Some settings only matter once another has changed. To find those, give a low and a high value of each in `screen`:

```toml
settings = {threads = 4}                 # the same in all runs
screen = {min_depth = [10, 40], min_quality = [20, 35], max_depth = [100, 400], min_length = [50, 100], min_share = [0.1, 0.3]}
```

Each sample is run 16 times, where every combination of 7 settings would take 128. The report shows what each setting does by itself,
and what every two do together. With few runs, some pairs of settings can't be told apart:

| Settings | Runs per sample | Pairs of settings |
|---|---|---|
| 2, 3 or 4 | 4, 8 or 16: every combination | Each can be told from the others |
| 5 | 16 | Each can be told from the others |
| 6 | 16 | In groups of 2 or 3 that can't be told apart |
| 7 | 16 | In groups of 3 that can't be told apart |
| 8 | 16 | In groups of 4 that can't be told apart |

`harness plan` lists these groups, and so does the report. They depend on the order of the settings, so look before you run it, and change
the order if two pairs that you suspect are in the same group.
[What it can and can't tell](methods.md#which-settings-matter-together).

## samples.tsv

| Column | |
|---|---|
| `id` | Unique name |
| `r1`, `r2` | Web addresses, or paths relative to the benchmark's folder. For other files, list the columns in `benchmark.toml`: `files = ["reads"]` |
| `r1_md5`, `r2_md5` | Optional: checksums of the files. Without them, downloads aren't checked, and `clean` won't suggest to delete them |
| `first_pairs` | Optional: download only this many read pairs, from the start of the files, when there are far more than you need. The checksums are then of the uncompressed reads |
| `batch` | Optional: to run a few samples at a time |
| `set` | Optional: `held-out` for samples to keep apart. Others are for `development` |

**Other columns** are yours, to use as `{name}` in the commands and the `samplesheet`: such as `{genome_size}`,
when it isn't the same for all samples. After changing one, finished jobs don't run again.

**Held-out samples** are left out of everything unless you add
`--held-out`. Don't look at them until the pipeline is finished: they show how it does on
samples that it wasn't adjusted to.

## The judge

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

## notes.tsv

A sample and a note on each line, with a tab between: why its results are wrong or
unexpected. The report shows them, and `clean` keeps the files of a run that differs from the known answers
until there is a note on its sample.

## What the harness adds

| In the benchmark's folder | | In git |
|---|---|---|
| `harness.db` | What was run and what came out, in SQLite | |
| `kept/` | The results kept of each run | |
| `runs/` | Everything else of each run, with its `log.txt`. Can be deleted | |
| `data/` | Downloaded samples. Can be downloaded again | |
| `report.html` | The report, in one file | |
| the rest | | yes |

[`clean`](commands.md#clean) only ever deletes things in `runs/` and `data/`.
